"""送れなかった知らせを、時間をおいて送り直すかを確かめる。

使い方:
    python3 retrytest.py

自分で一時フォルダに serve.py を立てる（ポート 52230〜）。送り直しの間隔は REVIEW_HUB_PUSH_RETRY で短くする。
知らせ先は、決めた回数だけ失敗してから成功する偽のコマンド。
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

HERE = Path(__file__).resolve().parent
SERVE = HERE.parent / "assets" / "serve.py"
KEY = "retrytest"
OWNER = "retry-owner"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def free_port():
    for port in range(52230, 52260):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)):
                return port
    raise SystemExit("空いているポートがありません")


ROOT = Path(tempfile.mkdtemp(prefix="retrytest-"))
FEEDBACK = ROOT / "_review" / "feedback"
FEEDBACK.mkdir(parents=True)
shutil.copy(SERVE, ROOT / "_review" / "serve.py")
LOG = ROOT / "sent.log"
COUNT = ROOT / "fails-left"
FAKE = ROOT / "fake.py"
BLOCKED = ROOT / "blocked"  # あれば、偽のコマンドは「担当のチャットが確認で止まっている」と言って失敗する
FAKE.write_text(f"""import sys
from pathlib import Path
left = Path({str(COUNT)!r})
n = int(left.read_text() or 0) if left.exists() else 0
with open({str(LOG)!r}, "a") as f:
    f.write(("fail" if n > 0 else "ok") + "\\n")
if n > 0:
    left.write_text(str(n - 1))
    if Path({str(BLOCKED)!r}).exists():
        print("agent_prompt_blocked The agent is showing a permission or trust prompt", file=sys.stderr)
    sys.exit(7)
