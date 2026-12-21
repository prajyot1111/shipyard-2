"""Changing a card after it was filed. The Dashboard and `shipyard set` both come through here, so both refuse the same things.

Before a card starts, every field can change, its space too. While a session plans or builds it, most still can: Shipyard does what
is safe to do from outside (a worktree for a new repo, the story, the brief), and the session is told the rest, old and new. It
hears it at its next step, and no plan or result made for the card as it was is taken (`publish._knows`). From the result on, only
the title and the session's short name change, as labels: send the card back to change more.

A start, a handover and an edit take the same lock, and what is slow (asking a repo or Claude Code whether a name exists) is done
before taking it. What a start that failed halfway made (a story, branch or worktree) stays as it is.
"""

import hashlib
import json
import os
import re
import subprocess

from . import checks, cleanup, config, flow, publish, session, store, work
from .config import Refused

EARLY = ("inbox", "assigned")
TEXTS = ("title", "ask", "space", "model", "branch")
EXTRAS = ("unit_tests", "screenshots", "design_doc", "rich_story", "test_doc")
LABELS = {"title", "short"}
AT_WORK = {*LABELS, "ask", "guidance", "repos", "model", "autonomy", "pair", "kind", "story", *EXTRAS}
QUIET = {*LABELS, "model", "autonomy"}  # the session has nothing to do about these
REPLAN = {"ask", "guidance", "repos", "kind"}  # a plan that waits no longer fits when one of these changes
FIXED = {"space": "its worktree, login and story belong to {space}", "branch": "its branch exists, with work on it",
         "review_pr": "its worktree was made from that pull request", "after": "it has started, so it waits for no other card",
         "stack": "its branch was made from its base when it started", "kind": "a review is made another way than a change",
         "repos": "a review reads one pull request, in one repo", "story": "{space} has no story tracker",
         "autonomy": "its plan waits for you now: approve it, or send it back"}
KEEP_NAMES = "Only the label changed. The branch, story and pull request keep their old names."


def fields(card) -> dict:
    """Everything about a card that an edit can change, one value each. A base is the real one, also while the card is stacked."""
    real = work.stacked(card)
    return {**{k: card[k] or "" for k in TEXTS},
            "repos": [{"repo": one["repo"], "base": real.get(one["repo"], one["base"])} for one in store.each(card) if one["repo"]],
            **config.defaults(), **{k: v for k, v in card["options"].items() if k != "stack_base"},
            **({} if card["state"] in EARLY else {"story": card["story"] or "none"})}  # by now it has one, or none


def opened(card) -> set:
    """The fields that can change at the card's stage."""
    if card["state"] in EARLY:
        return {*TEXTS, "repos", *config.defaults()}
    if card["state"] not in store.AT_WORK:
        return set(LABELS)
    out = set(AT_WORK)
    if card["options"]["kind"] == "review":
        out -= {"kind", "repos"}
    if not config.space(card["space"]).get("story"):
        out -= {"story", "rich_story"}
    return out - ({"autonomy"} if card["state"] == "plan_ready" else set())


def _kinds(card) -> list[str]:
    """What kind it can still become. One without code ends without a pull request, so not once there is code."""
    if card["state"] in EARLY:
        return list(store.KINDS)
    code = any(one["pr"].get("number") or checks.commits(one) for one in store.each(card))
    return [k for k in store.KINDS if k != "review" and not (code and k in store.NO_CODE)]


