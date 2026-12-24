"""Our picks for the day (picks_strip.py), above the list on the home page."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import picks_strip  # noqa: E402
import test_clean_layout  # noqa: E402


class PicksStrip(unittest.TestCase):
    page = test_clean_layout.CleanLayout.page

    def test_only_on_the_page_with_the_one_line_list(self):
        self.assertIn(picks_strip.JS, self.page(""))
        self.assertNotIn("picks_strip.py", self.page("off"))   # it reads that list's rows

    def test_long_runs_sports_sold_out_and_started_shows_stay_out(self):
        for part in ("li.dataset.feature", "li.dataset.cat !== 'sports'", "contains('soldout')", "+li.dataset.epoch > now"):
            self.assertIn(part, picks_strip.JS)


if __name__ == "__main__":
    unittest.main()
