"""「全案件」の表に並べる作業を集める。portal.py が使う。

表の 1 行は、次のどれかである。

- 質問箱の、まだ答えていないカード。見た目の案は、節ごとに 1 行にまとめる
- GitHub の Issue と PR
- マージしていないコミットがあるのに PR を出していない作業ツリーと、エージェントが作業中の作業ツリー
- 担当のエージェントが scripts/now.py で書いた、いましていること・止まっていること
- Orca のボットが Items に登録した作業。読むのは botitems.py

質問箱の行は、頼まれるたびに作る。GitHub と作業ツリーは調べるのに時間がかかるので、バックグラウンドで読んで EVERY 秒のあいだ使い回す。
git fetch はしない。どのリポジトリにも書き込まない。

質問箱のフォルダが git のリポジトリの中にあれば、そのリポジトリを調べる。別の場所にあるときは、
~/.config/review-inbox/tasks.json に書く。rows には、別のツールが作った行のファイルを指定できる。
指定した質問箱では GitHub と作業ツリーを調べず、そのファイルの行を並べる。bots には、作業をこの質問箱の案件として並べるボットを書く。

    {"inboxes": {"<質問箱のフォルダ>": {"repos": ["<リポジトリのフォルダ>"], "rows": "<行の JSON>", "bots": ["<ボットの名前>"]}}}
"""
import concurrent.futures
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import botitems

EVERY = 300
BRANCH_DAYS = 30  # これより長く動いていない作業ツリーは、片付け忘れとみなして出さない
SHORT = 26
BASES = ("origin/main", "origin/master", "origin/develop", "main", "master", "develop")
# launchd から起動したときは PATH が短いので、よくある置き場所も探す
GH_PLACES = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/home/linuxbrew/.linuxbrew/bin/gh")
FAILED_CHECKS = {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"}


def iso(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).isoformat(timespec="seconds")


def seconds_of(text):
    """ISO の時刻を秒にする。読めなければ None。"""
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def short(text, limit=SHORT):
    """表の 1 行に入る名前。頭の【】を外し、「：」の前だけで意味が通る長さならそこで切る。"""
    text = re.sub(r"^(【[^】]*】)+", "", text).strip()
    head = re.split("[：:]", text)[0].strip()
    text = head if 4 <= len(head) <= limit else text
    return text if len(text) <= limit else text[:limit - 1] + "…"


# 記録の形が違うときに起きる例外。その案件だけを飛ばす
BAD_DATA = (AttributeError, KeyError, TypeError, ValueError, OverflowError)


def strings(value):
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def unread(name, error):
    """読めなかった案件の名前を返し、理由をログに残す。"""
    print(f"{name} の作業を読めません: {error!r}", file=sys.stderr, flush=True)
    return name


def row(rid, title, state, tag, updated, reason, **more):
    return {"id": rid, "name": more.pop("name", None) or short(title), "title": title, "state": state, "tag": tag,
            "updated": updated, "reason": reason, "issue": "", "url": "", "asks": [], "work": "", **more}


class FirstSeen:
    """カードがいつ質問箱に入ったか。ページには書いていないので、初めて見たときに 1 回だけ見積もり、ファイルに残す。"""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.kept = load(path, {})

    def times(self, page_id, root, page, ids):
        with self.lock:
            kept = self.kept.get(page_id) or {}
            new = [i for i in ids if i not in kept]
            if new or len(kept) > len(ids):
                # 答え終わったカードの分は残さない
                self.kept[page_id] = {**{i: kept[i] for i in ids if i in kept}, **self._guess(root, page, new)}
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                temp = f"{self.path}.{os.getpid()}.tmp"
                with open(temp, "w", encoding="utf-8") as f:
                    json.dump(self.kept, f, ensure_ascii=False, indent=1)
                os.replace(temp, self.path)
            return dict(self.kept.get(page_id) or {})

    @staticmethod
    def _guess(root, page, ids):
        """片付けの前のページのうち、そのカードがあるいちばん古いものと、カードの ID に入っている月日から見積もる。"""
        now = time.time()
        out = {i: now for i in ids}
        absent = dict.fromkeys(ids, 0.0)  # そのカードがまだ無かったと分かる、いちばん新しい時刻
        left = set(ids)
        for path in sorted(glob.glob(glob.escape(os.path.join(root, page)) + ".bak*"), key=os.path.getmtime) if ids else ():
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            for i in [i for i in left if f'"{i}"' in text]:
                out[i] = min(out[i], os.path.getmtime(path))
                left.discard(i)
            absent.update(dict.fromkeys(left, os.path.getmtime(path)))
        for i in ids:
            m = re.search(r"(?<!\d)(20\d\d)?(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", i)
            this = datetime.date.today().year
            for year in () if not m else (int(m[1]),) if m[1] else (this, this - 1):
                try:
                    at = datetime.datetime(year, int(m[2]), int(m[3]), 12).timestamp()
                except ValueError:
                    continue
                if at <= now:
                    # 月日に見えるだけの数字もある。カードがまだ無かった時刻や、半年より前の日付は使わない
                    if max(absent[i], now - 183 * 86400) < at:
                        out[i] = min(out[i], at)
                    break
        return {i: iso(t) for i, t in out.items()}


def run(args, cwd=None, timeout=30, empty_if=None):
    """コマンドの出力。失敗したら None。エラーの文に empty_if が入っていれば、失敗ではなく空とみなす。"""
    try:
        r = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode and empty_if and empty_if in r.stderr.decode("utf-8", "replace"):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def main_repo(path):
    """path を含むリポジトリの、元の作業ツリー。リポジトリの外なら None。"""
    common = (run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], path, timeout=5) or "").strip()
    return os.path.realpath(os.path.dirname(common)) if os.path.basename(common) == ".git" else None


