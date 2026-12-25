"""Tests for cross-midnight carry-over of still-live events in Boston."""
import inspect
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import template
from scrapers import EASTERN


class StillLivePastMidnightTests(unittest.TestCase):
    def test_cutoff_at_1230am(self):
        now = datetime(2027, 1, 24, 0, 30, tzinfo=EASTERN)

        # 11 PM start, no end -> within 3h -> live
        e_11pm = {"date": "2027-01-23T23:00:00-05:00", "_time": datetime(2027, 1, 23, 23, 0, tzinfo=EASTERN)}
        self.assertTrue(template._still_live_past_midnight(e_11pm, now))

        # 10:00 PM start, no end -> 2.5h ago -> live
        e_10pm = {"date": "2027-01-23T22:00:00-05:00", "_time": datetime(2027, 1, 23, 22, 0, tzinfo=EASTERN)}
        self.assertTrue(template._still_live_past_midnight(e_10pm, now))

        # 9:30 PM start, no end -> exactly 3h ago -> past
        e_930pm = {"date": "2027-01-23T21:30:00-05:00", "_time": datetime(2027, 1, 23, 21, 30, tzinfo=EASTERN)}
        self.assertFalse(template._still_live_past_midnight(e_930pm, now))

        # 9 PM club with 2 AM end -> still live
        e_club = {
            "date": "2027-01-23T21:00:00-05:00",
            "end": "2027-01-24T02:00:00-05:00",
            "_time": datetime(2027, 1, 23, 21, 0, tzinfo=EASTERN),
        }
        self.assertTrue(template._still_live_past_midnight(e_club, now))

        # 9 PM club with 12:15 AM end -> already ended
        e_ended = {
            "date": "2027-01-23T21:00:00-05:00",
            "end": "2027-01-24T00:15:00-05:00",
            "_time": datetime(2027, 1, 23, 21, 0, tzinfo=EASTERN),
        }
        self.assertFalse(template._still_live_past_midnight(e_ended, now))

        # Date-only / all-day listing from yesterday -> never carried over
        e_allday = {"date": "2027-01-23", "_time": datetime(2027, 1, 23, 0, 0, tzinfo=EASTERN)}
        self.assertFalse(template._still_live_past_midnight(e_allday, now))

        # A time we don't know -> never carried over
        e_tba = {"date": "2027-01-23T23:00:00-05:00", "_time": datetime(2027, 1, 23, 23, 0, tzinfo=EASTERN), "_time_unknown": True}
        self.assertFalse(template._still_live_past_midnight(e_tba, now))


class GroupByDateAndClientTests(unittest.TestCase):
    def test_group_by_date_keeps_live_yesterday_events_after_midnight(self):
        fake_now = datetime(2027, 1, 24, 0, 30, tzinfo=EASTERN)

        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_now if tz is None else fake_now.astimezone(tz)

        feeds = [{
            "venue": "Royale",
            "url": "https://example.com",
            "events": [
                {"name": "Late 11PM Set", "date": "2027-01-23T23:00:00-05:00", "category": "clubbing"},
                {"name": "Club Night Until 2AM", "date": "2027-01-23T21:00:00-05:00", "end": "2027-01-24T02:00:00-05:00", "category": "clubbing"},
                {"name": "After Hours Until 6AM", "date": "2027-01-23T22:00:00-05:00", "end": "2027-01-24T06:00:00-05:00", "category": "clubbing"},
                {"name": "Early 8PM Show", "date": "2027-01-23T20:00:00-05:00", "category": "music"},
                {"name": "Sunday Afternoon", "date": "2027-01-24T14:00:00-05:00", "category": "music"},
            ],
        }]
        with patch.object(template, "datetime", _FakeDT):
            dated, _tba, ongoing = template.group_by_date(feeds)

        by_date = dict(dated)
        yday_names = [e["name"] for e in by_date.get(fake_now.date() - timedelta(days=1), [])]
        self.assertIn("Late 11PM Set", yday_names)
        self.assertIn("Club Night Until 2AM", yday_names)
        # One night, not a two-day event: kept under yesterday and not repeated this evening
        self.assertIn("After Hours Until 6AM", yday_names)
        self.assertNotIn("After Hours Until 6AM", [e["name"] for e in by_date.get(fake_now.date(), [])])
        self.assertNotIn("Early 8PM Show", yday_names)
        self.assertIn("Early 8PM Show", [e["name"] for e in ongoing])

    def test_client_js_carries_over_live_yesterday_events(self):
        src = inspect.getsource(template)
        self.assertIn("inTime = (date === todayISO || date === yesterdayISO);", src)
        self.assertIn("const stillLiveFromYesterday = isYesterday && m.epoch > 0 &&", src)
        self.assertIn("const isPast = (isPastDay && !stillLiveFromYesterday) || isPastTime;", src)


if __name__ == "__main__":
    unittest.main()
