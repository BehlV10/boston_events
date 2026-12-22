"""Readers that used to print a typed-in price. A price is read from the venue's own page or left
blank; pages saved December 22 2026 (tests/saved_pages.py)."""
import contextlib
import io
import json
import unittest
from datetime import datetime
from unittest import mock

import requests
import scrapers
from saved_pages import saved_pages
from scrapers import UA_CHROME


def _soup(html):
    return scrapers.BeautifulSoup(html, "html.parser")


def _without(phrase, reader, url):
    """The reader's events when `phrase` is missing from every page."""
    real = scrapers.fetch_soup
    with mock.patch.object(scrapers, "fetch_soup", lambda u, ua: _soup(str(real(u, ua)).replace(phrase, ""))):
        return reader(url, UA_CHROME)


class SavedPagePrices(unittest.TestCase):
    @saved_pages(clock="saved")
    def test_laugh_boston_uses_each_shows_ticket_price(self):
        evs = scrapers.scrape_laugh_boston("https://laughboston.com", UA_CHROME)
        prices = {(e["name"].removeprefix("Laugh Boston: "), e["price"]) for e in evs}
        self.assertIn(("Who's On Tonight?", "$33"), prices)
        self.assertIn(("Pedro Gonzalez", "$30"), prices)
        self.assertIn(("Kyle Kinane", "$35"), prices)
        self.assertNotIn("$25 - $45", {p for _, p in prices})

    @saved_pages(clock="saved")
    def test_central_square_theater_uses_the_box_office_price_of_each_performance(self):
        evs = scrapers.scrape_central_square_theater("https://www.centralsquaretheater.org/shows/", UA_CHROME)
        self.assertEqual([(e["date"][:16], e["price"]) for e in evs],
                         [("2027-04-01T23:30", "$32–$100"), ("2027-04-02T23:30", "$32–$100"),
                          ("2027-04-03T18:00", "$32–$100")])

    @saved_pages(clock="saved")
    def test_gardner_reads_the_adult_ticket(self):
        evs = scrapers.scrape_gardner("https://www.gardnermuseum.org/calendar", UA_CHROME)
        by = {e["name"]: e["price"] for e in evs}
        self.assertEqual(by["Isabella Stewart Gardner Museum: Courtyard & Historic Palace"], "$25")
        self.assertIsNone(by["Gardner Museum Third Thursdays: Music, Drinks & Galleries"])

    @saved_pages(clock="saved")
    def test_gardner_price_missing_from_the_page_stays_blank(self):
        evs = _without("$25", scrapers.scrape_gardner, "https://www.gardnermuseum.org/calendar")
        self.assertTrue(evs)
        self.assertEqual({e["price"] for e in evs}, {None})

    @saved_pages(clock="saved")
    def test_bida_reads_the_sliding_scale(self):
        evs = scrapers.scrape_bida("https://www.bidadance.org/", UA_CHROME)
        self.assertGreaterEqual(len(evs), 3)
        self.assertEqual({e["price"] for e in evs}, {"$5–$20 sliding scale"})
        gone = _without("They cost", scrapers.scrape_bida, "https://www.bidadance.org/")
        self.assertEqual({e["price"] for e in gone}, {None})

    @saved_pages(clock="saved")
    def test_sowa_christmas_market_reads_admission_on_both_pages(self):
        url = "https://www.sowaboston.com/sowa-winter-festival/"
        evs = scrapers.scrape_sowa_christmas_market(url, UA_CHROME)
        self.assertEqual({e["category"] for e in evs}, {"markets", "music"})
        self.assertEqual({e["price"] for e in evs}, {"$10"})
        gone = _without("Admission", scrapers.scrape_sowa_christmas_market, url)
        self.assertEqual({e["price"] for e in gone}, {None})

    @saved_pages(clock="saved")
    def test_life_drawing_uses_its_own_page_then_the_homepage(self):
        url = "https://www.lifedrawingboston.com/calendar?format=json"
        evs = scrapers.scrape_life_drawing_boston(url, UA_CHROME)
        prices = {(e["name"], e["price"]) for e in evs}
        self.assertIn(("Tuesday Night", "$15"), prices)
        self.assertIn(("Elbow Room: Long Pose", "$20"), prices)
        gone = _without("at the door", scrapers.scrape_life_drawing_boston, url)
        self.assertEqual({e["price"] for e in gone if e["name"] == "Elbow Room: Long Pose"}, {None})

    @saved_pages(clock="saved")
    def test_lous_reads_dance_nights_and_leaves_music_fees_alone(self):
        evs = scrapers.scrape_lous("https://www.wearelous.com/lous-live", UA_CHROME)
        by = {e["url"].rsplit("/", 1)[1]: e["price"] for e in evs}
        self.assertEqual(by["latin-night-january"], "$15–$20")
        self.assertEqual(by["midnightinstereo-nyedanceparty"], "$20–$25")
        self.assertIsNone(by["blue-light-bandits-january"])  # $5 fee + $10 food credit + $30 minimum
        self.assertIsNone(by["gaga-brunch-january2027"])     # $10 dining voucher

    @saved_pages(clock="saved")
    def test_harvard_art_museums_never_assumes_free(self):
        evs = scrapers.scrape_harvard_art_museums("https://harvardartmuseums.org/calendar", UA_CHROME)
        for e in evs:
            self.assertRegex(e["price"] or "Free", r"^(Free|\$\d+)$")


