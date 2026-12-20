"""The liaison: one long-running session in the Shipyard folder that a person talks to. It runs
Shipyard commands when asked and keeps HANDOFF.md current. It can close a
card when asked, and cannot approve, ship or start a move.

The loop replaces it once a day, while nobody is using it, so its context never fills up. The new
one starts from HANDOFF.md. One that has ended, after a restart of the computer say, is replaced too. A liaison that has
handed over is archived: off Claude Code's list and the app, with its conversation kept.
"""

import json
import re
import time
from datetime import datetime

from . import config, session
from .config import Refused

NAME = "Shipyard liaison"
BEGIN = ("Use the shipyard:liaison skill. You are the Shipyard liaison from now on, taking over from the "
         "last one. Read docs/WORKING.md, RULES.md if it is there, and HANDOFF.md. Check the handoff against the cards, correct it, then say in two or three lines "
         "what is waiting.")
QUIET = 30 * 60   # never replaced within half an hour of being used
HOUR = 4          # replaced from this hour of the morning on


def _file():
    return config.DATA / "liaison.json"


def _record() -> dict:
    return json.loads(_file().read_text()) if _file().exists() else {}


def _card(record) -> dict:
    """Enough of a card for the session helpers."""
    spec = config.load().get("liaison")
    if not spec:
        raise Refused("There is no [liaison] in config.toml.")
    return {"id": "liaison", "space": spec["space"], "worktree": str(config.ROOT), "session": record.get("session"),
            "model": spec.get("model") or config.space(spec["space"]).get("model", "opus")}


def _settings():
    tool = config.ROOT / "shipyard"
    can = ("list", "show", "file", "set", "start", "resume", "retry", "tell", "sendback", "close", "note", "ops", "later", "watch", "doctor",
           "service status", "doorway status", "liaison status", "builder status")
    path = config.DATA / "liaison-settings.json"
    config.DATA.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "permissions": {
            "allow": [f"Bash({at} {c}:*)" for c in can for at in (tool, "./shipyard")]
            + ["Read", "Edit(HANDOFF.md)", "Write(HANDOFF.md)", "Edit(RULES.md)", "Write(RULES.md)", "Bash(git log:*)", "Bash(git status:*)", "Bash(git diff:*)"],
            "deny": ["Bash(*shipyard approve*)", "Bash(*shipyard ship *)", "Bash(*shipyard _run*)", "Bash(*shipyard move *)",
                     "Bash(*shipyard.db*)", "Bash(*:8900*)", "Bash(*git push*)", "Bash(pkill*)", "Bash(killall*)"]},
        "env": {"SHIPYARD_ACTOR": "liaison"}}, indent=1))
    return path


def replace() -> str:
    """Start a new one, then stop the old."""
    record = _record()
    card = _card(record)
    said = session.claude(card, "--bg", BEGIN, "--name", NAME, "--remote-control", NAME, "--model", card["model"],
                          "--permission-mode", "auto", "--settings", str(_settings()),
                          "--plugin-dir", str(config.ROOT / "plugin"))
    short = re.search(r"backgrounded\W+([0-9a-f]{8})\b", said)
    if not short:
        raise Refused(f"The liaison did not start: {said.strip()[-300:]}")
    for _ in range(20):
        rows = json.loads(session.claude(card, "agents", "--json") or "[]")
        new = next((r["sessionId"] for r in rows if r.get("id") == short.group(1) and r.get("sessionId")), None)
        if new:
            break
        time.sleep(0.5)
    else:
        raise Refused(f"The liaison started as {short.group(1)}, but Claude Code does not list it.")
    _file().write_text(json.dumps({"session": new, "started": datetime.now().isoformat(timespec="seconds")}))
    session.stop(card)
    _archive(card)
    return f"on, as {NAME}"


def _archive(card):
    """Take a liaison that has handed over off Claude Code's list, so the app shows only the one at work. Its conversation is
    kept: `claude --resume` finds it."""
    if card["session"]:
        try:
            session.claude(card, "rm", card["session"][:8])
        except Refused:
            pass  # gone already; `tidy` looks again


def tidy() -> list[str]:
    """Archive every earlier liaison still on the list: one that ended by itself, or was left by an older Shipyard."""
    record = _record()
    card = _card(record)
    live = {r.get("sessionId") for r in json.loads(session.claude(card, "agents", "--json") or "[]") if r.get("pid")}
    out = []
    for row in json.loads(session.claude(card, "agents", "--json", "--all") or "[]"):
        if (row.get("name") == NAME and row.get("cwd") == str(config.ROOT) and row.get("sessionId") not in live | {record.get("session")}
                and row.get("state") != "working"):
            _archive({**card, "session": row.get("sessionId") or row["id"]})
            out.append(row["id"])
    return [f"liaison: archived {len(out)} earlier session{'' if len(out) == 1 else 's'}"] if out else []


def start() -> str:
    return "already on" if session.live(_card(_record())) else replace()


def off() -> str:
    session.stop(_card(_record()))
    _file().write_text(json.dumps({"off": True}))
    return "off until: shipyard liaison start"


def status() -> str:
    record = _record()
    if record.get("off") or not record:
        return "off"
    row = session.live(_card(record))
    return f"{ {'working': 'working'}.get(row.get('state'), 'ready')}, since {record['started']}, session {record['session']}" if row else "not running"


def due(record, now, quiet) -> bool:
    began = datetime.fromisoformat(record["started"])
    return now.date() > began.date() and now.hour >= HOUR and quiet > QUIET


def keep() -> list[str]:
    """The loop's part: bring it back if it ended, and replace it once a day."""
    record = _record()
    if not config.load().get("liaison") or not record or record.get("off"):
        return []
    card = _card(record)
    row = session.live(card)
    if row is None:
        return [f"liaison: {replace()}, the last one had ended", *tidy()]
    path = session.transcript(card)
    quiet = time.time() - path.stat().st_mtime if path else 0
    if row.get("state") != "working" and due(record, datetime.now(), quiet):
        return [f"liaison: {replace()}, replaced for the day"]
    return tidy()
