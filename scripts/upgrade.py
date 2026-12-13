"""動いている質問箱・案の一覧の部品（review-hub.js・review-hub.css・theme.css・serve.py）を、このスキルのいまの版にそろえる。

    python3 upgrade.py                 # この PC で動いている serve.py を探して、違う部品だけ写し直し、サーバーを立て直す
    python3 upgrade.py --dry-run       # 何を写すかだけ出す
    python3 upgrade.py <root> ...      # フォルダを指定する（動いていなければ写すだけ）

部品は質問箱ごとに写して使うので、スキルを直しても、前に作った質問箱は古いまま残る。画面の崩れの多くはこれ。
写す前の部品は _review/<名前>.bak-<日時> に残す。判断の保存（_review/feedback）とページ（index.html など）には触らない。
theme.css は、スキルの theme.css か theme-c.css のどちらかと同じ中身のときだけ、同じ側で置き換える。
どちらとも違う（その質問箱だけの色にしてある）ときは触らない。
"""
import argparse
import datetime
import filecmp
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")
sys.path.insert(0, ASSETS)
from serve import port_open, run_info  # noqa: E402
PARTS = ("review-hub.js", "review-hub.css", "serve.py")
THEMES = ("theme.css", "theme-c.css")


def _cwds(pids):
    """プロセスごとの作業フォルダを {pid: path} で返す。lsof は 1 回の起動に 1 秒ほどかかるので、全部の PID をまとめて 1 回で取得する。"""
    if not pids:
        return {}
    out = subprocess.run(["lsof", "-a", "-p", ",".join(map(str, pids)), "-d", "cwd", "-Fpn"],
                         capture_output=True, text=True).stdout
    found, pid = {}, None
    for line in out.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            found[pid] = line[1:]
    return found


def running():
    """serve.py を動かしているプロセスを {root: (pid, port, cwd, argv)} で返す。"""
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        # serve.py <port> <root> [<待ち受けの宛先>]
        m = re.match(r"\s*(\d+)\s+(.*?)\s(\S*_review/serve\.py)\s+(\d+)\s+(\S+)(?:\s+(\S+))?\s*$", line)
        if m:
            rows.append(m)
    cwds = _cwds([int(m.group(1)) for m in rows])
    found = {}
    for m in rows:
        pid, exe, script, port, root = int(m.group(1)), m.group(2).split()[-1], m.group(3), m.group(4), m.group(5)
        extra = [m.group(6)] if m.group(6) else []
        cwd = cwds.get(pid, os.getcwd())
        root = os.path.realpath(os.path.join(cwd, root))
        found[root] = (pid, port, cwd, [exe, script, port, root] + extra)
    return found


def restart(root, argv, cwd, env=None):
    """serve.py を裏で立てる。記録は _review/serve.log に足す。"""
    log = open(os.path.join(root, "_review", "serve.log"), "a")
    # 立ち上げた場所が消えていることがある（作業用のフォルダを消したあと）。そのときはページのフォルダから立てる
    if not os.path.isdir(cwd or ""):
        cwd = root
    subprocess.Popen(argv, cwd=cwd, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)


def plan(root):
    """写す部品の (元, 先) の一覧と、触らない理由の一覧を返す。"""
    rv = os.path.join(root, "_review")
    todo, notes = [], []
    for name in PARTS:
        dst = os.path.join(rv, name)
        if os.path.exists(dst) and not filecmp.cmp(dst, os.path.join(ASSETS, name), shallow=False):
            todo.append((os.path.join(ASSETS, name), dst))
    dst = os.path.join(rv, "theme.css")
    if os.path.exists(dst) and not any(filecmp.cmp(dst, os.path.join(ASSETS, t), shallow=False) for t in THEMES):
        # 古い版のどちらの系統かを、テーマの印（--b- か --c- の変数）で見分ける
        text = open(dst, encoding="utf-8").read()
        side = "theme.css" if "--b-" in text else "theme-c.css" if "--c-" in text else None
        if side:
            todo.append((os.path.join(ASSETS, side), dst))
        else:
            notes.append("theme.css はこの質問箱だけの色なので触りません")
    return todo, notes


def main():
    ap = argparse.ArgumentParser(description="質問箱の部品をスキルのいまの版にそろえる")
    ap.add_argument("roots", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    procs = running()
    roots = [os.path.realpath(r) for r in a.roots] or sorted(procs)
    if not roots:
        print("動いている serve.py が見つかりませんでした。フォルダを指定してください")
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    for root in roots:
        if not os.path.isdir(os.path.join(root, "_review")):
            print(f"■ {root}: _review がありません")
            continue
        todo, notes = plan(root)
        print(f"■ {root}" + ("" if todo else ": もう最新です"))
        for n in notes:
            print("  " + n)
        for src, dst in todo:
            print(f"  {os.path.basename(dst)} を写し直す")
        if a.dry_run or not todo:
            continue
        for src, dst in todo:
            shutil.copy2(dst, f"{dst}.bak-{stamp}")
            shutil.copy2(src, dst)
        if root in procs and any(os.path.basename(d) == "serve.py" for _, d in todo):
            pid, port, cwd, argv = procs[root]
            # 立てたときの設定（通知を切る・LAN を許すなど）を引き継ぐ
            saved = (run_info(root) or {}).get("env") or {}
            os.kill(pid, signal.SIGTERM)
            # 新しい serve.py は、番号がまだ使われていると立たない。前のサーバーが閉じるのを待つ
            for _ in range(50):
                time.sleep(0.1)
                if not port_open(port):
                    break
            restart(root, argv, cwd, env=dict(os.environ, **saved))
            print(f"  サーバーを立て直しました（ポート {port}）")
        print("  ページを再読み込みすると新しい部品になります")


if __name__ == "__main__":
    main()
