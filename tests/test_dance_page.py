import http.server
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

import dance_hub
import dance_parties as dp
import template
from scrapers import EASTERN
from tests import test_hub_filters as hub_filters
from tests.browser_run import run_page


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
        self.assertIsNone(dp.end_of(night("Lineup TBA", hour=22, hours=2)))       # a day-only end read as midnight

    def test_promoter(self):
        self.assertEqual(dp.promoter_of(night("Kate Seo", promoter="Infra")), "Infra")
        self.assertEqual(dp.promoter_of(night("Infra presents: Kate Seo", promoter="Infra")), "")


class Genres(unittest.TestCase):
    def test_the_sources_own_tags_come_first(self):
        self.assertEqual(dance_hub.genres_of(night("Friday", music_tags=["Techno", "House"])), ["house", "techno"])
        self.assertEqual(dance_hub.genres_of(night("elements: Boston Drum & Bass")), ["bass"])
        self.assertEqual(dance_hub.genres_of(night("Crypt - Weekly Goth Night", "ManRay")), ["goth"])
        self.assertEqual(dance_hub.genres_of(night("Icon Fridays")), [])

    def test_bollywood_kpop_and_arabic_are_apart(self):
        for name, want in (("Bollywood Night", "bollywood"), ("K-Pop Club Night", "kpop"), ("Habibi Come to Boston", "arabic")):
            self.assertEqual(dance_hub.genres_of(night(name)), [want], name)

    def test_a_known_dj(self):
        self.assertIn("house", dance_hub.genres_of(night("Mark Farina at Bijou")))
        self.assertLessEqual({k for _rx, k in dance_hub._DJS}, set(dance_hub.GENRE_KEYS))

    def test_electronic_only_when_no_closer_style(self):
        self.assertEqual(dance_hub.genres_of(night("Someone", music_tags=["Electronica"])), ["electronic"])
        self.assertEqual(dance_hub.genres_of(night("Someone", music_tags=["Electronica", "Techno"])), ["techno"])


class OnMusicToo(unittest.TestCase):
    def test_dj_nights_leave_and_concerts_and_headliners_stay(self):
        evs = [night("Icon Fridays", "Icon Nightclub"), night("90s Dance Party", "Somewhere", cat="music"), night("Steve Aoki", "Big Night Live", cat="music", genre="electronic"),
               night("Miles Trio", "Middle East - Corner/Bakery", cat="music"), night("Chromeo", "House of Blues", 20, cat="music", genre="electronic")]
        kept = [e["name"] for e in template.filter_events_for_hub(template.HUBS["music"], evs)]
        self.assertEqual(kept, ["Steve Aoki", "Miles Trio", "Chromeo"])
        self.assertEqual([dp.only_a_dj_party(e) for e in evs[:3]], [True, True, True])

    def test_a_weekly_night_is_no_headliner(self):
        evs = [night("LaFlamme", "Big Night Live", genre="electronic") for _ in range(3)]
        self.assertFalse(dp.headliner_test(evs)(evs[0]))


class OnePerParty(unittest.TestCase):
    def test_second_copy_goes_and_lends_its_details(self):
        a, b = night("Costa at Big Night Live NYE", "Big Night Live"), night("Costa NYE Big Night Live", "Big Night Live Boston", age="21+")
        [e] = dance_hub.one_per_party([a, b])
        self.assertEqual(e["age"], "21+")
        self.assertEqual(len(dance_hub.one_per_party([night("Mood", "ZuZu"), night("Bass64", "ZuZu")])), 2)


    def test_a_night_listed_as_the_room_and_as_the_building(self):
        a = night("Gino Gallo, Zucchii", "Middle East - Corner/Bakery", about="Join us for The Corner Sessions, a night of electronic music")
        b = night("The Corner Sessions", "The Middle East", music_tags=["Tech House"])
        [e] = dance_hub.one_per_party([a, b])
        self.assertEqual((e["name"], e["music_tags"]), ("Gino Gallo, Zucchii", ["Tech House"]))
        c = night("The Corner Sessions", "Royale")
        self.assertEqual(len(dance_hub.one_per_party([a, c])), 2)


def feed():
    return [night("Infra Techno Night", "The Phoenix Landing", hours=4, promoter="Reset Boston", age="19+", price="Free"),
            night("Kate Seo", "Royale", hours=4, promoter="Infra", music_tags=["Techno"], price="$25"),
            night("Deep After-hours", "Location TBA", 23, hours=5, music_tags=["House"]), night("LaFlamme", "Scorpion Bar Boston")]


def busy_night():
    """40 parties tonight and two tomorrow. Tonight lasts until 5 AM, as on the page."""
    base = datetime.now(EASTERN) - timedelta(hours=5)
    out = []
    names = [f"{a} {b} Dance Party" for a in ("Amber", "Bronze", "Cobalt", "Denim", "Ebony", "Fuchsia", "Garnet", "Hazel", "Indigo", "Jade")
             for b in ("Tiger", "Falcon", "Orchid", "Comet")]
    for day, some in ((0, names), (1, names[:2])):
        t = base.replace(hour=23, minute=0, second=0, microsecond=0) + timedelta(days=day)
        out += [dict(night(n, f"Club {n[:-12]}"), _time=t, date=t.isoformat(), url=f"https://example.com/{i}-{day}") for i, n in enumerate(some)]
    return out


