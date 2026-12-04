"""The Foundry (Cambridge): events from the two Softr lists embedded on its events page."""
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402

META = {"fields": [
    {"id": "t1", "name": "Program title"}, {"id": "s1", "name": "Start"}, {"id": "e1", "name": "End"},
    {"id": "f1", "name": "Free"}, {"id": "c1", "name": "Category"}, {"id": "c2", "name": "Foundry-led category"},
]}
FOUNDRY_LED = {"items": [
    {"id": "recMarket", "fields": {"t1": "Foundry Winter Market", "s1": "2026-12-04T23:00:00.000Z",
                                   "e1": "2026-12-05T02:00:00.000Z", "c2": {"label": "Events"}}},
    {"id": "recPast", "fields": {"t1": "Old Class", "s1": "2026-11-01T23:00:00.000Z"}},
]}
COMMUNITY_LED = {"items": [
    {"id": "recHK", "fields": {"t1": "Hong Kong Night", "s1": "2026-12-05T23:30:00.000Z",
                               "e1": "2026-12-06T02:00:00.000Z", "f1": {"label": "Free to attend"},
                               "c1": {"label": "Community Organizing"}}},
    {"id": "recBlank", "fields": {"t1": "", "s1": "2026-12-05T23:30:00.000Z"}},
]}


class FoundryCambridgeTest(unittest.TestCase):
    def test_events(self):
        fixed = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
        real_dt = scrapers.datetime

        class _DT(real_dt):
            @classmethod
            def now(cls, tz=None):
                return fixed

        def _resp(payload):
            r = MagicMock()
            r.json.return_value = payload
            return r

        def _post(url, **kw):
            return _resp(FOUNDRY_LED if "c199b253" in url else COMMUNITY_LED)

        with patch.object(scrapers, "datetime", _DT), \
                patch.object(scrapers._SESSION, "get", return_value=_resp(META)), \
                patch.object(scrapers._SESSION, "post", side_effect=_post):
            evs = scrapers.scrape_foundry_cambridge("https://cambridgefoundry.org/events", "ua")
        by = {e["name"]: e for e in evs}
        self.assertEqual(set(by), {"Foundry Winter Market", "Hong Kong Night"})
        market, hk = by["Foundry Winter Market"], by["Hong Kong Night"]
        self.assertEqual(market["date"], "2026-12-04T23:00:00+00:00")
        self.assertEqual(market["end"], "2026-12-05T02:00:00+00:00")
        self.assertEqual(market["url"], "https://waldo49575.softr.app/foundry-led-details?recordId=recMarket")
        self.assertIsNone(market["price"])
        self.assertEqual(hk["url"], "https://cambridgefoundry.org/events")
        self.assertEqual(hk["price"], "Free")
        self.assertTrue(all(e["venue"] == "The Foundry" for e in evs))
        self.assertTrue(all(e["address"].startswith("101 Rogers St") for e in evs))


if __name__ == "__main__":
    unittest.main()
