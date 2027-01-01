"""Tests for featured_check.py (top-20 featured ticket availability checking) and Alamo seat-map check."""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import featured_check  # noqa: E402


class DetectAvailability(unittest.TestCase):
    def test_jsonld_sold_out_vs_instock(self):
        sold_html = '''
        <html><head><script type="application/ld+json">
        {"@type": "Event", "startDate": "2027-01-01T19:00:00",
         "offers": [{"@type": "Offer", "availability": "https://schema.org/SoldOut"}]}
        </script></head><body><h1>Big Show</h1></body></html>
        '''
        self.assertEqual(featured_check.detect_availability(sold_html, event_date=date(2027, 1, 1)), (True, False))

        open_html = '''
        <html><head><script type="application/ld+json">
        {"@type": "Event", "startDate": "2027-01-01T19:00:00",
         "offers": [
           {"@type": "Offer", "availability": "https://schema.org/SoldOut"},
           {"@type": "Offer", "availability": "https://schema.org/InStock"}
         ]}
        </script></head><body><h1>Big Show</h1></body></html>
        '''
        self.assertEqual(featured_check.detect_availability(open_html, event_date=date(2027, 1, 1)), (False, False))

    def test_multidate_page_only_marks_sold_out_date(self):
        """Boston Baroque pattern: Dec 31 has Buy Tickets, Jan 1 is SOLD OUT."""
        html = """
        <html><body><main>
          <h1>New Year's Celebration Concert</h1>
          <div>Thursday December 31 at 7:30 PM <a href="/buy">Buy Tickets</a></div>
          <div>Friday January 1 at 3:00 PM <strong>SOLD OUT</strong></div>
        </main></body></html>
        """
        self.assertEqual(featured_check.detect_availability(html, event_date=date(2027, 1, 1)), (True, False))
        self.assertEqual(featured_check.detect_availability(html, event_date=date(2026, 12, 31)), (False, False))

    def test_single_date_sold_out_with_waitlist(self):
        html = """
        <html><body><main>
          <h1>Secret Rooftop Jazz</h1>
          <p>This event is sold out. Join the waitlist to be notified if spots open up.</p>
        </main></body></html>
        """
        self.assertEqual(featured_check.detect_availability(html, event_date=date(2027, 1, 1)), (True, True))

    def test_page_with_buy_cta_is_not_marked_sold_out(self):
        html = """
        <html><body><main>
          <h1>Comedy Night</h1>
          <p>VIP tables are sold out, General Admission still available!</p>
          <button>Buy Tickets</button>
        </main></body></html>
        """
        self.assertEqual(featured_check.detect_availability(html, event_date=date(2027, 1, 1)), (False, False))

    def test_embedded_json_sold_out_flag(self):
        html = '<html><body><script>window.__DATA__={"soldOut":true,"name":"Show"};</script></body></html>'
        self.assertEqual(featured_check.detect_availability(html, name="Show"), (True, False))
        self.assertEqual(featured_check.detect_availability(html, name="Another Show"), (False, False))
        tier = '<html><body><script>window.__DATA__={"name":"Show","tiers":[{"name":"VIP","soldOut":true},{"name":"GA"}]};</script></body></html>'
        self.assertEqual(featured_check.detect_availability(tier, name="Show"), (False, False))

    def _page(self, body, **kw):
        html = f"<html><body><main><p>About this lovely long-running production at the theater.</p>{body}</main></body></html>"
        return featured_check.detect_availability(html, event_date=date(2026, 12, 31), **kw)[0]

    def test_still_on_sale(self):
        for body in (
            "<div>December 31 7:30 PM <a>Tickets</a></div><div>January 1 SOLD OUT</div>",
            "<div>Dec 31 <a>Book now</a></div><div>Jan 1 SOLD OUT</div>",
            "<div>December 31 7:30 PM</div><div>January 1 SOLD OUT</div>",      # the next date's words aren't this one's
            "<div>December 30 SOLD OUT</div><div>December 31 <a>Tickets</a></div>",
            "<div>Jan 20 Big Band SOLD OUT</div><div>Jan 22 Trio</div>",         # a calendar without this date
            "<p>December 31</p><p>Early bird sold out. <a>RSVP</a></p>",
            "<p>December 31. VIP tables are sold out.</p>",
            "<p>December 31 10:30am. Showtimes: Available for online purchase, Sold out/unavailable</p>",
            "<p>December 31, after three sold out shows in Chicago</p>",
            "<p>December 31 7:00 PM SOLD OUT 9:30 PM <a>Tickets</a></p>",
        ):
            self.assertFalse(self._page(body), body)

    def test_sold_out(self):
        for body in (
            "<div>December 30 <a>Tickets</a></div><div>December 31 <a>Sold out</a></div><div>January 1 <a>Tickets</a></div>",
            "<h2>SOLD OUT</h2><p>December 31 at 8 PM</p>",
            "<p>Thursday 12/31 at 8 PM. Sorry, no tickets left.</p>",
        ):
            self.assertTrue(self._page(body), body)
        self.assertFalse(self._page("<p>December 31 SOLD OUT</p>", several=True))
        may = "<html><body><main><p>About this lovely long-running production.</p><p>May 3 at 8 PM SOLD OUT</p></main></body></html>"
        self.assertTrue(featured_check.detect_availability(may, event_date=date(2027, 5, 3))[0])

    def test_empty_or_short_html_fails_open(self):
        self.assertEqual(featured_check.detect_availability(""), (False, False))
        self.assertEqual(featured_check.detect_availability("Access Denied"), (False, False))


