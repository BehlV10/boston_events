"""Events at different places never merge on their titles: four bars' trivia nights were hidden inside another's (2026-12-28)."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import template as T  # noqa: E402
from scrapers import EASTERN  # noqa: E402

WHEN = datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=3)


def ev(name, venue, lat, lng, source="Stump Trivia", **kw):
    return {"name": name, "venue": venue, "lat": lat, "lng": lng, "_source_venue": source, "_time": WHEN, "date": WHEN.isoformat(),
            "url": f"https://x.example/{abs(hash((name, venue, source)))}", "category": "games", **kw}


def merged(*events):
    return T._merge_duplicates(list(events), T.title_word_freq(events) if hasattr(T, "title_word_freq") else None)


class Elsewhere(unittest.TestCase):
    def test_trivia_at_two_taverns(self):
        self.assertEqual(len(merged(ev("Stump! Trivia at Example Tavern", "Example Tavern", 42.36, -71.06),
                                    ev("Stump! Trivia at Sample Tavern", "Sample Tavern", 42.40, -71.12, "Another Trivia List"))), 2)

    def test_two_branches(self):
        a, b = ev("x", "Example & Sample, Back Bay", 42.350, -71.08), ev("x", "Example & Sample, Arsenal Yards", 42.363, -71.16)
        self.assertTrue(T._elsewhere(a, b))

    def test_one_place_with_a_wrong_pin_or_no_place(self):
        a, b = ev("x", "Example Hall", 42.350, -71.08), ev("x", "Citizens Example Hall Boston", 42.363, -71.16)
        self.assertFalse(T._elsewhere(a, b))
        self.assertFalse(T._elsewhere(ev("x", "Example Hall", 42.350, -71.08), ev("x", "Sample Room", 42.363, -71.16, _venue_unknown=True)))

    def test_a_date_is_no_title(self):
        self.assertTrue(T._is_generic_head("friday") and T._is_generic_head("january 1"))
        self.assertFalse(T._is_generic_head("1776") or T._is_generic_head("friday night fever"))


if __name__ == "__main__":
    unittest.main()
