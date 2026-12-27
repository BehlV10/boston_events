"""Talks in bars: Lectures on Tap and After 5 Society as sources, and their filters on /talks/."""
import json
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import guide_hubs  # noqa: E402
import scrapers as S  # noqa: E402
import template as T  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

DAY = (datetime.now(timezone.utc) + timedelta(days=9)).date()
CC = "https://www.eventbrite.com/cc/lectures-on-tap-boston-"


def collection(*rows, links=""):
    items = [{"item": {"@type": "Event", "name": n, "url": f"https://www.eventbrite.com/e/{i}",
                       "startDate": f"{d}T18:30:00-0500", "endDate": f"{d}T20:30:00-0500",
                       "location": {"@type": "Place", "name": v, "address": {
                           "streetAddress": "166 Canal Street" if v == "Scores" else v, "latitude": "42.365", "longitude": "-71.061"}}}} for i, (n, d, v) in enumerate(rows)]
    ld = json.dumps({"@type": "ItemList", "itemListElement": items})
    return f'<a href="{links}"></a><script type="application/ld+json">{ld}</script>'


class Scrapers(unittest.TestCase):
    def run_with(self, pages, fn, url):
        def get(link, **_kw):
            r = mock.Mock(text=pages.get(link, ""), status_code=200)
            return r
        with mock.patch.object(S._SESSION, "get", side_effect=get):
            return fn(url, "ua")

    def test_collections_this_month_and_later(self):
        html = "".join(f"{CC}{m} " for m in ("may-2026-1", "december-2026-2", "january-2027-3", "jan-2027-3"))
        self.assertEqual(S._lot_collections(html, date(2026, 12, 26)),
                         [CC + "december-2026-2", CC + "january-2027-3", CC + "jan-2027-3"])

    def test_new_month_is_found_from_an_old_collection(self):
        home, old, new = "https://www.lecturesontap.com/boston", CC + "may-2020-1", CC + f"{DAY:%B-%Y}-2".lower()
        got = self.run_with({home: old, old: collection(("Old", "2020-05-01", "Back Bay"), links=new),
                             new: collection(('Lectures on Tap-"Waves"', DAY, "Boston - Seaport"))},
                            S.scrape_lectures_on_tap, home)
        self.assertEqual([e["name"] for e in got], ['Lectures on Tap - "Waves"'])
        self.assertEqual((got[0]["venue"], got[0]["category"]), ("Lectures on Tap (Seaport)", "talks"))
        self.assertEqual(datetime.fromisoformat(got[0]["date"]).astimezone(S.EASTERN).hour, 18)
        self.assertEqual(T._event_city(got[0]["venue"], "Lectures on Tap", got[0]), "boston")
        self.assertEqual(resolve_event_geo(got[0])["neighborhood"], "Seaport")

    def test_after5_keeps_named_bars_and_drops_past(self):
        got = self.run_with({"u": collection(("After5Boston - Landscapes:  How", DAY, "Scores"),
                                             ("After5Boston - Bees", DAY, "West End (address found in email confirmation)"),
                                             ("After5Boston - Gone", "2020-01-01", "Scores"))},
                            S.scrape_after5_society, "u")
        self.assertEqual([(e["name"], e["venue"]) for e in got],
                         [("After5Boston - Landscapes: How", "Scores"), ("After5Boston - Bees", "After 5 Society (West End)")])
        self.assertEqual(got[0]["lat"], "42.365")


class TalksPage(unittest.TestCase):
    def test_series_filters(self):
        for name, venue, want in (("Lectures on Tap - Waves", "Somerville", "tap"), ("After5Boston - Bees", "Scores", "after5"),
                                  ("Astronomy on Tap", "Aeronaut Brewing (Somerville)", "astro"),
                                  ("Somerville Museum - Tavern Talk", "Aeronaut Brewing (Somerville)", "pub"),
                                  ("Panel: Housing", "Boston Public Library", "panel"), ("Annual Lecture", "MIT", "other"),
                                  ("The Science of Sleep", "Museum of Science", "science")):
            self.assertEqual(guide_hubs._talk_style({"name": name, "venue": venue}), want, name)

    def test_astronomy_on_tap_is_a_talk(self):
        e = {"name": "Astronomy on Tap", "venue": "Aeronaut Brewing (Somerville)", "category": "community"}
        self.assertEqual(T._effective_category(e), "talks")
        self.assertTrue(T._matches_niche("talks", e))


if __name__ == "__main__":
    unittest.main()
