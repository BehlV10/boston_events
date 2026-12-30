"""Convention sites (MICE, PAX East, Boskone...): dates and daily hours read from each site, one card
per day with its own hours, labelled "thru Sun" / "Final day", kept on the page until it closes."""
import functools
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

import scrapers
import template
from scrapers import EASTERN, parse_convention_text


class ParseConventionText(unittest.TestCase):
    TODAY = date(2026, 12, 4)

    def test_mice_dates_and_hours(self):
        text = ("When December 5 - 6, 2026 Where Fuller Building at Boston University "
                "Hours Saturday 11am - 6pm | Sunday 11am - 5pm")
        first, last, hours = parse_convention_text(text, today=self.TODAY)
        self.assertEqual((first, last), (date(2026, 12, 5), date(2026, 12, 6)))
        self.assertEqual(hours[5], (11 * 60, 18 * 60))
        self.assertEqual(hours[6], (11 * 60, 17 * 60))

    def test_weekday_range_hours(self):
        text = "Date/Time February 10-14, 2027 Wednesday-Friday: 12pm-8pm Saturday: 10am-8pm Sunday: 10am-6pm"
        first, last, hours = parse_convention_text(text, today=self.TODAY)
        self.assertEqual((first, last), (date(2027, 2, 10), date(2027, 2, 14)))
        self.assertEqual(hours[2], (12 * 60, 20 * 60))  # Wednesday
        self.assertEqual(hours[4], (12 * 60, 20 * 60))  # Friday
        self.assertEqual(hours[6], (10 * 60, 18 * 60))

    def test_spaced_upper_case_hours(self):
        text = "DECEMBER 3 - 5, 2027 Show Hours: Friday 4 PM – 9 PM^ Saturday 10 AM – 7 PM Sunday 10 AM – 5 PM"
        first, last, hours = parse_convention_text(text, today=self.TODAY)
        self.assertEqual(first, date(2027, 12, 3))
        self.assertEqual(hours[4], (16 * 60, 21 * 60))

    def test_skips_past_edition_and_single_dates(self):
        text = "PAX West Sep 3, 2027 Seattle Last year: August 7 - 9, 2026. Next: Apr 22 - 25, 2027"
        first, last, hours = parse_convention_text(text, today=self.TODAY)
        self.assertEqual((first, last), (date(2027, 4, 22), date(2027, 4, 25)))
        self.assertEqual(hours, {})

    def test_no_dates(self):
        self.assertIsNone(parse_convention_text("See you next year!", today=self.TODAY))


class ScrapeConventionSite(unittest.TestCase):
    def _scrape(self, text):
        page = mock.Mock()
        page.get_text.return_value = text
        with mock.patch.object(scrapers, "fetch_soup", return_value=page):
            return scrapers.scrape_convention_site("https://www.micexpo.org/", "ua")

    def test_one_card_per_day_with_its_hours(self):
        evs = self._scrape("When December 5 - 6, 2099 admission is free. Saturday 11am - 6pm Sunday 11am - 5pm")
        self.assertEqual(len(evs), 2)
        sat, sun = evs
        self.assertTrue(sat["date"].startswith("2099-12-05T11:00"))
        self.assertTrue(sat["end"].startswith("2099-12-05T18:00"))
        self.assertTrue(sun["end"].startswith("2099-12-06T17:00"))
        self.assertEqual(sat["price"], "Free")
        self.assertEqual((sat["run_start"], sat["run_end"]), ("2099-12-05", "2099-12-06"))

    def test_date_only_without_hours(self):
        evs = self._scrape("February 12-14, 2099")
        self.assertEqual([e["date"] for e in evs], ["2099-02-12", "2099-02-13", "2099-02-14"])
        self.assertIsNone(evs[0]["price"])

    def test_every_site_is_registered(self):
        urls = {v["url"] for v in scrapers.VENUES if v.get("scraper") is scrapers.scrape_convention_site}
        self.assertEqual(urls, set(scrapers.CONVENTION_SITES))


