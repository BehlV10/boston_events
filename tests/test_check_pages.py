import json
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_pages as c
import scrapers

D26 = date(2026, 12, 26)


def page(title, body="", **data):
    ld = f'<script type="application/ld+json">{json.dumps({"@type": "Event", **data})}</script>' if data else ""
    return f"<html><title>{title}</title>{ld}<h1>{title}</h1><p>{body}</p></html>"


class ClosedTests(unittest.TestCase):
    def shut(self, text, day=D26):
        return bool(c.closed_on(text, day))

    def test_ranges_and_lists(self):
        self.assertTrue(self.shut("Balance Patch will be closed 12/23 until 1/7 for our winter break"))
        self.assertTrue(self.shut("The Museum will be closed December 24th-25th and December 26th-January 1st."))
        self.assertTrue(self.shut("Blackout dates: November 27 - January 24, 2027"))
        self.assertTrue(self.shut("Dec 25 Fri Closed Dec 26 Sat Closed Jan 04 Mon Dance Union"))
        self.assertFalse(self.shut("Dec 25 Fri Closed Dec 26 Sat Dance Union Studio"))

    def test_hours_after_closed_are_open_days(self):
        self.assertFalse(self.shut("Christmas Day: Closed Saturday, December 26: 10 AM - 10PM"))
        self.assertFalse(self.shut("Friday 12/25: Closed | Saturday 12/26 -Sunday 1/3: 10am-10pm"))

    def test_other_things_that_close(self):
        self.assertFalse(self.shut("Registration is closed December 26"))
        self.assertFalse(self.shut("Our box office, including Ticketing Services, will be closed from December 21-January 4"))
        self.assertFalse(self.shut("Weekly closed session with friends December 26"))

    def test_next_class_then_a_skipped_one(self):
        t = "Next class Monday, December 21 No class December 28 Where Room 109"
        self.assertFalse(self.shut(t, date(2026, 12, 21)))
        self.assertTrue(self.shut(t, date(2026, 12, 28)))

    def test_the_date_belongs_to_the_nearest_note(self):
        t = "Dec 22, 2026 No Trivia Dec 24, 2026 Closed for a Holiday Break Dec 29, 2026 No Trivia Connect"
        self.assertEqual([self.shut(t, date(2026, 12, d)) for d in (22, 24, 25, 29)], [True, True, False, True])
        self.assertFalse(self.shut("Dec 23 No class Dec 30 Jan 6", date(2026, 12, 23)))
        self.assertFalse(self.shut("Closed on December 25; Saturday, December 26-Sunday, January 3, 9:00 a.m."))
        self.assertFalse(self.shut("CLOSED 12/31 Friday 1/1/2027 OPEN!! noon-8PM", date(2027, 1, 1)))
        self.assertFalse(self.shut("Earlier Event: December 26 Closed for a Private Event"))


class FetchTests(unittest.TestCase):
    def state(self, code, body):
        class S:
            def get(self, *a, **k):
                return type("R", (), {"status_code": code, "text": body})()
        with mock.patch.object(c.time, "sleep"):
            return c.fetch("https://bar.com/x", S(), "x")[0]

    def test_404_counts_only_when_the_page_says_so(self):
        self.assertEqual(self.state(404, "<title>Page not found</title>"), "dead")
        self.assertEqual(self.state(404, "<title>West Side Comedy Club</title><script>app('not found')</script>"), "unsure")
        self.assertEqual(self.state(403, "x"), "refused")


class ReadPageTests(unittest.TestCase):
    def kind(self, html, **kw):
        r = c.read_page(html, "Jazz Night with Ana Ruiz", D26, **kw)
        return r and r[0]

    def test_called_off(self):
        self.assertEqual(self.kind(page("CANCELED: Jazz Night with Ana Ruiz")), "called off")
        self.assertEqual(self.kind(page("Jazz Night with Ana Ruiz", name="Jazz Night with Ana Ruiz", startDate="2026-12-26T20:00",
                                        eventStatus="https://schema.org/EventCancelled")), "called off")
        self.assertIsNone(self.kind(page("Our calendar", "CANCELED: Poetry Hour, December 26")))

    def test_other_day(self):
        moved = page("Jazz Night with Ana Ruiz", name="Jazz Night with Ana Ruiz", startDate="2027-01-13T20:00")
        self.assertEqual(self.kind(moved), "other day")
        self.assertIsNone(self.kind(moved, many=True))
        self.assertIsNone(self.kind(page("Jazz Night with Ana Ruiz", "Every Saturday", name="Jazz Night with Ana Ruiz", startDate="2026-11-07")))

    def test_utc_and_after_midnight_starts_match(self):
        for start in ("2026-12-27T01:00:00Z", "2026-12-27T01:00", "2026-12-26"):
            self.assertIsNone(self.kind(page("Jazz Night with Ana Ruiz", name="Jazz Night with Ana Ruiz", startDate=start)), start)

    def test_runs_match(self):
        self.assertIsNone(self.kind(page("Jazz Night with Ana Ruiz", "December 1, 2026 to January 9, 2027")))


