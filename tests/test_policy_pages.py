"""Privacy, terms and support pages (needed for the ChatGPT and Claude connector directories)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import policy_pages as P  # noqa: E402


class PolicyPagesTest(unittest.TestCase):
    def test_each_page_renders_with_contact_and_nav(self):
        for page in P.PAGES:
            html = P.render_policy_page(page, "https://example.com")
            self.assertIn(f'<link rel="canonical" href="https://example.com/{page}/">', html)
            self.assertIn(f"mailto:{P.CONTACT_EMAIL}", html)
            self.assertIn('aria-current="page"', html)
            self.assertEqual(html.count("<h2"), html.count("</h2>"))
            self.assertNotIn("{", html.split("<style>")[0].split("<script>")[0])

    def test_privacy_covers_what_the_directories_ask_for(self):
        html = P.render_policy_page("privacy")
        for heading in ("What we collect", "Services that handle data for us", "How long we keep it",
                        "Your choices", "Children", "Contact"):
            self.assertIn(f"<h2>{heading}</h2>", html)
        self.assertIn(P.MCP_URL, html)
        self.assertIn("HubSpot", html)
        self.assertEqual("Gemini" in html, P.FLYER_UPLOAD)

    def test_privacy_says_visits_are_counted(self):
        """Cloudflare Web Analytics runs on every page, so the policy can't claim there's no analytics."""
        html = P.render_policy_page("privacy")
        self.assertIn("Web Analytics", html)
        self.assertIn("server logs", html.lower().replace("\n  ", " "))
        self.assertNotIn("no accounts, ads, analytics", html)
        self.assertIn("Click counts", html)
        self.assertEqual("share link" in html, P.SCHEDULE_LINKS)

    def test_support_documents_the_connector(self):
        html = P.render_policy_page("support")
        self.assertIn('id="assistant"', html)
        self.assertIn(P.MCP_URL, html)
        for name in ("Search events", "Events near a place", "Get event"):
            self.assertIn(name, html)

    def test_write_policy_pages(self):
        with tempfile.TemporaryDirectory() as d:
            written = P.write_policy_pages(d, "https://example.com")
            self.assertEqual(len(written), 3)
            for page in P.PAGES:
                self.assertTrue(os.path.exists(os.path.join(d, page, "index.html")))

    def test_footer_links(self):
        self.assertIn('href="../privacy/"', P.footer_links_html("../"))
        self.assertIn('href="support/"', P.footer_links_html(""))


if __name__ == "__main__":
    unittest.main()
