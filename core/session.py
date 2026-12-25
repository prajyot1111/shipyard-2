"""One Claude Code session per card, in the card's own worktree.

`wake` leaves a message for the session and makes sure something is running to deliver it.
The runner delivers messages one turn at a time under a lock, so a card never has two
sessions, and a message that could not be delivered stays queued and is said on the card.

A session is a Claude Code background session with Remote Control on, so it can also be opened
and talked to in the Claude app, under its name ("s-12 tag registry"). Between turns it stays
open there; the loop stops one left idle, and the next message starts it again. What Claude Code
does, checked on 2.1.348: `--resume <id> --bg` without flags continues the same session with the
options it was started with. With flags it makes a copy under a new id that has those flags. A
session its daemon still holds, up to a few seconds after it was stopped, is always copied, and
a copy made without flags has no options at all: no Remote Control, no settings, no refusals. So
a session is continued only when it is let go and has its options, anything else is started with
flags, and what came up is checked. The settings file is read again at each start. The process
environment is not passed on, so what a session needs is in the settings file.
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, rules, store
from .config import Refused

NUDGE = ("You ended your turn but the card has not moved. If the work is finished, hand it over with "
         "`submit`. If you need the person's decision, use `ask`. Otherwise carry on.")


def take(path, patience=0.0):
    """An exclusive lock on a file, held until closed or the program ends. None if it is taken.
    Whoever means to keep it is patient, because `held` takes it for an instant to look."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, end = open(path, "w"), time.monotonic() + patience
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except BlockingIOError:
            if time.monotonic() >= end:
                handle.close()
                return None
            time.sleep(0.05)


def _lock(card_id):
    return take(config.card_dir(card_id) / "session.lock", patience=1)


def held(path) -> bool:
    handle = take(path)
    if handle:
        handle.close()
    return handle is None


def running(card_id) -> bool:
    return held(config.card_dir(card_id) / "session.lock")


def pending(card_id) -> list[dict]:
    """Messages not yet delivered."""
    seen = {i for e in store.events(card_id, "delivered") for i in e["data"]["ids"]}
    return [e for e in store.events(card_id, "message") if e["id"] not in seen]


NEWS = "news.txt"  # what a session at work still has to hear: core/news.py tells it


def settled(card_id, key):
    """Messages marked with `key` need no delivery any more: the session has their words another way, or newer ones replace them."""
    (config.card_dir(card_id) / NEWS).unlink(missing_ok=True)
    if ids := [e["id"] for e in pending(card_id) if key in e["data"]]:
        store.note(card_id, "shipyard", "delivered", ids=ids)


def wake(card_id, text, actor, **data):
    store.note(card_id, actor, "message", text, **data)
    store.update(card_id, needs=None)
    ensure(card_id)