class CheckPipeline(unittest.TestCase):
    def test_marks_sold_out_in_top_20_and_caches(self):
        from scrapers import EASTERN

        tomorrow = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
        results = [{
            "venue": "Sanders Theatre",
            "url": "https://baroque.boston/",
            "events": [
                {
                    "name": "New Year's Celebration Concert",
                    "date": tomorrow.isoformat(),
                    "url": "https://baroque.boston/new-years-celebration",
                    "venue": "Sanders Theatre",
                    "category": "theater",
                    "price": "$25",
                    "image": "https://baroque.boston/img.jpg",
                },
                {
                    "name": "Open Jazz Night",
                    "date": tomorrow.isoformat(),
                    "url": "https://lilypadinman.com/open-jazz",
                    "venue": "The Lilypad",
                    "category": "music",
                    "price": "$15",
                    "image": "https://lilypadinman.com/img.jpg",
                },
            ],
        }]
        pages = {
            "https://baroque.boston/new-years-celebration": (
                f"<html><body><main><h1>New Year's Celebration Concert</h1>"
                f"<p>{tomorrow.strftime('%B')} {tomorrow.day} at 8:00 PM SOLD OUT</p></main></body></html>"
            ),
            "https://lilypadinman.com/open-jazz": (
                "<html><body><main><h1>Open Jazz Night</h1><p>$15 at the door</p><a href='#'>Buy Tickets</a></main></body></html>"
            ),
        }
        calls = []

        def fake_fetch(u):
            calls.append(u)
            return pages.get(u, "")

        with tempfile.TemporaryDirectory() as td:
            cpath = os.path.join(td, "cache.json")
            with mock.patch("picks._eligible", return_value=True):
                summary = featured_check.check(results, days=2, top=20, cache_path=cpath, fetcher=fake_fetch)
            self.assertEqual(summary["sold_out"], 1)
            self.assertTrue(results[0]["events"][0].get("sold_out"))
            self.assertFalse(results[0]["events"][1].get("sold_out"))
            self.assertEqual(len(calls), 2)

            # Second run should use cache and not re-fetch
            calls.clear()
            results[0]["events"][0].pop("sold_out", None)
            with mock.patch("picks._eligible", return_value=True):
                summary2 = featured_check.check(results, days=2, top=20, cache_path=cpath, fetcher=fake_fetch)
            self.assertEqual(calls, [])
            self.assertTrue(results[0]["events"][0].get("sold_out"))
            self.assertEqual(summary2["sold_out"], 1)

    def test_two_showtimes_on_one_page_and_no_time_left(self):
        from scrapers import EASTERN

        day = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
        show = {"name": "Late Show", "url": "https://club.test/late", "venue": "The Club", "category": "comedy", "price": "$20"}

        def run(hours, **kw):
            results = [{"venue": "The Club", "url": "https://club.test/", "events": [{**show, "date": day.replace(hour=h).isoformat()} for h in hours]}]
            fetched = []
            page = f"<html><body><main><h1>Late Show at The Club</h1><p>{day:%B} {day.day} 7:00 PM SOLD OUT</p></main></body></html>"
            with tempfile.TemporaryDirectory() as td, mock.patch("picks._eligible", return_value=True):
                featured_check.check(results, days=2, cache_path=os.path.join(td, "c.json"), fetcher=lambda u: fetched.append(u) or page, **kw)
            return fetched, [bool(e.get("sold_out")) for e in results[0]["events"]]
        self.assertEqual(run([19]), (["https://club.test/late"], [True]))
        self.assertEqual(run([19, 21])[1], [False, False])   # the page doesn't say which one
        self.assertEqual(run([19], budget=0), ([], [False]))


if __name__ == "__main__":
    unittest.main()
