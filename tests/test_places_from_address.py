"""Where a listing is: its own address and pin before a familiar word in a name, and its own page when a source is silent.

Real cases from events.json, 2026-12-26."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import source_health  # noqa: E402
import template as T  # noqa: E402
import venue_places as P  # noqa: E402
import venues_geo as G  # noqa: E402


def city(venue, source="", **e):
    return T._event_city(venue, source, dict(e, venue=venue, _source_venue=source))


class TownTest(unittest.TestCase):
    def setUp(self):
        G.flag_shared_source_points([])

    def test_address_beats_words_in_the_source_or_venue(self):
        mit = "MIT Engineers Athletics"
        self.assertEqual(city("Wellesley College", mit, address="106 Central St, Wellesley"), "other")
        self.assertEqual(city("Wentworth Institute of Technology", mit, address="550 Huntington Ave, Boston"), "boston")
        self.assertEqual(city("Rockwell Cage (MIT)", mit, address="120 Vassar St, Cambridge"), "cambridge")
        self.assertEqual(city("Mémoire Boston", "19hz", address="1 Broadway, Everett MA 02149"), "other")
        self.assertEqual(city("Wyllo", "The Boston Calendar", address="65 Thayer St, Boston"), "boston")

    def test_curated_pin_beats_words(self):
        self.assertEqual(city("Toad", "McCarthy's Toad"), "cambridge")
        self.assertEqual(city("Pandemonium Books & Games", "x", name="Thursday Night Legacy"), "cambridge")
        self.assertEqual(city("Sabina Mezcalería"), "somerville")

    def test_chestnut_hill_goes_by_the_map(self):
        self.assertEqual(city("Conte Forum", address="140 Commonwealth Ave, Chestnut Hill"), "boston")

    def test_words_still_decide_when_nothing_else_does(self):
        self.assertEqual(city("Some Room", "Boston Public Library Friends"), "boston")

    def test_borders(self):
        self.assertEqual([G.town_at(*p) for p in ((42.3736, -71.1190), (42.3967, -71.1225), (42.3554, -71.0640),
                                                 (42.3424, -71.1215), (42.4084, -71.0120))],
                         ["cambridge", "somerville", "boston", "brookline", None])


class PinTest(unittest.TestCase):
    def setUp(self):
        G.flag_shared_source_points([])

    def test_another_branch_is_not_the_one_we_know(self):
        for venue, address in (("Scorpion Bar at Patriot Place", "253 Patriot Place, Foxborough, MA 02035"),
                               ("The Wellington", "75 Leonard Street, Belmont"),
                               ("Night Shift Lovejoy", "1 Lovejoy Wharf #101, Boston"),
                               ("Posto", "400 Assembly Row, Somerville"),
                               ("Porter Square Books: Boston Edition", "50 Liberty Drive, Boston")):
            self.assertIsNone(G.resolve_event_geo({"venue": venue, "address": address}), venue)
        self.assertIsNotNone(G.resolve_event_geo({"venue": "Scorpion Bar", "address": "58 Seaport Blvd, Boston"}))

    def test_a_named_venue_does_not_borrow_the_sources_building(self):
        self.assertIsNone(G.resolve_event_geo({"venue": "Parish of All Saints", "_source_venue": "Symphony Hall"}))
        self.assertIsNone(G.resolve_event_geo({"venue": "555 Talbot Ave", "name": "Night Shift: DJ Live"}))
        self.assertEqual(G.resolve_event_geo({"venue": "Noir Bar", "_source_venue": "Harvard Square (HSBA)"})["neighborhood"],
                         "Harvard Square")
        self.assertIsNotNone(G.resolve_event_geo({"venue": "A games group", "name": "Live Board Games at Prudential Center"}))


def _page(street, town, kind="Place", start="2030-01-05T19:00:00-05:00", **geo):
    loc = {"@type": kind, "name": "Hue", "address": {"streetAddress": street, "addressLocality": town, "addressRegion": "MA"}}
    if geo:
        loc["geo"] = geo
    ev = {"@type": "Event", "name": "x", "startDate": start, "location": loc}
    return f'<script type="application/ld+json">{json.dumps(ev)}</script>'


class PagesTest(unittest.TestCase):
    def test_place_from_page(self):
        day = date(2030, 1, 5)
        self.assertEqual(P.place_from_page(_page("70 Sleeper Street, Boston, MA 02210", "Boston"), day)["address"],
                         "70 Sleeper Street, Boston, MA 02210")
        self.assertEqual(P.place_from_page(_page("80 Carby Street", "Westwood"), day)["address"], "80 Carby Street, Westwood, MA")
        self.assertIsNone(P.place_from_page(_page("80 Carby Street", "Westwood"), date(2030, 1, 6)))
        self.assertIsNone(P.place_from_page(_page("Private", "Boston"), day))
        self.assertIsNone(P.place_from_page(_page("1 A St", "Boston") + _page("2 B St", "Boston"), day))

    def test_read_pages_asks_once_and_skips_placed_listings(self):
        asked = []
        rows = [{"venue": "Partiful", "events": [
            {"name": "a", "venue": "Boston", "date": "2030-01-06T00:00:00+00:00", "url": "https://partiful.com/e/1"},
            {"name": "b", "venue": "Paradise Rock Club", "date": "2030-01-06T00:00:00+00:00", "url": "https://partiful.com/e/2"},
            {"name": "c", "venue": "Mystery", "date": "2030-01-06T00:00:00+00:00", "url": "https://posh.vip/e/3"}]}]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            for _ in range(2):
                e = rows[0]["events"][0]
                e.pop("address", None)
                e["venue"] = "Boston"
                P.read_pages(rows, None, path, fetch=lambda u: asked.append(u) or _page("90 Exeter St", "Boston"))
                self.assertEqual((e["address"], e["venue"]), ("90 Exeter St, Boston, MA", "Hue"))
        self.assertEqual(asked, ["https://partiful.com/e/1"])

    def test_drop_unreachable(self):
        meet = "https://www.meetup.com/g/events/1/"
        r = {"venue": "Meetup group: g", "url": "https://www.meetup.com/g/", "events": [
            {"name": "hidden", "venue": "g", "venue_unknown": True, "url": meet},
            {"name": "ny", "venue": "Kingston Hall (New York)", "address": "149 2nd Ave, New York, NY 10003, USA, New York", "url": meet},
            {"name": "vancouver", "venue": "Library Square Pub", "address": "300 W Georgia St, Vancouver, BC V6B 6B4, Canada", "url": meet},
            {"name": "houston", "venue": "Marriott", "address": "1750 W Loop S, Houston, TX 77027", "url": "https://events.bc.edu/1"},
            {"name": "ski", "venue": "Sugarbush", "address": "62 Gate House Ln, Warren, VT 05674, USA, Warren", "url": meet},
            {"name": "here", "venue": "WBUR", "address": "890 Commonwealth Ave, Boston, MA 02215", "url": meet},
            {"name": "elsewhere unknown", "venue": "x", "venue_unknown": True, "url": "https://partiful.com/e/1"}]}
        P.drop_unreachable([r])
        self.assertEqual([e["name"] for e in r["events"]], ["ski", "here", "elsewhere unknown"])
        r["events"] = []
        self.assertEqual(source_health.source_status([r])[0]["status"], "ok")


class PoshPlacesTest(unittest.TestCase):
    PAGE = r'{\"venueName\":\"Hue\",\"venueAddress\":\"90 Exeter St, Boston, MA 02116, USA\",\"location\":{\"lat\":42.34,\"lng\":-71.08}}'

    def test_pages_are_read_once_and_reach_the_listing(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import scrapers
        import snapshot_posh as S
        now = datetime.now(timezone.utc)
        e = {"id": "1", "url": "hue", "title": "Supperclub", "venueName": "Hue Boston", "groupName": "g",
             "startDate": (now + timedelta(days=2)).isoformat()}
        asked = []
        get = lambda u: asked.append(u) or self.PAGE  # noqa: E731
        places = S.fetch_places({"gone": None}, [e], now, gap=0, get_text=get)
        self.assertEqual(S.fetch_places(places, [e], now, gap=0, get_text=get), places)
        self.assertEqual((asked, places), (["https://posh.vip/e/hue"], {"1": ["90 Exeter St, Boston, MA 02116, USA", 42.34, -71.08]}))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.json")
            with open(path, "w") as f:
                json.dump({"fetched_at": now.isoformat(), "events": [e], "places": places}, f)
            got = scrapers.scrape_posh_snapshot("", "", path=path)[0]
        self.assertEqual((got["address"], got["lat"]), ("90 Exeter St, Boston, MA 02116", 42.34))


if __name__ == "__main__":
    unittest.main()
