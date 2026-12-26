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

    def test_theater_row_puts_sooner_shows_first_and_keeps_later_ones(self):
        rooms = ("Huntington Theatre", "Lyric Stage", "Emerson Colonial Theatre", "Cutler Majestic Theatre",
                 "Boch Center Wang Theatre", "Chevalier Theatre")
        later = [_ev(f"Later{i} {v}", v, 40 + i, image="https://img/l.jpg") for v in rooms for i in range(10)]
        few = [_ev("Small Soon Play", "Community Hall", 3), _ev("Plain Soon Play", "Lyric Stage", 4)]
        hero, _f, _b = ch.render_body(few + later, kind="theater", limit=2000)
        self.assertIn("Plain Soon Play", hero)         # no picture, so it scores below every later show
        self.assertNotIn("Small Soon Play", hero)      # sooner doesn't waive the quality bar
        self.assertEqual(hero.count('class="ch-feat"'), 50)
        many = [_ev(f"Soon{i} {v}", v, 1 + i) for v in rooms for i in range(10)]
        hero, _f, _b = ch.render_body(many + [_ev("Sellout Musical", "Shubert Theatre", 90)], kind="theater", limit=2000)
        self.assertEqual(len(re.findall(r'class="ch-feat-title"><a[^>]*>Soon', hero)), 35)
        self.assertIn("Sellout Musical", hero)

    def test_music_row_puts_sooner_shows_first_and_keeps_later_ones(self):
        evs = [_ev("Samara Joy", "Symphony Hall", 17), _ev("Boyz II Men", "MGM Music Hall at Fenway", 53)]
        hero, _f, _b = ch.render_body(evs, kind="music", limit=3000)
        self.assertLess(hero.index("Samara Joy"), hero.index("Boyz II Men"))
        rooms = ("The Sinclair", "Royale", "Roadrunner", "Regattabar", "Big Night Live", "Paradise Rock Club")
        soon = [_ev(f"Soon{i} {v}", v, 1 + i) for v in rooms for i in range(10)]
        hero, _f, _b = ch.render_body(soon + evs[1:], kind="music", limit=3000)
        self.assertEqual(len(re.findall(r'class="ch-feat-title"><a[^>]*>Soon', hero)), 35)
        self.assertIn("Boyz II Men", hero)   # a crowded month still leaves room for what's worth booking early
        season = [_ev(f"Symphony{i}", "Symphony Hall", 30 + i) for i in range(8)]
        hero, _f, _b = ch.render_body(season + evs[1:], kind="music", limit=3000)
        self.assertEqual(len(re.findall(r'class="ch-feat-title"><a[^>]*>Symphony', hero)), 3)

    def test_music_pick_at_a_small_room_beats_big_club_nights(self):
        # 60 big-club nights, no more than 10 a room, all sooner than the pick: enough to fill the row
        rooms = ("The Sinclair", "Royale", "Scullers Jazz Club", "Regattabar", "Big Night Live", "Paradise Rock Club")
        evs = [_ev(f"Band{i} {room}", room, 1 + i) for room in rooms for i in range(10)]
        show = _ev("Ryan Key and Sean Mackin of Yellowcard", "Off the Rails Boston", 15)
        pick = {"note": "Acoustic.", "badge": "Big Show"}
        with mock.patch("template._get_event_highlight",
                        side_effect=lambda e, _h: pick if "Yellowcard" in e["name"] else None):
            hero, _f, _b = ch.render_body(evs + [show], kind="music", limit=3000)
        self.assertIn("Yellowcard", hero)

    def test_ticket_system_test_listing_is_dropped(self):
        from scrapers import is_placeholder_or_closed_event as gone
        self.assertTrue(gone("Test - EventFlow 1"))
        for real in ("Test Print Tuesday 2026", "Test Driving Code with the Help of AI", "Testament"):
            self.assertFalse(gone(real), real)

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
