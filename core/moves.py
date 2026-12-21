"""Extra ways out for a card's commits, besides its own pull request. Set per repo in config.toml:

    [spaces.work.repos.app.moves.dev]
    label = "Merge to dev"
    how = "merge"          # merge the card's branch into `to` and push, to try it live
    to = "dev"
    [spaces.work.repos.app.moves.main]
    label = "Early to main"
    how = "pick"           # cherry-pick its commits onto a branch from `to`, with its own pull request
    to = "main"
    only_base = "staging"  # offered only to cards based there

Only a person starts one, for exactly the commit the branch is at. It is
put together in a folder of its own, so the card's worktree and pull request are not touched. When
it conflicts, the card's session resolves it there, and `moved` sends it: only while that approval
stands, and only when it holds the approved commits and nothing more.

With several repos, a move is offered only for a repo the card changed. When two or more of them offer the same move,
one more button makes it in all of them at once (`*/<move>`): it pushes only when none of them conflicts. If one does,
nothing is sent until the card's session has resolved it, and then all of them go together.
"""

import shutil
import subprocess
from datetime import datetime, timedelta, timezone

from . import checks, config, flow, publish, session, store, work
from .config import Refused
from .work import git

STATES = ("building", "result_ready", "shipping")


ALL = "*"


class There(Refused):
    """Nothing to send: the target has it all."""


def offered(card) -> dict:
    """Every move the card can make now. With several repos a move belongs to one of them: its key is <repo>/<move>. Only repos
    the card changed are offered, and a move that two or more offer is offered once more for all of them: */<move>."""
    if not card["more"]:
        return _offered(card)
    out, same = {}, {}
    for one in store.each(card):
        if not _offered(one) or not _commits(one, checks.head(one)):
            continue
        for k, m in _offered(one).items():
            out[f"{one['repo']}/{k}"] = {**m, "label": f"{m['label']} ({one['repo']})", "repos": [one["repo"]]}
            same.setdefault(k, []).append((one["repo"], m))
    for k, there in same.items():
        if len(there) > 1:
            names = [repo for repo, _ in there]
            out[f"{ALL}/{k}"] = {**there[0][1], "label": f"{there[0][1]['label']} ({'both' if len(names) == 2 else 'all ' + str(len(names))})",
                                 "repos": names, "to": " and ".join(dict.fromkeys(m["to"] for _, m in there))}
    return out


def _in(card, key) -> dict:
    """The card in the repo this move is about."""
    return next((one for one in store.each(card) if card["more"] and one["repo"] == key.partition("/")[0]), card)


def _offered(card) -> dict:
    if card["state"] not in STATES or not card["repo"] or not card["worktree"]:
        return {}
    moves = config.repo(card["space"], card["repo"]).get("moves", {})
    return {k: m for k, m in moves.items() if m.get("only_base") in (None, card["base"]) and m["to"] != card["base"]}


def _move(card, key) -> dict:
    moves = offered(card)
    if key not in moves:
        raise Refused(f"{card['id']} cannot make the move {key} now. It can: {', '.join(moves) or 'none'}.")
    return moves[key]


def _tree(card, key):
    return config.card_dir(card["id"]) / f"move-{key.replace('/', '-')}"


def _clear(card, key):
    repo, tree = config.repo(card["space"], card["repo"])["path"], _tree(card, key)
    if tree.exists():
        git(repo, "worktree", "remove", "--force", str(tree), ok=False)  # a half-made merge of ours, nothing else
        shutil.rmtree(tree, ignore_errors=True)
    git(repo, "worktree", "prune")


def _git(tree, *args) -> bool:
    return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, timeout=300).returncode == 0


def _commits(card, ref) -> list[str]:
    return git(card["worktree"], "rev-list", "--reverse", "--no-merges", f"{checks.base_ref(card)}..{ref}").split()


def start(card_id, key) -> str:
    """The person's side. Returns what happened, in words."""
    if key.startswith(f"{ALL}/"):
        return _all(card_id, key)
    card = store.get(card_id)
    move, card = _move(card, key), _in(card, key)
    ref = checks.head(card)
    git(card["worktree"], "fetch", "--quiet", "origin", card["base"], move["to"])
    if not _commits(card, ref):
        raise Refused(f"{card_id} has no commits to send.")
    publish.by_person("start a move")
    store.note(card_id, "person", "approved", "", what=f"move {key}", ref=ref, by=publish.approved_from.get())
    _clear(card, key)
    tree = _tree(card, key)
    git(card["worktree"], "worktree", "add", "--detach", str(tree), f"origin/{move['to']}")
    if _build(card, move, tree, ref):
        return send(card_id, key)
    files = _conflicts(tree)
    store.note(card_id, "shipyard", "move_conflict", f"{move['label']} conflicts in {files}; its session resolves it")
    session.wake(card_id, f"{config.person(True)} asked for \"{move['label']}\": your commits up to {ref[:10]} go to {move['to']}. It "
                          f"conflicts in {files}. Work only in {tree}, a separate checkout of {move['to']}. Resolve every conflict so "
                          f"that both sides keep their meaning, {_how(card, move, ref)}. {_then(card_id, key)}", "person")
    return f"{move['label']}: it conflicts with {move['to']} in {files}. The session is resolving it."


