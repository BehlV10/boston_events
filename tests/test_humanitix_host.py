"""A Humanitix host's page (Worlds 4 All, who run game nights at Side Quest and Club Café)."""
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers  # noqa: E402


def _card(slug, name, when, where):
    return f'<a class="EventCard" aria-label="{name}" href="https://events.humanitix.com/{slug}?hxchl=hex-pfl"><div><div>{when}</div><div>{where}</div></div></a>'


PAGE = "".join([
    _card("stewpot-jan20", "TTRPG Double-Shot: Stewpot", "Wed, Jan 20, 7pm - Wed, Jan 27, 10pm 2027 EST", "Side Quest Books &amp; Games, Somerville MA, United States"),
    _card("rise-wizards-jan25", "Indie TTRPG One-Shot: Rise, Wizards!", "Mon, Jan 25 2027, 7pm - 10pm EST", "Side Quest Books &amp; Games, Somerville MA, United States"),
    _card("bipoc-ttrpg-brunch-jan31", "BIPOC TTRPG Brunch with Boston Gaymers", "Sun, Jan 31 2027, 11am - 2:30pm EST", "Club Café , Boston MA, United States"),
    _card("new-year", "New Year Game", "Thu, Dec 31, 9pm - Fri, Jan 1, 1am 2027 EST", "Club Café, Boston MA, United States"),
    _card("online", "Online One-Shot", "Mon, Jan 25 2027, 7pm - 10pm EST", "Online"),
    _card("providence", "Providence One-Shot", "Mon, Jan 25 2027, 7pm - 10pm EST", "A Shop, Providence RI, United States"),
    _card("over", "Last Month's Game", "Mon, Nov 9 2026, 7pm - 10pm EST", "Club Café, Boston MA, United States"),
])


class HumanitixHostTest(unittest.TestCase):
    def test_events(self):
        real_dt = scrapers.datetime

        class _DT(real_dt):
            @classmethod
            def now(cls, tz=None):
                return real_dt(2026, 12, 26, 9, tzinfo=scrapers.EASTERN)
        with patch.object(scrapers, "datetime", _DT), patch("scrapers.fetch_soup", return_value=BeautifulSoup(PAGE, "html.parser")):
            evs = scrapers.scrape_humanitix_host("https://events.humanitix.com/host/worlds-4-all", "ua", category="gaming")
        got = {e["url"].rsplit("/", 1)[1]: e for e in evs}
        self.assertEqual(set(got), {"stewpot-jan20", "rise-wizards-jan25", "bipoc-ttrpg-brunch-jan31", "new-year"})
        two = got["stewpot-jan20"]
        self.assertEqual((two["date"], two["venue"], two.get("end")), ("2027-01-21T00:00:00+00:00", "Side Quest Books & Games", None))
        self.assertIn("through Wednesday, January 27", two["description"])   # one ticket, both evenings
        self.assertEqual(got["rise-wizards-jan25"]["end"], "2027-01-26T03:00:00+00:00")
        self.assertEqual((got["bipoc-ttrpg-brunch-jan31"]["venue"], got["bipoc-ttrpg-brunch-jan31"]["end"]), ("Club Café", "2027-01-31T19:30:00+00:00"))
        self.assertEqual((got["new-year"]["date"], got["new-year"]["end"]), ("2027-01-01T02:00:00+00:00", "2027-01-01T06:00:00+00:00"))
        self.assertTrue(all(e["category"] == "gaming" for e in evs))

    def test_side_quest_nights_share_the_shops_venue(self):
        import venues_geo
        a, b = (venues_geo.resolve_event_geo({"venue": v, "name": "x"}) for v in ("Side Quest Books & Games", "Side Quest Books"))
        self.assertTrue(a)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
