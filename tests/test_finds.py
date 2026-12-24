"""Things you wouldn't have found: the homepage block of odd, small and free events (finds.py)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import finds
import picks

NOW = datetime(2026, 11, 3, 15, 0, tzinfo=picks.EASTERN)   # a Tuesday


def ev(name, venue, hour=20, day=0, **kw):
    t = NOW.replace(hour=hour) + timedelta(days=day)
    return {"name": name, "venue": venue, "_source_venue": venue, "_time": t, "url": "https://x.test/a",
            "category": "community", "_rank": 60, **kw}


def chosen(events, **kw):
    days = {}
    for e in events:
        days.setdefault(e["_time"].date(), []).append(e)
    with mock.patch.object(picks, "_eligible", lambda e: True):
        return [(e["name"], why) for e, why in finds.choose(sorted(days.items()), NOW, **kw)]


ODD = [ev("Circuit Hacking Night", "Makerspace", 18, price="Free"), ev("Supermoon Hike", "The Woods", 19, price="$5"),
       ev("Puppet Opera", "Tiny Theater", 20, price="$12")]


class Choosing(unittest.TestCase):
    def test_says_what_is_odd_about_each_one(self):
        got = dict(chosen(ODD))
        self.assertEqual(got["Circuit Hacking Night"], "Hands-on hacking, free, one time only")
        self.assertEqual(got["Puppet Opera"], "Puppets, $12, one time only")

    def test_leaves_out_what_everyone_knows(self):
        known = [ev("Celtics vs. Knicks", "TD Garden", category="sports"), ev("The Nutcracker", "Opera House"),
                 ev("Elf (Movie Party)", "Alamo Drafthouse"), ev("Puppet Spectacular", "Barclays Center"),
                 ev("Jazz Quartet", "Small Club", category="music"), ev("Magic Show", "Side Room", price="$95")]
        self.assertEqual({n for n, _ in chosen(ODD + known)}, {e["name"] for e in ODD})

    def test_the_slutcracker_is_not_the_nutcracker(self):
        self.assertIn("The Slutcracker", {n for n, _ in chosen(ODD + [ev("The Slutcracker", "Somerville Theatre")])})

    def test_nothing_rather_than_padding(self):
        self.assertEqual(chosen(ODD[:2]), [])

    def test_one_of_a_kind_and_one_per_venue(self):
        more = [ev("Puppet Slam", "Other Room"), ev("Seance Night", "Makerspace")]
        got = [n for n, _ in chosen(ODD + more)]
        self.assertEqual(sum("Puppet" in n for n in got), 1)
        self.assertEqual(len({"Circuit Hacking Night", "Seance Night"} & set(got)), 1)

    def test_one_venue_under_two_names(self):
        got = {n for n, _ in chosen(ODD + [ev("Seance Night", "The Tiny Cupboard (Brooklyn, NY)"),
                                           ev("Clothing Swap", "The Tiny Cupboard Comedy Club & Game Bar")])}
        self.assertEqual(len({"Seance Night", "Clothing Swap"} & got), 1)

    def test_rarer_kinds_go_ahead_of_nightly_ones(self):
        got = [n for n, _ in chosen(ODD + [ev("Roast Battle", "Comedy Bar", price="Free")], limit=3)]
        self.assertNotIn("Roast Battle", got)

    def test_one_time_only_is_not_said_of_repeats_or_clubs(self):
        got = dict(chosen(ODD + [ev("*Circuit Hacking Night!", "Maker's Space", 18, day=7),
                                 ev("Fermentation Club", "Brewery")]))
        self.assertNotIn("one time", got.get("Circuit Hacking Night") or got.get("*Circuit Hacking Night!"))
        self.assertNotIn("one time", got["Fermentation Club"])

    def test_past_and_far_off_events_stay_out(self):
        got = {n for n, _ in chosen(ODD + [ev("Seance Brunch", "A", 9), ev("Magic Show", "B", day=9)])}
        self.assertEqual(got, {e["name"] for e in ODD})


class Block(unittest.TestCase):
    def setUp(self):   # the block is off on the page; this is about what it says when on
        p = mock.patch.object(finds, "ON", True)
        p.start()
        self.addCleanup(p.stop)

    def test_links_to_the_event_page_and_has_no_email_box(self):
        with mock.patch.object(picks, "_eligible", lambda e: True):
            html = finds.home_html([(NOW.date(), ODD)], NOW, slug_of=lambda e: "puppet-opera" if "Puppet" in e["name"] else None)
        self.assertIn('href="e/puppet-opera/"', html)
        self.assertIn("Tonight, 6 PM", html)
        self.assertNotIn("newsletter", html)

    def test_empty_when_there_is_too_little(self):
        self.assertEqual(finds.home_html([], NOW), "")


if __name__ == "__main__":
    unittest.main()
