"""この PC の全部の質問箱を、1 つのウィンドウにまとめて見るページ（ポータル）を配信する。

    python3 portal.py start     # バックグラウンドでサーバーを起動する。起動済みなら何もしない
    python3 portal.py stop      # 止める
    python3 portal.py status    # 動いているかと URL を表示する
    python3 portal.py open      # 起動していなければ起動し、アプリか Chrome のタブで開く
    python3 portal.py serve     # フォアグラウンドで動かす。start がこれを呼ぶ

ポータルは、左の列に質問箱をページごとに並べ、まだ答えていないカードの数を出す。押すと右にそのページを開く。
Chrome のメニューの「キャスト、保存、共有」からアプリとしてインストールすると、Dock と Cmd+Tab に出る見込み。

並べる質問箱は、keepalive.py が見張る一覧（~/.config/review-inbox/servers.json）と、いま動いている serve.py を合わせたもの。
エージェントが新しく起動した質問箱は、依頼者が何もしなくても加わる。止まっている質問箱は「停止中」と出る。
左の列の並び順は ~/.config/review-inbox/portal.json に残す。

質問箱が出す Mac の通知を押すと、serve.py が、開く質問箱の URL をこのサーバーに送る。このサーバーは、
インストールしたアプリを開いて手前に出す。インストールしていなければ、Chrome のポータルのタブを前に出し、タブが無ければ開く。
ポータルのページは、開く質問箱を問い合わせて、右の質問箱を切り替える。ポータルが動いていないときと、左の列に無い質問箱のときは、
serve.py が、Chrome に同じページのタブがあれば前に出し、無ければ開く。
"""
import argparse
import glob
import http.server
import json
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "assets"))
from serve import OPEN_TAB, _answered, _card_info, _project_of, _write_atomic, port_open, run_info  # noqa: E402
from upgrade import running  # noqa: E402
from keepalive import temporary  # noqa: E402

PORT = int(os.environ.get("REVIEW_INBOX_PORTAL_PORT") or 52040)
CONFIG = os.path.expanduser(os.environ.get("REVIEW_INBOX_CONFIG_DIR") or "~/.config/review-inbox")
SERVERS = os.path.join(CONFIG, "servers.json")
STATE = os.path.join(CONFIG, "portal.json")
PID = os.path.join(CONFIG, "portal.pid")
LOG = os.path.expanduser("~/Library/Logs/review-inbox-portal.log")
WEB = os.path.join(REPO, "portal")
# 動いている serve.py を探すのは ps と lsof を呼ぶので重い。左の列は数秒ごとに読み直すので、結果を少しのあいだ使い回す
SCAN_EVERY = 10


