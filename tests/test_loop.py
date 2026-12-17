"""What the loop must get right: one start at a time, and alarms that end when the trouble does."""

import threading
import time
import unittest
from unittest import mock

from core import store, watch, work
from core.config import Refused
from tests import test_card


class LoopTest(unittest.TestCase):
    started = test_card.CardTest.started

    def setUp(self):
        test_card.CardTest.setUp(self)

    def test_a_card_started_twice_at_once_starts_once(self):
        card_id = store.create("work", "Fix it", "please", "app")["id"]
        stories, failed = [], []

        def slow_story(i):
            stories.append(i)
            time.sleep(0.5)

        def go(actor):
            try:
                work.start(card_id, actor)
            except Exception as error:
                failed.append(error)
        with mock.patch.object(work, "_story", slow_story):
            both = [threading.Thread(target=go, args=(who,)) for who in ("liaison", "loop")]
            [t.start() for t in both]
            [t.join() for t in both]
        self.assertEqual((stories, failed), ([card_id], []))
        self.assertEqual(store.get(card_id)["state"], "planning")
        self.assertIsNone(store.get(card_id)["needs"])

    def failing(self, state, needs=None):
        """A card whose pull request could not be checked often enough to say so, then could."""
        card_id = self.started()
        with store.db() as con:
            con.execute("UPDATE cards SET state=? WHERE id=?", (state, card_id))
        store.update(card_id, needs=needs, pr={"number": 1})
        with mock.patch.object(watch.work, "host", side_effect=Refused("no network")):
            for _ in range(watch.TROUBLE_AFTER + 1):
                watch.once()
        during = store.get(card_id)["needs"]
        place = mock.Mock()
        place.look.return_value = {"state": "open", "head": "a", "comments": [], "reviews": [], "ci": {"state": "passed"}}
        with mock.patch.object(watch.work, "host", return_value=place):
            watch.once()
        return during, store.get(card_id)["needs"]

    def test_the_alarm_about_checking_ends_with_the_next_good_check(self):
        during, after = self.failing("shipping")
        self.assertIn("cannot be checked", during)
        self.assertIsNone(after)

    def test_the_alarm_never_hides_what_already_waits(self):
        ready = "Ready to send: 1 reply. Ship sends them."
        self.assertEqual(self.failing("shipping", ready), (ready, ready))
        self.assertEqual(self.failing("result_ready"), (None, None))
