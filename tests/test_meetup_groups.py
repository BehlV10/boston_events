"""Meetup groups from meetup_groups.json become their own sources (port of nyc_events#93)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402
import template  # noqa: E402
import venue_places  # noqa: E402
import venues_geo  # noqa: E402


class MeetupGroupSources(unittest.TestCase):
    def test_committed_list_loads_and_is_registered(self):
        groups = scrapers._load_meetup_groups()
        self.assertGreaterEqual(len(groups), 20)
        names = {v["name"] for v in scrapers._ALL_VENUES}
        self.assertIn(f"Meetup group: {groups[0][0]}", names)

    def test_hand_listed_groups_and_bad_slugs_are_skipped(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"groups": [{"slug": "boston-hiking", "category": "outdoors"},
                                  {"slug": "new-group", "category": "art"},
                                  {"slug": "../evil"}]}, f)
        self.addCleanup(os.unlink, f.name)
        orig = scrapers.MEETUP_GROUPS_FILE
        try:
            scrapers._load_meetup_groups.__defaults__ = (f.name,)
            srcs = scrapers.meetup_group_sources([{"url": "https://www.meetup.com/boston-hiking/events/"}])
        finally:
            scrapers._load_meetup_groups.__defaults__ = (orig,)
        self.assertEqual([(s["name"], s["default_category"], s["scraper"]) for s in srcs],
                         [("Meetup group: new-group", "art", scrapers.scrape_meetup_group)])

    def test_one_group_page_parses(self):
        if os.environ.get("NETWORK_TESTS") != "1":
            self.skipTest("set NETWORK_TESTS=1 to fetch a live group page")
        evs = scrapers.scrape_meetup_group("https://www.meetup.com/bostonuke/events/", scrapers.UA_CHROME)
        self.assertTrue(evs)


class LibraryBranch(unittest.TestCase):
    """Dec 22, 2026: Cambridge Dev Lab's meetups showed as "Cambridge Public Library (Cambridge)", linked to a Google
    search listing every branch. Meetup gives the street address, which says which branch it is."""
    MAIN = "Cambridge Public Library (Main Library)"

    def scrape(self, venue):
        when = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
        state = {"Venue:1": venue, "Event:1": {
            "status": "ACTIVE", "eventType": "PHYSICAL", "title": "Coding Meetup", "dateTime": when,
            "eventUrl": "https://www.meetup.com/g/events/1/", "venue": {"__ref": "Venue:1"}}}
        page = json.dumps({"props": {"pageProps": {"__APOLLO_STATE__": state}}})
        html = f'<script id="__NEXT_DATA__" type="application/json">{page}</script>'
        with mock.patch.object(scrapers._SESSION, "get", return_value=mock.Mock(text=html)):
            return scrapers.scrape_meetup_group("https://www.meetup.com/g/events/", scrapers.UA_CHROME)

    def named(self, venue, address=None):
        e = {"venue": venue, "address": address}
        venue_places.name_library_branches([{"venue": "Meetup", "events": [e]}])
        return e["venue"]

    def test_group_meeting_at_the_main_library(self):
        events = self.scrape({"name": "Cambridge Public Library", "address": "449 Broadway", "city": "Cambridge"})
        self.assertEqual(events[0]["address"], "449 Broadway, Cambridge")
        venue_places.name_library_branches([{"venue": "Meetup group: g", "events": events}])
        self.assertEqual(events[0]["venue"], self.MAIN)

    def test_town_is_not_repeated_after_a_full_address(self):
        for street, city, shown in (
                ("681 Massachusetts Ave, Arlington, MA 02476, USA", "Arlington", "681 Massachusetts Ave, Arlington, MA 02476"),
                ("438 Main St, Hyannis, MA 02601, USA", "Barnstable", "438 Main St, Hyannis, MA 02601"),
                ("826 Cambridge St", "Cambridge", "826 Cambridge St, Cambridge")):
            self.assertEqual(self.scrape({"name": "Colette", "address": street, "city": city})[0]["address"], shown)
        self.assertNotIn("address", self.scrape({"name": "Colette", "address": "", "city": "Arlington"})[0])

    def test_branch_comes_from_the_address_only(self):
        self.assertEqual(self.named("Cambridge Public Library", "449 Broadway, Cambridge, MA 02138"), self.MAIN)
        self.assertEqual(self.named("Cambridge Public Library (Cambridge)", "48 Sixth Street, Cambridge"),
                         "Cambridge Public Library (O'Connell Branch)")
        for venue, address in (("Cambridge Public Library (Cambridge)", None),
                               ("Cambridge Public Library", "1 Other St, Cambridge"),
                               ("Cambridge Public Library (Valente Branch)", "449 Broadway, Cambridge"),
                               ("Harvard Book Store (Cambridge Public Library)", "449 Broadway, Cambridge")):
            self.assertEqual(self.named(venue, address), venue)

    def test_map_link_names_the_street_address(self):
        address = venues_geo.resolve_event_geo({"venue": self.MAIN})["address"]
        self.assertTrue(template._maps_link(self.MAIN, "cambridge", address).endswith(
            "query=Cambridge%20Public%20Library%20%28Main%20Library%29%2C%20449%20Broadway%2C%20Cambridge%2C%20MA"))
        self.assertTrue(template._maps_link("The Sinclair", "cambridge", "52 Church St, Cambridge").endswith(
            "query=The%20Sinclair%2C%20Cambridge%2C%20MA"))

    def test_map_popup_gets_the_address_with_its_state(self):
        for address, shown in (("449 Broadway, Cambridge", "449 Broadway, Cambridge, MA"),
                               ("297 Harvard St, Brookline, MA 02446, USA, Brookline", "297 Harvard St, Brookline, MA 02446"),
                               ("301 Massachusetts Ave, Boston", "301 Massachusetts Ave, Boston, MA"),
                               ("", ""), (None, "")):
            self.assertEqual(template._map_address({"address": address}), shown)
        when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        page = template.render_page([{"venue": "Meetup", "url": "https://www.meetup.com/g/", "events": [
            {"name": "Coding Meetup", "venue": self.MAIN, "date": when, "url": "https://www.meetup.com/g/events/1/"}]}])
        self.assertIn('data-address="449 Broadway, Cambridge, MA"', page)
        self.assertIn("address: li.dataset.address", page)


if __name__ == "__main__":
    unittest.main()
