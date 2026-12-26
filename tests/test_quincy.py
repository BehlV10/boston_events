"""Quincy: the library's adult programs, the Lunar New Year festival, and the Quincy filter and page."""
import os
import sys
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import neighborhood_pages as N  # noqa: E402
import scrapers as S  # noqa: E402
import template as T  # noqa: E402

FESTIVAL = ("<p>Join Us on Feb 27th, 2030 (WEDNESDAY)</p><p>Date: Feb 27th, 2030 (WEDNESDAY)</p><p>Time: 11am - 3pm</p>"
            "<p>Venue: {venue}, 316 Hancock St</p><p>Admission: Free</p>")


class Library(unittest.TestCase):
    def _run(self, *rows):
        raw = [{"name": n, "date": "2030-01-12T23:30:00+00:00", "url": "https://x.example/", "category": "community", "price": "Free",
                "venue": f"Somerville Public Library ({branch})", "_audiences": tags} for n, branch, tags in rows]
        with patch.object(S, "scrape_somerville_library", return_value=raw):
            return S.scrape_quincy_library("u", "ua")

    def test_keeps_kids_and_adult_programs_worth_a_trip(self):
        adult, main = ["author-talks"], "Main Library"
        events = self._run(
            ("Toddler Storytime for Ages 2-3", main, ["storytimes"]), ("Tuesday Night Trivia: Music", main, adult),
            ("Concerts at the Crane: Ilana Zaks ~ violin", "Richardson Building", adult),
            ("The Crane Crochet and Knitting Club", main, ["english-talk-time"]),
            ("TEEN Paint and Sip", main, ["concerts"]), ("Friends Bookstore OPEN", main, ["none"]),
            ("CANCELED - Game Night @ Adams Shore", "Adams Shore Library", adult),
            ("Registration begins for monthly January children's events", main, ["storytimes"]),
            ("Money Matters: Financial Wellness Workshop", main, adult), ("TCPL Board of  Trustees Meeting", main, ["none"]),
            ("English Conversation Class for Adults (Mixed Level)", main, ["english-talk-time"]))
        self.assertEqual({e["name"]: e["category"] for e in events}, {
            "Toddler Storytime for Ages 2-3": "family", "Tuesday Night Trivia: Music": "gaming",
            "Concerts at the Crane: Ilana Zaks ~ violin": "music", "The Crane Crochet and Knitting Club": "art"})
        self.assertTrue(all("_audiences" not in e and e["locality"] == "Quincy" for e in events))
        self.assertEqual({e["venue"] for e in events}, {"Thomas Crane Public Library (Main Library)"}, "its rooms are not branches")

    def test_north_quincy_is_its_own_branch(self):
        (e,) = self._run(("Adult Board Game Night @ North Quincy", "North Quincy Library", ["author-talks"]))
        self.assertEqual(e["venue"], "Thomas Crane Public Library (North Quincy Library)")

    def test_other_towns_stay_kids_only(self):
        raw = [{"name": "Tuesday Night Trivia", "venue": "Somerville Public Library (Main)", "category": "community", "_audiences": []}]
        with patch.object(S, "scrape_somerville_library", return_value=raw):
            self.assertEqual(S.scrape_malden_library_kids("u", "ua"), [])


class Festival(unittest.TestCase):
    def _run(self, venue):
        with patch.object(S, "fetch_soup", return_value=BeautifulSoup(FESTIVAL.format(venue=venue), "html.parser")):
            return S.scrape_quincy_lunar_new_year("u", "ua")

    def test_reads_the_date_from_the_page(self):
        (e,) = self._run("North Quincy High School")
        self.assertEqual((e["date"], e["end"], e["price"]), ("2030-02-27T16:00:00+00:00", "2030-02-27T20:00:00+00:00", "Free"))

    def test_nothing_when_it_moves(self):
        self.assertEqual(self._run("Quincy Center"), [])


class Area(unittest.TestCase):
    def test_page_ends_at_the_city_line(self):
        for place, lat, lng, want in (("Marina Bay", 42.3003, -71.0301, ["quincy"]), ("Quincy Center", 42.2509, -71.0036, ["quincy"]),
                                      ("East Milton", 42.2573, -71.0420, []), ("Braintree", 42.2226, -71.0010, []),
                                      ("Neponset", 42.2867, -71.0440, ["dorchester"])):
            self.assertEqual(N.areas_at(lat, lng), want, place)

    def test_title_names_the_city_once(self):
        import neighborhood_v2

        page = neighborhood_v2.render_page({"slug": "quincy", "events": [], "near": {}}, N.neighborhood_index([]), "https://x.example/")
        self.assertIn("Quincy, MA Events", page)
        self.assertNotIn("Quincy, Quincy", page)

    def test_filter_is_by_town(self):
        for address, want in (("534 Victory Rd, Quincy, MA 02171", "quincy"), ("32 Quincy Ave, Braintree, MA 02184", "suburbs_other")):
            e = {"name": "Trivia", "venue": "A Pub", "address": address}
            self.assertEqual(T._event_city("A Pub", "", e), "other")
            self.assertEqual(T.resolve_subarea("other", e, {"address": address, "neighborhood": ""})[1], want)
        self.assertEqual(N._calendar_href("quincy"), "../../#city=other&sub=quincy")
        self.assertIn("quincy", [slug for slug, _name, _icon in T.SUBAREAS_BY_CITY["other"]])


if __name__ == "__main__":
    unittest.main()
