"""What the Dashboard shows, worked out from the card record. Nothing here changes a card."""

import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone

from core import backup, checks, config, flow, later, moves, parts, session, store, work
from core.config import Refused

QUIET_DAYS = 14


def _json(path, otherwise=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return otherwise


def waits(card, events=None) -> dict | None:
    """Why this card waits on the person: one kind, one word for the tile, one line for the pane."""
    needs = card["needs"]
    if needs and needs.startswith("Ready to send"):
        return {"kind": "ship", "word": "ready to send", "line": needs}
    if needs:
        asked = [e["text"] for e in (events or store.events(card["id"], "question")) if e["kind"] == "question"]
        if asked and asked[-1] == needs:
            return {"kind": "question", "word": "question", "line": needs}
        return {"kind": "blocked", "word": "blocked", "line": needs}
    if card["state"] == "plan_ready":
        return {"kind": "plan", "word": "plan ready", "line": "The plan is ready for you"}
    if card["state"] == "result_ready":
        return {"kind": "result", "word": "result ready", "line": "The result is ready for you"}
    return None


def brief(card) -> dict:
    """A card as a tile needs it."""
    running = session.running(card["id"])
    out = {k: card[k] for k in ("id", "space", "repo", "title", "state", "created", "updated", "story", "old_id")}
    out |= {"column": store.STATES[card["state"]], "type": store.type_of(card), "running": running, "waits": waits(card),
            "attended": card["options"]["autonomy"] == "attended", "pr": card["pr"].get("number"),
            "word": "", "tone": ""}
    if out["waits"]:
        out |= {"word": out["waits"]["word"], "tone": "red" if out["waits"]["kind"] == "blocked" else "you"}
    elif running:
        out |= {"word": "working", "tone": "work"}
    elif card["state"] == "assigned" and (after := work.waits_for(card)):
        out |= {"word": f"waits for {', '.join(after)}", "tone": ""}
    elif card["state"] in store.WORKING:
        out |= {"word": "not running", "tone": "amb"}
    elif card["state"] == "done":
        after = later.look(card)
        if after["ask"]:
            out |= {"word": "follow up?", "tone": "you"}
        elif after["follow"] and after["left"]:
            out |= {"word": f"{after['left']} later step{'' if after['left'] == 1 else 's'} left"}
    elif (card["pr"].get("now") or {}).get("ci") == "failed":
        out |= {"word": "checks failed", "tone": "amb"}
    return out


def loop_on() -> bool:
    return session.held(config.DATA / "loop.lock")


def shelves() -> dict:
    """Every card in one place: the board, the Ops log, or the archive, where a card goes by itself
    `done_days` after it ended. Each card at Done carries when it `ended`."""
    out, ended = {"board": [], "ops": [], "archive": []}, store.ended()
    edge = datetime.now(timezone.utc) - timedelta(days=config.load().get("done_days", 3))
    for card in store.cards():
        if card["state"] == "done":
            card["ended"] = ended.get(card["id"]) or card["updated"]
        ops = store.type_of(card) == "ops"
        old = card["state"] == "done" and not ops and datetime.fromisoformat(card["ended"]) < edge
        if old and later.look(card)["stays"]:
            old = False  # it shipped with steps left that the person has not let go of
        out["ops" if ops else "archive" if old else "board"].append(card)
    return out


def archive() -> dict:
    cards = sorted(shelves()["archive"], key=lambda c: c["ended"], reverse=True)
    return {"rows": [{**brief(c), "ended": c["ended"]} for c in cards]}


def state() -> dict:
    put = shelves()
    cards, counts = [brief(c) for c in put["board"]], {k: len(put[k]) for k in ("ops", "archive")}
    spaces = [{"name": name, "repos": list(spec.get("repos", {})),
               "bases": {k: r.get("bases") or [r.get("base", "main")] for k, r in spec.get("repos", {}).items()},
               "base": {k: r.get("base", "main") for k, r in spec.get("repos", {}).items()}, "tracker": flow.tracker(name),
               "options": {**config.defaults(), **spec.get("defaults", {})}, "model": spec.get("model", "opus")}
              for name, spec in config.load().get("spaces", {}).items()]
    return {"spaces": spaces, "cards": cards, "counts": counts, "done_days": config.load().get("done_days", 3), "loop": loop_on(), "backup": backup.trouble(), "working": sum(c["running"] for c in cards)}


def live(card_id) -> str:
    """The last thing the session said or did, in one line."""
    path = session.transcript(store.get(card_id))
    if path is None:
        return ""
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - 200_000))
        lines = f.read().decode(errors="replace").splitlines()
    for line in reversed(lines):
        try:
            item = json.loads(line)
            parts = item["message"]["content"] if item.get("type") == "assistant" else []
        except (ValueError, KeyError, TypeError):
            continue
        for part in reversed(parts):
            if part.get("type") == "text" and part["text"].strip():
                return part["text"].strip()[:280]
            if part.get("type") == "tool_use":
                given = part.get("input") or {}
                return str(given.get("description") or f"{part.get('name')} {given.get('file_path', '')}").strip()[:280]
    return ""


