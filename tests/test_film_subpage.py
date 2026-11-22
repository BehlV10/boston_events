"""Tests for the /film/ subpage and cinema category classification."""
import unittest
from datetime import datetime, timezone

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
        # Actual stage/magic/kids events at a cinema still keep their specific category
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
        self.assertTrue(template._matches_niche("film", coolidge_legacy))
        self.assertTrue(template._matches_niche("film", mfa_film))
        self.assertTrue(template._matches_niche("film", brattle_rep))
        self.assertFalse(template._matches_niche("film", kids_movie))

    def test_film_hub_collapses_multiday_runs(self):
        hub = template.HUBS["film"]
        events = [
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
                "description": "Showtimes on Nov 23: 6:15pm, 9:00pm",
                "_time": datetime(2026, 11, 23, 18, 15, tzinfo=template.EASTERN),
            },
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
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


if __name__ == "__main__":
    unittest.main()
