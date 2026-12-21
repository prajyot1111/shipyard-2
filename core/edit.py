"""Changing a card after it was filed. The Dashboard and `shipyard set` both come through here, so both refuse the same things.

Before a card starts, every field can change, its space too. Afterwards only its title and its session's short name can, as
labels. Until its plan is approved the request can change too: the plan then starts over from the new words. And while it plans
the person can say whether the plan waits for them. A start and an edit take the same lock, and
what is slow (asking a repo or Claude Code whether a name exists) is done before taking it. A start that failed halfway has
left a story, branch or worktree behind: what those were made from stays as it is.
"""

import hashlib
import json
import os
import re
import subprocess

from . import config, flow, publish, session, store, work
from .config import Refused

EARLY = ("inbox", "assigned")
TEXTS = ("title", "ask", "space", "model", "branch")
EXTRAS = ("unit_tests", "screenshots", "design_doc", "rich_story", "test_doc")
KEEP_NAMES = "Only the label changed. The branch, story and pull request keep their old names."


def fields(card) -> dict:
    """Everything about a card that an edit can change, one value each. A base is the real one, also while the card is stacked."""
    real = work.stacked(card)
    return {**{k: card[k] or "" for k in TEXTS},
            "repos": [{"repo": one["repo"], "base": real.get(one["repo"], one["base"])} for one in store.each(card) if one["repo"]],
            **config.defaults(), **{k: v for k, v in card["options"].items() if k != "stack_base"}}


def _made(card) -> dict:
    """What a start that failed halfway already made a worktree in."""
    return {one["repo"]: one for one in store.each(card) if one["worktree"]}


def _named_after(card) -> bool:
    """Whether something outside Shipyard has a name made from this card's title."""
    return card["state"] not in EARLY or bool(_made(card)) or any(e["text"].startswith("Created") for e in store.events(card["id"], "story"))


def _seen(card) -> str:
    return hashlib.sha256(json.dumps([fields(card), card["story"], sorted(_made(card))], sort_keys=True).encode()).hexdigest()


def starting(card) -> bool:
    return card["state"] in EARLY and session.held(config.card_dir(card["id"]) / "start.lock")


def look(card_id, space=None) -> dict:
    """What the form shows: the card's fields, or what they would become in another space, with a line for each that did not fit."""
    card = store.get(card_id)
    now, notes = _fit(card, space) if space and space != card["space"] else (fields(card), {})
    return {"fields": now, "notes": list(notes.values()), "made": sorted(_made(card)), "story": card["story"], "seen": _seen(card),
            "starting": starting(card), "started": card["state"] not in EARLY}


# --- what exists ---

def _branch_there(space, repo, base) -> bool:
    done = subprocess.run(["git", "-C", config.repo(space, repo)["path"], "ls-remote", "--exit-code", "origin", f"refs/heads/{base}"],
                          capture_output=True, text=True, timeout=60)
    if done.returncode not in (0, 2):  # 2: it answered, and has no such branch
        raise Refused(f"The branches of {repo} could not be read, so {base} was not checked: {done.stderr.strip()[-200:]}")
    return done.returncode == 0


def _cards_there(card, key, text) -> None:
    named = re.findall(r"s-\d+", text)
    if text and not named:
        raise Refused(f"{key} names cards by id, such as s-4, not: {text}")
    for other in named:
        if other == card["id"]:
            raise Refused(f"{card['id']} cannot name itself under {key}.")
        store.get(other)


# --- another space ---

