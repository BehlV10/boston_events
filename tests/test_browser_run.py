"""tests/browser_run.py: Chrome that doesn't start gets another go, a failed check doesn't."""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import browser_run  # noqa: E402


def _done(code, out):
    return subprocess.CompletedProcess([], code, stdout=out, stderr="")


class RunPageTest(unittest.TestCase):
    def _runs(self, *results):
        with patch.object(browser_run.subprocess, "run", side_effect=results) as run, patch.object(browser_run.time, "sleep"), \
                patch("builtins.print"):
            return browser_run.run_page(["node"]), run.call_count

    def test_chrome_that_did_not_start_is_tried_again(self):
        off = _done(1, '{"error":"chrome did not start"}')
        proc, n = self._runs(off, _done(0, "{}"))
        self.assertEqual((proc.returncode, n), (0, 2))
        proc, n = self._runs(off, off, off)
        self.assertEqual((proc.returncode, n), (1, 3), "and it still fails when Chrome never starts")

    def test_a_failed_check_is_not_run_again(self):
        proc, n = self._runs(_done(1, '{"error":"never: the list"}'))
        self.assertEqual((proc.returncode, n), (1, 1))

    def test_every_script_says_when_chrome_did_not_start(self):
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".mjs"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    self.assertIn(browser_run.NOT_STARTED, f.read(), name)


if __name__ == "__main__":
    unittest.main()