def _holds(one) -> str | None:
    """Why this repo cannot be taken off a card at work."""
    if not one.get("at"):
        return "its session lives there"
    if one["pr"].get("number"):
        return f"pull request #{one['pr']['number']} is there: decline it on the code host, then run shipyard drop {one['id']} {one['repo']}"
    if work.git(one["worktree"], "status", "--porcelain") or checks.commits(one):
        return "it has work in it: tell the session to take that out first"
    return None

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
    return {"fields": now, "notes": list(notes.values()), "made": sorted(_made(card)) if card["state"] in EARLY else [],
            "open": sorted(opened(card)), "kinds": _kinds(card) if "kind" in opened(card) else [], "stage": card["state"],
            "stays": sorted(_made(card)) if card["state"] in EARLY else [one["repo"] for one in store.each(card) if _holds(one)] if "repos" in opened(card) else [],
            "story": card["story"], "seen": _seen(card),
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


def _fresh(card, seen):
    if seen and seen != _seen(card):
        raise Refused(f"{card['id']} changed since you opened it. Copy what you typed, close this and open it again.")


def change(card_id, given, actor, seen=None) -> list[str]:
    """Make one edit, whole or not at all. Returns what the person should know about it. `seen` is what `look` gave: an edit from
    a form that has gone stale is refused."""
    if os.environ.get("SHIPYARD_CARD"):
        raise Refused("A card's session cannot edit cards. If something should change, say so: shipyard note <id> \"...\"")
    card, given = store.get(card_id), _typed(given)
    if card["state"] not in EARLY:
        return _started(card, given, actor, seen)
    _fresh(card, seen)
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
    made, first = _made(card), next((r["repo"] for r in now["repos"]), None)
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
    _check_words(card, now, new, changed)


def _check_words(card, now, new, changed):
    """What has to be true at any stage."""
    space, want = new["space"], {r["repo"]: r["base"] for r in new["repos"]}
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


def _started(card, given, actor, seen) -> list[str]:
    """An edit of a card that a session has, or had."""
    card_id, now, base = card["id"], fields(card), given.pop("base", None)
    if str(given.get("story") or "").isdigit():
        given["story"] = f"sc-{given['story']}"
    if "repos" in given or base is not None:
        have = {r["repo"]: r["base"] for r in now["repos"]}
        want = {r["repo"]: r["base"] or have.get(r["repo"]) or config.repo(card["space"], r["repo"]).get("base", "main")
                for r in given.get("repos", now["repos"])}
        if base and want:
            want[next(iter(want))] = base
        # The first one stays the first, wherever it was named: the session lives there.
        given["repos"] = [{"repo": k, "base": want[k]} for k in [*(k for k in have if k in want), *(k for k in want if k not in have)]]
    changed = [k for k in given if given[k] != now[k]]
    if not changed:
        return ["Nothing changed."]
    can = opened(card)
    if shut := [k for k in changed if k not in can]:
        if card["state"] not in store.AT_WORK:
            raise Refused(f"{card_id} is at {store.STATES[card['state']]}, so only its title and short name can change."
                          + (" To change more, send it back first." if card["state"] == "result_ready" else ""))
        raise Refused(f"{' and '.join(shut)} cannot change on {card_id} now: {FIXED[shut[0]].format(space=card['space'])}.")
    _fresh(card, seen)
    new = {**now, **given}
    if "kind" in changed and new["kind"] in store.KINDS and new["kind"] not in _kinds(card):
        raise Refused(f"{card_id} cannot become a {new['kind']} card now: " + ("it has code already." if new["kind"] != "review" else "file one for the pull request."))
    gone = [one for one in store.each(card) if one["repo"] not in {r["repo"] for r in new["repos"]}] if "repos" in changed else []
    for one in gone:
        if why := _holds(one) or cleanup.in_use(one):
            raise Refused(f"{one['repo']} cannot be taken off {card_id}: {why}.")
    if "repos" in changed and (late := [one["repo"] for one in store.each(card) if store.over(one) and one not in gone
                                        and {"repo": one["repo"], "base": work.stacked(card).get(one["repo"], one["base"])} not in new["repos"]]):
        raise Refused(f"The pull request in {late[0]} is settled already, so its base stays.")
    if "story" in changed and new["story"] == "create" and card["story"]:
        raise Refused(f"{card_id} has the story {card['story']}. Give another one's id, or none.")
    _check_words(card, now, new, changed)
    if "autonomy" in changed:
        publish.by_person("change whether a plan waits for approval")
    with work.alone(card_id, patience=1):
        now_at = store.get(card_id)
        if _seen(now_at) != _seen(card) or opened(now_at) != can:
            raise Refused(f"{card_id} changed while this was being checked. Open it again.")
        return _apply(now_at, now, new, changed, gone, actor)


def _apply(card, now, new, changed, gone, actor) -> list[str]:
    card_id, said, lines, data = card["id"], [], [], {"was": {k: now[k] for k in changed if k not in QUIET}}
    if "repos" in changed:
        card, failed = _add_repos(card, now, new)
        said += failed
        if failed and changed == ["repos"] and fields(card)["repos"] == now["repos"]:
            raise Refused(" ".join(failed))
        there = {one["repo"] for one in store.each(card)}
        new = {**new, "repos": [r for r in new["repos"] if r["repo"] in there]}  # what could not be added was not changed
        if new["repos"] == now["repos"]:
            changed = [k for k in changed if k != "repos"]
            del data["was"]["repos"]
        lines += _bases(card, new, data)
        lines += [f"The repo {one['repo']} was added. Its worktree is {one['worktree']}, on branch {one['branch']}, and it goes into {one['base']}. "
                  "Read its CLAUDE.md before you change it. See \"More than one repo\" in the card skill."
                  for one in store.each(card) if one["repo"] not in {r["repo"] for r in now["repos"]}]
        lines += [f"The repo {one['repo']} is no longer part of this card, and its worktree is gone. Nothing of yours was in it." for one in gone]
        if any("was added" in line for line in lines):
            data["relaunch"] = True
    options, row = {k: new[k] for k in changed if k not in (*TEXTS, "repos", "short", "autonomy")}, {}
    if "ask" in changed:
        row["ask"] = new["ask"]
        lines.append(f"What is asked. Now:\n\n{new['ask']}\n\nIt was:\n\n{now['ask']}")
    if "guidance" in changed:
        lines.append(f"The guidance. Now: {new['guidance'] or 'none'}\n\nIt was: {now['guidance'] or 'none'}")
    if "story" in changed:
        try:
            row["story"] = _story(card, new["story"])
            lines.append(f"The story is {row['story'] or 'none'} now. It was {now['story']}. Names that hold the old one stay.")
            if now["story"] != "none":
                said.append(f"The branch and an open pull request keep the name of {now['story']}, and that story stays in the tracker.")
        except Refused as error:
            options.pop("story")
            said.append(f"The story was not changed: {error}")
    if "kind" in changed:
        lines.append(f"The kind is {new['kind']} now. It was {now['kind']}." + (" So no code comes out of it: see your brief." if new["kind"] in store.NO_CODE else ""))
    if "pair" in changed:
        lines.append(f"Its other half is {new['pair'] or 'no card'} now. It was {now['pair'] or 'no card'}.")
    if extras := [k for k in EXTRAS if k in changed]:
        lines.append("What the result includes: " + ", ".join(f"{k} is {'on' if new[k] else 'off'} now" for k in extras) + ". Your brief says what each means.")
    if "autonomy" in changed:
        lines.append("The plan waits for approval now. " if new["autonomy"] == "attended" else "The plan goes straight on now.")
        said.append("A new plan waits for your approval." if new["autonomy"] == "attended" else "It no longer waits for you to approve a plan.")
        store.amend(card_id, {"autonomy": new["autonomy"]}, states=store.WORKING)
    if "title" in changed:
        store.note(card_id, actor, "renamed", new["title"], was=now["title"])
        store.amend(card_id, title=new["title"])
        said.append(KEEP_NAMES)
    if quiet := [k for k in ("short", "model", "autonomy") if k in changed]:
        store.amend(card_id, {"short": new["short"]}, model=new["model"])
        store.note(card_id, actor, "set", "; ".join(_words(k, now[k], new[k]) for k in quiet), was={k: now[k] for k in quiet}, relaunch="model" in quiet)
        if "model" in quiet:
            said.append(f"Its session goes on with {new['model']} from its next turn.")
    if any(k not in QUIET for k in changed) and lines:
        said += _tell(card, now, new, changed, options, row, lines, data, actor)
    for one in gone:
        try:
            repo = config.repo(one["space"], one["repo"])
            cleanup.take_down(repo, one["worktree"])
            work.git(repo["path"], "branch", "-D", one["branch"])  # nothing was on it
        except (Refused, OSError, subprocess.SubprocessError) as error:
            said.append(f"{one['repo']} is off the card, but its worktree stays at {one['worktree']}: {error}")
    if set(changed) - LABELS - {"model"}:
        work.write_brief(card_id)
    return said


def _add_repos(card, now, new) -> tuple[dict, list[str]]:
    """A worktree in each new repo. One that cannot be made is left off, and said."""
    failed, have = [], {r["repo"] for r in now["repos"]}
    for r in [r for r in new["repos"] if r["repo"] not in have]:
        before = store.get(card["id"])["more"]
        store.update(card["id"], more=[*before, {**r, "branch": None, "worktree": None, "pr": {}}])
        try:
            work._worktree(store.each(store.get(card["id"]))[-1])
        except (Refused, OSError, IndexError, subprocess.SubprocessError) as error:
            store.update(card["id"], more=before)
            failed.append(f"{r['repo']} was not added: {error}")
    return store.get(card["id"]), failed


def _bases(card, new, data) -> list[str]:
    """How the session moves its commits to each new base. Where they stand now is kept, so that a branch which was not moved is noticed."""
    real, want, out = work.stacked(card), {r["repo"]: r["base"] for r in new["repos"]}, []
    for one in store.each(card):
        to = want.get(one["repo"])
        if to in (None, real.get(one["repo"], one["base"])):
            continue
        tree = one["worktree"]
        work.git(tree, "fetch", "--quiet", "origin", to)
        at = work.git(tree, "merge-base", "HEAD", f"origin/{one['base']}")
        data.setdefault("bases", {})[one["repo"]] = {"was": one["base"], "from": at}
        out.append(f"The base{work.within(one, ' in ', '')} is {to} now. It was {one['base']}. Move only your own commits: commit or put aside what you have, then in {tree} run "
                   f"`git fetch origin {to}` and `git rebase --onto origin/{to} {at[:12]}`. A pull request that is open is aimed at {to} when you hand over.")
    return out


def _story(card, want) -> str | None:
    if want == "none":
        return None
    if want != "create":
        return f"sc-{re.search(r'[0-9]+', want)[0]}"
    store.amend(card["id"], {"story": "create"})
    work._story(card["id"])
    return store.get(card["id"])["story"]


def _tell(card, now, new, changed, options, row, lines, data, actor) -> list[str]:
    """Write the change down and tell the session, in the words it needs."""
    card_id, state = card["id"], card["state"]
    want, real = {r["repo"]: r["base"] for r in new["repos"]}, work.stacked(card)
    ones = [{**one, "base": one["base"] if want[one["repo"]] == real.get(one["repo"], one["base"]) else want[one["repo"]]}
            for one in store.each(card) if one["repo"] in want]
    aims = {k: v for k, v in real.items() if want.get(k) == v}
    row |= {"base": ones[0]["base"], "more": [{k: one[k] for k in ("repo", "base", "branch", "worktree", "pr")} for one in ones[1:]]}
    # A new request needs a new yes, when this person approves plans. Smaller changes go on from the plan there is.
    back = state == "plan_ready" and bool(REPLAN & set(changed)) or state == "building" and "ask" in changed and new["autonomy"] == "attended"
    path = config.card_dir(card_id) / "plan.md"
    words = "; ".join(_words(k, now[k], new[k]) for k in changed if k not in QUIET)
    card = store.change(card_id, actor, words, {**data, "lines": lines, "plan": store.plan_hash(card_id) if path.exists() else None}, back=back,
                        options={**options, **({"stack_base": aims} if aims else {})}, drop=() if aims else ("stack_base",), **row)
    session.settled(card_id, "change")  # what it has not heard yet is said again, with this
    news = store.unheard(card_id)
    n, what = news[-1]["data"]["n"], "result" if card["state"] == "building" else "plan"
    text = f"{config.person(True) if actor == 'person' else 'Someone'} changed your card. {publish.told(news)}\n\n"
    if card["state"] == "plan_ready":
        text += (f"Your plan stands. Keep to this when you build. When you hand over the result, add `--change {n}`.")
        store.note(card_id, actor, "message", text, change=n)  # goes with the approval, or when it is sent back
        return ["The plan still waits for you. The session hears of this with your answer."]
    if back:
        text += "So the plan you had no longer counts, and what is committed stays for you to use or undo. Plan again, and hand the plan over before you build on. "
    text += (f"Bring your {what} in line with it: your brief is up to date. {'Say at the top of plan.md what the new request changed, or that it changed nothing. ' if what == 'plan' and 'ask' in changed else ''}"
             f"{'If you still need an answer to your question, ask it again. ' if card['needs'] else ''}Then hand over with `shipyard submit {card_id} {what} --change {n}`. "
             "If you have heard this already, carry on.")
    (config.card_dir(card_id) / session.NEWS).write_text(text)
    try:
        session.wake(card_id, text, actor, change=n)
    except Refused as error:  # the change stands: only waking the session failed
        store.update(card_id, needs=str(error))
        return [f"This was saved, but its session could not be woken: {error}"]
    return [("The plan that waited was sent back. " if state == "plan_ready" else "It plans again first, and that plan waits for you. " if back else "")
            + "Its session is told. If it is at work, it hears it at its next step."]
