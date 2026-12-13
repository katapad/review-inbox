"""Claude Code の hook（PermissionRequest）から呼び、許可の確認を質問箱の「進めてよいか」のカードにする。

エージェントが「このコマンドを実行していい？」と聞くとき、チャットで止まると依頼者は気づけない。質問箱のある案件で、
そのサーバーが動いていれば、質問箱にカードを足して答えを待つ。進めて なら許し、待って・聞きたい なら断ってひと言を Claude に返す。
REVIEW_HUB_PERM_WAIT 秒（既定 540。hook の時間の上限 600 秒より短く）答えが無ければ、カードを消して何も決めずに終わり、
いつもどおりチャットの確認に任せる。質問箱が無い・サーバーが止まっているときも、何もしない。

カードに出すのは、道具の名前と、コマンド・ファイルの場所・URL だけ。パスワードや鍵に見える文字は伏せる。

設定（~/.claude/settings.json）:
    "PermissionRequest": [{"hooks": [{"type": "command", "timeout": 600,
                           "command": "python3 ~/.claude/skills/review-inbox/scripts/permhook.py"}]}]
"""
import html
import json
import os
import re
import secrets
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "assets"))
from askhook import inbox_of  # noqa: E402
from inboxwatch import base_of, feedback_items  # noqa: E402
from serve import TIDY_MARK, _Cards, _page_key, _write_atomic, page_lock, run_info  # noqa: E402

SECRETS = [
    # password=x・--token x・"api_key": "x"・password="空白 を含む"・two\ words・'a'\''b' の値を伏せる。client_secret のような後ろの語にも当てる
    (re.compile(r"""(?i)(?<![A-Za-z])(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)(["']?)(\s*[=:]\s*|\s+)((?:"(?:[^"\\]|\\.)*"|'[^']*'|\\.|[^\s}"'\\])+)"""),
     r"\1\2\3•••"),
    (re.compile(r"(?i)(bearer\s+)\S+"), r"\1•••"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{8}|ghp_|gho_|github_pat_|xox[abposr]-|AKIA)[A-Za-z0-9_\-]*"), r"\1•••"),
]
TOOL_WORDS = {"Bash": "コマンドを実行する", "Write": "ファイルを書く", "Edit": "ファイルを書き換える", "MultiEdit": "ファイルを書き換える",
              "WebFetch": "ウェブのページを読む", "NotebookEdit": "ノートブックを書き換える"}


def masked(text):
    for pattern, repl in SECRETS:
        text = pattern.sub(repl, text)
    return text


def what(tool, given):
    """カードに出す、何をするかの文（伏せたあと）。切る前に伏せる（切ると閉じる引用符が落ち、値の後ろが残る）。"""
    parts = []
    for field in ("command", "file_path", "notebook_path", "url", "path"):
        if isinstance(given.get(field), str) and given[field].strip():
            parts.append(given[field].strip())
    if parts:
        return masked("\n".join(parts))[:1500]
    return masked(json.dumps(given, ensure_ascii=False))[:400]


def rewrite(page, change):
    """ページを読んで change(text) の結果を書く。同じ質問箱のほかの hook と serve.py の片付けとは page_lock で重ねない。
    錠を持たないエージェントの書き換えとは、読んだあとにページが変わっていないかで重ならないようにする（変わっていれば読み直す）。"""
    with page_lock(page):
        for _ in range(5):
            stamp = os.stat(page).st_mtime_ns
            with open(page, encoding="utf-8") as f:
                text = f.read()
            out = change(text)
            if out is None:
                return
            if os.stat(page).st_mtime_ns == stamp:
                _write_atomic(page, out)
                return
        raise OSError("page keeps changing")


def add_card(page, card):
    """答えるカードの節「【許可】」の末尾に足す。節が無ければ、片付けたカードの箱の前（無ければ </body> の前）に作る。"""
    rewrite(page, lambda text: _with_card(text, card))


