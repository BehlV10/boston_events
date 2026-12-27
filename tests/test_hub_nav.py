"""Every subpage's header bar links the same pages in the same order, Music and EDM included on all."""
import re
import unittest
from unittest import mock

import exhibitions
import hub_theme
import template

FINISHED = ["../", "../feed/", "../things-to-do/", "../highlights/", "../music/", "../edm/", "../comedy/", "../theater/",
            "../film/", "../exhibitions/", "../markets-festivals/", "../college/"]
PARENT_PAGES = ["kids-family", "summer-camps"]
PAGES = ["highlights", "markets-festivals", "college", "kids-family", "summer-camps", "edm", "dance-parties"]


def nav_links(html):
    nav = re.search(r'<nav class="hub-nav[^"]*">(.*?)</nav>', html, re.S).group(1)
    return re.findall(r'<a href="([^"]+)"', nav.split('class="hub-more-btn"')[0])   # the bar, not its More menu


class HubNav(unittest.TestCase):
    def setUp(self):   # out of season; tests/test_new_years.py covers the New Year's Eve link
        p = mock.patch("guide_hubs._new_years_on", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def test_same_bar_on_every_finished_page(self):
        for slug in PAGES:
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            here = [] if f"../{slug}/" in FINISHED else [f"../{slug}/"]   # a page that's only under More shows at the end
            self.assertEqual(nav_links(html), FINISHED + here + ["../neighborhoods/"] * 2, slug)   # at the end of the links on a phone, beside More on a computer
            self.assertEqual(html.count('id="hood-menu"'), 1, slug)

    def test_music_and_edm_are_on_every_page(self):
        for slug in PAGES + ["music", "theater", "jazz"]:
            links = nav_links(template.render_hub_page(slug, [], site_url="https://example.com"))
            self.assertIn("../music/", links, slug)
            self.assertIn("../edm/", links, slug)

    def test_my_feed_stands_out_and_neighborhoods_sits_beside_more(self):
        """My Feed is second, Neighborhoods sits beside More, and My Feed is highlighted in the bar but not in the More menu."""
        nav = template._main_hub_nav("music")
        bar, menus = nav.split('class="hub-more-btn"', 1)
        self.assertRegex(bar, r'<a href="\.\./"[^>]*>All Events</a>\s*<a href="\.\./feed/" class="nav-hi">My Feed</a>')
        self.assertRegex(bar, r'</div><a href="\.\./neighborhoods/" class="hood-menu-btn" data-hood-menu[^>]*>Neighborhoods.*</a><button type="button" $')
        more, hoods = menus.split('id="hood-menu"', 1)
        self.assertIn('<ul><li><a href="../feed/">My Feed</a></li>', more)
        self.assertIn('<li><a href="../neighborhoods/" data-hood-menu>Neighborhoods&nbsp;▾</a></li>', more)
        self.assertNotIn("/feed/", hoods)
        self.assertIn('<a href="../feed/" class="nav-hi active" aria-current="page">My Feed</a>', template._main_hub_nav("feed"))

    def test_current_page_is_highlighted(self):
        html = template.render_hub_page("edm", [], site_url="https://example.com")
        self.assertRegex(html, r'<a href="\.\./edm/" class="active" aria-current="page">EDM</a>')

    def test_only_the_current_page_is_marked_for_screen_readers(self):
        for slug in PAGES:
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            nav = re.search(r'<nav class="hub-nav[^"]*">(.*?)</nav>', html, re.S).group(1).split('class="hub-more-btn"')[0]
            self.assertEqual(re.findall(r'<a href="([^"]+)" class="active" aria-current="page">', nav), [f"../{slug}/"], slug)

    def test_bar_always_starts_at_the_left(self):
        for js in (hub_theme.SITE_JS, exhibitions.JS):
            self.assertNotIn("nav.scrollLeft", js)

    def test_kids_header_scrolls_away_on_phones(self):
        # The 8-link bar wraps to four rows on a phone; pinned, it would cover a fifth of the screen.
        phone = template._KIDS_CSS.split("@media (max-width: 640px)")[1]
        header = re.search(r"\.kids-hub header \{([^}]*)\}", phone).group(1)
        self.assertIn("position: static", header)

    def test_unfinished_pages_are_not_in_the_bar(self):
        for slug in PAGES:
            links = nav_links(template.render_hub_page(slug, [], site_url="https://example.com"))
            for gone in ("cambridge-events-tonight", "free", "board-game"):
                self.assertFalse(any(gone in l for l in links), f"{slug} links {gone}")


class MarketsDailyStrip(unittest.TestCase):
    def test_open_every_day_is_not_a_dark_gradient_panel(self):
        self.assertNotIn("linear-gradient(135deg, #2a3560, #7a3f5e)", template._MARKETS_CSS)


if __name__ == "__main__":
    unittest.main()
