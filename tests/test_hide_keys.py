"""API keys never reach the saved error text: on 2026-12-21 a refused Ticketmaster request put its whole
address, apikey included, in the published crawl snapshot."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers

ADDRESS = "https://app.ticketmaster.com/discovery/v2/events.json?apikey=SECRETSECRET1234&size=200"


class HideKeys(unittest.TestCase):
    def test_key_parameters_are_hidden_and_the_rest_kept(self):
        self.assertEqual(scrapers.hide_keys(f"401 Client Error: Unauthorized for url: {ADDRESS}"),
                         "401 Client Error: Unauthorized for url: "
                         "https://app.ticketmaster.com/discovery/v2/events.json?apikey=hidden&size=200")
        for param in ("api_key", "apiKey", "key", "token", "access_token"):
            self.assertNotIn("SECRET", scrapers.hide_keys(f"failed: https://x.example/?a=1&{param}=SECRETSECRET1234"))
        self.assertEqual(scrapers.hide_keys("404 for https://x.example/monkey=bars?page=2"), "404 for https://x.example/monkey=bars?page=2")

    def test_a_key_we_hold_is_hidden_anywhere(self):
        with mock.patch.dict("os.environ", {"SOME_API_KEY": "abcd1234efgh5678"}):
            self.assertEqual(scrapers.hide_keys("bad header abcd1234efgh5678"), "bad header hidden")

    def _failing_source(self, last_good):
        def fail(_url, _ua, **_kw):
            raise RuntimeError(f"401 for url: {ADDRESS}")
        source = {"name": "Keyed source", "url": "https://keyed.example/", "ua": "ua", "scraper": fail, "default_category": "music"}
        with mock.patch.object(scrapers, "_load_venue_cache", return_value=last_good):
            return scrapers._scrape_one(source, force=True)

    def test_a_failed_source_is_saved_without_the_key(self):
        soon = (scrapers.datetime.now(scrapers.timezone.utc) + scrapers.timedelta(days=2)).isoformat()
        for last_good in (None, {"events": [{"name": "Show", "date": soon, "venue": "Hall", "url": "https://keyed.example/1"}]}):
            saved = json.dumps(self._failing_source(last_good), default=str)
            self.assertIn("apikey=hidden", saved)
            self.assertNotIn("SECRET", saved)


if __name__ == "__main__":
    unittest.main()
