"""portal.py（全部の質問箱をまとめるページ）の試験。ブラウザは使わない。

    python3 scripts/portaltest.py

一時フォルダに質問箱を作り、1 つだけ止めたまま、残りを serve.py で起動する。ポータルを別のポートで前に動かし、
一覧・まだ答えていない数・止まっている質問箱・並び順の保存・通知を押したときの頼みと、
「全案件」の表に並べる行・外す操作・棚上げを確認する。Orca と gh は、決まった答えを返す代わりのコマンドに替える。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PORTAL = 52941
SERVE = 52942
STOPPED = 52943
# パスに空白や日本語がある質問箱。空白が 1 つだけのパスは、空白の後ろを待ち受けの宛先と読み違えやすい
SPACED = {"one space": 52944, "空白が  3 つ ある": 52945}
OWNER = "claude-test"

PAGE = """<!doctype html><html data-review-key="{key}"><head><title>{name} 質問箱</title></head><body>
<section><h2>【配達】配達を始めるか</h2><div class="rh-grid">
<article class="rh-card" data-review-id="a1" data-review-kind="decide" data-review-owner="{o}"><h3>答えたカード</h3></article>
<article class="rh-card" data-review-id="a2" data-review-kind="decide" data-review-owner="{o}"><h3>聞きたいだけのカード</h3></article>
<article class="rh-card" data-review-id="a3" data-review-kind="approve" data-review-urgent data-review-owner="{o}"><h3>急ぎのカード</h3></article>
<article class="rh-card" data-review-id="a4" data-review-kind="report" data-review-owner="{o}"><h3>報告だけ</h3></article>
</div></section>
<section><details data-review-past data-review-tidied><summary>片付けたカード</summary><div class="rh-grid">
<article class="rh-card" data-review-id="old" data-review-kind="decide" data-review-owner="{o}"><h3>片付けたカード</h3></article>
</div></details></section>
</body></html>
"""

# 代わりの gh が返す Issue と PR
CHECK = {"status": "COMPLETED", "conclusion": "SUCCESS"}
URL = "https://github.com/komugi/shop"
ISSUES = [{"number": 1, "title": "【店】看板の文字：大きさを決める", "url": URL + "/issues/1", "updatedAt": "2026-12-01T00:00:00Z", "assignees": []}]
PRS = [{"number": n, "title": title, "url": f"{URL}/pull/{n}", "updatedAt": "2026-12-20T00:00:00Z", "headRefName": head, "isDraft": False, "statusCheckRollup": checks}
       for n, title, head, checks in ((2, "配達の地図", "map", [CHECK]), (3, "メニューの写真", "menu", [CHECK, {"status": "IN_PROGRESS", "conclusion": ""}]),
                                      (4, "予約の画面", "reserve", [{"status": "COMPLETED", "conclusion": "FAILURE"}]))]

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + ("" if ok else f"  {detail}"))


def make_inbox(base, name, key):
    root = os.path.join(base, name)
    os.makedirs(os.path.join(root, "_review", "feedback"))
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as f:
        f.write(PAGE.format(key=key, name=name, o=OWNER))
    shutil.copy(os.path.join(REPO, "assets", "serve.py"), os.path.join(root, "_review", "serve.py"))
    items = [{"id": "a1", "判断": "A"}, {"id": "a2", "判断": "聞きたい"}]
    with open(os.path.join(root, "_review", "feedback", key + ".json"), "w", encoding="utf-8") as f:
        json.dump({"key": key, "items": items}, f, ensure_ascii=False)
    return os.path.realpath(root)


def call(method, path, body=None, port=PORTAL):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if "json" in r.headers.get("Content-Type", "") else raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, None


def make_repo(root):
    """root を git のリポジトリにし、作業ツリーを 4 つ足す。PR を出していない・PR がある・作業中・コミットが無い、の 4 つ。"""
    def git(*args, cwd=root):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args], cwd=cwd, check=True, capture_output=True)
    git("init", "-b", "main")
    git("commit", "--allow-empty", "-m", "first")
    git("remote", "add", "origin", "git@github.com:komugi/shop.git")
    places = {}
    for name in ("left", "map", "busy", "same"):
        places[name] = os.path.join(os.path.dirname(root), "tree-" + name)
        git("worktree", "add", "-b", name, places[name])
        if name != "same":
            git("commit", "--allow-empty", "-m", name, cwd=places[name])
    return places


def fake_command(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"#!{sys.executable}\n{body}\n")
    os.chmod(path, 0o755)
    return path


def wait(port):
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            return True
        except urllib.error.HTTPError:
            return True
        except OSError:
            time.sleep(0.1)
    return False


def main():
    base = tempfile.mkdtemp(prefix="portaltest-")
    config = os.path.join(base, "config")
    os.makedirs(config)
    live = make_inbox(base, "live", "inbox-live")
    dead = make_inbox(base, "dead", "inbox-dead")
    spaced = {make_inbox(base, name, f"inbox-{port}"): port for name, port in SPACED.items()}
    with open(os.path.join(config, "servers.json"), "w", encoding="utf-8") as f:
        json.dump([{"root": live, "port": SERVE}, {"root": dead, "port": STOPPED}], f)
    env = {**os.environ, "REVIEW_INBOX_PORTAL_PORT": str(PORTAL), "REVIEW_INBOX_CONFIG_DIR": config,
           "REVIEW_INBOX_PORTAL_NO_OPEN": "1", "REVIEW_INBOX_PORTAL_ONLY": base, "REVIEW_HUB_QUIET": "1", "REVIEW_HUB_DESKTOP_NOTIFY": "0"}
    # launchd から起動したときと同じく、言語の設定を外す
    env = {k: v for k, v in env.items() if k != "LANG" and not k.startswith("LC_")}
    # 代わりの Orca: live の中の作業ツリーで 1 人、別の場所で live と dead の通知先のエージェントが 1 人ずつ作業中。1 人は待っている
    places = make_repo(live)
    agents = lambda *rows: [{"state": s, "address": a} for s, a in rows]  # noqa: E731
    trees = [{"path": base + "/live", "agents": agents(("working", "x:1"), ("idle", "x:2"))},
             {"path": places["busy"], "displayName": "焼き上がりの時刻", "agents": agents(("working", "x:3"))},
             {"path": "/nowhere", "agents": agents(("working", "x:live"), ("working", "x:dead"), ("working", "x:unknown"))}]
    # ボットは 3 つ。店番は live の通知先で、配達係は質問箱を持たない。休みのボットの Items は読めない
    item = lambda n, title, status, **more: {"number": n, "title": title, "status": status, "updatedAt": 1796000000000, "chat": {"id": f"chat-{n}"}, "links": [], **more}  # noqa: E731
    busy = [{"kind": "dispatch", "state": "working"}]
    shop_items = [item(1, "棚の並べ方：広い棚に替えるか", "needs_you", question={"text": "**棚**を替える？\n\n- 替える", "asked": {"at": 1795000000000}}),
                  item(2, "地図の印刷", "in_progress", links=busy), item(3, "チラシ", "in_progress"), item(4, "オーブンの修理", "waiting", wait={"text": "業者の返事待ち", "at": 1796000000000}),
                  item(5, "新しいパン", "planned", doneMeans="3 種類できる"), item(6, "カードで聞いていること", "needs_you", question={"text": "質問箱の topping-choice で聞いている"})]
    bots = {"店番": [shop_items[:4], shop_items[4:]], "配達係": [[item(7, "自転車の点検", "planned")]], "休み": None}
    env["ORCA_CLI_COMMAND"] = fake_command(os.path.join(base, "orca"), f"""import json, sys
