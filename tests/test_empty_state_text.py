"""The homepage's source must not say "0 venues with events" or "No events found" above a full
list: link previews, search snippets and reader views read the hidden map header and empty-state
box as the page's own text (seen on wickedbostonevents.com, Dec 2026)."""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# test_venue_coords puts scripts/ first on sys.path; borrow its page renderer and put the path back.
_saved_path = list(sys.path)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from test_venue_coords import _render_page  # noqa: E402
sys.path[:] = _saved_path


class EmptyStateTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _render_page()
        # Markup only: drop scripts and styles, which hold the JS that writes the text when it's true.
        cls.markup = re.sub(r"(?s)<(script|style)\b.*?</\1>", "", cls.html)

    def test_map_count_is_hidden_until_counted(self):
        self.assertNotIn("venues with events", self.markup)
        self.assertRegex(self.markup, r'<span class="map-hint" id="map-venue-hint" hidden>')
        self.assertIn('<strong id="map-venue-count"></strong>', self.markup)
        # The script fills in the count and the words, and hides the hint at zero.
        self.assertIn("countHint.hidden = venueMap.size === 0", self.html)

    def test_no_events_sentence_is_written_only_when_true(self):
        text = re.sub(r"<[^>]+>", " ", self.markup)
        self.assertNotIn("No events found", text)
        self.assertIn('data-msg="No events found for this selection."', self.markup)
        self.assertIn("msgP.textContent = msgP.dataset.msg", self.html)


if __name__ == "__main__":
    unittest.main()
