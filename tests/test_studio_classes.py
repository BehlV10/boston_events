"""Workout studios (studio_classes.py, studio_pages.py): read right, followed by location, and out of everything else."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import follow_pages as F  # noqa: E402
import studio_classes as S  # noqa: E402
import studio_pages as SP  # noqa: E402
import venue_pages as V  # noqa: E402

SITE = "https://www.wickedbostonevents.com"
NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def mariana(name, kind, start="2026-12-28T17:00:00Z", **kw):
    return {"name": name, "class_type": {"name": kind, "duration": 45}, "start_datetime": start, "instructors": [{"name": "Maggi M"}], **kw}


def harvard(classes):
    return dict([S.studio("The Handle Bar – Harvard Square", "The Handle Bar", "Cycling, sculpt & strength studio", "1030 Massachusetts Avenue, Cambridge", "cambridge",
                          42.369554, -71.112351, "https://www.thehandlebarstudios.com/schedule/harvardsquare", classes)])


class Reading(unittest.TestCase):
    def test_a_themed_ride_says_what_it_is(self):
        rows = S.mariana_classes([mariana("NOAH KAHAN VS JOHN SUMMIT", "HB CYCLE"), mariana("HIP HOP THURSDAY", "HB CYCLE"), mariana("SCULPT (INFRARED HEAT)", "SCULPT (INFRARED HEAT)")], "cycling class")
        self.assertEqual([r[2:4] for r in rows], [["Noah Kahan vs John Summit (HB Cycle)", "cycling class"], ["Hip Hop Thursday (HB Cycle)", "cycling class"],
                                                  ["Sculpt (Infrared Heat)", "pilates class"]])
        self.assertEqual(rows[0][:2] + rows[0][4:], ["2026-12-28T17:00Z", 45, "Maggi M", ""])

    def test_what_nobody_can_join_is_left_out(self):
        rows = [mariana(n, "TONE") for n in ("Childcare", "Yeghiayan Family Private Event", "Private Session (Duet)", "OPEN GYM", "SAUNA", "MITTS (Members Only)")]
        self.assertEqual([r for r in S.mariana_classes(rows, "pilates class") if r], [])
        self.assertEqual(S.mariana_classes([mariana("TONE", "TONE", is_cancelled=True)], "pilates class"), [])

    def test_names(self):
        self.assertEqual([S.who(x) for x in ("MARCIE BILODEAU", "Maggi M", "Meg", "N/A N/A", "", None)], ["Marcie B", "Maggi M", "Meg", "", "", ""])

    def test_exhale_writes_boston_time_as_utc(self):
        self.assertEqual(S._utc("2026-12-27T12:00:00Z", local=True), "2026-12-27T17:00Z")
        self.assertEqual(S._utc("2026-12-26T08:15:00.000-05:00"), "2026-12-26T13:15Z")
        self.assertEqual(S._utc("2026-12-28T06:00"), "2026-12-28T11:00Z")

    def test_healcode_widget(self):
        def block(cls, name):
            return (f'<div class="bw-session{cls}"><div class="bw-session__basics"><time class="hc_starttime" datetime="2026-12-28T06:00">6:00 AM</time>'
                    f'<time class="hc_endtime" datetime="2026-12-28T07:00">7:00 AM</time><div class="bw-session__name"><span class="bw-session__type">Yoga - </span>{name}</div>'
                    '<div class="bw-session__staff"> N/A N/A </div><div class="bw-session__canceled">Cancelled</div></div></div>')
        rows = S.parse_healcode(block("", "STUDIO-A: Heated Power Vinyasa") + block(" is-cancelled", "Yin") + f'<div class="is-cancelled">{block("", "Flow")}</div>', "strength class")
        self.assertEqual(rows, [["2026-12-28T11:00Z", 60, "Heated Power Vinyasa", "yoga class", "", ""]])

    def test_branded_widget_looks_up_each_place(self):
        classes = [{"name": "Hot Flow", "startDateTime": "2026-12-26T15:30:00.0000000Z", "duration": 60, "staff": "$9", "location": "$2a"},
                   {"name": "Gone", "startDateTime": "2026-12-26T16:30:00.0000000Z", "duration": 60, "location": "$2a", "cancelled": True},
                   {"name": "Yin", "startDateTime": "2026-12-26T17:30:00.0000000Z", "duration": 60, "staff": [{"displayLabel": "ANDY P"}], "location": {"name": "Newton"}}]
        text = '1:{"a":1}\n2a:{"name":"Harvard Square"}\n3:["x",{"initialClasses":' + json.dumps({"classes": classes}) + "}]\n"
        rows = S.parse_branded(f"<script>self.__next_f.push([1,{json.dumps(text)}])</script>")
        self.assertEqual([(r["name"], r["location"]["name"]) for r in rows], [("Hot Flow", "Harvard Square"), ("Yin", "Newton")])
        self.assertEqual([r[4] for r in S.branded_rows(rows, "yoga class")], ["", "Andy P"])
        with self.assertRaises(RuntimeError):
            S.parse_branded("<html>something else</html>")

    def test_corepower(self):
        x = {"name": "C2 - CorePower Yoga 2", "start_time": "2026-12-27T09:00:00", "end_time": "2026-12-27T10:00:00", "start_time_utc": "2026-12-27T14:00:00", "is_virtual_class": False}
        self.assertEqual(S.corepower_rows([x, {**x, "is_virtual_class": True}]), [["2026-12-27T14:00Z", 60, "CorePower Yoga 2", "yoga class", "", ""]])

    def test_solidcore_is_one_kind_of_class(self):
        x = {"startTime": "2026-12-26T08:30:00", "endTime": "2026-12-26T09:20:00", "startTimeUtc": "2026-12-26T13:30:00.000Z", "className": "Studio 2 | Signature50: Full Body",
             "staff": {"displayName": "Betty S."}, "active": True, "isCanceled": False}
        self.assertEqual(S.solidcore_rows([x, {**x, "isCanceled": True}]), [["2026-12-26T13:30Z", 50, "Signature50: Full Body", "pilates class", "Betty S", ""]])

    def test_soulcycle_page(self):
        def block(when, name):
            return f'<div class="session open" data-class-id="1"><a><img data-class-time="{when}" data-class-type="{name}" data-instructor-nickname="Madison"/></a></div>'
        rows = S.soulcycle_rows(block("2026-12-21 07:00:00", "SoulCycle") + block("2026-12-28 07:00:00", "Hip Hop Monday"), "2026-12-26")
        self.assertEqual(rows, [["2026-12-28T12:00Z", 45, "Hip Hop Monday", "cycling class", "Madison", ""]])

    def test_walla(self):
        x = {"name": "Hot Power Vinyasa", "display_name": None, "start_time": "2026-12-28T10:15:00.000Z", "duration_mins": 60, "active": True, "is_public": True,
             "available_in_person": True, "staff": {"first_name": "Anna (She/Her)", "last_name": "Sousa"}}
        self.assertEqual(S.walla_rows([x, {**x, "available_in_person": False}], "pilates class"), [["2026-12-28T10:15Z", 60, "Hot Power Vinyasa", "yoga class", "Anna S", ""]])

    def test_momence_leaves_out_the_online_twin(self):
        def one(name, room, **kw):
            return {"sessionName": name, "startsAt": "2026-12-28T17:00:00.000Z", "durationMinutes": 60, "location": room, "teacher": "Ana Lopez", "link": "https://momence.com/s/1", **kw}
        rows = S.momence_rows([one("Vinyasa Flow - Back Bay", "Front Studio"), one("Vinyasa Flow - Back Bay Hybrid", None), one("Yin - Back Bay", "Front Studio", isCancelled=True)], "Back Bay", "yoga class")
        self.assertEqual(rows, [["2026-12-28T17:00Z", 60, "Vinyasa Flow", "yoga class", "Ana L", "https://momence.com/s/1"]])

    def test_jetset_week(self):
        def day(label, body=""):
            return f'<div class="schedule-day"><div class="schedule-day-header"><span class="schedule-day-header-date">{label}</span></div><ul class="classes">{body}</ul></div>'
        one = ('<li class="1- class"><div class="class-name">JETSET Reformer<span class="tip"></span></div><div class="class-time">12:30pm - 1:20pm <span>(50 min)</span></div>'
               '<div class="class-teacher">Alexa A.</div></li>')
        sunday = datetime(2026, 12, 27).date()
        self.assertEqual(S.jetset_rows(day("12/27") + day("12/28", one), sunday), [["2026-12-28T17:30Z", 50, "JETSET Reformer", "pilates class", "Alexa A", ""]])
        with self.assertRaises(RuntimeError):   # another week than the one asked for
            S.jetset_rows(day("12/20", one), sunday)

    def test_dance_complex_calendar(self):
        def one(title, *cats, **kw):
            return {"title": title, "utc_start_date": "2027-01-04 23:30:00", "start_date": "2027-01-04 18:30:00", "end_date": "2027-01-04 19:30:00", "url": "https://www.dancecomplex.org/event/x/",
                    "categories": [{"slug": c} for c in cats], **kw}
        rows = S.tribe_rows([one("BollyX, The Bollywood Workout", "classes-for-adults"), one("Primary Ballet I (Ages 4-6)", "classes-for-youth-teens"), one("&#8216;Froca Fitness", "classes")], "dance class")
        self.assertEqual([r[:4] for r in rows], [["2027-01-04T23:30Z", 60, "BollyX, The Bollywood Workout", "dance class"], ["2027-01-04T23:30Z", 60, "\u2018Froca Fitness", "dance class"]])

    def test_bollyx_finder(self):
        def one(place, day="Jan. 4, 2027"):
            return (f'<div class="cr-class"><div class="cr-class__box -dateTime"><ul><li>Monday</li><li>{day}</li><li>6:30 PM to 7:30 PM</li></ul></div><span class="cr-class__location">{place}</span>'
                    '<a href="https://bollyx.com/instructor/a-b">Ana Bell</a><a class="btn--details" href="https://bollyx.com/instructor/a-b/class/1">View Info</a></div>')
        page = one("Chelsea Recreation Center") + one("Somewhere else") + one("Chelsea Recreation Center", "Mar. 1, 2027")
        self.assertEqual(S.bollyx_rows(page, "Chelsea Recreation Center", NOW.date()),
                         [["2027-01-04T23:30Z", 60, "BollyX", "dance class", "Ana B", "https://bollyx.com/instructor/a-b/class/1"]])
        with self.assertRaises(RuntimeError):
            S.bollyx_rows("<p>something else</p>", "Chelsea Recreation Center", NOW.date())

    def test_names_dont_repeat_what_every_class_is(self):
        self.assertEqual([S.tidy(x) for x in ("Mixed Levels - In Person", "Flow (60 mins): IN STUDIO", "Ropes Yoga (75 mins): IN STUDIO ONLY")], ["Mixed Levels", "Flow", "Ropes Yoga"])
        self.assertIsNone(S.row("2026-12-28T17:00Z", 60, "Mixed Levels - o n l i n e"))

    def test_a_studio_that_cant_be_read_keeps_its_list_for_a_while(self):
        old = {"a": {"name": "A", "read": "2026-12-27", "classes": []}, "b": {"name": "B", "read": "2026-12-01", "classes": []}}

        def broken(_today):
            raise RuntimeError("no classes")
        new, problems = S.update(old, NOW, [("A and B", broken), ("C", lambda _t: {"c": {"name": "C", "classes": []}})])
        self.assertEqual(sorted(new), ["a", "c"])
        self.assertEqual((new["a"]["read"], new["c"]["read"]), ("2026-12-27", "2026-12-28"))
        self.assertEqual(problems, ["A and B: RuntimeError: no classes"])

    def test_saved_file_reads_back(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.json")
            studios = harvard([["2026-12-28T17:00Z", 45, "HB Cycle", "cycling class", "Maggi M", ""]])
            S.save(studios, NOW, path)
            self.assertEqual(S.load(path), studios)
        self.assertEqual(S.load("/nowhere/at/all.json"), {})


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_follow_pages
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = cls.tmp.name
        now = datetime.now(timezone.utc)

        def at(hours, name, kind):
            return [(now + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%MZ"), 45, name, kind, "Maggi M", ""]
        cls.studios = SP.index(harvard([at(-5, "Over", "cycling class"), *(at(24 * i, "HB Cycle", "cycling class") for i in range(1, 5)), at(30, "Strength", "strength class"), at(31, "Strength", "strength class")]), now)
        cls.venues, cls.hoods, _w = test_follow_pages.build(cls.d)
        V.write_venue_pages(cls.d, cls.venues, SITE, keep=cls.studios)
        cls.rows = SP.write(cls.d, cls.studios, SITE)
        F.write_follow_pages(cls.d, {**cls.venues, **cls.studios}, cls.hoods, SITE)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, *p):
        with open(os.path.join(self.d, *p), encoding="utf-8") as f:
            return f.read()

    def test_a_location_is_followed_on_its_own(self):
        slug = "the-handle-bar-harvard-square"
        for page in (self.read("classes", "index.html"), self.read("venues", slug, "index.html")):
            self.assertIn(f'data-fol="v:{slug}"', page)
        nxt = json.loads(self.read("venues", slug, "next.json"))
        self.assertEqual((nxt["n"], len(nxt["rows"])), (6, 6))
        self.assertNotIn("Over", [r["n"] for r in nxt["rows"]])
        self.assertEqual({tuple(r["tg"]) for r in nxt["rows"]}, {("cycling",), ("strength",)})

    def test_feed_search_knows_a_studio(self):
        rows = {v[0]: v for v in json.loads(self.read("feed", "places.json"))["v"]}
        self.assertIn("handlebar", rows["the-handle-bar-harvard-square"][6])
        self.assertEqual(rows["the-handle-bar-harvard-square"][5], "cycling strength")
        self.assertEqual(len(rows["the-burren"]), 6)   # how the page tells an ordinary venue

    def test_page_talks_about_classes(self):
        page = self.read("venues", "the-handle-bar-harvard-square", "index.html")
        self.assertIn("6 upcoming classes", page)
        self.assertIn("Class Schedule", page)
        self.assertIn('href="https://www.thehandlebarstudios.com/schedule/harvardsquare"', page)
        self.assertIn("5 upcoming events", self.read("venues", "the-burren", "index.html"))

    def test_classes_stay_out_of_the_other_pages(self):
        for p in (("venues", "index.html"), ("venues", "the-burren", "index.html"), ("neighborhoods", "harvard-square", "week.json"), ("neighborhoods", "davis-square", "week.json")):
            if os.path.exists(os.path.join(self.d, *p)):
                self.assertNotIn("Handle Bar", self.read(*p), p)

    def test_class_times_by_day(self):
        now = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
        studio = SP.index(harvard([["2026-12-28T14:30Z", 45, "Now", "cycling class", "Maggi M", ""], ["2026-12-29T03:30Z", 45, "Late", "cycling class", "", "https://x.test/1"],
                                   ["2027-01-20T17:00Z", 45, "Weeks away", "cycling class", "", ""]]), now)
        at = datetime(2026, 12, 29, 18, 0, tzinfo=NOW.tzinfo).astimezone(__import__("scrapers").EASTERN)
        events = [{"name": "Salsa for beginners", "venue": "The Burren", "category": "dance class", "_time": at, "url": "https://x.test/2"},
                  {"name": "A concert", "venue": "The Burren", "category": "music", "_time": at, "url": "https://x.test/3"}]
        days = SP.times(studio, [(at.date(), events)], now)
        self.assertEqual((len(days), list(days)[0]), (7, "2026-12-28"))
        self.assertEqual(days["2026-12-28"]["r"], [[570, 45, "Now", "cycling", 0, "Maggi M", ""], [1350, 45, "Late", "cycling", 0, "", "https://x.test/1"]])   # by Eastern time
        self.assertEqual([r[2:4] for r in days["2026-12-29"]["r"]], [["Salsa for beginners", "dance"]])
        self.assertEqual(days["2026-12-29"]["p"][0][3], "")   # no studio page to link to
        self.assertEqual(sum(len(d["r"]) for d in days.values()), 3)

    def test_the_site_build_writes_them(self):
        """The build hands over a flat list of events; on Dec 26 that stopped every studio page from being written."""
        import server
        at = datetime.now(__import__("scrapers").EASTERN).replace(hour=18, minute=0, second=0, microsecond=0) + timedelta(days=1)
        event = {"name": "Salsa for beginners", "venue": "The Burren", "category": "dance class", "_time": at, "time": at.isoformat(), "url": "https://x.test/2", "city": "somerville"}
        with tempfile.TemporaryDirectory() as d:
            paths = server._write_studios(d, SP.index(harvard([])), None, [event])
            self.assertIn("classes/", paths)
            with open(os.path.join(d, "classes", f"{at.date()}.json"), encoding="utf-8") as f:
                self.assertIn("Salsa for beginners", f.read())

    def test_every_day_on_the_page_has_its_file(self):
        import re
        days = re.findall(r'data-day="([^"]+)"', self.read("classes", "index.html"))
        self.assertEqual(len(days), 7)
        self.assertEqual(sorted(f"{d}.json" for d in days), sorted(f for f in os.listdir(os.path.join(self.d, "classes")) if f.endswith(".json")))

    def test_the_description_counts_what_the_page_lists(self):
        """On Dec 26 it said 108 studios in Boston, where the page listed 151, and 0 in New York."""
        import re
        page = self.read("classes", "index.html")
        listed = page.count('<article class="ch-card" data-find=')
        self.assertEqual(listed, len(self.studios) + len(S.DIRECTORY))
        self.assertIn(f"<strong>{listed}</strong> studios", page)
        self.assertEqual(re.findall(r'(?:description" content|og:description" content)="[^"]*? at (\d+) studios', page), [str(listed)] * 3)

    def test_a_guide_like_the_others(self):
        page = self.read("classes", "index.html")
        for part in ('class="comedy-hub ', 'class="ch-hero"', 'class="ch-sidebar"', 'class="ch-quick"', 'class="ch-views"', 'class="active" aria-current="page">Classes</a>'):
            self.assertIn(part, page)
        self.assertNotIn("unpkg.com/leaflet@1.9.4/dist/leaflet.js", page)   # the map's script waits for a map on screen

    def test_browser(self):
        """Drives the page in headless Chrome (tests/browser/classes_page.mjs). Skipped without node or Chrome."""
        import functools
        import http.server
        import shutil
        import subprocess
        import threading
        from scrapers import EASTERN
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        day = datetime.now(EASTERN).date() + timedelta(days=1)

        def at(hour, minute, name, kind):
            return [datetime(day.year, day.month, day.day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), 45, name, kind, "Maggi M", ""]
        rides = [at(7 + i // 30, i % 30, f"Ride {i} <b>x</b>", "cycling class") for i in range(43)]
        with tempfile.TemporaryDirectory() as d:
            SP.write(d, SP.index(harvard([*rides, at(18, 0, "Strength", "strength class"), at(19, 0, "Strength", "strength class")])), SITE)
            handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=d))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([node, os.path.join(ROOT, "tests", "browser", "classes_page.mjs"), chrome, f"http://127.0.0.1:{httpd.server_address[1]}/classes/", str(_free_port()), "42.3710,-71.1160"],
                                      capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        wide, phone = res["wide"], res["phone"]
        self.assertEqual(res["pageErrors"], [], res)
        self.assertEqual((wide["chips"], wide["count"], wide["shown"], wide["hours"], wide["escaped"]), (["Today", "Tomorrow"], "Showing 40 of 45 classes", 40, ["7 AM", "8 AM"], 0), res)
        self.assertEqual((wide["more"], wide["moreLeft"]), (45, False), res)
        self.assertEqual((wide["strength"], wide["boxes"], wide["late"], wide["none"]), (["Strength"] * 2, "Cycling (43)", ["Strength"] * 2, 0), res)
        self.assertEqual(wide["tags"][:3], ["Strength & HIIT", "45 min", "with Maggi M"], res)
        self.assertTrue(wide["book"].startswith("https://"), res)
        self.assertRegex(wide["near"], r"^0\.\d mi$", res)
        self.assertEqual((wide["nearOff"], wide["hash"], wide["follow"]), (0, "#studios", 1), res)
        self.assertEqual((len(wide["studios"]), wide["countAll"]), (1 + len(S.DIRECTORY), f"{1 + len(S.DIRECTORY)} studios"), res)
        self.assertIn("The Handle Bar – Harvard Square", wide["studios"], res)
        self.assertGreaterEqual(wide["found"], 1, res)
        self.assertLessEqual(max(wide["overflow"], phone["overflow"]), 0, res)
        self.assertEqual({k: v for k, v in phone.items() if k != "overflow"}, {"studios": True, "times": 0, "open": True, "show": "Show 2 classes", "shut": True, "button": "Filters (1)", "list": ["Strength"] * 2,
                                                                              "off": "Filters", "map": True, "zoomSafe": True}, res)

    def test_in_the_sitemap(self):
        self.assertEqual([r[0] for r in self.rows], ["classes/", "venues/the-handle-bar-harvard-square/"])


@unittest.skipUnless(S.load(), "studio_classes.json is on the data branch")
class SavedFile(unittest.TestCase):
    """studio_classes.json as last read, so only what must always hold."""
    def test_every_studio_can_have_a_page(self):
        studios = S.load()
        self.assertGreater(len(studios), 20)
        for slug, s in studios.items():
            self.assertEqual(slug, V.venue_slug(s["name"]))
            self.assertTrue(s["name"].isprintable(), slug)
            self.assertRegex(s["address"], r"^\d+\w* .+, .+", slug)
            self.assertTrue(S.near(s["lat"], s["lng"]), slug)
            self.assertRegex(s["url"], r"^https://", slug)
            self.assertIn(s["city"], [c for c, _l in SP.CITIES])
            for c in s["classes"]:
                self.assertEqual(len(c), 6)
        self.assertEqual(len(SP.index(studios)), len(studios))

    def test_never_in_the_events_or_the_deploy(self):
        with open(os.path.join(ROOT, "scripts", "prepare_deploy.py"), encoding="utf-8") as f:
            self.assertIn('"studio_classes.json"', f.read())
        with open(os.path.join(ROOT, "scrapers.py"), encoding="utf-8") as f:
            self.assertNotIn("studio_classes", f.read())


if __name__ == "__main__":
    unittest.main()
