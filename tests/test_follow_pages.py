"""Following venues and neighborhoods, and the list saved online for it (follow_pages.py, list-worker/)."""
import datetime as dt
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import event_pages  # noqa: E402
import follow_pages as F  # noqa: E402
import hosts  # noqa: E402
import neighborhood_pages as N  # noqa: E402
import template  # noqa: E402
import venue_pages as V  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from tests.browser_run import run_page  # noqa: E402

SITE = "https://www.wickedbostonevents.com"


def feed():
    day = dt.datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + dt.timedelta(days=1)
    ev = lambda name, venue, address, n: {  # noqa: E731
        "name": name, "venue": venue, "address": address, "date": (day + dt.timedelta(days=n)).isoformat(), "category": "music",
        "price": "$20", "url": f"https://example.com/{re.sub('[^a-z]+', '-', name.lower())}-{n}"}
    return [{"venue": "Test feed", "url": "https://example.com/", "events":
             [ev(f"Band {'ABCDEFGH'[i]}", "The Burren", "247 Elm St, Somerville, MA", i) for i in range(5)]
             + [ev(f"Trio {'ABCDEFGH'[i]}", "The Rockwell", "255 Elm St, Somerville, MA", i) for i in range(4)]}]


def more():
    """A venue with two kinds of nights, one nobody has pinned by hand, and three groups."""
    day = dt.datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + dt.timedelta(days=2)
    ev = lambda name, n, **kw: {"name": name, "date": (day + dt.timedelta(days=n)).isoformat(), "category": "other", "url": f"https://example.com/x{n}", **kw}  # noqa: E731
    lily = {"venue": "The Lilypad", "address": "1353 Cambridge St, Cambridge, MA"}
    return feed() + [
        {"venue": "Meetup group: boardgame-icebreakers", "url": "https://www.meetup.com/boardgame-icebreakers/events/", "events": [
            ev("Board Game Night", n, category="gaming", host="Board Game Icebreakers", **dict(lily, url=f"https://www.meetup.com/boardgame-icebreakers/events/30{n}/")) for n in (0, 7)]},
        {"venue": "Other feed", "url": "https://example.org/", "events": [
            ev("Stand-Up Hour", 1, category="comedy", **lily), ev("Quiz of the Year", 2, category="gaming", **lily),
            ev("Darts League", 3, venue="Wyllo", address="65 Thayer St, Boston, MA 02118", lat=42.34287, lng=-71.06564, category="nightlife", host="Lilypad"),
            ev("Raid Hour", 4, category="gaming", venue="Boston Common", address="Boston Common, Boston, MA", description="Hosted by Mewton Trainers on Niantic Campfire (12 going).")]}]


def jazz():
    """Jazz in three neighborhoods, and the usual bands."""
    day = dt.datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + dt.timedelta(days=2)
    ev = lambda name, n, **kw: {"name": name, "date": (day + dt.timedelta(days=n)).isoformat(), "category": "music", "url": f"https://example.com/j{n}", **kw}  # noqa: E731
    return feed() + [{"venue": "Jazz feed", "url": "https://example.net/", "events": [
        ev("Horn Quartet Jazz", 0, **{"venue": "Scullers Jazz Club", "address": "400 Soldiers Field Rd, Boston, MA"}),
        ev("Late Jazz Jam", 1, **{"venue": "The Mad Monkfish", "address": "524 Massachusetts Ave, Cambridge, MA"}),
        ev("Jazz Brunch", 2, **{"venue": "The Beehive", "address": "541 Tremont St, Boston, MA"}),
        ev("Midnight Jazz Set", 0, **{"venue": "Scullers Jazz Club", "address": "400 Soldiers Field Rd, Boston, MA", "date": (day + dt.timedelta(hours=3)).isoformat()})]}]


