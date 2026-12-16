"""Engines ported from nyc_events (#364 withfriends, #366 run cards, #374 pools.events, #377 bandzoogle, #385 guide-linked
Eventbrite organizers, #386 trivia company listings), on Boston's helpers."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scrapers  # noqa: E402
import importlib.util


def _script(name):
    """Load scripts/<name>.py by path: putting scripts/ on sys.path would let scripts/test_scrapers.py shadow
    tests/test_scrapers.py during discovery."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


discover_eventbrite = _script("discover_eventbrite")

TODAY = datetime.now(scrapers.EASTERN).date()


def _soup(text):
    return BeautifulSoup(text, "html.parser")


def _local(e):
    return datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)


def _md(d):
    return f"{d.strftime('%B')} {d.day}, {d.year}"


class RunDatesTest(unittest.TestCase):
    def test_runs_and_plain_text(self):
        self.assertEqual(scrapers._run_dates("December 11, 2026-January 17, 2027"),
                         (datetime(2026, 12, 11).date(), datetime(2027, 1, 17).date()))
        self.assertEqual(scrapers._plain_run_text("Wed Jan 13th – Sat Jan 16, 2027"), "January 13 - January 16, 2027")
        self.assertEqual(scrapers._stage_clock("7:30pm - $129"), (19, 30))
        self.assertEqual(scrapers._stage_clock("6-8pm"), (18, 0))


class RunCardsTest(unittest.TestCase):
    def test_upcoming_opens_on_a_day_without_time_running_is_on_view_closed_is_gone(self):
        soon, later = TODAY + timedelta(days=20), TODAY + timedelta(days=40)
        started, ends = TODAY - timedelta(days=5), TODAY + timedelta(days=9)
        gone = TODAY - timedelta(days=30)
        card = '<div class="show"><h3>{n}</h3><p>{a} - {b}</p><a href="/show/{s}/">Info</a></div>'
        page = "".join([card.format(n="Soon", a=_md(soon), b=_md(later), s="soon"),
                        card.format(n="Running", a=_md(started), b=_md(ends), s="running"),
                        card.format(n="Old", a=_md(gone), b=_md(gone + timedelta(days=3)), s="old")])
        with mock.patch.object(scrapers, "fetch_soup", return_value=_soup(page)):
            got = scrapers.scrape_run_cards("https://t.org/season/", None, "T Theatre", "1 Main St, Lowell, MA",
                                            r"^/show/[^/]+/?$")
        soon_e, running = got
        self.assertEqual((soon_e["name"], soon_e["date"], soon_e["url"]), ("Soon", soon.isoformat(), "https://t.org/show/soon/"))
        self.assertNotIn("T", soon_e["date"])  # a day without a time: "Time TBA"
        self.assertIsNone(running["date"])
        self.assertTrue(running["_exhibition"])
        self.assertEqual(running["_closes"], ends.isoformat())
        self.assertEqual(len(got), 2)

    def test_no_links_is_a_layout_change(self):
        with mock.patch.object(scrapers, "fetch_soup", return_value=_soup("<p>nothing</p>")), self.assertRaises(RuntimeError):
            scrapers.scrape_run_cards("https://t.org/", None, "T", None, r"^/show/")

    def test_engine_bakes_in_arguments(self):
        run = scrapers._engine(scrapers.scrape_run_cards, venue="T", address=None, link_re=r"^/show/")
        self.assertEqual(run.__name__, "scrape_run_cards")
        with mock.patch.object(scrapers, "fetch_soup", return_value=_soup("<p>x</p>")), self.assertRaises(RuntimeError):
            run("https://t.org/", None)


class BostonPlaywrightsTest(unittest.TestCase):
    def test_every_performance_with_its_time(self):
        a, b = TODAY + timedelta(days=10), TODAY - timedelta(days=2)
        page = (f'<h2>roswell</h2><div class="accordion-block"><ul><li class="accordion-item"><h4>Description</h4>'
                f'<a href="/ct/roswell">More</a></li><li class="accordion-item"><h4>Performance Schedule</h4>'
                f'<p>{a:%A}, {a:%B} {a.day} at 7pm*</p><p>{a:%A}, {a:%B} {a.day} @ 2pm</p><p>{b:%A}, {b:%B} {b.day} at 8:00pm</p>'
                f'</li></ul></div>')
        with mock.patch.object(scrapers, "fetch_soup", return_value=_soup(page)):
            got = scrapers.scrape_boston_playwrights("https://www.bostonplaywrights.org/our-26-27-season", None)
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour) for e in got], [("Roswell", a, 19), ("Roswell", a, 14)])
        self.assertEqual(got[0]["url"], "https://www.bostonplaywrights.org/ct/roswell")


