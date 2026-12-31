"""Every source's settings fit its reader. One that doesn't only shows up as an error in the live run (NYC's South House,
Dec 31, 2026)."""
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class SourceSettings(unittest.TestCase):
    def test_a_sources_settings_fit_its_reader(self):
        for v in scrapers.VENUES:
            if callable(v.get("scraper")) and v.get("kwargs"):
                with self.subTest(v["name"]):
                    inspect.signature(v["scraper"]).bind(v["url"], v.get("ua"), **v["kwargs"])


if __name__ == "__main__":
    unittest.main()
