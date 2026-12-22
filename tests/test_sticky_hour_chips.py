"""Phones: every card shows its own start time, in one continuous list (no pinned time marks between cards)."""
import os
import re
import unittest

SRC = open(os.path.join(os.path.dirname(__file__), "..", "template.py"), encoding="utf-8").read()


HOME = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()


class PhoneCardTest(unittest.TestCase):
    def test_no_time_marks_or_started_labels(self):
        for gone in ("hour-chip", "Happening now", 'content: "started "', "Price not listed", "↻ weekly"):
            self.assertNotIn(gone, SRC, gone)
            self.assertNotIn(gone, HOME, gone)

    def test_other_times_and_calendar_end_the_details_line(self):
        line = SRC[SRC.index('<div class="venue-tag"><span class="vt1">'):]
        line = line[:line.index("</div>")]
        self.assertLess(line.index("extra_html"), line.index("cal_html"))

    def test_phone_details_are_two_lines_that_never_wrap(self):
        self.assertIn(".event .vt1, .event .vt2 { display:flex; align-items:center; gap:5px; min-width:0; white-space:nowrap; }", HOME)
        line2 = SRC[SRC.index('<span class="vt2">'):]
        line2 = line2[:line2.index("</div>")]
        self.assertIn("{geo_btn}", line2)
        self.assertIn("{cal_html}", line2)

    def test_day_heading_sticks_and_the_buttons_do_not(self):
        self.assertIn("position: sticky", SRC[SRC.index("  .day h2 {{"):][:260])
        self.assertNotIn(".home-bar { position:sticky", HOME)
        self.assertIn("function uxHeadNow()", HOME)  # the heading names the area and category in view

    def test_no_scroll_box_ancestors(self):
        # overflow-x: hidden alone turns html/body and .layout into scroll boxes, so nothing
        # inside them can stick. Each must be followed by overflow-x: clip.
        for m in re.finditer(r"overflow-x: hidden;\n(\s*)(\S.*)", SRC):
            ctx = SRC[max(0, m.start() - 300):m.start()]
            if "html, body {{" in ctx or ".layout {{" in ctx:
                self.assertTrue(m.group(2).startswith("overflow-x: clip;"), ctx[-120:])


if __name__ == "__main__":
    unittest.main()
