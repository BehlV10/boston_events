"""A show Ticketmaster moved disappears from its old date, whichever other source still lists it there."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402

TM_FEED = "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAEA7eA"
TM_ID = "01006564E1D4E410"


def ev(name, date, venue, url="https://example.com/x"):
    return {"name": name, "date": date, "venue": venue, "url": url}


def names(results, source):
    return [e["name"] for r in results if r["venue"] == source for e in r["events"]]


class MovedTicketmasterShows(unittest.TestCase):
    def blade_rave(self):
        return [
            {"venue": "Citizens House of Blues Boston", "url": TM_FEED, "events": [
                ev("Blade Rave (21+)", "2027-02-13T02:00:00+00:00", "Citizens House of Blues Boston",
                   f"https://www.ticketmaster.com/blade-rave-21-boston-massachusetts-02-12-2027/event/{TM_ID}")]},
            {"venue": "SeatGeek", "url": "https://seatgeek.com/cities/boston", "events": [
                ev("Blade Rave (21+)", "2026-12-20T02:00:00Z", "Citizens House of Blues Boston"),
                ev("Another Show", "2026-12-20T02:00:00Z", "Citizens House of Blues Boston"),
                ev("Blade Rave (21 and Over)", "2027-01-10T02:00:00Z", "Palladium-MA")]},
            {"venue": "Do617", "url": "https://do617.com/events", "events": [
                ev("Blade Rave", "2026-12-20T02:00:00+00:00", "Citizens House of Blues",
                   f"https://ticketmaster.com/blade-rave-21-boston-massachusetts-12-19-2026/event/{TM_ID}")]},
        ]

    def test_old_date_goes_from_every_source(self):
        results = self.blade_rave()
        self.assertEqual(S._drop_moved_ticketmaster_copies(results), 2)
        self.assertEqual(names(results, "Citizens House of Blues Boston"), ["Blade Rave (21+)"])
        self.assertEqual(names(results, "Do617"), [])
        # the same party's Worcester date, and the club's other show that night, stay
        self.assertEqual(names(results, "SeatGeek"), ["Another Show", "Blade Rave (21 and Over)"])

    def test_same_night_past_midnight_is_not_a_move(self):
        results = self.blade_rave()
        results[0]["events"][0]["date"] = "2026-12-20T05:30:00+00:00"  # 12:30 AM; the others say 9 PM
        self.assertEqual(S._drop_moved_ticketmaster_copies(results), 0)

    def test_without_ticketmasters_own_feed_nothing_is_dropped(self):
        # Resident Advisor gave two different shows the same ticket link
        link = "https://www.ticketmaster.com/event/01006563A276705D?did=ap1"
        results = [{"venue": "Resident Advisor Boston", "url": "https://ra.co", "events": [
            ev("Vandelux DJ set", "2026-12-31T02:00:00Z", "Big Night Live", link),
            ev("Snakehips", "2027-01-16T02:00:00Z", "Big Night Live", link)]}]
        self.assertEqual(S._drop_moved_ticketmaster_copies(results), 0)


if __name__ == "__main__":
    unittest.main()
