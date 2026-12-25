"""Getting a card ready to work on: its story, its worktree, its brief, its first message."""

import os
import re
import sqlite3
import subprocess
import textwrap
from contextlib import contextmanager
from pathlib import Path

from . import config, rules, session, store
from .config import Refused


def git(where, *args, ok=True, timeout=180) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True, timeout=timeout)
    if ok and done.returncode != 0:
        raise Refused(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout.strip()


def host(card):
    repo = config.repo(card["space"], card["repo"])
    origin = git(repo["path"], "remote", "get-url", "origin")
    if repo.get("host") == "bitbucket":
        from integrations.bitbucket import Host
    elif repo.get("host") == "github":
        from integrations.github import Host
    elif repo.get("host") == "file":
        from integrations.filehost import Host
    else:
        raise Refused(f"{card['repo']} has no code host Shipyard knows (bitbucket or github).")
    return Host(origin)


def slug(text, most=40) -> str:
    words = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return words if len(words) <= most else words[:most].rsplit("-", 1)[0]


FAILED = "Could not start: "  # how a card says that its start failed
NAMES = {"branch_name": "{kind}/{story}/{title}", "pull_title": "{kind}: {title} [{story}]"}


def named(card, repo, what, title) -> str:
    """A branch or a pull request's title, the way this repo's team writes them. `{story}` is the card's id in a branch
    without a story, and goes from a title with the brackets around it."""
    pattern, story = repo.get(what) or NAMES[what], card["story"] or (card["id"] if what == "branch_name" else "")
    try:
        out = pattern.format(kind=card["options"]["kind"], story=story, id=card["id"], title=title)
    except (KeyError, IndexError, ValueError):
        raise Refused(f"{what} in config.toml can use {{kind}}, {{story}}, {{id}} and {{title}}, not: {pattern}") from None
    out = " ".join(re.sub(r"\[\s*\]|\(\s*\)", "", out).split())
    if what == "branch_name" and subprocess.run(["git", "check-ref-format", "--branch", out], capture_output=True).returncode:
        raise Refused(f"branch_name in config.toml makes {out}, which git does not take as a branch.")
    return out


def _free_in_old_app(card):
    """Refuse a card the old app has already picked up. Reads its database, never writes."""
    board = config.load().get("old_board")
    if not (card["old_id"] and board):
        return
    con = sqlite3.connect(f"file:{Path(board).expanduser()}?mode=ro", uri=True, timeout=10)
    try:
        row = con.execute("SELECT stage, blocked_reason FROM cards WHERE id=?", (card["old_id"],)).fetchone()
    finally:
        con.close()
    if row and row[0] not in ("inbox", "done") and not row[1]:  # blocked there, it never runs there
        raise Refused(f"The old app has {card['old_id']} at {row[0]}. One card, one app: block it there first.")


@contextmanager
def alone(card_id, patience=600):
    """While a session hands over, nobody edits its card, and the other way round."""
    only_one = session.take(config.card_dir(card_id) / "start.lock", patience=patience)
    if only_one is None:
        raise Refused(f"{card_id} is being changed right now. Run this again in a minute.")
    try:
        yield
    finally:
        only_one.close()


def start(card_id, actor="duet") -> dict:
    """Begin a card, unless someone is starting it right now: the loop and a person often try in
    the same minute, and two starts would make two stories."""
    store.get(card_id)
    path = config.card_dir(card_id) / "start.lock"
    free = session.take(path)
    only_one = free or session.take(path, patience=1)  # an edit, or a look, holds it for an instant
    if only_one is None:
        return store.get(card_id)
    try:
        if not free and store.get(card_id)["state"] not in ("inbox", "assigned"):
            return store.get(card_id)  # it was another start, and that one is done
        return _start(card_id, actor)
    finally:
        only_one.close()


def _start(card_id, actor) -> dict:
    """Every step is skipped when already done, so a failed start can be rerun."""
    card = store.get(card_id)
    if card["state"] not in ("inbox", "assigned"):
        raise Refused(f"{card_id} has already started (it is at {card['state']}).")
    if not card["repo"]:
        raise Refused(f"{card_id} names no repo. Set one: shipyard set {card_id} repo=<key>")
    _free_in_old_app(card)
    store.move(card_id, "assigned", actor)
    if waits_for(card):
        return store.get(card_id)  # the loop starts it when those are far enough
    busy = [c["id"] for c in store.cards() if c["id"] != card_id and session.running(c["id"])]
    if len(busy) >= config.load().get("max_running", 2):
        return store.get(card_id)  # it waits at Assigned; the loop starts it when one ends
    try:
        _stack(card_id)
        _story(card_id)
        _worktrees(card_id)
    except Refused as error:
        store.update(card_id, needs=f"{FAILED}{error}")
        raise
    write_brief(card_id)
    card = store.move(card_id, "planning", actor)
    session.wake(card_id, f"Use the shipyard:card skill to work card {card_id}. "
                          f"Your brief is {config.card_dir(card_id) / 'brief.md'}. Begin with the plan.", actor)
    return card


def before(card) -> list[str]:
    return re.findall(r"s-\d+", str(card["options"].get("after") or ""))


def there(card_id) -> dict | None:
    """A card, or None when there is none by that id."""
    try:
        return store.get(card_id)
    except Refused:
        return None


def waits_for(card) -> list[str]:
    """The cards this one still waits for. Their work is ready to build on from Review on. One that is not there never is."""
    return [i for i in before(card) if not (one := there(i)) or one["state"] not in ("result_ready", "shipping", "done")]


def waiting(card) -> str:
    """The same in words."""
    return ", ".join(i if there(i) else f"{i} (not found)" for i in waits_for(card))


def merged(card) -> bool:
    last = store.events(card["id"], "state")
    return card["state"] == "done" and bool(last) and last[-1]["text"] == "merged"


def _stack(card_id):
    """Start from the branch of the card it is stacked on, while that one has not merged."""
    card = store.get(card_id)
    if not card["options"].get("stack") or card["options"].get("stack_base") or card["worktree"]:
        return
    if not before(card):
        raise Refused("It is stacked but names no card: shipyard set <id> after=s-<n>")
    parent = store.get(before(card)[0])
    below = {p["repo"]: p for p in store.each(parent)}
    shares = [one for one in store.each(card) if one["repo"] in below]
    if not shares:
        raise Refused(f"It is stacked on {parent['id']}, which is in another repo.")
    if merged(parent):
        return
    if parent["state"] == "done" or not parent["branch"]:
        raise Refused(f"It is stacked on {parent['id']}, which ended without merging.")
    bases = {}
    for one in shares:
        if not parent["more"] or (below[one["repo"]]["pr"].get("number") and not store.over(below[one["repo"]])):  # else nothing there to stand on
            bases[one["repo"]] = one["base"]
            store.put(one, base=below[one["repo"]]["branch"])
    if bases:
        store.amend(card_id, {"stack_base": bases})


def stacked(card) -> dict:
    """The real base of each repo that still aims at the branch of the card below."""
    was = card["options"].get("stack_base") or {}
    return was if isinstance(was, dict) else {card["repo"]: was}  # a name alone: from before cards had several repos


def unstack(card_id) -> str | None:
    """Once the card below has merged, aim at the real base. Only a squashed merge needs a rebase."""
    if store.get(card_id)["state"] not in ("inbox", "assigned"):
        return _unstack(card_id)
    only_one = session.take(config.card_dir(card_id) / "start.lock", patience=1)  # it may be starting, or being edited
    if only_one is None:
        return None
    try:
        return _unstack(card_id)
    finally:
        only_one.close()


def _unstack(card_id) -> str | None:
    card = store.get(card_id)
    targets = stacked(card)
    parent = store.get(before(card)[0]) if targets else None
    if not targets:
        return None
    below = {p["repo"]: p for p in store.each(parent)}
    if parent["state"] != "done":
        targets = {k: base for k, base in targets.items() if below[k]["pr"].get("merged")}  # one of its repos can merge first
        if not targets:
            return None
    elif not merged(parent):
        words = f"It is stacked on {parent['id']}, which was closed without merging. Say what should happen."
        if card["needs"] != words:
            store.update(card_id, needs=words)
        return None
    ones, moved = [one for one in store.each(card) if one["repo"] in targets], []
    for one in ones:
        target = targets[one["repo"]]
        repo, old, tip = config.repo(one["space"], one["repo"])["path"], one["base"], below[one["repo"]]["pr"].get("pushed")
        git(repo, "fetch", "--quiet", "origin", target)
        if one["pr"].get("number"):
            host(one).retarget(one["pr"]["number"], target)
        whole = tip and subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", tip, f"origin/{target}"],
                                       capture_output=True).returncode == 0
        if not whole:
            moved.append(f"{within(one, 'in ')}fetch, then `git rebase --onto origin/{target} {tip or old}`")
    for one in ones:  # only once every repo could be read: a failure above starts over
        store.put(one, base=targets[one["repo"]])
    rest = {k: base for k, base in stacked(card).items() if k not in targets}
    store.amend(card_id, {"stack_base": rest} if rest else {}, ("stack_base",))
    aims = " and ".join(dict.fromkeys(targets.values()))
    store.note(card_id, "shipyard", "unstacked", f"{parent['id']} merged, so it now aims at {aims}")
    if moved and card["state"] in (*store.WORKING, "result_ready", "shipping"):
        if card["state"] == "result_ready":
            store.move(card_id, "building", "shipyard", f"{parent['id']} merged below it")
        session.wake(card_id, f"{parent['id']}, the card under yours, has merged, and your base is now {aims}. Its commits "
                              f"are there in another form, so move only your own: {'; '.join(moved)}. Run the tests and, if you had "
                              "handed over a result, hand it over again.", "shipyard")
    return f"now aims at {aims}"


