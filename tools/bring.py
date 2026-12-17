#!/usr/bin/env python3
"""Copy cards from the first Shipyard's board: python3 tools/bring.py c-123 [c-124 ...] [--go], or --list

--list shows every open card there and whether it can come.

Says what it would do; --go does it. Reads the old board and never writes to it. Nothing is
started. A card lands in the inbox, in Planning when its old plan was waiting for approval, in
Review when its result and pull request were, or in Shipping when its pull request is open. Running this again skips whatever is already here. Mark the old card yourself afterwards.
"""

import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, store, watch, work  # noqa: E402

COMES = ("inbox", "planning", "review", "shipping")
REVIEW = ("This is a review of pull request #{pr} in {repo} ({url}), by {author}, from `{branch}` into `{base}`. "
          "Read it and judge it. Change no code, push nothing, and write nothing on the pull request. Hand over the "
          "findings as result.md with `submit <id> result --no-code`, worst first, each with file and line.")


def plan_in_new_form(text):
    """The old plan's own words. Only its special blocks are rewritten as ones this app draws."""
    text = re.sub(r"\A---\n.*?\n---\n+", "", text, flags=re.S)

    def decision(match):
        out, why, because = [f"```decision {match.group(1)}"], "", ""
        for line in match.group(2).splitlines():
            key, _, words = line.strip().partition(": ")
            if key.startswith("option "):
                out.append(f"{key}: {words.replace('|', '/')}")
            elif key in ("gets", "cost"):
                out[-1] += f" | {words.replace('|', '/')}"
            elif key == "rec":
                out.append(f"pick: {words}")
            elif key == "why":
                why = words
            elif key == "because":
                because = words
            else:
                out.append(line.strip())
        return "\n".join([*out, f"because: {because} {why}".strip(), "```"])

    def steps(match):
        rows = [re.sub(r"^\[(\w+)\]\s*", lambda m: f"- [{'x' if m.group(1) == 'done' else ' '}] ", r).replace(" | ", ": ", 1)
                for r in match.group(1).splitlines()]
        return "\n".join(rows)

    text = re.sub(r"^```decision (\S+)\n(.*?)^```", decision, text, flags=re.M | re.S)
    text = re.sub(r"^```steps[^\n]*\n(.*?)^```", steps, text, flags=re.M | re.S)
    text = re.sub(r"^```board\n(\S+)\n```", r"*(Drawing \1 is on the old Dashboard.)*", text, flags=re.M)
    return re.sub(r"^```batch[^\n]*\n(.*?)^```", lambda m: "\n".join(f"- {r}" for r in m.group(1).splitlines()), text,
                  flags=re.M | re.S)


def result_in_new_form(text):
    """The same for the old outcome page. The pull request's text keeps its own section."""
    def body(match):
        return "## Pull request\n\n" + re.sub(r"^## ", "### ", match.group(1), flags=re.M).strip() + "\n"
    text = plan_in_new_form(text)
    text = re.sub(r"^## PR body\n+````[^\n]*\n(.*?)^````\s*", body, text, flags=re.M | re.S)
    return text.replace("](assets/", "](evidence/old/")


def open_cards():
    con = sqlite3.connect(f"file:{_board()}?mode=ro", uri=True, timeout=10)
    try:
        return con.execute("SELECT id, space, stage, title, options, repo FROM cards WHERE stage<>'done' ORDER BY rowid").fetchall()
    finally:
        con.close()


def _board():
    if not (where := config.load().get("old_board")):
        sys.exit('Say where the old board is: old_board = "~/shipyard/state/board.db" at the top of config.toml.')
    return Path(where).expanduser()


def show():
    spaces, here = config.load().get("spaces", {}), {c["old_id"]: c["id"] for c in store.cards() if c["old_id"]}
    for old_id, space, stage, title, options, repo in open_cards():
        named = [r.strip() for r in (repo or "").split(",") if r.strip()]
        if json.loads(options or "{}").get("archived"):
            continue
        why = (f"already here as {here[old_id]}" if old_id in here else f"finish it there: it is at {stage}" if stage not in COMES
               else f"set up the space {space} first" if space not in spaces
               else f"set up the repo {' or '.join(named)} first, under that name" if named and not set(named) & set(spaces[space].get("repos", {}))
               else "can come")
        print(f"{old_id}\t{space}\t{stage}\t{why}\t{title[:70]}")