class RunCards(unittest.TestCase):
    def _day_cards(self, evs):
        dated, _tba, _ongoing = template.group_by_date([{"venue": "MICE", "url": "", "events": evs}])
        return {d: es for d, es in dated}

    def _mice(self, days_ahead=1):
        d1 = datetime.now(EASTERN).date() + timedelta(days=days_ahead)
        d2 = d1 + timedelta(days=1)
        at = lambda d, hour: datetime(d.year, d.month, d.day, hour, tzinfo=EASTERN).isoformat()   # -05:00 or, in summer, -04:00
        mk = lambda d, close: {
            "name": "MICE: Massachusetts Independent Comics Expo", "venue": "808 Gallery at Boston University",
            "date": at(d, 11), "end": at(d, close),
            "run_start": d1.isoformat(), "run_end": d2.isoformat(), "category": "family"}
        return d1, d2, [mk(d1, 18), mk(d2, 17)]

    def test_each_day_has_its_own_hours_and_label(self):
        d1, d2, evs = self._mice()
        cards = self._day_cards(evs)
        self.assertEqual(len(cards[d1]), 1)
        self.assertEqual(len(cards[d2]), 1)
        self.assertEqual(template.format_when(cards[d1][0]), f"11:00 AM–6:00 PM · thru {d2.strftime('%a %b %-d')}")
        self.assertEqual(template.format_when(cards[d2][0]), "11:00 AM–5:00 PM · Final day")

    def test_date_only_run_days(self):
        d1 = datetime.now(EASTERN).date() + timedelta(days=3)
        d3 = d1 + timedelta(days=2)
        evs = [{"name": "Boskone", "venue": "Westin Boston Seaport District", "date": (d1 + timedelta(days=i)).isoformat(),
                "run_start": d1.isoformat(), "run_end": d3.isoformat()} for i in range(3)]
        cards = self._day_cards(evs)
        self.assertEqual(template.format_when(cards[d1][0]), f"Hours TBA · thru {d3.strftime('%a %b %-d')}")
        self.assertEqual(template.format_when(cards[d3][0]), "Hours TBA · Final day")

    def test_card_stays_until_closing_time(self):
        d1, _d2, evs = self._mice()
        html = template.render_page([{"venue": "MICE", "url": "", "events": evs}])
        close = datetime(d1.year, d1.month, d1.day, 18, tzinfo=EASTERN)
        self.assertIn(f'data-end-epoch="{int(close.timestamp())}"', html)

    def test_date_only_card_stays_all_day(self):
        d = datetime.now(EASTERN).date() + timedelta(days=2)
        ev = {"name": "Open Studios Weekend", "venue": "Somewhere", "date": d.isoformat()}
        html = template.render_page([{"venue": "Somewhere", "url": "", "events": [ev]}])
        midnight = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=EASTERN)
        self.assertIn(f'data-end-epoch="{int(midnight.timestamp())}"', html)


class TimeTbaSortsLast(unittest.TestCase):
    def test_tba_after_timed(self):
        t = datetime(2027, 1, 5, tzinfo=EASTERN)
        tba = {"date": "2027-01-05", "_time": t}
        early = {"date": "2027-01-05T09:00:00-05:00", "_time": t + timedelta(hours=9)}
        late = {"date": "2027-01-05T21:00:00-05:00", "_time": t + timedelta(hours=21)}
        self.assertEqual(sorted([tba, late, early], key=template.event_sort_key), [early, late, tba])


class CommunityRuns(unittest.TestCase):
    def test_loader_keeps_end_and_run(self):
        import json
        import os
        import tempfile
        rows = [{"name": "X Con", "venue": "Hall", "date": "2099-05-28", "run_start": "2099-05-28",
                 "run_end": "2099-05-30", "end": "2099-05-28T18:00:00-04:00"}]
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "community_events.json"), "w") as f:
                json.dump(rows, f)
            with mock.patch.object(scrapers.os.path, "abspath", return_value=os.path.join(d, "scrapers.py")):
                ev = scrapers._load_community_events()[0]["events"][0]
        self.assertEqual((ev["run_start"], ev["run_end"], ev["end"]), ("2099-05-28", "2099-05-30", "2099-05-28T18:00:00-04:00"))