def gh_command():
    return os.environ.get("REVIEW_INBOX_GH") or shutil.which("gh") or next((p for p in GH_PLACES if os.path.exists(p)), None)


def gh_list(what, slug, fields, *more):
    """GitHub の一覧。読めなければ None。Issue を使わない設定のリポジトリでは空。"""
    gh = gh_command()
    text = run([gh, what, "list", "-R", slug, "--json", fields, *more], empty_if="disabled issues") if gh else None
    try:
        return json.loads(text or "[]") if text is not None else None
    except ValueError:
        return None


def checks_of(pr):
    """PR の自動テスト。失敗・実行中・それ以外。"""
    checks = pr.get("statusCheckRollup") or []
    if any((c.get("conclusion") or c.get("state")) in FAILED_CHECKS for c in checks):
        return "failed"
    return "pending" if any((c.get("status") or "COMPLETED") != "COMPLETED" or c.get("state") == "PENDING" for c in checks) else ""


def issue_row(i, slug, name):
    who = "・".join(a.get("login") or "" for a in i.get("assignees") or [])
    return row(f"{slug}#{i['number']}", i["title"], "stuck", "担当あり" if who else "担当なし", i["updatedAt"],
               f"担当は {who} です。作業が進んでいるかは、GitHub で確認してください" if who else "担当が決まっていません",
               kind="issue", issue=f"#{i['number']}", url=i["url"], repo=name)


def pr_row(p, slug, name):
    checks = checks_of(p)
    state, tag, reason = ("others", "CI 待ち", "自動テストが終わるのを待っています") if checks == "pending" else \
        ("stuck", "CI が失敗", "自動テストが失敗しています") if checks == "failed" else \
        ("stuck", "下書きの PR", "下書きのままの PR です") if p.get("isDraft") else \
        ("stuck", "マージ待ち", "PR が開いたままです。マージするか閉じるかが決まっていません")
    return row(f"{slug}#{p['number']}", p["title"], state, tag, p["updatedAt"], reason, kind="pr",
               issue=f"PR #{p['number']}", url=p["url"], branch=p["headRefName"], repo=name)


def github(path, name):
    """Issue の行・PR の行・終わった PR のブランチ。読めなかったものは None。GitHub に無いリポジトリはどれも空。"""
    url = (run(["git", "remote", "get-url", "origin"], path) or "").strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", url)
    if not m:
        return {"issues": [], "prs": [], "closed": []}
    slug = m[1]
    issues = gh_list("issue", slug, "number,title,url,updatedAt,assignees", "--state", "open", "--limit", "100")
    prs = gh_list("pr", slug, "number,title,url,updatedAt,headRefName,isDraft,statusCheckRollup", "--state", "open", "--limit", "100")
    closed = gh_list("pr", slug, "headRefName", "--state", "closed", "--limit", "200")
    return {"issues": None if issues is None else [issue_row(i, slug, name) for i in issues],
            "prs": None if prs is None else [pr_row(p, slug, name) for p in prs],
            "closed": None if closed is None else [p["headRefName"] for p in closed]}


