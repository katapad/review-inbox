"""カードの写真の並びが、写真の縦横に合わせて空きなく並ぶかを確かめる。

使い方:
    uv run --with playwright python shotstest.py http://127.0.0.1:52050/ --root <demo のフォルダ>

1 枚目が縦長（スマホの画面写真）の並びは、高さをそろえて並べる（data-rh-fit）。1 枚目が横長の並びは、
今までどおり 1 枚目を広く取る。確認用のページを <root> に書き、最後に消す。入力は保存しない。
"""
import argparse
import os
import sys
import uuid

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("base")
ap.add_argument("--root", required=True)
args = ap.parse_args()
NAME = f"shotstest-{uuid.uuid4().hex[:8]}.html"
PAGE = os.path.join(args.root, NAME)
# 幅と高さを書いていない図（SVG）。ブラウザは小さな既定の大きさを返す
FIGURE = os.path.join(args.root, NAME.replace(".html", ".svg"))
# とても横長な写真（4:1）。下限の幅が並びの幅を超えないか
WIDE = os.path.join(args.root, NAME.replace(".html", "-wide.svg"))
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def card(cid, shots):
    figs = "".join(f'<figure{" class=\"rh-phone\"" if src.endswith("sp.svg") else ""}><figcaption>{cap}</figcaption>'
                   f'<img src="sample/{src}" alt="{cap}"></figure>' for cap, src in shots)
    return (f'<article class="rh-card" data-review-id="{cid}" data-review-name="{cid}" data-review-latest>'
            f'<h3>{cid}</h3><div class="rh-shots">{figs}</div></article>')


CARDS = {
    "tall-first": [("最初の画面", "a-sp.svg"), ("開いたところ", "a-open.svg"), ("今の見た目", "old-sp.svg")],
    "phones": [("ふだん", "a-sp.svg"), ("開いたところ", "b-sp.svg"), ("今", "c-sp.svg")],
    "unmarked": [("印なしの縦長", "b-sp.svg"), ("横長", "b-pc.svg")],
    "wide-first": [("ふだん", "a-pc.svg"), ("開いたところ", "a-open.svg"), ("スマホ", "a-sp.svg")],
    "very-wide": [("縦長", "a-sp.svg"), ("とても横長", "../" + os.path.basename(WIDE))],
}
FIGURE_CARD = (f'<article class="rh-card" data-review-id="svg-figure" data-review-name="図"><h3>図</h3><div class="rh-shots">'
               f'<figure><figcaption>図解</figcaption><img src="{os.path.basename(FIGURE)}" alt="図"></figure></div></article>')
html = f"""<!doctype html>
<html lang="ja" data-review-key="shotstest-{uuid.uuid4().hex[:8]}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>写真の並び</title>
<link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css">
<script src="_review/review-hub.js" defer></script></head>
<body><div data-review-bar></div><section class="rh-section" id="s0"><h2>写真の並び</h2><div class="rh-grid">
{"".join(card(k, v) for k, v in CARDS.items())}{FIGURE_CARD}
</div></section></body></html>"""
# 印の付け忘れも確かめる: unmarked の縦長には rh-phone を付けない
html = html.replace('<figure class="rh-phone"><figcaption>印なしの縦長', '<figure><figcaption>印なしの縦長')

ROW = """id => { const row = document.querySelector('[data-review-id="' + id + '"] .rh-shots');
  return { fit: row.hasAttribute('data-rh-fit'), row: row.getBoundingClientRect().width,
    figs: [...row.querySelectorAll(':scope>figure')].map(f => { const i = f.querySelector('img').getBoundingClientRect(),
      fr = f.querySelector('.rh-frame').getBoundingClientRect(), b = f.getBoundingClientRect();
      return { top: Math.round(i.top), w: i.width, h: i.height, frame: fr.width, fig: b.width } }) } }"""

with open(PAGE, "w", encoding="utf-8") as fp:
    fp.write(html)
with open(WIDE, "w", encoding="utf-8") as fp:
    fp.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 400" width="1600" height="400"><rect width="1600" height="400" fill="#ccd"/></svg>')
with open(FIGURE, "w", encoding="utf-8") as fp:
    fp.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 560"><rect width="820" height="560" fill="#fff"/>'
             '<rect x="20" y="20" width="780" height="520" fill="none" stroke="#333" stroke-width="4"/></svg>')
try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        for width, max_h in ((1440, 520), (1000, 520), (390, 220)):
            pg = br.new_page(viewport={"width": width, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(args.base.rstrip("/") + "/" + NAME)
            pg.wait_for_load_state("networkidle")
            pg.wait_for_function("document.querySelectorAll('.rh-shots[data-rh-fit]').length >= 4", timeout=5000)
            rows = {k: pg.evaluate(ROW, k) for k in CARDS}
            for k in ("tall-first", "phones", "unmarked", "very-wide"):
                r = rows[k]
                lines = {}
                for f in r["figs"]:
                    lines.setdefault(f["top"], []).append(f["h"])
                same = all(max(hs) - min(hs) <= 2 for hs in lines.values())
                check(f"{width}px {k}: 1 枚目が縦長なら高さをそろえて並べる", r["fit"] and same,
                      " / ".join(f"{f['w']:.0f}x{f['h']:.0f}" for f in r["figs"]))
                check(f"{width}px {k}: 写真の横に空きが無い", all(f["frame"] >= f["fig"] - 1 for f in r["figs"]),
                      str([(round(f["frame"]), round(f["fig"])) for f in r["figs"]]))
                check(f"{width}px {k}: 高さは上限 {max_h}px まで", all(f["h"] <= max_h + 1 for f in r["figs"]),
                      str([round(f["h"]) for f in r["figs"]]))
            w = rows["wide-first"]
            check(f"{width}px wide-first: 1 枚目が横長なら今までどおり 1 枚目を広く取る",
                  not w["fit"] and w["figs"][0]["w"] > 1.8 * w["figs"][1]["w"],
                  str([round(f["w"]) for f in w["figs"]]))
            # 図（SVG）を大きく見る画面で開くと、舞台いっぱいに広がる
            pg.locator('[data-review-id="svg-figure"] figure').click()
            pg.wait_for_selector(".rh-v-frame:not([data-loading])", timeout=5000)
            pg.wait_for_timeout(400)
            fit = pg.evaluate("""() => { const c = document.querySelector('.rh-v-canvas'), cs = getComputedStyle(c), f = document.querySelector('.rh-v-frame').getBoundingClientRect();
              const bw = c.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), bh = c.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
              return { w: f.width, h: f.height, bw, bh } }""")
            check(f"{width}px 幅と高さの無い図も、大きく見る画面いっぱいに広がる",
                  fit["w"] >= fit["bw"] - 2 or fit["h"] >= fit["bh"] - 2, str({k: round(v) for k, v in fit.items()}))
            pg.keyboard.press("Escape")
            check(f"{width}px 横にはみ出さない", pg.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            check(f"{width}px 画面のエラーが無い", not errors, str(errors[:2]))
            pg.close()
        br.close()
finally:
    os.remove(PAGE)
    os.remove(FIGURE)
    os.remove(WIDE)

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
