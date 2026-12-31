"""/exhibitions/: museum and gallery shows read from each venue's own page (exhibitions.py, shared with nyc_events)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bs4 import BeautifulSoup  # noqa: E402

import exhibitions as ex  # noqa: E402

TODAY = date(2026, 12, 20)


class ParseRunTests(unittest.TestCase):
    CASES = {
        "Oct 4, 2026 – Jan 31, 2027": (date(2026, 10, 4), date(2027, 1, 31)),
        "12 November – 16 January 2027": (date(2026, 11, 12), date(2027, 1, 16)),
        "October 4–31, 2026": (date(2026, 10, 4), date(2026, 10, 31)),
        "8 Nov - 20 Dec 2026": (date(2026, 11, 8), date(2026, 12, 20)),
        "Thursday, November 12 – Saturday, January 16, 2027": (date(2026, 11, 12), date(2027, 1, 16)),
        "11.12.26 – 01.16.27": (date(2026, 11, 12), date(2027, 1, 16)),
        "November 12, 2026 to February 22, 2027": (date(2026, 11, 12), date(2027, 2, 22)),
        "Through January 24": (None, date(2027, 1, 24)),
        "Extended through January 30, 2027 Friends November 14, 2026 – January 30, 2027": (date(2026, 11, 14), date(2027, 1, 30)),
        "Opens March 12, 2027": (date(2027, 3, 12), None),
        "Jul 31, 2026–Summer 2027": (date(2026, 7, 31), date(2027, 8, 31)),
        "Through February 2027": (None, None),  # no day: never read the "20" of 2027 as one
        "Ongoing": (None, None),
    }

    def test_cases(self):
        for text, want in self.CASES.items():
            with self.subTest(text=text):
                self.assertEqual(ex.parse_run(text, TODAY), want)


class ExtractTests(unittest.TestCase):
    PAGE = """<html><body><header><nav><a href="/exhibitions/nav">Nav Through Jan 1, 2027</a></nav></header>
      <article><a href="/exhibitions/palace"><header class="thumb_header"><h1>Palace of Desire</h1>
        <h2><span>Ground Floor</span> <time>Through February 20, 2027</time></h2></header>
        <img src="/img/palace.jpg"></a></article>
      <article><a href="/exhibitions/wade"><h3>WADE GUYTON</h3><h4>Sculpture</h4><p>through January 23, 2027</p>
        <p>450 Harrison Ave Boston</p></a></article>
      <article><a href="/exhibitions/la"><h3>Her Trail</h3><p>through January 30, 2027</p><p>Santa Monica Boulevard Los Angeles</p></a></article>
      <article><a href="/exhibitions/old"><h3>Old Show</h3><p>March 1 – April 2, 2026</p></a></article>
      <article><a href="/exhibitions/next"><h3>Next Show</h3><p>January 8 – February 13, 2027</p></a></article>
      <article><a href="/exhibitions/far"><h3>Far Show</h3><p>May 8 – June 19, 2027</p></a></article>
      <article><a href="https://othermuseum.org/exhibitions/x"><h3>Elsewhere</h3><p>Through March 1, 2027</p></a></article>
      <article><a href="/exhibitions/dated"><h3>Nora Kapfer</h3><h4>January 7</h4><p>January 7 – February 6, 2027</p></a></article>
    </body></html>"""

    def setUp(self):
        self.cards = ex.extract(BeautifulSoup(self.PAGE, "html.parser"), "https://g.example/exhibitions", today=TODAY)
        self.by_url = {c["url"].rsplit("/", 1)[1]: c for c in self.cards}

    def test_cards_in_headers_are_read_and_nav_is_not(self):
        self.assertIn("palace", self.by_url)
        self.assertNotIn("nav", self.by_url)
        self.assertEqual(self.by_url["palace"]["title"], "Palace of Desire")
        self.assertEqual(self.by_url["palace"]["end"], "2027-02-20")
        self.assertEqual(self.by_url["palace"]["image"], "https://g.example/img/palace.jpg")

    def test_two_headings_make_artist_and_title(self):
        self.assertEqual(self.by_url["wade"]["title"], "WADE GUYTON: Sculpture")

    def test_a_date_heading_is_not_part_of_the_title(self):
        self.assertEqual(self.by_url["dated"]["title"], "Nora Kapfer")

    def test_links_to_other_sites_are_skipped(self):
        self.assertNotIn("x", self.by_url)

    def test_keep(self):
        kept = {k for k, c in self.by_url.items() if ex.keep(c, TODAY)}
        self.assertEqual(kept, {"palace", "wade", "la", "next", "dated"})

    def test_archive_dates_are_not_read_as_this_year(self):
        old = {"url": "https://g.example/uta-barth", "start": "2027-01-21", "end": "2027-02-28",
               "text": "Uta Barth January 21 - February 28, 1995"}
        self.assertEqual(ex.parse_run(old["text"], TODAY), (date(1995, 1, 21), date(1995, 2, 28)))
        self.assertFalse(ex.keep(old, TODAY))  # an older snapshot read it as 2027
        yearless = {"url": "https://g.example/erika-somogyi-verdant-dream-2025", "start": "2026-11-01",
                    "end": "2026-12-20", "text": "Verdant Dream November 1 - December 20"}
        self.assertFalse(ex.keep(yearless, TODAY))

    def test_only_nyc_and_skip(self):
        venue = {"name": "G", "only_nyc": True}
        self.assertTrue(ex.in_town({"text": "Eunnam Hong Nov 11, 2026 – Jan 9, 2027 Boston"}, venue))
        self.assertFalse(ex.in_town({"text": "Shota Nakamura Oct 30, 2026 – Jan 9, 2027 Brussels"}, venue))
        self.assertFalse(ex.in_town({"text": "Wilfrid Almendra December 11, 2026 Saint-Étienne"}, venue))
        self.assertFalse(ex.in_town({"text": "Touring Exhibitions Nov. 28, 2026"}, {"skip": "Touring"}))

    def test_shows_in_other_cities_are_dropped(self):
        venue = {"name": "G", "address": "450 Harrison Ave, Boston, MA 02118"}
        self.assertFalse(ex.in_town(self.by_url["la"], venue))
        self.assertTrue(ex.in_town(self.by_url["wade"], venue))
        self.assertTrue(ex.in_town(self.by_url["palace"], venue))
        self.assertFalse(ex.in_town({"text": "Pedro Reyes MoMA PS1, New York, USA"}, venue))
        self.assertFalse(ex.in_town({"text": "Her Trail through January 30, 2027 Chelsea, NY"}, venue))


class HoursTests(unittest.TestCase):
    def test_parse_and_text(self):
        spec = "Mo,Tu,Th,Su 10:00-17:00; Fr,Sa 10:00-21:00"
        h = ex.parse_hours(spec)
        self.assertEqual(h[0], [(600, 1020)])
        self.assertEqual(h[4], [(600, 1260)])
        self.assertNotIn(2, h)
        self.assertEqual(ex.hours_text(spec), "Mon–Tue, Thu, Sun 10am–5pm · Fri–Sat 10am–9pm")
        self.assertEqual(ex.hours_text(ex.TYPICAL_GALLERY_HOURS), "Tue–Sat 10am–6pm")


class CollectAndEventsTests(unittest.TestCase):
    def setUp(self):
        self.venues = {"venues": [
            {"name": "Gallery A", "kind": "gallery", "page": "https://a.example/exhibitions", "hood": "SoWa",
             "address": "450 Harrison Ave, Boston, MA 02118", "free": True},
            {"name": "Big Museum", "kind": "museum", "page": "https://m.example/ex", "manual": True,
             "hours": "Mo-Su 10:00-17:00", "hood": "Upper East Side"},
        ], "shows": [
            {"venue": "Big Museum", "title": "Old Masters", "url": "https://m.example/ex/old", "start": None, "end": "2027-02-01"},
            {"venue": "Big Museum", "title": "Closed Show", "url": "https://m.example/ex/c", "start": None, "end": "2026-12-01"},
        ]}
        self.snap = {"venues": {"Gallery A": {"shows": [
            {"title": "Jane Doe: Paintings", "url": "https://a.example/exhibitions/jane", "start": "2027-01-08", "end": "2027-02-13"},
            {"title": "Jane Doe: Paintings", "url": "https://a.example/exhibitions/jane-2", "start": "2027-01-08", "end": "2027-02-13"},
        ]}}}

    def test_collect_merges_dedupes_and_drops_closed(self):
        shows = ex.collect(self.snap, self.venues, TODAY)
        self.assertEqual([s["title"] for s in shows], ["Jane Doe: Paintings", "Old Masters"])
        self.assertEqual(shows[0]["hood"], "SoWa")
        self.assertTrue(shows[0]["free"])
        self.assertEqual(shows[1]["hours"], "Mo-Su 10:00-17:00")

    def test_openings_attach_to_their_show(self):
        shows = ex.collect(self.snap, self.venues, TODAY)
        t = datetime(2027, 1, 8, 18, 0)
        dated = [(date(2027, 1, 8), [
            {"name": "Opening reception", "venue": "Gallery A", "url": "https://a.example/o", "_time": t},
            {"name": "Trivia night", "venue": "Gallery A", "url": "https://a.example/t", "_time": t},
        ]), (date(2027, 1, 10), [{"name": "Curator tour: Old Masters", "venue": "The Big Museum", "_time": t}])]
        ex.attach_events(shows, dated, TODAY)
        jane, old = shows
        self.assertEqual([e["name"] for e in jane["events"]], ["Opening reception"])
        self.assertEqual(jane["events"][0]["when"], "Fri, Jan 8, 6pm")
        self.assertEqual([e["name"] for e in old["events"]], ["Curator tour: Old Masters"])

    def test_status_and_run_text(self):
        self.assertEqual(ex.status({"start": "2027-01-08", "end": "2027-02-13"}, TODAY), ("soon", "Opens Jan 8"))
        self.assertEqual(ex.status({"start": None, "end": "2026-12-23"}, TODAY), ("closing", "Closes in 3 days"))
        self.assertEqual(ex.status({"start": "2026-12-18", "end": "2027-06-06"}, TODAY), ("new", "Just opened"))
        self.assertEqual(ex.run_text({"start": "2026-10-04", "end": "2027-01-31"}), "Oct 4, 2026 – Jan 31, 2027")
        self.assertEqual(ex.run_text({"start": None, "end": "2027-02-28", "end_label": "February 2027"}), "Through February 2027")

    def test_refresh_keeps_last_good_list_when_a_page_fails(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path, venues_path = os.path.join(d, "snap.json"), os.path.join(d, "venues.json")
            with open(venues_path, "w") as f:
                json.dump(self.venues, f)
            with open(snap_path, "w") as f:
                json.dump({"fetched_at": "2026-12-01T00:00:00+00:00", "venues": self.snap["venues"]}, f)

            def boom(url):
                raise OSError("403")

            now = datetime(2026, 12, 20, 15, tzinfo=timezone.utc)
            snap = ex.refresh(snap_path, venues_path, now=now, fetch=boom)
            self.assertEqual(len(snap["venues"]["Gallery A"]["shows"]), 2)
            self.assertIn("Gallery A", snap["errors"])
            # fresh enough: not read again
            self.assertEqual(ex.refresh(snap_path, venues_path, now=now, fetch=boom)["fetched_at"], snap["fetched_at"])

    def test_refresh_keeps_a_copy_and_dates_blank_venues(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path, venues_path = os.path.join(d, "snap.json"), os.path.join(d, "venues.json")
            venues = {"venues": [{"name": "Quiet Room", "kind": "gallery", "page": "https://q.example/exhibitions"},
                                 {"name": "Big Museum", "kind": "museum", "page": "https://m.example/ex", "manual": True}],
                      "shows": [{"venue": "Big Museum", "title": "Last One", "url": "https://m.example/ex/1",
                                 "start": None, "end": "2027-01-20"}]}
            with open(venues_path, "w") as f:
                json.dump(venues, f)
            first = datetime(2026, 12, 20, 15, tzinfo=timezone.utc)
            ex.refresh(snap_path, venues_path, now=first, fetch=lambda url: "<p>Back soon</p>")
            os.remove(snap_path)  # the deploy checkout is reset before each build
            later = datetime(2027, 1, 12, 15, tzinfo=timezone.utc)
            snap = ex.refresh(snap_path, venues_path, now=later, fetch=lambda url: "<p>Back soon</p>")
            self.assertEqual(snap["blank_since"], {"Quiet Room": "2026-12-20"})
            self.assertEqual([n for n, _, _ in ex.watch_list(snap, venues, later.date())], ["Quiet Room", "Big Museum"])
            self.assertEqual(ex.watch_list(snap, venues, first.date()), [])

    def test_the_deploy_keeps_the_copy_between_runs(self):
        """.cache/exhibitions.json wasn't in any cache step, so a gallery that couldn't be read fell back to the committed
        list of Dec 22, 2026 and its newer shows left the page."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, ".github", "workflows", "scrape.yml"), encoding="utf-8") as f:
            workflow = f.read()
        kept = os.path.relpath(ex._kept_copy(os.path.join(root, "exhibitions.json")), root)
        self.assertIn(f"path: {kept}\n", workflow)
        self.assertLess(workflow.index(f"path: {kept}\n"), workflow.index("server.py export html"))

    def test_an_unreadable_venue_keeps_what_the_last_run_read(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path, venues_path = os.path.join(d, "snap.json"), os.path.join(d, "venues.json")
            with open(venues_path, "w") as f:
                json.dump({"venues": [{"name": "A", "page": "https://a.example/"}], "shows": []}, f)
            committed = json.dumps({"fetched_at": "2026-12-01T00:00:00+00:00", "venues": {"A": {"shows": [
                {"title": "Old Show", "url": "https://a.example/old", "start": None, "end": "2027-01-24"}]}}})
            with open(snap_path, "w") as f:
                f.write(committed)
            page = '<div><a href="/exhibitions/new">New Show</a><span>December 10, 2026 – February 1, 2027</span></div>'
            ex.refresh(snap_path, venues_path, now=datetime(2026, 12, 20, 15, tzinfo=timezone.utc), fetch=lambda url: page)
            with open(snap_path, "w") as f:   # the next deploy checks the committed file out again
                f.write(committed)

            def boom(url):
                raise OSError("403")

            snap = ex.refresh(snap_path, venues_path, now=datetime(2026, 12, 21, 15, tzinfo=timezone.utc), fetch=boom)
            self.assertEqual([s["title"] for s in snap["venues"]["A"]["shows"]], ["New Show"])

    def test_a_new_venue_is_read_at_once(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path, venues_path = os.path.join(d, "snap.json"), os.path.join(d, "venues.json")
            now = datetime(2026, 12, 20, 15, tzinfo=timezone.utc)
            for names in (["A"], ["A", "B"]):
                with open(venues_path, "w") as f:
                    json.dump({"venues": [{"name": n, "page": f"https://{n}.example/"} for n in names], "shows": []}, f)
                snap = ex.refresh(snap_path, venues_path, now=now, fetch=lambda url: "")
            self.assertEqual(set(snap["venues"]), {"A", "B"})

    def test_titles_that_start_with_a_number(self):
        from bs4 import BeautifulSoup
        html = ('<div><a href="/exhibitions/25th">25th Anniversary Exhibition</a><span>Through Jan 11, 2027</span></div>'
                '<div><a href="/exhibitions/aus">Austrian Masterworks</a><span>Jan 13, 2027 &amp; Onward</span></div>'
                '<div><a href="/exhibitions/x">12 December 2026</a><span>12 December 2026 - 3 January 2027</span></div>')
        got = ex.extract(BeautifulSoup(html, "html.parser"), "https://n.example/exhibitions", None, TODAY)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in got],
                         [("25th Anniversary Exhibition", None, "2027-01-11"), ("Austrian Masterworks", "2027-01-13", None)])

    def test_city_in_a_title_is_not_the_place(self):
        show = {"title": "Selections from the Burger Collection, Hong Kong", "text": "Hong Kong October 23, 2026"}
        self.assertFalse(ex.in_town(show, {}))
        self.assertTrue(ex.in_town(show, {"local": True}))

    def test_months_with_no_days(self):
        self.assertEqual(ex.parse_run("August 2026 - February 2027", TODAY), (date(2026, 8, 1), date(2027, 2, 28)))
        self.assertEqual(ex.parse_run("November - January 2027", TODAY), (date(2026, 11, 1), date(2027, 1, 31)))
        self.assertEqual(ex.parse_run("November 5, 2026 - January 9, 2027", TODAY), (date(2026, 11, 5), date(2027, 1, 9)))

    def test_also_reads_the_upcoming_page(self):
        card = '<div><a href="/exhibitions/{0} ">{0}</a><a href="/exhibitions/{0}">{0}</a><p>{1}</p></div>'
        pages = {"https://g.example/exhibitions": card.format("Now Show", "December 1, 2026 - January 9, 2027"),
                 "https://g.example/exhibitions/upcoming": card.format("Next Show", "January 14 - February 20, 2027")}
        venue = {"name": "G", "page": "https://g.example/exhibitions", "also": ["https://g.example/exhibitions/upcoming"]}
        self.assertEqual([s["title"] for s in ex.scrape_venue(venue, TODAY, pages.__getitem__)], ["Now Show", "Next Show"])
        del pages["https://g.example/exhibitions/upcoming"]
        self.assertEqual([s["title"] for s in ex.scrape_venue(venue, TODAY, pages.__getitem__)], ["Now Show"])

    def test_follow_reads_dates_from_each_show_page(self):
        pages = {"https://f.example/exhibitions": '<a href="/exhibitions/one?utm_source=x">One</a><a href="/exhibitions/one">One</a><a href="/exhibitions/old">Old</a>',
                 "https://f.example/exhibitions/one": "<main><h1>One Show</h1><p>December 1, 2026 - February 7, 2027</p></main>",
                 "https://f.example/exhibitions/old": "<main><h1>Old Show</h1><p>March 1 - April 7, 2024</p></main>"}
        venue = {"name": "F", "page": "https://f.example/exhibitions", "follow": True}
        got = ex.scrape_venue(venue, TODAY, pages.__getitem__)
        self.assertEqual([(s["title"], s["url"], s["end"]) for s in got], [("One Show", "https://f.example/exhibitions/one", "2027-02-07")])

    def test_dates_split_by_tags_and_comments(self):
        from bs4 import BeautifulSoup
        html = ("<div><h2>Blue Rooms</h2><!-- POST BODY --><p>On view <strong>December 4th</strong> through "
                "<strong>January 15th</strong></p></div>")
        got = ex.extract_text(BeautifulSoup(html, "html.parser"), "https://t.example/", TODAY)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in got], [("Blue Rooms", "2026-12-04", "2027-01-15")])

    def test_squarespace_event_card(self):
        from bs4 import BeautifulSoup
        html = ('<article><a href="/exhibitions/blue-hour"><h2>Blue Hour</h2></a><time class="event-date" datetime="2026-12-04">Dec 4</time>'
                ' to <time class="event-date" datetime="2027-01-30">Jan 30</time><a href="/exhibitions/blue-hour?format=ical">ICS</a></article>')
        got = ex.extract(BeautifulSoup(html, "html.parser"), "https://s.example/exhibitions", None, TODAY)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in got], [("Blue Hour", "2026-12-04", "2027-01-30")])

    def test_through_inside_a_title(self):
        self.assertEqual(ex._clean_title("Community Building Through Cookbooks"), "Community Building Through Cookbooks")
        self.assertEqual(ex._clean_title("Jane Doe through January 5"), "Jane Doe")

    def test_small_spaces_and_sparse_areas_make_walks(self):
        def show(venue, lat, **kw):
            return {"venue": venue, "title": venue, "url": "https://x.example/" + venue, "kind": "gallery", "area": "Queens",
                    "hood": "Long Island City", "address": "1 Main St", "lat": lat, "lng": -73.95, "free": True,
                    "start": "2026-11-01", "end": "2027-03-01", **kw}
        shows = [show("A", 40.740), show("B", 40.747, kind="museum", walk=True), show("C", 40.754)]  # 0.8 km apart
        self.assertEqual([len(w["stops"]) for w in ex.walks(shows, TODAY, legs={})], [3])
        shows[1]["walk"] = False  # a big museum is not a stop
        self.assertEqual(ex.walks(shows, TODAY, legs={}), [])
        shows[1]["walk"] = True
        for s in shows:
            s["area"] = "Manhattan"  # galleries are thick there: 0.8 km is too far to join
        self.assertEqual(ex.walks(shows, TODAY, legs={}), [])

    def test_walk_says_it_charges_only_when_we_know(self):
        def walk(**last):
            stops = [{"venue": v, "ll": (40.7, -74 + i / 1000), "address": "1 Main St", "free": True, "shows": []} for i, v in enumerate("ABC")]
            stops[2].update(last)
            return ex.walks_html([{"hood": "H", "label": "", "area": "Manhattan", "stops": stops, "km": 1.0, "minutes": 60, "shows": 3,
                                   "free": all(s["free"] for s in stops), "paid": any(s.get("paid") for s in stops)}])
        self.assertIn("All free", walk())
        unknown = walk(free=False)
        self.assertNotIn("All free", unknown)
        self.assertNotIn("charge entry", unknown)
        self.assertNotIn("entry fee", unknown)
        self.assertIn("Some stops charge entry", walk(free=False, paid=True))

    def test_second_space_is_found_by_its_address(self):
        venue = {"name": "V", "address": "1 First St, New York, NY", "places": [{"match": "uptown", "address": "9 Tenth Ave, New York, NY 10011"}]}
        self.assertIs(ex._place({"title": "Show", "address": "9 Tenth Avenue, New York, NY"}, venue), venue["places"][0])
        self.assertIsNone(ex._place({"title": "Show", "address": "1 First St, New York, NY"}, venue))

    def test_exhibition_leads_skip_venues_we_have(self):
        from scripts import exhibition_leads as leads
        ours = [{"name": "Petzel", "page": "https://www.petzel.com/exhibitions"}, {"name": "56 Henry", "page": "https://56henry.nyc/"}]
        found = [("Petzel Gallery", ""), ("Ellie Rines", "https://56henry.nyc/"), ("New Space", "https://new.example/"), ("New Space", "")]
        self.assertEqual(leads.missing(found, ours), [("New Space", "https://new.example/")])

    def test_page_renders(self):
        shows = ex.collect(self.snap, self.venues, TODAY)
        html = ex.body_html(shows, TODAY)
        self.assertIn("Jane Doe: Paintings", html)
        self.assertIn('data-kind="gallery"', html)
        self.assertIn("Usually Tue–Sat 10am–6pm", html)
        self.assertIn('"@type": "ExhibitionEvent"', ex.json_ld(shows, "https://x.example"))


