"""Register where serve.py pushes "a new answer arrived" for one owner of an inbox.

    notify.py register ROOT KEY --owner ID [--via auto|orca|tmux|cmux|command] [--command TEMPLATE]
    notify.py register ROOT KEY --owner ID --via bot --bot NAME [--chat ID]   # an Orca bot
    notify.py unregister ROOT KEY --owner ID
    notify.py test ROOT KEY --owner ID      # send one trial sentence now
    notify.py show ROOT KEY --owner ID      # print the registration and the last push record

The registration lives in ROOT/_review/feedback/KEY.notify-OWNER.json. Only an agent on
this machine writes it; serve.py never accepts it from a page and never serves the folder.
serve.py sends one fixed sentence with no page input in it, so a respondent's text never
reaches a terminal. --via auto picks an Orca terminal (ORCA_TERMINAL_HANDLE), then an Orca chat
(ORCA_AGENT_SESSION_ID, sent with `orca agent send`), then tmux (TMUX and TMUX_PANE), then cmux
(CMUX_SOCKET_PATH and CMUX_SURFACE_ID). --command takes a template
split like a shell line but run without a shell; {message} is replaced by the sentence,
and the sentence is appended as the last argument when the template has no {message}.

An Orca bot runs outside any terminal, and Orca refuses mail whose sender it cannot tell.
--via bot makes (or reuses) one Orca automation per bot, key and owner whose prompt is the sentence,
and serve.py starts it with `orca automations run ID`, which needs no sender. Its schedule
never runs: the precheck `false` skips every scheduled run, and a manual run skips the precheck.
"""
import argparse
from datetime import datetime, timezone
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

from inboxwatch import atomic, base_of, load, locked, owner_suffix

OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
TMUX_PANE_RE = re.compile(r"^%[0-9]{1,9}$")
HANDLE_RE = re.compile(r"^[A-Za-z0-9_:.-]{1,200}$")
BOT_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,100}$")
MESSAGE = "{message}"
SEND_TIMEOUT = 15


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def notify_path(root, key, owner):
    if not owner:
        raise ValueError("an owner is required; unowned cards are never pushed")
    return base_of(root, key) + ".notify" + owner_suffix(owner) + ".json"


def push_path(root, key, owner):
    return base_of(root, key) + ".push" + owner_suffix(owner) + ".json"


def executable(spec, name):
    """Resolve the first word to an absolute path; serve.py may run with a different PATH."""
    words = shlex.split(spec)
    if not words:
        raise ValueError(f"empty {name} command")
    found = shutil.which(words[0])
    if not found:
        raise ValueError(f"{name} command not found: {words[0]}")
    return [os.path.abspath(found)] + words[1:]


def target_orca(env):
    handle = env.get("ORCA_TERMINAL_HANDLE", "")
    if not HANDLE_RE.fullmatch(handle):
        raise ValueError("ORCA_TERMINAL_HANDLE is missing or malformed")
    orca = executable(env.get("ORCA_CLI_COMMAND") or "orca", "orca")
    return {"via": "orca", "target": handle,
            "commands": [orca + ["terminal", "send", "--terminal", handle, "--text", MESSAGE, "--enter"]]}


def target_chat(env):
    """An agent in an Orca chat (no terminal). `orca agent send` reaches it by its Orca session ID,
    which survives /clear, and needs no sender, so serve.py can run it."""
    sid = env.get("ORCA_AGENT_SESSION_ID", "")
    if not HANDLE_RE.fullmatch(sid):
        raise ValueError("ORCA_AGENT_SESSION_ID is missing or malformed")
    orca = executable(env.get("ORCA_CLI_COMMAND") or "orca", "orca")
    return {"via": "chat", "target": f"orca_session_id:{sid}",
            "commands": [orca + ["agent", "send", f"orca_session_id:{sid}", MESSAGE]]}


def target_tmux(env):
    pane, tmux_env = env.get("TMUX_PANE", ""), env.get("TMUX", "")
    socket = tmux_env.split(",")[0]
    if not TMUX_PANE_RE.fullmatch(pane) or not socket:
        raise ValueError("TMUX and TMUX_PANE are missing or malformed")
    tmux = executable("tmux", "tmux")
    # -l types the sentence literally; Enter goes as its own key so a word in the text is never read as a key name
    base = tmux + ["-S", socket, "send-keys", "-t", pane]
    return {"via": "tmux", "target": pane, "commands": [base + ["-l", MESSAGE], base + ["Enter"]]}


