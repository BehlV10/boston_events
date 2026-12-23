"""Staging (scripts/mark_staging.py, .github/workflows/staging.yml): labelled, and never published over the live site."""
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import mark_staging  # noqa: E402


class StagingTest(unittest.TestCase):
    def test_every_full_page_is_labelled_once(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "music"))
            for rel, text in (("index.html", "<body>hi</body>"), ("music/index.html", "<body>hi</body>"), ("days.html", "<li>part</li>")):
                with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                    f.write(text)
            self.assertEqual(mark_staging.mark(d, "https://live.example", ["Picks <b>"]), 2)
            self.assertEqual(mark_staging.mark(d, "https://live.example", ["Picks <b>"]), 0)
            with open(os.path.join(d, "music", "index.html"), encoding="utf-8") as f:
                page = f.read()
            self.assertIn("<li>Picks &lt;b&gt;</li>", page)
            self.assertTrue(page.endswith("</body>"))

    def test_workflow_only_publishes_the_staging_copy(self):
        with open(os.path.join(ROOT, ".github", "workflows", "staging.yml"), encoding="utf-8") as f:
            flow = f.read()
        self.assertEqual(re.findall(r"--branch (\S+)", flow), ["staging"])
        for live_only in ("ping_indexnow", "publish_api_kv", "git push"):
            self.assertNotIn(live_only, flow)

    def test_address(self):
        with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
            rules = [x.split() for x in f if x.startswith("/staging")]
        self.assertEqual([r[0] for r in rules], ["/staging", "/staging/*"])
        for r in rules:
            self.assertRegex(r[1], r"^https://staging\.[a-z-]+\.pages\.dev/")
            self.assertEqual(r[2], "302")


if __name__ == "__main__":
    unittest.main()
