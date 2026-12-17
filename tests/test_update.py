"""Updating keeps what is the person's, says what drifted, and changes nothing when it cannot be done cleanly."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import config, service, update
from core.config import Refused
from tests.test_card import sh

GOOD = "import unittest\nclass T(unittest.TestCase):\n    def test(self): pass\n"


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.public, self.there, self.here = self.tmp / "public.git", self.tmp / "there", self.tmp / "here"
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "main", str(self.public))
        sh(self.tmp, "git", "clone", "-q", str(self.public), str(self.there))
        (self.there / "tests").mkdir()
        self.release("First", **{"a.txt": "one\n" + "\n" * 9 + "two\n", "CHANGELOG.md": "# Changelog\n\n- old\n", "tests/test_it.py": GOOD, ".gitignore": "config.toml\ndata/\n"})
        sh(self.tmp, "git", "clone", "-q", str(self.public), str(self.here))
        (self.here / "config.toml").write_text("mine = true\n")
        for patch in (mock.patch.object(config, "ROOT", self.here), mock.patch.object(config, "CONFIG", self.here / "config.toml"),
                      mock.patch.object(config, "DATA", self.here / "data"), mock.patch.object(service, "state", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def commit(self, where, message, files):
        for name, text in files.items():
            (where / name).write_text(text)
        sh(where, "git", "add", "-A")
        sh(where, "git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)

    def release(self, message, **files):
        self.commit(self.there, message, files)
        sh(self.there, "git", "push", "-q", "origin", "HEAD:main")

    def read(self, name="a.txt"):
        return (self.here / name).read_text()

    def test_it_brings_the_new_version_and_leaves_what_is_theirs(self):
        self.release("New", **{"a.txt": "ONE\n" + "\n" * 9 + "two\n", "CHANGELOG.md": "# Changelog\n\n- A new thing.\n- old\n"})
        self.assertEqual((update.look()["behind"], update.look()["new"]), (1, ["A new thing."]))
        said = "\n".join(update.run())
        self.assertIn("updated: A new thing.", said)
        self.assertIn("the same as the public version", said)
        self.assertEqual((self.read()[:3], self.read("config.toml")), ("ONE", "mine = true\n"))
        self.assertEqual(len(list((self.here / "data" / "backups").glob("config-before-update-*"))), 1)
        update.undo()
        self.assertEqual(self.read()[:3], "one")

    def test_a_change_made_here_is_said_and_kept(self):
        self.commit(self.here, "Mine", {"a.txt": "one\n" + "\n" * 9 + "TWO\n"})
        self.assertIn("1 shared file changed here and not in the public version: a.txt", update.words(update.look())[0])
        self.release("New", **{"a.txt": "ONE\n" + "\n" * 9 + "two\n"})
        self.assertIn("a.txt", update.run()[-2])
        self.assertEqual(self.read(), "ONE\n" + "\n" * 9 + "TWO\n")

    def test_once_the_public_version_has_the_change_it_is_no_drift_any_more(self):
        same = {"a.txt": "one\n" + "\n" * 9 + "TWO\n"}
        self.commit(self.here, "Mine", same)
        self.release("Taken in, under another name", **same)
        self.assertIn("the same as the public version", update.run())
        sh(self.here, "git", "diff", "--quiet", "origin/main")
        self.assertEqual(update._git("rev-list", "--count", "origin/main..HEAD"), "0")

    def test_what_cannot_be_brought_together_changes_nothing(self):
        self.commit(self.here, "Mine", {"a.txt": "mine\n"})
        self.release("New", **{"a.txt": "theirs\n"})
        with self.assertRaisesRegex(Refused, "same lines changed.*a.txt"):
            update.run()
        self.assertEqual(self.read(), "mine\n")

    def test_a_change_never_committed_stops_it(self):
        self.release("New", **{"b.txt": "new\n"})
        (self.here / "a.txt").write_text("by hand\n")
        with self.assertRaisesRegex(Refused, "never committed: a.txt"):
            update.run()
        self.assertEqual(self.read(), "by hand\n")

    def test_a_version_whose_tests_fail_here_is_not_taken(self):
        self.release("Broken", **{"tests/test_it.py": GOOD.replace("pass", "self.fail('no')")})
        with self.assertRaisesRegex(Refused, "tests fail on this computer"):
            update.run()
        self.assertEqual(self.read("tests/test_it.py"), GOOD)
        self.assertEqual(update._git("worktree", "list").count("\n"), 0)

    def test_undo_never_drops_work_done_since(self):
        self.release("New", **{"b.txt": "new\n"})
        update.run()
        self.commit(self.here, "Since then", {"c.txt": "x\n"})
        with self.assertRaisesRegex(Refused, "Since then"):
            update.undo()

    def test_without_a_public_version_it_says_so(self):
        sh(self.here, "git", "remote", "remove", "origin")
        self.assertIn("no public version", update.words(update.look())[0])
        with self.assertRaises(Refused):
            update.run()
