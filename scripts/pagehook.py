"""Claude Code の hook から呼び、質問箱のページの書き換えを確かめる。

PostToolUse（Edit・Write・MultiEdit）で動く。書き換えたファイルが質問箱のページ（data-review-key がある HTML）なら、
その書き換えで書いたカードを、答えていないのに片付けたカードの畳んだ箱の中に置いていないかを確かめる。
前から箱の中にあるカード（ほかのエージェントが置いたものもある）は見ない。置いていたら終わりの番号 2 で
理由を返し、Claude にその場で直させる。それ以外のファイルでは何もしない。

設定（~/.claude/settings.json）:
    "PostToolUse": [{"matcher": "Edit|Write|MultiEdit",
                     "hooks": [{"type": "command", "command": "python3 ~/.claude/skills/review-inbox/scripts/pagehook.py"}]}]
"""
import html
import json
import os
import re
import sys



def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    given = event.get("tool_input") or {}
    path = str(given.get("file_path") or "")
    if not path.endswith((".html", ".htm")):
        return 0
    # この書き換えで書いた文: Edit は new_string、MultiEdit は edits の new_string、Write は content
    written = [given.get("new_string"), given.get("content")] + [e.get("new_string") for e in given.get("edits") or [] if isinstance(e, dict)]
    # 属性の書き方（大文字・"・'・引用符なし・= の前後の空白・文字参照）を問わず、ページと同じ id で拾う
    found = re.findall(r"""data-review-id\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""",
                       " ".join(w for w in written if isinstance(w, str)), re.I)
    ids = {html.unescape(a or b or c) for a, b, c in found} - {""}
    if not ids or not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if "data-review-key" not in text.lower():
        return 0
    # どの書き換えでも呼ばれるので、カードを書いたときだけ読み込む
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cardcheck
    errors = cardcheck.tidied_errors(path, text, ids)
    if not errors:
        return 0
    print("質問箱のページ " + path + ": " + " ".join(errors), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
