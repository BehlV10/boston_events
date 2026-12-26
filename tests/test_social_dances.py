"""Contra, English country and swing dances (social_dances.py), and the checks that catch a misread listing."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import listing_checks  # noqa: E402
import scrapers as S  # noqa: E402
import social_dances as D  # noqa: E402
import snapshot_dances  # noqa: E402
import source_alerts  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

NOW = datetime(2026, 12, 24, 12, tzinfo=ZoneInfo("America/New_York"))


def post(month_day, year, title, body, slug="x"):
    return (f'<div class="entry"><div class="date"><span class="month">{month_day}</span><span class="day">{year}</span></div>'
            f'<h3 class="etitle"><a href="/{slug}/">{title}</a></h3><div class="ebody">{body}</div></div>')


class SwingCentral(unittest.TestCase):
    def read(self, *posts):
        return D.parse_swing_central("".join(posts), "https://www.bostonswingcentral.org/", now=NOW)

    def test_a_dance(self):
        [e] = self.read(post("Jan, 1", "2027", "New Year DJ Jam", "<p>Epic Ballroom, 26 New St</p><p>8:00pm Beginner lesson</p><p>$11 advance, $13 at the door</p>"))
        self.assertEqual((e["name"], e["date"], e["venue"]), ("New Year DJ Jam (Swing Dance)", "2027-01-02T01:00:00+00:00", "Epic Ballroom"))
        self.assertEqual(e["price"], "$11–$13")
        self.assertEqual(e["url"], "https://www.bostonswingcentral.org/")   # the post's own link is a 404
        [e] = self.read(post("Jan, 1", "2027", "New Year DJ Jam", '<p>Epic Ballroom, 8:00pm</p><a href="https://bostonswingcentral.wufoo.com/forms/jam/">TICKETS</a>'))
        self.assertEqual(e["url"], "https://bostonswingcentral.wufoo.com/forms/jam/")

    def test_a_friday_off_is_not_listed(self):
        self.assertEqual(self.read(post("Dec, 25", "2026", "NO SOCIAL 12/25", "<p>Epic Ballroom is closed. Happy Holidays!</p>")), [])

    def test_a_reused_post_gives_no_old_price(self):
        [e] = self.read(post("Dec, 31", "2026", "New Year’s Eve Dance at Epic Ballroom", "<p>December 31, 2016</p><p>Doors open 7:30pm</p><p>$35 at the door</p>"))
        self.assertEqual(e["date"], "2027-01-01T00:30:00+00:00")
        self.assertIsNone(e["price"])

    def test_a_new_layout_raises(self):
        with self.assertRaises(ValueError):
            self.read("<main><article>Friday dance</article></main>")


def em(title, date, time, place):
    return (f'<div class="em-event em-item"><h2><a href="/e/1/">{title}</a></h2><div class="em-event-date">{date}</div>'
            f'<div class="em-event-time">{time}</div><div class="em-event-location">{place}</div></div>')


class Neffa(unittest.TestCase):
    def read(self, *cards):
        return D.parse_neffa("".join(cards), "https://www.neffa.org/events/", "$10–$15 sliding scale", now=NOW)

    def test_thursday_contra(self):
        [e] = self.read(em("Thursday Contra: Tommy Linden and Kingfisher", "January 7, 2027", "7:30 pm - 10:00 pm", "Concord Scout House"))
        self.assertEqual((e["date"], e["address"], e["price"], e["category"]),
                         ("2027-01-08T00:30:00+00:00", "74 Walden St, Concord, MA 01742", "$10–$15 sliding scale", "dance"))

    def test_weekends_without_hours_and_past_dances_are_left_out(self):
        self.assertEqual(self.read(em("Ralph Page Dance Legacy Weekend", "January 8, 2027 - January 9, 2027", "12:00 am", "Wesley United Methodist Church"),
                                   em("Thursday Contra: Old", "December 3, 2026", "7:30 pm - 10:00 pm", "Concord Scout House")), [])

    def test_price_and_layout(self):
        self.assertEqual(D.neffa_price("<p>Admission: $10-15 sliding scale</p>"), "$10–$15 sliding scale")
        with self.assertRaises(ValueError):
            self.read("<p>Events</p>")


class CdsBoston(unittest.TestCase):
    def test_finish(self):
        e = {"name": "Holiday Gala with David Millstone", "price": None}
        D.finish_cds(e, {"venue": {"address": "74 Walden Street", "city": "Concord"},
                         "description": "<p>Admission: $15 for members, $20 for non-members</p>"})
        self.assertEqual((e["name"], e["address"], e["price"]),
                         ("Holiday Gala with David Millstone (English country dance)", "74 Walden Street, Concord, MA", "$15–$20"))
        self.assertEqual(S.infer_category(e["name"], "Concord Scout House", "dance"), "dance")

    def test_prices(self):
        self.assertEqual(D.cds_price("Admission: $10 (sliding scale $5-15)"), "$10 (sliding scale $5–$15)")
        self.assertIsNone(D.cds_price("Callers this month: Barbara Finney"))

    def test_an_empty_answer_raises(self):
        with mock.patch.object(S, "scrape_tribe_rest_paged", lambda *a, **k: []), self.assertRaises(ValueError):
            D.fetch_cds_boston("ua")


class SavedCopy(unittest.TestCase):
    AT = datetime(2026, 12, 24, 17, tzinfo=timezone.utc)
    DANCE = {"name": "Contra", "date": "2027-01-08T00:30:00+00:00"}

    def read(self, data, days=0):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as fh:
            json.dump(data, fh)
            fh.flush()
            return D.scrape_saved_dances("u", "ua", source="neffa", path=fh.name, now=self.AT + timedelta(days=days))

    def test_reads_until_stale(self):
        data = {"neffa": {"fetched_at": self.AT.isoformat(), "events": [self.DANCE, {"name": "Past", "date": "2026-12-20T00:30:00+00:00"}]}}
        self.assertEqual(self.read(data), [self.DANCE])
        with self.assertRaises(RuntimeError):
            self.read(data, days=9)
        with self.assertRaises(RuntimeError):
            self.read({})

    def test_a_failed_source_keeps_its_list_and_date(self):
        def fail(ua):
            raise ValueError("no events on its list")
        old = {"neffa": {"fetched_at": self.AT.isoformat(), "events": [self.DANCE]}}
        new, write = snapshot_dances.update(old, self.AT + timedelta(days=1), "ua", {"neffa": fail})
        self.assertTrue(write)
        self.assertEqual((new["neffa"]["events"], new["neffa"]["fetched_at"]), ([self.DANCE], self.AT.isoformat()))
        self.assertIn("no events", new["neffa"]["error"])
        self.assertFalse(snapshot_dances.update(old, self.AT + timedelta(days=1), "ua", {"neffa": lambda ua: [self.DANCE]})[1])

    def test_the_committed_copy_covers_every_source(self):
        self.assertEqual(set(D.load_snapshot()), set(D.FETCHERS))


class Listed(unittest.TestCase):
    def test_sources_and_pins(self):
        names = {v["name"] for v in S.VENUES}
        for source in ("Country Dance Society (CDS Boston)", "NEFFA Thursday Contra", "Boston Swing Central"):
            self.assertIn(source, names)
            self.assertIn(source, source_alerts.WATCHED)
        for venue in ("Epic Ballroom", "Concord Scout House", "Park Avenue Congregational Church", "Harvard-Epworth United Methodist Church"):
            self.assertIsNotNone(resolve_event_geo({"name": "Dance", "venue": venue}), venue)


class MisreadListings(unittest.TestCase):
    SOURCE = {"name": "Some Guide", "url": "https://g.example/", "default_category": "dance"}

    def test_schedule_lines_and_called_off_events_are_dropped(self):
        rows = [{"name": n, "date": "2099-01-05T00:00:00+00:00", "venue": "Hall", "url": "https://g.example/", "description": d} for n, d in (
            ("doors at 7pm / ends at 1am", ""), ("Winter Recital", "THIS EVENT HAS BEEN POSTPONED. A new date will be announced."), ("Swing Night", "Live band."))]
        self.assertEqual([e["name"] for e in S._normalize_and_filter_events(rows, self.SOURCE)], ["Swing Night"])

    def test_real_titles_stay(self):
        for title in ("The Doors Tribute", "21 Savage", "7 Minutes in Heaven", "Ticket to Ride", "Doors Open Boston"):
            self.assertFalse(listing_checks.broken_title(title), title)
        self.assertFalse(listing_checks.called_off("A play about the night the show was cancelled."))

    def test_one_issue_until_fixed(self):
        venues = [{"venue": "Guide", "events": [{"name": "Lindy Night", "price": "Free", "description": "$30 general admission", "url": "u", "date": "2027-01-01"}]}]
        [(action, _, label, body)] = source_alerts.plan_listings(venues, {})
        self.assertEqual((action, label), ("open", "listing-check"))
        self.assertIn("Lindy Night", body)
        self.assertEqual(source_alerts.plan_listings(venues, {"listing-check": 3}), [])
        self.assertEqual(source_alerts.plan_listings([], {"listing-check": 3})[0][0], "close")


if __name__ == "__main__":
    unittest.main()
