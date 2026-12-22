"""Listings that only name their venue, or only give a street address, get a pin and an address (venue_places.py)."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers  # noqa: E402
import venue_places as P  # noqa: E402
import venues_geo as G  # noqa: E402


def ev(venue, address=None, lat=None, lng=None, name="x", **more):
    e = {"name": name, "venue": venue, **more}
    if address:
        e["address"] = address
    if lat:
        e["lat"], e["lng"] = lat, lng
    return e


def feed(name, *events):
    return {"venue": name, "events": list(events)}


def census(matched, lat=42.4, lng=-71.1):
    r = MagicMock()
    r.json.return_value = {"result": {"addressMatches": [{"matchedAddress": matched, "coordinates": {"x": lng, "y": lat}}]
                                      if matched else []}}
    return r


def state(*found, kind="PointAddress"):
    """The state's address list: found = (address, lat, lng) candidates."""
    r = MagicMock()
    r.json.return_value = {"candidates": [{"address": a, "location": {"x": lng, "y": lat}, "attributes": {"Addr_type": kind}}
                                          for a, lat, lng in found]}
    return r


ZEBRA = ("Zebra Dance Hall (Malden)", "349 Washington St, Malden", 42.4271, -71.0690)


class Addresses(unittest.TestCase):
    def test_street_addresses(self):
        for text, want in (("349 Washington St, Malden", ("349", "Washington St", "malden", None)),
                           ("125 Arborway, Jamaica Plain, Boston", ("125", "Arborway", "boston", None)),
                           ("7A Eliot St, Jamaica Plain, MA", ("7", "Eliot St", "boston", None)),
                           ("1 Broadway, Everett MA 02149", ("1", "Broadway", "everett", "02149")),
                           ("502 Mass Ave, Cambridge", ("502", "Massachusetts Ave", "cambridge", None)),
                           ("CambridgeSide, 100 Cambridgeside Pl, Cambridge, MA 02141, USA, Cambridge",
                            ("100", "Cambridgeside Pl", "cambridge", "02141"))):
            got = P.street_address(text)
            self.assertEqual((got["house"], got["street"], got["town"], got["zip"]), want, text)

    def test_not_a_street_address_here(self):
        for text in ("Harvard Square, Cambridge", "Hanover + Cross Streets, Boston", "Tremont St., Boston", "", None,
                     "13 Main St, Portsmouth, NH 03801", "Foor 11, Boston", "18 Main St"):
            self.assertIsNone(P.street_address(text), text)

    def test_venue_names(self):
        self.assertEqual(P.venue_key("Masonic Hall (Cambridge)"), ("masonic hall", "cambridge"))
        self.assertEqual(P.venue_key("Formaggio Kitchen - Cambridge"), ("formaggio kitchen", "cambridge"))
        self.assertEqual(P.venue_key("The Brattle Theatre, Cambridge, MA"), ("brattle theatre", "cambridge"))
        self.assertEqual(P.venue_key("Thomas Crane Public Library (Adams Shore Library)")[0],
                         "thomas crane public library adams shore library")
        for not_a_place in ("Location TBA", "Boston", "Harvard Square", "Harvard University", "Boston Event Guide", "", None,
                            "253 Tremont St"):
            self.assertIsNone(P.venue_key(not_a_place)[0], not_a_place)


