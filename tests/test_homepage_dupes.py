"""Look-alike listings that showed twice on the homepage (Dec 2026): Northeastern home games from
both the university calendar and the athletics feed, and one Meetup party cross-posted to several
groups with typos in its title."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import scrapers  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402


class NortheasternCalendarGamesTests(unittest.TestCase):
    def _scrape(self, *titles):
        start = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
        data = {"events": [{"event": {
            "title": t, "location_name": "Solomon Court",
            "localist_url": f"https://calendar.northeastern.edu/event/{i}",
            "event_instances": [{"event_instance": {"start": start}}]}} for i, t in enumerate(titles)]}
        resp = MagicMock()
        resp.json.return_value = data
        resp.raise_for_status = lambda: None
        with patch("scrapers._SESSION.get", return_value=resp):
            return [e["name"] for e in scrapers.scrape_northeastern("https://calendar.northeastern.edu/api/2/events", "test")]

    def test_home_games_are_left_to_the_athletics_feed(self):
        # nuhuskies.com lists the same game as "Northeastern University Women's Basketball vs UMass Lowell"
        # at Cabot Center, so the calendar's copy showed as a second card.
        got = self._scrape("Women's Basketball vs. UMass Lowell", "Men's Ice Hockey vs Boston College",
                           "Community Basketball Clinic", "Women in Leadership vs. Imposter Syndrome: a Talk")
        self.assertEqual(got, ["Community Basketball Clinic", "Women in Leadership vs. Imposter Syndrome: a Talk"])


class TypoTwinTests(unittest.TestCase):
    def _meetup(self, name, group, category, hour=17):
        t = datetime(2026, 12, 22, hour, 0, tzinfo=EASTERN)
        return {"name": name, "venue": "90 Sherman Street (Cambridge)", "_source_venue": "Meetup Boston (by topic)",
                "category": category, "_time": t, "date": t.astimezone(timezone.utc).isoformat(),
                "url": f"https://www.meetup.com/{group}/events/3178504{len(group)}/"}

    def test_one_party_cross_posted_with_typos_shows_once(self):
        evs = [self._meetup("Annua xmas party", "boston-walking", "outdoors"),
               self._meetup("Annual xmas parrty", "culture-eagles-boston", "art"),
               self._meetup("Annual Xmas party", "60-and-greater", "clubbing")]
        self.assertEqual(len(template._merge_duplicates(evs, template.title_word_freq(evs))), 1)

    def test_different_times_or_numbers_stay_separate(self):
        evs = [self._meetup("Annual Xmas party", "a-group", "community"),
               self._meetup("Annual Xmas parrty", "b-group", "community", hour=20)]
        self.assertEqual(len(template._merge_duplicates(evs, {})), 2)
        self.assertFalse(template._typo_twins("Figure Drawing Round 3", "Figure Drawing Round 5"))
        self.assertFalse(template._typo_twins("NYE 21+ Celebration at Roundhead", "NYE Celebration at Roundhead"))
        self.assertFalse(template._typo_twins("Men's Pickup Soccer Night", "Women's Pickup Soccer Night"))
        self.assertFalse(template._typo_twins("Jazz Jam", "Jazz Ham"))  # too short to call a typo
        self.assertTrue(template._typo_twins("Annual Xmas party", "Annua xmas party"))


if __name__ == "__main__":
    unittest.main()