class TextModeTests(unittest.TestCase):
    def test_small_gallery_page(self):
        page = """<html><body><h2>Current Exhibition</h2><p>December 3-27, 2026</p>
          <p>Opening Reception: Friday, December 4, 5-8pm</p><p>Mira Cantor</p>
          <p>We will be closed December 24 - January 1, 2027</p></body></html>"""
        shows = ex.extract_text(BeautifulSoup(page, "html.parser"), "https://k.example/", TODAY, title_after=True)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in shows], [("Mira Cantor", "2026-12-03", "2026-12-27")])

    def test_title_on_the_same_line(self):
        page = "<html><body><p>Todd Pavlisko | November 6, 2026 - January 19, 2027</p></body></html>"
        shows = ex.extract_text(BeautifulSoup(page, "html.parser"), "https://l.example/", TODAY)
        self.assertEqual(shows[0]["title"], "Todd Pavlisko")


class WalkTests(unittest.TestCase):
    def _show(self, venue, lat, lng, hood="Chelsea", kind="gallery", start="2026-11-01", end="2027-02-01", address=""):
        return {"venue": venue, "title": f"{venue} show", "url": f"https://{venue}.example/", "kind": kind, "hood": hood,
                "lat": lat, "lng": lng, "start": start, "end": end, "address": address or f"5{len(venue)} W 24th St, New York"}

    def test_walk_orders_nearby_galleries(self):
        shows = [self._show("A", 40.7480, -74.0060), self._show("C", 40.7500, -74.0040), self._show("B", 40.7490, -74.0050),
                 self._show("Museum", 40.7495, -74.0045, kind="museum"),
                 self._show("Soon", 40.7491, -74.0051, start="2027-01-20"),
                 self._show("X", 40.7600, -73.9800, hood="Midtown")]
        walks = ex.walks(shows, TODAY)
        self.assertEqual(len(walks), 1)
        names = [st["venue"] for st in walks[0]["stops"]]
        self.assertIn(names, (["A", "B", "C"], ["C", "B", "A"]))   # museums, upcoming shows and lone venues stay out
        self.assertEqual(walks[0]["label"], "W 24th St")
        self.assertLess(walks[0]["km"], 1)

    def test_big_neighbourhood_splits_and_spread_out_one_is_skipped(self):
        shows = [self._show(f"G{i}", 40.745 + i * 0.0005, -74.006) for i in range(12)]
        self.assertEqual([len(w["stops"]) for w in ex.walks(shows, TODAY)], [6, 6])
        far = [self._show(f"F{i}", 40.70 + i * 0.03, -73.95, hood="Brooklyn") for i in range(4)]
        self.assertEqual(ex.walks(far, TODAY), [])

    def test_directions_and_markup(self):
        shows = [self._show(n, 40.748 + i * 0.001, -74.005) for i, n in enumerate("ABC")]
        w = ex.walks(shows, TODAY)
        url = ex.directions_url(w[0]["stops"])
        self.assertTrue(url.startswith("https://www.google.com/maps/dir/?api=1&travelmode=walking&origin="))
        self.assertIn("waypoints=", url)
        html = ex.walks_html(w)
        self.assertIn('id="walks"', html)
        self.assertIn("Walking directions", html)
        self.assertEqual(ex.walks_html([]), "")

    def test_walks_cross_neighborhood_names_but_not_boroughs_and_cut_at_the_gap(self):
        shows = [self._show("N1", 40.7270, -73.9930, hood="NoHo"), self._show("N2", 40.7275, -73.9925, hood="NoHo"),
                 self._show("G1", 40.7300, -73.9950, hood="Greenwich Village"),
                 self._show("Q1", 40.7450, -73.9530, hood="Long Island City", address="5 Jackson Ave, Long Island City, NY 11101")]
        for x in shows:
            x["area"] = ex.area_of(x["address"])
        w = ex.walks(shows, TODAY, legs={})
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["hood"], "NoHo")
        self.assertEqual(w[0]["area"], "Manhattan")
        # two tight rows of galleries 0.45 km apart, ten in all: two walks, cut between the rows
        rows = [self._show(f"A{i}", 40.7400 + i * 0.0003, -74.006) for i in range(5)] + \
               [self._show(f"B{i}", 40.7442 + i * 0.0003, -74.006) for i in range(5)]
        got = [[st["venue"][0] for st in x["stops"]] for x in ex.walks(rows, TODAY, legs={})]
        self.assertEqual(sorted("".join(sorted(set(g))) for g in got), ["A", "B"])

    def test_route_is_shortest_order(self):
        pts = [{"ll": (40.0, -74.0 + d)} for d in (0.0, 0.004, 0.001, 0.003, 0.002)]
        path = ex._route(pts)
        self.assertAlmostEqual(ex._path_km(path), ex._km((40.0, -74.0), (40.0, -73.996)), places=6)

    def test_saved_foot_legs_and_free_flag(self):
        shows = [self._show(n, 40.748 + i * 0.001, -74.005) for i, n in enumerate("ABC")]
        for x in shows:
            x["free"] = True
        w = ex.walks(shows, TODAY, legs={})[0]
        self.assertFalse(w["on_foot"])
        self.assertTrue(w["free"])
        legs = {ex.leg_key(a["ll"], b["ll"]): 400 for a, b in zip(w["stops"], w["stops"][1:])}
        w2 = ex.walks(shows, TODAY, legs=legs)[0]
        self.assertTrue(w2["on_foot"])
        self.assertEqual(w2["km"], 0.8)
        html = ex.walks_html([w2])
        self.assertIn("All free", html)
        self.assertIn("0.5 mi on foot", html)
        shows[1].update(free=False, paid=True)
        html = ex.walks_html(ex.walks(shows, TODAY, legs={}))
        self.assertIn("Some stops charge entry", html)
        self.assertIn("entry fee", html)

    def test_area_of(self):
        self.assertEqual(ex.area_of("508 W 26th St, New York, NY 10001"), "Manhattan")
        self.assertEqual(ex.area_of("481 Van Brunt St, Brooklyn, NY 11231"), "Brooklyn")
        self.assertEqual(ex.area_of("1 Main St, Long Island City, NY 11101"), "Queens")
        self.assertEqual(ex.area_of("250 Bedford Park Blvd W, Bronx, NY 10468"), "The Bronx")
        self.assertEqual(ex.area_of("25 Lowell St, Cambridge, MA 02138"), "Cambridge")
        self.assertEqual(ex.area_of("38 White Street, New York, NY"), "Manhattan")
        self.assertEqual(ex.area_of("80 Border St, East Boston, MA 02128"), "Boston")
        self.assertEqual(ex.area_of(""), "")

    def test_card_naming_another_space_loses_its_pin(self):
        snap = {"venues": {"G": {"shows": [{"title": "Elsewhere", "url": "https://g.example/a", "start": "2026-12-04",
                                            "end": "2027-01-05", "address": "109 Norfolk Street, New York, NY"},
                                           {"title": "Here", "url": "https://g.example/b", "start": "2026-12-04",
                                            "end": "2027-01-05", "address": "523 West 26th Street, New York, NY"}]}}}
        venues = {"venues": [{"name": "G", "kind": "gallery", "page": "https://g.example/",
                              "address": "521 W 26th St, New York, NY 10001", "lat": 40.75, "lng": -74.0}], "shows": []}
        got = {s["title"]: s for s in ex.collect(snap, venues, TODAY)}
        self.assertIsNone(got["Elsewhere"]["lat"])
        self.assertEqual(got["Here"]["lat"], 40.75)   # same street, another number: same building block
        self.assertEqual(got["Here"]["area"], "Manhattan")

    def test_cards_carry_coordinates_for_the_map(self):
        card = ex.card_html(self._show("A", 40.748, -74.005), TODAY)
        self.assertIn('data-lat="40.748"', card)
        self.assertIn('data-venue="A"', card)


