"""After midnight the homepage opens on today; last night's events that may still be going wait behind one line.

tests/browser/after_midnight.mjs opens the real page in headless Chrome with its clock set to these times.
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from tests.test_map_view import _chrome  # noqa: E402
from tests.browser_run import run_page  # noqa: E402

LATE = [  # Saturday night
    ("Early 8PM Show", "2027-01-23T20:00:00-05:00", None),
    ("Late 11PM Set", "2027-01-23T23:00:00-05:00", None),
    ("All Night Rave", "2027-01-23T21:00:00-05:00", "2027-01-24T04:00:00-05:00"),
]
SUNDAY = [("Sunday Matinee", "2027-01-24T14:00:00-05:00", None), ("Sunday Concert", "2027-01-24T20:00:00-05:00", None)]


def _at(hour, minute, day=24):
    return datetime(2027, 1, day, hour, minute, tzinfo=EASTERN)


def _open(built, clock, events=LATE + SUNDAY):
    """What the page built at one time shows when it's opened at another."""
    chrome, node = _chrome(), shutil.which("node")
    if not (chrome and node):
        raise unittest.SkipTest("needs node and Chrome")

    class _FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return built if tz is None else built.astimezone(tz)

    feeds = [{"venue": "Test Club", "url": "https://example.com", "events": [
        {"name": n, "date": d, "category": "music", "url": f"https://example.com/{i}", **({"end": e} if e else {})}
        for i, (n, d, e) in enumerate(events)]}]
    with patch.object(template, "datetime", _FakeDT):
        html = template.render_page(feeds)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "index.html")
        with open(page, "w") as f:
            f.write(html)
        proc = run_page([node, os.path.join(ROOT, "tests", "browser", "after_midnight.mjs"), chrome, page,
                               str(port), str(int(clock.timestamp() * 1000))], capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _days(look):
    return [(d["heading"].split()[0], d["events"]) for d in look["days"]]


class AfterMidnightHomeTests(unittest.TestCase):
    TODAY = ("Today", ["Sunday Concert", "Sunday Matinee"])

    def _opens_on_today(self, built, clock, late):
        r = _open(built, clock)
        self.assertEqual(_days(r["opens"]), [self.TODAY], r)
        self.assertTrue(r["opens"]["barUnder"].startswith("Today"), r)
        self.assertEqual(r["opens"]["line"], f"{len(late)} event{'' if len(late) == 1 else 's'} from last night may still be going", r)
        self.assertEqual(r["opens"]["button"], "Show them", r)
        self.assertEqual(_days(r["shown"]), [("Yesterday", late), self.TODAY], r)
        self.assertEqual(r["shown"]["button"], "Hide them", r)
        self.assertEqual(_days(r["hidden"]), [self.TODAY], r)

    def test_page_built_before_midnight(self):
        self._opens_on_today(_at(22, 0, day=23), _at(0, 59), ["All Night Rave", "Late 11PM Set"])

    def test_page_built_after_midnight(self):
        self._opens_on_today(_at(0, 30), _at(0, 59), ["All Night Rave", "Late 11PM Set"])

    def test_only_what_may_still_be_going(self):
        # 11 PM with no end time is over three hours on; the rave runs until 4
        self._opens_on_today(_at(22, 0, day=23), _at(2, 30), ["All Night Rave"])

    def test_no_line_once_last_night_is_over_or_before_midnight(self):
        r = _open(_at(22, 0, day=23), _at(4, 30))
        self.assertEqual((_days(r["opens"]), r["opens"]["line"]), ([self.TODAY], None), r)
        r = _open(_at(22, 0, day=23), _at(23, 30, day=23))
        self.assertEqual([d for d, _ in _days(r["opens"])], ["Tonight"], r)
        self.assertIn("Late 11PM Set", r["opens"]["days"][0]["events"], r)
        self.assertIsNone(r["opens"]["line"], r)

    def test_last_night_shows_when_today_has_nothing(self):
        r = _open(_at(22, 0, day=23), _at(0, 59), LATE)
        self.assertEqual(_days(r["opens"]), [("Yesterday", ["All Night Rave", "Late 11PM Set"])], r)
        self.assertFalse(r["opens"]["empty"], r)


if __name__ == "__main__":
    unittest.main()
