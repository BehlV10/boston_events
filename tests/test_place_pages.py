"""Venue pages (/venues/) and neighborhood pages (/neighborhoods/), ported from the NYC site."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import neighborhood_pages as NP  # noqa: E402
import venue_pages  # noqa: E402
import venues_geo  # noqa: E402
from scrapers import EASTERN  # noqa: E402

DAY = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)


def ev(name, venue, days=0, **kw):
    t = DAY + timedelta(days=days)
    return {"name": name, "venue": venue, "_source_venue": venue, "category": "music", "_time": t,
            "date": t.isoformat(), "url": f"https://example.com/{abs(hash((name, venue, days)))}", **kw}


class Placing(unittest.TestCase):
    def test_pin_labels_name_the_page(self):
        self.assertEqual(NP.areas_of(ev("Show", "The Sinclair"))[0], "harvard-square")
        self.assertEqual(NP.areas_of(ev("Show", "Somerville Theatre"))[0], "davis-square")
        self.assertEqual(NP.slug_for_label("Fenway / Symphony"), "fenway")
        self.assertEqual(NP.slug_for_label("Downtown / North End"), "north-end")
        self.assertIsNone(NP.slug_for_label("Worcester"))

    def test_map_point_goes_to_the_closest_center_in_range(self):
        self.assertEqual(NP.areas_at(42.3968, -71.1225), ["davis-square"])
        self.assertEqual(NP.areas_at(42.6334, -71.3162), [])   # Lowell: too far from any center
        e = {"name": "Pop-up", "venue": "A Somerville backyard", "lat": 42.3796, "lng": -71.0936}
        self.assertEqual(NP.areas_of(e)[0], "union-square")

    def test_no_pin_no_point_no_page(self):
        self.assertEqual(NP.areas_of({"name": "Online thing", "venue": "Zoom"}), [])

    def test_every_alias_names_a_page(self):
        for label, slug in NP.ALIASES.items():
            self.assertIn(slug, NP.NEIGHBORHOODS, label)


class Venues(unittest.TestCase):
    def test_area_pins_get_no_venue_page(self):
        venues = venue_pages.venue_index([ev("A", "Harvard Square"), ev("B", "The Sinclair"), ev("C", "Unknown Bar")])
        self.assertEqual(list(venues), ["the-sinclair"])
        self.assertEqual(venues["the-sinclair"]["city"], "cambridge")

    def test_a_town_is_named_once(self):
        self.assertEqual(venue_pages._where_line({"neighborhood": "Somerville", "city": "somerville"}), "Somerville")
        self.assertEqual(venue_pages._where_line({"neighborhood": "Harvard Square", "city": "cambridge"}), "Harvard Square, Cambridge")

    def test_havas_names_are_one_venue(self):
        """Posh writes Supreme Island's room four ways"""
        for venue in ("Hava", "Hava Boston", "HAVA Nightclub", "HAVA Night Club"):
            self.assertEqual(venues_geo._pin_of({"venue": venue})[0], "Hava Nightclub")
        self.assertEqual(venues_geo._pin_of({"venue": "Havana Club"})[0], "Havana Club")

    def test_pin_of_uses_the_venue_field_only(self):
        self.assertIsNone(venues_geo._pin_of({"venue": "", "name": "Live at The Sinclair"}))
        self.assertEqual(venues_geo._pin_of({"venue": "the sinclair"})[0], "The Sinclair")

    def test_a_library_branch_is_not_the_central_library(self):
        name, pin = venues_geo._pin_of({"venue": "Boston Public Library (Jamaica Plain)"})
        self.assertEqual((name, pin[3]), ("Boston Public Library (Jamaica Plain)", "30 South St, Jamaica Plain"))
        self.assertEqual(NP.areas_of(ev("Story time", "Boston Public Library (Jamaica Plain)"))[0], "jamaica-plain")
        for venue, want in (("North End Branch of the Boston Public Library", "Boston Public Library (North End)"),
                            ("Boston Public Library (West Roxbury)", "Boston Public Library (West Roxbury)"),
                            ("Boston Public Library (Shaw-Roxbury)", "Boston Public Library (Shaw-Roxbury)"),
                            ("Boston Public Library (Central Library in Copley Square)", "Boston Public Library"),
                            ("GBH Studio at the Boston Public Library", "GBH Studio at the Boston Public Library")):
            self.assertEqual(venues_geo._pin_of({"venue": venue})[0], want)

    def test_a_name_match_far_from_the_feeds_own_point_is_another_place(self):
        self.assertIsNone(venues_geo._pin_of({"venue": "Castle Island Brewing - Norwood", "lat": 42.1866, "lng": -71.2010}))
        self.assertIsNone(venues_geo._pin_of({"venue": "Hike the Middlesex Fells"}))
        self.assertEqual(venues_geo._pin_of({"venue": "Castle Island Brewing"})[0], "Castle Island Brewing")


class Writing(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_pages_and_sitemap_rows(self):
        events = [ev(f"Show {i}", v, i % 3) for i, v in enumerate(["The Sinclair", "Club Passim", "Brattle Theatre"] * 3)]
        events.append(ev("Quiet night", "Somerville Theatre"))
        venues = venue_pages.venue_index(events)
        _w, vrows = venue_pages.write_venue_pages(self.dir, venues, "https://www.wickedbostonevents.com")
        self.assertIn(("venues/the-sinclair/", "daily", "0.6"), vrows)
        self.assertNotIn("venues/somerville-theatre/", [r[0] for r in vrows])   # one listing: thin, noindex
        page = open(os.path.join(self.dir, "venues", "the-sinclair", "index.html"), encoding="utf-8").read()
        self.assertIn("The Sinclair Events", page)
        self.assertIn('"addressRegion": "MA"', page)
        self.assertNotIn("NYC", page)

        by_day = {}
        for e in events:
            by_day.setdefault(e["_time"].date(), []).append(e)
        hoods = NP.neighborhood_index(sorted(by_day.items()))
        self.assertEqual(len(hoods["harvard-square"]["events"]), 9)
        _w, hrows = NP.write_neighborhood_pages(self.dir, hoods, "https://www.wickedbostonevents.com")
        paths = [r[0] for r in hrows]
        self.assertIn("neighborhoods/harvard-square/", paths)
        self.assertNotIn("neighborhoods/davis-square/", paths)   # thin
        page = open(os.path.join(self.dir, "neighborhoods", "harvard-square", "index.html"), encoding="utf-8").read()
        self.assertIn("Things to Do in Harvard Square This Week", page)
        self.assertIn("Cambridge", page)
        for name in ("week.json", "feed.xml", "events.ics"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, "neighborhoods", "harvard-square", name)), name)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "neighborhoods", "index.html")))


if __name__ == "__main__":
    unittest.main()
