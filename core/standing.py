"""Standing sessions: the liaison, and the builder where `[builder]` is set. Each is one named Claude Code background session in the
Shipyard folder, with Remote Control on, that the person reaches from the Claude app. The loop keeps each one up. Each new one has a
title of its own, "Shipyard liaison 26 Dec 04:10": the app refuses a message to a session whose name another one has too.

Up means connected, not only running. Claude Code ends a background session that sat idle for some hours, and one that started
without a network runs on but never reaches the app: `session.linked` tells. One that is not up is started again, unless it is in
the middle of a turn. A replacement takes over only once it has reached the app, so the person always has one to talk to, and the one
that handed over is then stopped and archived (`claude rm`, which also takes it off the app). Nothing is started or archived while
this computer has no network: a start would not connect, and `claude rm` archives in the app over the network.

None is swapped while it is at work. Claude Code gives its state as `working` in a turn, and also after one for as long as a command,
a subagent or a monitor of it runs in the background (checked on 2.1.358).
"""

import json
import re
import socket
import time
from datetime import datetime
from pathlib import Path

from . import config, rules, session
from .config import Refused

QUIET = 30 * 60   # never replaced within half an hour of being used
HOUR = 4          # replaced from this hour of the morning on
CONNECT = 10 * 60  # how long a new process may take to reach the app
TRIES = 3  # how often its own conversation is started again without reaching the app, before a fresh one is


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


def _seen(sid) -> Path:
    """The rules as that session knows them."""
    return config.DATA / "rules-seen" / f"{sid}.md"


def _working(row) -> bool:
    return bool(row) and row.get("state") == "working"


