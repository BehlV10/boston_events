"""Header bar current-page pill, comedy photo placeholders and the weekend/weeknight guides."""
import re
import unittest
from datetime import date, datetime

import comedy_hub
import hub_theme
import roundup_guide
import template
from template import EASTERN


class CurrentPageInHeader(unittest.TestCase):
    def test_comedy_is_highlighted_even_though_it_isnt_a_fixed_link(self):
        nav = template._main_hub_nav("comedy")
        self.assertIn('<a href="../comedy/" class="active" aria-current="page">Comedy</a>', nav)
        self.assertEqual(nav.count('aria-current="page"'), 1)

    def test_fixed_links_are_not_repeated(self):
        nav = template._main_hub_nav("markets-festivals-boston")
        self.assertEqual(nav.count('href="../markets-festivals-boston/"'), 1)

    def test_every_link_gets_the_same_pill_box(self):
        # Markets' pill sat high and lopsided when only the active link had padding.
        rule = re.search(r"\.hub-nav:not\(\.kids-nav\)[^{]*> a \{([^}]*)\}", hub_theme.TOGGLE_CSS).group(1)
        self.assertIn("padding:6px 10px", rule)
        self.assertIn("align-items:center", rule)


class ComedyPlaceholders(unittest.TestCase):
    def test_cards_without_a_photo_get_a_placeholder(self):
        self.assertIn("ch-thumb ch-thumb-ph", comedy_hub.COMEDY_JS)
        self.assertIn(".ch-thumb-ph::after", comedy_hub.COMEDY_CSS)

    def test_broken_photos_fall_back_to_the_placeholder(self):
        self.assertNotIn("this.parentNode.remove()", comedy_hub.COMEDY_JS)
        self.assertIn("classList.add(\\'ch-thumb-ph\\')", comedy_hub.COMEDY_JS)


class GuideDays(unittest.TestCase):
    def test_weekend(self):
        d = roundup_guide.guide_days
        self.assertEqual(d("weekend-guide", date(2026, 11, 25)), [date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29)])
        self.assertEqual(d("weekend-guide", date(2026, 11, 28)), [date(2026, 11, 28), date(2026, 11, 29)])

    def test_weeknights(self):
        d = roundup_guide.guide_days
        self.assertEqual(d("weekday-guide", date(2026, 11, 27)), [date(2026, 11, 30) + __import__("datetime").timedelta(days=i) for i in range(4)])
        self.assertEqual(d("weekday-guide", date(2026, 12, 2)), [date(2026, 12, 2), date(2026, 12, 3)])


class GuidePage(unittest.TestCase):
    def setUp(self):
        t = datetime(2026, 11, 28, 19, 30, tzinfo=EASTERN)
        pick = {"title": "Jazz Night", "url": "https://example.com/jazz", "venue": "Wally's Cafe", "time": "7:30PM",
                "sort": "19:30", "price": "Free", "area": "South End", "city": "boston", "note": "Great trio.",
                "curated": True, "address": "427 Massachusetts Ave, Boston", "locality": "Boston", "lat": None,
                "lng": None, "image": "", "category": "music", "start": t}
        self.html = roundup_guide.render_guide_page(
            "weekend-guide", "https://example.com", today=date(2026, 11, 27),
            days_data=[{"date": date(2026, 11, 28), "picks": [pick]}], runs=[])

    def test_card_has_map_calendar_and_placeholder(self):
        self.assertIn("https://www.google.com/maps/search/?api=1&amp;query=Wally%27s%20Cafe%2C%20427%20Massachusetts%20Ave%2C%20Boston%2C%20MA", self.html)
        self.assertIn("calendar.google.com/calendar/render?action=TEMPLATE", self.html)
        self.assertIn("20261128T193000%2F20261128T213000", self.html)
        self.assertIn('class="g-media g-ph"', self.html)
        self.assertIn('data-free="1"', self.html)

    def test_header_marks_the_guide(self):
        self.assertIn('<a href="../weekend-guide/" class="active" aria-current="page">Weekend Guide</a>', self.html)


class FeaturedGuides(unittest.TestCase):
    def test_first_link_is_the_highlights_calendar(self):
        self.assertEqual(template.FEATURED_GUIDES[0][3][0][0], "highlights/")


if __name__ == "__main__":
    unittest.main()
