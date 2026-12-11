"""Boston /free-museum-days/: the hand-kept rules, the dated calendar, chips and the page."""
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import free_museum_days as F  # noqa: E402

TODAY = date(2026, 12, 11)


class Rules(unittest.TestCase):
    def setUp(self):
        self.data = F.load()

    def test_rules_are_well_formed(self):
        audiences = {k for k, _, _ in F.BOSTON_AUDIENCES}
        for m in self.data["museums"] + self.data["programs"]:
            date.fromisoformat(m["checked"])
            self.assertTrue(m["url"].startswith("https://"), m["id"])
        for m in self.data["museums"]:
            self.assertTrue(set(m.get("free_for", {})) <= audiences, m["id"])
            for p in m["programs"]:
                self.assertIn(p["kind"], ("free", "pwyw"))
                self.assertTrue(set(p["who"]) <= audiences, m["id"])

    def test_calendar(self):
        entries = F.occurrences(self.data, *F.window(TODAY))
        by = lambda museum: [e["date"] for e in entries if e["museum"] == museum]  # noqa: E731
        self.assertIn(date(2026, 12, 17), by("Museum of Fine Arts"))          # third Thursday
        self.assertIn(date(2027, 1, 18), by("Museum of Fine Arts"))           # MLK Day Open House
        gardner = by("Isabella Stewart Gardner Museum")
        self.assertIn(date(2026, 12, 17), gardner)
        self.assertNotIn(date(2026, 12, 24), gardner)                          # closes 3 PM Christmas Eve
        self.assertIn(date(2027, 1, 18), gardner)
        self.assertEqual(by("Harvard Art Museums"), [date(2026, 12, 31), date(2027, 1, 28)])   # last Thursdays
        self.assertEqual(by("Boston Family Days"), [date(2026, 12, 13), date(2027, 1, 3), date(2027, 1, 10)])
        mlk_open_house = [e for e in entries if e["museum"] == "Museum of Fine Arts" and e["date"] == date(2027, 1, 18)][0]
        self.assertEqual(mlk_open_house["who"], ["ma"])
        bfd = [e for e in entries if e["museum"] == "Boston Family Days"][0]
        self.assertEqual(bfd["name"], "Free with a Program Pass")

    def test_any_day(self):
        groups = F.any_day(self.data, TODAY)
        self.assertEqual(groups["cambridge"][0][0], "MIT Museum")
        self.assertIn(("Harvard Art Museums",), [g[:1] for g in groups["everyone"]])
        mfa_ebt = [t for n, _, t in groups["ebt"] if n == "Museum of Fine Arts"][0]
        self.assertTrue(mfa_ebt.startswith("$3 adult tickets"))


class Page(unittest.TestCase):
    def test_page(self):
        import free_museum_days_page
        html = free_museum_days_page.render("https://example.com", TODAY)
        self.assertIn("<title>Free Museum Days in Boston: December 2026 &amp; January 2027", html)
        self.assertIn('data-who="cambridge">Cambridge residents</button>', html)
        self.assertIn('"cambridge": ["cambridge", "ma"]', html)
        self.assertIn('aria-current="page">Free Museum Days</a>', html)
        self.assertIn("Pay what you wish", html)
        self.assertNotIn("nycfunevents", html)
        with tempfile.TemporaryDirectory() as d:
            free_museum_days_page.write(d, "https://example.com", TODAY)
            self.assertTrue(os.path.isfile(os.path.join(d, "free-museum-days", "index.html")))

    def test_teaser_and_links(self):
        box = F.teaser_html(TODAY)
        self.assertIn("Isabella Stewart Gardner Museum", box)
        self.assertNotIn("Boston Family Days", box)                      # Boston students only
        import template
        guides = [href for _, _, _, rows in template.FEATURED_GUIDES for href, _ in rows]
        self.assertIn("free-museum-days/", guides)


if __name__ == "__main__":
    unittest.main()