def within(one, word="", after=": ") -> str:
    """Which repo this is about, when the card has more than one."""
    return f"{word}{one['repo']}{after}" if one.get("more") else ""


def _story(card_id):
    card = store.get(card_id)
    settings, want = config.space(card["space"]).get("story"), card["options"]["story"]
    if card["story"] or not settings or want == "none" or (want == "create" and card["options"]["kind"] in store.NO_CODE):
        return
    if want != "create":
        number = re.search(r"(\d+)", str(want))
        if not number:
            raise Refused(f"{want} is not a story id.")
        store.update(card_id, story=f"sc-{number.group(1)}")
        return
    from integrations import shortcut
    story = shortcut.create(settings, store.first_title(card), card["options"]["kind"])
    store.update(card_id, story=story)
    store.note(card_id, "shipyard", "story", f"Created {story}")


def _worktrees(card_id):
    card = store.get(card_id)
    steps = [lambda one: git(config.repo(one["space"], one["repo"])["path"], "fetch", "--quiet", "origin", one["base"])] if card["more"] else []
    for step, one in [(step, one) for step in (*steps, _worktree) for one in store.each(card)]:  # a wrong base is said before any is made
        try:
            step(one)
        except Refused as error:
            raise Refused(f"{within(one)}{error}") from None


