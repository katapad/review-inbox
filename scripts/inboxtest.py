"""質問箱（型が混ざるページ）が動くかを Playwright で確かめる。

使い方:
    uv run --with playwright python inboxtest.py http://127.0.0.1:52045/inbox.html [--shot 出力先.png]

serve.py で配信したページに使う。ページの data-review-key を「<元のキー>-inboxtest-<時刻>」に差し替えて開くので、
本番の保存には書かない。テストの保存は最後に消す。
決めること（選択肢 2 つ以上）と報告だけの型のカードが 1 枚以上あることを前提にする。進めてよいかの型は、あれば確かめる。
--root を渡し、ページに持ち主（data-review-owner）の付いたカードが 2 人分あれば、別のキーで開き直して
保存の「持ち主」と、scripts/inboxwatch.py・askwatch.py の --owner での絞り込みを確かめる（例: skill-trial/inbox-owners.html）。
"""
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
# 質問箱のフォルダ。渡すと「聞きたい → Claude の答え → 選び直せる状態に戻る」まで確かめる
ROOT = args[args.index("--root") + 1] if "--root" in args else None
HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
# 作業フォルダでは hub/scripts/、スキルでは scripts/（このファイルと同じ場所）に見張りと答えのスクリプトがある
SCRIPTS = HERE + "/scripts" if __import__("os").path.isdir(HERE + "/scripts") else HERE
# 仕組みの JS。作業フォルダでは hub/_review/、スキルでは assets/
JS = HERE + "/_review/review-hub.js" if __import__("os").path.exists(HERE + "/_review/review-hub.js") else HERE + "/../assets/review-hub.js"
PAGE_URL = URL.split("#")[0]
STAMP = __import__("uuid").uuid4().hex[:12]
results = []
used_keys = set()


def cleanup_test_files():
    if ROOT:
        from pathlib import Path
        for key in used_keys:
            for path in (Path(ROOT) / "_review" / "feedback").glob(key + ".*"):
                path.unlink(missing_ok=True)


__import__("atexit").register(cleanup_test_files)


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def use_key(ctx, extra=""):
    holder = {}

    def handle(route):
        resp = route.fetch()
        body = resp.text()
        m = re.search(r'data-review-key="([^"]*)"', body)
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", m.group(1) if m else "page").strip("-") or "page"
        tail = f"-inboxtest-{STAMP}{extra}"
        key = base[: 100 - len(tail)] + tail
        holder["key"] = key
        used_keys.add(key)
        body = body.replace(m.group(0), f'data-review-key="{key}"', 1) if m else body
        route.fulfill(response=resp, body=body, headers={**resp.headers, "content-type": "text/html; charset=utf-8"})

    ctx.route(lambda u: u.split("#")[0] == PAGE_URL, handle)
    return holder


