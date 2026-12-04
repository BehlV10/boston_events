import importlib.util
import os
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("sync_post_highlights", os.path.join(ROOT, "scripts", "sync_post_highlights.py"))
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)

POST = """Hi Boston!

## 📅 TUESDAY, NOV 17

### 🎓 CAMBRIDGE
* **[☆ Game Night at CanalSide](https://www.meetup.com/unplugged-boston/events/1/)** @ CanalSide · 5:30PM · Cambridge
  Free drop-in board games.
* **[Pouya: The Foreverglades Tour](https://example.com/pouya)** @ Big Night Live · 7PM · West End

## 📅 FRIDAY, NOV 20

### 🏙️ BOSTON
* **[Noah Preminger Quintet](https://wallyscafe.com/ritual/)** @ Wally's Café · 10PM · Free · South End
  Late jazz.
"""


def ev(name, iso, url="", venue=""):
    return {"name": name, "date": iso, "url": url, "venue": venue}


class SyncPostHighlightsTest(unittest.TestCase):
    def test_parse_post(self):
        picks = sp.parse_post(POST, 2026)
        self.assertEqual([(p[0], p[1]) for p in picks], [
            (date(2026, 11, 17), "Game Night at CanalSide"),
            (date(2026, 11, 17), "Pouya: The Foreverglades Tour"),
            (date(2026, 11, 20), "Noah Preminger Quintet"),
        ])
        self.assertEqual(picks[0][4], "Free drop-in board games.")
        self.assertEqual(picks[1][4], "")

    def test_shared_calendar_url_needs_matching_title(self):
        day = [ev("Gabriel Maia Quintet", "2026-11-20T19:00:00-05:00", "https://wallyscafe.com/ritual/", "Wally's Café"),
               ev("Noah Preminger Quintet", "2026-11-20T22:00:00-05:00", "https://wallyscafe.com/ritual/", "Wally's Café")]
        self.assertEqual(sp.find_listing(day, "Noah Preminger Quintet", "https://wallyscafe.com/ritual/")["name"],
                         "Noah Preminger Quintet")

    def test_entry_uses_name_every_listing_shares(self):
        by_day = {date(2026, 11, 17): [
            ev("Pouya - The Foreverglades Tour", "2026-11-17T18:00:00-05:00", "https://example.com/pouya", "Big Night Live"),
            ev("Pouya", "2026-11-17T18:00:00-05:00", "https://seatgeek.com/x", "Big Night Live"),
            ev("Game Night at CanalSide", "2026-11-17T17:30:00-05:00", "https://www.meetup.com/unplugged-boston/events/1/", "CanalSide"),
            ev("TechWalk | Boston", "2026-11-17T18:00:00-05:00", "https://example.com/tw", "Kendall"),
        ]}
        new, already, missing = sp.sync(POST, 2026, [], by_day)
        pouya = next(h for h in new if "pouya" in h["id"])
        self.assertEqual(pouya["match"], {"name_contains": "pouya"})
        self.assertEqual((pouya["start_date"], pouya["expires"]), ("2026-11-17", "2026-11-17"))
        game = next(h for h in new if "game-night" in h["id"])
        self.assertEqual(game["note"], "Free drop-in board games.")
        self.assertEqual([m[1] for m in missing], ["Noah Preminger Quintet"])

    def test_short_shared_name_must_not_hit_other_events(self):
        post = ("## 📅 MONDAY, NOV 16\n\n"
                "* **[Celtics vs. Magic](https://example.com/c)** @ TD Garden · 7PM · West End\n"
                "* **[Drag Bingo](https://www.clubcafe.com/drag-bingo)** @ Club Café · 7PM · South End\n"
                "* **[Fresh Goofs](https://example.com/fg)** @ Goofs Comedy Club · 8PM · Somerville\n")
        day = [ev("Boston Celtics vs. Orlando Magic", "2026-11-16T19:00:00-05:00", "https://example.com/c", "TD Garden"),
               ev("Orlando Magic at Boston Celtics", "2026-11-16T19:00:00-05:00", "https://seatgeek.com/c", "TD Garden"),
               ev("New Readers Book Group: Sweet Magic", "2026-11-16T16:30:00-05:00", "", "Boston Public Library"),
               ev("Drag Bingo", "2026-11-16T19:00:00-05:00", "https://www.clubcafe.com/drag-bingo", "Club Café"),
               ev("Dungeons and Dragons", "2026-11-16T18:00:00-05:00", "", "Trident Booksellers"),
               ev("Fresh Goofs: Standup Comedy Show", "2026-11-16T20:00:00-05:00", "https://example.com/fg", "Goofs Comedy Club"),
               ev("Certified Fresh w/ host AJ", "2026-11-16T21:00:00-05:00", "", "Goofs Comedy Club")]
        new, _, _ = sp.sync(post, 2026, [], {date(2026, 11, 16): day})
        self.assertEqual(len(new), 3)
        for h in new:
            hit = [x["name"] for x in day if sp._matches(h["match"], x, date(2026, 11, 16))]
            self.assertFalse(any(n in hit for n in ("New Readers Book Group: Sweet Magic", "Dungeons and Dragons",
                                                    "Certified Fresh w/ host AJ")), (h["match"], hit))

    def test_already_highlighted_is_left_alone(self):
        by_day = {date(2026, 11, 17): [ev("Game Night at CanalSide", "2026-11-17T17:30:00-05:00", "", "CanalSide")]}
        existing = [{"id": "x", "match": {"name_contains": "Game Night at CanalSide"}, "start_date": "2026-11-17", "expires": "2026-11-17"}]
        new, already, _ = sp.sync(POST, 2026, existing, by_day)
        self.assertEqual(new, [])
        self.assertEqual(already, [(date(2026, 11, 17), "Game Night at CanalSide")])


