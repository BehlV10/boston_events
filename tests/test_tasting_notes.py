"""Tasting Notes, read from a saved copy of https://tastingnotes.events/api/events (2026-12-24)."""
import json
import os
import unittest
from unittest.mock import patch

from scrapers import UA_CHROME, scrape_tasting_notes

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "tasting_notes.json")


class TestTastingNotes(unittest.TestCase):
    def test_sessions(self):
        with open(FIXTURE) as f:
            payload = json.load(f)
        with patch("scrapers._SESSION.get") as get:
            get.return_value.json.return_value = payload
            events = scrape_tasting_notes("https://tastingnotes.events/api/events", UA_CHROME)
        self.assertEqual(len(events), 4)
        first = events[0]
        self.assertEqual(first["name"], "Tasting Notes: What makes a life well lived?")
        self.assertEqual(first["date"], "2027-01-25T18:30:00-05:00")
        self.assertEqual((first["venue"], first["city"], first["price"]), ("Remnant Brewing", "somerville", "$35"))
        self.assertEqual((events[1]["venue"], events[1]["city"]), ("Tasting Notes (Cambridge)", "cambridge"))
        self.assertEqual((events[3]["name"], events[3]["city"]),
                         ("Tasting Notes: A talk and conversation over drinks", "boston"))


if __name__ == "__main__":
    unittest.main()
