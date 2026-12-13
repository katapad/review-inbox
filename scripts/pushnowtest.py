"""ヘッダーに、通知まであと何秒かと「今すぐ送る」が出て、押すと待たずに通知が届くかを確認する。

使い方:
    uv run --with playwright python pushnowtest.py http://127.0.0.1:52050/ --root <demo のフォルダ> [--shot <画面写真の置き場所>]

デモの質問箱を別のキーでコピーし、通知のコマンドは届いた時刻をファイルに書くだけの偽物にする。終わったら、コピーと保存を消す。
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import uuid

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("base")
ap.add_argument("--root", required=True)
ap.add_argument("--shot")
args = ap.parse_args()
BASE = args.base.rstrip("/") + "/"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


KEY = f"pushnowtest-{uuid.uuid4().hex[:8]}"
COPY = os.path.join(args.root, f"{KEY}.html")
FEEDBACK = os.path.join(args.root, "_review", "feedback")
FAKE = os.path.join(FEEDBACK, f"{KEY}-fake.py")
GOT = os.path.join(FEEDBACK, f"{KEY}-got.txt")
NOTIFY = os.path.join(FEEDBACK, f"{KEY}.notify-demo.json")
with open(os.path.join(args.root, "inbox.html"), encoding="utf-8") as fp:
    page = re.sub(r'data-review-key="[^"]*"', f'data-review-key="{KEY}"', fp.read(), count=1)
# 急ぎのカードは待たずに送るので、待つ動きを見るために急ぎの印を外す
page = page.replace(" data-review-urgent", "")
with open(COPY, "w", encoding="utf-8") as fp:
    fp.write(page)
with open(FAKE, "w", encoding="utf-8") as fp:
    fp.write(f"import time\nopen({GOT!r}, 'a').write(str(time.time()) + '\\n')\n")
try:
    with open(NOTIFY, "w", encoding="utf-8") as fp:
        json.dump({"via": "command", "target": sys.executable, "owner": "demo", "key": KEY,
                   "commands": [[sys.executable, FAKE, "{message}"]]}, fp)
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1440, "height": 900}, color_scheme="dark")
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(BASE + f"{KEY}.html")
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        box = pg.locator(".rh-push").first
        check("答える前は、通知の残り秒数を出さない", not box.is_visible())
        pg.locator('[data-review-id="d-pin"] .rh-choice[data-choice="opt-B"]').click()
        clicked = time.time()
        pg.wait_for_function("() => { const b = document.querySelector('.rh-push'); return b && !b.hidden; }", timeout=8000)
        text = box.inner_text()
        check("答えると、ヘッダーに「通知まで N 秒」と「今すぐ送る」が出る",
              re.search(r"通知まで \d+ 秒", text) and "今すぐ送る" in text, text)
        if args.shot:
            pg.locator("[data-review-bar]").first.screenshot(path=args.shot)
        check("まだ通知は送っていない", not os.path.exists(GOT))
        box.locator(".rh-push-now").click()
        for _ in range(40):
            if os.path.exists(GOT):
                break
            time.sleep(0.1)
        got = os.path.exists(GOT)
        took = (float(open(GOT).read().split()[0]) - clicked) if got else None
        check("「今すぐ送る」を押すと、保存が止まる 10 秒を待たずに届く", got and took < 9, f"{took:.1f} 秒" if got else "届かない")
        # 通知を受けた担当がすぐ読みに来ても、保存が止まるのを待つ 10 秒のせいで空にならない
        read = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "inboxwatch.py"),
                               args.root, KEY, "--owner", "demo", "--once"], capture_output=True, text=True, timeout=20)
        check("通知のすぐあとに担当が読むと、その答えが出る",
              time.time() - clicked < 9 and "id=d-pin" in read.stdout, (read.stdout or read.stderr).strip()[:120])
        pg.wait_for_timeout(1200)
        check("送ったあとは、残り秒数を消す", not box.is_visible())
        check("画面のエラーが無い", not errors, str(errors[:2]))
        br.close()

    # 届かなかった答えは、登録し直すとすぐ送り直す（新しい答えを待たない）
    BAD = os.path.join(FEEDBACK, f"{KEY}-bad.py")
    with open(BAD, "w", encoding="utf-8") as fp:
        fp.write("import sys\nsys.stderr.write('terminal_handle_stale')\nsys.exit(1)\n")
    with open(NOTIFY, "w", encoding="utf-8") as fp:
        json.dump({"via": "command", "target": sys.executable, "owner": "demo", "key": KEY,
                   "commands": [[sys.executable, BAD, "{message}"]]}, fp)
    when = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    body = {"key": KEY, "items": [{"id": "d-quality", "持ち主": "demo", "判断": "聞きたい", "コメント": "q", "時刻": when}]}
    urllib.request.urlopen(urllib.request.Request(BASE + f"_review/api/feedback?key={KEY}", data=json.dumps(body).encode(),
                                                  method="PUT", headers={"Content-Type": "application/json"}), timeout=5)
    push = os.path.join(FEEDBACK, f"{KEY}.push-demo.json")
    for _ in range(100):
        if os.path.exists(push) and "lastError" in open(push, encoding="utf-8").read():
            break
        time.sleep(0.1)
    before = len(open(GOT).read().split()) if os.path.exists(GOT) else 0
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import notify
    notify.register(args.root, KEY, "demo", template=f"{sys.executable} {FAKE}")
    for _ in range(50):
        if os.path.exists(GOT) and len(open(GOT).read().split()) > before:
            break
        time.sleep(0.1)
    after = len(open(GOT).read().split()) if os.path.exists(GOT) else 0
    check("届かなかった答えは、登録し直すとすぐ送り直す", after > before, f"{before} → {after}")
    try:
        notify.register(args.root, KEY, "demo", template="orca orchestration send --to bot:こむぎ堂 --body {message}")
        refused = False
    except ValueError:
        refused = True
    check("ボットあてに orchestration send で登録しようとすると断る", refused)
    os.remove(BAD)

    # 通知の送信に成功しても、一定時間内に担当が読まなければ、帯で伝える
    when = time.strftime("%Y-%m-%dT%H:%M:%S.500Z", time.gmtime())
    body = {"key": KEY, "items": [{"id": "d-quality", "持ち主": "demo", "判断": "聞きたい", "コメント": "q2", "時刻": when}]}
    urllib.request.urlopen(urllib.request.Request(BASE + f"_review/api/feedback?key={KEY}", data=json.dumps(body).encode(),
                                                  method="PUT", headers={"Content-Type": "application/json"}), timeout=5)
    for _ in range(100):
        record = json.load(open(push, encoding="utf-8")) if os.path.exists(push) else {}
        if (record.get("items") or {}).get("d-quality") == when:
            break
        time.sleep(0.1)
    record["sentTimes"]["d-quality"] = time.time() - 3600  # 送ってから 1 時間たったことにする
    with open(push, "w", encoding="utf-8") as fp:
        json.dump(record, fp)
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1440, "height": 900}, color_scheme="dark")
        pg.goto(BASE + f"{KEY}.html")
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        try:
            pg.wait_for_function("() => /まだ読まれていない質問/.test(document.querySelector('.rh-unrouted')?.textContent || '')", timeout=8000)
        except Exception:  # noqa: BLE001
            pass
        text = pg.locator(".rh-unrouted").first.inner_text() if pg.locator(".rh-unrouted").count() else ""
        check("通知したのに読まれていない質問は、帯で伝える先のチャットを出す",
              "まだ読まれていない質問が 1 件" in text and "コピー" in text, text[:120])
        if args.shot:
            pg.locator("[data-review-bar]").first.screenshot(path=args.shot.replace(".png", "-unread.png"))
        br.close()
finally:
    for path in (COPY, FAKE, GOT, NOTIFY, *glob.glob(os.path.join(glob.escape(FEEDBACK), KEY + ".*"))):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
