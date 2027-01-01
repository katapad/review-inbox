"""review hub 2 のページが動くかを Playwright で確かめる。

使い方:
    uv run --with playwright python hub/selftest.py http://127.0.0.1:52418/hub/demo/index.html \
        [--shot 出力先.png] [--mobile] [--shots-dir 画面写真の置き場]

    --shot       最後に一覧の画面写真を 1 枚撮る
    --mobile     390×844 のタッチ端末で、スワイプ・タップでピン・下に付いてくる判断も確かめる
    --shots-dir  一覧・見る画面・ピン 2 つ・比べる画面・スマホの見る画面の写真を撮る

serve.py で配信したページに使う（保存の API を確かめるため）。新しいブラウザで動かし、
ページの data-review-key を「<元のキー>-selftest-…」に差し替えて読み込むので、本番の
feedback/<key>.json には書かない。テスト用の保存は最後に消す。最新の案が 3 つ以上あることを前提にする。
"""
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

args = sys.argv[1:]
if not args or args[0].startswith("-"):
    print(__doc__)
    sys.exit(2)
URL = args[0]
SHOT = args[args.index("--shot") + 1] if "--shot" in args else None
SHOTS = args[args.index("--shots-dir") + 1] if "--shots-dir" in args else None
MOBILE = "--mobile" in args
PAGE_URL = URL.split("#")[0]
STAMP = __import__("uuid").uuid4().hex[:12]
results = []
used_keys = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def shot(page, name):
    if SHOTS:
        # 知らせと「案が替わった」の表示が消えてから撮る
        page.wait_for_function("!document.querySelector('.rh-toast[data-show]') && !document.querySelector('.rh-v-cut.rh-play')", timeout=5000)
        page.wait_for_timeout(350)
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, name))


def use_key(ctx, suffix):
    """ページの HTML を読み替えて、テスト専用の保存キーで開く"""
    holder = {}

    def handle(route):
        resp = route.fetch()
        body = resp.text()
        m = re.search(r'data-review-key="([^"]*)"', body)
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", m.group(1) if m else "page").strip("-") or "page"
        tail = f"-selftest-{suffix}-{STAMP}"
        # 合わせて 100 文字以内にする（長すぎるとページが切り詰めたキーが本番のキーと重なりうる）
        key = base[: 100 - len(tail)] + tail
        holder["key"] = key
        if key not in used_keys:
            used_keys.append(key)
        if m:
            body = body.replace(m.group(0), f'data-review-key="{key}"', 1)
        else:
            body = re.sub(r"<html", f'<html data-review-key="{key}"', body, count=1)
        route.fulfill(response=resp, body=body, headers={**resp.headers, "content-type": "text/html; charset=utf-8"})

    ctx.route(lambda u: u.split("#")[0] == PAGE_URL, handle)
    return holder


def watch_errors(page, errors, ignore=()):
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

    def on_console(m):
        if m.type != "error":
            return
        if any(s in m.text for s in ignore):
            return
        errors.append(f"console: {m.text}")

    page.on("console", on_console)


def active_ids(pg):
    return pg.evaluate(
        "[...document.querySelectorAll('[data-review-id]')].filter(i=>!i.closest('[data-review-past]')).map(i=>i.dataset.reviewId)"
    )


def card(pg, rid):
    return pg.locator(f'[data-review-id="{rid}"]')


def viewer_open(pg):
    return pg.evaluate("!document.querySelector('.rh-viewer').hidden")


def view_hash(pg):
    m = re.match(r"#view=([^/]+)/(\d+)$", pg.evaluate("location.hash"))
    return (m.group(1), int(m.group(2))) if m else None


def wait_saved(pg, timeout=6000):
    try:
        pg.wait_for_function("document.querySelector('.rh-save').dataset.state === 'saved'", timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def api_base(pg):
    return pg.evaluate("new URL('api/', document.querySelector('script[src*=\"review-hub.js\"]').src).href")


def api_items(ctx, base, key):
    r = ctx.request.get(base + "feedback?key=" + key)
    doc = r.json() if r.ok else {}
    return {it["id"]: it for it in doc.get("items", [])}, doc


def click_on_image(pg, fx, fy):
    box = pg.locator(".rh-v-img").bounding_box()
    pg.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)


def no_overflow(pg):
    return pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth")


