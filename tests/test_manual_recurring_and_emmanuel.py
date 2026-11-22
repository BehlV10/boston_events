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


class ManualRecurringAuditTests(unittest.TestCase):
    def test_redbones_and_inactive_fun_run_removed_from_manual_recurring(self):
        manual_venues = [v for v, *_ in scrapers.MANUAL_RECURRING_EVENTS]
        # Underbones scraper covers redbones.com/happenings; the Meetup group has no events since Nov 2025
        self.assertNotIn("Redbones", manual_venues)
        self.assertNotIn("Boston Fun Run", manual_venues)
        self.assertTrue(any(v["scraper"] is scrapers.scrape_underbones for v in scrapers.VENUES))

    def test_manray_crypt_matches_scraped_9pm_start(self):
        (items,) = [items for v, _, _, items in scrapers.MANUAL_RECURRING_EVENTS if v == "ManRay"]
        (crypt,) = [i for i in items if i[0].startswith("Crypt")]
        self.assertEqual((crypt[2], crypt[3], crypt[4]), (2, 21, 0))  # Wednesdays, 9:00 PM

    def test_scrape_lorettas_events_uses_jsonld_and_ticket_links(self):
        html = """<html><head><script type="application/ld+json">[
          {"@type": "Event", "name": "Movie Night: Elf", "startDate": "2026-12-15T19:00:00-05:00",
           "url": "https://www.lorettaslastcall.com/events/#event-movie-night-elf",
           "offers": {"@type": "Offer", "url": "https://www.eventbrite.com/e/movie-night-elf-tickets-1"},
           "location": {"@id": "https://www.lorettaslastcall.com/#business"},
           "description": "Movie Night &  Ugly Sweater Contest (Elf) at Loretta's Last Call."},
          {"@type": "Event", "name": "Movie Night: Elf", "startDate": "2026-12-15T19:00:00-05:00"},
          {"@type": "Event", "name": "Nashville Night", "startDate": "2026-12-19T21:00:00-05:00",
           "url": "https://www.lorettaslastcall.com/events/#event-nashville-night"},
          {"@type": "Event", "name": "No Date Event"}
        ]</script></head><body></body></html>"""
        with patch("scrapers.fetch_soup", return_value=BeautifulSoup(html, "html.parser")):
            evs = scrapers.scrape_lorettas_events("https://www.lorettaslastcall.com/events/", "UA")
        by_name = {e["name"]: e for e in evs}
        self.assertEqual(sorted(by_name), ["Movie Night: Elf", "Nashville Night"])  # deduped, dateless dropped
        elf, nash = by_name["Movie Night: Elf"], by_name["Nashville Night"]
        self.assertEqual(elf["url"], "https://www.eventbrite.com/e/movie-night-elf-tickets-1")
        self.assertEqual(elf["date"], "2026-12-16T00:00:00+00:00")
        self.assertEqual(elf["venue"], "Loretta's Last Call")
        self.assertEqual(elf["category"], "film")
        self.assertEqual(elf["description"], "Movie Night & Ugly Sweater Contest (Elf) at Loretta's Last Call.")
        self.assertEqual(nash["url"], "https://www.lorettaslastcall.com/events/#event-nashville-night")
        self.assertNotIn("category", nash)


if __name__ == "__main__":
    unittest.main()
