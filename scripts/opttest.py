"""聞きたいを待つ間の点と、reply.py --option での選択肢の書き換えを確かめる。

使い方:
    uv run --with playwright python opttest.py <配信の URL> --root <質問箱のフォルダ> [--page inbox.html] [--card d-pin]

ページを検証専用のキーで複製して使い、終わったら複製と保存を消す。カードは選択肢 A を持つ「決めること」型にする。
"""
import argparse, json, os, re, subprocess, sys
from playwright.sync_api import sync_playwright
ap = argparse.ArgumentParser(); ap.add_argument("url"); ap.add_argument("--root", required=True)
ap.add_argument("--page", default="inbox.html"); ap.add_argument("--card", default="d-pin")
A = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
REPLY = next(p for p in (os.path.join(HERE, "scripts", "reply.py"), os.path.join(HERE, "reply.py")) if os.path.exists(p))
ROOT = A.root; KEY = "opttest-" + str(os.getpid()); CARD = A.card
SHOT = os.path.join(".playwright-mcp", "screenshot", ""); os.makedirs(SHOT, exist_ok=True)
src = open(os.path.join(ROOT, A.page), encoding="utf-8").read()
PAGE = KEY + ".html"
m = re.search(r'data-review-id="' + re.escape(CARD) + r'"[^>]*data-review-owner="([^"]*)"', src); OWNER = m.group(1) if m else ""
open(os.path.join(ROOT, PAGE), "w", encoding="utf-8").write(re.sub(r'data-review-key="[^"]*"', f'data-review-key="{KEY}"', src, count=1))
BASE = A.url.rstrip("/") + "/"
ok = []
def check(name, cond): ok.append(cond); print(('OK ' if cond else 'NG ')+name)
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={'width':1280,'height':900})
    watching={'v':False}
    def status(route):
        resp=route.fetch(); doc=resp.json()
        if watching['v']:
            doc.setdefault('owners',{}).setdefault(OWNER,{})['watching']=True
        route.fulfill(response=resp, json=doc)
    pg.route('**/_review/api/status*', status)
    pg.goto(BASE + PAGE); pg.wait_for_timeout(1200)
    card=pg.locator('[data-review-id='+CARD+']')
    card.scroll_into_view_if_needed(); card.click(position={'x':20,'y':10})
    card.locator('.rh-ask-btn, [data-choice=ask], .rh-ask').first.click()
    pg.wait_for_timeout(300)
    send=card.locator('.rh-ask-send')
    if send.count(): send.first.click()
    pg.wait_for_timeout(1500)
    check('届く見込みが無いと点を出さない', card.locator('.rh-waiting').count()==0)
    check('文: 通知先が登録されていない', '通知先が登録されていない' in card.inner_text())
    watching['v']=True; pg.wait_for_timeout(3600)
    check('見ていると動く', card.locator('.rh-waiting').get_attribute('data-active')=='true')
    check('文: 答えを待っています', '答えを待っています' in card.inner_text())
    card.screenshot(path=SHOT+'optupd-waiting.png')
    subprocess.run([sys.executable,REPLY,ROOT,KEY,CARD,'A の文を変えました','--option','A=検証で書き換えた選択肢の文'],check=True)
    # 答えは数秒おきに読むので、光り始めるのを待つ（光るのは 2.6 秒だけ）
    pg.wait_for_selector('[data-review-id='+CARD+'] .rh-choice[data-choice=opt-A][data-flash]', state='attached', timeout=12000)
    btn=card.locator('.rh-choice[data-choice=opt-A]')
    check('選択肢の文が変わる', '検証で書き換えた' in btn.inner_text())
    check('変更の札', btn.get_attribute('data-updated') is not None)
    check('光っている', btn.get_attribute('data-flash') is not None)
    check('前の文が title に', (btn.get_attribute('title') or '').startswith('変更前: '))
    check('聞きたいが外れる', card.get_attribute('data-review-choice') is None)
    pg.wait_for_timeout(150); card.screenshot(path=SHOT+'optupd-flash.png')
    pg.wait_for_timeout(3000)
    check('光が止まる', btn.get_attribute('data-flash') is None)
    card.screenshot(path=SHOT+'optupd-after.png')
    pg.reload(); pg.wait_for_timeout(2500)
    btn=pg.locator('[data-review-id='+CARD+'] .rh-choice[data-choice=opt-A]')
    check('読み直しても変わったまま', '検証で書き換えた' in btn.inner_text() and btn.get_attribute('data-updated') is not None)
    check('読み直しでは光らない', btn.get_attribute('data-flash') is None)
    btn.click(); pg.wait_for_timeout(1500)
    fb=json.load(open(f'{ROOT}/_review/feedback/{KEY}.json'))
    items=fb.get('items',fb) if isinstance(fb,dict) else fb
    s=json.dumps(fb,ensure_ascii=False)
    check('保存の「選んだ」が新しい文', '検証で書き換えた' in s)
    pg.emulate_media(color_scheme='dark'); pg.wait_for_timeout(300)
    pg.locator('[data-review-id='+CARD+']').click(position={'x':20,'y':10}); pg.wait_for_timeout(300)
    pg.locator('[data-review-id='+CARD+']').screenshot(path=SHOT+'optupd-dark.png')
    b.close()
for f in (os.path.join(ROOT, PAGE), *[os.path.join(ROOT, '_review', 'feedback', n) for n in os.listdir(os.path.join(ROOT, '_review', 'feedback')) if n.startswith(KEY)]):
    try: os.remove(f)
    except OSError: pass
print(f'{sum(ok)} / {len(ok)} 通過'); sys.exit(0 if all(ok) else 1)