with sync_playwright() as p:
    browser = p.chromium.launch()
    origin = "/".join(URL.split("/", 3)[:3])
    base = None
    try:
        # ===== PC（1440×900） =====
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
        key = use_key(ctx, "pc")
        pg = ctx.new_page()
        errors = []
        watch_errors(pg, errors)
        pg.goto(URL)
        pg.wait_for_selector(".rh-bar")
        base = api_base(pg)
        try:
            pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'", timeout=5000)
            check("保存の API につながる", True, base)
        except Exception:  # noqa: BLE001
            check("保存の API につながる", False, "serve.py で配信しているか確かめてください")
            raise SystemExit(1)

        ids = active_ids(pg)
        n_past = pg.locator("[data-review-past] [data-review-id]").count()
        count_text = pg.locator(".rh-count").inner_text()
        check("過去の案を数えない", f"/ {len(ids)}" in count_text and pg.locator(".rh-progress").first.locator(".rh-seg").count() == len(ids),
              f"{count_text}（最新 {len(ids)}・過去 {n_past}）")
        if len(ids) < 3:
            check("最新の案が 3 つ以上ある", False, "確かめられないので止める")
            raise SystemExit(1)
        a = ids

        # --- 一覧で判断とひと言 ---
        card(pg, a[0]).locator(".rh-review .rh-choice[data-choice=ok]").click()
        check("判断を選ぶ（OK）", card(pg, a[0]).get_attribute("data-review-choice") == "ok")
        card(pg, a[1]).locator(".rh-review .rh-choice[data-choice=fix]").click()
        check("直すを押すとひと言の欄へ移る", pg.evaluate("document.activeElement.classList.contains('rh-note')"))
        pg.keyboard.type("ボタンが小さい")
        pg.locator(".rh-section > h2").first.click()
        card(pg, a[0]).hover()
        pg.keyboard.press("3")
        to_note = pg.evaluate("document.activeElement.classList.contains('rh-note')")
        check("数字キーで選ぶ（3 で保留。ひと言の欄へ移る）", card(pg, a[0]).get_attribute("data-review-choice") == "hold" and to_note)
        pg.locator(".rh-section > h2").first.click()
        card(pg, a[0]).hover()
        pg.keyboard.press("3")
        released = card(pg, a[0]).get_attribute("data-review-choice") is None
        pg.keyboard.press("3")
        check("同じ判断をもう一度押すと外れる", released and card(pg, a[0]).get_attribute("data-review-choice") == "hold")

        saved = wait_saved(pg)
        items, doc = api_items(ctx, base, key["key"])
        check("自動で保存され feedback/<key>.json に入る",
              saved and items.get(a[0], {}).get("判断") == "保留" and items.get(a[1], {}).get("コメント") == "ボタンが小さい"
              and doc.get("key") == key["key"] and doc.get("page"),
              f"{len(items)} 件・帯「{pg.locator('.rh-save').inner_text()}」")
        check("帯に保存した時刻が出る", re.search(r"自動保存 \d\d:\d\d", pg.locator(".rh-save").inner_text()) is not None)

        # 控え（localStorage）を消して読み直しても、サーバーから戻る
        pg.evaluate("localStorage.clear()")
        pg.reload()
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        pg.wait_for_timeout(200)
        check("再読み込みで戻る（サーバーの内容が正）",
              card(pg, a[0]).get_attribute("data-review-choice") == "hold"
              and card(pg, a[1]).get_attribute("data-review-choice") == "fix"
              and card(pg, a[1]).locator(".rh-review .rh-note").input_value() == "ボタンが小さい")
        pg.evaluate("window.scrollTo(0,0)")
        shot(pg, "list.png")

        # --- 見る画面 ---
        pages_before = len(ctx.pages)
        card(pg, a[2]).locator(".rh-shots figure").first.click()
        pg.wait_for_timeout(300)
        check("写真を押すと見る画面が開く", viewer_open(pg) and view_hash(pg) == (a[2], 1), pg.evaluate("location.hash"))
        check("新しいタブ・ウィンドウが出ない（写真）", len(ctx.pages) == pages_before, f"{len(ctx.pages)} ページ")
        side_right = pg.evaluate("document.querySelector('.rh-v-side').getBoundingClientRect().right")
        check("判断の欄が画面の中に収まる", side_right <= pg.viewport_size["width"] + 1, f"右端 {side_right:.0f}px")
        check("見る画面は aria-modal の dialog", pg.get_attribute(".rh-viewer", "aria-modal") == "true" and pg.get_attribute(".rh-viewer", "role") == "dialog")
        inside = True
        for _ in range(30):
            pg.keyboard.press("Tab")
            inside = inside and pg.evaluate("document.querySelector('.rh-viewer').contains(document.activeElement)")
        check("フォーカスが見る画面の中に閉じ込められる（Tab 30 回）", inside)
        pg.locator(".rh-viewer").focus()
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        back_in_card = pg.evaluate(f"document.querySelector('[data-review-id=\"{a[2]}\"]').contains(document.activeElement)")
        check("Esc で閉じ、元のカードに戻る", not viewer_open(pg) and pg.evaluate("location.hash") == "" and back_in_card)
        card(pg, a[2]).locator(".rh-shots figure").first.click()
        pg.wait_for_timeout(200)
        pg.go_back()
        pg.wait_for_timeout(300)
        check("ブラウザの戻るで閉じる", not viewer_open(pg) and pg.evaluate("location.hash") == "")

        card(pg, a[0]).focus()
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(700)
        by_enter = viewer_open(pg) and view_hash(pg) == (a[0], 1)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        card(pg, a[1]).hover()
        pg.keyboard.press("v")
        pg.wait_for_timeout(200)
        by_v = viewer_open(pg) and view_hash(pg) == (a[1], 1)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        check("カードで Enter、一覧で V を押すと見る画面が開く", by_enter and by_v and not viewer_open(pg))

        live = card(pg, a[2]).locator(".rh-links a")
        if live.count():
            href = live.first.evaluate("a => a.href")
            live.first.click()
            pg.wait_for_timeout(400)
            ok = viewer_open(pg) and pg.get_attribute(".rh-viewer", "data-kind") == "live" and pg.evaluate("document.querySelector('.rh-v-iframe').src") == href
            check("「触ってみる」は見る画面の中に iframe で出る", ok and len(ctx.pages) == pages_before, f"{len(ctx.pages)} ページ")
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(200)

        # 写真を替える。案の最後から次の案へ続く
        card(pg, a[2]).locator(".rh-shots figure").first.click()
        pg.wait_for_timeout(300)
        shot(pg, "view.png")
        src1 = pg.get_attribute(".rh-v-img", "src")
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(150)
        check("→ で写真が替わる", view_hash(pg) == (a[2], 2) and pg.get_attribute(".rh-v-img", "src") != src1)
        n_views = pg.locator(".rh-v-thumb").count()
        for _ in range(n_views - 2):
            pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(100)
        at_last = view_hash(pg) == (a[2], n_views)
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(100)
        cut = pg.get_attribute(".rh-viewer", "data-cut")
        check("案の最後の写真から → で次の案へ続く（替わったと分かる見せ方つき）", at_last and view_hash(pg) == (a[3], 1) and cut == "next",
              f"{pg.evaluate('location.hash')} data-cut={cut}")
        pg.keyboard.press("ArrowLeft")
        check("← で前の案の最後の写真へ戻る", view_hash(pg) == (a[2], n_views))
        pg.keyboard.press("ArrowDown")
        check("↓ で次の案へ", view_hash(pg) == (a[3], 1))
        pg.keyboard.press("]")
        check("] で次の案へ", view_hash(pg) == (a[4] if len(a) > 4 else a[3], 1))
        pg.keyboard.press("ArrowUp")
        check("↑ で前の案へ", view_hash(pg) == (a[3], 1))

        # 判断して次の未選択へ
        def expect_next(cur):
            order = active_ids(pg)
            unc = [i for i in order if not card(pg, i).get_attribute("data-review-choice") and i != cur]
            k = order.index(cur)
            for i in order[k + 1:] + order[:k]:
                if i in unc:
                    return i
            return None

        target = expect_next(a[3])
        pg.keyboard.press("1")
        pg.wait_for_timeout(150)
        still = view_hash(pg) == (a[3], 1) and pg.get_attribute(".rh-viewer", "data-confirm") == "ok"
        pg.wait_for_timeout(700)
        check("見る画面で 1 を押すと、確認の間をおいて次の未選択の案へ自動で進む",
              still and card(pg, a[3]).get_attribute("data-review-choice") == "ok" and view_hash(pg) == (target, 1),
              f"{a[3]} → {pg.evaluate('location.hash')}")
        cur = target
        # どの画面の案か: 見る画面の題の上に、節の見出しが出る
        sec = pg.evaluate("""id => { const s = document.querySelector('[data-review-id="'+id+'"]').closest('section, .rh-section');
            const h = s && s.querySelector(':scope > h2'); if (!h) return '';
            const c = h.cloneNode(true); c.querySelectorAll('.rh-sec-no, .rh-shelf-slot').forEach(x => x.remove()); return c.textContent.trim(); }""", cur)
        shown = pg.evaluate("(document.querySelector('.rh-v-section')||{}).textContent || ''")
        check("見る画面に、どの画面の案か（節の見出し）が出る", sec and shown.strip() == sec, shown)
        # 4 で却下: OK と同じく次の未選択へ進む。戻って 4 をもう一度押すと外れる
        nxt = expect_next(cur)
        pg.keyboard.press("4")
        pg.wait_for_timeout(800)
        rejected = card(pg, cur).get_attribute("data-review-choice") == "reject" and view_hash(pg) == (nxt, 1)
        pg.evaluate("id => { location.hash = '#view=' + id + '/1'; }", cur)
        pg.wait_for_timeout(300)
        pg.keyboard.press("4")
        pg.wait_for_timeout(200)
        cleared = not card(pg, cur).get_attribute("data-review-choice") and view_hash(pg) == (cur, 1)
        check("見る画面で 4 を押すと却下になり次の未選択へ進む。もう一度で外れる", rejected and cleared, pg.evaluate("location.hash"))
        target = expect_next(cur)
        pg.keyboard.press("2")
        in_note = pg.evaluate("document.activeElement.classList.contains('rh-v-note')")
        pg.keyboard.type("質問の答えは案 1")
        pg.keyboard.press("Shift+Enter")
        pg.keyboard.type("スマホだけ案 2")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(200)
        check("2 でひと言の欄へ移り、Enter で次の未選択へ進む（Shift+Enter は改行）",
              in_note and view_hash(pg) == (target, 1) and card(pg, cur).locator(".rh-review .rh-note").input_value() == "質問の答えは案 1\nスマホだけ案 2",
              f"{cur} → {pg.evaluate('location.hash')}")
        note_rec = cur

        # --- ピン ---
        pin_rec = view_hash(pg)[0]
        pin_src = pg.get_attribute(".rh-v-img", "src")
        click_on_image(pg, 0.8, 0.08)
        editor = pg.is_visible(".rh-pin-editor")
        pg.keyboard.type("予約ボタンの色が背景と近い")
        pg.keyboard.press("Enter")
        click_on_image(pg, 0.3, 0.55)
        pg.keyboard.type("写真をもう少し明るく")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(200)
        n_pins = pg.locator(".rh-v-pins .rh-pin").count()
        click_on_image(pg, 0.5, 0.9)
        pg.keyboard.press("Escape")
        cancelled = pg.locator(".rh-v-pins .rh-pin").count() == 2 and not pg.is_visible(".rh-pin-editor") and viewer_open(pg)
        check("写真を押すとピンが立ち、Enter で確定・Esc で取り消し", editor and n_pins == 2 and cancelled)
        pg.mouse.move(1250, 650)
        pg.wait_for_timeout(100)
        shot(pg, "view-pins.png")
        wait_saved(pg)
        items, _ = api_items(ctx, base, key["key"])
        pins = items.get(pin_rec, {}).get("ピン", [])
        good = (len(pins) == 2 and abs(pins[0]["x"] - 0.8) < 0.01 and abs(pins[0]["y"] - 0.08) < 0.01
                and pins[0]["文"] == "予約ボタンの色が背景と近い" and pins[0]["n"] == 1 and pins[0]["src"] and pins[0]["画像"])
        check("保存した JSON にピンの x・y・文が入る", good, json.dumps(pins[:1], ensure_ascii=False))
        check("ひと言と OK も保存されている",
              items.get(note_rec, {}).get("コメント") == "質問の答えは案 1\nスマホだけ案 2" and items.get(a[3], {}).get("判断") == "OK")

        # ピンは写真の大きさが変わっても同じ場所（割合）に出る
        def pin_ratio():
            return pg.evaluate("""(() => { const i = document.querySelector('.rh-v-img').getBoundingClientRect();
                const pin = document.querySelector('.rh-v-pins .rh-pin'), b = pin.getBoundingClientRect(), cs = getComputedStyle(pin);
                // ピンが指す点（left・top の位置）で測る。形はテーマごとに違い、theme B は左下の先端で指す
                const x = b.left - parseFloat(cs.marginLeft), y = b.top - parseFloat(cs.marginTop);
                return [(x - i.left) / i.width, (y - i.top) / i.height]; })()""")
        r1 = pin_ratio()
        pg.set_viewport_size({"width": 1100, "height": 760})
        pg.wait_for_timeout(250)
        r2 = pin_ratio()
        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_timeout(250)
        check("ピンは写真の大きさが変わっても同じ場所に出る", abs(r1[0] - r2[0]) < 0.01 and abs(r1[1] - r2[1]) < 0.01, f"{r1} / {r2}")

        pg.keyboard.press("z")
        pg.wait_for_timeout(150)
        zw = pg.locator(".rh-v-frame").bounding_box()["width"]
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(150)
        fw = pg.locator(".rh-v-frame").bounding_box()["width"]
        check("Z で拡大し、Esc で戻る（見る画面は開いたまま）", zw > fw * 1.2 and viewer_open(pg), f"{zw:.0f}px → {fw:.0f}px")

        pg.reload()
        pg.wait_for_selector(".rh-viewer:not([hidden])")
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        pg.wait_for_timeout(300)
        check("再読み込みでピンが戻る（hash から見る画面も開く）",
              view_hash(pg)[0] == pin_rec and pg.locator(".rh-v-pins .rh-pin").count() == 2
              and pg.get_attribute(".rh-v-img", "src") == pin_src)
        pg.locator(".rh-v-thumb").nth(1).click()
        pg.locator(".rh-v-pinitem").first.click()
        pg.wait_for_timeout(100)
        check("ピンの一覧から押すと、その写真のそのピンへ移る",
              view_hash(pg) == (pin_rec, 1) and pg.locator(".rh-v-pins .rh-pin[data-active]").count() == 1)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        dots = card(pg, pin_rec).locator(".rh-shots figure").first.locator(".rh-dot").count()
        check("一覧のカードの写真にもピンの点が出る", dots == 2 and not viewer_open(pg), f"{dots} 個")

        # --- 番号・キー操作の一覧・vim のキー ---
        nos = pg.evaluate("[...document.querySelectorAll('[data-review-id]:not([data-review-past] [data-review-id]) .rh-no')].map(n=>n.textContent)")
        secs = pg.evaluate("[...document.querySelectorAll('.rh-sec-no')].map(n=>n.textContent)")
        check("節に 1・2…、案に 1-1・1-2… の番号が付く", len(nos) == len(a) and nos[0] == "1-1" and secs[:1] == ["1"], f"{nos[:4]} / {secs}")
        pg.evaluate("window.scrollTo(0,0)")
        pg.locator(".rh-section > h2").first.click()
        pg.keyboard.press("?")
        sheet = pg.locator(".rh-keysheet").is_visible()
        pg.keyboard.press("Escape")
        check("? でキー操作の一覧が開き、Esc で閉じる", sheet and not pg.locator(".rh-keysheet").is_visible())
        card(pg, a[0]).hover()
        pg.keyboard.press("i")
        in_note = pg.evaluate("document.activeElement.classList.contains('rh-note')")
        pg.keyboard.press("Escape")
        back = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId") == a[0]
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(500)
        opened = viewer_open(pg) and view_hash(pg) == (a[0], 1)
        pg.keyboard.press("l")
        pg.wait_for_timeout(200)
        right = view_hash(pg) == (a[0], 2)
        pg.keyboard.press("h")
        pg.wait_for_timeout(200)
        left_ = view_hash(pg) == (a[0], 1)
        pg.keyboard.press("j")
        pg.wait_for_timeout(300)
        down = view_hash(pg) == (a[1], 1)
        pg.keyboard.press("k")
        pg.wait_for_timeout(300)
        up = view_hash(pg) == (a[0], 1)
        pg.keyboard.press("i")
        v_note = pg.evaluate("document.activeElement.classList.contains('rh-v-note')")
        pg.keyboard.press("Escape")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("一覧で I でひと言・Esc で戻る・Enter で開く。見る画面で H L で写真、J K で案、I でひと言",
              in_note and back and opened and right and left_ and down and up and v_note and not viewer_open(pg),
              f"{in_note} {back} {opened} {right} {left_} {down} {up} {v_note}")

        # --- 敵対的レビューで見つかった動きの確認 ---
        # 未選択が 3 つ以上ある状態で試すため、先頭の 3 案の判断を外す
        for i in a[:3]:
            ch = card(pg, i).get_attribute("data-review-choice")
            if ch:
                card(pg, i).locator(f".rh-review .rh-choice[data-choice={ch}]").click()
        pg.evaluate("window.scrollTo(0,0)")
        pg.locator(".rh-section > h2").first.click()
        pg.keyboard.press("j"); pg.wait_for_timeout(250)
        j1 = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
        pg.keyboard.press("j"); pg.wait_for_timeout(250)
        j2 = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
        pg.keyboard.press("k"); pg.wait_for_timeout(250)
        k1 = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
        check("一覧の J・J・K で、次・次・前の未選択へ移る（K が同じ案に止まらない）", j1 and j2 and j1 != j2 and k1 == j1, f"{j1} {j2} {k1}")
        pg.keyboard.press("Enter"); pg.wait_for_timeout(500)
        pg.keyboard.press("?"); pg.wait_for_timeout(200)
        sheet_vis = pg.evaluate("(() => { const s = document.querySelector('.rh-keysheet'); const r = s.querySelector('.rh-keysheet-box').getBoundingClientRect(); const top = document.elementFromPoint(r.left + r.width/2, r.top + 20); return !s.hidden && s.contains(top); })()")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
        still_view = viewer_open(pg)
        pg.keyboard.press("l"); pg.wait_for_timeout(200)
        keys_ok = (view_hash(pg) or ("", 0))[1] == 2
        check("見る画面で ? を押すと一覧が手前に見え、Esc で一覧だけ閉じてキーが効く", sheet_vis and still_view and keys_ok, f"{sheet_vis} {still_view} {keys_ok}")
        # ピンの書きかけは、Esc で「キャンセル」と同じく捨てる（2026-12-11 の依頼者の決定）
        pg.keyboard.press("h"); pg.wait_for_timeout(200)
        fb = pg.locator(".rh-v-frame").bounding_box()
        pg.mouse.click(fb["x"] + fb["width"] * 0.3, fb["y"] + fb["height"] * 0.3)
        pg.wait_for_timeout(150)
        pg.keyboard.type("Esc で消える")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(200)
        kept = pg.evaluate("[...document.querySelectorAll('.rh-v-pinitem-text')].some(n => n.textContent.includes('Esc で消える'))")
        still = viewer_open(pg) and not pg.is_visible(".rh-pin-editor")
        check("ピンの書きかけは Esc で捨てられ、見る画面は開いたまま", not kept and still, f"{kept} {still}")
        # OK をマウスで押したあとの Enter で、次の案に OK が付かない
        cur_id = view_hash(pg)[0]
        pg.locator(".rh-v-side .rh-choice[data-choice=ok]").click()
        pg.wait_for_timeout(800)
        nxt = view_hash(pg)[0]
        pg.keyboard.press("Enter"); pg.wait_for_timeout(300)
        check("OK をマウスで押したあとの Enter で、次の案に OK が付かない", nxt != cur_id and card(pg, nxt).get_attribute("data-review-choice") != "ok", nxt)
        # 1 の押し直しで OK が外れない（Enter で判断せずに次へ進んだ先の案で確かめる）
        here = view_hash(pg)[0]
        pg.keyboard.press("1"); pg.wait_for_timeout(120); pg.keyboard.press("1"); pg.wait_for_timeout(800)
        check("見る画面で 1 を続けて 2 回押しても OK が外れない", card(pg, here).get_attribute("data-review-choice") == "ok", here)
        pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
        if viewer_open(pg):
            pg.keyboard.press("Escape"); pg.wait_for_timeout(300)

        # --- 進み具合のバー ---
        pg.evaluate("window.scrollTo(0,0)")
        segs = pg.locator(".rh-bar .rh-seg")
        segs.nth(len(a) - 1).click()
        # 案が多いと滑らかなスクロールが長くかかるので、止まるまで待つ
        last_y = None
        for _ in range(30):
            pg.wait_for_timeout(150)
            y = pg.evaluate("window.scrollY")
            if y == last_y:
                break
            last_y = y
        focused = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
        top = card(pg, a[-1]).bounding_box()["y"]
        check("バーの区切りを押すと、その案へ移る（一覧）", focused == a[-1] and 0 <= top < 400, f"{focused} y={top:.0f}")
        card(pg, a[0]).locator(".rh-shots figure").first.click()
        pg.wait_for_timeout(200)
        pg.locator(".rh-v-progress .rh-seg").nth(1).click()
        pg.wait_for_timeout(150)
        cur_seg = pg.locator(".rh-v-progress .rh-seg[aria-current]").get_attribute("data-id")
        check("見る画面でもバーを押して飛べる。いま見ている案が分かる", view_hash(pg) == (a[1], 1) and cur_seg == a[1])
        pg.keyboard.press("c")
        added = card(pg, a[1]).locator(".rh-compare-toggle").get_attribute("aria-pressed") == "true"
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        check("見る画面で C を押すと比べる案に入る", added)

        # --- 並べて比べる ---
        card(pg, a[0]).locator(".rh-compare-toggle").click()
        btn = pg.locator(".rh-compare-open")
        check("2 案を選ぶと帯に「並べて比べる 2 案」が出る", btn.is_visible() and "2 案" in btn.inner_text())
        btn.click()
        pg.wait_for_timeout(400)
        cols = pg.locator(".rh-c-col")
        srcs = [cols.nth(i).locator("img").get_attribute("src") for i in range(cols.count())]
        kind1 = pg.locator(".rh-c-kind").inner_text()
        check("比べる画面で 2 列が並ぶ", pg.is_visible(".rh-compare") and cols.count() == 2
              and abs(cols.nth(0).bounding_box()["width"] - cols.nth(1).bounding_box()["width"]) < 2)
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(300)
        shot(pg, "compare.png")
        srcs2 = [cols.nth(i).locator("img").get_attribute("src") for i in range(cols.count())]
        check("→ で両方の列の写真がそろって替わる", all(x != y for x, y in zip(srcs, srcs2)) and pg.locator(".rh-c-kind").inner_text() != kind1,
              f"{kind1} → {pg.locator('.rh-c-kind').inner_text()}")
        pg.keyboard.press("h")
        pg.wait_for_timeout(250)
        back_h = pg.locator(".rh-c-kind").inner_text() == kind1
        pg.keyboard.press("l")
        pg.wait_for_timeout(250)
        check("比べる画面でも H L で写真の種類を替えられる", back_h and pg.locator(".rh-c-kind").inner_text() != kind1)
        cols.nth(1).locator(".rh-choice[data-choice=hold]").click()
        check("比べる画面の列の下で判断できる", card(pg, a[1]).get_attribute("data-review-choice") == "hold")
        cols.nth(0).locator(".rh-c-shot").click()
        pg.wait_for_timeout(300)
        check("列の写真を押すと、その案の見る画面へ移る", viewer_open(pg) and view_hash(pg) == (a[0], 2))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        back_to_cmp = pg.is_visible(".rh-compare") and not viewer_open(pg)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("Esc で比べる画面へ戻り、もう一度 Esc で閉じる", back_to_cmp and not pg.is_visible(".rh-compare") and pg.evaluate("location.hash") == "")
        pg.locator(".rh-compare-clear").click()
        check("比べる案を外せる", not pg.locator(".rh-compare-open").is_visible())

        # --- 表示の設定（並べ方・明るさ） ---
        if True:
            pg.evaluate("window.scrollTo(0,0)")
            pg.locator(".rh-settings-btn").click()
            opened = pg.locator(".rh-settings-panel").is_visible()
            pg.locator(".rh-settings-panel .rh-theme button[data-theme-set=dark]").click()
            dark = pg.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
            pg.locator(".rh-settings-panel .rh-theme button[data-theme-set=auto]").click()
            auto = pg.evaluate("document.documentElement.getAttribute('data-theme')") is None
            pg.locator(".rh-settings-panel .rh-cols button[data-cols='2']").click()
            two = "rh-two" in (pg.locator("body").get_attribute("class") or "")
            pg.locator(".rh-settings-panel .rh-cols button[data-cols='1']").click()
            pg.locator(".rh-section > h2").first.click()
            closed = not pg.locator(".rh-settings-panel").is_visible()
            check("右上の設定から 2 列・ダーク・端末に合わせるを切り替え、外を押すと閉じる", opened and dark and auto and two and closed)

        # --- 未選択だけ表示 ---
        pg.evaluate("window.scrollTo(0,0)")
        pg.locator(".rh-only-cb").check()
        chosen = [i for i in a if card(pg, i).get_attribute("data-review-choice")]
        left = [i for i in a if i not in chosen]
        hidden_ok = all(not card(pg, i).is_visible() for i in chosen) and all(card(pg, i).is_visible() for i in left)
        past_hidden = pg.locator("[data-review-past]").count() == 0 or not pg.locator("[data-review-past]").first.is_visible()
        check("未選択だけ表示（選んだ案と過去の案が隠れる）", hidden_ok and past_hidden and len(left) >= 1, f"残り {left}")
        card(pg, left[0]).locator(".rh-review .rh-choice[data-choice=hold]").click()
        check("未選択だけ表示の間に選んでも、その案は消えない", card(pg, left[0]).is_visible())
        # 全部選んだ節は、見出しだけ残さずに節ごと隠れる
        pg.locator(".rh-only-cb").uncheck()
        for i in left[1:]:
            card(pg, i).locator(".rh-review .rh-choice[data-choice=ok]").click()
        pg.locator(".rh-only-cb").check()
        stray = pg.evaluate("""[...document.querySelectorAll('section h2, section h3, .rh-section h2, .rh-section h3')]
            .filter(h => h.offsetParent !== null && !h.closest('.rh-viewer, .rh-compare')).map(h => h.textContent.trim())""")
        check("未選択だけ表示で、案が全部隠れた節の見出しが残らない", not stray, str(stray))
        pg.locator(".rh-only-cb").uncheck()

        # 全部選び終えたら
        card(pg, a[0]).locator(".rh-shots figure").first.click()
        pg.wait_for_timeout(200)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(200)
        done = pg.locator(".rh-v-done")
        check("全部選び終えたら「すべて見終わりました」と、答えの保存と通知の案内が出る",
              done.is_visible() and "すべて見終わりました" in done.inner_text() and "答えは自動で保存され" in done.inner_text())
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)

        # --- JSON でコピー ---
        pg.locator(".rh-copy").click()
        pg.wait_for_timeout(300)
        try:
            data = json.loads(pg.evaluate("navigator.clipboard.readText()"))
            ids_out = {d["id"]: d for d in data}
            ok = (isinstance(data, list)
                  and all(set(d) == {"id", "番号", "型", "持ち主", "エージェント", "案", "判断", "選んだ", "コメント", "時刻", "ピン"} for d in data)
                  and ids_out.get(a[1], {}).get("コメント") == "ボタンが小さい"
                  and len(ids_out.get(pin_rec, {}).get("ピン", [])) == 2
                  and len(data) == len(a))
            check("JSON でコピー（保存と同じ形の items）", ok, f"{len(data)} 件")
        except Exception as e:  # noqa: BLE001
            check("JSON でコピー", False, str(e)[:120])
        check("画面のエラーが無い（PC）", not errors, " | ".join(errors[:3]))
        if SHOT and not MOBILE:
            pg.evaluate("window.scrollTo(0,0)")
            pg.screenshot(path=SHOT)
        ctx.close()

        # ===== API が無いとき（予備の返し方） =====
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
        use_key(ctx, "local")
        ctx.route("**/_review/api/**", lambda r: r.abort())
        pg = ctx.new_page()
        errors = []
        watch_errors(pg, errors, ignore=("Failed to load resource", "ERR_FAILED"))
        pg.goto(URL)
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'local'", timeout=6000)
        a = active_ids(pg)
        prominent = pg.locator(".rh-local-note").is_visible() and pg.locator(".rh-copy[data-primary]").is_visible()
        note = pg.locator(".rh-local-note")
        check("サーバーから開いたのに保存先が答えないときは、サーバーが止まっていると帯で目立たせる",
              "サーバーが止まっています" in note.inner_text() and note.get_attribute("data-alert") is not None,
              note.inner_text())
        card(pg, a[0]).locator(".rh-review .rh-choice[data-choice=ok]").click()
        pg.locator(".rh-copy").click()
        pg.wait_for_timeout(300)
        data = json.loads(pg.evaluate("navigator.clipboard.readText()") or "[]")
        pg.reload()
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'local'")
        kept = card(pg, a[0]).get_attribute("data-review-choice") == "ok"
        check("API が無いときは控えに残し、JSON でコピーを目立たせる",
              prominent and kept and data and data[0]["id"] == a[0] and data[0]["判断"] == "OK"
              and "このブラウザにだけ" in pg.locator(".rh-save").inner_text())
        check("画面のエラーが無い（API なし）", not errors, " | ".join(errors[:3]))
        ctx.close()

        # ===== 1 回目の localStorage の引き継ぎ =====
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        legacy = use_key(ctx, "legacy")
        pg = ctx.new_page()
        errors = []
        watch_errors(pg, errors)
        pg.goto(URL)
        pg.wait_for_selector(".rh-bar")
        a = active_ids(pg)
        pg.evaluate(
            """([k, id]) => { localStorage.setItem('review-hub:' + k + ':entries', JSON.stringify({ [id]: { choice: 'fix', note: '前の版で書いた', time: '2026-10-01T00:00:00.000Z' } })); }""",
            [legacy["key"], a[1]],
        )
        pg.reload()
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        wait_saved(pg)
        items, _ = api_items(ctx, base, legacy["key"])
        check("1 回目の localStorage を読み込み、空の保存先へ送る",
              card(pg, a[1]).get_attribute("data-review-choice") == "fix"
              and card(pg, a[1]).locator(".rh-review .rh-note").input_value() == "前の版で書いた"
              and items.get(a[1], {}).get("判断") == "直す")
        check("画面のエラーが無い（引き継ぎ）", not errors, " | ".join(errors[:3]))
        ctx.close()

        # ===== 2 台の端末・止まっている間の入力・壊れた URL =====
        ca = browser.new_context(viewport={"width": 1440, "height": 900})
        cb = browser.new_context(viewport={"width": 1440, "height": 900})
        ka = use_key(ca, "multi")
        use_key(cb, "multi")
        pa, pb = ca.new_page(), cb.new_page()
        errors = []
        # pa はわざと通信を切るので、そのときのログは数えない
        watch_errors(pa, errors, ignore=("Failed to load resource",))
        watch_errors(pb, errors)
        for pg_ in (pa, pb):
            pg_.goto(URL)
            pg_.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        a = active_ids(pa)
        card(pa, a[0]).locator(".rh-review .rh-choice[data-choice=ok]").click()
        wait_saved(pa)
        card(pb, a[1]).locator(".rh-review .rh-choice[data-choice=fix]").click()
        wait_saved(pb)
        items, _ = api_items(ca, base, ka["key"])
        check("2 台の端末で別々の案を選んでも、両方が保存先に残る",
              items.get(a[0], {}).get("判断") == "OK" and items.get(a[1], {}).get("判断") == "直す", str({k: v.get("判断") for k, v in items.items()}))
        # 保存先に届かない間に書いた入力は、開き直したときに送られる
        pa.route("**/_review/api/feedback*", lambda r: r.abort())
        card(pa, a[2]).locator(".rh-review .rh-choice[data-choice=hold]").click()
        pa.wait_for_timeout(1200)
        pa.unroute("**/_review/api/feedback*")
        pa.reload()
        pa.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        wait_saved(pa)
        items, _ = api_items(ca, base, ka["key"])
        check("保存先に届かない間の入力は、開き直したときに送られる（消えない）",
              card(pa, a[2]).get_attribute("data-review-choice") == "hold" and items.get(a[2], {}).get("判断") == "保留"
              and items.get(a[0], {}).get("判断") == "OK" and items.get(a[1], {}).get("判断") == "直す")
        for h in ["#view=toString/1", "#view=__proto__/1", "#compare=constructor,toString", "#view=%E0%A4%A/1", "#compare=%,x"]:
            pb.evaluate("h => { location.hash = h; }", h)
            pb.wait_for_timeout(150)
        pb.keyboard.press("Escape")
        check("壊れた URL（toString・__proto__・壊れた %）でも止まらない", not errors and not viewer_open(pb), " | ".join(errors[:3]))
        ca.close()
        cb.close()

        # ===== 390px 幅 =====
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
        use_key(ctx, "sp")
        pg = ctx.new_page()
        errors = []
        watch_errors(pg, errors)
        pg.goto(URL)
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        a = active_ids(pg)
        list_ok = no_overflow(pg)
        card(pg, a[1]).locator(".rh-shots figure").first.tap()
        pg.wait_for_timeout(400)
        view_ok = viewer_open(pg) and no_overflow(pg)
        bottom = pg.locator(".rh-v-side .rh-choices").bounding_box()
        note = pg.locator(".rh-v-note").bounding_box()
        in_view = bottom and note and bottom["y"] > 844 * 0.5 and note["y"] + note["height"] <= 844
        check("390px 幅で横にはみ出さない（一覧・見る画面）。判断とひと言は画面の下", list_ok and view_ok and in_view)
        if MOBILE:
            cdp = ctx.new_cdp_session(pg)
            box = pg.locator(".rh-v-img").bounding_box()
            y = box["y"] + box["height"] / 2

            def swipe(x0, x1):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y}]})
                for k in range(1, 7):
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * k / 6, "y": y}]})
                cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                pg.wait_for_timeout(250)

            swipe(300, 80)
            after_left = view_hash(pg)
            swipe(80, 300)
            check("スマホ: 左右のスワイプで写真を替える", after_left == (a[1], 2) and view_hash(pg) == (a[1], 1), str(after_left))
            box = pg.locator(".rh-v-img").bounding_box()
            pg.touchscreen.tap(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.3)
            pg.wait_for_timeout(200)
            editing = pg.is_visible(".rh-pin-editor")
            pg.keyboard.type("見出しが詰まっている")
            pg.locator(".rh-pin-editor-ok").tap()
            pg.wait_for_timeout(200)
            check("スマホ: タップでピンを立てる", editing and pg.locator(".rh-v-pins .rh-pin").count() == 1)
            pg.locator(".rh-v-side .rh-choice[data-choice=fix]").tap()
            check("スマホ: 下の 3 択で判断できる", card(pg, a[1]).get_attribute("data-review-choice") == "fix")
            pg.locator(".rh-v-note").fill("文字が小さい")
            pg.wait_for_timeout(100)
        shot(pg, "mobile-view.png")
        if SHOT and MOBILE:
            pg.screenshot(path=SHOT)
        pg.locator(".rh-viewer .rh-v-close").tap()
        pg.wait_for_timeout(300)
        check("スマホ: 閉じるボタンで一覧へ戻る", not viewer_open(pg) and pg.evaluate("location.hash") == "")
        pg.evaluate("window.scrollTo(0,0)")
        shot(pg, "mobile-list.png")
        for i in a[:2]:
            card(pg, i).locator(".rh-compare-toggle").tap()
        pg.evaluate("window.scrollTo(0,0)")
        pg.locator(".rh-compare-open").tap()
        pg.wait_for_timeout(400)
        check("390px 幅で横にはみ出さない（比べる画面）", pg.is_visible(".rh-compare") and no_overflow(pg))
        shot(pg, "mobile-compare.png")
        check("画面のエラーが無い（スマホ）", not errors, " | ".join(errors[:3]))
        ctx.close()
    finally:
        # テスト用の保存を消す
        if base:
            ctx = browser.new_context()
            for k in used_keys:
                try:
                    ctx.request.delete(base + "feedback?key=" + k)
                except Exception:  # noqa: BLE001
                    pass
            ctx.close()
        browser.close()

print(f"\n{sum(results)} / {len(results)} 通過")
sys.exit(0 if results and all(results) else 1)
