"""export_html keeps the scraped sources list intact while it writes venue pages (the API ranking reads it after)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ServerNames(unittest.TestCase):
    def test_venue_pages_do_not_reuse_the_sources_name(self):
        src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        body = src[src.index("def export_html("):src.index("def _camps_checked_date(")]
        self.assertIsNone(re.search(r"^\s+venues\s*=", body, re.M), "export_html reassigns `venues`")


if __name__ == "__main__":
    unittest.main()
