"""answerhook.py が、会話の開始と依頼者の入力のときに未読の答えを会話に渡し、通知先を登録し直すかを確認する。

使い方:
    python3 answerhooktest.py

一時フォルダに質問箱を作り、hook に Claude Code と同じ形の JSON を渡す。本物の通知は送らない。
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "answerhook.py")
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def run(cwd, event, env):
    body = json.dumps({"hook_event_name": event, "session_id": "s1", "cwd": cwd})
    r = subprocess.run([sys.executable, HOOK], input=body, capture_output=True, text=True, timeout=30, env=env)
    return r.stdout


with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
    feedback = os.path.join(work, "_inbox", "_review", "feedback")
    os.makedirs(feedback)
    answers = os.path.join(feedback, "k1.json")

    def save(items):
        with open(answers, "w", encoding="utf-8") as f:
            json.dump({"key": "k1", "items": items}, f, ensure_ascii=False)
        os.utime(answers, (time.time() - 60, time.time() - 60))  # 保存が止まってから 10 秒より前にする

    item = {"id": "c1", "持ち主": "claude-s1", "判断": "進めて", "案": "試し", "時刻": "2026-12-09T00:00:01.000Z"}
    save([item, {"id": "c9", "持ち主": "claude-other", "判断": "OK", "時刻": "2026-12-09T00:00:01.000Z"}])
    # HOME を一時フォルダにして、手元の ~/.config/review-inbox/servers.json の質問箱を見ないようにする
    env = {"PATH": os.environ["PATH"], "HOME": home, "CLAUDE_CODE_SESSION_ID": "s1"}

    out = run(work, "SessionStart", env)
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""
    check("会話が始まると、未読の答えを会話に渡す", "id=c1" in ctx and "判断=進めて" in ctx, ctx[:120])
    check("ほかの持ち主の答えは渡さない", "c9" not in ctx)
    check("渡した答えは、もう一度は渡さない", run(work, "UserPromptSubmit", env).strip() == "")

    save([dict(item, 判断="待って", コメント="少し待って", 時刻="2026-12-09T00:00:02.000Z")])
    ctx = json.loads(run(work, "UserPromptSubmit", env) or "{}").get("hookSpecificOutput", {}).get("additionalContext", "")
    check("依頼者が何か打つと、そのあいだに変わった答えを渡す", "判断=待って" in ctx, ctx[:120])

    check("ほかのイベントでは何もしない", run(work, "Stop", env).strip() == "")
    no_session = {k: v for k, v in env.items() if k != "CLAUDE_CODE_SESSION_ID"}
    body = json.dumps({"hook_event_name": "SessionStart", "cwd": work})
    r = subprocess.run([sys.executable, HOOK], input=body, capture_output=True, text=True, timeout=30, env=no_session)
    check("会話の ID が無ければ何もしない", r.stdout.strip() == "" and r.returncode == 0)

    # 通知先がいまの場所と違えば、登録し直す。PC の再起動で、前のターミナルが無くなった場合
    notify_file = os.path.join(feedback, "k1.notify-claude-s1.json")
    with open(notify_file, "w") as f:
        json.dump({"via": "orca", "target": "term_old", "owner": "claude-s1", "key": "k1",
                   "commands": [["orca", "terminal", "send", "--terminal", "term_old", "--text", "{message}", "--enter"]]}, f)
    chat_env = dict(env, ORCA_AGENT_SESSION_ID="chat-new", ORCA_CLI_COMMAND="/usr/bin/false")
    run(work, "SessionStart", chat_env)
    with open(notify_file) as f:
        now = json.load(f)
    check("通知先が前の場所なら、いまの場所に登録し直す", now.get("via") == "chat" and now.get("target") == "orca_session_id:chat-new",
          f"{now.get('via')} {now.get('target')}")

    with open(notify_file, "w") as f:
        json.dump({"via": "bot", "target": "bot:こむぎ堂", "owner": "claude-s1", "key": "k1",
                   "commands": [["orca", "automations", "run", "a1"]]}, f, ensure_ascii=False)
    run(work, "SessionStart", chat_env)
    with open(notify_file, encoding="utf-8") as f:
        check("ボットの登録は書き換えない", json.load(f).get("via") == "bot")

    with open(answers, "w") as f:
        f.write("{壊れた")
    r = subprocess.run([sys.executable, HOOK], input=json.dumps({"hook_event_name": "SessionStart", "session_id": "s1", "cwd": work}),
                       capture_output=True, text=True, timeout=30, env=env)
    check("保存が壊れていても、会話を止めない", r.returncode == 0)

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
