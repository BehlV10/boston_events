"""A watched source that fails (RA, the Posh snapshot) keeps its last good list on the site, says so
in source health, and gets one GitHub issue until it works again."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import scrapers as S  # noqa: E402
import source_alerts as A  # noqa: E402
from source_health import source_status  # noqa: E402

SOON = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()


class LastGoodListWithTheReason(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(S, "CACHE_DIR", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _source(self, scraper):
        return {"name": "Resident Advisor Boston", "url": "https://ra.co/events/us/boston", "ua": "ua",
                "scraper": scraper, "default_category": "clubbing"}

    def test_failed_weekly_fetch_shows_last_weeks_list_and_records_why(self):
        def blocked(url, ua):
            raise RuntimeError("RA refused us (HTTP 403); kept last week's list")
        v = self._source(blocked)
        S._save_venue_cache(v["name"], [{"name": "Club Night", "date": SOON, "url": "https://ra.co/events/1",
                                        "venue": "Descent"}], fingerprint=S._scraper_fingerprint(v))
        with open(S._venue_cache_path(v["name"])) as fh:  # eight days old: due for its weekly fetch
            c = json.load(fh)
        c["ts"] = time.time() - 8 * 86400
        with open(S._venue_cache_path(v["name"]), "w") as fh:
            json.dump(c, fh)
        row = S._scrape_one(v)
        self.assertEqual([e["name"] for e in row["events"]], ["Club Night"])
        self.assertIsNone(row["error"])
        self.assertIn("HTTP 403", row["fallback_error"])
        self.assertEqual(source_status([row])[0]["status"], "stale")

    def test_within_the_week_the_saved_list_is_used_without_asking_ra(self):
        calls = []
        v = self._source(lambda url, ua: calls.append(url) or [])
        S._save_venue_cache(v["name"], [{"name": "Club Night", "date": SOON, "url": "u", "venue": "Descent"}],
                            fingerprint=S._scraper_fingerprint(v))
        with open(S._venue_cache_path(v["name"])) as fh:
            c = json.load(fh)
        c["ts"] = time.time() - 5 * 86400
        with open(S._venue_cache_path(v["name"]), "w") as fh:
            json.dump(c, fh)
        row = S._scrape_one(v)
        self.assertEqual(calls, [])
        self.assertTrue(row["cached"])
        self.assertEqual(A.status(row), None)


def _row(**kw):
    r = {"venue": "Resident Advisor Boston", "url": "https://ra.co/events/us/boston", "events": [{}] * 80,
         "error": None, "cached": False}
    r.update(kw)
    return r


class Alerts(unittest.TestCase):
    def test_opens_once_closes_when_working_ignores_cache_days(self):
        failing = _row(cached=True, fallback=True, fallback_error="RA refused us (HTTP 403)")
        self.assertEqual([a[:3] for a in A.plan([failing], {})],
                         [("open", "Resident Advisor Boston", "ra-scrape")])
        self.assertIn("HTTP 403", A.plan([failing], {})[0][3])
        self.assertIn("80 events", A.plan([failing], {})[0][3])
        self.assertEqual(A.plan([failing], {"ra-scrape": 7}), [])  # already open: no repeat
        self.assertEqual([a[0] for a in A.plan([_row()], {"ra-scrape": 7})], ["close"])
        self.assertEqual(A.plan([_row()], {}), [])
        self.assertEqual(A.plan([_row(cached=True)], {"ra-scrape": 7}), [])  # no fetch today: no news
        self.assertEqual(A.plan([_row(venue="Royale Boston", error="boom")], {}), [])  # not watched

    def test_posh_snapshot_going_stale_alerts_too(self):
        stale = _row(venue="Posh Boston", cached=True, fallback=True,
                     fallback_error="Posh snapshot is 8 days old (scripts/snapshot_posh.py hasn't run)")
        (action, _, label, body), = A.plan([stale], {})
        self.assertEqual((action, label), ("open", "posh-snapshot"))
        self.assertIn("launchctl kickstart", body)

    def test_main_calls_gh(self):
        calls = []

        def gh(*args):
            calls.append(args)
            return "[]" if args[:2] == ("issue", "list") else ""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"venues": [_row(error="RA returned no Boston listings", events=[])]}, fh)
        self.addCleanup(os.unlink, fh.name)
        A.main([fh.name], gh=gh, env={"GH_TOKEN": "x", "GITHUB_RUN_ID": "5", "GITHUB_REPOSITORY": "o/r"})
        create = next(c for c in calls if c[:2] == ("issue", "create"))
        self.assertIn("ra-scrape", create)
        self.assertIn("https://github.com/o/r/actions/runs/5", create[-1])
        calls.clear()
        A.main([fh.name], gh=gh, env={})  # no token: prints only
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
