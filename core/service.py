"""Keep the Dashboard and the loop running: two background services for this login.

They start at login and come back if they stop, through launchd on a Mac and systemd on Linux (also
Linux inside Windows, WSL). A service is described the launchd way, and `_unit` says the same to systemd.
Card sessions live in their own process groups and are left alone when a service restarts.
"""

import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from . import config
from .config import Refused

PARTS = {"dashboard": "dev.shipyard2.dashboard", "loop": "dev.shipyard2.loop"}
MAC = sys.platform == "darwin"
AGENTS = Path.home() / "Library" / "LaunchAgents" if MAC else Path.home() / ".config" / "systemd" / "user"
PATH = f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise Refused("This computer has no systemd, so background services cannot run. Run `shipyard loop` and "
                      "`shipyard dashboard` yourself, or on WSL turn systemd on in /etc/wsl.conf.") from None


def _domain(label=""):
    return f"gui/{os.getuid()}" + (f"/{label}" if label else "")


def _path(label) -> Path:
    return AGENTS / f"{label}.{'plist' if MAC else 'service'}"


def _quoted(text) -> str:
    """One word of a systemd command line or setting."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _unit(spec) -> bytes:
    env = [f"Environment={_quoted(f'{k}={v}').replace('$$', '$')}" for k, v in spec["EnvironmentVariables"].items()]
    plain = {k: str(spec[k]).replace("%", "%%") for k in ("WorkingDirectory", "StandardOutPath")}
    return "\n".join([
        "[Unit]", f"Description={spec['Label']}", "", "[Service]",
        "ExecStart=" + " ".join(_quoted(a) for a in spec["ProgramArguments"]),
        f"WorkingDirectory={plain['WorkingDirectory']}", *env,
        "Restart=always", f"RestartSec={spec['ThrottleInterval']}",
        # What it started goes on when it stops: a card in the middle of a turn.
        *(["KillMode=process"] if spec.get("AbandonProcessGroup") else []),
        f"StandardOutput=append:{plain['StandardOutPath']}", "StandardError=inherit", "",
        "[Install]", "WantedBy=default.target", ""]).encode()


def state(label) -> str | None:
    if not MAC:
        if not _path(label).exists():
            return None
        said = _systemctl("is-active", f"{label}.service").stdout.strip()
        return {"active": "running"}.get(said, said or None)
    seen = _launchctl("print", _domain(label))
    return next((s.split("=")[1].strip() for s in seen.stdout.splitlines() if s.strip().startswith("state =")), None)


def load(label, spec, restart=True) -> str:
    """Put a service in place and start it. One already running from the same settings is
    restarted only on `restart`: the old settings stay until it is unloaded."""
    path, new = _path(label), plistlib.dumps(spec) if MAC else _unit(spec)
    if state(label):
        if not restart:
            same = path.exists() and path.read_bytes() == new
            return "already on" if same else "already on with older settings (--restart applies the new ones)"
        unload(label)
    path.parent.mkdir(parents=True, exist_ok=True)  # a new login has none
    path.write_bytes(new)
    if not MAC:
        _systemctl("daemon-reload")
        done = _systemctl("enable", "--now", f"{label}.service")
        if done.returncode:
            why = done.stderr.strip().splitlines() or ["systemd gave no reason"]
            raise Refused(f"{label} did not start: {why[-1][:300]}")
        return "on"
    for _ in range(20):  # launchd can still be letting go of the old one
        done = _launchctl("bootstrap", _domain(), str(path))
        if not done.returncode:
            return "on"
        time.sleep(0.5)
    raise Refused(f"{label} did not start: {done.stderr.strip()}")


def unload(label) -> str:
    if state(label):
        done = _launchctl("bootout", _domain(label)) if MAC else _systemctl("disable", "--now", f"{label}.service")
        if done.returncode and state(label) not in (None, "inactive"):
            raise Refused(f"{label} did not stop: {done.stderr.strip()}")
    _path(label).unlink(missing_ok=True)
    if not MAC:
        _systemctl("daemon-reload")
    return "off"


def install() -> list[str]:
    logs = config.DATA / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    out = []
    for part, label in PARTS.items():
        log = str(logs / f"{part}.log")
        load(label, {
            "Label": label,
            "ProgramArguments": [sys.executable, "-u", str(config.ROOT / "shipyard"), part],
            "WorkingDirectory": str(config.ROOT),
            "EnvironmentVariables": {"PATH": PATH},
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "AbandonProcessGroup": True,
            "StandardOutPath": log, "StandardErrorPath": log})
        out.append(f"{part}: on, log in {log}")
    return out


def remove() -> list[str]:
    return [f"{part}: {unload(label)}" for part, label in PARTS.items()]


def status() -> list[str]:
    return [f"{part}: {state(label) or 'not installed'}" for part, label in PARTS.items()]
