import http.server
import json
import os
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

import dance_hub
import dance_parties as dp
import template
from scrapers import EASTERN
from tests import test_hub_filters as hub_filters


def night(name, venue="Somewhere", hour=22, cat="clubbing", hours=None, **more):
    t = datetime.now(EASTERN).replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=3)
    e = {"name": name, "venue": venue, "date": t.isoformat(), "_time": t, "category": cat, "url": f"https://example.com/{abs(hash(name))}"}
    if hours:
        e["end"] = (t + timedelta(hours=hours)).isoformat()
    e.update(more)
    return e


class WhatCounts(unittest.TestCase):
    def test_every_sound_not_only_edm(self):
        for e in (night("Crypt - Weekly Goth/Industrial Night", "ManRay"), night("Santo Perreo", "Brighton Music Hall", cat="music"),
                  night("Mood", "Middle East - Corner/Bakery", cat="music"), night("After Brunch: Last Dance", "bsmnt"),
                  night("Sunday Tea Dance", "Club Café", 16), night("Salsa/Bachata Fridays", "Havana Club", 21, cat="dance"),
                  night("January R&B Night", "Reunion BBQ", cat="music"), night("Reggae Bash World", "Big Night Live", cat="music")):
            self.assertTrue(dp.is_dance_party(e), e["name"])

    def test_not_a_night_out(self):
        for e in (night("ManRay Closed", "ManRay"), night("Dance Party (ages 2-5)", "Cary Memorial Library", 9),
                  night("WHO GOT SPACE?!", "Boston Metro Area"), night("Christmas Party", "Home", 15), night("XXXMAS", "my crib"), night("Annual Xmas party", "90 Sherman Street", 17),
                  night("The Traitors Premiere Watch Party", "Game On!", 20), night("Rooftop Après", "Yotel", 17),
                  night("Sunday Reunion: All-You-Can-Eat BBQ Brunch & Live DJ", "Reunion BBQ", 11),
                  night("Bachata Level 1 Class", "Dance Studio", 20, cat="dance")):
            self.assertFalse(dp.is_dance_party(e), e["name"])

    def test_royale_concerts_are_not_club_nights(self):
        for name, hour, want in (("feeble little horse", 20, False), ("James Hype", 22, True), ("90s Day Party", 15, True), ("Black Tie Winter Gala", 19, True)):
            self.assertEqual(dp.is_dance_party(night(name, "Royale", hour, cat="music", genre="electronic")), want, name)


class Facts(unittest.TestCase):
    def test_age(self):
        self.assertEqual(dp.age_of(night("Costa ( 21+ )")), 21)
        self.assertEqual(dp.age_of(night("Rave (18 and Over)")), 18)
        self.assertEqual(dp.age_of(night("All ages techno")), 0)
        self.assertEqual(dp.age_of(night("Day One", age="18+")), 18)
        self.assertEqual(dp.age_of(night("Heroes", "ManRay")), 19)               # the room's own policy
        self.assertEqual(dp.age_of(night("Heroes (21+)", "ManRay")), 21)         # the night's own beats it
        self.assertIsNone(dp.age_of(night("Matzoball ages 21-49")))
        self.assertIsNone(dp.age_of(night("90s Party")))

    def test_dress(self):
        self.assertEqual(dp.dress_of(night("NYE", description="In the bar! Dress code: Elegant  https://x.example/")), "elegant")
        self.assertEqual(dp.dress_of(night("Noir", description="Doors 8p. No dress code")), "none")
        self.assertIn("athletic wear", dp.dress_of(night("Sat", "Scorpion Bar Boston")))
        self.assertEqual(dp.dress_of(night("Sat")), "")

    def test_late(self):
        self.assertTrue(dp.is_late(night("After", hour=23)))
        self.assertTrue(dp.is_late(night("Long", hour=21, hours=6)))
        self.assertFalse(dp.is_late(night("Usual", hour=22, hours=4)))
        self.assertFalse(dp.is_late(night("No end", hour=22)))
        self.assertIsNone(dp.end_of(night("Placeholder", hour=23, hours=1)))

    def test_promoter(self):
        self.assertEqual(dp.promoter_of(night("Kate Seo", promoter="Infra")), "Infra")
        self.assertEqual(dp.promoter_of(night("Infra presents: Kate Seo", promoter="Infra")), "")


