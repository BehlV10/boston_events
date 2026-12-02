"""Tests for Ticketmaster on-sale/presale extraction and the Going On Sale Soon strip."""
import datetime as _dt
import unittest

import comedy_hub as ch
import scrapers
import template


class OnSaleExtractionTests(unittest.TestCase):
    def test_tm_sales_info_extracts_future_onsale_and_presales(self):
        now = _dt.datetime(2026, 12, 2, 18, 0, tzinfo=_dt.timezone.utc)
        ev = {
            "sales": {
                "public": {"startDateTime": "2026-12-04T15:00:00Z", "startTBD": False},
                "presales": [
                    {"name": "Artist Presale", "startDateTime": "2026-12-03T15:00:00Z", "endDateTime": "2026-12-04T14:00:00Z"},
                    {"name": "Venue Presale", "startDateTime": "2026-12-03T17:00:00Z", "endDateTime": "2026-12-04T14:00:00Z"},
                ],
            }
        }
        info = scrapers._tm_sales_info(ev, now=now)
        self.assertEqual(info["onsale"], "2026-12-04T15:00:00Z")
        self.assertEqual(info["presale"], "2026-12-03T15:00:00Z")
        self.assertEqual(info["presale_count"], 2)

    def test_tm_sales_info_skips_old_or_tbd_onsale(self):
        now = _dt.datetime(2026, 12, 2, 18, 0, tzinfo=_dt.timezone.utc)
        old = {"sales": {"public": {"startDateTime": "2026-10-01T15:00:00Z"}}}
        tbd = {"sales": {"public": {"startDateTime": "2026-12-04T15:00:00Z", "startTBD": True}}}
        self.assertEqual(scrapers._tm_sales_info(old, now=now), {})
        self.assertEqual(scrapers._tm_sales_info(tbd, now=now), {})

    def test_aeg_sales_info_extracts_axs_onsale_and_presale(self):
        now = _dt.datetime(2026, 12, 2, 18, 0, tzinfo=_dt.timezone.utc)
        ev = {
            "onsaleDateTimeUTC": "2026-12-04T15:00:00",
            "presaleDateTimeUTC": "2026-12-03T15:00:00",
            "presaleEndDateTimeUTC": "2026-12-04T14:00:00",
        }
        info = scrapers._aeg_sales_info(ev, now=now)
        self.assertEqual(info["onsale"], "2026-12-04T15:00:00Z")
        self.assertEqual(info["presale"], "2026-12-03T15:00:00Z")
        self.assertEqual(info["presale_count"], 1)


class OnSaleStripRenderingTests(unittest.TestCase):
    def test_comedy_hub_renders_compact_onsale_strip_with_reminder(self):
        now_u = _dt.datetime.now(_dt.timezone.utc)
        onsale_iso = (now_u + _dt.timedelta(days=2)).replace(hour=15, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        presale_iso = (now_u - _dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        show_dt = _dt.datetime.now(scrapers.EASTERN) + _dt.timedelta(days=45)
        events = [
            {
                "name": "Adam Ray and Andrew Santino: STEPDADS",
                "venue": "MGM Music Hall at Fenway",
                "date": show_dt.isoformat(),
                "_time": show_dt,
                "category": "comedy",
                "url": "https://www.ticketmaster.com/event/123",
                "onsale": onsale_iso,
                "presale": presale_iso,
                "presale_count": 6,
            },
            {
                "name": "Adam Ray and Andrew Santino: STEPDADS",
                "venue": "MGM Music Hall at Fenway",
                "date": (show_dt + _dt.timedelta(hours=3)).isoformat(),
                "_time": show_dt + _dt.timedelta(hours=3),
                "category": "comedy",
                "url": "https://www.ticketmaster.com/event/124",
                "onsale": onsale_iso,
                "presale": presale_iso,
                "presale_count": 6,
            },
        ]
        html = template.render_hub_page("comedy", events)
        self.assertIn("Going On Sale Soon (1)", html)  # deduped to 1 card
        self.assertIn("Presale live", html)
        self.assertIn("calendar.google.com/calendar/render", html)
        self.assertIn("+ Remind me", html)

    def test_strip_omitted_when_no_upcoming_onsale(self):
        show_dt = _dt.datetime.now(scrapers.EASTERN) + _dt.timedelta(days=5)
        events = [{
            "name": "Regular Standup",
            "venue": "The Wilbur",
            "date": show_dt.isoformat(),
            "_time": show_dt,
            "category": "comedy",
            "url": "https://example.com/1",
        }]
        html = template.render_hub_page("comedy", events)
        self.assertNotIn('<div class="ch-onsale-wrap">', html)

    def test_onsale_event_beyond_card_limit_still_appears(self):
        now_u = _dt.datetime.now(_dt.timezone.utc)
        onsale_iso = (now_u + _dt.timedelta(days=2)).replace(hour=15, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        base_dt = _dt.datetime.now(scrapers.EASTERN) + _dt.timedelta(days=1)
        filler = [{
            "name": f"Club Show {i}",
            "venue": "The Comedy Studio",
            "date": (base_dt + _dt.timedelta(hours=i)).isoformat(),
            "_time": base_dt + _dt.timedelta(hours=i),
            "category": "comedy",
            "url": f"https://example.com/{i}",
        } for i in range(70)]
        far_dt = base_dt + _dt.timedelta(days=120)
        filler.append({
            "name": "NOEL MILLER: LIVE",
            "venue": "The Wilbur",
            "date": far_dt.isoformat(),
            "_time": far_dt,
            "category": "comedy",
            "url": "https://www.ticketmaster.com/event/999",
            "onsale": onsale_iso,
            "presale_count": 4,
        })
        html = template.render_hub_page("comedy", filler)
        self.assertIn("Going On Sale Soon (1)", html)
        self.assertIn("NOEL MILLER: LIVE", html)


if __name__ == "__main__":
    unittest.main()
