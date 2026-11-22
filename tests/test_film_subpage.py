"""Tests for the /film/ subpage, film_only filtering, and cinema scrapers."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import scrapers
import template


class FilmSubpageTests(unittest.TestCase):
    def test_coolidge_movies_classify_as_film_not_theater(self):
        self.assertEqual(
            scrapers.infer_category("I Play Rocky", "Coolidge Corner Theatre", default="film"),
            "film",
        )
        self.assertEqual(
            scrapers.infer_category("Paper Tiger (2026)", "Coolidge Corner Theatre", default="film"),
            "film",
        )
        self.assertEqual(
            scrapers.infer_category("Story Time and Screening: The Polar Express", "Coolidge Corner Theatre", default="film"),
            "family",
        )

    def test_brattle_movies_classify_as_film(self):
        self.assertEqual(
            scrapers.infer_category("The Maltese Falcon", "Brattle Theatre", default="film"),
            "film",
        )

    def test_matches_niche_film_includes_recurring_and_special_screenings(self):
        coolidge_legacy = {
            "name": "I Play Rocky",
            "venue": "Coolidge Corner Theatre",
            "category": "theater",
            "description": "Showtimes on Nov 23: 12:15pm, 3:15pm, 6:15pm, 9:00pm",
        }
        mfa_film = {
            "name": "Boston Turkish Film Festival",
            "venue": "Museum of Fine Arts (MFA)",
            "category": "film",
        }
        brattle_rep = {
            "name": "Chopping Mall",
            "venue": "Brattle Theatre",
            "category": "film",
        }
        kids_movie = {
            "name": "Story Time and Screening: The Polar Express",
            "venue": "Coolidge Corner Theatre",
            "category": "family",
        }
        magic_show = {
            "name": "The BJ Hickman Magic Show",
            "venue": "Coolidge Corner Theatre",
            "category": "theater",
            "description": "Showtimes on Nov 22: 10:30am",
        }
        self.assertTrue(template._matches_niche("film", coolidge_legacy))
        self.assertTrue(template._matches_niche("film", mfa_film))
        self.assertTrue(template._matches_niche("film", brattle_rep))
        self.assertFalse(template._matches_niche("film", kids_movie))
        self.assertFalse(template._matches_niche("film", magic_show))

    def test_film_hub_collapses_multiday_runs(self):
        hub = template.HUBS["film"]
        events = [
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
                "film_only": True,
                "description": "Showtimes on Nov 23: 6:15pm, 9:00pm",
                "_time": datetime(2026, 11, 23, 18, 15, tzinfo=template.EASTERN),
            },
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
                "film_only": True,
                "description": "Showtimes on Nov 24: 6:15pm, 9:00pm",
                "_time": datetime(2026, 11, 24, 18, 15, tzinfo=template.EASTERN),
            },
            {
                "name": "Chopping Mall",
                "venue": "Brattle Theatre",
                "category": "film",
                "_time": datetime(2026, 11, 27, 13, 0, tzinfo=template.EASTERN),
            },
        ]
        filtered = template.filter_events_for_hub(hub, events)
        self.assertEqual(len(filtered), 2)
        self.assertIn("Also Tue, Nov 24.", filtered[0]["description"])

    def test_film_only_excluded_from_main_page_and_other_hubs_but_included_on_film(self):
        tomorrow = (datetime.now(template.EASTERN) + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
        normal_movie = {
            "name": "Normal Multiplex Movie XYZ",
            "venue": "Alamo Drafthouse Seaport",
            "date": tomorrow.isoformat(),
            "_time": tomorrow,
            "category": "film",
            "film_only": True,
            "url": "https://drafthouse.com/boston/show/normal-xyz",
        }
        special_screening = {
            "name": "Pearl (Alamo Drafthouse x A24 Cinema Club)",
            "venue": "Alamo Drafthouse Seaport",
            "date": tomorrow.isoformat(),
            "_time": tomorrow,
            "category": "film",
            "url": "https://drafthouse.com/boston/show/pearl",
        }

        # /film/ includes both
        film_names = {e["name"] for e in template.filter_events_for_hub(template.HUBS["film"], [normal_movie, special_screening])}
        self.assertIn("Normal Multiplex Movie XYZ", film_names)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", film_names)

        # /boston/ excludes film_only
        boston_names = {e["name"] for e in template.filter_events_for_hub(template.HUBS["boston"], [normal_movie, special_screening])}
        self.assertNotIn("Normal Multiplex Movie XYZ", boston_names)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", boston_names)

        # Main page render_page excludes film_only
        html = template.render_page(
            [{"venue": "Alamo Drafthouse Seaport", "url": "https://drafthouse.com/boston", "events": [normal_movie, special_screening]}],
            weather={},
            luckyseat_shows=[],
        )
        self.assertNotIn("Normal Multiplex Movie XYZ", html)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", html)

    def test_scrape_alamo_drafthouse_marks_first_run_film_only_and_keeps_specials(self):
        tomorrow = (datetime.now(scrapers.EASTERN) + timedelta(days=1)).date()
        payload = {
            "data": {
                "presentations": [
                    {
                        "slug": "hunger-games",
                        "show": {"title": "The Hunger Games"},
                        "eventType": None,
                        "superTitle": None,
                        "presentationAttributeSlugs": ["first-run"],
                    },
                    {
                        "slug": "elf-party",
                        "show": {"title": "Elf"},
                        "eventType": {"title": "Movie Party"},
                        "superTitle": {"superTitle": "Movie Parties"},
                        "presentationAttributeSlugs": ["alamo-exclusive"],
                    },
                ],
                "sessions": [
                    {"presentationSlug": "hunger-games", "showTimeClt": f"{tomorrow.isoformat()}T15:30:00", "status": "ONSALE"},
                    {"presentationSlug": "hunger-games", "showTimeClt": f"{tomorrow.isoformat()}T19:00:00", "status": "ONSALE"},
                    {"presentationSlug": "elf-party", "showTimeClt": f"{tomorrow.isoformat()}T19:30:00", "status": "ONSALE"},
                ],
            }
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status.return_value = None
        with patch("scrapers.requests.get", return_value=mock_resp):
            evs = scrapers.scrape_alamo_drafthouse("https://drafthouse.com/s/mother/v2/schedule/market/boston", "UA")
        by_name = {e["name"]: e for e in evs}
        self.assertIn("The Hunger Games", by_name)
        self.assertTrue(by_name["The Hunger Games"].get("film_only"))
        self.assertIn("3:30pm, 7:00pm", by_name["The Hunger Games"]["description"])
        self.assertIn("Elf (Movie Party)", by_name)
        self.assertFalse(by_name["Elf (Movie Party)"].get("film_only"))


if __name__ == "__main__":
    unittest.main()
