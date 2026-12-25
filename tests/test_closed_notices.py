"""Closed notices that feeds list as events are dropped; real events with "closed", "closing" or "no class" stay."""
import unittest

from scrapers import is_placeholder_or_closed_event


class ClosedNoticeTests(unittest.TestCase):
    def test_notices(self):
        for title in ("CLOSED ON CHRISTMAS DAY DEC. 25", "Closed on Monday", "Closed New Year's Day", "Closed Jan. 1", "Closed 1/1",
                      "We're closed on Thanksgiving", "We will be closed Monday, January 18", "Library closed: New Year's Day",
                      "Library closed: staff training", "South End closed: Christmas", "No Class", "No Classes", "NO CLASS TODAY",
                      "No class - ", "No classes this week", "No Class Monday 1/18", "No class for the holidays"):
            with self.subTest(title):
                self.assertTrue(is_placeholder_or_closed_event(title))

    def test_real_events(self):
        for title in ("Closing Reception for Nature In Absentia: Inversion", "ETERNIA Closing: Sasha, DJ Vibe, Clive Henry, Analog Soul",
                      "Eternia Closing at Refuge", "Exhibition Closing Celebration with Christopher Myers", "TV Studio Intensive (no class 1/18)",
                      "Case Closed: A True Crime Comedy Show", "Case Closed: Christmas Murder Mystery", "Closed on Account of Rabies: A Poe Night",
                      "Behind Closed Doors: New Year's Eve", "Eyes Wide Closed", "No Class Warfare: A Panel", "Closed Loop: Synth Night"):
            with self.subTest(title):
                self.assertFalse(is_placeholder_or_closed_event(title))


if __name__ == "__main__":
    unittest.main()
