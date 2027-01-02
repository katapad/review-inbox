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
TODAY = "{0.tm_mon}/{0.tm_mday}".format(time.localtime())
ALL_TABS = [TODAY + " に確認する", "全部", "2 週間以上動いていない", TODAY + " に動いた"]
BAG = "紙袋の 2 案から選ぶ"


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
    look = f'<section><h2>【袋】{BAG}</h2><div class="rh-grid">' + "".join(
        f'<article class="rh-card" data-review-id="{i}" data-review-kind="look" data-review-owner="{base.OWNER}"><h3>{title}</h3><div class="rh-shots"><img src="x.svg" alt=""></div></article>'
        for i, title in (("b1", "茶色の袋"), ("b2", "白い袋"))) + "</div></section>"
    with open(os.path.join(shop, "index.html"), "w", encoding="utf-8") as f:
        f.write(html.replace("<body>", '<body><div style="height:1500px"></div>').replace("<section><details", look + "<section><details").replace("<head>", '<head><meta charset="utf-8">').replace("</head>", '<link rel="stylesheet" href="_review/review-hub.css"></head>')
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
            pills.first.wait_for()
            tab.wait_for_function("document.querySelector('.pt-table').contentDocument.querySelector('[data-f=all] b').textContent === '12'")
            tabs = [x.split("\n")[0] for x in t.locator("[data-f]").all_inner_texts()]
            check("⌘0 で表が開き、きょうの日付の「確認する」に、全部の案件のまだ答えていないカードが並ぶ", pressed() == ALL_TABS[0] and pills.count() == 5 and tabs == ALL_TABS, str([pills.all_inner_texts(), tabs]))
            order = [x.split("\n")[0] for x in pills.all_inner_texts()]
            check("図ではなく、番号の付いた一覧で、急ぎから順に並ぶ。見た目の 2 案は 1 行になる", t.locator(".tl .no").all_inner_texts() == list("12345") and order[:2] == ["急ぎのカード"] * 2
                  and order.count(BAG) == 1 and not t.locator("#kpis").is_visible(), str(order))
            check("1 番の作業を選んだ状態で始まる", sel.count() == 1 and pane.locator("h3").inner_text() == name() == order[0] and pane.locator(".nav span").inner_text() == "1 / 5")

            tab.wait_for_timeout(5600)
            tab.keyboard.press("j")
            check("行を読み直したあとも、何番目かを正しく出す", pane.locator(".nav span").inner_text() == "2 / 5", pane.locator(".nav span").inner_text())
            tab.keyboard.press("k")
            tab.keyboard.press("2")
            check("2 で全部の作業が並ぶ", pressed() == "全部" and pills.count() == 12 and t.locator("#kpis").is_visible(), str(pills.count()))
            check("名前の記号は、そのままの文字で出る", t.locator(".pill", has_text='<b>棚</b>の"高さ"').count() == 1)
            tab.keyboard.press("3")
            check("3 で、2 週間以上動いていない作業だけになる", pills.count() == 1 and name() == "看板の文字", str(pills.all_inner_texts()))
            tab.keyboard.press("2")
            item = lambda x: tab.locator(".pt-item", has_text=x)  # noqa: E731
            hidden = lambda: [x.split("\n")[1] for x in tab.locator(".pt-hidden").all_inner_texts()]  # noqa: E731
            seen_eyes = lambda: [x for x in ("shop", "bakery") if item(x).locator(".pt-eye").bounding_box()["width"] > 10]  # noqa: E731
            number = lambda x: t.locator(f"[data-f={x}] b").inner_text()  # noqa: E731

            def eye(x, **how):
                item(x).hover()
                item(x).locator(".pt-eye").click(**how)
                tab.mouse.move(800, 5)

            def shows(n):
                """表に並ぶ作業が n 件になるまで待つ。左の列と表は、別々に描き直すため。"""
                try:
                    tab.wait_for_function("n => document.querySelector('.pt-table').contentDocument.querySelectorAll('.chart .pill').length === n", arg=n)
                    tab.wait_for_timeout(100)
                    return True
                except Exception:
                    return False
            tab.mouse.move(800, 5)
            check("目のアイコンは、マウスを重ねるまで出ない", seen_eyes() == [], str(seen_eyes()))
            item("bakery").hover()
            check("重ねた行にだけ出る", seen_eyes() == ["bakery"], str(seen_eyes()))
            eye("bakery", modifiers=["Alt"])
            check("Option を押しながら押すと、その案件だけになる。上の件数も、その案件の件数になる", shows(2) and number("all") == "2" and hidden() == ["shop"], str([number("all"), hidden()]))
            check("そのあいだは、表示している案件にだけ目を出しておく", seen_eyes() == ["bakery"], str(seen_eyes()))
            eye("shop", modifiers=["Alt"])
            check("別の案件を Option で押すと、その案件に替わる", shows(10) and hidden() == ["bakery"], str(hidden()))
            eye("bakery")
            check("そのまま別の案件の目を押すと、その案件も足せる", shows(12) and hidden() == [], str(hidden()))
            eye("bakery")
            eye("shop")
            check("表示している案件の目を全部押すと、全部に戻る。隠した記録は残らない", shows(12) and hidden() == [] and not any(x["off"] for x in call("GET", "/api/tasks", port=PORTAL)[1]["projects"]))
            eye("bakery", modifiers=["Alt"])
            shows(2)
            tab.keyboard.press("3")
            check("目を押してすぐ、表のキーを使える。当てはまる作業が無ければ、そう伝える", pressed() == "2 週間以上動いていない" and "表示している案件には" in t.locator("#plot").inner_text(), t.locator("#plot").inner_text())
            tab.keyboard.press("s")
            check("選んだ作業が無いときの S で、全部の案件に戻る", shows(1) and name() == "看板の文字")
            tab.keyboard.press("2")
            shows(12)
            tab.keyboard.press("s")
            only = hidden() if shows(10) else None
            tab.keyboard.press("s")
            check("S で、選んだ作業の案件だけになる。もう一度押すと戻る", only == ["bakery"] and shows(12), str(only))

            places = tab.locator(".pt-list .pt-name").all_inner_texts()
            eye("shop")
            check("目を押すと、その案件が表と件数から消える", shows(2) and number("all") == "2" and "「shop」を隠しました" in toast.inner_text(), toast.inner_text())
            check("左の列では並びも件数も変わらず、斜線の付いた目が出たままになる", tab.locator(".pt-list .pt-name").all_inner_texts() == places and seen_eyes() == ["shop"]
                  and item("shop").locator(".pt-slash").is_visible() and item("shop").locator(".pt-n").inner_text() == "4", str(seen_eyes()))
            item("shop").locator(".pt-eye").focus()
            tab.wait_for_timeout(3300)
            check("左の列を作り直しても、目に入ったキーは外れない", tab.evaluate("document.activeElement.classList.contains('pt-eye')"))
            tab.keyboard.press("Enter")
            check("目の上の Enter で戻せる", shows(12) and hidden() == [], str(hidden()))
            check("キーは目に入ったままになる", tab.evaluate("document.activeElement.classList.contains('pt-eye')"))
            eye("shop")
            shows(2)
            item("bakery").click()
            tab.locator("iframe[title=bakery]").wait_for()
            check("質問箱を開いているあいだは、目も、隠した見た目も出さない", tab.locator(".pt-eye, .pt-hidden").count() == 0)
            tab.keyboard.press("Meta+0")
            tab.reload()
            tab.locator(".pt-hidden").wait_for()
            tab.keyboard.press("2")
            check("隠した案件は、読み直しても隠れたまま。読み直してすぐ、表のキーを使える", pressed() == "全部" and shows(2) and hidden() == ["shop"], str(hidden()))
            tab.keyboard.press("Meta+k")
            tab.keyboard.type("看板")
            tab.keyboard.press("Enter")
            check("⌘K で隠した案件の作業を選ぶと、その案件だけを表示する", shows(10) and name() == "看板の文字" and hidden() == ["bakery"], str([name(), hidden()]))
            eye("shop")
            shows(2)
            eye("shop")
            check("全部の案件に戻ってから、目を押すと戻る", shows(12) and hidden() == [], str(hidden()))
            t.locator(".pill", has_text="看板の文字").click()
            tab.keyboard.press("o")
            left = hidden() if shows(2) else None
            eye("shop")
            check("O で、選んだ作業の案件を隠す", left == ["shop"] and shows(12), str(left))
            tab.keyboard.press("Meta+Backslash")
            item("bakery").hover()
            box = item("bakery").locator(".pt-eye").bounding_box()
            eye("bakery")
            check("左の列を閉じていても、重ねると目が出て、押せる", box["width"] == 20 and shows(10), str(box))
            eye("bakery")
            shows(12)
            tab.keyboard.press("Meta+Backslash")
            t.locator("[data-k=stuck]").click()
            check("状態の件数を押すと、その状態を隠す", pills.count() == 6, str(pills.count()))
            t.locator("[data-k=stuck]").click()

            tab.keyboard.press("1")
            t.locator(".pill", has_text=BAG).click()
            tab.keyboard.press("z")
            t.locator("#toast", has_text="明日まで外しました").wait_for()
            check("Z で、明日まで外す。残りは 4 件で、次の作業を選ぶ", pills.count() == 4 and "明日まで外しました" in toast.inner_text() and sel.count() == 1 and away(BAG), toast.inner_text())
            check("外しても、質問箱の件数は変わらない", tab.locator(".pt-item", has_text="shop").locator(".pt-n").inner_text() == "4")
            tab.keyboard.press("5")
            check("5 で外した作業が並び、戻す時刻が出る", pills.count() == 1 and "5:00 に戻ります" in pane.inner_text(), pane.inner_text())
            tab.keyboard.press("z")
            t.locator(".none").first.wait_for()
            check("もう一度 Z で戻る", not away(BAG) and "外した作業はありません" in t.locator("#plot").inner_text())

            tab.keyboard.press("1")
            first = t.locator(".pill", has_text="急ぎのカード").first
            first.click()
            owner = pane.locator(".ppj").inner_text()
            tab.keyboard.press("Shift+Z")
            dialog = t.locator("#shelve")
            check("⇧Z で、話題を棚上げする窓が開く", "「配達」を棚上げする" in dialog.inner_text() and "カード 2 件" in dialog.inner_text())
            tab.keyboard.type("jz2 試食会が先")
            check("窓の中の文字は、キー操作にならない", dialog.is_visible() and pressed() == ALL_TABS[0] and pills.count() == 5)
            dialog.locator("[type=submit]").click()
            dialog.wait_for(state="hidden")
            check("棚上げすると、表から消えて、左の列の件数も減る", pills.count() == 3 and [r for r in rows() if r.get("shelf")][0]["shelf"]["reason"] == "jz2 試食会が先")
            tab.keyboard.press("5")
            check("棚上げした話題は、外した作業に、理由と一緒に出る", "試食会が先" in pane.inner_text() and owner.endswith(pane.locator(".ppj").inner_text().split("\n")[-1]), pane.inner_text())
            tab.keyboard.press("z")
            t.locator(".none").first.wait_for()
            check("戻すと、件数に戻る", not any(r.get("shelf") for r in rows()))

            tab.keyboard.press("2")
            t.locator(".pill", has_text=BAG).click()
            tab.keyboard.press("x")
            t.locator(".pill", has_text="看板の文字").click(modifiers=["Meta"])
            check("X と ⌘ を押しながらのクリックで、まとめて選べる", t.locator("#cbN").inner_text() == "2")
            t.locator("[data-away-many]").click()
            tab.wait_for_function("document.querySelector('.pt-table').contentDocument.querySelector('[data-f=out] b')?.textContent === '2'")
            check("まとめて外せる", pills.count() == 10 and not t.locator("#cmdbar").is_visible())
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

            # 続けて外す。外した行の次の行が選ばれる
            tab.keyboard.press("1")
            shows(5)
            listed = [p.get_attribute("data-id") for p in pills.all()]
            pills.nth(2).click()
            tab.keyboard.press("z")
            shows(4)
            check("3 番目を外すと、次の作業が選ばれる", sel.get_attribute("data-id") == listed[3], str([listed, sel.get_attribute("data-id")]))
            call("PUT", "/api/away", {"ids": [listed[2]], "on": False}, port=PORTAL)
            shows(5)
            # まとめて外すのに失敗したとき
            asked = []
            tab.route("**/api/away", lambda r: (asked.append(r.request.post_data_json["ids"]), r.abort() if len(asked) == 1 else r.continue_()))
            for i in (1, 2):
                pills.nth(i).click(modifiers=["Meta"])
            pills.nth(4).hover()
            tab.keyboard.press("z")
            t.locator("#toast", has_text="外せませんでした").wait_for()
            check("まとめて外すのに失敗しても、選んだまま残る", t.locator("#cbN").inner_text() == "2")
            tab.keyboard.press("z")
            shows(3)
            check("もう一度押すと、同じ作業を外す", len(asked) == 2 and asked[0] == asked[1] == listed[1:3] and not t.locator("#cmdbar").is_visible(), str(asked))
            tab.unroute("**/api/away")
            call("PUT", "/api/away", {"ids": listed[1:3], "on": False}, port=PORTAL)
            shows(5)
            pills.nth(0).click(modifiers=["Meta"])
            tab.keyboard.press("3")
            check("絞り込みを替えて見えなくなった作業は、選択から外れる", not t.locator("#cmdbar").is_visible())

            # まとめて棚上げする。shop の「配達」は 2 枚のうち 1 枚だけを選び、GitHub の Issue も混ぜる
            tab.keyboard.press("2")
            many = ["聞きたいだけのカード", BAG, "看板の文字"]
            for x in many:
                t.locator(".pill", has_text=x).first.click(modifiers=["Meta"])
            shop_first = next(r["project"] for r in rows() if r["name"] == many[0]) == next(r["project"] for r in rows() if r["name"] == BAG)
            owner_of = lambda: {(os.path.basename(os.path.dirname(r["project"])), r["topic"]) for r in rows() if r.get("shelf")}  # noqa: E731
            tab.keyboard.press("Shift+Z")
            text = dialog.inner_text()
            check("まとめて選んで ⇧Z を押すと、選んだカードの話題を全部棚上げする窓が開く", "2 つの話題を棚上げする" in text and "カード 4 件" in text and "配達" in text and "袋" in text, text)
            check("選んでいないのに一緒に外れるカードと、棚上げできない作業を伝える", "選んでいない 1 件も" in text and "急ぎのカード" in text and "1 件は、質問箱のカードではない" in text, text)
            tab.keyboard.type("試食会が先")
            dialog.locator("[type=submit]").click()
            dialog.wait_for(state="hidden")
            where = "shop" if shop_first else "bakery"
            check("まとめて棚上げできる。棚上げできない作業は、選んだまま残る", owner_of() == {(where, "配達"), ("shop", "袋")} and t.locator("#cbN").inner_text() == "1"
                  and not t.locator("#cbShelve").is_visible(), str(owner_of()))
            tab.keyboard.press("Escape")
            tab.keyboard.press("5")
            shows(2)
            tab.keyboard.press("Home")
            tab.keyboard.press("x")
            tab.keyboard.press("j")
            tab.keyboard.press("x")
            check("外した作業だけを選ぶと、ボタンは「戻す」になる", t.locator("#cbAway").inner_text() == "戻す")
            tab.keyboard.press("z")
            t.locator(".none").first.wait_for()
            check("まとめて Z で、棚上げから戻る", owner_of() == set() and not t.locator("#cmdbar").is_visible())
            tab.keyboard.press("1")
            shows(5)
            tab.keyboard.press("Home")
            tab.keyboard.press("x")
            tab.keyboard.press("j")
            tab.keyboard.press("x")
            t.locator("[data-shelve-many]").click()
            check("画面の下のボタンからも、棚上げの窓が開く", dialog.is_visible())
            # 2 つ目の棚上げだけが失敗したとき
            calls = []
            tab.route("**/api/shelf", lambda r: (calls.append(r.request.post_data_json["id"]), r.abort() if len(calls) == 2 else r.continue_()))
            tab.keyboard.type("試食会が先")
            dialog.locator("[type=submit]").click()
            t.locator("#toast", has_text="残りの 1 つ").wait_for()
            dialog.locator("[type=submit]").click()
            dialog.wait_for(state="hidden")
            check("途中で失敗しても、もう一度押すと残りだけを送る", len(calls) == 3 and calls[0] != calls[1] == calls[2] and len(owner_of()) == 2, str(calls))
            tab.unroute("**/api/shelf")
            back = lambda: [call("PUT", "/api/shelf", {"id": r["project"], "topic": r["topic"], "back": True}, port=PORTAL) for r in rows() if r.get("shelf")]  # noqa: E731
            back()
            # 1 つ目を送っているあいだにキャンセルして、別の話題の窓を開いたとき
            tab.keyboard.press("1")
            shows(5)
            held = []
            tab.route("**/api/shelf", lambda r: held.append(r))
            first_two = [next(p for p in pills.all() if p.get_attribute("data-id").startswith("card:" + x)) for x in (shop, bakery)]
            for x in first_two:
                x.click(modifiers=["Meta"])
            tab.keyboard.press("Shift+Z")
            tab.keyboard.type("やめる")
            dialog.locator("[type=submit]").click()
            tab.wait_for_timeout(200)
            dialog.locator("[data-cancel]").click()
            tab.keyboard.press("Escape")
            pills.last.click()
            tab.keyboard.press("Shift+Z")
            tab.keyboard.type("別の話題")
            held[0].continue_()
            t.locator("#toast", has_text="キャンセルしたので").wait_for()
            check("途中でキャンセルすると、残りは送らず、あとから開いた窓も閉じない", len(held) == 1 and len(owner_of()) == 1 and dialog.is_visible()
                  and dialog.locator("textarea").input_value() == "別の話題", str([len(held), owner_of()]))
            dialog.locator("[data-cancel]").click()
            tab.unroute("**/api/shelf")
            for r in rows():
                if r.get("shelf"):
                    call("PUT", "/api/shelf", {"id": r["project"], "topic": r["topic"], "back": True}, port=PORTAL)
            tab.wait_for_function("!document.querySelector('.pt-table').contentDocument.querySelector('[data-f=out]')", timeout=9000)
            tab.keyboard.press("Escape")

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
            t.locator(".pill", has_text=BAG).click()
            tab.keyboard.press("Enter")
            inbox = tab.frame_locator("iframe[title=shop]")
            inbox.locator(".rh-viewer").wait_for()
            check("Enter で、その質問箱が開き、見た目のカードは見る画面で出る", not tab.locator(".pt-table").is_visible()
                  and tab.locator(".pt-item[aria-current=true]").get_attribute("data-id").startswith(shop))
            tab.keyboard.press("Escape")
            tab.keyboard.press("Meta+0")
            tab.locator(".pt-table").wait_for()
            sel.wait_for()
            check("質問箱の中からも ⌘0 で表に戻り、同じ作業を選んだままになる", tab.locator(".pt-table").is_visible() and name() == BAG)
            tab.keyboard.press("k")
            check("戻ってすぐ J・K が使える", name() != BAG)
            eye("shop", modifiers=["Alt"])
            tab.wait_for_timeout(300)
            t.locator(".pill", has_text=BAG).click()
            check("まとめた見た目の案は、詳細に 1 つずつ並ぶ", pane.locator("[data-card]").all_inner_texts() == ["茶色の袋", "白い袋"])
            t.locator(".pill", has_text="急ぎのカード").click()
            pane.locator("[data-open]").click()
            tab.wait_for_timeout(600)
            moved = next(f for f in tab.frames if f.url.startswith(f"http://127.0.0.1:{SHOP}/"))
            at_card = """() => { const b = document.querySelector('[data-review-id=a3]').getBoundingClientRect();
                return b.top >= 0 && b.bottom <= innerHeight && document.activeElement.dataset.reviewId === 'a3'; }"""
            check("「質問箱で答える」を押すと、そのカードの所で質問箱が開く", moved.evaluate(at_card), moved.url)
            moved.evaluate("scrollTo(0, 0)")
            tab.keyboard.press("Meta+0")
            tab.locator(".pt-table").wait_for()
            tab.wait_for_timeout(100)
            tab.keyboard.press("Enter")
            tab.wait_for_timeout(900)
            check("同じカードをもう一度開いても、そのカードの所へ移る", moved.evaluate(at_card))
            tab.keyboard.press("Meta+0")

            # 1 回開いた質問箱のサーバーが止まっているあいだに、表から開いたとき
            down = []

            def state(route):
                body = route.fetch().json()
                for x in body["pages"]:
                    x["alive"] = x["alive"] and not (down and x["root"] == bakery)
                route.fulfill(json=body)
            tab.route("**/api/state", state)
            eye("bakery", modifiers=["Alt"])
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

            # 質問箱へ切り替えたあと、ページを押さなくても、キーが質問箱に届く
            keyed = browser.new_page(viewport={"width": 1600, "height": 1000})
            keyed.set_default_timeout(6000)
            keyed.on("pageerror", lambda e: errors.append(str(e)))
            keyed.goto(f"http://127.0.0.1:{PORTAL}/")
            keyed.locator(".pt-item[data-id]").first.wait_for()
            shop_row = keyed.locator(f'.pt-item[data-id^="{shop}"]')
            shop_key = "Meta+" + shop_row.get_attribute("data-key")[1:]

            def lands(go):
                """go で質問箱を出してから J を押し、質問箱の中のカードへ移るか。"""
                go()
                keyed.wait_for_function("document.querySelector('.pt-item[aria-current=true]')?.dataset.id.startsWith(" + json.dumps(shop) + ")")
                keyed.wait_for_timeout(600)
                box = next(f for f in keyed.frames if f.url.startswith(f"http://127.0.0.1:{SHOP}/"))
                box.locator(".rh-count").first.wait_for()
                box.evaluate("document.activeElement.blur()")
                keyed.keyboard.press("j")
                return bool(box.evaluate("document.activeElement.dataset.reviewId || ''"))

            def away_then(key):
                keyed.keyboard.press("Meta+0")
                keyed.wait_for_timeout(200)
                keyed.keyboard.press(key)

            def neighbour():
                keyed.keyboard.press("Alt+ArrowDown")
                keyed.wait_for_timeout(200)
                keyed.keyboard.press("Alt+ArrowUp")

            def help_closed():
                keyed.locator(".pt-keys-btn").click()
                keyed.keyboard.press("Escape")

            def reloaded():
                keyed.reload()
                keyed.locator(".pt-item[data-id]").first.wait_for()
                keyed.wait_for_timeout(500)
            ways = {"初めて ⌘ と数字で開く": lambda: keyed.keyboard.press(shop_key), "表から戻る": lambda: away_then(shop_key), "⌥ と矢印で移って戻る": neighbour,
                    "行を押す": lambda: (keyed.keyboard.press("Meta+0"), shop_row.click()), "左の列を閉じる": lambda: keyed.locator(".pt-fold").click(),
                    "キー操作の一覧を閉じる": help_closed, "ポータルを読み直す": reloaded}
            lost = [way for way, go in ways.items() if not lands(go)]
            check("どの方法で質問箱へ切り替えても、すぐに J・K が使える", not lost, str(lost))
            keyed.close()

            # ボットの Items の行。Orca の代わりに、読んだ結果へ 1 行足す
            sent = []

            def with_item(route):
                body = route.fetch().json()
                body["projects"].append({"id": "bot:配達係", "name": "配達係", "url": "", "root": "", "alive": False, "off": False, "now": {"text": "", "at": None, "done": []}})
                body["rows"].append({**body["rows"][0], "id": "item:7", "name": "自転車の点検", "title": "自転車の点検", "state": "owner", "tag": "返事待ち", "reason": "いつにする？", "updated": days_ago(2),
                                     "kind": "item", "asks": [], "bot": "配達係", "number": 7, "goal": "ブレーキが効く", "project": "bot:配達係", "away": None, "shelf": None, "topic": "", "url": ""})
                route.fulfill(json=body)
            bot = browser.new_page(viewport={"width": 1600, "height": 1000})
            bot.on("pageerror", lambda e: errors.append(str(e)))
            bot.route("**/api/tasks", with_item)
            bot.route("**/api/chat", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={"ok": True})))
            bot.goto(f"http://127.0.0.1:{PORTAL}/tasks.html")
            bot.locator(".chart .pill", has_text="自転車の点検").click()
            text = bot.locator("#pane").inner_text()
            check("ボットの Items の行は、聞いていることと終わりの条件を出す", all(x in text for x in ("いつにする？", "ブレーキが効く", "Orca のチャットを開く", "担当のボット")), text)
            bot.keyboard.press("Enter")
            bot.wait_for_timeout(200)
            check("Enter で、そのボットのチャットを開く", sent == [{"number": 7}], str(sent))
            bot.keyboard.press("o")
            check("左の列に無い案件は隠さない", "隠せません" in bot.locator("#toast").inner_text() and bot.locator(".chart .pill", has_text="自転車の点検").count() == 1)

            page = browser.new_page(viewport={"width": 390, "height": 800})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{PORTAL}/tasks.html")
            fits = lambda: page.locator("#pane.on").count() == 1 and page.evaluate("document.documentElement.scrollWidth <= innerWidth")  # noqa: E731
            page.locator(".tl .pill").first.click()
            check("幅の狭い画面でも、番号の付いた一覧で並び、押すと詳細が下から出る。横にはみ出さない", fits())
            page.keyboard.press("Escape")
            page.keyboard.press("2")
            page.locator(".vt .pill").first.click()
            check("幅の狭い画面の「全部」は、日数の順に 1 列に並ぶ", fits() and page.locator(".chart .pill").count() == 0)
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
