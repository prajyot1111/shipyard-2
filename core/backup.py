"""An encrypted copy of Shipyard, every hour, somewhere that is not this computer.

In it: the cards and their folders, the settings, HANDOFF.md, `work/`, and the whole git history.
Not in it: `data/backups` (kept on this computer on purpose), logs, locks, and the conversations of
sessions, which Claude Code keeps. It is encrypted here, before it leaves, with a key file the
person also keeps somewhere else: without that key nobody can open it, the person included.

The loop starts it as its own process, so a slow network never holds up the cards. It is off until
config.toml has a [backup]. Once a week a copy is fetched back and opened, because a backup nobody
has opened may not be one.
"""

import json
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, session
from .config import Refused

EVERY, LATE, PROVE = timedelta(hours=1), timedelta(hours=6), timedelta(days=7)
NAME = re.compile(r"shipyard-(\d{8}T\d{6}Z)\.tar\.gz\.gpg")
LEFT_OUT = re.compile(r"\.lock$|^runner\.log$|^node_modules$")
README = """Encrypted copies of Shipyard, newest name last. To open one, with the key file:

  gpg --batch --pinentry-mode loopback --passphrase-file KEYFILE -d shipyard-....tar.gz.gpg | tar -xz
  git clone -b main shipyard.bundle shipyard2.0

Then put data/, work/, config.toml and HANDOFF.md into shipyard2.0 and follow its SETUP.md.
"""


def _file():
    return config.DATA / "backup.json"


def _record() -> dict:
    try:
        return json.loads(_file().read_text())
    except (OSError, ValueError):
        return {}


def _note(**fields):
    config.DATA.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps({**_record(), **fields}))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _older(at, than) -> bool:
    return not at or datetime.now(timezone.utc) - datetime.fromisoformat(at) > than


def _spec() -> dict:
    spec = config.load().get("backup")
    if not spec:
        raise Refused("There is no [backup] in config.toml, so nothing is copied. See \"Backup\" in SETUP.md.")
    out = {**spec, **{k: Path(spec[k]).expanduser() for k in ("rclone_config", "key_file")}}
    if not out["key_file"].is_file() or not out["key_file"].stat().st_size:
        raise Refused(f"The backup's key file {out['key_file']} is missing. Put it back: a new key cannot open old copies.")
    return out


