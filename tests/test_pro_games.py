"""Pro games go under sports, whatever the team is called (pro_games.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pro_games import is_pro_game
from scrapers import infer_category


class ProGames(unittest.TestCase):
    def test_games(self):
        for t in ("New York Knicks vs. Utah Jazz", "Utah Jazz at Brooklyn Nets", "Brooklyn Nets v. Utah Jazz (Noche Latina)",
                  "Boston Celtics vs. Utah Jazz", "Orlando Magic at Boston Celtics", "New York Sirens vs. Hamilton Havoc",
                  "Barclays Center Tours - Brooklyn Nets v. Utah Jazz", "Eagles v 49ers", "Patriots vs. Giants"):
            self.assertTrue(is_pro_game(t), t)
            self.assertEqual(infer_category(t, "TD Garden", "music"), "sports", t)

    def test_not_games(self):
        for t in ("Jazz at Lincoln Center", "Angels vs. Devils Halloween Ball", "Kings vs Queens Drag Show", "Jazz at Patriots Hall", "Lions vs. Tigers Trivia", "Utah Jazz Quartet",
                  "Knicks Epic Trivia Night at Bosk\u00e9!", "Patriots vs Chiefs Watch Party at The Greatest Bar",
                  "Bruins vs Islanders Unofficial After Party", "Hamilton", "New York Yankees Stadium Tour at Yankee Stadium", "", None):
            self.assertFalse(is_pro_game(t), t)


if __name__ == "__main__":
    unittest.main()
