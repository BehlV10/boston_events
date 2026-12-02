"""Light/dark mode on the hub pages, guide pages, highlights and /newsletter/."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hub_theme  # noqa: E402
import newsletter  # noqa: E402
import template as T  # noqa: E402


class HubThemeTests(unittest.TestCase):
    def test_every_hub_has_the_toggle_and_sets_the_mode_before_paint(self):
        for slug in T.HUBS:
            html = T.render_hub_page(slug, [])
            self.assertIn('id="hub-theme-toggle"', html, slug)
            self.assertLess(html.index(hub_theme.THEME_HEAD_JS), html.index("<style>"), slug)
            self.assertIn(hub_theme.THEME_TOGGLE_JS, html, slug)

    def test_each_style_gets_its_other_mode(self):
        cases = {"summer-camps": ("camps", "dark"), "holiday": ("markets", "dark"),
                 "talks": ("list", "light")}
        for slug, (style, mode) in cases.items():
            html = T.render_hub_page(slug, [])
            self.assertIn(hub_theme.STYLE_CSS[style], html, slug)
            self.assertIn(f'[data-theme="{mode}"]', hub_theme.STYLE_CSS[style], style)
            for other, css in hub_theme.STYLE_CSS.items():
                if other != style:
                    self.assertNotIn(css, html, (slug, other))
        for slug in ("comedy", "music", "edm", "markets-festivals", "kids-family", "theater", "free", "college", "highlights"):
            html = T.render_hub_page(slug, [])
            self.assertIn('[data-theme="light"] body.comedy-hub', html, slug)

    def test_follows_device_and_shares_the_main_pages_saved_theme(self):
        self.assertIn("'boston_events_theme'", hub_theme.THEME_HEAD_JS)
        self.assertIn("prefers-color-scheme: light", hub_theme.THEME_HEAD_JS)
        self.assertIn("'boston_events_theme_manual'", hub_theme.THEME_TOGGLE_JS)

    def test_newsletter_swaps_in_the_dark_form_in_dark_mode(self):
        html = newsletter.render_newsletter_page("https://example.com")
        self.assertIn('id="hub-theme-toggle"', html)
        self.assertIn(hub_theme.THEME_HEAD_JS, html)
        self.assertIn(newsletter.HUBSPOT_FORM_ID, html)
        self.assertIn(newsletter.HUBSPOT_FORM_ID_DARK, html)
        self.assertNotIn(".nl-card { background:#fff", html)


if __name__ == "__main__":
    unittest.main()
