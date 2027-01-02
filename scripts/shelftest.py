"""棚上げ（話題をまとめて、件数・通知・期限から外す）を確認する。

使い方:
    uv run --with playwright python shelftest.py

一時フォルダに質問箱を作り、自分でサーバーを起動する。通知のコマンドと Mac の通知は、ファイルに書くだけの代わりのコマンドに替える。
終わったら、一時フォルダを trash コマンドでゴミ箱へ移す。trash が無ければ、そのまま残して場所を表示する。
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(REPO, "assets")]
import serve  # noqa: E402
from serve import _card_info, _put_shelf  # noqa: E402

PORT = 52946
BASE = f"http://127.0.0.1:{PORT}/"
KEY = "shelftest"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + ("" if ok else f" — {detail}"), flush=True)


def iso(seconds):
    when = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def card(rid, title, owner="a", extra="", kind="decide"):
    body = '<ol class="rh-options"><li data-option="A">はい</li><li data-option="B">いいえ</li></ol>' if kind == "decide" else ""
    return (f'<article class="rh-card" data-review-id="{rid}" data-review-kind="{kind}" data-review-owner="{owner}" {extra}>'
            f'<h3>{title}</h3><p class="rh-context">確認用</p>{body}</article>')


def page(extra="", due=-60, heading="【配達】<b>配達</b>を始めるか"):
    deadline = f'data-review-default="A" data-review-due-at="{iso(due)}"'
    return f"""<!doctype html><html lang="ja" data-review-key="{KEY}"><head><meta charset="utf-8"><title>こむぎ堂の質問箱</title>
