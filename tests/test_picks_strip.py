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
        self.assertIn('href="highlights/#day=${iso}', picks_strip.JS)
        self.assertIn(r"location.hash.match(/day=(\d{4}", comedy_hub.COMEDY_JS)

    def test_games_are_not_skate_nights(self):
        for title in ("Miami Heat at Boston Celtics", "New York Knicks vs. Brooklyn Nets", "WWE Holiday Live Tour",
                      "Fenway Bowl: James Madison vs Pittsburgh"):
            self.assertTrue(picks_strip.is_game({"name": title, "category": "sports"}), title)
        for title, cat in (("How the Grinch Stole Skate Night", "sports"), ("Drag Queens vs. Drag Kings", "comedy")):
            self.assertFalse(picks_strip.is_game({"name": title, "category": cat}), title)

    def test_spare_events_say_what_they_are(self):
        long = "A real sentence that says what this night is about."
        day = [{"name": n, "category": "music", "_rank": rank, "description": d, "_time": datetime(2026, 12, 12, 20)} for n, rank, d in
               (("Good", 70, long), ("Mute", 80, ""), ("Weak", 40, long), ("Ours", 90, long), ("Musical", 75, long),
                ("Live DJs", 85, "Friday night live DJ sets and arcade games in the back room."))]
        with mock.patch("picks._eligible", return_value=True):
            picks_strip.mark([(None, day)], lambda e: e["name"] == "Ours", lambda e: e["name"] == "Musical")
        self.assertEqual([e["name"] for e in day if e.get("_fill")], ["Good"])

    def test_places_never_picked_from_are_marked(self):
        long = "A real sentence that says what this night is about."
        day = [{"name": f"E{i}", "venue": f"Room {i}", "category": "music", "_rank": 90 - i, "description": long, "_time": datetime(2026, 12, 12, 20)}
               for i in range(20)]
        with mock.patch("picks._eligible", return_value=True), \
                mock.patch("event_rank._venue_posts", return_value={f"room {i}": 2 for i in range(15)}):
            picks_strip.mark([(None, day)], lambda e: False, lambda e: False)
            self.assertEqual([e["name"] for e in day if e.get("_fill")], [f"E{i}" for i in (0, 1, 2, 3, 4, 5, 6, 7, 15, 16, 17)])
            self.assertNotIn("data-newvenue", picks_strip.attrs(day[0], True))
            self.assertIn(' data-newvenue="1"', picks_strip.attrs(day[15], True))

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