class PoolsTest(unittest.TestCase):
    def test_film_on_several_nights(self):
        a, b, gone = TODAY + timedelta(days=2), TODAY + timedelta(days=6), TODAY - timedelta(days=3)

        def said(d, clock):
            return f"{d:%A}, {d:%B} {d.day} – {clock}".upper()
        listing = (f'<a href="/event/1/x/">{a:%a}, {a:%b} {a.day} at 7:30pm thru {b:%b} {b.day}</a><a href="/event/1/x/">X</a>'
                   f'<a href="/event/2/y/">{a:%a}, {a:%b} {a.day} at 5pm</a>')
        pages = {
            "/o/s/": listing,
            "/event/1/x/": json.dumps({"@type": "Event", "name": "X", "offers": [{"price": "6.63"}],
                                       "description": said(gone, "7:30PM") + " " + said(a, "7:30PM") + said(b, "10PM")}),
            "/event/2/y/": json.dumps({"@type": "ScreeningEvent", "name": "Y", "description": ""}),
        }

        def fetch(url, ua):
            body = pages[url.split("pools.events")[1]]
            return _soup(body if body.startswith("<a") else f'<script type="application/ld+json">{body}</script>')
        with mock.patch.object(scrapers, "fetch_soup", side_effect=fetch):
            got = scrapers.scrape_pools_org("https://pools.events/o/s/", None, "S", "1 Main St")
        self.assertEqual([(e["name"], _local(e).date(), _local(e).hour) for e in got], [("X", a, 19), ("X", b, 22), ("Y", a, 17)])
        self.assertEqual(got[0]["price"], "$6.63")


class BandzoogleTest(unittest.TestCase):
    def test_calendar_rows(self):
        a = TODAY + timedelta(days=3)

        def row(name, place, day=a):
            return (f'<tr><td><span class="date-long"><time class="from"><span class="date">{day:%A}, {_md(day)}</span> @ '
                    f'<span class="time">7:00PM</span></time></span></td>'
                    f'<td class="event-name"><span class="text">{name}</span></td>'
                    f'<td class="event-location"><span class="text">{place}</span></td></tr>')
        page = ('<div class="zoogle-feature"><table>' + row("Folk Night", "The Coffeehouse, Somerville, MA")
                + row("Away", "The Burren, Somerville, MA") + row("Past", "", TODAY - timedelta(days=3)) + "</table></div>")
        with mock.patch.object(scrapers, "fetch_soup", return_value=_soup(page)):
            here, away = scrapers.scrape_bandzoogle_calendar("https://x.org/calendar", None, "The Coffeehouse", "1 Elm St")
        self.assertEqual((here["name"], _local(here).date(), _local(here).hour, here["venue"], here["address"]),
                         ("Folk Night", a, 19, "The Coffeehouse", "1 Elm St"))
        self.assertEqual((away["venue"], "address" in away), ("The Burren", False))


SOON = (datetime.now(scrapers.EASTERN) + timedelta(days=3)).strftime("%Y-%m-%d")


def _wf(name, label, time="19:00:00", parts=(), free=False, i=1):
    return {"id": str(i), "name": name, "startTime": f"{SOON} {time}", "description": "<p>Hello <b>there</b></p>",
            "publicPresentation": {"locationLabel": label, "freeEvent": free, "actionUrl": f"/event/{i}/x",
                                   "priceParts": [{"kind": "TEXT", "text": p} for p in parts]}}


def _wf_scrape(events, page='<div data-id="42" data-base-url="/shop"></div>', **kwargs):
    got, resp = mock.Mock(), mock.Mock()
    got.text, got.raise_for_status = page, lambda: None
    resp.json.return_value = {"data": {"business": {"name": "Shop", "events": events}}}
    resp.raise_for_status = lambda: None
    with mock.patch.object(scrapers._SESSION, "get", return_value=got), \
            mock.patch.object(scrapers._SESSION, "post", return_value=resp) as post:
        out = scrapers.scrape_withfriends("https://withfriends.co/shop/events", "ua", **kwargs)
    return out, post


