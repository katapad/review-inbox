"""どの案件のページかを見分ける印（タブのアイコンと題・帯の札・帯の階調・地の色・表示の設定）を確かめる。

使い方:
    uv run --with playwright python projecttest.py http://127.0.0.1:52050/inbox.html

入力は保存しない。替えるのはこのブラウザの localStorage だけで、試すたびに新しいブラウザで開く。
"""
import sys
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
    print(__doc__)
    sys.exit(2)
URL = sys.argv[1]
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def ready(pg):
    pg.goto(URL)
    pg.wait_for_selector(".rh-pj", state="attached")


def icon(pg):
    return unquote(pg.locator('link[rel~="icon"]').get_attribute("href") or "")


with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    ready(pg)
    name = pg.locator(".rh-pj-title").inner_text()
    ini = pg.locator(".rh-pj-mark").inner_text()
    color = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--rh-pj').trim()")
    check("帯の左に案件名の札が出る", pg.locator(".rh-pj").is_visible() and name, name)
    check("頭文字は名前の頭の 2 文字", 1 <= len(ini) <= 2, ini)
    check("色は名前から決まる 6 桁の色", len(color) == 7 and color.startswith("#"), color)
    check("タブのアイコンは案件の色の四角に頭文字", color in icon(pg) and f">{ini}<" in icon(pg))
    check("タブの題は案件名で始まる", pg.title().startswith(name), pg.title())
    bar_x = pg.locator(".rh-pj").bounding_box()
    prog_x = pg.locator(".rh-bar-progress").bounding_box()
    check("札は進み具合のバーと重ならない", bar_x["x"] + bar_x["width"] <= prog_x["x"], f"{bar_x} {prog_x}")
    check("帯の上に階調がかかる", pg.evaluate("getComputedStyle(document.querySelector('[data-review-bar]'), '::before').backgroundImage").startswith("radial-gradient"))
    bg = pg.evaluate("getComputedStyle(document.documentElement).backgroundColor")
    check("地に案件の色が少し混ざる", bg not in ("rgb(215, 218, 216)", "rgba(0, 0, 0, 0)"), bg)

    # 表示の設定で替える
    pg.click(".rh-settings-btn")
    pg.fill('.rh-pj-form input[data-pj="name"]', "ねこ案件")
    pg.fill('.rh-pj-form input[data-pj="initials"]', "nk")
    pg.evaluate("""() => { const i = document.querySelector('.rh-pj-form input[data-pj="color"]');
        i.value = '#123456'; i.dispatchEvent(new Event('input', { bubbles: true })); }""")
    check("名前を替えると札と題が替わる", pg.locator(".rh-pj-title").inner_text() == "ねこ案件" and pg.title().startswith("ねこ案件"), pg.title())
    check("頭文字は大文字にして札とアイコンに出る", pg.locator(".rh-pj-mark").inner_text() == "NK" and ">NK<" in icon(pg), pg.locator(".rh-pj-mark").inner_text() + " " + icon(pg)[-40:])
    check("色を替えるとアイコンにも出る", "#123456" in icon(pg))
    pg.locator('.rh-pj-paint button[data-paint="bg"]').click()
    check("塗る所を外すと、その所だけ消える", pg.evaluate("!document.documentElement.hasAttribute('data-rh-pj-bg')")
          and pg.evaluate("document.documentElement.hasAttribute('data-rh-pj-band')"))
    pg.locator('.rh-pj-paint button[data-paint="head"]').click()
    check("札を外すと帯の札が消える", pg.locator(".rh-pj").is_hidden())

    ready(pg)
    check("読み直しても替えた設定が残る", pg.title().startswith("ねこ案件") and pg.locator(".rh-pj").is_hidden()
          and pg.evaluate("!document.documentElement.hasAttribute('data-rh-pj-bg')"))
    pg.click(".rh-settings-btn")
    pg.locator('.rh-pj-paint button[data-paint="tab"]').click()
    check("タブを外すと題が元に戻る", not pg.title().startswith("ねこ案件"), pg.title())
    pg.click(".rh-pj-reset")
    check("元に戻すと、名前から決まる既定に戻る", pg.locator(".rh-pj-title").inner_text() == name and pg.title().startswith(name)
          and pg.locator('.rh-pj-form input[data-pj="name"]').input_value() == name)

    # ほかのページの設定には触らない（キーごとに残す）
    other = ctx.new_page()
    other.goto(URL.rsplit("/", 1)[0] + "/index.html")
    other.wait_for_selector(".rh-pj", state="attached")
    ready(pg)
    pg.click(".rh-settings-btn")
    pg.fill('.rh-pj-form input[data-pj="name"]', "このページだけ")
    other.reload()
    other.wait_for_selector(".rh-pj", state="attached")
    check("設定はページごとに分かれる", other.locator(".rh-pj-title").inner_text() != "このページだけ", other.locator(".rh-pj-title").inner_text())

    # スマホでは札を 2 段目の左に小さく出す
    m = br.new_context(viewport={"width": 390, "height": 800}).new_page()
    m.goto(URL)
    m.wait_for_selector(".rh-pj", state="attached")
    mark = m.locator(".rh-pj-mark").bounding_box()
    check("スマホでは札は頭文字の四角だけ", m.locator(".rh-pj-text").is_hidden() and mark["width"] <= 32, str(mark))
    check("スマホで横にはみ出さない", m.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    check("画面のエラーが無い", not errors, str(errors[:2]))
    br.close()

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
