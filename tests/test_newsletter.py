"""The Wicked Boston Events Weekly sign-up page and the box that links to it."""
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import guide_pages  # noqa: E402
import highlights_page as hp  # noqa: E402
import newsletter  # noqa: E402
import server  # noqa: E402
import template  # noqa: E402


class SignupBox(unittest.TestCase):
    def test_links_to_on_site_page(self):
        self.assertIn('href="newsletter/"', newsletter.newsletter_signup_html())
        self.assertIn('href="../newsletter/"', newsletter.newsletter_signup_html("../"))

    def test_loads_no_third_party_script(self):
        html = newsletter.newsletter_signup_html("../")
        self.assertNotIn("<script src", html)
        self.assertNotIn("<iframe", html)
        # HubSpot's script is only added by the button's click handler
        self.assertLess(html.index("addEventListener('click'"), html.index("hsforms"))

    def test_on_hub_page_before_footer(self):
        page = template.render_hub_page("edm", [], site_url="https://example.com")
        self.assertIn('href="../newsletter/"', page)
        self.assertLess(page.index('class="nl-signup"'), page.index("<footer>"))

    def test_on_highlights_page(self):
        page = hp.render_highlights_page("https://example.com", today=date(2026, 11, 16),
                                         days=[{"date": date(2026, 11, 16), "picks": []}], runs=[])
        self.assertIn('href="../newsletter/"', page)

    def test_on_guide_month_page_with_right_depth(self):
        page = guide_pages._page("https://example.com", "things-to-do/december/", "T", "D", "H", "L",
                                 "", {}, depth=2)
        self.assertIn('href="../../newsletter/"', page)


class SignupPage(unittest.TestCase):
    def setUp(self):
        self.html = newsletter.render_newsletter_page("https://example.com")

    def test_embeds_boston_form(self):
        self.assertIn(f'src="{newsletter.EMBED_SCRIPT_URL}"', self.html)
        self.assertIn(f'data-form-id="{newsletter.HUBSPOT_FORM_ID}"', self.html)
        self.assertIn(f'data-portal-id="{newsletter.HUBSPOT_PORTAL_ID}"', self.html)
        self.assertIn("https://example.com/newsletter/", self.html)

    def test_fallback_link_to_hosted_form(self):
        self.assertIn(f'href="{newsletter.HOSTED_FORM_URL}"', self.html)
        self.assertIn("<noscript>", self.html)

    def test_branded_wicked_boston_events(self):
        self.assertIn("Wicked Boston Events Weekly", self.html)
        self.assertNotIn("NYC", self.html)

    def test_no_box_linking_to_itself(self):
        self.assertNotIn('class="nl-signup"', self.html)

    def test_written_and_in_sitemap(self):
        with tempfile.TemporaryDirectory() as d:
            newsletter.write_newsletter_page(d, "https://example.com")
            self.assertTrue(os.path.exists(os.path.join(d, "newsletter", "index.html")))
            server.write_sitemap(os.path.join(d, "sitemap.xml"), "https://example.com")
            with open(os.path.join(d, "sitemap-guides.xml"), encoding="utf-8") as f:
                self.assertIn("<loc>https://example.com/newsletter/</loc>", f.read())


if __name__ == "__main__":
    unittest.main()
