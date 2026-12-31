"""The December 2026 page upgrades: guides on the shared layout, stars everywhere, offline schedule."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import carousel_images  # noqa: E402
import comedy_hub  # noqa: E402
import guide_hubs  # noqa: E402
import not_found  # noqa: E402
import server  # noqa: E402
import template as T  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from template import render_page  # noqa: E402


def _at(days, hour):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def _payload(rows):
    evs = [{"name": n, "venue": v, "category": c, "date": _at(d, h).isoformat(), "url": f"https://x.com/{i}", **more}
           for i, (n, v, c, d, h, more) in enumerate(rows)]
    return {"venues": [{"venue": "Feed", "url": "https://x.com", "events": evs}]}


class Guides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = [(f"Free Show {i}", "The Sinclair", "talks", 1, 19, {"price": "Free", "address": "52 Church St, Cambridge, MA 02138"}) for i in range(4)]
        cls.html = T.render_hub_page("talks", server._hub_events(_payload(rows)["venues"]))

    def test_every_plain_guide_has_the_shared_layout(self):
        self.assertGreaterEqual(len(guide_hubs.SPECS), 24)
        for slug in guide_hubs.SPECS:
            self.assertIn(slug, comedy_hub.PROFILES)
            self.assertEqual(T.HUBS[slug]["style"], slug)

    def test_menu_star_and_related(self):
        for part in ('id="hub-more"', 'class="ev-star"', 'aria-label="Keep exploring"', "skip-link", "prefers-reduced-motion"):
            self.assertIn(part, self.html)

    def test_star_key_matches_the_calendar(self):
        """A star saves the calendar's own id for the event, so it is starred there too."""
        stars = [json.loads(unescape(m)) for m in re.findall(r'data-star="(\[&quot;.*?\])"', self.html)]
        title, epoch, venue, url, day, key = stars[0]
        page = render_page(_payload([("Free Show 0", "The Sinclair", "talks", 1, 19, {"address": "52 Church St, Cambridge, MA 02138"})])["venues"])
        self.assertIn(f'data-id="{key}"', page)
        self.assertIn(f'data-epoch="{epoch}"', page)
        self.assertIn(f'data-date="{day}"', page)

    def test_more_menu_links_exist(self):
        have = set(T.HUBS) | {"exhibitions", "classes", "free-museum-days", "things-to-do", "venues", "neighborhoods", "feed", "new-years-eve", ""}
        for slug in re.findall(r'href="\.\./([\w-]*)/?"', guide_hubs.more_menu_html("../")):
            self.assertIn(slug, have)


class SmallPages(unittest.TestCase):
    def test_not_found_has_search_and_event_help(self):
        html = not_found.render("Site", ["comedy"], [("/comedy/", "Comedy")])
        for part in ('role="search"', "/#q=", "This event is over"):
            self.assertIn(part, html)

    def test_schedule_page_and_worker(self):
        page = open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8").read()
        self.assertIn("boston_schedule_events", page)
        self.assertIn(r"replace(/;/g, '\\;')", page)
        sw = open(os.path.join(ROOT, "sw.js"), encoding="utf-8").read()
        self.assertIn("mode !== 'navigate'", sw)   # everything but page loads is left alone


