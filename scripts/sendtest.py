"""知らせを送る関数が、立ち上げた場所が消えていても送れるかを確かめる（serve.py と notify.py の両方）。

使い方:
    python3 sendtest.py

serve.py を作業用のフォルダから立て、そのフォルダを消すと、送る道具（Orca など）が「今いる場所が分からない」で止まっていた。
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
results = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


serve = load("serve", os.path.join(HERE, "..", "assets", "serve.py"))
notify = load("notify", os.path.join(HERE, "notify.py"))
start = os.getcwd()
gone = tempfile.mkdtemp()
os.chdir(gone)
os.rmdir(gone)
try:
    target = {"commands": [["/bin/sh", "-c", "/bin/pwd -P"]]}
    for name, send in (("serve.py", serve._send), ("notify.py", notify.send)):
        error = send(target, "x")
        results.append(error is None)
        print(("OK  " if error is None else "NG  ") + f"{name}: 立ち上げた場所が消えていても送れる" + (f" — {error}" if error else ""))
finally:
    os.chdir(start)
# 登録した場所を基準に、相対の引数を読める（前から動いていた使い方を壊さない）
place = tempfile.mkdtemp()
with open(os.path.join(place, "marker.txt"), "w") as f:
    f.write("x")
try:
    target = {"cwd": place, "commands": [["/bin/cat", "marker.txt"]]}
    for name, send in (("serve.py", serve._send), ("notify.py", notify.send)):
        error = send(target, "x")
        results.append(error is None)
        print(("OK  " if error is None else "NG  ") + f"{name}: 登録した場所を基準に相対の引数を読める" + (f" — {error}" if error else ""))
finally:
    os.remove(os.path.join(place, "marker.txt"))
    os.rmdir(place)
# サーバーを起動したターミナルの変数を、通知のコマンドへ渡さない。渡すと Orca が送り主を起動した人と見なし、返事がそこへ届く
saved = dict(os.environ)
os.environ.update({"ORCA_TERMINAL_HANDLE": "term_starter", "TMUX_PANE": "%9", "CLAUDE_CODE_SESSION_ID": "s",
                   "CMUX_SURFACE_ID": "x", "ORCA_CLI_COMMAND": "orca"})
try:
    env = serve._send_env({"env": {"CMUX_SOCKET_PATH": "/tmp/cmux.sock"}})
    ok = (not {"ORCA_TERMINAL_HANDLE", "TMUX_PANE", "CLAUDE_CODE_SESSION_ID", "CMUX_SURFACE_ID"} & set(env)
          and env.get("CMUX_SOCKET_PATH") == "/tmp/cmux.sock" and env.get("ORCA_CLI_COMMAND") == "orca" and "PATH" in env)
    results.append(ok)
    print(("OK  " if ok else "NG  ") + "serve.py: 起動したターミナルの変数を外し、登録した変数と PATH は残す")
finally:
    os.environ.clear()
    os.environ.update(saved)
# Orca のボット: 自動実行を 1 つ作り、2 回目は作らずに指示文を直す。通知は automations run で送り主なしに送る
FAKE_ORCA = """#!{python}
import json, os, sys
a = sys.argv[1:]
calls = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calls.jsonl")
with open(calls, "a") as f:
    f.write(json.dumps({{"argv": a, "handle": os.environ.get("ORCA_TERMINAL_HANDLE")}}) + "\\n")
made = os.path.exists(calls + ".made")
def out(r): print(json.dumps({{"ok": True, "result": r}}))
if a[:2] == ["bot", "list"]: out({{"bots": [{{"id": "b1", "name": "こむぎ堂"}}]}})
elif a[:2] == ["automations", "list"]:
    out({{"automations": [{{"id": "auto-1", "name": "質問箱の答え k1 claude-x", "bot": {{"botId": "b1"}}}}] if made else []}})
elif a[:2] == ["automations", "create"]:
    open(calls + ".made", "w").close()
    out({{"automation": {{"id": "auto-1"}}}})
