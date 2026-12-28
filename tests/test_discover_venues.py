"""Venue discovery (Boston settings): ranking aggregator-only venues, finding their sites, checking probes."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))
import discover_venues as dv  # noqa: E402
import probe_source  # noqa: E402
import scrapers  # noqa: E402

NOW = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)


def _ev(name, venue, days, **kw):
    return {"name": name, "venue": venue, "date": (NOW + timedelta(days=days)).isoformat(), "url": "https://x.test/e", **kw}


def _aggregator(name, events, filler=20):
    return {"venue": name, "events": events + [_ev(f"Filler {i}", f"Filler Venue {i}", 3) for i in range(filler)]}


class BostonSettings(unittest.TestCase):
    def test_names(self):
        self.assertEqual(dv.norm("The Sinclair (Cambridge, MA)"), "sinclair")
        self.assertEqual(dv.norm("House of Blues Boston"), "house of blues")
        self.assertEqual(dv.norm("Club Passim - Boston"), "club passim")
        self.assertEqual(dv.norm("Lizard Lounge"), "lizard lounge")

    def test_placeholders(self):
        for raw in ("TBA", "Cambridge (RSVP for address)", "Online", "Boston", "Jamaica Plain"):
            self.assertTrue(dv._GENERIC_VENUE.match(raw) or dv._GENERIC_VENUE.match(dv.norm(raw)), raw)

    def test_guesses(self):
        g = dv._guesses({"key": dv.norm("Club Passim")})
        self.assertIn("https://clubpassim.com/", g)
        self.assertIn("https://clubpassimboston.com/", g)
        self.assertTrue(all(u.endswith(".com/") for u in g))

    def test_area(self):
        self.assertTrue(dv._in_region((42.3601, -71.0589)))    # downtown
        self.assertTrue(dv._in_region((42.3736, -71.1097)))    # Cambridge
        self.assertTrue(dv._in_region((42.5195, -70.8967)))    # Salem
        self.assertTrue(dv._in_region((42.6159, -70.6620)))    # Gloucester (Cape Ann)
        self.assertFalse(dv._in_region((41.8240, -71.4128)))   # Providence
        self.assertFalse(dv._in_region((42.2626, -71.8023)))   # Worcester

    def test_addresses(self):
        self.assertTrue(dv._address_outside_region("1 Sabin St, Providence, RI 02903"))
        self.assertTrue(dv._address_outside_region("2 Southbridge St, Worcester, MA 01608"))
        self.assertFalse(dv._address_outside_region("1 Boylston St, Boston, MA 02116"))
        self.assertFalse(dv._address_outside_region("32 Derby Sq, Salem, MA 01970"))
        self.assertTrue(dv.page_outside_region("Portsmouth, NH 03801"))
        self.assertFalse(dv.page_outside_region("47 Palmer St, Cambridge, MA 02138"))

    def test_no_dice_reader_here(self):
        self.assertEqual(dv.dice_venues("ua"), {})


class Rank(unittest.TestCase):
    def test_ranks_by_distinct_shows_and_skips_covered_and_outside(self):
        club = [_ev(f"Night {i}", "Club Uno", i % 30 + 1, url=f"https://clubuno.test/e{i}") for i in range(20)]
        musical = [_ev("Same Musical", "Big Theatre", d) for d in range(1, 40)]
        covered = [_ev("Jazz", "Covered Room", 2)]
        far = [_ev(f"Show {i}", "Providence Hall", 3, lat=41.8240, lng=-71.4128) for i in range(30)]
        sources = [_aggregator("AllEvents Boston", club + musical + covered + far),
                   {"venue": "Covered Room", "events": [_ev("Jazz", "Covered Room", 2)]}]
        ranked = dv.rank(sources, now=NOW)
        names = [c["name"] for c in ranked]
        self.assertEqual(names[0], "Club Uno")
        self.assertNotIn("Covered Room", names)
        self.assertNotIn("Providence Hall", names)
        big = next(c for c in ranked if c["key"] == "big theatre")
        self.assertEqual(big["shows"], 1)

    def test_ticketweb_links_kept(self):
        evs = [_ev("A", "Room", 2, url="https://www.ticketweb.com/event/a-room-tickets/123?x=1")]
        cand = next(c for c in dv.rank([_aggregator("AllEvents Boston", evs)], now=NOW) if c["key"] == "room")
        self.assertEqual(cand["ticketweb_events"], ["https://www.ticketweb.com/event/a-room-tickets/123"])


class Probe(unittest.TestCase):
    def test_verify(self):
        cand = {"sample": [{"name": "Harold Night: Rewind!", "date": "2026-11-24T00:00:00+00:00"}]}
        found = [{"name": "Harold Night - Rewind", "date": "2026-11-24T00:00:00+00:00"},
                 {"name": "New Show", "date": "2026-11-25T00:00:00+00:00", "price": "$5"}]
        self.assertEqual(dv.verify(found, cand)["matched"], 1)

    def test_only_engines_this_site_has_are_tried(self):
        html = ('<a href="https://www.ticketweb.com/venue/sonia-cambridge-ma/435615">t</a>'
                '<a href="https://dice.fm/venue/x-abc1">d</a>'
                '<div class="elfsight-app-37a80710-aeb6-4589-8153-83f70b603bb0"></div>')
        kinds = {k for k, _, _ in dv.platforms(SimpleNamespace(text=html, url="https://club.test/"))}
        self.assertIn("ticketweb_venue", kinds)
        tried = []
        dv.try_candidates([("dice_venue", "https://dice.fm/venue/1", {}), ("html_cards", "https://x.test", {})],
                          {"sample": [], "events": 1, "name": "X"}, "ua", NOW, tried)
        self.assertEqual(tried, [])  # neither reader exists in this repo

    def test_venue_name_goes_to_whatever_the_engine_calls_it(self):
        self.assertEqual(dv._kwargs("wix", {"name": "Room"}, {}), {"default_venue": "Room"})
        self.assertEqual(dv._kwargs("elfsight", {"name": "Room"}, {"widget_id": "w"}),
                         {"widget_id": "w", "default_venue": "Room"})
        self.assertEqual(dv._kwargs("ical", {"name": "Room"}, {}), {})


class DiscoveredFile(unittest.TestCase):
    def _write(self, d, data):
        path = os.path.join(d, "discovered_sources.json")
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def test_reads_list_and_sources_layouts(self):
        row = {"name": "Room (own calendar)", "url": "https://room.test/events", "scraper": "squarespace"}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(scrapers.load_discovered_sources(self._write(d, [row]))), 1)
            rows = scrapers.load_discovered_sources(self._write(d, {"sources": [row], "pending": [
                {"name": "P", "url": "https://p.test", "scraper": "ical"}]}))
        self.assertEqual([r["name"] for r in rows], ["Room (own calendar)"])

    def test_extra_arguments_are_baked_in(self):
        calls = []
        real = scrapers.GENERIC_SCRAPERS["elfsight"]
        fake = lambda url, ua, widget_id, default_venue=None: calls.append((widget_id, default_venue)) or [
            {"name": "Party", "venue": "x"}]
        scrapers.GENERIC_SCRAPERS["elfsight"] = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                rows = scrapers.load_discovered_sources(self._write(d, {"sources": [
                    {"name": "W", "url": "https://w.test/cal", "scraper": "elfsight",
                     "kwargs": {"widget_id": "abc", "default_venue": "W", "evil": 1}, "venue_name": "W Bar"},
                    {"name": "No widget", "url": "https://n.test/cal", "scraper": "elfsight"}]}))
        finally:
            scrapers.GENERIC_SCRAPERS["elfsight"] = real
        self.assertEqual([r["name"] for r in rows], ["W"])
        self.assertEqual(rows[0]["scraper"]("https://w.test/cal", "ua"), [{"name": "Party", "venue": "W Bar"}])
        self.assertEqual(calls, [("abc", "W")])

    def test_flyer_probe_adds_to_sources_layout(self):
        result = {"found": True, "name": "New", "url": "https://new.test/events", "scraper": "ical",
                  "default_category": "music", "website": "https://new.test/"}
        with tempfile.TemporaryDirectory() as d:
            path = self._write(d, {"sources": [], "pending": [{"url": "https://old.test/events"}], "excluded": []})
            self.assertTrue(probe_source.apply(result, path))
            self.assertFalse(probe_source.apply({**result, "url": "https://old.test/events"}, path))
            with open(path) as f:
                data = json.load(f)
        self.assertEqual([r["url"] for r in data["sources"]], ["https://new.test/events"])

    def test_add_pending_skips_known_and_outside(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write(d, {"sources": [], "pending": [],
                                   "excluded": [{"url": "https://old.test/events", "from_website": "https://old.test/"}]})
            hit = {"found": True, "url": "https://new.test/events", "scraper": "squarespace", "kwargs": {},
                   "matched": 3, "own_events": 5, "extra": 2, "with_description": 1, "with_price": 0}
            results = [{"name": "New", "website": "https://new.test/", "website_how": "OpenStreetMap", "probe": hit},
                       {"name": "Old", "website": "https://old.test/", "website_how": "x",
                        "probe": {**hit, "url": "https://old.test/events"}},
                       {"name": "Far", "website": "https://far.test/", "website_how": "x",
                        "probe": {**hit, "url": "https://far.test/e", "outside": True}},
                       {"name": "Nowhere", "probe": {"found": False, "tried": []}}]  # no website: no url
            self.assertEqual(dv.add_pending(results, path), 1)
            with open(path) as f:
                pending = json.load(f)["pending"]
        # squarespace can't be told the venue here, so the row names it for the scrape loop
        self.assertEqual([(p["venue"], p.get("venue_name")) for p in pending], [("New", "New")])

    def test_committed_file_loads(self):
        with open(scrapers.DISCOVERED_SOURCES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(scrapers.load_discovered_sources()), len(scrapers._discovered_rows(data)))


class Render(unittest.TestCase):
    """What a page reveals once its JavaScript has run (no browser needed for these checks)."""

    def test_requests_that_point_at_readable_feeds(self):
        reqs = ["https://club.test/wp-json/tribe/events/v1/events?page=2&per_page=10",
                "https://calendar.google.com/calendar/ical/abc%40group.calendar.google.com/public/basic.ics",
                "https://core.service.elfsight.com/p/boot/?page=https%3A%2F%2Fclub.test&w=37a80710-aeb6-4589-8153-83f70b603bb0",
                "https://www.eventbrite.com/api/v3/organizers/12345678901/events/?status=live",
                "https://www.google-analytics.com/g/collect?v=2"]
        f = dv.render_findings("https://club.test/calendar", "<html></html>", reqs)
        got = {(k, u) for k, u, _ in f["candidates"]}
        self.assertIn(("tribe", "https://club.test/wp-json/tribe/events/v1/events"), got)
        self.assertIn(("ical", reqs[1]), got)
        self.assertIn(("elfsight", "https://club.test/calendar"), got)
        self.assertIn(("eventbrite_org", "https://www.eventbrite.com/o/12345678901"), got)  # the page scrape_eventbrite_org reads
        self.assertEqual(len(f["candidates"]), 4)

    def test_rendered_html_links_and_structured_data(self):
        html = ('<a href="https://www.ticketweb.com/event/band-room-tickets/14284444">t</a>'
                '<script type="application/ld+json">{"@type" : "MusicEvent", "name": "Band"}</script>')
        f = dv.render_findings("https://club.test/", html, [])
        self.assertEqual(f["ticketweb_events"], ["https://www.ticketweb.com/event/band-room-tickets/14284444"])
        self.assertEqual(f["jsonld_events"], 1)
        self.assertIn("TicketWeb", f["links_to"])

    def test_spots_a_sites_own_event_feed(self):
        page = "https://honeys.nyc/"
        self.assertTrue(dv._looks_like_event_api("https://backend.honeys.nyc/api/events/?preset=marketing", "application/json", page))
        self.assertTrue(dv._looks_like_event_api("https://club.test/api/calendar-events?calId=x", "application/json", "https://club.test/"))
        self.assertFalse(dv._looks_like_event_api("https://backend.honeys.nyc/api/wines/", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://backend.honeys.nyc/api/events/", "text/html", page))
        self.assertFalse(dv._looks_like_event_api("https://mpc2-prod-28.a.run.app/events?cee=no", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://honeys.nyc/_serverless/analytics-reporter/facebook/event",
                                                  "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://spothero.com/v1/events/?destination_id=1", "application/json", page))
        self.assertFalse(dv._looks_like_event_api("https://capig.acehotel.com/events/abc", "application/json",
                                                  "https://acehotel.com/"))

    def test_report_says_what_a_person_should_do(self):
        self.assertEqual(dv._tickets_via({"links_to": ["DICE"], "event_api": ["https://x.test/api/events/"],
                                          "needs_browser": 12}),
                         "DICE, its own JSON feed https://x.test/api/events/, needs a browser (12 events once rendered)")
        self.assertEqual(dv._tickets_via({}), "-")



class Covered(unittest.TestCase):
    def test_name_variants_of_scraped_venues_count_as_covered(self):
        c = dv._Covered()
        c.update(dv.norm(n) for n in ["S.O.B.'s (Sounds of Brazil)", "Fiction Bar/Cafe", "Dizzy's Club", "Berlin Under A"])
        for n in ["SOB's", "Fiction", "Dizzy's Club At Jazz At Lincoln Center", "Berlin"]:
            self.assertIn(dv.norm(n), c, n)
        for n in ["Good Room", "The Bell House", "Club"]:
            self.assertNotIn(dv.norm(n), c, n)

if __name__ == "__main__":
    unittest.main()


class OsmKinds(unittest.TestCase):
    def test_hit_on_a_feed_we_already_read_is_not_reported(self):
        from unittest import mock
        import scrapers
        place = {"name": "Book Shop", "website": "https://bookshop.example/", "coords": None}
        feed = "https://www.eventbrite.com/api/v3/organizers/1/events/"
        hit = {"found": True, "scraper": "eventbrite_org", "url": feed, "kwargs": {}, "own_events": 4,
               "matched": 0, "extra": 4, "with_description": 0, "with_price": 0, "sample": [], "tried": []}
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(osm_kinds="bookstores", top=10, workers=1, dry_run=True,
                                   report=os.path.join(tmp, "r.md"), json_out=os.path.join(tmp, "r.json"))
            with mock.patch.object(dv, "osm_kind_places", return_value=[place]), \
                    mock.patch.object(scrapers, "_ALL_VENUES", [{"name": "Book Shop", "url": feed}]), \
                    mock.patch.object(dv, "load_discovered", return_value={}), \
                    mock.patch.object(dv, "probe_place", return_value=dict(hit)):
                self.assertEqual(dv.main_osm_kinds(args), 0)
            with open(args.json_out) as f:
                out = json.load(f)
        self.assertFalse(out[0]["probe"]["found"])
        self.assertIn("already read", out[0]["probe"]["tried"][-1])

    def test_unknown_kind_is_refused(self):
        self.assertEqual(dv.main_osm_kinds(SimpleNamespace(osm_kinds="zoos")), 2)

    def test_places_from_cached_osm(self):
        from unittest import mock
        els = {"elements": [
            {"lat": 42.36, "lon": -71.06, "tags": {"name": "Trident", "website": "tridentbookscafe.com",
                                                   "addr:housenumber": "338", "addr:street": "Newbury Street",
                                                   "addr:city": "Boston"}},
            {"lat": 42.36, "lon": -71.06, "tags": {"name": "Trident again", "website": "https://tridentbookscafe.com/x"}},
            {"center": {"lat": 42.4, "lon": -71.1}, "tags": {"name": "No city", "website": "https://nocity.example",
                                                             "addr:street": "Elm St"}},
            {"tags": {"name": "No site"}}]}
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".cache"))
            with open(os.path.join(tmp, ".cache", "osm_boston_bookstores.json"), "w") as f:
                json.dump(els, f)
            os.utime(f.name, (time.time(),) * 2)   # saved now, also when the tests run as of another day (tests_on_date.py)
            with mock.patch.object(dv, "ROOT", tmp):
                out = dv.osm_kind_places(["bookstores"])
        self.assertEqual([p["name"] for p in out], ["Trident", "No city"])
        self.assertEqual(out[0]["website"], "https://tridentbookscafe.com")
        self.assertEqual(out[0]["address"], "338 Newbury Street, Boston, MA")
        self.assertEqual(out[1]["address"], "Elm St")   # no state added without a city
        self.assertEqual(out[1]["coords"], (42.4, -71.1))
