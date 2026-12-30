"""portal.py（全部の質問箱をまとめるページ）の試験。ブラウザは使わない。

    python3 scripts/portaltest.py

一時フォルダに質問箱を作り、1 つだけ止めたまま、残りを serve.py で起動する。ポータルを別のポートで前に動かし、
一覧・まだ答えていない数・止まっている質問箱・並び順の保存・通知を押したときの頼みを確認する。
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
<section><div class="rh-grid">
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

results = []


def check(name, ok, detail=""):
    results.append(ok)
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
           "REVIEW_INBOX_PORTAL_NO_OPEN": "1", "REVIEW_INBOX_PORTAL_ALL": "1", "REVIEW_HUB_QUIET": "1", "REVIEW_HUB_DESKTOP_NOTIFY": "0"}
    # launchd から起動したときと同じく、言語の設定を外す
    env = {k: v for k, v in env.items() if k != "LANG" and not k.startswith("LC_")}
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

        r = subprocess.run([sys.executable, os.path.join(live, "_review", "serve.py"), "--open-tab", target], env=env,
                           capture_output=True, text=True, timeout=20)
        _, state = call("GET", "/api/state")
        check("通知を押すと、serve.py がポータルに頼む", r.returncode == 0 and state["focus"]["seq"] == 2, str(state.get("focus")))

        _, state = call("GET", "/api/state")
        age = state["focus"].get("age")
        check("頼みを受けてからの秒数を返す。閉じていたアプリが通知で開いたときに使う", isinstance(age, (int, float)) and age < 20, str(age))
        code, res = call("POST", "/api/focus", {"url": "http://127.0.0.1:52999/index.html"})
        _, state = call("GET", "/api/state")
        check("左の列に無い質問箱の頼みは断り、serve.py に Chrome で開かせる",
              code == 200 and res.get("ok") is False and state["focus"]["seq"] == 2, str(res))

        code, html = call("GET", "/")
        check("ページにアプリの設定ファイルへのリンクがある", code == 200 and 'rel="manifest"' in html)
        code, manifest = call("GET", "/manifest.webmanifest")
        check("アプリの設定ファイルは JSON で、名前と表示の形がある",
              code == 200 and manifest.get("name") == "Review Inbox Portal" and manifest.get("display") == "standalone", str(code))
        code, css = call("GET", "/theme.css")
        check("見た目の色のファイルを配る", code == 200 and "--b-resin" in css, str(code))
        code, _ = call("GET", "/../scripts/portal.py")
        check("ページのフォルダの外のファイルは配らない", code == 404, str(code))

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
