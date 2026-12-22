import importlib.util
import json
import os
import tempfile
import unittest

_spec = importlib.util.spec_from_file_location(
    "failure_log", os.path.join(os.path.dirname(__file__), "..", "scripts", "failure_log.py"))
fl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fl)


class FailureLogTest(unittest.TestCase):
    def setUp(self):
        self.report = {"generated_at": "2026-11-29T10:00:00+00:00", "sources": [
            {"source": "New Broken", "url": "https://www.example.com/x", "status": "error", "events": 0, "error": "boom"},
            {"source": "Still Broken", "url": "https://www.meetup.com/find/?k=1", "status": "empty", "events": 0},
            {"source": "Regressed", "url": "https://a.org", "status": "refused", "events": 0},
            {"source": "Back Up", "url": "https://b.org", "status": "ok", "events": 9},
            {"source": "EB Detail Refused", "url": "https://www.eventbrite.com/o/1", "status": "refused", "events": 12},
        ]}
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.path = os.path.join(self.dir, "source_status.json")
        with open(self.path, "w") as f:
            json.dump(self.report, f)
        self.runs_path, self.failures_path = fl.paths("NYC Fun Events", self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def _failures(self):
        return {r["Source"]: r for r in fl.read_csv(self.failures_path)}

    def test_files_are_named_per_site(self):
        self.assertTrue(self.runs_path.endswith("nyc-scrape-runs.csv"))
        self.assertTrue(fl.paths("Wicked Boston Events", self.dir)[1].endswith("wicked-scrape-failures.csv"))

    def test_a_scrape_is_logged_once(self):
        fl.run(self.path, "NYC Fun Events", "Local Mac", True, log_dir=self.dir)
        out = fl.run(self.path, "NYC Fun Events", "Local Mac", True, log_dir=self.dir)
        self.assertTrue(out["already_logged"])
        runs = fl.read_csv(self.runs_path)
        self.assertEqual([r["Run"] for r in runs], ["NYC — 2026-11-29 10:00 UTC"])
        self.assertEqual(self._failures()["Still Broken"]["Times failed"], "1")

    def test_skipped_sources_are_noted_not_failures(self):
        rows = [{"source": f"M{i}", "url": "https://www.meetup.com/g/", "status": "skipped", "events": 5,
                 "error": "skipped: meetup.com failed 6+ times in a row this run (serving stale cache)"} for i in range(3)]
        rows.append({"source": "E", "url": "https://www.eventbrite.com/o/1", "status": "skipped", "events": 2})
        self.assertFalse(any(fl.is_failure(r) for r in rows))
        self.assertEqual(fl.skipped_note(rows), "4 sources skipped after their site failed several times in a row "
                                                 "this run (their last good events were kept): meetup.com 3, eventbrite.com 1.")
        self.assertEqual(fl.skipped_note(self.report["sources"]), "")

    def test_failure_rules(self):
        s = self.report["sources"]
        self.assertEqual([fl.is_failure(r) for r in s], [True, True, True, False, False])
        self.assertEqual(fl.policy_of("https://www.meetup.com/find/?k=1"), "Robots.txt disallows /find/; ToS bans scrapers")
        self.assertEqual(fl.platform_of("https://www.example.com/x"), "example.com")

    def test_creates_updates_regresses_and_recovers(self):
        base = {"Site": "NYC Fun Events", "First seen": "2026-11-20", "Notes": ""}
        fl.write_csv(self.failures_path, fl.FAILURE_FIELDS, [
            dict(base, Source="Still Broken", Status="Empty", **{"Follow-up": "To do", "Times failed": "2"}),
            dict(base, Source="Regressed", Status="Error", **{"Follow-up": "Fixed", "Times failed": "1"}),
            dict(base, Source="Back Up", Status="Error", Notes="Asked the venue.",
                 **{"Follow-up": "Won't fix", "Times failed": "4"}),
        ])
        out = fl.run(self.path, "NYC Fun Events", "Local Mac", True, log_dir=self.dir)
        self.assertEqual(out, {"failing": 3, "created": 1, "updated": 2, "recovered": 1})

        (run,) = fl.read_csv(self.runs_path)
        self.assertEqual((run["Errors"], run["Deployed"], run["Failing"]), ("1", "yes", "3"))

        rows = self._failures()
        self.assertEqual(rows["Still Broken"]["Times failed"], "3")
        self.assertEqual(rows["Still Broken"]["Follow-up"], "To do")
        self.assertEqual(rows["Still Broken"]["First seen"], "2026-11-20")
        self.assertEqual(rows["Regressed"]["Follow-up"], "To do")          # was Fixed, failing again
        self.assertEqual(rows["Back Up"]["Status"], "Recovered")
        self.assertEqual(rows["Back Up"]["Follow-up"], "Won't fix")        # left for the editor
        self.assertEqual(rows["Back Up"]["Notes"], "Asked the venue. Working again on 2026-11-29.")
        new = rows["New Broken"]
        self.assertEqual((new["Follow-up"], new["Times failed"], new["Link"], new["Error detail"]),
                         ("To do", "1", "https://www.example.com/x", "boom"))

    def test_exhibition_venues_that_need_a_look(self):
        row = {"source": fl.EXHIBITION + "Quiet Room", "status": "empty", "error": "no shows read for 25 days", "url": "https://q.org"}
        fl.run(self.path, "NYC Fun Events", "Local Mac", False, log_dir=self.dir, extra=[row])
        self.assertEqual(self._failures()["Exhibitions: Quiet Room"]["Follow-up"], "To do")
        self.report["generated_at"] = "2026-11-30T10:00:00+00:00"
        with open(self.path, "w") as f:
            json.dump(self.report, f)
        fl.run(self.path, "NYC Fun Events", "Local Mac", False, log_dir=self.dir, extra=[])
        self.assertEqual(self._failures()["Exhibitions: Quiet Room"]["Status"], "Recovered")

    def test_dry_run_writes_nothing(self):
        fl.run(self.path, "NYC Fun Events", "Local Mac", False, log_dir=self.dir, dry_run=True)
        self.assertFalse(os.path.exists(self.runs_path))

    def test_main_skips_without_status_file_and_never_raises(self):
        self.assertEqual(fl.main(["--site", "NYC Fun Events", "--status", os.path.join(self.dir, "nope.json"),
                                  "--dir", self.dir]), 0)
        orig = fl.run
        try:
            def boom(*a, **k):
                raise RuntimeError("disk full")
            fl.run = boom
            self.assertEqual(fl.main(["--site", "NYC Fun Events", "--status", self.path, "--dir", self.dir]), 0)
        finally:
            fl.run = orig


if __name__ == "__main__":
    unittest.main()
