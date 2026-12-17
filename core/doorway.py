"""Doorways: folders this computer offers to the Claude app, so a session can be started in them from
anywhere. Each is `claude remote-control` kept running as a background service for this login.

A doorway's sessions end with its server, so nothing here restarts a running one unless asked.
"""

import json
import shutil
from pathlib import Path

from . import config, service
from .config import Refused


# A doorway session is a person's, but it must not approve in their name: the Dashboard takes
# whoever is at this computer. The commands themselves refuse every session too.
DENY = ["Bash(*:{port}*)", "Bash(*{remote}*)", "WebFetch(domain:127.0.0.1)", "WebFetch(domain:localhost)",
        "Bash(*shipyard approve*)", "Bash(*shipyard ship *)", "Bash(*shipyard close*)", "Bash(*shipyard move *)",
        "Bash(*shipyard _run*)", "Bash(*shipyard.db*)"]


def deny(folder=None) -> list[str]:
    """In Shipyard's own folder `close` is left to the command, which refuses every session but the liaison: it runs there."""
    remote = config.load().get("remote", {}).get("address", "").removeprefix("https://")
    rules = [rule.format(port=config.load().get("port", 8900), remote=remote) for rule in DENY]
    here = folder is not None and folder.resolve() == config.ROOT
    return [rule for rule in rules if rule != "Bash(**)" and not (here and rule == "Bash(*shipyard close*)")]


def all() -> dict:
    out = {}
    for name, spec in config.load().get("doorways", {}).items():
        if "repo" in spec:
            repo = config.repo(*spec["repo"].split("/", 1))
            spec = {"path": repo["path"], "worktree": repo.get("worktree"), "allow": repo.get("allow", []), **spec}
        out[name] = {"spawn": "worktree", "capacity": 8, "allow": [], **spec, "path": Path(spec["path"]).expanduser()}
    return out


def label(name) -> str:
    return f"dev.shipyard2.doorway.{name}"


def settings(spec):
    """Add this doorway's allowed commands, what no session may do, and its repo's own worktree command, to the folder's
    personal settings file. Only adds: what is already there stays."""
    path = spec["path"] / ".claude" / "settings.local.json"
    had = path.read_text() if path.exists() else ""
    now = json.loads(had or "{}")
    for kind, rules in (("allow", spec["allow"]), ("deny", deny(spec["path"]))):
        if rules:
            there = now.setdefault("permissions", {}).setdefault(kind, [])
            there += [rule for rule in rules if rule not in there]
    if spec.get("worktree"):
        tool = shutil.which(spec["worktree"], path=service.PATH)
        if not tool:
            raise Refused(f"{spec['worktree']} is not installed.")
        script = f"/usr/bin/env python3 '{config.ROOT / 'tools' / 'doorway_worktree.py'}'"
        for event, words in (("WorktreeCreate", f"create '{tool}'"), ("WorktreeRemove", "remove")):
            now.setdefault("hooks", {})[event] = [
                {"hooks": [{"type": "command", "command": f"{script} {words}", "timeout": 600}]}]
    text = json.dumps(now, indent=2) + "\n"
    if now and json.loads(had or "{}") != now:
        path.parent.mkdir(exist_ok=True)
        if had:
            kept = config.DATA / "backups" / f"{spec['path'].name}-settings.local.json"
            kept.parent.mkdir(parents=True, exist_ok=True)
            if not kept.exists():
                kept.write_text(had)
        path.write_text(text)


def install(only=None, restart=False) -> list[str]:
    logs, out = config.DATA / "logs", []
    logs.mkdir(parents=True, exist_ok=True)
    claude = shutil.which("claude", path=service.PATH)
    if not claude:
        raise Refused("Background services cannot find claude. Run ./shipyard doctor: it says where to link it.")
    for name, spec in all().items():
        if only and name != only:
            continue
        if not spec["path"].is_dir():
            raise Refused(f"{name}: there is no folder {spec['path']}.")
        settings(spec)
        log = str(logs / f"doorway-{name}.log")
        done = service.load(label(name), {
            "Label": label(name),
            "ProgramArguments": [claude, "remote-control", "--spawn", spec["spawn"],
                                 "--capacity", str(spec["capacity"]), "--name", name],
            "WorkingDirectory": str(spec["path"]), "EnvironmentVariables": {"PATH": service.PATH},
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
            "StandardOutPath": log, "StandardErrorPath": log}, restart)
        out.append(f"{name}: {done}, {spec['path']}")
    if only and not out:
        raise Refused(f"There is no doorway {only}. Known: {', '.join(all())}.")
    return out


def remove(only=None) -> list[str]:
    return [f"{name}: {service.unload(label(name))}" for name in all() if only in (None, name)]


def status(only=None) -> list[str]:
    return [f"{name}: {service.state(label(name)) or 'not installed'}, {spec['path']}"
            for name, spec in all().items() if only in (None, name)]
