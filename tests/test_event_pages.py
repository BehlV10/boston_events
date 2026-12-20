"""One page per event (/e/<slug>/) for Google's event results."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_pages  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://www.wickedbostonevents.com"
ISO = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d[+-]\d\d:\d\d)?")


def _ev(title, days, hour, **kw):
    t = (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    e = {"title": title, "venue": kw.pop("venue", "The Sinclair"), "date": t.astimezone(timezone.utc).isoformat(),
         "url": kw.pop("url", f"https://tickets.example/{title.lower().replace(' ', '-')}/{days}"), "_time": t}
    e.update(kw)
    return e


def _sample():
    return [
        _ev("Late Show", 1, 20, price="$25", category="music"),
        _ev("Late Show", 2, 20, price="$25", category="music"),
        _ev("Jazz Night", 1, 22, venue="Wally's Cafe", description="A night of jazz.", category="music"),
        _ev("Far Off Show", 75, 20),
        _ev("Matinee", 3, 14, film_only=True),
    ]


def _ld(html):
    return [json.loads(b.replace("<\\/", "</"))
            for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


class EventPagesTest(unittest.TestCase):
    def setUp(self):
        self.events = _sample()
        self.pages = event_pages.event_page_index(self.events)

    def _page(self, title):
        return next(p for p in self.pages.values() if p["events"][0]["title"] == title)

    def test_one_page_per_series_within_the_window(self):
        titles = sorted(p["events"][0]["title"] for p in self.pages.values())
        self.assertEqual(titles, ["Jazz Night", "Late Show"])  # no far-off show, no movie showtime
        self.assertEqual(len(self._page("Late Show")["events"]), 2)

    def test_slug_is_stable_and_readable(self):
        e = self._page("Late Show")["events"][0]
        slug = event_pages.event_slug(e)
        self.assertTrue(slug.startswith("late-show-the-sinclair-"))
        self.assertEqual(slug, event_pages.event_slug(dict(e, date="2030-01-01")))

    def test_page_markup_and_source_button(self):
        page = self._page("Late Show")
        html = event_pages.render_event_page(page, SITE)
        events = [b for b in _ld(html) if b.get("@type") == "Event"]
        self.assertEqual(len(events), 2)
        for ev in events:
            self.assertRegex(ev["startDate"], ISO)
            self.assertEqual(ev["url"], f"{SITE}/e/{page['slug']}/")
            self.assertTrue(ev["offers"]["url"].startswith("https://tickets.example/"))
            self.assertEqual(ev["offers"]["price"], "25")
            self.assertNotEqual(ev["location"]["address"].get("addressLocality"), "Other")
        self.assertIn('class="go" href="https://tickets.example/', html)
        self.assertIn("check there before you go", html)
        self.assertIn(f'<link rel="canonical" href="{SITE}/e/{page["slug"]}/">', html)

    def test_write_pages_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "e", "old-event-abc123")
            os.makedirs(stale)
            paths = event_pages.write_event_pages(d, self.events, SITE)
            self.assertFalse(os.path.exists(stale))
            self.assertEqual(len(paths), 2)
            for p in paths:
                self.assertTrue(os.path.isfile(os.path.join(d, p, "index.html")))
            day = self.events[0]["_time"].date().isoformat()
            with open(os.path.join(d, "e", day, "index.html"), encoding="utf-8") as f:
                day_html = f.read()
            self.assertIn('content="noindex, follow"', day_html)
            self.assertIn("Late Show", day_html)

    def test_cap_and_past_dates(self):
        self.assertEqual(len(event_pages.event_page_index(self.events, max_pages=1)), 1)
        later = self.events[0]["_time"] + timedelta(hours=3)
        pages = event_pages.event_page_index(self.events, now=later)
        late = [p for p in pages.values() if p["events"][0]["title"] == "Late Show"]
        self.assertEqual(len(late[0]["events"]), 1)


class IndexNowNewEventsTest(unittest.TestCase):
    def test_new_event_urls_join_the_ping(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import ping_indexnow

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".cache"))
            with open(os.path.join(d, ".cache", "indexnow_new_urls.txt"), "w") as f:
                f.write(f"{SITE}/e/new-show-abc123/\nhttps://elsewhere.example/x/\n")
            old_root, ping_indexnow.ROOT = ping_indexnow.ROOT, d
            try:
                payload = ping_indexnow.build_payload()
            finally:
                ping_indexnow.ROOT = old_root
        self.assertIn(f"{SITE}/e/new-show-abc123/", payload["urlList"])
        self.assertNotIn("https://elsewhere.example/x/", payload["urlList"])


if __name__ == "__main__":
    unittest.main()