def document(card_id, what) -> dict | None:
    """plan.md or result.md, with the fingerprint an approval has to match."""
    path = config.card_dir(card_id) / f"{what}.md"
    if not path.exists():
        return None
    raw = path.read_bytes()
    text = raw.decode(errors="replace")
    title = re.search(r"^# +(.+)$", text, re.M)
    out = {"text": text, "ref": hashlib.sha256(raw).hexdigest(), "title": title.group(1) if title else what}
    note = path.with_name("design.md")  # cards from before this was a section of the result
    if what == "result" and note.exists() and not re.search(r"^## How it works\s*$", text, re.M | re.I):
        out["note"] = note.read_text(errors="replace")
    return out


def evidence(card_id) -> dict:
    """The recorded test run and reviews: Shipyard's own record, not the session's account of it."""
    folder = config.card_dir(card_id)
    tests = _json(folder / "evidence" / "tests.json")
    rounds = []
    for path in checks._rounds(card_id):
        info = _json(path / "round.json", {})
        rounds.append({"n": path.name, "kind": info.get("kind"), "findings": _json(path / "findings.json", []),
                       "verdicts": _json(path / "verdicts.json", {}), "answers": _json(path / "answers.json", {})})
    files = [str(p.relative_to(folder)) for p in sorted((folder / "evidence").glob("*")) if p.is_file()]
    return {"tests": tests, "rounds": rounds, "files": files}


def card(card_id) -> dict:
    row = store.get(card_id)
    events = store.events(card_id)
    out = brief(row)
    approvals = [{"what": e["data"].get("what"), "at": e["at"], "by": e["actor"], "said": e["text"],
                  "how": e["data"].get("by"), "picks": e["data"].get("picks") or {}, "ref": e["data"].get("ref")}
                 for e in events if e["kind"] == "approved"]
    back = [{"what": e["data"].get("what"), "at": e["at"], "by": e["actor"], "said": e["text"]}
            for e in events if e["kind"] == "sent_back"]
    docs = {what: document(card_id, what) for what in ("plan", "result")}
    out |= {"ask": row["ask"], "base": row["base"], "branch": row["branch"], "worktree": row["worktree"],
            "model": row["model"], "options": row["options"], "session": row["session"], "app": row["app"],
            "moves": [{"key": k, "label": m["label"], "does": flow.move(card_id, config.repo(row["space"], row["repo"]), m)}
                      for k, m in moves.offered(row).items()], "pull": row["pr"],
            "does": {"plan": flow.approve_plan(row), "result": flow.approve_result(row), "shipping": flow.shipping(row)},
            "approvals": approvals, "sent_back": back, "live": live(card_id), "folder": str(config.card_dir(card_id)),
            "plan": docs["plan"], "result": docs["result"], "evidence": evidence(card_id),
            "parts": {what: {"notes": parts.notes(card_id, what, events), "questions": parts.questions(card_id, what, events)}
                      for what in parts.READY},
            "later": later.look(row),
            "replies": _json(config.card_dir(card_id) / "replies.json", []),
            "notes": [{"at": e["at"], "by": e["actor"], "text": e["text"]} for e in events if e["kind"] == "note"],
            "events": [{"at": e["at"], "by": e["actor"], "kind": e["kind"], "text": (e["text"] or "")[:240],
                        "to": e["data"].get("to") if e["kind"] == "state" else None}
                       for e in events if e["kind"] not in ("delivered", "note")][-12:]}
    return out


def files(card_id) -> dict:
    """The change as a diff: from the worktree, or from the last review when that is gone."""
    row = store.get(card_id)
    try:
        if not row["worktree"]:
            raise Refused("no worktree")
        diff = work.git(row["worktree"], "diff", f"{checks.base_ref(row)}...HEAD")
    except (Refused, OSError, subprocess.SubprocessError):
        saved = [p / "diff.patch" for p in checks._rounds(card_id)
                 if _json(p / "round.json", {}).get("kind") == "full" and (p / "diff.patch").exists()]
        diff = saved[-1].read_text(errors="replace") if saved else ""
    out = []
    for chunk in re.split(r"^(?=diff --git )", diff, flags=re.M):
        name = re.match(r"diff --git a/.* b/(.*)", chunk)
        if name:
            body = chunk.split("\n@@", 1)
            lines = ("@@" + body[1]).splitlines() if len(body) > 1 else []
            out.append({"path": name.group(1), "added": sum(x.startswith("+") for x in lines),
                        "removed": sum(x.startswith("-") for x in lines), "lines": lines[:1500],
                        "cut": len(lines) > 1500})
    return {"files": out}


def pull(card_id) -> dict:
    """The pull request as it is now. Reads the code host."""
    row = store.get(card_id)
    if not row["pr"].get("number"):
        return {"none": True}
    look = work.host(row).look(row["pr"]["number"])
    folder = config.card_dir(card_id)
    sent = [r for p in sorted(folder.glob("replies-sent-*.json")) for r in _json(p, [])]
    return {**look, "number": row["pr"]["number"], "url": row["pr"].get("url"), "sent": sent}


def reviews() -> dict:
    """Other people's open pull requests that ask for the person's review. Reads the code host."""
    rows, trouble = [], []
    for space, spec in config.load().get("spaces", {}).items():
        for key in spec.get("repos", {}):
            try:
                place = work.host({"space": space, "repo": key})
                rows += [{**r, "repo": key, "space": space} for r in place.asked_of_me()]
            except (Refused, OSError, subprocess.SubprocessError, KeyError) as error:
                trouble.append(f"{key}: {error}")
    return {"rows": rows, "trouble": trouble, "quiet_days": QUIET_DAYS}