def _fit(card, space) -> tuple[dict, dict]:
    """The card's fields as they would be in another space, and what was changed to fit, by field. A choice that was only the old
    space's default becomes the new one's. Whatever belongs to the old space goes, with a line that says so."""
    if made := _made(card):
        raise Refused(f"{card['id']} has a worktree in {' and '.join(made)} already, so it stays in {card['space']}. "
                      "Close it and file it again for another space.")
    old, new, out, notes = config.space(card["space"]), config.space(space), fields(card), {}
    was, now = ({**config.defaults(), **spec.get("defaults", {})} for spec in (old, new))
    out["space"] = space
    if out["model"] == old.get("model", "opus") != new.get("model", "opus"):
        out["model"] = new.get("model", "opus")
        notes["model"] = f"The model is now {out['model']}, the usual one in {space}."
    if follows := [k for k in EXTRAS if out[k] == was[k] != now[k]]:
        out |= {k: now[k] for k in follows}
        notes["extras"] = f"What the result includes now follows {space}'s defaults."
    if out["autonomy"] != "attended" and was["autonomy"] != "attended" and now["autonomy"] == "attended":
        out["autonomy"] = "attended"  # never the other way: a move must not take the person's approval away
        notes["autonomy"] = f"The plan now waits for approval, as is usual in {space}."
    kept, lost, said = [], [], []
    for one in out["repos"]:
        repo, base, theirs = one["repo"], one["base"], new.get("repos", {}).get(one["repo"])
        if not theirs:
            lost.append(repo)
            continue
        usual = theirs.get("base", "main")
        if base == old["repos"][repo].get("base", "main"):
            base = usual
        elif not _branch_there(space, repo, base):
            said.append(f"{repo} has no branch {base} in {space}, so it goes into {usual}.")
            base = usual
        if config.repo(card["space"], repo)["path"] != config.repo(space, repo)["path"]:
            said.append(f"{repo} is another folder in {space}: check it is the one you mean.")
        kept.append({"repo": repo, "base": base})
    if lost:
        said.insert(0, f"{' and '.join(lost)} {'is' if len(lost) == 1 else 'are'} not in {space}, so {'it was' if len(lost) == 1 else 'they were'} taken off."
                    + ("" if kept or not new.get("repos") else " Pick a repo there."))
    out["repos"] = kept
    if said:
        notes["repos"] = " ".join(said)
    if out["review_pr"] and lost:
        notes["review_pr"] = f"Pull request #{out['review_pr']} belongs to {lost[0]}, so its number was cleared."
        out["review_pr"] = ""
    if out["branch"] and not kept:
        out["branch"] = ""
    if old.get("story") != new.get("story"):
        said, chosen = [], out["story"] not in ("create", "none")
        if card["story"]:
            said.append(f"{card['story']} is in {card['space']}'s story tracker, so it was taken off the card. It stays there: close it if nobody needs it.")
        elif chosen:
            said.append(f"Story {out['story']} is in {card['space']}'s story tracker, so it was cleared.")
        if chosen or out["story"] == was["story"]:
            out["story"] = now["story"]
        if not new.get("story") and old.get("story") and out["story"] == "create":
            said.append(f"{space} has no story tracker, so no story is made.")
        if said:
            notes["story"] = " ".join(said)
    if out["stack"]:
        below = work.before(card)
        if not below or not {r["repo"] for r in kept} & {p["repo"] for p in store.each(store.get(below[0]))}:
            out["stack"] = False
            notes["stack"] = "It no longer builds on another card's branch: they share no repo now."
    return out, notes


# --- one edit ---

def _typed(given) -> dict:
    """What was sent, each value in its own type. From the command line everything is text."""
    known, out = config.defaults(), {}
    for key, said in given.items():
        if key == "repos":
            out[key] = [{"repo": str(r.get("repo") or ""), "base": str(r.get("base") or "").strip()} for r in said or [] if isinstance(r, dict)]
        elif isinstance(known.get(key), bool):
            out[key] = said if isinstance(said, bool) else {"true": True, "false": False}.get(str(said).strip().lower())
            if out[key] is None:
                raise Refused(f"{key} is true or false.")
        elif key in known or key in (*TEXTS, "base"):
            out[key] = str(said).strip() if key != "title" else " ".join(str(said).split())
        else:
            raise Refused(f"There is no field {key}.")
    for key in ("title", "ask"):
        if key in out and not out[key]:
            raise Refused(f"A card needs {'a title' if key == 'title' else 'words that say what is asked'}.")
    return out


def change(card_id, given, actor, seen=None) -> list[str]:
    """Make one edit, whole or not at all. Returns what the person should know about it. `seen` is what `look` gave: an edit from
    a form that has gone stale is refused."""
    if os.environ.get("SHIPYARD_CARD"):
        raise Refused("A card's session cannot edit cards. If something should change, say so: shipyard note <id> \"...\"")
    card, given = store.get(card_id), _typed(given)
    if card["state"] not in EARLY:
        return _after_start(card, given, actor)
    if seen and seen != _seen(card):
        raise Refused(f"{card_id} changed since you opened it. Copy what you typed, close this and open it again.")
    now, notes = fields(card), {}
    new = dict(now)
    if given.get("space", now["space"]) != now["space"]:
        new, notes = _fit(card, given["space"])
    base = given.pop("base", None)
    new |= given
    if base is not None:
        if not new["repos"]:
            raise Refused(f"{card_id} names no repo, so it has no base. Set both: repo=<key>:<base>")
        new["repos"] = [{**new["repos"][0], "base": base}, *new["repos"][1:]]
    new["repos"] = [{"repo": r["repo"], "base": r["base"] or config.repo(new["space"], r["repo"]).get("base", "main")} for r in new["repos"]]
    changed = [k for k in new if new[k] != now[k]]
    if not changed:
        return ["Nothing changed."]
    _check(card, now, new, changed)
    only_one = session.take(config.card_dir(card_id) / "start.lock", patience=1)
    if only_one is None:
        raise Refused(f"{card_id} is starting right now, so it was not changed. Look again in a minute.")
    try:
        if _seen(store.get(card_id)) != _seen(card):
            raise Refused(f"{card_id} changed while this was being checked. Open it again.")
        said = [text for key, text in notes.items() if key not in given]
        return said + _write(card, now, new, changed, actor)
    finally:
        only_one.close()


