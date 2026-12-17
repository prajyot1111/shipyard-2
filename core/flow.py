"""What each button does for a repo, in words, worked out from its settings.

The Dashboard shows these words beside its buttons, and `shipyard flow` prints them all, so the person can
check at setup that every press does what their team expects. `problems` says what cannot work as set.
"""

from . import config, store, work
from .config import Refused

AFTER = ("ready", "draft")


def keeps_draft(repo) -> bool:
    return repo.get("after_approval", "ready") == "draft"


def tracker(space) -> str | None:
    story = config.space(space).get("story")
    return (story.get("kind") or "story tracker").capitalize() if story else None


def approve_result(card) -> str:
    """What approving this card's result does."""
    if card["options"]["kind"] in store.NO_CODE or not card["repo"]:
        return "The card is done. Nothing is pushed or posted."
    repo, named = config.repo(card["space"], card["repo"]), tracker(card["space"])
    if keeps_draft(repo):
        return f"Updates the pull request into {card['base']} and leaves it a draft, for you to mark ready."
    says = f"Marks the pull request into {card['base']} ready for review"
    if named and card["story"]:
        says += f", and moves {card['story']} to {config.space(card['space'])['story'].get('review_state', 'Code Review')}"
    return says + ". It does not merge."


def approve_plan(card) -> str:
    return "The session starts building. You see the result before anyone is asked to review it." if card["options"]["kind"] not in store.NO_CODE \
        else "The session starts looking into it."


def shipping(card) -> str:
    """What a card in Shipping waits for."""
    if card["repo"] and keeps_draft(config.repo(card["space"], card["repo"])) \
            and (card["pr"].get("now") or {}).get("draft", True):
        return "Approved, and its pull request is a draft until you mark it ready. The card is done when it merges"
    return "Waiting on reviewers. It is done when the pull request merges"


def move(card_id, repo, m) -> str:
    if m["how"] == "merge":
        return (f"Merges {card_id}'s commits into {m['to']} and pushes it, so you can try it live. Everyone who uses {m['to']} gets it. "
                "Its pull request goes on as before.")
    return (f"Copies {card_id}'s commits onto a branch from {m['to']} and opens a second pull request there, "
            f"{'as a draft' if keeps_draft(repo) else 'ready for review'}. Its own pull request goes on as before.")


def sample(space, key) -> dict:
    """A made-up card in this repo, to say what a real one would do."""
    spec, repo = config.space(space), config.repo(space, key)
    return {"id": "s-12", "space": space, "repo": key, "base": repo.get("base", "main"), "title": "Show the date", "pr": {}, "branch": None,
            "story": "sc-345" if spec.get("story") else None, "options": {**config.defaults(), **spec.get("defaults", {}), "kind": "feature"}}


def lines(space, key) -> list[tuple]:
    """Every press on a card of this repo, and what it does."""
    card, repo, named = sample(space, key), config.repo(space, key), tracker(space)
    bases = repo.get("bases") or [card["base"]]
    makes = card["options"]["story"] == "create" and named
    out = [("New card", f"Goes to {card['base']} unless you pick another branch" + (f": {', '.join(b for b in bases if b != card['base'])}" if len(bases) > 1 else "")
            + f". Your approval of the plan is {'on' if card['options']['autonomy'] == 'attended' else 'off'} at first."),
           ("Start", (f"Makes a {named} story, then a" if makes else "Makes a") + f" branch such as {work.named(card, repo, 'branch_name', 'show-the-date')}, and a session that plans."),
           ("Approve plan", approve_plan(card)),
           ("Result ready", f"Before you see it, the card's own branch is pushed and a draft pull request opens: \"{work.named(card, repo, 'pull_title', card['title'])}\"."),
           ("Approve result", approve_result(card)),
           ("Ship", "After review comments: pushes the new commits to the card's branch and posts the replies you kept.")]
    for m in repo.get("moves", {}).values():
        out.append((m["label"], move("the card", repo, m) + (f" Only on cards that go to {m['only_base']}." if m.get("only_base") else "")))
    return [*out, ("Merging", "Nobody here does it. You or a colleague merge on the code host, and the card is done by itself."),
            ("No card pushes to", ", ".join(sorted(shared(repo, card["base"]))) + (". Only the buttons above do, when you press them." if repo.get("moves") else "."))]


def shared(repo, base) -> set:
    """Branches others build on: the usual names, and every one this repo's settings mention."""
    return {b for b in ("main", "master", "develop", base, repo.get("base"), *repo.get("bases", []), *repo.get("shared", []),
                        *(m.get("to") for m in repo.get("moves", {}).values())) if b}


def problems(space, key) -> list[str]:
    """What is set in a way that cannot work. Reads the repo's branches from its origin."""
    repo, out = config.repo(space, key), []
    if repo.get("after_approval", "ready") not in AFTER:
        out.append(f"after_approval is {' or '.join(AFTER)}")
    wanted = {repo.get("base", "main"), *repo.get("bases", [])}
    if repo.get("bases") and repo.get("base", "main") not in repo["bases"]:
        out.append("bases leaves out the base branch")
    for name, m in repo.get("moves", {}).items():
        if missing := [k for k in ("label", "how", "to") if not m.get(k)]:
            out.append(f"the move {name} has no {' or '.join(missing)}")
        elif m["how"] not in ("merge", "pick"):
            out.append(f"the move {name}: how is merge or pick")
        wanted |= {b for b in (m.get("to"), m.get("only_base")) if b}
    try:
        store.check_options({**config.defaults(), **config.space(space).get("defaults", {})})
        for what in ("branch_name", "pull_title"):
            work.named(sample(space, key), repo, what, "show-the-date")
    except Refused as error:
        out.append(str(error))
    there = {line.split("refs/heads/", 1)[1] for line in work.git(repo["path"], "ls-remote", "--heads", "origin").splitlines() if "refs/heads/" in line}
    if gone := sorted(wanted - there):
        out.append(f"its origin has no branch {', '.join(gone)}")
    return out
