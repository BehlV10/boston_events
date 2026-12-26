"""Tests for neighborhood_themes.py and how the pages use it."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guide_hubs  # noqa: E402
import neighborhood_pages as N  # noqa: E402
import neighborhood_themes as T  # noqa: E402
import neighborhood_v2 as V2  # noqa: E402
from neighborhood_sample import SITE, _sample  # noqa: E402


class Looks(unittest.TestCase):
    def test_every_page_has_a_look_and_an_outline(self):
        self.assertEqual(set(T.OVERRIDES), set(N.NEIGHBORHOODS))
        for slug, h in N.NEIGHBORHOODS.items():
            self.assertTrue(T.polys_for(slug), slug)
            lat, lng = h["center"]
            x0, y0, x1, y1 = T._boxes()[slug]
            self.assertTrue(x0 <= lng <= x1 and y0 <= lat <= y1, f"{slug}: its center is in its outline's box")

    def test_t_lines(self):
        lines = {s: dict(T.t_lines(s)) for s in N.NEIGHBORHOODS}
        self.assertEqual(lines["davis-square"], {"Red": "", "Green": "E"})
        self.assertEqual(lines["harvard-square"], {"Red": ""})
        self.assertEqual(lines["inman-square"], {})
        self.assertIn("Blue", lines["east-boston"])
        self.assertEqual(lines["roslindale"], {"Commuter Rail": ""}, "only where there is nothing else")

    def test_nicknames_are_shorter(self):
        self.assertEqual(set(T.NICKNAMES) - set(N.NEIGHBORHOODS), set())
        for s, k in T.NICKNAMES.items():
            self.assertLess(len(k), len(T.short_label(s, N.area_info(s)["name"])), s)

    def test_menu_has_every_neighborhood_once(self):
        menu = guide_hubs.hood_menu()
        self.assertEqual([c for c, _items in menu], ["Boston", "Cambridge", "Somerville", "Brookline", "Quincy"])
        self.assertCountEqual([s for _c, items in menu for s, _name in items], N.NEIGHBORHOODS)


class Pages(unittest.TestCase):
    def test_pages_written_with_shapes(self):
        with tempfile.TemporaryDirectory() as d:
            N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            read = lambda *p: open(os.path.join(d, "neighborhoods", *p), encoding="utf-8").read()  # noqa: E731
            page, mix, shapes = read("davis-square", "index.html"), read("mix", "index.html"), json.loads(read("shapes.json"))
        self.assertNotIn("noindex", page)
        for part in ('data-arch="stage"', 'class="hood-svg"', 'class="tline-row"', 'id="hood-combo-rule"', 'placeholder="Find a neighborhood"'):
            self.assertIn(part, page)
        self.assertIn('content="noindex, follow"', mix)
        self.assertIn('class="hood-svg"', mix)
        self.assertEqual(shapes["hoods"]["davis-square"]["t"], "davis")
        self.assertNotIn("t", shapes["hoods"]["Mission Hill"], "drawn, but it has no page to add")

    def test_standouts_have_a_bar(self):
        def row(i, category, rank):
            return {"id": str(i), "d": "2030-01-02", "t": f"2030-01-02T{10 + i}:00:00-05:00", "w": "8:00", "m": "PM",
                    "n": f"Event {i}", "u": "https://x.example/", "v": f"Venue {i}", "s": "", "c": category, "q": rank}

        weak = [row(0, "dance class", 80), row(1, "cruises", 70), row(2, "music", 20), row(3, "tech", 90)]
        self.assertNotIn("st-card", V2._standouts_html(weak))
        html = V2._standouts_html(weak + [row(4, "music", 60), row(5, "comedy", 55), row(6, "theater", 75)], eligible={"4", "5"})
        self.assertEqual(re.findall(r">(Event \d)<", html), ["Event 4", "Event 5"])

    def test_script_parses(self):
        js = re.sub(r"^<script>|</script>$", "", V2._V2_JS.strip())
        proc = subprocess.run(["node", "--check"], input=js, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
