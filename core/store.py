"""The card record: one row per card with ONE state, and an append-only event log.

`state` says where the card is. `needs` says, in words, why it is waiting on a person when
the state alone does not (a question, a failure, replies ready to send). Nothing else
records progress, so nothing can disagree with it.
"""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config
from .config import Refused

# state -> the Dashboard column it is shown in
STATES = {
    "inbox": "Inbox", "assigned": "Assigned", "planning": "Planning", "plan_ready": "Planning",
    "building": "Building", "result_ready": "Review", "shipping": "Shipping", "done": "Done",
}
MOVES = {
    "inbox": {"assigned", "done"},
    "assigned": {"planning", "inbox", "done"},
    "planning": {"plan_ready", "building", "done"},
    "plan_ready": {"building", "planning", "done"},
    "building": {"result_ready", "done"},
    "result_ready": {"building", "shipping", "done"},
    "shipping": {"done"},
    "done": set(),
}
WORKING = ("planning", "building")
AT_WORK = (*WORKING, "plan_ready")  # a session has it, and the result is not there yet
KINDS = ("bug", "feature", "chore", "research", "review")
NO_CODE = ("research", "review")  # these end with findings, never with a pull request
OPS = "ops"  # a small run already done, kept as a record. Only log_run makes one
PERSONAL = "personal"  # the space whose cards are the person's own tasks
JSON_FIELDS = ("options", "pr", "more")
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
  n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, space TEXT NOT NULL, repo TEXT,
  title TEXT NOT NULL, ask TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'inbox', needs TEXT,
  options TEXT NOT NULL DEFAULT '{}', model TEXT, base TEXT, branch TEXT, worktree TEXT,
  story TEXT, session TEXT, pr TEXT NOT NULL DEFAULT '{}', old_id TEXT, app TEXT,
  created TEXT NOT NULL, updated TEXT NOT NULL, more TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, card TEXT NOT NULL, at TEXT NOT NULL, actor TEXT NOT NULL,
  kind TEXT NOT NULL, text TEXT, data TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS events_card ON events(card, id);
