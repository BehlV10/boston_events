"""Listing mistakes found on Dec 26, 2026: a club night typed as AM, one night on two cards, parties in other states."""
import unittest
from datetime import datetime, timedelta, timezone

import scrapers
import template
import venue_places
from scrapers import EASTERN


def _soon(hour, minute=0, days=3):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


class PoshAmTypo(unittest.TestCase):
    def start(self, title, start, end):
        raw = [{"url": "x-1", "title": title, "venueName": "Icon Nightclub", "startDate": start.astimezone(timezone.utc).isoformat(),
                "endDate": end.astimezone(timezone.utc).isoformat(), "timezone": "America/New_York", "groupName": "G"}]
        [ev] = scrapers._posh_events_from_raw(raw)
        return datetime.fromisoformat(ev["date"]).astimezone(EASTERN).hour

    def test_a_club_night_ending_at_2_am_starts_in_the_evening(self):
        self.assertEqual(self.start("SABOR SATURDAYS AT ICON", _soon(10, 45), _soon(2, days=4)), 22)

    def test_day_events_keep_their_hours(self):
        self.assertEqual(self.start("Drag Brunch", _soon(10, 45), _soon(2, days=4)), 10)
        self.assertEqual(self.start("Block Party", _soon(11), _soon(17)), 11)
        self.assertEqual(self.start("Late Party", _soon(22), _soon(2, days=4)), 22)


class OneClubNight(unittest.TestCase):
    def cards(self, first, second, category="clubbing"):
        own = {"name": "LaFlamme", "venue": "Scorpion Bar Boston", "_source_venue": "Scorpion Bar Boston", "category": category,
               "url": "https://posh.vip/f/1046f3", "_time": _soon(first), "price": None}
        app = {"name": "LaFlamme", "venue": "Scorpion Boston", "_source_venue": "Posh Boston", "category": category,
               "url": "https://posh.vip/e/laflamme-10", "_time": _soon(second), "price": "$25.19+"}
        return template._fold_second_copies([app, own])

    def test_the_clubs_own_listing_stays_with_the_apps_price(self):
        [card] = self.cards(22, 20)
        self.assertEqual((card["_source_venue"], card["price"]), ("Scorpion Bar Boston", "$25.19+"))

    def test_early_and_late_shows_and_day_parties_stay_two(self):
        self.assertEqual(len(self.cards(22, 20, "music")), 2)
        self.assertEqual(len(self.cards(19, 17)), 2)


class OtherStates(unittest.TestCase):
    def test_a_promoters_party_in_another_city(self):
        far = venue_places.far_away
        self.assertTrue(far({"name": "FERAL | SAN DIEGO'S LGBTQ RAGER", "venue": "EQ San Diego"}))
        self.assertFalse(far({"name": "New York Dolls Tribute", "venue": "The Middle East"}))
        self.assertFalse(far({"name": "Chicago Night", "venue": "Chicago Grill", "address": "1 Main St, Boston, MA"}))

    def test_partiful_parties_in_new_hampshire_but_not_ski_trips(self):
        address = "245 Maple St, Manchester, NH 03103"
        rows = [{"venue": "x", "events": [{"name": "NYE", "url": "https://partiful.com/e/a", "address": address},
                                         {"name": "Ski day", "url": "https://www.meetup.com/ski/events/1/", "address": "Waterville Valley, NH, USA"},
                                         {"name": "Mixer", "url": "https://partiful.com/e/b", "address": "1 Main St, Cambridge, MA 02139"}]}]
        venue_places.drop_unreachable(rows)
        self.assertEqual([e["name"] for e in rows[0]["events"]], ["Ski day", "Mixer"])


if __name__ == "__main__":
    unittest.main()
