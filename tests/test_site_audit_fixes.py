"""Fixes from a desktop + mobile pass over every page type of the live site."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import highlights_page  # noqa: E402
import hub_theme  # noqa: E402
import template  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = '<span>Wicked</span> Boston Events</a>'


def _src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class MobileHeader(unittest.TestCase):
    def test_every_page_shell_gets_the_phone_header(self):
        # TOGGLE_CSS is on every page with the shared header (hubs via BASE_CSS, guides, highlights, newsletter).
        m = re.search(r"@media \(max-width: 760px\) \{(.*?)\n  \}", hub_theme.TOGGLE_CSS, re.S)
        self.assertIsNotNone(m)
        rules = m.group(1)
        self.assertIn("body > header .hub-nav { flex:1 0 100% !important;", rules)
        self.assertIn("flex-wrap:nowrap !important", rules)
        self.assertIn("overflow-x:auto", rules)
        self.assertIn("body > header .logo { white-space:nowrap;", rules)
        self.assertIn(".hub-theme-toggle { position:absolute;", rules)
        self.assertEqual(hub_theme.TOGGLE_CSS.count("{"), hub_theme.TOGGLE_CSS.count("}"))

    def test_hub_pages_include_it(self):
        for slug in ("comedy", "boston-edm", "kids-family-events-boston", "college", "markets-festivals-boston"):
            html = template.render_hub_page(slug, [], site_url="https://example.com")
            self.assertIn("body > header .hub-nav", html, slug)


class OneSiteName(unittest.TestCase):
    def test_same_logo_markup_everywhere(self):
        for name in ("template.py", "guide_pages.py", "highlights_page.py", "newsletter.py", "roundup_guide.py"):
            src = _src(name)
            self.assertIn(LOGO, src, name)
            self.assertNotIn("Wicked <span>Boston</span> Events", src, name)

    def test_visible_text_says_wicked_boston_events(self):
        src = _src("template.py")
        for old in ("<p>Boston Events · Live local", "Add to Boston Events<", "'Add an Event to Boston Events'",
                    "helping Boston Events grow", "My Boston Events Plan", "How does Boston Events differ",
                    "How often is the Boston Events calendar"):
            self.assertNotIn(old, src)


class MarketsActiveLink(unittest.TestCase):
    def test_active_link_is_a_pill(self):
        rule = re.search(r"\.markets-hub \.hub-nav a\.active \{([^}]*)\}", _src("template.py")).group(1)
        self.assertIn("border-radius: 999px", rule)
        self.assertIn("padding", rule)


class EditorPicksLabel(unittest.TestCase):
    def test_count_says_what_it_counts(self):
        self.assertEqual(highlights_page._editor_picks_note(0), "")
        self.assertEqual(highlights_page._editor_picks_note(1), " · ✨ 1 editor's pick")
        self.assertEqual(highlights_page._editor_picks_note(40), " · ✨ 40 editor's picks")


class LumaCents(unittest.TestCase):
    def _price(self, cents):
        from datetime import datetime, timedelta, timezone
        import scrapers
        now = datetime.now(timezone.utc)
        entry = {"event": {"name": "Founder Coffee", "url": "abc", "start_at": (now + timedelta(days=2)).isoformat()},
                 "ticket_info": {"price": {"cents": cents}}}
        return scrapers._luma_entry_to_event(entry, now)["price"]

    def test_cents_keep_two_digits(self):
        self.assertEqual(self._price(2080), "$20.80")
        self.assertEqual(self._price(2000), "$20")


class UpvoteFetch(unittest.TestCase):
    def test_counts_only_fetched_when_buttons_exist(self):
        src = _src("template.py")
        self.assertIn("if (document.querySelector('.btn-upvote')) fetchLiveUpvotes();", src)
        self.assertNotRegex(src, r"\n    fetchLiveUpvotes\(\);")


if __name__ == "__main__":
    unittest.main()
