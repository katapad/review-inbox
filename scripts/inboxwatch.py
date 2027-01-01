"""Watch an owner's feedback. --once checks at a work boundary; no events exits 3.

Questions are reported at once. Answers wait until saving has paused
(REVIEW_HUB_PUSH_SETTLE, 10 s), even if the owner still has unanswered cards.

A seen marker proves output, not that an agent read it. After reading, use
--ack CARD --version TIMESTAMP. Use --started CARD only after actually starting
an expired decide card's default. Approval cards never advance on a deadline.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
from pathlib import Path
import os
import re
import sys
import tempfile
import time
import uuid

from deadlines import expired

# 答えを知らせる時の決まりは serve.py と 1 つにする（片方だけ直してずれないように）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "assets"))
from serve import SHELF_NEWS, URGENT, _hold_for, _seconds, _shelf, _shelf_news, _typing, _unsent  # noqa: E402

OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
NOT_ANSWER = {"", "聞きたい", "見た"}


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def feedback_items(root, key):
    """A missing file means no response; corrupt/unreadable data never grants a default."""
    try:
        with open(base_of(root, key) + ".json", encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        path = Path(base_of(root, key) + ".json")
        if any(path.parent.glob(path.name + ".broken-*")):
            raise ValueError("feedback was quarantined; restore or explicitly repair it before proceeding")
        return []
    if not isinstance(doc, dict) or not isinstance(doc.get("items", []), list):
        raise ValueError("invalid feedback; repair it before checking deadlines")
    items = doc.get("items", [])
    ids = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in ids:
            raise ValueError("invalid or duplicate feedback item; repair before checking deadlines")
        if any(not isinstance(item.get(field, ""), str) for field in ("判断", "コメント", "時刻", "持ち主")) or not isinstance(item.get("ピン", []), list):
            raise ValueError("invalid feedback fields; repair before checking deadlines")
        ids.add(item["id"])
    return items


def base_of(root, key):
    if not KEY_RE.fullmatch(key):
        raise ValueError("invalid page key")
    return os.path.join(root, "_review", "feedback", key)


def owner_suffix(owner):
    if owner and not OWNER_RE.fullmatch(owner):
        raise ValueError("invalid owner")
    return "-" + owner if owner else ""


def seen_path(root, key, owner):
    return base_of(root, key) + ".seen" + owner_suffix(owner) + ".json"


def mine(items, owner):
    return [it for it in items if isinstance(it, dict) and str(it.get("持ち主") or "") == (owner or "")]


def asks(items, replies):
    out = []
    for it in items:
        if it.get("判断") != "聞きたい":
            continue
        rep = replies.get(it.get("id"))
        if isinstance(rep, dict) and str(rep.get("time") or "") >= str(it.get("時刻") or ""):
            continue
        out.append(it)
    return out


def answers(items, seen):
    return [it for it in items if str(it.get("判断") or "") not in NOT_ANSWER
            and str(it.get("時刻") or "") > str(seen.get(it.get("id")) or "")]


def hold_for(base):
    """答えを知らせるまで、あと何秒待つか。0 ならいま知らせる。"""
    path = base + ".json"
    try:
        quiet = time.time() - os.path.getmtime(path)
    except OSError:
        return 0.0
    return _hold_for(quiet)


def head(kind, it):
    return f"{kind} {it.get('番号') or '-'} id={it.get('id')} 型={it.get('型') or ''}"


def show_ask(it):
    print(head("聞きたい", it))
    print(f"  問い: {it.get('案') or ''}")
    print(f"  質問: {it.get('コメント') or 'ひと言なし。問いと選択肢を言い換えて答える'}")


def show_answer(it):
    print(head("答え", it) + f" 判断={it.get('判断')} 選んだ={it.get('選んだ') or ''}")
    print(f"  問い: {it.get('案') or ''}")
    if it.get("コメント"):
        print(f"  コメント: {it['コメント']}")
    if it.get("ピン"):
        print(f"  ピン {len(it['ピン'])} 個")


def show_shelf(topic, entry):
    if entry["back"]:
        print(f"棚上げから戻った 話題={topic}")
        print("  作業を再開してよい。棚上げのあいだに過ぎた期限では、返事が無いときの選択肢に進まず、答えを待つ")
        return
    until = f"{entry['until']} に戻す" if entry.get("until") else "依頼者が戻すまで"
    print(f"棚上げ 話題={topic} {until}")
    print(f"  理由: {entry.get('reason') or ''}")
    print("  この話題の作業を止め、新しいカードも足さない")


def atomic(path, doc):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".review-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def locked(root):
    folder = os.path.join(root, "_review", "feedback")
    os.makedirs(folder, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check(root, key, owner):
    base = base_of(root, key)
    items = mine(feedback_items(root, key), owner)
    seen = load(seen_path(root, key, owner)).get("items", {})
    # まだ答えている途中なら、答えは次に回す。聞きたいと、ひと言を書いて送った答え（ほか・待って）は待たせない
    ans = answers(items, seen)
    if hold_for(base) > 0:
        # サーバーがもう通知した答えは待たせない。「今すぐ送る」や、別のカードの保存の直後に読みに来た担当へ、空を返さない
        sent = load(base + ".push" + owner_suffix(owner) + ".json").get("items") if owner else None
        sent = sent if isinstance(sent, dict) else {}
        ans = [it for it in ans if it.get("判断") in URGENT
               or str(it.get("時刻") or "") <= str(sent.get(it.get("id")) or "")]
    # コメントの欄で文を打っている途中のカードは、書き終わるまで出さない（serve.py の通知と同じ）
    typing = {rid for rid, age in _typing(ans).items() if age < _seconds("REVIEW_HUB_TYPING_MAX", 120)}
    ans = [it for it in ans if it.get("id") not in typing]
    return asks(items, load(base + ".replies.json")), ans, seen


def scan(root, key, owner):
    """Emit and persist a notification under the same lock, preventing duplicate answers."""
    with locked(root):
        q, ans, seen = check(root, key, owner)
        base = base_of(root, key)
        path = seen_path(root, key, owner)
        doc = load(path)
        defaults = doc.get("deadlines", {})
        due = expired(root, key, owner, feedback_items(root, key))
        due = [it for it in due if defaults.get(it["id"]) != it["due"] + "|" + it["default"]]
        shelf = _shelf(os.path.join(root, "_review"), key)
        news = _unsent(_shelf_news(shelf, owner or ""), {}, seen)
        for name in news:
            show_shelf(name[len(SHELF_NEWS):], shelf[name[len(SHELF_NEWS):]])
        for it in q:
            show_ask(it)
        for it in ans:
            show_answer(it)
        for it in q + ans:
            print(f"  読んだ印: --ack {it['id']} --version {it.get('時刻', '')}")
        for it in due:
            print(f"期限切れ id={it['id']} 既定={it['default']} 既定で進めてよい。着手後に --started {it['id']} を実行する")
            defaults[it["id"]] = it["due"] + "|" + it["default"]
        if q or ans or due or news:
            # Flush output before marking it as notified. Questions remain repeatable until replied.
            sys.stdout.flush()
            seen.update({it["id"]: str(it.get("時刻") or "") for it in q + ans})
            seen.update(news)
            doc.update({"items": seen, "notifiedAt": now_iso(), "deadlines": defaults})
            atomic(path, doc)
            return True
    return False


def acknowledge(root, key, owner, rid, version):
    with locked(root):
        items = mine(feedback_items(root, key), owner)
        current = next((it for it in items if it.get("id") == rid), None)
        path = seen_path(root, key, owner)
        doc = load(path)
        if not current or current.get("時刻") != version or doc.get("items", {}).get(rid) != version:
            raise ValueError("the notified version changed or does not belong to this owner; check again")
        doc.setdefault("read", {})[rid] = {"version": version, "at": now_iso()}
        atomic(path, doc)


def started(root, key, owner, rid):
    with locked(root):
        base = base_of(root, key)
        cards = expired(root, key, owner, feedback_items(root, key))
        card = next((c for c in cards if c["id"] == rid), None)
        if not card:
            raise ValueError("no eligible expired decide card; never advance approvals or answered cards")
        path = base + ".defaults" + owner_suffix(owner) + ".json"
        doc = load(path)
        doc[rid] = {"due": card["due"], "default": card["default"], "startedAt": now_iso()}
        atomic(path, doc)


def run(a):
    base = base_of(a.root, a.key)
    if a.notify:
        # The push from serve.py is the main path; this watcher stays as the fallback, so a failed registration only warns
        from notify import register
        try:
            doc = register(os.path.abspath(a.root), a.key, a.owner)
            print(f"知らせ先を登録しました: {doc['via']} {doc['target']}", file=sys.stderr)
        except (ValueError, OSError) as e:
            print(f"知らせ先を登録できませんでした: {e}", file=sys.stderr)
    if a.ack:
        acknowledge(a.root, a.key, a.owner, a.ack, a.version)
        return 0
    if a.started:
        started(a.root, a.key, a.owner, a.started)
        return 0
    token = uuid.uuid4().hex
    beat_path = base + ".watch" + owner_suffix(a.owner) + ".json"
    end = time.monotonic() + a.timeout
    try:
        while True:
            if not a.once:
                atomic(beat_path, {"token": token, "owner": a.owner or "", "time": time.time(), "active": True})
            if scan(a.root, a.key, a.owner):
                return 0
            if a.once:
                return 3
            if time.monotonic() >= end:
                # 時間切れは、答えが無いというだけ。依頼者に伝える話ではない（伝えると、答えを待たせているように読める）
                print("見張りの時間切れ。新しい答えはありません。依頼者には伝えないでください。"
                      "知らせ先を登録してあれば、答えが入ると質問箱のサーバーがこのセッションに送るので、見張りは動かし直さなくてよい")
                return 3
            time.sleep(min(a.interval, 3, max(0, end - time.monotonic())))
    finally:
        if not a.once and load(beat_path).get("token") == token:
            atomic(beat_path, {"token": token, "time": time.time(), "active": False})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root")
    ap.add_argument("key")
    ap.add_argument("--owner", help="stable card owner; omitted means unowned cards only")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=3)
    ap.add_argument("--timeout", type=float, default=7200)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--ack", metavar="CARD")
    action.add_argument("--started", metavar="CARD")
    ap.add_argument("--version")
    ap.add_argument("--notify", action="store_true",
                    help="also register this terminal as the owner's push target (notify.py register --via auto)")
    a = ap.parse_args()
    if not KEY_RE.fullmatch(a.key) or (a.owner is not None and not OWNER_RE.fullmatch(a.owner)):
        ap.error("invalid key or owner")
    if not math.isfinite(a.interval) or a.interval <= 0 or not math.isfinite(a.timeout) or a.timeout < 0:
        ap.error("interval must be positive and timeout nonnegative")
    if a.ack and not a.version:
        ap.error("--ack requires --version from the notification")
    if a.notify and not a.owner:
        ap.error("--notify requires --owner; unowned cards are never pushed")
    try:
        sys.exit(run(a))
    except (ValueError, OSError) as e:
        ap.error(str(e))


if __name__ == "__main__":
    main()
