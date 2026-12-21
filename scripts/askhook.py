"""Claude Code・Antigravity の hook（Stop）から呼び、依頼者への質問をチャットで済ませていないかを確かめる。

依頼者は質問箱を見て答えるので、チャットで聞くと気づかれず、作業が止まる。質問箱のある案件で、
返事の終わりが依頼者への質問になっていたら、止めて「質問は質問箱にカードで入れる」と返す。
質問箱に入れたと書いてある返事、2 回目の止め（stop_hook_active / continuationActive）、
無言終了（NO_REPLY）、異常終了やキャンセル（terminationReason != "NO_TOOL_CALL"）は通す。

作業フォルダからリポジトリ内の _inbox/index.html が見つからないときでも、CLI 引数 `--inbox <path>`
または環境変数 `REVIEW_INBOX_DEFAULT_PAGE`（index.html または _inbox フォルダ）があれば、その質問箱を使う。
リポジトリ内の質問箱が見つかった場合は、そちらを優先する。

判定は文の形だけで見るので、誤って止めることがある。止めたときは止めた文を記録に残し、
2 回目の返事で「質問じゃない」と言われたら誤り、質問箱に入れたら正しいとして記録する。
誤りの一覧は `python3 askhook.py --report` で出し、判定を直す材料にする（SKILL.md の「hook の判定を直す」）。
記録の置き場所は ~/.cache/review-inbox/askhook.jsonl（環境変数 REVIEW_HUB_ASKHOOK_LOG で替えられる）。

設定（Claude Code: ~/.claude/settings.json）:
    "Stop": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/skills/review-inbox/scripts/askhook.py"}]}]

設定（Antigravity: ~/.gemini/config/hooks.json）:
    {"review-inbox-askhook": {"Stop": [{"type": "command", "command": "python3 ~/.agents/skills/review-inbox/scripts/askhook.py", "timeout": 10}]}}
"""
import argparse
from collections import deque
import json
import os
import re
import sys
import time
import uuid

SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache", "dist", "build"}
# 依頼者に答えを求める言い方。返事の終わりの 2 行を文に分け、文の終わりだけを見る。
# 語が文の途中にあるだけでは止めない（「どっちか分かる」「どっちもだめなら」で誤って止めていた。2026-11-17）
ASK_END = re.compile(
    r"[？?]$"
    r"|(教えて|聞かせて|選んで|決めて|返事して)(ね|な|ほしい|ください|くれる|もらえる|ちょうだい)?$"
    r"|(いいかな|どうする|どうしよう|いいよって言って)$"
)
# 何かが終わったときに声をかけてと頼むだけの文は、決めてもらう質問ではない
# （「終わったら教えてね」で止めていた。2026-11-20）
NOT_ASK = re.compile(r"(たら|次第)[^、。]{0,20}(教えて|知らせて)(ね|な|ほしい|ください|くれる|もらえる|ちょうだい)?$")
FILED = re.compile(r"質問箱.{0,20}(入れ|足し|カード)")
# 止められたあとの返事で、質問ではなかったと言っているか
NOT_QUESTION = re.compile(r"質問(じゃ|では)(ない|なかった|ありません)")


def asking_sentence(tail):
    """終わりの数行で、文の終わりが依頼者への質問か頼みになっている最初の文。無ければ空。"""
    for line in tail.splitlines():
        # 「」の中は、依頼者の発言やカードの題を引いたもので、自分の問いではない
        # （返事の終わりの「元の要求: 「…？」」の行で止めていた。2026-12-11）
        # 「」が入れ子でも外の「」まで消えるよう、内側から順に消す
        # （「いつも思うが、「そろえる」ってなに？」で止めていた。2026-11-28）
        prev = None
        while prev != line:
            prev, line = line, re.sub(r"「[^「」]*」", "", line)
        for sentence in re.split(r"(?<=[。！!？?])", line):
            # 文末の絵文字・記号を外す。？は残す
            s = re.sub(r"[^\w？?]+$", "", sentence.strip())
            if s and ASK_END.search(s) and not NOT_ASK.search(s):
                return s
    return ""


def asks(tail):
    return bool(asking_sentence(tail))


