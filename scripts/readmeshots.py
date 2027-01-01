"""README の画面写真を撮り直す。

    uv run --with playwright python scripts/readmeshots.py [--out docs/images]

一時フォルダにデモを 2 つ作り、ポート 52055・52056 のデモとポート 52045 のポータルを起動する。質問箱・見る画面・
比べる画面はダークとライトで撮る。macOS では、ポータルを Chrome のアプリのウィンドウで開き、ウィンドウの枠ごと撮る。
撮り終えたら止めて、一時フォルダを消す。ふだんのデモとポータルには触らない。

ポータルは、この PC で動いている質問箱と案の一覧を全部並べる。ほかの案件の名前が写らないよう、一覧の API の
レスポンスから、一時フォルダのデモのページだけを残して撮る。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEMO_PORT, DEMO2_PORT, PORTAL_PORT = 52055, 52056, 52045
DEMO = f"http://127.0.0.1:{DEMO_PORT}"
PORTAL = f"http://127.0.0.1:{PORTAL_PORT}"
# 画面写真の上のピンの位置と文。位置は、画面写真の幅と高さに対する割合
PINS = ((0.68, 0.36, "パンの写真をもう少し明るく"), (0.1, 0.95, "値段の文字を大きく"))


def demo(*args):
    r = subprocess.run([sys.executable, os.path.join(HERE, "demo.py"), *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"demo.py {' '.join(args)} が失敗しました:\n{r.stderr}")


def rename(path, old, new):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new))


def wait_up(url, proc):
    for _ in range(100):
        if proc.poll() is not None:
            raise SystemExit(f"ポータルが止まりました:\n{proc.stderr.read()}")
        try:
            with urllib.request.urlopen(url, timeout=1):
                return
        except OSError:
            time.sleep(0.1)
    raise SystemExit(f"起動しません: {url}")


# タイトルに引数の文字を含むウィンドウの番号を返す。screencapture -l でそのウィンドウだけを撮るのに使う
WINDOW_ID_JS = """
ObjC.import('CoreGraphics');
function run(argv) {
  const list = ObjC.castRefToObject($.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly, 0));
  for (let i = 0; i < list.count; i++) {
    const w = list.objectAtIndex(i);
    if ((ObjC.unwrap(w.objectForKey('kCGWindowName')) || '').indexOf(argv[0]) >= 0) {
      return String(ObjC.unwrap(w.objectForKey('kCGWindowNumber')));
    }
  }
  return '';
}
"""


def demo_only(keep):
    """一覧の API のレスポンスから、keep の (フォルダ, ページ) だけを残す。並び順はポータルが名前で決める"""
    def handle(route):
        state = route.fetch().json()
        state["pages"] = [p for p in state.get("pages", []) if (p.get("root"), p.get("page")) in keep]
        route.fulfill(status=200, content_type="application/json", body=json.dumps(state, ensure_ascii=False))
    return handle


def shoot_app(p, out, keep, profile):
    """ポータルを Chrome のアプリのウィンドウで開き、ウィンドウの枠ごと撮る。macOS と Google Chrome が必要"""
    ctx = p.chromium.launch_persistent_context(
        profile, channel="chrome", headless=False, color_scheme="dark", locale="ja-JP", no_viewport=True,
        ignore_default_args=["--no-sandbox"],
        args=[f"--app={PORTAL}/", "--window-position=120,120", "--window-size=1280,820"])
    try:
        ctx.route("**/api/state", demo_only(keep))
        pg = ctx.pages[0]
        pg.reload()
        pg.wait_for_selector(".pt-item", timeout=60000)
        pg.wait_for_timeout(3000)
        wid = subprocess.run(["osascript", "-l", "JavaScript", "-e", WINDOW_ID_JS, "Review Inbox Portal"],
                             capture_output=True, text=True).stdout.strip()
        if not wid:
            raise SystemExit("ポータルのウィンドウが見つかりません")
        path = os.path.join(out, "portal-app.png")
        subprocess.run(["screencapture", "-x", "-o", "-l" + wid, path], check=True)
        # Retina では 2 倍の大きさで撮れる。README で見るには幅 1600 で足りる
        subprocess.run(["sips", "-Z", "1600", path], check=True, capture_output=True)
        print(path)
        ctx.unroute_all(behavior="ignoreErrors")
    finally:
        ctx.close()


def shoot(ctx, out, scheme, d1, d2):
    def save(pg, name):
        path = os.path.join(out, f"{name}-{scheme}.png")
        pg.screenshot(path=path)
        print(path)

    # 質問箱
    pg = ctx.new_page()
    pg.goto(DEMO + "/inbox.html")
    pg.wait_for_timeout(1200)
    save(pg, "inbox")

    # 並べて比べる画面。次の見る画面で立てるピンが写らないよう、先に撮る
    pg = ctx.new_page()
    pg.goto(DEMO + "/index.html#compare=s0-0,s0-1,s0-2")
    pg.wait_for_timeout(1500)
    save(pg, "compare")

    # 1 案ずつ見る画面。ピンを 2 つ立てる
    pg = ctx.new_page()
    pg.goto(DEMO + "/index.html#view=s0-0/1")
    pg.wait_for_timeout(1500)
    for fx, fy, text in PINS:
        box = pg.locator(".rh-v-img").bounding_box()
        pg.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        pg.keyboard.type(text)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(300)
    pg.mouse.move(5, 790)
    save(pg, "view")


def main():
    ap = argparse.ArgumentParser(description="README の画面写真を撮り直す")
    ap.add_argument("--out", default=os.path.join(REPO, "docs", "images"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="readmeshots-") as tmp:
        tmp = os.path.realpath(tmp)
        d1, d2 = os.path.join(tmp, "komugido"), os.path.join(tmp, "komugido-app")
        cfg = os.path.join(tmp, "config")
        os.makedirs(cfg)
        env = dict(os.environ, REVIEW_INBOX_PORTAL_PORT=str(PORTAL_PORT), REVIEW_INBOX_CONFIG_DIR=cfg,
                   REVIEW_INBOX_PORTAL_ONLY=tmp, REVIEW_INBOX_PORTAL_NO_OPEN="1")
        portal = subprocess.Popen([sys.executable, os.path.join(HERE, "portal.py"), "serve"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            wait_up(PORTAL + "/api/ping", portal)
            with sync_playwright() as p:
                browser = p.chromium.launch()
                for scheme in ("dark", "light"):
                    # ピンが前の撮影の分から続かないよう、毎回まっさらに作り直す
                    demo("start", "--dir", d1, "--port", str(DEMO_PORT))
                    demo("start", "--dir", d2, "--port", str(DEMO2_PORT))
                    rename(os.path.join(d2, "inbox.html"), "<title>こむぎ堂の質問箱</title>",
                           "<title>こむぎ堂 店舗アプリの質問箱</title>")
                    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme=scheme,
                                              locale="ja-JP")
                    shoot(ctx, a.out, scheme, d1, d2)
                    ctx.close()
                browser.close()
                # ポータルには、1 つ目のデモの 2 ページと、2 つ目のデモの質問箱だけを並べる
                if sys.platform == "darwin":
                    keep = {(d1, "inbox.html"), (d1, "index.html"), (d2, "inbox.html")}
                    shoot_app(p, a.out, keep, os.path.join(tmp, "chrome-profile"))
                else:
                    print("macOS ではないので、ポータルの写真は撮りません")
        finally:
            # どれかの停止に失敗しても、残りは止める
            portal.terminate()
            try:
                portal.wait(timeout=10)
            except subprocess.TimeoutExpired:
                portal.kill()
            for d in (d1, d2):
                if os.path.isdir(d):
                    subprocess.run([sys.executable, os.path.join(HERE, "demo.py"), "stop", "--dir", d],
                                   capture_output=True)


if __name__ == "__main__":
    main()