def _check(card, now, new, changed):
    """Refuse what cannot work, naming the next step. Asks only about what changed, so a title can be fixed offline."""
    space, made, first = new["space"], _made(card), next((r["repo"] for r in now["repos"]), None)
    want = {r["repo"]: r["base"] for r in new["repos"]}
    if lost := [r["repo"] for r in now["repos"] if r["repo"] in made and want.get(r["repo"]) != r["base"]]:
        raise Refused(f"{card['id']} has a worktree in {' and '.join(lost)} already. Keep {'it' if len(lost) == 1 else 'them'} with the same base, or "
                      "close the card and file it again.")
    if made:
        stuck = [k for k in changed if k == "branch" and first in made or k == "review_pr" or k in ("stack", "after") and card["options"].get("stack_base")]
        if stuck or "review" in (now["kind"], new["kind"]) and "kind" in changed:
            raise Refused(f"{card['id']} has a worktree already, made with its old {' and '.join(stuck) or 'kind'}. Leave that, or close the card and file it again.")
    if card["story"] and "story" in changed and "space" not in changed:
        raise Refused(f"{card['id']} has the story {card['story']} already.")
    store.check_options({k: v for k, v in new.items() if k not in (*TEXTS, "repos")})
    if new["repos"]:
        store.further(space, new["repos"][0]["repo"], [(r["repo"], r["base"]) for r in new["repos"][1:]], new["kind"])
    if "repos" in changed or "space" in changed:
        same = {(now["space"], r["repo"], r["base"]) for r in now["repos"]}
        for repo, base in want.items():
            if (space, repo, base) not in same and not _branch_there(space, repo, base):
                raise Refused(f"{repo} has no branch {base}. Its usual one is {config.repo(space, repo).get('base', 'main')}.")
    if new["branch"] and {"branch", "repos", "space"} & set(changed):
        if not new["repos"]:
            raise Refused("A branch name needs a repo.")
        if subprocess.run(["git", "check-ref-format", "--branch", new["branch"]], capture_output=True).returncode:
            raise Refused(f"Git does not take {new['branch']} as a branch name.")
        if new["branch"] in flow.shared(config.repo(space, new["repos"][0]["repo"]), new["repos"][0]["base"]):
            raise Refused(f"{new['branch']} is a shared branch. Name one of the card's own, or leave it empty.")
    if "model" in changed and new["model"] != config.space(space).get("model", "opus"):
        session.check_model(new["model"])
    if "review_pr" in changed and new["review_pr"] and not new["review_pr"].isdigit():
        raise Refused("review_pr is a pull request's number.")
    for key in ("after", "pair"):
        if key in changed:
            _cards_there(card, key, new[key])
    if "story" in changed and new["story"] not in ("create", "none"):
        if not re.search(r"\d", new["story"]):
            raise Refused(f"story is create, none, or the id of a story, not: {new['story'] or 'nothing'}")
        if not config.space(space).get("story"):
            raise Refused(f"{space} has no story tracker, so the card cannot have story {new['story']}.")


def _write(card, now, new, changed, actor) -> list[str]:
    said, made = [], _made(card)
    stands = {one["repo"]: one for one in store.each(card) if one["repo"]}
    aims = work.stacked(card) if made else {}  # nothing made yet: the next start stacks it afresh
    places = []
    for r in new["repos"]:
        one, aims_same = stands.get(r["repo"]), r in now["repos"] and r["repo"] in aims
        places.append({"repo": r["repo"], "base": one["base"] if aims_same else r["base"], "pr": one["pr"] if one else {},
                       **{k: made[r["repo"]][k] if r["repo"] in made else None for k in ("branch", "worktree")}})
    aims = {repo: base for repo, base in aims.items() if {"repo": repo, "base": base} in new["repos"]}
    first = places[0] if places else {"repo": None, "base": None, "pr": {}, "branch": None, "worktree": None}
    if not first["branch"] and ("branch" in changed or not (now["repos"] and now["repos"][0]["repo"] in made)):
        first["branch"] = new["branch"] or None
    renamed = "title" in changed and _named_after(card)
    row = {**{k: new[k] for k in ("title", "ask", "space", "model")}, **first, "more": places[1:]}
    if "space" in changed and config.space(card["space"]).get("story") != config.space(new["space"]).get("story"):
        row["story"] = None
    if (card["needs"] or "").startswith(work.FAILED):
        row["needs"] = None  # what stopped its start may be what was changed; the next one says so if not
        if new["repos"]:
            said.append("It is still queued, so it tries to start again by itself.")
    options = {k: new[k] for k in changed if k not in (*TEXTS, "repos")} | ({"stack_base": aims} if aims else {})
    others = [k for k in changed if k != "title" or not renamed]
    was = {k: now[k] for k in others}
    if renamed:
        store.note(card["id"], actor, "renamed", new["title"], was=card["title"])
        said.append(KEEP_NAMES)
    store.amend(card["id"], options, () if aims else ("stack_base",), states=EARLY, **row)
    if others:
        store.note(card["id"], actor, "set", "; ".join(_words(k, now[k], new[k]) for k in others), was=was)
    if card["state"] == "assigned" and not new["repos"]:
        store.move(card["id"], "inbox", actor, "it names no repo now")
        said.append("It names no repo now, so it went back to the Inbox.")
    work.write_brief(card["id"])
    return said


