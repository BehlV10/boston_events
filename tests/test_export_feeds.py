"""Tests for root RSS (feed.xml) and iCalendar (events.ics) export in export_feeds.py."""

import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import export_feeds as EF  # noqa: E402


class ExportIcsTests(unittest.TestCase):
    def test_uid_is_deterministic_across_python_hash_seeds(self):
        """iCal UIDs must not depend on PYTHONHASHSEED, or subscribed calendars duplicate events."""
        code = (
            "import export_feeds as EF; "
            "print(EF._ics_uid('20270115', 'The Sinclair', 'Indie Rock Night'))"
        )
        uids = []
        for seed in ("1", "2", "987654321"):
            env = {**os.environ, "PYTHONHASHSEED": seed}
            out = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, env=env, text=True).strip()
            uids.append(out)
        self.assertEqual(len(set(uids)), 1)
        self.assertTrue(uids[0].startswith("20270115_"))
        self.assertTrue(uids[0].endswith("@wickedbostonevents.com"))

    def test_uid_normalizes_case_and_whitespace(self):
        a = EF._ics_uid("20270115", " The Sinclair ", "Indie Rock Night")
        b = EF._ics_uid("20270115", "the sinclair", "  indie rock night ")
        self.assertEqual(a, b)

    def test_export_ics_calendar_dedups_and_skips_invalid(self):
        events = [
            {"title": "Jazz Trio", "venue": "Wally's", "date": "2027-01-15T20:00:00-05:00", "url": "https://example.com/1"},
            {"title": "jazz trio", "venue": "Wally's ", "date": "2027-01-15T20:00:00-05:00", "url": "https://example.com/1"},
            {"title": "No Date", "venue": "Club", "date": "tba"},
            {"title": "Short Date", "venue": "Club", "date": "2027"},
            {"venue": "Missing Title", "date": "2027-01-16"},
        ]
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "events.ics")
            EF.export_ics_calendar(events, out, site_url="https://wickedbostonevents.com")
            with open(out, encoding="utf-8") as f:
                text = f.read()
        self.assertEqual(text.count("BEGIN:VEVENT"), 1)
        expected_uid = EF._ics_uid("20270115", "Wally's", "Jazz Trio")
        self.assertIn(f"UID:{expected_uid}", text)
        self.assertIn("DTSTART;VALUE=DATE:20270115", text)


class ExportRssTests(unittest.TestCase):
    def test_pubdate_from_datetime_object(self):
        ev = {"name": "Timed Object", "venue": "Roadrunner", "date": "2027-01-18",
              "_time": datetime(2027, 1, 18, 19, 0, tzinfo=EF.EASTERN)}
        self.assertEqual(EF._rss_pub_date(ev), "Tue, 19 Jan 2027 00:00:00 +0000")

    def test_pubdate_comes_from_event_not_build_clock(self):
        events = [
            {"name": "Offset Show", "venue": "The Sinclair", "date": "2027-01-15T20:00:00-05:00", "url": "https://example.com/a"},
            {"name": "Zulu Show", "venue": "Brighton Music Hall", "date": "2027-01-16T01:30:00Z", "url": "https://example.com/b"},
            {"name": "Date Only Show", "venue": "Middle East", "date": "2027-01-17", "url": "https://example.com/c"},
            {"name": "Unparseable Date", "venue": "Some Club", "date": "Next Friday", "url": "https://example.com/e"},
            {"name": "Skipped TBA", "venue": "Club", "date": "tba"},
            {"venue": "No Title", "date": "2027-01-19"},
        ]
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = os.path.join(d, "f1.xml"), os.path.join(d, "f2.xml")

            class _FakeDT(datetime):
                _now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)

                @classmethod
                def now(cls, tz=None):
                    return cls._now if tz else cls._now.replace(tzinfo=None)

            with patch.object(EF, "datetime", _FakeDT):
                EF.export_rss_feed(events, p1, site_url="https://wickedbostonevents.com")
                _FakeDT._now = datetime(2027, 1, 1, 18, 30, tzinfo=timezone.utc)
                EF.export_rss_feed(events, p2, site_url="https://wickedbostonevents.com")

            with open(p1, encoding="utf-8") as f:
                r1 = ET.fromstring(f.read())
            with open(p2, encoding="utf-8") as f:
                r2 = ET.fromstring(f.read())

        self.assertNotEqual(r1.findtext("channel/lastBuildDate"), r2.findtext("channel/lastBuildDate"))
        items1 = r1.findall("channel/item")
        items2 = r2.findall("channel/item")
        self.assertEqual(len(items1), 4)
        self.assertEqual(
            [(i.findtext("guid"), i.findtext("pubDate")) for i in items1],
            [(i.findtext("guid"), i.findtext("pubDate")) for i in items2],
        )
        by_title = {i.findtext("title").split(" at ")[0]: i.findtext("pubDate") for i in items1}
        self.assertEqual(by_title["Offset Show"], "Sat, 16 Jan 2027 01:00:00 +0000")
        self.assertEqual(by_title["Zulu Show"], "Sat, 16 Jan 2027 01:30:00 +0000")
        self.assertEqual(by_title["Date Only Show"], "Sun, 17 Jan 2027 05:00:00 +0000")
        self.assertIsNone(by_title["Unparseable Date"])


if __name__ == "__main__":
    unittest.main()
