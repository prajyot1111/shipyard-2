"""Tidy up after a card is done: its sessions, its worktree, its branch.

The session stops at once. Once no worktree of the card is left, every session it had is taken off Claude Code's list,
so the app does not keep them as offline rows; their conversations are kept. A merged card's worktree and local branch go with it. Any other
worktree is kept for a week, and its branch for good. Nothing that exists only here is ever
deleted: changed files, or commits the pull request did not have, keep their worktree and say so.
"""

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, session, store, work
from .config import Refused


def _merged(card) -> str | None:
    """The commit its pull request was merged at, or None."""
    if not card["pr"].get("number"):
        return None
    look = work.host(card).look(card["pr"]["number"])
    return (look["head"] or card["pr"].get("pushed") or "?") if look["state"] == "merged" else None


def in_use(one) -> str | None:
    return _in_use(one, Path(one["worktree"]).resolve(), config.repo(one["space"], one["repo"]))


def _in_use(card, tree, repo) -> str | None:
    """Why this worktree cannot go yet: someone is in it, or it is the one being served."""
    active = repo.get("active")
    if active and (pointer := Path(active).expanduser()).exists():
        target = pointer.resolve() if pointer.is_symlink() or pointer.is_dir() else pointer.parent / pointer.read_text().strip()
        if target.resolve() == tree:
            return "it is the one the dev stack is serving"
    for row in json.loads(session.claude(card, "agents", "--json") or "[]"):
        if row.get("pid") and Path(row.get("cwd") or "/").resolve().is_relative_to(tree):
            return f"the session {row.get('name')} is open in it"
    return None


def tidy(card) -> str | None:
    """One card. Every step looks at what is there first, so running it again is safe."""
    session.stop(card)
    said = list(map(_tidy, store.each(card)))
    if not any(one["worktree"] for one in store.each(store.get(card["id"]))):
        said.append(_forget(card))
    return "; ".join(filter(None, said)) or None


FORGOT = "took its sessions off Claude Code's list"


def _forget(card) -> str | None:
    """Every session the card had, once its worktrees are gone. Once."""
    if FORGOT in [e["text"] for e in store.events(card["id"], "tidied")]:
        return None
    had = {card["session"], *(e["text"] for e in store.events(card["id"], "session_started"))}
    try:
        gone = session.remove(card, had)
    except (Refused, ValueError) as error:
        return f"could not take its sessions off Claude Code's list ({error})"
    store.note(card["id"], "shipyard", "tidied", FORGOT)
    return f"{FORGOT}: {', '.join(gone)}" if gone else None


def _tidy(card) -> str | None:
    """Its worktree in one repo."""
    if not card["worktree"]:
        return None
    tree, repo, merged = Path(card["worktree"]).resolve(), config.repo(card["space"], card["repo"]), _merged(card)
    days = config.load().get("keep_days", 7)
    done = datetime.fromisoformat(store.events(card["id"], "state")[-1]["at"])
    if not merged and datetime.now(timezone.utc) - done < timedelta(days=days):
        return None
    if tree.exists():
        if why := _in_use(card, tree, repo):
            return _kept(card, why)
        if work.git(tree, "status", "--porcelain"):
            return _kept(card, "it has files that were never committed")
        here = work.git(tree, "rev-parse", "HEAD")
        if merged and not here.startswith(merged) and not merged.startswith(here):
            extra = subprocess.run(["git", "-C", str(tree), "merge-base", "--is-ancestor", "HEAD", merged],
                                   capture_output=True).returncode
            if extra:
                return _kept(card, "it has commits that were not in the merged pull request")
        take_down(repo, tree)
    work.git(repo["path"], "worktree", "prune")
    gone = f"removed the worktree {tree}"
    if merged and work.git(repo["path"], "branch", "--list", card["branch"]):
        work.git(repo["path"], "branch", "-D", card["branch"])
        gone += f" and the local branch {card['branch']}"
    store.put(card, worktree=None)
    store.note(card["id"], "shipyard", "tidied", gone)
    return gone


def take_down(repo, tree):
    """Remove a worktree. Git refuses one with files that were never committed."""
    for command in repo.get("before_remove", []):  # a preview still serving this worktree, say
        subprocess.run([*command, str(tree)], capture_output=True, timeout=120)
    work.git(repo["path"], "worktree", "remove", str(tree))


def _kept(card, why) -> str:
    text = f"kept the worktree {card['worktree']}: {why}"
    if text not in [e["text"] for e in store.events(card["id"], "tidied")]:
        store.note(card["id"], "shipyard", "tidied", text)
    return text


def once() -> list[str]:
    out = []
    for card in store.cards("done"):
        trees = any(one["worktree"] for one in store.each(card))
        tidied = [e["text"] for e in store.events(card["id"], "tidied")]
        if trees or (card["session"] and FORGOT not in tidied):  # cards done before this change get it too, once
            try:
                if said := tidy(card):
                    out.append(f"{card['id']}: {said}")
                elif not trees and not tidied:
                    store.note(card["id"], "shipyard", "tidied", "stopped its session")
            except (Refused, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                out.append(f"{card['id']}: could not tidy ({error})")
    return out


def idle() -> list[str]:
    """Stop sessions nobody has used for a while. The next message starts them again. Drop the app
    link of one that ended in some other way."""
    out, limit = [], 60 * config.load().get("idle_minutes", 120)
    for card in store.cards():
        path = session.transcript(card)
        if not path or session.running(card["id"]):
            continue
        quiet = datetime.now().timestamp() - path.stat().st_mtime
        # Older than a day: stopped long ago, and not worth asking Claude Code about every time.
        unused = limit < quiet < limit + 86400
        row = session.live(card) if unused or card["app"] else None
        if row is None and card["app"]:
            store.update(card["id"], app=None)
        elif row and unused and row.get("state") != "working":
            session.stop(card)
            out.append(f"{card['id']}: stopped its idle session")
    return out
