"""A review card's comments for someone else's pull request: drafted by the session, posted by the person.

The session writes `comments.json` beside its result:

    {"verdict": "changes", "because": "The first one loses data.",
     "comments": [{"id": "F1", "severity": "high", "file": "src/a.py", "line": 41, "text": "The words to post."}]}

The person keeps, edits or drops each one on the result page and gives the verdict. Nothing is posted before that, and
a press that failed halfway goes on where it stopped: what is there already is never posted again.
"""

import hashlib
import json
import re
import subprocess

from . import config, store
from .config import Refused
from .work import git, host

VERDICTS = {"comment": "comment only", "changes": "request changes", "approve": "approve"}
SEVERITIES = ("critical", "high", "medium", "low")


def offers(card) -> bool:
    return card["options"]["kind"] == "review" and bool(card["options"].get("review_pr"))


def waiting(card) -> bool:
    """Whether there are comments for the person to choose from now."""
    return offers(card) and card["state"] == "result_ready" and _path(card).exists()


def _path(card):
    return config.card_dir(card["id"]) / "comments.json"


def read(card) -> dict | None:
    """The drafted comments, with a fingerprint of the file. None for a card that has none to offer."""
    if not offers(card) or not _path(card).exists():
        return None
    raw = _path(card).read_bytes()
    try:
        data = json.loads(raw)
        return {"verdict": data.get("verdict", "comment"), "because": str(data.get("because") or ""),
                "comments": [dict(c) for c in data["comments"]], "ref": hashlib.sha256(raw).hexdigest()}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused('comments.json must be {"verdict": ..., "because": ..., "comments": [...]}. See "A review card" in the card skill.') from None


def check(card) -> dict:
    """The session hands over: every comment is whole, and each line is there. Returns what to keep with the hand-over:
    the commit that was read, and which comments sit on a line of the change."""
    data = read(card)
    if data is None:
        raise Refused(f"Write comments.json in {config.card_dir(card['id'])}: the comments to offer for the pull request, or an empty "
                      'list. See "A review card" in the card skill.')
    if data["verdict"] not in VERDICTS:
        raise Refused(f"The verdict in comments.json is one of {', '.join(VERDICTS)}.")
    shown, seen, inline = _shown(card), set(), []
    for c in data["comments"]:
        name = c.get("id")
        if not re.fullmatch(r"[\w.-]+", str(name or "")) or name in seen:
            raise Refused(f"Each comment in comments.json needs an id of its own, such as F1 (found: {name}).")
        seen.add(name)
        if c.get("severity") not in SEVERITIES or not str(c.get("text") or "").strip():
            raise Refused(f"{name} in comments.json needs a severity ({', '.join(SEVERITIES)}) and the text to post.")
        if c.get("line") and not (isinstance(c["line"], int) and c.get("file")):
            raise Refused(f"{name} in comments.json: line is a number, and needs its file.")
        if c.get("file"):
            if not git(card["worktree"], "ls-tree", "--name-only", "HEAD", "--", c["file"], ok=False):
                raise Refused(f"{name} in comments.json names {c['file']}, which is not in the pull request's version of the repo.")
            if any(first <= (c.get("line") or 0) <= last for first, last in shown.get(c["file"], [])):
                inline.append(name)
    return {"head": git(card["worktree"], "rev-parse", "HEAD"), "inline": inline}


def _shown(card) -> dict:
    """The lines the code host shows for each changed file, where a comment can sit: {path: [(first, last)]}."""
    out, path, old, new = {}, None, 0, 0
    raw = subprocess.run(["git", "-C", card["worktree"], "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-prefix",
                          f"origin/{card['base']}...HEAD"], capture_output=True, timeout=180)
    if raw.returncode:
        raise Refused(f"git diff failed: {raw.stderr.decode(errors='replace').strip()[-300:]}")
    for line in raw.stdout.decode(errors="replace").split("\n"):
        if old > 0 or new > 0:  # inside a hunk, where a line of code can look like a header
            old -= line[:1] in (" ", "-", "")
            new -= line[:1] in (" ", "+", "")
        elif line.startswith("+++ "):
            path = line[4:].rstrip("\t\r")
        elif m := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, first, new = int(m[1] or 1), int(m[2]), int(m[3] or 1)
            out.setdefault(path, []).append((first, first + new - 1))
    return out


def _handed(events) -> dict:
    return next((e["data"] for e in reversed(events) if e["kind"] == "state" and e["data"].get("to") == "result_ready"), {})


def _key(c) -> str:
    """One drafted comment. An edit on the page keeps it; a new draft by the session is another one."""
    return f"{c['id']}:{hashlib.sha256(c['text'].encode()).hexdigest()[:12]}"


def look(card, events=None) -> dict | None:
    """What the result page shows. The serious ones are ticked to start with; the verdict never is."""
    data = read(card)
    if data is None:
        return None
    events = events if events is not None else store.events(card["id"])
    if any(not isinstance(c.get("text"), str) or c.get("severity") not in SEVERITIES or not c.get("id") for c in data["comments"]):
        raise Refused("comments.json changed after it was handed over, and is not whole. Send the review back.")
    inline, posted = _handed(events).get("inline"), {e["data"]["key"]: e["data"] for e in events if e["kind"] == "posted" and e["data"].get("key")}
    last = next((e["data"].get("choice") for e in reversed(events) if e["kind"] == "approved" and e["data"].get("choice")), None) or {}
    chosen = {k["id"]: k["text"] for k in last.get("kept", [])} if last.get("ref") == data["ref"] else None
    for c in data["comments"]:
        c["posted"] = posted.get(_key(c), {}).get("words")
        c["inline"] = bool(c.get("file")) and (c["id"] in inline if inline is not None else bool(c.get("line")))
        c["keep"] = c["id"] in chosen if chosen is not None else c["severity"] != "low"
        c["now"] = c["posted"] or (chosen or {}).get(c["id"]) or c["text"]
    return {**data, "number": card["options"]["review_pr"], "chosen": last.get("verdict") if chosen is not None else None}