class Geocoding(unittest.TestCase):
    def look(self, address, matched, **at):
        s = MagicMock()
        s.get.return_value = census(matched, **at)
        return P.geocode(P.street_address(address), s)

    def test_the_same_address_is_accepted(self):
        self.assertEqual(self.look("80 Washington St, Winchester, MA 01890", "80 WASHINGTON ST, WINCHESTER, MA, 01890"), [42.4, -71.1])
        self.assertEqual(self.look("30 South St, Jamaica Plain", "30 SOUTH ST, BOSTON, MA, 02130"), [42.4, -71.1])
        self.assertEqual(self.look("55 Boylston St, Chestnut Hill, MA 02467", "55 BOYLSTON ST, NEWTON, MA, 02467"), [42.4, -71.1])

    def test_another_house_street_town_or_state_is_not(self):
        for matched in ("82 WASHINGTON ST, WINCHESTER, MA, 01890", "80 WALNUT ST, WINCHESTER, MA, 01890",
                        "80 WASHINGTON ST, SALEM, MA, 01970", "80 WASHINGTON ST, WINCHESTER, NH, 03470", None):
            self.assertIsNone(self.look("80 Washington St, Winchester", matched), matched)
        self.assertIsNone(self.look("80 Washington St, Winchester", "80 WASHINGTON ST, WINCHESTER, MA, 01890", lat=40.7, lng=-74.0))

    def run_pass(self, results, session, path):
        return P.pin_addresses(results, session, path, gap=0)

    def test_pins_are_added_once_and_remembered(self):
        s = MagicMock()
        s.get.return_value = census("349 WASHINGTON ST, MALDEN, MA, 02148")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            events = [ev(*ZEBRA[:2]), ev(*ZEBRA[:2])]
            self.assertEqual(self.run_pass([feed("Guide", *events)], s, path), 2)
            self.assertEqual(s.get.call_count, 2)  # the state's list, then the Census
            self.assertEqual(G.resolve_event_geo(events[0])["lat"], 42.4)
            again = ev(*ZEBRA[:2])
            self.run_pass([feed("Guide", again)], s, path)
            self.assertEqual((s.get.call_count, again["lat"]), (2, 42.4))

    def test_the_states_building_beats_the_census_estimate(self):
        def at(address, *found, **kind):
            s = MagicMock()
            s.get.return_value = state(*found, **kind)
            return P.state_point(P.street_address(address), s)
        sixty = ("60 SEAPORT BLVD, SOUTH BOSTON, MA, 02210", 42.35285, -71.04716)
        self.assertEqual(at("60 Seaport Blvd, Boston, MA 02210", sixty), ([42.35285, -71.04716], True))
        self.assertEqual(at("60 Seaport Blvd, Boston", sixty, kind="StreetAddress"), (None, False))
        # Its near misses
        for address, other in (("96 Holton St, Boston", "96 BOLTON ST, SOUTH BOSTON, MA, 02127"),
                               ("65 N Harvard St, Boston", "65 HARVARD ST, BOSTON, MA, 02111"),
                               ("15 Elm St, Somerville", "15 ELM AVENUE, SOMERVILLE, MA, 02143"),
                               ("888 Main St, Mansfield", "888 MAIN STREET, MARSHFIELD, MA, 02050")):
            self.assertEqual(at(address, (other, 42.3, -71.1)), (None, False), address)
        # One address in two neighborhoods: the one it names, or no answer
        two = ("690 WASHINGTON ST, BOSTON, MA, 02111", 42.3509, -71.0628), ("690 WASHINGTON ST, DORCHESTER, MA, 02124", 42.28765, -71.07087)
        self.assertEqual(at("690 Washington St, Dorchester", *two), ([42.28765, -71.07087], True))
        self.assertEqual(at("690 Washington St, Boston", *two), (None, True))
        self.assertEqual(at("1 Broadway, Cambridge", ("1 BROADWAY COURT, CAMBRIDGE, MA, 02138", 42.375, -71.115),
                            ("1 BROADWAY, CAMBRIDGE, MA, 02142", 42.3628, -71.0842)), ([42.3628, -71.0842], True))

    def test_a_sources_point_far_from_its_own_address_is_replaced(self):
        s = MagicMock()
        s.get.return_value = state(("349 WASHINGTON STREET, MALDEN, MA, 02148", 42.4275, -71.0689))
        near, far = ev(*ZEBRA), ev("Zebra Annex", ZEBRA[1], 42.4648, -70.9512)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_pass([feed("Guide", near, far)], s, os.path.join(d, "c.json")), 1)
        self.assertEqual((near["lat"], far["lat"]), (ZEBRA[2], 42.4275))

    def test_a_curated_venue_is_not_looked_up(self):
        s = MagicMock()
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_pass([feed("Guide", ev("Symphony Hall", "301 Massachusetts Ave, Boston"))],
                                           s, os.path.join(d, "c.json")), 0)
        s.get.assert_not_called()

    def test_ticketmasters_area_point_is_replaced(self):
        s = MagicMock()
        s.get.return_value = census("349 WASHINGTON ST, MALDEN, MA, 02148")
        e = ev(ZEBRA[0], ZEBRA[1], 42.36, -71.06)
        with tempfile.TemporaryDirectory() as d:
            self.run_pass([feed("Ticketmaster", e)], s, os.path.join(d, "c.json"))
        self.assertEqual((e["lat"], e["lng"]), (42.4, -71.1))

    def test_a_word_in_the_title_does_not_beat_the_street_address(self):
        s = MagicMock()
        s.get.return_value = census("395 MAIN ST, STONEHAM, MA, 02180", lat=42.4801, lng=-71.0995)
        e = ev("Zebra Stage", "395 Main St, Stoneham, MA 02180", name="Holiday Pops at Symphony Hall: a tribute")
        with tempfile.TemporaryDirectory() as d:
            self.run_pass([feed("Zebra Stage", e)], s, os.path.join(d, "c.json"))
        self.assertEqual(G.resolve_event_geo(e)["lat"], 42.4801)

    def test_the_service_being_down_stops_the_pass_and_is_not_remembered(self):
        s = MagicMock()
        s.get.side_effect = OSError("down")
        events = [ev(f"Room {n}", f"{n} Main St, Malden") for n in range(1, 9)]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            self.assertEqual(self.run_pass([feed("Guide", *events)], s, path), 0)
            self.assertEqual(s.get.call_count, 6)  # both services, three times
            with open(path) as f:
                self.assertEqual(json.load(f), {})


