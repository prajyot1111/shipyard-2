"""Steps for after a card ships: how they are read, ticked and asked about, and when the card may leave the board."""

import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone

from core import config, later, store
from core.config import Refused
from dashboard import view
from tests import test_card

RESULT = """# Done

## After this ships

### Change the password
Waits for: the hotfix is live

1. Make the login:
   ```sql
   ## not a heading
   ### nor this
   ```
2. Use it.

### Clean up git

## Pull request
### Not a step
"""


class LaterTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)

    def card(self, days=0, why="merged", closed=False):
        """A done card with two later steps, that ended some days ago."""
        card_id = store.create("work", "Fix it", "please", "app")["id"]
        (config.card_dir(card_id) / "result.md").write_text(RESULT)
        store.move(card_id, "done", "watcher", why, **({"closed": True} if closed else {}))
        at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        with store.db() as con:
            con.execute("UPDATE events SET at=? WHERE card=? AND kind='state'", (at, card_id))
        return card_id

    def look(self, card_id):
        return later.look(store.get(card_id))

    def where(self, card_id):
        return next(shelf for shelf, cards in view.shelves().items() if card_id in [c["id"] for c in cards])

    def listed(self):
        env = {**os.environ, "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG)}
        return subprocess.run([sys.executable, str(config.ROOT / "shipyard"), "list"], env=env, capture_output=True, text=True).stdout

    def test_steps_are_read_with_their_words_and_nothing_else(self):
        first, second = later.read(RESULT)
        self.assertEqual((first["title"], first["waits"]), ("Change the password", "the hotfix is live"))
        self.assertIn("### nor this", first["how"])
        self.assertTrue(first["how"].rstrip().endswith("2. Use it."))
        self.assertEqual((second["key"], second["waits"], second["how"].strip()), ("clean-up-git", "", ""))

    def test_a_shipped_card_asks_once_and_stays_until_it_is_settled(self):
        card_id = self.card(days=9)
        self.assertTrue(self.look(card_id)["ask"])
        self.assertIn('ask: follow up on "Change the password", "Clean up git"?', self.listed())
        self.assertEqual(self.where(card_id), "board")
        later.answer(card_id, True, "person")
        self.assertFalse(self.look(card_id)["ask"])
        self.assertNotIn(card_id, self.listed())
        self.assertEqual(self.where(card_id), "board")
        later.tick(card_id, "change", True, "liaison")
        later.tick(card_id, "Clean up git", True, "person")
        self.assertEqual(self.look(card_id)["left"], 0)
        self.assertEqual(self.where(card_id), "archive")

    def test_no_follow_up_lets_it_go_with_its_steps(self):
        card_id = self.card(days=9)
        later.answer(card_id, False, "person")
        self.assertEqual((self.where(card_id), self.look(card_id)["left"], self.look(card_id)["ask"]), ("archive", 2, False))

    def test_a_card_closed_without_shipping_asks_nothing(self):
        card_id = self.card(days=9, why="not needed", closed=True)
        self.assertEqual((self.look(card_id)["ask"], self.where(card_id)), (False, "archive"))
        with self.assertRaises(Refused):
            later.answer(card_id, True, "person")

    def test_a_tick_outlives_a_new_version_and_can_be_taken_back(self):
        card_id = self.card()
        later.tick(card_id, "clean-up-git", True, "person")
        (config.card_dir(card_id) / "result.md").write_text(RESULT.replace("2. Use it.", "2. Use it well."))
        self.assertEqual(self.look(card_id)["left"], 1)
        later.tick(card_id, "clean-up-git", False, "person")
        self.assertEqual(self.look(card_id)["left"], 2)
        with self.assertRaises(Refused):
            later.tick(card_id, "c", True, "person")
