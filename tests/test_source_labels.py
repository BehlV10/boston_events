"""The venue filter and the homepage directory showed our own source labels to visitors (Dec 2026):
"Meetup group: bostonkaraoke", "Cinema showtimes (SerpApi)", "Boston Shows (venues we can't read)",
"... (own calendar)", and "Downtown Boston BID" twice."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import template  # noqa: E402
from template import source_label  # noqa: E402


class SourceLabelTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(source_label("Meetup group: boston-walking"), "Boston Walking (Meetup)")
        self.assertEqual(source_label("Meetup group: rocco-ricci-s-life-drawing-studio-in-allston"),
                         "Rocco Ricci's Life Drawing Studio in Allston (Meetup)")
        self.assertEqual(source_label("Cinema showtimes (SerpApi)"), "Cinema showtimes")
        self.assertEqual(source_label("Boston Shows (venues we can't read)"), "Boston Shows (more venues)")
        self.assertEqual(source_label("Bill's Bar (own calendar)"), "Bill's Bar")
        self.assertEqual(source_label("The Anchor Boston (Eventbrite) (via Eventbrite)"), "The Anchor Boston (via Eventbrite)")
        self.assertEqual(source_label("Lamplighter Brewing (via Eventbrite)"), "Lamplighter Brewing (via Eventbrite)")
        self.assertEqual(source_label("Macaroni KID (local parent calendars)"), "Macaroni KID")
        self.assertEqual(source_label("Club Passim"), "Club Passim")

    def test_venue_filter_shows_labels_but_filters_on_source_names(self):
        when = (datetime.now(template.EASTERN) + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
        ev = lambda n, i: {"name": f"Show {i}", "date": when.isoformat(), "venue": "Somewhere", "category": "music",
                           "url": f"https://x{i}.example.org/e"}
        venues = [{"venue": "Meetup group: bostonkaraoke", "url": "https://www.meetup.com/bostonkaraoke/", "events": [ev(0, 0)]},
                  {"venue": "Downtown Boston BID", "url": "https://a.example.org/", "events": [ev(0, 1)]},
                  {"venue": "Downtown Boston BID", "url": "https://b.example.org/", "events": [ev(0, 2)]}]
        html = template.render_page(venues)
        boxes = re.findall(r'<input type="checkbox" class="venue-chk" value="([^"]*)" checked>\s*<span>([^<]*)<', html)
        self.assertIn(("Meetup group: bostonkaraoke", "Bostonkaraoke (Meetup) "), boxes)
        self.assertEqual([v for v, _ in boxes].count("Downtown Boston BID"), 1)
        self.assertNotIn(">Meetup group: bostonkaraoke<", html)


if __name__ == "__main__":
    unittest.main()