class WithfriendsTest(unittest.TestCase):
    def test_reads_local_time_link_place_and_price(self):
        out, post = _wf_scrape([_wf("Open Mic", "Shop - Boston, MA", parts=["$6.62 - $106.90"])],
                               venue="Shop", address="1 Belgrade Ave, Roslindale, MA 02131")
        self.assertEqual(post.call_args.kwargs["json"]["variables"], {"id": "42"})
        e = out[0]
        self.assertEqual((_local(e).strftime("%Y-%m-%d"), _local(e).hour), (SOON, 19))
        self.assertEqual((e["venue"], e["address"]), ("Shop", "1 Belgrade Ave, Roslindale, MA 02131"))
        self.assertEqual((e["url"], e["price"]), ("https://withfriends.co/event/1/x", "$6.62–$106.90"))
        self.assertIn("Hello", e["description"])

    def test_drops_online_members_only_preorders(self):
        out, _ = _wf_scrape([_wf("Virtual Club", "Online", i=1),
                             _wf("Staff Picks", "Shop - Boston, MA", parts=["Reserved for members"], i=2),
                             _wf("Book 7 Preorder", "Shop - Boston, MA", i=3),
                             _wf("Journal Club", "Shop - Boston, MA", free=True, i=4)])
        self.assertEqual([(e["name"], e["price"]) for e in out], [("Journal Club", "Free")])

    def test_page_without_a_shop_is_an_error(self):
        with self.assertRaises(ValueError):
            _wf_scrape([], page="<title>Not Found</title>")


def _sporcle_page(shows, venues):
    return (f"<script>app.payload = {{}}; app.payload.shows = {json.dumps(shows)}; "
            f"app.payload.venues = {json.dumps(venues)}; app.payload.dayOrder = [];</script>")


def _show(day, **kw):
    return {"day": day, "start_time": "7:00pm", "name": "The Hill Tavern", "sf_type": "Stump Trivia", "venue_id": "v1",
            "venue_page": "/venue/46300/the-hill-tavern", "latitude": "42.36", "longitude": "-71.06", "is_canceled": False,
            "cancel_date": "", "coming_soon": False, "start_text": "", **kw}


class SporcleTest(unittest.TestCase):
    VENUES = [{"id": "v1", "street": "228 Cambridge St", "city": "Boston", "postalcode": "02114"}]

    def test_weekly_shows_with_address_and_cancellations(self):
        today = datetime(2026, 12, 16).date()  # a Wednesday
        page = _sporcle_page([_show("Wednesday", is_canceled=True, cancel_date="Dec 23rd", start_text="Cancelled for Dec 23rd"),
                              _show("Thursday", name="Common Craft", sf_type="Opinionation", start_text="Starting Dec 24, 2026"),
                              _show("Tuesday", name="Pazza", sf_type="Music Quiz", is_canceled=True, cancel_date="Dec 22nd",
                                    start_text="Theme night on Dec 22nd")], self.VENUES)
        got = scrapers.parse_sporcle_shows(page, today=today, weeks=3)
        wed = [e for e in got if e["venue"] == "The Hill Tavern"]
        self.assertEqual([_local(e).date().isoformat() for e in wed], ["2026-12-16", "2026-12-30"])
        self.assertEqual((wed[0]["name"], _local(wed[0]).hour, wed[0]["address"], wed[0]["price"], wed[0]["category"]),
                         ("Stump! Trivia at The Hill Tavern", 19, "228 Cambridge St, Boston, MA 02114", "Free", "gaming"))
        self.assertEqual(wed[0]["url"], "https://www.sporcle.com/venue/46300/the-hill-tavern")
        thu = [_local(e).date().isoformat() for e in got if e["venue"] == "Common Craft"]
        self.assertEqual(thu, ["2026-12-24", "2026-12-31"])
        tue = [e["name"] for e in got if e["venue"] == "Pazza"]
        self.assertEqual(tue, ["Music Quiz Night at Pazza (theme night)", "Music Quiz Night at Pazza", "Music Quiz Night at Pazza"])

    def test_copies_of_trivia_another_source_lists_are_dropped(self):
        results = [
            {"venue": "The Boston Calendar", "events": [
                {"name": "Hump Day Trivia at Dorchester Brewing Company", "venue": "Dorchester Brewing Company",
                 "date": "2026-12-17T00:00:00+00:00"},
                {"name": "Jazz Night", "venue": "The Wellington", "date": "2026-12-17T00:00:00+00:00"}]},
            {"venue": scrapers.SPORCLE_SOURCE, "events": [
                {"name": "Stump! Trivia at Dorchester Brewing Co.", "venue": "Dorchester Brewing Co.", "date": "2026-12-17T00:30:00+00:00"},
                {"name": "Stump! Trivia at Dorchester Brewing Co.", "venue": "Dorchester Brewing Co.", "date": "2026-12-24T00:30:00+00:00"},
                {"name": "Stump! Trivia at The Wellington", "venue": "The Wellington", "date": "2026-12-17T00:00:00+00:00"}]}]
        self.assertEqual(scrapers._drop_sporcle_copies(results), 1)
        self.assertEqual([e["date"][:10] + " " + e["venue"] for e in results[1]["events"]],
                         ["2026-12-24 Dorchester Brewing Co.", "2026-12-17 The Wellington"])

    def test_page_without_shows_is_a_layout_change(self):
        with self.assertRaises(RuntimeError):
            scrapers.parse_sporcle_shows("<html></html>")


