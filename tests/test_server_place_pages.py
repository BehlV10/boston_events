"""export_html keeps the scraped sources list intact while it writes venue pages (the API ranking reads it after)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ServerNames(unittest.TestCase):
    def test_venue_pages_do_not_reuse_the_sources_name(self):
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        start = src.index("def export_html(")
        body = src[start:src.index("\ndef ", start + 1)]
        self.assertIsNone(re.search(r"^\s+venues\s*=\s*venue_pages\.", body, re.M), "venue pages reuse `venues`")
        self.assertIn("venue_index = venue_pages.venue_index(place_events)", body)


if __name__ == "__main__":
    unittest.main()
