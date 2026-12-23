"""Standing sessions: the liaison, and the builder where `[builder]` is set. Each is one named Claude Code background session in the
Shipyard folder, with Remote Control on, that the person reaches from the Claude app. The loop keeps each one up.

Up means connected, not only running. Claude Code ends a background session that sat idle for some hours, and one that started
without a network runs on but never reaches the app: `session.linked` tells. One that is not up is started again, unless it is in
the middle of a turn. A replacement takes over only once it has reached the app, so the person always has one to talk to, and the one
that handed over is then stopped and archived (`claude rm`, which also takes it off the app). Nothing is started or archived while
this computer has no network: a start would not connect, and `claude rm` archives in the app over the network.
"""

import json
import re
import socket
import time
from datetime import datetime

from . import config, session
from .config import Refused

QUIET = 30 * 60   # never replaced within half an hour of being used
HOUR = 4          # replaced from this hour of the morning on
CONNECT = 10 * 60  # how long a new process may take to reach the app


def online() -> bool:
    """Whether the Claude app's servers can be reached from here."""
    try:
        socket.create_connection(("claude.ai", 443), timeout=5).close()
        return True
    except OSError:
        return False


def due(record, now, quiet) -> bool:
    began = datetime.fromisoformat(record["started"])
    return now.date() > began.date() and now.hour >= HOUR and quiet > QUIET


