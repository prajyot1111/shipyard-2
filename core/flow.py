"""What each button does for a repo, in words, worked out from its settings.

The Dashboard shows these words beside its buttons, and `shipyard flow` prints them all, so the person can
check at setup that every press does what their team expects. `problems` says what cannot work as set.
"""

from . import config, remarks, store, work
from .config import Refused

AFTER = ("ready", "draft")


def keeps_draft(repo) -> bool:
    return repo.get("after_approval", "ready") == "draft"


def has_drafts(repo) -> bool:
    """Whether a pull request can wait as a draft. Where the code host has none, it opens when the result is approved."""
    return repo.get("drafts", True)


def tracker(space) -> str | None:
    story = config.space(space).get("story")
    return (story.get("kind") or "story tracker").capitalize() if story else None


def approve_result(card) -> str:
    """What approving this card's result does."""
    if remarks.waiting(card):
        return (f"Posts the comments you keep on pull request #{card['options']['review_pr']}, under your name, with the verdict you pick. "
                "Then the card is done. Nothing is posted before you press.")
    if card["options"]["kind"] in store.NO_CODE or not card["repo"]:
        return "The card is done. Nothing is pushed or posted."
    named, repos = tracker(card["space"]), [one for one in store.each(card) if not store.over(one)]
    if not repos and any(one["pr"].get("merged") for one in store.each(card)):
        return f"Its pull request{'s have' if card['more'] else ' has'} merged, so the card is done. Nothing is pushed, and nothing there is changed."
    if card["more"] and card["state"] == "result_ready":
        repos = [one for one in repos if one["pr"].get("number") or one["pr"].get("pushed")]  # the repos it changed have one by now, or their branch is pushed
    drafts = [one for one in repos if keeps_draft(config.repo(one["space"], one["repo"]))]
    ready = [one for one in repos if one not in drafts]

    late = [one for one in repos if one in ready and not has_drafts(config.repo(one["space"], one["repo"])) and not one["pr"].get("number")]
    ready = [one for one in ready if one not in late]  # a pull request that has not opened yet cannot be marked ready

    def into(ones):
        return (f"pull request{'s' if len(ones) > 1 else ''} into "
                + " and ".join(one["base"] + (f" ({one['repo']})" if card["more"] else "") for one in ones))
    if not ready and not late:
        it = ("them drafts", "them") if len(drafts) > 1 else ("it a draft", "it")
        return f"Updates the {into(drafts)} and leaves {it[0]}, for you to mark ready."
    does = ([f"opens the {into(late)}"] if late else []) + ([f"marks the {into(ready)} ready for review"] if ready else []) \
        + ([f"leaves the {into(drafts)} as {'drafts' if len(drafts) > 1 else 'a draft'}"] if drafts else [])
    if named and card["story"]:
        does.append(f"moves {card['story']} to {config.space(card['space'])['story'].get('review_state', 'Code Review')}")
    says = ", and ".join(does)
    return says[0].upper() + says[1:] + (". Nobody is asked to review it, and it does not merge." if late and len(repos) == 1
                                         else f". It does not merge{' them' if card['more'] else ''}.")


def approve_plan(card) -> str:
    return "The session starts building. You see the result before anyone is asked to review it." if card["options"]["kind"] not in store.NO_CODE \
        else "The session starts looking into it."


def shipping(card) -> str:
    """What a card in Shipping waits for."""
    if card["more"]:
        merged = [one["repo"] for one in store.each(card) if one["pr"].get("merged")]
        return ((f"Merged in {' and '.join(merged)}. " if merged else "") + "Waiting on reviewers. It is done when every one of its pull requests has merged")
    if card["repo"] and not card["pr"].get("number"):
        return "Approved. Its pull request has not opened yet"
    if card["repo"] and keeps_draft(config.repo(card["space"], card["repo"])) \
            and (card["pr"].get("now") or {}).get("draft", True):
        return "Approved, and its pull request is a draft until you mark it ready. The card is done when it merges"
    return "Waiting on reviewers. It is done when the pull request merges"


def move(card_id, repo, m, repos=None) -> str:
    if m["how"] == "merge":
        said = (f"Merges {card_id}'s commits into {m['to']} and pushes it, so you can try it live. Everyone who uses {m['to']} gets it. "
                "Its pull request goes on as before.")
    else:
        said = (f"Copies {card_id}'s commits onto a branch from {m['to']} and opens a second pull request there, "
                f"{'as a draft' if keeps_draft(repo) else 'ready for review'}. Its own pull request goes on as before.")
    if repos and len(repos) > 1:
        said += (f" In {' and '.join(repos)} together, and only when none of them conflicts. If one does, the "
                 "session is told and resolves it, and nothing is sent until then.")
    return said


def sample(space, key) -> dict:
    """A made-up card in this repo, to say what a real one would do."""
    spec, repo = config.space(space), config.repo(space, key)
    return {"id": "s-12", "space": space, "repo": key, "base": repo.get("base", "main"), "title": "Show the date", "pr": {}, "more": [], "state": "inbox", "branch": None,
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
           ("Result ready", f"Before you see it, the card's own branch is pushed and a draft pull request opens: \"{work.named(card, repo, 'pull_title', card['title'])}\"."
            if has_drafts(repo) else "Before you see it, the card's own branch is pushed. No pull request yet: this repo has no drafts, so it opens when you approve."),
           ("Approve result", approve_result(card)),
           ("Ship", "After review comments: pushes the new commits to the card's branch and posts the replies you kept.")]
    if together := repo.get("together"):
        out.append(("Several repos", f"New card offers {', '.join(together)} first beside this one. Each repo a card changes gets its own tests and pull request, "
                    "and one approval covers them all."))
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
    if keeps_draft(repo) and not has_drafts(repo):
        out.append('drafts = false with after_approval = "draft": a repo without draft pull requests cannot keep one as a draft')
    if lost := [k for k in repo.get("together", []) if k == key or k not in config.space(space)["repos"]]:
        out.append(f"together names {', '.join(lost)}, which is not another repo of this space")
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
