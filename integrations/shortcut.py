"""Shortcut stories: create a stub when a card starts, move it when its result is approved.

Uses the token already set up for the Shortcut MCP server in ~/.claude.json.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path

from core.config import Refused

API = "https://api.app.shortcut.com/api/v3"
AUTH = Path.home() / ".claude.json"


def _call(method, path, body=None):
    try:
        token = json.loads(AUTH.read_text())["mcpServers"]["shortcut"]["env"]["SHORTCUT_API_TOKEN"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Refused("No Shortcut login found in ~/.claude.json (mcpServers.shortcut.env).") from None
    request = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Shortcut-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise Refused(f"Shortcut said {error.code} to {method} {path}: "
                      f"{error.read().decode(errors='replace')[:200]}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Refused(f"Shortcut could not be reached: {error}") from None


def _workflow(settings) -> dict:
    ids = _call("GET", f"/groups/{settings['team']}").get("workflow_ids") or []
    if not ids:
        raise Refused("The Shortcut team in config.toml has no workflow.")
    return _call("GET", f"/workflows/{ids[0]}")


def create(settings, title, kind) -> str:
    story = _call("POST", "/stories", {
        "name": title[:512], "group_id": settings["team"], "story_type": kind if kind in ("bug", "feature", "chore") else "chore",
        "workflow_state_id": _workflow(settings)["default_state_id"]})
    return f"sc-{story['id']}"


def to_review(settings, story):
    wanted = settings.get("review_state", "Code Review").lower()
    state = next((s["id"] for s in _workflow(settings)["states"] if s["name"].lower() == wanted), None)
    if state is None:
        raise Refused(f"Shortcut has no state called {wanted}.")
    _call("PUT", f"/stories/{story.removeprefix('sc-')}", {"workflow_state_id": state})
