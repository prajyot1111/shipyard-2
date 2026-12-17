"""A pretend code host kept in one JSON file, for tests and dry runs. It never leaves this computer."""

import json

from core import config


class Host:
    def __init__(self, origin: str):
        self.path = config.DATA / "filehost.json"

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
            if pr["branch"] == branch and pr["state"] == "open":
                return {"number": int(number), "url": f"file-pr/{number}"}
        return None

    def open_draft(self, title, branch, base, body):
        prs = self._read()
        number = len(prs) + 1
        prs[str(number)] = {"title": title, "branch": branch, "base": base, "body": body, "draft": True,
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

    def reply(self, number, comment, text):
        replies = self._read()[str(number)]["replies"]
        if [comment, text] not in replies:
            self._change(number, replies=[*replies, [comment, text]])
