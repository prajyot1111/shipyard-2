"""A pretend code host kept in one JSON file, for tests and dry runs. It never leaves this computer."""

import json

from core import config


class Host:
    def __init__(self, origin: str):
        self.path, self.origin = config.DATA / "filehost.json", origin

    def _read(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def _save(self, prs):
        self.path.write_text(json.dumps(prs, indent=2))

    def _change(self, number, **fields):
        prs = self._read()
        prs[str(number)].update(fields)
        self._save(prs)

    def find(self, branch):
        for number, pr in self._read().items():
            if pr["branch"] == branch and pr["state"] == "open" and pr.get("origin") in (None, self.origin):
                return {"number": int(number), "url": f"file-pr/{number}"}
        return None

    def open_draft(self, title, branch, base, body, draft=True):
        prs = self._read()
        number = len(prs) + 1
        prs[str(number)] = {"origin": self.origin, "title": title, "branch": branch, "base": base, "body": body, "draft": draft,
                            "state": "open", "head": "", "comments": [], "reviews": [],
                            "ci": {"state": "none"}, "replies": []}
        self._save(prs)
        return {"number": number, "url": f"file-pr/{number}"}

    def set_body(self, number, body):
        self._change(number, body=body)

    def retarget(self, number, base):
        self._change(number, base=base)

    def ready(self, number):
        self._change(number, draft=False)

    def asked_of_me(self):
        return []

    def look(self, number):
        pr = self._read()[str(number)]
        return {**pr, "source": pr["branch"], "into": pr.get("base")}

    def has(self, number, text, path=None, line=None):
        return [path, line, text] in self._read()[str(number)].get("posted", [])

    def stands(self, number):
        return self._read()[str(number)].get("verdict")

    def comment(self, number, text, path=None, line=None):
        posted = self._read()[str(number)].get("posted", [])
        if [path, line, text] not in posted:
            self._change(number, posted=[*posted, [path, line, text]])

    def judge(self, number, verdict):
        self._change(number, verdict=verdict)

    def reply(self, number, comment, text):
        replies = self._read()[str(number)]["replies"]
        if [comment, text] not in replies:
            self._change(number, replies=[*replies, [comment, text]])
