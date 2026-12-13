"""setup.py が、AI の設定ファイルに hook を正しく足し、外すかを確認する。

使い方:
    python3 setuptest.py

一時フォルダを HOME にして実行するので、手元の設定ファイルは変えない。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SETUP = os.path.join(HERE, "setup.py")
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def commands(data, event):
    return [h["command"] for g in data.get("hooks", {}).get(event, []) for h in g.get("hooks", [])]


with tempfile.TemporaryDirectory() as home:
    env = {"PATH": os.environ["PATH"], "HOME": home}

    def run(*args):
        return subprocess.run([sys.executable, SETUP, *args], capture_output=True, text=True, timeout=30, env=env)

    claude = os.path.join(home, ".claude", "settings.json")
    codex = os.path.join(home, ".codex", "hooks.json")
    gemini = os.path.join(home, ".gemini", "config", "hooks.json")
    os.makedirs(os.path.dirname(claude))
    os.makedirs(os.path.dirname(codex))
    other = {"type": "command", "command": "/bin/sh ~/.orca/agent-hooks/claude-hook.sh", "timeout": 10}
    with open(claude, "w") as f:
        json.dump({"model": "opus", "hooks": {"Stop": [{"hooks": [other]}]}}, f, indent=2)

    r = run("--dry-run")
    check("--dry-run は、足す hook を見せるだけでファイルを変えない",
          "answerhook.py" in r.stdout and load(claude)["hooks"] == {"Stop": [{"hooks": [other]}]} and not os.path.exists(codex), r.stdout)

    r = run()
    data = load(claude)
    check("Claude Code に 4 つのイベントを足す",
          all(any(s in c for c in commands(data, e)) for e, s in
              [("SessionStart", "answerhook.py"), ("UserPromptSubmit", "answerhook.py"), ("Stop", "askhook.py"), ("PostToolUse", "pagehook.py")]),
          json.dumps(data["hooks"], ensure_ascii=False)[:200])
    check("ほかの設定と、ほかの hook は残す", data.get("model") == "opus" and other in data["hooks"]["Stop"][0]["hooks"])
    check("hook のパスは、setup.py の置き場所から作る", os.path.join(HERE, "askhook.py") in " ".join(commands(data, "Stop")))
    check("pagehook には Edit・Write・MultiEdit の matcher を付ける",
          any(g.get("matcher") == "Edit|Write|MultiEdit" for g in data["hooks"]["PostToolUse"]))
    check("書き換える前のファイルを残す", load(claude + ".bak-review-inbox")["hooks"] == {"Stop": [{"hooks": [other]}]})
    check("Codex にも答えを渡す hook を足す", any("answerhook.py" in c for c in commands(load(codex), "SessionStart")))
    check("Codex の hook を有効にする設定が無ければ知らせる", "hooks = true" in r.stdout, r.stdout)
    check("設定のフォルダが無い AI は飛ばす", not os.path.exists(gemini) and "Antigravity: 設定フォルダ" in r.stdout)

    before = load(claude)
    r = run()
    check("2 回目は何も足さない", load(claude) == before and "すべて登録済み" in r.stdout, r.stdout)

    # 前の入れ方（~/.claude/skills/review-inbox へのリンク）で登録した hook も、登録済みとして扱う
    old = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 ~/.claude/skills/review-inbox/scripts/askhook.py"}]}]}}
    with open(claude, "w") as f:
        json.dump(old, f)
    linked = os.path.join(home, ".claude", "skills", "review-inbox", "scripts")
    os.makedirs(linked)
    open(os.path.join(linked, "askhook.py"), "w").close()
    run("--agent", "claude")
    stops = commands(load(claude), "Stop")
    check("別のパスで登録済みの hook は、重ねて足さない", stops == ["python3 ~/.claude/skills/review-inbox/scripts/askhook.py"], str(stops))

    # スキルのフォルダを移したあと。前の場所のスクリプトが無ければ、パスをいまの場所に直す
    moved = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 ~/gone/review-inbox/scripts/askhook.py"}]}]}}
    with open(claude, "w") as f:
        json.dump(moved, f)
    run("--agent", "claude")
    stops = commands(load(claude), "Stop")
    check("前の場所のスクリプトが無ければ、重ねて足さずにパスを直す", len(stops) == 1 and os.path.join(HERE, "askhook.py") in stops[0], str(stops))

    os.makedirs(os.path.dirname(os.path.dirname(gemini)))
    run("--agent", "antigravity")
    check("Antigravity には、質問を止める hook を足す", "askhook.py" in json.dumps(load(gemini)))

    with open(claude, "w") as f:
        json.dump({"hooks": {"Stop": [{"hooks": [other]}]}}, f)
    run()
    r = run("--remove")
    data = load(claude)
    check("--remove は、足した hook だけを外す", data["hooks"] == {"Stop": [{"hooks": [other]}]}, json.dumps(data, ensure_ascii=False)[:200])
    check("--remove は、Codex と Antigravity の登録も外す", load(codex) == {"hooks": {}} and load(gemini) == {}, r.stdout)

    with open(claude, "w") as f:
        f.write("{壊れた")
    r = run("--agent", "claude")
    with open(claude) as f:
        check("JSON として読めない設定ファイルは書き換えず、失敗で終わる", f.read() == "{壊れた" and r.returncode == 1, r.stderr)

    r = run("--agent", "cursor")
    check("知らない AI を指定したら止める", r.returncode != 0 and "cursor" in r.stderr)

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
