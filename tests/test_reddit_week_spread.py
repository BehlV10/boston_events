"""The weekly post's week-long sections (free, kids, meet people) cover the whole week."""
import os
import sys
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "scripts"))
import generate_reddit_roundup as W  # noqa: E402


class SpreadByDay(unittest.TestCase):
    def _events(self, per_day):
        mon = datetime(2026, 11, 23, 19)
        return [{"name": f"{d}-{i}", "_time": mon + timedelta(days=d)} for d, n in enumerate(per_day) for i in range(n)]

    def test_takes_turns_across_days(self):
        taken = []
        picks = W._spread_by_day(self._events([5, 5, 1, 1, 1]), 5, lambda e: True, taken.append)
        self.assertEqual(sorted(e["_time"].weekday() for e in picks), [0, 1, 2, 3, 4])
        self.assertEqual(picks, taken)

    def test_best_first_within_a_day_and_fills_from_busy_days(self):
        picks = W._spread_by_day(self._events([4, 1]), 4, lambda e: True, lambda e: None)
        self.assertEqual([e["name"] for e in picks], ["0-0", "1-0", "0-1", "0-2"])

    def test_skips_rejected(self):
        picks = W._spread_by_day(self._events([3, 2]), 5, lambda e: not e["name"].endswith("-0"), lambda e: None)
        self.assertEqual([e["name"] for e in picks], ["0-1", "1-1", "0-2"])


if __name__ == "__main__":
    unittest.main()
