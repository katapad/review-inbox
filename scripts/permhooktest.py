"""permhook.py が、許可の確認を質問箱のカードにし、進めて・待って で決め、答えが無ければカードを消して身を引くかを確かめる。

使い方: python3 permhooktest.py

一時フォルダに質問箱を作って serve.py を立てる（ポート 52320〜）。答えは保存のファイルに直に書く。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "permhook.py"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("OK  " if ok else "NG  ") + name + (f" — {detail}" if detail else ""), flush=True)


TMP = Path(tempfile.mkdtemp(prefix="permhooktest-"))
REPO = TMP / "repo"
INBOX = REPO / "_inbox"
(REPO / ".git").mkdir(parents=True)
(INBOX / "_review" / "feedback").mkdir(parents=True)
shutil.copy(HERE.parent / "assets" / "serve.py", INBOX / "_review" / "serve.py")
PAGE = INBOX / "index.html"
PAGE.write_text('<html data-review-key="permtest"><body>\n<section class="rh-section rh-tidied" id="s-tidied">\n'
                '<details data-review-past data-review-tidied><summary>片付けたカード</summary></details>\n</section>\n</body></html>\n',
                encoding="utf-8")
SAVE = INBOX / "_review" / "feedback" / "permtest.json"
port = next(p for p in range(52320, 52350) if socket.socket().connect_ex(("127.0.0.1", p)))
server = subprocess.Popen([sys.executable, str(INBOX / "_review" / "serve.py"), str(port), str(INBOX), "127.0.0.1"],
                          env=dict(os.environ, REVIEW_HUB_DESKTOP_NOTIFY="0"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)


def hook(event, wait="20"):
    return subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=dict(os.environ, REVIEW_HUB_PERM_WAIT=wait)), json.dumps(event)


def card_id():
    end = time.time() + 5
    while time.time() < end:
        text = PAGE.read_text(encoding="utf-8")
        i = text.find('data-review-id="perm-')
        if i >= 0:
            return text[i + 16:text.index('"', i + 16)]
        time.sleep(0.1)
    return None


def answer(rid, choice, note=""):
    SAVE.write_text(json.dumps({"items": [{"id": rid, "判断": choice, "コメント": note, "時刻": "2026-11-01T00:00:00Z"}]}, ensure_ascii=False))


EVENT = {"hook_event_name": "PermissionRequest", "session_id": "s1", "cwd": str(REPO), "tool_name": "Bash",
         "tool_input": {"command": "curl -H 'Authorization: Bearer abc123' https://x.test --data password=hunter2", "description": "試しに送る"}}
try:
    proc, data = hook(EVENT)
    proc.stdin.write(data)
    proc.stdin.close()
    rid = card_id()
    text = PAGE.read_text(encoding="utf-8")
    check("質問箱に「進めてよいか」のカードを足す", rid and 'data-review-kind="approve"' in text, rid)
    check("カードは片付けた箱の前の節に入る", text.find("s-permission") < text.find("s-tidied"))
    check("パスワードや鍵は伏せる", "hunter2" not in text and "abc123" not in text and "•••" in text)
    answer(rid, "進めて")
    out = json.loads(proc.stdout.read() or "{}")
    check("進めて なら許す", out.get("hookSpecificOutput", {}).get("decision", {}).get("behavior") == "allow", str(out))

    proc, data = hook(EVENT)
    proc.stdin.write(data)
    proc.stdin.close()
    time.sleep(0.5)
    text = PAGE.read_text(encoding="utf-8")
    rid2 = sorted(x.split('"')[0] for x in text.split('data-review-id="')[1:] if x.startswith("perm-"))[-1]
    check("2 枚目は同じ節の末尾に足す", text.count('id="s-permission"') == 1 and rid2 != rid, rid2)
    answer(rid2, "待って", "本番には送らないで")
    out = json.loads(proc.stdout.read() or "{}")
    d = out.get("hookSpecificOutput", {}).get("decision", {})
    check("待って なら断り、ひと言を Claude に返す", d.get("behavior") == "deny" and "本番には送らないで" in d.get("message", ""), str(d))

    proc, data = hook(EVENT)
    proc.stdin.write(data)
    proc.stdin.close()
    time.sleep(0.5)
    text = PAGE.read_text(encoding="utf-8")
    rid3 = sorted(x.split('"')[0] for x in text.split('data-review-id="')[1:] if x.startswith("perm-"))[-1]
    answer(rid3, "聞きたい")
    time.sleep(1.5)
    check("ひと言の無い 聞きたい では、まだ決めない", proc.poll() is None)
    answer(rid3, "聞きたい", "どこに送るの？")
    out = json.loads(proc.stdout.read() or "{}")
    d = out.get("hookSpecificOutput", {}).get("decision", {})
    check("聞きたい なら断り、質問を Claude に返す", d.get("behavior") == "deny" and "どこに送るの？" in d.get("message", "")
          and "待って" not in d.get("message", ""), str(d))

    proc, data = hook(EVENT, wait="1.5")
    out, _ = proc.communicate(data, timeout=20)
    text = PAGE.read_text(encoding="utf-8")
    check("答えが無ければ何も決めずに終わり、カードを消す", out.strip() == "" and text.count('data-review-id="perm-') == 3, out)

    (REPO.parent / "bare" / ".git").mkdir(parents=True)
    proc, data = hook({**EVENT, "cwd": str(REPO.parent / "bare")})
    out, _ = proc.communicate(data, timeout=10)
    check("質問箱の無い案件では何もしない", out.strip() == "")
    server.terminate()
    server.wait(5)
    proc, data = hook(EVENT)
    t0 = time.time()
    out, _ = proc.communicate(data, timeout=10)
    check("サーバーが止まっていれば、すぐ身を引く", out.strip() == "" and time.time() - t0 < 5)
    # 止まったあと、ほかのもの（同じフォルダを配る素の http.server でも）が同じポートを使っていても、質問箱が動いているとは見なさない
    other = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(INBOX)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        proc, data = hook(EVENT)
        t0 = time.time()
        out, _ = proc.communicate(data, timeout=10)
        check("ポートをほかのものが使っていても、身を引く", out.strip() == "" and time.time() - t0 < 5)
    finally:
        other.terminate()
    sys.path.insert(0, str(HERE))
    import permhook
    shown = permhook.what("Other", {"token": "VERY_SECRET_VALUE", "note": "x"}) + permhook.what("Bash", {"command": 'mysql --password="two secret words" -e 1'}) \
        + permhook.what("Bash", {"command": "CLIENT_SECRET=abc123 run"}) + permhook.what("Other", {"password": 'abc"REST_OF_IT'}) \
        + permhook.what("Bash", {"command": 'run --password="' + "a " * 900 + 'TAIL_OF_IT"'}) \
        + permhook.what("Bash", {"command": r"mysql --password=two\ SPACED_REST -e 1"}) \
        + permhook.what("Bash", {"command": "mysql --password='abc'\\''JOINED_REST' --token a,COMMA_REST"})
    check("JSON の値・引用符で囲んだ値・語の後ろの鍵・引用符を含む値・長い値・シェルでつないだ値も伏せる", not any(w in shown for w in ("VERY_SECRET_VALUE", "secret words", "abc123", "REST_OF_IT", "TAIL_OF_IT", "SPACED_REST", "JOINED_REST", "COMMA_REST")), shown)
finally:
    if server.poll() is None:
        server.terminate()
    shutil.rmtree(TMP, ignore_errors=True)
print(f"{sum(results)} / {len(results)} 通過")
sys.exit(0 if all(results) else 1)
