"""GitHub pull requests: open one, update it, mark it ready, read it, reply.

Uses the token set up for the GitHub MCP server in ~/.claude.json, read at each call and never
stored or printed. A comment on a line has a number as its id; one on the whole pull request has
"i" before it, since GitHub keeps the two apart and a reply has to go to the right place.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from core.config import Refused

API = "https://api.github.com"
AUTH = Path.home() / ".claude.json"
NO_DRAFTS = ("This repo cannot have draft pull requests (GitHub offers them on private repos only with a paid plan). "
             "Set drafts = false for it in config.toml: its pull request then opens when the result is approved.")


def _auth() -> str:
    try:
        token = json.loads(AUTH.read_text())["mcpServers"]["github"]["env"]["GITHUB_PERSONAL_ACCESS_TOKEN"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Refused("No GitHub login found in ~/.claude.json (mcpServers.github.env).") from None
    return f"Bearer {token}"


def _call(method, path, body=None, params=None):
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": _auth(), "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                 "Content-Type": "application/json", "User-Agent": "shipyard"})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = response.read()
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise Refused(f"GitHub said {error.code} to {method} {path}: {detail}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Refused(f"GitHub could not be reached for {method} {path}: {error}") from None


def _pages(path, **params) -> list[dict]:
    out, page = [], 1
    while True:
        got = _call("GET", path, params={**params, "per_page": 100, "page": page})
        got = got.get("items") or got.get("check_runs") or [] if isinstance(got, dict) else got
        out += got
        if len(got) < 100:
            return out
        page += 1


class Host:
    def __init__(self, origin: str):
        match = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$", origin)
        if not match:
            raise Refused("This repo's origin is not a GitHub address.")
        self.owner, self.name = match.group(1), f"{match.group(1)}/{match.group(2)}"
        self.repo = f"/repos/{self.name}"
        self.base = f"{self.repo}/pulls"

    def _short(self, pr) -> dict:
        return {"number": pr["number"], "url": pr["html_url"]}

    def _me(self) -> str:
        return _call("GET", "/user")["login"]

    def find(self, branch) -> dict | None:
        """The open pull request from this branch, if there is one."""
        found = _call("GET", self.base, params={"head": f"{self.owner}:{branch}", "state": "open"})
        return self._short(found[0]) if found else None

    def open_draft(self, title, branch, base, body, draft=True) -> dict:
        try:
            return self._short(_call("POST", self.base, {"title": title, "head": branch, "base": base, "body": body, "draft": draft}))
        except Refused as error:
            if draft and "422" in str(error) and "raft" in str(error):
                raise Refused(NO_DRAFTS) from None
            raise

    def set_body(self, number, body):
        if (_call("GET", f"{self.base}/{number}").get("body") or "").strip() != body.strip():
            _call("PATCH", f"{self.base}/{number}", {"body": body})

    def retarget(self, number, base):
        pr = _call("GET", f"{self.base}/{number}")
        if pr["state"] == "open" and pr["base"]["ref"] != base:
            _call("PATCH", f"{self.base}/{number}", {"base": base})

    def ready(self, number):
        pr = _call("GET", f"{self.base}/{number}")
        if pr.get("draft"):  # only GitHub's other API can do this
            said = _call("POST", "/graphql", {
                "query": "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { clientMutationId } }",
                "variables": {"id": pr["node_id"]}})
            if said.get("errors"):
                raise Refused(f"GitHub did not mark #{number} ready: {said['errors'][0].get('message')}")

    def asked_of_me(self) -> list[dict]:
        """Open pull requests where this login is asked to review."""
        found = _pages("/search/issues", q=f"is:pr is:open repo:{self.name} review-requested:{self._me()}", sort="updated")
        return [{"number": pr["number"], "url": pr["html_url"], "title": pr["title"], "by": (pr.get("user") or {}).get("login") or "someone",
                 "about": (pr.get("body") or "")[:1200], "draft": bool(pr.get("draft")), "comments": pr.get("comments", 0),
                 "raised": pr["created_at"], "updated": pr["updated_at"], "answered": None} for pr in found]

    def look(self, number) -> dict:
        """What is on the pull request now: state, other people's comments, reviews, CI."""
        pr = _call("GET", f"{self.base}/{number}")
        me, head = (pr.get("user") or {}).get("login"), pr["head"]["sha"]
        reviews = [r for r in _pages(f"{self.base}/{number}/reviews") if (r.get("user") or {}).get("login") != me]
        return {"state": "merged" if pr.get("merged") else "declined" if pr["state"] == "closed" else "open",
                "draft": bool(pr.get("draft")), "head": head, "source": pr["head"]["ref"], "into": pr["base"]["ref"],
                "ref": f"refs/pull/{number}/head",  # where GitHub keeps the head of every pull request, one from a fork too
                "body": pr.get("body") or "", "comments": self._comments(number, me, reviews),
                "reviews": [{"by": r["user"]["login"], "state": r["state"].lower(), "at": r.get("submitted_at")}
                            for r in reviews if r.get("state") in ("APPROVED", "CHANGES_REQUESTED")],
                "ci": self._ci(head)}

    def _comments(self, number, me, reviews) -> list[dict]:
        out = []

        def add(one, key, path=None, line=None, at="updated_at"):
            who, text = one.get("user") or {}, one.get("body") or ""
            if text.strip() and who.get("login") != me and who.get("type") != "Bot":
                out.append({"id": key, "by": who.get("login") or "someone", "text": text, "path": path, "line": line, "updated": one.get(at)})

        for c in _pages(f"{self.base}/{number}/comments"):
            add(c, c["id"], c.get("path"), c.get("line") or c.get("original_line"))
        for c in _pages(f"{self.repo}/issues/{number}/comments"):
            add(c, f"i{c['id']}")
        for r in reviews:  # what a reviewer wrote above their comments
            add(r, f"r{r['id']}", at="submitted_at")
        return out

    def _ci(self, head) -> dict:
        try:
            runs, unread = _pages(f"{self.repo}/commits/{head}/check-runs"), False
        except Refused as error:  # a fine-grained token cannot be given check runs: the commit statuses are still read
            if "GitHub said 403" not in str(error):
                raise
            runs, unread = [], True
        old = _call("GET", f"{self.repo}/commits/{head}/status")
        bad = [r for r in runs if r.get("conclusion") in ("failure", "timed_out", "cancelled", "action_required", "startup_failure")]
        if bad:
            return {"state": "failed", "name": bad[0].get("name"), "url": bad[0].get("html_url")}
        if sad := [s for s in old.get("statuses") or [] if s["state"] in ("failure", "error")]:
            return {"state": "failed", "name": sad[0].get("context"), "url": sad[0].get("target_url")}
        if any(r.get("status") != "completed" for r in runs) or any(s["state"] == "pending" for s in old.get("statuses") or []):
            return {"state": "running"}
        if unread:
            return {"state": "unread", "name": "GitHub does not show this token the check runs, so only commit statuses were read"}
        return {"state": "passed" if runs or old.get("statuses") else "none"}

    def _mine(self, number, path) -> list[dict]:
        me = self._me()
        where = f"{self.base}/{number}/comments" if path else f"{self.repo}/issues/{number}/comments"
        return [c for c in _pages(where) if (c.get("user") or {}).get("login") == me]

    def has(self, number, text, path=None, line=None) -> bool:
        """Whether this login said exactly this in this place."""
        return any((c.get("body") or "").strip() == text.strip() and (not path or (c.get("path") == path and c.get("line") == line))
                   for c in self._mine(number, path))

    def comment(self, number, text, path=None, line=None):
        """One comment, on a line of the change when it names one. Never the same one twice."""
        if self.has(number, text, path, line):
            return
        if not path:
            _call("POST", f"{self.repo}/issues/{number}/comments", {"body": text})
            return
        head = _call("GET", f"{self.base}/{number}")["head"]["sha"]
        _call("POST", f"{self.base}/{number}/comments", {"body": text, "commit_id": head, "path": path,
                                                         **({"line": line, "side": "RIGHT"} if line else {"subject_type": "file"})})

    def stands(self, number) -> str | None:
        """The verdict this login has given: approve, changes or none."""
        me = self._me()
        mine = [r["state"] for r in _pages(f"{self.base}/{number}/reviews")
                if (r.get("user") or {}).get("login") == me and r.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")]
        return {"APPROVED": "approve", "CHANGES_REQUESTED": "changes"}.get(mine[-1]) if mine else None

    def judge(self, number, verdict):
        """Approve, or request changes, unless this login already stands there."""
        if self.stands(number) != verdict:
            _call("POST", f"{self.base}/{number}/reviews",
                  {"event": "APPROVE"} if verdict == "approve" else {"event": "REQUEST_CHANGES", "body": "Changes requested: see the comments."})

    def _answering(self, number, comment) -> str:
        """A first line that links the comment on the whole pull request, or the review, that a reply answers."""
        key = str(comment or "")
        where = f"{self.repo}/issues/comments/{key[1:]}" if key[:1] == "i" else f"{self.base}/{number}/reviews/{key[1:]}" if key[:1] == "r" else ""
        if not where or not key[1:].isdigit():
            return ""
        one = _call("GET", where)
        who, url = (one.get("user") or {}).get("login"), one.get("html_url")
        return f"In reply to [{who + chr(39) + 's' if who else 'this'} comment]({url}):\n\n" if url else ""

    def reply(self, number, comment, text):
        """Answer a comment once: the same words under the same comment are not posted twice."""
        line = isinstance(comment, int) or str(comment or "").isdigit()
        if line:  # GitHub takes a reply only under the first comment of a thread, and keeps it there
            first = _call("GET", f"{self.base}/comments/{int(comment)}").get("in_reply_to_id") or int(comment)
        else:  # these all land in one list, so each names the comment it answers
            text = self._answering(number, comment) + text
        for c in self._mine(number, line):
            if (c.get("body") or "").strip() == text.strip() and (not line or c.get("in_reply_to_id") == first):
                return
        if line:
            _call("POST", f"{self.base}/{number}/comments/{first}/replies", {"body": text})
        else:
            _call("POST", f"{self.repo}/issues/{number}/comments", {"body": text})
