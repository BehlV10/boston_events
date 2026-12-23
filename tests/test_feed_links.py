"""A calendar feed is for the scraper: an event with no link of its own opens a page people can read, not an .ics file."""
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import scrapers

START = datetime.now(timezone.utc) + timedelta(days=5)
FEED = "\r\n".join([
    "BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:1", f"DTSTART:{START:%Y%m%dT%H%M%SZ}", "SUMMARY:Live Music{url}",
    "END:VEVENT", "END:VCALENDAR", ""])
FEED_RE = re.compile(r"\.ics\b|/ics/|/ical/|[?&]ical=1|/feeds?/", re.I)


def run(source, url=""):
    resp = mock.Mock(status_code=200, text=FEED.replace("{url}", f"\r\nURL:{url}" if url else ""))
    with mock.patch.object(scrapers._SESSION, "get", return_value=resp):
        return source["scraper"](source["url"], source["ua"], **source.get("kwargs", {}))


class FeedLinksTest(unittest.TestCase):
    sources = [v for v in scrapers.VENUES if v["scraper"].__name__ == "scrape_ical"]

    def test_no_calendar_source_links_to_its_feed(self):
        self.assertGreater(len(self.sources), 5)
        for v in self.sources:
            with self.subTest(v["name"]):
                events = run(v)
                self.assertEqual(len(events), 1)
                self.assertTrue(events[0]["url"].startswith("https://"))
                self.assertIsNone(FEED_RE.search(events[0]["url"]), events[0]["url"])

    def test_an_events_own_link_is_kept(self):
        for v in self.sources:
            with self.subTest(v["name"]):
                self.assertEqual(run(v, "https://example.com/show")[0]["url"], "https://example.com/show")

    def test_a_scrape_passes_a_source_its_settings(self):
        reader = mock.Mock(return_value=[], __name__="reader")
        source = {"name": "Settings test", "url": "https://example.com/a.ics", "ua": "x", "scraper": reader,
                  "kwargs": {"page": "https://example.com/calendar"}}
        with mock.patch.object(scrapers, "_load_venue_cache", return_value=None), \
                mock.patch.object(scrapers, "_save_venue_cache"):
            self.assertIsNone(scrapers._scrape_one(source, force=True)["error"])
        reader.assert_called_once_with("https://example.com/a.ics", "x", page="https://example.com/calendar")


if __name__ == "__main__":
    unittest.main()
