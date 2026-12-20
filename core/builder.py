"""One builder at a time. A builder holds the claim while it changes Shipyard, and only the one that holds it acts.

Two builders on one request undo each other's work. So a builder claims before it changes anything, and checks again before it
goes live. While the session that holds the claim is still running, every other one is refused and told who has it. The liaison
starts no builder: it passes a request to the one that holds the claim, or asks the person.
"""

import json
import os
import subprocess
from datetime import datetime

from . import config
from .config import Refused


def _file():
    return config.DATA / "builder.json"


def _me() -> dict:
    pid = os.environ.get("CLAUDE_PID")
    if not pid:
        raise Refused("Only a builder session claims: CLAUDE_PID is not set here.")
    return {"pid": int(pid), "session": os.environ.get("CLAUDE_CODE_SESSION_ID", "")}


def _alive(pid) -> bool:
    """Whether that Claude Code session is still running. A session that went offline and came back runs as a new one."""
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    said = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "claude" in said.lower()


def held() -> dict | None:
    """The claim, while its session runs."""
    try:
        claim = json.loads(_file().read_text())
    except (OSError, ValueError):
        return None
    return claim if _alive(claim.get("pid")) else None


def _words(claim) -> str:
    return f"session {claim['session'][:8] or claim['pid']}, since {claim['since']}, on: {claim['what']}"


def claim(what, take=False) -> str:
    me, now = _me(), held()
    if now and now["pid"] != me["pid"] and not take:
        raise Refused(f"Another builder holds the claim ({_words(now)}). Do not change anything. Tell the person, and pass the request to that "
                      "builder. Only if they say so: claim --take.")
    if now and now["pid"] == me["pid"] and not what:
        return f"yours: {_words(now)}"
    if not what.strip():
        raise Refused("Say in a line what you are changing: builder claim \"<what>\"")
    config.DATA.mkdir(parents=True, exist_ok=True)
    record = {**me, "what": " ".join(what.split())[:200], "since": datetime.now().isoformat(timespec="minutes")}
    if now and now["pid"] != me["pid"]:
        record["took_from"] = now
    _file().write_text(json.dumps(record, indent=1))
    return f"yours: {_words(record)}" + (f". Taken from {_words(now)}: tell that session to stop" if now and now["pid"] != me["pid"] else "")


def check() -> str:
    """Before going live: still mine?"""
    me, now = _me(), held()
    if not now or now["pid"] != me["pid"]:
        raise Refused("You do not hold the builder claim" + (f": {_words(now)}" if now else "") + ". Do not go live. Claim first, or tell the person.")
    return f"yours: {_words(now)}"


def release() -> str:
    now = held()
    if now and now["pid"] == _me()["pid"]:
        _file().unlink()
        return "released"
    return "not yours to release" if now else "nobody holds it"


def status() -> str:
    now = held()
    return f"held by {_words(now)}" if now else "free: no builder is at work"