class Genres(unittest.TestCase):
    def test_the_sources_own_tags_come_first(self):
        self.assertEqual(dance_hub.genres_of(night("Friday", music_tags=["Techno", "House"])), ["house", "techno"])
        self.assertEqual(dance_hub.genres_of(night("elements: Boston Drum & Bass")), ["bass"])
        self.assertEqual(dance_hub.genres_of(night("Crypt - Weekly Goth Night", "ManRay")), ["goth"])
        self.assertEqual(dance_hub.genres_of(night("Icon Fridays")), [])


class OnePerParty(unittest.TestCase):
    def test_second_copy_goes_and_lends_its_details(self):
        a, b = night("Costa at Big Night Live NYE", "Big Night Live"), night("Costa NYE Big Night Live", "Big Night Live Boston", age="21+")
        [e] = dance_hub.one_per_party([a, b])
        self.assertEqual(e["age"], "21+")
        self.assertEqual(len(dance_hub.one_per_party([night("Mood", "ZuZu"), night("Bass64", "ZuZu")])), 2)


def feed():
    return [night("Infra Techno Night", "The Phoenix Landing", hours=4, promoter="Reset Boston", age="19+", price="Free"),
            night("Kate Seo", "Royale", hours=4, promoter="Infra", music_tags=["Techno"], price="$25"),
            night("Deep After-hours", "Location TBA", 23, hours=5, music_tags=["House"]), night("LaFlamme", "Scorpion Bar Boston")]


class Page(unittest.TestCase):
    def test_list_map_month_and_facts(self):
        evs, extra = feed(), {}
        html = template.render_hub_page("edm", evs, extra_files=extra)
        for want in ('data-view="map"', 'data-view="month"', 'data-flag="late"', 'data-flag="young"', 'id="dp-copy"', "<b>10 PM</b><span>to 2 AM</span>",
                     "Presented by Reset Boston", "<li>19+</li>", "<li>Dress code: no athletic wear", '<li class="dp-late">Late night</li>', "https://www.scorpionboston.com/faq"):
            self.assertIn(want, html)
        self.assertEqual(html.count('id="dp-map"'), 1)
        shows = {s["t"]: s for s in json.loads(extra["shows.json"])["shows"]}
        self.assertEqual((shows["Infra Techno Night"]["a"], shows["LaFlamme"]["a"]), (19, 21))
        self.assertNotIn("l", shows["Kate Seo"])
        self.assertEqual(shows["Deep After-hours"]["l"], 1)

    def test_after_midnight_belongs_to_the_night_before(self):
        self.assertEqual(dance_hub.night_of(datetime(2026, 12, 27, 0, 30, tzinfo=EASTERN)).isoformat(), "2026-12-26")

    def test_empty_and_hostile_titles(self):
        self.assertIn("No dance parties listed right now", template.render_hub_page("edm", []))
        html = template.render_hub_page("edm", [night("Techno </script><b>x</b>", "Royale")])
        self.assertNotIn("Techno </script>", html)

    def test_browser(self):
        """Drives the page in headless Chrome (tests/browser/dance_page.mjs). Skipped without node or Chrome."""
        chrome, node = hub_filters._chrome(), hub_filters._node()
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        extra = {}
        extra["index.html"] = template.render_hub_page("edm", feed(), extra_files=extra)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "edm"))
            for name, text in extra.items():
                with open(os.path.join(d, "edm", name), "w", encoding="utf-8") as f:
                    f.write(text)

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=d, **kwargs)

                def log_message(self, *args):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(hub_filters.ROOT, "tests", "browser", "dance_page.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/edm/", str(hub_filters._free_port())],
                                      capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        wide, phone = res["wide"], res["phone"]
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(len(wide["initial"]), 4, res)
        self.assertEqual(wide["search"], ["Infra Techno Night"], res)
        self.assertEqual(sorted(wide["techno"]), ["Infra Techno Night", "Kate Seo"], res)
        self.assertEqual(wide["free"], ["Infra Techno Night"], res)
        self.assertEqual(wide["late"], ["Deep After-hours"], res)
        self.assertIn("Deep After-hours", wide["lateBox"], res)
        self.assertEqual((wide["monthDays"], len(wide["day"]), wide["view"]), (1, 4, "list"), res)
        self.assertTrue(wide["panel"], res)
        self.assertLessEqual(wide["overflow"], 0, res)
        self.assertEqual((phone["map"], phone["list"], phone["view"], phone["wide"]), (True, False, "map", []), res)


if __name__ == "__main__":
    unittest.main()
