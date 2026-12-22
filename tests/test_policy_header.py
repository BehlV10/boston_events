"""The privacy and terms pages share the guides' header (a bad name in it once stopped them building)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import hub_theme  # noqa: E402
import policy_pages  # noqa: E402
import template  # noqa: E402


class PolicyHeaderTest(unittest.TestCase):
    def test_pages_build_with_the_shared_header(self):
        for page in ("privacy", "terms"):
            html = policy_pages.render_policy_page(page, "https://example.com", template._main_hub_nav("privacy"))
            self.assertIn('class="hub-more-btn"', html)
            self.assertIn(".hub-more-btn", html.split("</style>")[0])

    def test_more_sits_outside_the_scrolling_links(self):
        """Inside the scroller it covered the link behind it, and the light/dark button covered it."""
        links, rest = template._main_hub_nav("film").split("</div>", 1)
        self.assertIn('<div class="hub-nav-links">', links)
        self.assertNotIn("hub-more-btn", links)
        self.assertIn("hub-more-btn", rest)
        self.assertNotIn("position:sticky", hub_theme.MORE_CSS.split(".hub-more-btn {")[1].split("}")[0])


if __name__ == "__main__":
    unittest.main()
