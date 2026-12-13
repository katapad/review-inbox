"""見せる用の案の一覧と質問箱を、いつでも同じ状態で立てる。

    python3 demo.py start  [--dir DIR] [--port 52050]   # 作り直して、まっさらで立てる（動いていれば立て直す）
    python3 demo.py answer [d-quality|d-pin] [--dir DIR] # 「聞きたい」へのエージェントの答えを書き、選択肢 A も書き換える
    python3 demo.py reset  [--dir DIR] [--port 52050]   # start と同じ（まっさらに戻す）
    python3 demo.py stop   [--dir DIR]                   # 止める
    python3 demo.py open   [--port 52050] [--page P]     # Chrome の質問箱のタブを前に出す（無ければ新しいタブ）

start は毎回、このスキルのいまの部品（assets）とデモのページ（assets/demo）を DIR に写し直し、
急ぎのカードの期限を「明日の 18 時」に書き換える。日がたっても期限切れの表示にならない。
ページのキーも毎回新しくする（demo-inbox-<日時>）。ブラウザに残った前の選択や下書きは、前のキーの下に
残るだけで新しいページには出ない。
質問箱のカードの持ち主は demo。知らせ先は、macOS なら画面右上の通知（terminal-notifier があれば、押すと Chrome の
質問箱のタブが前に出る）、ほかでは何もしないコマンドを登録する
（どちらでも「届いた」扱いになり、待ちの点が動く）。
"""
import argparse
import datetime
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

# Chrome のタブを前に出す決まりは、質問箱の通知（serve.py）と 1 つにする
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets"))
from serve import OPEN_TAB, _phone_ip  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")
PARTS = ("review-hub.js", "review-hub.css", "theme.css", "serve.py")
PREFIX = "demo-"
OWNER = "demo"
ANSWERS = {
    "d-quality": ("高画質の写真に切り替わるのは、読み込み終えてから 1 秒ほどあとです。切り替わる瞬間に写真がちらつかないよう、"
                  "少しずつ重ねて切り替える案に変えました。",
                  "最初は軽い写真を出し、高画質の写真を読み込み終えたら、少しずつ重ねて切り替える"),
    "d-pin": ("一覧を自動でスクロールすると、マーカーを押すたびに一覧が上下に大きく動きます。それを避けるため、"
              "一覧はスクロールせず、押したお店の行に色を付ける案に変えました。",
              "一覧は自動でスクロールせず、押したお店の行に色を付ける"),
}


def feedback(d):
    return os.path.join(d, "_review", "feedback")


def pid_file(d):
    return os.path.join(d, "_review", "serve.pid")


