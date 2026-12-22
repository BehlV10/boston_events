"""One event left on two cards, and two events folded into one (template._merge_duplicates, _fold_second_copies)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import scrapers as S  # noqa: E402
import template as T  # noqa: E402

WHEN = (datetime.now(S.EASTERN) + timedelta(days=2)).replace(hour=19, minute=0, second=0, microsecond=0)


def feed(source, *events, url="https://example.com/calendar"):
    return {"venue": source, "url": url, "events": [
        dict({"category": "music", "date": WHEN.astimezone(timezone.utc).isoformat()}, **e) for e in events]}


def cards(*feeds):
    dated, _, _ = T.group_by_date(list(feeds))
    return sorted((e["name"], e["venue"]) for _, evs in dated for e in evs)


class SecondCopiesTest(unittest.TestCase):
    def fold(self, *cs, freq=None):
        return [c["venue"] for c in T._fold_second_copies([dict({"_time": WHEN}, **c) for c in cs], freq or {})]

    def test_one_ticket_page_listed_by_two_sources(self):
        got = cards(
            feed("Leader Bank Pavilion", {"name": "FLOW WORLD TOUR 2027 ~ANIME THE MAX!!!~", "venue": "Big Night Live",
                                          "url": "https://www.ticketmaster.com/flow-world-tour-2027-boston-massachusetts-02-11-2027/event/01006562D6EAE0EA"}),
            feed("Big Night Live", {"name": "FLOW", "venue": "Big Night Live", "url": "https://www.ticketmaster.com/event/01006562D6EAE0EA"}))
        self.assertEqual(got, [("FLOW", "Big Night Live")])

    def test_solomon_court_is_in_cabot_center(self):
        got = cards(
            feed("Northeastern University", {"name": "Women's Basketball vs. Hofstra", "venue": "Solomon Court",
                                             "url": "https://calendar.northeastern.edu/event/womens-basketball-vs-hofstra-6926"}),
            feed("Northeastern Huskies Athletics", {"name": "Northeastern University Women's Basketball vs Hofstra", "venue": "Cabot Center",
                                                    "url": "https://nuhuskies.com/calendar.aspx?game_id=14168&sport_id=12"}))
        self.assertEqual(len(got), 1)

    def test_guide_names_the_promoter_as_the_venue(self):
        got = self.fold(
            {"name": "Stand-Up North End: Comedy Show", "venue": "Next Stop Comedy", "_source_venue": "Do617",
             "url": "https://www.eventbrite.com/e/stand-up-north-end-free-comedy-tickets-972388459057?aff=do617"},
            {"name": "Stand-Up North End: Free Comedy Show in Boston (Every Monday)", "venue": "Caffè dello Sport",
             "address": "308 Hanover Street, Boston", "_source_venue": "The Boston Calendar",
             "url": "https://www.eventbrite.com/e/stand-up-north-end-free-comedy-every-monday-tickets-972388459057"},
            freq={"stand": 5, "north": 5})
        self.assertEqual(got, ["Caffè dello Sport"])

    def test_one_trivia_night_at_one_bar(self):
        got = self.fold({"name": "Stump! Trivia at Puddingstone Tavern", "venue": "Puddingstone Tavern", "_source_venue": "Sporcle Live Trivia (Greater Boston)",
                         "url": "https://www.sporcle.com/venue/42458/puddingstone-tavern"},
                        {"name": "Trivia Night at The Puddingstone Tavern", "venue": "The Puddingstone Tavern", "_source_venue": "The Boston Calendar",
                         "url": "http://www.thepuddingstonetavern.com/"})
        self.assertEqual(got, ["Puddingstone Tavern"])

    def test_same_title_at_two_places_stays_two_events(self):
        for name in ("Trivia Night", "New Year's Eve 2027", "Werwulf"):
            self.assertEqual(len(self.fold(
                {"name": name, "venue": "Coolidge Corner Theatre", "_source_venue": "Coolidge Corner Theatre", "url": "https://coolidge.org/films/werwulf"},
                {"name": name, "venue": "Alamo Drafthouse Seaport", "_source_venue": "Alamo Drafthouse Seaport", "url": "https://drafthouse.com/boston/show/werwulf"})), 2, name)

    def test_page_id_is_not_a_date_or_a_start_time(self):
        for url in ("https://harvardsquare.com/event/jazz/2026-12-22/", "https://tockify.com/midwaycafejp/detail/619/1798419600000",
                    "https://www.somervillema.gov/events/2026/12/23/festivus", None):
            self.assertIsNone(T._page_id(url), url)


class SeparateEventsTest(unittest.TestCase):
    def test_events_named_only_by_a_link_parameter(self):
        got = cards(feed("Macaroni KID (local parent calendars)",
                         {"name": "Storytime", "venue": "Barnes & Noble - Burlington MA", "url": "https://burlingtonma.macaronikid.com/events?yodelEventId=6b11d1d3bc5af526ed344937"},
                         {"name": "Drop In Watercolor Painting", "venue": "Winchester Public Library",
                          "url": "https://burlingtonma.macaronikid.com/events?yodelEventId=6af9f480289b2bf476c60a33"}))
        self.assertEqual(len(got), 2)
        self.assertNotEqual(T._clean_event_url("https://www.trumba.com/eventactions/nec#/actions/c0b7vhswrm9bpbneehhr86v9ej"),
                            T._clean_event_url("https://www.trumba.com/eventactions/nec#/actions/w5nk3d18rjnhvjfd117t1knjxf"))
        self.assertEqual(T._clean_event_url("https://www.dorchesterbrewing.com/events/trivia/#content"), "https://www.dorchesterbrewing.com/events/trivia")

    def test_two_classes_on_one_booking_page(self):
        got = cards(feed("Boston Figure Art Center",
                         {"name": "Sunday Portrait Study", "venue": "Boston Figure Art Center", "url": "https://bfac.example/book"},
                         {"name": "Monthlong Pose", "venue": "Boston Figure Art Center", "url": "https://bfac.example/book"}))
        self.assertEqual(len(got), 2)

    def test_two_new_years_parties(self):
        got = cards(
            feed("Roundhead Brewing", {"name": "New Year's Eve All-Ages Celebration hosted by THE JUKE", "venue": "Roundhead Brewing", "venue_unknown": True,
                                       "url": "https://roundheadbrewing.com/event/new-years-eve/"}),
            feed("The Boston Calendar", {"name": "New Year's Eve at VIVA Downtown", "venue": "VIVA Downtown", "address": "204 Tremont St, Boston",
                                         "url": "https://www.vivakaraoke.com/book-now"}),
            feed("Posh Boston", {"name": "NEW YEAR'S EVE 2027 - BLONDIE'S", "venue": "458 Western Ave", "url": "https://posh.vip/e/nye-blondies"},
                 {"name": "NEW YEAR'S EVE 2027 - JUST CHARLIE'S TAVERN", "venue": "225 Northern Ave", "url": "https://posh.vip/e/nye-charlies"}))
        self.assertEqual(len(got), 4)

    def test_two_comedy_clubs(self):
        got = cards(
            feed("The Comedy Studio", {"name": "Comedy Gold", "venue": "The Comedy Studio", "category": "comedy", "url": "https://www.thecomedystudio.com/checkout/1"}),
            feed("Duck Duck Goofs", {"name": "Detention: Standup Comedy Show", "venue": "Goofs Comedy Club", "category": "comedy", "url": "https://www.goofscomedy.com/x"}))
        self.assertEqual(len(got), 2)


class VenueFromThePageTest(unittest.TestCase):
    PAGE = """<title>Bingo at Ralph &amp; Jenny | City of Somerville</title><h3>Location</h3>
      <a href="https://google.com/maps?q=9%20New%20Washington"><p><span>Ralph &amp; Jenny Center</span><br><span>9 New Washington Street</span><br>
      <span>Somerville</span>, <span>MA</span> <span>02143</span><br><span>United States</span></p></a>
      <h3>Cost:</h3><p>$1.00 per card</p>"""

    def test_somerville_city_place_and_cost(self):
        with mock.patch.object(S, "fetch_soup", return_value=BeautifulSoup(self.PAGE, "html.parser")):
            self.assertEqual(S._somerville_city_place("https://www.somervillema.gov/events/x", "ua"),
                             {"venue": "Ralph & Jenny Center", "address": "9 New Washington Street, Somerville", "price": "$1.00 per card"})
        with mock.patch.object(S, "fetch_soup", side_effect=OSError):
            self.assertEqual(S._somerville_city_place("https://www.somervillema.gov/events/x", "ua"), {})

    def test_somerville_city_page_without_a_place(self):
        rows = "".join(f'<div class="views-row"><a href="/events/{i}">{n}</a> Wed, December 23, 2026 - 12:00pm</div>'
                       for i, n in enumerate(("Festivus", "City Council Meeting", "Holiday: Christmas Day")))
        with mock.patch.object(S, "fetch_soup", return_value=BeautifulSoup(rows, "html.parser")), \
                mock.patch.object(S, "_somerville_city_place", return_value={}):
            got = {e["name"]: (e["venue"], bool(e.get("venue_unknown"))) for e in S._scrape_somerville_city_page("https://www.somervillema.gov/events", "ua")}
        self.assertEqual(got, {"Festivus": ("City of Somerville", True), "City Council Meeting": ("Somerville City Hall", False)})

    def test_broadway_in_boston_reads_the_theater(self):
        pages = {"/shows/": '<a href="/shows/catechism/">x</a>',
                 "/shows/catechism/": '<h1>Late Nite Catechism</h1><div class="engagement-detail-info">Charles Playhouse 74 Warrenton Street</div>'
                                      '<div class="performance-card">Fri | Jan 8 | 7:30pm</div>'}
        with mock.patch.object(S, "_SESSION") as session:
            session.get.side_effect = lambda url, **kw: mock.Mock(status_code=200, text=pages[url.split("broadway.com")[1]])
            got = S.scrape_broadway_in_boston("https://boston.broadway.com/shows/", "ua")
        self.assertEqual([e["venue"] for e in got], ["Charles Playhouse"])


if __name__ == "__main__":
    unittest.main()