class SourcesWiredTest(unittest.TestCase):
    def test_new_sources_and_generic_engines(self):
        names = {v["name"] for v in scrapers.VENUES}
        for n in ("Sporcle Live Trivia (Greater Boston)", "Merrimack Repertory Theatre", "Apollinaire Theatre Company",
                  "Greater Boston Stage Company", "Boston Playwrights' Theatre", "Blue Heron (own calendar)"):
            self.assertIn(n, names)
        for k in ("withfriends", "bandzoogle", "run_cards", "pools"):
            self.assertIn(k, scrapers.GENERIC_SCRAPERS)

    def test_discovered_row_passes_engine_arguments(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"sources": [{"name": "Shop", "url": "https://withfriends.co/shop/events", "scraper": "withfriends",
                                    "kwargs": {"venue": "Shop", "address": "1 Main St", "evil": "x"}}]}, f)
        self.addCleanup(os.remove, f.name)
        wf = mock.Mock(return_value=[])
        with mock.patch.dict(scrapers.GENERIC_SCRAPERS, {"withfriends": wf}):
            src, = scrapers.load_discovered_sources(f.name)
            src["scraper"](src["url"], "ua")
        wf.assert_called_once_with("https://withfriends.co/shop/events", "ua", venue="Shop", address="1 Main St")


class GuideOrganizersTest(unittest.TestCase):
    def _results(self):
        soon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        ev = lambda n, venue="Club", name=None: {"name": name or f"Show {n}", "venue": venue, "date": soon, "category": "music",
                                                  "url": f"https://www.eventbrite.com/e/show-tickets-{1981857176000 + n}?aff=do617"}
        return [{"venue": "Do617", "url": "https://do617.com/", "events": [ev(i) for i in range(1, 6)] + [ev(9, venue="Hall")]},
                {"venue": "Some Org (via Eventbrite)", "url": "https://www.eventbrite.com/o/1", "events": [ev(7)]}]

    def test_three_shows_per_venue_eventbrite_sources_skipped(self):
        shows = discover_eventbrite.guide_shows(self._results())
        asked = []

        def look(eid):
            asked.append(int(eid) - 1981857176000)
            return ("222", "Good Org") if eid.endswith("1") else ("333", "Known")
        orgs = discover_eventbrite.lookup_guide_organizers(shows, have={"333"}, lookup=look, sleep=lambda s: None)
        self.assertEqual(sorted(asked), [1, 2, 3, 9])
        self.assertEqual(set(orgs), {"222"})
        self.assertTrue(orgs["222"]["guide"])

    def test_stops_at_first_refusal(self):
        shows = discover_eventbrite.guide_shows(self._results())
        calls = []
        orgs = discover_eventbrite.lookup_guide_organizers(shows, have=set(), lookup=lambda e: calls.append(e) or None,
                                                           sleep=lambda s: None)
        self.assertEqual((len(calls), dict(orgs)), (1, {}))


if __name__ == "__main__":
    unittest.main()
