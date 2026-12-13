"""review-inbox のスキルをインストールしたあとに実行し、この PC のエージェントの設定ファイルに hook を登録する。

使い方:
    python3 <スキルの場所>/scripts/setup.py --dry-run   # 登録や解除の予定を表示するだけで、設定ファイルは書き換えない
    python3 <スキルの場所>/scripts/setup.py             # hook を登録する
    python3 <スキルの場所>/scripts/setup.py --remove    # hook の登録を解除する
    python3 <スキルの場所>/scripts/setup.py --agent claude,codex   # 対象のエージェントをカンマ区切りで指定する

hook は、エージェントが会話の開始や返事の終わりのような決まった時点で実行するコマンド。git clone でも `npx skills add` でも、
スキルのフォルダを置くだけでは hook は登録されない。hook が無いと、PC を再起動したあとや、別のターミナルで会話を再開したあとに、
質問箱の答えが会話に渡らない。エージェントが、質問箱を使わずにチャットで依頼者に質問しようとしても、止められない。何を登録するかは、docs/inbox.md の
「hook の登録」に書いてある。このスクリプトを実行すると、必要な hook をまとめて登録できる。

- 登録先は、設定フォルダがあるエージェントだけ。Claude Code は ~/.claude/settings.json を使い、環境変数 CLAUDE_CONFIG_DIR が
  あるときは $CLAUDE_CONFIG_DIR/settings.json を使う。Codex は ~/.codex/hooks.json を使い、環境変数 CODEX_HOME があるときは
  $CODEX_HOME/hooks.json を使う。Antigravity は ~/.gemini/config/hooks.json を使う
- 設定ファイルに書くスクリプトのパスは、このスクリプトが置かれたフォルダから決める。スキルをどこに置いても動く
- 登録済みの hook は重複して登録しないので、くり返し実行してよい
- スキルのフォルダを移動したあとにもう一度実行すると、移動前のパスにスクリプトが無い hook は、現在のパスに書き換える
- Orca や cmux など、ほかのツールが登録した hook は変更しない
- 設定ファイルを書き換える前に、元のファイルを <ファイル>.bak-review-inbox にコピーして残す
- 設定ファイルを JSON として読めないときは、そのファイルは書き換えずにエラーを表示し、ほかのエージェントの処理を続けて、終了コード 1 で終わる
- permhook.py と codex-hook.py は登録しない。permhook.py は許可の確認のたびに答えを最大 9 分待つので、使う案件を選んで登録する。
  codex-hook.py は、質問箱のフォルダ・キー・持ち主 ID を引数に指定するので、案件ごとに登録する
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = 10


def command(script):
    return f'python3 "{os.path.join(HERE, script)}"'


# AI ごとの、登録する hook。(イベント, matcher, スクリプト)
PLAN = {
    "claude": [
        ("SessionStart", None, "answerhook.py"),
        ("UserPromptSubmit", None, "answerhook.py"),
        ("Stop", None, "askhook.py"),
        ("PostToolUse", "Edit|Write|MultiEdit", "pagehook.py"),
    ],
    # Codex の会話に答えを渡せるかは、作者の環境でまだ試していない（docs/inbox.md）
    "codex": [
        ("SessionStart", None, "answerhook.py"),
        ("UserPromptSubmit", None, "answerhook.py"),
    ],
    "antigravity": [
        ("Stop", None, "askhook.py"),
    ],
}
NAMES = {"claude": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}
ANTIGRAVITY_GROUP = "review-inbox-askhook"


def config_path(agent, env):
    home = env.get("HOME") or os.path.expanduser("~")
    if agent == "claude":
        return os.path.join(env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"), "settings.json")
    if agent == "codex":
        return os.path.join(env.get("CODEX_HOME") or os.path.join(home, ".codex"), "hooks.json")
    return os.path.join(home, ".gemini", "config", "hooks.json")


def ours(cmd, script):
    """この hook の登録か。別の場所に入れた review-inbox の同じスクリプトも、登録済みとして扱う。"""
    cmd = str(cmd or "")
    if os.path.join(HERE, script) in cmd:
        return True
    return "review-inbox" in cmd and re.search(r"[/\\]scripts[/\\]" + re.escape(script) + r"\b", cmd) is not None


def script_path(cmd, script):
    """コマンドに書かれたスクリプトのパス。~ と $HOME は展開する。見つからなければ None。"""
    m = re.search(r"""(?:"([^"]*?[/\\]scripts[/\\]%s)"|'([^']*?[/\\]scripts[/\\]%s)'|(\S*[/\\]scripts[/\\]%s))""" % ((re.escape(script),) * 3), str(cmd or ""))
    if not m:
        return None
    path = next(g for g in m.groups() if g)
    return os.path.expanduser(path.replace("${HOME}", "~").replace("$HOME", "~"))


def entries(data, agent):
    """(イベント, hook の dict) を全部返す。Antigravity はグループの下にイベントがある。"""
    if agent == "antigravity":
        for group in data.values():
            if isinstance(group, dict):
                for event, hooks in group.items():
                    for h in hooks if isinstance(hooks, list) else []:
                        if isinstance(h, dict):
                            yield event, h
        return
    for event, groups in (data.get("hooks") or {}).items():
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                if isinstance(h, dict):
                    yield event, h