def ensure(card_id):
    """Start the runner unless one is already going (it will pick the message up)."""
    if running(card_id):
        return
    free = shutil.disk_usage(config.DATA).free / 1e9
    floor = config.load().get("min_free_gb", 5)
    if free < floor:
        raise Refused(f"Only {free:.1f} GB free on this computer, under the {floor} GB floor. "
                      f"Free some space, then run: shipyard resume {card_id}")
    with open(config.card_dir(card_id) / "runner.log", "a") as log:
        subprocess.Popen([sys.executable, str(config.ROOT / "shipyard"), "_run", card_id],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def clean_env(card) -> dict:
    """The person's own environment, without anything a parent Claude session put there."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
    if (home := _home(card["space"])) != Path.home() / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(home)
    return env


def _home(space) -> Path:
    return Path(config.space(space).get("config_dir", "~/.claude")).expanduser()


def trusted(space, path) -> bool:
    """Whether Claude Code will start a background session there. A repo's worktrees go with it."""
    home = _home(space)
    record = (Path.home() if home == Path.home() / ".claude" else home) / ".claude.json"
    try:
        return bool(json.loads(record.read_text())["projects"][path]["hasTrustDialogAccepted"])
    except (OSError, ValueError, KeyError):
        return False


def cloud_changes_approved(card) -> bool:
    """True only when the person approved this exact plan and it names the changes."""
    plan = config.card_dir(card["id"]) / "plan.md"
    return bool(plan.exists() and store.approval(card["id"], "plan")
                and re.search(r"^Cloud changes: *\S", plan.read_text(), re.M))


def settings(card) -> Path:
    """The pre-approved commands and the refusals, for this card: the template's, then its
    space's and its repo's own from config.toml."""
    text = (config.ROOT / "template" / "permissions.json").read_text()
    for name, value in (("ROOT", config.ROOT), ("DATA", config.DATA), ("CARD", card["id"]),
                        ("HOME", Path.home())):
        text = text.replace("{" + name + "}", str(value).lstrip("/") if name != "CARD" else value)
    out = json.loads(text.replace("{CLOUD}", "--changes-approved" if cloud_changes_approved(card) else ""))
    for more in (config.space(card["space"]), *(config.repo(c["space"], c["repo"]) for c in store.each(card) if c["repo"])):
        for kind in ("allow", "deny"):
            out["permissions"][kind] += [r for r in more.get(kind, []) if r not in out["permissions"][kind]]
    if card["options"]["kind"] in store.NO_CODE:
        out["permissions"]["deny"] += ["Bash(*git commit*)", "Bash(*git add*)", *(f"Edit(/{c['worktree']}/**)" for c in store.each(card))]
    for event, tell in rules.hooks(config.RULES, config.card_dir(card["id"]) / rules.SEEN).items():
        out["hooks"].setdefault(event, []).extend(tell)
    out["env"] = {"SHIPYARD_CARD": card["id"], "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG),
                  "BASH_DEFAULT_TIMEOUT_MS": "1800000", "BASH_MAX_TIMEOUT_MS": "5400000"}
    path = _settings_file(card)
    path.write_text(json.dumps(out, indent=1))
    return path


def _settings_file(card) -> Path:
    return config.card_dir(card["id"]) / "settings.json"


def name(card) -> str:
    """What the session is called in the app: the card, a few words, and which try it is."""
    words = card["options"].get("short") or re.split(r"[:(]", re.sub(r"^\[[^]]*\]\s*", "", store.first_title(card)))[0]
    words = " ".join(words.split())
    if len(words) > 32:
        words = words[:33].rsplit(" ", 1)[0]
    tries = len(store.events(card["id"], "session_started")) + 1
    return f"{card['id']} {words}".strip(" ,") + (f", try {tries}" if tries > 1 else "")


def claude(card, *args, timeout=120) -> str:
    where = card["worktree"] if card["worktree"] and Path(card["worktree"]).exists() else None
    done = subprocess.run(["claude", *args], cwd=where, env=clean_env(card), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise Refused(f"claude {args[0]} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout + done.stderr


def live(card) -> dict | None:
    """Claude Code's own row for this card's session while its process is up. Its `state` is
    `working` in a turn and something else between turns."""
    if not card["session"]:
        return None
    rows = json.loads(claude(card, "agents", "--json") or "[]")
    return next((r for r in rows if r.get("sessionId") == card["session"] and r.get("pid")), None)


USUAL_MODELS = ("opus", "sonnet", "haiku")


def check_model(name):
    """Refuse a model Claude Code does not know. It says so by itself, before it needs a login: `--bare` has none, and the
    address leads nowhere, so nothing is sent and nothing is used."""
    if name in USUAL_MODELS:
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))} | {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}
    if not re.fullmatch(r"[A-Za-z0-9][\w.:/@\[\]-]*", name):
        raise Refused(f"There is no model {name or 'without a name'}. Usual ones: {', '.join(USUAL_MODELS)}.")
    try:
        done = subprocess.run(["claude", "-p", "--bare", "--model", name, "--tools", "", "--no-session-persistence", "ok"], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.SubprocessError) as error:
        raise Refused(f"Claude Code could not be asked whether there is a model {name}: {type(error).__name__}. Usual ones: {', '.join(USUAL_MODELS)}.") from None
    said = done.stdout + done.stderr
    if "unrecognized_model" in said or "recognize the model" in said:
        raise Refused(f"There is no model {name}, says Claude Code. Usual ones: {', '.join(USUAL_MODELS)}.")
    if gone := re.search(r"[^\n]*was retired[^\n]*", said):
        raise Refused(f"{name} cannot be used: {gone[0].strip(' ⚠')}")


def transcript(card) -> Path | None:
    if not card["session"]:
        return None
    return next((_home(card["space"]) / "projects").glob(f"*/{card['session']}.jsonl"), None)


def linked(card, row) -> bool:
    """Whether the running process reached the Claude app. Each time a process starts with Remote Control, its transcript gets a
    `bridge_status` line with the link; when Remote Control gives up (no network at the start, a lost login) it says
    "Remote Control disconnected" instead, and a background session never tries again by itself. So the last of those since
    `row` (from `live`) started decides."""
    path = transcript(card)
    if not path:
        return False
    since = datetime.fromtimestamp((row.get("startedAt") or 0) / 1000, timezone.utc).isoformat(timespec="milliseconds")[:23]
    last = False
    with open(path, "rb") as f:
        for line in f:
            if b"bridge_status" not in line and b"Remote Control disconnected" not in line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if (item.get("timestamp") or "")[:23] >= since:
                last = item.get("subtype") == "bridge_status" and bool(item.get("url"))
    return last


