"""Ticket Tailor box office pages: an organizer's shows (Acquired Taste Comedy) and Bow Market's."""
import json
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

URL = "https://www.tickettailor.com/events/acquiredtastecomedy"


def item(name, when, place, buy="", n=1):
    return f"""<li class="events-listing__item main-events-listing__event"><div class="event">
      <figure class="event__image"><img src="https://uploads.tickettailorassets.com/{n}.jpg"/></figure>
      <h3 class="event__title"><a href="/events/acquiredtastecomedy/{n}" class="event__link">{name}</a></h3>
      <span class="event-meta__date">{when}</span>
      <span class="event-meta__location"><i></i> {place} </span>
      <a href="/checkout/view-event/id/{n}" class="button event__cta event__cta--book">{buy}</a></div></li>"""


PAGE = "<ul>" + "".join([
    item("Tapered Expectations XLV: &quot;Above the Clouds&quot; (A Standup Comedy Event)",
         "<span>Wed</span> <span>Dec</span> <var>16</var>, <var>2099</var> <var>8:00 PM</var> - <var>9:45 PM</var>",
         "Cloud &amp; Spirits, 02139", "Tickets: $18-$20 online, $25&nbsp;door", 1),
    item("Late Show", "Fri Dec 18, 2099 11:00 PM - 12:30 AM", "Upstairs at Bow, 02143", "Tickets: $15", 2),
    item("Old Show", "Wed Dec 16, 2020 8:00 PM", "Cloud &amp; Spirits, 02139", "Sold out", 3),
    item("No Place Yet", "Wed Dec 23, 2099 8:00 PM", "", "Buy tickets", 4),
]) + "</ul>"


def show(n, start, **extra):
    return dict({"id": f"ev_{n}", "call_to_action": "Tickets: $18-$20 online, $25 door", "description": "$1d",
                 "name": f"Show {n}", "images": {"thumbnail": f"https://img/{n}.jpg"}, "start": {"iso": start},
                 "end": {"iso": start.replace("T20:00", "T21:45")}, "private": "false", "hidden": "false",
                 "status": "published", "tickets_available": "true", "unavailable": "false",
                 "url": f"{URL}/{n}", "venue": {"name": "Cloud & Spirits"}}, **extra)


def site_page(shows):
    text = "<p><br /></p><p>Come fly with us \u2122, as <u>Acquired Taste Comedy</u> transcends the clouds!</p>"
    flight = f"1c:I[1]\n1d:T{len(text.encode()):x},{text}d:" + json.dumps([["$", "$L1c", None, {"events": shows}]], separators=(",", ":"))
    half = len(flight) // 2  # the data is split over several script tags
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(x)}])</script>" for x in (flight[:half], flight[half:]))


def local(iso):
    return datetime.fromisoformat(iso).astimezone(S.EASTERN).strftime("%m-%d %H:%M")


class TicketTailor(unittest.TestCase):
    def test_organizer_page(self):
        with patch.object(S, "fetch_soup", return_value=BeautifulSoup(PAGE, "html.parser")):
            show, late = S.scrape_ticket_tailor(URL, "TestUA")  # the past show and the one with no place are left out
        self.assertEqual(show["name"], 'Tapered Expectations XLV: "Above the Clouds" (A Standup Comedy Event)')
        self.assertEqual((local(show["date"]), local(show["end"])), ("12-16 20:00", "12-16 21:45"))
        self.assertEqual((show["venue"], show["price"], show["url"]), ("Cloud & Spirits", "$18 - $25", URL + "/1"))
        self.assertEqual(show["image"], "https://uploads.tickettailorassets.com/1.jpg")
        self.assertEqual((local(late["date"]), local(late["end"]), late["price"]), ("12-18 23:00", "12-19 00:30", "$15"))
        self.assertEqual(resolve_event_geo(show)["neighborhood"], "Central Square")

    def scrape_site(self, page):
        with patch.object(S._SESSION, "get", return_value=MagicMock(text=page)), \
                patch.object(S, "fetch_soup", return_value=BeautifulSoup(PAGE, "html.parser")):
            return S.scrape_acquired_taste("https://acquiredtastecomedy.com/", "TestUA")

    def test_own_site(self):
        first, full = self.scrape_site(site_page([
            show(1, "2099-12-16T20:00:00-05:00"),
            show(2, "2099-12-17T20:00:00-05:00", tickets_available="false"),
            show(3, "2020-12-16T20:00:00-05:00"),
            show(4, "2099-12-18T20:00:00-05:00", hidden="true"),
            show(5, "2099-12-19T20:00:00-05:00", private="true"),
            show(6, "2099-12-20T20:00:00-05:00", status="draft")]))
        self.assertEqual((local(first["date"]), local(first["end"])), ("12-16 20:00", "12-16 21:45"))
        self.assertEqual((first["venue"], first["price"], first["url"]), ("Cloud & Spirits", "$18 - $25", URL + "/1"))
        self.assertEqual(first["description"], "Come fly with us \u2122, as Acquired Taste Comedy transcends the clouds!")
        self.assertEqual((full["name"], full["price"]), ("Show 2", "$18 - $25 (sold out)"))

    def test_ticket_page_when_the_site_changes(self):
        self.assertEqual(len(self.scrape_site("<html>redesigned</html>")), 2)

    def test_site_with_no_upcoming_shows_is_not_a_failure(self):
        self.assertEqual(self.scrape_site(site_page([show(3, "2020-12-16T20:00:00-05:00")])), [])

    def test_bow_market_keeps_its_venues(self):
        with patch.object(S, "fetch_soup", return_value=BeautifulSoup(PAGE, "html.parser")), \
                patch.object(S._SESSION, "get", side_effect=OSError("offline")):
            got = {e["name"]: e["venue"] for e in S.scrape_bow_market("https://tickettailor.com/events/bowmarket", "TestUA")}
        self.assertEqual(got["Late Show"], "Upstairs at Bow")
        self.assertEqual(got["No Place Yet"], "Bow Market")
        self.assertNotIn("Old Show", got)


if __name__ == "__main__":
    unittest.main()
