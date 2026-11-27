"""SerpApi showtimes: twice-weekly refresh, budget guards, parsing Google's showtimes box, snapshot reuse."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import scrapers
import serpapi_showtimes as sst
from scrapers import EASTERN


def _resp(payload):
    r = mock.Mock()
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


def _box(day_labels):
    return {"showtimes": [{"day": label, "movies": [
        {"name": "Wicked: For Good", "showing": [{"type": "Standard", "time": ["1:00pm", "7:30pm"]},
                                                 {"type": "IMAX", "time": ["9:45pm"]}]},
        {"name": "Star Wars Fan Event", "showing": [{"type": "Standard", "time": ["8:00pm"]}]}]}
        for label in day_labels]}


class Schedule(unittest.TestCase):
    def test_monday_and_thursday_only(self):
        mon = datetime(2026, 11, 30, 10, tzinfo=timezone.utc)          # a Monday
        snap = {"fetched_at": (mon - timedelta(days=4)).isoformat()}   # last Thursday
        self.assertTrue(sst.refresh_due(snap, mon, EASTERN))
        self.assertFalse(sst.refresh_due({"fetched_at": mon.isoformat()}, mon + timedelta(days=1), EASTERN))   # Tuesday
        thu = mon + timedelta(days=3)
        self.assertTrue(sst.refresh_due({"fetched_at": mon.isoformat()}, thu, EASTERN))

    def test_same_day_rerun_does_not_search_again(self):
        mon = datetime(2026, 11, 30, 10, tzinfo=timezone.utc)
        self.assertFalse(sst.refresh_due({"fetched_at": mon.isoformat()}, mon + timedelta(hours=5), EASTERN))

    def test_missed_run_is_made_up(self):
        sat = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
        self.assertTrue(sst.refresh_due({"fetched_at": (sat - timedelta(days=6)).isoformat()}, sat, EASTERN))
        self.assertTrue(sst.refresh_due({}, sat, EASTERN))


class Parsing(unittest.TestCase):
    def test_day_labels_and_dates(self):
        today = datetime(2026, 11, 27).date()    # a Friday
        self.assertEqual(sst._day_date({"day": "Today"}, 0, today), today)
        self.assertEqual(sst._day_date({"day": "Tomorrow"}, 1, today), today + timedelta(days=1))
        self.assertEqual(sst._day_date({"day": "Mon"}, 3, today), datetime(2026, 11, 30).date())
        self.assertEqual(sst._day_date({"day": "Sat", "date": "Nov 28"}, 1, today), datetime(2026, 11, 28).date())
        self.assertEqual(sst._day_date({"day": "Fri", "date": "Jan 2"}, 6, datetime(2026, 12, 29).date()),
                         datetime(2027, 1, 2).date())

    def test_every_time_and_format_is_kept(self):
        today = datetime(2026, 11, 27).date()
        rows = sst.rows_from_result(_box(["Today", "Tomorrow"]), {}, today, EASTERN)
        self.assertEqual(len(rows), 8)
        self.assertIn({"title": "Wicked: For Good", "start": "2026-11-28T21:45:00-05:00", "format": "IMAX"}, rows)


class Refresh(unittest.TestCase):
    cinemas = [{"name": "AMC Boston Common 19", "address": "175 Tremont St", "url": "https://amc/bc"},
               {"name": "Landmark Kendall Square Cinema", "address": "355 Binney St", "url": "https://lm"}]

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "snap.json")
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.dir.cleanup()

    def _get(self, left=200):
        def fake(url, params=None, timeout=None):
            if url == sst.ACCOUNT_URL:
                return _resp({"total_searches_left": left})
            self.assertIn("showtimes", params["q"])
            return _resp(_box(["Today", "Tomorrow"]))
        return fake

    def test_no_key_no_searches(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(sst.requests, "get") as get:
            self.assertEqual(sst.refresh(self.cinemas, self.path, "Boston", EASTERN), {})
        get.assert_not_called()

    def test_refresh_writes_snapshot_and_counts_searches(self):
        with mock.patch.dict(os.environ, {"SERPAPI_KEY": "k"}, clear=True), \
                mock.patch.object(sst.requests, "get", side_effect=self._get()):
            snap = sst.refresh(self.cinemas, self.path, "Boston", EASTERN, now=self.now, log=lambda *a: None)
        self.assertEqual(set(snap["theatres"]), {c["name"] for c in self.cinemas})
        self.assertEqual(sum(snap["searches"].values()), 2)
        with open(self.path) as fh:
            self.assertEqual(json.load(fh)["fetched_at"], snap["fetched_at"])

    def test_low_account_balance_keeps_old_snapshot(self):
        with mock.patch.dict(os.environ, {"SERPAPI_KEY": "k"}, clear=True), \
                mock.patch.object(sst.requests, "get", side_effect=self._get(left=5)) as get:
            self.assertEqual(sst.refresh(self.cinemas, self.path, "Boston", EASTERN, now=self.now, log=lambda *a: None), {})
        self.assertEqual(get.call_count, 1)    # only the free account call
        self.assertFalse(os.path.exists(self.path))

    def test_monthly_cap_keeps_old_snapshot(self):
        month = self.now.astimezone(EASTERN).strftime("%Y-%m")
        with open(self.path, "w") as fh:
            json.dump({"fetched_at": (self.now - timedelta(days=6)).isoformat(), "searches": {month: 119}}, fh)
        with mock.patch.dict(os.environ, {"SERPAPI_KEY": "k"}, clear=True), \
                mock.patch.object(sst.requests, "get") as get:
            sst.refresh(self.cinemas, self.path, "Boston", EASTERN, now=self.now, log=lambda *a: None)
        get.assert_not_called()

    def test_scraper_folds_snapshot_into_film_listings(self):
        tomorrow = (self.now.astimezone(EASTERN) + timedelta(days=1)).date()
        start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 19, 30, tzinfo=EASTERN)
        snap = {"fetched_at": self.now.isoformat(), "theatres": {
            "Landmark Kendall Square Cinema": [
                {"title": "Wicked: For Good", "start": start.isoformat(), "format": "Standard"},
                {"title": "Wicked: For Good", "start": (start + timedelta(hours=2)).isoformat(), "format": "IMAX"}]}}
        with open(self.path, "w") as fh:
            json.dump(snap, fh)
        with mock.patch.dict(os.environ, {"SERPAPI_KEY": "k"}, clear=True), \
                mock.patch.object(sst.requests, "get") as get:
            evs = scrapers.scrape_serpapi_showtimes("u", "ua", path=self.path, now=self.now)
        get.assert_not_called()    # fresh snapshot: no searches
        self.assertEqual(len(evs), 1)
        self.assertTrue(evs[0]["film_only"])
        self.assertEqual(len(evs[0]["showtimes"]), 2)
        self.assertEqual(evs[0]["address"], "355 Binney St, Cambridge, MA 02142")
        self.assertIn("7:30pm, 9:30pm", evs[0]["description"])

    def test_registered_behind_its_key(self):
        v = next(v for v in scrapers._ALL_VENUES if v["name"] == "Cinema showtimes (SerpApi)")
        self.assertEqual(v["requires_env"], "SERPAPI_KEY")


if __name__ == "__main__":
    unittest.main()
