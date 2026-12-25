"""Keeping this copy of Shipyard close to the public one.

The code is shared and the setup is personal: settings, rules, cards and logs are files git ignores, so an update never
touches them. `look` says how far this copy has drifted: what is new there, and which shared files were changed here.
`run` brings the new version in, tested first, and goes back on its own when anything is wrong.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from . import config
from .config import Refused

BEFORE = "refs/shipyard/before-update"  # where the last update started from
LIAISON = ("plugin/skills/liaison/", "docs/WORKING.md", "core/liaison.py", "core/standing.py")


def _git(*args, where=None, ok=True) -> str:
    done = subprocess.run(["git", "-C", str(where or config.ROOT), *args], capture_output=True, text=True, timeout=180)
    if ok and done.returncode:
        raise Refused(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout.strip()


def look(fetch=True) -> dict:
    """{behind, new, settings, mine, loose}, or {why} when there is nothing to compare with."""
    if "origin" not in _git("remote").split():
        return {"why": "this copy has no public version to compare with (git remote add origin <address>)"}
    if fetch:
        try:
            _git("fetch", "--quiet", "origin", "main")
        except (Refused, subprocess.TimeoutExpired):
            return {"why": "the public version could not be read just now"}
    if not _git("merge-base", "HEAD", "origin/main", ok=False):
        return {"why": "this copy does not come from the public version, so it cannot be compared"}
    news = [line[3:] for line in _git("diff", "-U0", "HEAD...origin/main", "--", "CHANGELOG.md").splitlines() if line.startswith("+- ")]
    changed = _git("diff", "--name-only", "origin/main...HEAD").splitlines()
    differs = set(_git("diff", "--name-only", "HEAD", "origin/main").splitlines())  # one that was taken in there is no drift any more
    return {"behind": int(_git("rev-list", "--count", "HEAD..origin/main")), "new": news,
            "settings": [n for n in news if "**Settings:**" in n],
            "mine": [f for f in changed if f in differs], "loose": _git("diff", "--name-only", "HEAD").splitlines()}


def words(seen) -> list[str]:
    """The drift, a line for each kind."""
    if "why" in seen:
        return [f"updates: {seen['why']}"]
    out = [f"{seen['behind']} update{'' if seen['behind'] == 1 else 's'} behind the public version: ./shipyard update"] if seen["behind"] else []
    if files := [*seen["mine"], *(f for f in seen["loose"] if f not in seen["mine"])]:
        out.append(f"{len(files)} shared file{'' if len(files) == 1 else 's'} changed here and not in the public version: {', '.join(files[:8])}"
                   f"{' and more' if len(files) > 8 else ''}. Offer the change there (CONTRIBUTING.md), or make it a setting")
    return out or ["the same as the public version"]


def _tested(target):
    """The new version, tried in a folder of its own before this copy becomes it."""
    tree = Path(tempfile.mkdtemp(prefix="shipyard-update-")) / "new"
    _git("worktree", "add", "--quiet", "--detach", str(tree), target)
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SHIPYARD_", "GIT_"))}
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "tests"], cwd=tree, env=env, capture_output=True, text=True, timeout=1800)
        if done.returncode:
            raise Refused(f"The new version's tests fail on this computer, so nothing was changed:\n{done.stderr.strip()[-1500:]}")
    finally:
        _git("worktree", "remove", "--force", str(tree), ok=False)
        shutil.rmtree(tree.parent, ignore_errors=True)


def _ready():
    if Path(_git("rev-parse", "--path-format=absolute", "--git-common-dir")) != config.ROOT / ".git" or _git("branch", "--show-current") != "main":
        raise Refused("Update the main Shipyard folder, on its main branch. This is another checkout.")


def run() -> list[str]:
    _ready()
    seen = look()
    if "why" in seen:
        raise Refused(f"Not updated: {seen['why']}.")
    if seen["loose"]:
        raise Refused(f"These shared files were changed here and never committed: {', '.join(seen['loose'])}. The builder commits them, or puts them back, first.")
    if not seen["behind"]:
        return words(seen)
    merged = subprocess.run(["git", "-C", str(config.ROOT), "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", "origin/main"],
                            capture_output=True, text=True)
    tree, *clash = merged.stdout.split()
    if merged.returncode:
        raise Refused(f"The same lines changed here and in the public version: {', '.join(clash)}. Nothing was changed. The builder brings the two together: "
                      "\"Updating\" in its skill.")
    was = _git("rev-parse", "HEAD")
    if tree == _git("rev-parse", "origin/main^{tree}"):
        target = _git("rev-parse", "origin/main")  # nothing of its own is left, so it is the public version again
    else:
        # Its own name, for a computer where git has none. This commit stays here.
        target = _git("-c", "user.name=Shipyard", "-c", "user.email=update@shipyard.invalid", "commit-tree", tree, "-p", was, "-p", "origin/main", "-m", "Update from the public version")
    _tested(target)
    if config.CONFIG.exists():
        kept = config.DATA / "backups" / f"config-before-update-{datetime.now():%Y-%m-%d-%H%M%S}.toml"
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(config.CONFIG, kept)
    _git("update-ref", BEFORE, was)
    _git("reset", "--quiet", "--keep", target)
    return [f"updated: {n}" for n in seen["new"]] + _settle(was) + words(look(fetch=False)) + ["to go back: ./shipyard update --undo"]


def undo() -> list[str]:
    _ready()
    was = _git("rev-parse", "--verify", "--quiet", BEFORE, ok=False)
    if not was:
        raise Refused("There is no update to undo.")
    if _git("diff", "--name-only", "HEAD"):
        raise Refused("There are changes that were never committed. Commit them first.")
    if mine := _git("log", "--format=%h %s", "--no-merges", "HEAD", "--not", was, "origin/main"):
        raise Refused(f"These were committed here since the update and would go too. The builder moves them first:\n{mine}")
    now = _git("rev-parse", "HEAD")
    _git("reset", "--quiet", "--keep", was)
    _git("update-ref", "-d", BEFORE)
    return ["back to the version before the last update", *_settle(now)]


def _settle(was) -> list[str]:
    """Start what changed again. In new processes: this one still holds the old code."""
    changed, out, tool = _git("diff", "--name-only", was, "HEAD").splitlines(), [], str(config.ROOT / "shipyard")

    def do(says, *command):
        done = subprocess.run(command, cwd=config.ROOT, capture_output=True, text=True, timeout=600)
        out.append(says + (done.stdout.strip() if says.endswith(": ") else "") if not done.returncode else f"FIX {' '.join(command)}: {(done.stderr or done.stdout).strip()[-300:]}")
    if "package-lock.json" in changed:
        do("installed its packages", "npm", "install")
    from . import liaison, service
    if any(service.state(label) for label in service.PARTS.values()):
        do("restarted the Dashboard and the loop", sys.executable, tool, "service", "install")
    if any(f.startswith(LIAISON) for f in changed) and (config.DATA / "liaison.json").exists() and liaison.status() != "off":
        do("a fresh liaison, which reads the new version: ", sys.executable, tool, "liaison", "replace")
    if config.CONFIG.exists():
        done = subprocess.run([sys.executable, tool, "flow"], cwd=config.ROOT, capture_output=True, text=True, timeout=600)
        out += [f"settings to look at: {line.strip()}" for line in (done.stdout + done.stderr).splitlines() if "FIX" in line or line.startswith("shipyard:")]
    return out
