"""How a card's session is started, continued and named, and what is tidied away after a card."""

import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import checks, cleanup, config, doorway, liaison, publish, session, standing, store

from tests import test_card

OLD, NEW = "aaaaaaaa-0000-0000-0000-000000000000", "bbbbbbbb-0000-0000-0000-000000000000"
THIRD = "cccccccc-0000-0000-0000-000000000000"


def link(session_id):
    return f"https://claude.ai/code/session_{session_id[:8]}"


class SessionTest(unittest.TestCase):
    """A stand-in for the `claude` command that keeps transcripts the way Claude Code does."""
    started, commit, reviewed, handed_over, pr, set_pr = (getattr(test_card.CardTest, n) for n in (
        "started", "commit", "reviewed", "handed_over", "pr", "set_pr"))

    def setUp(self):
        test_card.CardTest.setUp(self)
        self.home, self.calls, self.rows, self.next, self.stopping = self.tmp / "claude", [], {}, OLD, None
        self.workers, self.lets_go, self.roster, self.keeps_flags, self.links, self.later = {}, True, True, True, True, []
        self.gone = []
        clock = SimpleNamespace(monotonic=time.monotonic, sleep=self.sleep)
        for patch in (mock.patch.object(session, "_home", lambda space: self.home),
                      mock.patch.object(session, "claude", self.claude), mock.patch.object(session, "time", clock)):
            patch.start()
            self.addCleanup(patch.stop)

    def sleep(self, seconds):
        """Time passes: a turn gets its words out, and the daemon lets go of what was already gone
        the last time, so a while after `claude agents` stopped showing it."""
        if self.lets_go:
            self.hold({k: 1 for k in self.workers if k not in self.gone})
            self.gone = [r["id"] for r in self.rows.values() if not r["pid"]]
        while self.later:
            self.later.pop()()

    def hold(self, workers):
        self.workers = workers
        if self.roster:
            self.write("daemon/roster.json", {"workers": workers})

    def write(self, name, what):
        (self.home / name).parent.mkdir(parents=True, exist_ok=True)
        (self.home / name).write_text(json.dumps(what))

    def transcript(self, going):
        path = self.home / "projects" / "x" / f"{going}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def claude(self, card, *args, timeout=0):
        self.calls.append(args)
        if args[0] == "agents":
            listed = json.dumps(list(self.rows.values()))
            self.rows = {k: {**r, "pid": None} if r["id"] == self.stopping else r for k, r in self.rows.items()}
            self.stopping = None
            return listed
        if args[0] == "stop":
            self.stopping = args[1]  # gone only the second time anyone looks, as in real life
            return ""
        if args[0] == "rm":
            self.rows = {k: r for k, r in self.rows.items() if r["id"] != args[1]}
            return f"removed {args[1]}"
        flags, was = list(args[args.index("--bg") + 2:]), args[1] if args[0] == "--resume" else None
        copied = was and (flags or was[:8] in self.workers)
        going = was if was and not copied else self.next
        if copied:
            self.transcript(going).write_text(self.transcript(was).read_text())
        if going != was:
            self.write(f"jobs/{going[:8]}/state.json", {"respawnFlags": flags if self.keeps_flags else []})
        self.rows[going] = {"id": going[:8], "sessionId": going, "pid": 1, "status": "idle", "state": "done", "cwd": "/"}
        self.hold({**self.workers, going[:8]: 1})
        words = f"did {len(self.calls)}"

        def speak():
            with open(self.transcript(going), "a") as out:
                for item in ([{"type": "system", "subtype": "bridge_status", "url": link(going)}] if self.links else []) + [
                        {"type": "assistant", "message": {"content": [{"type": "text", "text": words}]}},
                        {"type": "system", "subtype": "turn_duration"}]:
                    out.write(json.dumps({**item, "timestamp": datetime.now(timezone.utc).isoformat()}) + "\n")
        self.transcript(going).touch()
        self.later.append(speak) if copied else speak()
        return f"backgrounded · {going[:8]} · name"

    def starts(self):
        return [c for c in self.calls if "--bg" in c]

    def test_a_new_model_or_repo_reaches_the_session_at_its_next_turn(self):
        card_id = self.started()
        session.turn(store.get(card_id), "begin")
        store.amend(card_id, model="sonnet")
        store.note(card_id, "person", "set", "model", relaunch=True)
        self.next = NEW
        session.turn(store.get(card_id), "more")
        self.assertEqual(self.starts()[1][:4], ("--resume", OLD, "--bg", "more"), "the same conversation")
        self.assertEqual(self.starts()[1][self.starts()[1].index("--model") + 1], "sonnet")
        self.assertEqual(store.get(card_id)["session"], NEW)
        session.turn(store.get(card_id), "again")
        self.assertEqual(self.starts()[2], ("--resume", NEW, "--bg", "again"), "once is enough")

    def test_one_session_is_continued_and_a_lost_one_is_replaced_as_the_next_try(self):
        card_id = self.started()
        first = session.turn(store.get(card_id), "begin")
        self.assertFalse(first["is_error"])
        card = store.get(card_id)
        self.assertEqual((card["session"], card["app"]), (OLD, link(OLD)))
        self.assertIn(f"{card_id} Fix the thing", self.starts()[0])
        session.turn(card, "more")
        self.assertIn(("stop", OLD[:8]), self.calls, "a live session is stopped first, or it would be copied")
        self.assertEqual(self.starts()[1], ("--resume", OLD, "--bg", "more"), "flags would copy it too")
        next(self.home.glob("projects/*/*.jsonl")).unlink()
        self.next = NEW
        session.turn(store.get(card_id), "still there?")
        self.assertEqual(store.get(card_id)["session"], NEW)
        self.assertIn(f"{card_id} Fix the thing, try 2", self.starts()[2])

    def begun(self):
        card_id = self.started()
        session.turn(store.get(card_id), "begin")
        return card_id

    def test_a_session_the_daemon_never_lets_go_is_copied_with_its_settings(self):
        card_id = self.begun()
        self.lets_go, self.next = False, NEW
        self.assertFalse(session.turn(store.get(card_id), "more")["is_error"])
        self.assertEqual(store.get(card_id)["session"], NEW)
        self.assertEqual([("--settings" in c) for c in self.starts()], [True, True], "never started without them")

    def test_a_session_left_without_its_settings_comes_right_on_its_next_turn(self):
        card_id = self.begun()
        self.write(f"jobs/{OLD[:8]}/state.json", {"respawnFlags": []})
        self.next = NEW
        session.turn(store.get(card_id), "more")
        self.assertEqual((store.get(card_id)["session"], store.get(card_id)["app"]), (NEW, link(NEW)))
        self.assertIsNone(self.rows[OLD]["pid"])
        for flag in ("--remote-control", "--settings", "--name"):
            self.assertIn(flag, self.starts()[1])
        session.turn(store.get(card_id), "and more")
        self.assertEqual(self.starts()[2], ("--resume", NEW, "--bg", "and more"), "and stays the same session after that")

    def test_a_copy_without_settings_is_stopped_and_replaced(self):
        card_id = self.begun()
        (self.home / "daemon" / "roster.json").unlink()
        self.roster = self.lets_go = False  # so nothing tells Shipyard that it is still held
        real = self.claude

        def claude(card, *args, timeout=0):
            if "--bg" in args:
                self.next = THIRD if "--settings" in args else NEW
            return real(card, *args)
        with mock.patch.object(session, "claude", claude), mock.patch("builtins.print"):
            session.turn(store.get(card_id), "more")
        self.assertIsNone(self.rows[NEW]["pid"])
        self.assertEqual(store.get(card_id)["session"], THIRD)

    def test_a_session_that_comes_up_without_its_settings_is_stopped_and_said(self):
        card_id = self.started()
        self.keeps_flags = False
        result = session.turn(store.get(card_id), "begin")
        self.assertTrue(result["is_error"])
        self.assertIn("without the card's settings", result["result"])
        self.assertIn(("stop", OLD[:8]), self.calls)

    def test_the_old_lines_in_a_copy_are_not_taken_for_this_turn(self):
        card_id = self.begun()
        self.write(f"jobs/{OLD[:8]}/state.json", {"respawnFlags": []})
        self.rows[OLD]["pid"] = None  # ended by itself, so its link is still on the card
        self.next, self.links = NEW, False
        result = session.turn(store.get(card_id), "more")
        self.assertEqual(result["result"], f"did {self.calls.index(self.starts()[1]) + 1}")
        self.assertIsNone(store.get(card_id)["app"], "not the old session's link")

    def test_the_app_link_goes_when_the_session_does(self):
        card_id = self.begun()
        session.stop(store.get(card_id))
        self.assertIsNone(store.get(card_id)["app"])
        store.update(card_id, app=link(OLD))
        self.assertIsNone(self.rows[OLD]["pid"])
        cleanup.idle()
        self.assertIsNone(store.get(card_id)["app"], "also when it ended by itself")

    def test_names_are_short_and_can_be_chosen(self):
        card = {"id": "s-12", "title": "[Cloud] MPA PI ingest v1, slice B: control plane (keys, tags)", "options": {}}
        self.assertEqual(session.name(card), "s-12 MPA PI ingest v1, slice B")
        self.assertEqual(session.name({**card, "options": {"short": "tag registry"}}), "s-12 tag registry")

    def test_settings_add_the_space_and_repo_lists(self):
        with open(config.CONFIG, "a") as out:
            out.write('allow = ["Bash(make test:*)"]\n')
        made = json.loads(session.settings(store.get(self.started())).read_text())
        self.assertIn("Bash(make test:*)", made["permissions"]["allow"])
        self.assertEqual(made["env"]["SHIPYARD_CARD"], "s-1")

    def test_a_doorway_keeps_its_sessions_off_the_dashboard(self):
        place = self.tmp / "door"
        (place / ".claude").mkdir(parents=True)
        (place / ".claude" / "settings.local.json").write_text('{"permissions": {"allow": ["Bash(mine)"]}, "x": 1}')
        with open(config.CONFIG, "a") as out:
            out.write(f'[remote]\naddress = "https://mac.example.ts.net:8443"\n[doorways.door]\npath = "{place}"\nallow = ["Bash(a)"]\n')
        for _ in range(2):
            doorway.settings(doorway.all()["door"])
        made = json.loads((place / ".claude" / "settings.local.json").read_text())
        self.assertEqual((made["x"], made["permissions"]["allow"]), (1, ["Bash(mine)", "Bash(a)"]))
        for rule in ("Bash(*:8900*)", "Bash(*mac.example.ts.net:8443*)", "Bash(*shipyard approve*)"):
            self.assertEqual(made["permissions"]["deny"].count(rule), 1)

    def merged(self):
        card_id = self.handed_over()
        session.turn(store.get(card_id), "begin")
        publish.approve_result(card_id)
        store.move(card_id, "done", "watcher", "merged")
        self.set_pr(state="merged", head=checks.head(store.get(card_id)))
        return store.get(card_id)

    def branches(self):
        return cleanup.work.git(self.repo, "branch", "--list", "feature/*")

    def test_a_merged_card_loses_its_session_worktree_and_branch(self):
        card = self.merged()
        self.rows["running"] = {"id": "runs0001", "sessionId": "runs-elsewhere", "pid": 7, "state": "working", "name": "x"}
        said = cleanup.once()
        self.assertNotIn(OLD, self.rows, "off Claude Code's list once its worktree went")
        self.assertIn("took its sessions off", said[0])
        self.assertIn("running", self.rows)
        self.assertFalse(Path(card["worktree"]).exists())
        self.assertEqual(self.branches(), "")
        self.assertEqual(cleanup.once(), [], "nothing left to do")

    def test_work_that_exists_only_here_is_kept(self):
        card = self.merged()
        self.commit(card["id"], "not in the pull request\n")
        self.assertIn("not in the merged pull request", cleanup.once()[0])
        (Path(card["worktree"]) / "new.txt").write_text("x")
        self.assertIn("never committed", cleanup.once()[0])
        self.assertTrue(Path(card["worktree"]).exists())

    def test_a_closed_card_keeps_its_worktree_for_a_week_and_its_branch_for_good(self):
        card_id = self.started()
        tree = Path(store.get(card_id)["worktree"])
        store.move(card_id, "done", "person", "not needed")
        cleanup.once()
        self.assertTrue(tree.exists())
        self.assertNotIn(cleanup.FORGOT, [e["text"] for e in store.events(card_id, "tidied")], "listed while its worktree is kept")
        with store.db() as con:
            con.execute("UPDATE events SET at=? WHERE kind='state'",
                        ((datetime.now(timezone.utc) - timedelta(days=8)).isoformat(),))
        cleanup.once()
        self.assertFalse(tree.exists())
        self.assertIn(cleanup.FORGOT, [e["text"] for e in store.events(card_id, "tidied")])
        self.assertNotEqual(self.branches(), "")

    def test_the_liaison_is_replaced_once_a_day_and_never_while_in_use(self):
        record = {"started": "2026-12-16T11:00:00"}
        for when, quiet, want in (("2026-12-16T23:00", 9999, False), ("2026-12-17T03:00", 9999, False),
                                  ("2026-12-17T09:00", 60, False), ("2026-12-17T09:00", 9999, True)):
            self.assertEqual(liaison.due(record, datetime.fromisoformat(when), quiet), want, when)
        with open(config.CONFIG, "a") as out:
            out.write('[liaison]\nspace = "work"\n')
        mock.patch.object(standing, "online", lambda: True).start()
        self.addCleanup(mock.patch.stopall)
        self.assertEqual(liaison.keep(), [], "never started by itself")
        liaison.start()
        self.next = NEW
        liaison.replace()
        self.assertNotIn(OLD, self.rows, "the one that handed over is archived")
        self.assertIn(("stop", OLD[:8]), self.calls)
        self.assertIn(NEW, liaison.status())


if __name__ == "__main__":
    unittest.main()