def _conflicts(tree) -> str:
    """The files it stopped at, in words."""
    files = git(tree, "diff", "--name-only", "--diff-filter=U").splitlines()
    return ", ".join(files[:8]) + (f" and {len(files) - 8} more" if len(files) > 8 else "")


def _how(card, move, ref) -> str:
    return ("finish the merge with `git commit --no-edit`" if move["how"] == "merge" else
            "`git cherry-pick --continue`, then pick the rest in order with `git cherry-pick -x <sha>` (skip one that is "
            f"already there). The commits are: {' '.join(_commits(card, ref))}")


def _then(card_id, key) -> str:
    key = f"'{key}'" if key.startswith(ALL) else key  # a shell would read the star
    return (f"Add nothing else. Then run `shipyard moved {card_id} {key}`, which sends it, and say on the card what conflicted and how "
            "you resolved it. Your own worktree, branch and pull request stay as they are: hand nothing over again for this.")


def _all(card_id, key) -> str:
    """The same move in every repo that offers it, sent only when none of them conflicts. When one does, the session resolves it,
    and then all of them go together."""
    whole = store.get(card_id)
    together, name = _move(whole, key), key.partition("/")[2]
    publish.by_person("start a move")
    made, stuck = {}, []
    for each in [f"{repo}/{name}" for repo in together["repos"]]:
        move, card = _move(whole, each), _in(whole, each)
        ref = checks.head(card)
        git(card["worktree"], "fetch", "--quiet", "origin", card["base"], move["to"])
        _clear(card, each)
        tree = _tree(card, each)
        git(card["worktree"], "worktree", "add", "--detach", str(tree), f"origin/{move['to']}")
        made[each] = ref
        if not _build(card, move, tree, ref):
            stuck.append((card, move, tree, ref, _conflicts(tree)))
    store.note(card_id, "person", "approved", "", what=f"move {key}", ref=made, by=publish.approved_from.get())
    if not stuck:
        return _send_all(card_id, key)
    names, where = " and ".join(card["repo"] for card, *_ in stuck), "; ".join(f"{card['repo']}: {files}" for card, *_, files in stuck)
    store.note(card_id, "shipyard", "move_conflict", f"{together['label']} sent nothing yet: it conflicts in {where}. Its session resolves it")
    parts = " ".join(f"In {card['repo']}: {files}. Work only in {tree}, a separate checkout of {move['to']}, and {_how(card, move, ref)}."
                     for card, move, tree, ref, files in stuck)
    session.wake(card_id, f"{config.person(True)} asked for \"{together['label']}\": your commits go to {together['to']} in {' and '.join(together['repos'])}, "
                          f"all together. {names} conflicts, so nothing was sent yet. Resolve every conflict so that both sides keep their meaning. "
                          f"{parts} The other repos are put together already. {_then(card_id, key)}", "person")
    return f"{together['label']}: nothing was sent yet, because {names} conflicts with {together['to']} ({where}). The session is resolving it, then sends all of them."


def _send_all(card_id, key) -> str:
    """Every repo of one press. All are looked at before the first is pushed; one that went already is not sent twice."""
    card = store.get(card_id)
    given, events = _open(card, key), store.events(card_id, "moved")
    left = {each: ref for each, ref in given["data"]["ref"].items()
            if not any(e["id"] > given["id"] and e["data"].get("what") == f"move {each}" for e in events)}
    if not left:
        raise Refused(f"There is no open approval for this: all of it was sent. {config.person(True)} starts it again on the card.")
    said, failed = [], []
    for each, ref in list(left.items()):
        try:
            _ready(_in(card, each), _move(card, each), _tree(card, each), ref)
        except There as error:  # that one needs nothing, and does not hold up the rest
            said.append(f"{each.partition('/')[0]}: {error}")
            del left[each]
    if not left:
        raise Refused(" ".join(said))
    for each, ref in left.items():
        try:
            said.append(_send(card_id, each, ref))
        except Refused as error:  # somebody pushed in the moment between: say what went and what did not
            failed.append(f"{each.partition('/')[0]} was not sent: {error}")
    if failed:
        raise Refused(" ".join(said + failed))
    return " ".join(said)


