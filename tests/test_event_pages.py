"""One page per event (/e/<slug>/) for Google's event results."""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_pages  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://www.wickedbostonevents.com"
ISO = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d[+-]\d\d:\d\d)?")


def _ev(title, days, hour, **kw):
    t = (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    e = {"title": title, "venue": kw.pop("venue", "The Sinclair"), "date": t.astimezone(timezone.utc).isoformat(),
         "url": kw.pop("url", f"https://tickets.example/{title.lower().replace(' ', '-')}/{days}"), "_time": t}
    e.update(kw)
    return e


def _sample():
    return [
        _ev("Late Show", 1, 20, price="$25", category="music"),
        _ev("Late Show", 2, 20, price="$25", category="music"),
        _ev("Jazz Night", 1, 22, venue="Wally's Cafe", description="A night of jazz.", category="music"),
        _ev("Far Off Show", 75, 20),
        _ev("Matinee", 3, 14, film_only=True),
    ]


def _ld(html):
    return [json.loads(b.replace("<\\/", "</"))
            for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


class EventPagesTest(unittest.TestCase):
    def setUp(self):
        self.events = _sample()
        self.pages = event_pages.event_page_index(self.events)

    def _page(self, title):
        return next(p for p in self.pages.values() if p["events"][0]["title"] == title)

    def test_one_page_per_series_within_the_window(self):
        titles = sorted(p["events"][0]["title"] for p in self.pages.values())
        self.assertEqual(titles, ["Jazz Night", "Late Show"])  # no far-off show, no movie showtime
        self.assertEqual(len(self._page("Late Show")["events"]), 2)

    def test_slug_is_stable_and_readable(self):
        e = self._page("Late Show")["events"][0]
        slug = event_pages.event_slug(e)
        self.assertTrue(slug.startswith("late-show-the-sinclair-"))
        self.assertEqual(slug, event_pages.event_slug(dict(e, date="2030-01-01")))

    def test_page_markup_and_source_button(self):
        page = self._page("Late Show")
        html = event_pages.render_event_page(page, SITE)
        events = [b for b in _ld(html) if b.get("@type") == "Event"]
        self.assertEqual(len(events), 2)
        for ev in events:
            self.assertRegex(ev["startDate"], ISO)
            self.assertEqual(ev["url"], f"{SITE}/e/{page['slug']}/")
            self.assertTrue(ev["offers"]["url"].startswith("https://tickets.example/"))
            self.assertEqual(ev["offers"]["price"], "25")
            self.assertNotEqual(ev["location"]["address"].get("addressLocality"), "Other")
        self.assertIn('class="go" href="https://tickets.example/', html)
        self.assertIn("check there before you go", html)
        self.assertIn(f'<link rel="canonical" href="{SITE}/e/{page["slug"]}/">', html)

    def test_write_pages_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "e", "old-event-abc123")
            os.makedirs(stale)
            with mock.patch.object(event_pages, "_live_urls", return_value=None):  # on GitHub it reads the live sitemap
                paths = event_pages.write_event_pages(d, self.events, SITE)
            self.assertFalse(os.path.exists(stale))
            self.assertEqual(len(paths), 2)
            for p in paths:
                self.assertTrue(os.path.isfile(os.path.join(d, p, "index.html")))
            day = self.events[0]["_time"].date().isoformat()
            with open(os.path.join(d, "e", day, "index.html"), encoding="utf-8") as f:
                day_html = f.read()
            self.assertIn('content="noindex, follow"', day_html)
            self.assertIn("Late Show", day_html)

    def test_a_bad_character_stops_no_page(self):
        self.events[0]["about"] = "The social where music is the prior\ud835"
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(event_pages, "_live_urls", return_value=None):
                paths = event_pages.write_event_pages(d, self.events, SITE)
            self.assertEqual(len(paths), 2)
            for p in paths:
                self.assertTrue(os.path.isfile(os.path.join(d, p, "index.html")))

    def test_cap_and_past_dates(self):
        self.assertEqual(len(event_pages.event_page_index(self.events, max_pages=1)), 1)
        later = self.events[0]["_time"] + timedelta(hours=3)
        pages = event_pages.event_page_index(self.events, now=later)
        late = [p for p in pages.values() if p["events"][0]["title"] == "Late Show"]
        self.assertEqual(len(late[0]["events"]), 1)


class PageContentTest(unittest.TestCase):
    """What a page tells a visitor beyond the listing: end time, the T, and what's around it."""

    @classmethod
    def setUpClass(cls):
        t = lambda days, hour: (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
        until = lambda days, hour: t(days, hour).astimezone(timezone.utc).isoformat()
        sinclair, burren = "The Sinclair", "Club Passim"  # both Harvard Square
        cls.events = [
            _ev("Late Show", 1, 20, category="music", end=until(1, 22), about="A long night of new songs from old friends.",
                page_image="https://img.example/band.jpg", url="https://sinclair.example/events/one"),
            _ev("Late Show", 3, 20, category="music", url="https://sinclair.example/events/two"),
            _ev("Acoustic Set", 2, 19, category="music", url="https://sinclair.example/events/three"),
            _ev("Early Songs", 1, 18, venue=burren, category="music", url="https://passim.example/events/a1"),
            _ev("Late Jam", 1, 23, venue=burren, category="music", url="https://passim.example/events/a2"),
            _ev("Same Time Trio", 1, 20, venue=burren, category="music", url="https://passim.example/calendar/"),
            _ev("Salem Late Set", 1, 23, venue="Far Room Test Hall", category="music", lat=42.5218, lng=-70.8967, address="1 Test St, Salem, MA"),
            _ev("Jo Testman Quintet", 4, 20, venue="Far Room Test Hall", category="music", lat=42.5218, lng=-70.8967, address="1 Test St, Salem, MA"),
            _ev("Jo Testman Quintet | Late Set", 5, 22, category="music"),
            _ev("Irish Session", 5, 18, category="music"),
        ]
        cls.pages = event_pages.event_page_index(cls.events)
        cls.around = event_pages.Around(cls.pages)
        cls.html = cls._html("Late Show")

    @classmethod
    def _named(cls, name):
        return next(p for p in cls.pages.values() if p["events"][0]["title"] == name)

    @classmethod
    def _html(cls, name):
        return event_pages.render_event_page(cls._named(name), SITE, cls.around)

    def _section(self, start, end="<h2>"):
        return self.html.split(start, 1)[1].split(end, 1)[0]

    def test_facts(self):
        self.assertIn("52 Church St", self.html)
        self.assertIn("8 PM – 10 PM", self.html)
        self.assertIn("A long night of new songs", self.html)
        self.assertIn('class="ev-hero" src="https://img.example/band.jpg"', self.html)
        event = next(b for b in _ld(self.html) if b.get("@type") == "Event")
        self.assertIn("T22:00:00", event["endDate"])
        self.assertEqual(event["image"], ["https://img.example/band.jpg"])

    def test_the_t(self):
        self.assertIn("<dt>The T</dt>", self.html)
        self.assertIn('<span class="rt rRed">Red</span> Harvard', self.html)
        self.assertEqual(event_pages.stations_near((42.3564, -71.0624))[0][:2], ("Park Street", ["Red", "Green-B", "Green-C", "Green-D", "Green-E"]))
        self.assertIn("Green B C D E", event_pages._lines_html(["Red", "Green-B", "Green-C", "Green-D", "Green-E"]))
        self.assertEqual(event_pages.stations_near((42.5225, -70.8959))[0][:2], ("Salem", ["Commuter Rail"]))
        self.assertNotIn(["Commuter Rail"], [x[1] for x in event_pages.stations_near((42.3480, -71.0980))])  # Lansdowne, by Kenmore
        self.assertEqual(event_pages.stations_near(None), [])

    def test_map_is_centered_on_the_place(self):
        tiles = re.findall(r"tile\.openstreetmap\.org/16/(\d+)/(\d+)\.png.*?50% \+ (-?\d+)px\);top:(-?\d+)px", self.html)
        self.assertTrue(any(int(left) <= 0 < int(left) + 256 and int(top) <= 120 < int(top) + 256 for _x, _y, left, top in tiles))
        self.assertIn("openstreetmap.org/copyright", self.html)

    def test_a_page_without_a_photo_opens_with_the_map(self):
        html = self._html("Acoustic Set")
        self.assertIn('class="ev-map top"', html)
        self.assertNotIn("Getting there", html)
        self.assertIn("Getting there", self.html)

    def test_no_pin_from_a_neighborhood(self):
        self.assertIsNone(event_pages._pin(_ev("Fair", 1, 12, venue="Harvard Square")))

    def test_what_is_around(self):
        before, after = self._section("Make a night of it").split("After, close by")
        self.assertIn("Early Songs", before)
        self.assertIn("Late Jam", after)
        self.assertNotIn("Salem Late Set", before + after)
        self.assertIn("Acoustic Set", self._section("Also at The Sinclair"))
        self.assertIn("Same Time Trio", self._section("Similar that night", "</ul>"))
        self.assertIn("Far Room Test Hall", self._html("Jo Testman Quintet | Late Set").split("More dates for Jo Testman Quintet", 1)[1])
        self.assertNotIn("More dates for", self._html("Irish Session"))

    def test_chips(self):
        chips = self._section('class="chips"', "</ul>")
        self.assertIn('href="../../cambridge/"', chips)

    def test_the_venue_page_and_what_the_place_is(self):
        import venue_info
        import venue_pages

        events = [_ev("Quiet Show", 1, 20), _ev("Loud Show", 2, 20, description="Bring earplugs.")]
        venue_pages.venue_index(events)
        pages = event_pages.event_page_index(events)
        html = {p["events"][0]["title"]: event_pages.render_event_page(p, SITE) for p in pages.values()}
        line = venue_info.info_for("the-sinclair")["about"]
        for title, page in html.items():
            self.assertIn('<a href="../../venues/the-sinclair/">The Sinclair</a>', page)
            self.assertIn("All events at The Sinclair", page)
            self.assertIn("neighborhoods/harvard-square/", page)
            self.assertEqual(page.count(line), 1, title)
        quiet, loud = html["Quiet Show"], html["Loud Show"]
        self.assertLess(quiet.index(line), quiet.index("<dt>Where"))   # no description: the place comes first
        self.assertGreater(loud.index(line), loud.index("<dt>Where"))

    def test_at_place(self):
        for venue, place in (("Main Stage, City Winery Boston", "City Winery Boston"), ("Sinclair", "The Sinclair"),
                             ("The Middle East - Upstairs", "Middle East - Upstairs"), ("Mr Dooleys", "Mr. Dooley's"),
                             ("Boston Common Frog Pond", "Boston Common")):
            self.assertTrue(event_pages._at_place(venue, place), venue)
        for venue, place in (("AMC Boston Common 19", "Boston Common"), ("The Westin Copley Place, Boston", "Copley Square"),
                             ("The Wellington", "The Well (Tremont St)"), ("The Sinclair", ""), ("", "The Sinclair")):
            self.assertFalse(event_pages._at_place(venue, place), venue)

    def test_every_guide_linked_exists(self):
        from template import HUBS

        for slug in set(event_pages._GUIDES.values()) | set(event_pages._CITY_GUIDES):
            self.assertIn(slug, HUBS)

    def test_share_sends_the_organizers_link(self):
        self.assertIn('data-share="https://sinclair.example/events/one"', self.html)
        self.assertIn('data-share=""', self._html("Same Time Trio"))  # its link is the venue's calendar: our page says more
        events = [dict(p["events"][0]) for p in self.pages.values()]
        event_pages.tag_pages(events, self.pages)
        share = {e["title"]: e["_share_page"] for e in events}
        self.assertTrue(share["Same Time Trio"])
        self.assertFalse(share["Late Show"])

    def test_own_link(self):
        for url in ("https://www.passim.org/live-music/events/jo-testman/", "https://dice.fm/event/6aac70d1", "https://x.example/shows/?eid=TWL1484845"):
            self.assertTrue(event_pages.own_link(url), url)
        for url in ("", None, "https://www.lilypadinman.com/", "https://x.example/calendar/", "https://x.example/shows?month=2027-01",
                    "https://www.google.com/search?q=Late+Show+Boston"):
            self.assertFalse(event_pages.own_link(url), url)
        self.assertFalse(event_pages.own_link("https://x.example/lineup", {"https://x.example/lineup": 2}))

    def test_unchanged_pages_are_identical(self):
        self.assertEqual(self.html, event_pages.render_event_page(self._named("Late Show"), SITE, event_pages.Around(self.pages)))


class IndexNowNewEventsTest(unittest.TestCase):
    def test_new_event_urls_join_the_ping(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import ping_indexnow

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".cache"))
            with open(os.path.join(d, ".cache", "indexnow_new_urls.txt"), "w") as f:
                f.write(f"{SITE}/e/new-show-abc123/\nhttps://elsewhere.example/x/\n")
            old_root, ping_indexnow.ROOT = ping_indexnow.ROOT, d
            try:
                payload = ping_indexnow.build_payload()
            finally:
                ping_indexnow.ROOT = old_root
        self.assertIn(f"{SITE}/e/new-show-abc123/", payload["urlList"])
        self.assertNotIn("https://elsewhere.example/x/", payload["urlList"])


if __name__ == "__main__":
    unittest.main()