class Page(unittest.TestCase):
    def test_list_map_month_and_facts(self):
        evs, extra = feed(), {}
        html = template.render_hub_page("dance-parties", evs, extra_files=extra)
        for want in ('data-view="map"', 'data-view="month"', 'data-flag="late"', 'data-flag="young"', 'id="dp-copy"', "<b>10 PM</b><span>to 2 AM</span>",
                     "Presented by Reset Boston", "<li>19+</li>", "<li>Dress code: no athletic wear", '<li class="dp-late">Open until 4 AM</li>',
                     'id="dp-near"', 'id="dp-drop"', 'id="dp-sheet"', 'data-menu="genre"', "https://www.scorpionboston.com/faq"):
            self.assertIn(want, html)
        self.assertEqual(html.count('id="dp-map"'), 1)
        shows = {s["t"]: s for s in json.loads(extra["shows.json"])["shows"]}
        self.assertEqual((shows["Infra Techno Night"]["a"], shows["LaFlamme"]["a"]), (19, 21))
        self.assertNotIn("l", shows["Kate Seo"])
        self.assertEqual(shows["Deep After-hours"]["l"], 1)

    def test_after_midnight_belongs_to_the_night_before(self):
        self.assertEqual(dance_hub.night_of(datetime(2026, 12, 27, 0, 30, tzinfo=EASTERN)).isoformat(), "2026-12-26")

    def test_empty_and_hostile_titles(self):
        self.assertIn("No dance parties listed right now", template.render_hub_page("dance-parties", []))
        html = template.render_hub_page("dance-parties", [night("Techno </script><b>x</b>", "Royale")])
        self.assertNotIn("Techno </script>", html)

    def test_phones_hide_the_long_tail_of_a_night(self):
        html = template.render_hub_page("dance-parties", busy_night())
        self.assertEqual((html.count('<article class="dp-row" data-i="'), html.count('<article class="dp-row dp-over" data-i="')) , (32 + 1, 10))   # + the script's own

    def test_browser(self):
        """Drives the page in headless Chrome (tests/browser/dance_page.mjs). Skipped without node or Chrome."""
        chrome, node = hub_filters._chrome(), hub_filters._node()
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            for folder, events in (("dance-parties", feed()), ("busy", busy_night())):
                extra = {}
                extra["index.html"] = template.render_hub_page("dance-parties", events, extra_files=extra)
                os.makedirs(os.path.join(d, folder))
                for name, text in extra.items():
                    with open(os.path.join(d, folder, name), "w", encoding="utf-8") as f:
                        f.write(text)

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=d, **kwargs)

                def log_message(self, *args):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = run_page([node, os.path.join(hub_filters.ROOT, "tests", "browser", "dance_page.mjs"), chrome,
                                       f"http://127.0.0.1:{httpd.server_address[1]}/dance-parties/", str(hub_filters._free_port())],
                                      capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        wide, phone = res["wide"], res["phone"]
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual(len(wide["initial"]), 4, res)
        self.assertEqual((wide["search"], wide["hash"]), (["Infra Techno Night"], "#when=all&q=phoenix"), res)
        self.assertEqual(sorted(wide["techno"]), ["Infra Techno Night", "Kate Seo"], res)
        self.assertEqual((wide["free"], wide["late"], wide["lateTags"]), (["Infra Techno Night"], ["Deep After-hours"], ["Open until 4 AM"]), res)
        self.assertEqual((wide["tags"], wide["noTags"], wide["dates"]), (["Techno", "Free"], True, ["Next 7 days"]), res)
        self.assertEqual((wide["oneMenu"], wide["escaped"]), (1, 0), res)
        # Near me: a distance on each row with an address, closest first, and nothing in the page's own address
        miles = [float(m.split()[-2]) for m in wide["miles"]]
        self.assertGreaterEqual(len(miles), 2, res)
        self.assertEqual(miles, sorted(miles), res)
        self.assertEqual((wide["nearHash"], wide["nearOff"]), ("", 0), res)
        self.assertEqual((wide["monthDays"], len(wide["day"]), wide["view"]), (1, 4, "list"), res)
        self.assertTrue(wide["panel"], res)
        self.assertLessEqual(wide["overflow"], 0, res)
        self.assertEqual((phone["map"], phone["list"], phone["view"], phone["wide"]), (True, False, "map", []), res)
        self.assertEqual(res["sheet"], {"zoomSafe": True, "open": True, "menus": 2, "show": "Show 1 party", "stays": True, "shut": True,
                                        "free": ["Infra Techno Night"], "button": "Filters (1)", "hash": "#free=1", "panel": True}, res)
        busy = res["busy"]
        busy.pop("mapNote", None)
        self.assertEqual(busy, {"when": "Tonight", "rows": 30, "hash": "", "firstOnScreen": True, "barStays": True, "all": 40,
                                "more": "See tomorrow's parties", "next": "Tomorrow", "nextRows": 2, "backUp": True,
                                "onMap": True, "stays": "map", "filters": "Filters", "inHead": True, "sort": "Near me", "back": "Time"}, res)


if __name__ == "__main__":
    unittest.main()