def target(card) -> dict:
    """The pull request as it is this minute, and whether it changed since it was read."""
    now, was = host(card).look(int(card["options"]["review_pr"])), _handed(store.events(card["id"])).get("head") or ""
    head = now["head"] or ""
    return {"state": now["state"], "head": head, "moved": bool(was and head and not was.startswith(head) and not head.startswith(was))}


def _tried(card_id) -> set:
    """The verdicts a press tried to give."""
    return {e["data"]["verdict"] for e in store.events(card_id, "posting") if e["data"].get("verdict")}


def _settle(card, number):
    """A comment whose press never heard back: see whether it got there, so it is neither posted twice nor called missing."""
    events = store.events(card["id"], "posting", "posted")
    sure = {e["data"].get("key") for e in events if e["kind"] == "posted"}
    for e in events:
        key = e["data"].get("key")
        if e["kind"] == "posting" and key and key not in sure and host(card).has(number, *e["data"]["sent"]):
            store.note(card["id"], "shipyard", "posted", f"{e['text']}, from an earlier press", key=key, words=e["data"]["words"])
            sure.add(key)


def post(card_id, kept, verdict, ref, seen=None, said=""):
    """The person's press. `kept` is [{id, text}] as they left them, `seen` the newer commit they were told about."""
    from . import parts, publish
    card = store.get(card_id)
    if card["state"] != "result_ready":
        raise Refused(f"{card_id} has no review waiting (it is at {card['state']}).")
    number = int(card["options"]["review_pr"] or 0)
    _settle(card, number)
    data = look(card)
    if data is None or data["ref"] != ref:
        raise Refused("The drafted comments changed since you opened this page. Read them again, then post.")
    if parts.notes(card_id, "result"):
        raise Refused("You left notes on this result. Send it back with them, or remove them, then post.")
    drafted = {c["id"]: c for c in data["comments"]}
    kept = [{"id": k.get("id"), "text": str(k.get("text") or "").strip()} for k in kept]
    if verdict not in VERDICTS or any(k["id"] not in drafted or not k["text"] for k in kept):
        raise Refused("Each comment you keep needs its words, and the verdict is one of: " + ", ".join(VERDICTS.values()) + ".")
    todo = [(drafted[k["id"]], k["text"]) for k in kept if not drafted[k["id"]]["posted"]]
    if todo or verdict != "comment":
        there = target(card)
        if there["state"] != "open":
            raise Refused(f"Pull request #{number} is {there['state']}, so nothing was posted. To finish the card, untick every comment and "
                          "choose comment only.")
        if there["moved"] and seen != there["head"]:
            raise Refused(f"Pull request #{number} has new commits since this review, and nothing was posted. Press again to read what that means.")
    publish.by_person("post a review")
    store.note(card_id, "person", "approved", said, what="result", ref=ref, by=publish.approved_from.get(),
               choice={"ref": ref, "verdict": verdict, "kept": kept})
    place = host(card)

    def one(c, text):
        where = f"{c['file']}:{c['line']}" if c.get("line") else c.get("file")
        said = [text if c["inline"] or not where else f"`{where}`\n\n{text}", *((c["file"], c.get("line")) if c["inline"] else ())]
        store.note(card_id, "shipyard", "posting", c["id"], key=_key(c), words=text, sent=said)  # in case the answer gets lost
        place.comment(number, *said)
        store.note(card_id, "shipyard", "posted", f"{c['id']} on {where or 'the pull request'}", key=_key(c), words=text)

    def judge():
        store.note(card_id, "shipyard", "posting", VERDICTS[verdict], verdict=verdict)
        place.judge(number, verdict)
        store.note(card_id, "shipyard", "posted", VERDICTS[verdict], verdict=verdict)
    steps = [(f"post {c['id']}", lambda c=c, text=text: one(c, text)) for c, text in todo]
    if verdict != "comment":
        steps.append((VERDICTS[verdict], judge))
    elif (mine := _tried(card_id)) and (stands := place.stands(number)) in mine:
        raise Refused(f"Your earlier press did {VERDICTS[stands]} on #{number}, and that still stands there. Pick it here too, or take it back on the code "
                      "host first.")
    for name, step in steps:
        try:
            step()
        except Refused as error:
            store.note(card_id, "shipyard", "step_failed", f"{name}: {error}")
            store.update(card_id, needs=f"It stopped at \"{name}\": {error} Open the result and post again: what is there already is not posted twice.")
            raise
    many = len([c for c in look(card)["comments"] if c["posted"]])
    words = [f"posted {many} comment{'' if many == 1 else 's'} on pull request #{number}"] if many else []
    words += [{"changes": f"asked for changes on #{number}", "approve": f"approved #{number}"}[verdict]] if verdict != "comment" else []
    return store.move(card_id, "done", "person", " and ".join(words) or "nothing posted")
