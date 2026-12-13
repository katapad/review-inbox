"""質問箱の答えを持ち主の知らせ先へ送る仕組み（serve.py の push と scripts/notify.py）を確かめる。

使い方:
    uv run --with playwright python pushtest.py http://127.0.0.1:52481/ --root <配信しているフォルダ> [--orca] [--tmux]

URL は新しい serve.py の配信の根。--root はその配信のフォルダで、_review/ がある所。
保存キー・登録・HTML は検証専用に作り、終わりに消す。
--orca は `orca terminal create` で作った自分専用のターミナルに本当に送る。--tmux は専用の tmux サーバーを
作って send-keys が届くかを見る。どちらも最後に閉じる。依頼者や調整役のターミナルには送らない。
cmux はこのテストでは確かめない。
サーバーの REVIEW_HUB_PUSH_DELAY は既定の 3 秒のままにしておく。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

args = sys.argv[1:]
if not args or args[0].startswith("-") or "--root" not in args:
    print(__doc__)
    sys.exit(2)
BASE = args[0].split("#")[0].rstrip("/") + "/"
ROOT = Path(args[args.index("--root") + 1]).resolve()
HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "scripts" if (HERE / "scripts").is_dir() else HERE
NOTIFY = SCRIPTS / "notify.py"
STAMP = __import__("uuid").uuid4().hex[:10]
KEY = f"pushtest-{STAMP}"
API = BASE + "_review/api/"
FEEDBACK = ROOT / "_review" / "feedback"
WORK = Path(tempfile.mkdtemp(prefix="pushtest-"))
PAGE = ROOT / f"{KEY}.html"
# 依頼者の入力に見立てた文。知らせの文に混ざってはいけない
INJECT = "INJECT-題; rm -rf ~ $(whoami)"
results = []
cleanups = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


def stamp():
    time.sleep(0.002)
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def api(method, name, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = Request(API + name + "?key=" + KEY, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as r:
        return r.status, json.loads(r.read() or b"{}")


def item(rid, owner, choice="A", when=None):
    return {"id": rid, "番号": "1-1", "型": "決めること", "持ち主": owner, "案": INJECT, "判断": choice,
            "選んだ": INJECT, "コメント": INJECT, "時刻": when or stamp(), "ピン": []}


def put(*items):
    t0 = time.monotonic()
    code, doc = api("PUT", "feedback", {"items": list(items)})
    return code, time.monotonic() - t0


def recorder(name, fail=False):
    """引数を 1 行ずつ書き残す偽のコマンド。fail なら書いてから失敗で終わる。"""
    log = WORK / f"{name}.log"
    script = WORK / f"{name}.py"
    script.write_text("import json, sys\n"
                      f"open({str(log)!r}, 'a', encoding='utf-8').write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')\n"
                      + ("sys.exit(7)\n" if fail else ""))
    return log, f"{sys.executable} {script}"


def lines(log):
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


# 答えの通知は、保存が REVIEW_HUB_PUSH_SETTLE 秒（デモは既定の 10 秒）止まってから送る
SETTLE = 10


def wait_lines(log, n, limit=SETTLE + 6):
    end = time.monotonic() + limit
    while time.monotonic() < end and len(lines(log)) < n:
        time.sleep(0.2)
    # まとめの確認のため、余分な送信が来ないことも少し待って見る
    time.sleep(1.0)
    return lines(log)


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ORCA_TERMINAL_HANDLE", "ORCA_AGENT_SESSION_ID", "ORCA_CLI_COMMAND", "TMUX", "CMUX_"))}
    env.update(extra)
    return env


def notify(*argv, env=None):
    return subprocess.run([sys.executable, str(NOTIFY), *argv], capture_output=True, text=True, env=env or clean_env())


def register(owner, *extra, env=None):
    r = notify("register", str(ROOT), KEY, "--owner", owner, *extra, env=env)
    if r.returncode:
        raise SystemExit("register failed: " + r.stderr)
    return json.loads(r.stdout)


def status(owner):
    return api("GET", "status")[1].get("owners", {}).get(owner, {})


def cleanup():
    for fn in reversed(cleanups):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 片付けは最後まで続ける
            print("cleanup:", e)
    for path in FEEDBACK.glob(KEY + ".*"):
        path.unlink(missing_ok=True)
    for path in FEEDBACK.glob("." + KEY + ".*"):
        path.unlink(missing_ok=True)
    PAGE.unlink(missing_ok=True)
    shutil.rmtree(WORK, ignore_errors=True)


__import__("atexit").register(cleanup)

ping = urlopen(API + "ping", timeout=5).read()
check("配信が応える", b"true" in ping, ping.decode())

# ---- 登録の安全 ----
code = None
try:
    urlopen(Request(BASE + f"_review/feedback/{KEY}.notify-x.json"), timeout=5)
except Exception as e:  # noqa: BLE001
    code = getattr(e, "code", None)
check("feedback フォルダは配信から読めない", code == 404, str(code))
try:
    api("PUT", "notify", {"commands": [["/bin/echo"]]})
    put_notify = 200
except Exception as e:  # noqa: BLE001
    put_notify = getattr(e, "code", None)
check("知らせ先はページの API から登録できない", put_notify in (404, 405), str(put_notify))
bad = subprocess.run([sys.executable, str(NOTIFY), "register", str(ROOT), "bad.key", "--owner", "a"], capture_output=True)
check("notify.py は不正なキーを断る", bad.returncode == 2)
no_target = notify("register", str(ROOT), KEY, "--owner", "nobody")
check("Orca のターミナルとチャット・tmux・cmux が無く --command も無ければ登録しない", no_target.returncode == 2 and "--command" in no_target.stderr,
      no_target.stderr.strip()[-80:])

# ---- (a) コマンドの知らせ先 ----
OWNER_A, OWNER_B, OWNER_C = f"pt-a-{STAMP}", f"pt-b-{STAMP}", f"pt-c-{STAMP}"
log_a, cmd_a = recorder("a")
reg = register(OWNER_A, "--command", cmd_a + " --text {message}")
check("--command で登録でき、登録ファイルが feedback に残る", reg["via"] == "command"
      and (FEEDBACK / f"{KEY}.notify-{OWNER_A}.json").exists(), reg["file"])
code, took = put(item("q1", OWNER_A))
check("保存は知らせを待たずに返る", code == 200 and took < 1.0, f"{took:.2f} 秒")
got = wait_lines(log_a, 1)
sent = got[0] if got else []
message = sent[-1] if sent else ""
check("(a) 答えを入れると 1 回だけ一文が届く", len(got) == 1 and sent[:1] == ["--text"], str(got)[:200])
check("(a) 文は決まった形で、キーと持ち主が入る",
      message == f"質問箱に新しい答えがあります。{ROOT} {KEY} を inboxwatch.py --owner {OWNER_A} --once で確認してください", message)
check("(a) 文に依頼者の入力が混ざらない", "INJECT" not in json.dumps(got, ensure_ascii=False))
st = status(OWNER_A)
q1 = {it["id"]: it for it in api("GET", "feedback")[1]["items"]}["q1"]
check("(4) 送れた版は status の notified に入る", st.get("notified", {}).get("q1") == q1["時刻"], str(st.get("notified")))

# 同じ版を保存し直しても送らない。読んだ印の後の見張りとの関係も崩さない
put(q1)
check("(a) 同じ版の保存し直しでは送らない", len(wait_lines(log_a, 2, 4.5)) == 1)
time.sleep(SETTLE)  # 見張りも、保存が止まるまでは答えを出さない
watch = subprocess.run([sys.executable, str(SCRIPTS / "inboxwatch.py"), str(ROOT), KEY, "--owner", OWNER_A, "--once"],
                       capture_output=True, text=True)
check("知らせの後も inboxwatch.py --once はその答えを出す", watch.returncode == 0 and "id=q1" in watch.stdout, watch.stdout[:120])

# ---- (b) 続けての答えは 1 回にまとめる ----
for i, choice in enumerate(("A", "B", "C")):  # ほか・待っては待たずに送るので、まとめの確認には入れない
    put(item(f"b{i}", OWNER_A, choice))
    time.sleep(0.5)
got = wait_lines(log_a, 2)
check("(b) 続けて 3 回答えても 1 回にまとまる", len(got) == 2, f"{len(got) - 1} 回")
asked = item("ask1", OWNER_A, "聞きたい")
put(asked)
check("「聞きたい」でも送る", len(wait_lines(log_a, 3)) == 3)
put(item("seen1", OWNER_A, "見た"), item("undo1", OWNER_A, ""))
check("報告の「見た」と取り消しでは送らない", len(wait_lines(log_a, 4, 4.5)) == 3)

# ---- (c) よその持ち主・持ち主の無いカード ----
log_b, cmd_b = recorder("b")
register(OWNER_B, "--command", cmd_b)
put(item("c1", OWNER_B))
got_b = wait_lines(log_b, 1)
check("(c) よその持ち主のカードは、その持ち主の知らせ先にだけ届く", len(got_b) == 1 and len(lines(log_a)) == 3,
      f"B {len(got_b)} 回・A {len(lines(log_a)) - 3} 回増")
put(item("c2", ""), item("c3", f"pt-none-{STAMP}"))
time.sleep(4.5)
check("(c) 持ち主の無いカード・登録の無い持ち主のカードでは送らない", len(lines(log_a)) == 3 and len(lines(log_b)) == 1)
check("持ち主の無いカードは登録できない", notify("register", str(ROOT), KEY, "--owner", "", "--command", cmd_b).returncode == 2)

# ---- (d) 送れないとき ----
log_c, cmd_c = recorder("c", fail=True)
register(OWNER_C, "--command", cmd_c)
code, took = put(item("d1", OWNER_C))
check("(d) 送れなくても保存は成功する", code == 200 and took < 1.0 and "d1" in {it["id"] for it in api("GET", "feedback")[1]["items"]})
wait_lines(log_c, 1)
record = json.loads((FEEDBACK / f"{KEY}.push-{OWNER_C}.json").read_text(encoding="utf-8"))
check("(d) 失敗を記録に残す", "exit 7" in record.get("lastError", "") and "d1" in record.get("tried", {}), record.get("lastError", ""))
check("(d) 送れなかった版は「通知しました」にしない", "d1" not in status(OWNER_C).get("notified", {}))
d1 = {it["id"]: it for it in api("GET", "feedback")[1]["items"]}["d1"]
put(d1)
put(item("other", OWNER_A, "B"))
time.sleep(4.5)
check("(d) 同じ答えでは送り直さない", len(lines(log_c)) == 1, f"{len(lines(log_c))} 回")
(FEEDBACK / f"{KEY}.notify-{OWNER_C}.json").write_text('{"owner": "%s", "commands": [["relative-cmd"]]}' % OWNER_C)
put(item("d2", OWNER_C))
time.sleep(SETTLE + 2)
record = json.loads((FEEDBACK / f"{KEY}.push-{OWNER_C}.json").read_text(encoding="utf-8"))
check("壊れた登録は動かさず記録だけ残す", record.get("lastError") == "invalid notify registration" and len(lines(log_c)) == 1)
r = notify("unregister", str(ROOT), KEY, "--owner", OWNER_C)
check("unregister で登録と記録が消える", r.returncode == 0 and not list(FEEDBACK.glob(f"{KEY}.*-{OWNER_C}.json")))

# ---- notify.py test ----
before = len(lines(log_b))
r = notify("test", str(ROOT), KEY, "--owner", OWNER_B)
got_b = lines(log_b)
check("notify.py test は試しの一文を 1 回送る", r.returncode == 0 and len(got_b) == before + 1 and "試し" in got_b[-1][-1], r.stderr)

# ---- (e) Orca: 偽の orca コマンド ----
OWNER_O = f"pt-o-{STAMP}"
log_o, cmd_o = recorder("orca")
reg = register(OWNER_O, env=clean_env(ORCA_TERMINAL_HANDLE="term_pushtest_fake", ORCA_CLI_COMMAND=cmd_o))
check("(e) ORCA_TERMINAL_HANDLE があれば Orca に決まる", reg["via"] == "orca" and reg["target"] == "term_pushtest_fake", str(reg))
put(item("e1", OWNER_O))
got = wait_lines(log_o, 1)
check("(e) 偽の orca に terminal send --terminal --text --enter で送る",
      len(got) == 1 and got[0][:4] == ["terminal", "send", "--terminal", "term_pushtest_fake"]
      and got[0][4] == "--text" and got[0][6:] == ["--enter"] and OWNER_O in got[0][5], str(got)[:200])

if "--orca" in args:
    orca = shutil.which(os.environ.get("ORCA_CLI_COMMAND") or "orca")
    landed = WORK / "orca-landed.txt"
    out = subprocess.run([orca, "terminal", "create", "--title", f"pushtest {STAMP}",
                          "--command", f"cat >> {landed}", "--json"], capture_output=True, text=True)
    m = re.search(r"term_[0-9a-f-]{8,}", out.stdout)
    if not m:
        check("(e) Orca のテスト用ターミナルを作れる", False, out.stdout[-200:] + out.stderr[-200:])
    else:
        handle = m.group(0)
        assert handle != os.environ.get("ORCA_TERMINAL_HANDLE"), "refusing to send to this terminal"
        cleanups.append(lambda: subprocess.run([orca, "terminal", "close", "--terminal", handle, "--tab"], capture_output=True))
        OWNER_R = f"pt-r-{STAMP}"
        time.sleep(2)
        reg = register(OWNER_R, env=clean_env(ORCA_TERMINAL_HANDLE=handle))
        put(item("e2", OWNER_R))
        end = time.monotonic() + 15
        while time.monotonic() < end and not (landed.exists() and "inboxwatch.py" in landed.read_text()):
            time.sleep(0.3)
        text = landed.read_text() if landed.exists() else ""
        check("(e) 本物の Orca: 自分で作ったターミナルに一文が届く", f"--owner {OWNER_R} --once" in text and "INJECT" not in text,
              f"{handle} {text.strip()[:80]}")
        record = json.loads((FEEDBACK / f"{KEY}.push-{OWNER_R}.json").read_text(encoding="utf-8"))
        check("(e) 本物の Orca: 送れた記録が残る", "e2" in record.get("items", {}), record.get("lastError", ""))

# ---- (f) tmux ----
if "--tmux" in args:
    tmux = shutil.which("tmux")
    name = f"pushtest-{STAMP}"
    landed = WORK / "tmux-landed.txt"
    subprocess.run([tmux, "-L", name, "new-session", "-d", "-s", name, f"cat >> {landed}"], check=True)
    pane = subprocess.run([tmux, "-L", name, "display", "-p", "-t", name, "#{pane_id}"], capture_output=True, text=True).stdout.strip()
    sock = subprocess.run([tmux, "-L", name, "display", "-p", "-t", name, "#{socket_path}"], capture_output=True, text=True).stdout.strip()
    # kill-server はソケットのファイルを残すので、それも消す
    cleanups.append(lambda: (subprocess.run([tmux, "-L", name, "kill-server"], capture_output=True),
                             Path(sock).unlink(missing_ok=True) if sock.endswith(name) else None))
    OWNER_T = f"pt-t-{STAMP}"
    reg = register(OWNER_T, env=clean_env(TMUX=f"{sock},0,0", TMUX_PANE=pane))
    check("(f) TMUX と TMUX_PANE があれば tmux に決まる", reg["via"] == "tmux" and reg["target"] == pane, str(reg))
    put(item("f1", OWNER_T))
    end = time.monotonic() + 10
    while time.monotonic() < end and not (landed.exists() and "\n" in landed.read_text()):
        time.sleep(0.2)
    text = landed.read_text() if landed.exists() else ""
    check("(f) tmux のペインに一文と Enter が届く", text.endswith("\n") and f"--owner {OWNER_T} --once" in text
          and "INJECT" not in text, text.strip()[:80])

# ---- (g) 保存が止まってから知らせる ----
# 担当のカードが残っていても待たない（D-18）。続けて答えているあいだは、保存が 10 秒止まるまでまとめる。
# 古いページは「まだ答えていない」を添えてくるが、もう読まない
def put_left(left, *items):
    return api("PUT", "feedback", {"まだ答えていない": left, "items": list(items)})[0]


def watch_once(owner):
    return subprocess.run([sys.executable, str(SCRIPTS / "inboxwatch.py"), str(ROOT), KEY, "--owner", owner, "--once"],
                          capture_output=True, text=True)


OWNER_G = f"pt-g-{STAMP}"
log_g, cmd_g = recorder("g")
register(OWNER_G, "--command", cmd_g)
put_left({OWNER_G: 2}, item("g1", OWNER_G))
check("(g) 保存が止まるまでは、答えでは送らない", len(wait_lines(log_g, 1, 5)) == 0, f"{len(lines(log_g))} 回")
w = watch_once(OWNER_G)
check("(g) 見張りも、保存が止まるまでは答えを出さない", w.returncode == 3 and "g1" not in w.stdout, w.stdout[:120])
put_left({OWNER_G: 2}, item("gq", OWNER_G, "聞きたい"))
check("(g) 聞きたいは、残りがあってもすぐ送る", len(wait_lines(log_g, 1, 6)) == 1, f"{len(lines(log_g))} 回")
w = watch_once(OWNER_G)
check("(g) 見張りも、聞きたいだけを先に出す", "id=gq" in w.stdout and "id=g1" not in w.stdout, w.stdout[:160])
put_left({OWNER_G: 2}, item("gx", OWNER_G, "ほか"))
check("(g) ひと言を書いて送った「ほか」も、残りがあってもすぐ送る", len(wait_lines(log_g, 2, 6)) == 2, f"{len(lines(log_g))} 回")
w = watch_once(OWNER_G)
check("(g) 見張りも、ひと言を書いて送った答えは先に出す", "id=gx" in w.stdout and "id=g1" not in w.stdout, w.stdout[:160])
t0 = time.monotonic()
put_left({OWNER_G: 2}, item("g2", OWNER_G))
early = len(wait_lines(log_g, 3, 6))
got = wait_lines(log_g, 3, 15)
check("(g) 続けて答えているあいだは送らない", early == 2, f"{time.monotonic() - t0:.1f} 秒で {early - 2} 回")
check("(g) 担当のカードが残っていても、保存が止まると 1 回だけ送る", len(got) == 3, f"{len(got) - 2} 回")

# (h) コメントの欄で文を打っているあいだの保存（「書いている」付き）では送らない。欄から離れた保存で送る（2026-12-11 の依頼者の決定）
OWNER_H = f"pt-h-{STAMP}"
log_h, cmd_h = recorder("h")
register(OWNER_H, "--command", cmd_h)
typing_item = dict(item("hx", OWNER_H, "ほか"), **{"書いている": True})
put(typing_item)
check("(h) 書いている途中の「ほか」は送らない", len(wait_lines(log_h, 1, 6)) == 0, f"{len(lines(log_h))} 回")
w = watch_once(OWNER_H)
check("(h) 見張りも、書いている途中のカードは出さない", "id=hx" not in w.stdout, w.stdout[:120])
put(item("hx", OWNER_H, "ほか"))
check("(h) 欄から離れた保存で 1 回だけ送る", len(wait_lines(log_h, 1, 6)) == 1, f"{len(lines(log_h))} 回")
w = watch_once(OWNER_G)
check("(g) そのあと見張りは、まとめて答えを出す", "id=g1" in w.stdout and "id=g2" in w.stdout, w.stdout[:200])

# ---- (4) ページの札 ----
OWNER_P = f"pt-p-{STAMP}"
log_p, cmd_p = recorder("page")
register(OWNER_P, "--command", cmd_p)
PAGE.write_text(f"""<!doctype html>
<html lang="ja" data-review-key="{KEY}" data-review-mode="inbox">
<head><meta charset="utf-8"><title>知らせの確認</title>
<link rel="stylesheet" href="_review/review-hub.css"><link rel="stylesheet" href="_review/theme.css">
<script src="_review/review-hub.js" defer></script></head>
<body><div data-review-bar></div>
<section class="rh-section"><h2>【決めること】知らせの確認</h2><div class="rh-grid">
<article class="rh-card" data-review-id="page1" data-review-kind="decide" data-review-owner="{OWNER_P}" data-review-agent="claude">
<h3>知らせが届いたら札が変わるか</h3><ol class="rh-options"><li data-option="A">変わる</li><li data-option="B">変わらない</li></ol></article>
<article class="rh-card" data-review-id="page2" data-review-kind="decide" data-review-owner="{OWNER_C}" data-review-agent="codex">
<h3>送れなかったら札はそのままか</h3><ol class="rh-options"><li data-option="A">そのまま</li><li data-option="B">変わる</li></ol></article>
</div></section></body></html>
""", encoding="utf-8")
log_f, cmd_f = recorder("page-fail", fail=True)
register(OWNER_C, "--command", cmd_f)
# 登録すると、前に答えてまだ送っていない分をすぐ送る。その分は数えない
time.sleep(1.5)
before_f = len(lines(log_f))
from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as p:
    browser = p.chromium.launch()
    pg = browser.new_page()
    pg.goto(BASE + PAGE.name)
    pg.wait_for_function("document.documentElement.dataset.rhSaveMode === 'api'")
    for rid in ("page1", "page2"):
        pg.locator(f'[data-review-id="{rid}"] .rh-choice').first.click()
    sent_label = """id => { const n = document.querySelector('[data-review-id="' + id + '"] .rh-sent'); return n ? n.textContent : ''; }"""
    try:
        pg.wait_for_function("() => /通知しました/.test(document.querySelector('[data-review-id=\"page1\"] .rh-sent')?.textContent || '')",
                             timeout=15000)
    except Exception:  # noqa: BLE001
        pass
    label = pg.evaluate(sent_label, "page1")
    check("(4) 送れたら札が「Claude に通知しました」になる", label == "✓ 保存しました。Claude に通知しました", label)
    other = pg.evaluate(sent_label, "page2")
    check("(4) 送れなかったカードのラベルは「保存しました」のまま", other.strip() == "✓ 保存しました" and len(lines(log_f)) == before_f + 1, other)
    check("(4) ページの答えでも一文に入力が混ざらない", len(lines(log_p)) == 1 and "変わる" not in json.dumps(lines(log_p), ensure_ascii=False))
    # 聞きたい: 知らせ先があれば待ちの点が動く。送れなかったら点を消し、チャットで伝えるよう出す
    for rid in ("page1", "page2"):
        card = pg.locator(f'[data-review-id="{rid}"]')
        card.locator("h3").click()
        card.locator(".rh-ask-btn").click()
        card.locator(".rh-ask-send").click()
    pg.wait_for_function("() => document.querySelector('[data-review-id=\"page1\"] .rh-waiting[data-active=true]')", timeout=8000)
    check("(5) 知らせ先があると、答えを待つ点が動く", True)
    try:
        pg.wait_for_function("() => /届きませんでした/.test(document.querySelector('[data-review-id=\"page2\"] .rh-answer')?.textContent || '')", timeout=15000)
    except Exception:  # noqa: BLE001
        pass
    txt2 = pg.locator('[data-review-id="page2"] .rh-answer').inner_text()
    check("(5) 送れなかった質問は点を消し、チャットで伝えるよう出す",
          "届きませんでした" in txt2 and pg.locator('[data-review-id="page2"] .rh-waiting').count() == 0, txt2)
    check("(5) status に送れなかった版が出る", "page2" in status(OWNER_C).get("failed", {}), str(status(OWNER_C).get("failed")))
    browser.close()

print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
