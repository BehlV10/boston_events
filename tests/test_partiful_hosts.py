"""Host pages on Partiful list events with no place or description; those come from each event's own page."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S

HOST = "https://partiful.com/u/host"


def _page(props):
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": props}})}</script>'


class PartifulHostPages(unittest.TestCase):
    def scrape(self, listed, pages):
        asked = []

        def get(url, **_kw):
            asked.append(url)
            props = {"initialPublishedEvents": listed} if url == HOST else {"event": pages.get(url.rsplit("/", 1)[-1])}
            return mock.Mock(status_code=200, text=_page(props))
        with mock.patch.object(S, "_get_partiful_targets", return_value=[HOST]), mock.patch.object(S, "_SESSION") as session:
            session.get.side_effect = get
            return S.scrape_partiful(HOST, "ua"), asked

    def test_place_and_price_come_from_the_event_page(self):
        row = {"id": "a", "title": "Craft Night", "startDate": "2099-01-05T23:00:00.000Z", "isPublic": True}
        events, _ = self.scrape([row], {"a": dict(row, description="$10 cover", locationInfo={
            "displayName": "Aeronaut", "mapsInfo": {"approximateLocation": "Somerville, MA"}})})
        self.assertEqual([(e["venue"], e["price"], e["url"]) for e in events],
                         [("Aeronaut", "$10", "https://partiful.com/e/a")])

    def test_unreadable_event_page_does_not_claim_free(self):
        events, _ = self.scrape([{"id": "a", "title": "Craft Night", "startDate": "2099-01-05T23:00:00.000Z", "isPublic": True}], {})
        self.assertEqual([(e["venue"], e["price"]) for e in events], [("Boston", None)])

    def test_past_and_unlisted_events_are_left_out_unread(self):
        events, asked = self.scrape([
            {"id": "old", "title": "Last year", "startDate": "2020-01-05T23:00:00.000Z", "isPublic": True},
            {"id": "link", "title": "Support circle", "startDate": "2099-01-05T23:00:00.000Z"},
            {"id": "priv", "title": "Dinner", "startDate": "2099-01-05T23:00:00.000Z", "isPublic": False}], {})
        self.assertEqual((events, asked), ([], [HOST]))

    def test_trips_away(self):
        def away(loc, end="2099-01-06T02:00:00.000Z"):
            return S._partiful_elsewhere({"startDate": "2099-01-05T23:00:00.000Z", "endDate": end, "locationInfo": loc})
        self.assertTrue(away({"type": "freeform", "value": "Bangkok, Phuket, & Krabi"}, "2099-01-14T17:00:00.000Z"))
        self.assertTrue(away({"mapsInfo": {"approximateLocation": "Tampa, FL"}}))
        self.assertFalse(away({"type": "freeform", "value": "The Harborwalk"}))
        self.assertFalse(away({"mapsInfo": {"approximateLocation": "Medford, MA"}}))
        self.assertFalse(away({}))

    def test_not_a_free_event(self):
        self.assertIsNone(S._partiful_price({"title": "NYE", "isPublic": True, "description": "THIS IS NOT A FREE EVENT*"}))


if __name__ == "__main__":
    unittest.main()
