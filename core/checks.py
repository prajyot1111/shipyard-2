"""Evidence for a result: the test run and the review, each tied to the exact change.

A change is identified by its patch id (the diff against the base, ignoring line offsets),
so a clean rebase keeps its evidence and any real edit needs new evidence.

Review folders are `reviews/1`, `reviews/2`, ... Each is one round, and only the last full
review and the fix check after it ever count. An old round can never block a new one.
"""

import json
import re
import subprocess
from datetime import datetime
from urllib.parse import unquote

from . import config, later, store
from .config import Refused
from .work import git, within

SERIOUS = ("critical", "high", "medium")
UI = re.compile(r"\.(tsx|jsx|css|scss|less|html|vue|svelte)$")


def base_ref(card) -> str:
    return f"origin/{card['base']}"


def head(card) -> str:
    return git(card["worktree"], "rev-parse", "HEAD")


def ref(card) -> str:
    """The commit the card is at. With several repos, the commit in each."""
    return " ".join(f"{one['repo']}:{head(one)}" for one in store.each(card)) if card["more"] else head(card)


def commits(one) -> bool:
    return bool(git(one["worktree"], "rev-list", "--max-count=1", f"{base_ref(one)}..HEAD"))


def going(card) -> list[dict]:
    """The card in each repo it changes, without those whose pull request has merged, or that it goes on without."""
    if not card["more"]:
        return [] if store.over(card) else [card]
    return [one for one in store.each(card) if not store.over(one) and (one["pr"].get("number") or commits(one))]


def merged_there(card) -> bool:
    """Its pull requests merged on the code host and nothing is left to send: approving finishes it as merged."""
    return not going(card) and any(one["pr"].get("merged") for one in store.each(card))


def stranded(card) -> list[dict]:
    """Repos whose pull request merged before the last commits here were sent to it."""
    return [one for one in store.each(card) if one["pr"].get("merged") and one["pr"].get("pushed")
            and git(one["worktree"], "rev-list", "--max-count=1", f"{one['pr']['pushed']}..HEAD")]


def none_stranded(card):
    if late := stranded(card):
        one = late[0]
        raise Refused(f"{within(one)}Pull request #{one['pr']['number']} has merged, so the commits after {one['pr']['pushed'][:10]} cannot go out with it. "
                      f"They need a card of their own: keep them on another branch (git branch later/{card['id']}), then take them off this one "
                      f"(git reset --keep {one['pr']['pushed'][:10]}), and tell the person.")


def _same(record, card) -> bool:
    """Whether this evidence is about exactly the change as it is now."""
    had = record.get("patches") or {card["repo"]: record["patch"]}  # evidence from before cards had several repos
    return all(had.get(one["repo"]) == patch(one) for one in going(card))


def _diff(card, since=None) -> str:
    """The change. With several repos, each path starts with its repo."""
    out = []
    for one in store.each(card):
        span = f"{since[one['repo']]}..HEAD" if since else f"{base_ref(one)}...HEAD"
        named = [f"--src-prefix=a/{one['repo']}/", f"--dst-prefix=b/{one['repo']}/"] if card["more"] else []
        out.append(git(one["worktree"], "diff", *named, span))
    return "\n".join(filter(None, out))


def patch(card) -> str:
    diff = subprocess.run(["git", "-C", card["worktree"], "diff", f"{base_ref(card)}...HEAD"],
                          capture_output=True, timeout=180)
    out = subprocess.run(["git", "patch-id", "--stable"], input=diff.stdout, capture_output=True, timeout=180)
    return (out.stdout.decode().split() or [""])[0]


def clean(card):
    if git(card["worktree"], "status", "--porcelain"):
        raise Refused(f"{within(card)}The worktree has uncommitted changes. Commit or remove them first.")
    here = git(card["worktree"], "rev-parse", "--abbrev-ref", "HEAD")
    if here != card["branch"]:
        raise Refused(f"{within(card)}The worktree is on {here}, not {card['branch']}.")


