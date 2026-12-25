"""One builder at a time. A builder holds the claim while it changes Shipyard, and only the one that holds it acts.

Two builders on one request undo each other's work. So a builder claims before it changes anything, and checks again before it
goes live. While the session that holds the claim is still running, every other one is refused and told who has it. The liaison
starts no builder.

Where `[builder]` is set, Shipyard keeps one builder session up and connected, as it does the liaison (`core/standing.py`), titled
"Shipyard builder" and when it started. Requests reach it through `builder ask`: they wait in data/builder-requests/ until it is free, so one sent while
it is down is not lost. Claude Code ends a session that sat idle for hours; this one comes back in its own conversation, so its link
in the app and what it was doing stay, and it is swapped for a fresh one at most once a day, only when quiet and holding no claim.
"""

import json
import os
import subprocess
from datetime import datetime

from . import config, standing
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
    lines = [f"held by {_words(now)}" if now else "free: no builder is at work"]
    if ONE.spec() or ONE.record():
        lines.append(f"kept: {ONE.status()}")
    if waiting := requests():
        lines.append(f"{len(waiting)} request{'' if len(waiting) == 1 else 's'} waiting: shipyard builder requests")
    return "\n".join(lines)


# --- the builder Shipyard keeps ---

NAME = "Shipyard builder"
BEGIN = ("Use the shipyard:builder skill. You are the Shipyard builder, kept ready by Shipyard in this folder: the person, or the "
         "liaison passing on their words, sends you requests here. Read docs/WORKING.md, and RULES.md if it is there. If no request is "
         "below, say in one line that you are ready, and end your turn.")
AGAIN = ("Claude Code stopped this session while it sat idle, and Shipyard started it again, so the person can reach you here. {claim} "
         "If nothing else is below, say in one line that you are back, and end your turn.")


def _claim_file() -> dict:
    try:
        return json.loads(_file().read_text())
    except (OSError, ValueError):
        return {}


def _requests():
    return config.DATA / "builder-requests"


def requests() -> list:
    return sorted(_requests().glob("*.md")) if _requests().exists() else []


def ask(text) -> str:
    """Pass a request to the builder. It waits until a builder takes it, so nothing is lost while none is up."""
    if not text.strip():
        raise Refused('Say what the builder should do, with the person\'s own words quoted: builder ask "<request>"')
    _requests().mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S-%f")
    (_requests() / f"{stamp}.md").write_text(f"Asked {stamp[:16].replace('T', ' ')}:\n\n{text.strip()}\n")
    if not ONE.spec():
        return ("Saved. No builder is kept here ([builder] in config.toml), so start one in the Shipyard folder: "
                "it reads this with `shipyard builder requests`.")
    return "Saved: the builder gets it as soon as it is free, and is started first if it is down."


def show_requests(took=False) -> str:
    """What waits. `took` marks them taken: only the builder at work does that."""
    waiting = requests()
    if took:
        check()
        _took(waiting)
        return f"took {len(waiting)}"
    return "\n\n".join(f"--- {p.name}\n{p.read_text().strip()}" for p in waiting) or "none waiting"


def _took(waiting):
    done = _requests() / "taken"
    done.mkdir(parents=True, exist_ok=True)
    for p in waiting:
        p.rename(done / p.name)


class _Builder(standing.Standing):
    def begin(self):
        return BEGIN

    def again(self, record):
        claim = _claim_file()
        if claim.get("session") and claim["session"] == record.get("session"):
            return AGAIN.format(claim=f'You held the builder claim for: {claim["what"]}. A session that came back claims again: '
                                      f'./shipyard builder claim "{claim["what"]}", then carry on, or report where it stands.')
        return AGAIN.format(claim="You held no builder claim.")

    def keep_now(self, record):
        return bool(record.get("session")) and _claim_file().get("session") == record["session"]

    def settings(self):
        from . import doorway  # what no session may do: approve, ship, start a move, reach the Dashboard
        return {"permissions": {"deny": doorway.deny(config.ROOT)}, "env": {"SHIPYARD_ACTOR": "builder"}}

    def _letter_for(self, record) -> list:
        """The requests it may take now: none while another session holds the claim."""
        now = held()
        if now and now.get("session") != record.get("session"):
            return []
        self._waiting = requests()
        return self._waiting

    def letter(self):
        waiting = self._letter_for(self.record())
        return ("\n\nRequests passed to you, oldest first. Take each in turn, as your skill says:\n\n"
                + "\n\n".join(p.read_text().strip() for p in waiting)) if waiting else ""

    def delivered(self):
        _took(getattr(self, "_waiting", []))
        self._waiting = []

    def errands(self, record, card, row):
        if not requests():
            return []
        if not (text := self.letter()):
            return [f"builder: {len(requests())} request(s) wait while another session holds the claim ({_words(held())})"]
        n = len(self._waiting)
        self.go_on(record, text.lstrip())
        self.delivered()
        return [f"builder: passed on {n} request{'' if n == 1 else 's'}"]


ONE = _Builder("builder", NAME, lambda: config.DATA / "builder-session.json")
keep, start, off, replace = ONE.keep, ONE.start, ONE.off, ONE.replace
