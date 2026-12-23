"""/redesign/ (redesign.py): one page for both trial layouts, its links pointing at the site root, out of search engines."""
import contextlib
import datetime as dt
import http.server
import io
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import redesign
import server
import template
from scrapers import EASTERN
from test_hub_filters import _chrome, _free_port

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RESULTS = {"weather": {"temp": 40}, "venues": [{"venue": "The Burren", "url": "", "events": [
    {"name": "Late Set", "venue": "The Burren", "date": f"{dt.datetime.now(EASTERN).date() + dt.timedelta(days=d)}T21:30:00-05:00", "url": "https://example.com/late", "category": "jazz"} for d in range(1, 12)]}]}


class Redesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.out, cls.home_out = (os.path.join(cls.tmp.name, n) for n in ("trial", "home"))
        os.mkdir(cls.out), os.mkdir(cls.home_out)
        with mock.patch.object(template, "fetch_luckyseat_boston", return_value=[]), \
                mock.patch.object(template, "_load_community_events", return_value=[]):
            cls.today = redesign.build(RESULTS, cls.out)   # the page from before
            cls.home = template.render_page(RESULTS["venues"], weather=RESULTS["weather"], out_dir=cls.home_out)
        cls.page = redesign.layouts_page(cls.home)

    def test_links_and_pictures_start_at_the_site_root(self):
        texts = {"layouts": self.page}
        for folder, _, names in os.walk(self.out):
            for name in names:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    texts[name] = f.read()
        self.assertGreater(len(texts), 10)   # the page, all later days in one file, one file a day, the search index
        for name, text in texts.items():
            if name != "search_index.txt":
                self.assertEqual(re.findall(r'(?:href|src)="(?![a-z]+:|[/#$])[^"]+"', text), [], name)
        self.assertIn('href="/privacy/"', self.page)
        self.assertRegex(self.page, r"url\('/banner")
        self.assertNotIn("URL(/", self.page)
        self.assertIn('const uxIndexUrl = "search_index.txt?v=', self.today)   # its own days and search index sit beside it

    def test_both_layouts_and_not_for_search_engines(self):
        self.assertIn('data-layout="ledger"', self.page)
        self.assertIn('href="/redesign/?v=b"', self.page)
        self.assertIn('content="noindex', self.page)
        self.assertNotIn("canonical", self.page)

    def test_the_old_page_keeps_the_switch(self):
        for page in (self.page, self.today):
            self.assertIn('href="/redesign/today/" data-v="now"', page)
            self.assertIn('class="banner', page)
        self.assertNotIn("rd-bar", self.home)
        self.assertIn('data-layout="ledger"', self.home)   # the home page is A
        self.assertNotIn("cl-bar", self.today)
        self.assertNotIn('data-layout="', self.today.split("<body>")[0])
        self.assertIn('content="noindex', self.today)
        self.assertNotIn("canonical", self.today)
        # The home page's own later days and search index, not copies
        self.assertIn("fetch(`/days/${date}.html`)", self.page)
        self.assertIn("fetch('/deferred_days.html')", self.page)
        self.assertIn('const uxIndexUrl = "/search_index.txt?v=', self.page)

    def test_the_layouts_are_added_when_the_old_page_is_ready(self):
        ready = mock.Mock(**{"wait.return_value": 0})
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(redesign.finish(ready, tmp, self.home))
            with open(os.path.join(tmp, "redesign", "index.html"), encoding="utf-8") as f:
                self.assertEqual(f.read(), self.page)
            self.assertFalse(redesign.finish(ready, tmp, "<html>changed</html>"))   # never a switch with a dead button
            self.assertFalse(os.path.exists(os.path.join(tmp, "redesign")))

    def test_the_home_page_is_left_alone(self):
        self.assertNotIn("CLEAN_LAYOUT", os.environ)

    def test_a_failed_build_only_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(redesign.finish(redesign.start(tmp, os.path.join(tmp, "missing.json")), tmp, self.home))

    def test_a_build_that_cannot_start_never_stops_the_home_page(self):
        home = "<html>the home page</html>"
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "events.json"), "w", encoding="utf-8") as f:
                json.dump({"venues": [{"venue": "x", "url": "", "events": []}], "weather": {"temp": 1}, "luckyseat": [1]}, f)
            os.makedirs(os.path.join(tmp, "redesign"))
            out, was = io.StringIO(), os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.object(server, "render_page", return_value=home), contextlib.redirect_stdout(out), \
                        mock.patch.object(server, "_hub_events", side_effect=OSError("no hub pages in this test")), \
                        mock.patch.object(redesign.subprocess, "Popen", side_effect=OSError("no memory")):
                    server.export_html("index.html", source_json="events.json")
            finally:
                os.chdir(was)
            with open(os.path.join(tmp, "index.html"), encoding="utf-8") as f:
                self.assertEqual(f.read(), home)
            self.assertIn("/redesign/ was not started", out.getvalue())
            self.assertFalse(os.path.exists(os.path.join(tmp, "redesign")))   # nor does an old copy stay up

    def test_in_a_browser(self):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        tonight = dt.datetime.now(EASTERN).replace(hour=23, minute=30, second=0, microsecond=0).isoformat()
        events = [{"name": n, "venue": v, "address": a, "date": tonight, "url": f"https://example.com/{i}", "category": "jazz"} for i, (n, v, a) in enumerate((
            ("Late Set", "The Burren", "247 Elm St, Somerville, MA 02144"), ("Early Trio", "Wally's Cafe", "427 Massachusetts Ave, Boston, MA 02118"), ("Free Jam", "Club Passim", "47 Palmer St, Cambridge, MA 02138")))]
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "redesign"))
            with mock.patch.object(template, "fetch_luckyseat_boston", return_value=[]), \
                mock.patch.object(template, "_load_community_events", return_value=[]):
                home = template.render_page([{"venue": "Test feed", "url": "", "events": events}], weather={"temp": 40}, out_dir=tmp)
            with open(os.path.join(tmp, "redesign", "index.html"), "w", encoding="utf-8") as f:
                f.write(redesign.layouts_page(home))

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=tmp, **k)

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "redesign.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/redesign/", str(_free_port())], capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        got = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(got["errors"], [])
        self.assertTrue(got["phoneThemes"], "on a phone the theme buttons belong in the More menu, not behind it")
        self.assertTrue(got["wideThemes"])
        self.assertEqual(got["hours"], 3)
        self.assertEqual(got["category"], ["?v=b", "#order=category", 0])
        self.assertEqual(got["categoryAfterReload"], 0)   # B sorted by category stays that way
        self.assertEqual(got["near"], [0, 3])             # by distance: no leftover hours on top
        self.assertEqual(got["backToHours"], [True, 0])
        self.assertEqual(got["aByHour"], [3, "Sort: by hour"])   # one time view, the same in A and B
        self.assertEqual(got["nearKinds"], 3)             # by distance, each row says what kind of event it is
        self.assertEqual(got["nearOff"], [False, 0, 3])   # a second press turns Near Me off again
        areas = got["areas"]
        self.assertEqual(areas["one"], ["A", 1])          # the area, and "all of it" among its neighborhoods
        self.assertEqual(areas["two"], ["A+B", 2])
        self.assertEqual(areas["hood"], ["A+B", True, True, False, True])   # one neighborhood of A, all of B
        self.assertEqual(areas["link"], [2, True])
        self.assertEqual(areas["hoodOff"], ["A+B", False])
        self.assertEqual(areas["all"], ["all", 0])        # "All" turns the picks off
        self.assertEqual(areas["lastOff"], "all")         # and the last pick turned off brings it back
        self.assertEqual(areas["every"], "all")
        self.assertEqual(got["hourOrder"], ["one1 one2 one3 week run1 one4", "one1 one2 one3 week run1 run2 run3 run4 one4"])


if __name__ == "__main__":
    unittest.main()
