"""Phones: the "7 PM" hour chip is a sticky row that stays pinned while you scroll that hour."""
import os
import re
import unittest

SRC = open(os.path.join(os.path.dirname(__file__), "..", "template.py"), encoding="utf-8").read()


class StickyHourChipTest(unittest.TestCase):
    def test_happening_now_group(self):
        # Events already under way lead the list under one "Happening now" mark, and on phones show
        # "until 8:00 PM" (or "started 7:30 PM" when there's no end time).
        self.assertIn("const live = (isToday || stillLiveFromYesterday) && !isPast && m.epoch > 0 && m.epoch <= nowEpoch;", SRC)
        self.assertIn("setHourChip(li, m, 'Happening now', 'now')", SRC)
        self.assertIn('content: "until ";', SRC)
        self.assertIn('content: "started ";', SRC)
        self.assertIn(".event.tchip.live.when-time-only:not(.past-time) .when", SRC)  # beats the hide rule

    def test_a_mark_for_every_start_time(self):
        # One mark per start time ("8 PM", then a lighter "8:30 PM"), so on phones no card repeats
        # its start time and none is left without one (port of nyc_events#328).
        self.assertNotIn("on-hour-only", SRC)
        self.assertIn("setHourChip(li, m, startLabel(sKey), sKey >= 0 && sKey % 60 !== 0 ? 'minor' : '')", SRC)
        self.assertIn(".event.tchip .wt {{", SRC)
        # Upcoming cards show no end time either; only events already under way say "until …".
        until_rules = re.findall(r"([^\n]*)\{\{\n\s*content: \"until \";", SRC)
        self.assertEqual(until_rules, ["    .event.tchip.live .wt-end::before "])
        self.assertIn(".event.tchip .wt-end {{", SRC)
        self.assertIn("clone.classList.remove('hidden', 'tchip')", SRC)  # distance list shows times

    def test_chip_is_a_sticky_row_on_phones_only(self):
        self.assertIn(".hour-chip {{ display: none; }}", SRC)  # desktop has its time column
        mobile = SRC[SRC.index("Start-time marks: one per start time"):]
        self.assertIn("@media (max-width: 860px)", SRC[:SRC.index("Start-time marks: one per start time")])
        chip = mobile[mobile.index(".hour-chip {{"):]
        chip = chip[:chip.index("}}")]
        self.assertIn("position: sticky;", chip)
        self.assertIn("background: var(--card);", chip)  # covers the cards scrolling under it

    def test_no_scroll_box_ancestors(self):
        # overflow-x: hidden alone turns html/body and .layout into scroll boxes, so nothing
        # inside them can stick. Each must be followed by overflow-x: clip.
        for m in re.finditer(r"overflow-x: hidden;\n(\s*)(\S.*)", SRC):
            ctx = SRC[max(0, m.start() - 300):m.start()]
            if "html, body {{" in ctx or ".layout {{" in ctx:
                self.assertTrue(m.group(2).startswith("overflow-x: clip;"), ctx[-120:])

    def test_old_pseudo_element_chip_is_gone(self):
        self.assertNotIn("data-hour-head", SRC)

    def test_filter_manages_chip_rows(self):
        self.assertIn("const setHourChip = (li, m, label, kind) =>", SRC)
        self.assertIn("m.chip.className = 'hour-chip'", SRC)


if __name__ == "__main__":
    unittest.main()