def build(d, results=None):
    dated, _tba, _ongoing = template.group_by_date(results or feed())
    events = [e for _d, evs in dated for e in evs]
    venues = V.venue_index(events, known=os.path.join(d, "no-such-file"))
    groups = hosts.group_index(events, venues)
    if results:   # and a group we know that has nothing coming up (hosts.with_quiet)
        groups["old-town-pogo"] = {"slug": "old-town-pogo", "name": "Old Town PoGO", "url": "", "line": "Pokémon GO group · Old Town", "events": [], "also": ["oldtown-pogo"]}
    pages = event_pages.event_page_index(events)
    event_pages.tag_pages(events, pages)
    hoods = N.neighborhood_index(dated)
    V.write_venue_pages(d, venues, SITE)
    N.write_neighborhood_pages(d, hoods, SITE, pages)
    return venues, hoods, F.write_follow_pages(d, venues, hoods, SITE, groups, F.genre_index(events))


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = cls.tmp.name
        cls.venues, cls.hoods, cls.written = build(cls.d)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, *p):
        with open(os.path.join(self.d, *p), encoding="utf-8") as f:
            return f.read()

    def test_every_venue_page_has_a_button_and_its_events(self):
        page = self.read("venues", "the-burren", "index.html")
        self.assertIn('data-fol="v:the-burren" data-name="The Burren" data-ll="42.39546,-71.12150"', page)
        self.assertIn("feed/follow.js'", page)
        nxt = json.loads(self.read("venues", "the-burren", "next.json"))
        self.assertEqual((nxt["name"], nxt["n"], len(nxt["rows"])), ("The Burren", 5, 5))
        self.assertEqual(nxt["rows"][0]["vh"], "venues/the-burren/")
        self.assertTrue(all(r.get("pg") for r in nxt["rows"]))

    def test_neighborhood_page_has_a_button(self):
        self.assertIn('data-fol="a:davis-square"', self.read("neighborhoods", "davis-square", "index.html"))

    def test_places_lists_what_is_open_and_what_is_quiet(self):
        p = json.loads(self.read("feed", "places.json"))
        self.assertEqual([v[0] for v in p["v"]], ["the-burren", "the-rockwell"])
        self.assertIn("scullers-jazz-club", p["quiet"])
        self.assertNotIn("the-burren", p["quiet"])

    def test_interests_come_from_what_a_place_is_and_lists(self):
        def about(venue, *events):
            return F.interests_of({"slug": "no-such-venue", "name": venue, "events": [{"name": n, "category": c} for n, c in events]})
        self.assertCountEqual(about("Bar", ("Trivia Night", "gaming"), ("Karaoke", "nightlife")), ["games", "karaoke", "dj"])
        self.assertEqual(about("Bar", *[("Band", "music")] * 30, ("One Drag Show", "party")), ["live"])
        self.assertEqual(json.loads(self.read("feed", "whats-on.json"))["the-rockwell"], ["Trio A", "Trio B", "Trio C", "Trio D"])
        self.assertTrue(all(v[5] == "live" for v in json.loads(self.read("feed", "places.json"))["v"]))

    def test_page_stays_out_of_search(self):
        self.assertRegex(self.read("feed", "index.html"), r'<meta name="robots" content="noindex')

    def test_busy_venue_keeps_two_full_weeks(self):
        v = self.venues["the-burren"]
        e = v["events"][0]
        many = [dict(e, _time=e["_time"] + dt.timedelta(hours=3 * i)) for i in range(200)]
        self.assertEqual(len(F.next_events(dict(v, events=many))["rows"]), F.FULL_DAYS * 8)

    def test_a_bad_moves_file_moves_nothing(self):
        path = os.path.join(self.d, "moves.json")
        for text in ("[1]", "{", ""):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual(F.load_moves(path), {})

    def test_moves_point_at_venues_we_know(self):
        known = F.known_slugs()
        for old, new in F.load_moves().items():
            self.assertNotIn(old, known, old)
            self.assertIn(new, known, new)

    def test_a_shared_link_never_becomes_html(self):
        """#add= is written by whoever sent it: page names only, and names shown with textContent."""
        for only in (r"parse(m[1],/^[vagm]\.[a-z0-9-]{1,90}$/)", r"parse(m[2],/^v\.[a-z0-9-]{1,90}$/)"):
            self.assertIn(only, F.PAGE_JS)
        after = F.PAGE_JS[F.PAGE_JS.index("function readLink"):]
        self.assertNotIn("innerHTML", after)

    def test_page_asks_for_its_own_follow_js(self):
        """A browser keeps follow.js for hours, and the page needs the one it was written with."""
        self.assertRegex(self.read("feed", "index.html"), r'<script src="follow\.js\?v=[0-9a-f]{8}">')

    def test_page_and_service_refuse_the_same_names(self):
        import re
        with open(os.path.join(ROOT, "list-worker", "worker.js"), encoding="utf-8") as f:
            rule = re.search(r"const ADDRESS = (/.+/i);", f.read())[1]
        self.assertIn("ADDRESS=" + rule + ",", F.PAGE_JS)

    def test_earlier_addresses_still_work(self):
        """The page was at /my-venues/ until Dec 25, 2026, then at /following/. Links to both are saved and posted, so these lines stay."""
        with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
            rules = f.read().splitlines()
        for line in ("/my-venues /feed/ 301", "/my-venues/ /feed/ 301", "/my-venues/* /feed/:splat 301", "/following /feed/ 301", "/following/ /feed/ 301",
                     "/following/* /feed/:splat 301", "/l/ /feed/ 302"):
            self.assertIn(line, rules)
        self.assertEqual(F.SLUG, "feed")

    def test_not_committed(self):
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
            self.assertIn("/feed/\n", f.read())