class Sharing(unittest.TestCase):
    def learn(self, *events, others=1, known=ZEBRA, source="The Guide"):
        P.share_places([feed(f"Feed {n}", ev(*known)) for n in range(others)] + [feed(source, *events)])
        return events[0]

    def test_a_name_gets_the_pin_and_address(self):
        for name in ("Zebra Dance Hall (Malden)", "The Zebra Dance Hall", "Zebra Dance Hall, Malden, MA"):
            e = self.learn(ev(name))
            self.assertEqual((e["lat"], e["address"]), (ZEBRA[2], ZEBRA[1]), name)

    def test_an_address_is_shared_even_without_a_pin(self):
        e = self.learn(ev("Zebra Dance Hall"), known=ZEBRA[:2])
        self.assertEqual((e.get("lat"), e["address"]), (None, ZEBRA[1]))

    def test_the_same_name_in_another_town_or_far_away_keeps_its_place(self):
        self.assertNotIn("address", self.learn(ev("Zebra Dance Hall (Quincy)")))
        self.assertNotIn("address", self.learn(ev("Zebra Dance Hall", None, 42.2529, -71.0023), others=6))

    def test_one_in_every_town_needs_the_town(self):
        hall = ("Masonic Hall (Malden)", "12 Main St, Malden", 42.427, -71.069)
        self.assertNotIn("address", self.learn(ev("Masonic Hall"), known=hall))
        self.assertEqual(self.learn(ev("Masonic Hall (Malden)"), known=hall)["address"], hall[1])

    def test_one_word_names_need_three_sources(self):
        known = ("Zebrahaus",) + ZEBRA[1:]
        self.assertNotIn("lat", self.learn(ev("Zebrahaus"), others=2, known=known))
        self.assertEqual(self.learn(ev("Zebrahaus"), others=3, known=known)["address"], ZEBRA[1])

    def test_two_places_under_one_name_are_not_shared(self):
        results = [feed("A", ev("Zebra Dance Hall", None, 42.40, -71.10)), feed("B", ev("Zebra Dance Hall", None, 42.35, -71.05)),
                   feed("C", ev("Zebra Dance Hall"))]
        P.share_places(results)
        self.assertNotIn("lat", results[2]["events"][0])

    def test_real_addresses_and_corners_are_kept(self):
        for own in ("351 Washington Street, Malden", "Hanover + Cross Streets, Boston", "Washington St, Malden"):
            self.assertEqual(self.learn(ev("Zebra Dance Hall", own))["address"], own)

    def test_a_venue_out_of_state_is_left_alone(self):
        self.assertNotIn("lat", self.learn(ev("Zebra Dance Hall", "Portsmouth, NH")))

    def test_no_venue_is_read_from_the_title(self):
        e = self.learn(ev("The Guide", name="Holiday Party at Zebra Dance Hall", venue_unknown=True))
        self.assertEqual((e["venue"], e["address"], "venue_unknown" in e), ("Zebra Dance Hall", ZEBRA[1], False))
        e = self.learn(ev("The Guide", name="Party at Zebra Dance Hall's annex", venue_unknown=True))
        self.assertEqual(e["venue"], "The Guide")

    def test_messy_addresses_are_tidied(self):
        for messy, clean in (("253 Summer St,, Boston", "253 Summer St, Boston"),
                             ("777 Boylston St, Boston, MA 02116)", "777 Boylston St, Boston, MA 02116"),
                             ("27 Columbus Ave, Boston, MA 02116, USA, Boston", "27 Columbus Ave, Boston, MA 02116")):
            self.assertEqual(P._tidy(messy), clean)


