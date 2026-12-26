"""When a listing stops being shown on venue and neighborhood pages: at its end, or our best guess (template.over_at)."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import neighborhood_pages as N  # noqa: E402
import neighborhood_v2
import seo
import template as T
import venue_pages as V
from scrapers import EASTERN


def at(day, hour, minute=0):
    return datetime(2027, 1, day, hour, minute, tzinfo=EASTERN)   # Jan 22, 2027 is a Friday


def ev(start, end=None, category="music", **k):
    return {"name": "Big Night", "venue": "Test Hall", "url": "https://x.example/a", "category": category, "_time": start,
            "date": start.isoformat(), **({"end": end.isoformat()} if end else {}), **k}


def clock(now):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)
    return Clock


def listed(now, *events, source="Src"):
    """[(day, start, over)] as the build at `now` puts them on a location page."""
    feed = [{k: v for k, v in e.items() if k != "_time"} for e in events]
    with patch.object(T, "datetime", clock(now)), patch.object(seo, "datetime", clock(now)):
        dated, _tba, _ongoing = T.group_by_date([{"venue": source, "url": "https://x.example", "events": feed}])
        return [(e["_time"].day, e["_time"].hour, T.over_at(e)) for e in seo._upcoming(dated, live=True)]


class RuleTests(unittest.TestCase):
    def test_single_events(self):
        for label, e, over in (
            ("overnight party", ev(at(22, 19), at(23, 5)), at(23, 5)),
            ("no end", ev(at(22, 19)), at(22, 22)),
            ("no start time", ev(at(22, 0), _time_unknown=True), at(23, 0)),
            ("13 hours, nightlife", ev(at(22, 19), at(23, 8), "clubbing"), at(23, 8)),
            ("13 hours, anything else is a bad end", ev(at(22, 19), at(23, 8)), at(22, 22)),
            ("17 hours is too long for nightlife", ev(at(22, 19), at(23, 12), "clubbing"), at(22, 22)),
            ("the end kept apart by the scraper", ev(at(22, 22), None, "clubbing", ends_at=at(23, 14).isoformat()), at(23, 14)),
            ("a month-long run", ev(at(22, 10), at(22, 10) + timedelta(days=30)), at(23, 0)),
        ):
            with self.subTest(label):
                self.assertEqual(T.over_at(e), over)


class BuildTests(unittest.TestCase):
    def test_the_build_hands_location_pages_what_is_still_on(self):
        """The guides drop an event an hour after it starts; that list must not feed the location pages."""
        import server
        now = at(22, 14)   # not the real time: at half past midnight "Past" would end at 12 AM, which feeds use for "no end"
        rows = [{"name": n, "venue": "Test Hall", "url": f"https://x.example/{n}", "category": "markets", "date": (now - timedelta(hours=a)).isoformat(),
                 "end": (now + timedelta(hours=b)).isoformat()} for n, a, b in (("Fair", 1.5, 3), ("Past", 2, -.5))]
        venues = [{"venue": "Src", "url": "https://x.example", "events": rows}]
        with patch.object(T, "datetime", clock(now)), patch.object(server, "datetime", clock(now)):
            self.assertEqual([e["name"] for e in server._hub_events(venues)], [])
            self.assertEqual([e["name"] for e in server._hub_events(venues, live=True)], ["Fair"])

    def test_a_build_keeps_what_is_still_on(self):
        self.assertEqual(listed(at(22, 14), ev(at(22, 10), at(22, 20), "markets")), [(22, 10, at(22, 20))])
        self.assertEqual(listed(at(23, 2), ev(at(22, 19), at(23, 5))), [(22, 19, at(23, 5))])
        self.assertEqual(len(listed(at(22, 5), ev(at(22, 0), time_unknown=True))), 1)

    def test_a_build_drops_what_is_over(self):
        self.assertEqual(listed(at(23, 5), ev(at(22, 19), at(23, 5))), [])
        self.assertEqual(listed(at(22, 14), ev(at(22, 10))), [])

    def test_day_and_a_half(self):
        e = ev(at(22, 12), at(24, 0))
        fri, sat = (22, 12, at(23, 0)), (23, 12, at(24, 0))
        self.assertEqual(listed(at(22, 9), e), [fri, sat])     # and no Sunday
        self.assertEqual(listed(at(22, 18), e), [fri, sat])
        self.assertEqual(listed(at(23, 2), e), [sat])
        self.assertEqual(listed(at(23, 18), e), [sat])
        self.assertEqual(listed(at(24, 1), e), [])

    def test_feeds_with_only_an_end_date_keep_the_last_day(self):
        camp = ev(at(20, 9), at(22, 0), "community")   # "three days of gymnastics", the 20th to the 22nd
        for source in ("AllEvents Boston", "AllEvents: Cambridge"):
            with self.subTest(source):
                self.assertEqual(listed(at(20, 8), camp, source=source), [(20, 9, at(21, 0)), (21, 9, at(22, 0)), (22, 9, at(23, 0))])

    def test_last_day_that_ends_before_the_start_hour_has_no_start(self):
        e = ev(at(22, 22), at(23, 18), "community")
        self.assertEqual(listed(at(22, 9), e), [(22, 22, at(23, 0)), (23, 0, at(23, 18))])
        self.assertEqual(listed(at(23, 19), e), [])

    def test_a_longer_run_keeps_its_show_time(self):
        run = ev(at(20, 19), at(22, 15), "theater")
        self.assertEqual([(d, h) for d, h, _ in listed(at(20, 8), run)], [(20, 19), (21, 19), (22, 19)])

    def test_guide_pages_keep_their_own_cutoff(self):
        with patch.object(seo, "datetime", wraps=datetime) as clock:
            clock.now.return_value = at(22, 14)
            self.assertEqual(seo._upcoming([ev(at(22, 10), at(22, 20))]), [])


class PageTests(unittest.TestCase):
    def test_a_weekend_run_keeps_a_card_each_day(self):
        run = [ev(at(d, 12), _multiday_span=(at(22, 0).date(), at(23, 0).date())) for d in (22, 23)]
        self.assertEqual(len(N.page_events({"events": run})), 2)
        self.assertEqual(len(seo._collapse_series(run)), 1)

    def test_rows_say_when_they_are_over(self):
        party, guess = N._event_json(ev(at(22, 19), at(23, 5))), N._event_json(ev(at(22, 19)))
        self.assertEqual((party["x"], party["o"]), (int(at(23, 5).timestamp()),) * 2)
        self.assertNotIn("x", guess)       # a guess isn't printed as the end
        self.assertIn(f' data-over="{int(at(22, 22).timestamp())}"', neighborhood_v2._row(guess))
        self.assertIn(f'data-until="{int(at(23, 5).timestamp())}"', V._row(ev(at(22, 19), at(23, 5))))
        self.assertNotIn("data-until", V._row(ev(at(22, 19))))
        self.assertIn("function markNow", V._VENUE_JS)


if __name__ == "__main__":
    unittest.main()
