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
from .work import git

SERIOUS = ("critical", "high", "medium")
UI = re.compile(r"\.(tsx|jsx|css|scss|less|html|vue|svelte)$")


def base_ref(card) -> str:
    return f"origin/{card['base']}"


def head(card) -> str:
    return git(card["worktree"], "rev-parse", "HEAD")


def patch(card, since=None) -> str:
    diff = subprocess.run(["git", "-C", card["worktree"], "diff", f"{base_ref(card)}...HEAD"],
                          capture_output=True, timeout=180)
    out = subprocess.run(["git", "patch-id", "--stable"], input=diff.stdout, capture_output=True, timeout=180)
    return (out.stdout.decode().split() or [""])[0]


def clean(card):
    if git(card["worktree"], "status", "--porcelain"):
        raise Refused("The worktree has uncommitted changes. Commit or remove them first.")
    here = git(card["worktree"], "rev-parse", "--abbrev-ref", "HEAD")
    if here != card["branch"]:
        raise Refused(f"The worktree is on {here}, not {card['branch']}.")


# --- tests ---

def run_tests(card_id, command, accept=None) -> dict:
    """Run the command in the worktree and keep its output and exit code as evidence."""
    card = store.get(card_id)
    clean(card)
    folder = config.card_dir(card_id) / "evidence"
    folder.mkdir(exist_ok=True)
    log = folder / "tests.log"
    record = {"head": head(card), "patch": patch(card), "command": command,
              "at": datetime.now().isoformat(timespec="seconds")}
    with open(log, "w") as out:
        done = subprocess.run(command, shell=True, cwd=card["worktree"], stdout=out, stderr=subprocess.STDOUT)
    record |= {"exit": done.returncode, "accepted": accept,
               "tail": log.read_text(errors="replace").strip().splitlines()[-3:]}
    (folder / "tests.json").write_text(json.dumps(record, indent=2))
    store.note(card_id, "session", "tests", f"exit {done.returncode}", **record)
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
    clean(card)
    rounds = _rounds(card_id)
    since = None
    if fixes:
        if not rounds:
            raise Refused("There is no review yet, so there are no fixes to check.")
        since = _read(rounds[-1] / "round.json")["head"]
    folder = config.card_dir(card_id) / "reviews" / str(len(rounds) + 1)
    folder.mkdir(parents=True)
    span = f"{since}..HEAD" if fixes else f"{base_ref(card)}...HEAD"
    (folder / "diff.patch").write_text(git(card["worktree"], "diff", span) + "\n")
    (folder / "round.json").write_text(json.dumps(
        {"kind": "fixes" if fixes else "full", "head": head(card), "patch": patch(card), "since": since}))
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
    if last["patch"] != patch(card):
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
OWN = {"plan.md", "result.md", "brief.md", "settings.json", "replies.json", "review-inbox.json", "runner.log"}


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


def result_ok(card) -> dict:
    """Everything a result must have, checked in one place. Each refusal names one next step."""
    clean(card)
    folder = config.card_dir(card["id"])
    git(card["worktree"], "fetch", "--quiet", "origin", card["base"])
    if not git(card["worktree"], "rev-list", "--max-count=1", f"{base_ref(card)}..HEAD"):
        raise Refused("There are no commits to ship. If that is right, use: submit result --no-code <why>")
    merge = subprocess.run(["git", "-C", card["worktree"], "merge-tree", "--write-tree",
                            base_ref(card), "HEAD"], capture_output=True, text=True)
    if merge.returncode != 0:
        raise Refused(f"The branch conflicts with {card['base']}. Rebase, then test and review again.")
    review = review_state(card)
    tests = _read(folder / "evidence" / "tests.json")
    if not tests or tests["patch"] != patch(card):
        raise Refused("The full tests have not run on this exact change. Run: test")
    if tests["exit"] != 0 and not tests["accepted"]:
        raise Refused("The tests failed. Fix them, or if the failures are not from this change, prove it "
                      "on the base and run: test --accept-failures <why>")
    result = folder / "result.md"
    if not result.exists() or "## Risk" not in result.read_text():
        raise Refused(f"{result} is missing, or has no '## Risk' section.")
    if card["options"]["screenshots"]:
        touched = git(card["worktree"], "diff", "--name-only", f"{base_ref(card)}...HEAD").splitlines()
        shots = [p for p in (folder / "evidence").glob("*") if p.suffix in (".png", ".jpg")]
        if any(UI.search(f) for f in touched) and not shots and "No screenshot:" not in result.read_text():
            raise Refused("This changes the UI and has no screenshot in evidence/. Take one, or write "
                          "'No screenshot: <why>' in result.md.")
    return {"tests": tests, "review": review}