def read(old_ids):
    board = _board()
    con = sqlite3.connect(f"file:{board}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    for old_id in old_ids:
        row = con.execute("SELECT * FROM cards WHERE id=?", (old_id,)).fetchone()
        if row is None:
            sys.exit(f"The old board has no {old_id}.")
        old = {**dict(row), "options": json.loads(row["options"])}
        old["events"] = [dict(e) for e in con.execute("SELECT * FROM events WHERE card=? ORDER BY id", (old_id,))]
        old["folder"] = board.parent / "cards" / old_id
        yield old
    con.close()


def translate(old):
    """What the card will be here: the fields for store.create, and what does not carry over."""
    o, notes = old["options"], []
    known = config.space(old["space"]).get("repos", {})
    named = [r.strip() for r in (old["repo"] or "").split(",") if r.strip()]
    repo = next((r for r in named if r in known), None)
    if named and not repo:
        notes.append(f"The old card names the repo {', '.join(named)}, which is not set up in 2.0 yet.")
    elif len(named) > 1:
        notes.append(f"The old card names {' and '.join(named)}. A card here has one repo, so this one is {repo}; "
                     "if the other also needs a change, say so in the plan.")
    if old["after"]:
        notes.append(f"The old card waits for {old['after']} to finish first. Check that before starting.")
    tracker = str(o.get("tracker_mode") or "")
    options = {"autonomy": old["autonomy"], "kind": o.get("kind") or config.defaults()["kind"],
               "story": o.get("tracker_ref") or ("none" if tracker == "none" else "create"), "guidance": ""}
    for here, there in (("unit_tests", "include_tests"), ("design_doc",) * 2, ("rich_story",) * 2, ("test_doc",) * 2):
        if isinstance(o.get(there), bool):
            options[here] = o[there]
    base = o.get("base")
    if o.get("kind") == "review":
        pr = o.get("review_pr") or {}
        notes.append(REVIEW.format(pr=o.get("pr"), repo=repo, url=pr.get("url"), author=pr.get("author"),
                                   branch=o.get("branch"), base=base))
        closed = o.get("review_closed")
        if closed:
            notes.append(f"The pull request was already {closed} when this card was moved.")
        else:
            base = o.get("branch")  # the worktree starts from the code under review
        options |= {"autonomy": "attended", "story": "none", "unit_tests": False, "screenshots": False,
                    "design_doc": False, "rich_story": False}
    options["guidance"] = "\n\n".join(filter(None, [o.get("guidance"), *notes]))
    return {"space": old["space"], "title": old["title"], "ask": old["brief"], "repo": repo, "options": options,
            "model": old["model"], "base": base if repo else None, "old_id": old["id"], "actor": "import"}, notes


def _pull(old, fields):
    """An old card's open pull request as it is now, and the commit in its worktree. Refuses one that cannot come as it stands."""
    tree = old["options"].get("worktree")
    if not fields["repo"]:
        sys.exit(f"{old['id']}: its repo {old['repo'] or ''} is not set up here under that name. Nothing was made.")
    if not tree or not Path(tree).exists():
        sys.exit(f"{old['id']}: its worktree is gone, so finish it in the old app. Nothing was made.")
    look = work.host({"space": fields["space"], "repo": fields["repo"]}).look(old["options"]["pr"])
    head = work.git(tree, "rev-parse", "HEAD")
    if look["state"] != "open" or look["head"][:10] != head[:10]:
        sys.exit(f"{old['id']}: its pull request is {look['state']} at {look['head'][:10]}, and the worktree is at {head[:10]}. "
                 "Nothing was made.")
    return look, head


def bring(old):
    fields, _ = translate(old)
    pull = _pull(old, fields) if old["stage"] in ("review", "shipping") and (old["folder"] / "plan.md").exists() else None
    card_id = store.create(**fields)["id"]
    folder = config.card_dir(card_id)
    kept = folder / "evidence" / "old"
    kept.mkdir(parents=True, exist_ok=True)
    lines = [f"- {e['at'][:16]} {e['actor']}, {e['kind']}: {(e['text'] or '').strip()}" for e in old["events"]
             if e["kind"] != "hook" and (e["text"] or "").strip()]
    (kept / "history.md").write_text(f"# {old['id']} on the old board\n\nIt was at {old['stage']}.\n\n" + "\n".join(lines) + "\n")
    for source in [old["folder"], *([old["folder"].parent / old["parent"]] if old["parent"] else [])]:
        for path in [*source.glob("*.md"), *source.glob("review-*.json"), *source.glob("assets/*.log")]:
            prefix = "" if source == old["folder"] else f"{old['parent']}-"
            shutil.copy(path, kept / f"{prefix}{path.name}")
    story = re.search(r"(\d+)", str(old["options"].get("tracker_ref") or ""))
    if story:
        store.update(card_id, story=f"sc-{story.group(1)}")
    plan, gate = old["folder"] / "plan.md", {"planning": "plan_ready", "review": "result_ready", "shipping": "shipping"}.get(old["stage"])
    if gate and plan.exists():
        tree = old["options"].get("worktree")
        store.update(card_id, branch=old["options"].get("branch"), worktree=tree if tree and Path(tree).exists() else None)
        (folder / "plan.md").write_text(plan_in_new_form(plan.read_text()))
        handed = {"plan": store.plan_hash(card_id)}
        if gate != "plan_ready":
            (folder / "result.md").write_text(result_in_new_form((old["folder"] / "context.md").read_text()))
            number, (look, head) = old["options"]["pr"], pull
            handed = {"head": head}
            if gate == "shipping":
                # Ship rewrites the description from this section, so it starts as what is there now.
                text = re.sub(r"^## Pull request\s*\n.*?(?=^## |\Z)", "", (folder / "result.md").read_text(), flags=re.M | re.S)
                body = re.sub(r"^## ", "### ", look["body"], flags=re.M).strip()
                (folder / "result.md").write_text(f"{text.rstrip()}\n\n## Pull request\n\n{body}\n")
                store.note(card_id, "import", "story", "moved to review")  # the old app did; never move it back
            # What is already on the pull request is not news.
            store.update(card_id, pr={"number": number, "url": old["output_ref"], "seen": watch.news({}, look)[1],
                                      "pushed": handed["head"]})
            print(f"\t\tpull request #{number}: {len(look['comments'])} comments, checks {look['ci']['state']}")
        # Straight to its gate in one step, so the loop never sees a card it should start.
        with store.db() as con:
            con.execute("UPDATE cards SET state=? WHERE id=?", (gate, card_id))
            store._event(con, card_id, "import", "state", f"brought from {old['id']} as it stood",
                         {"from": "inbox", "to": gate, **handed})
        # Read by the session together with the first thing the person says.
        store.note(card_id, "import", "message", f"Use the shipyard:card skill to work card {card_id}. Your brief is "
                   f"{folder / 'brief.md'}. The plan and any result came from the old app, where another session wrote them: {kept} has "
                   "its notes, history and original plan. Where it names kb commands or the old board, use this app's way.")
    work.write_brief(card_id)
    store.note(card_id, "import", "note", f"Brought from {old['id']}, which was at {old['stage']}. Its history and files "
                                          "are in evidence/old.")
    return card_id


if __name__ == "__main__":
    if sys.argv[1:] == ["--list"]:
        sys.exit(show())
    go, ids = "--go" in sys.argv, [a for a in sys.argv[1:] if a != "--go"]
    here = {c["old_id"]: c["id"] for c in store.cards() if c["old_id"]}
    for old in read(ids):
        fields, notes = translate(old)
        if old["id"] in here:
            print(f"{old['id']}\t{here[old['id']]}\talready here")
        elif old["stage"] not in COMES:
            print(f"{old['id']}\t-\tnot brought: it is at {old['stage']}")
        else:
            new = bring(old) if go else "(new)"
            print(f"{old['id']}\t{new}\t{fields['repo'] or 'no repo'}\t{fields['options']['kind']}\t{old['title'][:70]}")
            for n in notes:
                print(f"\t\t{n[:150]}")