"""
FIELDS = {"title", "ask", "space", "repo", "needs", "options", "model", "base", "branch", "worktree",
          "story", "session", "pr", "app", "more"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    config.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DATA / "shipyard.db", timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        there = [r["name"] for r in con.execute("PRAGMA table_info(cards)")]
        for name, kind in (("app", "TEXT"),  # the session's link in the Claude app
                           ("more", "TEXT NOT NULL DEFAULT '[]'")):  # its repos after the first, see `each`
            if name not in there:
                con.execute(f"ALTER TABLE cards ADD COLUMN {name} {kind}")
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def _card(row) -> dict:
    card = dict(row)
    for field in JSON_FIELDS:
        card[field] = json.loads(card[field])
    return card


def _event(con, card_id, actor, kind, text="", data=None):
    con.execute("INSERT INTO events(card, at, actor, kind, text, data) VALUES (?,?,?,?,?,?)",
                (card_id, now(), actor, kind, text, json.dumps(data or {})))
    con.execute("UPDATE cards SET updated=? WHERE id=?", (now(), card_id))


def _get(con, card_id) -> dict:
    row = con.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
    if row is None:
        raise Refused(f"There is no card {card_id}.")
    return _card(row)


def type_of(card) -> str:
    """What the board sorts cards by. Worked out, never stored, so it cannot disagree with the card."""
    if card["options"].get("kind") == OPS:
        return "ops"
    if card["space"] == PERSONAL:
        return "personal"
    return "research" if card["options"].get("kind") == "research" else "work"


def check_options(options):
    unknown = set(options) - set(config.defaults()) - {"stack_base"}  # that one is Shipyard's own
    if unknown:
        raise Refused(f"Unknown option: {', '.join(sorted(unknown))}. "
                      f"Known: {', '.join(config.defaults())}.")
    if options["autonomy"] not in ("attended", "autonomous"):
        raise Refused("autonomy is attended or autonomous.")
    if options["kind"] not in KINDS:
        raise Refused(f"kind is one of {', '.join(KINDS)}.")


def further(space, repo, others, kind) -> list[dict]:
    """The card's repos after its first, from (repo, base) pairs. An empty base is that repo's usual one."""
    out = [{"repo": key, "base": base or usual, "branch": None, "worktree": None, "pr": {}}
           for key, base, usual in ((key, base, config.repo(space, key).get("base", "main")) for key, base in others)]
    names = [repo, *(m["repo"] for m in out)]
    if out and not repo:
        raise Refused("Name the first repo too.")
    if len(set(names)) < len(names):
        raise Refused("The same repo is named twice.")
    if out and kind == "review":
        raise Refused("A review card is for one pull request, so it has one repo. File one card for each.")
    return out


def each(card) -> list[dict]:
    """The card once for each of its repos, with that repo's own base, branch, worktree and pull request in the usual
    fields. What works on one repo takes one of these. Write to it with `put`."""
    card = card.get("whole", card)  # given one of these, it is still all of them
    return [card, *({**card, **m, "at": n, "whole": card} for n, m in enumerate(card["more"], 1))]


def put(one, **fields) -> dict:
    """Change one of `each`: its base, branch, worktree, or what is known of its pull request (`pr`, added to what is there)."""
    with db() as con:
        card, at = _get(con, one["id"]), one.get("at", 0)
        place = card["more"][at - 1] if at else card
        if "pr" in fields:
            fields["pr"] = {**place["pr"], **fields["pr"]}
        if at:
            place.update(fields)
            fields = {"more": card["more"]}
        con.execute(f"UPDATE cards SET {', '.join(f'{k}=?' for k in fields)}, updated=? WHERE id=?",
                    (*(json.dumps(v) if k in JSON_FIELDS else v for k, v in fields.items()), now(), one["id"]))
        return each(_get(con, one["id"]))[at]


def over(one) -> bool:
    """Whether nothing more goes out in this repo: its pull request merged, or the card goes on without it."""
    return bool(one["pr"].get("merged") or one["pr"].get("dropped"))


def names(card) -> str:
    return " + ".join(c["repo"] for c in each(card) if c["repo"])


def named(key, text, own=None) -> list[str]:
    """The cards an option such as `after` names by id. Refuses one that is not there: the card would wait for it for good."""
    ids = re.findall(r"s-\d+", str(text or ""))
    if text and not ids:
        raise Refused(f"{key} names cards by id, such as s-4, not: {text}")
    for one in ids:
        if one == own:
            raise Refused(f"{own} cannot name itself under {key}.")
        get(one)
    return ids


def create(space, title, ask, repo=None, options=None, model=None, base=None, old_id=None,
           actor="duet", others=()) -> dict:
    """File a card in the inbox, with the template's defaults filled in. `others` are its repos after the
    first, as (repo, base) pairs."""
    spec = config.space(space)
    if repo:
        base = base or config.repo(space, repo).get("base", "main")
    merged = {**config.defaults(), **spec.get("defaults", {}), **(options or {})}
    check_options(merged)
    more = further(space, repo, others, merged["kind"])
    for key in ("after", "pair"):
        named(key, merged[key])
    with db() as con:
        cur = con.execute(
            "INSERT INTO cards(space,repo,title,ask,options,model,base,old_id,created,updated,more) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (space, repo, title, ask, json.dumps(merged), model or spec.get("model", "opus"), base,
             old_id, now(), now(), json.dumps(more)))
        card_id = f"s-{cur.lastrowid}"
        con.execute("UPDATE cards SET id=? WHERE n=?", (card_id, cur.lastrowid))
        _event(con, card_id, actor, "filed", title)
        return _get(con, card_id)


def log_run(space, title, ask, ran, result, actor) -> dict:
    """Record a small run that is already over: a card that begins at Done, in one step, so nothing
    ever sees it as work to start."""
    config.space(space)
    if not all(str(text or "").strip() for text in (title, ask, ran, result)):
        raise Refused("A run needs a title, what was asked, what ran and what came back.")
    with db() as con:
        cur = con.execute("INSERT INTO cards(space,title,ask,state,options,created,updated) VALUES (?,?,?,'done',?,?,?)",
                          (space, title, ask, json.dumps({**config.defaults(), "kind": OPS}), now(), now()))
        card_id = f"s-{cur.lastrowid}"
        con.execute("UPDATE cards SET id=? WHERE n=?", (card_id, cur.lastrowid))
        _event(con, card_id, actor, "filed", title)
        _event(con, card_id, actor, "ran", result, {"ran": ran})
        _event(con, card_id, actor, "state", "logged", {"from": "inbox", "to": "done"})
        return _get(con, card_id)


def runs() -> list[dict]:
    """Every logged run, newest first."""
    with db() as con:
        rows = con.execute("SELECT c.id, c.title, c.ask, e.at, e.actor, e.text, e.data FROM events e "
                           "JOIN cards c ON c.id = e.card WHERE e.kind='ran' ORDER BY e.id DESC").fetchall()
    was = config.load().get("person", {}).get("was", [])
    return [{"id": r["id"], "title": r["title"], "ask": r["ask"], "at": r["at"], "by": _by(r["actor"], was),
             "ran": json.loads(r["data"])["ran"], "result": r["text"]} for r in rows]


def get(card_id) -> dict:
    with db() as con:
        return _get(con, card_id)


def cards(*states) -> list[dict]:
    with db() as con:
        rows = [_card(r) for r in con.execute("SELECT * FROM cards ORDER BY n")]
    return [c for c in rows if not states or c["state"] in states]


def ended() -> dict:
    """When each card at Done got there. `updated` will not do: tidying up changes a card days later."""
    with db() as con:  # nothing leaves Done, so its last move is the one that ended it
        return dict(con.execute("SELECT c.id, MAX(e.at) FROM cards c JOIN events e ON e.card = c.id "
                                "WHERE c.state='done' AND e.kind='state' GROUP BY c.id").fetchall())


def _by(actor, was) -> str:
    return "person" if actor in was else actor


def events(card_id, *kinds) -> list[dict]:
    with db() as con:
        rows = con.execute("SELECT * FROM events WHERE card=? ORDER BY id", (card_id,)).fetchall()
    was = config.load().get("person", {}).get("was", [])  # names the person had in records from before
    out = [{**dict(r), "actor": _by(r["actor"], was), "data": json.loads(r["data"])} for r in rows]
    return [e for e in out if not kinds or e["kind"] in kinds]


def note(card_id, actor, kind, text="", **data):
    with db() as con:
        _get(con, card_id)
        _event(con, card_id, actor, kind, text, data)


def update(card_id, **fields) -> dict:
    unknown = set(fields) - FIELDS
    if unknown:
        raise Refused(f"Cannot set {', '.join(unknown)} directly.")
    values = [json.dumps(v) if k in JSON_FIELDS else v for k, v in fields.items()]
    with db() as con:
        _get(con, card_id)
        con.execute(f"UPDATE cards SET {', '.join(f'{k}=?' for k in fields)}, updated=? WHERE id=?",
                    (*values, now(), card_id))
        return _get(con, card_id)


def amend(card_id, options=None, drop=(), states=None, **fields) -> dict:
    """Change some of a card's options, and leave the rest as they are at that moment: two writers never undo each other.
    With `states`, only while the card is at one of them."""
    with db() as con:
        card = _get(con, card_id)
        if states and card["state"] not in states:
            raise Refused(f"{card_id} is at {card['state']} by now, so it was not changed.")
        fields["options"] = {**{k: v for k, v in card["options"].items() if k not in drop}, **(options or {})}
        con.execute(f"UPDATE cards SET {', '.join(f'{k}=?' for k in fields)}, updated=? WHERE id=?",
                    (*(json.dumps(v) if k in JSON_FIELDS else v for k, v in fields.items()), now(), card_id))
        return _get(con, card_id)


def first_title(card) -> str:
    """The title its branch, story and pull request are named after. A later one is only a label."""
    renamed = events(card["id"], "renamed")
    return renamed[0]["data"]["was"] if renamed else card["title"]


def move(card_id, to, actor, why="", expect=None, **data) -> dict:
    """The writer of `state` (with `change`, when an edit sends a card back). Moving to where the card already is does nothing, so any
    step that moves a card is safe to run twice. `to` can be worked out from the card as it is at that moment."""
    with db() as con:
        card = _get(con, card_id)
        here, to = card["state"], to(card) if callable(to) else to
        if here == to:
            return card
        if expect and here != expect:
            raise Refused(f"{card_id} is at {here}, not {expect}, so it was not moved to {to}.")
        if to not in MOVES[here]:
            raise Refused(f"{card_id} cannot go from {here} to {to}.")
        if (here, to) == ("planning", "building") and card["options"]["autonomy"] == "attended":
            raise Refused(f"{card_id} is attended: its plan has to be approved first.")
        if here == "plan_ready" and to == "building" and not _approved(con, card, "plan"):
            raise Refused(f"{card_id}'s current plan has no recorded approval.")
        if here == "result_ready" and to == "shipping" and not _approved(con, card, "result"):
            raise Refused(f"{card_id}'s result has no recorded approval.")
        _put_at(con, card, to, actor, why, data)
        return _get(con, card_id)


def _put_at(con, card, to, actor, why, data):
    con.execute("UPDATE cards SET state=?, needs=NULL WHERE id=?", (to, card["id"]))
    _event(con, card["id"], actor, "state", why, {"from": card["state"], "to": to, **data})


def change(card_id, actor, said, data, back=False, options=None, drop=(), **fields) -> dict:
    """An edit that the session of a started card has to hear of, in one step with its entry in the log. With `back` the card goes
    back to planning and its plan loses its approval, so nobody can approve or build an old plan for something new."""
    with db() as con:
        card = _get(con, card_id)
        if card["state"] not in AT_WORK:
            raise Refused(f"{card_id} is at {card['state']} by now, so it was not changed.")
        fields["options"] = {**{k: v for k, v in card["options"].items() if k not in drop}, **(options or {})}
        con.execute(f"UPDATE cards SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                    (*(json.dumps(v) if k in JSON_FIELDS else v for k, v in fields.items()), card_id))
        if back and card["state"] != "planning":
            _event(con, card_id, actor, "sent_back", said, {"what": "plan"})
            _put_at(con, card, "planning", actor, "the card was changed", {})
        n = con.execute("SELECT COUNT(*) FROM events WHERE card=? AND kind='changed'", (card_id,)).fetchone()[0] + 1
        _event(con, card_id, actor, "changed", said, {**data, "n": n})
        return _get(con, card_id)


def changes(card_id) -> list[dict]:
    """Every such edit, oldest first."""
    return events(card_id, "changed")


def unheard(card_id) -> list[dict]:
    """Those the session has not shown to know of: made since it last handed something over."""
    handed = [e["id"] for e in events(card_id, "state") if e["actor"] == "session"]
    return [e for e in changes(card_id) if e["id"] > max(handed, default=0)]


# --- approvals: tied to exactly what was approved ---

def plan_hash(card_id) -> str:
    path = config.card_dir(card_id) / "plan.md"
    if not path.exists():
        raise Refused(f"{card_id} has no plan yet.")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _approved(con, card, what, ref=None):
    """The newest approval of `what`, when nothing sent the card back since and it is for `ref`
    (the plan's hash, or the commit). A plan is checked against the file as it is now."""
    if what == "plan":
        ref = plan_hash(card["id"])
    rows = con.execute("SELECT * FROM events WHERE card=? AND kind IN ('approved','sent_back') "
                       "ORDER BY id DESC", (card["id"],)).fetchall()
    for row in rows:
        data = json.loads(row["data"])
        if data.get("what") != what:
            continue
        if row["kind"] == "sent_back":
            return None
        return {**dict(row), "data": data} if ref in (None, data.get("ref")) else None
    return None


def approval(card_id, what, ref=None):
    with db() as con:
        return _approved(con, _get(con, card_id), what, ref)
