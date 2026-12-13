"""答えが担当のセッションに届かないページで、帯にそう出るかを確かめる。

使い方:
    uv run --with playwright python routetest.py http://127.0.0.1:52050/ --root <demo のフォルダ>

デモの質問箱（inbox.html）は全部のカードに持ち主 demo があり、知らせ先も登録してある。
案の一覧（index.html）は持ち主の無いカードだけなので、届かない。入力はしない。
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("base")
ap.add_argument("--root", required=True)
ap.add_argument("--shot", help="届かなかったときの帯の画面写真の置き場所")
args = ap.parse_args()
BASE = args.base.rstrip("/") + "/"
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def note(pg, page):
    pg.goto(BASE + page)
    pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
    pg.wait_for_function("() => !!document.querySelector('.rh-unrouted')")
    pg.wait_for_timeout(3500)  # 担当の様子を 1 回読み終えるまで
    n = pg.locator(".rh-unrouted")
    return n.is_visible(), n.text_content() or ""


with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    shown, text = note(pg, "inbox.html")
    check("持ち主が全員登録済みのページでは、届かない注意が出ない", not shown, text)
    shown, text = note(pg, "index.html")
    check("持ち主の無いページでは、帯に「通知先が登録されていません」と出る", shown and "通知先が登録されていません" in text and "質問箱を見て" in text and "コピー" in text, text)
    check("画面のエラーが無い", not errors, str(errors[:2]))
    br.close()


# 送ったのに届かなかったとき: 帯に、件数・理由・伝える先のチャットが出る。デモの質問箱を別のキーで写して使い、最後に消す
STAMP = uuid.uuid4().hex[:8]
KEY = f"routetest-{STAMP}"
COPY = os.path.join(args.root, f"{KEY}.html")
FEEDBACK = os.path.join(args.root, "_review", "feedback")
FAKE = os.path.join(FEEDBACK, f"{KEY}-fake.py")
with open(os.path.join(args.root, "inbox.html"), encoding="utf-8") as fp:
    page = re.sub(r'data-review-key="[^"]*"', f'data-review-key="{KEY}"', fp.read(), count=1)
with open(COPY, "w", encoding="utf-8") as fp:
    fp.write(page)
with open(FAKE, "w", encoding="utf-8") as fp:
    fp.write("import sys\nsys.stderr.write('terminal_handle_stale Terminal prompt request ID: x')\nsys.exit(1)\n")
NOTIFY = os.path.join(FEEDBACK, f"{KEY}.notify-demo.json")
try:
    with open(NOTIFY, "w", encoding="utf-8") as fp:
        json.dump({"via": "orca", "target": "term_x", "label": "質問箱の確認", "owner": "demo", "key": KEY,
                   "commands": [[sys.executable, FAKE, "{message}"]]}, fp)
    when = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    body = {"key": KEY, "まだ答えていない": {"demo": 3},
            "items": [{"id": "d-quality", "持ち主": "demo", "判断": "聞きたい", "コメント": "q", "時刻": when}]}
    req = urllib.request.Request(BASE + f"_review/api/feedback?key={KEY}", data=json.dumps(body).encode(), method="PUT",
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=5)
    push = os.path.join(FEEDBACK, f"{KEY}.push-demo.json")
    for _ in range(100):
        if os.path.exists(push) and "lastError" in open(push, encoding="utf-8").read():
            break
        time.sleep(0.1)
    with open(push, encoding="utf-8") as fp:
        rec = json.load(fp)
    check("端末がもう無いときは、送り直さない", "retryAt" not in rec, json.dumps(rec, ensure_ascii=False)[:160])
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 390, "height": 844})
        shown, text = note(pg, f"{KEY}.html")
        check("届かなかったとき、帯に件数・理由・伝える先が出る",
              shown and "届いていない質問が 1 件あります" in text and "ターミナルが閉じています" in text
              and "質問箱の確認" in text and "コピー" in text and "送り直します" not in text, text)
        card = pg.locator('[data-review-id="d-quality"] .rh-answer').text_content() or ""
        check("カードにも、理由と伝える先が出る", "ターミナルが閉じています" in card and "「質問箱の確認」のチャット" in card, card)
        if args.shot:
            pg.screenshot(path=args.shot)
            # 広い画面のダークでも、帯だけを撮る
            wide = br.new_page(viewport={"width": 1000, "height": 700}, color_scheme="dark")
            note(wide, f"{KEY}.html")
            wide.locator("[data-review-bar]").first.screenshot(path=re.sub(r"(\.png)?$", "-wide.png", args.shot, count=1))
        br.close()
finally:
    for path in (COPY, FAKE, NOTIFY, *glob.glob(os.path.join(glob.escape(FEEDBACK), KEY + ".*"))):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


# localhost で開いたページは、同じパスの 127.0.0.1 へ移る。API は移さない
class NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


port = urllib.parse.urlsplit(BASE).port
opener = urllib.request.build_opener(NoFollow)
try:
    opener.open(f"http://localhost:{port}/inbox.html?x=1", timeout=5)
    moved = None
except urllib.error.HTTPError as e:
    moved = (e.code, e.headers.get("Location"))
check("localhost で開くと 127.0.0.1 の同じパスへ移る", moved == (308, f"http://127.0.0.1:{port}/inbox.html?x=1"), str(moved))
code = opener.open(f"http://localhost:{port}/_review/api/ping", timeout=5).status
check("localhost からの API は移さない", code == 200, str(code))


def cardcheck(page):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "cardcheck.py"), os.path.join(args.root, page)],
                          capture_output=True, text=True)


r = cardcheck("inbox.html")
check("cardcheck: 登録済みのページは届け先の NG が無い", "NG 届け先" not in r.stdout, r.stdout.strip()[-200:])
r = cardcheck("index.html")
check("cardcheck: 持ち主の無いカードを NG にする", r.returncode == 1 and "持ち主（data-review-owner）が無いカード" in r.stdout, r.stdout.strip()[-200:])

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
