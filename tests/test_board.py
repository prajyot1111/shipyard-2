"""What shows where: card types, the Ops log, and Done cards leaving the board."""

import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone

from core import cleanup, config, store
from core.config import Refused
from dashboard import view
from tests import test_card


class BoardTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        with open(config.CONFIG, "a") as f:
            f.write('[spaces.personal]\nconfig_dir = "~/.claude"\n')

    def test_the_type_comes_from_the_card(self):
        made = [store.create("work", "a", "a", "app"), store.create("work", "b", "b", "app", {"kind": "review"}),
                store.create("work", "c", "c", "app", {"kind": "research"}), store.create("personal", "d", "d"),
                store.create("personal", "e", "e", None, {"kind": "research"})]
        self.assertEqual([store.type_of(c) for c in made], ["work", "work", "research", "personal", "personal"])
        self.assertEqual([c["type"] for c in view.state()["cards"]], ["work", "work", "research", "personal", "personal"])

    def test_a_personal_to_do_is_filed_and_closed_without_a_session(self):
        card = store.create("personal", "Renew the passport", "renew it")
        self.assertEqual(store.move(card["id"], "done", "person", "done")["state"], "done")
        self.assertEqual(self.woken, [])

    def test_a_card_cannot_be_set_to_a_kind_that_does_not_exist(self):
        card = store.create("work", "a", "a", "app")
        with self.assertRaises(Refused):
            store.check_options({**card["options"], "kind": "ops"})
        store.check_options({**card["options"], "stack_base": "trunk"})

    def test_a_logged_run_is_in_the_ops_log_and_nowhere_else(self):
        made = store.log_run("work", "Disk", "how full?", "df -h", "71%", "liaison")
        self.assertEqual((made["state"], store.type_of(made)), ("done", "ops"))
        self.assertEqual(view.state()["cards"], [])
        self.assertEqual(view.state()["counts"]["ops"], 1)
        row = store.runs()[0]
        self.assertEqual((row["id"], row["ask"], row["ran"], row["result"], row["by"]), (made["id"], "how full?", "df -h", "71%", "liaison"))
        self.assertEqual(cleanup.once(), [])
        with self.assertRaises(Refused):
            store.log_run("work", "Disk", "how full?", " ", "71%", "liaison")

    def test_only_the_liaison_or_the_person_logs_a_run(self):
        call = [sys.executable, str(config.ROOT / "shipyard"), "ops", *"--title t --ask a --ran r --result x".split()]
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "SHIPYARD_CARD", "SHIPYARD_ACTOR")}
        env |= {"SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG)}
        for extra, ok in (({"CLAUDECODE": "1"}, False), ({"SHIPYARD_CARD": "s-1", "SHIPYARD_ACTOR": "liaison"}, False),
                          ({"CLAUDECODE": "1", "SHIPYARD_ACTOR": "liaison"}, True), ({}, True)):
            done = subprocess.run(call, env={**env, **extra}, capture_output=True, text=True)
            self.assertEqual(done.returncode == 0, ok, done.stderr)
        self.assertEqual([r["by"] for r in store.runs()], ["person", "liaison"])

    def test_a_finished_card_leaves_the_board_by_when_it_finished(self):
        new, old, open_one = (store.create("work", t, t, "app")["id"] for t in "abc")
        for card_id, days in ((new, 2), (old, 4)):
            store.move(card_id, "done", "person", "not needed")
            at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
            with store.db() as con:
                con.execute("UPDATE events SET at=? WHERE card=? AND kind='state'", (at, card_id))
        store.note(old, "shipyard", "tidied", "a week later")  # this must not bring it back
        state = view.state()
        self.assertEqual([c["id"] for c in state["cards"]], [new, open_one])
        self.assertEqual(state["counts"]["archive"], 1)
        self.assertEqual([c["id"] for c in view.archive()["rows"]], [old])
        with open(config.CONFIG) as f:
            text = f.read()
        config.CONFIG.write_text("done_days = 7\n" + text)
        self.assertEqual(view.archive()["rows"], [])
