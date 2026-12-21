"""Bitbucket Cloud pull requests: open a draft, update it, mark it ready, read it, reply.

Uses the token already set up for the Bitbucket MCP server in ~/.claude.json, read at each
call and never stored or printed.
"""

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from core.config import Refused

API = "https://api.bitbucket.org/2.0"
AUTH = Path.home() / ".claude.json"
STATES = {"OPEN": "open", "MERGED": "merged", "DECLINED": "declined", "SUPERSEDED": "declined"}


def _auth() -> str:
    try:
        env = json.loads(AUTH.read_text())["mcpServers"]["bitbucket"]["env"]
        pair = f"{env['ATLASSIAN_USER_EMAIL']}:{env['ATLASSIAN_API_TOKEN']}"
    except (OSError, ValueError, KeyError, TypeError):
        raise Refused("No Bitbucket login found in ~/.claude.json (mcpServers.bitbucket.env).") from None
    return "Basic " + base64.b64encode(pair.encode()).decode()


def _call(method, path, body=None, params=None) -> dict:
    url = path if path.startswith("https://") else API + path
    if not url.startswith(API + "/"):
        raise Refused("Bitbucket pointed at another host; not followed.")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": _auth(), "Accept": "application/json",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = response.read()
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:200]
        raise Refused(f"Bitbucket said {error.code} to {method} {path}: {detail}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Refused(f"Bitbucket could not be reached for {method} {path}: {error}") from None


def _pages(path, **params) -> list[dict]:
    out, url = [], path
    while url:
        page = _call("GET", url, params=params or None)
        out += page.get("values") or []
        url, params = page.get("next"), {}
    return out


class Host:
    def __init__(self, origin: str):
        match = re.search(r"bitbucket\.org[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", origin)
        if not match:
            raise Refused("This repo's origin is not a Bitbucket address.")
        self.base = f"/repositories/{match.group(1)}/pullrequests"
        self.repo = f"/repositories/{match.group(1)}"

    def find(self, branch) -> dict | None:
        """The open pull request from this branch, if there is one."""
        values = _call("GET", self.base, params={
            "q": f'source.branch.name="{branch}" AND state="OPEN"'}).get("values") or []
        return self._short(values[0]) if values else None

    def _short(self, pr) -> dict:
        return {"number": pr["id"], "url": pr["links"]["html"]["href"]}

    def open_draft(self, title, branch, base, body, draft=True) -> dict:
        return self._short(_call("POST", self.base, {
            "title": title, "source": {"branch": {"name": branch}},
            "destination": {"branch": {"name": base}}, "description": body,
            "close_source_branch": True, "draft": draft}))

    def set_body(self, number, body):
        pr = _call("GET", f"{self.base}/{number}")
        if (pr.get("description") or "").strip() != body.strip():
            _call("PUT", f"{self.base}/{number}", {"title": pr["title"], "description": body})

    def retarget(self, number, base):
        pr = _call("GET", f"{self.base}/{number}")
        if pr["state"] == "OPEN" and pr["destination"]["branch"]["name"] != base:
            _call("PUT", f"{self.base}/{number}", {"title": pr["title"], "destination": {"branch": {"name": base}}})

    def ready(self, number):
        pr = _call("GET", f"{self.base}/{number}")
        if pr.get("draft"):
            _call("PUT", f"{self.base}/{number}", {"title": pr["title"], "draft": False})

    def asked_of_me(self) -> list[dict]:
        """Open pull requests where this login is a reviewer."""
        me = _call("GET", "/user")["uuid"]
        out = []
        for pr in _pages(self.base, q=f'state="OPEN" AND reviewers.uuid="{me}"', sort="-updated_on", pagelen=50,
                         fields="+values.participants"):
            mine = next((p for p in pr.get("participants") or [] if p["user"].get("uuid") == me), {})
            out.append({**self._short(pr), "title": pr["title"], "by": pr["author"].get("display_name") or "someone",
                        "about": (pr.get("description") or "")[:1200], "draft": bool(pr.get("draft")),
                        "comments": pr.get("comment_count", 0), "raised": pr["created_on"],
                        "updated": pr["updated_on"], "answered": mine.get("state")})
        return out

    def look(self, number) -> dict:
        """What is on the pull request now: state, other people's open comments, reviews, CI."""
        pr = _call("GET", f"{self.base}/{number}")
        me = (pr.get("author") or {}).get("account_id")
        head = pr["source"]["commit"]["hash"]
        return {"state": STATES.get(pr["state"], "open"), "draft": bool(pr.get("draft")), "head": head,
                "source": pr["source"]["branch"]["name"], "into": pr["destination"]["branch"]["name"],
                "body": pr.get("description") or "",
                "comments": self._comments(number, me), "reviews": self._reviews(pr, me),
                "ci": self._ci(head)}

    def _comments(self, number, me) -> list[dict]:
        values = _pages(f"{self.base}/{number}/comments", pagelen=100)
        parent = {v["id"]: (v.get("parent") or {}).get("id") for v in values}
        resolved = {v["id"] for v in values if v.get("resolution")}

        def closed(one):
            while one is not None:
                if one in resolved:
                    return True
                one = parent.get(one)
            return False

        out = []
        for v in values:
            who, text = v.get("user") or {}, (v.get("content") or {}).get("raw") or ""
            if (v.get("deleted") or who.get("account_id") == me or who.get("type") == "app_user"
                    or text.lstrip().startswith("[Shortcut Bot]") or closed(v["id"])):
                continue
            inline = v.get("inline") or {}
            out.append({"id": v["id"], "by": who.get("display_name") or "someone", "text": text,
                        "path": inline.get("path"), "line": inline.get("to") or inline.get("from"),
                        "updated": v.get("updated_on")})
        return out

    def _reviews(self, pr, me) -> list[dict]:
        return [{"by": p["user"].get("display_name"), "state": p["state"], "at": p.get("participated_on")}
                for p in pr.get("participants") or []
                if p.get("state") in ("approved", "changes_requested") and p["user"].get("account_id") != me]

    def _ci(self, head) -> dict:
        checks = _pages(f"{self.repo}/commit/{head}/statuses", pagelen=100)
        bad = [c for c in checks if c["state"] in ("FAILED", "STOPPED")]
        if bad:
            return {"state": "failed", "name": bad[0].get("name") or bad[0]["key"], "url": bad[0].get("url")}
        if any(c["state"] == "INPROGRESS" for c in checks):
            return {"state": "running"}
        return {"state": "passed" if checks else "none"}

    def has(self, number, text, path=None, line=None) -> bool:
        """Whether this login said exactly this in this place."""
        me = _call("GET", "/user")["uuid"]
        for v in _pages(f"{self.base}/{number}/comments", pagelen=100):
            there = v.get("inline") or {}
            if (not v.get("deleted") and (v.get("user") or {}).get("uuid") == me and there.get("path") == path and there.get("to") == line
                    and ((v.get("content") or {}).get("raw") or "").strip() == text.strip()):
                return True
        return False

    def comment(self, number, text, path=None, line=None):
        """One comment, on a line of the change when it names one. Never the same one twice."""
        if self.has(number, text, path, line):
            return
        body = {"content": {"raw": text}}
        if path:
            body["inline"] = {"path": path, **({"to": line} if line else {})}
        _call("POST", f"{self.base}/{number}/comments", body)

    def stands(self, number) -> str | None:
        """The verdict this login has given: approve, changes or none."""
        me = _call("GET", "/user")["uuid"]
        now = next((p.get("state") for p in _call("GET", f"{self.base}/{number}").get("participants") or []
                    if (p.get("user") or {}).get("uuid") == me), None)
        return {"approved": "approve", "changes_requested": "changes"}.get(now)

    def judge(self, number, verdict):
        """Approve, or request changes, unless this login already stands there."""
        if self.stands(number) != verdict:
            _call("POST", f"{self.base}/{number}/{'approve' if verdict == 'approve' else 'request-changes'}")

    def reply(self, number, comment, text):
        """Answer a comment once: the same words under the same comment are not posted twice."""
        me = (_call("GET", f"{self.base}/{number}").get("author") or {}).get("account_id")
        for v in _pages(f"{self.base}/{number}/comments", pagelen=100):
            if ((v.get("user") or {}).get("account_id") == me and (v.get("parent") or {}).get("id") == comment
                    and ((v.get("content") or {}).get("raw") or "").strip() == text.strip()):
                return
        body = {"content": {"raw": text}}
        if comment:
            body["parent"] = {"id": comment}
        _call("POST", f"{self.base}/{number}/comments", body)
