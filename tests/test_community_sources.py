"""Boston Fiber Company's repeating events, start times, Central Rock Gym dates and pins, and one reader per source."""
import collections
import json
import os
import re
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import scrapers as S
from venues_geo import resolve_event_geo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestStartTimes(unittest.TestCase):
    def test_ranges(self):
        for text, want in {
            "11 am – 2 pm": (11, 0), "6:30 – 11:45 pm": (18, 30), "8:30 pm": (20, 30), "12 – 4:45 pm": (12, 0),
            "11 – 2 pm": (11, 0), "11:30 – 1 pm": (11, 30), "10 – 12 pm": (10, 0), "9 – 1 am": (21, 0),
            "9 – 11 am": (9, 0), "Tue, Jan 5 · 7:00 PM – 9:00 PM ET": (19, 0), "12 am": (0, 0),
        }.items():
            self.assertEqual(S._parse_time_start(text), want, text)

    def test_no_time(self):
        self.assertEqual(S._parse_time_start("9 tickets left", (18, 0)), (18, 0))
        self.assertIsNone(S._parse_time_start("", None))


class TestFiberCompany(unittest.TestCase):
    def _run(self, raw):
        with patch("scrapers._SESSION.get") as get, patch("scrapers._lz_decompress_utf16", side_effect=lambda s: s):
            get.return_value.json.return_value = {"compressedEventsAndIds": [{"compressedEvents": json.dumps(raw)}]}
            return S.scrape_boston_fiber_company("https://shop.example/classes", S.UA_CHROME)

    def test_repeating_event(self):
        """Weekly since long ago: each coming date at the same local time, minus the skipped and the moved one."""
        first = datetime.now(S.EASTERN).date() - timedelta(days=364)
        coming = [first + timedelta(days=7 * n) for n in range(53, 60)]
        skipped, moved = coming[0], coming[1]
        moved_utc = datetime(moved.year, moved.month, moved.day, 13, tzinfo=S.EASTERN).astimezone(timezone.utc)
        new_day = moved + timedelta(days=1)
        events = self._run([
            {"id": "a", "title": "Coffee+Crafts", "start": f"{first}T13:00:00", "recurrence": [
                f"EXDATE;TZID=America/New_York:{skipped:%Y%m%d}T130000", "RRULE:FREQ=WEEKLY"], "exdate": []},
            {"id": f"a_{moved_utc:%Y%m%dT%H%M%SZ}", "title": "Coffee+Crafts", "start": f"{new_day}T15:00:00"},
        ])
        got = {datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).strftime("%Y-%m-%d %H:%M") for e in events}
        self.assertNotIn(f"{skipped} 13:00", got)
        self.assertNotIn(f"{moved} 13:00", got)
        self.assertIn(f"{new_day} 15:00", got)
        for d in coming[2:]:
            self.assertIn(f"{d} 13:00", got)

    def test_event_held_elsewhere(self):
        day = datetime.now(S.EASTERN).date() + timedelta(days=5)
        events = self._run([{"id": "b", "title": "BFC @Dorchester Brewing", "start": f"{day}T18:00:00"},
                            {"id": "c", "title": "Learn to Knit", "start": f"{day}T18:00:00"}])
        self.assertEqual([e["venue"] for e in events], ["Dorchester Brewing", "Boston Fiber Company"])


class TestCentralRock(unittest.TestCase):
    def test_dates(self):
        today = date(2026, 12, 1)
        start = S._crg_event_start("Our next trivia night is Thursday, December 17th at 7pm! Rules", today)
        self.assertEqual(start.strftime("%Y-%m-%d %H:%M"), "2026-12-17 19:00")
        start = S._crg_event_start("Held November 5 at 7pm. Next: January 8th, 6 – 9 pm", today)
        self.assertEqual(start.strftime("%Y-%m-%d %H:%M"), "2027-01-08 18:00")

    def test_challenges_and_bare_dates_are_left_out(self):
        for text in ("When & Where: January 1st – January 31st Free for Members",
                     "Dates: December 3 December 17 December 31", "Join us on Wednesday, December 9th as we host",
                     "Winner announced December 14, 2026"):
            self.assertIsNone(S._crg_event_start(text, date(2026, 12, 1)), text)

    def test_each_gym_has_its_own_pin(self):
        want = {"North Station": "99 Beverly St", "Fenway": "5 David Ortiz Dr", "Cambridge": "170 Alewife Brook Pkwy",
                "Harvard Square": "20 Brattle St", "Watertown": "74 Acton St", "Arsenal Yards": "87 Arsenal Yards Blvd"}
        self.assertEqual({v for _, v in S._CRG_BOSTON_LOCATIONS}, {f"Central Rock Gym {k}" for k in want})
        for place, street in want.items():
            geo = resolve_event_geo({"name": "x", "venue": f"Central Rock Gym {place}"})
            self.assertTrue(geo["address"].startswith(street), (place, geo))


class TestOneReaderPerSource(unittest.TestCase):
    def test_no_scraper_defined_twice(self):
        """A second def with the same name silently replaces the first (Tasting Notes, PR #483)."""
        with open(os.path.join(ROOT, "scrapers.py"), encoding="utf-8") as f:
            names = collections.Counter(re.findall(r"^def (\w+)", f.read(), re.M))
        self.assertEqual([n for n, c in names.items() if c > 1], [])


if __name__ == "__main__":
    unittest.main()
