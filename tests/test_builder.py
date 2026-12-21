"""Two builders never work on Shipyard at once."""

import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from core import builder, config
from core.config import Refused
from tests import test_card


class BuilderTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        self.others = []

    def other(self):
        """Another Claude Code session, still running. A stand-in process whose command says claude."""
        run = subprocess.Popen(["bash", "-c", "exec -a claude-other sleep 60"])  # bash: a plain sh (dash) has no exec -a
        self.addCleanup(run.kill)
        time.sleep(0.1)
        return run.pid

    def be(self, pid):
        return mock.patch.dict(os.environ, {"CLAUDE_PID": str(pid), "CLAUDE_CODE_SESSION_ID": f"{pid}-session"})

    def test_a_second_builder_is_refused_while_the_first_runs(self):
        first = self.other()
        with self.be(first):
            self.assertIn("yours", builder.claim("archive replaced sessions"))
        with self.be(os.getpid()), mock.patch.object(builder, "_alive", lambda pid: int(pid) in (first, os.getpid())):
            with self.assertRaisesRegex(Refused, "Another builder holds the claim.*archive replaced sessions"):
                builder.claim("the same thing")
            with self.assertRaisesRegex(Refused, "Do not go live"):
                builder.check()
            self.assertIn("held by", builder.status())
            self.assertIn("Taken from", builder.claim("it now", take=True))
            self.assertIn("yours", builder.check())

    def test_a_builder_whose_session_ended_holds_nothing(self):
        with self.be(999999):  # no such process
            builder.claim("old work")
        with self.be(os.getpid()), mock.patch.object(builder, "_alive", lambda pid: int(pid) == os.getpid()):
            self.assertEqual(builder.status(), "free: no builder is at work")
            self.assertIn("yours", builder.claim("new work"))
            self.assertEqual(builder.release(), "released")

    def test_only_a_claude_session_counts(self):
        self.assertTrue(builder._alive(self.other()))
        self.assertFalse(builder._alive(os.getpid()), "a process that is not Claude Code holds nothing")

    def test_the_liaison_may_look_and_the_command_works(self):
        self.assertIn("builder status", (config.ROOT / "core" / "liaison.py").read_text())
        env = {**os.environ, "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG)}
        env.pop("CLAUDE_PID", None)
        done = subprocess.run([sys.executable, str(config.ROOT / "shipyard"), "builder", "claim", "x"], env=env, capture_output=True, text=True)
        self.assertIn("Only a builder session claims", done.stderr)
