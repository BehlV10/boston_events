"""Big-shows carousel (EDM page): big rooms and pricey shows with pictures, no recurring club nights."""
import unittest
from datetime import datetime, timedelta

import feature_carousel as fc
from scrapers import EASTERN


def _ev(name, venue, days, price=None, image=None):
    t = datetime.now(EASTERN).replace(hour=22, minute=0, second=0, microsecond=0) + timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "url": "https://x/" + name.replace(" ", "-"),
            "price": price, "image": image}


BIG = lambda v: "big night live" in v.lower()   # noqa: E731
START = lambda e: e["_time"]                    # noqa: E731


class Pick(unittest.TestCase):
    def setUp(self):
        self.today = datetime.now(EASTERN).date()

    def test_big_room_and_pricey_with_picture_qualify(self):
        evs = [_ev("Eric Prydz", "Big Night Live", 3), _ev("Tale Of Us", "Small Club", 4, "$55", "https://i/1.jpg"),
               _ev("Cheap Night", "Small Club", 5, "$10", "https://i/2.jpg")]
        titles = [c["title"] for c in fc.pick(evs, START, BIG, self.today)]
        self.assertEqual(titles, ["Eric Prydz", "Tale Of Us"])

    def test_recurring_and_promo_listings_are_left_out(self):
        evs = [_ev("Saturday Night Open Format", "Big Night Live", 2),
               _ev("〽️CERTIFIED(Fri) & RIVAS ⛔️FREE", "Big Night Live", 3)]
        evs += [_ev("House Party", "Big Night Live", d) for d in (1, 8, 15)]
        self.assertEqual(fc.pick(evs, START, BIG, self.today), [])

    def test_titles_are_tidied_and_rendered(self):
        evs = [_ev("NGHTMRE ( 21+ )", "Big Night Live", 6), _ev("Dre Sinatra | Big Night Live", "Big Night Live", 7)]
        cards = fc.pick(evs, START, BIG, self.today)
        self.assertEqual([c["title"] for c in cards], ["NGHTMRE", "Dre Sinatra"])
        html = fc.render(cards, "Big shows", self.today)
        self.assertEqual(html.count('class="fc-card"'), 2)
        self.assertIn("fc-ph", html)   # no picture -> placeholder
        self.assertEqual(fc.render([], "Big shows", self.today), "")

    def test_one_venue_cannot_fill_the_row(self):
        evs = [_ev(f"DJ {i}", "Big Night Live", i) for i in range(1, 7)]
        self.assertEqual(len(fc.pick(evs, START, BIG, self.today)), fc.PER_VENUE_MAX)

    def test_theater_runs_become_one_card_with_last_date(self):
        evs = [_ev("The Notebook", "Big Night Live", d) for d in (2, 3, 4, 9)]
        self.assertEqual(fc.pick(evs, START, BIG, self.today), [])          # EDM: a recurring night
        cards = fc.pick(evs, START, BIG, self.today, runs=True, big_tag="")
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["more"], 3)
        self.assertTrue(cards[0]["tag"].startswith("Thru "))
        self.assertEqual(cards[0]["t"], evs[0]["_time"])

    def test_open_ended_runs_are_untagged_and_rank_after_closing_ones(self):
        wicked = [_ev("Wicked", "Big Night Live", d) for d in range(0, 22)]
        closing = [_ev("Closing Show", "Big Night Live 2", d) for d in (5, 6, 7)]
        cards = fc.pick(wicked + closing, START, lambda v: "big night live" in v.lower(), self.today,
                        runs=True, big_tag="", limit=1)
        self.assertEqual([c["title"] for c in cards], ["Closing Show"])
        self.assertTrue(cards[0]["tag"].startswith("Thru "))
        cards = fc.pick(wicked, START, BIG, self.today, runs=True, big_tag="")
        self.assertEqual(cards[0]["tag"], "")

    def test_addon_listings_and_untagged_list_cards(self):
        evs = [_ev("Brett Goldstein Personalized Signed Tour Poster", "Big Night Live", 3),
               _ev("Syd: Beard Tour", "Big Night Live", 4, "$61")]
        cards = fc.pick(evs, START, BIG, self.today, big_tag="")
        self.assertEqual([c["title"] for c in cards], ["Syd: Beard Tour"])
        html = fc.render(cards, "Big concerts", self.today, variant="list", icon="music")
        self.assertIn('class="fc-wrap fc-list"', html)
        self.assertIn('class="fc-track li-music"', html)
        self.assertNotIn('class="fc-tag"', html)

    def test_tiered_rooms_and_untagged_default(self):
        scorer = lambda v: 4 if "roadrunner" in v.lower() else (3 if "sinclair" in v.lower() else 0)  # noqa: E731
        evs = [_ev("Club Show", "The Sinclair", 2, image="https://i/1.jpg"),
               _ev("ALLEYCVT", "Roadrunner", 4, image="https://i/2.jpg")]
        cards = fc.pick(evs, START, scorer, self.today, limit=1)
        self.assertEqual([c["title"] for c in cards], ["ALLEYCVT"])
        self.assertEqual(cards[0]["tag"], "")
        self.assertNotIn('class="fc-tag"', fc.render(cards, "Big shows", self.today))


if __name__ == "__main__":
    unittest.main()