class PublicExpos(unittest.TestCase):
    """Anime Boston, Arisia, the Marathon Expo, the Tattoo Convention and Veg Food Fest, from text
    saved off each site on Dec 4 2026."""
    TODAY = date(2026, 12, 4)
    # boston-marathon-expo page: last year's days with no year, this year's race in the header
    BAA = ("Boston Marathon Apr 19th, 2027 Info For Info for Athletes ... The Expo is free and open to the "
           "public. Dates & Hours The 130th Bank of America Boston Marathon Expo will take place Friday, April "
           "17th through Sunday, April 19th at the John B. Hynes Veterans Memorial Convention Center at 900 "
           "Boylston St. in Boston. Friday, April 17: 10:00 a.m. – 7:00 p.m. Saturday, April 18: 9:00 a.m. – "
           "7:00 p.m. Sunday, April 19: 9:00 a.m. – 6:00 p.m.")
    BAA_URL = "https://www.baa.org/races/boston-marathon/bmweekend/boston-marathon-expo/"

    def _scrape(self, url, text, body=None):
        page = mock.Mock()
        page.get_text.return_value = text
        page.body = None
        if body is not None:
            page.body = mock.Mock()
            page.body.get_text.return_value = body
        read = functools.partial(scrapers.parse_convention_text, today=self.TODAY)   # the day the text was saved
        with mock.patch.object(scrapers, "fetch_soup", return_value=page), \
                mock.patch.object(scrapers, "parse_convention_text", read):
            return scrapers.scrape_convention_site(url, "ua")

    def test_anime_boston_reads_the_body_not_a_stale_title(self):
        title = "Anime Boston 2027: Badges and Tickets, May 27-29, 2027, Boston MA "
        body = ("Celebrate the 25th Anniversary of Anime Boston! May 28-30, 2027, Memorial Day Weekend. "
                "Hynes Convention Center, Boston, MA. Badges on sale now.")
        evs = self._scrape("https://www.animeboston.com/", title + body, body=body)
        self.assertEqual([e["date"] for e in evs], ["2027-05-28", "2027-05-29", "2027-05-30"])
        self.assertEqual(evs[0]["venue"], "Hynes Convention Center")

    def test_marathon_expo_ignores_last_years_days(self):
        # April 17-19 ends on race day (Apr 19, 2027), so it isn't read as the 2027 Expo
        self.assertEqual(self._scrape(self.BAA_URL, self.BAA), [])

    def test_marathon_expo_once_updated(self):
        text = (self.BAA.replace("April 17th through Sunday, April 19th", "April 16th through Sunday, April 18th")
                .replace("Friday, April 17:", "Friday, April 16:").replace("Saturday, April 18:", "Saturday, April 17:")
                .replace("Sunday, April 19:", "Sunday, April 18:"))
        first, last, hours = parse_convention_text(text, today=self.TODAY, anchor=date(2027, 4, 19))
        self.assertEqual((first, last), (date(2027, 4, 16), date(2027, 4, 18)))
        self.assertEqual(hours[4], (10 * 60, 19 * 60))  # Friday
        self.assertEqual(hours[6], (9 * 60, 18 * 60))   # Sunday
        evs = self._scrape(self.BAA_URL, text)
        self.assertEqual(len(evs), 3)
        self.assertTrue(evs[0]["date"].startswith("2027-04-16T10:00"))
        self.assertEqual(evs[0]["price"], "Free")

    def test_year_less_range_needs_an_anchor(self):
        self.assertIsNone(parse_convention_text("Friday, April 16th through Sunday, April 18th", today=self.TODAY))

    def test_veg_fest_ampersand_days(self):
        text = "Boston Veg Food Fest 2027 FREE Admission! 32nd Annual Food Fest Weekend October 16 & 17, 2027 Reggie Lewis"
        first, last, _ = parse_convention_text(text, today=self.TODAY)
        self.assertEqual((first, last), (date(2027, 10, 16), date(2027, 10, 17)))
        evs = self._scrape("https://bostonveg.org/", text)
        self.assertEqual((evs[0]["price"], evs[0]["category"]), ("Free", "food"))

    def test_past_editions_give_nothing(self):
        for url, text in (
            ("https://bostonveg.org/", "Food Fest Weekend October 17 & 18, 2026 Reggie Lewis Athletic Center"),
            ("https://bostontattooconvention.com/", "Home | Boston Tattoo Convention September 18 – 20, 2026 shriners auditorium 99 Fordham Rd"),
            ("https://www.arisia.org/", "Welcome | Arisia 2026 January 16 - 19, 2026 at the Hyatt Regency Boston/"),
        ):
            self.assertEqual(self._scrape(url, text), [], url)

    def test_arisia_names_its_hotel(self):
        evs = self._scrape("https://www.arisia.org/", "Arisia 2027 January 15 - 18, 2027 at the Westin Boston Seaport District, Boston")
        self.assertEqual((evs[0]["venue"], evs[0]["address"]), ("Westin Boston Seaport District", None))
        evs = self._scrape("https://www.arisia.org/", "Arisia 2027 January 15 - 18, 2027 at the Hyatt Regency Boston/Boston")
        self.assertEqual((evs[0]["venue"], evs[0]["address"]), ("Hyatt Regency Boston", "1 Avenue de Lafayette, Boston, MA 02111"))

    def test_member_and_saturday_words_are_not_dates(self):
        self.assertIsNone(parse_convention_text("Market 19 & Under Babysitting", today=self.TODAY))



if __name__ == "__main__":
    unittest.main()