def items(ctx, base, key):
    r = ctx.request.get(base + "feedback?key=" + key)
    doc = r.json() if r.ok else {}
    return {it.get("id"): it for it in doc.get("items", []) if isinstance(it, dict)}


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    holder = use_key(ctx)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(URL)
    pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
    base = pg.evaluate("new URL('api/', document.querySelector('script[src*=\"review-hub.js\"]').src).href")
    kinds = pg.evaluate("""[...document.querySelectorAll('[data-review-id]')].filter(n => !n.closest('[data-review-past]'))
        .map(n => [n.dataset.reviewId, n.dataset.reviewKind || 'look'])""")
    owned = pg.locator("[data-review-owner]").count()
    by = {}
    for rid, kind in kinds:
        by.setdefault(kind, []).append(rid)
    need = len([1 for _, k in kinds if k != "report"])
    count = pg.locator(".rh-count").inner_text()
    check("帯に「未回答 N 件」が出る（報告だけは数えない）", count.startswith(f"未回答 {need} 件"), count)

    # 開いた直後の J は、いちばん上の未回答（1-1）へ行く
    pg.locator("body").click(position={"x": 5, "y": 400})
    pg.keyboard.press("j")
    pg.wait_for_timeout(400)
    first_unanswered = [rid for rid, k in kinds if k != "report"][0]
    landed = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
    check("開いた直後の J は、いちばん上の未回答へ移る", landed == first_unanswered, f"{landed} / {first_unanswered}")
    # 答えていない急ぎのカードがあるときだけ、帯に「うち急ぎ」が出る
    urg = pg.evaluate("""[...document.querySelectorAll('.rh-tag-urgent')].map(t => t.closest('[data-review-id]')).filter(c => c && !c.closest('[data-review-past]') && !c.getAttribute('data-review-choice')).length""")
    if urg:
        check("急ぎの札が付き、帯に「うち急ぎ N 件」が出る", "うち急ぎ" in pg.locator(".rh-count").inner_text(), pg.locator(".rh-count").inner_text())

    d = by["decide"][0]
    card = pg.locator(f'[data-review-id="{d}"]')
    n_opts = card.locator(".rh-choice").count()
    rec_badge = card.locator(".rh-choice-rec").count()
    src_hidden = not card.locator(".rh-options").is_visible()
    note_hidden = not card.locator(".rh-note").is_visible()
    rec_first = pg.evaluate("""id => { const b = document.querySelector('[data-review-id="'+id+'"] .rh-choice-rec'); if (!b) return true;
        const t = b.parentElement.querySelector('.rh-choice-text'); return !!(b.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING); }""", d)
    check("質問箱のカードでは、ひと言の欄はふだん隠れ、おすすめの札は選択肢の文の前に出る", note_hidden and rec_first, f"{note_hidden} {rec_first}")
    check("決めること: 選択肢がボタンになり、ほか が付き、元の一覧は隠れる", n_opts >= 3 and src_hidden, f"{n_opts} 個・Claude の案 {rec_badge}")
    default_txt = card.locator(".rh-default").inner_text() if card.locator(".rh-default").count() else ""
    # 見本の期限は日付で過ぎるので、過ぎたあとの文でも既定の案が出ていればよい
    check("決めること: 返事が無いときの選択肢が出る", ("返事が無ければ" in default_txt or "返事があるまで" in default_txt or "期限が過ぎました" in default_txt) and "A" in default_txt, default_txt)
    # 答えたカードはたたまれ、次のカードがマウスの下へ来る。マウスが少し動いても、1 つ飛ばさずに次の未回答へ進む
    want = pg.evaluate("""id => { const cs = [...document.querySelectorAll('.rh-card[data-review-id]')].filter(c => !c.closest('[data-review-past]') && c.dataset.reviewKind !== 'report');
        const i = cs.findIndex(c => c.dataset.reviewId === id); return (cs.slice(i + 1).find(c => !c.classList.contains('rh-answered')) || {}).dataset?.reviewId }""", d)
    # ボタンを押したあとマウスが少し動く（キーの 1 では起きない）
    # 開いた直後の位置（いちばん上）で押す。J で中央へ寄せたままだと、たたんだあとマウスの下に次のカードが来ない
    pg.evaluate("scrollTo(0, 0)")
    pg.wait_for_timeout(300)
    # カードに音声を置いて鳴らしておく。答えてたたまれたら止まるかを、あとで確認する。音は無音の WAV で、
    # 消音にしておけば、ブラウザが操作なしの再生を止めない
    pg.evaluate("""id => { const n = 8000 * 5, b = new ArrayBuffer(44 + n), v = new DataView(b);
        const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
        w(0, 'RIFF'); v.setUint32(4, 36 + n, true); w(8, 'WAVEfmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
        v.setUint16(22, 1, true); v.setUint32(24, 8000, true); v.setUint32(28, 8000, true); v.setUint16(32, 1, true);
        v.setUint16(34, 8, true); w(36, 'data'); v.setUint32(40, n, true); for (let i = 0; i < n; i++) v.setUint8(44 + i, 128);
        const a = document.createElement('audio'); a.id = 'rh-test-audio'; a.muted = true; a.loop = true; a.controls = true;
        a.src = URL.createObjectURL(new Blob([b], { type: 'audio/wav' }));
        document.querySelector('[data-review-id="' + id + '"] h3').after(a); return a.play(); }""", d)
    playing = pg.evaluate("!document.getElementById('rh-test-audio').paused")
    btn = card.locator('.rh-choice[data-choice="opt-A"]')
    box = btn.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.mouse.move(x, y)
    pg.mouse.click(x, y)
    for i in range(6):
        pg.wait_for_timeout(40)
        pg.mouse.move(x + i, y + 1)
    pg.wait_for_timeout(1200)
    # 移った先はフォーカスで分かる（「いまの案」の印は、マウスの下のカードに付くことがある）
    got = pg.evaluate("document.activeElement && document.activeElement.dataset.reviewId")
    check("答えたら、マウスが動いても 1 つ飛ばさずに次の未回答へ進む", got == want, f"{got} / 期待 {want}")
    saved = items(ctx, base, holder["key"]).get(d, {})
    check("決めること: A を押すと保存され、型と選んだ内容が入る",
          saved.get("判断") == "A" and saved.get("型") == "決めること" and saved.get("選んだ"), str({k: saved.get(k) for k in ("判断", "型", "選んだ")}))
    collapsed = "rh-answered" in (card.get_attribute("class") or "") and not card.locator(".rh-choices").is_visible()
    answer = card.locator(".rh-answer").inner_text()
    check("答えたカードは 1 行にたたまれ、題と答えが見える", collapsed and answer.startswith("答え: A") and card.locator("h3").is_visible(), answer)
    paused = pg.evaluate("document.getElementById('rh-test-audio').paused")
    check("答えてカードがたたまれたら、カードの中の音声と動画を止める", playing and paused, f"鳴らした {playing}・止まった {paused}")
    card.locator("h3").click()
    opened = card.locator(".rh-choices").is_visible()
    pg.evaluate("document.getElementById('rh-test-audio').play()")
    replay = pg.evaluate("!document.getElementById('rh-test-audio').paused")
    card.locator("h3").click()
    check("たたんだカードは題を押すと開き、もう一度で閉じる", opened and not card.locator(".rh-choices").is_visible())
    paused = pg.evaluate("document.getElementById('rh-test-audio').paused")
    check("開いたカードを題でたたんでも、中の音声と動画を止める", replay and paused, f"鳴らした {replay}・止まった {paused}")
    # 置いた音声を外す。あとの確認で、カードの中身の数を変えないため
    pg.evaluate("document.getElementById('rh-test-audio').replaceWith()")

    d2 = by["decide"][1] if len(by["decide"]) > 1 else None
    if d2:
        c2 = pg.locator(f'[data-review-id="{d2}"]')
        c2.hover()
        other = c2.locator(".rh-choice[data-choice=other]")
        other.click()
        to_note = pg.evaluate("document.activeElement.classList.contains('rh-compose-input')")
        pg.keyboard.press("Enter")  # 空のまま送ると、書くように知らせて送らない
        pg.wait_for_timeout(200)
        empty_kept = c2.locator(".rh-compose").is_visible() and c2.locator(".rh-compose[data-empty]").count() == 1
        pg.keyboard.type("どちらでもなく、案を見てから決めたい")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(1500)
        saved = items(ctx, base, holder["key"]).get(d2, {})
        sent = c2.locator(".rh-sent[data-state=done]").count() == 1 and "rh-answered" in (c2.get_attribute("class") or "")
        check("決めること: ほか を押すと専用の書く欄が開き、空では送れず、Enter で送ると ✓ 保存しました と出てたたまれる",
              to_note and empty_kept and sent and saved.get("判断") == "ほか" and "案を見てから" in saved.get("コメント", ""),
              f"欄={to_note} 空={empty_kept} 届いた={sent} {saved.get('判断')} {saved.get('コメント')}")

    a = (by.get("approve") or [None])[0]
    if a is None:
        print("--  進めてよいか の型のカードが無いので飛ばす")
    ac = pg.locator(f'[data-review-id="{a}"]') if a else None
    if a:
        ac = pg.locator(f'[data-review-id="{a}"]')
        adef = ac.locator(".rh-default").inner_text()
        labels = [ac.locator(".rh-choice").nth(i).inner_text().replace("\n", "") for i in range(ac.locator(".rh-choice").count())]
        ac.hover()
        pg.keyboard.press("1")
        pg.wait_for_timeout(300)
        not_yet = not ac.get_attribute("data-review-choice")
        ac.hover()
        pg.keyboard.press("1")
        pg.wait_for_timeout(1200)
        saved = items(ctx, base, holder["key"]).get(a, {})
        check("進めてよいか: 進めて は 1 回では付かず、2 回押して確定する", not_yet and saved.get("判断") == "進めて", f"{not_yet} {saved.get('判断')}")
        ac.locator("h3").click()  # たたまれたので開く
        ac.locator(".rh-choice[data-choice=wait]").click()
        to_note = pg.evaluate("document.activeElement.classList.contains('rh-compose-input')")
        pg.keyboard.type("CI が通るまで待って")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(1500)
        saved = items(ctx, base, holder["key"]).get(a, {})
        check("進めてよいか: 返事が無ければ進めない と出て、待って で理由の欄へ移り、理由と一緒に保存される",
              adef.startswith("返事が無ければ、") and adef.endswith("は進めません") and to_note and saved.get("判断") == "待って" and "CI" in saved.get("コメント", "") and saved.get("型") == "進めてよいか", f"{adef} {labels} {saved.get('判断')}")

    r = (by.get("report") or [None])[0]
    rc = pg.locator(f'[data-review-id="{r}"]')
    before = pg.locator(".rh-count").inner_text()
    rc.hover()
    pg.keyboard.press("1")
    pg.wait_for_timeout(1200)
    saved = items(ctx, base, holder["key"]).get(r, {})
    check("報告だけ: 1 で 見た が保存され、まだ答えていない数は変わらない",
          saved.get("判断") == "見た" and pg.locator(".rh-count").inner_text() == before, f"{before} → {pg.locator('.rh-count').inner_text()}")

    if by.get("look"):
        lk = by["look"][0]
        lc = pg.locator(f'[data-review-id="{lk}"]')
        lc.hover()
        pg.keyboard.press("1")
        pg.wait_for_timeout(300)
        check("見た目を選ぶカードは今までどおり OK が付き、たたまれない",
              lc.get_attribute("data-review-choice") == "ok" and "rh-answered" not in (lc.get_attribute("class") or ""))
        # 見る画面は写真のある案だけを回る。写真の無い決めること・報告には移らない
        lc.locator(".rh-shots img").first.click()
        pg.wait_for_timeout(500)
        bare = []
        for _ in range(len(kinds) + 1):
            rid = pg.evaluate("decodeURIComponent(location.hash).replace(/^#view=/, '').replace(/\\/\\d+$/, '')")
            if not pg.locator(f'[data-review-id="{rid}"] .rh-shots img').count():
                bare.append(rid)
            pg.keyboard.press("k")
            pg.wait_for_timeout(250)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("見る画面は写真のある案だけを回り、写真の無い決めること・報告へは移らない", not bare, str(bare))
        if a and pg.locator(f'[data-review-id="{a}"] .rh-shots img').count():
            pg.locator(f'[data-review-id="{a}"]').locator("h3").click() if "rh-answered" in (pg.locator(f'[data-review-id="{a}"]').get_attribute("class") or "") else None
            pg.locator(f'[data-review-id="{a}"] .rh-shots img').first.click()
            pg.wait_for_timeout(500)
            vdef = pg.locator(".rh-v-side .rh-default").inner_text()
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(300)
            check("見る画面でも、進めてよいかには「返事が無ければ進めません」が出る", vdef.startswith("返事が無ければ、") and vdef.endswith("は進めません"), vdef)

    # 聞きたい → クルクル → Claude の答え → 選び直せる状態に戻る
    if ROOT and d2:
        import subprocess
        c2 = pg.locator(f'[data-review-id="{d2}"]')
        c2.locator("h3").click()  # ほか で答えてたたまれていたら開く
        c2.hover()
        pg.keyboard.press("q")
        pg.wait_for_timeout(150)
        in_box = pg.evaluate("document.activeElement.classList.contains('rh-ask-input')")
        pg.keyboard.type("A と B で、使う人に見える違いは何ですか")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(1200)
        spin = c2.locator(".rh-spin").count() == 0 and "通知先が登録されていない" in c2.locator(".rh-answer").inner_text() and "保存しました" in c2.locator(".rh-answer").inner_text()
        watch = subprocess.run([sys.executable, SCRIPTS + "/askwatch.py", ROOT, holder["key"], "--interval", "0.5", "--timeout", "10"], capture_output=True, text=True)
        subprocess.run([sys.executable, SCRIPTS + "/reply.py", ROOT, holder["key"], d2, "A は押した画質で読み込み、B はいつも低で読み込みます。見た目の違いは読み込み直後の粗さです"], check=True)
        back = False
        for _ in range(20):
            pg.wait_for_timeout(500)
            if not c2.get_attribute("data-review-choice") and c2.locator(".rh-reply").is_visible():
                back = True
                break
        check("聞きたい: Q で題の下の質問欄が開き、Enter で送ると不在と保存を表示し、見張りが気づき、答えが届くと選び直せる状態に戻る",
              in_box and spin and watch.returncode == 0 and "見える違い" in watch.stdout and back,
              f"box={in_box} spin={spin} watch={watch.returncode} back={back}")
        rp = __import__("os").path.join(ROOT, "_review", "feedback", holder["key"] + ".replies.json")
        if __import__("os").path.exists(rp):
            __import__("os").unlink(rp)

    # 写真の付いた決めることを見る画面で開いても、選択肢が細い柱に潰れない
    photo_decide = pg.evaluate("""[...document.querySelectorAll('[data-review-kind=decide]')].filter(n => n.querySelector('.rh-shots img')).map(n => n.dataset.reviewId)[0] || ''""")
    if photo_decide:
        pg.evaluate("id => { location.hash = '#view=' + id + '/1'; }", photo_decide)
        pg.wait_for_timeout(600)
        w = pg.evaluate("Math.min(...[...document.querySelectorAll('.rh-v-side .rh-choices .rh-choice')].map(b => b.getBoundingClientRect().width))")
        # 状況の欄を段落と太字で書いたら、見る画面でも段落と太字のまま出る
        desc = pg.evaluate("""() => { const d = document.querySelector('.rh-v-desc'); const p = d.querySelectorAll(':scope > p');
          return { paras: p.length, bold: d.querySelectorAll('strong').length, gap: p.length > 1 ? p[1].getBoundingClientRect().top - p[0].getBoundingClientRect().bottom : -1 }; }""")
        # 境のつまみを左へドラッグすると右の欄が広がり、読み直しても残る
        side = lambda: pg.evaluate("document.querySelector('.rh-v-side').getBoundingClientRect().width")
        before = side()
        box = pg.locator(".rh-v-split").bounding_box()
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.mouse.down()
        pg.mouse.move(box["x"] + box["width"] / 2 - 160, box["y"] + box["height"] / 2, steps=8)
        pg.mouse.up()
        dragged = side()
        pg.reload()
        pg.wait_for_timeout(800)
        kept_w = side()
        pg.locator(".rh-v-split").dblclick()
        reset = side()
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("写真の付いた決めることを見る画面で開いても、選択肢は横長の行になる", w > 200, f"いちばん細い選択肢 {w:.0f}px")
        if photo_decide == "d-quality":
            check("見る画面でも、状況の欄の段落と太字がそのまま出る", desc["paras"] == 3 and desc["bold"] == 3 and desc["gap"] > 0, str(desc))
        check("見る画面の境のつまみをドラッグすると右の欄の幅が変わり、読み直しても残り、ダブルクリックで戻る",
              dragged > before + 120 and abs(kept_w - dragged) < 2 and abs(reset - before) < 2,
              f"{before:.0f} → {dragged:.0f} → 読み直し {kept_w:.0f} → 戻す {reset:.0f}")

    pg.reload()
    pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
    kept = "rh-answered" in (pg.locator(f'[data-review-id="{d}"]').get_attribute("class") or "")
    check("再読み込みしても答えとたたみが残る", kept and (not a or pg.locator(f'[data-review-id="{a}"] .rh-choice[data-choice=wait]').get_attribute("aria-checked") == "true"))
    # 写真の無いカードで Enter を 2 回押しても答えが付かない
    pg.evaluate("window.scrollTo(0,0)")
    dz = by["decide"][0]
    cz = pg.locator(f'[data-review-id="{dz}"]')
    cz.locator("h3").click() if "rh-answered" in (cz.get_attribute("class") or "") and not cz.get_attribute("data-open") else None
    before_choice = cz.get_attribute("data-review-choice")
    cz.focus()
    pg.keyboard.press("Enter"); pg.wait_for_timeout(150); pg.keyboard.press("Enter"); pg.wait_for_timeout(400)
    check("写真の無いカードで Enter を 2 回押しても答えが替わらない", cz.get_attribute("data-review-choice") == before_choice, f"{before_choice} → {cz.get_attribute('data-review-choice')}")
    if SHOT:
        pg.screenshot(path=SHOT)
    check("画面のエラーが無い", not errors, " | ".join(errors[:3]))
    ctx.close()

    # スマホの幅ではみ出さない
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    use_key(ctx)
    pg = ctx.new_page()
    pg.goto(URL)
    pg.wait_for_selector(".rh-bar")
    pg.wait_for_timeout(500)
    sw = pg.evaluate("document.documentElement.scrollWidth")
    check("390px 幅で横にはみ出さない", sw <= 392, f"{sw}px")
    ctx.close()

    # .rh-shots の外に直接置いた写真も、押すと見る画面で大きく見られる。ページは保存の無いキーで、その場で作って返す
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    zoom_url = PAGE_URL.rsplit("/", 1)[0] + f"/zoomtest-{STAMP}.html"
    def svg(color):
        return "data:image/svg+xml," + __import__("urllib.parse").parse.quote(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="320" height="180" fill="{color}"/></svg>')
    zoom_html = f'''<!doctype html><html lang="ja" data-review-key="zoomtest-{STAMP}" data-review-mode="inbox">
      <meta charset="utf-8"><link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css">
      <script src="_review/review-hub.js" defer></script><div data-review-bar></div><section class="rh-section"><h2>選ぶこと</h2><div class="rh-grid">
      <article class="rh-card" data-review-id="zoom" data-review-kind="decide"><h3>写真を直接置いたカード</h3>
      <div class="rh-context"><p>状況の説明</p><img src="{svg('#c33')}" alt="赤い写真"><img src="{svg('#36c')}" alt="青い写真"></div>
      <ol class="rh-options"><li data-option="A">A の方法</li><li data-option="B">B の方法</li></ol></article></div></section></html>'''
    used_keys.add(f"zoomtest-{STAMP}")
    ctx.route(zoom_url, lambda route: route.fulfill(status=200, body=zoom_html, content_type="text/html; charset=utf-8"))
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(zoom_url)
    pg.wait_for_selector(".rh-bar")
    card_img = lambda alt: pg.locator(f'[data-review-id="zoom"] img[alt="{alt}"]')
    def viewer_alt():
        try:
            pg.wait_for_selector(".rh-v-img", state="visible", timeout=3000)
            return pg.locator(".rh-v-img").get_attribute("alt")
        except Exception:
            return None
    card_img("赤い写真").click()
    first = viewer_alt()
    pg.keyboard.press("l")
    pg.wait_for_timeout(300)
    second = viewer_alt()
    check("状況の欄に直接置いた写真も、押すと見る画面で開き、L で次の写真へ移る", first == "赤い写真" and second == "青い写真", f"{first} → {second}")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    card_img("青い写真").focus()
    pg.keyboard.press("Enter")
    check("直接置いた写真は、キーボードの Enter でも見る画面で開く", viewer_alt() == "青い写真")
    check("直接置いた写真のカード: 画面のエラーが無い", not errors, " | ".join(errors[:3]))
    ctx.close()

    owner_key = None
    if ROOT and owned:
        import glob
        import os
        import subprocess
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        oholder = use_key(ctx, "-owners")
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(URL)
        pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
        owner_key = oholder["key"]
        cards = pg.evaluate("""[...document.querySelectorAll('[data-review-id]')].filter(n => !n.closest('[data-review-past]'))
            .map(n => [n.dataset.reviewId, n.dataset.reviewKind || 'look', n.dataset.reviewOwner || ''])""")
        owners = list(dict.fromkeys(o for _, _, o in cards if o))
        if len(owners) < 2:
            print("--  持ち主の付いたカードが 2 人分無いので、持ち主の確認は飛ばす")
        else:
            A, B = owners[0], owners[1]
            of = lambda owner, kinds: [rid for rid, k, o in cards if o == owner and k in kinds]
            a_dec = of(A, ("decide",))[0]
            a_ask = (of(A, ("approve",)) or [a_dec])[0]
            b_ids = [rid for rid, k, o in cards if o == B and k != "report"]
            n_ids = [rid for rid, k, o in cards if not o and k != "report"]
            a_ids = [rid for rid, k, o in cards if o == A]

            def answer(rid, key="1"):
                c = pg.locator(f'[data-review-id="{rid}"]')
                c.hover()
                pg.keyboard.press(key)
                # 答えたカードはたたまれて下のカードが動く。たたみ終わる前に次へ乗せると、別のカードにキーが入る
                try:
                    pg.wait_for_function("id => document.querySelector('[data-review-id=\"' + id + '\"]').classList.contains('rh-answered')",
                                         arg=rid, timeout=3000)
                except Exception:  # noqa: BLE001 答えにならないキー（2・3 でひと言の欄へ）もある
                    pass
                pg.wait_for_timeout(300)

            def watch(script, owner=None, timeout="2"):
                cmd = [sys.executable, os.path.join(SCRIPTS, script), ROOT, owner_key, "--interval", "0.3", "--timeout", timeout]
                return subprocess.run(cmd + (["--owner", owner] if owner else []), capture_output=True, text=True)

            for rid in b_ids + n_ids:
                answer(rid)
            pg.wait_for_timeout(1200)
            saved = items(ctx, base, owner_key)
            check("持ち主: 保存の各項目にカードの持ち主が入り、持ち主の無いカードは空",
                  all(saved.get(r, {}).get("持ち主") == B for r in b_ids) and all(saved.get(r, {}).get("持ち主") == "" for r in n_ids),
                  str({r: saved.get(r, {}).get("持ち主") for r in b_ids + n_ids}))
            w = watch("inboxwatch.py", A)
            check("持ち主: A の見張りは、B と持ち主の無いカードの答えでは起きない", w.returncode == 3 and "id=" not in w.stdout and "依頼者には伝えない" in w.stdout, f"exit={w.returncode} {w.stdout.strip()[:120]}")

            answer(a_dec, "2")
            pg.wait_for_timeout(1200)
            saved = items(ctx, base, owner_key).get(a_dec, {})
            w = watch("inboxwatch.py", A)
            print("    inboxwatch の出力:\n" + "\n".join("      " + l for l in w.stdout.splitlines()))
            check("持ち主: A のカードに答えると、保存に A が入り、A の見張りが A の答えだけを知らせる",
                  saved.get("持ち主") == A and w.returncode == 0 and f"id={a_dec}" in w.stdout and "判断=B" in w.stdout
                  and not any(f"id={r}" in w.stdout for r in b_ids + n_ids),
                  f"持ち主={saved.get('持ち主')} exit={w.returncode}")
            w2 = watch("inboxwatch.py", A)
            check("持ち主: 同じ答えは 2 回知らせない", w2.returncode == 3 and "id=" not in w2.stdout and "依頼者には伝えない" in w2.stdout, f"exit={w2.returncode} {w2.stdout.strip()[:120]}")

            c = pg.locator(f'[data-review-id="{a_ask}"]')
            if "rh-answered" in (c.get_attribute("class") or ""):
                c.locator("h3").click()
            c.hover()
            pg.keyboard.press("q")
            pg.wait_for_timeout(150)
            pg.keyboard.type("ステージングで何を確かめましたか")
            pg.keyboard.press("Enter")
            pg.wait_for_timeout(1200)
            wa, wb = watch("inboxwatch.py", A), watch("inboxwatch.py", B)
            ab, aa = watch("askwatch.py", B, "1"), watch("askwatch.py", A, "1")
            check("持ち主: A のカードの聞きたいは、A の見張りだけが知らせる（B の見張りは B の答えだけ）",
                  wa.returncode == 0 and "聞きたい" in wa.stdout and f"id={a_ask}" in wa.stdout and "何を確かめ" in wa.stdout
                  and wb.returncode == 0 and f"id={a_ask}" not in wb.stdout and all(f"id={r}" in wb.stdout for r in b_ids),
                  f"A exit={wa.returncode} B exit={wb.returncode}")
            check("持ち主: askwatch.py も --owner で絞る", ab.returncode == 3 and aa.returncode == 0 and f"id={a_ask}" in aa.stdout, f"B={ab.returncode} A={aa.returncode}")

            subprocess.run([sys.executable, os.path.join(SCRIPTS, "reply.py"), ROOT, owner_key, a_ask, "手元とステージングで、写真が軽い版から高画質に替わるのを見ました"], check=True, capture_output=True)
            back = False
            for _ in range(20):
                pg.wait_for_timeout(500)
                if not c.get_attribute("data-review-choice"):
                    back = True
                    break
            pg.wait_for_timeout(1200)
            w = watch("inboxwatch.py", A)
            check("持ち主: 聞きたいに答えたあとは、A の見張りは同じ質問でも、選び直せる状態に戻ったことでも起きない",
                  back and w.returncode == 3, f"back={back} exit={w.returncode} {w.stdout.strip()[:120]}")
            wn = watch("inboxwatch.py")
            check("持ち主: --owner を省くと、持ち主の無いカードだけを見る",
                  wn.returncode == 0 and all(f"id={r}" in wn.stdout for r in n_ids) and not any(f"id={r}" in wn.stdout for r in a_ids + b_ids),
                  f"exit={wn.returncode}")
        check("持ち主: 画面のエラーが無い", not errors, " | ".join(errors[:3]))
        ctx.close()
        fb = os.path.join(ROOT, "_review", "feedback")
        for f in glob.glob(os.path.join(fb, glob.escape(owner_key) + ".*")):
            os.unlink(f)

    if ROOT:
        import json
        import os
        from pathlib import Path
        import subprocess
        import tempfile
        import datetime
        import urllib.parse
        feature_key = "codex-review-test-" + STAMP
        feature_path = Path(ROOT) / (feature_key + ".html")
        feedback = Path(ROOT) / "_review" / "feedback"
        codex_owner = "codex-test-thread"
        past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=1)).isoformat(timespec="seconds")
        future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)).isoformat(timespec="seconds")
        def fixture_card(rid, kind="decide", due=past, owner=codex_owner, default="A"):
            return f'''<article class="rh-card" data-review-id="{rid}" data-review-kind="{kind}"
              data-review-owner="{owner}" data-review-agent="codex" data-review-default="{default}" data-review-due-at="{due}">
              <h3>{rid} の選び方</h3><ol class="rh-options"><li data-option="A" data-recommended>A の方法</li><li data-option="B">B の方法</li></ol></article>'''
        feature_path.write_text(f'''<!doctype html><html lang="ja" data-review-key="{feature_key}" data-review-mode="inbox">
          <meta charset="utf-8"><link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css">
          <script src="_review/review-hub.js" defer></script><h1>動作確認</h1><div data-review-bar></div><section class="rh-section"><h2>選ぶこと</h2><div class="rh-grid">
          {fixture_card("expired")}{fixture_card("future", due=future)}{fixture_card("approve", "approve")}
          {fixture_card("foreign", owner="claude-test-thread")}{fixture_card("invalid", due="明日")}
          {fixture_card("nozone", due="2000-01-01T00:00:00")}{fixture_card("bad-default", default="Z")}
          {fixture_card("question")}{fixture_card("answer")}{fixture_card("calendar", due="2026-02-30T18:00:00Z")}</div></section></html>''', encoding="utf-8")
        def iw(*args):
            return subprocess.run([sys.executable, os.path.join(SCRIPTS, "inboxwatch.py"), ROOT, feature_key,
                                   "--owner", codex_owner, *args], capture_output=True, text=True)
        fc = browser.new_context(viewport={"width": 1440, "height": 900})
        watcher = None
        try:
            w = iw("--once")
            check("期限: ブラウザを開かずに期限切れを検出し、承認・未来・別の持ち主・不正な期限や既定値を除外する",
                  w.returncode == 0 and "id=expired " in w.stdout and all("id=" + rid + " " not in w.stdout for rid in ("approve", "future", "foreign", "invalid", "nozone", "bad-default", "calendar")), w.stdout.strip())
            check("期限: 同じ期限は二重通知しない", iw("--once").returncode == 3)
            forbidden = iw("--started", "approve")
            check("期限: approve は明示的な着手記録でも拒否する", forbidden.returncode != 0)
            feedback_path = feedback / (feature_key + ".json")
            feedback_path.write_text("{broken")
            check("期限: 壊れた保存を無回答と解釈しない", iw("--once").returncode == 2 and iw("--started", "expired").returncode == 2)
            feedback_path.unlink()
            fp = fc.new_page()
            fp.on("pageerror", lambda e: errors.append(str(e)))
            feature_url = urllib.parse.urljoin(PAGE_URL, feature_path.name)
            fp.goto(feature_url)
            fp.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
            ex = fp.locator('[data-review-id="expired"]')
            check("期限: 着手前は進行中と偽らない", "着手した記録はまだありません" in ex.locator(".rh-default").inner_text())
            check("期限: 着手を持ち主が記録できる", iw("--started", "expired").returncode == 0)
            fp.wait_for_function("document.querySelector('[data-review-id=expired] .rh-default').textContent.includes('A で進めています')")
            check("期限: 着手記録を読んで初めて進行中を表示する", True)
            qc = fp.locator('[data-review-id="question"]')
            qc.locator(".rh-ask-btn").click()
            qc.locator(".rh-ask-input").fill("方法の違いを教えてください")
            qc.locator(".rh-ask-send").click()
            fp.wait_for_timeout(1200)
            check("不在: 心臓の鼓動が無いと Codex の不在と保存だけを表示する",
                  "Codex には届きません" in qc.locator(".rh-answer").inner_text() and "保存しました" in qc.locator(".rh-answer").inner_text() and qc.locator(".rh-spin").count() == 0)
            check("期限: 質問があれば既定での着手を拒否する", iw("--started", "question").returncode != 0)
            payload = items(fc, base, feature_key)["question"]
            check("Codex: 持ち主と種類が保存される", payload.get("持ち主") == codex_owner and payload.get("エージェント") == "codex")
            iw("--once")
            fp.wait_for_function("document.querySelector('[data-review-id=question] .rh-sent').textContent.includes('通知しました')")
            check("既読: 見張りの通知を既読と混同しない", "読みました" not in qc.locator(".rh-sent").inner_text())
            ack = iw("--ack", "question", "--version", payload["時刻"])
            fp.wait_for_function("document.querySelector('[data-review-id=question] .rh-sent').textContent.includes('Codex が読みました')")
            check("既読: 持ち主が通知の版を読んだときだけ表示する", ack.returncode == 0)
            fp.set_viewport_size({"width": 390, "height": 844})
            check("状態表示: Codex の既読・不在・期限表示が 390px 幅で収まる", fp.evaluate("document.documentElement.scrollWidth") <= 392)
            if SHOT:
                fp.screenshot(path=str(Path(SHOT).with_name(Path(SHOT).stem + "-states.png")), full_page=True)
            fp.set_viewport_size({"width": 1440, "height": 900})
            check("既読: 古い版を拒否する", iw("--ack", "question", "--version", "2000-01-01T00:00:00.000Z").returncode != 0)
            # A stale heartbeat never claims activity. A live process updates it repeatedly.
            beat = feedback / (feature_key + ".watch-" + codex_owner + ".json")
            beat.write_text(json.dumps({"active": True, "time": time.time() - 60}))
            check("不在: 古い心臓の鼓動は無効", not fc.request.get(base + "status?key=" + feature_key).json()["owners"][codex_owner]["watching"])
            # Reply clears the outstanding question so the watcher can remain alive.
            subprocess.run([sys.executable, os.path.join(SCRIPTS, "reply.py"), ROOT, feature_key, "question", "A は速さ、B は細かさを優先します"], check=True, capture_output=True)
            fp.wait_for_function("!document.querySelector('[data-review-id=question]').dataset.reviewChoice")
            fp.wait_for_timeout(1000)
            check("返信: 見出しにもカードの担当名を使う", "Codex の答え" in qc.locator(".rh-reply").evaluate("e => getComputedStyle(e, '::before').content"))
            watcher = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "inboxwatch.py"), ROOT, feature_key,
                                       "--owner", codex_owner, "--timeout", "20"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for _ in range(30):
                status = fc.request.get(base + "status?key=" + feature_key).json()
                if status.get("owners", {}).get(codex_owner, {}).get("watching"):
                    break
                time.sleep(0.1)
            check("見張り: 実行中の心臓の鼓動を API で確認できる", status.get("owners", {}).get(codex_owner, {}).get("watching"))
            # Observe live UI while pending question is held only in this browser.
            fp.route("**/api/feedback?*", lambda route: route.abort() if route.request.method == "PUT" else route.continue_())
            qc.locator(".rh-ask-btn").click()
            qc.locator(".rh-ask-input").fill("もう一つ確認したいことがあります")
            qc.locator(".rh-ask-send").click()
            fp.wait_for_function("document.querySelector('[data-review-id=question] .rh-answer').textContent.includes('答えを待っています')")
            check("見張り: 稼働中でも執筆中とは言わない", "答えを書いています" not in qc.locator(".rh-answer").inner_text())
            check("見張り: 稼働中は待ちの点が動く", qc.locator(".rh-answer .rh-waiting").get_attribute("data-active") == "true")
            watcher.terminate()
            watcher.communicate(timeout=5)
            watcher = None
            fp.wait_for_function("document.querySelector('[data-review-id=question] .rh-answer').textContent.includes('通知先が登録されていない')", timeout=18000)
            check("不在: 異常終了後も心臓の鼓動の期限で不在に戻る", True)
            check("不在: 待ちの点は出さない", qc.locator(".rh-answer .rh-waiting").count() == 0)
            with tempfile.TemporaryDirectory(dir=ROOT, prefix="codex-review-identity-") as tmp:
                clean_env = {k: v for k, v in os.environ.items() if k not in ("CODEX_THREAD_ID", "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "REVIEW_HUB_OWNER", "REVIEW_HUB_AGENT", "REVIEW_HUB_SESSION_ID", "CLAUDECODE")}
                def who(env, *extra):
                    return json.loads(subprocess.check_output([sys.executable, os.path.join(SCRIPTS, "whoami.py"), tmp, *extra], env=env, text=True))
                ident = who({**clean_env, "CODEX_THREAD_ID": "thread-123"})
                stable1, stable2 = who(clean_env), who(clean_env)
                slot = who(clean_env, "--slot", "second")
                check("Codex: 会話 ID を優先し、名前によらない", ident["owner"] == "codex-thread-123" and ident["agent"] == "codex")
                check("共通: ID が無い環境は固定 ID、別の役割は別 ID", stable1 == stable2 and slot["owner"] != stable1["owner"])
                claude = who(clean_env, "--agent", "claude", "--session-id", "scratchpad-uuid")
                check("Claude: 明示したセッション ID も扱える", claude["owner"] == "claude-scratchpad-uuid")
            # PostToolUse ignores plain stdout: adapter must produce additionalContext JSON.
            acard = fp.locator('[data-review-id="answer"]')
            fp.unroute("**/api/feedback?*")
            acard.locator('.rh-choice[data-choice="opt-B"]').click()
            fp.wait_for_timeout(1600)
            hook = subprocess.run([sys.executable, os.path.join(SCRIPTS, "codex-hook.py"), ROOT, feature_key,
                                   "--owner", codex_owner], input=json.dumps({"hook_event_name": "PostToolUse"}), capture_output=True, text=True)
            notice = json.loads(hook.stdout).get("hookSpecificOutput", {}) if hook.returncode == 0 and hook.stdout else {}
            check("Codex: フック用通知は additionalContext で返す", notice.get("hookEventName") == "PostToolUse" and "id=answer" in notice.get("additionalContext", ""))
            check("追加の画面で JavaScript エラーが無い", not errors, str(errors[:3]))
        finally:
            if watcher:
                watcher.terminate()
                watcher.communicate(timeout=5)
            fc.close()
            feature_path.unlink(missing_ok=True)
            for path in feedback.glob(feature_key + ".*"):
                path.unlink()

    req = browser.new_context()
    if owner_key:
        req.request.delete(base + "feedback?key=" + owner_key)
    req.request.delete(base + "feedback?key=" + holder["key"])
    req.close()
    browser.close()

print(f"\n{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
