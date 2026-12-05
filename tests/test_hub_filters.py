"""End-to-end tests for unified hub filters (shows.json export + live browser filter interaction)."""
import datetime as _dt
import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

import template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNIFIED_HUBS = ("comedy", "music", "edm", "markets-festivals", "kids-family", "theater", "free", "college", "highlights")
_EST = _dt.timezone(_dt.timedelta(hours=-5))


def _chrome():
    for c in (
        os.environ.get("CHROME"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if c and os.path.exists(c):
            return c
    return None


def _node():
    return shutil.which("node")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class HubShowsJsonOnDiskTests(unittest.TestCase):
    def test_committed_unified_hubs_have_valid_shows_json(self):
        """Every unified hub page that references data-src="shows.json?v=..." must have shows.json on disk."""
        for slug in UNIFIED_HUBS:
            index_path = os.path.join(ROOT, slug, "index.html")
            if not os.path.exists(index_path):
                continue
            with open(index_path, encoding="utf-8") as f:
                html = f.read()
            m = re.search(r'data-src="shows\.json\?v=([0-9a-f]+)"', html)
            self.assertIsNotNone(m, f"{slug}/index.html missing data-src=shows.json")
            json_path = os.path.join(ROOT, slug, "shows.json")
            self.assertTrue(os.path.exists(json_path), f"{slug}/shows.json missing next to index.html")
            with open(json_path, encoding="utf-8") as f:
                raw = f.read()
            data = json.loads(raw)
            self.assertIn("venues", data, f"{slug}/shows.json missing venues key")
            self.assertIn("shows", data, f"{slug}/shows.json missing shows key")
            self.assertGreater(len(data["shows"]), 0, f"{slug}/shows.json has 0 shows")
            expected_v = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
            self.assertEqual(m.group(1), expected_v, f"{slug}/shows.json hash out of sync with index.html")


class HubFiltersBrowserTests(unittest.TestCase):
    def _sample_edm_events(self):
        # Today's show at 11 PM: the page drops today's shows two hours after they start, so a
        # 9 PM one was gone when CI ran after 11 PM Eastern
        now = _dt.datetime.now(_EST).replace(hour=23, minute=0, second=0, microsecond=0)
        later = now.replace(hour=21) + _dt.timedelta(days=3)
        return [
            {
                "name": "ALLEYCVT with Lucky",
                "venue": "Roadrunner",
                "date": later.isoformat(),
                "_time": later,
                "category": "clubbing",
                "genre": "electronic",
                "description": "Heavy bass-filled drops and dubstep night.",
                "price": "$45",
                "url": "https://example.com/alleycvt",
            },
            {
                "name": "Infra Techno Night",
                "venue": "The Phoenix Landing",
                "date": now.isoformat(),
                "_time": now,
                "category": "clubbing",
                "genre": "electronic",
                "description": "Underground techno in Central Square.",
                "price": "Free",
                "url": "https://example.com/infra",
            },
            {
                "name": "Deep House Sunday",
                "venue": "Royale",
                "date": later.isoformat(),
                "_time": later,
                "category": "clubbing",
                "genre": "electronic",
                "description": "Deep house music all night.",
                "price": "$25",
                "url": "https://example.com/house",
            },
        ]

    def test_edm_filters_work_in_browser(self):
        chrome, node = _chrome(), _node()
        if not (chrome and node):
            self.skipTest("needs node and Chrome")

        extra = {}
        html = template.render_hub_page("edm", self._sample_edm_events(), extra_files=extra)
        self.assertIn("shows.json", extra)

        with tempfile.TemporaryDirectory() as d:
            hub_dir = os.path.join(d, "edm")
            os.makedirs(hub_dir)
            with open(os.path.join(hub_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write(html)
            with open(os.path.join(hub_dir, "shows.json"), "w", encoding="utf-8") as f:
                f.write(extra["shows.json"])

            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=d)

            class QuietServer(http.server.ThreadingHTTPServer):
                def handle_error(self, request, client_address):
                    pass

            class QuietHandler(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=d, **kwargs)

                def log_message(self, format, *args):
                    pass

            httpd = QuietServer(("127.0.0.1", 0), QuietHandler)
            http_port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                cdp_port = _free_port()
                proc = subprocess.run(
                    [
                        node,
                        os.path.join(ROOT, "tests", "browser", "hub_filters.mjs"),
                        chrome,
                        f"http://127.0.0.1:{http_port}/edm/",
                        str(cdp_port),
                        "alleycvt",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
            finally:
                httpd.shutdown()
                httpd.server_close()

        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])

        self.assertEqual(res["showsStatus"], 200, f"shows.json did not return 200: {res}")
        self.assertEqual(res["pageErrors"], [], f"JS errors on page: {res['pageErrors']}")
        self.assertEqual(len(res["initial"]), 3, res)

        # Search narrowed to ALLEYCVT only
        self.assertEqual(res["afterSearch"], ["ALLEYCVT with Lucky"], res)
        self.assertIn("1", res["searchCount"])
        # Reset restored all 3
        self.assertEqual(len(res["afterReset1"]), 3, res)
        # City checkbox removed at least one show
        self.assertIsNotNone(res["afterBoro"])
        self.assertLess(len(res["afterBoro"]), 3, res)
        # Style checkbox removed at least one show
        self.assertIsNotNone(res["afterStyle"])
        self.assertLess(len(res["afterStyle"]), 3, res)
        # Free checkbox left only Infra Techno Night
        self.assertEqual(res["afterFree"], ["Infra Techno Night"], res)
        # Today dropdown left only Infra Techno Night
        self.assertEqual(res["afterToday"], ["Infra Techno Night"], res)
        # Final reset restored all 3
        self.assertEqual(len(res["finalTitles"]), 3, res)

    def _run_browser_check(self, slug, events, search_term):
        chrome, node = _chrome(), _node()
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        extra = {}
        html = template.render_hub_page(slug, events, extra_files=extra)
        self.assertIn("shows.json", extra)

        with tempfile.TemporaryDirectory() as d:
            hub_dir = os.path.join(d, slug)
            os.makedirs(hub_dir)
            with open(os.path.join(hub_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write(html)
            with open(os.path.join(hub_dir, "shows.json"), "w", encoding="utf-8") as f:
                f.write(extra["shows.json"])

            class QuietServer(http.server.ThreadingHTTPServer):
                def handle_error(self, request, client_address):
                    pass

            class QuietHandler(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=d, **kwargs)

                def log_message(self, format, *args):
                    pass

            httpd = QuietServer(("127.0.0.1", 0), QuietHandler)
            http_port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                cdp_port = _free_port()
                proc = subprocess.run(
                    [
                        node,
                        os.path.join(ROOT, "tests", "browser", "hub_filters.mjs"),
                        chrome,
                        f"http://127.0.0.1:{http_port}/{slug}/",
                        str(cdp_port),
                        search_term,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
            finally:
                httpd.shutdown()
                httpd.server_close()

        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_free_filters_work_in_browser(self):
        now = _dt.datetime.now(_EST).replace(hour=18, minute=0, second=0, microsecond=0)
        later = now + _dt.timedelta(days=2)
        events = [
            {
                "name": "Free Jazz at the Library",
                "venue": "Boston Public Library",
                "date": now.isoformat(),
                "_time": now,
                "category": "music",
                "price": "Free",
                "url": "https://example.com/bpl-jazz",
            },
            {
                "name": "Cambridge Open Mic Comedy",
                "venue": "The Comedy Studio",
                "date": later.isoformat(),
                "_time": later,
                "category": "comedy",
                "price": "Free",
                "url": "https://example.com/open-mic",
            },
        ]
        res = self._run_browser_check("free", events, "jazz")
        self.assertEqual(res["showsStatus"], 200, res)
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(len(res["initial"]), 2, res)
        self.assertEqual(res["afterSearch"], ["Free Jazz at the Library"], res)
        self.assertEqual(len(res["afterReset1"]), 2, res)
        self.assertEqual(res["afterToday"], ["Free Jazz at the Library"], res)
        self.assertEqual(len(res["finalTitles"]), 2, res)

    def test_college_filters_work_in_browser(self):
        now = _dt.datetime.now(_EST).replace(hour=19, minute=0, second=0, microsecond=0)
        later = now + _dt.timedelta(days=2)
        events = [
            {
                "name": "Boston University Men's Hockey vs Harvard",
                "venue": "Agganis Arena",
                "_source_venue": "BU Terriers Athletics",
                "date": later.isoformat(),
                "_time": later,
                "category": "sports",
                "price": "$20",
                "url": "https://goterriers.com/g1",
            },
            {
                "name": "MIT Symphony Orchestra Concert",
                "venue": "Kresge Auditorium (MIT)",
                "_source_venue": "MIT Events",
                "date": now.isoformat(),
                "_time": now,
                "category": "music",
                "price": "Free",
                "url": "https://calendar.mit.edu/e1",
            },
        ]
        res = self._run_browser_check("college", events, "hockey")
        self.assertEqual(res["showsStatus"], 200, res)
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(len(res["initial"]), 2, res)
        self.assertEqual(res["afterSearch"], ["Boston University Men's Hockey vs Harvard"], res)
        self.assertEqual(len(res["afterReset1"]), 2, res)
        self.assertEqual(res["afterFree"], ["MIT Symphony Orchestra Concert"], res)
        self.assertEqual(res["afterToday"], ["MIT Symphony Orchestra Concert"], res)
        self.assertEqual(len(res["finalTitles"]), 2, res)


if __name__ == "__main__":
    unittest.main()
