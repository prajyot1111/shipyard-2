#!/usr/bin/env python3
"""Make the copy of Shipyard that others get: python3 tools/export.py <folder> [--commit "<what changed>"]

The folder is new, or a clone of the public repo. It gets exactly the files of the last commit here, after
two checks: no private word from `work/private-words.txt`, and no secret that gitleaks knows. One finding
stops everything before the folder is touched. With --commit the copy is committed there, under the
no-reply address in the SHIPYARD_PUBLIC_AS variable ("Name <address>"). It never pushes: that is the person's yes.

private-words.txt has one regular expression a line. After " => " comes a phrase where the word is fine.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = "dashboard/static/vendor/"
# The published releases, byte for byte: mermaid 12.4.1 and marked 18.4.2. gitleaks takes some of their code for keys,
# so these two are checked against this instead. A new version needs its own line here.
PUBLISHED = {"mermaid.min.js": "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820",
             "marked.esm.js": "04084ba8bdd3c68a4aa98b15159f931efa5177cfc2347e9924eda880c174fe8f"}


def git(where, *args, **more):
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True, **more).stdout


def words() -> list[tuple]:
    main = Path(git(ROOT, "worktree", "list", "--porcelain").splitlines()[0].removeprefix("worktree "))
    path = main / "work" / "private-words.txt"
    if not path.exists():
        sys.exit(f"{path} is missing, so private words cannot be checked. List them there first.")
    out = []
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            word, _, fine = line.partition(" => ")
            out.append((re.compile(word.strip(), re.I), fine.strip()))
    if not out:
        sys.exit(f"{path} is empty.")
    return out


def private(folder, listed) -> list[str]:
    found = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        name = str(path.relative_to(folder))
        try:
            lines = path.read_text().splitlines()
        except UnicodeDecodeError:
            found.append(f"{name}: not a text file, so look at it yourself")
            continue
        for n, line in enumerate([name, *lines]):
            for word, fine in listed:
                if word.search(line.replace(fine, "") if fine else line) and not name.startswith(VENDOR):
                    found.append(f"{name}:{n}: {word.pattern}")
    return found


def vendored(folder) -> None:
    for name, known in PUBLISHED.items():
        path = folder / VENDOR / name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() != known:
            sys.exit(f"{VENDOR}{name} is not the published release it should be.")


def secrets(folder) -> None:
    vendored(folder)
    if not shutil.which("gitleaks"):
        sys.exit("gitleaks is not installed: github.com/gitleaks/gitleaks")
    done = subprocess.run(["gitleaks", "dir", str(folder), "--no-banner", "--redact", "--verbose",
                           "--config", str(ROOT / "tools" / "gitleaks.toml")], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"gitleaks stopped it:\n{done.stdout[-3000:]}{done.stderr[-600:]}")


def main():
    args = sys.argv[1:]
    message = args[args.index("--commit") + 1] if "--commit" in args else None
    if not args or args[0].startswith("--"):
        sys.exit(__doc__)
    into, author = Path(args[0]).expanduser().resolve(), re.fullmatch(r"(.+) <(.+@users\.noreply\.github\.com)>", os.environ.get("SHIPYARD_PUBLIC_AS", ""))
    if git(ROOT, "status", "--porcelain"):
        sys.exit("Commit your changes first: only what is committed is copied.")
    if into.exists() and any(into.iterdir()) and not (into / ".git").exists():
        sys.exit(f"{into} has files and is not a git clone.")
    if message and not author:
        sys.exit('Set SHIPYARD_PUBLIC_AS="Name <id+login@users.noreply.github.com>" to commit.')
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy"
        copy.mkdir()
        git(ROOT, "archive", "--output", f"{tmp}/all.tar", "HEAD")
        with tarfile.open(f"{tmp}/all.tar") as tar:
            tar.extractall(copy, filter="data")
        if found := private(copy, words()):
            sys.exit("Private words:\n" + "\n".join(found))
        secrets(copy)
        if not (into / ".git").exists():
            subprocess.run(["git", "init", "-q", "-b", "main", str(into)], check=True)
        # What is gone here goes there too. Only files git knows there are touched.
        for name in git(into, "ls-files", "-z").split("\0"):
            if name and not (copy / name).exists():
                (into / name).unlink(missing_ok=True)
        shutil.copytree(copy, into, dirs_exist_ok=True)
    count = len(git(ROOT, "ls-files").splitlines())
    print(f"{count} files in {into}. No private word, no secret.")
    if message:
        who = {"GIT_AUTHOR_NAME": author[1], "GIT_AUTHOR_EMAIL": author[2], "GIT_COMMITTER_NAME": author[1], "GIT_COMMITTER_EMAIL": author[2]}
        git(into, "add", "-A")
        if git(into, "status", "--porcelain"):
            git(into, "commit", "-q", "-m", message, env={**os.environ, **who})
        print(git(into, "log", "-1", "--format=%h %an <%ae> %s").strip() + "\nNot pushed.")


if __name__ == "__main__":
    main()