def add(data, agent):
    """足りない hook を足し、足したものの説明を返す。"""
    done = []
    have = list(entries(data, agent))
    for event, matcher, script in PLAN[agent]:
        found = [h for e, h in have if e == event and ours(h.get("command"), script)]
        if any(os.path.exists(script_path(h.get("command"), script) or "") for h in found):
            continue
        if found:
            # スキルのフォルダを移動したあとは、移動前のパスにスクリプトが無い。重複して登録せず、現在のパスに書き換える
            found[0]["command"] = command(script)
            done.append((event, script, True))
            continue
        hook = {"type": "command", "command": command(script), "timeout": TIMEOUT}
        if agent == "antigravity":
            data.setdefault(ANTIGRAVITY_GROUP, {}).setdefault(event, []).append(hook)
        else:
            group = {"hooks": [hook]}
            if matcher:
                group = {"matcher": matcher, **group}
            data.setdefault("hooks", {}).setdefault(event, []).append(group)
        done.append((event, script, False))
    return done


def remove(data, agent):
    """この hook の登録を外し、外したものの説明を返す。空になったグループとイベントも外す。"""
    done = []
    scripts = {s for _, _, s in PLAN[agent]}

    def keep(event, h):
        hit = next((s for s in scripts if ours(h.get("command"), s)), None) if isinstance(h, dict) else None
        if hit:
            done.append((event, hit, False))
        return not hit

    if agent == "antigravity":
        for name in list(data):
            group = data[name]
            if not isinstance(group, dict):
                continue
            for event in list(group):
                if isinstance(group[event], list):
                    group[event] = [h for h in group[event] if keep(event, h)]
                    if not group[event]:
                        del group[event]
            if not group:
                del data[name]
        return done
    hooks = data.get("hooks") or {}
    for event in list(hooks):
        if not isinstance(hooks[event], list):
            continue
        groups = []
        for g in hooks[event]:
            if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                g["hooks"] = [h for h in g["hooks"] if keep(event, h)]
                if not g["hooks"]:
                    continue
            groups.append(g)
        hooks[event] = groups
        if not groups:
            del hooks[event]
    return done


def write(path, data, raw):
    """書き換える前のファイルを残し、一時ファイルから入れ替える。字下げは元のファイルに合わせる。"""
    indent = 4 if re.match(r"\{\s*\n    \S", raw or "") else 2
    if raw is not None:
        shutil.copy2(path, path + ".bak-review-inbox")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".review-inbox-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=indent) + "\n")
    if raw is not None:
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def codex_note(path):
    """Codex は、hook の機能を有効にし、登録した hook を使う人が許可するまで、hook を実行しない。"""
    config = os.path.join(os.path.dirname(path), "config.toml")
    try:
        with open(config, encoding="utf-8") as f:
            on = re.search(r"^\[features\][^\[]*^\s*hooks\s*=\s*true", f.read(), re.M | re.S)
    except OSError:
        on = None
    notes = ["登録後、Codex を開いて hook の内容を確認し、実行を許可してください。許可するまで、Codex は hook を実行しません",
             "Codex の会話に答えが渡るかは、作者の環境ではまだ確認していません"]
    if not on:
        notes.insert(0, f"{config} の [features] に hooks = true を追記してください。Codex は、この設定があるときだけ hook を実行します")
    return notes


def main(argv=None, env=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="登録・更新・解除の予定を表示するだけで、設定ファイルは書き換えない")
    ap.add_argument("--remove", action="store_true", help="hook の登録を解除する")
    ap.add_argument("--agent", default="claude,codex,antigravity", help="対象のエージェントをカンマ区切りで指定する。指定できる値: claude, codex, antigravity")
    a = ap.parse_args(argv)
    agents = [s.strip() for s in a.agent.split(",") if s.strip()]
    bad = [s for s in agents if s not in PLAN]
    if bad:
        ap.error(f"対応していないエージェントです: {', '.join(bad)}。claude, codex, antigravity から指定してください")
    failed = changed = False
    for agent in agents:
        path = config_path(agent, env)
        name = NAMES[agent]
        # エージェントがインストール済みかは、設定フォルダで判断する。Antigravity は ~/.gemini があれば config を作る
        base = os.path.dirname(path) if agent != "antigravity" else os.path.dirname(os.path.dirname(path))
        if not os.path.isdir(base):
            print(f"{name}: 設定フォルダ {base} が無いので、スキップします")
            continue
        raw = None
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
            data = json.loads(raw) if raw.strip() else {}
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as e:
            print(f"{name}: {path} を JSON として読めないので、書き換えません。原因: {e}", file=sys.stderr)
            failed = True
            continue
        if not isinstance(data, dict):
            print(f"{name}: {path} の中身が JSON のオブジェクトではないので、書き換えません", file=sys.stderr)
            failed = True
            continue
        done = remove(data, agent) if a.remove else add(data, agent)
        if not done:
            print(f"{name}: {path} に、解除する hook はありません" if a.remove else f"{name}: {path} には、すべて登録済みです")
            continue
        moved = {m for _, _, m in done}
        if a.remove:
            what, verb = f"{path} から、次の hook の登録を", ("解除する", "解除しました")
        elif moved == {True}:
            what, verb = f"{path} の、次の hook のパスを", ("書き換える", "書き換えました")
        elif moved == {False}:
            what, verb = f"{path} に、次の hook を", ("登録する", "登録しました")
        else:
            what, verb = f"{path} の、次の hook を", ("登録・更新する", "登録・更新しました")
        if a.dry_run:
            print(f"{name}: {what}{verb[0]}予定です。--dry-run のため、設定ファイルは書き換えていません")
        else:
            write(path, data, raw)
            changed = True
            print(f"{name}: {what}{verb[1]}")
        for event, script, was_moved in done:
            tail = ("。移動前のパスにスクリプトが無いので、登録済みのパスを現在のパスに書き換え"
                    + ("る予定です" if a.dry_run else "ました")) if was_moved else ""
            print(f"  {event}: {script}{tail}")
        if agent == "codex" and not a.remove:
            for note in codex_note(path):
                print(f"  注意: {note}")
    if changed and not a.remove:
        print("登録した hook は、新しく開く会話から実行されます。すでに開いている会話では実行されないことがあります。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
