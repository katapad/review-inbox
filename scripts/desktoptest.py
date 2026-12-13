"""カードが増えたときの Mac の通知（serve.py の見張り）を確かめる。

使い方: python3 desktoptest.py

自分で一時フォルダに serve.py を立てる（ポート 52260〜）。通知の道具は、受けた引数を書き残す偽のコマンドに替える。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SERVE = Path(__file__).resolve().parent.parent / "assets" / "serve.py"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def card(rid, title, extra=""):
    return f'<article class="rh-card" data-review-id="{rid}" data-review-kind="decide" {extra}><h3>{title}</h3></article>\n'


ROOT = Path(tempfile.mkdtemp(prefix="desktoptest-"))
(ROOT / "_review").mkdir()
shutil.copy(SERVE, ROOT / "_review" / "serve.py")
LOG = ROOT / "calls.jsonl"
FAKE = ROOT / "fake.py"
FAKE.write_text(f"#!{sys.executable}\nimport json, sys\nopen({str(LOG)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
FAKE.chmod(0o755)
PAGE = ROOT / "index.html"
HEAD = '<html data-review-key="k" data-review-project="試しの案件"><body>\n<section>\n'
TAIL = '</section>\n<details data-review-past>\n' + card("old-past", "過去の案") + "</details>\n</body></html>\n"
PAGE.write_text(HEAD + card("first", "前からあるカード") + TAIL, encoding="utf-8")
port = next(p for p in range(52260, 52290) if socket.socket().connect_ex(("127.0.0.1", p)))
env = dict(os.environ, REVIEW_HUB_NOTIFIER=str(FAKE), REVIEW_HUB_WATCH_EVERY="0.2", REVIEW_HUB_NEW_SETTLE="0.8")


def start():
    proc = subprocess.Popen([sys.executable, str(ROOT / "_review" / "serve.py"), str(port), str(ROOT), "127.0.0.1"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/_review/api/ping", timeout=1)
            return proc
        except OSError:
            time.sleep(0.1)
    raise SystemExit("serve.py が立ちません")


def calls():
    return [json.loads(l) for l in LOG.read_text().splitlines()] if LOG.exists() else []


def arg(call, flag):
    return call[call.index(flag) + 1] if flag in call else None


server = start()
try:
    time.sleep(1.5)
    check("立ち上げたときにあったカードでは通知しない", calls() == [], str(calls()))
    # 続けて足す。報告だけ・過去の案は数えない。急ぎが 1 枚ある
    PAGE.write_text(HEAD + card("first", "前からあるカード") + card("n1", "新しいカード 1") + TAIL, encoding="utf-8")
    time.sleep(0.4)
    PAGE.write_text(HEAD + card("first", "前からあるカード") + card("n1", "新しいカード 1") + card("n2", "急ぎのカード", "data-review-urgent")
                    + '<article class="rh-card" data-review-id="r1" data-review-kind="report"><h3>報告</h3></article>\n'
                    + TAIL.replace("</details>", card("p1", "過去へ足した案") + "</details>"), encoding="utf-8")
    time.sleep(2.0)
    c = calls()
    check("増え終わってから 1 回だけ通知する", len(c) == 1, str(c))
    if c:
        check("題は案件名と増えた数", arg(c[0], "-title") == "試しの案件｜質問箱にカードが 2 件増えました", arg(c[0], "-title"))
        check("本文は最初のカードの題と、ほかの件数", arg(c[0], "-message") == "新しいカード 1、ほか 1 件", arg(c[0], "-message"))
        check("急ぎのカードがあれば音を鳴らす", arg(c[0], "-sound") == "Glass")
        check("押すとそのページのタブを前に出す", "--open-tab" in (arg(c[0], "-execute") or "") and f"http://127.0.0.1:{port}/" in arg(c[0], "-execute"),
              arg(c[0], "-execute"))
    PAGE.write_text(PAGE.read_text(encoding="utf-8").replace("<section>\n", "<section>\n" + card("n3", "ふつうのカード")), encoding="utf-8")
    time.sleep(2.0)
    c = calls()
    check("急ぎでなければ音を鳴らさない", len(c) == 2 and arg(c[1], "-sound") is None and arg(c[1], "-title").endswith("1 件増えました"), str(c[1:]))
    server.terminate()
    server.wait(5)
    server = start()
    time.sleep(1.5)
    check("立て直しても、前からあるカードでは通知しない", len(calls()) == 2, str(calls()[2:]))
    before = PAGE.read_text(encoding="utf-8")
    PAGE.write_text(before.replace("<section>\n", "<section>\n" + card("n4", "すぐ取り消すカード")), encoding="utf-8")
    time.sleep(0.4)
    PAGE.write_text(before, encoding="utf-8")
    time.sleep(2.0)
    check("待っているあいだに取り消したカードでは通知しない", len(calls()) == 2, str(calls()[2:]))
    (ROOT / "new#1.html").write_text('<html data-review-key="k2" data-review-project="あとの案件"><body>' + card("m1", "あとで作ったページのカード")
                                   + "</body></html>", encoding="utf-8")
    time.sleep(2.0)
    c = calls()
    check("立ち上げたあとに作ったページのカードも通知する", len(c) == 3 and arg(c[2], "-title") == "あとの案件｜質問箱にカードが 1 件増えました"
          and "/new%231.html" in (arg(c[2], "-execute") or ""), str(c[2:]))
    sys.path.insert(0, str(SERVE.parent))
    from serve import _local_url
    check("決まった住所だけで待ち受けるなら、通知もその住所で開く",
          _local_url("100.64.1.2", 5) == "http://100.64.1.2:5/" and _local_url("0.0.0.0", 5) == "http://127.0.0.1:5/" and _local_url("fd7a::1", 5) == "http://[fd7a::1]:5/")
finally:
    server.terminate()
    server.wait(5)
    shutil.rmtree(ROOT, ignore_errors=True)
print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
