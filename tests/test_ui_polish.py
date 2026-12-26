"""Header bar current-page pill, comedy photo placeholders and the weekend/weeknight guides."""
import re
import unittest

import comedy_hub
import hub_theme
import roundup_guide
import template


class CurrentPageInHeader(unittest.TestCase):
    def test_comedy_and_film_are_in_the_bar(self):
        for slug, label in (("comedy", "Comedy"), ("film", "Film")):
            nav = template._main_hub_nav(slug)
            self.assertIn(f'<a href="../{slug}/" class="active" aria-current="page">{label}</a>', nav)
            self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('href="../film/"', template._main_hub_nav("edm"))

    def test_a_page_outside_the_bar_is_added_highlighted(self):
        nav = template._main_hub_nav("tech")
        self.assertIn('<a href="../tech/" class="active" aria-current="page">Tech</a>', nav)

    def test_fixed_links_are_not_repeated(self):
        nav = template._main_hub_nav("markets-festivals").split('class="hub-more-btn"')[0]
        self.assertEqual(nav.count('href="../markets-festivals/"'), 1)

    def test_every_link_gets_the_same_pill_box(self):
        # Markets' pill sat high and lopsided when only the active link had padding.
        rule = re.search(r"body > header :is\(\.hub-nav, \.hub-nav-links\) > a \{([^}]*)\}", hub_theme.TOGGLE_CSS).group(1)
        self.assertIn("padding:6px 9px !important", rule)
        self.assertIn("align-items:center", rule)

    def test_links_start_after_the_logo_on_every_page(self):
        # Left-aligned so the bar doesn't shift when a page adds or hides a link; styled hubs included.
        self.assertIn("justify-content:flex-start !important", hub_theme.TOGGLE_CSS)
        self.assertNotIn(":not(.kids-nav)", hub_theme.TOGGLE_CSS)


class ComedyPlaceholders(unittest.TestCase):
    def test_cards_without_a_photo_get_a_placeholder(self):
        self.assertIn("ch-thumb ch-thumb-ph", comedy_hub.COMEDY_JS)
        self.assertIn(".ch-thumb-ph::after", comedy_hub.COMEDY_CSS)

    def test_broken_photos_fall_back_to_the_placeholder(self):
        self.assertNotIn("this.parentNode.remove()", comedy_hub.COMEDY_JS)
        self.assertIn("classList.add(\\'ch-thumb-ph\\')", comedy_hub.COMEDY_JS)


class OldGuideUrlsRedirect(unittest.TestCase):
    def test_weekend_and_weekday_guides_go_to_highlights(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "weekend"))  # a leftover stub from an older build goes away
            roundup_guide.write_roundup_guides(d, "https://example.com")
            rules = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_redirects")).read()
            for slug in ("event-highlights", "weekend-guide", "weekday-guide", "weekend", "weekdays"):
                # real 301s (Search Console listed the stub pages as excluded), so no stub page is written
                self.assertIn(f"/{slug}/ /highlights/ 301", rules, slug)
                self.assertIn(slug, roundup_guide.redirected_slugs())
                self.assertFalse(os.path.exists(os.path.join(d, slug)), slug)
        self.assertEqual(roundup_guide.roundup_guide_paths(), [])

    def test_homepage_copy_is_noindex(self):
        import os
        headers = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_headers")).read()
        for path in ("/events", "/events.html"):
            self.assertIn(f"{path}\n  X-Robots-Tag: noindex", headers)
        self.assertIn("highlights", template.HUBS)


class FeaturedGuides(unittest.TestCase):
    def test_curated_picks_are_highlights_and_things_to_do(self):
        self.assertEqual([h for h, _ in template.FEATURED_GUIDES[0][3]], ["highlights/", "things-to-do/"])

    def test_only_curated_pages_are_featured(self):
        import comedy_hub
        curated = set(comedy_hub.PROFILES) | {"film", "things-to-do", "summer-camps", "holiday", "markets-festivals", "kids-family",
                                                  "free-museum-days", "exhibitions", "dance-parties"}
        hrefs = [h.split("/")[0] for g in template.FEATURED_GUIDES for h, _ in g[3]]
        self.assertEqual([h for h in hrefs if h not in curated], [])
        for plain in ("jazz", "art", "talks", "food-drink", "trivia", "board-games", "fitness", "tech"):
            self.assertNotIn(plain, hrefs)

    def test_curators_picks_link_goes_to_highlights_page(self):
        self.assertNotIn('href="#picks=1"', template.build_seo_directory_html([], []))

    def test_every_guide_link_is_a_page_we_build(self):
        from datetime import date
        pages = set(template.HUBS) | {"highlights", "summer-camps", "things-to-do", "free-museum-days", "exhibitions"}
        for _icon, _label, _color, links in template._featured_guides(date(2026, 12, 1)):
            for href, _text in links:
                self.assertIn(href.split("/")[0], pages, href)

    def test_holiday_guide_only_in_season(self):
        from datetime import date
        hrefs = lambda d: [h for g in template._featured_guides(d) for h, _ in g[3]]  # noqa: E731
        self.assertIn("holiday/", hrefs(date(2026, 11, 29)))
        self.assertIn("holiday/", hrefs(date(2027, 1, 3)))
        self.assertNotIn("holiday/", hrefs(date(2027, 1, 6)))
        self.assertNotIn("holiday/", hrefs(date(2027, 8, 1)))
        self.assertIn("film/", hrefs(date(2027, 8, 1)))


if __name__ == "__main__":
    unittest.main()
