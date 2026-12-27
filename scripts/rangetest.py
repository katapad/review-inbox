"""serve.py が、Range の付いた頼みにファイルの一部を返すかを確認する。

使い方:
    python3 rangetest.py

標準の SimpleHTTPRequestHandler は Range を無視して、毎回ファイルを丸ごと返す。Chrome は、途中だけを返せない
サーバーの動画をシークできず、カードの動画が再生と一時停止しかできなかった。
一時フォルダに 1000 バイトのファイルを置き、そこで serve.py を起動して確認する。デモのサーバーは使わない。
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SERVE = os.path.join(HERE, "..", "assets", "serve.py")
DATA = bytes(range(256)) * 3 + bytes(range(232))
results = []


def alive(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def get(url, rng=None, method="GET"):
    req = urllib.request.Request(url, method=method, headers={"Range": rng} if rng else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def check(name, ok, detail=""):
    results.append(ok)
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail and not ok else ""))


with tempfile.TemporaryDirectory() as tmp:
    os.makedirs(os.path.join(tmp, "_review"))
    with open(os.path.join(tmp, "clip.mp4"), "wb") as f:
        f.write(DATA)
    port = next(p for p in range(52320, 52350) if not alive(p))
    env = dict(os.environ, REVIEW_HUB_DESKTOP_NOTIFY="0", REVIEW_HUB_QUIET="1")
    proc = subprocess.Popen([sys.executable, SERVE, str(port), tmp, "127.0.0.1"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if alive(port):
                break
            time.sleep(0.1)
        url = f"http://127.0.0.1:{port}/clip.mp4"

        code, h, body = get(url, "bytes=100-199")
        check("範囲を頼むと、その 100 バイトだけを 206 で返す",
              code == 206 and body == DATA[100:200] and h.get("Content-Range") == "bytes 100-199/1000", f"{code} {h}")
        check("206 の返事に動画の種類と Accept-Ranges を付ける",
              h.get("Content-Type") == "video/mp4" and h.get("Accept-Ranges") == "bytes", str(h))

        code, h, body = get(url, "bytes=990-")
        check("終わりを省くと、ファイルの最後まで返す", code == 206 and body == DATA[990:], f"{code} {len(body)}")

        code, h, body = get(url, "bytes=-10")
        check("「bytes=-10」は終わりの 10 バイトを返す", code == 206 and body == DATA[-10:], f"{code} {len(body)}")

        code, h, body = get(url, "bytes=0-99999")
        check("ファイルより長い範囲は、ファイルの最後で止める",
              code == 206 and body == DATA and h.get("Content-Range") == "bytes 0-999/1000", f"{code} {h}")

        code, h, body = get(url, "bytes=5000-")
        check("ファイルの外の範囲は 416 で返す", code == 416 and h.get("Content-Range") == "bytes */1000", f"{code} {h}")

        code, h, body = get(url, "bytes=0-1,5-9")
        check("複数の範囲を頼まれたら、丸ごと 200 で返す", code == 200 and body == DATA, f"{code} {len(body)}")

        code, h, body = get(url)
        check("Range が無ければ、丸ごと 200 で返す", code == 200 and body == DATA, f"{code} {len(body)}")

        code, h, body = get(url, "bytes=100-199", method="HEAD")
        check("HEAD でも 206 と長さを返し、本文は送らない",
              code == 206 and h.get("Content-Length") == "100" and body == b"", f"{code} {h}")

        code, h, body = get(f"http://127.0.0.1:{port}/_review/feedback/x.json", "bytes=0-9")
        check("保存のフォルダは、Range を付けても読めない", code == 404, str(code))
    finally:
        proc.terminate()
        proc.wait(timeout=10)

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
