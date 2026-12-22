"""No test may reach another site: the scrape and the deploy wait for this suite.

unittest imports every test module before it runs the first test, so the block below covers the
whole suite. This module sorts last, so its test sees every attempt, including the ones a scraper
swallowed. A test that needs a page uses tests/saved_pages.py.
"""
import os
import socket
import traceback
import unittest

import template

LIVE = os.environ.get("LIVE_PAGES") == "1"  # scripts/check_live_sources.py
_LOCAL = {None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0"}
_attempts = []


def _refuse(host):
    calls = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_stack()
             if os.sep + "tests" + os.sep in f.filename or f.filename.endswith("scrapers.py")]
    calls = [c for c in calls if "test_zz_offline" not in c]
    _attempts.append(f"{host} ({' > '.join(calls[:3])})")  # the test, then the reader it called


if not LIVE:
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


@unittest.skipIf(LIVE, "checking the real sites")
class OfflineTest(unittest.TestCase):
    maxDiff = None

    def test_no_test_reached_another_site(self):
        seen = list(_attempts)
        self.assertEqual(seen, [], "these need a saved page (tests/saved_pages.py) or a mock")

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
