"""Claude Code と Codex の hook。会話が始まったときと、依頼者が何か打ったときに、質問箱の未読の答えを会話に渡す。

使い方（Claude Code の ~/.claude/settings.json の hooks。Codex は同じ 2 つのイベントに登録する）:
    "SessionStart":     [{"hooks": [{"type": "command", "command": "python3 <スキルの場所>/scripts/answerhook.py"}]}]
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "python3 <スキルの場所>/scripts/answerhook.py"}]}]

通知は、登録した場所（ターミナル・チャットなど）に文字を打ち込む。PC の再起動や、会話を別の場所で開き直すと、その場所が
無くなり、通知が届かない。Orca や cmux は、再起動のときに会話を開き直す。この hook は、そのときに会話の側から未読を読む。
あわせて、通知先をいまの場所に登録し直すので、そのあとの答えは通知ですぐ届く。

見る質問箱は 2 つ。scripts/keepalive.py が見張っている質問箱（~/.config/review-inbox/servers.json）と、会話のフォルダの
_inbox。持ち主は whoami.py と同じ決め方で、会話の ID から作る。会話を起こしはしない。失敗しても会話は止めない。
"""
import contextlib
import glob
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

EVENTS = ("SessionStart", "UserPromptSubmit")
SERVERS = os.path.expanduser("~/.config/review-inbox/servers.json")
HEAD = "質問箱に、まだ読んでいない答えか、棚上げの変更があります。読んで対応し、答えには、対応したら --ack で読んだ記録を付けてください。"


def roots(cwd):
    out = []
    try:
        with open(SERVERS, encoding="utf-8") as f:
            out = [row["root"] for row in json.load(f) if isinstance(row, dict) and isinstance(row.get("root"), str)]
    except (OSError, ValueError, TypeError):
        pass
    if cwd:
        out.append(os.path.join(cwd, "_inbox"))
    seen, keep = set(), []
    for r in out:
        r = os.path.realpath(r)
        if r not in seen and os.path.isdir(os.path.join(r, "_review", "feedback")):
            seen.add(r)
            keep.append(r)
    return keep


def keys_of(root, owner):
    """持ち主の答えがあるか、持ち主の通知先が登録されているキー。"""
    folder = os.path.join(root, "_review", "feedback")
    keys = {os.path.basename(p).split(".notify-")[0] for p in glob.glob(os.path.join(glob.escape(folder), f"*.notify-{owner}.json"))}
    for path in glob.glob(os.path.join(glob.escape(folder), "*.json")):
        name = os.path.basename(path)[:-5]
        if "." in name or name in keys:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                items = json.load(f).get("items") or []
        except (OSError, ValueError, AttributeError):
            continue
        if any(isinstance(it, dict) and str(it.get("持ち主") or "") == owner for it in items):
            keys.add(name)
    return sorted(keys)


def reregister(root, key, owner):
    """通知先が登録してあり、いまの場所と違えば、いまの場所に登録し直す。ボットと任意のコマンドの登録は触らない。"""
    import notify
    path = notify.notify_path(root, key, owner)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        return
    if old.get("via") in ("bot", "command"):
        return
    try:
        now = notify.detect("auto", os.environ)
    except ValueError:
        return
    if now.get("via") != old.get("via") or now.get("target") != old.get("target"):
        notify.register(root, key, owner)


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    name = event.get("hook_event_name")
    if name not in EVENTS:
        return
    from inboxwatch import scan
    from whoami import identity
    cwd = event.get("cwd") or os.getcwd()
    # 会話の ID が無ければ、だれの答えか決められないので何もしない（whoami のフォルダごとの持ち主は作らない）
    agent = "codex" if os.environ.get("CODEX_THREAD_ID") else "claude"
    session = os.environ.get("CODEX_THREAD_ID") if agent == "codex" else (event.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if not session:
        return
    texts = []
    for root in roots(cwd):
        try:
            owner = identity(root, agent=agent, session_id=session)["owner"]
        except (ValueError, OSError):
            continue
        for key in keys_of(root, owner):
            with contextlib.suppress(Exception):
                reregister(root, key, owner)
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    scan(root, key, owner)
            except Exception:  # 読めない質問箱があっても、ほかの質問箱と会話は止めない
                continue
            if out.getvalue().strip():
                texts.append(f"■ {root} {key}（持ち主 {owner}）\n{out.getvalue().rstrip()}")
    if texts:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": name,
                                                 "additionalContext": HEAD + "\n" + "\n".join(texts)}}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # hook の失敗で、依頼者の入力や会話の開始を止めない
        pass
