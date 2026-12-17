#!/usr/bin/env python3
"""Is what would go to Shipyard's public repo fit to be public? python3 tools/outgoing.py [<branch>] [--text <file>]

Reads every commit the branch (or this one) has and the public version lacks: each line it adds, even one a later commit
takes out, file names, commit messages and addresses. --text reads the pull request's title and text as well. It stops at
a private word, a secret that gitleaks knows, an address that is not a GitHub no-reply one, or a file it cannot read.
It sends nothing.

Private words are in `work/private-words.txt`, which git ignores: one regular expression a line, such as your company, clients,
colleagues and repos. After " => " comes a phrase where the word is fine.

`tools/pre-push` is a git hook that runs this before every push from this folder (--push).
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = "dashboard/static/vendor/"
# The published releases, byte for byte: mermaid 12.4.1 and marked 18.4.2. gitleaks takes some of their code for keys,
# so these two are checked against this instead. A new version needs its own line here.
PUBLISHED = {"mermaid.min.js": "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820",
             "marked.esm.js": "04084ba8bdd3c68a4aa98b15159f931efa5177cfc2347e9924eda880c174fe8f"}
PUBLIC = re.compile(r"(@users\.noreply\.github\.com|^noreply@github\.com)$")


def git(*args) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def words() -> list[tuple]:
    main = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()).parent
    path = main / "work" / "private-words.txt"
    if not path.exists():
        sys.exit(f"{path} is missing, so private words cannot be checked. List your company, clients, colleagues and repos there, one a line.")
    out = []
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            word, _, fine = line.partition(" => ")
            out.append((re.compile(word.strip(), re.I), fine.strip()))
    return out or sys.exit(f"{path} is empty.")


def private(lines, listed) -> list[str]:
    """`lines` are (where, text)."""
    return [f"{where}: {word.pattern}" for where, line in lines for word, fine in listed if word.search(line.replace(fine, "") if fine else line)]


def added(span) -> tuple[list, list]:
    """Everything the commits would make public, as (where, text), and the files that are not text."""
    out, blind, sha, path, left, message = [], [], "", "", 0, False
    for raw in git("log", "-m", "-p", "-U0", "--no-color", "--no-ext-diff", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", "--format=%x00%h%x00%B%x01", *span).split(b"\n"):
        line = raw.decode(errors="replace")
        if line.startswith("\0"):
            _, sha, line = line.split("\0", 2)
            message, left = True, 0
        if message:
            message = not line.endswith("\1")
            out.append((f"{sha} message", line.strip("\1")))
            continue
        if left and line[:1] in "+-\\":
            left -= line[:1] != "\\"
            if line[:1] == "+" and not path.startswith(VENDOR):
                out.append((f"{sha} {path}", line[1:]))
            continue
        left = 0
        if line.startswith("diff --git "):
            path = line.rpartition(" b/")[2].strip('"')
            out.append((f"{sha} file name", path))
        elif line.startswith("Binary files "):
            blind.append(f"{sha} {path}")
        elif m := re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", line):
            left = int(m[1] or 1) + int(m[2] or 1)
    return out, blind


def check(tip, text=None):
    """Stop with every problem found, or return how many commits are fit to go."""
    span = [tip, "--not", "origin/main"]
    commits = git("log", "--format=%h%x00%ae%x00%ce", *span).decode().splitlines()
    trouble = [f"{sha}: committed as {who}, which would be public. Use your GitHub no-reply address" for sha, *both in (c.split("\0") for c in commits)
               for who in dict.fromkeys(both) if not PUBLIC.search(who)]
    lines, blind = added(span)
    if text:
        lines += [(f"{Path(text).name}:{n}", line) for n, line in enumerate(Path(text).read_text().splitlines(), 1)]
    trouble += [f"{name}: not a text file, so a person has to look at it" for name in blind]
    trouble += private(lines, words())
    for name, known in PUBLISHED.items():
        if hashlib.sha256(git("show", f"{tip}:{VENDOR}{name}")).hexdigest() != known:
            trouble.append(f"{VENDOR}{name} is not the published release it should be")
    if commits:
        trouble += secrets(tip)
    if trouble:
        sys.exit("Not fit to be public:\n" + "\n".join(trouble[:40]) + (f"\nand {len(trouble) - 40} more" if len(trouble) > 40 else ""))
    return len(commits)


def secrets(tip) -> list[str]:
    if not shutil.which("gitleaks"):
        return ["gitleaks is not installed, so secrets were not looked for: github.com/gitleaks/gitleaks"]
    done = subprocess.run(["gitleaks", "git", ".", "--no-banner", "--redact", "--verbose", "--config", str(ROOT / "tools" / "gitleaks.toml"),
                           "--log-opts", f"{tip} --not origin/main"], capture_output=True, text=True)
    return [f"gitleaks:\n{done.stdout[-3000:]}{done.stderr[-600:]}"] if done.returncode else []


def main():
    args = sys.argv[1:]
    for name in [k for k in os.environ if k.startswith("GIT_")]:  # a hook is given these, and they point elsewhere
        del os.environ[name]
    if "--push" in args:
        for local, remote in ((line.split()[1], line.split()[2]) for line in sys.stdin if line.strip()):
            if remote == "refs/heads/main":
                sys.exit("Nothing goes straight to the public main. Push a branch and open a pull request: CONTRIBUTING.md")
            if local.strip("0"):
                print(f"outgoing check: {check(local)} commits for {remote} are fit to be public", file=sys.stderr)
        return
    text = args[args.index("--text") + 1] if "--text" in args else None
    tip = next((a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--text")), "HEAD")
    print(f"{check(tip, text)} commits, fit to be public. Nothing was sent.")


if __name__ == "__main__":
    main()
