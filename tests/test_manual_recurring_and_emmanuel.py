"""Tests for Emmanuel Music scraper and manual recurring cleanup / holiday blackouts."""
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

import scrapers


class EmmanuelMusicAndManualRecurringTests(unittest.TestCase):
    def test_scrape_emmanuel_music_parses_dated_cantatas(self):
        future = datetime.now(scrapers.EASTERN).date() + timedelta(days=7)
        past = datetime.now(scrapers.EASTERN).date() - timedelta(days=7)
        html = f"""
        <section class="cantata-section">
          <div class="lp-left-dark-raleway-spaced">{past.strftime('%B %-d, %Y')}</div>
          <div class="lp-left-dark-small-heading">Bach <em>Old Cantata</em>, BWV 1</div>
        </section>
        <section class="cantata-section">
          <div class="lp-left-dark-raleway-spaced">{future.strftime('%B %-d, %Y')}</div>
          <div class="lp-left-dark-small-heading">Bach <em>Freue dich, erlöste Schar</em>, BWV 30</div>
          <a class="lp-button" href="https://www.emmanuelmusic.org/bach-notes/bwv-30">Notes</a>
          <div class="lp-left-dark-body">Ryan Turner, conductor</div>
        </section>
        """
        with patch("scrapers.fetch_soup", return_value=BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_emmanuel_music(
                "https://www.emmanuelmusic.org/performance-info/2026-2027-cantata-schedule",
                "UA",
            )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["name"], "Emmanuel Music Cantata: Bach Freue dich, erlöste Schar, BWV 30")
        self.assertEqual(evs[0]["venue"], "Emmanuel Church")
        self.assertEqual(evs[0]["price"], "Free")
        self.assertEqual(evs[0]["genre"], "classical")
        self.assertEqual(evs[0]["url"], "https://www.emmanuelmusic.org/bach-notes/bwv-30")

    def test_live_scraped_venues_removed_from_manual_recurring(self):
        manual_venues = [v for v, *_ in scrapers.MANUAL_RECURRING_EVENTS]
        self.assertNotIn("The Beehive", manual_venues)
        self.assertNotIn("The Black Rose", manual_venues)
        self.assertNotIn("Emmanuel Church", manual_venues)
        # Sabina Mezcalería should not be duplicated
        self.assertEqual(manual_venues.count("Sabina Mezcalería"), 1)

    def test_manual_holiday_blackout_skips_thanksgiving_and_christmas(self):
        self.assertTrue(scrapers._is_manual_holiday_blackout(date(2026, 11, 26)))  # Thanksgiving 2026
        self.assertTrue(scrapers._is_manual_holiday_blackout(date(2027, 11, 25)))  # Thanksgiving 2027
        self.assertFalse(scrapers._is_manual_holiday_blackout(date(2026, 11, 19)))  # 3rd Thursday
        self.assertTrue(scrapers._is_manual_holiday_blackout(date(2026, 12, 25)))  # Christmas Day
        self.assertFalse(scrapers._is_manual_holiday_blackout(date(2026, 12, 24)))


if __name__ == "__main__":
    unittest.main()