def _run(*command, timeout=900) -> str:
    try:
        done = subprocess.run([str(c) for c in command], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Refused(f"{command[0]} took longer than {timeout // 60} minutes.") from None
    if done.returncode:
        raise Refused(f"{command[0]} failed: {done.stderr.strip()[-300:]}")
    return done.stdout


def _rclone(spec, *args) -> str:
    return _run("rclone", "--config", spec["rclone_config"], *args)


def _gpg(spec, *args):
    _run("gpg", "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback", "--passphrase-file", spec["key_file"], *args)


def _pack(into: Path) -> Path:
    """One archive of everything that is kept."""
    database, bundle, out = into / "cards.db", into / "shipyard.bundle", into / "out.tar.gz"
    live, copy = sqlite3.connect(config.DATA / "shipyard.db", timeout=30), sqlite3.connect(database)
    try:
        live.backup(copy)  # the live file is being written to, so it is never copied as it stands
    finally:
        live.close()
        copy.close()
    _run("git", "-C", config.ROOT, "bundle", "create", "--quiet", bundle, "--all")

    def kept(entry):  # a link holds nothing itself, and one that points away would stop a restore
        return None if entry.issym() or LEFT_OUT.search(Path(entry.name).name) else entry
    with tarfile.open(out, "w:gz") as tar:
        tar.add(database, "data/shipyard.db")
        tar.add(bundle, "shipyard.bundle")
        tar.add(config.CONFIG, "config.toml")
        for path, name in ((config.DATA / "cards", "data/cards"), (config.DATA / "liaison.json", "data/liaison.json"),
                           (config.ROOT / "HANDOFF.md", "HANDOFF.md"), (config.RULES, "RULES.md"), (config.ROOT / "work", "work")):
            if path.exists():
                tar.add(path, name, filter=kept)
    return out


def _there(spec) -> list[str]:
    """The copies in the store, oldest first. Anything else in that folder is never touched."""
    return sorted(n for n in _rclone(spec, "lsf", "--files-only", spec["store"]).splitlines() if NAME.fullmatch(n))


def dropped(names, now) -> list[str]:
    """Every copy is kept for a day, then the last of each day for 30 days, then the last of each month."""
    keep = {}
    for name in sorted(names):
        at = datetime.strptime(NAME.fullmatch(name).group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        age = now - at
        keep[name if age < timedelta(days=1) else at.date() if age < timedelta(days=30) else (at.year, at.month)] = name
    return sorted(set(names) - set(keep.values()))


def restore(into) -> str:
    """Open the newest copy into an empty folder, and check that its cards and code can be read."""
    into = Path(into).expanduser().resolve()
    if into.exists() and any(into.iterdir()):
        raise Refused(f"{into} is not empty.")
    spec = _spec()
    names = _there(spec)
    if not names:
        raise Refused(f"There is no copy in {spec['store']}.")
    with tempfile.TemporaryDirectory() as tmp:
        _rclone(spec, "copyto", f"{spec['store']}/{names[-1]}", f"{tmp}/in.gpg")
        _gpg(spec, "-o", f"{tmp}/in.tar.gz", "-d", f"{tmp}/in.gpg")
        into.mkdir(parents=True, exist_ok=True)
        with tarfile.open(f"{tmp}/in.tar.gz") as tar:
            tar.extractall(into, filter="data")
    con = sqlite3.connect(into / "data" / "shipyard.db")
    try:
        cards = con.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        sound = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.Error as error:
        raise Refused(f"{names[-1]} opened, but its cards cannot be read: {error}") from None
    finally:
        con.close()
    if not sound:
        raise Refused(f"{names[-1]} opened, but its cards are damaged.")
    _run("git", "clone", "--quiet", "--bare", into / "shipyard.bundle", into / "code.git")
    return f"{names[-1]}: {cards} cards, and the code"


def prove() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        said = restore(tmp)
    _note(proved=_now())
    return f"fetched back and opened {said}"


def run() -> str:
    """One copy now. A failure is written down, for `trouble` to say."""
    lock = session.take(config.DATA / "backup.lock", patience=1)
    if lock is None:
        raise Refused("A backup is already running.")
    try:
        _note(tried=_now(), first=_record().get("first") or _now())
        spec = _spec()
        name = f"shipyard-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.tar.gz.gpg"
        with tempfile.TemporaryDirectory() as tmp:
            sealed, readme = Path(tmp) / name, Path(tmp) / "README.txt"
            _gpg(spec, "-o", sealed, "--symmetric", "--cipher-algo", "AES256", _pack(Path(tmp)))
            size = sealed.stat().st_size
            readme.write_text(README)
            for path in (sealed, readme):
                _rclone(spec, "copyto", path, f"{spec['store']}/{path.name}")  # rclone compares checksums itself
        names = _there(spec)
        if name not in names:
            raise Refused(f"{name} was sent, but is not in the store.")
        for old in dropped(names, datetime.now(timezone.utc)):
            _rclone(spec, "deletefile", f"{spec['store']}/{old}")
        _note(done=_now(), size=size, error=None)
        said = f"copied {name}, {size / 1e6:.1f} MB"
        return f"{said}; {prove()}" if _older(_record().get("proved"), PROVE) else said
    except (Refused, OSError, ValueError, KeyError, sqlite3.Error, tarfile.TarError) as error:
        _note(error=str(error)[:400])
        raise Refused(f"The backup failed: {error}") from None
    finally:
        lock.close()


def due() -> list[str]:
    """The loop's part: start one when the last try is an hour old."""
    if not config.load().get("backup") or not _older(_record().get("tried"), EVERY):
        return []
    logs = config.DATA / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    with open(logs / "backup.log", "a") as log:
        subprocess.Popen([sys.executable, str(config.ROOT / "shipyard"), "backup", "run"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    return ["backup: started"]


def trouble() -> str | None:
    """Why the person should look: no good copy for hours, or none that could be opened."""
    record = _record()
    if not config.load().get("backup") or not record.get("first"):
        return None
    why = record.get("error") or "it did not finish"
    if _older(record.get("done") or record["first"], LATE):
        return f"No backup {'since ' + record['done'][:16] if record.get('done') else 'has worked yet'}: {why}"
    if _older(record.get("proved") or record["first"], PROVE + LATE if record.get("proved") else LATE):
        return f"The last backup could not be opened again: {why}"
    return None


def status() -> str:
    _spec()
    record = _record()
    return trouble() or (f"last copy {record['done']}, {record['size'] / 1e6:.1f} MB; last fetched back and opened "
                         f"{record.get('proved') or 'never'}" if record.get("done") else "on, and no copy made yet")
