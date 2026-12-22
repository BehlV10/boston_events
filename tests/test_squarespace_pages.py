"""squarespace_pages.py on trimmed copies of real events pages (saved Dec 22, 2026), one per layout. The expected times
are the ones the sites' own data gives for the same events. The same tests run in the NYC and Boston repos."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import squarespace_pages as P  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "squarespace_pages")
EASTERN, PACIFIC = ZoneInfo("America/New_York"), ZoneInfo("America/Los_Angeles")
SAVED = datetime(2026, 12, 22, 17, tzinfo=timezone.utc)


def saved(name):
    with open(os.path.join(FIXTURES, name + ".html"), encoding="utf-8") as f:
        return f.read()


def read(name, tz=EASTERN):
    return P.page_items(saved(name), tz, now=SAVED)


def span(item, tz=EASTERN):
    return tuple(ms and datetime.fromtimestamp(ms / 1000, tz).strftime("%Y-%m-%d %H:%M") for ms in (item["startDate"], item["endDate"]))


class Layouts(unittest.TestCase):
    def test_usual_list(self):
        nye, film = read("list_localized")  # the past event under them is left out
        self.assertEqual(nye["title"], "NYE Karaoke & Dance Party-NO COVER- in the Backroom with free champagne toast!")
        self.assertEqual(span(nye), ("2026-12-31 20:00", "2027-01-01 02:00"))  # ends the next day
        self.assertEqual(span(film), ("2026-12-22 20:00", "2026-12-22 23:00"))
        self.assertTrue(film["fullUrl"].startswith("/events/dark-room-film-screening-salon-4th-tuesdays"))

    def test_list_that_shows_excerpts(self):
        closed, tiki = read("list_localized_multiday")
        self.assertEqual(span(closed), ("2026-12-24 16:00", "2026-12-25 01:00"))
        self.assertEqual(span(tiki), ("2026-12-22 19:00", "2026-12-22 22:00"))
        self.assertTrue(closed["short"])  # its full text is only on its own page
        self.assertIn("We are closed Thursday", closed["excerpt"])

    def test_twelve_and_twenty_four_hour_times(self):
        fort90, band = read("list_12hr")
        self.assertEqual(span(fort90), ("2026-12-21 20:00", "2026-12-22 05:00"))
        self.assertEqual(span(band), ("2026-12-21 20:00", "2026-12-21 23:00"))
        self.assertEqual(fort90["location"], {"addressTitle": "Wonderville", "addressLine1": "1186 Broadway",
                                              "addressLine2": "Brooklyn, NY, 11221"})
        self.assertTrue(fort90["assetUrl"].endswith("/FORT90+%23263+-+Matt+Hawkins.jpg"))
        self.assertEqual(fort90["originalSize"], "1080x1080")
        self.assertFalse(fort90["short"])

    def test_the_printed_time_counts_not_the_site_s_timezone(self):
        """The bar's site is set to Los Angeles: its data says 10 PM in New York for a night with "Doors at 7!"."""
        show, = read("list_wrong_timezone")
        self.assertEqual(span(show)[0], "2027-01-22 19:00")
        self.assertIn("Doors at 7!", show["text"])

    def test_older_template(self):
        game, = read("older_template", PACIFIC)
        self.assertEqual((game["title"], game["fullUrl"]), ("49ers vs Chiefs Watch Party", "/upcoming-events/49ers-vs-chiefs-watch-party"))
        self.assertEqual(span(game, PACIFIC), ("2026-12-27 13:25", "2026-12-27 16:45"))
        self.assertEqual(game["location"], {"addressTitle": "Mayes Oyster House", "addressLine1": "1233 Polk St San Francisco, CA 94109",
                                            "addressLine2": ""})

    def test_month_calendar_s_plain_list(self):
        nye, closed, funk = read("month_calendar", PACIFIC)
        self.assertEqual(nye["title"], "2027 70's vs 80's New Years Eve!!!")
        self.assertEqual(span(nye, PACIFIC), ("2026-12-31 21:00", "2026-12-31 23:59"))
        self.assertEqual(span(funk, PACIFIC)[0], "2026-12-26 21:00")
        self.assertEqual(nye["location"], {"addressTitle": "Cat Club", "addressLine1": "1190 Folsom Street",
                                           "addressLine2": "San Francisco, CA 94103"})
        self.assertEqual(closed["location"], {})
        self.assertIn("No Cover", nye["excerpt"])
        self.assertNotIn("Class of 1984", nye["excerpt"])  # its categories

    def test_month_calendar_leaves_out_what_is_over(self):
        after = P.page_items(saved("month_calendar"), PACIFIC, now=datetime(2026, 12, 29, tzinfo=timezone.utc))
        self.assertEqual(len(after), 2)

    def test_a_calendar_drawn_by_a_script_names_no_events(self):
        self.assertEqual(read("script_only"), [])

    def test_an_event_without_a_printed_time_is_left_out(self):
        page = saved("list_wrong_timezone").replace('<time class="event-time', '<b class="event-time')
        self.assertEqual(P.page_items(page, EASTERN, now=SAVED), [])

    def test_lines_that_span_two_days(self):
        start, end = P._span("Thursday, December 31, 2026, 9:00 PM – Friday, January 1, 2027, 2:00 AM")
        self.assertEqual((start[1], end[1], end[0].isoformat()), ((21, 0), (2, 0), "2027-01-01"))


class EventPages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = tmp.name
        gap = mock.patch.object(P, "EVENT_PAGE_GAP", 0)
        gap.start()
        self.addCleanup(gap.stop)

    def test_text_without_the_footer(self):
        text = P.event_text(saved("event_page"))
        self.assertIn("Phillip Golub", text)
        self.assertNotIn("FREE for members", text)  # a category, not this concert's price

    def test_pages_are_asked_for_once(self):
        asked = []

        def get(url):
            asked.append(url)
            return f'<div class="eventitem-column-content">$10 &amp; up {url[-1]}<script>x</script></div>'
        links = ["https://v.example/a", "https://v.example/b", "https://v.example/a"]
        first = P.read_event_pages(links, get, self.cache)
        self.assertEqual(first, {"https://v.example/a": "$10 &amp; up a", "https://v.example/b": "$10 &amp; up b"})
        self.assertEqual(P.read_event_pages(links, get, self.cache), first)
        self.assertEqual(asked, links[:2])

    def test_a_refusal_ends_the_reading(self):
        asked = []

        def get(url):
            asked.append(url)
            raise OSError("403")
        self.assertEqual(P.read_event_pages(["https://v.example/a", "https://v.example/b"], get, self.cache), {})
        self.assertEqual(len(asked), 1)

    def test_only_shortened_events_soon_get_their_page_read(self):
        def article(n, days, more=""):
            day = (datetime.now(EASTERN) + timedelta(days=days)).date()
            return (f'<article class="eventlist-event eventlist-event--upcoming"><a class="eventlist-title-link" href="/e/{n}">Show {n}</a>'
                    f'<time class="event-date" datetime="{day}"></time><time class="event-time-localized">8:00 PM</time>{more}</article>')
        pages = {"https://v.example/events": article(1, 3) + article(2, 90) + article(3, 4, '<div class="eventlist-description">All here</div>'),
                 "https://v.example/e/1": '<div class="eventitem-column-content">$12 at the door</div>'}
        items = P.fetch_items("https://v.example/events", pages.__getitem__, EASTERN, self.cache, days=35)
        self.assertEqual([i["body"] for i in items], ["$12 at the door", "", "All here"])
        self.assertEqual(items[0]["fullUrl"], "https://v.example/e/1")


if __name__ == "__main__":
    unittest.main()
