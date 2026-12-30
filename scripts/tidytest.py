"""「答えた N 件を片付ける」（serve.py の tidy と帯のボタン）を確かめる。

使い方:
    uv run --with playwright python tidytest.py http://127.0.0.1:52050/ --root <配信しているフォルダ>

URL は serve.py の配信の根。--root はその配信のフォルダで、_review/ がある所。
検証専用のページ・キーを作り、終わりに消す。依頼者のページと保存には触らない。
"""
import json
import re
import sys
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

args = sys.argv[1:]
if not args or args[0].startswith("-") or "--root" not in args:
    print(__doc__)
    sys.exit(2)
BASE = args[0].split("#")[0].rstrip("/") + "/"
ROOT = Path(args[args.index("--root") + 1]).resolve()
KEY = f"tidytest-{uuid.uuid4().hex[:10]}"
PAGE = ROOT / f"{KEY}.html"
# フォルダの URL で開くページ。キーに「.」を入れて、ページと同じく整えたキーで照らすかも見る
DIR = ROOT / f"{KEY}-dir"
DIR_KEY = f"{KEY}.dir"
FEEDBACK = ROOT / "_review" / "feedback"
API = BASE + "_review/api/"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def tidy(body, method="PUT", key=KEY):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = Request(API + "tidy?key=" + key, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except HTTPError as e:
        return e.code, {}


def decide(rid, title):
    return (f'    <article class="rh-card" data-review-id="{rid}" data-review-kind="decide">\n'
            f'      <h3>{title}</h3>\n      <p class="rh-context">確認用</p>\n'
            '      <ol class="rh-options"><li data-option="A">はい</li><li data-option="B">いいえ</li></ol>\n'
            '    </article>\n')


PAGE.write_text(f"""<!doctype html>
<html lang="ja" data-review-key="{KEY}">
<head><meta charset="utf-8"><title>片付けの確認</title>
<link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css"></head>
<body><div data-review-bar><nav class="rh-toc"><a href="#s-a">節 A</a><a href="#s-b">節 B</a><a href="#s-text">文だけ</a></nav></div>
<section class="rh-section" id="s-a">
  <h2>【決めること】節 A</h2>
  <div class="rh-grid">
{decide("a1", "答えるカード")}{decide("a2", "答えないカード")}{decide("a3", "聞きたいだけのカード")}{decide("a4", "ほか を選んでひと言を書かないカード")}  </div>
</section>
<section class="rh-section" id="s-b">
  <h2>【報告】節 B</h2>
  <div class="rh-grid">
    <article class="rh-card" data-review-id="b1" data-review-kind="report"><h3>見たを押す報告</h3><p>確認用</p></article>
  </div>
</section>
<section class="rh-section" id="s-text">
  <h2>文だけの節</h2>
  <p>カードの無い節は、片付けても隠れない</p>
</section>
<script src="_review/review-hub.js"></script>
</body></html>
""", encoding="utf-8")


DIR.mkdir()
(DIR / "index.html").write_text(f'<!doctype html><html data-review-key="{DIR_KEY}"><body>\n'
                                 f'<section class="rh-section"><div class="rh-grid">\n{decide("d1", "フォルダのページのカード")}</div></section>\n'
                                 '</body></html>\n', encoding="utf-8")


def cleanup():
    for p in DIR.glob("index.html*"):
        p.unlink()
    DIR.rmdir()
    for p in FEEDBACK.glob(DIR_KEY.replace(".", "-") + ".*"):
        p.unlink()
    PAGE.unlink(missing_ok=True)
    for p in ROOT.glob(PAGE.name + ".bak-*"):
        p.unlink()
    for p in FEEDBACK.glob(KEY + ".*"):
        p.unlink()


try:
    # ---- 受け口の安全 ----
    check("POST では片付けない", tidy({"page": "/" + PAGE.name}, method="POST")[0] in (404, 405, 501))
    check("キーが合わないページは片付けない", tidy({"page": "/" + PAGE.name}, key="tidytest-other")[0] == 400)
    check("配信の外のページは片付けない", tidy({"page": "/../etc/hosts"})[0] == 400)
    check("HTML でないファイルは片付けない", tidy({"page": "/_review/serve.py"})[0] == 400)
    check("答えが無ければ何も動かさない", tidy({"page": "/" + PAGE.name}) == (200, {"moved": []}))
    check("本文が null なら 400 を返す", tidy(b"null")[0] == 400)
    check("読めない URL なら 400 を返す", tidy({"page": "//["})[0] == 400)
    dir_key = DIR_KEY.replace(".", "-")
    urlopen(Request(API + "feedback?key=" + dir_key, method="PUT", headers={"Content-Type": "application/json"},
                    data=json.dumps({"items": [{"id": "d1", "判断": "A", "時刻": "2026-01-01T00:00:00.000Z"}]}).encode()), timeout=10).close()
    check("フォルダの URL で開いたページも、整えたキーで片付けられる",
          tidy({"page": f"/{DIR.name}/"}, key=dir_key) == (200, {"moved": ["d1"]})
          and "data-review-tidied" in (DIR / "index.html").read_text(encoding="utf-8")
          and len(list(DIR.glob("index.html.bak-*"))) == 1)

    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(BASE + PAGE.name)
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        btn = pg.locator(".rh-tidy")
        label = btn.locator(".rh-tidy-label")
        check("答えが無いうちはボタンを出さない", btn.is_hidden())

        card = lambda rid: pg.locator(f'[data-review-id="{rid}"]')

        def tidy_and_reload():
            btn.click()
            with pg.expect_navigation(timeout=10000):
                btn.click()
            pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
            pg.wait_for_timeout(500)
        card("a1").locator('.rh-choice[data-choice="opt-A"]').click()
        card("a3").locator(".rh-ask-btn").click()
        card("a3").locator(".rh-ask-send").click()
        card("a4").locator('.rh-choice[data-choice="other"]').click()
        pg.keyboard.press("Escape")
        card("b1").locator('.rh-choice[data-choice="seen"]').click()
        pg.wait_for_timeout(300)
        check("ボタンは答えた数を出す", label.inner_text() == "答えた 2 件を片付ける", btn.inner_text())

        btn.click()
        check("1 回目は確認の文に変わるだけ", label.inner_text() == "もう一度押すと片付けます" and PAGE.read_text(encoding="utf-8").count("data-review-tidied") == 0,
              btn.inner_text())
        pg.wait_for_timeout(3300)
        check("3 秒たつと元に戻る", label.inner_text() == "答えた 2 件を片付ける", btn.inner_text())

        # D キーでも同じ。1 回目で確認の文に変わり、押し続けても確定しない
        check("ボタンに D のキーが出る", btn.locator(".rh-key").is_visible() and btn.locator(".rh-key").inner_text() == "D")
        reqs = []
        pg.on("request", lambda r: reqs.append(r.url) if "api/tidy" in r.url else None)
        card("a2").focus()
        pg.keyboard.down("d")
        pg.keyboard.down("d")  # 離さずにもう一度 down を送ると、キーの自動の繰り返しになる
        pg.keyboard.up("d")
        pg.wait_for_timeout(300)
        check("D を押し続けても、確認の文に変わるだけ", label.inner_text() == "もう一度押すと片付けます" and not reqs, label.inner_text())
        pg.wait_for_timeout(3300)
        check("D も 3 秒たつと元に戻る", label.inner_text() == "答えた 2 件を片付ける", label.inner_text())
        card("a2").locator(".rh-note-open").click()
        pg.keyboard.type("dd")
        pg.wait_for_timeout(200)
        check("コメントの欄で dd と打っても片付けない", card("a2").locator(".rh-note").input_value() == "dd" and label.inner_text() == "答えた 2 件を片付ける" and not reqs)
        card("a2").locator(".rh-note").fill("")
        pg.keyboard.press("Escape")

        pg.keyboard.press("d")
        with pg.expect_navigation(timeout=10000):
            pg.keyboard.press("d")
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        pg.wait_for_timeout(500)
        text = PAGE.read_text(encoding="utf-8")
        past = pg.locator("details[data-review-tidied]")
        moved = sorted(past.locator("[data-review-id]").evaluate_all("ns => ns.map(n => n.dataset.reviewId)"))
        check("D を 2 回押すと、答えたカードだけが片付けたカードへ移る", moved == ["a1", "b1"], str(moved))
        check("答えていない・聞きたいだけ・ひと言の無い ほか は残る",
              all(pg.locator(f'section#s-a [data-review-id="{r}"]').count() == 1 for r in ("a2", "a3", "a4")))
        check("前の版を .bak に残す", len(list(ROOT.glob(PAGE.name + ".bak-*"))) == 1)
        check("カードが無くなった節は見出しごと隠れる", pg.locator("#s-b").is_hidden() and pg.locator('.rh-toc a[href="#s-b"]').is_hidden())
        check("カードの無い文だけの節は隠れない", pg.locator("#s-text").is_visible())
        check("残ったカードの番号は 1 から振り直される", card("a2").locator(".rh-no").inner_text() == "1-1",
              card("a2").locator(".rh-no").inner_text())
        check("箱の見出しに片付けた数が出る", past.locator("summary").inner_text().endswith("2 件"),
              past.locator("summary").inner_text())

        # 続けて片付けると、同じ箱に足す
        card("a2").locator('.rh-choice[data-choice="opt-B"]').click()
        pg.wait_for_timeout(300)
        tidy_and_reload()
        text = PAGE.read_text(encoding="utf-8")
        check("2 回目の片付けは同じ箱に足す", text.count("data-review-tidied") == 1
              and pg.locator("details[data-review-tidied] [data-review-id]").count() == 3)

        # エージェントが足す場所を間違え、答えていないカードを片付けた箱の中に入れても、隠れずに出る
        mark = "<!-- review-inbox: 片付けたカードはこの上に足す -->"
        stray = ('<article class="rh-card" data-review-id="stray" data-review-kind="decide" data-review-owner="t">'
                 '<h3>箱の中に足してしまったカード</h3><ol class="rh-options"><li data-option="A">はい</li><li data-option="B">いいえ</li></ol></article>\n')
        before = pg.locator(".rh-count").inner_text()
        PAGE.write_text(text.replace(mark, stray + mark, 1), encoding="utf-8")
        pg.reload()
        pg.wait_for_selector(".rh-save[data-state]")
        pg.wait_for_timeout(400)
        lifted = pg.locator("#s-lifted [data-review-id='stray']")
        check("片付けた箱の中の答えていないカードは、箱の前の節に出る",
              lifted.count() == 1 and lifted.is_visible() and pg.locator("details[data-review-tidied] [data-review-id='stray']").count() == 0)
        after = pg.locator(".rh-count").inner_text()
        check("出したカードは番号が振られ、まだ答えていない数に入る", lifted.locator(".rh-no").count() == 1
              and int(re.search(r"(\d+) 件", after)[1]) == int(re.search(r"(\d+) 件", before)[1]) + 1, before + " → " + after)
        check("答えたカードは箱の中のまま", pg.locator("details[data-review-tidied] [data-review-id]").count() == 3)
        # 出したカードに答えても、片付けるボタンには数えない（ファイルでは箱の中のままで、読み直せば箱に戻る）
        btn = pg.locator(".rh-tidy")
        shown = btn.inner_text() if btn.is_visible() else ""
        lifted.locator('.rh-choice[data-choice="opt-A"]').click()
        pg.wait_for_timeout(1200)
        check("出したカードに答えても、片付ける数は増えない", (btn.inner_text() if btn.is_visible() else "") == shown, shown + " → " + btn.inner_text())
        pg.reload()
        pg.wait_for_selector(".rh-save[data-state]")
        pg.wait_for_timeout(400)
        check("答えたあと読み直すと、出したカードは箱に戻る",
              pg.locator("#s-lifted").count() == 0 and pg.locator("details[data-review-tidied] [data-review-id='stray']").count() == 1)
        # ほかの端末で、その答えを取り消した（保存先のほうが新しい）。このブラウザの控えは答えたままなので
        # 開いたときは欄から出せない。保存先を読んだあとで気づき、読み直すよう帯に出す
        doc = json.loads((FEEDBACK / f"{KEY}.json").read_text(encoding="utf-8"))
        for it in doc["items"]:
            if it["id"] == "stray":
                it.update({"判断": "", "選んだ": "", "時刻": "2999-01-01T00:00:00.000Z"})
        (FEEDBACK / f"{KEY}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        pg.reload()
        pg.wait_for_selector(".rh-save[data-state]")
        pg.wait_for_timeout(600)
        check("ほかの端末で取り消した答えに気づき、読み直すよう帯に出す", "「片付けたカード」の中に" in (pg.locator(".rh-stale").inner_text() if pg.locator(".rh-stale").count() else ""))
        pg.reload()
        pg.wait_for_selector(".rh-save[data-state]")
        pg.wait_for_timeout(600)
        check("読み直すと、取り消したカードは欄から出る", pg.locator("#s-lifted [data-review-id='stray']").count() == 1)
        check("画面のエラーが無い", not errors, str(errors[:2]))
        br.close()
finally:
    cleanup()

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
