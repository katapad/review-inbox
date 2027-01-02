"""Orca のボットが Items に登録した作業を読み、「全案件」の表の行にする。tasks.py が使う。

Items は、依頼者がボットに頼んだ作業や、ボットが依頼者の返事を待っていることの一覧である。GitHub の Issue にも質問箱のカードにも
なっていない作業は、ここにしか無い。読むだけで、Items には書き込まない。Orca を使っていない PC では、行は 1 つも出ない。

バックグラウンドで読み、EVERY 秒のあいだ使い回す。
"""
import collections
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import threading
import time

EVERY = 60
LONG = 600  # 右の欄に出す文の長さの上限


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def plain(text):
    """チャット向けの太字の記号と、続いた空行を外す。"""
    text = re.sub(r"\n\s*\n+", "\n", str(text or "").replace("**", "")).strip()
    return text if len(text) <= LONG else text[:LONG - 1] + "…"


def working(item):
    return any(link.get("kind") == "dispatch" and link.get("state") == "working" for link in item.get("links") or [])


def state_of(item):
    """状態・ラベル・理由・いつからか（ミリ秒）。"""
    status, at = item.get("status"), item.get("updatedAt") or 0
    asked, wait = item.get("question") or {}, item.get("wait") or {}
    if status == "needs_you":
        return "owner", "返事待ち", plain(asked.get("text")) or "ボットが返事を待っています", (asked.get("asked") or {}).get("at") or at
    if working(item):
        return "running", "作業中", "エージェントが作業しています", at
    if status == "waiting":
        return "others", "ほかを待っている", plain(wait.get("text")) or "何を待っているかは、書かれていません", wait.get("at") or at
    if status == "in_progress":
        return "stuck", "進行中のまま", "進行中になっていますが、いま作業しているエージェントはいません", at
    return "stuck", "予定", "まだ始めていません", at


class BotItems:
    def __init__(self, command):
        self.command = command  # orca の場所を返す関数
        self.lock = threading.Lock()
        self.at = 0.0
        self.busy = False
        self.kept = {}  # ボットの名前 → 開いている Items
        self.homes_at = 0.0
        self.homes = {}

    def _ask(self, *args):
        """orca bot の答え。読めなければ None。"""
        orca = self.command()
        if not orca:
            return None
        try:
            r = subprocess.run([orca, "bot", *args, "--json"], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
            got = json.loads(r.stdout.decode("utf-8", "replace"))
            return got.get("result") if isinstance(got.get("result"), dict) else None
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
            return None

    def _items(self, bot):
        items, cursor = [], None
        for _ in range(20):
            got = self._ask("item", "list", "--bot", bot, "--limit", "100", *(["--cursor", str(cursor)] if cursor else []))
            if got is None:
                return None
            items += [i for i in got.get("items") or [] if isinstance(i, dict) and i.get("number") and i.get("title")]
            cursor = got.get("nextCursor") or got.get("cursor")
            if not cursor:
                break
        return items

    def _read(self):
        try:
            got = self._ask("list")
            if got is not None:
                names = [b["name"] for b in got.get("bots") or [] if isinstance(b, dict) and b.get("name")]
                with concurrent.futures.ThreadPoolExecutor(4) as pool:
                    found = dict(zip(names, pool.map(self._items, names)))
                # 読めなかったボットは、前に読めた分を残す
                self.kept = {n: self.kept.get(n, []) if items is None else items for n, items in found.items()}
        finally:
            with self.lock:
                self.at = time.time()
                self.busy = False

    def now(self):
        """ボットの名前 → 開いている Items。"""
        with self.lock:
            if not self.busy and time.time() - self.at > EVERY:
                self.busy = True
                threading.Thread(target=self._read, daemon=True).start()
        return self.kept

    def homes_of(self, roots):
        """ボットの名前 → 担当している質問箱のフォルダ。

        ボットのフォルダの中の質問箱を先に選ぶ。無ければ、そのボットを通知先にいちばん多く登録している質問箱にする。"""
        if time.time() - self.homes_at > EVERY:
            counts, own = collections.defaultdict(collections.Counter), {}
            for root in roots:
                bot = load(os.path.join(os.path.dirname(root), "bot.json"))
                if isinstance(bot, dict) and bot.get("name"):
                    own[bot["name"]] = root
                for path in glob.glob(os.path.join(glob.escape(root), "_review", "feedback", "*.notify-*.json")):
                    target = load(path)
                    target = str(target.get("target") or "") if isinstance(target, dict) else ""
                    if target.startswith("bot:"):
                        counts[target[4:]][root] += 1
            self.homes = {**{bot: c.most_common(1)[0][0] for bot, c in counts.items()}, **own}
            self.homes_at = time.time()
        return self.homes

    def open_chat(self, number):
        """その作業を受け持つボットのチャットを、Orca で前に出す。開けたら True。"""
        for bot, items in self.kept.items():
            for item in items:
                chat = (item.get("chat") or {}).get("id")
                if item["number"] == number and chat:
                    return self._ask("chats", "open", str(chat), "--bot", bot, "--focus") is not None
        return False