class Standing:
    """One of them. `begin` is its first message when it starts afresh; `again` when its own conversation is started again
    (None: it always starts afresh)."""
    key = name = ""

    def __init__(self, key, name, record):
        self.key, self.name, self._path = key, name, record

    # --- what each one says and may do ---

    def begin(self) -> str:
        raise NotImplementedError

    def again(self, record) -> str | None:
        return None

    def settings(self) -> dict:
        raise NotImplementedError

    def keep_now(self, record) -> bool:
        """Whether it must not be swapped for a fresh one now, though quiet."""
        return False

    def errands(self, record, card, row) -> list[str]:
        """More for the loop to do while it is up and connected."""
        return []

    def letter(self) -> str:
        """What waits for it, to be said when it starts: nothing, or text that begins with a blank line."""
        return ""

    def delivered(self):
        """What `letter` said has been passed on."""

    # --- the record ---

    def record(self) -> dict:
        return json.loads(self._path().read_text()) if self._path().exists() else {}

    def save(self, record):
        config.DATA.mkdir(parents=True, exist_ok=True)
        self._path().write_text(json.dumps(record))

    def spec(self) -> dict | None:
        return config.load().get(self.key)

    def card(self, sid=None) -> dict:
        """Enough of a card for the session helpers."""
        spec = self.spec()
        if not spec:
            raise Refused(f"There is no [{self.key}] in config.toml.")
        return {"id": self.key, "space": spec["space"], "worktree": str(config.ROOT), "session": sid,
                "model": spec.get("model") or config.space(spec["space"]).get("model", "opus")}

    def _settings_file(self):
        path = config.DATA / f"{self.key}-settings.json"
        config.DATA.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.settings(), indent=1))
        return path

    # --- starting ---

    def _start(self, text, sid=None) -> str:
        """Start it, and return its session id. With `sid`, its own conversation goes on: under the same id, and so the same link in
        the app, when Claude Code has let go of it, else in a copy that has the flags."""
        card = self.card(sid)
        if sid and session.transcript(card):
            for _ in range(40):
                if not session._held(card):
                    said = session.claude(card, "--resume", sid, "--bg", text)
                    short = self._short(said)
                    if short == sid[:8] and self._equipped(short):
                        return sid
                    session.claude(card, "stop", short)  # copied after all, so without its options
                    break
                time.sleep(0.5)
            flags_from = ("--resume", sid)
        else:
            flags_from = ()
        said = session.claude(card, *flags_from, "--bg", text, "--name", self.name, "--remote-control", self.name, "--model", card["model"],
                              "--permission-mode", "auto", "--settings", str(self._settings_file()), "--plugin-dir", str(config.ROOT / "plugin"))
        short = self._short(said)
        for _ in range(20):
            rows = json.loads(session.claude(card, "agents", "--json") or "[]")
            new = next((r["sessionId"] for r in rows if r.get("id") == short and r.get("sessionId")), None)
            if new:
                return new
            time.sleep(0.5)
        raise Refused(f"The {self.key} started as {short}, but Claude Code does not list it.")

    def _short(self, said) -> str:
        found = re.search(r"backgrounded\W+([0-9a-f]{8})\b", said)
        if not found:
            raise Refused(f"The {self.key} did not start: {said.strip()[-300:]}")
        return found.group(1)

    def _equipped(self, short) -> bool:
        try:
            kept = json.loads((session._home(self.spec()["space"]) / "jobs" / short / "state.json").read_text())["respawnFlags"]
            return "--remote-control" in kept
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def _row(self, sid):
        return session.live(self.card(sid)) if sid else None

    def _up(self, sid, row) -> bool:
        return bool(row) and session.linked(self.card(sid), row)

    def _age(self, row) -> float:
        return time.time() - (row.get("startedAt") or 0) / 1000

    def _take_over(self, record, new) -> str:
        """`new` is up: it becomes the one, and the one before is stopped and archived."""
        old = record.get("session")
        self.save({"session": new, "started": datetime.now().isoformat(timespec="seconds")})
        if old and old != new:
            session.stop(self.card(old))
            self._archive(old)
        return f"on, as {self.name}"

    def _drop(self, sid):
        session.stop(self.card(sid))
        self._archive(sid)

    def _archive(self, sid):
        """Take one that has handed over off Claude Code's list and the app. Its conversation is kept: `claude --resume` finds it."""
        try:
            session.claude(self.card(sid), "rm", sid[:8])
        except Refused:
            pass  # gone already; `tidy` looks again

    # --- the commands ---

    def replace(self, text=None, wait=60) -> str:
        """A fresh one now. It takes over once it has reached the app; until then the one at work stays."""
        if not online():
            raise Refused("This computer cannot reach the Claude app, so a new session would not connect. Try again once it is online.")
        record = self.record()
        if pending := record.get("pending"):
            self._drop(pending)
        new = self._start(text or self.begin())
        if not self._row(record.get("session")):  # nobody to hand over from
            return self._take_over(record, new)
        self.save({**record, "pending": new})
        for _ in range(int(wait / 2)):
            if self._up(new, self._row(new)):
                return self._take_over(self.record(), new)
            time.sleep(2)
        return f"starting, as {self.name}: it takes over once it reaches the Claude app, and the one at work stays until then"

    def start(self) -> str:
        record = self.record()
        if not record.get("off") and self._up(record.get("session"), self._row(record.get("session"))):
            return "already on"
        self.save({k: v for k, v in record.items() if k != "off"})
        return self.replace()

    def off(self) -> str:
        record = self.record()
        for sid in (record.get("session"), record.get("pending")):
            if sid:
                session.stop(self.card(sid))
        self.save({"off": True})
        return f"off until: shipyard {self.key} start"

    def status(self) -> str:
        record = self.record()
        if record.get("off") or not record.get("session"):
            return "off"
        sid = record["session"]
        row = self._row(sid)
        if not row:
            return f"not running, session {sid}: the loop starts it again within {config.load().get('watch_minutes', 5)} minutes"
        state = "working" if row.get("state") == "working" else "ready"
        where = f"connected, {self._link(sid)}" if self._up(sid, row) else "running but NOT connected to the Claude app"
        return f"{state}, {where}, since {record['started']}, session {sid}" + (f"; a new one is starting: {record['pending']}" if record.get("pending") else "")

    def _link(self, sid) -> str:
        path = session.transcript(self.card(sid))
        urls = re.findall(r'"url":\s*"(https://claude\.ai/code/[^"]+)"', path.read_text(errors="replace")) if path else []
        return urls[-1] if urls else "no link yet"

    # --- the loop's part ---

    def keep(self) -> list[str]:
        """Bring it back if it ended or never reached the app, let a new one take over once it has, replace it once a day."""
        record = self.record()
        if not self.spec() or not record or record.get("off"):
            return []
        if not online():
            return []  # nothing started now would connect; the next pass looks again
        sid = record.get("session")
        row = self._row(sid)
        if pending := record.get("pending"):
            new_row = self._row(pending)
            if self._up(pending, new_row) or (new_row and not row):
                return [f"{self.key}: {self._take_over(record, pending)}, the new one reached the Claude app", *self.tidy()]
            if not new_row or self._age(new_row) > CONNECT:
                self._drop(pending)
                self.save({k: v for k, v in record.items() if k != "pending"})
                return [f"{self.key}: the new one did not reach the Claude app, so the one at work stays", *self.tidy()]
            return []
        if row is None:
            return [f"{self.key}: {self._bring_back(record)}, the last one had ended", *self.tidy()]
        if row.get("state") == "working":
            return self.tidy()  # never in the middle of a turn
        card = self.card(sid)
        if not session.linked(card, row):
            if self._age(row) < CONNECT:
                return []  # still coming up
            session.stop(card)
            return [f"{self.key}: {self._bring_back(record)}, the last one had not reached the Claude app", *self.tidy()]
        path = session.transcript(card)
        quiet = time.time() - path.stat().st_mtime if path else 0
        if not self.keep_now(record) and due(record, datetime.now(), quiet):
            return [f"{self.key}: {self.replace()}, replaced for the day"]
        return [*self.errands(record, card, row), *self.tidy()]

    def _bring_back(self, record) -> str:
        """Start it again where nobody is to hand over from: its own conversation if it has words for that and is not due for a fresh
        one, else afresh. What waits for it goes with the first message."""
        sid, text, more = record.get("session"), self.again(record), self.letter()
        path = session.transcript(self.card(sid)) if sid else None
        quiet = time.time() - path.stat().st_mtime if path else 0
        if text and path and (self.keep_now(record) or not due(record, datetime.now(), quiet)):
            said = self.go_on(record, text + more)
        else:
            said = self._take_over(record, self._start(self.begin() + more))
        self.delivered()
        return said

    def go_on(self, record, text) -> str:
        """Its own conversation goes on with `text`. A process still running is stopped first, or Claude Code would copy it."""
        sid = record["session"]
        session.stop(self.card(sid))
        new = self._start(text, sid)
        if new != sid:  # carried on in a copy, under a new link
            self.save({"session": new, "started": datetime.now().isoformat(timespec="seconds")})
            self._archive(sid)
        return f"on again, as {self.name}, in its own conversation"

    def tidy(self) -> list[str]:
        """Archive every earlier one still on the list: one that ended by itself, or was left by an older Shipyard."""
        record = self.record()
        if not online():
            return []
        card = self.card(record.get("session"))
        live = {r.get("sessionId") for r in json.loads(session.claude(card, "agents", "--json") or "[]") if r.get("pid")}
        out = []
        for row in json.loads(session.claude(card, "agents", "--json", "--all") or "[]"):
            if (row.get("name") == self.name and row.get("cwd") == str(config.ROOT)
                    and row.get("sessionId") not in live | {record.get("session"), record.get("pending")} and row.get("state") != "working"):
                self._archive(row.get("sessionId") or row["id"])
                out.append(row["id"])
        return [f"{self.key}: archived {len(out)} earlier session{'' if len(out) == 1 else 's'}"] if out else []