def _equipped(card, short) -> bool:
    """Whether Claude Code has this card's options on record for a background session. It starts
    the session with exactly these each time."""
    try:
        kept = json.loads((_home(card["space"]) / "jobs" / short / "state.json").read_text())["respawnFlags"]
        return "--remote-control" in kept and str(_settings_file(card)) in kept
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _held(card) -> bool:
    """Whether Claude Code's daemon still has the session. `claude agents` drops the pid as soon
    as a stop is asked for, about two seconds before the daemon lets go."""
    try:
        return card["session"][:8] in json.loads((_home(card["space"]) / "daemon" / "roster.json").read_text())["workers"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def stop(card) -> bool:
    """Stop the process and wait until it is gone. Its link in the app is dead from then on."""
    if card.get("app"):
        store.update(card["id"], app=None)
    if live(card) is None:
        return False
    claude(card, "stop", card["session"][:8])
    for _ in range(60):
        if live(card) is None:
            return True
        time.sleep(0.5)
    raise Refused(f"{card['id']}'s session did not stop. Stop it in the Claude app, then: shipyard resume {card['id']}")


def remove(card, sessions) -> list[str]:
    """Take sessions that have ended off Claude Code's list (`claude rm`), so the app no longer shows them as offline.
    Their conversations are kept: `claude --resume` finds them. One still running is left alone: `agents --json --all`
    never gives a pid, so running ones are the plain list's rows that have one. Returns the short ids it removed."""
    sessions = {s for s in sessions if s}
    if not sessions:
        return []
    live = {r.get("sessionId") for r in json.loads(claude(card, "agents", "--json") or "[]") if r.get("pid")}
    gone = []
    for row in json.loads(claude(card, "agents", "--json", "--all") or "[]"):
        if row.get("sessionId") in sessions - live and row.get("id") and row.get("state") != "working":
            try:
                claude(card, "rm", row["id"])
                gone.append(row["id"])
            except Refused as error:
                if "No session matching" not in str(error):  # someone removed it first
                    raise
    return gone


def _short(said) -> str:
    """The short id of the session that `claude --bg` says it started."""
    found = re.search(r"backgrounded\W+([0-9a-f]{8})\b", said)
    if not found:
        raise Refused(f"Claude Code did not start the session: {said.strip()[-300:]}")
    return found.group(1)


def _launch(card, text):
    """Start the turn, in the card's own session when its conversation is still there, and never
    without the card's settings."""
    here, started, short = transcript(card), store.events(card["id"], "session_started"), None
    flags = ["--name", name(card), "--remote-control", name(card), "--model", card["model"],
             "--permission-mode", "auto", "--permission-prompts", "none", "--settings", str(settings(card)),
             "--plugin-dir", str(config.ROOT / "plugin"), "--add-dir", str(config.card_dir(card["id"])), *(c["worktree"] for c in store.each(card)[1:] if c["worktree"])]
    size = here.stat().st_size if here else 0
    store.update(card["id"], app=None)  # the session says its link again each time it starts
    # A change of its model or its repos reaches the session only with new flags.
    fresh = any(e["id"] > started[-1]["id"] and e["data"].get("relaunch") for e in store.events(card["id"], "set", "changed")) if started else False
    if here and not fresh and _equipped(card, card["session"][:8]) and not _held(card):
        short = _short(claude(card, "--resume", card["session"], "--bg", text))
        if short != card["session"][:8]:  # copied after all, so without any options
            claude(card, "stop", short)
            print(f"stopped {short}, a copy of {card['session']} without the card's settings", flush=True)
            short = None
    if not short:
        if started and not here:  # Claude Code keeps conversations for a limited time
            text = (f"You are taking over card {card['id']} from an earlier session whose conversation is gone. Use the "
                    f"shipyard:card skill. Read {config.card_dir(card['id']) / 'brief.md'} and the other files beside "
                    f"it first, and the branch as it stands. Then:\n\n{text}")
        short = _short(claude(card, *(("--resume", card["session"]) if here else ()), "--bg", text, *flags))
    for _ in range(20):
        if _equipped(card, short):
            break
        time.sleep(POLL / 4)
    else:
        claude(card, "stop", short)
        raise Refused(f"Session {short} came up without the card's settings, so it was stopped.")
    if not (card["session"] or "").startswith(short) or not here:
        for _ in range(20):
            rows = json.loads(claude(card, "agents", "--json", "--all") or "[]")
            full = next((r["sessionId"] for r in rows if r.get("id") == short and r.get("sessionId")), None)
            if full:
                break
            time.sleep(0.5)
        else:
            raise Refused(f"Claude Code started session {short} but does not list it.")
        card, size = store.update(card["id"], session=full), 0
        store.note(card["id"], "runner", "session_started", full, background=True, name=flags[1])
    elif not (started and started[-1]["data"].get("background")):
        store.note(card["id"], "runner", "session_started", card["session"], background=True, name=flags[1])
    return card, size


CLAUDE = (2, 1, 348)  # the Claude Code this was checked with
POLL = 2.0
LINGER = 1800  # how long a finished turn may keep a background command before it counts as ended


def _settle(card):
    """Let a turn started from the app finish, then stop the process so it can be continued."""
    while (row := live(card)) and row.get("state") == "working":
        time.sleep(POLL * 5)
    if row:
        stop(card)
    for _ in range(40):  # if it is never let go, the turn starts in a copy that has the flags
        if not _held(card):
            return
        time.sleep(POLL / 4)


def turn(card, text) -> dict:
    """Run one turn to its end: what it said last, and whether it broke."""
    began = time.monotonic()
    try:
        _settle(card)
        (config.card_dir(card["id"]) / NEWS).unlink(missing_ok=True)  # the message that starts this turn says it
        since = datetime.now(timezone.utc).isoformat(timespec="milliseconds")[:23]
        card, at = _launch(card, text)
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as error:
        return {"is_error": True, "result": str(error)}
    last, broke, ended, resting, checked = "", False, None, 0, time.monotonic()
    while True:
        time.sleep(POLL)
        path = transcript(card)
        if path and path.stat().st_size > at:
            with open(path, "rb") as f:
                f.seek(at)
                new = f.read()
            new = new[:new.rfind(b"\n") + 1]  # the last line may still be being written
            at += len(new)
            for line in new.splitlines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if (item.get("timestamp") or since) < since:
                    continue  # a copy begins with the old session's lines, its endings among them
                if item.get("type") in ("assistant", "user"):
                    ended = None
                if item.get("type") == "assistant":
                    words = [p["text"] for p in item["message"].get("content") or []
                             if isinstance(p, dict) and p.get("type") == "text"]
                    if words:
                        last, broke = "\n".join(words), bool(item.get("isApiErrorMessage"))
                if item.get("subtype") == "turn_duration":
                    ended = time.monotonic()
                if item.get("url") and item.get("subtype") == "bridge_status" and item["url"] != store.get(card["id"])["app"]:
                    store.update(card["id"], app=item["url"])
        if not ended and time.monotonic() - checked < POLL * 5:
            continue
        checked, row = time.monotonic(), live(card)
        done = {"is_error": broke, "result": last, "duration_ms": (checked - began) * 1000}
        if row is None:
            return done if ended else {**done, "is_error": True, "result": f"the session ended early. {last}".strip()}
        if row.get("state") == "blocked" and not ended:  # after its end it only means it asked something
            return {**done, "is_error": True, "result": f"it is waiting for an answer in the Claude app. {last}".strip()}
        now = store.get(card["id"])
        if ended and (row.get("status") != "busy" or now["needs"] or now["state"] not in store.WORKING
                      or checked - ended > LINGER):
            return done
        # Stopped by hand in the app: no end is written, the session just rests.
        resting = resting + 1 if row.get("status") == "idle" else 0
        if resting >= 6:
            return done


def run(card_id):
    """Deliver messages until none are left."""
    while True:
        lock = _lock(card_id)
        if lock is None:
            return
        try:
            _deliver(card_id)
        finally:
            lock.close()
        # A message may have arrived between the last look and letting go of the lock.
        if store.get(card_id)["needs"] or not pending(card_id):
            return


def _deliver(card_id):
    nudged = False
    while True:
        card, waiting = store.get(card_id), pending(card_id)
        if waiting:
            text = "\n\n".join(e["text"] for e in waiting)
        elif card["state"] in store.WORKING and not card["needs"] and not nudged:
            text, nudged = NUDGE, True
        else:
            break
        result = turn(card, text)
        store.note(card_id, "runner", "turn", (result.get("result") or "")[-600:],
                   error=bool(result.get("is_error")),
                   seconds=int(result.get("duration_ms") or 0) // 1000)
        if result.get("is_error"):
            store.update(card_id, needs=f"The session stopped: {(result.get('result') or '')[:300]} "
                                        f"To try again: shipyard resume {card_id}")
            return
        if waiting:
            store.note(card_id, "runner", "delivered", ids=[e["id"] for e in waiting])
    card = store.get(card_id)
    if card["state"] in store.WORKING and not card["needs"]:
        store.update(card_id, needs="The session stopped twice without handing anything over. "
                                    f"Read its last words, then: shipyard resume {card_id}")
