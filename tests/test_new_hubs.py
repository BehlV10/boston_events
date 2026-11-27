import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import holiday_hub  # noqa: E402
from template import HUBS, _matches_niche, is_market, is_vendor_festival  # noqa: E402


def ev(name, category="other", venue=""):
    return {"name": name, "category": category, "venue": venue}


def kind(name, category="other"):
    return holiday_hub.holiday_kind(ev(name, category), lambda e: is_market(e) or is_vendor_festival(e))


class HolidayHubTest(unittest.TestCase):
    def test_registered(self):
        for slug in ("holiday", "art", "food-drink", "trivia", "talks"):
            self.assertIn(slug, HUBS)

    def test_holiday_needs_holiday_title(self):
        self.assertTrue(holiday_hub.is_holiday_event(ev("Boston Ballet's The Nutcracker")))
        self.assertTrue(holiday_hub.is_holiday_event(ev("Annual Menorah Lighting")))
        self.assertFalse(holiday_hub.is_holiday_event(ev("A Tribute to Billie Holiday")))
        self.assertFalse(holiday_hub.is_holiday_event(ev("Closed for the Holiday")))
        self.assertFalse(holiday_hub.is_holiday_event(ev("Friendsgiving Potluck")))

    def test_holiday_kinds(self):
        self.assertEqual(kind("Snowport Holiday Market", "markets"), "hmarket")
        self.assertEqual(kind("Copley Square Tree Lighting", "markets"), "lights")
        self.assertEqual(kind("Gabby Patrice at the SoWa Christmas Market", "music"), "shows")
        self.assertEqual(kind("Mariah Carey's Holiday Bar"), "parties")
        self.assertEqual(kind("Breakfast with Santa", "family"), "family")
        self.assertEqual(kind("Holiday Wreath-Making Workshop", "outdoors"), "workshops")
        self.assertEqual(kind("Grand Chanukah Celebration!", "family"), "traditions")
        self.assertEqual(kind("Laugh Boston: New Year's Eve Showcase", "comedy"), "nye")


class NicheHubsTest(unittest.TestCase):
    def test_art(self):
        self.assertTrue(_matches_niche("art", ev("Gallery Talk: Ancient Greek Masks", "art", "Harvard Art Museums")))
        self.assertTrue(_matches_niche("art", ev("Sunday Portrait Study", "art", "Boston Figure Art Center")))
        self.assertFalse(_matches_niche("art", ev("Craft Workshop: Crochet Scarf", "art", "Gather Here")))
        self.assertFalse(_matches_niche("art", ev("Museums Closed", "art", "Harvard Art Museums")))
        self.assertFalse(_matches_niche("art", ev("MFA: Art Play!", "art", "Museum of Fine Arts (MFA)")))

    def test_food(self):
        self.assertTrue(_matches_niche("food", ev("Introduction to Wine Tasting", "food")))
        self.assertTrue(_matches_niche("food", ev("Vegan Haitian Cooking Class", "food")))
        self.assertFalse(_matches_niche("food", ev("Trivia Night at Night Shift Brewing", "food")))
        self.assertFalse(_matches_niche("food", ev("Haymarket Open-Air Produce Market", "food")))
        self.assertFalse(_matches_niche("food", ev("Wine Bottle Painting", "food")))

    def test_trivia(self):
        self.assertTrue(_matches_niche("trivia", ev("Geeks Who Drink Trivia Night", "gaming")))
        self.assertTrue(_matches_niche("trivia", ev("Pub Quiz", "music")))
        self.assertFalse(_matches_niche("trivia", ev("Kids Trivia (ages 6-10)", "gaming")))

    def test_talks(self):
        self.assertTrue(_matches_niche("talks", ev('Lectures on Tap - "Wake Island"', "talks")))
        self.assertTrue(_matches_niche("talks", ev("Author Ted Chiang in Conversation with Sally Kornbluth", "talks")))
        self.assertFalse(_matches_niche("talks", ev("Professor Yang Xu, University College, London", "talks")))
        self.assertFalse(_matches_niche("talks", ev("ChE PhD Dissertation Defense: Jane Doe", "tech")))
        self.assertFalse(_matches_niche("talks", ev("Stephen Kinzer at Harvard Book Store", "talks", "Harvard Book Store")))


if __name__ == "__main__":
    unittest.main()
