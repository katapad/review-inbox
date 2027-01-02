"""この PC の全部の質問箱を、1 つのウィンドウにまとめて見るページ（ポータル）を配信する。

    python3 portal.py start     # バックグラウンドでサーバーを起動する。起動済みなら何もしない
    python3 portal.py stop      # 止める
    python3 portal.py status    # 動いているかと URL を表示する
    python3 portal.py open      # 起動していなければ起動し、アプリか Chrome のタブで開く
    python3 portal.py serve     # フォアグラウンドで動かす。start がこれを呼ぶ

ポータルは、左の列に質問箱をページごとに並べ、まだ答えていないカードの数を出す。押すと右にそのページを開く。
左の列のいちばん上の「全案件」を押すと、全部の案件の作業を 1 つの表に並べる。行は scripts/tasks.py が集める。
表からは、行を次の朝まで外すことと、話題の棚上げができる。外した行は portal.json に残す。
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
import datetime
import glob
import html
import http.server
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import urlsplit, urlunsplit

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "assets"))
from serve import (OPEN_TAB, _answered, _card_info, _page_key, _project_of, _held_by, _host_ok, _put_shelf, _shelf, _write_atomic,  # noqa: E402
                   port_open, run_info)
from upgrade import running  # noqa: E402
from keepalive import temporary  # noqa: E402
from tasks import Tasks  # noqa: E402
from cardcheck import about_of  # noqa: E402

PORT = int(os.environ.get("REVIEW_INBOX_PORTAL_PORT") or 52040)
CONFIG = os.path.expanduser(os.environ.get("REVIEW_INBOX_CONFIG_DIR") or "~/.config/review-inbox")
SERVERS = os.path.join(CONFIG, "servers.json")
STATE = os.path.join(CONFIG, "portal.json")
PID = os.path.join(CONFIG, "portal.pid")
LOG = os.path.expanduser("~/Library/Logs/review-inbox-portal.log")
WEB = os.path.join(REPO, "portal")
# 動いている serve.py を探すのは ps と lsof を呼ぶので重い。左の列は数秒ごとに読み直すので、結果を少しのあいだ使い回す
SCAN_EVERY = 10
# 表から外した行は、次のこの時刻に戻す。夜中に外した行が、寝ているあいだに戻るように、0 時にはしない
MORNING = 5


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
        # デモとテストの質問箱は、一時フォルダに作っては消すので出さない（keepalive.py が見張らないものと同じ）。
        # テストのポータルは、テストのフォルダの中の質問箱だけを出す。ほかの案件の質問箱には触らない
        only = os.environ.get("REVIEW_INBOX_PORTAL_ONLY")
        only = os.path.realpath(only) + os.sep if only else None
        return {r: v for r, v in roots.items() if os.path.isdir(r) and (r.startswith(only) if only else not temporary(r))}

    def roots_now(self):
        with self.lock:
            if time.time() - self.at > SCAN_EVERY:
                self.roots = self._scan()
                self.at = time.time()
            return dict(self.roots)

    def forget(self):
        with self.lock:
            self.at = 0.0


class Agents:
    """いま作業しているエージェントの数を、質問箱のフォルダごとに数える。Orca を使っている PC だけで動く。

    エージェントの作業ツリーの中に質問箱があれば、その質問箱の作業として数える。無ければ、通知先として登録してある質問箱で数える。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.at = 0.0
        self.trees = None

    @staticmethod
    def command():
        # Linux の orca は、画面読み上げの別のプログラムのことがある。Orca が環境変数で示したときだけ使う
        given = os.environ.get("ORCA_CLI_COMMAND")
        if given:
            return shutil.which(given)
        if sys.platform != "darwin":
            return None
        return shutil.which("orca") or shutil.which("/Applications/Orca.app/Contents/Resources/bin/orca")

    def _ask(self):
        orca = self.command()
        if not orca:
            return None
        try:
            r = subprocess.run([orca, "worktree", "ps", "--json", "--limit", "500"], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
            return [t for t in json.loads(r.stdout.decode("utf-8", "replace"))["result"]["worktrees"] if t.get("path")]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
            return None

    def _trees(self):
        with self.lock:
            if time.time() - self.at > SCAN_EVERY:
                self.trees = self._ask()
                self.at = time.time()
            return self.trees

    @staticmethod
    def _working(tree):
        return [a for a in tree.get("agents") or [] if a.get("state") == "working"]

    def live(self):
        """作業ツリーのフォルダ → 名前・最後に動いた時刻・作業中のエージェントがいるか。"""
        return {os.path.realpath(t["path"]): {"name": t.get("displayName"), "at": (t.get("lastActivityAt") or 0) / 1000 or None,
                                              "working": bool(self._working(t))} for t in self._trees() or []}

    @staticmethod
    def _registered(roots, agent):
        ids = {str(agent.get(k)) for k in ("address", "orcaSessionId") if agent.get(k)}
        for root in roots if ids else ():
            for path in glob.glob(os.path.join(glob.escape(root), "_review", "feedback", "*.notify-*.json")):
                target = load_json(path, {})
                if isinstance(target, dict) and target.get("target") in ids:
                    return root
        return None

    def now(self, roots):
        """質問箱のフォルダ → 作業中のエージェントの数。分からなければ None。"""
        trees = self._trees()
        if trees is None:
            return None
        counts = {}
        for place, agent in [(os.path.realpath(t["path"]), a) for t in trees for a in self._working(t)]:
            # 作業ツリーが入れ子のときに二重に数えないよう、1 人は 1 つの質問箱だけに入れる
            inside = [r for r in roots if r == place or r.startswith(place + os.sep)]
            root = inside[0] if inside else self._registered(roots, agent)
            if root:
                counts[root] = counts.get(root, 0) + 1
        return counts


def modified(*paths):
    """いちばん新しい更新の時刻（秒）。どれも無ければ None。"""
    times = []
    for path in paths:
        try:
            times.append(os.path.getmtime(path))
        except OSError:
            continue
    return max(times) if times else None


class Pages:
    """質問箱のページの中身。3 秒ごとに全部の HTML を読み解くと重いので、変わったページだけを読み直す。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.kept = {}

    def read(self, path):
        """ページの名前・キー・答えるカード。質問箱のページでなければ None。"""
        try:
            stat = os.stat(path)
            stamp = (stat.st_mtime_ns, stat.st_size)
            with self.lock:
                old = self.kept.get(path)
            if old and old[0] == stamp:
                return old[1]
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return None
        m = re.search(r'data-review-key\s*=\s*"([^"]+)"', text)
        page = {"name": _project_of(text), "key": _page_key(html.unescape(m.group(1))), "cards": _card_info(text), "about": about_of(text)} if m else None
        with self.lock:
            self.kept[path] = (stamp, page)
        return page


def today_done(now):
    """今日終わったこと。時刻は UTC で残してあるので、この PC の日付に直して比べる。"""
    today = datetime.date.today()
    out = []
    for row in now["done"] if isinstance(now.get("done"), list) else []:
        try:
            at = datetime.datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
            if at.astimezone().date() == today:
                out.append(str(row["text"]))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def pages_of(root, info, pages):
    """root のすぐ下の、data-review-key のあるページ。まだ答えていないカードは、棚上げ中の話題とそれ以外に分ける。
    記録が壊れていて読めないページは、broken を True にして、カードなしで返す。1 つの案件のために、ほかの案件まで止めない。"""
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(root), "*.html"))):
        page = pages.read(path)
        if not page:
            continue
        name = os.path.basename(path)
        base = {"id": f"{root}/{name}", "name": page["name"], "root": root, "page": name, "url": url_of(info["port"]) + name,
                "port": info["port"], "alive": info["alive"]}
        try:
            out.append({**base, "broken": False, **records_of(root, path, page)})
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            print(f"{path} の記録を読めません: {e!r}", file=sys.stderr, flush=True)
            out.append({**base, "broken": True, "left": 0, "urgent": 0, "cards": [], "shelf": [], "returned": {},
                        "now": {"text": "", "at": None, "stuck": [], "stuckAt": {}, "done": []}, "updated": modified(path)})
    return out


def records_of(root, path, page):
    """ページのまだ答えていないカード・棚上げ・いましていること。"""
    key, cards = page["key"], page["cards"]
    review_dir = os.path.join(root, "_review")
    answers = os.path.join(review_dir, "feedback", key + ".json")
    now_path = os.path.join(review_dir, "feedback", key + ".now.json")
    done = _answered(load_json(answers, {}).get("items") or [])
    shelf = _shelf(review_dir, key)
    waiting, left = {topic: [] for topic, entry in shelf.items() if not entry["back"]}, []
    for rid, c in cards.items():
        if rid in done:
            continue
        held = _held_by(shelf, rid, c.topic)
        (waiting[held] if held else left).append({"id": rid, "title": c.title, "kind": c.kind, "urgent": c.urgent, "topic": held or c.topic,
                                                  **page["about"].get(rid, {"section": "", "context": ""})})
    now = load_json(now_path, {})
    now = now if isinstance(now, dict) else {}
    return {
        "left": len(left),
        "urgent": sum(1 for c in left if c["urgent"]),
        "cards": left,
        "shelf": [{"topic": topic, "reason": shelf[topic].get("reason") or "", "until": shelf[topic].get("until"), "at": shelf[topic].get("at"),
                   "cards": held} for topic, held in waiting.items()],
        # 戻す日が来て戻ったカード → 棚上げしていた話題の名前。見たあとで消せるよう、自分で戻した話題とは分ける
        "returned": {c["id"]: topic for topic, entry in shelf.items() if entry["due"] for c in left
                     if c["topic"] == topic or c["id"] in entry["cards"]},
        "now": {"text": str(now.get("text") or ""), "at": now.get("at"),
                "stuck": [str(t) for t in now["stuck"]] if isinstance(now.get("stuck"), list) else [],
                "stuckAt": now["stuckAt"] if isinstance(now.get("stuckAt"), dict) else {}, "done": today_done(now)},
        "updated": modified(path, answers, now_path),
    }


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


def next_morning():
    now = datetime.datetime.now().astimezone()
    at = now.replace(hour=MORNING, minute=0, second=0, microsecond=0)
    return at if at > now else at + datetime.timedelta(days=1)


def away_now(state):
    """表から外してある行 → 戻す時刻。戻す時刻を過ぎた行は入れない。"""
    now = datetime.datetime.now().astimezone().isoformat()
    away = state.get("away")
    return {k: v for k, v in away.items() if isinstance(v, str) and v > now} if isinstance(away, dict) else {}


def off_now(state):
    """表で隠してある案件の ID。"""
    off = state.get("off")
    return [x for x in off if isinstance(x, str)] if isinstance(off, list) else []


class Handler(http.server.BaseHTTPRequestHandler):
    inboxes = Inboxes()
    focus = Focus()
    agents = Agents()
    pages = Pages()
    tasks = Tasks(CONFIG, Agents.command)
    state_lock = threading.Lock()  # portal.json は、並び順・外した行・隠した案件が、別々に書き換える

    def _pages(self):
        pages = [page for root, info in self.inboxes.roots_now().items() for page in pages_of(root, info, self.pages)]
        working = self.agents.now(sorted({p["root"] for p in pages}))
        counted = set()
        for p in pages:
            # 1 つのフォルダにページが 2 つ以上あるときは、最初のページにだけ付ける
            p["working"] = None if working is None else 0 if p["root"] in counted else working.get(p["root"], 0)
            counted.add(p["root"])
        return pages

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

    def _ours(self):
        """この PC の、ポータルの画面か手元のスクリプトからの頼みか。ほかのサイトを開いているブラウザからは受けない。
        名前の向き先をこの PC に変えたサイトは Host で、ほかのサイトからの送信は Origin で見分ける。"""
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        return self.client_address[0] in ("127.0.0.1", "::1") and _host_ok(host) and origin in (None, f"http://{host}")

    def do_GET(self):
        if not self._ours():
            return self._send(403, b"forbidden", "text/plain")
        path = urlsplit(self.path).path
        if path == "/api/state":
            return self._json(200, {"pages": self._pages(), "order": load_json(STATE, {}).get("order") or [],
                                    "focus": self.focus.state()})
        if path == "/api/tasks":
            return self._json(200, self.tasks.now(self._pages(), self.agents.live(), away_now(load_json(STATE, {})), off_now(load_json(STATE, {}))))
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

    def _order(self):
        body = self._body()
        order = body.get("order") if isinstance(body, dict) else None
        if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
            return self._json(400, {"error": "order must be a list of strings"})
        self._keep(lambda state: {**state, "order": order[:500]})
        return self._json(200, {"ok": True})

    def _keep(self, change):
        with self.state_lock:
            state = change(load_json(STATE, {}))
            os.makedirs(CONFIG, exist_ok=True)
            _write_atomic(STATE, json.dumps(state, ensure_ascii=False, indent=2))

    def _away(self):
        """表の行を、次の朝まで外す。on が false なら戻す。棚上げと違い、担当のエージェントには伝えない。"""
        body = self._body()
        ids = body.get("ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids) or not isinstance(body.get("on"), bool):
            return self._json(400, {"error": "ids must be a list of strings, and on must be true or false"})
        until = next_morning().isoformat(timespec="seconds")

        def change(state):
            away = {k: v for k, v in away_now(state).items() if k not in ids}
            return {**state, "away": {**away, **dict.fromkeys(ids, until)} if body["on"] else away}

        self._keep(change)
        return self._json(200, {"ok": True, "until": until if body["on"] else None})

    def _off(self):
        """案件を表から隠す。off が false なら出す。隠すのは表の中だけで、担当のエージェントには伝えない。"""
        body = self._body()
        body = body if isinstance(body, dict) else {}
        page, off = body.get("id"), body.get("off")
        if not isinstance(page, str) or not page or not isinstance(off, bool):
            return self._json(400, {"error": "id must be a string, and off must be true or false"})
        self._keep(lambda state: {**state, "off": [x for x in off_now(state) if x != page] + [page] * off})
        return self._json(200, {"ok": True})

    def _chat(self):
        """ボットの作業を受け持つチャットを、Orca で開く。"""
        body = self._body()
        number = body.get("number") if isinstance(body, dict) else None
        if not isinstance(number, int) or not self.tasks.items.open_chat(number):
            return self._json(404, {"error": "no such chat"})
        if sys.platform == "darwin" and not os.environ.get("REVIEW_INBOX_PORTAL_NO_OPEN"):
            subprocess.run(["open", "-a", "Orca"], capture_output=True)
        return self._json(200, {"ok": True})

    def _shelf(self):
        """「全案件」の表からの棚上げ。質問箱のサーバーが止まっていてもできるよう、質問箱のファイルに直接書く。"""
        body = self._body()
        body = body if isinstance(body, dict) else {}
        page = next((p for p in self._pages() if p["id"] == body.get("id")), None)
        if not page:
            return self._json(400, {"error": "no such inbox"})
        key = self.pages.read(os.path.join(page["root"], page["page"]))["key"]
        try:
            _put_shelf(os.path.join(page["root"], "_review"), key, body)
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except OSError as e:
            return self._json(500, {"error": str(e)})
        return self._json(200, {"ok": True})

    def do_PUT(self):
        if not self._ours():
            return self._send(403, b"forbidden", "text/plain")
        path = urlsplit(self.path).path
        if path == "/api/shelf":
            return self._shelf()
        if path == "/api/away":
            return self._away()
        if path == "/api/off":
            return self._off()
        if path == "/api/chat":
            return self._chat()
        if path == "/api/order":
            return self._order()
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._ours():
            return self._send(403, b"forbidden", "text/plain")
        if urlsplit(self.path).path != "/api/focus":
            return self._json(404, {"error": "not found"})
        body = self._body()
        url = body.get("url") if isinstance(body, dict) else None
        if not isinstance(url, str) or not url.startswith("http://"):
            return self._json(400, {"error": "url is required"})
        try:
            asked = urlsplit(url)
            port = asked.port
        except ValueError:
            return self._json(400, {"error": "bad url"})
        # 通知は、新しく起動した質問箱から来ることがある。一覧を読み直して、左の列にすぐ出す
        self.inboxes.forget()
        if not any(info["port"] == port for info in self.inboxes.roots_now().values()):
            # 左の列に無い質問箱（デモやテストの一時フォルダ）は、ポータルでは開けない。serve.py は Chrome のタブで開く
            return self._json(200, {"ok": False, "reason": "not listed"})
        # 送られた住所のまま開かない。質問箱のポートで受けている、この PC のページだけを開く
        seq = self.focus.ask(url_of(port) + urlunsplit(("", "", asked.path.lstrip("/"), asked.query, asked.fragment)))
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
