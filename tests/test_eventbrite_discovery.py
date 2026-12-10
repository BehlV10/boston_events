"""scripts/discover_eventbrite.py, the eventbrite_organizers.json loader, and the shared home lock."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))  # appended: scripts/test_scrapers.py must not shadow tests/
import scrapers  # noqa: E402
import discover_eventbrite as disc  # noqa: E402


def _row(eid, org, lat=42.37, lng=-71.1, online=False, tags=("Music",)):
    return {"eid": eid, "org": org, "lat": lat, "lng": lng, "online": online, "tags": list(tags)}


class LoaderTest(unittest.TestCase):
    def _load(self, sources, existing):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"sources": sources, "excluded": [], "pending": []}, f)
        try:
            return scrapers.load_eventbrite_organizers(f.name, existing=existing)
        finally:
            os.unlink(f.name)

    def test_reads_organizer_pages_and_skips_ones_already_scraped(self):
        existing = [{"name": "Versus Boston (via Eventbrite)", "url": "https://www.eventbrite.com/o/versus-105910382141"}]
        out = self._load([{"id": "105910382141", "name": "Versus"},
                          {"id": "555000111", "name": "Cambridge Jazz Nights", "category": "music"},
                          {"id": "555000111", "name": "Duplicate row"},
                          {"id": "not-a-number", "name": "Bad"}], existing)
        self.assertEqual([(v["name"], v["url"], v["default_category"]) for v in out],
                         [("Cambridge Jazz Nights (via Eventbrite)", "https://www.eventbrite.com/o/555000111", "music")])
        self.assertIs(out[0]["scraper"], scrapers.scrape_eventbrite_org)

    def test_name_clash_gets_the_id(self):
        existing = [{"name": "Lamplighter (via Eventbrite)", "url": "https://lamplighter.example/"}]
        out = self._load([{"id": "777000222", "name": "Lamplighter"}], existing)
        self.assertEqual(out[0]["name"], "Lamplighter (Eventbrite 777000222)")

    def test_committed_file_loads(self):
        with open(scrapers.EVENTBRITE_ORGANIZERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        self.assertTrue({"sources", "excluded", "pending"} <= set(data))


class DiscoveryTest(unittest.TestCase):
    def test_tally_keeps_in_person_events_near_boston(self):
        orgs = disc.tally([_row(1, 10), _row(2, 10), _row(3, 20, lat=40.71, lng=-74.0),
                           _row(4, 30, online=True), _row(5, None)])
        self.assertEqual(set(orgs), {"10"})
        self.assertEqual(len(orgs["10"]["eids"]), 2)

    def test_known_ids_include_hand_written_organizer_pages(self):
        ids = disc.known_ids({"sources": [{"id": "1"}], "excluded": [{"id": "2"}], "pending": []})
        self.assertTrue({"1", "2", "105910382141", "18029151775"} <= ids)
        # fetched inside hand-written scrapers, not listed as a source url
        self.assertTrue({"39699614543", "74507930", "53423796003"} <= ids)

    def test_search_urls_cover_places_and_existing_searches(self):
        urls = disc.search_urls()
        self.assertIn("https://www.eventbrite.com/d/ma--somerville/music--events/", urls)
        self.assertIn("https://www.eventbrite.com/d/ma--boston/events/", urls)
        self.assertEqual(len(urls), len(set(urls)))

    def test_page_results_reads_search_and_browse_pages(self):
        ev = {"eventbrite_event_id": "1", "primary_organizer_id": "9"}
        search = {"search_data": {"events": {"results": [ev]}}}
        browse = {"search_data": {}, "event_data": {"category_search": {"events": {"results": [ev, ev]}},
                                                    "active_search": {"events": {"results": [ev, ev]}}}}
        self.assertEqual(len(disc.page_results(search)), 1)
        self.assertEqual(len(disc.page_results(browse)), 2)  # /d/<town>/music--events/ -> /b/<town>/music/
        self.assertEqual(disc.page_results({"event_data": {"category_search": None}}), [])
        html = "<script>window.__SERVER_DATA__ = " + json.dumps(browse) + ";</script>"
        self.assertEqual(len(disc.page_results(disc._server_data(html))), 2)

    def test_verify_counts_local_share(self):
        def ev(lat, lng, title, online=False):
            return {"name": {"text": title}, "online_event": online, "organizer": {"name": "Touring Promoter"},
                    "venue": {"latitude": str(lat), "longitude": str(lng)}}
        body = {"events": [ev(42.35, -71.06, "Boston show"), ev(40.71, -74.0, "NYC show"),
                           ev(40.71, -74.0, "NYC show 2"), ev(0, 0, "Stream", online=True)]}
        resp = SimpleNamespace(status_code=200, json=lambda: body)
        with mock.patch.object(disc.requests, "get", return_value=resp):
            upcoming, share, name, titles = disc.verify("123")
        self.assertEqual((upcoming, round(share, 2), name, titles), (1, 0.33, "Touring Promoter", ["Boston show"]))

    def test_vendor_signals(self):
        self.assertTrue(disc.vendor_signals("Boston Harbor Cruises", []))
        self.assertTrue(disc.vendor_signals("Boston Walks", ["Freedom Trail tour (daily)"] * 20))
        self.assertEqual(disc.vendor_signals("The Jungle", ["Comedy night"] * 3 + ["Trivia"]), [])

    def test_discover_writes_keepers_and_holds_vendors(self):
        rows = [_row(1, 11), _row(2, 11), _row(3, 22, tags=("Tours",)), _row(4, 22), _row(5, 33), _row(6, 33)]
        feeds = {"11": (5, 1.0, "Somerville Shows", ["a", "b"]),
                 "22": (6, 1.0, "Boston Duck Tours", ["Tour"] * 6),
                 "33": (4, 0.2, "Touring Promoter", ["x"])}
        with tempfile.TemporaryDirectory() as tmp:
            rows_path = os.path.join(tmp, "rows.jsonl")
            with open(rows_path, "w") as f:
                f.writelines(json.dumps(r) + "\n" for r in rows)
            path = os.path.join(tmp, "eventbrite_organizers.json")
            data = {"sources": [], "excluded": [], "pending": []}
            args = SimpleNamespace(rows=rows_path, gap=0, max_pages=0, min_seen=2, dry_run=False)
            with mock.patch.object(disc, "verify", side_effect=feeds.get), mock.patch.object(disc, "API_GAP", 0):
                disc.discover(args, data, path)
            with open(path) as f:
                saved = json.load(f)
        self.assertEqual([s["name"] for s in saved["sources"]], ["Somerville Shows"])
        self.assertEqual([p["name"] for p in saved["pending"]], ["Boston Duck Tours"])


class HomeLockPointerTest(unittest.TestCase):
    """scripts/home_lock.py loads nyc_events' lock module; without one it runs unlocked."""

    def _load_pointer(self, env_path, candidates_extra=()):
        spec = importlib.util.spec_from_file_location("home_lock_under_test", os.path.join(ROOT, "scripts", "home_lock.py"))
        mod = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {"NYC_EVENTS_HOME_LOCK": env_path}), \
                mock.patch("os.path.expanduser", side_effect=lambda p: p.replace("~", "/nonexistent-home")):
            spec.loader.exec_module(mod)
        return mod

    def test_uses_nyc_module_when_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "home_lock.py")
            with open(fake, "w") as f:
                f.write(textwrap.dedent("""
                    import contextlib
                    CALLS = []
                    class LockTimeout(RuntimeError): pass
                    @contextlib.contextmanager
                    def site_lock(site, **kw):
                        CALLS.append(site)
                        yield
                """))
            mod = self._load_pointer(fake)
            with mod.site_lock("posh"):
                pass
            self.assertEqual(mod.SOURCE, fake)
            self.assertEqual(mod._shared.CALLS, ["posh"])

    def test_runs_unlocked_without_an_nyc_clone(self):
        mod = self._load_pointer("/nonexistent/home_lock.py")
        self.assertIsNone(mod.SOURCE)
        with mod.site_lock("posh"):
            pass

    def test_no_overpass_query_without_the_nyc_client(self):
        mod = self._load_pointer("/nonexistent/home_lock.py")
        with mock.patch("requests.post") as post, mock.patch("requests.Session") as session:
            self.assertIsNone(mod.overpass_query("[out:json];node(1);out;"))
            self.assertIsNone(mod.overpass_query_tiled(lambda box: "q", "0,0,1,1"))
        post.assert_not_called()
        session.assert_not_called()

    def test_overpass_goes_through_the_nyc_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "home_lock.py"), "w") as f:
                f.write("import contextlib\nclass LockTimeout(RuntimeError): pass\n"
                        "def site_lock(site, **kw): return contextlib.nullcontext()\n")
            with open(os.path.join(tmp, "overpass_client.py"), "w") as f:
                f.write("CALLS = []\ndef query(ql): CALLS.append(ql); return 'ok'\n"
                        "def query_tiled(build, bbox): return build(bbox)\n")
            mod = self._load_pointer(os.path.join(tmp, "home_lock.py"))
            self.assertEqual(mod.overpass_query("Q"), "ok")
            self.assertEqual(mod.overpass_query_tiled(lambda box: "B" + box, "0,0,1,1"), "B0,0,1,1")

    def test_scripts_take_their_lock(self):
        for script, call in {"snapshot_posh.py": '_site_lock("posh")', "discover_eventbrite.py": '_site_lock("eventbrite")',
                             "discover_venues.py": "home_lock.overpass_query"}.items():
            with open(os.path.join(ROOT, "scripts", script), encoding="utf-8") as f:
                self.assertIn(call, f.read(), script)

    def test_posh_snapshot_loads_the_lock_under_isolated_mode(self):
        code = ("import runpy; m = runpy.run_path(%r, run_name='x'); m['_site_lock']('posh')"
                % os.path.join(ROOT, "scripts", "snapshot_posh.py"))
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == "__main__":
    unittest.main()
