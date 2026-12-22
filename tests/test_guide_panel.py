import re
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import comedy_hub  # noqa: E402


class GuidePanelTests(unittest.TestCase):
    def _payload(self):
        row = {"venue": "Club A", "area": "SoHo", "vpage": "../venues/club-a/", "lat": 40.7, "lng": -74.0, "title": "Late Show", "url": "https://x.test/1",
               "date": "2030-01-05", "time_lbl": "8 PM", "hour": 20, "borough": comedy_hub.BOROUGH_ORDER[0], "style": "standup", "cta": "Tickets from $10 →", "image": "",
               "desc": "", "free": False, "soldout": False, "pick": False, "epoch": 1893891600}
        rows = [dict(row, title="Gone", soldout=True), dict(row, page="late-show-abc123"), dict(row, title="Later", page="late-show-abc123")]
        return comedy_hub.compact_payload(rows, date(2030, 1, 5))

    def test_cards_name_their_place_in_the_data(self):
        """The first page skips sold-out shows, so a card's position on the page isn't its position in shows.json."""
        html, shown, _total = comedy_hub.initial_list_html(self._payload())
        self.assertEqual(shown, 2)
        self.assertEqual(re.findall(r'<article class="ch-card" data-i="(\d+)"', html), ["1", "2"])

    def test_event_page_slugs_are_listed_once(self):
        payload = self._payload()
        self.assertEqual(payload["pages"], ["late-show-abc123"])
        self.assertEqual([s.get("g") for s in payload["shows"]], [None, 0, 0])

    def test_events_are_tagged_with_their_page(self):
        import event_pages
        a, b = {"name": "Late Show", "venue": "Club A"}, {"name": "Other", "venue": "Club A"}
        event_pages.tag_pages([a, b], {"late-show-abc123": {"events": [dict(a)]}})
        self.assertEqual((a.get("_page_slug"), b.get("_page_slug")), ("late-show-abc123", None))

    def test_script_only_uses_names_it_defines(self):
        """Boston's script has no TZ, and the panel stopped with an error when it was used."""
        js = comedy_hub.COMEDY_JS
        if ", today, TZ)" in js:
            self.assertIn("var TZ = ", js)

    def test_panel_opens_from_guides(self):
        self.assertIn("eventPanel({ card: '#ch-list .ch-card'", comedy_hub.COMEDY_JS)
        self.assertIn(r"/\$[\d.,]+/", comedy_hub.COMEDY_JS)   # the price in a ticket button
        self.assertIn(".ev-panel {", comedy_hub.COMEDY_CSS)
        self.assertIn(".ev-panel * { box-sizing:border-box; }", comedy_hub.COMEDY_CSS)   # Boston's ticket button ran off the edge


if __name__ == "__main__":
    unittest.main()
