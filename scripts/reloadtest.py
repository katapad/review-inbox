"""担当がカードを足したときの自動の読み直しを確かめる。

使い方:
    uv run --with playwright python reloadtest.py http://127.0.0.1:52050/ --root <配信しているフォルダ>

URL は serve.py の配信の根。--root はその配信のフォルダで、_review/ がある所。
検証専用のページ・キーを作り、終わりに消す。依頼者のページと保存には触らない。
"""
import sys
import time
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

args = sys.argv[1:]
if not args or args[0].startswith("-") or "--root" not in args:
    print(__doc__)
    sys.exit(2)
BASE = args[0].split("#")[0].rstrip("/") + "/"
ROOT = Path(args[args.index("--root") + 1]).resolve()
KEY = f"reloadtest-{uuid.uuid4().hex[:10]}"
PAGE = ROOT / f"{KEY}.html"
FEEDBACK = ROOT / "_review" / "feedback"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def decide(rid):
    return (f'    <article class="rh-card" data-review-id="{rid}" data-review-kind="decide" data-review-owner="t">\n'
            f'      <h3>カード {rid}</h3>\n      <p class="rh-context">確認用</p>\n'
            '      <ol class="rh-options"><li data-option="A">はい</li><li data-option="B">いいえ</li></ol>\n'
            '    </article>\n')


GRID = '  <div class="rh-grid">\n'
PAGE.write_text(f"""<!doctype html>
<html lang="ja" data-review-key="{KEY}">
<head><meta charset="utf-8"><title>読み直しの確認</title>
<link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css"></head>
<body><div data-review-bar></div>
<section class="rh-section" id="s-a">
  <h2>【決めること】節 A</h2>
{GRID}{"".join(decide(f"c{i}") for i in range(1, 13))}  </div>
</section>
<script src="_review/review-hub.js"></script>
</body></html>
""", encoding="utf-8")


def add_card(rid):
    """節の先頭にカードを足す。上に増えても、見ていたカードの位置に戻るかを見るため"""
    text = PAGE.read_text(encoding="utf-8")
    PAGE.write_text(text.replace(GRID, GRID + decide(rid), 1), encoding="utf-8")


def cleanup():
    PAGE.unlink(missing_ok=True)
    for p in FEEDBACK.glob(KEY + ".*"):
        p.unlink()


def poll(pg):
    """30 秒ごとの読み直しを待たず、表に戻ったときと同じ呼び出しで確かめさせる"""
    pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def reloaded(pg, timeout):
    try:
        pg.wait_for_function("!window.__mark", timeout=timeout)
        pg.wait_for_selector(".rh-bar, [data-review-bar] *", timeout=10000)
        return True
    except Exception:
        return False


try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1280, "height": 800})
        pg.goto(BASE + PAGE.name)
        pg.wait_for_function("document.querySelector('[data-review-id=c6] .rh-options button, [data-review-id=c6] [data-option]')")
        pg.wait_for_timeout(800)

        # ---- 手が止まっていれば、自動で読み直し、見ていたカードの位置に戻る ----
        pg.evaluate("""() => { const c = document.querySelector('[data-review-id=c6]');
                       window.scrollTo(0, c.getBoundingClientRect().top + scrollY - 200); window.__mark = 1; }""")
        before = pg.evaluate("document.querySelector('[data-review-id=c6]').getBoundingClientRect().top")
        add_card("n1")
        poll(pg)
        ok = reloaded(pg, 10000)
        pg.wait_for_timeout(500)
        after = pg.evaluate("document.querySelector('[data-review-id=c6]').getBoundingClientRect().top") if ok else None
        check("カードが増えると、触っていなければ自動で読み直す", ok and pg.locator("[data-review-id=n1]").count() == 1)
        check("読み直したあと、上にカードが増えても、見ていたカードが同じ位置にある",
              after is not None and abs(after - before) < 4, f"前 {before:.0f} → 後 {after}")

        # ---- 書いている途中は読み直さず、書き終えてから読み直す ----
        pg.evaluate("window.__mark = 1")
        pg.locator("[data-review-id=c1]").get_by_role("button", name="聞きたい").click()
        pg.keyboard.type("書いている途中")
        add_card("n2")
        poll(pg)
        pg.wait_for_timeout(7000)
        waited = pg.evaluate("window.__mark === 1")
        band = pg.locator(".rh-stale").inner_text() if pg.locator(".rh-stale").count() else ""
        check("質問欄に書いている途中は、7 秒たっても読み直さない", waited)
        check("帯に、書いている途中でなければ自動で読み直すと出る", "自動で読み直します" in band, band)
        pg.keyboard.press("Escape")
        pg.evaluate("document.activeElement && document.activeElement.blur()")
        t0 = time.time()
        ok = reloaded(pg, 15000)
        check("書くのをやめて手が止まると、読み直す", ok and pg.locator("[data-review-id=n2]").count() == 1,
              f"{time.time() - t0:.1f} 秒")
        br.close()
finally:
    cleanup()

print(f"\n{sum(results)}/{len(results)} OK")
sys.exit(0 if all(results) else 1)
