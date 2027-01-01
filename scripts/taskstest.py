"""「全案件」の表を、ポータルの中で確認する。

    uv run --with playwright python scripts/taskstest.py

一時フォルダに質問箱を 2 つと git のリポジトリを 1 つ作り、自分のサーバーとポータルを起動する。Orca と gh は、決まった答えを返す
代わりのコマンドに替える。動いているポータルと、ほかの案件の質問箱には触らない。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import portaltest as base  # noqa: E402
from portaltest import call, check, fake_command, make_inbox, make_repo, results, wait  # noqa: E402

PORTAL, SHOP, BAKERY = 53846, 53847, 53848
ALL_TABS = ["今日確認する", "全部", "2 週間以上動いていない", "今日動いた"]


def days_ago(n):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - n * 86400))


def main():
    folder = os.path.realpath(tempfile.mkdtemp(prefix="taskstest-"))
    config = os.path.join(folder, "config")
    os.makedirs(config)
    shop, bakery = make_inbox(folder, "shop", "inbox-shop"), make_inbox(folder, "bakery", "inbox-bakery")
    make_repo(shop)
    with open(os.path.join(shop, "index.html"), encoding="utf-8") as f:
        html = f.read()
    look = ('<section><h2>【袋】</h2><div class="rh-grid"><article class="rh-card" data-review-id="b1" data-review-kind="look" '
            f'data-review-owner="{base.OWNER}"><h3>袋の色</h3><div class="rh-shots"><img src="x.svg" alt=""></div></article></div></section>')
    with open(os.path.join(shop, "index.html"), "w", encoding="utf-8") as f:
        f.write(html.replace("<section><details", look + "<section><details").replace("<head>", '<head><meta charset="utf-8">').replace("</head>", '<link rel="stylesheet" href="_review/review-hub.css"></head>')
                .replace("</body>", '<script src="_review/review-hub.js"></script></body>'))
    for asset in ("review-hub.js", "review-hub.css"):
        shutil.copy(os.path.join(os.path.dirname(HERE), "assets", asset), os.path.join(shop, "_review"))
    with open(os.path.join(shop, "x.svg"), "w", encoding="utf-8") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30" fill="#c96"/></svg>')
    issues = [{**base.ISSUES[0], "updatedAt": days_ago(40)}, {**base.ISSUES[0], "number": 9, "title": "<b>棚</b>の\"高さ\"", "updatedAt": days_ago(3)}]
    answers = {"issue open": issues, "pr open": [{**p, "updatedAt": days_ago(0)} for p in base.PRS], "pr closed": []}
    env = {**os.environ, "REVIEW_INBOX_PORTAL_PORT": str(PORTAL), "REVIEW_INBOX_CONFIG_DIR": config, "REVIEW_INBOX_PORTAL_NO_OPEN": "1",
           "REVIEW_INBOX_PORTAL_ONLY": folder, "REVIEW_HUB_QUIET": "1", "REVIEW_HUB_DESKTOP_NOTIFY": "0",
           "ORCA_CLI_COMMAND": fake_command(os.path.join(folder, "orca"), "print('{\"result\": {\"worktrees\": []}}')"),
           "REVIEW_INBOX_GH": fake_command(os.path.join(folder, "gh"), "import json, sys\n"
                                           f"print(json.dumps({answers!r}[sys.argv[1] + ' ' + sys.argv[sys.argv.index('--state') + 1]]))")}
    procs = [subprocess.Popen([sys.executable, os.path.join(root, "_review", "serve.py"), str(port), root, "127.0.0.1"], env=env, cwd=root,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for root, port in ((shop, SHOP), (bakery, BAKERY))]
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "portal.py"), "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    def rows():
        return call("GET", "/api/tasks", port=PORTAL)[1]["rows"]

    def away(name):
        return next(r["away"] for r in rows() if r["name"] == name)

    try:
        check("サーバーが起動する", all(wait(n) for n in (PORTAL, SHOP, BAKERY)))
        with sync_playwright() as p:
            browser = p.chromium.launch()
            tab = browser.new_page(viewport={"width": 1600, "height": 1000})
            tab.set_default_timeout(6000)
            errors = []
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(f"http://127.0.0.1:{PORTAL}/")
            tab.locator(".pt-item[data-id]").first.wait_for()
            tab.keyboard.press("Meta+0")
            t = tab.frame_locator(".pt-table")
            pills, sel, pane, toast = t.locator(".chart .pill"), t.locator(".chart .pill.sel"), t.locator("#pane"), t.locator("#toast")
            name = lambda: sel.locator(".n").inner_text()  # noqa: E731
            pressed = lambda: t.locator("[data-f][aria-pressed=true]").inner_text().split("\n")[0]  # noqa: E731
            t.locator(".k.stuck").wait_for()
            tab.wait_for_function("document.querySelector('.pt-table').contentDocument.querySelector('[data-f=all] b').textContent === '10'")
            tabs = [x.split("\n")[0] for x in t.locator("[data-f]").all_inner_texts()]
            check("⌘0 で表が開き、「今日確認する」に、全部の案件のまだ答えていない話題が並ぶ", pressed() == "今日確認する" and pills.count() == 3 and tabs == ALL_TABS, str([pills.all_inner_texts(), tabs]))
            check("いちばん長く待っている作業を選んだ状態で始まる", sel.count() == 1 and pane.locator("h3").inner_text() == name())

            tab.wait_for_timeout(5600)
            tab.keyboard.press("j")
            check("行を読み直したあとも、何番目かを正しく出す", pane.locator(".nav span").inner_text() == "2 / 3", pane.locator(".nav span").inner_text())
            tab.keyboard.press("k")
            tab.keyboard.press("2")
            check("2 で全部の作業が並ぶ", pressed() == "全部" and pills.count() == 10, str(pills.count()))
            check("名前の記号は、そのままの文字で出る", t.locator(".pill", has_text='<b>棚</b>の"高さ"').count() == 1)
            tab.keyboard.press("3")
            check("3 で、2 週間以上動いていない作業だけになる", pills.count() == 1 and name() == "看板の文字", str(pills.all_inner_texts()))
            tab.keyboard.press("2")
            t.locator("[data-pj]", has_text="bakery").click()
            check("案件のボタンで、その案件だけに絞れる。もう一度押すと戻る", pills.count() == 1)
            t.locator("[data-pj]", has_text="bakery").click()
            check("絞り込みを解くと、全部に戻る", pills.count() == 10)
            t.locator("[data-k=stuck]").click()
            check("状態の件数を押すと、その状態を隠す", pills.count() == 4, str(pills.count()))
            t.locator("[data-k=stuck]").click()

            tab.keyboard.press("1")
            t.locator(".pill", has_text="袋の色").click()
            tab.keyboard.press("z")
            toast.wait_for()
            check("Z で、明日まで外す。残りは 2 件で、次の作業を選ぶ", pills.count() == 2 and "明日まで外しました" in toast.inner_text() and sel.count() == 1 and away("袋の色"), toast.inner_text())
            check("外しても、質問箱の件数は変わらない", tab.locator(".pt-item", has_text="shop").locator(".pt-n").inner_text() == "3")
            tab.keyboard.press("5")
            check("5 で外した作業が並び、戻す時刻が出る", pills.count() == 1 and "5:00 に戻ります" in pane.inner_text(), pane.inner_text())
            tab.keyboard.press("z")
            t.locator(".none").first.wait_for()
            check("もう一度 Z で戻る", not away("袋の色") and "外した作業はありません" in t.locator("#plot").inner_text())

            tab.keyboard.press("1")
            first = t.locator(".pill", has_text="配達").first
            first.click()
            owner = pane.locator(".ppj").inner_text()
            tab.keyboard.press("Shift+Z")
            dialog = t.locator("#shelve")
            check("⇧Z で、話題を棚上げする窓が開く", "「配達」を棚上げする" in dialog.inner_text() and "カード 2 件" in dialog.inner_text())
            tab.keyboard.type("jz2 試食会が先")
            check("窓の中の文字は、キー操作にならない", dialog.is_visible() and pressed() == "今日確認する" and pills.count() == 3)
            dialog.locator("[type=submit]").click()
            dialog.wait_for(state="hidden")
            check("棚上げすると、表から消えて、左の列の件数も減る", pills.count() == 2 and [r for r in rows() if r.get("shelf")][0]["shelf"]["reason"] == "jz2 試食会が先")
            tab.keyboard.press("5")
            check("棚上げした話題は、外した作業に、理由と一緒に出る", "試食会が先" in pane.inner_text() and owner.endswith(pane.locator(".ppj").inner_text().split("\n")[-1]), pane.inner_text())
            tab.keyboard.press("z")
            t.locator(".none").first.wait_for()
            check("戻すと、件数に戻る", not any(r.get("shelf") for r in rows()))

            tab.keyboard.press("2")
            t.locator(".pill", has_text="袋の色").click()
            tab.keyboard.press("x")
            t.locator(".pill", has_text="看板の文字").click(modifiers=["Meta"])
            check("X と ⌘ を押しながらのクリックで、まとめて選べる", t.locator("#cbN").inner_text() == "2")
            t.locator("[data-away-many]").click()
            tab.wait_for_function("document.querySelector('.pt-table').contentDocument.querySelector('[data-f=out] b')?.textContent === '2'")
            check("まとめて外せる", pills.count() == 8 and not t.locator("#cmdbar").is_visible())
            tab.keyboard.press("5")
            box = t.locator(".chart .lanes").bounding_box()
            tab.mouse.move(box["x"] + 2, box["y"] + 2)
            tab.mouse.down()
            tab.mouse.move(box["x"] + box["width"] - 2, box["y"] + box["height"] - 50, steps=4)
            tab.mouse.up()
            check("空いた所のドラッグで、四角にかかった作業を選ぶ", t.locator("#cbN").inner_text() == "2", t.locator("#cbN").inner_text())
            tab.keyboard.press("Escape")
            check("Esc で、選択をやめる", t.locator(".picked").count() == 0)
            call("PUT", "/api/away", {"ids": [r["id"] for r in rows() if r["away"]], "on": False}, port=PORTAL)
            tab.wait_for_function("!document.querySelector('.pt-table').contentDocument.querySelectorAll('.chart .pill').length", timeout=9000)
            check("ほかで戻した行も、ページを読み直さずに反映する", True)

            tab.keyboard.press("1")
            tab.keyboard.press("Meta+k")
            tab.keyboard.type("看板")
            check("⌘K で、いまの絞り込みに無い作業も探せる", t.locator("#cmdlist .it").count() == 1)
            tab.keyboard.press("Enter")
            check("Enter で、その作業を選んで詳細を出す", name() == "看板の文字" and "GitHub で #1 を開く" in pane.inner_text(), pane.inner_text())
            before = name()
            tab.keyboard.press("j")
            tab.keyboard.press("k")
            check("J・K で移れる", name() == before or sel.count() == 1)
            inside = lambda: t.locator("body").evaluate("() => { const a = document.activeElement; return a.id + ' ' + getComputedStyle(a).visibility; }")  # noqa: E731
            seen = set()
            for _ in range(8):
                tab.keyboard.press("Tab")
                seen.add(inside())
            check("Tab を押し続けても、閉じた検索の欄にキーが入らない", not any("cmdq" in x or "hidden" in x for x in seen), str(seen))
            t.locator(".pill", has_text="看板の文字").click()
            tab.keyboard.press("?")
            check("? でキー操作の一覧が開く", t.locator("#help.on").count() == 1)
            tab.keyboard.press("Escape")

            tab.keyboard.press("1")
            t.locator(".pill", has_text="袋の色").click()
            tab.keyboard.press("Enter")
            inbox = tab.frame_locator("iframe[title=shop]")
            inbox.locator(".rh-viewer").wait_for()
            check("Enter で、その質問箱が開き、見た目のカードは見る画面で出る", not tab.locator(".pt-table").is_visible()
                  and tab.locator(".pt-item[aria-current=true]").get_attribute("data-id").startswith(shop))
            tab.keyboard.press("Escape")
            tab.keyboard.press("Meta+0")
            tab.locator(".pt-table").wait_for()
            sel.wait_for()
            check("質問箱の中からも ⌘0 で表に戻り、同じ作業を選んだままになる", tab.locator(".pt-table").is_visible() and name() == "袋の色")
            tab.keyboard.press("j")
            check("戻ってすぐ J・K が使える", name() != "袋の色")
            t.locator("[data-pj]", has_text="shop").click()
            t.locator(".pill", has_text="配達").click()
            pane.locator("[data-card=a3]").click()
            tab.wait_for_timeout(600)
            moved = next(f for f in tab.frames if f.url.startswith(f"http://127.0.0.1:{SHOP}/"))
            check("詳細のカードの題を押すと、そのカードの所で質問箱が開く", moved.url.endswith("#a3"), moved.url)
            tab.keyboard.press("Meta+0")

            # 1 回開いた質問箱のサーバーが止まっているあいだに、表から開いたとき
            down = []

            def state(route):
                body = route.fetch().json()
                for x in body["pages"]:
                    x["alive"] = x["alive"] and not (down and x["root"] == bakery)
                route.fulfill(json=body)
            tab.route("**/api/state", state)
            t.locator("[data-pj]", has_text="shop").click()
            t.locator("[data-pj]", has_text="bakery").click()
            tab.locator(".pt-item", has_text="bakery").click()
            tab.keyboard.press("Meta+0")
            down.append(True)
            tab.wait_for_function("document.querySelector('.pt-off')", timeout=8000)
            t.locator(".pill").first.click()
            tab.keyboard.press("Enter")
            tab.locator(".pt-stopped").wait_for()
            check("サーバーが止まっている質問箱を開くと、止まっていることを伝える", not tab.locator(".pt-table").is_visible())
            down.clear()
            tab.locator("iframe[title=bakery]").wait_for(timeout=8000)
            tab.wait_for_timeout(300)
            check("サーバーが戻ると、押したカードの所で開く", any(f.url.endswith("#a3") and str(BAKERY) in f.url for f in tab.frames), str([f.url for f in tab.frames]))

            page = browser.new_page(viewport={"width": 390, "height": 800})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{PORTAL}/tasks.html")
            page.locator(".vt .pill").first.click()
            check("幅の狭い画面では 1 列に並び、押すと詳細が下から出る。横にはみ出さない", page.locator("#pane.on").count() == 1
                  and page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            check("ページのエラーは無い", not errors, str(errors))
            browser.close()
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait(timeout=10)
        subprocess.run(["trash", folder], capture_output=True)
    print(f"{sum(results)} / {len(results)} 件が OK")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