class ListTests(unittest.TestCase):
    E = {"name": "Trivia", "day": D26, "venue": "Bar", "source": "Bar", "url": "https://bar.com/x"}

    def test_dead_link_is_swapped_on_the_second_day_and_back(self):
        rows, new = c.merge([], [(self.E, "dead link", c.GONE)], set(), date(2026, 12, 25))
        self.assertEqual((len(new), c.dead_links(rows, {})), (1, {}))
        later = {**self.E, "day": date(2027, 1, 2)}
        rows, new = c.merge(rows, [(later, "dead link", c.GONE)], set(), date(2026, 12, 27))
        self.assertEqual((len(rows), new), (1, []))
        self.assertEqual(c.dead_links(rows, {"https://bar.com/x": "http://bar.com/x"}),
                         {"https://bar.com/x": "https://bar.com/", "http://bar.com/x": "https://bar.com/"})
        self.assertIn("front page for now", c.report({"NYC": rows}, date(2026, 12, 27)))
        rows, _ = c.merge(rows, [], {"https://bar.com/x"}, date(2026, 12, 28))
        self.assertEqual(c.dead_links(rows, {}), {})

    def test_follow_up_is_kept(self):
        p = [(self.E, "closed", "closed")]
        rows, _ = c.merge([], p, set(), date(2026, 12, 24))
        rows[0]["Follow-up"] = "Ignore"
        rows, new = c.merge(rows, p, set(), date(2026, 12, 25))
        self.assertEqual((rows[0]["Follow-up"], new), ("Ignore", []))
        self.assertNotIn("Trivia", c.report({"NYC": rows}, date(2026, 12, 25)))

    def test_a_site_that_refuses_is_left_alone(self):
        asked = []

        def get(url, session, agent):
            asked.append(url)
            return "refused", ""
        events = [{**self.E, "url": f"https://bar.com/{i}", "zone": "America/New_York", "many": False} for i in range(5)]
        problems, refused, counts = c.check(events, {}, "x", get=get)
        self.assertEqual((len(asked), problems, len(refused)), (1, [], 5))

    def test_front_page_is_checked_before_a_swap(self):
        ev = [{**self.E, "zone": "America/New_York", "many": False}]
        for front, says in (("ok", c.GONE), ("unsure", "page not found")):
            got = c.check(ev, {}, "x", get=lambda u, s, a: ("dead", "") if u.endswith("/x") else (front, ""))[0]
            self.assertEqual(got[0][2], says)

    def test_build_uses_the_front_page(self):
        self.assertEqual(scrapers.live_link("https://bar.com/x", {"links": {"https://bar.com/x": "https://bar.com/"}}), "https://bar.com/")
        self.assertEqual(scrapers.live_link("https://bar.com/y", {"links": {}}), "https://bar.com/y")

    def test_a_raw_ticket_link_does_not_come_back(self):
        import template
        from datetime import datetime, timedelta, timezone
        when = (datetime.now(timezone.utc) + timedelta(days=3)).replace(hour=1, minute=0, second=0, microsecond=0)
        bad, good = "https://co.uk/e/jazz-night-tickets-1", "https://www.eventbrite.co.uk/e/jazz-night-tickets-1"
        with mock.patch.object(template, "live_link", side_effect=lambda u: good if u == bad else u), \
                mock.patch.object(template, "sanitize_event_url", side_effect=lambda u, fallback=None: u):
            days = template.group_by_date([{"venue": "The Listings", "url": "https://listings.com/", "events": [
                {"name": "Ana Ruiz Quartet", "date": when.isoformat(), "venue": "Blue Room", "address": "10 Main St", "category": "music",
                 "url": bad, "ticket_url": bad}]}])
        text = json.dumps(days, default=str)
        self.assertIn(good, text)
        self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
