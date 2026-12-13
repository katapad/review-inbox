"""keepalive.py の check が、止まった質問箱を立ち上げ直し、消えた質問箱を外し、試験の質問箱を見張らないかを確かめる。

使い方: python3 keepalivetest.py

見張りの一覧は一時ファイルに替える（REVIEW_HUB_KEEPALIVE_LIST）。launchd には触らない。ポートは 52290〜。
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def alive(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end and not pred():
        time.sleep(0.1)
    return pred()


TMP = Path(tempfile.mkdtemp(prefix="keepalivetest-"))
LIST = TMP / "servers.json"
ROOT = TMP / "inbox"
(ROOT / "_review").mkdir(parents=True)
shutil.copy(HERE.parent / "assets" / "serve.py", ROOT / "_review" / "serve.py")
(ROOT / "index.html").write_text('<html data-review-key="k"></html>')
port = next(p for p in range(52290, 52320) if not alive(p))
env = dict(os.environ, REVIEW_HUB_KEEPALIVE_LIST=str(LIST), REVIEW_HUB_DESKTOP_NOTIFY="0")


def run(*args):
    return subprocess.run([sys.executable, str(HERE / "keepalive.py"), *args], env=env, capture_output=True, text=True)


def pid_on(port):
    out = subprocess.run(["lsof", "-tiTCP:%d" % port, "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


try:
    LIST.write_text(json.dumps([{"root": str(ROOT.resolve()), "port": port, "cwd": str(ROOT), "host": "127.0.0.1",
                                 "env": {"REVIEW_HUB_ALLOW_LAN": "1"}}]))
    run("check")
    check("一覧にあって止まっている質問箱を立ち上げる", wait(lambda: alive(port)))
    info = json.loads((ROOT / "_review" / "serve.json").read_text()) if wait(lambda: (ROOT / "_review" / "serve.json").exists()) else {}
    check("立てたときの設定を引き継ぐ", info.get("env", {}).get("REVIEW_HUB_ALLOW_LAN") == "1", str(info))
    first = pid_on(port)
    run("check")
    check("動いているものは立ち上げ直さない", pid_on(port) == first)
    os.kill(first, signal.SIGTERM)
    wait(lambda: not alive(port))
    run("check")
    check("止まったら立ち上げ直す", wait(lambda: alive(port)) and pid_on(port) != first)
    roots = [r["root"] for r in json.loads(LIST.read_text())]
    # 一覧に手で入れた ROOT のほかは、この PC で動いている本物の質問箱だけが足される。デモ（~/.cache）と一時フォルダは足さない
    check("デモと一時フォルダで動いている質問箱は一覧に足さない",
          not any(r != str(ROOT.resolve()) and (r.startswith(os.path.realpath(tempfile.gettempdir())) or "/.cache/" in r) for r in roots), str(roots))
    r = run("remove", str(ROOT))
    check("外すと一覧から消え、サーバーも止める",
          str(ROOT.resolve()) not in [x["root"] for x in json.loads(LIST.read_text())] and wait(lambda: not alive(port)), r.stdout)
    other = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait(lambda: alive(port))
        LIST.write_text(json.dumps([{"root": str(ROOT.resolve()), "port": port, "cwd": str(ROOT)}]))
        r = run("check")
        check("ポートをほかのものが使っていれば、立てずに記録に残す", "ほかのものが使っている" in r.stdout and pid_on(port) == other.pid, r.stdout)
    finally:
        other.terminate()
        other.wait(5)
    LIST.write_text(json.dumps([{"root": str(TMP / "gone"), "port": port}]))
    run("check")
    check("フォルダが消えた質問箱は一覧から外し、立ち上げない",
          str(TMP / "gone") not in [x["root"] for x in json.loads(LIST.read_text())] and not alive(port))
finally:
    p = pid_on(port)
    if p:
        os.kill(p, signal.SIGTERM)
    shutil.rmtree(TMP, ignore_errors=True)
print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
