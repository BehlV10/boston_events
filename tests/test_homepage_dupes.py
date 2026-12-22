"""Look-alike listings on the homepage (Dec 2026): one Meetup party cross-posted to several groups with typos in
its title showed twice, and New Year's Eve parties at different bars showed as one."""
import os
import sys
import unittest
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402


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


class NeighborsTests(unittest.TestCase):
    def _cards(self, *evs):
        t = datetime(2026, 12, 31, 21, 0, tzinfo=EASTERN)
        evs = [{"name": n, "venue": v, "_source_venue": s, "category": "clubbing", "_time": t, "lat": 42.352, "lng": -71.045,
                "date": t.astimezone(timezone.utc).isoformat(), "url": f"https://example.com/{i}"} for i, (n, v, s) in enumerate(evs)]
        return sorted(e["venue"] for e in template._merge_duplicates(evs, template.title_word_freq(evs)))

    def test_parties_next_door_to_each_other(self):
        got = self._cards(("New Year's Eve at Lookout Rooftop", "Lookout Rooftop", "AllEvents Boston"),
                          ("New Year's Eve 2027 Party at Contessa", "Contessa Rooftop", "Eventbrite Boston"),
                          ("New Year's Eve Gala at the Envoy", "Envoy Hotel", "Posh Boston"))
        self.assertEqual(len(got), 3, got)

    def test_weak_venue_words(self):
        words = template._venue_words
        self.assertEqual(words("Envoy Hotel"), {"envoy"})
        self.assertFalse(words("The Harbor Hotel") & words("Newbury Hotel"))
        self.assertFalse(words("Goofs Comedy Club") & words("The Comedy Studio"))
        self.assertTrue(words("The Rooftop") & words("Rooftop"))


if __name__ == "__main__":
    unittest.main()
