"""A listing says Free only when nothing we can read says otherwise."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import free_claims as F  # noqa: E402
import scrapers as S  # noqa: E402

DAY = date(2026, 12, 29)
WHEN = "2026-12-29T23:30:00+00:00"
LECTURE = 'Lectures on Tap-"Dark Medical History: The Pseudoscience of Reading Skulls"'
EB = "https://www.eventbrite.com/e/lectures-on-tap-dark-medical-history-tickets-2004692161219"


def money(x):
    return {"major_value": x}


def eb(lo, hi, now_lo=None, now_hi=None, left=True, sold=False, kinds=("AVAILABLE",), start="2026-12-29T23:30:00Z"):
    return {"start": {"utc": start}, "status": "live", "ticket_classes": [{"on_sale_status": k} for k in kinds],
            "ticket_availability": {"is_sold_out": sold, "has_available_tickets": left, "minimum_ticket_price": money(lo), "maximum_ticket_price": money(hi),
                                    "available_minimum_ticket_price": now_lo and money(now_lo), "available_maximum_ticket_price": now_hi and money(now_hi)}}


def ld(**kw):
    return '<script type="application/ld+json">' + json.dumps({"@type": "Event", "name": "Show", "startDate": "2026-12-29T18:30:00-05:00", **kw}) + "</script>"


def one(source, **e):
    return {"venue": source, "events": [e]}


def no_eventbrite(_id):
    raise AssertionError("not asked")


class Eventbrite(unittest.TestCase):
    def test_sold_out_though_the_flag_says_no(self):
        self.assertTrue(F.eb_sold_out(eb("41.32", "41.32", left=False, kinds=("SOLD_OUT",))))
        self.assertTrue(F.eb_sold_out(eb("20", "20", left=False, sold=True, kinds=("UNAVAILABLE",))))

    def test_not_on_sale_or_no_tickets_listed_is_not_sold_out(self):
        for kinds in ((), ("NOT_YET_ON_SALE",), ("SOLD_OUT", "UNAVAILABLE")):
            self.assertFalse(F.eb_sold_out(eb("20", "20", left=False, kinds=kinds)))
        self.assertFalse(F.eb_sold_out(eb("20", "30", "30", "30", kinds=("SOLD_OUT", "AVAILABLE"))))

    def test_a_free_tier_that_ran_out_is_not_the_price(self):
        self.assertEqual(F.eb_amounts(eb("0.00", "27.84", "27.84", "27.84")), (27.84, 27.84))
        self.assertEqual(F.eb_amounts(eb("41.32", "41.32", left=False)), (41.32, 41.32))


class Agree(unittest.TestCase):
    def pair(self, free, paid):
        free = {"date": WHEN, "price": "Free", **free}
        F.agree([one("A", **free), {"venue": "B", "events": [{"date": WHEN, **paid}]}])
        r = [{"venue": "A", "events": [free]}, {"venue": "B", "events": [{"date": WHEN, **paid}]}]
        F.agree(r)
        return r[0]["events"][0]

    def test_the_ticket_shop_beats_the_clubs_own_calendar(self):
        e = self.pair({"name": LECTURE, "url": "https://club.com/events/x", "venue": "The Grisly Pear Midtown"},
                      {"name": LECTURE, "url": EB, "venue": "Midtown Manhattan (New York, NY)", "price": "$41.32", "sold_out": True})
        self.assertEqual((e["price"], e.get("sold_out")), ("$41.32", True))

    def test_the_same_link_in_two_sources(self):
        e = self.pair({"name": "The Widow", "url": "https://www.meetup.com/g/events/1/?a=b", "venue": "X"},
                      {"name": "The Widow", "url": "https://www.meetup.com/g/events/1/", "venue": "Y", "price": "$2"})
        self.assertEqual(e["price"], "$2")

    def test_two_places_resale_and_guides_change_nothing(self):
        for free, paid in (({"name": "Game Night", "url": "https://a.com/1", "venue": "Hex Cafe"}, {"name": "Game Night", "url": "https://b.com/1", "venue": "Sip Lounge", "price": "$10"}),
                           ({"name": LECTURE, "url": "https://a.com/1"}, {"name": LECTURE, "url": "https://seatgeek.com/x", "price": "$90"}),
                           ({"name": LECTURE, "url": EB}, {"name": LECTURE, "url": "https://guide.com/x", "price": "$15"}),
                           ({"name": LECTURE, "url": "https://a.com/1"}, {"name": LECTURE, "url": EB, "price": "$15", "date": "2026-12-30T23:30:00+00:00"})):
            self.assertEqual(self.pair(free, paid)["price"], "Free")


class OwnWords(unittest.TestCase):
    def price(self, text, name="Night"):
        r = [one("A", name=name, date=WHEN, price="Free", url="https://a.com/1", about=text)]
        F.own_words(r)
        return r[0]["events"][0]["price"]

    def test_ticketed(self):
        self.assertIsNone(self.price("Ring in 2027! THIS IS A TICKETED EVENT - PURCHASE TICKETS HERE"))
        self.assertIsNone(self.price("All tickets must be purchsed through the Evenbrite listing"))
        self.assertEqual(self.price("Tea and snacks. $15 cash, venmo, or card at the door."), "$15")

    def test_still_free(self):
        for text in ("THIS IS NOT A TICKETED EVENT. Just come.", "Free admission. $5 drink tickets.", "Suggested admission $10", "Live jazz all night", ""):
            self.assertEqual(self.price(text), "Free")
        self.assertEqual(self.price("Buy tickets for the raffle inside", "Free Movie Night"), "Free")


class Pages(unittest.TestCase):
    def read(self, page, ev=None, pages=None):
        return F.read_page(page, LECTURE, DAY, (pages or {}).get, (lambda i: ev) if ev else no_eventbrite)

    def test_the_eventbrite_link_on_the_page(self):
        page = ld(offers={"price": "0.00"}) + f'<a href="{EB}?aff=x">Buy tickets</a>'
        self.assertEqual(self.read(page, eb("41.32", "41.32", left=False, kinds=("SOLD_OUT",))), {"sold_out": True, "price": "$41.32"})
        self.assertEqual(self.read(page, eb("41.32", "41.32", start="2027-01-05T23:30:00Z")), {})   # another night
        self.assertEqual(self.read(page, {**eb("0.00", "0.00"), "is_free": True}), {})

    def test_other_nights_on_a_calendar_page_are_not_asked_about(self):
        page = '<a href="https://www.eventbrite.com/e/salsa-night-tickets-2004692161000"></a><a href="https://www.eventbrite.com/e/trivia-tickets-2004692161001"></a>'
        self.assertEqual(self.read(page), {})

    def test_a_dice_link(self):
        link = "https://link.dice.fm/abc"
        self.assertEqual(self.read(f'<a href="{link}">', pages={link: ld(offers=[{"price": 25, "priceCurrency": "USD"}])}), {"price": "$25"})

    def test_the_pages_own_words(self):
        self.assertEqual(self.read(ld(offers=[{"price": 0}], description="Bring a sample. $15 cash, venmo, or card at the door.")), {"price": "$15"})
        self.assertEqual(self.read('<meta property="og:description" content="Free admission, all welcome">'), {})
        self.assertEqual(self.read('<meta name="description" content="Discover live music, buy tickets, and book shows on TuneHatch.">'), {})
        self.assertEqual(self.read(ld(description="A ticketed event")), {"price": None})

    def test_check_pages_remembers_and_leaves_refusals(self):
        when = datetime.now(S.EASTERN).replace(hour=18) + timedelta(days=2)
        asked = []

        def fetch(url):
            asked.append(url)
            if "down" in url:
                raise OSError("refused")
            return ld(startDate=when.isoformat(), offers={"price": 12})
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                r = [{"venue": "A", "events": [{"name": "A", "date": when.isoformat(), "price": "Free", "url": u} for u in
                                               ("https://a.com/x", "https://a.com/down", "https://www.meetup.com/g/events/1/", "https://a.com/")]}]
                F.check_pages(r, path=os.path.join(d, "c.json"), fetch=fetch, eventbrite=no_eventbrite)
                self.assertEqual([e["price"] for e in r[0]["events"]], ["$12", "Free", "Free", "Free"])
        self.assertEqual(asked.count("https://a.com/x"), 1)
        self.assertEqual(asked.count("https://a.com/down"), 2)


if __name__ == "__main__":
    unittest.main()