<link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css"></head><body><div data-review-bar></div>
<section class="rh-section"><h2>{heading}</h2><div class="rh-grid">{card("h1", "配達の範囲", extra=deadline)}{card("h2", "配達の料金")}{extra}</div></section>
<section class="rh-section"><h2>【店内】席を増やすか</h2><div class="rh-grid">{card("t1", "席の数", "b")}</div></section>
<section class="rh-section"><h2>【配達】袋の見た目を選ぶ</h2><div class="rh-grid">{card("h3", "袋の色", kind="look")}</div></section>
<section class="rh-section"><h2>そのほか</h2><div class="rh-grid">{card("o1", "看板の文字", "b", 'data-review-topic="看板 &amp; のぼり"')}{card("o2", "済んだこと", kind="report")}</div></section>
<section><details data-review-past data-review-tidied><summary>片付けたカード</summary><div class="rh-grid">{card("old", "前のカード")}</div></details></section>
<script src="_review/review-hub.js"></script></body></html>"""


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + "_review/api/" + path + f"?key={KEY}", data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


def ping():
    try:
        return call("GET", "ping")[0] == 200
    except OSError:
        return False


def until(ok, seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        if ok():
            return True
        time.sleep(0.2)
    return False


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    root = os.path.realpath(tempfile.mkdtemp(prefix="shelftest-"))
    review = os.path.join(root, "_review")
    feedback = os.path.join(review, "feedback")
    os.makedirs(feedback)
    for name in ("serve.py", "review-hub.js", "review-hub.css", "theme.css"):
        shutil.copy(os.path.join(REPO, "assets", name), review)
    html = os.path.join(root, "index.html")
    write(html, page())
    # 片付けたカードは答えてあるものにする。答えていないと、ページが欄の外に出して件数に入れる
    write(os.path.join(feedback, KEY + ".json"), json.dumps({"key": KEY, "items": [{"id": "old", "判断": "A", "持ち主": "a", "時刻": "2026-01-01T00:00:00.000Z"}]}))
    shelf_path = os.path.join(feedback, KEY + ".shelf.json")
    # 通知先の登録が無く、カードの ID を残していなかった頃の棚上げの記録だけがある質問箱
    alone = os.path.join(root, "alone", "_review", "feedback", KEY + "-alone.shelf.json")
    os.makedirs(os.path.dirname(alone))
    write(os.path.join(root, "alone", "index.html"), page().replace(KEY, KEY + "-alone"))
    write(alone, json.dumps({"topics": {"配達": {"reason": "x", "until": None, "at": "2026-01-01T00:00:00.000Z", "owners": ["a"]}}}))
    # 代わりのコマンド: 渡された引数を 1 行でファイルに残す
    log = os.path.join(root, "log.py")
    write(log, "#!/usr/bin/env python3\nimport sys\nname = 'mac' if '-title' in sys.argv else sys.argv[1]\n"
               "with open(sys.argv[0] + '.' + name, 'a', encoding='utf-8') as f:\n    f.write(' '.join(sys.argv[1:]) + '\\n')\n")
    os.chmod(log, 0o755)
    for owner in "ab":
        write(os.path.join(feedback, f"{KEY}.notify-{owner}.json"),
              json.dumps({"via": "command", "target": log, "owner": owner, "key": KEY, "commands": [[log, owner, "{message}"]]}))
    env = {**os.environ, "REVIEW_HUB_QUIET": "1", "REVIEW_HUB_NOTIFIER": log, "REVIEW_HUB_PUSH_DELAY": "0.3", "REVIEW_HUB_PUSH_SETTLE": "0",
           "REVIEW_HUB_PUSH_SWEEP": "1", "REVIEW_HUB_WATCH_EVERY": "0.5", "REVIEW_HUB_NEW_SETTLE": "0.5"}
    server = subprocess.Popen([sys.executable, os.path.join(review, "serve.py"), str(PORT), root, "127.0.0.1"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def saved():
        return json.loads(read(shelf_path))["topics"]

    def sent(name):
        return read(log + "." + name).splitlines()

    def watch(owner, *args):
        return subprocess.run([sys.executable, os.path.join(HERE, "inboxwatch.py"), root, KEY, "--owner", owner, *(args or ["--once"])],
                              capture_output=True, text=True, timeout=20, env=env)

    try:
        info = _card_info(page())
        check("話題は、見出しの【】の中・【】の無い見出し・data-review-topic から決まる",
              {k: v.topic for k, v in info.items()} == {"h1": "配達", "h2": "配達", "h3": "配達", "t1": "店内", "o1": "看板 & のぼり"}, str(info))
        check("サーバーが起動する", until(ping))
        check("通知先の登録が無い質問箱でも、前の形の棚上げの記録にカードの ID を足す",
              until(lambda: json.loads(read(alone))["topics"]["配達"].get("cards") == ["h1", "h2", "h3"], 12), read(alone))
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        bad = [{"topic": "配達", "until": tomorrow}, {"topic": "配達", "reason": " "}, {"topic": "無い話題", "reason": "x"},
               {"topic": "配達", "reason": "x", "until": datetime.date.today().isoformat()}, {"topic": "配達", "reason": "x", "until": "2月"},
               {"reason": "x"}, {"topic": "配達", "back": True}]
        codes = [call("PUT", "shelf", b)[0] for b in bad]
        check("理由なし・無い話題・今日までの日付・棚上げしていない話題は断る", codes == [400] * len(bad) and not os.path.exists(shelf_path), str(codes))

        with sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page(viewport={"width": 1280, "height": 860})
            errors = []
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(BASE)
            tab.wait_for_selector(".rh-shelf-btn")
            count, box, dialog = tab.locator(".rh-count"), tab.locator(".rh-shelf-item"), tab.locator(".rh-shelf-dialog")
            one = lambda rid: tab.locator(f'[data-review-id="{rid}"]')  # noqa: E731
            check("まだ答えていないカードがある節の見出しに、棚上げのボタンが出る", tab.locator(".rh-shelf-btn").count() == 4, str(tab.locator(".rh-shelf-btn").count()))
            gaps = tab.evaluate("""() => {
                const sec = document.querySelector('.rh-section'), gap = (a, b) => Math.round(b.getBoundingClientRect().top - a.getBoundingClientRect().bottom);
                const heads = [...document.querySelectorAll('.rh-section > h2')].map(h => gap(h, h.nextElementSibling));
                const box = sec.parentNode.appendChild(document.createElement('div'));
                box.innerHTML = '<div class="rh-section"><h2>題</h2><p>説明</p><article class="rh-card">1</article><div class="rh-grid"> </div><article class="rh-card">2</article><h3>小見出し</h3><article class="rh-card">3</article></div>';
                const k = [...box.firstChild.children], more = [gap(k[1], k[2]), gap(k[2], k[4]), gap(k[5], k[6])];
                box.replaceWith();
                return [heads, more, document.querySelector('.rh-shelf-btn').offsetHeight];
            }""")
            check("説明文の無い節でも、見出しとカードの間が空く。直接並べたカードの間も空き、ボタンは見出しより高くならない", gaps == [[22] * 4, [22, 22, 12], 28], str(gaps))
            check("棚上げの前は 5 件", "5 件" in count.inner_text(), count.inner_text())
            tab.keyboard.press("j")
            tab.keyboard.press("z")
            check("Z で、いまのカードの話題の窓が開く", "「配達」を棚上げ" in dialog.locator("h2").inner_text())
            dialog.locator("[type=submit]").click()
            check("理由が空なら棚上げしない", dialog.is_visible() and not os.path.exists(shelf_path))
            tab.keyboard.type("jk1 試食会の準備を先にするため")
            check("窓の中の文字は、キー操作にならない", dialog.is_visible() and tab.locator("[data-review-choice]:not([data-review-id=old])").count() == 0)
            dialog.locator("[type=submit]").click()
            box.wait_for()
            check("同じ話題の 2 つの節がまとめて隠れ、残りは 2 件", "2 件" in count.inner_text() and not one("h1").is_visible()
                  and not one("h3").is_visible() and one("t1").is_visible(), count.inner_text())
            check("残ったカードの番号は変わらない", one("t1").locator(".rh-no").inner_text() == "2-1")
            tab.keyboard.press("1")
            tab.wait_for_timeout(300)
            check("棚上げの直後に数字キーを押しても、隠れたカードに答えが入らない", one("h1").get_attribute("data-review-choice") is None)
            check("ページの下に、理由と戻す日が出る", "試食会の準備" in box.inner_text() and "に戻す" in box.inner_text(), box.inner_text())

            check("担当に、棚上げしたことを通知する", until(lambda: sent("a")))
            r = watch("a")
            check("担当は、作業を止める話題と理由を読める。過ぎた期限では進まない", "棚上げ 話題=配達" in r.stdout and "試食会" in r.stdout and "期限切れ" not in r.stdout, r.stdout + r.stderr)
            check("一度読んだ棚上げは、もう出ない", watch("a").returncode == 3)
            check("話題にカードを持たない担当には伝えない", "棚上げ" not in watch("b").stdout)
            check("棚上げ中は、着手の記録もできない", watch("a", "--started", "h1").returncode != 0)
            write(html, page(card("h4", "配達の時間")))
            time.sleep(2.5)
            check("棚上げ中の話題にカードが増えても、Mac の通知を出さない", not sent("mac"), str(sent("mac")))

            tab.reload()
            box.wait_for()
            box.locator("button", has_text="カードを表示").click()
            check("棚上げ中のカードを、戻さずに見られる", one("h1").is_visible() and "棚上げ中なので" in one("h1").locator(".rh-default").inner_text())
            box.locator("button", has_text="今すぐ戻す").click()
            box.wait_for(state="detached")
            check("戻すと、件数に戻る", "2 件" not in count.inner_text() and "未回答" in count.inner_text(), count.inner_text())
            check("自分で戻したときは、Mac の通知を出さない", not sent("mac"), str(sent("mac")))
            r = watch("a")
            check("担当に、戻ったことが伝わる。棚上げのあいだに過ぎた期限では進まない", "棚上げから戻った 話題=配達" in r.stdout and "期限切れ" not in r.stdout, r.stdout)
            check("ページも、過ぎた期限で進むとは書かない", "棚上げのあいだに期限が過ぎました" in one("h1").locator(".rh-default").inner_text())
            write(html, page(due=0))
            time.sleep(0.1)
            check("戻ったあとに来た期限では進む", "期限切れ id=h1" in watch("a").stdout)

            # 戻す日が来た状態は、記録の日付を今日に変えて作る
            call("PUT", "shelf", {"topic": "配達", "reason": "試食会", "until": tomorrow})
            doc = json.loads(read(shelf_path))
            doc["topics"]["配達"]["until"] = datetime.date.today().isoformat()
            write(shelf_path, json.dumps(doc, ensure_ascii=False))
            came = call("GET", "shelf")[1]["topics"][0]["back"]
            check("戻す日になると戻る", came != "")
            told = until(lambda: sent("mac"))
            time.sleep(2.5)
            check("戻す日が来たことを、Mac の通知で 1 回だけ伝える", told and len(sent("mac")) == 1 and "棚上げしていた「配達」が戻りました" in sent("mac")[0], str(sent("mac")))
            call("PUT", "shelf", {"topic": "配達", "back": True})
            check("日付で戻った話題をもう一度戻しても、戻った時刻は変わらない", call("GET", "shelf")[1]["topics"][0]["back"] == came)

            call("PUT", "shelf", {"topic": "配達", "reason": "期限なし", "until": None})
            check("日付なしなら、自分が戻すまで戻らない", call("GET", "shelf")[1]["topics"][0]["back"] == "")
            # 見出しの言葉が変わっても、止めたままにする
            write(html, page(card("h5", "配達の人数", "c")))
            check("あとから足したカードも、担当と一緒に記録に残る", until(lambda: {"h1", "h2", "h3", "h5"} <= set(saved()["配達"]["cards"]) and "c" in saved()["配達"]["owners"]), str(saved()))
            watch("a")
            write(html, page(card("h5", "配達の人数", "c"), heading="【お届け】いつから始めるか"))
            r = watch("a")
            check("棚上げ中に見出しを書き換えても、過ぎた期限で進まない", "期限切れ" not in r.stdout and watch("a", "--started", "h1").returncode != 0, r.stdout)
            tab.reload()
            box.wait_for()
            check("ページでも隠れたままで、棚上げ中の欄は 1 つ", not one("h1").is_visible() and not one("h5").is_visible() and box.count() == 1 and "4 件" in box.inner_text(), box.first.inner_text())
            box.locator("button", has_text="今すぐ戻す").click()
            box.wait_for(state="detached")
            check("戻すと、新しい見出しの話題に入る", one("h1").is_visible() and tab.locator('.rh-shelf-btn[title*="「お届け」"]').count() == 1)
            check("戻ったあとも、止めているあいだに過ぎた期限では進まない", "期限切れ" not in watch("a").stdout)
            write(html, page())

            # 戻す日が来た話題を、別の画面で棚上げし直したあとに、古い画面から「見た」が届く
            call("PUT", "shelf", {"topic": "配達", "reason": "もう少し先", "until": tomorrow})
            code = call("PUT", "shelf", {"topic": "配達", "seen": True})[0]
            check("古い画面からの「見た」では、新しい棚上げを戻さない", code == 200 and saved()["配達"].get("back", "") == "", str(saved()))
            check("戻すかどうかは、true と false だけを受ける", call("PUT", "shelf", {"topic": "配達", "back": "false"})[0] == 400 and "back" not in saved()["配達"])

            # 全部に答えて片付けた話題
            write(os.path.join(feedback, KEY + ".json"), json.dumps({"key": KEY, "items": [
                {"id": i, "判断": "A", "持ち主": "a", "時刻": "2026-01-01T00:00:00.000Z"} for i in ("old", "h1", "h2", "h3")]}))
            check("棚上げ中のカードを片付けられる", sorted(call("PUT", "tidy", {"page": "/"})[1].get("moved") or []) == ["h1", "h2", "h3"])
            tab.reload()
            box.wait_for()
            check("カードが無くなっても、棚上げ中の欄に残る", "0 件" in box.inner_text() and box.locator("button", has_text="カードを表示").count() == 0, box.inner_text())
            box.locator("button", has_text="今すぐ戻す").click()
            box.wait_for(state="detached")
            check("カードが無くても戻せる", saved()["配達"]["back"] != "")

            # カードを指した URL
            write(html, page().replace("</section>", '<div style="height:1600px"></div></section>'))
            spot = lambda rid: tab.evaluate("id => { const b = document.querySelector('[data-review-id=' + id + ']').getBoundingClientRect(); return b.top >= 0 && b.top < innerHeight / 2; }", rid)  # noqa: E731
            tab.goto("about:blank")
            tab.goto(BASE + "#o1")
            check("「#カードの ID」で、そのカードの所が開く", until(lambda: spot("o1"), 5) and tab.evaluate("document.activeElement.dataset.reviewId") == "o1")
            tab.evaluate("scrollTo(0, 0)")
            tab.evaluate("location.hash = '#o1'")
            check("同じカードをもう一度指しても移る", until(lambda: spot("o1"), 5) and "#" not in tab.url, tab.url)
            call("PUT", "shelf", {"topic": "看板 & のぼり", "reason": "先に試食会", "until": None})
            fresh = browser.new_context(viewport={"width": 1280, "height": 860}).new_page()
            fresh.on("pageerror", lambda e: errors.append(str(e)))
            fresh.goto(BASE + "#o1")
            fresh.wait_for_selector(".rh-shelf-item")
            fresh.wait_for_timeout(1500)
            check("棚上げ中のカードを指すと、戻さずに出す", fresh.locator('[data-review-id="o1"]').is_visible() and saved()["看板 & のぼり"].get("back", "") == "")

            before = '{"topics": {"店内": null}}'
            for broken in ("{", before, '{"topics": []}', "[]"):
                write(shelf_path, broken)
                codes = (watch("a").returncode, call("PUT", "shelf", {"topic": "配達", "reason": "x", "until": None})[0], read(shelf_path) == broken)
                check(f"棚上げの記録が壊れていたら、期限で進めず、上書きもしない: {broken}", codes == (2, 400, True), str(codes))
            check("ページのエラーは無い", not errors, str(errors))
            browser.close()
        new = os.path.join(root, "new")
        os.makedirs(os.path.join(new, "_review"))
        write(os.path.join(new, "index.html"), page())
        both = [threading.Thread(target=_put_shelf, args=(os.path.join(new, "_review"), KEY, {"topic": t, "reason": "同時"})) for t in ("配達", "店内")]
        # 読んでから書くまでを長くして、2 つが重なるようにする
        real = serve._read_shelf
        serve._read_shelf = lambda *a: (real(*a), time.sleep(0.3))[0]
        for t in both:
            t.start()
        for t in both:
            t.join()
        serve._read_shelf = real
        check("保存先のフォルダがまだ無くても、同時の棚上げが両方残る", set(real(os.path.join(new, "_review"), KEY)) == {"配達", "店内"})

        write(os.path.join(new, "_review", "feedback", f"{KEY}.notify-a.json"),
              json.dumps({"via": "command", "target": log, "owner": "a", "key": KEY, "commands": [[log, "first", "{message}"]]}))
        os.environ["REVIEW_HUB_PUSH_SETTLE"] = "30"
        serve._push(os.path.join(new, "_review"), KEY)
        check("答えがまだ 1 件も無い質問箱でも、棚上げをすぐ通知する", len(sent("first")) == 1, str(sent("first")))
    finally:
        server.terminate()
        server.wait(timeout=10)
        if shutil.which("trash"):
            subprocess.run(["trash", root], capture_output=True)
        else:
            print(f"一時フォルダを残しました: {root}")
    print(f"{sum(results)} / {len(results)} 件が OK")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