class CategoryPlaceAboutTests(unittest.TestCase):
    def test_categories_from_words_and_venue_tags(self):
        v = {"name": "G", "tags": ["photo"]}
        self.assertEqual(ex.categorize({"title": "Night", "about": "Paintings and works on paper from the 1970s"}, v),
                         ["painting", "photo", "drawing"])
        self.assertEqual(ex.categorize({"title": "BFA Thesis Exhibition"}, {"name": "S"}), ["student", "local"])
        self.assertEqual(ex.categorize({"title": "X", "about": "Installation views and press release"}, {"name": "G"}), [])

    def test_place_picks_the_named_site(self):
        snap = {"venues": {"SVA": {"shows": [{"title": "a place called", "url": "https://sva.example/a", "start": "2026-12-04",
                                              "end": "2027-01-05", "text": "a place called SVA Flatiron Gallery"}]}}}
        venues = {"venues": [{"name": "SVA", "kind": "gallery", "page": "https://sva.example/",
                              "places": [{"match": "Flatiron Gallery", "name": "SVA Flatiron Gallery", "address": "133 W 21st St",
                                          "lat": 40.742, "lng": -73.994, "hood": "Chelsea"}]}], "shows": []}
        s = ex.collect(snap, venues, TODAY)[0]
        self.assertEqual((s["site"], s["lat"], s["hood"]), ("SVA Flatiron Gallery", 40.742, "Chelsea"))
        self.assertIn('data-venue="SVA Flatiron Gallery"', ex.card_html(s, TODAY))

    def test_about_from_page_and_venue_blurbs_dropped(self):
        html = '<html><head><meta property="og:description" content="Twelve new paintings exploring memory and the city at night."></head></html>'
        self.assertEqual(ex.about_from_html(html), "Twelve new paintings exploring memory and the city at night.")
        self.assertEqual(ex.about_from_html('<meta name="description" content="This website uses cookies to improve your visit, sorry.">'
                                            '<p>' + "x " * 10 + '</p>'), "")
        blurb = "Gallery G is a contemporary art gallery in New York representing forty artists."
        snap = {"venues": {"G": {"shows": [dict(title=t, url=f"https://g.example/{t}", start="2026-12-01", end="2027-01-30",
                                                about=blurb) for t in ("A", "B")]}}}
        shows = ex.collect(snap, {"venues": [{"name": "G", "kind": "gallery", "page": "https://g.example/"}], "shows": []}, TODAY)
        self.assertEqual([s["about"] for s in shows], ["", ""])

    def test_add_about_reads_each_page_once(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return '<meta property="og:description" content="A survey of ceramics by twelve artists working in clay.">'
        old = {"G": {"shows": [{"url": "https://g.example/a", "about": "Kept from last time, a long description."}]}}
        fresh = {"G": {"shows": [{"url": "https://g.example/a"}, {"url": "https://g.example/b"}]}}
        ex.add_about(fresh, old, fetch, workers=1)
        self.assertEqual(calls, ["https://g.example/b"])
        self.assertEqual(fresh["G"]["shows"][0]["about"], "Kept from last time, a long description.")
        self.assertIn("ceramics", fresh["G"]["shows"][1]["about"])


class PictureTests(unittest.TestCase):
    def test_image_from_a_show_page(self):
        og = '<meta property="og:image" content="{}"><header><img src="/nav.jpg"></header><main><img src="/art.jpg"></main>'
        self.assertEqual(ex.image_from_html(og.format("http://g.example/show.jpg"), "https://g.example/a"), "https://g.example/show.jpg")
        self.assertEqual(ex.image_from_html(og.format("/img/site-logo.png"), "https://g.example/a"), "https://g.example/art.jpg")
        self.assertEqual(ex.image_from_html('<header><img src="/nav.jpg"></header><img src="data:image/gif;base64,x">', "https://g.example/"), "")
        # Drupal keeps every file under sites/default: that is not a default picture
        self.assertIn("sites/default", ex.image_from_html(og.format("https://g.example/sites/default/files/a.jpg"), "https://g.example/"))

    def test_add_images_reads_only_what_it_must(self):
        calls = []
        def fetch(url):
            calls.append(url)
            if url.endswith("/down"):
                raise OSError("no")
            return f'<meta property="og:image" content="{"/banner.jpg" if "same" in url else url + ".jpg"}">'
        u = "https://g.example"
        shows = [{"url": f"{u}/{n}"} for n in ("a", "known", "same1", "same2", "down")]
        shows += [{"url": f"{u}/has", "image": "https://g.example/has.jpg"}, {"url": f"{u}/list"}]
        venues = {"venues": [{"name": "G", "page": f"{u}/list"}],
                  "shows": [{"venue": "M", "url": "https://m.example/x", "title": "X", "start": "2026-12-01", "end": "2027-01-30"}]}
        got = ex.add_images({"G": {"shows": shows}}, venues, {f"{u}/known": "k.jpg"}, fetch, TODAY, workers=1)
        self.assertEqual(sorted(calls), ["https://g.example/a", "https://g.example/down", "https://g.example/same1",
                                         "https://g.example/same2", "https://m.example/x"])
        self.assertEqual(got, {f"{u}/a": f"{u}/a.jpg", f"{u}/known": "k.jpg", f"{u}/same1": "", f"{u}/same2": "",
                               "https://m.example/x": "https://m.example/x.jpg"})  # the unread page is asked again

    def test_card_size_pictures(self):
        self.assertIn("w=800", ex.card_image("https://images.ctfassets.net/a/b.png"))
        self.assertEqual(ex.card_image("https://static1.squarespace.com/a.jpg?format=1500w"), "https://static1.squarespace.com/a.jpg?format=750w")
        self.assertIn("width:800,", ex.card_image("https://d1.cloudfront.net/resize=width:2048,fit:max/x"))
        self.assertEqual(ex.card_image("https://g.example/a.jpg"), "https://g.example/a.jpg")

    def test_blurb_drops_the_press_release_opening(self):
        self.assertEqual(ex.blurb({"about": "HESSE FLATOW is pleased to present Passing through , a solo show."}), "Passing through, a solo show.")
        self.assertEqual(ex.blurb({"about": "Twelve paintings."}), "Twelve paintings.")

    def test_hero_has_one_picture_per_venue(self):
        def show(venue, kind, image="https://x.example/i.jpg", start="2026-11-01"):
            return {"venue": venue, "title": venue, "url": "https://x.example/", "kind": kind, "image": image, "start": start, "end": "2027-03-01"}
        shows = [show("M1", "museum"), show("M1", "museum"), show("M2", "museum", image=""), show("G1", "gallery"), show("G2", "gallery", start="2027-01-20")]
        self.assertEqual([s["venue"] for s in ex.hero_picks(shows, TODAY)], ["M1", "G1"])
        self.assertEqual(ex.hero_picks([], TODAY), [])


class VenueFileTests(unittest.TestCase):
    def test_venue_file_is_consistent(self):
        data = ex.load_venues()
        names = [v["name"] for v in data["venues"]]
        self.assertEqual(len(names), len(set(names)), "duplicate venue names")
        for v in data["venues"]:
            self.assertIn(v["kind"], ("museum", "gallery"), v["name"])
            self.assertTrue(v["page"].startswith("https://"), v["name"])
            if v.get("hours"):
                self.assertTrue(ex.parse_hours(v["hours"]), v["name"])
            if v.get("lat"):
                self.assertTrue(-90 < v["lat"] < 90 and -180 < v["lng"] < 0, v["name"])
            for t in v.get("tags") or ():
                self.assertIn(t, ex.CATEGORY_LABELS, v["name"])
        for s in data["shows"]:
            self.assertIn(s["venue"], names)
            self.assertTrue(s.get("end"), s["title"])


class UndatedShows(unittest.TestCase):
    """A gallery that says a show is up without giving its dates."""
    T = date(2026, 12, 21)
    VENUE = {"name": "Gallery", "page": "https://g.test/events", "link": "/events/[a-z]", "only": "Boston",
             "undated": "now on view", "recase": True, "address": "1 Main St, Boston, MA 02116"}
    HTML = ('<div><a href="/events/subject-matter"><span>Now</span> <span>on view</span><p>Boston</p><h3>SUBJECT MATTER</h3></a></div>'
            '<div><a href="/events/arcadia"><p>Boston</p><h3>Arcadia opens</h3></a></div>')

    def test_listed_only_when_the_page_says_it_is_up(self):
        got = ex.scrape_venue(self.VENUE, self.T, fetch=lambda url: self.HTML)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in got], [("Subject Matter", None, None)])
        self.assertEqual(ex.run_text(got[0]), "On view now")
        self.assertEqual(ex.scrape_venue({**self.VENUE, "undated": None}, self.T, fetch=lambda url: self.HTML), [])

    def test_gone_once_the_page_drops_it(self):
        import json, os, tempfile
        from datetime import datetime, timezone
        now = datetime(2026, 12, 21, 17, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            snap, venues = os.path.join(d, "s.json"), os.path.join(d, "v.json")
            with open(venues, "w") as f:
                json.dump({"venues": [self.VENUE]}, f)
            def shows(fetch):
                got = ex.refresh(snap, venues, max_age_hours=0, now=now, fetch=fetch)
                return [s["title"] for s in (got["venues"].get("Gallery") or {}).get("shows", [])]
            def down(url):
                raise OSError("down")
            self.assertEqual(shows(lambda url: self.HTML), ["Subject Matter"])
            self.assertEqual(shows(down), ["Subject Matter"])  # unreadable for a day: keep the last good list
            self.assertEqual(shows(lambda url: "<p>Nothing on</p>"), [])


class MultiCityGalleries(unittest.TestCase):
    """Galleries with branches in several cities: only the shows in this one are kept."""
    T = date(2026, 12, 21)

    def read(self, pages, **venue):
        venue = {"name": "Gallery", "page": "https://g.test/exhibitions", "address": "1 Main St, New York, NY 10013", **venue}
        return ex.scrape_venue(venue, self.T, fetch=pages.__getitem__)

    def test_place_line_beside_the_dates_and_artist_above_the_title(self):
        html = "".join(f"<div><p>{a}</p><p>{t}</p><p>{d}</p><p>{p}</p></div>" for a, t, d, p in (
            ("Max Ernst", "Deep Time", "12 December 2026 – 27 March 2027", "St. Moritz"),
            ("Mike Kelley", "Jerry Meandering", "12 November 2026 – 16 January 2027", "New York, 18th Street")))
        got = self.read({"https://g.test/exhibitions": html}, mode="text", artist_line=True, only="New York, 18th Street")
        self.assertEqual([(s["title"], s["end"]) for s in got], [("Mike Kelley: Jerry Meandering", "2027-01-16")])
        self.assertNotIn("near", got[0])

    def test_only_can_match_the_link(self):
        card = '<li><a href="/exhibitions/{0}"><h3>{1}</h3><p>7 Jan - 27 Feb 2027 lives in New York</p></a></li>'
        html = card.format("ann-lee-new-york/", "Ann Lee") + card.format("bo-ray-berlin/", "Bo Ray")
        got = self.read({"https://g.test/exhibitions": html}, only="-new-york/?$")
        self.assertEqual([s["title"] for s in got], ["Ann Lee"])

    def test_inertia_page_data(self):
        def show(i, city, name, own):
            return {"id": i, "title": name, "original_title": own, "slug": f"s{i}", "city": city, "venue": city,
                    "start_date": "2027-01-15T00:00:00Z", "end_date": "2027-02-20T00:00:00Z", "image": "https://g.test/a.jpg"}
        data = {"props": {"currentExhibitions": [show(1, "New York", "Thilo HEINZMANN", "A good ear"),
                                                 show(2, "Paris", "Panorama", "Panorama")]}}
        html = f"<div id='app' data-page='{json.dumps(data)}'></div>"
        got = self.read({"https://g.test/exhibitions": html}, mode="inertia", only="New York")
        self.assertEqual([(s["title"], s["url"], s["start"], s["end"]) for s in got],
                         [("Thilo Heinzmann: A good ear", "https://g.test/en/exhibitions/s1/1", "2027-01-15", "2027-02-20")])

    def test_folder_studio_data(self):
        def show(end, where):
            return {"template": "exhibition", "title": "I See You", "openingdate": "2026-11-14", "closingdate": end,
                    "location": where, "files": {"a.jpg": {"type": "image", "url": "/content/a.jpg"}}}
        raw = json.dumps({"/ny": {"template": "list"}, "/ny/now": show("2027-01-30", "18 Wooster Street, New York"),
                          "/ny/old": show("2026-10-31", "18 Wooster Street, New York")})
        got = self.read({"https://g.test/data": raw}, mode="folder", data="https://g.test/data", only="New York")
        self.assertEqual([(s["url"], s["image"]) for s in got], [("https://g.test/ny/now", "https://g.test/content/a.jpg")])

    def test_day_first_dates_and_recase(self):
        html = '<li><a href="/exhibitions/317/"><h3>the other</h3><p>5.11.2026 - 9.1.2027</p></a></li>'
        got = self.read({"https://g.test/exhibitions": html}, day_first=True, recase=True)
        self.assertEqual([(s["title"], s["start"], s["end"]) for s in got], [("The Other", "2026-11-05", "2027-01-09")])
        self.assertEqual(ex._day_first("10.9 - 24.10.2026"), "9/10/2026 - 10/24/2026")

    def test_a_far_end_stop_is_left_off_a_walk(self):
        stop = lambda lat: {"ll": (lat, -74.0), "area": "Manhattan", "address": "1 White St, New York"}
        near = [stop(40.7180), stop(40.7185), stop(40.7190)]
        self.assertEqual(ex._trim_ends([stop(40.7300), *near], {}, 3), near)
        self.assertEqual(ex._trim_ends(near, {}, 3), near)

    def test_main_streets(self):
        stops = [{"address": a} for a in ("39 Walker St, New York", "47 Walker St, New York", "5-10 White St, New York")]
        self.assertEqual(ex._main_streets(stops), "Walker St & White St")


if __name__ == "__main__":
    unittest.main()