""")
(FEEDBACK / f"{KEY}.notify-{OWNER}.json").write_text(json.dumps(
    {"owner": OWNER, "key": KEY, "via": "command", "commands": [[sys.executable, str(FAKE), "{message}"]]}))
PORT = free_port()
server = None


def start(retry, **extra):
    global server
    env = dict(os.environ, REVIEW_HUB_PUSH_RETRY=retry, REVIEW_HUB_PUSH_DELAY="0.2", **extra)
    server = subprocess.Popen([sys.executable, str(ROOT / "_review" / "serve.py"), str(PORT), str(ROOT)],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/_review/api/ping", timeout=1)
            return
        except OSError:
            time.sleep(0.1)
    raise SystemExit("serve.py が立ちません")


def stop():
    server.terminate()
    server.wait(5)


def put(rid, choice, left, prefix=""):
    body = {"page": "t", "key": KEY, "updated": "", "まだ答えていない": {OWNER: left},
            "items": [{"id": rid, "持ち主": OWNER, "判断": choice, "コメント": "q", "時刻": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()) + rid}]}
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{prefix}/_review/api/feedback?key={KEY}", data=json.dumps(body).encode(),
                                 method="PUT", headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=5)


def ask(rid):
    """聞きたいは、全部答えるのを待たずにすぐ送られる"""
    put(rid, "聞きたい", 1)


def sent():
    return LOG.read_text().split() if LOG.exists() else []


def record():
    path = FEEDBACK / f"{KEY}.push-{OWNER}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def status():
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/_review/api/status?key={KEY}", timeout=5) as r:
        return json.load(r)["owners"].get(OWNER, {})


def wait_for(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


try:
    # 1) 2 回失敗してから届く
    COUNT.write_text("2")
    start("1,1,1")
    ask("a1")
    # 記録は、偽のコマンドが終わったあとに書かれる。ログの行ではなく記録を待つ
    wait_for(lambda: record().get("failures") == 1)
    r = record()
    check("1 回目に送れないと、送り直しの時刻を残す", "retryAt" in r and r.get("failures") == 1, str(r.get("failures")))
    check("送り直しを待っている間、ページに送り直すと伝える", status().get("retrying") is True and "a1" in status().get("failed", {}))
    check("時間をおいて送り直し、届いたら止める", wait_for(lambda: sent() == ["fail", "fail", "ok"] and "a1" in record().get("items", {})), str(sent()))
    r = record()
    check("届いたら「通知しました」になり、送り直しの印が消える",
          "a1" in r.get("items", {}) and "retryAt" not in r and r.get("failures") == 0 and not status().get("failed"), json.dumps(r)[:200])
    time.sleep(1.5)
    check("届いたあとは送らない", sent() == ["fail", "fail", "ok"], str(sent()))

    # 2) ずっと失敗するときは、決めた回数であきらめる
    LOG.unlink()
    COUNT.write_text("99")
    ask("a2")
    check("決めた回数（最初の 1 回＋送り直し 3 回）であきらめる", wait_for(lambda: len(sent()) == 4, 8) and (time.sleep(1.5) or len(sent()) == 4), str(sent()))
    r = record()
    check("あきらめたら送り直しの印を消し、ページは「チャットで伝えて」に戻る",
          "retryAt" not in r and status().get("retrying") is False and "a2" in status().get("failed", {}), json.dumps(r)[:200])
    LOG.unlink()
    COUNT.write_text("1")
    ask("a2b")
    check("あきらめたあとでも、新しい答えでは数え直して送り直す", wait_for(lambda: sent() == ["fail", "ok"], 6), str(sent()))
    stop()

    # 3) 立て直しても、送り直しを続ける
    LOG.unlink()
    COUNT.write_text("1")
    start("60")
    ask("a3")
    wait_for(lambda: "a3" in record().get("tried", {}) and "retryAt" in record())
    stop()
    r = record()
    r["retryAt"] = time.time()  # 60 秒待たずに、時刻が来たことにする
    (FEEDBACK / f"{KEY}.push-{OWNER}.json").write_text(json.dumps(r))
    start("60")
    check("サーバーを立て直しても、待っていた知らせを送り直す", wait_for(lambda: sent() == ["fail", "ok"] and "a3" in record().get("items", {}), 10), str(sent()))
    stop()

    # 4) 届かなかった答えの送り直しが、続けて答えている間の保留（保存が止まるのを待つ）と重なっても、保留が明けたら送る
    LOG.unlink()
    COUNT.write_text("1")
    start("1", REVIEW_HUB_PUSH_SETTLE="3")
    put("b1", "OK", 0)
    wait_for(lambda: "b1" in record().get("tried", {}) and "retryAt" in record())
    put("b2", "OK", 1)  # 続けて答えた。送り直しの時刻が来ても、保存が止まるまで保留される
    time.sleep(1.5)
    check("続けて答えている間は、届かなかった答えも保留する", sent() == ["fail"] and "retryAt" in record(), str(sent()))
    check("保存が止まったら、担当のカードが残っていても、届かなかった答えも一緒に送る",
          wait_for(lambda: sent() == ["fail", "ok"] and {"b1", "b2"} <= set(record().get("items", {})), 6), str(sent()))
    stop()

    # 5) 前の送り直しの回数が残っていても、新しい答えの送信は 1 回目から数える
    LOG.unlink()
    COUNT.write_text("1")
    r = record()
    r.update({"failures": 5, "retryAt": time.time() - 1, "tried": {**r.get("tried", {}), "old": "x"}})
    (FEEDBACK / f"{KEY}.push-{OWNER}.json").write_text(json.dumps(r))
    start("60,60")
    ask("c1")
    wait_for(lambda: "c1" in record().get("tried", {}))
    r = record()
    check("新しい答えで失敗したら、送り直しの回数は 1 回目から", r.get("failures") == 1 and "retryAt" in r, json.dumps(r)[:160])
    stop()

    # 6b) 担当のチャットが許可の確認で止まっているときは、決めた回数を過ぎても送り直し続ける
    LOG.unlink()
    BLOCKED.touch()
    COUNT.write_text("6")
    start("0.3,0.3", REVIEW_HUB_PUSH_PROMPT_RETRY="0.5")
    ask("p1")
    check("確認で止まっているあいだは、送り直しの回数を過ぎても続け、答えれば届く",
          wait_for(lambda: sent() == ["fail"] * 6 + ["ok"], 12), str(sent()))
    check("確認で止まっていたことは、理由 prompt として伝わる", "agent_prompt_blocked" in str(record().get("lastError")))
    BLOCKED.unlink()
    stop()

    # 6) 深い場所の質問箱でも、立て直したあとに送り直す
    LOG.unlink()
    COUNT.write_text("1")
    deep = ROOT / "a" / "b" / "c" / "_review" / "feedback"
    deep.mkdir(parents=True)
    shutil.copy(FEEDBACK / f"{KEY}.notify-{OWNER}.json", deep)
    start("60")
    put("d1", "聞きたい", 1, "/a/b/c")
    path = deep / f"{KEY}.push-{OWNER}.json"
    wait_for(lambda: path.exists() and "retryAt" in json.loads(path.read_text()))
    stop()
    r = json.loads(path.read_text())
    r["retryAt"] = time.time()
    path.write_text(json.dumps(r))
    start("60")
    # 記録が書かれる前に止めると、次に起動したサーバーがもう一度送る
    check("3 階層下の質問箱も、立て直したあとに送り直す",
          wait_for(lambda: sent() == ["fail", "ok"] and "d1" in json.loads(path.read_text()).get("items", {}), 10), str(sent()))
    stop()

    # 7) 答えを保存してから送るまでの待機中にサーバーが止まっても、起動し直したら送る
    LOG.unlink(missing_ok=True)
    COUNT.write_text("0")
    start("60", REVIEW_HUB_PUSH_SETTLE="30")
    put("h1", "OK", 0)
    time.sleep(0.8)
    stop()
    check("待機中は、まだ送っていない", sent() == [], str(sent()))
    start("60", REVIEW_HUB_PUSH_SETTLE="0")
    check("待機中にサーバーが止まっても、起動し直したら答えを送る",
          wait_for(lambda: sent() == ["ok"] and "h1" in record().get("items", {}), 10), str(sent()))
    stop()

    # 8) 通知先を登録する前に答えた分も、登録したら送る
    LOG.unlink(missing_ok=True)
    COUNT.write_text("0")
    registration = FEEDBACK / f"{KEY}.notify-{OWNER}.json"
    saved_registration = registration.read_text()
    registration.unlink()
    start("60", REVIEW_HUB_PUSH_SETTLE="0")
    put("r1", "OK", 0)
    time.sleep(1.0)
    check("登録が無いあいだは送らない", sent() == [], str(sent()))
    sys.path.insert(0, str(HERE))
    import notify
    notify.register(str(ROOT), KEY, OWNER, template=f"{sys.executable} {FAKE}")
    check("登録する前に答えた分も、登録したらすぐ送る",
          wait_for(lambda: sent() == ["ok"] and "r1" in record().get("items", {}), 6), str(sent()))
    stop()

    # 9) notify.py からサーバーへの確認のリクエストが届かなくても、1 分ごとの確認で送る
    LOG.unlink(missing_ok=True)
    registration.unlink()
    start("60", REVIEW_HUB_PUSH_SETTLE="0", REVIEW_HUB_PUSH_SWEEP="1")
    put("s1", "OK", 0)
    time.sleep(1.0)
    # notify.py を通さずに登録のファイルだけを置く。サーバーへ確認のリクエストは送らない
    registration.write_text(saved_registration)
    check("notify.py からの確認のリクエストが無くても、1 分ごとの確認で送る",
          wait_for(lambda: sent() == ["ok"] and "s1" in record().get("items", {}), 6), str(sent()))
    time.sleep(2.5)
    check("確認を繰り返しても、送った答えは二度送らない", sent() == ["ok"], str(sent()))
    stop()

    # 10) 通知の送信に成功しても、一定時間内に担当が読まなければ、ページの帯と Mac の通知で依頼者に伝える
    LOG.unlink(missing_ok=True)
    ALERTS = ROOT / "alerts.log"
    NOTIFIER = ROOT / "notifier.py"
    NOTIFIER.write_text(f"import sys\nopen({str(ALERTS)!r}, 'a').write(' '.join(sys.argv[1:5]) + '\\n')\n")
    NOTIFIER.chmod(0o755)
    NOTIFIER.write_text(f"#!{sys.executable}\n" + NOTIFIER.read_text())
    start("60", REVIEW_HUB_PUSH_SETTLE="0", REVIEW_HUB_PUSH_SWEEP="1", REVIEW_HUB_READ_DEADLINE="1.5",
          REVIEW_HUB_DESKTOP_NOTIFY="1", REVIEW_HUB_NOTIFIER=str(NOTIFIER))
    # ここまでのテストの答えは、担当が読んだことにする
    read_all = [sys.executable, str(HERE / "inboxwatch.py"), str(ROOT), KEY, "--owner", OWNER, "--once"]
    subprocess.run(read_all, capture_output=True, timeout=20)
    # 6) の 3 階層下の質問箱も、同じ持ち主で登録してある
    subprocess.run(read_all[:2] + [str(ROOT / "a" / "b" / "c")] + read_all[3:], capture_output=True, timeout=20)
    put("u1", "OK", 0)
    wait_for(lambda: "u1" in record().get("items", {}), 5)
    check("送った直後は、読まれていない扱いにしない", "u1" not in status().get("unread", {}), json.dumps(status().get("unread")))
    check("一定時間内に読まれなければ、status API が読まれていない答えとして返す",
          wait_for(lambda: "u1" in status().get("unread", {}), 5), json.dumps(status().get("unread")))
    alerts = lambda: ALERTS.read_text().splitlines() if ALERTS.exists() else []  # noqa: E731
    check("Mac の通知で、読まれていないことを伝える",
          wait_for(lambda: len(alerts()) == 1 and "担当のエージェントが答え 1 件をまだ読んでいません" in alerts()[0], 5), str(alerts()))
    time.sleep(2.5)
    check("同じ答えでは、Mac の通知を 2 回出さない", len(alerts()) == 1, str(alerts()))
    subprocess.run(read_all, capture_output=True, timeout=20)
    check("担当が読んだら、読まれていない扱いを消す", "u1" not in status().get("unread", {}), json.dumps(status().get("unread")))
finally:
    if server and server.poll() is None:
        stop()
    shutil.rmtree(ROOT, ignore_errors=True)

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
