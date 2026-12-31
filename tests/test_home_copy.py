"""Calendars that refuse GitHub's servers are read from the Mac's copy (scripts/snapshot_home.py, scrapers.home_copy)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import scrapers  # noqa: E402
import snapshot_home  # noqa: E402

NAME = "Boston Public Market"


class HomeCopyTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = os.path.join(t.name, "home_snapshot.json")
        self.now = datetime.now(timezone.utc)
        self.event = {"name": "Trivia Night", "date": (self.now + timedelta(days=3)).isoformat(), "venue": NAME,
                      "url": "https://bostonpublicmarket.org/event/trivia", "category": "trivia"}
        for p in (mock.patch.object(scrapers, "HOME_SNAPSHOT_FILE", self.path),
                  mock.patch.object(scrapers, "_load_venue_cache", return_value=None),
                  mock.patch.object(scrapers, "_save_venue_cache"),
                  mock.patch.dict(scrapers._last_known_good, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def save(self, age_days):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({NAME: {"fetched_at": (self.now - timedelta(days=age_days)).isoformat(), "events": [self.event]}}, fh)

    def scrape(self, live):
        return scrapers._scrape_one({"name": NAME, "url": "https://bostonpublicmarket.org/events/", "ua": "ua", "scraper": live}, force=True)

    def test_a_fresh_copy_is_used_and_the_site_is_not_asked(self):
        self.save(4)
        live = mock.Mock(side_effect=AssertionError("asked the site itself"))
        with mock.patch.dict(scrapers.HOST_GATE.refused, {"bostonpublicmarket.org": "403"}):
            row = self.scrape(live)
        self.assertEqual([e["name"] for e in row["events"]], ["Trivia Night"])
        self.assertFalse(row.get("fallback"))
        live.assert_not_called()

    def test_without_a_fresh_copy_the_site_is_read_as_before(self):
        live = mock.Mock(return_value=[{**self.event, "name": "Read live"}])
        self.assertEqual([e["name"] for e in self.scrape(live)["events"]], ["Read live"])   # no file yet
        self.save(8)
        self.assertEqual([e["name"] for e in self.scrape(live)["events"]], ["Read live"])   # over a week old

    def test_other_sources_never_look_at_it(self):
        self.save(1)
        self.assertIsNone(scrapers.home_copy("Brookline Booksmith"))

    def test_every_name_is_a_source(self):
        self.assertEqual(set(snapshot_home.all_sources()), set(scrapers.HOME_READ_NAMES))


if __name__ == "__main__":
    unittest.main()
