#!/usr/bin/env python3
"""A made-up board to try the Dashboard on: python3 tools/demo.py <empty folder>

Writes settings, a small repo and cards at most stages there, with the pretend code host, so
nothing leaves this computer. It records no approvals: those only ever come from a person. Cards are
simply placed where they should appear. Then run the two lines it prints.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
where = Path(sys.argv[1]).resolve()
if (where / "data").exists():
    sys.exit(f"{where} already has a board. Give an empty folder.")
where.mkdir(parents=True, exist_ok=True)
os.environ |= {"SHIPYARD_DATA": str(where / "data"), "SHIPYARD_CONFIG": str(where / "config.toml")}
sys.path.insert(0, str(ROOT))

from core import config, store  # noqa: E402

REPO = '[spaces.{0}.repos.{1}]\npath = "{2}"\nbase = "trunk"\nhost = "file"\n'
# Three ways of working: a branch to try things on, drafts the person readies, and a story tracker.
FLOWS = """
[spaces.work.repos.orbit-web.moves.try]
label = "Put on the test site"
how = "merge"
to = "test-site"
[spaces.client.defaults]
autonomy = "attended"
screenshots = false
[spaces.client.story]
kind = "shortcut"
team = "made up"
"""
repo = where / "orbit"
subprocess.run(["git", "init", "-q", "-b", "trunk", str(repo)], check=True)
subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(repo)], check=True)
subprocess.run(["git", "-C", str(repo), "-c", "user.name=Demo", "-c", "user.email=demo@example.com", "commit", "-q", "--allow-empty", "-m", "Begin"], check=True)
subprocess.run(["git", "-C", str(repo), "branch", "test-site"], check=True)
(where / "config.toml").write_text("min_free_gb = 0\n" + "".join(
    f"[spaces.{s}]\n" + "".join(REPO.format(s, r, repo) + {"harvest": 'after_approval = "draft"\n', "orbit-web": 'together = ["orbit-api"]\n'}.get(r, "") for r in repos)
    for s, repos in (("work", ("orbit-api", "orbit-web")), ("client", ("harvest",)), ("personal", ("tidewater",))))
    + FLOWS)


def card(space, repo_key, title, state="inbox", needs=None, question=False, attended=True, kind="feature", ago=0, steps=False, others=(), review="", **pr):
    made = store.create(space, title, f"{title}.\nKeep it small and test it.", repo_key,
                        {"autonomy": "attended" if attended else "autonomous", "kind": kind, "review_pr": review}, actor="demo", others=others)["id"]
    folder = config.card_dir(made)
    if state not in ("inbox", "assigned", "planning"):
        shutil.copy(ROOT / "template" / "example-plan.md", folder / "plan.md")
    if state in ("result_ready", "shipping", "done"):
        shutil.copy(ROOT / "template" / "example-result.md", folder / "result.md")
        if kind not in store.NO_CODE:
            evidence(folder)
    if state == "done" and not steps:
        text = (folder / "result.md").read_text()
        (folder / "result.md").write_text(text[:text.index("## After this ships")] + text[text.index("## Pull request"):])
    if state != "inbox":
        store.update(made, session="00000000-0000-0000-0000-000000000000")
    if question:
        store.note(made, "demo", "question", needs)
    store.update(made, needs=needs, pr=pr)
    with store.db() as con:
        con.execute("UPDATE cards SET state=? WHERE id=?", (state, made))
        if state == "done":
            at = (datetime.now(timezone.utc) - timedelta(days=ago)).isoformat(timespec="seconds")
            con.execute("INSERT INTO events(card, at, actor, kind, text, data) VALUES (?,?,'watcher','state','merged',?)",
                        (made, at, json.dumps({"to": "done"})))
    return made


def evidence(folder):
    review = folder / "reviews" / "1"
    review.mkdir(parents=True)
    (folder / "evidence").mkdir()
    for path, content in (
            (folder / "evidence" / "tests.json", {"command": "npm test", "exit": 0, "head": "b72e1c4d90aa", "patch": "x",
                                                  "accepted": None, "tail": ["212 passed"]}),
            (review / "round.json", {"kind": "full", "head": "b72e1c4d90aa"}),
            (review / "findings.json", [
                {"id": "F1", "severity": "high", "file": "src/export/stream.ts", "line": 41, "claim": "A closed tab leaves its cursor open"},
                {"id": "F2", "severity": "low", "file": "src/export/csv.ts", "line": 12, "claim": "The batch size is written twice"}]),
            (review / "verdicts.json", {"F1": {"verdict": "confirmed", "why": "20 closed tabs left 20 open cursors."},
                                        "F2": {"verdict": "confirmed", "why": "True, and harmless."}}),
            (review / "answers.json", {"F1": {"did": "fixed", "why": "The cursor closes with the response."}})):
        path.write_text(json.dumps(content))


card("work", "orbit-web", "Retry button on failed uploads")
card("work", "orbit-web", "Show who last changed a report, and when", attended=False)
card("work", "orbit-api", "CSV export for reports", "plan_ready")
card("work", "orbit-web", "Undo for bulk edits", "planning", attended=False)
card("work", "orbit-api", "Rate-limit headers on the public API", "building", attended=False)
card("work", "orbit-web", "Pagination on the audit log", "building", "The staging database refused the login. Sign in again, then retry.")
card("work", "orbit-web", "Session timeout warning", "building", "Should the warning show two or five minutes before?", question=True)
card("work", "orbit-api", "Retry policy for the webhook sender", "result_ready", number=3, url="file-pr/3")
shipping = card("work", "orbit-api", "Fix time zone on invoices", "shipping", "Ready to send: 1 commit and 2 replies. Ship sends them.",
                number=1, url="file-pr/1")
card("work", "orbit-web", "Split the notifications module into three", "shipping", number=2, url="file-pr/2",
     now={"ci": "failed", "at": store.now()})
card("work", "orbit-api", "Remove the legacy exporter", "done")
both = card("work", "orbit-api", "Show the export's progress in the report list", "result_ready", others=[("orbit-web", None)],
            number=5, url="file-pr/5")
store.put(store.each(store.get(both))[1], pr={"number": 6, "url": "file-pr/6"})
runs = {key: {"command": line, "exit": 0, "head": "b72e1c4d90aa", "accepted": None, "tail": [said]}
        for key, line, said in (("orbit-api", "pytest", "88 passed"), ("orbit-web", "npm test", "212 passed"))}
(config.card_dir(both) / "evidence" / "tests.json").write_text(json.dumps({"runs": runs, "exit": 0, "accepted": None, "tail": [
    f"{key}: {r['tail'][0]}" for key, r in runs.items()]}))
halves = card("work", "orbit-web", "Invite a colleague by link", "shipping", others=[("orbit-api", None)], number=7, url="file-pr/7")
store.put(store.each(store.get(halves))[1], pr={"number": 8, "url": "file-pr/8", "merged": "b72e1c4d90aa"})
theirs = card("work", "orbit-api", "Review: cache the report totals", "result_ready", kind="review", review="4")
(config.card_dir(theirs) / "result.md").write_text("""# Cache the report totals