def url_of(port):
    return f"http://127.0.0.1:{int(port)}/"


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Inboxes:
    """全部の質問箱の一覧。動いているかを調べる処理は重いので、SCAN_EVERY 秒ごとにまとめて調べる。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.at = 0.0
        self.roots = {}

    def _scan(self):
        roots = {}
        for row in load_json(SERVERS, []):
            if isinstance(row, dict) and isinstance(row.get("root"), str) and isinstance(row.get("port"), int):
                roots[os.path.realpath(row["root"])] = {"port": row["port"], "alive": False}
        for root, (_, port, _, _) in running().items():
            roots[root] = {"port": int(port), "alive": True}
        for root, info in roots.items():
            if not info["alive"]:
                info["alive"] = run_info(root) is not None
        # デモとテストの質問箱は、一時フォルダに作っては消すので出さない（keepalive.py が見張らないものと同じ）
        show_all = os.environ.get("REVIEW_INBOX_PORTAL_ALL")
        return {r: v for r, v in roots.items() if os.path.isdir(r) and (show_all or not temporary(r))}

    def roots_now(self):
        with self.lock:
            if time.time() - self.at > SCAN_EVERY:
                self.roots = self._scan()
                self.at = time.time()
            return dict(self.roots)

    def forget(self):
        with self.lock:
            self.at = 0.0


def pages_of(root, info):
    """root のすぐ下の、data-review-key のあるページ。ページごとに、まだ答えていないカードの数を数える。"""
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(root), "*.html"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        m = re.search(r'data-review-key\s*=\s*"([^"]+)"', text)
        if not m:
            continue
        key = m.group(1)
        cards = _card_info(text)
        items = load_json(os.path.join(root, "_review", "feedback", key + ".json"), {}).get("items") or []
        done = _answered(items)
        left = [rid for rid in cards if rid not in done]
        page = os.path.basename(path)
        out.append({
            "id": f"{root}/{page}",
            "name": _project_of(text),
            "root": root,
            "page": page,
            "url": url_of(info["port"]) + page,
            "port": info["port"],
            "alive": info["alive"],
            "left": len(left),
            "urgent": sum(1 for rid in left if cards[rid][1]),
        })
    return out


class Focus:
    """通知を押したときに開く質問箱。ページは数秒ごとに問い合わせ、番号が変わったら切り替える。
    アプリが閉じていて通知で開いたときも切り替わるように、受けた時刻も返す。"""

    def __init__(self):
        self.seq = 0
        self.url = ""
        self.at = 0.0

    def ask(self, url):
        self.seq += 1
        self.url = url
        self.at = time.time()
        return self.seq

    def state(self):
        return {"seq": self.seq, "url": self.url, "age": round(time.time() - self.at, 1) if self.at else None}


def app_path():
    """Chrome でインストールしたポータルのアプリ（.app）。Chrome は ~/Applications/Chrome Apps.localized に置き、
    Info.plist の CrAppModeShortcutURL にインストールしたページの URL を書く。"""
    for plist in glob.glob(os.path.expanduser("~/Applications/Chrome Apps*/*.app/Contents/Info.plist")):
        try:
            with open(plist, "rb") as f:
                info = plistlib.load(f)
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        url = str(info.get("CrAppModeShortcutURL") or "")
        if url.startswith(url_of(PORT)) or url.startswith(f"http://localhost:{PORT}/"):
            return os.path.dirname(os.path.dirname(plist))
    return None


def show_app():
    """インストール済みのアプリを手前に出す。無ければ、Chrome のポータルのタブを前に出し、タブが無ければ開く。
    テストでは何も開かない。"""
    if os.environ.get("REVIEW_INBOX_PORTAL_NO_OPEN"):
        return "skipped"
    app = app_path()
    if app:
        subprocess.run(["open", app], capture_output=True)
        return "app"
    subprocess.run(["osascript", "-", url_of(PORT)], input=OPEN_TAB, capture_output=True, text=True)
    return "chrome"


TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".webmanifest": "application/manifest+json", ".png": "image/png", ".svg": "image/svg+xml"}


class Handler(http.server.BaseHTTPRequestHandler):
    inboxes = Inboxes()
    focus = Focus()

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(min(n, 1 << 20)).decode("utf-8")) if n else {}
        except (ValueError, UnicodeDecodeError):
            return None

    def _local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self):
        if not self._local():
            return self._send(403, b"forbidden", "text/plain")
        path = urlsplit(self.path).path
        if path == "/api/state":
            pages = []
            for root, info in self.inboxes.roots_now().items():
                pages.extend(pages_of(root, info))
            state = load_json(STATE, {})
            return self._json(200, {"pages": pages, "order": state.get("order") or [],
                                    "focus": self.focus.state()})
        if path == "/api/ping":
            return self._json(200, {"ok": True, "app": "review-inbox-portal"})
        if path == "/theme.css":
            return self._file(os.path.join(REPO, "assets", "theme.css"))
        name = "index.html" if path == "/" else path.lstrip("/")
        if "/" in name or name.startswith("."):
            return self._send(404, b"not found", "text/plain")
        return self._file(os.path.join(WEB, name))

    def _file(self, full):
        ext = os.path.splitext(full)[1]
        if ext not in TYPES or not os.path.isfile(full):
            return self._send(404, b"not found", "text/plain")
        with open(full, "rb") as f:
            self._send(200, f.read(), TYPES[ext])

    def do_PUT(self):
        if not self._local():
            return self._send(403, b"forbidden", "text/plain")
        if urlsplit(self.path).path != "/api/order":
            return self._json(404, {"error": "not found"})
        body = self._body()
        order = body.get("order") if isinstance(body, dict) else None
        if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
            return self._json(400, {"error": "order must be a list of strings"})
        state = load_json(STATE, {})
        state["order"] = order[:500]
        os.makedirs(CONFIG, exist_ok=True)
        _write_atomic(STATE, json.dumps(state, ensure_ascii=False, indent=2))
        return self._json(200, {"ok": True})

    def do_POST(self):
        if not self._local():
            return self._send(403, b"forbidden", "text/plain")
        if urlsplit(self.path).path != "/api/focus":
            return self._json(404, {"error": "not found"})
        body = self._body()
        url = body.get("url") if isinstance(body, dict) else None
        if not isinstance(url, str) or not url.startswith("http://"):
            return self._json(400, {"error": "url is required"})
        # 通知は、新しく起動した質問箱から来ることがある。一覧を読み直して、左の列にすぐ出す
        self.inboxes.forget()
        port = urlsplit(url).port
        if not any(info["port"] == port for info in self.inboxes.roots_now().values()):
            # 左の列に無い質問箱（デモやテストの一時フォルダ）は、ポータルでは開けない。serve.py は Chrome のタブで開く
            return self._json(200, {"ok": False, "reason": "not listed"})
        seq = self.focus.ask(url)
        return self._json(200, {"ok": True, "seq": seq, "shown": show_app()})


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def alive():
    try:
        with urllib.request.urlopen(url_of(PORT) + "api/ping", timeout=2) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == "review-inbox-portal"
    except (OSError, ValueError):
        return False


def serve():
    if port_open(PORT):
        sys.exit(f"ポート {PORT} はほかのプログラムが使っています。REVIEW_INBOX_PORTAL_PORT で別のポートを指定してください")
    os.makedirs(CONFIG, exist_ok=True)
    with open(PID, "w") as f:
        f.write(str(os.getpid()))
    with Server(("127.0.0.1", PORT), Handler) as httpd:
        print(f"portal at {url_of(PORT)}", flush=True)
        httpd.serve_forever()


def start():
    remember(keep=True)
    if alive():
        print(f"ポータルは起動済みです: {url_of(PORT)}")
        return 0
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "serve"], stdout=log, stderr=log,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(50):
        if alive():
            print(f"ポータルを起動しました: {url_of(PORT)}")
            return 0
        time.sleep(0.1)
    print(f"ポータルを起動できませんでした。ログは {LOG} にあります", file=sys.stderr)
    return 1


def stop():
    # 止めたことを残す。keepalive.py は、止めたポータルを起動し直さない
    remember(keep=False)
    # pid の番号は、ポータルが止まったあとに別のプログラムが使っていることがある。ポータルが応えるときだけ止める
    if not alive():
        print("ポータルは動いていません")
        return 0
    try:
        with open(PID) as f:
            pid = int(f.read().strip())
        os.kill(pid, 15)
    except (OSError, ValueError):
        print("ポータルのプロセスが見つかりません", file=sys.stderr)
        return 1
    print("ポータルを止めました")
    return 0


def remember(keep):
    """keepalive.py が、止まったポータルを起動し直すかどうか。start で True、stop で False にする。"""
    state = load_json(STATE, {})
    if state.get("keep") is keep:
        return
    state["keep"] = keep
    os.makedirs(CONFIG, exist_ok=True)
    _write_atomic(STATE, json.dumps(state, ensure_ascii=False, indent=2))


def wanted():
    return load_json(STATE, {}).get("keep") is True


def main():
    ap = argparse.ArgumentParser(description="全部の質問箱を 1 つのウィンドウにまとめるページ（ポータル）を配信する")
    ap.add_argument("command", choices=["start", "stop", "status", "open", "serve"])
    a = ap.parse_args()
    if a.command == "serve":
        serve()
        return 0
    if a.command == "start":
        return start()
    if a.command == "stop":
        return stop()
    if a.command == "status":
        if alive():
            app = app_path()
            print(f"ポータルは動いています: {url_of(PORT)}")
            print(f"インストールしたアプリ: {app}" if app else "アプリとしてはインストールしていません。Chrome のメニューの「キャスト、保存、共有」からインストールできます")
            return 0
        print("ポータルは動いていません")
        return 3
    if a.command == "open":
        if start():
            return 1
        print("アプリを開きました" if show_app() == "app" else "Chrome で開きました")
        return 0


if __name__ == "__main__":
    sys.exit(main())