WEEKEND = """Hi Boston!

## 🎄 ALL WEEKEND (FRI–SUN)

### 🏙️ BOSTON
* **[Blink! Light Show](https://faneuil/blink)** @ Faneuil Hall · Nightly 4PM · Free · Downtown — Lights and music.

## 📅 FRIDAY, DEC 4

### 🎓 CAMBRIDGE
* **[Game Night at CanalSide](https://x/g)** @ CanalSide · 5:30PM · Cambridge — Board games.

## 🎟️ SOLD OUT SHOWS

* **Fri · Boston:** **[Big Sold Out Show](https://x/s)** @ TD Garden · 7PM — *Sold out*
"""
FRI, SAT, SUN = date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 6)


class RoundupFormatTest(unittest.TestCase):
    def test_edition_days_from_file_name(self):
        self.assertEqual(sp.edition_days("/r/boston_weekend_2026-12-04.md"), (FRI, SAT, SUN))
        self.assertEqual(len(sp.edition_days("boston_weekday_2026-11-30.md")), 4)
        self.assertEqual(sp.edition_days("weekday_post_nov16-20.md"), ())

    def test_all_weekend_section_and_sold_out(self):
        picks = sp.parse_post_days(WEEKEND, 2026, (FRI, SAT, SUN))
        self.assertEqual([(p[1], p[5]) for p in picks], [("Blink! Light Show", (FRI, SAT, SUN)),
                                                         ("Game Night at CanalSide", (FRI,))])
        self.assertEqual(picks[0][4], "Lights and music.")
        self.assertEqual(sp.parse_post(WEEKEND, 2026, (FRI, SAT, SUN))[0][0], FRI)

    def test_all_weekend_pick_runs_to_sunday_and_extends_a_one_day_pick(self):
        blink = lambda d: ev("Blink! Light Show", f"{d.isoformat()}T16:00:00-05:00", "https://faneuil/blink", "Faneuil Hall")
        by_day = {SAT: [blink(SAT)], SUN: [blink(SUN)],
                  FRI: [ev("Game Night at CanalSide", "2026-12-04T17:30:00-05:00", "https://x/g", "CanalSide")]}
        new, _a, missing = sp.sync(WEEKEND, 2026, [], by_day, (FRI, SAT, SUN))
        self.assertEqual(missing, [])
        got = {h["match"]["name_contains"].lower(): (h["start_date"], h["expires"]) for h in new}
        self.assertEqual(got["blink! light show"], ("2026-12-05", "2026-12-06"))   # first listed Saturday
        one_day = [{"id": "b", "match": {"name_contains": "Blink! Light Show"}, "start_date": "2026-12-05",
                    "expires": "2026-12-05"}]
        new, already, _m = sp.sync(WEEKEND, 2026, one_day, by_day, (FRI, SAT, SUN))
        self.assertEqual(one_day[0]["expires"], "2026-12-06")
        self.assertEqual(len(new), 1)   # just the game night


class SpotlightTest(unittest.TestCase):
    def test_spotlight_css_and_class(self):
        with open(os.path.join(ROOT, "template.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('" highlighted spotlight" if hl.get("spotlight")', src)
        self.assertIn(".event.spotlight {{", src)


if __name__ == "__main__":
    unittest.main()
