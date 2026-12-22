"""Wrong category and genre pills seen on the homepage (Dec 2026): a jazz club's quartets and
Disney On Ice under "Rock & Indie", brewery "Musical Bingo" under theater, and a library's
toddler "Wiggle Party" under Electronic & Club."""
import os
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from scrapers import infer_category, infer_music_genre  # noqa: E402


class MusicGenreTests(unittest.TestCase):
    def test_unknown_genre_gets_no_pill_instead_of_rock(self):
        self.assertIsNone(infer_music_genre("Disney On Ice presents Find Your Hero", "Agganis Arena", category="music"))
        self.assertIsNone(infer_music_genre("Boyz II Men", "MGM Music Hall at Fenway", category="music"))

    def test_jazz_club_listings_are_jazz(self):
        for title in ("Maxim Lubarsky Quartet", "Terri Lyne Carrington Presents Series"):
            self.assertEqual(infer_music_genre(title, "Jazz Urbane Cafe", category="music"), "jazz_blues")

    def test_rock_venues_and_titles_still_rock(self):
        self.assertEqual(infer_music_genre("Some Band", "The Sinclair", category="music"), "rock_indie")
        self.assertEqual(infer_music_genre("Punk Rock Night", "Somewhere", category="music"), "rock_indie")

    def test_clubbing_still_falls_back_to_electronic(self):
        self.assertEqual(infer_music_genre("Saturday Night", "Somewhere", category="clubbing"), "electronic")


class CategoryTests(unittest.TestCase):
    def test_musical_bingo_is_a_game_night(self):
        self.assertEqual(infer_category("Musical Bingo", "Castle Island Brewing"), "gaming")
        self.assertEqual(infer_category("Music Trivia", "Aeronaut Brewing"), "gaming")
        self.assertEqual(infer_category("Hamilton the Musical", "Citizens Bank Opera House"), "theater")

    def test_library_party_is_not_nightlife(self):
        self.assertNotEqual(infer_category("Wiggle Party (O'Connell)", "Cambridge Public Library (O'Connell Branch)"),
                            "clubbing")
        self.assertEqual(infer_category("NYE Party", "ManRay"), "clubbing")


if __name__ == "__main__":
    unittest.main()
