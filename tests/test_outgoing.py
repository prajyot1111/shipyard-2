"""Nothing private leaves for the public repo, by any of the ways it could."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_card import sh
from tools import outgoing

ME = "1+sam@users.noreply.github.com"


class OutgoingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.public, self.here = self.tmp / "public.git", self.tmp / "here"
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "main", str(self.public))
        sh(self.tmp, "git", "clone", "-q", str(self.public), str(self.here))
        (self.here / outgoing.VENDOR).mkdir(parents=True)
        for name in outgoing.PUBLISHED:
            shutil.copy(outgoing.ROOT / outgoing.VENDOR / name, self.here / outgoing.VENDOR / name)
        self.commit("First", {"a.txt": "one\n"})
        sh(self.here, "git", "push", "-q", "origin", "HEAD:main")
        (self.here / ".git" / "info" / "exclude").write_text("work/\n")
        (self.here / "work").mkdir()
        (self.here / "work" / "private-words.txt").write_text("# ours\nacme => acme-corp\n")
        was = os.getcwd()
        os.chdir(self.here)
        self.addCleanup(os.chdir, was)
        patch = mock.patch.object(outgoing, "secrets", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)

    def commit(self, message, files, who=ME):
        for name, text in files.items():
            (self.here / name).write_text(text) if isinstance(text, str) else (self.here / name).write_bytes(text)
        sh(self.here, "git", "add", "-A")
        sh(self.here, "git", "-c", "user.name=Sam", "-c", f"user.email={who}", "commit", "-qm", message)

    def test_a_clean_change_is_fit(self):
        self.commit("Better", {"a.txt": "two, by acme-corp\n"})
        self.assertEqual(outgoing.check("HEAD"), 1)

    def test_every_place_a_private_word_can_hide(self):
        for what, message, files, who in (("a line", "x", {"a.txt": "for Acme\n"}, ME), ("the message", "Fix it\n\nindex of acme", {"a.txt": "2\n"}, ME),
                                          ("a file name", "x", {"acme.txt": "2\n"}, ME), ("a binary", "x", {"b.bin": b"\0\1acme"}, ME),
                                          ("the address", "x", {"a.txt": "3\n"}, "sam@work.example")):
            with self.subTest(what):
                self.commit(message, files, who)
                with self.assertRaises(SystemExit):
                    outgoing.check("HEAD")
                sh(self.here, "git", "reset", "-q", "--hard", "origin/main")

    def test_a_word_taken_out_by_a_later_commit_is_still_found(self):
        self.commit("x", {"a.txt": "for acme\n"})
        self.commit("Take it out", {"a.txt": "one\n"})
        with self.assertRaisesRegex(SystemExit, "a.txt: acme"):
            outgoing.check("HEAD")

    def test_the_words_of_the_pull_request_are_read_too(self):
        self.commit("x", {"a.txt": "2\n"})
        (self.tmp / "text.md").write_text("Seen at\nacme\n")
        with self.assertRaisesRegex(SystemExit, "text.md:2"):
            outgoing.check("HEAD", str(self.tmp / "text.md"))

    def test_the_hook_stops_a_push(self):
        tools = self.here / "tools"
        tools.mkdir()
        for name in ("outgoing.py", "pre-push", "gitleaks.toml"):
            shutil.copy(outgoing.ROOT / "tools" / name, tools / name)
        shutil.copy(tools / "pre-push", self.here / ".git" / "hooks" / "pre-push")
        self.commit("x", {"a.txt": "for acme\n"}, "sam@work.example")
        for to, why in (("fix", "sam@work.example, which would be public"), ("main", "open a pull request")):
            done = subprocess.run(["git", "push", "-q", "origin", f"HEAD:refs/heads/{to}"], cwd=self.here, capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"})
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(why, done.stderr)
        self.assertEqual(subprocess.run(["git", "ls-remote", str(self.public), "fix"], capture_output=True).stdout, b"")
