"""A session that is running is told when RULES.md changes: once, in full, and only when it changed."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config, rules, session, store
from tests import test_card


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="a folder "))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.rules = self.tmp / "RULES.md"
        self.check = rules.check(self.rules, self.tmp / "seen" / "$CLAUDE_CODE_SESSION_ID.md")

    def step(self, who="one", event="PostToolUse", check=None, **more):
        """What the hook tells the session, run the way Claude Code runs it."""
        done = subprocess.run(["sh", "-c", check or self.check], input=json.dumps({"hook_event_name": event, **more}), capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "CLAUDE_CODE_SESSION_ID": who})
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        if not done.stdout:
            return ""
        out = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], event)
        return out["additionalContext"]

    def test_each_session_is_told_once_for_each_change(self):
        self.assertEqual(self.step(), "", "no rules, nothing to say")
        self.rules.write_text("- Plans in one page.\n")
        self.assertIn("Plans in one page", self.step(event="UserPromptSubmit"))
        self.assertEqual(self.step(), "")
        self.assertIn("Plans in one page", self.step("two"), "another session hears it too")
        self.rules.write_text("- No cards after 18:00.\n")
        self.assertIn("No cards after 18:00", self.step())
        self.rules.unlink()
        self.assertIn("no longer hold", self.step())
        self.assertEqual(self.step(), "")

    def test_a_helper_agent_does_not_swallow_the_news(self):
        self.rules.write_text("- Plans in one page.\n")
        self.assertEqual(self.step(agent_id="helper"), "")
        self.assertIn("Plans in one page", self.step())

    def test_a_card_is_told_only_what_its_brief_did_not_say(self):
        test_card.CardTest.setUp(self)
        with mock.patch.object(config, "RULES", self.rules):
            self.rules.write_text("- Plans in one page.\n")
            card_id = test_card.CardTest.started(self)
            hooks = json.loads(session.settings(store.get(card_id)).read_text())["hooks"]
        for event in rules.EVENTS:
            self.assertEqual(self.step(check=hooks[event][-1]["hooks"][0]["command"], event=event), "", "the brief has them")
        self.rules.write_text("- Two pages are fine.\n")
        self.assertIn("Two pages", self.step(check=hooks["PostToolUse"][-1]["hooks"][0]["command"]))
        self.assertTrue(any("news.py" in h["hooks"][0]["command"] for h in hooks["PostToolUse"]), "news of the card still arrives")


if __name__ == "__main__":
    unittest.main()
