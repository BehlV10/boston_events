"""Comedy and theater featured rows: look past the short comedy listing, drop add-ons, prefer pictures."""
import datetime as _dt
import re
import unittest
from unittest import mock

import comedy_hub as ch
import market_images as mi
from scrapers import EASTERN as _EST


def _ev(name, venue, days, image="", price="$45", url=None):
    t = _dt.datetime.now(_EST).replace(hour=20, minute=0, second=0, microsecond=0) + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "_time": t, "price": price, "image": image,
            "url": url or "https://t/" + name.replace(" ", "") + str(days)}


class FeaturedRowTests(unittest.TestCase):
    def test_comedy_row_looks_past_its_short_listing(self):
        evs = [_ev(f"Open Mic {i}", "The Rockwell", 0, price="") for i in range(60)]
        evs.append(_ev("Jimmy O. Yang Has No Friends Tour", "Chevalier Theatre", 100, image="https://img/j.jpg"))
        evs.append(_ev("Too Far Tour", "Chevalier Theatre", 200, image="https://img/f.jpg"))
        hero, _f, _b = ch.render_body(evs, kind="comedy", limit=60)
        self.assertIn("Jimmy O. Yang", hero)
        self.assertNotIn("Too Far Tour", hero)

    def test_one_act_in_many_rooms_gets_two_cards(self):
        rows = [_ev(f"Antonio Brown Comedy Show - Jan {d}", v, d, image="https://img/a.jpg")
                for d, v in ((2, "HK Hall"), (9, "Avalon Social"), (16, "Epiphany Center"), (23, "Jungle"))]
        hero, _f, _b = ch.render_body(rows, kind="comedy", limit=60)
        self.assertEqual(len(re.findall(r'class="ch-feat-title"><a[^>]*>Antonio Brown', hero)), 2)

    def test_add_ons_and_non_shows_stay_out(self):
        evs = [_ev("Grits & Eggs Podcast VIP M&G Add-on", "The Wilbur", 3),
               _ev("Brett Goldstein Personalized Signed Tour Poster", "Boch Center Wang Theatre", 3),
               _ev("Red Christmas Truck Paint Night (Sketched)", "Premiere on Broadway", 4),
               _ev("Hunger Games Trivia at The Huntington", "The Huntington Theatre", 5),
               _ev("Godfrey", "The Wilbur", 6)]
        hero, _f, _b = ch.render_body(evs, kind="comedy", limit=60)
        for gone in ("VIP M&amp;G", "Signed Tour Poster", "Paint Night", "Trivia"):
            self.assertNotIn(gone, hero)
        self.assertIn("Godfrey", hero)

    def test_picture_borrowed_from_another_listing_of_the_same_show(self):
        evs = [_ev("Death Becomes Her", "Citizens Bank Opera House", 10),
               _ev("Death Becomes Her", "Citizens Bank Opera House", 70, image="https://img/dbh.jpg")]
        hero, _f, _b = ch.render_body(evs, kind="theater", limit=1)
        self.assertIn("https://img/dbh.jpg", hero)

    def test_hand_entered_pictures(self):
        with mock.patch.dict(ch._HAND_IMAGES, {"the wiz": "https://img/wiz.jpg",
                                               "an evening with shoshana bean": "https://img/bean.jpg"}):
            hero, _f, _b = ch.render_body([_ev("The Wiz", "Emerson Colonial Theatre", 5),
                                           _ev("An Evening with Shoshana Bean", "Emerson Colonial Theatre", 6),
                                           _ev("An Evening with Someone Else", "Emerson Colonial Theatre", 7)], kind="theater")
        self.assertIn("https://img/wiz.jpg", hero)
        self.assertEqual(hero.count("https://img/bean.jpg"), 1)   # matched on the full title, not "an evening"

    def test_hand_entered_file_parses(self):
        self.assertTrue(all(v.startswith("https://") for v in ch._load_hand_images().values()))

    def test_previews_and_tests_never_fetch(self):
        with mock.patch.object(mi, "_fetch_og_image", side_effect=AssertionError("network")):
            ch.render_body([_ev("The Wiz", "Emerson Colonial Theatre", 5)], kind="theater")

    def test_boston_theatre_scene_page_picture(self):
        html = ('<img src="https://images.bostontheatrescene.com/uploads/2025/04/BTS-thumbnail.png?resize=16%2C10">'
                '<img src="https://images.bostontheatrescene.com/uploads/2026/09/GIRL-CRIME.png?resize=10%2C10&gravity">')
        self.assertEqual(mi.extract_page_image(html), "https://images.bostontheatrescene.com/uploads/2026/09/GIRL-CRIME.png")
        self.assertEqual(mi.extract_page_image("<p>no pictures</p>"), "")


if __name__ == "__main__":
    unittest.main()
