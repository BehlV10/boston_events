"""The Mac snapshot jobs wait for a connection (scripts/launchd/when_online.py)."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "launchd"))
import when_online as w


def sh(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", cwd, *args], check=True, capture_output=True, text=True).stdout


class WhenOnlineTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.origin, self.repo = os.path.join(t.name, "origin.git"), os.path.join(t.name, "repo")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "clone", "-q", self.origin, self.repo], check=True, capture_output=True)
        sh(self.repo, "checkout", "-q", "-b", "main")
        sh(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        sh(self.repo, "push", "-q", "-u", "origin", "main")
        for p in (mock.patch.object(w, "REPO", self.repo), mock.patch.object(w, "log")):
            p.start()
            self.addCleanup(p.stop)
        self.ran = []

    def go(self, codes, up=lambda: True, **kw):
        def run(command, cwd):
            self.ran.append(command)
            return codes.pop(0)
        return w.main(["job"], probe=up, run=run, **{"steady": 0, "pause": 0.01, "give_up": 5, **kw})

    def test_waits_then_runs_once(self):
        answers = [False, False, False]
        self.assertEqual(self.go([0], up=lambda: answers.pop() if answers else True), 0)
        self.assertEqual((len(self.ran), answers), (1, []))

    def test_a_refusal_is_not_repeated(self):
        self.assertEqual(self.go([1, 0]), 1)
        self.assertEqual(len(self.ran), 1)

    def test_a_drop_during_the_job_is_repeated(self):
        up = [True, True, False]     # before, still steady, gone when the job fails
        self.assertEqual(self.go([1, 0], up=lambda: up.pop(0) if up else True), 0)
        self.assertEqual(len(self.ran), 2)

    def test_no_connection_at_all(self):
        self.assertEqual(self.go([0], up=lambda: False, give_up=0.1), 1)
        self.assertEqual(self.ran, [])

    def test_an_unsent_snapshot_is_sent_without_reading_the_site_again(self):
        sh(self.repo, "commit", "-q", "--allow-empty", "-m", "snapshot")
        self.assertEqual(self.go([0]), 0)
        self.assertEqual(self.ran, [])
        self.assertIn("snapshot", sh(self.origin, "log", "main", "--format=%s"))


if __name__ == "__main__":
    unittest.main()
