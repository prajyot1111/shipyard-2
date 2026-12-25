"""The liaison and the builder stay up, which means connected to the Claude app, and nobody is left without one."""

import json
import os
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from core import builder, config, liaison, standing
from core.config import Refused
from tests import test_session
from tests.test_session import NEW, OLD, THIRD



class StandingTest(unittest.TestCase):
    setUp_session = test_session.SessionTest.setUp
    sleep, hold, write, transcript, claude, starts = (getattr(test_session.SessionTest, n) for n in (
        "sleep", "hold", "write", "transcript", "claude", "starts"))

    def setUp(self):
        self.setUp_session()
        with open(config.CONFIG, "a") as out:
            out.write('[liaison]\nspace = "work"\n[builder]\nspace = "work"\n')
        self.net = True
        for patch in (mock.patch.object(standing, "online", lambda: self.net),
                      mock.patch.object(standing, "time", SimpleNamespace(time=time.time, sleep=self.sleep))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, going, **item):
        with open(self.transcript(going), "a") as out:
            out.write(json.dumps({"type": "system", **item, "timestamp": datetime.now(timezone.utc).isoformat()}) + "\n")

    def record(self, one):
        return one.ONE.record()

    # --- connected, not only running ---

    def test_one_running_but_never_connected_is_started_again(self):
        self.links = False
        liaison.start()
        self.say(OLD, subtype="informational", content="Remote Control disconnected: Session creation failed")
        self.assertIn("NOT connected", liaison.status())
        self.links = True
        said = liaison.keep()
        self.assertIn("had not reached the Claude app", said[0])
        self.assertIn(("stop", OLD[:8]), self.calls)
        self.assertEqual(len(self.starts()), 2)
        self.assertIn(f"connected, {test_session.link(OLD)}", liaison.status())

    def test_one_still_coming_up_or_in_a_turn_is_left_alone(self):
        self.links = False
        liaison.start()
        self.rows[OLD]["startedAt"] = time.time() * 1000
        self.assertEqual(liaison.keep(), [], "still coming up")
        self.rows[OLD].update(startedAt=0, state="working")
        liaison.keep()
        self.assertNotIn(("stop", OLD[:8]), self.calls, "never in the middle of a turn")

    def test_a_new_one_takes_over_only_once_it_reached_the_app(self):
        liaison.start()
        self.links, self.next = False, NEW
        self.assertIn("takes over once it reaches the Claude app", liaison.replace(wait=4))
        self.assertEqual(self.record(liaison)["pending"], NEW)
        self.assertNotIn(("stop", OLD[:8]), self.calls)
        self.assertIn("did not reach the Claude app", liaison.keep()[0])
        self.assertEqual((self.record(liaison)["session"], self.record(liaison).get("pending")), (OLD, None))
        self.assertTrue(self.rows[OLD]["pid"], "the one at work stays")
        self.next = THIRD
        liaison.replace(wait=4)
        self.say(THIRD, subtype="bridge_status", url=test_session.link(THIRD))
        self.assertIn("reached the Claude app", liaison.keep()[0])
        self.assertEqual(self.record(liaison)["session"], THIRD)
        self.assertNotIn(OLD, self.rows, "the one that handed over is archived")

    def test_nothing_starts_or_is_archived_without_a_network(self):
        liaison.start()
        self.rows[OLD]["pid"] = None
        self.net, calls = False, len(self.calls)
        self.assertEqual((liaison.keep(), liaison.tidy()), ([], []))
        self.assertEqual(len(self.calls), calls, "not even asked")
        with self.assertRaisesRegex(Refused, "cannot reach the Claude app"):
            liaison.replace()

    # --- a title of its own ---

    def test_each_new_one_has_a_title_of_its_own(self):
        liaison.start()
        first = self.starts()[-1][self.starts()[-1].index("--name") + 1]
        self.assertRegex(first, r"^Shipyard liaison \d{1,2} \S+ \d\d:\d\d$")
        self.assertEqual(self.starts()[-1][self.starts()[-1].index("--remote-control") + 1], first, "what the app shows")
        self.assertIn(first, liaison.status())
        self.next = NEW
        self.assertIn("on, as Shipyard liaison", liaison.replace())
        titles = [c[c.index("--name") + 1] for c in self.starts()]
        self.assertEqual(len({*titles}), 2, "within one minute too")

    def test_a_kept_one_is_known_by_its_old_name_and_its_new_title(self):
        for name in ("Shipyard liaison", "Shipyard liaison 26 Dec 04:10", "Shipyard liaison 6 Jan 04:10:59"):
            self.assertTrue(liaison.ONE.named(name), name)
        for name in (None, "Shipyard builder 26 Dec 04:10", "Shipyard liaison notes", "My Shipyard liaison"):
            self.assertFalse(liaison.ONE.named(name), name)

    def test_one_kept_since_before_titles_still_works(self):
        liaison.start()
        liaison.ONE.save({k: v for k, v in self.record(liaison).items() if k != "title"})
        self.assertIn("as Shipyard liaison, connected", liaison.status())
        self.assertEqual(liaison.keep(), [])

    # --- its own conversation, and its running jobs ---

    def test_a_liaison_claude_code_ended_comes_back_in_its_own_conversation(self):
        liaison.start()
        self.rows[OLD]["pid"] = None
        self.assertIn("in its own conversation", liaison.keep()[0])
        last = self.starts()[-1]
        self.assertEqual(last[:3], ("--resume", OLD, "--bg"))
        self.assertIn("still the Shipyard liaison", last[3])
        self.assertEqual(self.record(liaison)["session"], OLD)
        self.assertEqual(liaison.keep(), [])
        self.assertNotIn("tries", self.record(liaison), "it reached the app")

    def test_one_that_was_due_is_fresh_unless_a_job_was_cut_off(self):
        liaison.start()
        with mock.patch.object(standing, "due", lambda *a: True):
            self.rows[OLD]["state"] = "working"
            liaison.keep()  # sees it at work
            self.rows[OLD]["pid"] = None
            self.assertIn("in its own conversation", liaison.keep()[0])
            self.next = NEW
            self.assertIn("replaced for the day", liaison.keep()[0], "once it is at rest again")
            self.rows[NEW]["pid"], self.next = None, THIRD
            liaison.keep()
        self.assertEqual(self.record(liaison)["session"], THIRD)

    def test_a_conversation_that_never_reaches_the_app_gives_way_to_a_fresh_one(self):
        liaison.start()
        for _ in range(standing.TRIES):
            self.rows[OLD]["pid"] = None
            self.assertIn("own conversation", liaison.keep()[0])
        self.rows[OLD]["pid"], self.next = None, NEW
        liaison.keep()
        self.assertEqual(self.record(liaison)["session"], NEW)

    def test_no_swap_while_it_works_or_a_job_runs(self):
        liaison.start()
        self.rows[OLD]["state"], self.next = "working", NEW  # what Claude Code says while a background job runs, too
        with mock.patch.object(standing, "due", lambda *a: True):
            self.assertEqual(liaison.keep(), [])
        self.assertIn("later:", liaison.replace())
        self.assertIn("once its work is done", liaison.status())
        self.assertEqual((liaison.keep(), len(self.starts())), ([], 1))
        self.rows[OLD]["state"] = "done"
        self.assertIn("now that its work is done", liaison.keep()[0])
        self.assertEqual(self.record(liaison)["session"], NEW)
        self.assertNotIn("renew", self.record(liaison))

    def test_now_does_not_wait(self):
        liaison.start()
        self.rows[OLD]["state"], self.next = "working", NEW
        self.assertIn("on, as", liaison.replace(now=True))
        self.assertEqual(self.record(liaison)["session"], NEW)

    def test_one_given_work_while_the_new_one_starts_finishes_it(self):
        liaison.start()
        self.links, self.next = False, NEW
        liaison.replace(wait=4)
        self.rows[OLD]["state"] = "working"
        self.say(NEW, subtype="bridge_status", url=test_session.link(NEW))
        self.assertIn("was given something to do", liaison.keep()[0])
        self.assertTrue(self.rows[OLD]["pid"])
        self.assertNotIn(NEW, self.rows, "one at a time")
        self.assertTrue(self.record(liaison)["renew"])

    def test_each_start_writes_the_hook_that_tells_of_changed_rules(self):
        builder.start()
        path = config.DATA / "builder-settings.json"
        path.write_text("{}")
        self.rows[OLD]["pid"] = None
        builder.keep()  # goes on in its own conversation
        self.assertIn("rules.py", json.dumps(json.loads(path.read_text())["hooks"]["UserPromptSubmit"]))

    # --- the builder ---

    def test_a_builder_claude_code_ended_comes_back_in_its_own_conversation_with_what_waits(self):
        builder.start()
        self.assertIn("Saved", builder.ask('The person: "fix the thing"'))
        self.rows[OLD]["pid"] = None  # Claude Code ended it while it sat idle
        self.assertIn("in its own conversation", builder.keep()[0])
        last = self.starts()[-1]
        self.assertEqual(last[:3], ("--resume", OLD, "--bg"), "the same conversation, so the same link in the app")
        self.assertIn("fix the thing", last[3])
        self.assertNotIn("--settings", last, "flags would make a copy")
        self.assertEqual((builder.requests(), self.record(builder)["session"]), ([], OLD))

    def test_a_request_reaches_a_builder_that_is_up_when_it_is_free(self):
        builder.start()
        self.rows[OLD]["state"] = "working"
        builder.ask("the second thing")
        self.assertEqual(builder.keep(), [], "not in the middle of a turn")
        self.rows[OLD]["state"] = "done"
        self.assertIn("passed on 1 request", builder.keep()[0])
        self.assertIn(("stop", OLD[:8]), self.calls, "stopped first, or Claude Code would copy it")
        self.assertIn("the second thing", self.starts()[-1][3])
        self.assertEqual(builder.requests(), [])

    def test_requests_wait_while_another_session_holds_the_claim(self):
        builder.start()
        (config.DATA / "builder.json").write_text(json.dumps({"pid": os.getpid(), "session": "another", "what": "x", "since": "now"}))
        builder.ask("a third thing")
        with mock.patch.object(builder, "_alive", lambda pid: True):
            self.assertIn("another session holds the claim", builder.keep()[0])
            self.assertIn("1 request waiting", builder.status())
        self.assertEqual(len(builder.requests()), 1)

    def test_a_builder_that_holds_the_claim_is_never_swapped_for_a_fresh_one(self):
        builder.start()
        with mock.patch.object(standing, "due", lambda *a: True):
            (config.DATA / "builder.json").write_text(json.dumps({"pid": 1, "session": OLD, "what": "the change", "since": "now"}))
            self.assertEqual(builder.keep(), [])
            self.rows[OLD]["pid"] = None
            builder.keep()
            self.assertEqual(self.starts()[-1][:3], ("--resume", OLD, "--bg"))
            self.assertIn('builder claim "the change"', self.starts()[-1][3])
            (config.DATA / "builder.json").unlink()
            self.next = NEW
            self.assertIn("replaced for the day", builder.keep()[0])
        self.assertEqual(self.record(builder)["session"], NEW)


if __name__ == "__main__":
    unittest.main()
