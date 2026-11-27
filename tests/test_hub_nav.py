"""Every guide page's header bar links the same finished pages, and only those (parents' pages skip Boston EDM)."""
import re
import unittest

import template

FINISHED = ["../", "../things-to-do-boston/", "../boston-event-highlights/", "../markets-festivals-boston/", "../comedy/", "../film/",
            "../college/", "../kids-family-events-boston/",
            "../summer-camps/", "../boston-edm/"]
PARENT_PAGES = ["kids-family-events-boston", "summer-camps"]
PAGES = ["markets-festivals-boston", "college", "kids-family-events-boston", "summer-camps", "boston-edm"]


def nav_links(html):
    nav = re.search(r'<nav class="hub-nav[^"]*">(.*?)</nav>', html, re.S).group(1)
    return re.findall(r'<a href="([^"]+)"', nav)


class HubNav(unittest.TestCase):
    def test_same_bar_on_every_finished_page(self):
        for slug in PAGES:
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            expected = [l for l in FINISHED if l != "../boston-edm/"] if slug in PARENT_PAGES else FINISHED
            self.assertEqual(nav_links(html), expected, slug)

    def test_parents_pages_leave_out_nightlife(self):
        for slug in PARENT_PAGES:
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            self.assertNotIn("../boston-edm/", nav_links(html), slug)
        # ...but the EDM page itself still links both parents' pages.
        edm = nav_links(template.render_hub_page("boston-edm", [], site_url="https://example.com"))
        self.assertIn("../kids-family-events-boston/", edm)
        self.assertIn("../summer-camps/", edm)

    def test_current_page_is_highlighted(self):
        html = template.render_hub_page("boston-edm", [], site_url="https://example.com")
        self.assertRegex(html, r'<a href="\.\./boston-edm/" class="active" aria-current="page">Boston EDM</a>')

    def test_only_the_current_page_is_marked_for_screen_readers(self):
        for slug in PAGES:
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            nav = re.search(r'<nav class="hub-nav[^"]*">(.*?)</nav>', html, re.S).group(1)
            self.assertEqual(re.findall(r'<a href="([^"]+)" class="active" aria-current="page">', nav), [f"../{slug}/"], slug)

    def test_kids_header_scrolls_away_on_phones(self):
        # The 8-link bar wraps to four rows on a phone; pinned, it would cover a fifth of the screen.
        phone = template._KIDS_CSS.split("@media (max-width: 640px)")[1]
        header = re.search(r"\.kids-hub header \{([^}]*)\}", phone).group(1)
        self.assertIn("position: static", header)

    def test_unfinished_pages_are_not_in_the_bar(self):
        for slug in PAGES:
            links = nav_links(template.render_hub_page(slug, [], site_url="https://example.com"))
            for gone in ("cambridge-events-tonight", "music", "free", "board-game"):
                self.assertFalse(any(gone in l for l in links), f"{slug} links {gone}")


class MarketsDailyStrip(unittest.TestCase):
    def test_open_every_day_is_not_a_dark_gradient_panel(self):
        self.assertNotIn("linear-gradient(135deg, #2a3560, #7a3f5e)", template._MARKETS_CSS)


if __name__ == "__main__":
    unittest.main()