The cache is a good idea and the numbers are right, but two people editing one report can now see each other's old total.

## What it does today

Each report page adds up its rows. With the change it keeps the sum for five minutes, under the report's id.

## What I found

- **An edit does not clear the cache.** Save a row, reload, and the total is the old one for up to five minutes.
- **The key leaves out the account.** Two accounts with a report of the same id would share a total.
- A name is spelled two ways.
""")
(config.card_dir(theirs) / "comments.json").write_text(json.dumps({"verdict": "changes", "because": "The first one shows people a wrong number.", "comments": [
    {"id": "F1", "severity": "high", "file": "src/report/totals.ts", "line": 41,
     "text": "An edit does not clear this entry, so a saved row shows the old total for up to five minutes. Could `saveRow` drop the key?"},
    {"id": "F2", "severity": "medium", "file": "src/report/totals.ts", "line": 18,
     "text": "The key is only the report's id. Two accounts can have the same one, so I would add the account to it."},
    {"id": "F3", "severity": "low", "file": "src/report/format.ts", "line": 7, "text": "Small: `totalCents` here, `total_cents` above."}]}))
card("personal", "tidewater", "Offline queue for sync", "plan_ready")
card("personal", "tidewater", "Dark map tiles at night")
card("personal", None, "Renew the passport")
card("work", "orbit-api", "Which queue library should we move to?", "result_ready", kind="research")
card("work", "orbit-api", "How others price usage tiers", kind="research")

card("work", "orbit-api", "Streamed exports, first part", "done", ago=9, steps=True)
card("work", "orbit-web", "Keyboard shortcuts in the report list", "done", ago=5)
card("work", "orbit-api", "Invoice numbers without gaps", "done", ago=40)
card("work", "orbit-api", "Compare three PDF libraries", "done", ago=41, kind="research")
card("personal", None, "Book the dentist", "done", ago=6)
store.log_run("work", "Disk space on the build box", "how full is the build box?", "ssh build-1 df -h /",
              "71% full, 112 GB free. Nothing to do.", "liaison")
store.log_run("work", "Is staging up?", "is staging up? Mira says it is slow", "curl -sw '%{time_total}' https://staging.example/health",
              "Up. Health check answered 200 in 0.21 s, three times in a row.", "liaison")

(config.card_dir(shipping) / "replies.json").write_text(json.dumps([
    {"comment": 4, "text": "Good catch. It now falls back to UTC when the account has no zone, with a test."},
    {"comment": 3, "text": "The library helper does not know the account setting, so ours wraps it with one line."}]))
pull = {"state": "open", "draft": False, "head": "b72e1c4d90aa", "reviews": [], "ci": {"state": "passed"}, "replies": [],
        "branch": "x", "comments": []}
asked = [{"id": 3, "by": "Mira", "text": "Why not use the date library helper here?", "path": "src/accounts/zone.ts", "line": 12, "updated": "x"},
         {"id": 4, "by": "Mira", "text": "This still reads the server zone when the account has none. Can it fall back to UTC?",
          "path": "src/invoice/format.ts", "line": 41, "updated": "x"}]
(config.DATA / "filehost.json").write_text(json.dumps({
    "1": {**pull, "reviews": [{"by": "Mira", "state": "changes_requested", "at": "x"}], "comments": asked},
    "2": {**pull, "ci": {"state": "failed", "name": "lint", "url": ""}}, "3": {**pull, "draft": True}, "4": pull, "5": {**pull, "draft": True}, "6": {**pull, "draft": True},
    "7": pull, "8": {**pull, "state": "merged"}}))
print(f"export SHIPYARD_DATA={where / 'data'} SHIPYARD_CONFIG={where / 'config.toml'}\n{ROOT / 'shipyard'} dashboard --port 8901")
