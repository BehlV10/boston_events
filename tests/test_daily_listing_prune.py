"""Daily re-listed attractions and non-club "parties" (port of nyc_events#263, Dec 4 2026):
The Sports Museum Tour showed up ~90 times a month, and a student-group Christmas party, a
networking photoshoot and a club in Worcester sat on the EDM page."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _iso(days=1, hour=20):
    when = (datetime.now(S.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return when.astimezone(timezone.utc).isoformat()


def _cards(venues):
    return [e for _day, evs in T.group_by_date(venues)[0] for e in evs]


class DailyAttractions(unittest.TestCase):
    def test_day_tickets_tours_rides_popup_bars_and_drives(self):
        for name in (
            "The Sports Museum Tour",
            "Experience The Ruckus!",
            "Ruckus!",
            "Boston: Freedom Trail Insiders Tour with Museum Entry",
            "The Greenway Carousel",
            "The Frostival Ferris Wheel",
            "Boston Harbor Distillery at The Greenway",
            "Face Painting by FaceArt",
            "Mariah Carey’s Holiday Bar",
            "Mariah Carey's Holiday Bar",
            "Winter Coat Drive",
            "Toy Drive",
            "Radio City Music Hall Tour Experience",
            "Frosty's Christmas Bar - NYC Times Square",
            "This Giving Tuesday, Give the Gift of History!",
        ):
            self.assertTrue(S.is_daily_attraction(name), name)

    def test_real_events_stay(self):
        for name in (
            "Historic Library Tour",
            "Slipknot: (sic)est Stadium Tour",
            "Real Estate Networking Event & Toy Drive",
            "Holiday Hangout & Toy Drive",
            "Lili Latin Dance Presents: Sazon Saturday Special Food Drive",
            "O’Brien’s Annual Holiday Party & Toy Drive",
            "22nd Annual Allston-Brighton Toy Drive and Holiday Party",
            "SOIREE SATURDAY : TOY DRIVE BRUNCH",
            "Boston College Men's Hockey vs UMass Lowell - Toy Drive | Holidays on the Heights",
            "Boston Harbor Distillery Holiday Sip & Shop",
            "Carousel",  # the musical
            "Captain Elias Davis House Tour",
            "Discover Mount Auburn Walking Tour",
            "Explorers Garden in Winter Tour",
            "Boston Holiday Bar Crawl",
            "Mulholland Drive",
            "Brett Eldredge: Glow 10 Year Anniversary Tour",
        ):
            self.assertFalse(S.is_daily_attraction(name), name)

    def test_goes_to_opt_in_experiences_and_off_edm(self):
        cards = _cards([{"venue": "Ticketmaster", "url": "https://www.ticketmaster.com/", "events": [{
            "name": "The Sports Museum Tour", "venue": "The Sports Museum", "date": _iso(hour=11),
            "category": "sports", "url": "https://www.ticketmaster.com/event/1"}]}])
        self.assertEqual([c["category"] for c in cards], ["experiences"])
        self.assertEqual(T._effective_category(cards[0]), "experiences")
        self.assertIn("Ticketed Experiences", T.DEFAULT_UNCHECKED_BUCKETS)
        self.assertIn(("Ticketed Experiences", ["experiences"]), S.CATEGORY_BUCKETS)
        self.assertIn("experiences", S.CATEGORY_STYLES)
        self.assertFalse(T._is_edm_event({**cards[0], "category": "experiences"}))

    def test_clubbing_holiday_bar_moves_too(self):
        e = {"name": "Mariah Carey’s Holiday Bar", "venue": "Tuscan Kitchen Seaport", "category": "clubbing"}
        self.assertEqual(T._effective_category(e), "experiences")


class EdmClubNightsOnly(unittest.TestCase):
    def _edm(self, name, venue="Somewhere Bar", genre="electronic"):
        # Feeds stamp clubbing listings electronic, so the checks must hold even then
        return T._is_edm_event({"name": name, "venue": venue, "category": "clubbing", "genre": genre})

    def test_socials_classes_and_out_of_area_leave(self):
        for name, venue in (
            ("HSA Christmas Party", "Building W20: Stratton Student Center"),
            ("Boston B League End of Year Party", "Bleacher Bar"),
            ("Deck The Halls Networking Photoshoot", "Atelier Sociale Studio"),
            ("Restricted By Your Bewildered Love Capstone", "LGBTQIA Center Floor 2M"),
            ("Common Street Holiday Party with Potluck + Silent Auction", "Common Street Spiritual Center"),
            ("Dance Party 101", "The Dance Complex"),
            ("Beginner House", "The Dance Complex"),
            ("BELLY: WORCESTER", "Vice Worcester"),
            ("FUSE Events: Speed Dating & Mixer", "180 Lincoln St"),
            ("Holiday Swap (don't Shop)", "141 McBride St"),
            ("Cambridge New Years Eve Bar Crawl 2027", "730 Tavern"),
        ):
            self.assertFalse(self._edm(name, venue), name)

    def test_club_nights_stay(self):
        for name, venue in (
            ("Fridays @51 - December 4 !", "Bijou Nightclub"),
            ("HEROES", "ManRay"),
            ("Weekend Queer Dance Party", "Dani's Queer Bar"),
            ("Holiday Pajama Party", "Dani's Queer Bar"),
            ("REVIVED 30+ Daytime Party THANKSMAS edition Yankee Swap", "Smokehouse Tavern"),
            ("Saturday Night House Party", "Club Café (Moonshine Room)"),
            ("Hanukkah Rave", "Glitch Gallery"),
        ):
            self.assertTrue(self._edm(name, venue), name)


class PoshBijouRoom(unittest.TestCase):
    def test_f1fty1_comes_from_bijous_own_feed(self):
        # "Fridays @51" was listed twice: from Bijou's site (Bijou Nightclub) and Posh explore (F1fty1)
        self.assertTrue(S._POSH_DIRECT_VENUES_RE.search("F1fty1"))
        self.assertFalse(S._POSH_DIRECT_VENUES_RE.search("51"))


if __name__ == "__main__":
    unittest.main()
