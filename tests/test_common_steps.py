"""Common Steps (Argentine tango) reader, and Mario listings filed under games."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import scrapers as S  # noqa: E402
import template  # noqa: E402

DAY = (datetime.now(S.EASTERN) + timedelta(days=5)).strftime("%Y-%m-%d")


class MarioGames(unittest.TestCase):
    def test_games_not_people(self):
        for name in ("Mario Kart Tournament", "Mario Party Night"):
            self.assertEqual(S.infer_category(name, "Library", "family"), "gaming", name)
            self.assertEqual(template._effective_category({"name": name, "category": "family"}), "gaming", name)
        self.assertEqual(S.infer_category("Super Mario Bros (1993)", "Brattle Theatre", "community"), "film")
        for name in ("Mario Lanza Tribute Concert", "Marionette Theater"):
            self.assertFalse(S.is_mario_game(name), name)


class CommonSteps(unittest.TestCase):
    def read(self, js):
        reply = mock.Mock(text=js, status_code=200)
        with mock.patch.object(S._SESSION, "get", return_value=reply) as get:
            events = S.scrape_common_steps("https://commonsteps.us/content/events.js", "ua")
        get.assert_called_once()   # the polite session, not a bare request
        return events

    def test_sold_out_in_the_title_and_no_start_time(self):
        e, = self.read('[{ title: "Beginner Series [SOLD OUT]", date: "%s", venue: "", area: "Central Square, Cambridge", note: "$120 for one.", link: "https://forms.gle/x" }]' % DAY)
        self.assertEqual((e["name"], e["price"], e["category"]), ("Beginner Series", "$120 (sold out)", "dance"))
        self.assertTrue(e["_time_unknown"])

    def test_one_sold_out_lesson_is_not_the_whole_night(self):
        e, = self.read('[{ title: "Tango Night", date: "%s", start: "6:00pm", venue: "Lou\'s, 13 Brattle St", area: "Harvard Square, Cambridge", note: "The 7 pm lesson is sold out. $20 with a lesson.", link: "https://maps.google.com/?q=x" }]' % DAY)
        self.assertEqual((e["venue"], e["price"]), ("Lou's", "$20"))
        self.assertIn("13 Brattle St", e["address"])
        self.assertEqual(e["url"], "https://commonsteps.us/#dates")
        self.assertNotIn("_time_unknown", e)


if __name__ == "__main__":
    unittest.main()
