"""答えたときのお祝い（紙吹雪と紙テープ）を確かめる。質問箱のカードを全部答えるので、demo.py で立てたデモに使う。

使い方:
    uv run --with playwright python partytest.py http://127.0.0.1:52050/inbox.html
"""
import os, sys
from playwright.sync_api import sync_playwright
URL = sys.argv[1]
S = os.path.join(".playwright-mcp", "screenshot", ""); os.makedirs(S, exist_ok=True)
ink="""() => { const c=document.querySelector('.rh-confetti'); if(!c) return -1; const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=3;i<d.length;i+=40) if(d[i]) n++; return n; }"""
errs=[]
def answer_all(pg, shots):
    ids=pg.eval_on_selector_all('[data-review-id]','ns=>ns.filter(n=>n.dataset.reviewKind!=="report").map(n=>n.dataset.reviewId)')
    for i,id in enumerate(ids):
        c=pg.locator(f'[data-review-id="{id}"]'); c.scroll_into_view_if_needed()
        btn=c.locator('.rh-choice').first
        btn.click()
        if c.get_attribute('data-review-kind')=='approve': pg.wait_for_timeout(200); btn.click()
        pg.wait_for_timeout(250)
        if shots and i==0: pg.screenshot(path=S+'party-small.png'); print(' small ink', pg.evaluate(ink))
        if i < len(ids)-1: pg.wait_for_timeout(900)
    return ids
with sync_playwright() as p:
    b=p.chromium.launch()
    pg=b.new_page(viewport={'width':1280,'height':860}); pg.on('pageerror',lambda e: errs.append(str(e)))
    pg.goto(URL); pg.wait_for_timeout(1500)
    print('on load canvas', pg.evaluate(ink))
    answer_all(pg, True)
    pg.wait_for_timeout(100); print(' count', pg.locator('.rh-count, [data-left]').first.inner_text())
    pg.wait_for_timeout(500); pg.screenshot(path=S+'party-big-1.png'); print(' big ink', pg.evaluate(ink))
    pg.wait_for_timeout(1000); pg.screenshot(path=S+'party-big-2.png')
    pg.wait_for_timeout(1500); pg.screenshot(path=S+'party-big-3.png'); print(' 3s ink', pg.evaluate(ink))
    pg.wait_for_timeout(6000); print(' after 9s ink', pg.evaluate(ink))
    # 再読み込みでは出ない
    pg.reload(); pg.wait_for_timeout(1500); print('reload ink', pg.evaluate(ink))
    # 設定: 出さない
    pg.locator('.rh-settings-btn').click(); pg.wait_for_timeout(200)
    pg.locator('.rh-settings-panel').screenshot(path=S+'party-settings.png')
    pg.locator('[data-party=off]').click(); pg.keyboard.press('Escape')
    c=pg.locator('.rh-card').first; c.scroll_into_view_if_needed()
    pg.wait_for_timeout(300)
    btn=pg.locator('[data-review-id=l-a] .rh-choice').nth(1); btn.scroll_into_view_if_needed(); btn.click(); pg.wait_for_timeout(300)
    print('off ink', pg.evaluate(ink))
    pg.locator('.rh-settings-btn').click(); pg.locator('[data-party=all]').click(); pg.keyboard.press('Escape')
    pg.close()
    # 動きを減らす端末
    pg=b.new_page(viewport={'width':1280,'height':860}, reduced_motion='reduce')
    pg.goto(URL); pg.wait_for_timeout(1200)
    btn=pg.locator('[data-review-id=l-a] .rh-choice').first; btn.scroll_into_view_if_needed(); btn.click(); pg.wait_for_timeout(300)
    print('reduced ink', pg.evaluate(ink))
    b.close()
print('errors', errs)
