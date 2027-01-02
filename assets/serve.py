"""review hub を配信し、判断とコメントを保存する API を持つ。標準ライブラリだけで動く。

使い方:
    python3 serve.py [port] [root] [host]
        port … 既定 52417
        root … 配信するフォルダ。既定はこのファイルのあるフォルダ
        host … 待ち受ける住所。既定は 0.0.0.0（Tailscale を入れたスマホからも 100.… で開ける）。
               環境変数 REVIEW_HUB_HOST でも変えられる。この PC だけにするときは 127.0.0.1
        この PC と Tailscale 以外の住所からの接続は断る。REVIEW_HUB_ALLOW_LAN=1 なら同じ LAN からも受ける。

API（<dir> は配信する中の _review フォルダの場所。ふつうは <root>/_review）:
    GET    <dir>/api/ping              → {"ok": true}
    GET    <dir>/api/feedback?key=K    → 保存してある内容。無ければ {}
    PUT    <dir>/api/feedback?key=K    → <dir>/feedback/K.json に書く（一時ファイルに書いてから置き換える）
    DELETE <dir>/api/feedback?key=K    → 消す（selftest の後片付け用）
    PUT    <dir>/api/tidy?key=K        → 本文 {"page": "/index.html"}。保存で答え済みのカードを、ページの下の
                                         「片付けたカード」へ移してページを書き換える（前の版は .bak-<日時>）
    GET    <dir>/api/shelf?key=K       → {"topics": [...]}。棚上げした話題と、棚上げから戻った話題
    PUT    <dir>/api/shelf?key=K       → 本文 {"topic", "reason", "until"} で話題を棚上げする。until は戻す日（YYYY-MM-DD）か null。
                                         {"topic", "back": true} なら、いますぐ戻す。<dir>/feedback/K.shelf.json に残す
    GET    <dir>/api/status?key=K      → 持ち主ごとの 通知・既読・見張り・着手 の記録（読むだけ）

知らせ（push）: エージェントが scripts/notify.py で <dir>/feedback/K.notify-<持ち主>.json に知らせ先を
登録しておくと、PUT で その持ち主のカードに新しい答えか「聞きたい」が入ったとき、最後の PUT から
REVIEW_HUB_PUSH_DELAY 秒（既定 3）待って 1 回だけ、決まった一文を知らせ先へ送る。「聞きたい」「ほか」「待って」は、コメントを書く前の保存でも、その保存から 3 秒で送る。
答えは、保存が REVIEW_HUB_PUSH_SETTLE 秒（既定 10）止まってから、そこまでの答えをまとめて送る。担当のカードが
まだ残っていても待たない（2026-11-26 の依頼者の決定。docs/decisions.md の D-18）。送るのは別の糸で、
保存の応答は待たせない。文にはページの入力を入れない。結果は K.push-<持ち主>.json に残し、
送れなかった答えは次の機会に送り直さない。知らせ先はページからは登録も変更もできない。
key は英数字・- ・_ だけ（1〜100 文字）。ページの JS は自分の review-hub.js と同じフォルダの api/ を呼ぶので、
<root>/_review/ でも <root>/hub/_review/ でも、その隣の feedback/ に入る。
"""
import collections
import contextlib
import datetime
import functools
import glob
import html
import html.parser
import time
import ipaddress
import http.server
import json
import socket
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from urllib.parse import parse_qs, quote, unquote, urlsplit

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
API_RE = re.compile(r"^((?:/[^/]+)*)/_review/api/(ping|feedback|replies|status|tidy|push|shelf)$")
# Range の頼みのうち、1 つの範囲だけのもの。複数の範囲を頼まれたときは、ファイルを丸ごと返す
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
MAX_BODY = 2 * 1024 * 1024
write_lock = threading.Lock()
OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# 知らせの種になる判断。空（取り消し）と 報告の「見た」では送らない
NOT_PUSHED = {"", "見た"}
# 保存が止まるのを待たずに送る判断。聞きたいと、ボタンを押した時点で保存されるほか・待って
URGENT = ("聞きたい", "ほか", "待って")
MESSAGE = "{message}"
PUSH_ENV = {"CMUX_SOCKET_PATH", "CMUX_WORKSPACE_ID"}
# サーバーを起動したターミナルとセッションを表す環境変数。通知のコマンドには渡さない（_send_env）
SESSION_ENV = {"ORCA_TERMINAL_HANDLE", "ORCA_PANE_KEY", "ORCA_TAB_ID", "ORCA_WORKSPACE_ID", "ORCA_WORKTREE_ID",
               "TMUX", "TMUX_PANE", "CLAUDECODE", "CLAUDE_PID"}
SESSION_ENV_PREFIXES = ("ORCA_AGENT_", "CMUX_", "CLAUDE_CODE_", "CODEX_")
push_timers = {}
push_timers_lock = threading.Lock()
# 保存が止まるのを待って、まとめて送ろうとしている通知。(review_dir, key) → 送る予定の時刻。ページのヘッダーに残りの秒数を出す
push_hold = {}
push_locks = {}
# 通知の判定をしたことのある (review_dir, key)。_sweep_pushes が 1 分ごとに確認し直し、取りこぼした通知を拾う
push_known = set()


