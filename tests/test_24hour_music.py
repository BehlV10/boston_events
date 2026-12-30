"""24 Hour Music sells The Burren's shows, some of them at the Somerville Theatre down the street."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class VenueInTitle(unittest.TestCase):
    def test_a_burren_show_at_the_somerville_theatre_is_listed_there(self):
        night = datetime.now(scrapers.EASTERN) + timedelta(days=30)

        def perf(event, eid):
            return {"Event": event, "EventID": eid, "Venue": "The Burren", "VenueCity": "Somerville",
                    "PerformanceDateTime": f"{night:%A, %B %d, %Y} 08:00:00 PM"}
        reply = mock.Mock()
        reply.json.return_value = {"performance": [
            perf("LUNASA @ Somerville Theater!  (Tix Available @ SOMERVILLE THEATER WEBSITE.  Links Below", 1735),
            perf("Hrushka, Wendy Lucas", 1700)]}
        with mock.patch.object(scrapers, "_SESSION") as session:
            session.get.return_value = reply
            evs = scrapers.scrape_24hour_music("https://tickets.24hourmusic.com/", "ua")
        self.assertEqual([(e["name"], e["venue"]) for e in evs], [
            ("LUNASA", "Somerville Theatre"), ("Hrushka, Wendy Lucas", "The Burren (Somerville)")])
        source = next(v for v in scrapers.VENUES if v["name"] == "24 Hour Music")
        evs = scrapers._normalize_and_filter_events(evs, source)
        self.assertEqual([e["category"] for e in evs], ["music", "music"])


if __name__ == "__main__":
    unittest.main()
