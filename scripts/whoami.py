"""Print a stable owner and agent kind; never inspect conversation transcripts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def identity(root, agent=None, session_id=None, slot="default"):
    env = os.environ
    agent = agent or env.get("REVIEW_HUB_AGENT") or (
        "codex" if env.get("CODEX_THREAD_ID") else "claude" if (env.get("CLAUDE_CODE_SESSION_ID") or env.get("CLAUDE_SESSION_ID") or env.get("CLAUDECODE")) else "other")
    if not ID_RE.fullmatch(agent) or not ID_RE.fullmatch(slot):
        raise ValueError("agent and slot must use 1–64 letters, digits, - or _")
    explicit = env.get("REVIEW_HUB_OWNER")
    if explicit:
        if not ID_RE.fullmatch(explicit):
            raise ValueError("invalid REVIEW_HUB_OWNER")
        return {"owner": explicit, "agent": agent, "source": "explicit"}
    # Claude Code は CLAUDE_CODE_SESSION_ID を出す（scratchpad のパスの UUID と同じ）。古い名前も見る
    if agent == "claude":
        sid = session_id or env.get("CLAUDE_CODE_SESSION_ID") or env.get("CLAUDE_SESSION_ID")
    else:
        sid = session_id or env.get({"codex": "CODEX_THREAD_ID"}.get(agent, "REVIEW_HUB_SESSION_ID"))
    if sid:
        owner = f"{agent}-{sid}"
        if not ID_RE.fullmatch(owner):
            owner = "session-" + hashlib.sha256((agent + ":" + sid).encode()).hexdigest()[:48]
        return {"owner": owner, "agent": agent, "source": "session"}
    # A slot is a persistent role in this folder, not an inferred session identity.
    folder = Path(root) / "_review" / "owners"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{agent}-{slot}.json"
    import fcntl
    lock = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            doc = json.loads(path.read_text())
            if not ID_RE.fullmatch(doc.get("owner", "")):
                raise ValueError(f"invalid owner in {path}")
            return doc
        doc = {"owner": "local-" + str(uuid.uuid4()), "agent": agent, "source": "folder", "slot": slot}
        path.write_text(json.dumps(doc) + "\n")
        return doc
    finally:
        os.close(lock)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root")
    ap.add_argument("--agent", choices=("claude", "codex", "other"))
    ap.add_argument("--session-id", help="explicit session ID, including Claude scratchpad UUID")
    ap.add_argument("--slot", default="default", help="separate stable roles when no session ID is available")
    ap.add_argument("--owner-only", action="store_true")
    ap.add_argument("--notify", metavar="KEY", help="also register this terminal as the push target for KEY")
    a = ap.parse_args()
    try:
        doc = identity(a.root, a.agent, a.session_id, a.slot)
        if a.notify:
            from notify import register
            target = register(os.path.abspath(a.root), a.notify, doc["owner"])
            doc = {**doc, "notify": {"via": target["via"], "target": target["target"]}}
    except (ValueError, OSError) as e:
        ap.error(str(e))
    print(doc["owner"] if a.owner_only else json.dumps(doc, ensure_ascii=False))


if __name__ == "__main__":
    main()
