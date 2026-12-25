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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import event_pages  # noqa: E402
import follow_pages as F  # noqa: E402
import neighborhood_pages as N  # noqa: E402
import template  # noqa: E402
import venue_pages as V  # noqa: E402
from scrapers import EASTERN  # noqa: E402

SITE = "https://www.wickedbostonevents.com"


def feed():
    day = dt.datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + dt.timedelta(days=1)
    ev = lambda name, venue, address, n: {  # noqa: E731
        "name": name, "venue": venue, "address": address, "date": (day + dt.timedelta(days=n)).isoformat(), "category": "music",
        "price": "$20", "url": f"https://example.com/{re.sub('[^a-z]+', '-', name.lower())}-{n}"}
    return [{"venue": "Test feed", "url": "https://example.com/", "events":
             [ev(f"Band {'ABCDEFGH'[i]}", "The Burren", "247 Elm St, Somerville, MA", i) for i in range(5)]
             + [ev(f"Trio {'ABCDEFGH'[i]}", "The Rockwell", "255 Elm St, Somerville, MA", i) for i in range(4)]}]


def build(d):
    dated, _tba, _ongoing = template.group_by_date(feed())
    events = [e for _d, evs in dated for e in evs]
    venues = V.venue_index(events)
    pages = event_pages.event_page_index(events)
    event_pages.tag_pages(events, pages)
    hoods = N.neighborhood_index(dated)
    V.write_venue_pages(d, venues, SITE)
    N.write_neighborhood_pages(d, hoods, SITE, pages)
    return venues, hoods, F.write_follow_pages(d, venues, hoods, SITE)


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
        self.assertIn("my-venues/follow.js'", page)
        nxt = json.loads(self.read("venues", "the-burren", "next.json"))
        self.assertEqual((nxt["name"], nxt["n"], len(nxt["rows"])), ("The Burren", 5, 5))
        self.assertEqual(nxt["rows"][0]["vh"], "venues/the-burren/")
        self.assertTrue(all(r.get("pg") for r in nxt["rows"]))

    def test_neighborhood_page_has_a_button(self):
        self.assertIn('data-fol="a:davis-square"', self.read("neighborhoods", "davis-square", "index.html"))

    def test_places_lists_what_is_open_and_what_is_quiet(self):
        p = json.loads(self.read("my-venues", "places.json"))
        self.assertEqual([v[0] for v in p["v"]], ["the-burren", "the-rockwell"])
        self.assertIn("scullers-jazz-club", p["quiet"])
        self.assertNotIn("the-burren", p["quiet"])

    def test_interests_come_from_what_a_place_is_and_lists(self):
        def about(venue, *events):
            return F.interests_of({"slug": "no-such-venue", "name": venue, "events": [{"name": n, "category": c} for n, c in events]})
        self.assertCountEqual(about("Bar", ("Trivia Night", "gaming"), ("Karaoke", "nightlife")), ["games", "karaoke", "dj"])
        self.assertEqual(about("Bar", *[("Band", "music")] * 30, ("One Drag Show", "party")), ["live"])
        self.assertEqual(json.loads(self.read("my-venues", "whats-on.json"))["the-rockwell"], ["Trio A", "Trio B", "Trio C", "Trio D"])
        self.assertTrue(all(v[5] == "live" for v in json.loads(self.read("my-venues", "places.json"))["v"]))

    def test_page_stays_out_of_search(self):
        self.assertRegex(self.read("my-venues", "index.html"), r'<meta name="robots" content="noindex')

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
        for only in (r"parse(m[1],/^[va]\.[a-z0-9-]{1,90}$/)", r"parse(m[2],/^v\.[a-z0-9-]{1,90}$/)"):
            self.assertIn(only, F.PAGE_JS)
        after = F.PAGE_JS[F.PAGE_JS.index("function readLink"):]
        self.assertNotIn("innerHTML", after)

    def test_not_committed(self):
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
            self.assertIn("/my-venues/\n", f.read())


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
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "follow_page.mjs"), chrome, f"http://127.0.0.1:{httpd.server_address[1]}/",
                                       str(_free_port()), "the-burren", "the-rockwell", "davis-square"], capture_output=True, text=True, timeout=120)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        three = ["v:the-burren", "a:davis-square", "v:the-rockwell"]
        self.assertEqual(r["pageErrors"], [], r)
        self.assertEqual((r["venue"]["was"], r["venue"]["now"], r["venue"]["pill"]), ("♡ Follow", "♥ Following", "♥ My venues (1)"), r)
        self.assertEqual(r["panel"], {"text": "♡ Follow The Rockwell", "now": "♥ Following The Rockwell"}, r)
        self.assertEqual(r["saved"], three, r)
        self.assertEqual(r["mine"]["places"], ["The Burren", "Davis Square", "The Rockwell"], r)
        self.assertIn("9 events coming up at 2 venues and 1 neighborhood", r["mine"]["sub"], r)
        self.assertIn("Following", r["mypanel"], r)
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
        self.assertEqual(json.loads(r["kept"]["picks"]), {"i": [], "w": ["trio"]}, r)
        self.assertEqual((r["kept"]["cards"], r["kept"]["overflow"]), (["The Rockwell"], 0), r)
        self.assertIn("“trio”", r["kept"]["why"], r)
        self.assertIn("No other places match", r["noMatch"], r)
        self.assertEqual(r["dropped"], {"saved": ["a:davis-square"], "toast": "Stopped following The Burren."}, r)
        self.assertEqual(sorted(r["putBack"]), sorted(three[:2]), r)
        self.assertEqual((r["menu"]["open"], r["menu"]["yours"], r["menu"]["overflow"]), (True, ["Davis Square"], 0), r)
        self.assertGreater(r["menu"]["all"], 25, r)
        self.assertEqual(r["found"], ["Charlestown"], r)
        self.assertEqual(r["moved"]["saved"], ["v:the-burren", "v:closed-cafe"], r)
        self.assertIn("is now listed as The Burren", r["moved"]["note"], r)
        self.assertIn("Nothing listed right now", r["moved"]["quiet"][1], r)

    def test_saved_online(self):
        """tests/browser/saved_list.mjs, with the real list-worker/worker.js behind it."""
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node) or subprocess.run([node, "-e", "require('node:sqlite')"], capture_output=True).returncode:
            self.skipTest("needs Chrome and node 22.13 or later")
        with tempfile.TemporaryDirectory() as d:
            build(d)
            proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "saved_list.mjs"), chrome, d, str(_free_port()), str(_free_port())],
                                  capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(r["pageErrors"], [], r)
        self.assertEqual(r["nothingYet"], 0, "a visitor who saves nothing gets no list")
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
        # Changes made on two devices
        self.assertEqual(r["merged"], ["a:davis-square", "a:roxbury", "v:the-burren"], r)
        self.assertEqual(r["removeButton"], ["Remove", "Stopped following The Rockwell."], r)
        # A cleared browser
        self.assertEqual(r["cleared"], {"saved": r["merged"], "stars": 1, "key": first["key"]}, r)
        self.assertEqual(r["starsLost"], 1, "losing the stars alone doesn't remove them everywhere")
        # View only
        self.assertEqual(r["shared"]["title"], "A shared list", r)
        self.assertEqual(sorted(r["shared"]["places"]), ["Davis Square", "Roxbury", "The Burren"], r)
        self.assertEqual((r["shared"]["saved"], r["shared"]["foot"], r["shared"]["lists"]), ([], True, 1), r)
        self.assertGreater(r["shared"]["rows"], 0, r)
        self.assertEqual(r["copied"], {"saved": r["merged"], "own": True, "lists": 2}, r)
        self.assertEqual(r["badLink"], "That list no longer exists. It may have been deleted.", r)
        # The service down, then back
        self.assertEqual(r["down"], {"saved": ["v:the-burren"], "text": True, "old": True}, r)
        self.assertEqual(r["back"], ["v:the-burren"], r)
        # Off our server
        self.assertEqual(r["hereOnly"], {"saved": ["v:the-burren"], "online": 410, "hash": "", "again": r["hereOnly"]["again"]}, r)
        self.assertEqual(r["hereOnly"]["again"], "off", r)
        self.assertEqual(r["deleted"], {"saved": [], "stars": 0, "online": 410, "lists": 0, "cookie": ""}, r)
        self.assertEqual(r["elsewhere"], {"saved": [], "key": ""}, "a device whose list was deleted forgets it")
        self.assertLessEqual(r["overflow"], 0, r)


if __name__ == "__main__":
    unittest.main()