class SmallReaders(unittest.TestCase):
    def test_harvard_art_fee(self):
        fee = scrapers._harvard_art_fee
        self.assertEqual(fee("This is a free event."), "Free")
        self.assertEqual(fee('$75 paid at registration; $60 for current <a href="x">Fellows</a>'), "$75")
        self.assertIsNone(fee("Free to Harvard undergraduate and graduate students"))
        self.assertIsNone(fee("This is a free event for Friends of the Harvard Art Museums."))
        self.assertIsNone(fee(None))

    def test_laugh_boston_offer(self):
        price = scrapers._laugh_boston_price
        self.assertEqual(price({"price": "33.00", "availability": "https://schema.org/InStock"}), "$33")
        self.assertEqual(price({"availability": "https://schema.org/SoldOut"}), "Sold out")
        for unknown in (None, {}, {"price": "0.00"}, {"price": "TBA"}):
            self.assertIsNone(price(unknown))

    def _central(self, *replies):
        def get(url, **kwargs):
            reply = replies[int(url.split("(")[1].rstrip(")"))]
            if isinstance(reply, Exception):
                raise reply
            resp = requests.Response()
            resp.status_code, resp._content = 200, json.dumps(reply).encode()
            return resp
        out = io.StringIO()
        with mock.patch.object(scrapers._SESSION, "get", get), contextlib.redirect_stdout(out):
            return scrapers._central_square_prices(range(len(replies)), "ua"), out.getvalue()

    def test_central_square_counts_only_seats_anyone_can_buy(self):
        def night(day, *tickets):
            return {"startDate": f"2027-02-{day} 19:30", "sections": [
                {"ticketTypeViews": [{"name": n, "priceIncludingFees": p} for n, p in tickets]}]}
        prices, said = self._central(
            night("12", ("Adult", 113.0), ("Senior (62+)", 108.0), ("Student (18 & under)", 27.0)),
            night("05", ("Adult, Accessible", 87.0), ("$25 Tickets Accessible", 32.0)),
            ValueError("box office is down"),
            {"startDate": "2027-02-13 19:30", "sections": []})
        self.assertEqual(prices, {datetime(2027, 2, 12, 19, 30, tzinfo=scrapers.EASTERN): "$113"})
        self.assertIn("box office is down", said)

    def test_feral_shows_cents_and_never_guesses(self):
        def ev(name, amount):
            return {"name": name, "start_date": "2026-12-31", "start_time": "22:00:00", "url": "https://x/" + name,
                    "ticket_availability": {"minimum_ticket_price": {"major_value": amount} if amount else None}}
        data = {"props": {"pageProps": {"upcomingEvents": [ev("NYE", "33.85"), ev("Fest", "15.00"), ev("Mystery", None)]}}}
        page = _soup(f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        with mock.patch.object(scrapers, "fetch_soup", return_value=page), \
                mock.patch.object(scrapers, "scrape_eventbrite_search", return_value=[]):
            evs = scrapers.scrape_feral("u", "ua")
        self.assertEqual([e["price"] for e in evs], ["$33.85", "$15", None])

    def test_roxys_schedule_gives_no_price_and_phoenix_gives_two(self):
        self.assertEqual({e.get("price") for e in scrapers.scrape_roxys_arcade("u", "ua")}, {None})
        free = {e["name"] for e in scrapers.scrape_phoenix_landing("u", "ua") if e.get("price")}
        self.assertEqual(free, {"Geeks Who Drink Trivia Night", "Jazz Night & Open Jam"})

    def test_lower_mills_is_free_only_while_the_page_says_no_cover(self):
        for note, price in (("<p>**no cover**</p>", "Free"), ("", None)):
            with mock.patch.object(scrapers, "fetch_soup", return_value=_soup(note + "<p>January 5th - Joe Sabourin</p>")):
                evs = scrapers.scrape_lower_mills_tavern("u", "ua")
            self.assertEqual([e["price"] for e in evs], [price])


if __name__ == "__main__":
    unittest.main()