class Groups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.venues, cls.hoods, _w = build(cls.tmp.name, more())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, *p):
        with open(os.path.join(self.tmp.name, *p), encoding="utf-8") as f:
            return json.load(f)

    def test_a_place_without_a_pin_gets_a_page(self):
        v = self.venues["wyllo"]
        self.assertEqual((v["auto"], v["neighborhood"], v["address"]), (True, "South End", "65 Thayer St, Boston, MA"))
        folder = os.path.join(self.tmp.name, "venues", "wyllo")
        self.assertEqual(sorted(os.listdir(folder)), ["index.html", "next.json"])
        with open(os.path.join(folder, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn('data-fol="v:wyllo"', page)
        self.assertNotRegex(page, r'href="events\.ics|wyllo(?:/|%2F)(?:events|feed)')

    def test_groups_are_in_the_search_and_have_their_events(self):
        got = {g[0]: g for g in self.read("feed", "places.json")["g"]}
        self.assertEqual(sorted(got), ["boardgame-icebreakers", "mewton-trainers", "old-town-pogo"], "a host that is a venue isn't a group")
        self.assertEqual(got["boardgame-icebreakers"][1:], ["Board Game Icebreakers", "Group · at The Lilypad", 2, "https://www.meetup.com/boardgame-icebreakers/"])
        g = self.read("feed", "groups", f"{F.group_file('mewton-trainers')}.json")["mewton-trainers"]
        self.assertEqual((g["name"], [r["n"] for r in g["rows"]]), ("Mewton Trainers", ["Raid Hour"]))
        self.assertEqual(json.loads(g["rows"][0]["gr"]), [["mewton-trainers", "Mewton Trainers"]])

    def test_home_page_panel_offers_the_group(self):
        """The home page has a details panel of its own (ux_home.py): it names the group and tells follow.js it opened."""
        page = template.render_page(more(), out_dir=self.tmp.name)   # its later days go there, not over the site's
        self.assertIn('data-h="[[&quot;boardgame-icebreakers&quot;,&quot;Board Game Icebreakers&quot;]]"', page)
        self.assertLess(page.index('<p class="ev-host" data-h='), page.index("new CustomEvent('ev-open'"))

    def test_a_group_with_nothing_coming_up_can_be_found_and_followed(self):
        got = {g[0]: g for g in self.read("feed", "places.json")["g"]}
        self.assertEqual(got["old-town-pogo"][1:], ["Old Town PoGO", "Pokémon GO group · Old Town", 0, ""])
        self.assertNotIn("g:old-town-pogo", self.read("feed", "whats-on.json"))
        for slug in ("old-town-pogo", "oldtown-pogo"):
            self.assertEqual(self.read("feed", "groups", f"{F.group_file(slug)}.json")[slug], {"name": "Old Town PoGO", "url": "", "n": 0, "rows": []})

    def test_a_venues_events_say_what_kind_they_are(self):
        rows = self.read("venues", "the-lilypad", "next.json")["rows"]
        self.assertEqual([(r["n"], r.get("tg")) for r in rows], [("Board Game Night", ["games"]), ("Stand-Up Hour", ["comedy"]), ("Quiz of the Year", ["games"]), ("Board Game Night", ["games"])])


class Genres(unittest.TestCase):
    """A followed genre is the whole city's: the events on its guide, wherever they are."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        build(cls.tmp.name, jazz())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, *p):
        with open(os.path.join(self.tmp.name, *p), encoding="utf-8") as f:
            return f.read()

    def test_its_file_has_the_whole_citys_events(self):
        got = json.loads(self.read("feed", "genres", "jazz.json"))
        self.assertEqual((got["n"], [r["n"] for r in got["rows"]]), (4, ["Horn Quartet Jazz", "Midnight Jazz Set", "Late Jazz Jam", "Jazz Brunch"]))
        self.assertEqual(len({r["vh"] for r in got["rows"]}), 3, "three venues in three neighborhoods")

    def test_every_genre_has_a_file_and_can_be_found(self):
        import guide_hubs
        listed = {m[0]: m for m in json.loads(self.read("feed", "places.json"))["m"]}
        page = self.read("feed", "index.html")
        for s in F.GENRES:
            self.assertIn("rows", json.loads(self.read("feed", "genres", f"{s}.json")), s)
            self.assertEqual(listed[s][1], guide_hubs.LABELS[s])
            self.assertIn(f'data-genre="{s}"', page)
        self.assertEqual(listed["jazz"][2], 4)
        self.assertEqual(json.loads(self.read("feed", "genres", "metal.json")), {"n": 0, "rows": []})

    def test_a_guide_has_the_button_only_for_a_genre(self):
        self.assertIn('data-fol="m:jazz"', F.genre_button("jazz"))
        self.assertEqual(F.genre_button("comedy"), "")

    def test_only_a_browser_that_asked_sees_it(self):
        """GENRES_ON is off: what a visitor gets has the genres hidden, and none of their words."""
        self.assertFalse(F.GENRES_ON)
        self.assertIn("var genres = false,", self.read("feed", "follow.js"))
        self.assertTrue(F.genre_button("jazz").startswith('<p class="ch-follow" hidden>'))
        page = re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", self.read("feed", "index.html"))
        self.assertIn('<div id="mv-genres" hidden>', page)
        shown = re.sub(r'(?s)<div id="mv-genres" hidden>.*?</div></div>|<p[^>]* hidden>.*?</p>', "", page)
        self.assertNotIn("genre", shown.lower())

    def test_top_picks(self):
        day = dt.datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0)
        ev = lambda n, name, rank, **kw: {"name": name, "_time": day + dt.timedelta(days=n), "_rank": rank, **kw}  # noqa: E731
        few = [ev(i // 2, f"Show {i}", 50) for i in range(F.GENRE_SMALL)]
        self.assertEqual(len(F.top_picks(few)), len(few), "a small genre brings all of them")
        many = [ev(n, "Weekly Jam", 90) for n in range(5)] + [ev(n, f"Band {n}", 60) for n in range(20)] + [ev(n, f"Other {n}", 55) for n in range(20)]
        many += [ev(21, "Weak", 20), ev(22, "Gone", 99, sold_out=True)]
        top = [e["name"] for e in many if id(e) in F.top_picks(many)]
        self.assertEqual(top, ["Weekly Jam"] * 2 + [f"Band {n}" for n in range(2, 20)], "the strongest of each day, the same show twice at most")

    def test_a_long_genre_is_cut_after_two_full_weeks(self):
        now = dt.datetime.now(EASTERN)
        e = {"name": "Jazz", "venue": "x", "date": now.isoformat(), "_time": now}
        many = [dict(e, _time=now + dt.timedelta(hours=2 * i)) for i in range(F.GENRE_ROWS + 100)]
        self.assertEqual(len(F.genre_rows(many)), F.GENRE_ROWS)
        busy = [dict(e, _time=now + dt.timedelta(minutes=5 * i)) for i in range(F.FULL_DAYS * 288 + 100)]
        self.assertEqual(len(F.genre_rows(busy)), F.FULL_DAYS * 288)


CITY = {"pre": "boston", "api": "wbeFollow", "venue": "the-burren", "second": "the-rockwell", "area": "davis-square", "some": "the-lilypad", "rss": False}


class InBrowser(unittest.TestCase):
    """tests/browser/follow_page.mjs. Skipped without node or Chrome."""

    def test_follow_read_move_and_rename(self):
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            build(d)
            with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
                f.write("<!doctype html><title>x</title>")
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = run_page([node, os.path.join(ROOT, "tests", "browser", "follow_page.mjs"), chrome, f"http://127.0.0.1:{httpd.server_address[1]}/",
                                       str(_free_port()), "the-burren", "the-rockwell", "davis-square"], capture_output=True, text=True, timeout=120)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        three = ["v:the-burren", "a:davis-square", "v:the-rockwell"]
        self.assertEqual(r["pageErrors"], [], r)
        self.assertEqual((r["venue"]["was"], r["venue"]["now"], r["venue"]["pill"]), ("♡ Follow", "♥ Following", "♥ My Feed (1)"), r)
        self.assertEqual(r["panel"], {"text": "♡ Follow The Rockwell", "now": "♥ Following The Rockwell"}, r)
        self.assertEqual(r["saved"], three, r)
        self.assertEqual(r["mine"]["places"], ["Davis Square", "The Burren", "The Rockwell"], r)
        self.assertIn("9 events coming up from 1 neighborhood and 2 venues", r["mine"]["sub"], r)
        self.assertRegex(r["mine"]["lede"], r"^(\d+ things?|Nothing) today across .+, .+ and .+\. Next up: .+ at \d+(:\d\d)? [AP]M\.$", r)
        self.assertEqual(len(r["mine"]["serif"]), 1, "only the neighborhood is in the serif")
        self.assertLessEqual(r["mine"]["photos"], 1, "one photo a day, the top pick's")
        self.assertIn("Following", r["mypanel"], r)
        # Escape and the add panel: [open, search, focused, neighborhoods menu open]
        x = r["escape"]
        self.assertEqual(x["closed"], [False, "", "mv-open", False], x)
        self.assertEqual(x["cleared"], [True, "", "mv-find", False], x)
        self.assertEqual((x["menu"][0], x["menu"][3]), (True, False), x)
        self.assertEqual((x["after"][0], x["after"][2]), (False, "mv-open"), x)
        # Dragging the map
        g = r["drag"]
        self.assertEqual((g["before"], g["recentered"]), ("translate(0.0 0.0)", "translate(0.0 0.0)"), g)
        self.assertNotEqual(g["after"], g["before"], g)
        self.assertEqual((g["saved"], g["path"], g["button"]), (three, "/feed/", True), g)
        self.assertGreater(g["names"], 0, g)
        self.assertEqual(g["picked"], three + [g["spot"]], g)
        self.assertLess(g["off"], 4, g)
        self.assertEqual(g["held"], three + [g["spot"]], "a drag isn't a click")
        self.assertEqual((sorted(g["again"]["saved"]), g["again"]["narrowed"]), (sorted(three), 0), g)
        self.assertRegex(g["again"]["toast"], r"^Stopped following .+\.Undo", g)
        self.assertEqual(r["lined"], {"desktop": 1, "phone": 1}, "names line up, with or without a picture")
        t = r["touch"]
        self.assertNotEqual(t["side"]["at"], "translate(0.0 0.0)", t)
        self.assertEqual((t["side"]["y"], t["saved"]), (0, []), t)
        self.assertGreater(t["up"]["y"], 40, t)   # up and down still scrolls the page
        c = r["city"]
        self.assertEqual((c["colored"], c["cap"], c["followed"]), (0, "Drag to move, tap to add or remove", ["a:davis-square"]), c)
        self.assertGreater(c["names"], 0, c)
        self.assertGreater(c["size"], 40, c)
        self.assertAlmostEqual(c["grew"], 1, delta=.02, msg=c)
        self.assertLess(c["off"], 4, c)
        z = r["zoom"]
        self.assertAlmostEqual(z["in"] / z["start"], 1.7, delta=.05, msg=z)
        self.assertAlmostEqual(z["out"], z["start"], delta=1, msg=z)
        self.assertAlmostEqual(z["pinched"] / z["out"], 2, delta=.1, msg=z)
        self.assertAlmostEqual(z["wheel"] / z["pinched"], .607, delta=.05, msg=z)
        self.assertEqual((z["focus"], z["still"], z["saved"], z["page"]), ("mv-in", z["under"], ["a:davis-square"], 1), z)
        self.assertEqual(z["farthest"], {"off": "true", "cap": "Pick a part of the city"}, z)
        self.assertEqual(z["closer"], {"saved": ["a:davis-square"], "cap": "Drag to move, tap to add or remove"}, z)
        self.assertTrue(r["empty"]["shown"], r)
        self.assertEqual(r["empty"]["offers"], 2, r)
        self.assertGreater(r["empty"]["hoods"], 0, r)
        self.assertGreater(r["empty"]["areas"], 0, r)
        self.assertEqual(r["asked"], {"title": "Follow these 3 places on this device?", "saved": []}, r)
        self.assertEqual((r["added"]["saved"], r["added"]["hash"]), (three, ""), r)
        for part in ("mine", "empty", "added"):
            self.assertLessEqual(r[part]["overflow"], 0, r)
        # Hiding
        self.assertEqual(r["hideToast"], "Hiding The Rockwell, and no longer following it.", r)
        for step in ("hid", "hideMoved"):
            self.assertEqual((r[step]["saved"], r[step]["hidden"], r[step]["there"]), (three[:2], [three[2]], 0), r)
            self.assertEqual((r[step]["rows"], r[step]["left"]), (5, "4 events at places you hid are left out."), r)
            self.assertEqual(r[step]["names"], ["The Rockwell"], r)
            self.assertLessEqual(r[step]["overflow"], 0, r)
        self.assertEqual((sorted(r["undone"]["saved"]), r["undone"]["hidden"], r["undone"]["rows"], r["undone"]["left"]), (sorted(three), [], 9, ""), r)
        self.assertEqual(r["hits"], ["Show again", "♡ Follow"], r)
        self.assertEqual(r["hideLink"], "add=v.the-burren,a.davis-square&hide=v.the-rockwell", r)
        self.assertIn("It also hides The Rockwell.", r["hideAsked"], r)
        self.assertEqual((r["shownAgain"]["saved"], r["shownAgain"]["hidden"], r["shownAgain"]["rows"]), (three[:2], [], 9), r)
        # Adding by what's on, and removing
        self.assertEqual(r["word"], {"hits": ["The Rockwell"], "why": r["word"]["why"]}, r)
        self.assertIn("Has “Trio A”", r["word"]["why"], r)
        self.assertRegex(r["word"]["why"], r" · \d+ events?\. Has", "only a workout studio has classes")
        self.assertEqual(json.loads(r["kept"]["picks"]), {"i": [], "w": ["trio"]}, r)
        self.assertEqual((r["kept"]["cards"], r["kept"]["overflow"]), (["The Rockwell"], 0), r)
        self.assertIn("Trio A", r["kept"]["why"], r)
        self.assertIn("No other places match", r["noMatch"], r)
        self.assertEqual(r["dropped"], {"saved": ["a:davis-square"], "toast": "Stopped following The Burren."}, r)
        self.assertEqual(sorted(r["putBack"]), sorted(three[:2]), r)
        bar = r["bar"]
        self.assertEqual([x for x in bar["desktop"] if x != "New Year's Eve"][:3], ["All Events", "My Feed", "Things to Do"], bar)   # that one is there in season only
        self.assertEqual(bar["desktop"][-2:], ["Neighborhoods", "More"], bar)
        self.assertEqual(bar["phone"], bar["desktop"], "one of each on a phone too, in the same order")
        self.assertEqual(bar["alike"], 1, "every item in the bar looks the same, but for the highlighted ones")
        self.assertEqual(bar["inView"], {"phone": True, "desktop": True}, bar)
        self.assertEqual((bar["fromMore"], bar["taps"]), ([True, False], [True, False, True]), bar)
        self.assertEqual((r["menu"]["open"], r["menu"]["yours"], r["menu"]["overflow"]), (True, ["Davis Square"], 0), r)
        self.assertGreater(r["menu"]["all"], 25, r)
        self.assertEqual(r["found"], ["Charlestown"], r)
        full = {"rows": 7, "more": [], "on": "false", "offered": True, "overflow": 0}
        short = dict(full, rows=3, more=["4 more at The Burren"], on="true")
        self.assertEqual(r["top"], {"all": full, "short": short, "reload": short, "back": full}, r["top"])
        self.assertEqual(r["moved"]["saved"], ["v:the-burren", "v:closed-cafe"], r)
        self.assertIn("is now listed as The Burren", r["moved"]["note"], r)
        self.assertIn("Closed Cafe, None now", r["moved"]["quiet"], r)

    def test_follow_share_and_map(self):
        """tests/browser/feed_page.mjs, with the real list-worker/worker.js behind it. Skipped without Chrome."""
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node) or subprocess.run([node, "-e", "require('node:sqlite')"], capture_output=True).returncode:
            self.skipTest("needs Chrome and node 22.13 or later")
        with tempfile.TemporaryDirectory() as d:
            build(d, more() + jazz()[-1:])
            proc = run_page([node, os.path.join(ROOT, "tests", "browser", "feed_page.mjs"), chrome, d, str(_free_port()), str(_free_port()), json.dumps({**CITY, "origin": SITE}),
                                   *filter(None, [os.environ.get("SHOTS")])], capture_output=True, text=True, timeout=100)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        area, venue, second, some = "a:" + CITY["area"], "v:" + CITY["venue"], "v:" + CITY["second"], "v:" + CITY["some"]
        three = sorted([area, venue, second])
        self.assertEqual((r["pageErrors"], r["missing"]), ([], []), r)
        self.assertEqual((r["first"]["open"], r["first"]["map"], r["first"]["over"], r["first"]["genres"]), (True, True, 0, True), r)
        self.assertGreater(min(r["first"]["areas"], r["first"]["offers"]), 0, r)
        self.assertEqual(r["one"], {"saved": [area], "open": True, "on": "true", "button": "See my feed"}, "the panel stays while a list is started")
        f = r["feed"]
        self.assertEqual((f["open"], f["saved"], f["chips"], f["over"], f["hash"], f["path"]), (False, three, 4, 0, True, "/feed/"), f)
        self.assertEqual((f["rows"], r["online"]), (9, True), r)
        d = r["days"]
        self.assertEqual((d["n"], d["only"], d["on"], d["none"], d["back"]), (14, True, "true", True, True), d)
        self.assertGreater(d["day"], 0, d)
        v = r["views"]
        self.assertEqual(v["cards"], {"rows": 9, "days": 0, "tops": 5, "over": 0, "stars": 9}, "two to a row on a phone")
        self.assertEqual((v["kept"], v["panel"]), ("as-cards cards", "Trio A"), v)
        self.assertEqual((v["compact"]["rows"], v["compact"]["days"], v["compact"]["over"]), (9, 5, 0), v)
        self.assertEqual((v["list"]["rows"], v["list"]["days"]), (9, 5), v)
        self.assertRegex(r["panel"]["fol"], "♥ Following", r)
        k = r["star"]
        self.assertEqual((k["list"], k["cards"], k["compact"]), ([1, 1, False], [2, 2, False], [3, 3, False]), "a tap fills the star in for good, and doesn't open the event")
        self.assertEqual((len(k["kept"]), {x[0] for x in k["kept"]}, k["off"], k["under"]), (3, {"★"}, [0, 0], 0), k)
        self.assertEqual(r["old"], "Weekend plans", "/feed/v2/ comes here, with the list in its link")
        self.assertEqual((r["sheet"]["map"], len(r["sheet"]["names"]), r["sheet"]["over"]), (True, 3, 0), r)
        self.assertEqual((r["place"]["shut"], r["place"]["rows"], r["place"]["over"]), (True, ["Trio A", "Trio B", "Trio C", "Trio D"], 0), r)
        self.assertEqual((r["dropped"]["saved"], r["dropped"]["all"], r["undone"]), (sorted([area, venue]), True, 3), r)
        self.assertEqual(r["some"], {"rows": ["Stand-Up Hour"], "says": "Only Comedy"}, r)
        self.assertEqual((r["hidden"]["saved"], r["hidden"]["there"], r["hidden"]["says"], r["hidden"]["back"]), (sorted([area, venue, some]), 0, "1 place you hid", 1), r)
        s = r["share"]
        self.assertEqual((s["open"], s["link"], s["see"], s["named"], s["shut"]), (True, True, True, "Weekend plans", True), s)
        self.assertEqual(bool(re.search(r"/api/list/\w{12}\.xml$", s["rss"])), CITY["rss"], s)
        self.assertEqual(r["friend"], {"h1": "Weekend plans", "names": 3, "drops": 0, "saved": [], "add": True, "share": True}, r)
        self.assertTrue(r["copied"], r)
        self.assertEqual(r["moved"], {"same": True, "saved": 3, "open": False}, r)
        self.assertEqual(r["map"], {"moved": True, "kept": True, "picked": True, "off": True}, r)
        self.assertEqual(r["beside"], {"open": True, "map": True, "over": 0}, r)
        self.assertEqual(r["genres"], {"row": True, "saved": True, "listed": True, "off": True}, r)
        self.assertEqual(r["deleted"], {"saved": [], "key": ""}, r)

    def test_saved_online(self):
        """tests/browser/saved_list.mjs, with the real list-worker/worker.js behind it."""
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node) or subprocess.run([node, "-e", "require('node:sqlite')"], capture_output=True).returncode:
            self.skipTest("needs Chrome and node 22.13 or later")
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(F, "GENRE_SMALL", 2):
                build(d, more() + jazz()[-1:])
            proc = run_page([node, os.path.join(ROOT, "tests", "browser", "saved_list.mjs"), chrome, d, str(_free_port()), str(_free_port())],
                                  capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(r["pageErrors"], [], r)
        self.assertEqual(r["nothingYet"], 0, "a visitor who saves nothing gets no list")
        for was, old in r["old"].items():   # /my-venues/ and /following/, the page's earlier addresses
            self.assertEqual(old["shared"][0], "/feed/#" + old["shared"][1], r)
            self.assertEqual(old["named"], "/feed/#add=v.the-burren", r)
            self.assertEqual(old["mine"][0], "/feed/#my-" + old["mine"][1], r)
            self.assertEqual(old["list"], ["v:some-place"], "what this browser follows is still there")
            self.assertEqual(old["script"], {"home": f"/{was}/", "places": True}, r)
            self.assertEqual(old["name"], ["/feed/", "Weekend plans", "Weekend plans"], r)
        first = r["first"]
        self.assertRegex(first["key"], r"^[0-9A-Za-z]{16}$")
        self.assertEqual((first["lists"], first["pill"]), (1, f"#my-{first['key']}"), r)
        self.assertEqual((r["reload"]["key"], r["reload"]["hash"], r["reload"]["lists"]), (first["key"], f"#my-{first['key']}", 1), r)
        self.assertEqual(r["reload"]["places"], ["The Burren"], r)
        self.assertEqual(r["starred"], 1, r)
        self.assertEqual(r["quick"], ["a:davis-square", "v:the-burren"], "a change made just before leaving the page is saved")
        # Another device
        self.assertEqual(r["asked"]["title"], "Use this saved list on this device?", r)
        self.assertIn("Also 1 starred event.", r["asked"]["text"], r)
        self.assertIn("will be added to it", r["asked"]["text"], r)
        self.assertEqual((r["asked"]["saved"], r["asked"]["cookie"]), (["v:the-rockwell"], ""), "nothing is used before the button is pressed")
        both = ["a:davis-square", "v:the-burren", "v:the-rockwell"]
        self.assertEqual((r["joined"]["saved"], r["joined"]["online"], r["joined"]["stars"]), (both, both, 1), r)
        # Two rows, each A to Z whatever order the places were followed in
        self.assertEqual(r["rows"], {"Neighborhoods": ["Allston", "The Loop", "Roxbury"], "Venues": ["The Armory", "The Burren", "The Rockwell"], "list": 6, "lit": [], "lit2": ["Back Bay"], "more": "6 more", "all": 21, "phone": 0}, r)
        # Changes made on two devices
        self.assertEqual(r["merged"], ["a:davis-square", "a:roxbury", "v:the-burren"], r)
        self.assertEqual((len(r["order"]["before"]), r["order"]["online"]), (3, 2), r)
        self.assertEqual((r["order"]["after"], r["order"]["reloaded"]), (r["order"]["before"], r["order"]["before"]), "Undo puts a place back where it was")
        self.assertEqual(r["order"]["before"], ["a:davis-square", "a:roxbury", "v:the-burren"], "neighborhoods, then venues, A to Z")
        self.assertEqual(r["removeButton"], ["Stop following The Rockwell", "Stopped following The Rockwell."], r)
        # A cleared browser
        self.assertEqual(r["cleared"], {"saved": r["merged"], "stars": 1, "key": first["key"]}, r)
        self.assertEqual(r["starsLost"], 1, "losing the stars alone doesn't remove them everywhere")
        # View only
        # What the list is called: typed by one visitor, read by another, never as HTML
        n, named = r["name"], "Sam’s <img src=x onerror=alert(1)> picks"
        self.assertEqual(n["before"], {"box": "", "said": "Your friends see “A shared list” at the top."}, r)
        self.assertEqual((n["refused"], n["refusedOnline"]), ("A name can’t have a web address in it, so this one isn’t saved.", ""), r)
        self.assertEqual((n["said"], n["online"], n["places"]), (f"Your friends see “{named}” at the top.", named, r["merged"]), r)
        self.assertEqual(n["reloaded"], {"box": named, "h1": "My Feed", "tab": "My Feed · Wicked Boston Events"}, r)
        self.assertEqual(n["oldScript"], {"box": True, "rows": True, "link": True}, "the page works with a follow.js the browser kept")
        self.assertEqual(n["leaving"], "Half a na", "a name typed just before leaving the page is saved")
        self.assertEqual(n["friend"], {"h1": named, "kick": "A shared list", "tab": f"{named}, a shared list · Wicked Boston Events", "html": 0}, r)
        self.assertIn("and named the list", n["card"], r)
        self.assertEqual(n["home"], {"h1": "My Feed", "kick": "", "tab": "My Feed · Wicked Boston Events", "html": 0}, r)
        self.assertEqual(n["slow"], {"titles": ["\u00a0", named], "said": "Loading the list…", "start": False, "card": False, "seen": ["hidden", "visible"]}, "no stand-in name while a shared list loads, and nothing at all at first")
        self.assertEqual(n["asked"], {"twice": [], "rows": 3, "left": [], "early": True}, "what the head asked for is used, not asked for again")
        self.assertEqual(n["unnamed"], {"h1": "A shared list", "kick": "", "tab": "My Feed · Wicked Boston Events", "html": 0}, r)
        self.assertEqual((n["overflow"], n["friendOverflow"]), (0, 0), r)
        self.assertEqual(r["shared"]["title"], named, r)
        self.assertEqual(sorted(r["shared"]["places"]), ["Davis Square", "Roxbury", "The Burren"], r)
        self.assertEqual((r["shared"]["saved"], r["shared"]["foot"], r["shared"]["lists"]), ([], True, 1), r)
        self.assertGreater(r["shared"]["rows"], 0, r)
        v = r["viewOnly"]
        self.assertEqual(v["dragged"], "", "dragging the map isn't a click")
        self.assertEqual(v["clicked"], ["This list is view-only. Add neighborhoods and venues on your own feed.Go to My Feed", True, []], v)
        self.assertEqual(v["after"], ["/feed/", "My Feed", True, 0], v)
        self.assertEqual(r["copied"], {"saved": r["merged"], "own": True, "lists": 2}, r)
        self.assertEqual(r["badLink"], "That list no longer exists. It may have been deleted.", r)
        # The service down, then back
        self.assertEqual(r["down"], {"saved": ["v:the-burren"], "text": True, "old": True}, r)
        self.assertEqual(r["back"], ["v:the-burren"], r)
        # Groups, and only some of a venue
        w = r["wider"]
        self.assertEqual(w["panel"], {"text": "Hosted by Board Game Icebreakers♡ Follow", "now": "♥ Following"}, r)
        self.assertEqual(w["found"], ["Mewton Trainers"], r)
        self.assertEqual(w["quiet"], {"found": ["Old Town PoGO | Pokémon GO group · Old Town · nothing listed right now"], "chip": "Old Town PoGONone now",
                                      "says": "Nothing listed right now. It stays on your list, and new dates show up here.", "overflow": 0}, r)
        self.assertEqual(w["rows"], {"a": ["Inman"], "v": ["The Lilypad"], "g": ["Board Game Icebreakers", "Mewton Trainers"]}, r)
        self.assertEqual(w["all"], ["Board Game Night", "Stand-Up Hour", "Quiz of the Year", "Raid Hour", "Board Game Night"], r)
        self.assertEqual(w["kinds"], ["Everything", "Trivia & games 3", "Comedy 1"], r)
        self.assertEqual(w["comedy"], ["Board Game Night", "Stand-Up Hour", "Raid Hour", "Board Game Night"], "the group's own nights stay, and the quiz is out even from the neighborhood")
        self.assertEqual((w["chip"], w["word"]), ("Only Comedy", ["Quiz of the Year"]), r)
        self.assertEqual(w["online"], {"o": ["=quiz"], "groups": ["g:boardgame-icebreakers", "g:mewton-trainers"]}, r)
        self.assertEqual(w["reloaded"], "The LilypadOnly “quiz”", r)
        self.assertEqual(w["friend"], {"chips": ["Inman Square", "The LilypadOnly “quiz”", "Board Game Icebreakers", "Mewton Trainers"], "copied": ["=quiz"]}, r)
        self.assertEqual((w["everything"], w["overflow"]), (None, 0), r)
        # A genre: the whole city's, on this device, online, and for a friend. Only where it's switched on (?genres=on)
        g = r["genre"]
        self.assertEqual(g["off"], {"found": 0, "row": True, "words": False, "rows": [], "chips": []}, g)
        self.assertEqual(g["found"], ["Jazz & blues", "Genre, all over the city · 4 events", 0], g)
        self.assertEqual((g["row"], g["rows"]), (["Jazz & bluesOnly top picks"], ["Horn Quartet Jazz", "Late Jazz Jam", "Jazz Brunch"]), "the best of each day first")
        self.assertIn("3 events coming up from 1 genre", g["sub"], g)
        self.assertEqual(g["note"], "Jazz & blues shows the top pick of each day. Show all 4", g)
        self.assertEqual((g["all"], g["allRow"]), (["Horn Quartet Jazz", "Midnight Jazz Set", "Late Jazz Jam", "Jazz Brunch"], ["Jazz & blues"]), g)
        self.assertEqual((g["online"], g["onlineAll"]), (["m:jazz"], ["all"]), g)
        self.assertEqual(g["interests"], {"jazz": True, "latin": True, "comedy": False}, "one list of genres, not two")
        self.assertEqual(g["both"], ["Horn Quartet Jazz", "Late Jazz Jam"], "a hidden venue stays hidden in a genre too")
        self.assertEqual((g["friend"], g["friendOff"], g["copied"], g["overflow"]), ([["Jazz & blues"], 4], ["The Lilypad"], ["m:jazz", "v:the-lilypad"], 0), g)
        self.assertEqual(g["unseen"], {"chips": ["The Lilypad"], "saved": ["m:jazz", "v:the-lilypad"]}, "switched off, it's unseen but still on the list")
        # Off our server
        self.assertEqual(r["hereOnly"], {"saved": ["v:the-burren"], "online": 410, "hash": "", "again": r["hereOnly"]["again"]}, r)
        self.assertEqual(r["hereOnly"]["again"], "off", r)
        self.assertEqual(r["deleted"], {"saved": [], "stars": 0, "online": 410, "lists": 0, "cookie": ""}, r)
        self.assertEqual(r["elsewhere"], {"saved": [], "key": ""}, "a device whose list was deleted forgets it")
        self.assertLessEqual(r["overflow"], 0, r)


if __name__ == "__main__":
    unittest.main()
