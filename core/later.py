"""What is left to do after a card ships: the steps under "## After this ships" in its result.

Each `### heading` there is one step. Ticks, and the person's one answer about following up, are events
on the card, so they outlive a new version of the result. Shipyard never works out when a step is due:
when the card is done it asks once, through `shipyard list` and on the card, and that is all.
"""

import re

from . import config, store
from .config import Refused

WAITS = re.compile(r"^waits for:\s*(.+)$", re.I)


def read(text) -> list[dict]:
    """The steps as written: a key, a title, what it waits for, and how to do it."""
    out, inside, fence = [], False, ""
    for line in text.splitlines():
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark and (not fence or line.strip().startswith(fence) and not line.strip().strip(fence[0])):
            fence = "" if fence else mark.group(1)
        elif not fence and re.match(r"##? ", line):
            inside = bool(re.fullmatch(r"## after this ships\s*", line, re.I))
            continue
        elif not fence and inside and line.startswith("### "):
            title = line[4:].strip()
            out.append({"key": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"), "title": title, "waits": "", "how": ""})
            continue
        if inside and out:
            waits = WAITS.match(line.strip())
            if waits and not out[-1]["waits"] and not out[-1]["how"].strip() and not fence:
                out[-1]["waits"] = waits.group(1)
            else:
                out[-1]["how"] += line + "\n"
    return out


def steps(card_id, events=None) -> list[dict]:
    """The steps, each with `done`: who ticked it and when, or None."""
    path = config.DATA / "cards" / card_id / "result.md"
    found = read(path.read_text(errors="replace")) if path.exists() else []
    if not found:
        return []
    ticks = {e["data"]["key"]: e for e in (events or store.events(card_id)) if e["kind"] == "later_tick"}
    for one in found:
        last = ticks.get(one["key"])
        one["done"] = {"by": last["actor"], "at": last["at"]} if last and last["data"]["done"] else None
    return found


def look(card) -> dict:
    """The steps, and for a card that shipped with some left: whether to `ask`, and what was answered.
    A card closed without shipping has nothing to follow up."""
    events = store.events(card["id"])
    found = steps(card["id"], events)
    left = [s for s in found if not s["done"]]
    said = next((e["data"]["follow"] for e in reversed(events) if e["kind"] == "later_answer"), None)
    ended = next((e for e in reversed(events) if e["kind"] == "state"), None)
    shipped = card["state"] == "done" and not (ended and ended["data"].get("closed"))
    return {"steps": found, "left": len(left), "ask": shipped and bool(left) and said is None, "follow": said,
            "stays": shipped and bool(left) and said is not False}


def tick(card_id, which, done, actor):
    """`which` is a step's key, its title, or the start of it."""
    found, words = steps(card_id), which.strip().lower()
    hits = [s for s in found if words in (s["key"], s["title"].lower())] or [
        s for s in found if words and s["title"].lower().startswith(words)]
    if len(hits) != 1:
        raise Refused(f"{card_id} has {'no' if not hits else 'more than one'} later step called {which}. "
                      f"It has: {'; '.join(s['title'] for s in found) or 'none'}.")
    if bool(hits[0]["done"]) != done:
        store.note(card_id, actor, "later_tick", hits[0]["title"], key=hits[0]["key"], done=done)


def answer(card_id, follow, actor):
    if not look(store.get(card_id))["stays"]:
        raise Refused(f"{card_id} is not a shipped card with later steps still to do, so there is nothing to answer.")
    store.note(card_id, actor, "later_answer", "follow up" if follow else "no follow-up", follow=follow)
