"""質問箱のサーバーが止まったら、Mac が自動で立ち上げ直す（macOS の launchd）。

    python3 keepalive.py install          # 見張り役を launchd に入れる（ログインしているあいだ 1 分ごとに check）
    python3 keepalive.py uninstall        # 見張り役を外す
    python3 keepalive.py check            # 1 回だけ見る（launchd が呼ぶ）
    python3 keepalive.py list             # 見張っている質問箱の一覧
    python3 keepalive.py remove <root>    # 片付けた案件を見張りから外す

見張る質問箱は ~/.config/review-inbox/servers.json に持つ。check は、いま動いている serve.py を一覧に足し
（エージェントが立ち上げた質問箱は、それだけで見張りに入る）、一覧のうち止まっているものを同じポートで立ち上げ直す。
フォルダが消えた質問箱は一覧から外す。デモ・試験の一時フォルダの質問箱は見張らない。立ち上げ直したサーバーは、この PC と Tailscale からの接続だけを受ける（serve.py の既定）。
"""
import argparse
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upgrade import restart, running  # noqa: E402
from serve import _write_atomic, port_open, run_info  # noqa: E402

LABEL = "com.review-inbox.keepalive"
LIST = os.path.expanduser(os.environ.get("REVIEW_HUB_KEEPALIVE_LIST") or "~/.config/review-inbox/servers.json")
PLIST = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
LOG = os.path.expanduser("~/Library/Logs/review-inbox-keepalive.log")
# launchd はログインのシェルの PATH を読まない。知らせに使う orca・tmux・terminal-notifier・tailscale が見つかるように足す
PATH = ":".join(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin",
                 "/Applications/Orca.app/Contents/Resources/bin", "/Applications/Tailscale.app/Contents/MacOS"])


def load():
    try:
        with open(LIST, encoding="utf-8") as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def save(rows):
    os.makedirs(os.path.dirname(LIST), exist_ok=True)
    _write_atomic(LIST, json.dumps(rows, ensure_ascii=False, indent=2))


def log(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + text, flush=True)


def temporary(root):
    """デモ・試験・一時フォルダの質問箱。試験は立てては止めるので、見張りに入れない。"""
    places = [os.path.expanduser("~/.cache"), tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"]
    return any(root == p or root.startswith(p.rstrip(os.sep) + os.sep) for p in map(os.path.realpath, places))


def check():
    rows = {r["root"]: r for r in load() if isinstance(r, dict) and r.get("root") and r.get("port")}
    changed = False
    for root, (_pid, port, cwd, argv) in running().items():
        if temporary(root):
            continue
        # 立てたときの設定（REVIEW_HUB_HOST・REVIEW_HUB_ALLOW_LAN など）も覚え、立て直すときに引き継ぐ
        # 読み直せなかったとき（応答が遅いなど）は、前に覚えた設定を残す
        info = run_info(root)
        env = info.get("env") or {} if info else (rows.get(root) or {}).get("env") or {}
        row = {"root": root, "port": int(port), "cwd": cwd, "host": argv[4] if len(argv) > 4 else "", "env": env}
        if rows.get(root) != row:
            rows[root], changed = row, True
    for root, row in list(rows.items()):
        script = os.path.join(root, "_review", "serve.py")
        if not os.path.isfile(script):
            log(f"外した（フォルダが無い）: {root}")
            del rows[root]
            changed = True
            continue
        if run_info(root):
            continue
        if port_open(row["port"]):
            log(f"立て直せない（ポート {row['port']} をほかのものが使っている）: {root}")
            continue
        restart(root, [sys.executable, script, str(row["port"]), root] + ([row["host"]] if row.get("host") else []), row.get("cwd"),
                env=dict(os.environ, **{k: str(v) for k, v in (row.get("env") or {}).items()}))
        log(f"立ち上げ直した: {root}（ポート {row['port']}）")
    if changed:
        save(list(rows.values()))
    keep_portal()


def keep_portal():
    """全部の質問箱をまとめるページ（portal.py）を start で起動した PC では、止まっていたら起動し直す。
    止まったままだと、インストールしたアプリが開けず、通知を押しても Chrome のタブに戻ってしまうため。
    portal.py stop で止めたときは起動し直さない。テストで見張りの一覧を替えているときは触らない。"""
    if os.environ.get("REVIEW_HUB_KEEPALIVE_LIST"):
        return
    import portal  # portal.py もこのファイルを読むので、ここで読む
    if portal.wanted() and not portal.alive():
        portal.start()
        log("ポータルを立ち上げ直した")


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install():
    os.makedirs(os.path.dirname(PLIST), exist_ok=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    plist = {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, os.path.abspath(__file__), "check"],
        "StartInterval": 60,
        "RunAtLoad": True,
        # check が終わっても、立ち上げ直したサーバーを道連れにしない
        "AbandonProcessGroup": True,
        "EnvironmentVariables": {"PATH": PATH},
        "StandardOutPath": LOG,
        "StandardErrorPath": LOG,
    }
    with open(PLIST, "wb") as f:
        plistlib.dump(plist, f)
    domain = f"gui/{os.getuid()}"
    launchctl("bootout", f"{domain}/{LABEL}")
    r = launchctl("bootstrap", domain, PLIST)
    if r.returncode:
        sys.exit(f"launchd に入れられませんでした: {r.stderr.strip()}")
    print(f"入れました: {PLIST}（1 分ごとに見ます。記録: {LOG}）")


def uninstall():
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    if os.path.exists(PLIST):
        os.remove(PLIST)
    print("外しました")


def main():
    ap = argparse.ArgumentParser(description="質問箱のサーバーが止まったら立ち上げ直す")
    ap.add_argument("action", choices=["install", "uninstall", "check", "list", "remove"])
    ap.add_argument("root", nargs="?")
    a = ap.parse_args()
    if a.action == "install":
        install()
    elif a.action == "uninstall":
        uninstall()
    elif a.action == "check":
        check()
    elif a.action == "list":
        for r in load():
            print(f"{r.get('port')}  {r.get('root')}" + ("" if run_info(r.get("root") or "") else "  （止まっている）"))
    elif a.action == "remove":
        if not a.root:
            sys.exit("外す質問箱のフォルダを渡してください")
        root = os.path.realpath(a.root)
        save([r for r in load() if r.get("root") != root])
        # 動いたままだと、次の check がまた一覧に足す。片付けた案件なので止める
        proc = running().get(root)
        if proc:
            os.kill(proc[0], signal.SIGTERM)
        print(f"外しました: {root}" + ("（サーバーも止めました）" if proc else ""))


if __name__ == "__main__":
    main()