class CarouselPictures(unittest.TestCase):
    def test_shrink_and_localize(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (2400, 1800), (200, 40, 40)).save(buf, "PNG")
        small = carousel_images.shrink(buf.getvalue())
        with Image.open(io.BytesIO(small)) as im:
            self.assertEqual((im.format, im.size), ("WEBP", (520, 320)))
        tall = Image.new("RGB", (600, 1200), (0, 0, 200))
        tall.paste((255, 255, 255), (0, 100, 600, 300))   # a face near the top
        buf = io.BytesIO()
        tall.save(buf, "PNG")
        with Image.open(io.BytesIO(carousel_images.shrink(buf.getvalue(), top=True))) as im:
            self.assertEqual(im.size, (520, 320))
            self.assertGreater(im.convert("RGB").getpixel((120, 30))[0], 200)
        self.assertIsNone(carousel_images.shrink(b"<html>not a picture</html>"))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "music"))
            page = os.path.join(d, "music", "index.html")
            card = '<a class="ch-feat-media" href="#"><img src="https://a.com/{}.jpg?x=1&amp;y=2" alt=""></a>'
            with open(page, "w") as f:
                f.write(card.format("good") + card.format("bad"))
            real = carousel_images._fetch
            carousel_images._fetch = lambda u, p, dl: "good" in u and bool(open(p, "wb").write(small))
            try:
                used = carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            html = open(page).read()
            self.assertEqual(len(used), 1)
            self.assertRegex(html, r'src="\.\./carousel/[0-9a-f]{16}\.webp"')
            self.assertIn('src="https://a.com/bad.jpg?x=1&amp;y=2"', html)

    def test_only_a_large_picture_may_lead_the_picks(self):
        """A 150-pixel logo stretched across the page led Boston's picks when they first got large photos (Dec 31, 2026)."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "index.html"), "w") as f:
                f.write('<li data-img="https://a.com/logo.jpg"></li><li data-img="https://a.com/photo.jpg"></li><li data-img="https://a.com/broken.jpg"></li>')

            def fetch(url, path, deadline):
                if "broken" in url:
                    return bool(open(path, "wb").write(b"x"))
                Image.new("RGB", (150, 90) if "logo" in url else (520, 320)).save(path, "WEBP")
                return True

            real = carousel_images._fetch
            carousel_images._fetch = fetch
            try:
                carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            html = open(os.path.join(d, "index.html")).read()
            self.assertEqual([' data-wide="1"' in li for li in html.split("<li")[1:]], [False, True, False])

    def test_the_home_page_picks_get_small_copies_too(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "days"))   # a day's file is put into the home page
            for name in ("index.html", "deferred_days.html", "days/2026-12-29.html"):
                with open(os.path.join(d, name), "w") as f:
                    f.write('<li data-img="https://a.com/good.jpg?x=1&amp;y=2"></li><li data-img="https://a.com/bad.jpg"></li>')
            real = carousel_images._fetch
            carousel_images._fetch = lambda u, p, dl: "good" in u and bool(open(p, "wb").write(b"x"))
            try:
                carousel_images.localize(d)
            finally:
                carousel_images._fetch = real
            for name in ("index.html", "deferred_days.html", "days/2026-12-29.html"):
                html = open(os.path.join(d, name)).read()
                self.assertRegex(html, r'data-img="carousel/[0-9a-f]{16}-top\.webp"')
                self.assertIn('data-img="https://a.com/bad.jpg"', html)


class HomeTopBar(unittest.TestCase):
    def test_menu_bar_and_phone_labels(self):
        page = render_page(_payload([("Show", "The Sinclair", "music", 1, 19, {})])["venues"])
        for part in ('id="home-nav"', 'popovertarget="hub-more"', '<span class="only-phone">Weekend</span>', ".bucket-more[hidden]"):
            self.assertIn(part, page)
        self.assertLess(page.index('id="home-nav"'), page.index('class="banner"'))


class DesktopRowsTest(unittest.TestCase):
    """Computers: two rows of buttons, the rest in a View menu, and the map beside the first day."""
    def test_view_menu_holds_the_sorting_buttons(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertIn("move(document.querySelector('main > .view-switch-bar'), uxViewMenu);", src)

    def test_map_row_follows_the_filter_tags(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertIn("grid-column:2; grid-row:3 / span 400;", src)
        self.assertIn(".tag-row:not([hidden]) ~ #map-view-wrapper { grid-row-start:4; }", src)


class UpcomingFirstTest(unittest.TestCase):
    """The first ten in each category are still to come; what started over 30 minutes ago waits behind the button."""
    def test_lead_picks_upcoming_and_fills_with_the_latest_started(self):
        import json
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        js = src[src.index("    const UX_LIMIT = 10;"):src.index("    function uxLimitBucket(")]
        run = """