class WholePass(unittest.TestCase):
    def test_checked_addresses_reach_the_library_feeds(self):
        s = MagicMock()
        s.get.return_value = census(None)
        library, hall = ev("Thomas Crane Public Library"), ev("Masonic Hall")
        with tempfile.TemporaryDirectory() as d:
            P.apply([feed("Quincy Library (kids)", library, hall)], s, d)
        self.assertEqual(library["address"], "40 Washington St, Quincy, MA 02169")
        self.assertNotIn("address", hall)

    def test_every_checked_address_can_be_looked_up(self):
        for venue, address in P.CHECKED_ADDRESSES.items():
            parts = P.street_address(address)
            self.assertTrue(parts and parts["town"] and parts["zip"], venue)
            self.assertTrue(P.venue_key(venue)[0], venue)

    def test_neighbours_in_one_building_keep_their_shared_pin(self):
        events = [ev(f"Shop {w}", "55 Boylston St, Chestnut Hill", 42.32, -71.17, pin_from_address=True) for w in ("A", "B", "C", "D")]
        self.addCleanup(G.flag_shared_source_points, [])
        self.assertEqual(G.flag_shared_source_points([feed("Guide", *events)]), 0)

    def test_curly_apostrophes_find_the_curated_venue(self):
        self.assertIn("13 Brattle St", G.resolve_event_geo({"venue": "Lou’s"})["address"])


    def test_first_parish_dorchester_is_not_in_harvard_square(self):
        self.assertIsNone(G.resolve_event_geo({"venue": "First Parish Dorchester"}))
        self.assertIn("Church St", G.resolve_event_geo({"venue": "First Parish Church"})["address"])


class Ticketing(unittest.TestCase):
    def test_fields_make_one_address(self):
        self.assertEqual(scrapers._ticketing_address("100 Legends Way", "Boston", "02114"), "100 Legends Way, Boston, MA 02114")
        for street, city in ((None, "Boston"), ("TD Garden", "Boston"), ("100 Legends Way", None)):
            self.assertIsNone(scrapers._ticketing_address(street, city, "02114"))


if __name__ == "__main__":
    unittest.main()
