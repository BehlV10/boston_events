"""The combined view of neighborhoods in a real browser: isolating an area, Side by side, colors, names and standouts."""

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

import neighborhood_pages as N  # noqa: E402
import follow_pages  # noqa: E402
from test_hub_filters import _chrome, _free_port  # noqa: E402
from neighborhood_sample import SITE, _sample  # noqa: E402


class NeighborhoodViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            raise unittest.SkipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(N, "_listed", return_value=True):
                hoods = N.neighborhood_index(_sample())
                N.write_neighborhood_pages(d, hoods, SITE)
            os.makedirs(os.path.join(d, "feed"))
            with open(os.path.join(d, "feed", "follow.js"), "w", encoding="utf-8") as f:
                f.write(follow_pages.FOLLOW_JS)
            # "Webster Show 0" is on the border: in the Porter Square's list too
            east, les = (os.path.join(d, "neighborhoods", s, "week.json") for s in ("davis-square", "porter-square"))
            with open(east, encoding="utf-8") as f:
                shared = next(r for r in json.load(f) if r["n"] == "Webster Show 0")
            with open(les, encoding="utf-8") as f:
                rows = json.load(f)
            with open(les, "w", encoding="utf-8") as f:
                json.dump(rows + [shared], f)

            class Site(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=d, **k)

                def translate_path(self, path):   # the rule in _redirects
                    return super().translate_path(re.sub(r"^/neighborhoods/[^/]+\+[^/]+/", "/neighborhoods/mix/", path))

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run(
                    [node, os.path.join(ROOT, "tests", "browser", "neighborhood_views.mjs"), chrome,
                     f"http://127.0.0.1:{httpd.server_address[1]}/", str(_free_port())],
                    capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        if proc.returncode:
            raise AssertionError(proc.stdout + proc.stderr)
        cls.res = json.loads(proc.stdout.strip().splitlines()[-1])

    def test_no_page_errors(self):
        self.assertEqual(self.res["pageErrors"], [])

    def test_shared_event_belongs_to_both_areas(self):
        res = self.res["focusShared"]
        self.assertEqual(sorted(res["titles"]), ["Bowery Show", "Webster Show 0"])
        self.assertIn("Porter Square (2)", res["keys"])
        self.assertIn("On the border (1)", res["keys"])

    def test_removing_the_isolated_area_shows_the_rest(self):
        self.assertEqual(self.res["focused"]["titles"], ["Screening Talk"])
        res = self.res["removedFocused"]
        self.assertEqual(len(res["titles"]), 5)
        self.assertFalse(res["empty"])

    def test_side_by_side(self):
        res = self.res["split"]
        self.assertEqual(res["split"], "Side by side")
        east, les = res["columns"]
        self.assertEqual((east["days"], les["days"]), (3, 1), "a heading for each day")
        self.assertIn("Webster Show 0", east["titles"])
        self.assertIn("Webster Show 0", les["titles"])
        self.assertIn("2 events", les["head"])
        self.assertTrue(res["count"].startswith("5 events"), "a shared event counts once: " + res["count"])

    def test_nothing_left_brings_back_the_city_map(self):
        self.assertIn("30 neighborhoods", self.res["none"]["map"])

    def test_pins_follow_the_search(self):
        screening, bowery = self.res["pins"]
        self.assertTrue(screening and bowery)
        self.assertNotEqual(screening, bowery)

    def test_selected_chips_are_readable(self):
        self.assertGreaterEqual(self.res["dark"], 4.5)
        self.assertGreaterEqual(self.res["light"], 4.5)

    def test_areas_can_be_told_apart(self):
        self.assertEqual(len(set(self.res["sameLine"]["swatches"])), 2)

    def test_standouts_follow_the_filters(self):
        self.assertGreaterEqual(len(self.res["standouts"]["standouts"]), 2)
        res = self.res["standoutsFiltered"]
        self.assertTrue(set(res["standouts"]) <= set(res["titles"]))
        self.assertLess(len(res["standouts"]), len(self.res["standouts"]["standouts"]))

    def test_reddit_post_is_the_same_side_by_side(self):
        post = self.res["redditSplit"]
        self.assertEqual(post, self.res["redditUnified"])
        days = re.findall(r"(?m)^## (.+)$", post)
        self.assertEqual((len(days), len(set(days))), (3, 3))
        self.assertEqual(post.count("Webster Show 0"), 1)
        self.assertIn("/neighborhoods/davis-square/", post)
        self.assertEqual(self.res["shared"], [False, False], "unticking a shared event unticks both copies")

    def test_reddit_post_on_combined_mix_url(self):
        mix = self.res["redditMix"]
        self.assertIn("Davis Square and Porter Square", mix["title"])
        self.assertIn("/neighborhoods/davis-square+porter/", mix["body"])
        self.assertEqual(mix["body"].count("Webster Show 0"), 1)

    def test_greater_boston_reddit_page(self):
        reg = self.res["redditRegion"]
        self.assertIn("Things to do in Greater Boston:", reg["title"])
        self.assertIn(f"[all Greater Boston events]({SITE}/)", reg["body"])
        for area in ("Davis Square", "Porter Square", "Jamaica Plain"):
            self.assertIn(area, reg["body"])
        self.assertEqual(reg["body"].count("Webster Show 0"), 1)

    def test_directory_search(self):
        self.assertEqual(set(self.res["directory"]) & {"jamaica-plain/", "porter-square/"}, {"jamaica-plain/"})


    def test_map_shows_whats_around_and_a_click_adds_it(self):
        before, added, removed, mix = (self.res[k] for k in ("mapBefore", "mapAdded", "mapRemoved", "mapMix"))
        self.assertIn("porter-square", before["adds"])
        self.assertNotIn("davis-square", before["adds"])
        self.assertTrue({"PORTER SQUARE", "PORTER"} & set(before["names"]), before["names"])
        self.assertEqual((before["on"], removed["on"]), ([], []))
        self.assertEqual(added["on"], ["porter-square"])
        self.assertTrue(added["at"].endswith("/davis-square+porter/"), added["at"])
        self.assertNotIn("porter-square", added["adds"], "it is one of the page's own now")
        self.assertEqual(removed["adds"], before["adds"])
        self.assertEqual(sorted(mix["on"]), ["davis-square", "porter-square"])

    def test_a_second_click_on_the_map_takes_an_area_off(self):
        self.assertEqual(self.res["mapMixOff"]["on"], ["davis-square"])
        self.assertIn("add or remove", self.res["mapHint"])
        self.assertEqual(self.res["mapOff"]["on"], [])
        self.assertIn("porter-square", self.res["mapOff"]["adds"])
        self.assertTrue(self.res["mapOff"]["at"].endswith("/davis-square/"), self.res["mapOff"]["at"])

    def test_follow_one_or_all(self):
        one, before, both, none, undo = (self.res[k] for k in ("folOne", "folBefore", "folBoth", "folNone", "folUndo"))
        two = ["a:davis-square", "a:porter-square"]
        self.assertEqual((one["shown"], one["saved"]), (["♥ Following Davis Square"], two[:1]))
        self.assertEqual((before["shown"], before["saved"]), (["♡ Follow both"], two[:1]))
        self.assertEqual((both["shown"], both["saved"]), (["♥ Following both"], two))
        self.assertEqual((none["shown"], none["saved"]), (["♡ Follow both"], []))
        self.assertEqual(undo["saved"], two)
        self.assertEqual(self.res["folOff"], {"said": "Removed from this page. You still follow Porter Square.", "saved": two})
        self.assertEqual(self.res["folOffThen"], two[:1])

    def test_standouts_for_combined_neighborhoods(self):
        cards = self.res["comboCards"]
        self.assertGreaterEqual(len(cards), 2)
        for area in ("Davis Square", "Porter Square"):
            self.assertTrue(any(area in where for _name, where in cards), cards)
        self.assertEqual(len({name for name, _where in cards}), len(cards))
        self.assertEqual(self.res["comboCardsToday"], [], "nothing is on today, so nothing stands out")
        self.assertEqual([name for name, _where in self.res["aloneCards"]], self.res["standouts"]["standouts"])
        self.assertEqual(self.res["mixCards"], cards)

    def test_phone(self):
        for path, r in self.res["phone"].items():
            self.assertEqual(r["cut"], [], path)
        self.assertLess(self.res["phone"]["neighborhoods/davis-square/"]["first"], 1100)


class Page(unittest.TestCase):
    def test_greater_boston_names_places_outside_the_neighborhoods(self):
        dated = _sample()
        when = dated[0][1][0]["_time"]
        for name, venue, address in (("Salem Show", "Some Hall", "12 Main St, Salem, MA 01970"), ("Alewife Show", "Some Room", "500 Concord Ave, Cambridge, MA 02138"),
                                     ("Nowhere Show", "Unknown Place", "")):
            dated[0][1].append({"name": name, "_time": when, "date": when.isoformat(), "venue": venue, "address": address, "category": "music",
                                "url": "https://x.example/" + name.lower().replace(" ", "-")})
        with tempfile.TemporaryDirectory() as d:
            N.write_neighborhood_pages(d, N.neighborhood_index(dated), SITE, region=N.region_events(dated))
            with open(os.path.join(d, "neighborhoods", "greater-boston", "week.json"), encoding="utf-8") as f:
                place = {r["n"]: r.get("ar") for r in json.load(f)}
        self.assertEqual((place["Salem Show"], place["Alewife Show"], place["Nowhere Show"]), ("Salem", "Cambridge", None))

    def test_a_broken_greater_boston_page_leaves_the_others(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("neighborhood_v2.render_region_page", side_effect=ValueError("x")):
            N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            self.assertTrue(os.path.getsize(os.path.join(d, "neighborhoods", "areas.json")))
            self.assertFalse(os.path.exists(os.path.join(d, "neighborhoods", "greater-boston")))

    def test_everything_the_first_design_had(self):
        with tempfile.TemporaryDirectory() as d:
            _written, sitemap = N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            page = {}
            for name in ("mix", "davis-square", "greater-boston"):
                with open(os.path.join(d, "neighborhoods", name, "index.html"), encoding="utf-8") as f:
                    page[name] = re.sub(r"<style>.*?</style>", "", f.read(), flags=re.S)
            files = {f for f in ("areas.json", "shapes.json", "standouts.json", "panel.js", "reddit.js",
                                 "davis-square/week.json", "davis-square/feed.xml", "davis-square/events.ics",
                                 "greater-boston/week.json") if os.path.exists(os.path.join(d, "neighborhoods", f))}
        self.assertEqual(len(files), 9, files)
        self.assertNotIn("neighborhoods/greater-boston/", [p for p, *_ in sitemap])
        self.assertIn('name="robots" content="noindex, follow"', page["greater-boston"])
        both = {"hood", "hood-find", "hood-hours", "hood-map-btn", "hood-map", "hood-map-note", "hood-count", "hood-empty", "hood-list", "hood-rd-btn", "hood-reddit"}
        for name, more in (("mix", {"mix-picks", "mix-q", "mix-dl", "mix-copy", "mix-note", "mix-start", "mix-areas"}),
                           ("davis-square", {"hood-q", "hood-dl", "hood-more"}),
                           ("greater-boston", {"hood-q", "hood-dl"})):
            self.assertEqual((both | more) - set(re.findall(r'\bid="([^"]+)"', page[name])), set(), name)
        hood = page["davis-square"]
        self.assertLessEqual({"ItemList", "Event", "BreadcrumbList"}, set(re.findall(r'"@type": "(\w+)"', hood)))
        self.assertIn('<link rel="canonical" href="https://www.wickedbostonevents.com/neighborhoods/davis-square/">', hood)
        self.assertIn('content="Things to do in Davis Square, Somerville this week: 4 events, including ', hood)
        for part in ("What counts as Davis Square", "Nearby and other neighborhoods", "Add any neighborhood", "feed.xml"):
            self.assertIn(part, hood)


if __name__ == "__main__":
    unittest.main()