def _with_card(text, card):
    end = '\n<!-- review-inbox: 許可のカードはこの上に足す -->'
    if end in text:
        text = text.replace(end, "\n" + card + end, 1)
    else:
        section = ('<section class="rh-section" id="s-permission">\n  <h2>【許可】エージェントが進めてよいかを聞いています</h2>\n'
                   '  <div class="rh-grid">\n' + card + end + "\n  </div>\n</section>\n")
        at = text.find('<section class="rh-section rh-tidied"')
        if at < 0:
            at = text.find(TIDY_MARK) if TIDY_MARK in text else text.rfind("</body>")
        text = text[:at] + section + text[at:] if at >= 0 else text + section
    return text


def remove_card(page, rid):
    def drop(text):
        cards = _Cards.of(text)
        if rid not in cards.cards:
            return None
        b, e, _ = cards.cards[rid]
        return text[:b] + text[e:].lstrip("\n")
    rewrite(page, drop)


def answer_of(root, key, rid):
    try:
        items = feedback_items(root, _page_key(key))
    except (OSError, ValueError):
        return None
    return next((it for it in items if it.get("id") == rid and it.get("判断")), None)


def decision_of(it):
    """答えから hook の返す決定を作る。ひと言の無い 待って・聞きたい（書いている途中）は、まだ決めない。"""
    choice, note = it.get("判断"), str(it.get("コメント") or "").strip()
    if choice == "進めて":
        return {"behavior": "allow"}
    if choice == "待って" and note:
        return {"behavior": "deny", "message": f"依頼者が質問箱で「待って」を選びました。依頼者のひと言: {note}"}
    if choice == "聞きたい" and note:
        return {"behavior": "deny", "message": f"依頼者が質問箱で、この操作について質問しました: {note}　"
                "答えてから、必要ならもう一度同じ操作をしてください"}
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    page = inbox_of(event.get("cwd"))
    root = os.path.dirname(page or "")
    if not page or not run_info(root):
        return 0
    with open(page, encoding="utf-8", errors="replace") as f:
        key = _Cards.of(f.read()).key
    if not key:
        return 0
    tool = str(event.get("tool_name") or "道具")
    given = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    owner = "claude-" + str(event.get("session_id") or "unknown")
    # 同じ質問箱で同時に聞いても、ほかの許可のカードの答えを取り違えないように
    rid = f"perm-{int(time.time() * 1000)}-{secrets.token_hex(4)}"
    doing = TOOL_WORDS.get(tool, f"{tool} を使う")
    reason = given.get("description") if isinstance(given.get("description"), str) else ""
    card = (f'<article class="rh-card" data-review-id="{rid}" data-review-kind="approve" data-review-urgent '
            f'data-review-tags="許可|{html.escape(tool)}" data-review-owner="{html.escape(owner)}" data-review-agent="claude">\n'
            f'  <h3>作業中のエージェント：次の操作で{doing}のを、進めてよいか</h3>\n'
            f'  <div class="rh-context">\n'
            f'    <p><strong>いま</strong>　エージェントが、この操作の前で止まって許可を待っています。答えるまで作業は進みません。'
            f'{"エージェントの説明：" + html.escape(masked(reason)) if reason else ""}</p>\n'
            f'    <pre><code>{html.escape(what(tool, given))}</code></pre>\n'
            f'    <p><strong>答えると</strong>　進めて で操作を許します。待って で断り、書いたひと言をエージェントに伝えます。'
            f'約 9 分答えが無ければ、このカードは消え、エージェントのチャットの画面で聞き直します。</p>\n'
            f'  </div>\n</article>\n')
    try:
        add_card(page, card)
    except OSError:
        return 0
    limit = time.time() + float(os.environ.get("REVIEW_HUB_PERM_WAIT") or 540)
    saved, seen = base_of(root, _page_key(key)) + ".json", None
    while time.time() < limit:
        time.sleep(1)
        # 保存が変わったときだけ読む
        try:
            stamp = os.stat(saved).st_mtime_ns
        except OSError:
            continue
        if stamp == seen:
            continue
        seen = stamp
        it = answer_of(root, key, rid)
        decision = it and decision_of(it)
        if not decision:
            continue
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}, ensure_ascii=False))
        return 0
    try:
        remove_card(page, rid)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