def running_pid(d):
    try:
        pid = int(open(pid_file(d)).read().strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return None
    # 番号が別のプロセスに使い回されていたら触らない
    cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return pid if "serve.py" in cmd else None


def stop(d):
    pid = running_pid(d)
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            if not running_pid(d):
                break
            time.sleep(0.1)
    if os.path.exists(pid_file(d)):
        os.remove(pid_file(d))
    return pid


def clear(d):
    fb = feedback(d)
    if not os.path.isdir(fb):
        return
    for name in os.listdir(fb):
        if name.startswith(PREFIX):
            os.remove(os.path.join(fb, name))


def inbox_key(d):
    page = open(os.path.join(d, "inbox.html"), encoding="utf-8").read()
    return re.search(r'data-review-key="([^"]+)"', page).group(1)


def keyed(page, key):
    return re.sub(r'data-review-key="[^"]*"', f'data-review-key="{key}"', page, count=1)


def build(d):
    os.makedirs(feedback(d), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    for name in PARTS:
        shutil.copy2(os.path.join(ASSETS, name), os.path.join(d, "_review", name))
    src = os.path.join(ASSETS, "demo")
    shutil.copytree(os.path.join(src, "sample"), os.path.join(d, "sample"), dirs_exist_ok=True)
    page = open(os.path.join(src, "index.html"), encoding="utf-8").read()
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(keyed(page, f"{PREFIX}review-{stamp}"))
    due = (datetime.datetime.now().astimezone() + datetime.timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
    page = open(os.path.join(src, "inbox.html"), encoding="utf-8").read()
    page = page.replace("__DUE_AT__", due.isoformat()).replace("__DUE__", f"{due.month}/{due.day} 18 時")
    page = keyed(page, f"{PREFIX}inbox-{stamp}")
    with open(os.path.join(d, "inbox.html"), "w", encoding="utf-8") as f:
        f.write(page)


def register(d, port):
    if sys.platform == "darwin" and shutil.which("terminal-notifier"):
        # 押すと Chrome の質問箱のタブを前に出す。-execute はシェルで動くので、パスを引用符で囲む
        opener = shlex.join([sys.executable, os.path.abspath(__file__), "open", "--port", str(port)])
        template = shlex.join(["terminal-notifier", "-title", "質問箱デモ", "-message", "{message}",
                               "-group", "review-inbox-demo", "-execute", opener])
    elif sys.platform == "darwin" and shutil.which("osascript"):
        # osascript の通知は、押すと Script Editor が開く。terminal-notifier が無いときだけ使う
        template = 'osascript -e "display notification \\"{message}\\" with title \\"質問箱デモ\\""'
    else:
        template = f'"{sys.executable}" -c "pass"'
    subprocess.run([sys.executable, os.path.join(HERE, "notify.py"), "register", d, inbox_key(d),
                    "--owner", OWNER, "--via", "command", "--command", template],
                   check=True, stdout=subprocess.DEVNULL)


def serve(d, port):
    log = open(os.path.join(d, "_review", "serve.log"), "a")
    # 試験がカードを足し続けるので、デモではカードが増えたときの Mac の通知を出さない
    proc = subprocess.Popen([sys.executable, os.path.join(d, "_review", "serve.py"), str(port), d],
                            stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
                            env=dict(os.environ, REVIEW_HUB_DESKTOP_NOTIFY="0"))
    with open(pid_file(d), "w") as f:
        f.write(str(proc.pid))
    url = f"http://127.0.0.1:{port}/inbox.html"
    for _ in range(50):
        if proc.poll() is not None:
            sys.exit(f"サーバーが立ちませんでした。ポート {port} がほかで使われていないか確かめてください（記録: {d}/_review/serve.log）")
        try:
            body = urllib.request.urlopen(url, timeout=1).read().decode("utf-8")
            if f'data-review-key="{inbox_key(d)}"' in body:
                return
        except OSError:
            pass
        time.sleep(0.1)
    sys.exit(f"{url} が開けませんでした（記録: {d}/_review/serve.log）")


def open_tab(port, page="inbox.html"):
    url = f"http://127.0.0.1:{port}/{page}"
    if sys.platform != "darwin":
        sys.exit(f"Chrome のタブを開けるのは macOS だけです。{url} を開いてください")
    r = subprocess.run(["osascript", "-", url], input=OPEN_TAB, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"Chrome で開けませんでした: {r.stderr.strip()}")
    print(("前に出しました: " if r.stdout.strip() == "found" else "新しいタブで開きました: ") + url)


def answer(d, card):
    text, option = ANSWERS[card]
    subprocess.run([sys.executable, os.path.join(HERE, "reply.py"), d, inbox_key(d), card, text,
                    "--option", f"A={option}"], check=True)


def main():
    ap = argparse.ArgumentParser(description="見せる用の案の一覧と質問箱を立てる")
    ap.add_argument("action", choices=("start", "answer", "reset", "stop", "open"))
    ap.add_argument("card", nargs="?", default="d-quality", choices=tuple(ANSWERS))
    ap.add_argument("--dir", default=os.path.join(os.path.expanduser("~"), ".cache", "review-inbox-demo"))
    ap.add_argument("--port", type=int, default=52050)
    ap.add_argument("--page", default="inbox.html", help="open で開くページ")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    if a.action in ("start", "reset"):
        stop(d)
        clear(d)
        build(d)
        register(d, a.port)
        serve(d, a.port)
        print(f"立てました（{d}）")
        print(f"  質問箱:   http://127.0.0.1:{a.port}/inbox.html")
        print(f"  案の一覧: http://127.0.0.1:{a.port}/index.html")
        phone = _phone_ip()
        if phone:
            print(f"  スマホ（Tailscale）から: http://{phone}:{a.port}/inbox.html")
    elif a.action == "answer":
        answer(d, a.card)
    elif a.action == "open":
        open_tab(a.port, a.page)
    else:
        print("止めました" if stop(d) else "動いていませんでした")


if __name__ == "__main__":
    main()