else: out({{}})
"""
saved = dict(os.environ)
with tempfile.TemporaryDirectory() as fake_dir, tempfile.TemporaryDirectory() as inbox:
    calls = os.path.join(fake_dir, "calls.jsonl")
    fake = os.path.join(fake_dir, "orca")
    with open(fake, "w") as f:
        f.write(FAKE_ORCA.format(python=sys.executable))
    os.chmod(fake, 0o755)
    os.makedirs(os.path.join(inbox, "_review", "feedback"))
    os.environ.update({"ORCA_CLI_COMMAND": fake, "ORCA_TERMINAL_HANDLE": "term_someone"})

    def log():
        with open(calls) as f:
            return [json.loads(line) for line in f]
    try:
        notify.register(inbox, "k1", "claude-x", via="bot", bot="こむぎ堂", chat="chat1")
        second = notify.register(inbox, "k1", "claude-x", via="bot", bot="こむぎ堂")
        made = [c["argv"] for c in log() if c["argv"][:2] == ["automations", "create"]]
        edited = [c["argv"] for c in log() if c["argv"][:2] == ["automations", "edit"]]
        ok = (len(made) == 1 and "chat:chat1" in made[0] and "false" in made[0] and "claude-x" in " ".join(made[0])
              and len(edited) == 1 and "claude-x" in " ".join(edited[0])
              and second["commands"] == [[fake, "automations", "run", "auto-1"]]
              and second["label"] == "こむぎ堂" and second["target"] == "bot:こむぎ堂")
        results.append(ok)
        print(("OK  " if ok else "NG  ") + "notify.py: ボットは自動実行を 1 つ作り、登録し直すと指示文だけ直す")
        error = serve._send(second, "x")
        last = log()[-1]
        ok = error is None and last["argv"] == ["automations", "run", "auto-1"] and last["handle"] is None
        results.append(ok)
        print(("OK  " if ok else "NG  ") + "serve.py: ボットへは automations run で、ターミナルの変数なしに送る" + (f" — {error}" if error else ""))
        error = notify.send(second, "x")
        ok = error is None and log()[-1]["handle"] is None
        results.append(ok)
        print(("OK  " if ok else "NG  ") + "notify.py: 試しの通知も、実行したターミナルの変数を外して送る")
        try:
            notify.register(inbox, "k1", "claude-z", via="bot")
            ok = False
        except ValueError:
            ok = True
        results.append(ok)
        print(("OK  " if ok else "NG  ") + "notify.py: --via bot は --bot が無ければ断る")
    finally:
        os.environ.clear()
        os.environ.update(saved)
# Orca のチャットで動くエージェント（ターミナルが無い）は、orca agent send でセッション ID に送る
chat = notify.detect("auto", {"ORCA_AGENT_SESSION_ID": "s-1", "ORCA_CLI_COMMAND": sys.executable})
both = notify.detect("auto", {"ORCA_AGENT_SESSION_ID": "s-1", "ORCA_TERMINAL_HANDLE": "term_1", "ORCA_CLI_COMMAND": sys.executable})
ok = (chat["via"] == "chat" and chat["commands"][0][1:] == ["agent", "send", "orca_session_id:s-1", "{message}"]
      and both["via"] == "orca")
results.append(ok)
print(("OK  " if ok else "NG  ") + "notify.py: Orca のチャットは agent send で送り、ターミナルがあればターミナルを先に使う")
# Orca の作業者などのチャットは、ターミナルではない structworker_… の handle も持つ。terminal send はエラーになる
worker = notify.detect("auto", {"ORCA_AGENT_SESSION_ID": "s-2", "ORCA_TERMINAL_HANDLE": "structworker_abc",
                                "ORCA_STRUCTURED_SESSION": "1", "ORCA_CLI_COMMAND": sys.executable})
ok = worker["via"] == "chat" and worker["target"] == "orca_session_id:s-2"
results.append(ok)
print(("OK  " if ok else "NG  ") + "notify.py: Orca の作業者のチャットには、ターミナルではなくチャットとして送る")
print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
