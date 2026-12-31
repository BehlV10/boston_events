"""Our picks for the day (picks_strip.py), above the list on the home page."""
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest import mock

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
        for part in ("li.dataset.feature", "!li.dataset.game", "contains('soldout')", "+li.dataset.epoch > now"):
            self.assertIn(part, picks_strip.JS)

    def test_cards_show_a_picture_or_nothing(self):
        pic = picks_strip.picture
        self.assertEqual(pic({"name": "A", "image": "http://a.com/1.jpg", "page_image": "https://a.com/2.jpg"}), "https://a.com/1.jpg")
        self.assertEqual(pic({"name": "A", "image": None, "page_image": "https://a.com/2.jpg"}), "https://a.com/2.jpg")
        self.assertEqual(pic({"name": "No such show anywhere", "url": "https://a.com/none"}), "")
        row = picks_strip.attrs({"name": "A", "_rank": 70, "image": "https://a.com/1.jpg?x=1&y=2"}, True)
        self.assertIn(' data-img="https://a.com/1.jpg?x=1&amp;y=2"', row)
        self.assertEqual(picks_strip.attrs({"name": "A", "image": "https://a.com/1.jpg"}, False), "")   # only rows the strip may use
        self.assertIn("onerror=\"this.parentNode.remove()\"", picks_strip.JS)   # no box where a photo should be

    def test_the_list_waits_behind_a_button(self):
        """Picks first (Dec 31, 2026): the day's rows open from "See all"; a search, filter, area or sort shows them at once."""
        self.assertIn("`See all ${(+text(day, 'h2 .count')).toLocaleString()} events`", picks_strip.JS)
        for part in ("!uxByTime", "timeFrom === null", "!uxUnder20", "freeOnlyChk.checked", "uxAreaLabel() === 'All areas'", "active-tags"):
            self.assertIn(part, picks_strip.JS)
        self.assertIn(".day.op-fold > :not(h2):not(.op) { display:none !important; }", picks_strip.CSS)
        self.assertNotIn('class="day op-fold', self.page(""))   # folded by the script, so the page works without it

    def test_see_all_opens_the_highlights_page_on_that_day(self):
        import comedy_hub
        self.assertIn("!many ? 'day=' + iso", picks_strip.JS)
        self.assertIn('href="highlights/#${hash}', picks_strip.JS)
        self.assertIn(r"location.hash.match(/day=(\d{4}", comedy_hub.COMEDY_JS)

    def test_games_are_not_skate_nights(self):
        for title in ("Miami Heat at Boston Celtics", "New York Knicks vs. Brooklyn Nets", "WWE Holiday Live Tour",
                      "Fenway Bowl: James Madison vs Pittsburgh"):
            self.assertTrue(picks_strip.is_game({"name": title, "category": "sports"}), title)
        for title, cat in (("How the Grinch Stole Skate Night", "sports"), ("Drag Queens vs. Drag Kings", "comedy")):
            self.assertFalse(picks_strip.is_game({"name": title, "category": cat}), title)

    def test_a_day_short_of_our_picks_is_topped_up_and_says_so(self):
        for part in ("(many ? takeBest : take)(spare);", "'Our picks' : 'Best bets'", "ours.includes(li)).length >= OP_OURS"):
            self.assertIn(part, picks_strip.JS)
        row = {"name": "A", "venue": "Never Picked Room", "category": "music", "_rank": 60, "_best": 3, "image": "https://a.com/1.jpg"}
        self.assertIn(' data-best="3" data-kind="0"', picks_strip.attrs(row, False))
        self.assertIn(' data-newvenue="1"', picks_strip.attrs(row, False))
        self.assertNotIn("data-img", picks_strip.attrs(row, False))   # only the first few bring a photo
        self.assertIn("data-img", picks_strip.attrs({**row, "_best_pic": True}, False))

    def test_a_small_day_isnt_folded(self):
        self.assertIn("all <= cards.length + more.length", picks_strip.JS)
        self.assertIn("const on = !short &&", picks_strip.JS)

    def test_several_days_share_one_set_of_picks(self):
        """This weekend, the next 7 days or a range (Dec 31, 2026): the strongest of them all, then one line for each day."""
        js, css = picks_strip.JS, picks_strip.CSS
        self.assertIn("shown.length <= OP_SPAN && ['weekend', 'week', 'range'].includes(timeFilter)", js)
        for part in ("'this weekend' : 'for the next 7 days'", "`See all ${(+text(d, 'h2 .count')).toLocaleString()}`", "'aria-expanded', open",
                     "'when=' + timeFilter", "many ? +li.dataset.rank || 0", "worth(li) - 4 * n(kind, li) - n(date, li) / 2",
                     "days.includes(d) && plain()"):   # a filter, search or area shows the rows at once here too
            self.assertIn(part, js)
        self.assertIn(".day.op-line > :not(h2) { display:none !important; }", css)
        self.assertNotIn('class="day op-line', self.page(""))   # folded by the script, so the page works without it

    def test_see_all_highlights_opens_on_the_same_days(self):
        import comedy_hub
        self.assertIn("location.hash.match(/when=(weekend|week)", comedy_hub.COMEDY_JS)

    def test_filler_on_a_holiday_says_so_and_is_no_ad(self):
        def ok(about, name="Night Out", source="The Club", day=25):
            return picks_strip._filler({"name": name, "description": about, "_source_venue": source, "_time": datetime(2026, 12, day, 20)})
        plain = "Board games and good company in a big friendly room."
        self.assertFalse(ok(plain))
        self.assertTrue(ok(plain, day=12))
        self.assertTrue(ok(plain, name="Christmas Day Games"))
        self.assertFalse(ok("Christmas night with 500% energy in the whole city, come and dance."))
        self.assertFalse(ok(plain, name="Christmas Bash", source="Posh Boston"))
        self.assertFalse(ok(plain + " Each and every Friday.", day=11))

    def test_tonights_picks_last_until_midnight_in_boston(self):
        import json
        import template
        pick = {"id": "x", "match": {"name_contains": "x"}, "expires": "2026-12-25"}

        def left(utc):
            class Clock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return utc.astimezone(tz)
            with mock.patch("template.datetime", Clock), mock.patch("builtins.open", mock.mock_open(read_data=json.dumps([pick]))):
                return len(template._load_highlights())
        self.assertEqual(left(datetime(2026, 12, 26, 0, 10, tzinfo=timezone.utc)), 1)   # 7:10 PM on the 25th
        self.assertEqual(left(datetime(2026, 12, 26, 5, 10, tzinfo=timezone.utc)), 0)


if __name__ == "__main__":
    unittest.main()
