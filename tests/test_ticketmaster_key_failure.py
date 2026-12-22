"""A bad Ticketmaster key never drops listings, and source health says why. NYC's secret held the command
that sets it instead of the key on 2026-12-22; here a refused key used to read as "no events" with no error."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers

PASTED = "gh secret set TICKETMASTER_API_KEY -R someone/some_repo"
SOON = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
API = "https://app.ticketmaster.com/discovery/v2/events.json"


def _refused(*_a, **_k):
    r = requests.Response()
    r.status_code, r.reason, r.url, r._content = 401, "Unauthorized", API, json.dumps({"fault": {}}).encode()
    return r


class BadKey(unittest.TestCase):
    sources = [
        {"name": "Ticketmaster", "url": "https://www.ticketmaster.com/", "ua": "ua", "scraper": scrapers.scrape_ticketmaster},
        {"name": "Paradise Rock Club", "url": f"{API}?venueId=x", "ua": "ua", "scraper": scrapers.scrape_ticketmaster_discovery},
        {"name": "Fenway Park", "url": f"{API}?venueId=y", "ua": "ua", "scraper": scrapers.scrape_fenway_park},
        {"name": "Boch Center", "url": "https://www.bochcenter.org/", "ua": "ua", "scraper": scrapers.scrape_boch_center},
    ]

    def _run(self, source, key):
        saved = [{"name": "Kept Show", "date": SOON, "venue": source["name"], "url": "https://x.example/1"}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(scrapers, "CACHE_DIR", tmp), \
                mock.patch.dict(scrapers._last_known_good, clear=True), \
                mock.patch.dict("os.environ", {"TICKETMASTER_API_KEY": key}), \
                mock.patch.object(scrapers._SESSION, "get", side_effect=_refused) as get:
            scrapers._save_venue_cache(source["name"], saved)
            result = scrapers._scrape_one(source, force=True)
            on_disk = scrapers._load_venue_cache(source["name"])["events"]
        return result, on_disk, get.call_count

    def test_listings_stay_and_health_says_why(self):
        for source in self.sources:
            for key, why, calls in ((PASTED, "isn't a key", 0), ("a1" * 16, "401", 1)):
                with self.subTest(source=source["name"], why=why):
                    result, on_disk, made = self._run(source, key)
                    self.assertEqual([e["name"] for e in result["events"]], ["Kept Show"])
                    self.assertEqual([e["name"] for e in on_disk], ["Kept Show"])
                    self.assertIn(why, result["fallback_error"])
                    self.assertNotIn("gh secret", result["fallback_error"])
                    self.assertEqual(made, calls)


if __name__ == "__main__":
    unittest.main()