def _all_clean(card):
    for one in store.each(card):
        clean(one)


# --- tests ---

def test_all(card_id, command=None, accept=None, only=None) -> dict:
    """Run the full tests of every repo the card changes, or of one of them, and keep the evidence."""
    card = store.get(card_id)
    if only and only not in [one["repo"] for one in store.each(card)]:
        raise Refused(f"{card_id} has no repo {only}. It has {store.names(card)}.")
    if command and card["more"] and not only:
        raise Refused("Say which repo the command is for: --repo <key>")
    jobs = []
    for one in [c for c in going(card) if only in (None, c["repo"])]:
        line = command or config.repo(one["space"], one["repo"]).get("test")
        if not line:
            raise Refused(f"{within(one)}This repo has no test command set. Add one: test <id> "
                          f"{'--repo ' + one['repo'] + ' ' if card['more'] else ''}--command \"...\"")
        jobs.append((one, line))
    if not jobs:
        raise Refused("No repo of this card has commits yet, so there is nothing to test.")
    if not card["more"]:
        return run_tests(card_id, jobs[0][1], accept)
    path = config.card_dir(card_id) / "evidence" / "tests.json"
    for one, line in jobs:
        made = _run(one, line, accept)
        runs = {**((_read(path) or {}).get("runs") or {}), one["repo"]: made}
        path.write_text(json.dumps({
            "runs": runs, "exit": next((r["exit"] for r in runs.values() if r["exit"]), 0),
            "accepted": next((r["accepted"] for r in runs.values() if r["accepted"]), None),
            "tail": [f"{key}: {(r['tail'] or ['no output'])[-1]}" for key, r in runs.items()]}, indent=2))
    mine = [runs[one["repo"]] for one, _ in jobs]
    return {"exit": next((r["exit"] for r in mine if r["exit"]), 0), "logs": [r["log"] for r in mine],
            "tail": [f"{one['repo']}: {line}" for one, _ in jobs for line in runs[one["repo"]]["tail"]]}


def run_tests(card_id, command, accept=None) -> dict:
    """The tests of a card with one repo."""
    record = _run(store.get(card_id), command, accept)
    (config.card_dir(card_id) / "evidence" / "tests.json").write_text(json.dumps(record, indent=2))
    return record


def _run(card, command, accept) -> dict:
    """Run the command in the worktree and keep its output and exit code as evidence."""
    clean(card)
    card_id, folder = card["id"], config.card_dir(card["id"]) / "evidence"
    folder.mkdir(exist_ok=True)
    log = folder / (f"tests-{card['repo']}.log" if card["more"] else "tests.log")
    record = {"head": head(card), "patch": patch(card), "command": command, "log": log.name,
              "at": datetime.now().isoformat(timespec="seconds")}
    with open(log, "w") as out:
        done = subprocess.run(command, shell=True, cwd=card["worktree"], stdout=out, stderr=subprocess.STDOUT)
    record |= {"exit": done.returncode, "accepted": accept if done.returncode or not card["more"] else None,
               "tail": log.read_text(errors="replace").strip().splitlines()[-3:]}
    store.note(card_id, "session", "tests", f"{within(card)}exit {done.returncode}", **record)
    return record


# --- review ---

