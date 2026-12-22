import json
import unittest
from datetime import date, datetime, timedelta

import dance_parties as dp
import template
from scrapers import EASTERN


def night(name, venue="Somewhere", hour=22, cat="clubbing", hours=None, **more):
    t = datetime.now(EASTERN).replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=3)
    e = {"name": name, "venue": venue, "date": t.isoformat(), "_time": t, "category": cat, "url": f"https://example.com/{abs(hash(name))}"}
    if hours:
        e["end"] = (t + timedelta(hours=hours)).isoformat()
    e.update(more)
    return e


class WhatCounts(unittest.TestCase):
    def test_every_sound_not_only_edm(self):
        for e in (night("Crypt - Weekly Goth/Industrial Night", "ManRay"), night("Santo Perreo", "Brighton Music Hall", cat="music"),
                  night("Mood", "Middle East - Corner/Bakery", cat="music"), night("After Brunch: Last Dance", "bsmnt"),
                  night("Sunday Tea Dance", "Club Café", 16), night("Salsa/Bachata Fridays", "Havana Club", 21, cat="dance"),
                  night("January R&B Night", "Reunion BBQ", cat="music"), night("Reggae Bash World", "Big Night Live", cat="music")):
            self.assertTrue(dp.is_dance_party(e), e["name"])

    def test_not_a_night_out(self):
        for e in (night("ManRay Closed", "ManRay"), night("Dance Party (ages 2-5)", "Cary Memorial Library", 9),
                  night("WHO GOT SPACE?!", "Boston Metro Area"), night("Christmas Party", "Home", 15), night("XXXMAS", "my crib"), night("Annual Xmas party", "90 Sherman Street", 17),
                  night("The Traitors Premiere Watch Party", "Game On!", 20), night("Rooftop Après", "Yotel", 17),
                  night("Sunday Reunion: All-You-Can-Eat BBQ Brunch & Live DJ", "Reunion BBQ", 11),
                  night("Bachata Level 1 Class", "Dance Studio", 20, cat="dance")):
            self.assertFalse(dp.is_dance_party(e), e["name"])

    def test_royale_concerts_are_not_club_nights(self):
        for name, hour, want in (("feeble little horse", 20, False), ("James Hype", 22, True), ("90s Day Party", 15, True), ("Black Tie Winter Gala", 19, True)):
            self.assertEqual(dp.is_dance_party(night(name, "Royale", hour, cat="music", genre="electronic")), want, name)

    def test_sound(self):
        self.assertEqual(dp.sound_of(night("Friday", music_tags=["Techno", "House"])), "house")
        self.assertEqual(dp.sound_of(night("elements: Boston Drum & Bass")), "bass")
        self.assertEqual(dp.sound_of(night("Heroes", "ManRay")), "goth")
        self.assertEqual(dp.sound_of(night("Icon Fridays")), "club")


class Facts(unittest.TestCase):
    def test_age(self):
        self.assertEqual(dp.age_of(night("Costa ( 21+ )")), 21)
        self.assertEqual(dp.age_of(night("Rave (18 and Over)")), 18)
        self.assertEqual(dp.age_of(night("All ages techno")), 0)
        self.assertEqual(dp.age_of(night("Day One", age="18+")), 18)
        self.assertEqual(dp.age_of(night("Heroes", "ManRay")), 19)               # the room's own policy
        self.assertEqual(dp.age_of(night("Heroes (21+)", "ManRay")), 21)         # the night's own beats it
        self.assertIsNone(dp.age_of(night("Matzoball ages 21-49")))
        self.assertIsNone(dp.age_of(night("90s Party")))

    def test_dress(self):
        self.assertEqual(dp.dress_of(night("NYE", description="In the bar! Dress code: Elegant  https://x.example/")), "elegant")
        self.assertEqual(dp.dress_of(night("Noir", description="Doors 8p. No dress code")), "none")
        self.assertIn("athletic wear", dp.dress_of(night("Sat", "Scorpion Bar Boston")))
        self.assertEqual(dp.dress_of(night("Sat")), "")

    def test_late(self):
        self.assertTrue(dp.is_late(night("After", hour=23)))
        self.assertTrue(dp.is_late(night("Long", hour=21, hours=6)))
        self.assertFalse(dp.is_late(night("Usual", hour=22, hours=4)))
        self.assertFalse(dp.is_late(night("No end", hour=22)))
        self.assertIsNone(dp.end_of(night("Placeholder", hour=23, hours=1)))

    def test_promoter(self):
        self.assertEqual(dp.promoter_of(night("Kate Seo", promoter="Infra")), "Infra")
        self.assertEqual(dp.promoter_of(night("Infra presents: Kate Seo", promoter="Infra")), "")


class Page(unittest.TestCase):
    def test_map_month_and_late_nights(self):
        evs = [night("Kate Seo", "Royale", hours=4, promoter="Infra", age="21+"), night("Deep After-hours", "Location TBA", 23, hours=5)]
        extra = {}
        html = template.render_hub_page("edm", evs, extra_files=extra)
        day = evs[0]["_time"].date().isoformat()
        for want in ('data-view="month"', f'data-day="{day}"', f'<option value="{day}">', 'data-time="after"', 'id="ch-young"',
                     "Late night and after-hours", "10 PM – 2 AM", "Presented by Infra", '<span class="ch-tag">21+</span>'):
            self.assertIn(want, html)
        self.assertEqual(html.count('id="ch-map"'), 1)
        shows = {s["t"]: s for s in json.loads(extra["shows.json"])["shows"]}
        self.assertEqual(shows["Kate Seo"]["ag"], 21)
        self.assertNotIn("ln", shows["Kate Seo"])
        self.assertEqual(shows["Deep After-hours"]["ln"], 1)

    def test_other_guides_keep_the_sidebar_map(self):
        html = template.render_hub_page("comedy", [night("Standup", "Wilbur", 20, cat="comedy")])
        self.assertNotIn('class="ch-view"', html)
        self.assertNotIn('id="ch-young"', html)
        self.assertEqual(html.count('id="ch-map"'), 1)

    def test_month_escapes_names_and_dims_empty_days(self):
        today = date(2026, 12, 22)
        html = dp.month_html({"2026-12-26": [("<b>x</b>", "Royale")]}, today)
        self.assertIn("&lt;b&gt;x", html)
        self.assertEqual(html.count("data-day="), 1)
        self.assertIn('aria-label="Saturday, December 26: 1 party"', html)


if __name__ == "__main__":
    unittest.main()