def _worktree(card):
    if card["worktree"] and Path(card["worktree"]).exists():
        return
    card_id = card["id"]
    repo = config.repo(card["space"], card["repo"])
    branch = card["branch"] or named(card, repo, "branch_name", slug(store.first_title(card)))
    start, pr = card["base"], str(card["options"].get("review_pr") or "")
    if card["options"]["kind"] == "review" and pr:
        look = host(card).look(int(pr))
        if look["state"] != "open":
            raise Refused(f"Pull request #{pr} is {look['state']}.")
        start, branch = look["source"], f"review/{card_id}/pull-request-{pr}"
        card = store.put(card, base=look["into"])
        git(repo["path"], "fetch", "--quiet", "origin", card["base"])
        if look.get("ref"):  # the host keeps the pull request's head under a name of its own: a fork's branch is not in origin
            start = f"pull-request-{pr}/head"
            git(repo["path"], "fetch", "--quiet", "origin", f"+{look['ref']}:refs/remotes/origin/{start}")
    base = f"origin/{start}"
    if not (card["options"]["kind"] == "review" and pr and look.get("ref")):
        git(repo["path"], "fetch", "--quiet", "origin", start)
    if repo.get("worktree"):
        done = subprocess.run([repo["worktree"], branch, base], capture_output=True, text=True,
                              env={**os.environ, "WT_SRC": repo["path"]}, cwd=repo["path"], timeout=600)
        if done.returncode != 0:
            raise Refused(f"{repo['worktree']} failed: {done.stderr.strip()[-300:]}")
        path = done.stdout.strip().splitlines()[-1]
    else:
        path = str(Path(repo["path"] + "-worktrees") / branch.replace("/", "-"))
        new = [] if git(repo["path"], "branch", "--list", branch) else ["-b"]
        git(repo["path"], "worktree", "add", *([*new, branch, path, base] if new else [path, branch]))
    store.put(card, branch=branch, worktree=path)
    store.note(card_id, "shipyard", "worktree", path, branch=branch)


