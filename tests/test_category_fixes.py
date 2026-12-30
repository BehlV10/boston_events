"""Wrong category and genre pills seen on the homepage (Dec 2026): a jazz club's quartets and
Disney On Ice under "Rock & Indie", brewery "Musical Bingo" under theater, and a library's
toddler "Wiggle Party" under Electronic & Club."""
import os
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import scrapers  # noqa: E402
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
    def test_arts_in_a_concert_presenters_name_is_not_art(self):
        for name in ("Global Arts Live Presents: RED BARAAT", "Vivo Performing Arts presents Charles Yang",
                     "Vivo Performing Arts presents: Damir Imamović"):
            self.assertEqual(infer_category(name, "Crystal Ballroom", "music"), "music", name)
        # What follows the presenter still counts, and so does "Arts" anywhere else
        self.assertEqual(infer_category("Global Arts Live Presents: Flamenco Dance Night", "", "music"),
                         infer_category("Flamenco Dance Night", "", "music"))
        self.assertEqual(infer_category("Arts & Crafts Night", "Crystal Ballroom", "music"), "art")

    def test_a_saved_list_drops_the_old_art_label(self):
        source = next(v for v in scrapers.VENUES if v["name"] == "Crystal Ballroom")
        saved = [{"name": n, "date": "2099-03-27T00:00:00+00:00", "url": "https://x.example/", "venue": "Crystal Ballroom", "category": "art"}
                 for n in ("Global Arts Live Presents: RED BARAAT", "Paint Night")]
        got = {e["name"]: e["category"] for e in scrapers._normalize_and_filter_events(saved, source)}
        self.assertEqual(got, {"Global Arts Live Presents: RED BARAAT": "music", "Paint Night": "art"})

    def test_musical_bingo_is_a_game_night(self):
        self.assertEqual(infer_category("Musical Bingo", "Castle Island Brewing"), "gaming")
        self.assertEqual(infer_category("Music Trivia", "Aeronaut Brewing"), "gaming")
        self.assertEqual(infer_category("Hamilton the Musical", "Citizens Bank Opera House"), "theater")

    def test_library_party_is_not_nightlife(self):
        self.assertNotEqual(infer_category("Wiggle Party (O'Connell)", "Cambridge Public Library (O'Connell Branch)"),
                            "clubbing")
        self.assertEqual(infer_category("NYE Party", "ManRay"), "clubbing")


class NotAConcertTests(unittest.TestCase):
    """What music venues and Ticketmaster list as music, sorted again when the page is built (Dec 2026)."""

    def test_moves_by_title(self):
        import template
        for name, cat in (("Disney On Ice presents Find Your Hero", "family"), ("Jeopardy Bar League Trivia", "gaming"),
                          ("Symphony Hall Public Tours", "experiences"), ("The Lilypad Variety Show", "theater"),
                          ("Ukulele Lessons: An Eight-Week Series with Anne Ku", "services"), ("Collective Impulse: Ensemble Clown", "theater"),
                          ("Judas Priest: Only The Strong Survive Tour", "music"), ("Viola Masterclass & Recital with Wenting Kang", "music")):
            self.assertEqual(template._effective_category({"name": name, "category": "music"}), cat, name)

    def test_ticket_add_on(self):
        self.assertTrue(scrapers.is_ticket_add_on("Grits & Eggs Podcast VIP M&G Add-on"))
        self.assertFalse(scrapers.is_ticket_add_on("Grits & Eggs Podcast"))


if __name__ == "__main__":
    unittest.main()
