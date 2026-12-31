"""The homepage map: MapLibre (vector, Carto styles) with Leaflet kept as the fallback.

tests/browser/map_view.mjs drives the real page in headless Chrome three ways: the vector map, the
Leaflet map forced with ?mapengine=leaflet, and the vector map's script blocked so the page must fall
back on its own. Each run checks that filters take venues off the map and back, the names toggle,
clicking a venue opens a popup whose event names link out (new tab), dropping a pin sorts the list
from the pin, Near Me replaces the pin, recentering, and hiding the map.
"""
import json
import os
import socket
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# test_venue_coords puts scripts/ first on sys.path (it has its own test_scrapers.py), which breaks
# discovery of the later tests; borrow its helpers and put the path back.
_saved_path = list(sys.path)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from test_venue_coords import VENUES, _chrome, _node, _render_page  # noqa: E402
from tests.browser_run import run_page  # noqa: E402
sys.path[:] = _saved_path

LOCATED = len(VENUES) - 1   # one venue has no location


def _run(html, mode):
    chrome, node = _chrome(), _node()
    if not (chrome and node):
        raise unittest.SkipTest("needs node and Chrome")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "index.html")
        with open(page, "w") as f:
            f.write(html)
        proc = run_page([node, os.path.join(ROOT, "tests", "browser", "map_view.mjs"), chrome, page,
                               str(port), mode], capture_output=True, text=True, timeout=120)
    out = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else {}
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    return out


class MapViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _render_page()

    def _common(self, r):
        self.assertTrue(r["opened"], r)
        self.assertEqual(r["venuesOnMap"], LOCATED, r)
        self.assertEqual(r["badge"], LOCATED, r)
        # Unchecking a category takes its venues off the map; checking it brings them back.
        self.assertIsNotNone(r["filterCategory"], r)
        self.assertLess(r["venuesWithFilterOff"], LOCATED, r)
        self.assertEqual(r["venuesFilterRestored"], LOCATED, r)
        # A venue click opens its popup and the side panel; event names link out in a new tab.
        self.assertEqual(r["panelVenue"], "Laugh Boston", r)
        self.assertEqual(r["popupLinks"], [{"text": "Stand-up Showcase", "href": "https://venue4.example.org/e/4",
                                            "target": "_blank"}], r)
        self.assertTrue(r["linkClickOpens"], r)
        # Drop a pin: the hint shows, a tap places the pin, the list sorts from it, no venue popup opens.
        self.assertTrue(r["placingHint"], r)
        self.assertIsNotNone(r["pin"], r)
        self.assertTrue(r["pinMarkerShown"], r)
        self.assertTrue(r["nearActiveAfterPin"], r)
        self.assertIn("Sorted by distance from your pin", r["bannerAfterPin"])
        self.assertEqual(r["popupAfterPinTap"], 0, r)
        # Near Me measures from you and removes the pin.
        self.assertTrue(r["nearMe"]["active"], r)
        self.assertIsNone(r["nearMe"]["pin"], r)
        self.assertFalse(r["pinMarkerAfterNearMe"], r)
        self.assertIn("Sorted by distance from your location", r["bannerNearMe"])
        lat, lng = r["centerAfterRecenter"]
        self.assertAlmostEqual(lat, 42.3601, places=3)
        self.assertAlmostEqual(lng, -71.0750, places=3)
        self.assertTrue(r["hiddenAfterToggle"], r)

    def test_vector_map(self):
        r = _run(self.html, "gl")
        if r.get("engine") != "gl":
            self.skipTest(f"MapLibre unavailable here (no WebGL or no network): fell back to {r.get('engine')}")
        self._common(r)
        # Names start off (dots with counts); the toggle shows them as pills.
        self.assertEqual(r["labelsBefore"], "none")
        self.assertEqual(r["labelsAfterToggle"], "visible")
        self.assertEqual(r["toggleTextBefore"], "Numbers Only")
        self.assertTrue(all(c.startswith("#") for c in r["colors"]), r["colors"])

    def test_leaflet_when_asked(self):
        r = _run(self.html, "leaflet")
        self.assertEqual(r["engine"], "leaflet")
        self._common(r)

    def test_leaflet_when_maplibre_fails_to_load(self):
        r = _run(self.html, "blocked")
        self.assertEqual(r["engine"], "leaflet")
        self._common(r)


class MapSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _render_page()

    def test_falls_back_to_leaflet(self):
        self.assertIn("script.onerror = () => finish('leaflet');", self.html)
        self.assertIn("if (!wantGlMap()) { mapEngine = 'leaflet'; loadLeaflet(callback); return; }", self.html)
        self.assertIn("glMap.on('error', () => { if (!styled) fallBackToLeaflet(); });", self.html)

    def test_light_theme_popup_is_readable(self):
        """The vector map's popup is dark by default; on the light theme its text turns dark too,
        so the card has to turn white with it."""
        self.assertIn('[data-theme="light"] .gl-venue-popup .maplibregl-popup-content {\n    background: #ffffff;\n    color: var(--fg);',
                      self.html)

    def test_carto_styles_follow_the_theme(self):
        self.assertIn("basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json", self.html)
        self.assertIn("basemaps.cartocdn.com/gl/positron-gl-style/style.json", self.html)
        self.assertIn("if (glMap && wasLight !== (theme === 'light')) glMap.setStyle(glStyleUrl(), { diff: false });",
                      self.html)

    def test_names_are_pills_busier_venues_first(self):
        self.assertIn("'symbol-sort-key': ['-', 0, ['get', 'count']]", self.html)
        self.assertIn("'icon-image': 'venue-pill', 'icon-text-fit': 'both'", self.html)
        self.assertIn("mapEl.classList.add('hide-pin-names');  // names start off", self.html)


if __name__ == "__main__":
    unittest.main()
