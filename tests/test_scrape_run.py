"""A scrape on a laptop that sleeps, goes offline or is killed (scrape_run.py)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrape_run
from scrape_run import Offline, ScrapeRun


class Refused(Exception):
    pass


class ScrapeRunTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.up = True

    def run_(self, **kw):
        run = ScrapeRun(probe=lambda: self.up, **{"steady_secs": 0.05, "give_up_secs": 5, "tick": 0.02, **kw})
        run.begin("t", self.dir.name)
        self.addCleanup(run.finish)
        return run

    def test_a_dropped_connection_pauses_and_reads_again(self):
        run, calls = self.run_(), []

        def read():
            calls.append(self.up)
            if len(calls) == 1:
                self.up = False
                threading.Timer(0.2, lambda: setattr(self, "up", True)).start()
                raise OSError("Failed to resolve")
            return ["event"]
        self.assertEqual(run.steady("a", read), ["event"])
        self.assertEqual(calls, [True, True])       # it did not try while offline
        self.assertEqual(run.finish(), 0)

    def test_an_empty_answer_during_an_outage_is_not_believed(self):
        run, answers = self.run_(), [[], ["event"]]

        def read():
            self.up = len(answers) == 1
            if not self.up:
                threading.Timer(0.1, lambda: setattr(self, "up", True)).start()
            return answers.pop(0)
        self.assertEqual(run.steady("a", read), ["event"])

    def test_sleep_during_a_read_repeats_it(self):
        run, calls = self.run_(), []
        real, slept = time.time, [0]

        def read():
            calls.append(1)
            if len(calls) == 1:
                slept[0] = 600          # the wall clock moves on, the monotonic clock does not
            return ["event"]
        with mock.patch.object(scrape_run.time, "time", lambda: real() + slept[0]):
            self.assertEqual(run.steady("a", read), ["event"])
        self.assertEqual(len(calls), 2)

    def test_an_ordinary_failure_or_refusal_is_not_repeated(self):
        run = self.run_()
        for exc in (ValueError("bad page"), Refused()):
            calls = []

            def read():
                calls.append(1)
                raise exc
            with self.assertRaises(type(exc)):
                run.steady("a", read, final=(Refused,))
            self.assertEqual(len(calls), 1)
        self.assertEqual(run.steady("b", lambda: []), [])
        self.assertEqual(run.finish(), 0)

    def test_giving_up_leaves_progress_for_the_next_run(self):
        self.up = False
        run = self.run_(give_up_secs=0.1)
        with self.assertRaises(Offline):
            run.steady("a", lambda: ["event"])
        started = run.started
        self.assertEqual(run.finish(), 1)
        self.up = True
        again = self.run_()
        self.assertTrue(again.resumed)
        self.assertEqual(again.started, started)
        again.finish()
        self.assertFalse(self.run_().resumed)       # finished: the next one starts over

    def test_what_counts_as_already_read(self):
        path = os.path.join(self.dir.name, "t_progress.json")
        for hours, resumed in ((5, True), (13, False)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"started": time.time() - hours * 3600}, f)
            run = self.run_()
            self.assertEqual(run.resumed, resumed)
            self.assertAlmostEqual(run.max_age(3600), 5 * 3600 if resumed else 3600, delta=5)
            self.assertAlmostEqual(run.max_age(3600, force=True), 5 * 3600 if resumed else 0, delta=5)
            run.finish()

    def test_nothing_changes_without_begin(self):
        run = ScrapeRun(probe=lambda: self.fail("asked"))
        self.assertEqual(run.steady("a", lambda: []), [])
        self.assertEqual((run.max_age(60), run.max_age(60, force=True), run.finish()), (60, 0, 0))


if __name__ == "__main__":
    unittest.main()