def write_brief(card_id) -> Path:
    """The lean brief: what was asked, where to work, which commands. How to work is the
    card skill's job, and is not repeated here."""
    card = store.get(card_id)
    o, folder = card["options"], config.card_dir(card_id)
    lines = [f"# {card_id}: {store.first_title(card)}", "", "## What was asked", "",
             textwrap.indent(card["ask"].strip(), "> ", lambda _: True), ""]
    if done := store.changes(card_id):
        lines += [f"This card was changed while it was being worked on, and this is how it stands now. When you hand over, add `--change {done[-1]['data']['n']}`: "
                  "it says that your work fits this version.", ""]
    if o["guidance"]:
        lines += ["Also:", "", textwrap.indent(o["guidance"].strip(), "> ", lambda _: True), ""]
    if config.RULES.exists() and (own := config.RULES.read_text().strip()):
        lines += [f"## {config.person(True)}'s own rules", "", "For all work. Where one clashes with the request above, the request wins. "
                  "None of them lets you approve, push or ship.", "", textwrap.indent(own, "> ", lambda _: True), ""]
    attended = o["autonomy"] == "attended"
    lines += ["## This card", ""]
    if o["kind"] == "review" and o.get("review_pr"):
        lines += [f"- This is a review of pull request #{o['review_pr']}, someone else's change. The worktree is at its head: "
                  f"read `git diff origin/{card['base']}...HEAD`, and the code around it. Change and commit nothing, and write "
                  "nothing on the pull request. The comments worth posting there go in `comments.json`, for the person to post: see "
                  "\"A review card\" in the card skill."]
    if o["kind"] in store.NO_CODE:
        lines += ["- No code comes out of this card, so there is no pull request, review round or test run. The findings are "
                  "`result.md`, the most important first, each with file and line. Hand over with "
                  f"`submit {card_id} result --no-code \"<one line>\"`."]
    if o.get("pair"):
        other = store.get(o["pair"])
        lines += [f"- The other half of this change is {other['id']} in {other['repo']} (\"{other['title']}\")"
                  + (f", at `{other['worktree']}` on `{other['branch']}`" if other["worktree"] else ", not started yet")
                  + f". Read its `plan.md` in `{config.card_dir(other['id'])}` and keep the two in step. Change only your own repo."]
    if o.get("stack_base"):
        lines += [f"- It is stacked: {' and '.join(f'`{c}`' for c in dict.fromkeys(one['base'] for one in store.each(card) if one['repo'] in stacked(card)))} "
                  f"belongs to {before(card)[0]}, which has not merged yet. Leave its commits alone."]
    lines += [f"- Kind: {o['kind']}. " + ("Attended: hand over the plan and stop until it is approved."
                                         if attended else "Autonomous: write the plan, then carry on."),
              f"- Card folder: `{folder}` (plan, result and evidence go here, never in the repo)"]
    if card["more"]:
        lines += ["- This card has more than one repo: see \"More than one repo\" in the card skill. Each has its own worktree, tests and "
                  "pull request, and its own CLAUDE.md, which you read yourself. Change only the repos the work needs."]
    for one in store.each(card) if card["repo"] else []:
        repo, own = config.repo(one["space"], one["repo"]), "  " if card["more"] else ""
        lines += [f"- Repo: {one['repo']}, targeting `{one['base']}`"]
        if one["worktree"]:
            lines += [f"{own}- Worktree: `{one['worktree']}` on branch `{one['branch']}`"]
        shot = repo.get("shot") or f"node {config.ROOT / 'tools' / 'shot.mjs'}"
        lines += [f"{own}- Full test command: `{repo.get('test') or 'find it in the repo'}`",
                  f"{own}- Screenshots: `{shot}`"]
        lines += [f"{own}- {n}" for n in repo.get("notes", [])]
    if card["story"]:
        lines += [f"- Story: {card['story']} (already created; never create another)"]
    wants = [words for key, words in (
        ("unit_tests", "new tests in the pull request"), ("screenshots", "screenshots of any UI change"),
        ("design_doc", "how it works and why it is built that way, short, under `## How it works` in `result.md`"),
        ("rich_story", "the story's description and acceptance criteria filled in"),
        ("test_doc", "how to test it by hand, under `## How to test it` in `result.md`")) if o[key]]
    wants = [w for w in wants if card["story"] or "the story's" not in w]
    if not o["unit_tests"]:
        wants.append("no new test files in the pull request; the full suite still runs")
    if o["kind"] in store.NO_CODE:
        wants = ["the findings"]
    lines += ["", "## Deliver", "", *[f"- {w}" for w in wants], "",
              "## Commands", "", f"`{config.ROOT / 'shipyard'} <command> {card_id}`: see the card skill.", ""]
    path, seen = folder / "brief.md", folder / rules.SEEN
    path.write_text("\n".join(lines))
    if not seen.exists():  # its session is told of every later change
        rules.learned(config.RULES, seen)
    return path
