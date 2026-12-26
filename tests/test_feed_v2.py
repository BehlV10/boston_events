"""The new look of My Feed at /feed/v2/ (feed_v2.py)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]

import feed_v2  # noqa: E402
import follow_pages as F  # noqa: E402
import test_follow_pages as T  # noqa: E402

CITY = {"pre": "boston", "api": "wbeFollow", "venue": "the-burren", "second": "the-rockwell", "area": "davis-square", "some": "the-lilypad", "rss": False}


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live, cls.page = F.render_page({"x": 1}), feed_v2.render_page({"x": 1})

    def test_stays_out_of_search(self):
        self.assertRegex(self.page, r'<meta name="robots" content="noindex')
        for name in os.listdir(ROOT):   # and no page or list of pages sends anyone to it
            if name.endswith((".py", ".txt", ".html")) and name not in ("feed_v2.py",):
                with open(os.path.join(ROOT, name), encoding="utf-8", errors="ignore") as f:
                    self.assertNotIn('href="/feed/v2', f.read(), name)

    def test_one_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(feed_v2.write(d, {}), [os.path.join(d, "feed", "v2", "index.html")])

    def test_has_everything_the_script_asks_for(self):
        """Every id the live page has is here, or is one that only a function said again used."""
        gone = {"mv-empty", "mv-adding", "mv-places", "mv-places-title", "mv-chips", "mv-golabel"}
        ids = lambda t: set(re.findall(r'\bid="(mv-[\w-]+)"', re.sub(r"<script.*?</script>", "", t, flags=re.S)))  # noqa: E731
        self.assertEqual(ids(self.live) - ids(self.page) - gone, set())

    def test_the_live_page_is_as_it_was(self):
        self.assertNotIn("fv-", self.live)
        self.assertIn("var base='../',", self.live)

    def test_files_are_asked_for_one_folder_up(self):
        js = feed_v2.script(self.live)
        self.assertNotRegex(js, r"fetch\('(places|whats-on|groups|genres)")
        self.assertIn("var base='../../'", js)
        self.assertEqual(js.count("readLink(); start(); settleHidden();"), 1)

    def test_says_so_when_the_live_script_changes(self):
        with self.assertRaises(ValueError):
            feed_v2._swap("abc", ("x", "y"))


class InBrowser(unittest.TestCase):
    def test_follow_share_and_map(self):
        """tests/browser/feed_v2.mjs, with the real list-worker/worker.js behind it. Skipped without Chrome."""
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node) or subprocess.run([node, "-e", "require('node:sqlite')"], capture_output=True).returncode:
            self.skipTest("needs Chrome and node 22.13 or later")
        with tempfile.TemporaryDirectory() as d:
            _venues, hoods, _written = T.build(d, T.more() + T.jazz()[-1:])
            feed_v2.write(d, hoods, T.SITE)
            proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "feed_v2.mjs"), chrome, d, str(_free_port()), str(_free_port()), json.dumps({**CITY, "origin": T.SITE}),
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
        self.assertEqual((f["open"], f["saved"], f["chips"], f["over"], f["hash"], f["path"]), (False, three, 4, 0, True, "/feed/v2/"), f)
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
        self.assertEqual(r["star"], 1, r)
        self.assertEqual((r["sheet"]["map"], len(r["sheet"]["names"]), r["sheet"]["over"]), (True, 3, 0), r)
        self.assertEqual((r["place"]["shut"], r["place"]["rows"], r["place"]["over"]), (True, ["Trio A", "Trio B", "Trio C", "Trio D"], 0), r)
        self.assertEqual((r["dropped"]["saved"], r["dropped"]["all"], r["undone"]), (sorted([area, venue]), True, 3), r)
        self.assertEqual(r["some"], {"rows": ["Stand-Up Hour"], "says": "Only Comedy"}, r)
        self.assertEqual(r["live"]["saved"], sorted(three + [some]), "both pages have one list")
        self.assertEqual((r["hidden"]["saved"], r["hidden"]["there"], r["hidden"]["says"], r["hidden"]["back"]), (sorted([area, venue, some]), 0, "1 place you hid", 1), r)
        s = r["share"]
        self.assertEqual((s["open"], s["link"], s["see"], s["named"], s["shut"]), (True, True, True, "Weekend plans", True), s)
        self.assertEqual(bool(re.search(r"/api/list/\w{12}\.xml$", s["rss"])), CITY["rss"], s)
        self.assertNotIn("/feed/", s["rss"], s)
        self.assertEqual(r["friend"], {"h1": "Weekend plans", "names": 3, "drops": 0, "saved": [], "add": True, "share": True}, r)
        self.assertTrue(r["copied"], r)
        self.assertEqual(r["moved"], {"same": True, "saved": 3, "open": False}, r)
        self.assertEqual(r["map"], {"moved": True, "kept": True, "picked": True, "off": True}, r)
        self.assertEqual(r["beside"], {"open": True, "map": True, "over": 0}, r)
        self.assertEqual(r["genres"], {"row": True, "saved": True, "listed": True, "off": True}, r)
        self.assertEqual(r["deleted"], {"saved": [], "key": ""}, r)


if __name__ == "__main__":
    unittest.main()
