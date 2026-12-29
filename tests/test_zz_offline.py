"""No test may reach another site: the scrape and the deploy wait for this suite.

unittest imports every test module before it runs the first test, so the block below covers the
whole suite. This module sorts last, so its test sees every attempt, including the ones a scraper
swallowed. A test that needs a page uses tests/saved_pages.py.
"""
import os
import re
import socket
import traceback
import unittest

import exhibitions
import film_posters
import market_images
import song_preview
import template
import theater_deals

LIVE = os.environ.get("LIVE_PAGES") == "1"  # scripts/check_live_sources.py
_LOCAL = {None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0"}
_attempts = []
# The deploy runs this suite with its keys set, a pull request without: with a key, a test that only reached the
# "no key" path elsewhere asks the real service. No test may depend on that, so none sees a key (tests set their own).
_KEYS = ("AMC_VENDOR_KEY", "GRACENOTE_API_KEY", "SERPAPI_KEY", "TMDB_READ_TOKEN", "EVENTBRITE_TOKEN", "TICKETMASTER_API_KEY")


def _refuse(host):
    calls = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_stack()
             if os.sep + "tests" + os.sep in f.filename or f.filename.endswith("scrapers.py")]
    calls = [c for c in calls if "test_zz_offline" not in c]
    _attempts.append(f"{host} ({' > '.join(calls[:3])})")  # the test, then the reader it called


if not LIVE:
    for _key in _KEYS:
        os.environ.pop(_key, None)

    _getaddrinfo, _connect = socket.getaddrinfo, socket.socket.connect

    def _blocked_getaddrinfo(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in _LOCAL:
            _refuse(name)
            raise socket.gaierror(socket.EAI_NONAME, "tests run offline")
        return _getaddrinfo(host, *args, **kwargs)

    def _blocked_connect(self, address):
        if isinstance(address, tuple) and address[0] not in _LOCAL:
            _refuse(address[0])
            raise ConnectionRefusedError("tests run offline")
        return _connect(self, address)

    socket.getaddrinfo, socket.socket.connect = _blocked_getaddrinfo, _blocked_connect

    # Every full page render asks for the weather and the open ticket lotteries. Answer for them here;
    # a test about either one patches its own answer over this.
    template.fetch_boston_weather = lambda: {"temp": 41, "icon": "☀️", "label": "Clear"}
    template.fetch_luckyseat_boston = lambda: []

    # A page render also looks up posters, pictures, theater deals and exhibitions that its saved copy lacks or has held too long, so
    # whether a test went online depended on the hour and on that day's listings. In tests the saved copy is what there is.
    def _no_poster_lookup(names):
        raise film_posters.RateLimited("tests run offline")  # stops asking and records no miss

    def _no_song_lookup(name):
        raise song_preview.RateLimited("tests run offline")  # stops asking and records no miss

    _refresh_deals, _refresh_exhibitions = theater_deals.refresh, exhibitions.refresh

    # Tests of the refresh itself bring their own pages (fetch=)
    def _saved_deals(city, path=theater_deals.SNAPSHOT, **kwargs):
        return _refresh_deals(city, path, **kwargs) if "fetch" in kwargs else theater_deals.load(path)

    def _saved_exhibitions(path=exhibitions.SNAPSHOT, *args, **kwargs):
        return _refresh_exhibitions(path, *args, **kwargs) if "fetch" in kwargs else exhibitions.load_snapshot(path)

    film_posters._lookup_batch = _no_poster_lookup
    song_preview._lookup = _no_song_lookup
    market_images._fetch_og_image = lambda url: ""
    theater_deals.refresh = _saved_deals
    exhibitions.refresh = _saved_exhibitions


@unittest.skipIf(LIVE, "checking the real sites")
class OfflineTest(unittest.TestCase):
    maxDiff = None

    def test_no_test_reached_another_site(self):
        seen = list(_attempts)
        self.assertEqual(seen, [], "these need a saved page (tests/saved_pages.py) or a mock")

    def test_every_key_of_the_deploy_is_hidden(self):
        workflow = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", "scrape.yml")
        with open(workflow, encoding="utf-8") as f:
            env = f.read().split("steps:")[0]  # the job's own env, which the test step inherits
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", env)) - set(_KEYS), set())
        self.assertEqual([k for k in _KEYS if k in os.environ], [])

    def test_the_block_works(self):
        before = len(_attempts)
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 80), timeout=2)
        self.assertEqual(len(_attempts), before + 1)
        del _attempts[before:]

    def test_browsers_run_offline_too(self):
        """The block above can't see into headless Chrome (the map test fetched its library from a CDN)."""
        tests = os.path.dirname(os.path.abspath(__file__))
        for folder in (tests, os.path.join(tests, "browser")):
            for name in sorted(os.listdir(folder)):
                if name.endswith((".py", ".mjs")) and name != os.path.basename(__file__):
                    with open(os.path.join(folder, name), encoding="utf-8") as f:
                        code = f.read()
                    self.assertEqual(code.count('"--headless=new"'), code.count('"--host-resolver-rules=MAP * ~NOTFOUND'), name)


if __name__ == "__main__":
    unittest.main()
