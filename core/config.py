"""Settings and paths. Everything Shipyard writes lives under DATA."""

import os
import pickle
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SHIPYARD_DATA") or ROOT / "data")
RULES = ROOT / "RULES.md"  # how the person wants things done, in their words. Never in git
CONFIG = Path(os.environ.get("SHIPYARD_CONFIG") or ROOT / "config.toml")


_read = {"key": None, "got": b""}


class Refused(Exception):
    """Something Shipyard will not do, said in words a person can act on."""


def load() -> dict:
    if not CONFIG.exists():
        raise Refused(f"No settings at {CONFIG}. Copy config.example.toml there and edit it.")
    now = CONFIG.stat()
    key = (str(CONFIG), now.st_mtime_ns, now.st_size, now.st_ino)
    if _read["key"] != key:  # one page of the Dashboard asks for the settings dozens of times
        _read.update(key=key, got=pickle.dumps(tomllib.loads(CONFIG.read_text())))
    return pickle.loads(_read["got"])  # a new one each time, so nobody changes another's


def person(start=False) -> str:
    """What sessions call the one who decides. `start` is for the beginning of a sentence."""
    return load().get("person", {}).get("name") or ("The person" if start else "the person")


def defaults() -> dict:
    return tomllib.loads((ROOT / "template" / "card.toml").read_text())


def space(name: str) -> dict:
    spaces = load().get("spaces", {})
    if name not in spaces:
        raise Refused(f"No space called {name}. Known: {', '.join(spaces) or 'none'}.")
    return spaces[name]


def repo(space_name: str, key: str) -> dict:
    repos = space(space_name).get("repos", {})
    if key not in repos:
        raise Refused(f"No repo called {key} in {space_name}. Known: {', '.join(repos) or 'none'}.")
    return {"key": key, **repos[key], "path": str(Path(repos[key]["path"]).expanduser())}


def card_dir(card_id: str) -> Path:
    path = DATA / "cards" / card_id
    path.mkdir(parents=True, exist_ok=True)
    return path
