"""Sections above the listings fold to their heading (hub_theme.fold_button): what starts folded, and that nothing is lost."""
import os
import re
import sys
import unittest
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import feature_carousel  # noqa: E402
import free_museum_days  # noqa: E402
import hub_theme  # noqa: E402
import template  # noqa: E402
import theater_deals  # noqa: E402


def starts_folded(html, key):
    box = html.split(f'data-foldbox="{key}"', 1)[1]
    return re.search(r"nycFold\(document\.currentScript, (true|false)\)", box).group(1) == "true"


class Folding(unittest.TestCase):
    def test_every_themed_page_has_the_script_and_style(self):
        self.assertIn("window.nycFold", hub_theme.THEME_HEAD_JS)
        self.assertIn(".fold-btn", hub_theme.SITE_CSS)

    def test_button_says_what_it_folds(self):
        self.assertIn('<span class="fold-sr"> free museum days</span>', hub_theme.fold_button("free museum days"))

    def test_carousel_starts_open(self):
        card = {"title": "Show", "venue": "Hall", "t": datetime(2026, 12, 24, 20), "url": "https://x.example/", "image": "", "tag": "", "more": 0}
        html = feature_carousel.render([card], "Coming up", date(2026, 12, 24))
        self.assertFalse(starts_folded(html, "featured"))
        self.assertLess(html.index("fold-btn"), html.index("fc-track"))

    def test_museum_box_starts_folded_with_its_list_in_the_page(self):
        html = free_museum_days.teaser_html(date(2026, 12, 23))
        self.assertTrue(starts_folded(html, "museums"))
        self.assertIn("<li>", html)

    def test_deals_board_starts_folded(self):
        with open(theater_deals.__file__, encoding="utf-8") as f:
            self.assertIn('hub_theme.fold_button("showtimes and deals", shut=True)', f.read())

    def test_folded_board_still_shows_deals_and_a_button_for_the_rest(self):
        with open(theater_deals.__file__, encoding="utf-8") as f:
            self.assertIn('class="td-board fold-peek"', f.read())
        self.assertIn(".folded:not(.fold-narrow):not(.fold-peek) > :not(.fold-head)", hub_theme.FOLD_CSS)
        self.assertIn(".td-board.folded .td-grid { display:flex;", theater_deals.CSS)

    def test_camp_dates_start_folded(self):
        with open(template.__file__, encoding="utf-8") as f:
            self.assertIn('data-foldbox="camp-dates"', f.read())


if __name__ == "__main__":
    unittest.main()
