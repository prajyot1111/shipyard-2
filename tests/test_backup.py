"""The hourly copy: what is in it, that it opens again, and that a failure is said. The store here is a folder."""

import json
import shutil
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from core import backup, config, store
from core.config import Refused
from tests import test_card


@unittest.skipUnless(shutil.which("rclone") and shutil.which("gpg"), "needs rclone and gpg")
class BackupTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        self.store, key, conf = self.tmp / "store", self.tmp / "key", self.tmp / "rclone.conf"
        key.write_text("made up for this test\n")
        conf.write_text("")
        with open(config.CONFIG, "a") as f:
            f.write(f'[backup]\nstore = "{self.store}"\nrclone_config = "{conf}"\nkey_file = "{key}"\n')
        self.card = store.create("work", "Fix it", "the words to keep", "app")["id"]

    def test_a_copy_opens_again_with_the_cards_and_without_what_stays_here(self):
        folder = config.card_dir(self.card)
        (folder / "plan.md").write_text("# Plan\n")
        (folder / "session.lock").write_text("")
        (folder / "away").symlink_to("/etc/hosts")
        (config.DATA / "backups").mkdir()
        (config.DATA / "backups" / "private.md").write_text("stays here")
        self.assertIn("fetched back and opened", backup.run())
        sealed = next(self.store.glob("shipyard-*.gpg"))
        self.assertNotIn(b"the words to keep", sealed.read_bytes())
        out = self.tmp / "out"
        backup.restore(out)
        with mock.patch.object(config, "DATA", out / "data"):
            self.assertEqual(store.get(self.card)["ask"], "the words to keep")
        names = {str(p.relative_to(out)) for p in out.rglob("*") if "code.git" not in p.parts}
        self.assertIn(f"data/cards/{self.card}/plan.md", names)
        self.assertIn("config.toml", names)
        self.assertFalse([n for n in names if "backups" in n or n.endswith((".lock", "away"))])
        self.assertIsNone(backup.trouble())
        with self.assertRaises(Refused):
            backup.restore(out)

    def test_a_backup_that_keeps_failing_is_said(self):
        with mock.patch.object(backup, "_rclone", side_effect=Refused("no network")), self.assertRaises(Refused):
            backup.run()
        self.assertIsNone(backup.trouble())  # one bad hour is not news
        record = json.loads(backup._file().read_text())
        ago = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
        backup._file().write_text(json.dumps({**record, "first": ago}))
        self.assertIn("no network", backup.trouble())

    def test_old_copies_thin_out_and_the_newest_always_stays(self):
        now = datetime(2026, 12, 17, 12, 30, tzinfo=timezone.utc)
        names = [f"shipyard-{now - timedelta(hours=h):%Y%m%dT%H%M%SZ}.tar.gz.gpg" for h in range(24 * 90)]
        left = sorted(set(names) - set(backup.dropped(names, now)))
        self.assertEqual(set(names[:24]) - set(left), set())
        self.assertTrue(24 + 29 + 2 <= len(left) <= 24 + 31 + 4, len(left))
        old = [names[-1]]
        self.assertEqual(backup.dropped(old, now), [])
