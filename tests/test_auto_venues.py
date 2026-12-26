"""Pages for venues nobody has pinned by hand (auto_venues.py), and who puts an event on (hosts.py)."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auto_venues as A  # noqa: E402
import hosts as H  # noqa: E402

BAR = {"venue": "Wally's NOOK", "address": "65 Thayer St, Boston, MA 02118", "lat": 42.34287, "lng": -71.06564}


def ev(**kw):
    return {**BAR, "name": "Trivia", "url": "https://example.com/1", **kw}


class Places(unittest.TestCase):
    def test_a_name_a_street_address_and_a_location(self):
        self.assertEqual(A.place_of(ev())[3], "65 Thayer St")
        for bad in (dict(address=""), dict(address="Boston, MA"), dict(lat=None), dict(lat=40.7, lng=-74.0), dict(venue="65 Thayer St"),
                    dict(venue="Thayer St"), dict(venue="Private residence"), dict(venue="Maya's Apartment"), dict(venue="RSVP for address"), dict(venue="Location TBA"),
                    dict(address="65 Thayer St Apt 4B, Boston, MA"), dict(venue="Corner of Mass Ave & Prospect St"), dict(venue="Roxbury Health Clinic"),
                    dict(_venue_unknown=True), dict(url="https://partiful.com/e/abc"), dict(_source_venue="Ticketmaster Boston")):
            self.assertIsNone(A.place_of(ev(**bad)), bad)

    def find(self, *events, known="/no/such/file"):
        return {v.get("slug") or "pin:" + v["pin"][4]: len(v["events"]) for v in A.find(list(events), known)}

    def test_where_it_is(self):
        def about(**kw):
            [spot] = A.find([ev(**kw)], "/no/such/file")
            return A.area_name(spot), A.address_of(spot), A.city_of(spot)
        self.assertEqual(about(), ("South End", "65 Thayer St, Boston, MA", "boston"))
        self.assertEqual(about(address="349 Washington St, Malden, MA", lat=42.4302, lng=-71.0745), ("", "349 Washington St, Malden, MA", "other"))
        self.assertEqual(about(address="949 Commonwealth Ave, Boston, MA", lat=42.3515, lng=-71.1182)[0], "Allston", "not Brookline, across the street")

    def test_one_place_spelled_several_ways_is_one_page(self):
        self.assertEqual(self.find(ev(), ev(venue="Wally's Nook Boston"), ev(venue="wally’s Nook", lat=42.3431)), {"wallys-nook": 3})
        malden = dict(address="349 Washington St, Malden, MA", lat=42.4302, lng=-71.0745)
        self.assertEqual(self.find(ev(venue="Jouvay Night Club", **malden), ev(venue="Jouvey Night Club", **malden)), {"jouvay-night-club": 2})
        self.assertEqual(self.find(ev(), ev(venue="Corner Bookshop")), {"wallys-nook": 1, "corner-bookshop": 1}, "two places at one address")

    def test_a_pinned_venue_takes_over_its_other_spellings(self):
        self.assertEqual(self.find(ev(venue="Lilypad Music Room", address="1353 Cambridge St, Cambridge, MA", lat=42.3737, lng=-71.1008)), {"pin:The Lilypad": 1})

    def test_two_places_with_one_name(self):
        self.assertEqual(self.find(ev(), ev(), ev(address="20 Elm Ave, Somerville, MA", lat=42.3950, lng=-71.1220)), {"wallys-nook": 2, "wallys-nook-20-elm-ave": 1})

    def test_a_page_keeps_its_address(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "known.json")
            v = dict(A.find([ev()], path)[0], auto=True)
            A.remember({"wallys-nook": v}, "2026-12-25", path)
            self.assertEqual(A.known_slugs(path), {"wallys-nook"})
            self.assertEqual(self.find(ev(venue="Wally's Nook & Games"), known=path), {"wallys-nook": 1}, "a longer name now, the same page")
            A.remember({}, "2027-06-01", path)
            self.assertEqual(A.known_slugs(path), {"wallys-nook"}, "a quiet place is still known")
            A.remember({"lilypad-hall": dict(v, slug="lilypad-hall", name="Lilypad Hall", lat=42.3737, lng=-71.1008, street="1353 Cambridge St")}, "2027-06-01", path)
            self.assertEqual(A.known_slugs(path), {"wallys-nook"}, "pinned by hand since: its followers move there")
            A.remember({}, "2028-06-01", path)
            self.assertEqual(A.known_slugs(path), set())
            with open(path, "w", encoding="utf-8") as f:
                f.write("[]")
            self.assertEqual(A.known_slugs(path), set())


class Hosts(unittest.TestCase):
    def test_where_the_name_comes_from(self):
        self.assertEqual(H.hosts_of({"url": "https://www.meetup.com/jp-board-gamers/events/1/"}),
                         {"jp-board-gamers": ("JP Board Gamers", "https://www.meetup.com/jp-board-gamers/")})
        self.assertEqual(H.hosts_of({"url": "https://www.meetup.com/abc/events/1/", "host": "A Better Name"})["abc"][0], "A Better Name")
        self.assertEqual(H.hosts_of({"url": "https://www.meetup.com/meetup-group-ssvjxnol/events/1/"}), {}, "no name to show")
        self.assertEqual(H.hosts_of({"url": "https://posh.vip/e/x", "host": "Perreo Fénix"}), {"perreo-fenix": ("Perreo Fénix", "")})
        self.assertEqual(H.hosts_of({"description": "Hosted by Mewton Trainers on Niantic Campfire (12 going)."}), {"mewton-trainers": ("Mewton Trainers", "")})
        self.assertEqual(H.hosts_of({"url": "https://eventbrite.com/e/1"}, {"venue": "Rose Gold (via Eventbrite)", "url": "https://www.eventbrite.com/o/rose-gold-119000001"}),
                         {"rose-gold": ("Rose Gold", "https://www.eventbrite.com/o/119000001")})
        for nobody in ({}, {"host": "Boston"}, {"host": "Personal"}, {"host": "🎉"}):
            self.assertEqual(H.hosts_of(nobody), {}, nobody)

    def test_copies_of_an_event_keep_all_their_hosts(self):
        a = {"_hosts": {"one": ("One", "")}}
        for i in ("two", "three", "four"):
            H.merge(a, {"_hosts": {i: (i.title(), "")}})
        self.assertEqual(list(a["_hosts"]), ["one", "two", "three"])

    def test_one_group_on_two_sites(self):
        from scrapers import EASTERN
        t = dt.datetime.now(EASTERN) + dt.timedelta(days=1)
        event = lambda n, slug, name: {"name": f"E{n}", "_time": t, "venue": "Some Place", "_hosts": {slug: (name, "")}}  # noqa: E731
        evs = [event(1, "mitoc", "MITOC"), event(2, "bostonclub", "Bostonclub"), event(3, "boston-club", "Boston Club"), event(4, "bostonclub", "Bostonclub"),
               event(5, "some-place", "Some Place")]
        got = H.group_index([(t.date(), evs)], {})
        self.assertEqual({s: (g["name"], len(g["events"]), g["also"]) for s, g in got.items()},
                         {"mitoc": ("MITOC", 1, []), "bostonclub": ("Boston Club", 3, ["boston-club"])}, "the venue itself isn't a group")
        self.assertEqual(evs[2]["_groups"], [("bostonclub", "Boston Club")])

    def test_a_group_with_nothing_coming_up_is_still_known(self):
        with tempfile.TemporaryDirectory() as d:
            path, hand = os.path.join(d, "cache", "seen.json"), os.path.join(d, "hand.json")
            with open(hand, "w", encoding="utf-8") as f:
                json.dump({"quiet-pogo": {"name": "Quiet/Central PoGO", "line": "Pokémon GO group · A Square", "campfire": "quiet"}, "the-burren": {"name": "A venue"}}, f)
            page = lambda slug, **kw: {"venue": f"Meetup group: {slug}", "url": f"https://www.meetup.com/{slug}/events/", "events": [], **kw}  # noqa: E731
            sources = [page("slow-hikers"), page("Chess-Fans", venue="Meetup: Chess Fans Club"), page("busy", events=[{"name": "x"}]), page("broken", error="HTTP 500"),
                       page("meetup-group-ssvjxnol"), {"venue": "A Bar", "url": "https://www.eventbrite.com/o/a-bar-119000001", "events": []}]
            live = {"mitoc": {"slug": "mitoc", "name": "MITOC", "url": "https://mitoc.example/", "events": [{"name": "Hike", "venue": "Blue Hills"}], "also": ["m-i-t-oc"]}}
            ask = lambda groups, day, src=(): H.with_quiet(groups, {}, src, day, path, hand)  # noqa: E731
            got = ask(live, "2027-01-01", sources)
            self.assertEqual({s: (g["name"], len(g["events"])) for s, g in got.items()},
                             {"mitoc": ("MITOC", 1), "quiet-pogo": ("Quiet/Central PoGO", 0), "slow-hikers": ("Slow Hikers", 0), "chess-fans": ("Chess Fans Club", 0)})
            self.assertEqual(got["quiet-pogo"]["line"], "Pokémon GO group · A Square")
            got = ask({}, "2027-06-01")   # its events have run out
            self.assertEqual((got["mitoc"]["name"], got["mitoc"]["url"], got["mitoc"]["line"], got["mitoc"]["events"]), ("MITOC", "https://mitoc.example/", "Group · at Blue Hills", []))
            self.assertEqual(got["mitoc"]["also"], ["m-i-t-oc"], "its other address still works")
            self.assertNotIn("mitoc", ask({}, "2028-06-01"), "a year without an event")
            with open(path, "w", encoding="utf-8") as f:
                f.write("[1]")
            self.assertEqual(set(ask({}, "2028-06-01")), {"quiet-pogo"})

    def test_a_club_goes_by_the_name_we_know_it_under(self):
        with tempfile.TemporaryDirectory() as d:
            hand = os.path.join(d, "hand.json")
            with open(hand, "w", encoding="utf-8") as f:
                json.dump({"quiet-pogo": {"name": "Quiet/Central PoGO", "campfire": "quiet"}}, f)
            self.assertEqual(H._club_slug("The Quiet Square Trainers", hand), "quiet-pogo")
            self.assertEqual(H._club_slug("Quieter Trainers", hand), "quieter-trainers")


if __name__ == "__main__":
    unittest.main()