def _build(card, move, tree, ref) -> bool:
    if move["how"] == "merge":
        return _git(tree, "merge", "--no-ff", "-m", f"Merge branch '{card['branch']}' into {move['to']}", ref)
    for commit in _commits(card, ref):
        if not _git(tree, "cherry-pick", "-x", commit):
            if git(tree, "status", "--porcelain"):
                return False
            git(tree, "cherry-pick", "--skip")  # already there
    return True


def _open(card, key) -> dict:
    """The person's press that still stands for this move."""
    given = next((e for e in reversed(store.events(card["id"], "approved", "moved")) if e["data"].get("what") == f"move {key}"), None)
    if not given or given["kind"] == "moved" or datetime.now(timezone.utc) - datetime.fromisoformat(given["at"]) > timedelta(days=1):
        raise Refused(f"There is no open approval for this. {config.person(True)} starts it: {_move(card, key)['label']} on the card.")
    return given


def send(card_id, key) -> str:
    """Push what was put together, if the approval stands and it is only what was approved."""
    if key.startswith(f"{ALL}/"):
        return _send_all(card_id, key)
    return _send(card_id, key, _open(store.get(card_id), key)["data"]["ref"])


def _ready(card, move, tree, ref) -> tuple[str, str]:
    """Refuse anything unfinished, out of date, or more than was approved. Pushes nothing."""
    if not tree.exists():
        raise Refused(f"There is nothing put together at {tree}.")
    if git(tree, "status", "--porcelain"):
        raise Refused(f"{tree} has unfinished changes. Finish the {'merge' if move['how'] == 'merge' else 'picks'} first.")
    git(tree, "fetch", "--quiet", "origin", move["to"])
    target, here = f"origin/{move['to']}", git(tree, "rev-parse", "HEAD")
    if not _git(tree, "merge-base", "--is-ancestor", target, "HEAD"):
        raise Refused(f"{move['to']} moved on meanwhile. Run `git {'merge' if move['how'] == 'merge' else 'rebase'} {target}` in {tree}, then this again.")
    if move["how"] == "merge":
        if not _git(tree, "merge-base", "--is-ancestor", ref, "HEAD"):
            raise Refused(f"It does not hold the approved commit {ref[:10]}.")
        if extra := git(tree, "rev-list", "--no-merges", "HEAD", "--not", target, ref).split():
            raise Refused(f"It holds commits nobody approved: {' '.join(c[:10] for c in extra)}.")
    else:
        mine = git(tree, "rev-list", "HEAD", "--not", target).split()
        if not mine:
            raise There(f"Everything is on {move['to']} already.")
        if len(mine) > len(_commits(card, ref)):
            raise Refused("It holds more commits than were approved.")
    return target, here


def _send(card_id, key, ref) -> str:
    card = store.get(card_id)
    move, card = _move(card, key), _in(card, key)
    tree = _tree(card, key)
    target, here = _ready(card, move, tree, ref)
    if move["how"] == "merge":
        git(tree, "push", "--quiet", "origin", f"HEAD:refs/heads/{move['to']}")
        said = f"merged {ref[:10]} into {move['to']} as {here[:10]}"
        extra = {}
    else:
        mine = git(tree, "rev-list", "HEAD", "--not", target).split()
        branch = f"{card['branch']}-{move['to']}"
        there = (git(tree, "ls-remote", "origin", f"refs/heads/{branch}").split() or [""])[0]
        git(tree, "push", "--quiet", f"--force-with-lease=refs/heads/{branch}:{there}", "origin", f"HEAD:refs/heads/{branch}")
        place = work.host(card)
        pr = place.find(branch)
        if not pr:
            title = work.named(card, config.repo(card["space"], card["repo"]), "pull_title", store.first_title(card))
            pr = place.open_draft(f"{title} ({move['to']})", branch, move["to"],
                                  f"The same change as {card['pr'].get('url') or card['branch']}, sent to {move['to']} early.",
                                  draft=flow.has_drafts(config.repo(card["space"], card["repo"])))
            if not flow.keeps_draft(config.repo(card["space"], card["repo"])):
                place.ready(pr["number"])
        said, extra = f"sent {len(mine)} commits to {move['to']} in {pr['url']}", {"url": pr["url"]}
    store.note(card_id, "shipyard", "moved", said, what=f"move {key}", commit=here, **extra)
    _clear(card, key)
    return f"{move['label']}: {said}."
