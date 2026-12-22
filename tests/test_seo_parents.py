"""SEO and reach for the parent pages (Nov 2026).

- The sitemaps list every public page (their dates: test_sitemaps.py).
- The home page links both parent pages at the top of Useful links, not only in the footer directory.
- The Kids page carries two weeks; later days are in later.html, loaded on scroll, the button or
  any filter (checked in Chrome: 686 cards at load, 943 after scroll / Free / a week-3 chip / a
  #when= link, no errors). Page: 92 -> 73 KB gzipped, 948 -> 686 cards.
- The Summer Camps H1 says what people search for.
"""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import server  # noqa: E402
import template as T  # noqa: E402


class SitemapTest(unittest.TestCase):
    def test_every_public_page_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            server.write_sitemap(os.path.join(d, "sitemap.xml"), "https://www.wickedbostonevents.com",
                                 extra_paths=["e/a-show/", "venues/the-sinclair/"])
            with open(os.path.join(d, "sitemap-guides.xml")) as f:
                xml = f.read()
            with open(os.path.join(d, "sitemap-events.xml")) as f:
                self.assertEqual(re.findall(r"<loc>([^<]+)</loc>", f.read()), ["https://www.wickedbostonevents.com/e/a-show/"])
            with open(os.path.join(d, "sitemap-places.xml")) as f:
                self.assertIn("<loc>https://www.wickedbostonevents.com/venues/the-sinclair/</loc>", f.read())
        base = "https://www.wickedbostonevents.com/"
        from guide_pages import guide_paths
        from roundup_guide import roundup_guide_paths  # /highlights/ + weekend/weekday guides (50059f2)
        self.assertEqual(set(re.findall(r"<loc>([^<]+)</loc>", xml)),
                         {base, f"{base}newsletter/"} | {f"{base}{slug}/" for slug in T.HUBS}
                         | {f"{base}{p}" for p in guide_paths()} | {f"{base}{p}" for p in roundup_guide_paths()}
                         | {f"{base}{p}/" for p in ("privacy", "terms", "support", "free-museum-days", "exhibitions")})
        self.assertNotIn("roundup", xml)


def _kid_events(days):
    base = datetime.now(T.EASTERN).replace(hour=10, minute=30, second=0, microsecond=0) + timedelta(days=1)
    return [{"name": f"Story Time {i}", "date": (base + timedelta(days=i)).isoformat(), "_time": base + timedelta(days=i),
             "venue": "Cambridge Public Library", "url": f"https://kids.test/{i}", "category": "family",
             "_source_venue": "Cambridge Public Library"} for i in range(days)]


class KidsLaterDaysTest(unittest.TestCase):
    def test_two_weeks_inline_rest_in_later_file(self):
        extra = {}
        with patch("template._load_community_events", return_value=[]):
            html = T.render_hub_page("kids-family", _kid_events(20), extra_files=extra)
        self.assertIn("shows.json", extra)
        data = json.loads(extra["shows.json"])
        self.assertEqual(len(data["shows"]), 20)
        start = html.index('id="ch-list"')
        list_html = html[start:html.index("<script", start)]
        self.assertEqual(list_html.count('class="ch-card"'), 20)
        self.assertIn("<strong>20</strong> events", html)

    def test_no_later_file_when_everything_fits(self):
        extra = {}
        with patch("template._load_community_events", return_value=[]):
            html = T.render_hub_page("kids-family", _kid_events(5), extra_files=extra)
        self.assertNotIn("later.html", extra)
        self.assertIn("shows.json", extra)
        start = html.index('id="ch-list"')
        list_html = html[start:html.index("<script", start)]
        self.assertEqual(list_html.count('class="ch-card"'), 5)

    def test_sidebar_and_city_ordering(self):
        with patch("template._load_community_events", return_value=[]):
            html = T.render_hub_page("kids-family", _kid_events(3))
        self.assertIn("ch-sidebar", html)
        self.assertIn("ch-boro-hdr", html)
        self.assertIn('value="cambridge"', html)


class HomeAndCampsTest(unittest.TestCase):
    def test_home_links_parent_pages_in_useful_links(self):
        with patch("template._load_community_events", return_value=[]):
            html = T.render_page([])
        box = re.search(r'<div class="useful-inner useful-featured-guides">.*?</div>\s*</div>', html, re.S).group(0)
        self.assertIn('href="kids-family/"', box)
        self.assertIn('href="summer-camps/"', box)
        # Featured Guides sit at the top of the sidebar, above the lotteries and useful links.
        aside = html[html.index('<aside class="useful">'):]
        self.assertLess(aside.index("Featured Guides"), aside.index("Useful links"))
        if "Deals &amp; lotteries" in aside:
            self.assertLess(aside.index("Featured Guides"), aside.index("Deals &amp; lotteries"))
        self.assertNotIn("banner-parents-pill", html)  # not in the hero

    def test_camps_heading_names_the_summer(self):
        self.assertEqual(T._camp_summer_year(date(2026, 11, 9)), 2027)
        self.assertEqual(T._camp_summer_year(date(2027, 3, 1)), 2027)
        with patch("template._load_community_events", return_value=[]):
            html = T.render_hub_page("summer-camps", [])
        self.assertRegex(html, r"<h1>Summer Camps Near Boston 20\d\d<small>")


if __name__ == "__main__":
    unittest.main()