def target_cmux(env):
    socket, surface = env.get("CMUX_SOCKET_PATH", ""), env.get("CMUX_SURFACE_ID", "")
    # An empty --surface falls back to the caller, which would be serve.py's own terminal
    if not socket or not HANDLE_RE.fullmatch(surface):
        raise ValueError("CMUX_SOCKET_PATH and CMUX_SURFACE_ID are required")
    cmux = executable("cmux", "cmux")
    extra = {"CMUX_SOCKET_PATH": socket}
    if HANDLE_RE.fullmatch(env.get("CMUX_WORKSPACE_ID", "")):
        extra["CMUX_WORKSPACE_ID"] = env["CMUX_WORKSPACE_ID"]
    # A TUI input treats a trailing newline as pasted text, so submit with a separate key event
    return {"via": "cmux", "target": surface, "env": extra,
            "commands": [cmux + ["send", "--surface", surface, MESSAGE],
                         cmux + ["send-key", "--surface", surface, "enter"]]}


def target_command(template):
    argv = executable(template, "--command")
    # Orca refuses `orchestration send` from serve.py: it runs in no terminal, so Orca cannot tell the sender.
    # A --from naming another terminal makes Orca deliver the bot's reply to that terminal instead.
    if "orchestration" in argv and "send" in argv and any(w.startswith("bot:") for w in argv):
        raise ValueError("Orca refuses mail to a bot from serve.py (no sender terminal); "
                         "use --via bot --bot NAME instead of orchestration send")
    if not any(MESSAGE in word for word in argv):
        argv.append(MESSAGE)
    return {"via": "command", "target": argv[0], "commands": [argv]}


def message(root, key, owner):
    """The one sentence serve.py sends. Keep it the same as serve.py's."""
    return f"質問箱に新しい答えがあります。{root} {key} を inboxwatch.py --owner {owner} --once で確認してください"


