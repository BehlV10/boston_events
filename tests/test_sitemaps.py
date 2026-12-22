"""The sitemap index, its files, and dates that only move when a page does (sitemaps.py)."""

import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from unittest.mock import patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import sitemaps  # noqa: E402

SITE = "https://events.example"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MONDAY = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
TUESDAY = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)


def _page(title="Show", when="2026-12-30T20:00:00-05:00", style="a{}"):
    ld = json.dumps({"@type": "Event", "name": title, "startDate": when})
    return (f'<title>{title}</title><meta name="description" content="{title} tonight"><style>{style}</style>'
            f'<script type="application/ld+json">{ld}</script><main>{title}</main>')


class _Response:
    def __init__(self, text="", status=200):
        self.text, self.status_code = text, status

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(f"HTTP {self.status_code}")


class SitemapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def put(self, path, html):
        os.makedirs(os.path.join(self.dir, path), exist_ok=True)
        with open(os.path.join(self.dir, path, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def lastmods(self, name):
        return {u.find(f"{NS}loc").text: u.findtext(f"{NS}lastmod") for u in ET.fromstring(self.read(name))}

    def build(self, groups, now, published=None):
        with patch.object(sitemaps, "published_dates", return_value={} if published is None else published):
            sitemaps.write_sitemaps(self.dir, SITE + "/", groups, now)

    def test_index_lists_one_file_per_kind_and_skips_empty_kinds(self):
        self.put("", _page("Home"))
        self.put("e/show", _page())
        self.build({"guides": ["", ""], "places": [], "events": ["e/show/"]}, MONDAY)
        index = ET.fromstring(self.read("sitemap.xml"))
        self.assertEqual(index.tag, f"{NS}sitemapindex")
        self.assertEqual([s.findtext(f"{NS}loc") for s in index],
                         [f"{SITE}/sitemap-guides.xml", f"{SITE}/sitemap-events.xml"])
        self.assertEqual(self.lastmods("sitemap-guides.xml"), {f"{SITE}/": "2026-12-21T10:00:00+00:00"})
        self.assertEqual(list(self.lastmods("sitemap-events.xml")), [f"{SITE}/e/show/"])

    def test_date_moves_only_when_the_page_changes(self):
        self.put("e/same", _page())
        self.put("e/moved", _page("Moved"))
        groups = {"events": ["e/same/", "e/moved/"]}
        self.build(groups, MONDAY)
        published = json.loads(self.read(sitemaps.STATE_FILE))
        self.put("e/same", _page(style="a{color:red}"))   # a new layout is not a new page
        self.put("e/moved", _page("Moved", when="2026-12-31T20:00:00-05:00"))
        self.build(groups, TUESDAY, published)
        self.assertEqual(self.lastmods("sitemap-events.xml"), {
            f"{SITE}/e/same/": "2026-12-21T10:00:00+00:00", f"{SITE}/e/moved/": "2026-12-22T10:00:00+00:00"})

    def test_no_date_when_the_published_copy_cant_be_read(self):
        self.put("e/show", _page())
        with patch.object(sitemaps, "published_dates", return_value=None):
            sitemaps.write_sitemaps(self.dir, SITE, {"events": ["e/show/"]}, MONDAY)
        self.assertEqual(self.lastmods("sitemap-events.xml"), {f"{SITE}/e/show/": None})
        self.assertNotIn("lastmod", self.read("sitemap.xml"))
        # The page stays undated until it changes
        self.build({"events": ["e/show/"]}, TUESDAY, json.loads(self.read(sitemaps.STATE_FILE)))
        self.assertEqual(self.lastmods("sitemap-events.xml"), {f"{SITE}/e/show/": None})

    def test_page_without_structured_data_uses_its_text(self):
        self.assertNotEqual(sitemaps.fingerprint("<title>T</title><p>one</p>"),
                            sitemaps.fingerprint("<title>T</title><p>two</p>"))
        self.assertEqual(sitemaps.fingerprint("<title>T</title><style>a</style><p>one</p>"),
                         sitemaps.fingerprint("<title>T</title><style>b</style><p>one</p>"))

    def test_published_dates(self):
        with patch.object(sitemaps, "_get", side_effect=AssertionError("no request from a temporary folder")):
            self.assertEqual(sitemaps.published_dates(self.dir, SITE), {})
        for response, expected in ((_Response('{"e/a/": ["x", null]}'), {"e/a/": ["x", None]}),
                                   (_Response(status=404), {}), (_Response(status=503), None),
                                   (_Response("<html>"), None)):
            with patch.object(sitemaps, "_get", return_value=response):
                self.assertEqual(sitemaps.published_dates(BASE_DIR, SITE), expected)

    def test_live_urls_reads_an_index_or_a_single_file(self):
        self.put("e/show", _page())
        self.build({"events": ["e/show/"]}, MONDAY)
        pages = {f"{SITE}/{n}": self.read(n) for n in ("sitemap.xml", "sitemap-events.xml")}
        with patch.object(sitemaps, "_get", side_effect=lambda url: _Response(pages[url])):
            self.assertEqual(sitemaps.live_urls(SITE), {f"{SITE}/e/show/"})
        pages = {f"{SITE}/sitemap.xml": pages[f"{SITE}/sitemap-events.xml"]}
        with patch.object(sitemaps, "_get", side_effect=lambda url: _Response(pages[url])):
            self.assertEqual(sitemaps.live_urls(SITE), {f"{SITE}/e/show/"})


if __name__ == "__main__":
    unittest.main()
