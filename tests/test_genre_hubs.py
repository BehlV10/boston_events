"""/rock/ and /folk/ (genre_hubs.py): which shows belong, and that the Music page's genre filter agrees with them."""
import unittest
from datetime import datetime, timedelta

import comedy_hub
import genre_hubs as G
import guide_hubs
import scrapers
import template as T


def ev(name, venue, genre=None, description="", category="music", days=2):
    d = (datetime.now(scrapers.EASTERN) + timedelta(days=days)).replace(hour=20, minute=0, second=0, microsecond=0)
    return {"name": name, "venue": venue, "genre": genre, "description": description, "category": category, "date": d.isoformat(), "_time": d}


class Folk(unittest.TestCase):
    def test_a_pub_is_folk_only_when_the_listing_says_so(self):
        for e, want in (
            (ev("Irish Session", "The Burren — The Front Room", "folk_trad"), True),
            (ev("Grain Thief", "The Burren — The Front Room", "folk_trad", "Americana"), True),
            (ev("Brick Park", "The Burren — The Back Room", "folk_trad", "Cover Band"), False),
            (ev("Dub Apocalypse", "The Plough and Stars", "folk_trad"), False),
            (ev("Chris Smither", "Club Passim", "folk_trad"), True),
            (ev("Dylan Scott", "MGM Music Hall at Fenway", "folk_trad"), True),   # a ticket site's own word
            (ev("Bluegrass Night: Max Wareham", "Underbones"), True),
            (ev("American Folk Art Tour", "MFA", category="art"), False),
        ):
            self.assertEqual(G.belongs("folk", e), want, e["name"])

    def test_one_word_deep_in_a_life_story_is_not_folk(self):
        story = "They have been at the front of today's heavy music for twenty years. " * 6 + "One of them once played banjo."
        self.assertFalse(G.folk_said("Comeback Kid", story))
        self.assertNotEqual(scrapers.infer_music_genre("Comeback Kid", "The Sinclair", description=story), "folk_trad")
        self.assertTrue(G.folk_said("The Dead South", story + " Bluegrass, played fast."))
        self.assertFalse(G.folk_said("MOD SUN", "A prolific singer/songwriter and rapper"))

    def test_pubs_are_not_folk_rooms_to_the_scraper(self):
        self.assertEqual(scrapers.infer_music_genre("Brick Park", "The Burren — The Back Room", description="Cover Band"), "rock_indie")
        self.assertIsNone(scrapers.infer_music_genre("The Handymen", "The Plough and Stars"))
        self.assertEqual(scrapers.infer_music_genre("Tuesday Irish Session", "The Burren"), "folk_trad")
        self.assertEqual(scrapers.infer_music_genre("Chris Smither", "Club Passim"), "folk_trad")

    def test_styles(self):
        st = G.style_of("folk")
        self.assertEqual([st(e) for e in (ev("Irish Session", "The Burren"), ev("Bluegrass Jam", "The Burren"), ev("Ella Langley", "TD Garden", "folk_trad"),
                                          ev("Songwriters in the Round", "The Burren"), ev("Garnet Rogers", "Club Passim"))],
                         ["irish", "bluegrass", "country", "songwriter", "other"])


class Rock(unittest.TestCase):
    def test_a_rock_club_does_other_things_too(self):
        for e, want in (
            (ev("Dinosaur Jr. - Spring Tour 2027", "Citizens House of Blues Boston", "rock_indie"), True),
            (ev("Annihilus Mundi / Exosphere", "O'Brien's Pub"), True),   # by the room
            (ev("Queeraoke", "Midway Cafe", "rock_indie"), False),
            (ev("Pub Quiz", "Square Root", "rock_indie"), False),
            (ev("Cult Classic Cabaret Drag Show", "O'Brien's Pub", "rock_indie"), False),
            (ev("Surfer Girl, South Summit, JOBY!", "Middle East - Downstairs", "rock_indie"), True),
            (ev("Boyz II Men", "Boch Center"), False),
        ):
            self.assertEqual(G.belongs("rock", e), want, e["name"])


class Pages(unittest.TestCase):
    def test_the_music_page_agrees(self):
        events = [ev("Brick Park", "The Burren — The Back Room", "folk_trad", "Cover Band"), ev("Irish Session", "The Druid", "folk_trad"),
                  ev("Queeraoke", "Midway Cafe", "rock_indie"), ev("Meshuggah", "MGM Music Hall at Fenway", "rock_indie")]
        self.assertEqual([comedy_hub._music_style(e) for e in events], ["rock_indie", "folk_trad", "other", "rock_indie"])
        self.assertEqual([e["name"] for e in T.filter_events_for_hub(T.HUBS["rock"], events)], ["Brick Park", "Meshuggah"])
        self.assertEqual([e["name"] for e in T.filter_events_for_hub(T.HUBS["folk"], events)], ["Irish Session"])

    def test_in_the_menus(self):
        for slug in ("rock", "folk"):
            self.assertIn(slug, guide_hubs.LABELS)
            self.assertIn(slug, guide_hubs.RELATED)
            page = T.render_hub_page(slug, [ev("Irish Session", "The Druid", "folk_trad"), ev("Meshuggah", "Roadrunner", "rock_indie")])
            self.assertIn(f"ch-{slug}", page)
            self.assertIn('class="ch-hero', page)


if __name__ == "__main__":
    unittest.main()