def _log(text):
    if not os.environ.get("REVIEW_HUB_QUIET"):
        print(text, file=sys.stderr, flush=True)


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path, text, mode=None):
    """書きかけのファイルを読まれないよう、隣の一時ファイルに書いてから置き換える。"""
    fd, tmp = tempfile.mkstemp(prefix=".rh.", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _save(path, doc):
    _write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


def _iso(when):
    return when.astimezone(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _now_iso():
    return _iso(datetime.datetime.now(datetime.timezone.utc))


def _notify_files(folder, key):
    """登録のある持ち主と、その登録ファイル。持ち主の無いカードは登録できないので含まれない。"""
    out = {}
    for filename in glob.glob(os.path.join(glob.escape(folder), key + ".notify-*.json")):
        owner = os.path.basename(filename)[len(key) + len(".notify-"):-len(".json")]
        if OWNER_RE.fullmatch(owner):
            out[owner] = filename
    return out


def _target_ok(target):
    commands = target.get("commands")
    if not isinstance(commands, list) or not 1 <= len(commands) <= 4:
        return False
    for argv in commands:
        if not isinstance(argv, list) or not 1 <= len(argv) <= 32:
            return False
        if not all(isinstance(w, str) and 0 < len(w) <= 4096 and "\0" not in w for w in argv):
            return False
        if not os.path.isabs(argv[0]):
            return False
    env = target.get("env") or {}
    return isinstance(env, dict) and all(k in PUSH_ENV and isinstance(v, str) for k, v in env.items())


def _send_cwd(target):
    """送る道具を動かす場所。登録したときの場所 → いまの場所 → ホームの順に、ある所を選ぶ。"""
    place = target.get("cwd")
    if isinstance(place, str) and os.path.isabs(place) and os.path.isdir(place):
        return place
    try:
        return os.getcwd()
    except OSError:
        return os.path.expanduser("~")


# scripts/notify.py の send と同じ動き。serve.py は _review/ に 1 つで置かれるので、ここにも持つ
def _send_env(target):
    """通知のコマンドに渡す環境変数。

    サーバーは、起動したエージェントのターミナルの環境変数を引き継ぐ。upgrade.py で起動し直すと、
    ほかの案件のサーバーも、upgrade.py を実行したエージェントのものになる。そのまま渡すと、
    Orca などが送り主をそのエージェントと見なし、通知への返事がそこへ届く。ターミナルとセッションを表す変数は外し、
    登録で受け取った変数だけを足す。"""
    env = {k: v for k, v in os.environ.items()
           if k not in SESSION_ENV and not k.startswith(SESSION_ENV_PREFIXES)}
    env.update(target.get("env") or {})
    return env


def _send(target, message):
    """シェルを通さずに順に動かす。失敗したら理由の文を返す。"""
    env = _send_env(target)
    # 送る道具は、動かした場所を基準に相対の引数を読む。登録したときの場所（cwd）、無ければいまの場所で動かす。
    # その場所が消えている（作業用のフォルダを消した）と、Orca などが「今いる場所が分からない」で止まるので、そのときはホームで動かす
    where = _send_cwd(target)
    env["PWD"] = where
    for argv in target["commands"]:
        try:
            done = subprocess.run([w.replace(MESSAGE, message) for w in argv], env=env, cwd=where,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)[:300]
        if done.returncode:
            return f"exit {done.returncode}: " + done.stderr.decode("utf-8", "replace").strip()[:300]
    return None


def _reason(error):
    """送れなかった理由を、ページが言い分けられる種類にする。gone は送り直しても届かない。"""
    text = (error or "").lower()
    if any(w in text for w in ("terminal_handle_stale", "terminal_not_found", "can't find pane", "no server running",
                               "surface not found", "no such surface")):
        return "gone"
    if "agent_prompt_blocked" in text:
        # 担当のチャットが許可の確認で止まっている。Orca は確認への返事と取り違えないよう打ち込みを断る。確認に答えれば届く
        return "prompt"
    if "timed out" in text:
        return "slow"
    if "no such file or directory" in text and not text.startswith("exit "):
        return "tool"
    return "other"


def _pending(items, owner, tried, seen, replies):
    """その持ち主の、まだ送っても見張りが知らせてもいない答えと「聞きたい」。"""
    out = {}
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            continue
        if str(it.get("持ち主") or "") != owner or str(it.get("判断") or "") in NOT_PUSHED:
            continue
        version = str(it.get("時刻") or "")
        if version <= str(tried.get(it["id"]) or "") or version <= str(seen.get(it["id"]) or ""):
            continue
        reply = replies.get(it["id"])
        if it.get("判断") == "聞きたい" and isinstance(reply, dict) and str(reply.get("time") or "") >= version:
            continue
        out[it["id"]] = version
    return out


def _unread(folder, key, owner, items=None):
    """通知を送ってから REVIEW_HUB_READ_DEADLINE 秒、デフォルト 300 秒たっても、担当が読んでいない答えを、カードの ID と答えの時刻の辞書で返す。

    送るコマンドが成功しても、前のターミナルに届いた場合や長い作業の途中の場合など、担当が読んだとは限らない。
    サーバーに分かるのは担当が読んだ記録だけなので、それで判定する。読んだ記録とは、inboxwatch.py が答えを出力した記録である seen の items、
    --ack の記録である seen の read、「聞きたい」への返事を指す。送った時刻が無い古い記録は数えない。"""
    deadline = _seconds("REVIEW_HUB_READ_DEADLINE", 300)
    if deadline <= 0:
        return {}
    if items is None:
        items = _load(os.path.join(folder, key + ".json")).get("items") or []
    record = _load(os.path.join(folder, key + ".push-" + owner + ".json"))
    sent = record.get("items") if isinstance(record.get("items"), dict) else {}
    times = record.get("sentTimes") if isinstance(record.get("sentTimes"), dict) else {}
    seen_doc = _load(os.path.join(folder, key + ".seen-" + owner + ".json"))
    seen = seen_doc.get("items") if isinstance(seen_doc.get("items"), dict) else {}
    read = seen_doc.get("read") if isinstance(seen_doc.get("read"), dict) else {}
    replies = _load(os.path.join(folder, key + ".replies.json"))
    now = time.time()
    out = {}
    for it in items:
        if not isinstance(it, dict) or str(it.get("持ち主") or "") != owner:
            continue
        rid, version = it.get("id"), str(it.get("時刻") or "")
        at = times.get(rid)
        if sent.get(rid) != version or not isinstance(at, (int, float)) or now - at < deadline:
            continue
        acked = read.get(rid)
        if str(seen.get(rid) or "") >= version or (isinstance(acked, dict) and acked.get("version") == version):
            continue
        reply = replies.get(rid)
        if isinstance(reply, dict) and str(reply.get("time") or "") >= version:
            continue
        out[rid] = version
    return out


def _seconds(name, default):
    try:
        return max(0.0, float(os.environ.get(name) or default))
    except ValueError:
        return float(default)


def _retry_delays():
    """送れなかった知らせを送り直すまでの秒数（1 回目、2 回目…）。全部使い切ったら、次の新しい答えまで待つ。"""
    out = []
    for part in (os.environ.get("REVIEW_HUB_PUSH_RETRY") or "30,120,600,1800,3600").split(","):
        try:
            out.append(max(0.0, float(part)))
        except ValueError:
            pass
    return out


def _hold_for(quiet):
    """答えを送るまで、あと何秒待つか。0 ならいま送る。scripts/inboxwatch.py もこれを使う。

    続けて答えているあいだに何度も知らせないよう、保存が少し止まるまで待つ。担当のカードが残っていても待たない。"""
    return max(0.0, _seconds("REVIEW_HUB_PUSH_SETTLE", 10) - quiet)


def _typing(items):
    """コメントの欄で文を打っている途中に保存されたカードの、最後の保存からの秒数。
    ページは打っているあいだ「書いている」を付けて保存し、欄から離れると外して保存し直す。
    書きかけの文を担当のエージェントへ通知しないため、この間は送らない（2026-12-11 の依頼者の決定）。
    欄にフォーカスを残したまま離席しても届くよう、REVIEW_HUB_TYPING_MAX 秒（デフォルト 120）たったら送る。"""
    out = {}
    for it in items:
        if not isinstance(it, dict) or it.get("書いている") is not True or not isinstance(it.get("id"), str):
            continue
        try:
            at = datetime.datetime.fromisoformat(str(it.get("時刻") or "").replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        out[it["id"]] = max(0.0, time.time() - at)
    return out


def _push(review_dir, key, force=False):
    """最後の PUT から待ったあとに呼ばれる。持ち主ごとに 1 回だけ送る。force なら、保存が止まるのを待たずに送る（ヘッダーの「今すぐ送る」）。"""
    with push_timers_lock:
        if push_timers.get((review_dir, key)) is threading.current_thread():
            del push_timers[(review_dir, key)]
        lock = push_locks.setdefault((review_dir, key), threading.Lock())
    folder = os.path.join(review_dir, "feedback")
    inbox = re.sub(r"[\x00-\x1f\x7f]", "?", os.path.dirname(review_dir))
    later = None
    hold = None
    with lock:
        path = os.path.join(folder, key + ".json")
        doc = _load(path)
        items = doc.get("items") or []
        kinds = {it.get("id"): it.get("判断") for it in items if isinstance(it, dict)}
        typing_max = _seconds("REVIEW_HUB_TYPING_MAX", 120)
        typing = {} if force else {rid: age for rid, age in _typing(items).items() if age < typing_max}
        try:
            quiet = time.time() - os.path.getmtime(path)
        except OSError:
            # 答えがまだ 1 件も無い。書いている途中の答えも無いので、棚上げの通知を待たせない
            quiet = float("inf")
        replies = _load(os.path.join(folder, key + ".replies.json"))
        shelf = _shelf(review_dir, key)
        for owner, filename in _notify_files(folder, key).items():
            news = _shelf_news(shelf, owner)
            record_path = os.path.join(folder, key + ".push-" + owner + ".json")
            record = _load(record_path)
            tried = record.get("tried") if isinstance(record.get("tried"), dict) else {}
            sent = record.get("items") if isinstance(record.get("items"), dict) else {}
            seen = _load(os.path.join(folder, key + ".seen-" + owner + ".json")).get("items") or {}
            seen = seen if isinstance(seen, dict) else {}
            # fresh: まだ試していない版。stale: 試したが届かず、まだ読まれても変わってもいない版
            # 棚上げした・戻したことも、答えと同じ通知で担当に伝える
            fresh = {**_pending(items, owner, tried, seen, replies), **_unsent(news, tried, seen)}
            stale = {rid: v for rid, v in {**_pending(items, owner, sent, seen, replies), **_unsent(news, sent, seen)}.items()
                     if rid not in fresh}
            retry_at = record.get("retryAt")
            due = bool(stale) and isinstance(retry_at, (int, float)) and time.time() >= retry_at
            # 送り直しの時刻が来ていれば、届かなかった版も、もう一度送る
            new = {**stale, **fresh} if due else dict(fresh)
            # 書いている途中のカードは送らない。欄から離れた保存か、時間切れのあとに決め直す
            writing = [rid for rid in new if rid in typing]
            if writing:
                new = {rid: v for rid, v in new.items() if rid not in typing}
                left = min(typing_max - typing[rid] for rid in writing)
                later = left if later is None else min(later, left)
            wait = 0.0 if force else _hold_for(quiet)
            if wait > 0 and new:
                # 答えはあとでまとめて送る。聞きたいと、ひと言を書いて送った答えは待たせない
                held = len(new)
                new = {rid: v for rid, v in new.items() if kinds.get(rid) in URGENT}
                if held > len(new):
                    later = wait if later is None else min(later, wait)
                    hold = wait if hold is None else min(hold, wait)
            if not new:
                if stale and isinstance(retry_at, (int, float)) and not due:
                    later = min(x for x in (later, retry_at - time.time()) if x is not None)
                elif not stale and "retryAt" in record:
                    # 送り直す前に、見張りが読んだか相手が答えを変えた。もう送らなくてよい
                    record.pop("retryAt", None)
                    record["failures"] = 0
                    try:
                        _save(record_path, record)
                    except OSError as e:
                        _log(f"push record for {owner} not saved: {e}")
                # 届かなかった版が保留で待っているなら retryAt は残し、保留が明けたあとの呼び出しで送る
                continue
            target = _load(filename)
            if target.get("owner") != owner or not _target_ok(target):
                error = "invalid notify registration"
            else:
                # 決まった一文だけ。題・コメント・選んだ文など、ページの入力は入れない
                error = _send(target, f"質問箱に新しい答えがあります。{inbox} {key} を inboxwatch.py --owner {owner} --once で確認してください")
            # 送れなかった版も tried に入れ、同じ答えで打ち込み続けない。次の新しい答えでまた試す
            tried.update(new)
            record["tried"] = tried
            if error:
                # 新しい答えを含む送信なら、送り直しの回数を数え直す
                failures = (0 if any(rid in fresh for rid in new) else int(record.get("failures") or 0)) + 1
                delays = _retry_delays()
                record.update({"lastError": error, "failedAt": _now_iso(), "failures": failures})
                # 端末がもう無いなら、送り直しても届かない。担当が登録し直すまで待つ。
                # 確認で止まっているなら、依頼者が答えればいつでも届くので、諦めずに REVIEW_HUB_PUSH_PROMPT_RETRY 秒（既定 600）ごとに送り直す
                reason = _reason(error)
                delay = delays[failures - 1] if failures <= len(delays) else None
                if reason == "prompt":
                    every = _seconds("REVIEW_HUB_PUSH_PROMPT_RETRY", 600)
                    delay = min(delay or every, every)
                if delay is not None and reason != "gone":
                    record["retryAt"] = time.time() + delay
                    later = min(x for x in (later, delay) if x is not None)
                else:
                    record.pop("retryAt", None)
                _log(f"push to {owner} for {key} failed ({failures} 回目): {error}")
            else:
                # 一文は「新しい答えを確かめて」なので、前に届かなかった版もこの 1 回で伝わる
                # 送った時刻をカードごとに残す。決まった時間のうちに担当が読まなければ、依頼者に伝える（_unread）
                times = record.get("sentTimes") if isinstance(record.get("sentTimes"), dict) else {}
                times.update({rid: time.time() for rid, v in tried.items() if sent.get(rid) != v})
                record["sentTimes"] = times
                sent.update(tried)
                record.update({"items": sent, "sentAt": _now_iso(), "via": target.get("via", ""), "failures": 0})
                record.pop("retryAt", None)
            try:
                _save(record_path, record)
            except OSError as e:
                _log(f"push record for {owner} not saved: {e}")
    with push_timers_lock:
        if hold is None:
            push_hold.pop((review_dir, key), None)
        else:
            push_hold[(review_dir, key)] = time.time() + hold
    if later is not None:
        _schedule_push(review_dir, key, max(0.0, later) + 0.1, keep=True)


def _push_now(review_dir, key):
    """待っている通知を、いますぐ送る。待ちのタイマーは止める。"""
    with push_timers_lock:
        push_known.add((review_dir, key))
        old = push_timers.pop((review_dir, key), None)
        if old:
            old.cancel()
        push_hold.pop((review_dir, key), None)
    threading.Thread(target=_push, args=(review_dir, key, True), daemon=True).start()


def _resume_retries(root):
    """起動したとき、通知先か棚上げの記録があるキーを全部、定期の確認の対象に加える。upgrade.py はサーバーを起動し直す。

    送る予定はメモリーにしか無いので、サーバーが止まる前に送信を待っていた答えと、送り直しを待っていた答えを、ここで拾い直す。
    送るかどうかは _push が保存された答えと送った記録から決めるので、送ったものは二度送らない。
    API はどの深さの _review でも受けるので、深さを決めずに探す。大きなフォルダで起動を待たせないよう、バックグラウンドで探す。"""
    skip = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache"}

    def walk():
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            if os.path.basename(here) != "feedback" or os.path.basename(os.path.dirname(here)) != "_review":
                continue
            # 棚上げの記録は、通知先が無い質問箱でも、定期の確認で新しいカードを足す
            keys = ({f.split(".notify-")[0] for f in files if ".notify-" in f and f.endswith(".json")}
                    | {f.removesuffix(".shelf.json") for f in files if f.endswith(".shelf.json")})
            for key in sorted(keys):
                _schedule_push(os.path.realpath(os.path.dirname(here)), key, 5, keep=True)

    threading.Thread(target=walk, daemon=True).start()


def _sweep_pushes(root, port, host=""):
    """REVIEW_HUB_PUSH_SWEEP 秒、デフォルト 60 秒ごとに、起動してから扱った質問箱の未送信の答えを確認し直す。

    送る予定はタイマーにしか無い。notify.py の _kick からの確認のリクエストが届かなかった場合や、タイマーが動かなかった場合の取りこぼしを、ここで拾う。
    _push は保存された答えと送った記録から決めるので、何度呼んでも二度は送らない。
    あわせて _alert_unread を呼び、通知したのに読まれていない答えを Mac の通知で依頼者に 1 回だけ伝える。"""
    every = _seconds("REVIEW_HUB_PUSH_SWEEP", 60)
    if every <= 0:
        return
    while True:
        time.sleep(every)
        with push_timers_lock:
            known = sorted(push_known)
        for review_dir, key in known:
            try:
                _follow_shelf(review_dir, key)
            except (OSError, ValueError) as e:
                _log(f"shelf for {key} not updated: {e}")
            _schedule_push(review_dir, key, 0.1, keep=True)
            try:
                _alert_unread(root, port, host, review_dir, key)
                _alert_back(root, port, host, review_dir, key)
            except Exception as e:  # 1 つの質問箱の失敗で、ほかの質問箱の確認を止めない
                _log(f"unread alert for {key} failed: {e}")


def _page_of(review_dir, key):
    """キーに対応するページの HTML ファイルを返す。質問箱のフォルダのすぐ下の .html から、data-review-key が同じものを探す。"""
    for path in sorted(glob.glob(os.path.join(glob.escape(os.path.dirname(review_dir)), "*.html"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                m = re.search(r'data-review-key\s*=\s*"([^"]*)"', f.read())
        except OSError:
            continue
        if m and _page_key(html.unescape(m.group(1))) == key:
            return path
    return None


def _page_url(root, port, host, page):
    """ページの HTML ファイルを開く URL。"""
    rel = os.path.relpath(page, root).replace(os.sep, "/")
    # 名前に # や ? があっても、そのページを開くように
    return _local_url(host, port) + ("" if rel == "index.html" else quote(rel))


def _alert_unread(root, port, host, review_dir, key):
    """読まれていない答えがある担当ごとに、Mac の通知を出す。時刻が同じ答えについては 2 回出さない。"""
    if os.environ.get("REVIEW_HUB_DESKTOP_NOTIFY", "1") == "0":
        return
    folder = os.path.join(review_dir, "feedback")
    with push_timers_lock:
        lock = push_locks.setdefault((review_dir, key), threading.Lock())
    for owner, filename in _notify_files(folder, key).items():
        with lock:
            unread = _unread(folder, key, owner)
            # 送った記録の push ファイルは _push と notify.py も書き換えるので、Mac の通知を出した記録は別のファイルに持つ
            alerted_path = os.path.join(folder, key + ".alerted-" + owner + ".json")
            alerted = _load(alerted_path)
            new = {rid: v for rid, v in unread.items() if alerted.get(rid) != v}
            if not new:
                continue
            _save(alerted_path, {**alerted, **new})
        target = _load(filename)
        where = str(target.get("label") or "").strip() or os.path.basename(str(target.get("cwd") or "").rstrip("/")) or "担当のエージェント"
        page = _page_of(review_dir, key)
        project = "質問箱"
        url = _local_url(host, port)
        if page:
            with open(page, encoding="utf-8", errors="replace") as f:
                project = _project_of(f.read())
            url = _page_url(root, port, host, page)
        # 端末の名前は区切りが分かるよう「」で囲む
        if str(target.get("label") or "").strip():
            chat = f"「{where}」のチャット"
        elif where != "担当のエージェント":
            # 作業していたフォルダの名前。フォルダにチャットがあるように読めないよう、作業しているエージェントと書く
            chat = where + (" " if where[-1:].isascii() and where[-1:].isalnum() else "") + "で作業しているエージェントのチャット"
        else:
            chat = "担当のエージェントのチャット"
        # 「聞きたい」は答えではなく質問なので、分けて数える
        items = _load(os.path.join(folder, key + ".json")).get("items") or []
        asks = sum(1 for it in items if isinstance(it, dict) and it.get("id") in new and it.get("判断") == "聞きたい")
        what = "と".join(w for w in ((f"答え {len(new) - asks} 件" if len(new) > asks else ""), (f"質問 {asks} 件" if asks else "")) if w)
        _desktop_notify(f"{project}｜担当のエージェントが{what}をまだ読んでいません",
                        f"{chat}で「質問箱を見て」と伝えてください", url, False)


def _schedule_push(review_dir, key, delay=None, keep=False):
    """登録があるときだけ、続けての保存をまとめて最後から待つ。keep なら、待っている知らせを動かさない。"""
    # 通知先がまだ登録されていないキーも覚える。あとで登録されたとき、notify.py からの確認のリクエストが届かなくても拾えるように
    with push_timers_lock:
        push_known.add((review_dir, key))
    if not _notify_files(os.path.join(review_dir, "feedback"), key):
        return
    if delay is None:
        delay = _seconds("REVIEW_HUB_PUSH_DELAY", 3)
    with push_timers_lock:
        old = push_timers.get((review_dir, key))
        if old and keep:
            # 新しい保存の知らせが先に動き、そこで決め直す
            return
        if old:
            old.cancel()
        timer = threading.Timer(delay, _push, (review_dir, key))
        timer.daemon = True
        push_timers[(review_dir, key)] = timer
        timer.start()


def _host_name(host):
    """Host の見出しから、ポートを除いた名前を返す。"""
    name = (host or "").strip()
    if name.startswith("["):
        return name[1:].split("]")[0]
    return name.rsplit(":", 1)[0] if name.count(":") == 1 else name


def _host_ok(host):
    """手元の配信なので、Host が localhost か IP の直書きのときだけ受ける（DNS rebinding で別のサイトから読み書きされないように）。"""
    name = _host_name(host)
    if name in ("localhost", ""):
        return name == "localhost"
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


# Tailscale の住所（IPv4 は共有の住所 100.64.0.0/10、IPv6 は fd7a:115c:a1e0::/48）。is_private には入らない
_TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def _allow_lan():
    return os.environ.get("REVIEW_HUB_ALLOW_LAN") == "1"


def port_open(port, timeout=1):
    """この PC のそのポートでサーバーが受けているか。"""
    with socket.socket() as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


RUN_INFO = "serve.json"
# 立て直すときに引き継ぐ設定
RUN_ENV = ("REVIEW_HUB_ALLOW_LAN", "REVIEW_HUB_DESKTOP_NOTIFY", "REVIEW_HUB_HOST", "REVIEW_INBOX_PORTAL_PORT")


def _local_url(host, port):
    """この PC からそのサーバーを開く URL。決まった住所だけで待ち受けているなら、その住所を使う。"""
    host = str(host or "")
    host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else f"[{host}]" if ":" in host else host
    return f"http://{host}:{int(port)}/"


def run_info(root):
    """root の質問箱を、いまこのサーバーが配っていれば、立ち上げたときに残した設定を返す（止まっていれば None）。
    ポートが受けているだけでは、止まったあとに別のものがその番号を使っていることがあるので、残した設定をそのサーバーから読んで比べ、
    書いたプロセスが生きているかも見る（素の http.server が同じフォルダを配ると、残った設定がそのまま返るため）。"""
    try:
        with open(os.path.join(root, "_review", RUN_INFO), encoding="utf-8") as f:
            info = json.load(f)
        os.kill(int(info["pid"]), 0)
        with urllib.request.urlopen(f"{_local_url(info.get('host'), info['port'])}_review/{RUN_INFO}", timeout=2) as r:
            return info if json.loads(r.read().decode("utf-8")) == info else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _client_ok(addr):
    """この PC と Tailscale の住所からだけ受ける。サーバーは Mac が起きているあいだずっと動くので、カフェや会社の
    Wi-Fi で同じネットワークの人から見えないように。REVIEW_HUB_ALLOW_LAN=1 なら、同じ LAN の住所からも受ける。"""
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback or any(ip.version == net.version and ip in net for net in _TAILNET):
        return True
    return _allow_lan() and (ip.is_private or ip.is_link_local)


def _phone_ip():
    """スマホから開くときの住所。既定は Tailscale の住所（無ければ None）。LAN を許すときは、外へ向かう経路の自分の住所
    （UDP は connect だけでは何も送らない）。"""
    if _allow_lan():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(("192.0.2.1", 9))
                return s.getsockname()[0]
            except OSError:
                return None
    tool = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    try:
        out = subprocess.run([tool, "ip", "-4"], capture_output=True, text=True, timeout=3).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out[0] if out else None


def _merge(old, new, key):
    """案ごとに「時刻」の新しいほうを採ってつなぐ。2 つのタブ・端末が全体を上書きで消し合わないように。"""
    items = [it for it in (old.get("items") or []) if isinstance(it, dict)]
    index = {it["id"]: i for i, it in enumerate(items) if isinstance(it.get("id"), str)}
    for it in new.get("items") or []:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            continue
        i = index.get(it["id"])
        if i is None:
            index[it["id"]] = len(items)
            items.append(it)
        elif str(it.get("時刻") or "") >= str(items[i].get("時刻") or ""):
            items[i] = it
    out = dict(old)
    out.update({k: v for k, v in new.items() if k != "items"})
    out["key"] = key
    out["items"] = items
    return out


# ---- 片付け: 答えたカードを、ページの下の「片付けたカード」へ移す ----
TIDY_MARK = "<!-- review-inbox: 片付けたカードはこの上に足す -->"
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _plain(markup):
    """タグを除いた文。空白は 1 つにまとめる。"""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", markup))).strip()


class _Cards(html.parser.HTMLParser):
    """data-review-id の付いた要素の、ページの文の中での始まりと終わりを集める。"""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.lines = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]
        # (タグ, 始まり, id, 過去の案の中か, 自分か上が過去の案か, 自分か上が片付けたカードの箱か, いちばん内側の節, data-review-topic)
        self.stack = []
        self.cards = {}  # id → (始まり, 終わり, 過去の案の中か)
        self.tidied = []  # 片付けたカードの箱（data-review-tidied）の中にあるカードの id
        self.attrs = {}  # id → 開きタグの属性
        self.places = {}  # id → (いちばん内側の節, data-review-topic)
        self.key = None

    def _offset(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html" and self.key is None:
            self.key = a.get("data-review-key")
        if tag in VOID_TAGS:
            return
        inside = bool(self.stack and self.stack[-1][4])
        tidied = bool(self.stack and self.stack[-1][5])
        section, topic = self.stack[-1][6:] if self.stack else (None, "")
        if tag == "section" or "rh-section" in (a.get("class") or "").split():
            section = {"at": self._offset(), "title": None}
        topic = (a.get("data-review-topic") or "").strip() or topic
        if a.get("data-review-id"):
            self.places.setdefault(a["data-review-id"], (section, topic))
            self.attrs.setdefault(a["data-review-id"], a)
            if tidied:
                self.tidied.append(a["data-review-id"])
        self.stack.append((tag, self._offset(), a.get("data-review-id"), inside, inside or "data-review-past" in a,
                           tidied or "data-review-tidied" in a, section, topic))

    def handle_endtag(self, tag):
        start = self._offset()
        end = self.text.find(">", start) + 1
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                _, begin, rid, inside, _, _, section, _ = self.stack[i]
                # 節のすぐ下の最初の見出しを、節の題にする（review-hub.js と同じ）
                if tag in ("h1", "h2") and section and section["title"] is None and i and self.stack[i - 1][1] == section["at"]:
                    section["title"] = _plain(self.text[self.text.find(">", begin) + 1:start])
                del self.stack[i:]
                if rid and rid not in self.cards and end > 0:
                    self.cards[rid] = (begin, end, inside)
                return

    def topic(self, rid):
        """カードの話題。data-review-topic があればその名前、無ければ節の見出しの【】の中（【】が無ければ見出しの全部）。
        review-hub.js の topicOf と同じ決め方にする。節の外のカードは空。"""
        section, topic = self.places.get(rid, (None, ""))
        title = (section or {}).get("title") or ""
        m = re.search(r"【([^】]+)】", title)
        return topic or (m.group(1).strip() if m else title)

    @classmethod
    def of(cls, text):
        """ページの文を読み終えた _Cards。"""
        cards = cls(text)
        cards.feed(text)
        cards.close()
        return cards


# ---- 依頼者への知らせ: カードが増えたら、Mac の画面右上に通知を出す ----
# Chrome に同じページのタブがあれば前に出し、無ければ新しいタブで開く。URL は引数で渡し、文に埋めない
OPEN_TAB = """
on run argv
    set target to item 1 of argv
    tell application "Google Chrome"
        repeat with w in windows
            set i to 0
            repeat with t in tabs of w
                set i to i + 1
                set u to URL of t
                if u is target or u starts with (target & "#") or u starts with (target & "?") then
                    set active tab index of w to i
                    set index of w to 1
                    activate
                    return "found"
                end if
            end repeat
        end repeat
        if (count of windows) is 0 then
            make new window
            set URL of active tab of front window to target
        else
            tell front window to make new tab with properties {URL:target}
        end if
        activate
        return "opened"
    end tell
end run
"""

Card = collections.namedtuple("Card", "title urgent kind topic owner")


def _card_info(text):
    """ページの答えるカード（過去の案・報告だけを除く）の id → Card。"""
    cards = _Cards.of(text)
    out = {}
    for rid, (b, e, inside) in cards.cards.items():
        attrs = cards.attrs.get(rid, {})
        kind = (attrs.get("data-review-kind") or "").strip().lower() or "look"
        if inside or kind == "report":
            continue
        h = re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", text[b:e], re.S | re.I)
        out[rid] = Card(_plain(h.group(1)) if h else rid, "data-review-urgent" in attrs, kind, cards.topic(rid),
                        attrs.get("data-review-owner") or "")
    return out


# ---- 棚上げ: 話題ごとに、まだ答えていない数・通知・期限から外し、戻す日が来たら戻す ----
# カードもページの HTML も書き換えない。棚上げした話題の名前・理由・戻す日を <キー>.shelf.json に持つ
SHELF_NEWS = "shelf:"  # 担当への通知の記録（push と seen の items）で、カードの ID と区別するための頭の文字


def _shelf_path(review_dir, key):
    return os.path.join(review_dir, "feedback", key + ".shelf.json")


def _read_shelf(review_dir, key):
    """棚上げの記録をそのまま読む。まだ無ければ空。あるのに読めないか、形が違うときは ValueError。
    空として扱うと、止めてあった話題の期限が動き出し、次の書き込みがほかの棚上げを消してしまう。"""
    try:
        with open(_shelf_path(review_dir, key), encoding="utf-8") as f:
            topics = json.load(f)["topics"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("invalid shelf file; repair it first") from e
    if not isinstance(topics, dict) or not all(
            isinstance(e, dict) and all(isinstance(e.get(k, []), list) for k in ("cards", "owners")) for e in topics.values()):
        raise ValueError("invalid shelf file; repair it first")
    return topics


def _resolved(topics):
    """記録のまま読んだ話題に、いまの状態を足す。back は戻った時刻で、棚上げ中なら空。
    戻す日が来た話題は、ファイルを書き換えなくても、その日の 0 時に戻ったものとして返す。このときだけ due が True になる。"""
    out = {}
    for topic, entry in topics.items():
        back, due = str(entry.get("back") or ""), False
        if not back and entry.get("until"):
            try:
                day = datetime.datetime.combine(datetime.date.fromisoformat(str(entry["until"])), datetime.time())
            except ValueError:
                day = None
            if day and day <= datetime.datetime.now():
                back, due = _iso(day), True
        out[topic] = {**entry, "cards": entry.get("cards") or [], "owners": entry.get("owners") or [], "back": back, "due": due}
    return out


def _shelf(review_dir, key):
    """棚上げしたことのある話題の名前 → {reason, until, at, cards, owners, back, due}。記録が壊れているときは空。
    期限の判定と書き込みでは、壊れていることを見逃さないよう _read_shelf を使う。"""
    try:
        return _resolved(_read_shelf(review_dir, key))
    except ValueError as e:
        _log(f"shelf for {key} not read: {e}")
        return {}


def _shelved(review_dir, key):
    """いま棚上げ中の話題。"""
    return {topic: entry for topic, entry in _shelf(review_dir, key).items() if not entry["back"]}


def _held_by(shelf, rid, topic):
    """カードを止めている、棚上げ中の話題の名前。止まっていなければ空。review-hub.js の heldBy と同じ決め方にする。
    見出しの言葉が変わっても止まったままになるよう、話題の名前より先に、棚上げしたときのカードの ID で見る。"""
    for name, entry in shelf.items():
        if not entry["back"] and rid in entry["cards"]:
            return name
    return topic if topic in shelf and not shelf[topic]["back"] else ""


def _shelf_list(review_dir, key):
    """ページとポータルに返す形。担当の ID は要らないので出さない。"""
    return [{"topic": topic, **{k: entry.get(k) for k in ("reason", "until", "at", "cards", "back")}}
            for topic, entry in _shelf(review_dir, key).items()]


def _put_shelf(review_dir, key, body):
    """話題を棚上げする。入力が正しくなければ ValueError。ポータルも使う。
    body の back が true なら、いますぐ戻す。seen が true なら、戻す日が来て戻った話題を、依頼者が見たと記録する。"""
    topic, reason, until = body.get("topic"), body.get("reason"), body.get("until")
    if not isinstance(topic, str) or not topic.strip() or len(topic) > 300:
        raise ValueError("topic is required")
    if any(not isinstance(body.get(k, False), bool) for k in ("back", "seen")):
        raise ValueError("back and seen must be true or false")
    with page_lock(os.path.join(os.path.dirname(review_dir), "index.html")):
        topics = _read_shelf(review_dir, key)
        now = _resolved(topics)
        old = now.get(topic)
        if body.get("back") or body.get("seen"):
            if not old:
                raise ValueError("no such topic on the shelf")
            # 見たという記録は、古い画面からも届く。そのあいだに棚上げし直した話題は戻さない
            if body.get("seen") and not old["due"]:
                return
            # 戻した話題も消さずに残す。棚上げのあいだに過ぎた期限で、担当が勝手に進めないよう deadlines.py が見る
            # 日付で戻った話題は、戻った時刻を変えない。変えると、担当に同じ通知がもう一度届く
            topics[topic] = {**topics[topic], "back": old["back"] or _now_iso()}
        else:
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
                raise ValueError("reason is required")
            if until is not None:
                if not isinstance(until, str) or datetime.date.fromisoformat(until) <= datetime.date.today():
                    raise ValueError("until must be a date after today")
                until = datetime.date.fromisoformat(until).isoformat()
            # 棚上げ中の話題の理由を書き直すときは、前から止めているカードと、止めたことを伝えた担当を引き継ぐ
            kept = old if old and not old["back"] else {"cards": [], "owners": []}
            cards = _cards_on(review_dir, key, now, topic)
            if not cards and not (old and not old["back"]):
                raise ValueError("no cards in this topic")
            topics[topic] = {"reason": reason.strip(), "until": until, "at": _now_iso(), **_joined(kept, cards)}
        _save(_shelf_path(review_dir, key), {"topics": topics})


def _cards_on(review_dir, key, shelf, topic):
    """いまのページで、その話題に入るカード。id → Card。"""
    page = _page_of(review_dir, key)
    if not page:
        return {}
    with open(page, encoding="utf-8", errors="replace") as f:
        cards = _card_info(f.read())
    return {rid: c for rid, c in cards.items() if (_held_by(shelf, rid, c.topic) or c.topic) == topic}


def _joined(entry, cards):
    """棚上げの記録に、カードの ID と担当を足したもの。"""
    return {"cards": list(dict.fromkeys([*entry["cards"], *cards])),
            "owners": sorted({*entry["owners"], *(c.owner for c in cards.values() if c.owner)})}


def _follow_shelf(review_dir, key):
    """棚上げ中の話題に、あとから足されたカードと担当を、記録に足す。見出しの言葉があとで変わっても止めておき、
    あとから加わった担当にも止めたことを伝えるため。カードの ID を残していなかった頃の記録も、ここで埋まる。"""
    if not _shelved(review_dir, key):
        return
    with page_lock(os.path.join(os.path.dirname(review_dir), "index.html")):
        topics = _read_shelf(review_dir, key)
        now = _resolved(topics)
        new = {t: {**topics[t], **_joined(e, _cards_on(review_dir, key, now, t))} for t, e in now.items() if not e["back"]}
        if any(new[t] != topics[t] for t in new):
            _save(_shelf_path(review_dir, key), {"topics": {**topics, **new}})


def _shelf_news(shelf, owner):
    """担当に伝える棚上げの変化。棚上げした時刻か戻った時刻を、答えの時刻と同じように扱う。"""
    return {SHELF_NEWS + topic: entry["back"] or str(entry.get("at") or "")
            for topic, entry in shelf.items() if owner in entry["owners"]}


def _unsent(news, done, seen):
    """棚上げの変化のうち、まだ送っても担当が読んでもいないもの。"""
    return {k: v for k, v in news.items() if v > str(done.get(k) or "") and v > str(seen.get(k) or "")}


def _alert_back(root, port, host, review_dir, key):
    """戻す日が来た話題を、Mac の通知で依頼者に 1 回だけ伝える。自分で戻した話題では出さない。"""
    if os.environ.get("REVIEW_HUB_DESKTOP_NOTIFY", "1") == "0":
        return
    def waiting(shelf):
        return {t: e for t, e in shelf.items() if e["due"] and not e.get("told")}

    page = waiting(_shelf(review_dir, key)) and _page_of(review_dir, key)
    if not page:
        return
    with page_lock(page):
        # 待っているあいだに棚上げし直した話題を、伝えたことにしない
        topics = _read_shelf(review_dir, key)
        due = waiting(_resolved(topics))
        _save(_shelf_path(review_dir, key), {"topics": {t: {**e, "told": True} if t in due else e for t, e in topics.items()}})
    with open(page, encoding="utf-8", errors="replace") as f:
        text = f.read()
    done = _answered(_load(os.path.join(review_dir, "feedback", key + ".json")).get("items") or [])
    left = {rid: c.topic for rid, c in _card_info(text).items() if rid not in done}
    for t, entry in due.items():
        n = sum(1 for rid, topic in left.items() if topic == t or rid in entry["cards"])
        if n:
            _desktop_notify(f"{_project_of(text)}｜棚上げしていた「{t}」が戻りました",
                            f"まだ答えていないカードが {n} 件あります", _page_url(root, port, host, page), False)


def _project_of(text):
    # ページの projectName（review-hub.js）と同じにする。data-review-project はそのまま使い、
    # <title> は末尾の「の質問箱」などを削る。「こむぎ堂の質問箱」は「こむぎ堂」
    m = re.search(r'data-review-project\s*=\s*"([^"]*)"', text)
    given = html.unescape(m.group(1)).strip() if m else ""
    if given:
        return given
    m = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    name = html.unescape(m.group(1)).strip() if m else ""
    return re.sub(r"[\s　]*(?:の)?(?:質問箱|案の一覧|受け付け箱)\s*$", "", name).strip() or "質問箱"


def _open_in_portal(url):
    """全部の質問箱をまとめるページに、url の質問箱を開くよう頼む。頼めたら True。"""
    port = os.environ.get("REVIEW_INBOX_PORTAL_PORT") or "52040"
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/focus", data=json.dumps({"url": url}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except (OSError, ValueError):
        return False


def _desktop_notify(title, message, url, urgent):
    """terminal-notifier で通知を出す。押すと、ポータルが動いていればポータルでそのページを開き、動いていなければ Chrome のそのページのタブを前に出す。無ければ osascript の通知（押しても開かない）。"""
    tool = os.environ.get("REVIEW_HUB_NOTIFIER") or shutil.which("terminal-notifier")
    if tool:
        # 押したときのコマンドは terminal-notifier が動かすので、このサーバーの環境変数は渡らない。ポータルのポートだけ渡す
        portal = os.environ.get("REVIEW_INBOX_PORTAL_PORT")
        opener = (["/usr/bin/env", f"REVIEW_INBOX_PORTAL_PORT={portal}"] if portal else []) + [
            sys.executable, os.path.abspath(__file__), "--open-tab", url]
        argv = [tool, "-title", title, "-message", message, "-group", url, "-execute", shlex.join(opener)]
        if urgent:
            argv += ["-sound", "Glass"]
    elif sys.platform == "darwin" and shutil.which("osascript"):
        argv = ["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)"
                + (' sound name "Glass"' if urgent else ""), "-e", "end run", title, message]
    else:
        return
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        # 通知を切られていても例外にはならず、終了コードと文で知らせてくる（terminal-notifier は 3）
        if r.returncode:
            _log(f"desktop notify failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:300]}")
    except (OSError, subprocess.TimeoutExpired) as e:
        _log(f"desktop notify failed: {e}")


def _watch_pages(root, port, host=""):
    """配信の根のすぐ下のページ（data-review-key のある .html）を見張り、答えるカードが増えたら、
    増え終わって REVIEW_HUB_NEW_SETTLE 秒（既定 10）たってから 1 回だけ通知する。立ち上げたときにあったカードでは出さない。"""
    every = _seconds("REVIEW_HUB_WATCH_EVERY", 5)
    settle = _seconds("REVIEW_HUB_NEW_SETTLE", 10)
    known, fresh, stamp = {}, {}, {}

    def scan(first=False):
        paths = set(glob.glob(os.path.join(glob.escape(root), "*.html")))
        # 消えたページは忘れる。待っている知らせも出さない
        for gone in set(known) - paths:
            known.pop(gone, None)
            fresh.pop(gone, None)
            stamp.pop(gone, None)
        for path in paths:
            try:
                mtime = os.stat(path).st_mtime_ns
                if stamp.get(path) == mtime:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            stamp[path] = mtime
            if "data-review-key" not in text:
                continue
            cards = _card_info(text)
            # 立ち上げたあとに作られたページは、全部のカードが増えたものとして扱う
            if not first:
                added = [rid for rid in cards if rid not in known.get(path, ()) and rid not in fresh.get(path, {}).get("ids", {})]
                if added:
                    slot = fresh.setdefault(path, {"ids": {}})
                    slot.update({"at": time.time(), "project": _project_of(text),
                                 "key": _page_key(_Cards.of(text).key or "/" + os.path.basename(path))})
                    slot["ids"].update({rid: cards[rid] for rid in added})
            known[path] = set(cards)

    scan(first=True)
    while True:
        time.sleep(every)
        try:
            scan()
        except Exception as e:  # 見張りが止まると以後の通知がすべて止まるので、1 回の失敗では止めない
            _log(f"page watch failed: {e}")
        for path, slot in list(fresh.items()):
            if time.time() - slot["at"] < settle:
                continue
            del fresh[path]
            # 待っているあいだに取り消したカードと、棚上げ中の話題のカードは数えない
            shelved = _shelved(os.path.join(root, "_review"), slot["key"])
            items = [v for rid, v in slot["ids"].items() if rid in known.get(path, ()) and not _held_by(shelved, rid, v.topic)]
            if not items:
                continue
            url = _page_url(root, port, host, path)
            more = f"、ほか {len(items) - 1} 件" if len(items) > 1 else ""
            _desktop_notify(f"{slot['project']}｜質問箱にカードが {len(items)} 件増えました", items[0].title + more, url, any(c.urgent for c in items))


def _page_key(raw):
    """review-hub.js が data-review-key（無ければ location.pathname）から作るキーと同じもの。"""
    return re.sub(r"^-+|-+$", "", re.sub(r"[^A-Za-z0-9_-]+", "-", raw))[:100] or "page"


def _answered(items):
    """保存で答え済みのカード。聞きたいは答えではなく、ほか はひと言が中身なので空なら答えていない。"""
    out = set()
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            continue
        choice = str(it.get("判断") or "")
        if choice in ("", "聞きたい") or (choice == "ほか" and not str(it.get("コメント") or "").strip()):
            continue
        out.add(it["id"])
    return out


@contextlib.contextmanager
def page_lock(page_path):
    """ページを読んでから書くまでを、同じページを書き換えるほかのプロセス（scripts/permhook.py）と重ねない。
    錠は、ページの隣の _review/feedback のフォルダ（scripts/inboxwatch.py の locked と同じ）。"""
    folder = os.path.join(os.path.dirname(page_path), "_review", "feedback")
    # 答えがまだ無い質問箱には、このフォルダも無い。先に作らないと、最初の 2 つの書き込みが重なる
    if os.path.isdir(os.path.dirname(folder)):
        os.makedirs(folder, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY) if fcntl and os.path.isdir(folder) else None
    try:
        if fd is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fd is not None:
            os.close(fd)


def _tidy(page_path, raw_path, key, items):
    """答え済みのカードを片付けたカードの箱へ移して書き換え、移した id を返す。キーが合わなければ ValueError。"""
    with page_lock(page_path):
        return _tidy_locked(page_path, raw_path, key, items)


def _tidy_locked(page_path, raw_path, key, items):
    stat = os.stat(page_path)
    with open(page_path, encoding="utf-8") as f:
        text = f.read()
    cards = _Cards.of(text)
    # review-hub.js と同じく、data-review-key が空か無ければパスから作り、どちらも同じ決まりで整える
    if _page_key(cards.key or raw_path) != key:
        raise ValueError("page key does not match")
    answered = _answered(items)
    spans = sorted((b, e, rid) for rid, (b, e, inside) in cards.cards.items() if rid in answered and not inside)
    moved = []
    for b, e, rid in spans:
        # カードの中のカードは、外のカードと一緒に動く
        if moved and b < moved[-1][1]:
            continue
        moved.append((b, e, rid))
    if not moved:
        return []
    pieces = [text[b:e] for b, e, _ in moved]
    out = text
    for b, e, _ in reversed(moved):
        # 行の頭の字下げと、後ろの改行 1 つも一緒に取り、空の行を残さない
        while b > 0 and out[b - 1] in " \t":
            b -= 1
        if out[e:e + 1] == "\n":
            e += 1
        out = out[:b] + out[e:]
    block = "\n".join(pieces) + "\n"
    if TIDY_MARK in out:
        out = out.replace(TIDY_MARK, block + TIDY_MARK, 1)
    else:
        box = ('<section class="rh-section rh-tidied" id="s-tidied">\n<details data-review-past data-review-tidied>\n'
               "<summary>片付けたカード</summary>\n<div class=\"rh-grid\">\n" + block + TIDY_MARK + "\n</div>\n</details>\n</section>\n")
        at = out.rfind("</body>")
        out = out[:at] + box + out[at:] if at >= 0 else out + box
    # 読んでから書くまでに、エージェントがページを書き換えていたら上書きしない
    if os.stat(page_path).st_mtime_ns != stat.st_mtime_ns:
        raise RuntimeError("page changed while tidying; try again")
    # 同じ秒に続けて片付けても前の版を上書きしないよう、マイクロ秒まで入れる
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    with open(page_path + ".bak-" + stamp, "w", encoding="utf-8") as f:
        f.write(text)
    _write_atomic(page_path, out, stat.st_mode & 0o777)
    return [rid for _, _, rid in moved]


class Handler(http.server.SimpleHTTPRequestHandler):
    # 本文が Content-Length より短いまま止まった接続で、処理の糸が残り続けないように
    timeout = 15
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".md": "text/plain; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
    }

    def end_headers(self):
        # 判断を返したあとに古い JS や画像が残らないよう、手元の配信では毎回読み直させる
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_head(self):
        """Range の付いた頼みに、ファイルの一部を 206 で返す。

        標準の SimpleHTTPRequestHandler は Range を無視して、毎回ファイルを丸ごと返す。Chrome は、途中だけを
        返せないサーバーの動画をシークできず、再生と一時停止しかできなくなる。
        """
        self._range_left = None
        m = RANGE_RE.match(self.headers.get("Range", "").strip())
        path = self.translate_path(self.path)
        if not m or not os.path.isfile(path):
            return super().send_head()
        try:
            f = open(path, "rb")
        except OSError:
            self.send_error(404, "File not found")
            return None
        size = os.fstat(f.fileno()).st_size
        first, last = m.groups()
        if first:
            start, end = int(first), min(int(last), size - 1) if last else size - 1
        elif last:
            # 「bytes=-500」は、終わりの 500 バイト
            start, end = max(size - int(last), 0), size - 1
        else:
            start, end = 0, -1
        if start > end:
            f.close()
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        f.seek(start)
        self._range_left = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        left = getattr(self, "_range_left", None)
        if left is None:
            return super().copyfile(source, outputfile)
        while left > 0:
            chunk = source.read(min(left, 64 * 1024))
            if not chunk:
                break
            outputfile.write(chunk)
            left -= len(chunk)

    # フォルダの中身の一覧は出さない（保存の全キーが見えてしまうため）
    def list_directory(self, path):
        self.send_error(404)
        return None

    def _blocked(self):
        if not _client_ok(self.client_address[0]):
            self.send_error(403, "outside the local network")
            return True
        if not _host_ok(self.headers.get("Host")):
            self.send_error(403, "bad host")
            return True
        # 保存の中身は API からだけ読む
        if "/_review/feedback/" in urlsplit(self.path).path:
            self.send_error(404)
            return True
        return False

    # ---- API ----
    def _api(self):
        parts = urlsplit(self.path)
        m = API_RE.match(parts.path)
        if not m:
            return None
        prefix, name = m.group(1), m.group(2)
        review_dir = os.path.realpath(os.path.join(self.directory, prefix.lstrip("/"), "_review"))
        root = os.path.realpath(self.directory)
        if review_dir != os.path.join(root, "_review") and not review_dir.startswith(root + os.sep):
            return ("bad", None, None)
        if not os.path.isdir(review_dir):
            return ("missing", None, None)
        key = (parse_qs(parts.query).get("key") or [""])[0]
        return (name, review_dir, key)

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _route(self, method):
        api = self._api()
        if api is None:
            return False
        name, review_dir, key = api
        if name == "bad":
            self._json(400, {"error": "bad path"})
            return True
        if name == "missing":
            self._json(404, {"error": "no _review folder"})
            return True
        if name == "ping":
            if method == "GET":
                self._json(200, {"ok": True})
            else:
                self._json(405, {"error": "method not allowed"})
            return True
        if not KEY_RE.fullmatch(key):
            self._json(400, {"error": "key must be letters, digits, - or _"})
            return True
        path = os.path.join(review_dir, "feedback", key + ".json")
        if name == "status":
            if method != "GET":
                self._json(405, {"error": "method not allowed"})
                return True
            folder = os.path.join(review_dir, "feedback")
            owners = {}
            for kind in ("seen", "push", "watch", "defaults"):
                for filename in glob.glob(os.path.join(folder, key + "." + kind + "*.json")):
                    suffix = os.path.basename(filename)[len(key) + len(kind) + 1:-5]
                    if suffix and not re.fullmatch(r"-[A-Za-z0-9_-]{1,64}", suffix):
                        continue
                    owner = suffix[1:] if suffix else ""
                    state = owners.setdefault(owner, {})
                    doc = self._read(filename)
                    if kind == "watch":
                        stamp = doc.get("time")
                        state["watching"] = bool(doc.get("active") and isinstance(stamp, (int, float))
                                                 and 0 <= time.time() - stamp < 10)
                    elif kind == "seen":
                        state["notified"] = {**state.get("notified", {}), **self._newer(state.get("notified", {}), doc.get("items"))}
                        state["read"] = doc.get("read", {})
                    elif kind == "push":
                        # 知らせ先へ送れた版も「通知しました」に数える。送れなかった版は入らない
                        state["notified"] = {**state.get("notified", {}), **self._newer(state.get("notified", {}), doc.get("items"))}
                        # 送ろうとして届かなかった版。ページは待ちの動きを止め、チャットで伝えるよう出す
                        sent = doc.get("items") if isinstance(doc.get("items"), dict) else {}
                        tried = doc.get("tried") if isinstance(doc.get("tried"), dict) else {}
                        state["failed"] = {k: v for k, v in tried.items() if sent.get(k) != v}
                        # 送り直しを待っているか。ページは「少しあとに、こちらでも送り直します」と出す
                        state["retrying"] = isinstance(doc.get("retryAt"), (int, float))
                        # なぜ届かないか。ページはそれに合わせて、何をすればよいかを出す
                        if state["failed"]:
                            state["reason"] = _reason(doc.get("lastError"))
                    else:
                        state["defaults"] = doc
            # 知らせ先を登録した持ち主。登録が無ければ、答えはだれのセッションにも届かない
            for owner, filename in _notify_files(folder, key).items():
                state = owners.setdefault(owner, {})
                state["registered"] = True
                # どのチャットか。登録したときの端末の名前（Orca のタブの名前など）と、作業していたフォルダ
                target = _load(filename)
                state["place"] = {"label": str(target.get("label") or "")[:120],
                                  "folder": os.path.basename(str(target.get("cwd") or "").rstrip("/"))[:120]}
                # 通知はしたが、一定時間たっても担当が読んでいない答え。ページは帯で、どのチャットに伝えるかを出す
                unread = _unread(folder, key, owner)
                if unread:
                    state["unread"] = unread
            with push_timers_lock:
                due = push_hold.get((review_dir, key))
            # 保存が止まるのを待っている通知を、いつ送るか（ミリ秒）。待っていなければ null
            self._json(200, {"owners": owners, "shelf": _shelf_list(review_dir, key), "pushAt": int(due * 1000) if due and due > time.time() else None})
            return True
        if name == "replies":
            # 質問箱の「聞きたい」への エージェントの答え。エージェントが scripts/reply.py で書き、ページは読むだけ
            if method == "GET":
                self._json(200, self._read(os.path.join(review_dir, "feedback", key + ".replies.json")))
            else:
                self._json(405, {"error": "method not allowed"})
            return True
        if name == "push":
            # PUT だけにする（tidy と同じ。ほかのサイトからは、ブラウザの事前確認で止まる）
            if method != "PUT":
                self._json(405, {"error": "method not allowed"})
                return True
            _push_now(review_dir, key)
            self._json(202, {"ok": True})
            return True
        if name == "shelf":
            if method == "PUT":
                body = self._json_body(8192)
                if body is None:
                    return True
                try:
                    with write_lock:
                        _put_shelf(review_dir, key, body)
                except ValueError as e:
                    self._json(400, {"error": str(e)})
                    return True
                except OSError as e:
                    self._json(500, {"error": str(e)})
                    return True
                _schedule_push(review_dir, key)
            elif method != "GET":
                self._json(405, {"error": "method not allowed"})
                return True
            self._json(200, {"topics": _shelf_list(review_dir, key)})
            return True
        if name == "tidy":
            if method != "PUT":
                # PUT だけにする。ほかのサイトからの書き換えは、ブラウザの事前確認で止まる
                self._json(405, {"error": "method not allowed"})
                return True
            self._tidy_route(path, key)
            return True
        if method == "GET":
            self._json(200, self._read(path))
        elif method == "PUT":
            doc = self._json_body(MAX_BODY)
            if doc is None:
                return True
            if not isinstance(doc, dict) or not isinstance(doc.get("items", []), list):
                self._json(400, {"error": "body must be an object with items"})
                return True
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with write_lock:
                doc = _merge(self._read(path), doc, key)
                try:
                    _save(path, doc)
                except OSError as e:
                    self._json(500, {"error": str(e)})
                    return True
            # 合わせたあとの全体を返す。ページはこれでほかのタブ・端末の入力も受け取る
            self._json(200, doc)
            _schedule_push(review_dir, key)
        elif method == "DELETE":
            with write_lock:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
            self._json(200, {"ok": True})
        return True

    @staticmethod
    def _newer(have, more):
        """見張りの通知と知らせ先への送信の、カードごとに新しいほうの版。"""
        if not isinstance(more, dict):
            return {}
        return {k: v for k, v in more.items() if isinstance(v, str) and v > str(have.get(k) or "")}

    def _read(self, path):
        """保存してある内容。無ければ空。壊れていたら脇へ退けて空として扱う（次の保存で直る）。"""
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            return doc if isinstance(doc, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                os.replace(path, path + ".broken-" + stamp)
            except OSError:
                pass
            return {}

    def _json_body(self, max_len):
        """本文を JSON のオブジェクトとして読む。読めなければ返事を送って None を返す。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= max_len:
            # 本文を読まずに返すと相手が Broken pipe になるので、つなぎを閉じると伝える
            self.close_connection = True
            self._json(413 if length > max_len else 400, {"error": "bad length"})
            return None
        try:
            doc = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"error": "body is not JSON"})
            return None
        if not isinstance(doc, dict):
            self._json(400, {"error": "body must be an object"})
            return None
        return doc

    def _tidy_route(self, path, key):
        body = self._json_body(4096)
        if body is None:
            return
        # キーはページと同じく、復号する前のパス（location.pathname）から作る
        try:
            raw_path = urlsplit(str(body.get("page") or "")).path
        except ValueError:
            self._json(400, {"error": "bad page"})
            return
        url_path = unquote(raw_path)
        root = os.path.realpath(self.directory)
        page = os.path.join(root, url_path.lstrip("/"))
        if url_path.endswith("/"):
            # フォルダの URL で開いたページは、配信と同じく index.html（無ければ index.htm）
            page = next((p for p in (os.path.join(page, n) for n in ("index.html", "index.htm")) if os.path.isfile(p)), page)
        # リンクはたどった先を書き換える（リンクそのものを普通のファイルに置き換えない）。たどった先が配信の外なら断る
        page = os.path.realpath(page)
        if not page.startswith(root + os.sep) or not page.endswith((".html", ".htm")) or not os.path.isfile(page):
            self._json(400, {"error": "bad page"})
            return
        with write_lock:
            try:
                moved = _tidy(page, raw_path, key, self._read(path).get("items") or [])
            except ValueError as e:
                self._json(400, {"error": str(e)})
                return
            except RuntimeError as e:
                self._json(409, {"error": str(e)})
                return
            except OSError as e:
                self._json(500, {"error": str(e)})
                return
        _log(f"tidied {len(moved)} cards in {page}")
        self._json(200, {"moved": moved})

    def _to_canonical(self):
        """localhost で開かれたページを、同じパスの 127.0.0.1 へ移す。
        ブラウザは localhost と 127.0.0.1 を別のサイトとして扱い、タブの題・アイコン・手元の保存が分かれるため。
        API は移さない。localhost で開いたままのページからの読み書きが、別のサイトへの要求になって失敗するため。"""
        if _host_name(self.headers.get("Host")) != "localhost" or API_RE.match(urlsplit(self.path).path):
            return False
        self.send_response(308)
        self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}{self.path}")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def do_GET(self):
        if self._blocked() or self._to_canonical():
            return
        if not self._route("GET"):
            super().do_GET()

    def do_HEAD(self):
        if self._blocked() or self._to_canonical():
            return
        if self._api() is not None:
            self.send_response(405)
            self.end_headers()
            return
        super().do_HEAD()

    def do_PUT(self):
        if self._blocked():
            return
        if not self._route("PUT"):
            self._json(405, {"error": "method not allowed"})

    def do_DELETE(self):
        if self._blocked():
            return
        if not self._route("DELETE"):
            self._json(405, {"error": "method not allowed"})

    def log_message(self, fmt, *args):
        if os.environ.get("REVIEW_HUB_QUIET"):
            return
        super().log_message(fmt, *args)


class Server(http.server.ThreadingHTTPServer):
    # 標準の待ち行列は 5 件で、画像を一度に読むと接続が切れるため広げる
    request_queue_size = 128
    daemon_threads = True


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--open-tab":
        # 通知を押したとき: 全部の質問箱をまとめるページ（scripts/portal.py）が動いていれば、そこでこのページを開く。
        # ポータルが動いていないときと、ポータルが断ったとき（左の列に無い質問箱）は、Chrome に同じページのタブがあれば前に出し、無ければ開く
        if not _open_in_portal(sys.argv[2]):
            subprocess.run(["osascript", "-", sys.argv[2]], input=OPEN_TAB, capture_output=True, text=True)
        return
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 52417
    root = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(__file__))
    handler = functools.partial(Handler, directory=root)
    # 既定は 0.0.0.0 で、Tailscale を入れたスマホからも開ける（受ける住所は _client_ok で絞る）。この PC だけにするときは 3 つ目の引数か REVIEW_HUB_HOST に 127.0.0.1
    host = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("REVIEW_HUB_HOST") or "0.0.0.0"
    # macOS では 0.0.0.0 と 127.0.0.1 の同じ番号を別々のサーバーが取れてしまい、この PC からは古いほうにつながる
    if port_open(port):
        sys.exit(f"ポート {port} はすでに使われています。前のサーバーが残っていないか確認してください")
    with Server((host, port), handler) as httpd:
        print(f"serving {root} at http://127.0.0.1:{port}/", flush=True)
        phone = _phone_ip() if host == "0.0.0.0" else None
        if phone:
            where = "同じ LAN の" if _allow_lan() else "Tailscale を入れた"
            print(f"  {where}スマホから: http://{phone}:{port}/", flush=True)
        # どう立てたかを残す。hook（scripts/permhook.py）と見張り役（scripts/keepalive.py）が、プロセスを探さずに
        # このサーバーが動いているかを確かめ、止まったら同じ設定で立て直す
        try:
            _write_atomic(os.path.join(root, "_review", RUN_INFO), json.dumps({
                "pid": os.getpid(), "port": port, "host": host,
                "env": {k: os.environ[k] for k in RUN_ENV if k in os.environ}}))
        except OSError:
            pass
        _resume_retries(root)
        threading.Thread(target=_sweep_pushes, args=(root, port, host), daemon=True).start()
        if os.environ.get("REVIEW_HUB_DESKTOP_NOTIFY", "1") != "0":
            threading.Thread(target=_watch_pages, args=(root, port, host), daemon=True).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