def _rounds(card_id) -> list:
    folder = config.card_dir(card_id) / "reviews"
    return sorted((p for p in folder.glob("*") if p.name.isdigit()), key=lambda p: int(p.name))


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def prepare_review(card_id, fixes=False):
    """Make the next round's folder, with the diff a fresh reviewer (or the verifier) reads."""
    card = store.get(card_id)
    _all_clean(card)
    rounds = _rounds(card_id)
    since = None
    if fixes:
        if not rounds:
            raise Refused("There is no review yet, so there are no fixes to check.")
        last = _read(rounds[-1] / "round.json")
        since = last.get("heads") or {card["repo"]: last["head"]}
    folder = config.card_dir(card_id) / "reviews" / str(len(rounds) + 1)
    folder.mkdir(parents=True)
    (folder / "diff.patch").write_text(_diff(card, since) + "\n")
    repos = store.each(card)
    (folder / "round.json").write_text(json.dumps(
        {"kind": "fixes" if fixes else "full", "head": ref(card), "heads": {one["repo"]: head(one) for one in repos},
         "patches": {one["repo"]: patch(one) for one in repos}, "worktrees": {one["repo"]: one["worktree"] for one in repos}, "since": since}))
    store.note(card_id, "session", "review", f"round {folder.name}", scope="fixes" if fixes else "full")
    return folder


def review_state(card) -> dict:
    """What the last full review and any fix check after it say. Raises with the one next step."""
    rounds = [(p, _read(p / "round.json") or {}) for p in _rounds(card["id"])]
    full = next((i for i in range(len(rounds) - 1, -1, -1) if rounds[i][1].get("kind") == "full"), None)
    if full is None:
        raise Refused("There is no review yet. Run: review, then the reviewer and verifier agents.")
    folder, _ = rounds[full]
    findings = _read(folder / "findings.json")
    if not isinstance(findings, list):
        raise Refused(f"{folder}/findings.json is missing or is not a list. The reviewer agent writes it.")
    verdicts = _read(folder / "verdicts.json") or {}
    if findings and not isinstance(verdicts, dict):
        raise Refused(f"{folder}/verdicts.json must map each finding id to its verdict.")
    missing = [f["id"] for f in findings if f["id"] not in verdicts]
    if missing:
        raise Refused(f"The verifier has not judged {', '.join(missing)} ({folder}/verdicts.json).")
    real = [f for f in findings if verdicts[f["id"]].get("verdict") != "refuted"]
    answers = _read(folder / "answers.json") or {}
    open_ones = [f["id"] for f in real if f["severity"] in SERIOUS
                 and answers.get(f["id"], {}).get("did") not in ("fixed", "declined", "no_code")]
    if open_ones:
        raise Refused(f"Answer {', '.join(open_ones)} in {folder}/answers.json: "
                      'did is "fixed", "declined" or "no_code", with a why.')
    last_folder, last = rounds[-1]
    if not _same(last, card):
        raise Refused("The change is different from the one last reviewed. Run: review --fixes, "
                      "then the verifier agent on that round.")
    if last["kind"] == "fixes":
        verdict = _read(last_folder / "verdicts.json") or {}
        if verdict.get("ok") is not True:
            raise Refused(f"The fix check in {last_folder} has not passed: "
                          f"{verdict.get('problems') or 'no verdicts.json yet'}.")
    return {"round": folder.name, "findings": findings, "verdicts": verdicts, "answers": answers}


# What the Dashboard opens from a card's evidence/ and reviews/ folders.
SHOWN = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
TEXT = {".txt", ".log", ".json", ".md", ".py", ".patch", ".sh", ".sql", ".csv"}
OWN = {"plan.md", "result.md", "brief.md", "settings.json", "replies.json", "review-inbox.json", "runner.log", "comments.json", "news.txt", "rules-seen.md"}


def readable(card_id, what):
    """Refuse a plan or result that sends the person to a card file they cannot open. They read pages, not files."""
    folder = config.card_dir(card_id)
    text = (folder / f"{what}.md").read_text(errors="replace")
    for path in sorted(p for p in folder.iterdir() if p.is_file() and p.name not in OWN and not p.name.startswith("preview-")):
        # The same name in a repo, such as docs/design.md, is something else.
        if re.search(rf"(?:(?<![\w./-])|(?<=[\s`(]\./)|{re.escape(str(folder))}/|cards/{card_id}/){re.escape(path.name)}(?![\w/-])", text):
            raise Refused(f"{what}.md names {path.name}, which {config.person()} cannot open. Put what it says into {what}.md: how the "
                          "change works under \"## How it works\", steps for later under \"## After this ships\", text to paste "
                          "in a ```copy block. Then take the file's name out.")
    for link in re.findall(r"\]\(((?:evidence|reviews)/[^)\s#]+)", text):
        path = folder / unquote(link)
        if not path.is_file() or path.suffix.lower() not in SHOWN | TEXT:
            raise Refused(f"{what}.md links to {link}, which {'does not exist' if not path.is_file() else 'the page cannot open'}. "
                          "Fix the link, or say it in words.")
    if what == "result" and re.search(r"^## after this ships\s*$", text, re.M | re.I) and not later.read(text):
        raise Refused('"## After this ships" in result.md needs one "### <what to do>" for each step.')


