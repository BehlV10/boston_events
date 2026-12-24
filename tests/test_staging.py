"""/staging/ (staging.py): preview of upcoming UI changes (starting with homepage picks) at /staging/,
with root-relative links, out of search engines, and leaving the live homepage untouched."""
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import picks  # noqa: E402
import staging  # noqa: E402
import template  # noqa: E402
from template import EASTERN  # noqa: E402

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=EASTERN)   # Tuesday
VENUES = [{"venue": "Paradise Rock Club", "url": "https://example.com", "events": [
    {"name": "Big Show", "venue": "Paradise Rock Club", "date": f"2099-05-{d:02}T20:00:00-04:00",
     "url": "https://example.com/show", "category": "music"} for d in range(1, 12)]}]


def _ev(name, venue, hour, rank=85, cat="music", day=0):
    t = (NOW + timedelta(days=day)).replace(hour=hour % 24, minute=0)
    if hour >= 24:
        t += timedelta(days=1)
    return {"name": name, "venue": venue, "_source_venue": venue, "url": f"https://x.example/{abs(hash(name))}",
            "_time": t, "_rank": rank, "category": cat}


def _slug_of(e):
    return "big-show-abc" if e["name"] == "Big Show" else None


class Staging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.home = template.render_page(VENUES, weather=None, luckyseat_shows=[], out_dir=tmp)
        cls.events = [_ev("Big Show", "Paradise Rock Club", 20), _ev("Sat Party", "Royale", 22, cat="clubbing", day=4)]
        cls.page = staging.build(cls.home, dated=cls.events, slug_of=_slug_of, now=NOW)

    def test_live_homepage_stays_untouched(self):
        self.assertFalse(picks.HOME_PICKS)
        self.assertNotIn("stg-bar", self.home)
        self.assertNotIn("Tonight&#x27;s picks", self.home)

    def test_links_and_assets_start_at_site_root(self):
        self.assertEqual(re.findall(r'(?:href|src)="(?![a-z]+:|[/#$])[^"]+"', self.page), [])
        self.assertIn('href="/privacy/"', self.page)
        self.assertRegex(self.page, r"url\('/banner")
        self.assertIn("fetch(`/days/", self.page)
        self.assertIn("fetch('/deferred_days.html')", self.page)
        self.assertIn('const uxIndexUrl = "/', self.page)

    def test_not_for_search_engines_and_has_staging_banner(self):
        self.assertIn('content="noindex, nofollow"', self.page)
        self.assertNotIn('rel="canonical"', self.page)
        self.assertNotIn('application/ld+json', self.page)
        self.assertIn('id="stg-bar"', self.page)
        self.assertIn('href="/" id="stg-live"', self.page)
        self.assertIn("Staging preview", self.page)

    def test_home_picks_appear_above_search_box_and_weekend_joins_thursday(self):
        self.assertIn("Tonight&#x27;s picks", self.page)
        self.assertIn('href="/e/big-show-abc/"', self.page)
        self.assertIn('href="/picks/"', self.page)
        self.assertIn('href="/newsletter/"', self.page)
        self.assertNotIn("Sat Party", self.page)
        self.assertLess(self.page.index("Tonight&#x27;s picks"), self.page.index('<div class="home-search"'))

        thu_page = staging.build(self.home, dated=self.events, slug_of=_slug_of, now=NOW + timedelta(days=2))
        self.assertIn("This weekend&#x27;s picks", thu_page)
        self.assertIn("Sat Party", thu_page)

    def test_empty_features_still_renders_clean_staging_page(self):
        plain = staging.build(self.home, dated=self.events, now=NOW, features={})
        self.assertIn("No staged changes active", plain)
        self.assertNotIn("Tonight&#x27;s picks", plain)

    def test_write_creates_page_and_cleans_up_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(staging.write(tmp, self.home, dated=self.events, slug_of=_slug_of, now=NOW))
            path = os.path.join(tmp, "staging", "index.html")
            self.assertTrue(os.path.isfile(path))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), self.page)

            # A broken homepage template cleans up any stale staging copy instead of raising.
            self.assertFalse(staging.write(tmp, "<html>changed</html>", dated=self.events, now=NOW))
            self.assertFalse(os.path.exists(os.path.join(tmp, "staging")))

    def test_prepare_deploy_skips_tally_on_staging(self):
        import scripts.prepare_deploy as prepare_deploy

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "staging"))
            with open(os.path.join(tmp, "tally.js"), "w", encoding="utf-8") as f:
                f.write("count()")
            with open(os.path.join(tmp, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>live</body></html>")
            with open(os.path.join(tmp, "staging", "index.html"), "w", encoding="utf-8") as f:
                f.write("<html><body>staging</body></html>")
            self.assertEqual(prepare_deploy.add_tally(tmp), 1)
            with open(os.path.join(tmp, "staging", "index.html"), encoding="utf-8") as f:
                self.assertNotIn("tally.js", f.read())


if __name__ == "__main__":
    unittest.main()