def _without(record, *keys) -> dict:
    return {k: v for k, v in record.items() if k not in keys}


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
        """Its settings, with the hook that tells it when RULES.md changed."""
        path = config.DATA / f"{self.key}-settings.json"
        config.DATA.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**self.settings(), "hooks": rules.hooks(config.RULES, _seen("$CLAUDE_CODE_SESSION_ID"))}, indent=1))
        return path

    # --- its title ---

    def title(self) -> str:
        """For a new one: the name, and when it started. To the second when the last one has that minute already."""
        now, record = datetime.now(), self.record()
        said = f"{self.name} {now.day} {now:%b %H:%M}"
        taken = [record.get(k) or "" for k in ("title", "pending_title")]
        return f"{said}{now::%S}" if any(t.startswith(said) for t in taken) else said

    def named(self, name) -> bool:
        """Whether a session of this name is one of these. Older ones have the bare name."""
        return bool(re.fullmatch(re.escape(self.name) + r"( \d{1,2} \S+ \d\d:\d\d(:\d\d)?)?", name or ""))

    # --- starting ---

    def _start(self, text, title, sid=None) -> str:
        """Start it, and return its session id. With `sid`, its own conversation goes on: under the same id and title, and so the same
        link in the app, when Claude Code has let go of it, else in a copy that has the flags, and `title`."""
        card, settings = self.card(sid), str(self._settings_file())  # written again for one that goes on too: it reads the file as it starts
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
        said = session.claude(card, *flags_from, "--bg", text, "--name", title, "--remote-control", title, "--model", card["model"],
                              "--permission-mode", "auto", "--settings", settings, "--plugin-dir", str(config.ROOT / "plugin"))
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

    def _take_over(self, record, new, title) -> str:
        """`new` is up: it becomes the one, and the one before is stopped and archived."""
        old = record.get("session")
        self.save({"session": new, "title": title, "started": datetime.now().isoformat(timespec="seconds")})
        if old and old != new:
            session.stop(self.card(old))
            self._archive(old)
        return f"on, as {title}"

    def _drop(self, sid):
        session.stop(self.card(sid))
        self._archive(sid)

    def _archive(self, sid):
        """Take one that has handed over off Claude Code's list and the app. Its conversation is kept: `claude --resume` finds it."""
        try:
            session.claude(self.card(sid), "rm", sid[:8])
        except Refused:
            pass  # gone already; `tidy` looks again
        _seen(sid).unlink(missing_ok=True)

    # --- the commands ---

    def replace(self, text=None, wait=60, now=False) -> str:
        """A fresh one. It takes over once it has reached the app; until then the one before stays. One that is at work, or has a job
        running, is swapped by the loop once that is done, unless it has to be `now`."""
        if not online():
            raise Refused("This computer cannot reach the Claude app, so a new session would not connect. Try again once it is online.")
        record, title = self.record(), self.title()
        if pending := record.get("pending"):
            self._drop(pending)
            record = _without(record, "pending", "pending_title", "now")
            self.save(record)
        if not now and _working(self._row(record.get("session"))):
            self.save({**record, "renew": True, "busy": True})
            return (f"later: {record.get('title', self.name)} is at work, or has a job running. A fresh one takes over once that is done. "
                    f"Not waiting for it ends the job: shipyard {self.key} replace --now")
        new = self._start(text or self.begin(), title)
        if not self._row(record.get("session")):  # nobody to hand over from
            return self._take_over(record, new, title)
        self.save({**record, "pending": new, "pending_title": title, "now": now})
        for _ in range(int(wait / 2)):
            if self._up(new, self._row(new)):
                if not now and _working(self._row(record.get("session"))):
                    break  # it was given something meanwhile: `keep` settles it
                return self._take_over(self.record(), new, title)
            time.sleep(2)
        return f"starting, as {title}: it takes over once it reaches the Claude app, and the one at work stays until then"

    def start(self) -> str:
        record = self.record()
        if not record.get("off") and self._up(record.get("session"), self._row(record.get("session"))):
            return "already on"
        self.save(_without(record, "off"))
        return self.replace(now=True)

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
        return f"{state}, as {record.get('title', self.name)}, {where}, since {record['started']}, session {sid}" + (f"; a new one is starting: {record['pending']}" if record.get("pending") else "") + (
            "; a fresh one takes over once its work is done" if record.get("renew") else "")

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
            new_row, alone = self._row(pending), _without(record, "pending", "pending_title", "now")
            if self._up(pending, new_row) or (new_row and not row):
                if _working(row) and not record.get("now"):
                    self._drop(pending)
                    self.save({**alone, "renew": True})
                    return [f"{self.key}: the one at work was given something to do, so a fresh one waits until that is done", *self.tidy()]
                return [f"{self.key}: {self._take_over(record, pending, record.get('pending_title', self.name))}, the new one reached the Claude app", *self.tidy()]
            if not new_row or self._age(new_row) > CONNECT:
                self._drop(pending)
                self.save(alone)
                return [f"{self.key}: the new one did not reach the Claude app, so the one at work stays", *self.tidy()]
            return []
        if row is None:
            return [f"{self.key}: {self._bring_back(record)}, the last one had ended", *self.tidy()]
        if _working(row):  # never in the middle of a turn, or of a job in the background
            if not record.get("busy"):  # if it ends before it is seen at rest, it has something to finish
                self.save({**record, "busy": True})
            return self.tidy()
        card = self.card(sid)
        if not session.linked(card, row):
            if self._age(row) < CONNECT:
                return []  # still coming up
            session.stop(card)
            return [f"{self.key}: {self._bring_back(record)}, the last one had not reached the Claude app", *self.tidy()]
        if record.get("tries") or record.get("busy"):
            record = _without(record, "tries", "busy")
            self.save(record)
        if not self.keep_now(record) and (record.get("renew") or self._due(record)):
            why = "as asked, now that its work is done" if record.get("renew") else "replaced for the day"
            return [f"{self.key}: {self.replace()}, {why}"]
        return [*self.errands(record, card, row), *self.tidy()]

    def _bring_back(self, record) -> str:
        """Start it again where nobody is to hand over from: its own conversation if it has words for that, and either was at work when
        last seen or is not due for a fresh one, else afresh. What waits for it goes with the first message."""
        sid, text, more = record.get("session"), self.again(record), self.letter()
        there = bool(sid and session.transcript(self.card(sid)))
        swap = there and not record.get("busy") and (record.get("renew") or self._due(record))
        if text and there and (self.keep_now(record) or not swap and record.get("tries", 0) < TRIES):
            said = self.go_on(record, text + more)
        else:
            title = self.title()
            said = self._take_over(record, self._start(self.begin() + more, title), title)
        self.delivered()
        return said

    def _due(self, record) -> bool:
        path = session.transcript(self.card(record.get("session")))
        return due(record, datetime.now(), time.time() - path.stat().st_mtime if path else 0)

    def go_on(self, record, text) -> str:
        """Its own conversation goes on with `text`. A process still running is stopped first, or Claude Code would copy it."""
        sid, title = record["session"], self.title()
        session.stop(self.card(sid))
        new, tries = self._start(text, title, sid), record.get("tries", 0) + 1
        if new == sid:
            title = record.get("title", self.name)
            self.save({**record, "tries": tries})
        else:  # carried on in a copy, under a new link and title
            self.save({"session": new, "title": title, "started": datetime.now().isoformat(timespec="seconds"), "tries": tries})
            self._archive(sid)
        return f"on again, as {title}, in its own conversation"

    def tidy(self) -> list[str]:
        """Archive every earlier one still on the list: one that ended by itself, or was left by an older Shipyard."""
        record = self.record()
        if not online():
            return []
        card = self.card(record.get("session"))
        live = {r.get("sessionId") for r in json.loads(session.claude(card, "agents", "--json") or "[]") if r.get("pid")}
        out = []
        for row in json.loads(session.claude(card, "agents", "--json", "--all") or "[]"):
            if (self.named(row.get("name")) and row.get("cwd") == str(config.ROOT)
                    and row.get("sessionId") not in live | {record.get("session"), record.get("pending")} and row.get("state") != "working"):
                self._archive(row.get("sessionId") or row["id"])
                out.append(row["id"])
        return [f"{self.key}: archived {len(out)} earlier session{'' if len(out) == 1 else 's'}"] if out else []
