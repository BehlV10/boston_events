"""Meetup groups from meetup_groups.json become their own sources (port of nyc_events#93)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class MeetupGroupSources(unittest.TestCase):
    def test_committed_list_loads_and_is_registered(self):
        groups = scrapers._load_meetup_groups()
        self.assertGreaterEqual(len(groups), 20)
        names = {v["name"] for v in scrapers._ALL_VENUES}
        self.assertIn(f"Meetup group: {groups[0][0]}", names)

    def test_hand_listed_groups_and_bad_slugs_are_skipped(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"groups": [{"slug": "boston-hiking", "category": "outdoors"},
                                  {"slug": "new-group", "category": "art"},
                                  {"slug": "../evil"}]}, f)
        self.addCleanup(os.unlink, f.name)
        orig = scrapers.MEETUP_GROUPS_FILE
        try:
            scrapers._load_meetup_groups.__defaults__ = (f.name,)
            srcs = scrapers.meetup_group_sources([{"url": "https://www.meetup.com/boston-hiking/events/"}])
        finally:
            scrapers._load_meetup_groups.__defaults__ = (orig,)
        self.assertEqual([(s["name"], s["default_category"], s["scraper"]) for s in srcs],
                         [("Meetup group: new-group", "art", scrapers.scrape_meetup_group)])

    def test_one_group_page_parses(self):
        if os.environ.get("NETWORK_TESTS") != "1":
            self.skipTest("set NETWORK_TESTS=1 to fetch a live group page")
        evs = scrapers.scrape_meetup_group("https://www.meetup.com/bostonuke/events/", scrapers.UA_CHROME)
        self.assertTrue(evs)


if __name__ == "__main__":
    unittest.main()