def _moved(one):
    """Refuse a branch that still stands on a base the card no longer has: the old base's commits would go out with it."""
    for change in store.changes(one["id"]):
        old = change["data"].get("bases", {}).get(one["repo"])
        if not old or subprocess.run(["git", "-C", one["worktree"], "merge-base", "--is-ancestor", old["from"], "HEAD"], capture_output=True).returncode:
            continue
        if git(one["worktree"], "rev-list", "--max-count=1", old["from"], "--not", base_ref(one)):
            raise Refused(f"{within(one)}The base is {one['base']} now, and the branch still holds commits of {old['was']}. Move only your own: "
                          f"git rebase --onto {base_ref(one)} {old['from'][:12]}. Then test and review again.")


def result_ok(card) -> dict:
    """Everything a result must have, checked in one place. Each refusal names one next step."""
    _all_clean(card)
    folder = config.card_dir(card["id"])
    for one in store.each(card):
        git(one["worktree"], "fetch", "--quiet", "origin", one["base"])
    for one in store.each(card):
        _moved(one)
    repos = going(card)
    if not any(commits(one) for one in repos):
        raise Refused("There are no commits to ship. If that is right, use: submit result --no-code <why>")
    for one in repos:
        if card["more"] and not commits(one):
            raise Refused(f"{within(one)}Pull request #{one['pr']['number']} has nothing in it that {one['base']} lacks. If it has merged, wait for the "
                          f"next check. If the change was taken out, ask the person to decline it, then run: drop {card['id']} {one['repo']}")
        merge = subprocess.run(["git", "-C", one["worktree"], "merge-tree", "--write-tree",
                                base_ref(one), "HEAD"], capture_output=True, text=True)
        if merge.returncode != 0:
            raise Refused(f"{within(one)}The branch conflicts with {one['base']}. Rebase, then test and review again.")
    review = review_state(card)
    tests = _read(folder / "evidence" / "tests.json")
    runs = (tests or {}).get("runs") or {card["repo"]: tests}
    for one in repos:
        ran = runs.get(one["repo"])
        if not ran or ran["patch"] != patch(one):
            raise Refused(f"{within(one)}The full tests have not run on this exact change. Run: test")
        if ran["exit"] != 0 and not ran["accepted"]:
            raise Refused(f"{within(one)}The tests failed. Fix them, or if the failures are not from this change, prove it "
                          f"on the base and run: test{within(one, ' --repo ', '')} --accept-failures <why>")
    result = folder / "result.md"
    if not result.exists() or "## Risk" not in result.read_text():
        raise Refused(f"{result} is missing, or has no '## Risk' section.")
    if card["options"]["screenshots"]:
        touched = [f for one in repos for f in git(one["worktree"], "diff", "--name-only", f"{base_ref(one)}...HEAD").splitlines()]
        shots = [p for p in (folder / "evidence").glob("*") if p.suffix in (".png", ".jpg")]
        if any(UI.search(f) for f in touched) and not shots and "No screenshot:" not in result.read_text():
            raise Refused("This changes the UI and has no screenshot in evidence/. Take one, or write "
                          "'No screenshot: <why>' in result.md.")
    return {"tests": tests, "review": review}
