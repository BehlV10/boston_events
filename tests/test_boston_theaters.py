"""Small theaters and museums: Puppet Showplace, Children's Museum, Actors' Shakespeare Project, Boston Baroque,
Company One and Chelsea Theatre Works."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import scrapers as S  # noqa: E402
import venues_geo  # noqa: E402

NOW = datetime.now(S.EASTERN)


def reply(text="", data=None):
    r = MagicMock(text=text)
    r.json.return_value = data
    r.raise_for_status.return_value = None
    return r


class PuppetShowplaceTest(unittest.TestCase):
    def card(self, days, name, times, text="Ages 4 - 9 pm"):
        d = NOW + timedelta(days=days)
        return (f'<div class="summary-item summary-item-record-type-event"><a href="/calendar/{d:%Y/%m/%d}/x{days}"></a>'
                f'<div class="summary-title">{name}</div><div class="summary-excerpt"><p>{d:%b} {d.day} ({d:%a}) {d.year}: {times}</p><p>{text}</p></div></div>')

    def read(self, *cards):
        with patch.object(S, "fetch_soup", return_value=BeautifulSoup("".join(cards), "html.parser")):
            return S.scrape_puppet_showplace("https://www.puppetshowplace.org/", "ua")

    def test_each_showtime_is_an_event(self):
        evs = self.read(self.card(3, "Rapunzel", "10:30 am (PWYC) | 1:00 pm"), self.card(4, "Puppet Slam", "8:00 pm"),
                        self.card(5, "Field Trips Available: Gus", "9:30 am"), self.card(-3, "Over", "10:30 am"))
        self.assertEqual([(e["name"], datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).strftime("%H:%M"), e["price"], e["category"])
                          for e in evs],
                         [("Rapunzel", "10:30", "Pay what you can", "family"), ("Rapunzel", "13:00", None, "family"),
                          ("Puppet Slam", "20:00", None, "theater")])

    def test_a_show_elsewhere_is_not_at_the_theater(self):
        e, = self.read(self.card(3, "The Loose Caboose at Belmont World Film’s Family Festival", "10:30am"))
        self.assertEqual(e["venue"], "Belmont World Film")

    def test_empty_home_page_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self.read("<p>Soon</p>")


class ChildrensMuseumTest(unittest.TestCase):
    def test_times_all_day_and_notices(self):
        noon = (NOW + timedelta(days=2)).replace(hour=12, minute=0, second=0, microsecond=0)
        midnight = noon.replace(hour=0)
        pages = {"a": (noon, noon + timedelta(hours=1)), "b": (midnight, midnight + timedelta(hours=23)), "c": (noon, noon)}
        posts = [{"link": k, "title": {"rendered": n}} for k, n in (("a", "Yarn Party!"), ("b", "Mystery Painting"), ("c", "Labs Are Closed Today"))]

        def get(url, **kw):
            if url not in pages:
                return reply(data=posts)
            start, end = (int(t.timestamp()) for t in pages[url])
            return reply(f'<div data-time="{start}-{end}">')
        with patch.object(S._SESSION, "get", side_effect=get):
            evs = {e["name"]: e for e in S.scrape_boston_childrens_museum("u", "ua")}
        self.assertEqual(set(evs), {"Yarn Party!", "Mystery Painting"})
        self.assertEqual(datetime.fromisoformat(evs["Yarn Party!"]["date"]), noon)
        self.assertEqual(evs["Mystery Painting"]["date"], midnight.date().isoformat())


class MuseumOfScienceDateTest(unittest.TestCase):
    def test_a_date_without_a_year(self):
        d = NOW + timedelta(days=20)
        card = (f'<h3><a href="/events/x">Special Screening</a></h3><div class="field--name-field-date-time-info">{d:%A, %B} {d.day} | 6:10pm</div>')
        with patch.object(S._SESSION, "get", return_value=reply(data={"pager": {"total_pages": 1}, "results": [{"event_listing": card}]})):
            e, = S.scrape_museum_of_science("u", "ua")
        self.assertEqual(datetime.fromisoformat(e["date"]).astimezone(S.EASTERN).strftime("%Y-%m-%d %H:%M"), f"{d:%Y-%m-%d} 18:10")


class ActorsShakespeareTest(unittest.TestCase):
    def test_reads_the_season_in_the_script(self):
        a, b, last = NOW + timedelta(days=20), NOW + timedelta(days=40), NOW + timedelta(days=3)
        show = "title:`{}`,about:`x`,dates:`{}`,venue:`{}`,writer:`y`{}".format
        js = "[{" + "},{".join((
            show("Austen", f"Extended: Now Through {last:%B} {last.day}!", "Multicultural Arts Center", ",ticketLink:`https://t/1`"),
            show("Hamlet", f"{a:%B} {a.day} - {b:%B} {b.day}, {b.year}", "Mosesian Center for the Arts", ",ticketLink:`https://t/2`"),
            show("Old Show", "May 10 – Jun 2, 2024", "Hibernian Hall", ""))) + "}]"
        with patch.object(S._SESSION, "get", side_effect=[reply('<script src="/assets/index-T9.js">'), reply(js)]):
            austen, hamlet = S.scrape_actors_shakespeare("https://actorsshakespeareproject.org/", "ua")
        self.assertTrue(austen["_exhibition"])
        self.assertEqual(austen["_closes"], last.date().isoformat())
        self.assertEqual((hamlet["name"], hamlet["date"], hamlet["url"]), ("Hamlet", a.date().isoformat(), "https://t/2"))
        self.assertIn("Watertown", hamlet["address"])


class PatronTicketTest(unittest.TestCase):
    def test_concerts_only(self):
        when = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        at = {"formattedDates": {"ISO8601": when}, "purchaseUrl": "https://t/1", "venueId": "v"}
        data = {"venues": {"v": {"name": "Big Hall (Boston)"}}, "events": [
            {"name": "Stabat Mater - February 27 &amp; 28, 2027", "instances": [at, {**at, "soldOut": True}]},
            {"name": "Season Subscriptions", "instances": [{**at, "venueId": None}]}]}
        with patch.object(S._SESSION, "get", return_value=reply(data=data)):
            evs = S.scrape_patronticket("u", "ua", halls={"Big Hall (Boston)": ("Big Hall", "1 Main St")})
        self.assertEqual([(e["name"], e["venue"], e.get("description")) for e in evs],
                         [("Stabat Mater", "Big Hall", None), ("Stabat Mater", "Big Hall", "Sold out.")])


class CompanyOneTest(unittest.TestCase):
    def test_name_stops_before_the_credits(self):
        for heading in ("Titans: A City Symphony a new play by J. Hoon directed by N. Power", "Titans: A City Symphony directed by N. Power"):
            with patch.object(S, "scrape_run_cards", return_value=[{"name": heading}]):
                self.assertEqual(S.scrape_company_one("u", "ua")[0]["name"], "Titans: A City Symphony")


class WiredTest(unittest.TestCase):
    def test_sources_and_pins(self):
        names = {v["name"] for v in S.VENUES}
        self.assertLessEqual({"Actors' Shakespeare Project", "Boston Baroque", "Company One Theatre", "Apollinaire Theatre Company"}, names)
        self.assertLessEqual({"chelsea theatre works", "mosesian center for the arts"}, {k for d in vars(venues_geo).values()
                             if isinstance(d, dict) for k in d})


if __name__ == "__main__":
    unittest.main()