a, bots = sys.argv[1:], {bots!r}
with open(sys.argv[0] + ".log", "a", encoding="utf-8") as f:
    f.write(json.dumps(a, ensure_ascii=False) + chr(10))
if a[0] != "bot":
    print(json.dumps({{"result": {{"worktrees": {trees!r}}}}}))
elif a[1] == "list":
    print(json.dumps({{"result": {{"bots": [{{"name": n}} for n in bots]}}}}))
elif a[1:3] == ["item", "list"]:
    pages, at = bots[a[a.index("--bot") + 1]], int(a[a.index("--cursor") + 1]) if "--cursor" in a else 0
    print(json.dumps({{"result": {{"items": pages[at], "nextCursor": str(at + 1) if at + 1 < len(pages) else None}}}} if pages else {{"ok": False}}))
else:
    print(json.dumps({{"result": {{}}}}))
""")
    answers = {"issue open": ISSUES, "pr open": PRS, "pr closed": []}
    env["REVIEW_INBOX_GH"] = fake_command(os.path.join(base, "gh"), "import json, os, sys\nif os.path.exists(sys.argv[0] + '.down'): sys.exit(1)\n"
                                          f"print(json.dumps({answers!r}[sys.argv[1] + ' ' + sys.argv[sys.argv.index('--state') + 1]]))")
    for root, key, target in ((live, "inbox-live", "x:live"), (dead, "inbox-dead", "x:dead")):
        with open(os.path.join(root, "_review", "feedback", f"{key}.notify-{OWNER}.json"), "w", encoding="utf-8") as f:
            json.dump({"via": "chat", "target": target, "owner": OWNER, "key": key, "commands": [["true"]]}, f)

    with open(os.path.join(live, "_review", "feedback", "inbox-live.notify-bot.json"), "w", encoding="utf-8") as f:
        json.dump({"via": "chat", "target": "bot:店番", "owner": "bot", "key": "inbox-live", "commands": [["true"]]}, f)

    def page_of(root):
        return next(p for p in call("GET", "/api/state")[1]["pages"] if p["root"] == root)

    procs = []
    try:
        # 1 つは待ち受けの宛先を付け、もう 1 つは付けない
        for (root, port), extra in zip(spaced.items(), ([], ["127.0.0.1"])):
            procs.append(subprocess.Popen([sys.executable, os.path.join(root, "_review", "serve.py"), str(port), root] + extra,
                                          cwd=base, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        procs.append(subprocess.Popen([sys.executable, os.path.join(live, "_review", "serve.py"), str(SERVE), live, "127.0.0.1"],
                                      cwd=live, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "portal.py"), "serve"], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        check("サーバーが起動する", all(wait(n) for n in (SERVE, PORTAL, *SPACED.values())))

        code, state = call("GET", "/api/state")
        pages = {p["root"]: p for p in (state or {}).get("pages", [])}
        check("2 つの質問箱が一覧に出る", code == 200 and live in pages and dead in pages, str(code))
        check("パスに空白や日本語があって servers.json に無い質問箱も、動いていれば一覧に出る",
              all(pages.get(root, {}).get("alive") is True and pages[root]["port"] == port for root, port in spaced.items()), str(list(pages)))
        r = subprocess.run([sys.executable, "-c", "import json, upgrade; print(json.dumps({k: v[3] for k, v in upgrade.running().items()}))"],
                           cwd=HERE, env=env, capture_output=True, text=True, timeout=20)
        found = json.loads(r.stdout or "{}")
        check("起動し直すときの引数を、パスの途中で切らずに読む",
              all(found.get(root, [])[1:] == [os.path.join(root, "_review", "serve.py"), str(port), root] + extra
                  for (root, port), extra in zip(spaced.items(), ([], ["127.0.0.1"]))), r.stderr or str(found))
        p = pages.get(live, {})
        check("動いている質問箱は動いている扱い", p.get("alive") is True, str(p))
        check("止まっている質問箱は止まっている扱い", pages.get(dead, {}).get("alive") is False, str(pages.get(dead)))
        check("まだ答えていない数は、答え・報告だけ・片付けたカードを除いた 2 件", p.get("left") == 2, str(p.get("left")))
        check("急ぎのカードを数える", p.get("urgent") == 1, str(p.get("urgent")))
        check("名前はページの題から「質問箱」を除いたもの", p.get("name") == "live", str(p.get("name")))
        check("URL はその質問箱のポートのページ", p.get("url") == f"http://127.0.0.1:{SERVE}/index.html", str(p.get("url")))

        check("作業中のエージェントを、作業ツリーの中の質問箱と、通知先を登録した質問箱で数える。待っているエージェントは数えない",
              p.get("working") == 2 and pages.get(dead, {}).get("working") == 1, str([p.get("working"), pages.get(dead, {}).get("working")]))

        check("「いま何をしているか」がまだ無ければ空", p.get("now") == {"text": "", "at": None, "stuck": [], "stuckAt": {}, "done": []}, str(p.get("now")))
        told = subprocess.run([sys.executable, os.path.join(HERE, "now.py"), live, "inbox-live", "--text", "試食会の案内を 2 案作っている",
                               "--stuck", "印刷所の見積もりが届かない", "--done", "案内のページを公開した"], capture_output=True, text=True, timeout=20)
        path = os.path.join(live, "_review", "feedback", "inbox-live.now.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["done"].insert(0, {"text": "前の日に終わったこと", "at": "2026-01-01T00:00:00.000Z"})
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        now = page_of(live)["now"]
        check("now.py で書いた文が一覧に出る。終わったことは今日の分だけ", told.returncode == 0 and now["text"] == "試食会の案内を 2 案作っている"
              and now["stuck"] == ["印刷所の見積もりが届かない"] and now["done"] == ["案内のページを公開した"], told.stderr or str(now))
        since = now["stuckAt"].get("印刷所の見積もりが届かない")
        time.sleep(0.01)
        subprocess.run([sys.executable, os.path.join(HERE, "now.py"), live, "inbox-live", "--stuck", "印刷所の見積もりが届かない", "--stuck", "小麦粉が足りない"], capture_output=True, timeout=20)
        again = page_of(live)["now"]["stuckAt"]
        check("止まり始めた時刻は、同じ文を書き直しても変わらない", since and again["印刷所の見積もりが届かない"] == since < again["小麦粉が足りない"], str(again))
        subprocess.run([sys.executable, os.path.join(HERE, "now.py"), live, "inbox-live", "--unstuck"], capture_output=True, timeout=20)
        check("--unstuck は、止まっている記録だけを消す", page_of(live)["now"]["stuck"] == [] and page_of(live)["now"]["text"] != "")
        r = subprocess.run([sys.executable, os.path.join(HERE, "now.py"), live, "inbox-live", "--text", " "], capture_output=True, text=True, timeout=20)
        check("空の文は断る", r.returncode == 2)

        # 止まっている質問箱でも棚上げできる
        ask = {"id": f"{dead}/index.html", "topic": "配達", "reason": "試食会の準備を先にするため", "until": None}
        code, _ = call("PUT", "/api/shelf", ask)
        q = page_of(dead)
        check("話題を棚上げすると、まだ答えていない数から外れ、理由と一緒に棚上げの欄に出る", code == 200 and q["left"] == 0 and q["urgent"] == 0
              and [(s["topic"], s["reason"], len(s["cards"])) for s in q["shelf"]] == [("配達", "試食会の準備を先にするため", 2)], str(q))
        check("ほかの質問箱の数は変わらない", page_of(live)["left"] == 2)
        codes = [call("PUT", "/api/shelf", b)[0] for b in ({**ask, "id": "/etc/passwd"}, {**ask, "topic": "無い話題"}, {**ask, "reason": ""}, [])]
        check("一覧に無い質問箱・無い話題・理由なしは断る", codes == [400] * 4, str(codes))
        code, _ = call("PUT", "/api/shelf", {"id": ask["id"], "topic": "配達", "back": True})
        check("戻すと、数に戻る", code == 200 and page_of(dead)["left"] == 2 and page_of(dead)["shelf"] == [])

        def table():
            for _ in range(100):
                _, got = call("GET", "/api/tasks")
                if not got["loading"]:
                    return got, {r["id"]: r for r in got["rows"] if r["project"] == f"{live}/index.html"}
                time.sleep(0.1)
            return got, {}
        got, rows = table()
        card = f"card:{live}/index.html:a3"
        r = rows.get(card) or {}
        asked = {i: r["title"] for i, r in rows.items() if r["kind"] == "card"}
        check("まだ答えていないカードは、1 枚ずつ、カードの題で「あなた待ち」の 1 行になる", asked == {f"card:{live}/index.html:a2": "聞きたいだけのカード", card: "急ぎのカード"}
              and r["state"] == "owner" and r["tag"] == "答え待ち" and r["card"] == "a3" and r["urgent"] and r["topic"] == "配達", str([asked, r]))
        r = rows.get("komugi/shop#1") or {}
        check("Issue は「止まってる」に並び、名前は【】と「：」のあとを外す", r.get("state") == "stuck" and r["name"] == "看板の文字" and r["tag"] == "担当なし", str(r))
        check("PR は、自動テストの結果で分ける", [(rows.get(f"komugi/shop#{n}") or {}).get("tag") for n in (2, 3, 4)] == ["マージ待ち", "CI 待ち", "CI が失敗"]
              and rows["komugi/shop#3"]["state"] == "others", str([rows.get(f"komugi/shop#{n}") for n in (2, 3, 4)]))
        trees = {os.path.basename(r["id"]): (r["state"], r["name"]) for r in rows.values() if r["kind"] == "branch"}
        check("作業ツリーは、作業中と、PR を出していないものだけを並べる", trees == {"tree-left": ("stuck", "tree-left"), "tree-busy": ("running", "焼き上がりの時刻")}, str(trees))
        check("いましていることも 1 行になる", (rows.get(f"run:{live}/index.html") or {}).get("name") == "試食会の案内を 2 案作っている", str(list(rows)))
        check("リポジトリに入っていない質問箱には、GitHub の行が付かない", all(r["kind"] in ("card", "run", "note", "item") for r in got["rows"] if r["project"] != f"{live}/index.html"),
              str([(r["id"], r["kind"]) for r in got["rows"] if r["project"] != f"{live}/index.html"]))

        for _ in range(50):
            got, rows = table()
            if any(r["kind"] == "item" for r in got["rows"]):
                break
            time.sleep(0.1)
        items = {r["number"]: (r["state"], r["tag"]) for r in rows.values() if r["kind"] == "item"}
        check("ボットの Items も、通知先の質問箱の案件に並ぶ。続きのページも読む", items == {1: ("owner", "返事待ち"), 2: ("running", "作業中"), 3: ("stuck", "進行中のまま"),
              4: ("others", "ほかを待っている"), 5: ("stuck", "予定"), 6: ("owner", "返事待ち")}, str(items))
        r = rows.get("item:店番:1") or {}
        check("返事を待っている Items には、聞いていることと、聞いた日が入る", r.get("reason") == "棚を替える？\n- 替える" and r["updated"].startswith("2026-11-18") and r["name"] == "棚の並べ方", str(r))
        lone = [(r["project"], r["title"]) for r in got["rows"] if r["kind"] == "item" and r["project"] != f"{live}/index.html"]
        check("質問箱の無いボットは、ボットの名前の案件になる", lone == [("bot:配達係", "自転車の点検")] and any(p["id"] == "bot:配達係" and p["name"] == "配達係" for p in got["projects"]), str(lone))
        check("質問箱の一覧には、ボットの名前の案件は増えない", len(call("GET", "/api/state")[1]["pages"]) == 4)
        codes = [call("PUT", "/api/chat", b)[0] for b in ({"number": 1}, {"number": 99}, {"number": "1"}, [])]
        with open(os.path.join(base, "orca.log"), encoding="utf-8") as f:
            opened = [json.loads(x) for x in f if "chats" in x]
        check("その作業のチャットを Orca で開ける。無い作業は断る", codes == [200, 404, 404, 404] and opened == [["bot", "chats", "open", "chat-1", "--bot", "店番", "--focus", "--json"]], str([codes, opened]))

        code, res = call("PUT", "/api/away", {"ids": [card, "komugi/shop#1"], "on": True})
        rows = table()[1]
        check("外した行に、戻す時刻が付く。質問箱の件数は変わらない", code == 200 and rows[card]["away"] == res["until"] == rows["komugi/shop#1"]["away"]
              and not rows["komugi/shop#2"]["away"] and page_of(live)["left"] == 2, str(res))
        check("戻す時刻は、次の朝 5 時", "T05:00:00" in res["until"], str(res))
        call("PUT", "/api/away", {"ids": [card], "on": False})
        rows = table()[1]
        check("戻した行だけが戻る", not rows[card]["away"] and rows["komugi/shop#1"]["away"])
        path = os.path.join(config, "portal.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["away"]["komugi/shop#1"] = "2026-01-01T05:00:00+09:00"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        check("戻す時刻を過ぎた行は戻る", not table()[1]["komugi/shop#1"]["away"])
        codes = [call("PUT", "/api/away", b)[0] for b in ({"ids": [], "on": True}, {"ids": [1], "on": True}, {"ids": ["x"]}, [])]
        check("外す頼みの形が違えば断る", codes == [400] * 4, str(codes))

        def off():
            return [p["id"] for p in call("GET", "/api/tasks")[1]["projects"] if p["off"]]
        call("PUT", "/api/off", {"id": f"{live}/index.html", "off": True})
        call("PUT", "/api/off", {"id": f"{live}/index.html", "off": True})
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        check("案件を隠せて、外した行の記録は残る", off() == doc["off"] == [f"{live}/index.html"] and "away" in doc and page_of(live)["left"] == 2, str(doc))
        call("PUT", "/api/off", {"id": f"{live}/index.html", "off": False})
        codes = [call("PUT", "/api/off", b)[0] for b in ({"id": "x"}, {"id": 1, "off": True}, [])]
        check("隠した案件を戻せる。頼みの形が違えば断る", off() == [] and codes == [400] * 3, str(codes))

        call("PUT", "/api/shelf", {"id": f"{live}/index.html", "topic": "配達", "reason": "試食会が先", "until": None})
        rows = table()[1]
        r = rows.get(f"card:{live}/index.html:shelf:配達") or {}
        check("棚上げした話題は、理由を付けて 1 行にまとめる", card not in rows and r.get("shelf") == {"reason": "試食会が先", "until": None} and len(r["asks"]) == 2, str(r))
        call("PUT", "/api/shelf", {"id": f"{live}/index.html", "topic": "配達", "back": True})

        # 別のツールが作った行。質問箱のカードの行と、形の違う行は読み飛ばす
        mine = {"state": "stuck", "updated": "2026-12-01T00:00:00Z", "title": "オーブンの買い替え", "name": "オーブン", "tag": "業者待ち"}
        with open(os.path.join(base, "rows.json"), "w", encoding="utf-8") as f:
            json.dump([{**mine, "id": "1"}, {**mine, "id": "2", "asks": [{"text": "x", "card": "a2"}]}, {**mine, "id": "3", "state": "x"}, {"id": "4"}, 5, {**mine, "id": "8", "title": "チラシ"},
                       {**mine, "id": "6", "title": 7, "name": None, "asks": ["x"], "url": "javascript:alert(1)"}], f)
        with open(os.path.join(config, "tasks.json"), "w", encoding="utf-8") as f:
            json.dump({"inboxes": {live: {"rows": os.path.join(base, "rows.json")}}}, f)
        rows = table()[1]
        check("別のツールの行を指定すると、GitHub の代わりにその行が並ぶ。Items と同じ題の行は出さない", [r["name"] for i, r in rows.items() if i.startswith("file:")] == ["オーブン", "7"] and not rows[f"file:{live}/index.html:6"]["url"]
              and not any(i.startswith("komugi") for i in rows) and card in rows, str(list(rows)))
        with open(os.path.join(config, "tasks.json"), "w", encoding="utf-8") as f:
            json.dump({"inboxes": {dead: {"repos": [live], "bots": ["配達係"]}}}, f)
        got = table()[0]
        check("ボットの作業を並べる案件を、設定で決められる", [r["project"] for r in got["rows"] if r["id"] == "item:配達係:7"] == [f"{dead}/index.html"] and len(got["projects"]) == 4)
        check("別の場所のリポジトリを質問箱に付けられる", any(r["id"] == "komugi/shop#1" for r in got["rows"]))

        import tasks
        look = lambda i, section: {"id": i, "title": "案 " + i, "kind": "look", "urgent": False, "topic": "袋", "section": section, "context": ""}  # noqa: E731
        page = {"id": "p", "shelf": [], "returned": {}, "cards": [look("b1", "【袋】紙袋の 2 案から選ぶ"), look("b2", "【袋】紙袋の 2 案から選ぶ"), look("b3", "【袋】"),
                                                                  {**look("b4", "【袋】"), "title": "袋を変える日", "kind": "decide", "context": "紙袋の在庫は 3 日分"}]}
        got = [(r["title"], r["tag"], r["reason"]) for r in tasks.card_rows(page, {c["id"]: "2026-12-01T00:00:00Z" for c in page["cards"]})]
        ids = [r["id"] for r in tasks.card_rows(page, {c["id"]: "2026-12-01T00:00:00Z" for c in page["cards"]})]
        fewer = [r["id"] for r in tasks.card_rows({**page, "cards": page["cards"][1:]}, {c["id"]: "2026-12-01T00:00:00Z" for c in page["cards"]})]
        check("見た目の案に 1 枚だけ答えても、行の ID は変わらない", ids == fewer and len(set(ids)) == 3, str([ids, fewer]))
        mixed = {**page, "cards": [look("m1", "【袋】同じ節"), {**look("m2", "【袋】同じ節"), "topic": "箱"}]}
        check("1 つの節に話題が 2 つあれば、行を分ける", [(r["topic"], len(r["asks"])) for r in tasks.card_rows(mixed, {"m1": "2026-12-01T00:00:00Z", "m2": "2026-12-01T00:00:00Z"})] == [("袋", 1), ("箱", 1)])
        check("見た目の案は、節ごとに 1 行にまとめる。決めるカードの行には、カードの状況を出す", got == [("紙袋の 2 案から選ぶ", "見て OK 2 件", "質問箱で、答えを待っています"),
              ("案 b3", "見て OK", "質問箱で、答えを待っています"), ("袋を変える日", "答え待ち", "紙袋の在庫は 3 日分")], str(got))
        check("質問箱のカードで聞いている Items は、カードの行があるので出さない", [r["number"] for r in tasks.item_rows("店番", shop_items, ["topping-choice"])] == [1, 2, 3, 4, 5])
        os.environ["REVIEW_INBOX_GH"] = env["REVIEW_INBOX_GH"]
        repos = tasks.Repos()
        repos.kept[live] = repos._one(live)
        open(os.path.join(base, "gh.down"), "w").close()
        again = repos._one(live)
        check("GitHub を読めないときは、前に読めた行を残し、読めなかったと伝える",
              again["failed"] and len(again["issues"]) == 1 and len(again["prs"]) == 3 and not repos.kept[live]["failed"], str(again))
        first = tasks.Repos()._one(live)
        left = next(t for t in first["trees"] if t["branch"] == "left")
        check("PR を 1 回も読めていないあいだは、「PR を出していない」と言わない",
              first["prs"] is None and left["ahead"] == 1 and tasks.tree_rows(left, None, {}) == [] and len(tasks.tree_rows(left, set(), {})) == 1, str(first))

        # カードが入った日の見積もり。控えは、前の日の控えには無く、次の日の控えにはあるカードを作る
        guess = os.path.join(base, "guess")
        os.makedirs(guess)
        day = lambda n: time.time() - n * 86400  # noqa: E731
        for n, ids in ((20, '"old"'), (10, '"old" "kept"')):
            with open(os.path.join(guess, f"index.html.bak-{n}"), "w") as f:
                f.write(ids)
            os.utime(os.path.join(guess, f"index.html.bak-{n}"), (day(n), day(n)))
        md = lambda n: time.strftime("%m%d", time.localtime(day(n)))  # noqa: E731
        got = tasks.FirstSeen._guess(guess, "index.html", ["kept", f"new-{md(4)}", f"pr-{md(30)}", f"x-2020{md(5)}"])
        ages = [round((time.time() - tasks.seconds_of(t)) / 86400) for t in got.values()]
        check("カードが入った日は、控えと ID の月日から見積もる。まだ無かった日と、古すぎる日付は使わない", ages[0] == 10 and abs(ages[1] - 4) <= 1 and ages[2:] == [0, 0], str(ages))

        # 棚上げ中の話題のカードに全部答えたとき
        answers, now_path = (os.path.join(dead, "_review", "feedback", "inbox-dead" + x) for x in (".json", ".now.json"))
        with open(answers, encoding="utf-8") as f:
            kept = f.read()
        call("PUT", "/api/shelf", {"id": f"{dead}/index.html", "topic": "配達", "reason": "試食会が先", "until": None})
        with open(answers, "w", encoding="utf-8") as f:
            json.dump({"items": [{"id": i, "判断": "A"} for i in ("a1", "a2", "a3")]}, f)
        gone = lambda: next((r for r in table()[0]["rows"] if r["id"] == f"card:{dead}/index.html:shelf:配達"), {})  # noqa: E731
        r = gone()
        check("カードが残っていない話題も、棚上げ中の行に出る", r.get("tag") == "カードなし" and r.get("topic") == "配達" and r.get("card") == "", str(r))
        check("カードが残っていなくても、表から戻せる", call("PUT", "/api/shelf", {"id": f"{dead}/index.html", "topic": "配達", "back": True})[0] == 200
              and not gone())

        # 1 つの案件の記録が壊れているとき
        with open(answers, "w", encoding="utf-8") as f:
            f.write("[1]")
        got, rows = table()
        check("答えの記録が壊れた案件だけを飛ばし、読めないと伝える", got["broken"] == [page_of(dead)["name"]] and page_of(dead)["broken"] and card in rows, str(got["broken"]))
        with open(answers, "w", encoding="utf-8") as f:
            f.write(kept)
        old_now = open(now_path, encoding="utf-8").read() if os.path.exists(now_path) else "{}"
        for bad in ('{"stuck": 5, "done": 5}', "[]"):
            with open(now_path, "w", encoding="utf-8") as f:
                f.write(bad)
            check(f"いましていることの記録が壊れていても、カードは出す: {bad}", page_of(dead)["left"] == 2 and table()[0]["broken"] == [])
        with open(now_path, "w", encoding="utf-8") as f:
            f.write(old_now)
        with open(os.path.join(config, "tasks.json"), "w", encoding="utf-8") as f:
            json.dump({"inboxes": {dead: {"repos": [5], "rows": 5, "bots": 5}}}, f)
        check("表の設定の形が違っても、表は出る", card in table()[1])
        os.replace(os.path.join(config, "tasks.json"), os.path.join(config, "tasks.old"))

        def raw(method, path, body=None, **headers):
            req = urllib.request.Request(f"http://127.0.0.1:{PORTAL}{path}", data=json.dumps(body).encode() if body is not None else None, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        evil = {"Host": f"evil.example:{PORTAL}"}
        codes = [raw("GET", "/api/tasks", **evil), raw("GET", "/", **evil), raw("PUT", "/api/off", {"id": "x", "off": True}, **evil), raw("POST", "/api/focus", {"url": "http://127.0.0.1/"}, **evil)]
        check("知らない名前で届いた頼みは、全部断る", codes == [403] * 4, str(codes))
        code = raw("POST", "/api/focus", {"url": f"http://127.0.0.1:{SERVE}/index.html"}, Origin="https://evil.example")
        check("ほかのサイトから送られた頼みは断る", code == 403, str(code))
        codes = [raw("GET", "/api/tasks", Host=f"localhost:{PORTAL}"), raw("PUT", "/api/off", {"id": "x", "off": False}, Origin=f"http://127.0.0.1:{PORTAL}")]
        check("localhost と、ポータルの画面からの頼みは受ける", codes == [200, 200], str(codes))

        order = [f"{dead}/index.html", f"{live}/index.html"]
        code, _ = call("PUT", "/api/order", {"order": order})
        _, state = call("GET", "/api/state")
        check("並び順を保存して返す", code == 200 and state.get("order") == order, str(state.get("order")))
        with open(os.path.join(config, "portal.json"), encoding="utf-8") as f:
            check("並び順はファイルに残る", json.load(f).get("order") == order)
        code, _ = call("PUT", "/api/order", {"order": "x"})
        check("並び順の形が違えば断る", code == 400, str(code))

        target = f"http://127.0.0.1:{SERVE}/index.html?card=a3"
        code, res = call("POST", "/api/focus", {"url": target})
        _, state = call("GET", "/api/state")
        check("開く質問箱の頼みを受ける", code == 200 and state["focus"]["seq"] == 1 and state["focus"]["url"] == target, str(state.get("focus")))
        code, _ = call("POST", "/api/focus", {"url": "file:///etc/passwd"})
        check("http でない URL は断る", code == 400, str(code))
        codes = [call("POST", "/api/focus", {"url": u})[0] for u in ("http://127.0.0.1:999999/", "http://127.0.0.1:x/", "http://[")]
        check("URL の形が違っても、応答を返して断る", codes == [400] * 3, str(codes))

        r = subprocess.run([sys.executable, os.path.join(live, "_review", "serve.py"), "--open-tab", target], env=env,
                           capture_output=True, text=True, timeout=20)
        _, state = call("GET", "/api/state")
        check("通知を押すと、serve.py がポータルに頼む", r.returncode == 0 and state["focus"]["seq"] == 2, str(state.get("focus")))

        _, state = call("GET", "/api/state")
        age = state["focus"].get("age")
        check("頼みを受けてからの秒数を返す。閉じていたアプリが通知で開いたときに使う", isinstance(age, (int, float)) and age < 20, str(age))
        call("POST", "/api/focus", {"url": f"http://evil.example:{SERVE}/index.html#a3"})
        _, state = call("GET", "/api/state")
        check("ほかの PC の住所を頼まれても、この PC の質問箱を開く", state["focus"]["url"] == f"http://127.0.0.1:{SERVE}/index.html#a3", str(state["focus"]))
        code, res = call("POST", "/api/focus", {"url": "http://127.0.0.1:52999/index.html"})
        _, state = call("GET", "/api/state")
        check("左の列に無い質問箱の頼みは断り、serve.py に Chrome で開かせる",
              code == 200 and res.get("ok") is False and state["focus"]["seq"] == 3, str(res))

        code, html = call("GET", "/")
        check("ページにアプリの設定ファイルへのリンクがある", code == 200 and 'rel="manifest"' in html)
        code, manifest = call("GET", "/manifest.webmanifest")
        check("アプリの設定ファイルは JSON で、名前と表示の形がある",
              code == 200 and manifest.get("name") == "Review Inbox Portal" and manifest.get("display") == "standalone", str(code))
        code, css = call("GET", "/theme.css")
        check("見た目の色のファイルを返す", code == 200 and "--b-resin" in css, str(code))
        code, _ = call("GET", "/../scripts/portal.py")
        check("ページのフォルダの外のファイルは返さない", code == 404, str(code))

        r = subprocess.run([sys.executable, os.path.join(HERE, "portal.py"), "stop"], env=env, capture_output=True, text=True, timeout=20)
        with open(os.path.join(config, "portal.json"), encoding="utf-8") as f:
            state = json.load(f)
        check("stop で止め、起動し直さない印を残す", r.returncode == 0 and state.get("keep") is False and state.get("order") == order,
              r.stdout + str(state))
        r = subprocess.run([sys.executable, os.path.join(HERE, "portal.py"), "start"], env=env, capture_output=True, text=True, timeout=20)
        with open(os.path.join(config, "portal.json"), encoding="utf-8") as f:
            state = json.load(f)
        check("start で起動し、起動し直す印を残す", r.returncode == 0 and state.get("keep") is True and wait(PORTAL), r.stdout + r.stderr)
        subprocess.run([sys.executable, os.path.join(HERE, "portal.py"), "stop"], env=env, capture_output=True, timeout=20)
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        subprocess.run(["trash", base], capture_output=True)
    print(f"{sum(results)} / {len(results)} 通過")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
