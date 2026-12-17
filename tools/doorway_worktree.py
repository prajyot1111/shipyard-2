#!/usr/bin/env python3
"""Claude Code's worktree hooks for a doorway whose repo has its own worktree command.

    python3 doorway_worktree.py create <command>     the WorktreeCreate hook
    python3 doorway_worktree.py remove               the WorktreeRemove hook

<command> takes a branch name and prints the new folder last, like `worktree` in config.toml.
Removing keeps anything that exists nowhere else: changed files, or commits on no remote.
"""

import json
import re
import subprocess
import sys


def git(where, *args):
    return subprocess.run(["git", "-C", where, *args], capture_output=True, text=True)


def create(given, command):
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", given["name"]).strip("-")
    done = subprocess.run([command, f"doorway/{name}"], cwd=given["cwd"], stdout=subprocess.PIPE, text=True)
    if done.returncode or not done.stdout.strip():
        sys.exit(f"{command} made no worktree.")
    print(done.stdout.strip().splitlines()[-1])


def remove(given):
    tree = given["worktree_path"]
    branch = git(tree, "branch", "--show-current").stdout.strip()
    if git(tree, "log", "--oneline", "HEAD", "--not", "--remotes").stdout.strip():
        sys.exit(f"Kept {tree}: it has commits that were never pushed.")
    main = git(tree, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    done = git(main, "worktree", "remove", tree)  # git itself refuses when files have changed
    if done.returncode:
        sys.exit(f"Kept {tree}: {done.stderr.strip()}")
    git(main, "worktree", "prune")
    if branch.startswith("doorway/"):
        git(main, "branch", "-D", branch)  # every commit on it is on a remote


if __name__ == "__main__":
    given = json.load(sys.stdin)
    create(given, sys.argv[2]) if sys.argv[1] == "create" else remove(given)
