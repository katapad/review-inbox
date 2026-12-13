"""Codex PostToolUse/UserPromptSubmit adapter; configure explicitly, never install itself."""
import argparse
import contextlib
import io
import json
import sys

from inboxwatch import OWNER_RE, KEY_RE, scan


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root")
    ap.add_argument("key")
    ap.add_argument("--owner", required=True, help="explicit owner prevents parent/subagent identity confusion")
    a = ap.parse_args()
    if not KEY_RE.fullmatch(a.key) or not OWNER_RE.fullmatch(a.owner):
        ap.error("invalid key or owner")
    event = json.load(sys.stdin)
    name = event.get("hook_event_name")
    if name not in ("PostToolUse", "UserPromptSubmit"):
        return
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        scan(a.root, a.key, a.owner)
    if out.getvalue():
        print(json.dumps({"hookSpecificOutput": {"hookEventName": name,
            "additionalContext": "質問箱の通知。読んで対応し、記載された版に既読を記録してください。\n" + out.getvalue()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