def _orca_json(orca, args):
    done = subprocess.run(orca + args + ["--json"], capture_output=True, text=True, timeout=30,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        raise ValueError("orca " + " ".join(args[:2]) + ": " + (done.stderr or done.stdout).strip()[:300])
    return json.loads(done.stdout or "{}").get("result") or {}


def target_bot(env, bot, chat, root, key, owner):
    """Reuse or make the bot's automation for this inbox, and start it to push."""
    # ボットの名前は日本語のこともある（`orca bot list` の名前）。コマンドはシェルを通さないので、制御文字だけ断る
    if not bot or not BOT_RE.fullmatch(bot) or (chat and not HANDLE_RE.fullmatch(chat)):
        raise ValueError("--via bot needs --bot NAME (and an optional --chat ID from `orca bot chats`)")
    orca = executable(env.get("ORCA_CLI_COMMAND") or "orca", "orca")
    # 持ち主ごとに 1 つ。指示文に持ち主 ID が入るので、同じボットの別の持ち主と分け合うと、片方の答えを読まなくなる
    name = f"質問箱の答え {key} {owner}"
    prompt = message(root, key, owner)
    runs_in = f"chat:{chat}" if chat else "chat"
    ids = [b.get("id") for b in _orca_json(orca, ["bot", "list"]).get("bots") or [] if b.get("name") == bot]
    if not ids:
        raise ValueError(f"no Orca bot named {bot}; see `orca bot list`")
    found = None
    for auto in _orca_json(orca, ["automations", "list"]).get("automations") or []:
        if auto.get("name") == name and (auto.get("bot") or {}).get("botId") == ids[0]:
            found = auto.get("id")
    if found:
        _orca_json(orca, ["automations", "edit", found, "--prompt", prompt, "--runs-in", runs_in])
    else:
        made = _orca_json(orca, ["automations", "create", "--name", name, "--bot", bot, "--runs-in", runs_in,
                                 "--trigger", "weekly", "--precheck", "false", "--prompt", prompt])
        found = (made.get("automation") or made).get("id")
    if not found or not HANDLE_RE.fullmatch(str(found)):
        raise ValueError("orca did not return the automation id")
    return {"via": "bot", "target": f"bot:{bot}", "label": bot, "automation": found,
            "commands": [orca + ["automations", "run", found]]}


def detect(via, env, template=None):
    if template is not None:
        if via not in ("auto", "command"):
            raise ValueError("--command cannot be combined with --via " + via)
        return target_command(template)
    if via == "command":
        raise ValueError("--via command needs --command")
    # An Orca chat has ORCA_AGENT_SESSION_ID and no terminal. A terminal agent may carry both; its terminal comes first.
    order = {"auto": ("orca", "chat", "tmux", "cmux"), "orca": ("orca",), "chat": ("chat",),
             "tmux": ("tmux",), "cmux": ("cmux",)}[via]
    checks = {"orca": "ORCA_TERMINAL_HANDLE", "chat": "ORCA_AGENT_SESSION_ID", "tmux": "TMUX_PANE", "cmux": "CMUX_SOCKET_PATH"}
    makers = {"orca": target_orca, "chat": target_chat, "tmux": target_tmux, "cmux": target_cmux}
    # Orca's structured chats (its workers among them) also carry ORCA_TERMINAL_HANDLE=structworker_…, which
    # `terminal send` refuses with terminal_unsupported_for_agent_session. They are chats.
    chat_only = env.get("ORCA_STRUCTURED_SESSION") == "1" or str(env.get("ORCA_TERMINAL_HANDLE") or "").startswith("structworker_")
    for name in order:
        if via == "auto" and name == "orca" and chat_only and env.get("ORCA_AGENT_SESSION_ID"):
            continue
        if via != "auto" or env.get(checks[name]):
            return makers[name](env)
    raise ValueError("no Orca terminal or chat, tmux or cmux session found; pass --command (an Orca bot: --via bot)")


def register(root, key, owner, via="auto", template=None, env=None, bot=None, chat=None):
    env = os.environ if env is None else env
    if via == "bot":
        if template is not None:
            raise ValueError("--command cannot be combined with --via bot")
        doc = target_bot(env, bot, chat, root, key, owner)
    else:
        if bot or chat:
            raise ValueError("--bot and --chat need --via bot")
        doc = detect(via, env, template)
    doc.update({"owner": owner, "key": key, "registeredAt": now_iso()})
    # Relative arguments (e.g. scripts/notify-agent.py) are resolved from where the target was registered.
    try:
        doc["cwd"] = os.getcwd()
    except OSError:
        pass
    label = doc.get("label") or terminal_label(doc)
    if label:
        doc["label"] = label
    with locked(root):
        atomic(notify_path(root, key, owner), doc)
        _queue_resend(root, key, owner)
    # Always ask the server to look: answers saved before this registration have never been sent anywhere
    _kick(root, key)
    return doc


def _queue_resend(root, key, owner):
    """Answers that failed to reach the old target are due again now, for the new one. True when there are any."""
    path = push_path(root, key, owner)
    record = load(path)
    tried, sent = record.get("tried") or {}, record.get("items") or {}
    if not isinstance(tried, dict) or not any(sent.get(k) != v for k, v in tried.items()):
        return False
    record["retryAt"] = time.time() - 1
    record["failures"] = 0
    atomic(path, record)
    return True


def _kick(root, key):
    """Ask the running serve.py to push now. Best effort: when it is down, it resumes the retry when it starts."""
    try:
        with open(os.path.join(root, "_review", "serve.json"), encoding="utf-8") as f:
            port = int(json.load(f)["port"])
        url = f"http://127.0.0.1:{port}/_review/api/push?key=" + urllib.parse.quote(key)
        req = urllib.request.Request(url, data=b"{}", method="PUT", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).close()
    except (OSError, ValueError, KeyError):
        pass


def terminal_label(doc):
    """The terminal's visible name (Orca tab title, tmux session:window), so the page can say which chat to open.

    Best effort: an empty string when the tool does not answer."""
    argv = doc["commands"][0]
    if doc["via"] == "bot":
        return ""
    if doc["via"] == "chat":
        ask = [argv[0], "agent", "show", doc["target"], "--json"]
        try:
            out = subprocess.run(ask, capture_output=True, text=True, timeout=5).stdout
            places = (json.loads(out).get("result") or {}).get("places") or [{}]
            return str(places[0].get("title") or "").strip()[:120]
        except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
            return ""
    if doc["via"] == "orca":
        ask = [argv[0], "terminal", "show", "--terminal", doc["target"], "--json"]
    elif doc["via"] == "tmux":
        ask = argv[:3] + ["display-message", "-p", "-t", doc["target"], "#S:#W"]
    else:
        return ""
    try:
        out = subprocess.run(ask, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if doc["via"] == "tmux":
        return out.strip()[:120]
    try:
        shown = json.loads(out).get("result") or {}
    except ValueError:
        return ""
    shown = shown.get("terminal") or shown
    return str(shown.get("title") or "").lstrip("✳ ").strip()[:120]


def unregister(root, key, owner):
    with locked(root):
        for path in (notify_path(root, key, owner), push_path(root, key, owner)):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass


def _send_cwd(target):
    """Folder to run the commands in: the registered cwd, else the current one, else home."""
    place = target.get("cwd")
    if isinstance(place, str) and os.path.isabs(place) and os.path.isdir(place):
        return place
    try:
        return os.getcwd()
    except OSError:
        return os.path.expanduser("~")


# The variables that name the terminal and session this script runs in. Same as serve.py's SESSION_ENV:
# serve.py drops them, so a trial send that kept them could pass where serve.py's send fails.
SESSION_ENV = {"ORCA_TERMINAL_HANDLE", "ORCA_PANE_KEY", "ORCA_TAB_ID", "ORCA_WORKSPACE_ID", "ORCA_WORKTREE_ID",
               "TMUX", "TMUX_PANE", "CLAUDECODE", "CLAUDE_PID"}
SESSION_ENV_PREFIXES = ("ORCA_AGENT_", "CMUX_", "CLAUDE_CODE_", "CODEX_")


# serve.py keeps its own copy of this function because it is distributed alone in _review/.
def send(target, message):
    """Run each command with the sentence filled in. Never uses a shell. Returns an error or None."""
    env = {k: v for k, v in os.environ.items() if k not in SESSION_ENV and not k.startswith(SESSION_ENV_PREFIXES)}
    env.update({k: v for k, v in (target.get("env") or {}).items() if isinstance(k, str) and isinstance(v, str)})
    # A deleted working folder makes tools such as the Orca CLI fail on getcwd, so fall back to an existing folder.
    where = _send_cwd(target)
    env["PWD"] = where
    for argv in target["commands"]:
        try:
            done = subprocess.run([word.replace(MESSAGE, message) for word in argv], env=env, cwd=where,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=SEND_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)[:300]
        if done.returncode:
            return f"exit {done.returncode}: " + done.stderr.decode("utf-8", "replace").strip()[:300]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("register", "unregister", "test", "show"))
    ap.add_argument("root")
    ap.add_argument("key")
    ap.add_argument("--owner", required=True)
    ap.add_argument("--via", choices=("auto", "orca", "chat", "tmux", "cmux", "command", "bot"), default="auto")
    ap.add_argument("--command", dest="template", help="command template; {message} is the fixed sentence")
    ap.add_argument("--bot", help="with --via bot: the Orca bot's name, as `orca bot list` shows it")
    ap.add_argument("--chat", help="with --via bot: the chat to wake, from `orca bot chats` (default: the bot's Chat)")
    a = ap.parse_args()
    if not KEY_RE.fullmatch(a.key) or not OWNER_RE.fullmatch(a.owner):
        ap.error("invalid key or owner")
    root = os.path.abspath(a.root)
    if not os.path.isdir(os.path.join(root, "_review")):
        ap.error(f"{root}/_review not found; pass the inbox folder")
    try:
        if a.action == "register":
            doc = register(root, a.key, a.owner, a.via, a.template, bot=a.bot, chat=a.chat)
            print(json.dumps({"via": doc["via"], "target": doc["target"], "file": notify_path(root, a.key, a.owner)},
                             ensure_ascii=False))
        elif a.action == "unregister":
            unregister(root, a.key, a.owner)
        elif a.action == "show":
            print(json.dumps({"notify": load(notify_path(root, a.key, a.owner)),
                              "push": load(push_path(root, a.key, a.owner))}, ensure_ascii=False, indent=2))
        else:
            target = load(notify_path(root, a.key, a.owner))
            if not target.get("commands"):
                ap.error("not registered; run register first")
            error = send(target, f"質問箱の通知先の試しです。{a.key} の通知はここに届きます")
            if error:
                print(error, file=sys.stderr)
                return 1
    except (ValueError, OSError) as e:
        ap.error(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
