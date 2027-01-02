"""An event stays at its own venue when copies of it are merged."""
import unittest
from datetime import datetime, timedelta, timezone

import place_guard
import template as T

DAY = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")


class PlaceGuardTest(unittest.TestCase):
    def test_mighty_squirrel_fenway_is_not_in_waltham(self):
        results = [
            {"venue": "Do617", "url": "https://do617.com", "events": [{"name": "Musical Bingo", "venue": "Mighty Squirrel Brewing Co.", "date": DAY + "T23:30:00+00:00", "url": "https://do617.com/a",
                                           "address": "411 Waverley Oaks Road, Waltham, MA 02452", "lat": 42.38694, "lng": -71.20242}]},
            {"venue": "Mighty Squirrel Fenway", "url": "https://www.mightysquirrel.com", "events": [{"name": "Musical Bingo", "venue": "Mighty Squirrel Fenway", "date": DAY + "T23:30:00+00:00",
                                                            "url": "https://www.mightysquirrel.com/fenway-calendar"}]}]
        cards = [e for _, evs in T.group_by_date(results)[0] for e in evs if "Fenway" in (e.get("venue") or "")]
        self.assertTrue(cards)
        for e in cards:
            self.assertIn("David Ortiz", T.resolve_event_geo(e)["address"])

    def test_lamplighter_cx_is_on_north_first_street(self):
        e = {"name": "Art Battle Boston", "venue": "Lamplighter Brewing Co. - CX", "lat": 42.372213, "lng": -71.0753146}
        self.assertIn("110 N First", T.resolve_event_geo(e)["address"])
        self.assertIn("284 Broadway", T.resolve_event_geo({"name": "Trivia", "venue": "Lamplighter Brewing Co."})["address"])

    def test_a_listing_that_knows_the_branch_is_left_alone(self):
        pin = lambda e: e if e.get("lat") else None
        shop = {"url": "https://shop.com/1", "venue": "Book Bar", "lat": 42.35, "lng": -71.06}
        branch = {"url": "https://tickets.com/1", "venue": "Book Bar - Allston", "lat": 42.35, "lng": -71.13}
        before = place_guard.places_before([shop, branch], pin)
        card = dict(shop, lng=-71.13)
        self.assertEqual(place_guard.keep_own_places([card], before, pin), [])
        card = dict(shop, lng=-71.10)
        self.assertEqual(len(place_guard.keep_own_places([card], before, pin)), 1)
        self.assertEqual(card["lng"], -71.06)


if __name__ == "__main__":
    unittest.main()
