"""EDM page "Upcoming Big Shows" row: only top-priority shows, one card per room/act, looks past the listing."""
import datetime as _dt
import re
import unittest

import comedy_hub as ch
from scrapers import EASTERN as _EST


def _row(title, venue, day, image="https://img/x.jpg", price=0, pick=False):
    prof = ch._profile("edm")
    d = _dt.date(2026, 12, 3) + _dt.timedelta(days=day)
    return {"title": title, "url": "https://t/" + title.replace(" ", ""), "venue": venue, "image": image,
            "date": d.isoformat(), "date_short": d.strftime("%a, %b %-d"), "time_lbl": "9pm", "hour": 21,
            "price_num": price, "soldout": False, "style": "house", "pick": pick,
            "major": ch._is_major_theater(venue, prof["big_rooms"])}


def _titles(html):
    return re.findall(r'class="ch-feat-title">(?:<a[^>]*>)?([^<]*)', html)


def _venues(html):
    return re.findall(r'class="ch-feat-venue">([^<]*)', html)


class EdmFeaturedTests(unittest.TestCase):
    def test_small_club_nights_stay_out_unless_ticketed_with_a_picture(self):
        rows = [
            _row("WAAJEED", "Middlesex Lounge", 0, image=""),
            _row("SCORPION THURSDAYS", "Scorpion Bar Boston", 0, image="", price=20),
            _row("Cheap Night", "The Phoenix Landing", 0, price=10),
            _row("Touring Act", "Middle East - Zuzu", 1, price=30),
            _row("Eric Prydz", "Big Night Live", 1),
        ]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(sorted(_titles(html)), ["Eric Prydz", "Touring Act"])

    def test_no_padding_to_fifty(self):
        rows = [_row(f"Club Night {i}", "Middlesex Lounge", i % 20, image="") for i in range(40)]
        rows.append(_row("NGHTMRE", "Big Night Live", 2))
        _html, n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(n, 1)

    def test_room_name_variants_share_the_per_room_cap(self):
        names = ["Royale", "The Royale (Boston)", "Royale - Boston"]
        rows = [_row(f"Act {i}", names[i % 3], i) for i in range(15)]
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(len(_venues(html)), ch._FEAT_PER_ROOM)

    def test_near_duplicate_titles_same_room_and_night_merge(self):
        rows = [
            _row("Pateice Roberts", "Big Night Live", 14, image=""),
            _row("Patrice Roberts - I Am Woman", "Big Night Live", 14),
            _row("Costa", "The Grand - Boston", 16, image=""),
            _row("DJ Costa's XMAS Party", "The Grand (Boston)", 16),
            _row("Costa", "Mémoire Boston", 23),
        ]
        html, n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(n, 3)
        self.assertEqual(html.count("<img"), 3)   # merged cards keep the picture

    def test_weekly_nights_are_not_big_shows(self):
        rows = [_row("ICON SATURDAY'S", "Icon Nightclub", d, price=30) for d in (2, 9, 16, 23)]
        rows += [_row("Day Clubbing at the Royale", "The Royale (Boston)", d) for d in (2, 9, 16)]
        rows += [_row("SABOR SATURDAYS", "Icon Nightclub", 2, price=35), _row("ICON FRIDAYS", "Icon Nightclub", 1, price=30),
                 _row("Causeway Card Show", "Big Night Live", 16)]
        rows.append(_row("Timmy Trumpet", "Big Night Live", 9))
        html, _n = ch._build_featured_cards(rows, ch._profile("edm"))
        self.assertEqual(_titles(html), ["Timmy Trumpet"])

    def test_hub_filter_leaves_the_cut_to_the_page(self):
        import template
        now = _dt.datetime.now(_EST)
        evs = [{"name": f"Techno {i}", "venue": "Royale", "date": (now + _dt.timedelta(days=1)).isoformat(),
                "category": "clubbing", "music_genre": "electronic", "url": f"https://x/{i}"}
               for i in range(template.HUBS["edm"]["limit"] + 5)]
        self.assertEqual(len(template.filter_events_for_hub(template.HUBS["edm"], evs)), len(evs))

    def test_memoire_spellings_are_one_room(self):
        prof = ch._profile("edm")
        keys = {ch._room_key(v, prof) for v in ("Mémoire Boston", "Memoire at Encore Boston Harbor",
                                                 "Mémoire (Encore Boston Harbor)")}
        self.assertEqual(keys, {"memoire"})

    def test_featured_row_looks_past_the_listing_cutoff(self):
        now = _dt.datetime.now(_EST).replace(hour=22, minute=0, second=0, microsecond=0)
        evs = [{"name": f"Local Night {i}", "venue": "Middlesex Lounge", "_time": now + _dt.timedelta(days=1),
                "url": f"https://x/{i}"} for i in range(5)]
        evs.append({"name": "Fred again..", "venue": "Roadrunner", "_time": now + _dt.timedelta(days=45),
                    "url": "https://x/fred", "image": "https://img/fred.jpg"})
        evs.append({"name": "Too Far Out", "venue": "Roadrunner", "_time": now + _dt.timedelta(days=90),
                    "url": "https://x/far", "image": "https://img/far.jpg"})
        hero, _filters, _body = ch.render_body(evs, kind="edm", limit=5)
        self.assertIn("Fred again..", hero)
        self.assertNotIn("Too Far Out", hero)


if __name__ == "__main__":
    unittest.main()
