"""The day's best (best.py): the few dozen events under the cards on the home page."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import best  # noqa: E402
import event_rank  # noqa: E402
import picks_strip  # noqa: E402

DAY = datetime(2027, 1, 30, 20)


def ev(name, venue, cat="music", rank=55, day=DAY, **more):
    return {"name": name, "venue": venue, "category": cat, "_rank": rank, "_time": day, "url": "https://a.com/x", "price": "$20",
            "image": "https://a.com/1.jpg", **more}


def none(_e):
    return False


class Best(unittest.TestCase):
    def names(self, events, pick=none, **kw):
        return [e["name"] for e in best.choose(events, pick, **kw)]

    def test_a_routine_listing_is_not_one_of_the_best(self):
        for name in ("Lego Club", "Baby Story Time", "Washington Room Drop-In Notary Services", "Hive Safety Training", "Homework Help",
                     "Yoga for Beginners", "Friday Night Magic", "Bachata Technique Lab"):
            self.assertEqual(self.names([ev(name, "A Room", "community")]), [], name)
        self.assertEqual(self.names([ev("Jared Sims - Full Circle Album Release", "The Lilypad")]), ["Jared Sims - Full Circle Album Release"])

    def test_our_own_picks_stay_and_come_first(self):
        """Whatever the rules say about it: a person chose it."""
        events = [ev(f"Band {i}", f"Room {i}", rank=65) for i in range(20)] + [ev("Knit Night", "City Library", "community", rank=70)]
        self.assertEqual(self.names(events, lambda e: e["name"] == "Knit Night")[0], "Knit Night")
        self.assertNotIn("Knit Night", self.names(events))

    def test_listed_in_several_places_counts(self):
        a, b = ev("A", "Room A"), ev("B", "Room B", _alt_sources=["one", "two"])
        self.assertEqual(self.names([a, b])[0], "B")

    def test_one_per_place_and_one_for_a_librarys_branches(self):
        events = [ev("One", "The Hall"), ev("Two", "Hall (Cambridge)"), ev("Three", "The Hall - NY"), ev("Talk", "Public Library (Main)", "books", rank=80),
                  ev("Reading", "Public Library (West)", "books", rank=80)]
        self.assertEqual(len(self.names(events)), 2)

    def test_no_kind_takes_the_whole_list(self):
        events = [ev(f"Band {i}", f"Room {i}", rank=80) for i in range(50)] + [ev(f"Play {i}", f"Stage {i}", "theater") for i in range(5)]
        first = best.choose(events, none)[:best.DAY]
        self.assertEqual(sum(best.kind(e) == "Music" for e in first), best.KIND_MAX)
        self.assertEqual(sum(best.kind(e) == "Theater & dance" for e in first), 5)

    def test_a_month_without_picks_still_has_a_list_for_every_day(self):
        """highlights.json can run out: nobody has to touch anything for the page to have a day's best."""
        dated = []
        for d in range(30):
            day = DAY + timedelta(days=d)
            dated.append((day.date(), [ev(f"Band {d} {i}", f"Room {(i * 7 + d) % 40}", ("music", "comedy", "film", "theater", "art")[i % 5], day=day)
                                       for i in range(40)] + [ev("Lego Club", f"Library {i}", "family", day=day) for i in range(60)]))
        with mock.patch("picks._eligible", return_value=True):
            picks_strip.mark(dated, none)
        for day, events in dated:
            got = [e for e in events if e.get("_best")]
            self.assertGreaterEqual(len(got), 24, day)
            self.assertNotIn("Lego Club", [e["name"] for e in got])
            self.assertEqual(sorted(e["_best"] for e in got), list(range(1, len(got) + 1)))
        self.assertIn(' data-best="1"', "".join(picks_strip.attrs(e, False) for e in dated[-1][1]))

    def test_the_same_places_dont_win_every_day(self):
        a, b = ev("A", "Room A", rank=57), ev("B", "Room B", rank=55)
        self.assertEqual(self.names([a, b]), ["A", "B"])
        self.assertEqual(self.names([a, b], before=[{"room a"}]), ["B", "A"])

    def test_a_short_day_is_named_in_the_builds_log(self):
        days = [("Mon", [1] * 30), ("Tue", [1] * 3)]
        self.assertEqual(best.thin(days), [("Tue", 3)])

    def test_the_whole_citys_night_goes_before_one_bars(self):
        s = [event_rank.score({"name": n, "venue": "", "_time": DAY, "_source_venue": ""}, "one-off", {"note": "x"}) for n in
             ("First Night: fireworks over the Common", "A party upstairs")]
        self.assertGreater(s[0], s[1])


if __name__ == "__main__":
    unittest.main()