const now = Date.now() / 1000, card = m => ({ m, dataset: m === null ? {} : { epoch: String(now + m * 60) } });
const pick = ms => { const l = ms.map(card), s = uxLead(l); return l.filter(c => s.has(c)).map(c => c.m); };
const soon = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120];
const out = [pick([-100, -60, -10, ...soon]), pick([-100, -60, -45, 10, 20, 30, 40, 50, 60, 70, 80])];
showPastToday = true; out.push(pick([-100, -60, ...soon])); console.log(JSON.stringify(out));
"""
        r = subprocess.run([node, "-e", "let showPastToday = false;" + js + run], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        mixed, few_left, asked_for_earlier = json.loads(r.stdout)
        self.assertEqual(mixed, [-10, 10, 20, 30, 40, 50, 60, 70, 80, 90])          # just started still counts
        self.assertEqual(few_left, [-60, -45, 10, 20, 30, 40, 50, 60, 70, 80])      # latest started fill the gap
        self.assertEqual(asked_for_earlier[:2], [-100, -60])                        # "Show them" shows them


class ReviewFixesTest(unittest.TestCase):
    def test_boardgames_is_found_as_board_games(self):
        """"Boardgames at The Hugh" came up for "boardgame" but not for "board game"."""
        import ux_home
        for text in ("Boardgames", "board games", "Board-Games"):
            self.assertEqual(ux_home.words(text), ["board", "games"])
        self.assertEqual(ux_home.words("Skateboard games"), ["skateboard", "games"])
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        js = re.search(r"function uxWords\(text\) \{.*?\n    \}", ux_home.HOME_JS, re.S).group(0)
        out = subprocess.run([node, "-e", js + "console.log(JSON.stringify(['Boardgames at The Hugh', 'boardgame'].map(uxWords)))"],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [ux_home.words("Boardgames at The Hugh"), ["board", "game"]])

    def test_a_meetup_is_found_by_its_group(self):
        """Light Game Night never says "board game"; its group, meetup.com/boardgames-boston, does."""
        import ux_home
        url = "https://www.meetup.com/boardgames-boston/events/315167947/"
        self.assertEqual(ux_home.meetup_group_name({"url": url}), "boardgames boston")
        self.assertEqual(ux_home.meetup_group_name({"url": "https://x.com/1", "_alt_sources": [{"url": url}]}), "boardgames boston")
        self.assertEqual(ux_home.meetup_group_name({"url": "https://www.meetup.com/find/?keywords=games"}), "")
        self.assertEqual(ux_home.meetup_group_name({}), "")
        rows = [("Light Night", "Main Lobby", "music", 2, 19, {"url": url, "address": "325 Main St, Cambridge, MA 02142"})]
        render_page(_payload(rows)["venues"])
        with open(os.path.join(ROOT, "search_index.txt"), encoding="utf-8") as f:
            words = {line.split("\t")[0] for line in f.read().split("\n")[1:]}
        self.assertIn("board", words)

    def test_search_index_carries_area_and_category(self):
        cwd = os.getcwd()
        render_page(_payload([("Blue Note Trio", "The Sinclair", "music", 5, 20, {"address": "52 Church St, Cambridge, MA 02138"})])["venues"])
        self.assertEqual(os.getcwd(), cwd)
        with open(os.path.join(ROOT, "search_index.txt"), encoding="utf-8") as f:
            words = {line.split("\t")[0] for line in f.read().split("\n")[1:]}
        self.assertIn(":b-music-nightlife", words)
        self.assertIn(":c-cambridge", words)

    def test_panel_map_draws_its_own_pin(self):
        """OpenStreetMap's embedded map took the dark filter as a whole, so its pin went dark green on a dark map."""
        js, css = __import__("ux_home").HOME_JS, __import__("ux_home").HOME_CSS
        self.assertNotIn("export/embed.html", js)
        self.assertIn("className: 'ev-pin'", js)
        self.assertIn('.ev-map .leaflet-tile-pane { filter:', css)   # only the streets are darkened
        self.assertNotRegex(css, r'\.ev-map \{ filter:')

    def test_swiping_the_sheet_down_closes_it(self):
        for js, css in ((__import__("ux_home").HOME_JS, __import__("ux_home").HOME_CSS), (__import__("event_panel").script(), __import__("event_panel").CSS)):
            self.assertEqual(js.count("function evSwipeClose("), 1)
            self.assertRegex(js, r"evSwipeClose\((?:box|uxPanel)\);")
            self.assertIn("box.scrollTop <= 0", js)   # further down the sheet, the finger scrolls
            self.assertIn(".ev-top::before", css)

    def test_no_button_for_zero_started_events_and_city_time(self):
        import hub_theme
        import ux_home
        self.assertIn("if (hiddenLive) moreLive();", ux_home.HOME_JS)
        self.assertNotIn(".getHours()", ux_home.HOME_JS)
        self.assertNotIn("hour12: false", ux_home.HOME_JS)
        self.assertIn("'T17:00:00Z'", hub_theme.SITE_JS)   # noon in New York, the same date in the city from anywhere

    def test_schedule_links_work_from_any_address_offline(self):
        with open(os.path.join(ROOT, "schedule", "index.html"), encoding="utf-8") as f:
            self.assertNotIn("../#", f.read())


