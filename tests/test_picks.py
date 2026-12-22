"""/picks/ (picks.py): a few of tonight's and the weekend's best listings, spread across venues,
shows and categories, with nothing sold out and no classes. Boston copy of nyc_events' test."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import picks  # noqa: E402
from template import EASTERN  # noqa: E402

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=EASTERN)   # a Tuesday


def ev(name, venue, hour, rank=80, cat="music", day=0, **kw):
    t = (NOW + timedelta(days=day)).replace(hour=hour % 24, minute=0)
    if hour >= 24:
        t += timedelta(days=1)
    return {"name": name, "venue": venue, "_source_venue": venue, "url": f"https://x.example/{abs(hash(name))}",
            "_time": t, "_rank": rank, "category": cat, **kw}


def dated_of(events):
    days = {}
    for e in events:
        days.setdefault(e["_time"].date(), []).append(e)
    return sorted(days.items())


class Tonight(unittest.TestCase):
    def test_evening_only_best_first_one_per_venue_and_show(self):
        events = [
            ev("Morning Yoga", "Paradise Rock Club", 9, rank=99),
            ev("Big Show", "Paradise Rock Club", 20, rank=95),
            ev("Second Set", "Paradise Rock Club", 22, rank=94),           # same venue: left out
            ev("Big Show", "The Sinclair", 21, rank=93),              # same show: left out
            ev("Late DJ", "Royale", 25, rank=90, cat="clubbing"),   # 1 AM counts as tonight
            ev("Weak Pick", "Lizard Lounge", 19, rank=20),                 # below the bar
            ev("Tomorrow Night", "Brighton Music Hall", 20, rank=99, day=1),
        ]
        names = [e["name"] for e in picks.tonight(dated_of(events), NOW)]
        self.assertEqual(names, ["Big Show", "Late DJ"])

    def test_sold_out_classes_and_far_away_events_are_left_out(self):
        events = [
            ev("Sold Out Gig", "Paradise Rock Club", 20, price="$30", sold_out=True),
            ev("Salsa Class", "Dance Union", 19, cat="dance class"),
            ev("Showtimes", "Brattle Theatre", 19, cat="film", film_only=True),
            ev("Good One", "Club Passim", 21),
        ]
        self.assertEqual([e["name"] for e in picks.tonight(dated_of(events), NOW)], ["Good One"])

    def test_a_category_cant_fill_the_list(self):
        events = [ev(f"Comedy {i}", f"Club {i}", 20, rank=99 - i, cat="comedy") for i in range(6)]
        events.append(ev("Jazz Trio", "Wally's Cafe", 21, rank=60))
        got = picks.tonight(dated_of(events), NOW)
        self.assertEqual(sum(e["category"] == "comedy" for e in got), picks.MAX_PER_CATEGORY)
        self.assertIn("Jazz Trio", [e["name"] for e in got])


class Weekend(unittest.TestCase):
    def test_friday_to_sunday_shared_across_days(self):
        events = [ev(f"Fri {i}", f"Fri Venue {i}", 20, rank=99, cat=f"c{i}", day=3) for i in range(8)]
        events += [ev("Sat One", "Sat Venue", 20, rank=70, day=4), ev("Sun One", "Sun Venue", 14, rank=70, day=5),
                   ev("Mon One", "Mon Venue", 20, rank=99, day=6)]
        got = picks.weekend(dated_of(events), NOW)
        days = [e["_time"].strftime("%a") for e in got]
        self.assertEqual(days.count("Fri"), picks.WEEKEND_PER_DAY)
        self.assertIn("Sat", days)
        self.assertIn("Sun", days)
        self.assertNotIn("Mon", days)

    def test_weekend_dates_once_it_has_started(self):
        sat = NOW.date() + timedelta(days=4)
        self.assertEqual(picks.weekend_dates(sat), [sat, sat + timedelta(days=1)])
        self.assertEqual(len(picks.weekend_dates(NOW.date())), 3)


class Page(unittest.TestCase):
    def test_page_lists_picks_links_event_pages_and_hides_past_cards(self):
        a = ev("Big Show", "Paradise Rock Club", 20, _page_slug="big-show-bowery-abc123")
        b = ev("Sat Party", "Royale", 22, day=4, cat="clubbing")
        html = picks.render_page(dated_of([a, b]), site_url="https://www.wickedbostonevents.com", now=NOW)
        self.assertIn("Big Show", html)
        self.assertIn('href="../e/big-show-bowery-abc123/"', html)
        self.assertIn(f'href="{b["url"]}" target="_blank"', html)
        self.assertIn('id="weekend"', html)
        self.assertIn('data-epoch="', html)
        self.assertIn("newsletter/", html)
        self.assertIn('<link rel="canonical" href="https://www.wickedbostonevents.com/picks/"', html)

    def test_flat_event_lists_work_too(self):
        got = picks.tonight([ev("Big Show", "Paradise Rock Club", 20)], NOW)
        self.assertEqual([e["name"] for e in got], ["Big Show"])

    def test_homepage_block_has_tonight_and_the_email_strip(self):
        self.assertTrue(picks.HOME_PICKS)
        events = [ev("Big Show", "Paradise Rock Club", 20), ev("Sat Party", "Royale", 22, day=4)]
        html = picks.home_html(dated_of(events), NOW, slug_of=lambda e: "big-show-abc" if e["name"] == "Big Show" else None)
        self.assertIn("Tonight&#x27;s picks", html)
        self.assertIn('href="e/big-show-abc/"', html)
        self.assertNotIn("Sat Party", html)          # the weekend joins from Thursday
        self.assertIn('href="newsletter/"', html)
        self.assertIn("Sat Party", picks.home_html(dated_of(events), NOW + timedelta(days=2)))

if __name__ == "__main__":
    unittest.main()
