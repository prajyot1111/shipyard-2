"""What only the person can give: sign-ins, trust in a folder, a token. Asked for together, once.

`missing` lists it, for a session to say what is left. `give` walks the person through it in their own terminal.
A session is refused there. Nothing here answers for the person: Claude Code's own questions are shown as they are.
"""

import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import config, doorway, publish, service, session, work
from .config import Refused

TOKENS = {
    "bitbucket": {"keys": ("ATLASSIAN_USER_EMAIL", "ATLASSIAN_API_TOKEN"), "server": "@aashari/mcp-server-atlassian-bitbucket",
                  "how": "Make one at https://id.atlassian.com/manage-profile/security/api-tokens: \"Create API token with scopes\", then "
                         "Bitbucket. It needs read for user, repository and pull requests, and write for pull requests."},
    "github": {"keys": ("GITHUB_PERSONAL_ACCESS_TOKEN",), "server": "@modelcontextprotocol/server-github",
               "how": "Make one at https://github.com/settings/personal-access-tokens: a fine-grained token for the repos Shipyard works on, "
                      "with read and write for Contents and Pull requests, and read for Commit statuses. GitHub gives such a token no access to "
                      "check runs, so a failing check that is not a commit status is not seen."},
    "shortcut": {"keys": ("SHORTCUT_API_TOKEN",), "server": "@shortcut/mcp@latest",
                 "how": "Make one in Shortcut: Settings, Your account, API tokens."},
}


def _named(server) -> set:
    """The names of the settings kept for a login. Never their values."""
    try:
        return set(json.loads((Path.home() / ".claude.json").read_text())["mcpServers"][server].get("env", {}))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def _folders() -> list[tuple]:
    """(space, folder) for every place a session will start in."""
    load = config.load()
    out = [(name, config.repo(name, key)["path"]) for name, spec in load.get("spaces", {}).items() for key in spec.get("repos", {})]
    if spec := load.get("liaison"):
        out.append((spec["space"], str(config.ROOT)))
        out += [(spec["space"], str(Path(d["path"]).expanduser())) for name, d in load.get("doorways", {}).items()
                if "path" in d and service.state(doorway.label(name)) != "running"]  # one that runs is trusted already
    return list(dict.fromkeys(out))


def _refused() -> str:
    """What Bitbucket says when it does not take the token. Empty when it does, or cannot be asked."""
    for name, spec in config.load().get("spaces", {}).items():
        for key, repo in spec.get("repos", {}).items():
            if repo.get("host") == "bitbucket":
                try:
                    work.host({"space": name, "repo": key}).find("shipyard-no-such-branch")
                except (Refused, OSError, subprocess.SubprocessError) as error:
                    if said := re.match(r"Bitbucket said (401|403|404)", str(error)):
                        return f"Bitbucket answered {said[1]} for {key}"
    return ""


def missing() -> list[tuple]:
    """(what kind, which, in words) for each thing still to give."""
    if not shutil.which("claude"):
        raise Refused("Claude Code is not installed, or this terminal cannot find it. Run start.sh again, or ask your Claude.")
    out = []
    for name in config.load().get("spaces", {}):
        done = subprocess.run(["claude", "auth", "status"], env=session.clean_env({"space": name, "id": "permissions"}),
                              capture_output=True, text=True)
        if '"loggedIn": true' not in done.stdout:
            out.append(("login", name, f"sign in to Claude for {name}"))
    out += [("trust", (space, path), f"trust {path}") for space, path in _folders() if not session.trusted(space, path)]
    spaces = config.load().get("spaces", {}).values()
    wanted = {r.get("host") for s in spaces for r in s.get("repos", {}).values()} & set(TOKENS)
    wanted |= {s["story"]["kind"] for s in spaces if s.get("story", {}).get("kind") in TOKENS}
    out += [("token", w, f"a {w.capitalize()} token") for w in sorted(wanted) if not set(TOKENS[w]["keys"]) <= _named(w)]
    if "bitbucket" in wanted and ("token", "bitbucket", "a Bitbucket token") not in out and (why := _refused()):
        out.append(("token", "bitbucket", f"a Bitbucket token that works ({why}: a wrong token, a missing scope, or no access to the repo)"))
    if not service.MAC and not _lingers():
        out.append(("linger", "", "let Shipyard's services run when you are not logged in"))
    return out


def _lingers() -> bool:
    try:
        done = subprocess.run(["loginctl", "show-user", getpass.getuser(), "--property=Linger"], capture_output=True, text=True)
    except OSError:
        return True  # no logind here, so nothing to ask
    return done.returncode != 0 or "Linger=yes" in done.stdout


def give() -> str:
    publish.by_person("give permissions", instead="Ask the person to run `./shipyard permissions` in their own terminal.")
    if not sys.stdin.isatty():
        raise Refused("Run this in your own terminal: it asks you things.")
    left = missing()
    if not left:
        return "Nothing is missing. Tell your Claude to carry on."
    print("Only you can give these:\n" + "\n".join(f"  {n}. {words}" for n, (_, _, words) in enumerate(left, 1)))
    for kind, which, words in left:
        print(f"\n--- {words}")
        if kind == "login":
            subprocess.run(["claude", "auth", "login"], env=session.clean_env({"space": which, "id": "permissions"}))
        elif kind == "trust":
            space, path = which
            input("Claude opens there and asks whether you trust the folder. Answer, then type /exit. Press Enter to open it. ")
            subprocess.run(["claude"], cwd=path, env=session.clean_env({"space": space, "id": "permissions"}))
        elif kind == "linger":
            subprocess.run(["loginctl", "enable-linger"])
        else:
            _token(which)
    left = missing()
    return "All set. Tell your Claude to carry on." if not left else \
        "Still missing: " + "; ".join(words for _, _, words in left) + ". Run this again when you are ready."


def _token(which):
    spec, given = TOKENS[which], {}
    ours = _ours(which)
    if which in _servers() and not ours:
        print(f"Claude Code already has a server called {which}, set up another way, so it is left alone. Shipyard needs these "
              f"names in its settings: {', '.join(spec['keys'])}. Add them, or ask your Claude how.")
        return
    print(spec["how"])
    for key in spec["keys"]:
        given[key] = (input("Your Atlassian email: ") if key.endswith("EMAIL") else getpass.getpass("The token (it is not shown): ")).strip()
    if not all(given.values()):
        print("Left empty, so nothing was saved.")
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    if ours:
        subprocess.run(["claude", "mcp", "remove", "--scope", "user", which], env=env, capture_output=True)
    done = subprocess.run(["claude", "mcp", "add", "--scope", "user", which, *(x for k, v in given.items() for x in ("-e", f"{k}={v}")),
                           "--", "npx", "-y", spec["server"]], env=env, capture_output=True, text=True)
    print("Saved." if not done.returncode else "Claude Code did not save it. Try again, or see: claude mcp add --help")


def _servers() -> dict:
    try:
        return json.loads((Path.home() / ".claude.json").read_text()).get("mcpServers", {})
    except (OSError, ValueError):
        return {}


def _ours(which) -> bool:
    """Whether the login is exactly as `_token` writes it, so writing it again loses nothing."""
    return TOKENS[which]["server"] in _servers().get(which, {}).get("args", []) and _named(which) == set(TOKENS[which]["keys"])