class SortAndHoursTest(unittest.TestCase):
    def setUp(self):
        import ux_home
        self.js = ux_home.HOME_JS

    def test_distance_buttons_are_on_the_page(self):
        self.assertIn("['btn-simple-view', 'btn-near-me', 'btn-drop-pin', 'btn-view-map'].forEach(id => move(uxEl(id), quick));", self.js)

    def test_filters_stay_open_and_hours_do_not_change_the_order(self):
        self.assertNotIn("uxSheet.addEventListener('click'", self.js)
        self.assertNotIn("uxByTime = true;", self.js)


class ShowMoreTest(unittest.TestCase):
    def test_opens_once_and_holds_the_scroll_position(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()
        self.assertNotIn("Show fewer", src)
        self.assertIn("window.scrollBy({ top: last.getBoundingClientRect().top - top, behavior: 'instant' });", src)


class EventPanelTest(unittest.TestCase):
    """A card opens its details in a panel; the ticket link leads it, and modified clicks go straight to the site."""
    SRC = open(os.path.join(os.path.dirname(__file__), "..", "ux_home.py"), encoding="utf-8").read()

    def test_ticket_link_comes_before_the_other_buttons(self):
        acts = self.SRC[self.SRC.index('<div class="ev-acts">'):]
        self.assertLess(acts.index('class="ev-go"'), acts.index('data-act="save"'))

    def test_new_tab_clicks_and_card_buttons_skip_the_panel(self):
        self.assertIn("e.metaKey || e.ctrlKey || e.shiftKey || e.altKey", self.SRC)
        self.assertIn("e.target.closest('a, button, input, label')", self.SRC)

    def test_back_button_closes_it(self):
        self.assertIn("window.addEventListener('popstate'", self.SRC)

    def test_cards_name_the_event_page_the_panel_reads(self):
        import event_pages
        ev = {"name": "Panel Test Trio", "date": _at(1, 20).isoformat(), "venue": "The Sinclair",
              "url": "https://x.example/e/1", "category": "music", "image": "https://x.example/a.jpg"}
        html = render_page([{"venue": "The Sinclair", "url": "https://x.example/", "error": None, "events": [ev]}])
        self.assertIn(f'data-e="{event_pages.event_slug(ev)}" data-pic="1"', html)

    def test_top_row_filters_get_no_tag_on_computers(self):
        self.assertIn("if (!wide && freeOnlyChk && freeOnlyChk.checked) add('Free'", self.SRC)
        self.assertNotIn("uxSaveArea(); });\n      }\n      if (activeSubarea", self.SRC)


if __name__ == "__main__":
    unittest.main()