def _words(key, old, new) -> str:
    def say(v):
        return " + ".join(f"{r['repo']}:{r['base']}" for r in v) if key == "repos" else str(v).lower() if isinstance(v, bool) else str(v)
    old, new = say(old) or "nothing", say(new) or "nothing"
    return f"{key} changed" if key in ("ask", "guidance") or len(old + new) > 160 else f"{key}: {old} -> {new}"


def _after_start(card, given, actor) -> list[str]:
    """The labels, at any stage, and whether the plan waits, while there is none yet."""
    card_id, now = card["id"], fields(card)
    given = {k: v for k, v in given.items() if k == "base" or v != now[k]}
    if not given:
        return ["Nothing changed."]
    if "autonomy" in given and set(given) <= {"title", "short", "autonomy", "ask"} and card["state"] != "planning":
        raise Refused(f"{card_id}'s plan already waits for {config.person()}: approve it, or send it back." if card["state"] == "plan_ready"
                      else f"{card_id} is past its plan, so there is nothing left to wait for.")
    if "ask" in given and card["state"] not in ("planning", "plan_ready"):
        raise Refused(f"{card_id} is past its plan, so its request stays. Send it a message instead: shipyard tell {card_id} \"...\"")
    if not set(given) <= {"title", "short", "autonomy", "ask"}:
        raise Refused(f"{card_id} has started. Send it a message instead: shipyard tell {card_id} \"...\"")
    said = []
    if "autonomy" in given:
        if given["autonomy"] not in ("attended", "autonomous"):
            raise Refused("autonomy is attended or autonomous.")
        publish.by_person("change whether a plan waits for approval")
        waits = given["autonomy"] == "attended"
        store.amend(card_id, {"autonomy": given["autonomy"]}, states=("planning",))
        store.note(card_id, actor, "set", "the plan waits for approval" if waits else "the plan goes straight on", was={"autonomy": now["autonomy"]})
        said.append("The plan will wait for your approval." if waits else "The session will build as soon as its plan is written.")
    if "title" in given:
        store.note(card_id, actor, "renamed", given["title"], was=card["title"])
        store.amend(card_id, title=given["title"])
        said.append(KEEP_NAMES)
    if "short" in given:
        store.amend(card_id, {"short": given["short"]})
        store.note(card_id, actor, "set", _words("short", now["short"], given["short"]), was={"short": now["short"]})
    if "ask" in given:
        said.append(_ask_anew(card_id, given["ask"], actor))
    elif "autonomy" in given:
        work.write_brief(card_id)
    return said


def _ask_anew(card_id, ask, actor) -> str:
    """A new request for a card that is being planned. The session hears it now, or at the latest when it hands its plan over."""
    path = config.card_dir(card_id) / "plan.md"
    waited = store.ask_anew(card_id, ask, actor, store.plan_hash(card_id) if path.exists() else None)
    session.settled(card_id, "request")  # an earlier change it has not heard of yet
    work.write_brief(card_id)
    n, busy = store.request(card_id)[0], session.running(card_id)
    try:
        session.wake(card_id, f"What was asked changed. {'Your plan was sent back for it. ' if waited else ''}The new request:\n\n{ask}\n\n"
                              "Plan again from these words, not the earlier ones: your brief has them too. Say at the top of plan.md what that "
                              f"changed, or that it changed nothing. Then hand it over with `shipyard submit {card_id} plan --request {n}`.", actor, request=n)
    except Refused as error:  # the change stands: only waking the session failed
        store.update(card_id, needs=str(error))
        return f"The request changed, but its session could not be woken: {error}"
    return ("The plan that waited was sent back. " if waited else "") + (
        "The session is in the middle of a turn. It hears the new request when that ends or when it hands over its plan, and no plan for the old one is taken."
        if busy else "The session plans again from the new request.")