def log_path():
    return os.environ.get("REVIEW_HUB_ASKHOOK_LOG") or os.path.expanduser("~/.cache/review-inbox/askhook.jsonl")


def write_log(row):
    """記録は判定の材料にすぎないので、書けなくても hook は止めない。"""
    try:
        os.makedirs(os.path.dirname(log_path()), exist_ok=True)
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_log():
    try:
        with open(log_path(), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []


def is_antigravity(event):
    """Antigravity の Stop hook 入力（camelCase）かどうかを判定する。"""
    return any(
        k in event
        for k in ("hookEventName", "transcriptPath", "continuationActive", "conversationId", "terminationReason")
    )


def session_id_of(event):
    return event.get("session_id") or event.get("conversationId") or ""


def is_continuation(event):
    return bool(event.get("stop_hook_active") or event.get("continuationActive"))


def cwd_of(event):
    if isinstance(event.get("cwd"), str) and event["cwd"].strip():
        return event["cwd"]
    ws = event.get("workspacePaths")
    if isinstance(ws, list) and ws and isinstance(ws[0], str) and ws[0].strip():
        return ws[0]
    return None


def record_verdict(event, text):
    """2 回目の返事から、さっきの止めが正しかったかを記録する。同じ会話の最後の止めに付ける。"""
    if NOT_QUESTION.search(text):
        verdict = "誤り"
    elif FILED.search(text):
        verdict = "正しい"
    else:
        return
    session = session_id_of(event)
    stops = [r for r in read_log() if r.get("kind") == "stop" and r.get("session") == session]
    if stops:
        write_log({"kind": "verdict", "id": stops[-1]["id"], "verdict": verdict,
                   "reply": text.strip()[:300], "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def report():
    """誤って止めた文と、判定がまだ付いていない止めを一覧にする。"""
    rows = read_log()
    verdicts = {r["id"]: r for r in rows if r.get("kind") == "verdict"}
    stops = [r for r in rows if r.get("kind") == "stop"]
    counts = {"誤り": 0, "正しい": 0, "未判定": 0}
    for s in stops:
        counts[verdicts.get(s["id"], {}).get("verdict", "未判定")] += 1
    print(f"止めた回数 {len(stops)}（誤り {counts['誤り']}・正しい {counts['正しい']}・未判定 {counts['未判定']}）")
    print(f"記録: {log_path()}")
    for s in stops:
        v = verdicts.get(s["id"])
        if v and v["verdict"] == "誤り":
            print(f"\n[誤り] {s['time']}  止めた文: {s['sentence']}")
            print(f"  理由: {v['reply'][:160]}")


def inbox_of(cwd):
    """作業中のフォルダから上へ git の根まで上り、その下（4 段まで）にある質問箱のページを探す。"""
    root = here = os.path.abspath(cwd or os.getcwd())
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            root = here
            break
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
    # たいていは git の根のすぐ下にある。無いときだけ下を探す
    if os.path.isfile(os.path.join(root, "_inbox", "index.html")):
        return os.path.join(root, "_inbox", "index.html")
    base = root.count(os.sep)
    for path, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP] if path.count(os.sep) - base < 4 else []
        if os.path.basename(path) == "_inbox" and "index.html" in files:
            return os.path.join(path, "index.html")
    return None


def resolve_inbox_path(raw):
    """index.html のパスまたは _inbox フォルダから質問箱のページを探す。無ければ None。"""
    if not raw or not isinstance(raw, str) or not raw.strip():
        return None
    path = os.path.abspath(os.path.expanduser(raw.strip()))
    if os.path.isdir(path):
        for candidate in (os.path.join(path, "index.html"), os.path.join(path, "_inbox", "index.html")):
            if os.path.isfile(candidate):
                return candidate
        return None
    return path if os.path.isfile(path) else None


def page_of(cwd, cli_inbox=""):
    """cwd から見つかるリポジトリ内の質問箱を優先し、無ければ --inbox・REVIEW_INBOX_DEFAULT_PAGE を使う。"""
    return (
        inbox_of(cwd)
        or resolve_inbox_path(cli_inbox)
        or resolve_inbox_path(os.environ.get("REVIEW_INBOX_DEFAULT_PAGE"))
    )


def tail_lines(path, limit=200):
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as f:
            return list(deque(f, maxlen=limit))
    except OSError:
        return []


def full_planner_content(transcript_path, step_index):
    """transcript_full.jsonl から該当 step_index（無ければ末尾の PLANNER_RESPONSE）の本文を読む。"""
    full_path = os.path.join(os.path.dirname(os.path.abspath(transcript_path)), "transcript_full.jsonl")
    if os.path.abspath(transcript_path) == full_path:
        return ""
    fallback = ""
    for line in reversed(tail_lines(full_path)):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != "PLANNER_RESPONSE":
            continue
        content = row.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if step_index is not None and row.get("step_index") == step_index:
            return content
        if not fallback:
            fallback = content
    return fallback


def last_antigravity_text(path):
    """Antigravity の transcript.jsonl から最後の PLANNER_RESPONSE の本文を読む。"""
    for line in reversed(tail_lines(path)):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get("type") == "USER_INPUT":
            break
        if row.get("type") != "PLANNER_RESPONSE":
            continue
        truncated = isinstance(row.get("truncated_fields"), list) and "content" in row["truncated_fields"]
        content = row.get("content") if isinstance(row.get("content"), str) else ""
        if truncated:
            full = full_planner_content(path, row.get("step_index"))
            if full.strip():
                return full
        if content.strip():
            return content
    return ""


def last_claude_text(path):
    for line in reversed(tail_lines(path)):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        msg = row.get("message") or {}
        if row.get("type") != "assistant" or msg.get("role") != "assistant":
            continue
        parts = msg.get("content")
        text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text") \
            if isinstance(parts, list) else str(parts or "")
        if text.strip():
            return text
    return ""


def last_text(event):
    """最後の返事の文。hook が渡さないときは、会話の記録の終わりから読む。"""
    if isinstance(event.get("last_assistant_message"), str):
        return event["last_assistant_message"]
    if event.get("transcriptPath"):
        return last_antigravity_text(event["transcriptPath"])
    return last_claude_text(event.get("transcript_path") or "")


def finish(antigravity, reason=None):
    """判定結果を標準出力へ出す。Antigravity は厳格パースのため通すときも {} を出す。"""
    if reason:
        decision = "continue" if antigravity else "block"
        print(json.dumps({"decision": decision, "reason": reason}, ensure_ascii=False))
    elif antigravity:
        print("{}")
    return 0


def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", action="store_true", help="誤って止めた文の一覧を出す")
    ap.add_argument("--inbox", default="", help="リポジトリに質問箱が無いときに使う質問箱のパス")
    args, _ = ap.parse_known_args(argv)
    return args


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.report:
        report()
        return 0
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    antigravity = is_antigravity(event)
    term_reason = event.get("terminationReason")
    if isinstance(term_reason, str) and term_reason and term_reason != "NO_TOOL_CALL":
        return finish(antigravity)
    text = last_text(event)
    if is_continuation(event):
        record_verdict(event, text)
        return finish(antigravity)
    if text.strip() == "NO_REPLY":
        return finish(antigravity)
    tail = "\n".join([l for l in text.strip().splitlines() if l.strip()][-2:])
    sentence = asking_sentence(tail) if tail else ""
    if not sentence or FILED.search(text):
        return finish(antigravity)
    cwd = cwd_of(event)
    page = page_of(cwd, args.inbox)
    if not page:
        return finish(antigravity)
    write_log({"kind": "stop", "id": uuid.uuid4().hex, "session": session_id_of(event),
               "cwd": cwd or "", "sentence": sentence, "tail": tail,
               "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    reason = (f"返事の終わりが依頼者への質問になっています。この案件には質問箱（{page}）があり、依頼者はそこを見て答えます。"
              "はい・いいえで済む許可も含め、依頼者に聞くことは review-inbox スキルの手順で質問箱にカードとして入れ、"
              "notify.py register と cardcheck を通し、チャットには「質問箱に N 件足しました：〇〇」とだけ書いてください。"
              "依頼者への質問でなければ、返事に「質問じゃない」と書き、なぜ質問ではないかを 1 文添えて終えてください。"
              "誤った止めとして記録し、判定を直す材料にします。")
    return finish(antigravity, reason)


if __name__ == "__main__":
    sys.exit(main())