def worktree_rows(path, name):
    """元の作業ツリー以外の作業ツリー。出すかどうかは、エージェントが作業中かを見てから決める。"""
    bases = [b for b in BASES if run(["git", "rev-parse", "--verify", "-q", b + "^{commit}"], path)]
    rows = []
    for block in (run(["git", "worktree", "list", "--porcelain"], path) or "").split("\n\n")[1:]:
        info = dict(line.partition(" ")[::2] for line in block.splitlines())
        branch = info.get("branch", "").removeprefix("refs/heads/")
        place = info.get("worktree", "")
        if not branch or not os.path.isdir(place):
            continue
        ahead = int((run(["git", "rev-list", "--count", "refs/heads/" + branch, "--not", *bases, "--"], path) or "0").strip() or 0) if bases else 0
        last = (run(["git", "log", "-1", "--format=%cI", "refs/heads/" + branch, "--"], path) or "").strip()
        rows.append({"path": os.path.realpath(place), "branch": branch, "ahead": ahead, "last": last, "repo": name})
    return rows


class Repos:
    """リポジトリごとの GitHub と作業ツリー。バックグラウンドで読み、終わるまでは前に読んだ結果を返す。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.at = 0.0
        self.busy = False
        self.kept = {}
        self.mains = {}

    def main_of(self, root):
        main, at = self.mains.get(root) or (None, 0.0)
        # 見つからなかったときは、あとで git init されることもあるので、ときどき探し直す
        if not main and time.time() - at > EVERY:
            main = main_repo(root)
            self.mains[root] = (main, time.time())
        return main

    def now(self, paths):
        """調べた結果と、まだ 1 回も調べていないリポジトリがあるか。"""
        with self.lock:
            new = [p for p in paths if p not in self.kept]
            if paths and not self.busy and (new or time.time() - self.at > EVERY):
                self.busy = True
                threading.Thread(target=self._read, args=(paths,), daemon=True).start()
            return {p: self.kept[p] for p in paths if p in self.kept}, bool(new)

    def _read(self, paths):
        try:
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                for path, got in zip(paths, pool.map(self._one, paths)):
                    with self.lock:
                        self.kept[path] = got
        finally:
            with self.lock:
                self.at = time.time()
                self.busy = False

    def _one(self, path):
        name = os.path.basename(path)
        try:
            got = github(path, name)
        except (ValueError, KeyError, TypeError):
            got = {"issues": None, "prs": None, "closed": None}
        try:
            trees = worktree_rows(path, name)
        except (OSError, ValueError):
            trees = []
        # GitHub を読めなかったものは、前に読めた行を残し、読めていないことを画面に出す
        failed = any(v is None for v in got.values())
        old = self.kept.get(path) or {}
        got = {k: old.get(k) if v is None else v for k, v in got.items()}
        return {"name": name, "trees": trees, "failed": failed, **got}


def card_rows(page, seen):
    """まだ答えていないカードを、1 枚 1 行にする。1 行に答えれば 1 つ終わり、上から順に片付けられる。

    見た目の案は、節ごとに 1 行にまとめる。何枚あっても、選ぶのは 1 回だからである。棚上げ中の話題は、理由を付けて 1 行にする。"""
    looks, groups = {}, []
    for c in page["cards"]:
        if c["kind"] != "look":
            groups.append((c["id"], c["title"], [c], None))
            continue
        heading = c["section"] or c["topic"]
        # 棚上げは話題ごとなので、1 つの節に話題が 2 つあれば行も分ける
        place = (c["topic"], heading)
        if place not in looks:
            looks[place] = []
            # 行の ID は案の枚数で変えない。1 枚に答えただけで、外した記録と選択が外れてしまう
            groups.append((f"look:{c['topic']}:{heading}", re.sub(r"【[^】]*】", "", heading).strip() or c["topic"], looks[place], None))
        looks[place].append(c)
    # カードを全部片付けた話題も出す。出さないと戻せない
    groups += [("shelf:" + s["topic"], s["topic"], s["cards"], s) for s in page["shelf"]]
    rows = []
    for rid, title, cards, shelf in groups:
        look = bool(cards) and all(c["kind"] == "look" for c in cards)
        one = cards[0] if len(cards) == 1 else None
        title = one["title"] if one and not shelf else title
        first = next((c for c in cards if c["urgent"]), cards[0] if cards else {"id": "", "kind": ""})
        since = min((seen[c["id"]] for c in cards), default=(shelf or {}).get("at") or iso(time.time()))
        rows.append(row(f"card:{page['id']}:{rid}", title, "owner",
                        ("見て OK" if look else "答え待ち") + ("" if one else f" {len(cards)} 件") if cards else "カードなし",
                        since, (one or {}).get("context") or "質問箱で、答えを待っています", kind="card", name=title,
                        asks=[{"text": c["title"], "card": c["id"]} for c in cards],
                        card=first["id"], look=first["kind"] == "look", topic=shelf["topic"] if shelf else first["topic"],
                        shelf={"reason": shelf["reason"], "until": shelf["until"]} if shelf else None,
                        returned=next((page["returned"][c["id"]] for c in cards if c["id"] in page["returned"]), ""), urgent=any(c["urgent"] for c in cards)))
    return rows


def note_rows(page):
    """担当のエージェントが書いた、いましていることと、止まっていること。"""
    now = page["now"]
    rows = []
    if page.get("working"):
        text = now["text"] or "何をしているかは、まだ書かれていません"
        rows.append(row(f"run:{page['id']}", text, "running", f"{page['working']} 人が作業中", iso(time.time()), text, kind="run",
                        name=short(now["text"], 40) if now["text"] else "エージェントが作業しています"))
    for text in now["stuck"]:
        at = now["stuckAt"].get(text)
        rows.append(row(f"stuck:{page['id']}:{text}", text, "stuck", "止まっている", at if seconds_of(at) else iso(time.time()), text, kind="note"))
    return rows


def tree_rows(tree, heads, live):
    """作業中の作業ツリーは「走ってる」。マージしていないコミットがあり、PR を出したことが無ければ「止まってる」。
    heads は PR を出したことのあるブランチ。GitHub を読めず分からないときは None で、「止まってる」の行は出さない。"""
    agent = live.get(tree["path"]) or {}
    name = agent.get("name") or os.path.basename(tree["path"])
    at = agent.get("at") or seconds_of(tree["last"]) or 0
    work = f"作業ツリー {name} に、マージしていないコミットが {tree['ahead']} 件" if tree["ahead"] else f"作業ツリー {name}"
    base = {"kind": "branch", "branch": tree["branch"], "work": work, "repo": tree["repo"], "name": short(name)}
    rid = f"tree:{tree['path']}"
    if agent.get("working"):
        return [row(rid, name, "running", "作業中", iso(at or time.time()), "エージェントが作業しています", **base)]
    if not tree["ahead"] or heads is None or tree["branch"] in heads or time.time() - at > BRANCH_DAYS * 86400:
        return []
    return [row(rid, name, "stuck", "PR を出していない", iso(at),
                f"PR を出していないブランチです。マージしていないコミットが {tree['ahead']} 件あります", **base)]


def file_rows(path, page_id):
    """別のツールが作った行。質問箱のカードの行は、質問箱から作るので読み飛ばす。形の違う行も読み飛ばす。"""
    rows = []
    found = load(path, [])
    for r in found if isinstance(found, list) else []:
        if not isinstance(r, dict) or not r.get("id") or r.get("state") not in ("owner", "running", "others", "stuck"):
            continue
        asks = [a for a in r.get("asks") or [] if isinstance(a, dict)] if isinstance(r.get("asks"), list) else []
        if any(a.get("card") for a in asks) or seconds_of(r.get("updated")) is None:
            continue
        text = {k: str(r.get(k) or "") for k in ("title", "name", "tag", "reason", "issue", "url", "work", "repo")}
        url = text["url"] if text["url"].startswith(("https://", "http://")) else ""
        rows.append(row(f"file:{page_id}:{r['id']}", text["title"] or text["name"], r["state"], text["tag"], str(r["updated"]), text["reason"],
                        kind="issue" if url else "note", name=text["name"], issue=text["issue"] if url else "", url=url,
                        asks=[{"text": str(a.get("text") or "")} for a in asks], work=text["work"], repo=text["repo"]))
    return rows


def item_rows(bot, items, cards):
    """ボットの Items。質問箱のカードで聞いている作業は、カードの行があるので出さない。"""
    rows = []
    for i in items:
        state, tag, reason, at = botitems.state_of(i)
        asked = str((i.get("question") or {}).get("text") or "")
        if state == "owner" and any(c in asked for c in cards):
            continue
        rows.append(row(f"item:{bot}:{i['number']}", str(i["title"]), state, tag, iso(at / 1000), reason, kind="item", bot=bot,
                        number=i["number"], goal=botitems.plain(i.get("doneMeans"))))
    return rows


class Tasks:
    def __init__(self, config, orca=lambda: None):
        self.config = os.path.join(config, "tasks.json")
        self.seen = FirstSeen(os.path.join(config, "first-seen.json"))
        self.repos = Repos()
        self.items = botitems.BotItems(orca)

    def _plan(self, pages):
        """質問箱のページごとに、調べるリポジトリと、読み込む行のファイル。1 つのリポジトリは 1 つのページにだけ付ける。"""
        given = load(self.config, {})
        given = given.get("inboxes") if isinstance(given, dict) else None
        given = {os.path.realpath(os.path.expanduser(k)): v for k, v in given.items() if isinstance(v, dict)} if isinstance(given, dict) else {}
        plan, folders, taken = {}, set(), set()

        # 元の作業ツリーの中にある質問箱を先に選ぶ。別の作業ツリーの質問箱は、同じリポジトリのほかの質問箱が無いときだけ使う
        def outside(page):
            main = self.repos.main_of(page["root"])
            return not (main and (page["root"] + os.sep).startswith(main + os.sep))

        for page in sorted(pages, key=outside):
            plan[page["id"]] = {"repos": [], "rows": None, "bots": []}
            if page["root"] in folders:
                continue  # 同じフォルダの 2 つ目のページ
            folders.add(page["root"])
            conf = given.get(page["root"]) or {}
            plan[page["id"]]["bots"] = strings(conf.get("bots"))
            main = self.repos.main_of(page["root"])
            repos = [os.path.realpath(os.path.expanduser(r)) for r in strings(conf.get("repos")) or ([main] if main else [])]
            if isinstance(conf.get("rows"), str) and conf["rows"]:
                plan[page["id"]]["rows"] = os.path.expanduser(conf["rows"])
            else:
                plan[page["id"]]["repos"] = [r for r in repos if r not in taken and os.path.isdir(r)]
            taken.update(repos)
        return plan

    def _bots(self, pages, plan):
        """質問箱のページごとの、ボットの Items の行。どの質問箱にも当てはまらないボットは、ボットの名前を案件の名前にする。"""
        first = {}
        for page in pages:
            first.setdefault(page["root"], page["id"])
        homes = {bot: first[root] for bot, root in self.items.homes_of(sorted(first)).items() if root in first}
        homes.update({bot: page_id for page_id, x in plan.items() for bot in x["bots"]})
        cards = [c["id"] for page in pages for c in page["cards"] + [c for s in page["shelf"] for c in s["cards"]] if len(c["id"]) > 5]
        mine, alone, broken = {}, [], []
        for bot, items in self.items.now().items():
            try:
                rows = item_rows(bot, items, cards)
            except BAD_DATA as e:
                broken.append(unread(bot, e))
                continue
            home = homes.get(bot)
            if rows and not home:
                home = "bot:" + bot
                alone.append({"id": home, "name": bot, "url": "", "root": "", "alive": False, "now": {"text": "", "at": None, "done": []}})
            mine.setdefault(home, []).extend(rows)
        return mine, alone, broken

    def _rows(self, page, plan, repos, live, titles):
        """1 つの質問箱のページの行。ボットの Items は含まない。"""
        ids = [c["id"] for c in page["cards"] + [c for s in page["shelf"] for c in s["cards"]]]
        rows = card_rows(page, self.seen.times(page["id"], page["root"], page["page"], ids)) + note_rows(page)
        if plan["rows"]:
            # 別のツールも Items を行にしていることがある
            rows += [r for r in file_rows(plan["rows"], page["id"]) if r["title"] not in titles]
        for got in (repos.get(path) for path in plan["repos"]):
            if got:
                heads = None if got["prs"] is None or got["closed"] is None else {r["branch"] for r in got["prs"]} | set(got["closed"])
                rows += (got["issues"] or []) + (got["prs"] or []) + [r for t in got["trees"] for r in tree_rows(t, heads, live)]
        return rows

    def now(self, pages, live, away, off=()):
        """pages は portal.py の pages_of が返すページ。live は作業ツリーのフォルダごとのエージェント。away は外した行と、戻す時刻。off は表で隠した案件の ID。"""
        plan = self._plan(pages)
        repos, loading = self.repos.now(sorted({r for x in plan.values() for r in x["repos"]}))
        items, alone, broken = self._bots(pages, plan)
        titles = {r["title"] for found in items.values() for r in found}
        rows = []
        for page in pages:
            # 1 つの案件の記録が壊れていても、ほかの案件の行は出す
            try:
                mine = self._rows(page, plan[page["id"]], repos, live, titles)
            except BAD_DATA as e:
                broken.append(unread(page["name"], e))
                mine = []
            mine += items.get(page["id"], [])
            rows += [{**r, "project": page["id"], "away": away.get(r["id"])} for r in mine]
        rows += [{**r, "project": p["id"], "away": away.get(r["id"])} for p in alone for r in items[p["id"]]]
        return {"checked": iso(time.time()), "loading": loading, "failed": sorted(r["name"] for r in repos.values() if r["failed"]),
                "broken": [p["name"] for p in pages if p["broken"]] + broken,
                "projects": [{**{k: p[k] for k in ("id", "name", "url", "root", "alive", "now")}, "off": p["id"] in off} for p in pages + alone], "rows": rows}
