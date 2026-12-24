"""The home page list (clean_layout.py): on by default, and its rows keep everything the card had."""
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import clean_layout
import template
from scrapers import EASTERN

RESULTS = [{"venue": "The Burren", "url": "", "events": [
    {"name": "Late Set", "venue": "The Burren (Somerville, MA)", "date": (datetime.now(EASTERN) + timedelta(days=5)).replace(hour=21, minute=30, second=0, microsecond=0).isoformat(), "url": "https://example.com/late",
     "price": "$45.76–56.06", "category": "jazz", "description": "Two sets."}]}]


class CleanLayout(unittest.TestCase):
    def page(self, layout):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLEAN_LAYOUT": layout}), \
                mock.patch.object(template, "fetch_luckyseat_boston", return_value=[]), \
                mock.patch.object(template, "_load_community_events", return_value=[]):
            page = template.render_page(RESULTS, weather={"temp": 40}, out_dir=tmp)
            for name in os.listdir(os.path.join(tmp, "days")):
                with open(os.path.join(tmp, "days", name), encoding="utf-8") as f:
                    page += f.read()
        return page

    def test_the_home_page_uses_it(self):
        page = self.page("")
        self.assertIn('data-layout="ledger"', page)
        self.assertNotIn("cl-bar", self.page("off"))   # the page from before

    def test_same_start_goes_one_off_then_weekly_then_long_run(self):
        day = (datetime.now(EASTERN) + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
        shows = [("Alpha Musical", 20, range(6)), ("Bravo Showcase", 20, (0, 7, 14)), ("Zulu Solo Play", 20, (0,)),
                 ("Early Musical", 19, range(6)), ("Late Solo Play", 21, (0,))]
        results = [{"venue": "Feed", "url": "", "events": [
            {"name": n, "venue": f"{n} Theater (Boston, MA)", "category": "theater", "url": f"https://example.com/{i}/{d}",
             "date": (day.replace(hour=h) + timedelta(days=d)).isoformat()}
            for i, (n, h, days) in enumerate(shows) for d in days]}]
        with mock.patch.dict(globals(), {"RESULTS": results}):
            page = self.page("")
        rows = re.findall(r'<li class="event.*?</li>', page, re.S)
        first = {}
        for r in rows:
            name = next((n for n, _, _ in shows if n in r), None)
            if name and name not in first:
                first[name] = 'data-run="1"' in r
        self.assertEqual(list(first), ["Early Musical", "Zulu Solo Play", "Bravo Showcase", "Alpha Musical", "Late Solo Play"])
        self.assertEqual({n for n, run in first.items() if run}, {"Early Musical", "Alpha Musical"})

    def test_near_me_and_drop_pin_are_on_the_page(self):
        """They are among the most used buttons, so they never sit inside a menu."""
        bar = clean_layout.bar_html()
        self.assertLess(bar.index('class="cl-near"'), bar.index('id="cl-menus"'))
        self.assertEqual(bar.count('class="cl-near"'), 1)

    def test_everything_shares_one_page_width(self):
        """The bar, the list and the site name start on the same edge, on big screens too."""
        self.assertIn("--page-w:", clean_layout.CSS)
        for part in (".layout {", ".cl-in {", ".banner-inner {"):
            rule = clean_layout.CSS.split(part, 1)[1].split("}", 1)[0]
            self.assertIn("var(--page-w)", rule, part)

    def test_our_picks_open_their_hour_and_long_runs_stay_put(self):
        day = (datetime.now(EASTERN) + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
        shows = [("Alpha Play", 19, 0, (0,)), ("Bravo Picked", 19, 30, (0,)), ("Charlie Play", 20, 0, (0,)),
                 ("Delta Picked Musical", 20, 15, range(6)), ("Echo Kept Musical", 21, 15, range(6)), ("Foxtrot Play", 21, 0, (0,))]
        results = [{"venue": "Feed", "url": "", "events": [
            {"name": n, "venue": f"{n} Theater (Boston, MA)", "category": "theater", "url": f"https://example.com/{i}/{d}",
             "date": (day.replace(hour=h, minute=m) + timedelta(days=d)).isoformat()}
            for i, (n, h, m, days) in enumerate(shows) for d in days]}]
        picks = [{"match": {"name_contains": "picked"}, "note": "Worth a trip."},
                 {"match": {"name_contains": "echo kept"}, "note": "Odd and lovely.", "feature_run": True}]
        with mock.patch.dict(globals(), {"RESULTS": results}), mock.patch.object(template, "_load_highlights", return_value=picks):
            page = self.page("")
        first = {}
        for r in re.findall(r'<li class="event.*?</li>', page, re.S):
            name = next((n for n, *_ in shows if n in r), None)
            if name:
                first.setdefault(name, r)
        self.assertEqual(list(first), ["Bravo Picked", "Alpha Play", "Charlie Play", "Delta Picked Musical", "Echo Kept Musical", "Foxtrot Play"])
        self.assertEqual([n for n, r in first.items() if 'data-feature="1"' in r], ["Bravo Picked", "Echo Kept Musical"])
        self.assertIn("Our pick</span>", first["Delta Picked Musical"])
        self.assertIn('data-highlight="true"', first["Delta Picked Musical"])   # gold, like every pick
        self.assertIn(".event[data-highlight] { background", clean_layout.CSS.replace(".event[data-highlight], .event[data-highlight]:hover {", ".event[data-highlight] {"))
        self.assertLess(first["Bravo Picked"].index("Worth a trip."), first["Bravo Picked"].index('class="row-more"'))   # in the row, not only the panel

    def test_italics_in_a_note(self):
        self.assertEqual(clean_layout.note_text("A parody of *The Nutcracker* & 2 * 3 * 4 <b>"), "A parody of <em>The Nutcracker</em> &amp; 2 * 3 * 4 &lt;b&gt;")

    def test_row_is_short_and_the_rest_is_kept(self):
        page = self.page("ledger")
        self.assertIn('data-layout="ledger"', page)
        row = page[page.index('<li class="event'):]
        row = row[:row.index("</li>")]
        self.assertIn('<div class="when">9:30<i> PM</i></div>', row)
        self.assertIn(">The Burren</a>", row)
        self.assertIn("$45.76+", row)
        shown, kept = row.split('<div class="row-more"')
        self.assertNotIn("56.06", shown)
        self.assertIn("$45.76–56.06", kept)
        self.assertIn("Two sets.", row)

    def test_prices(self):
        for text, kind, want in (("$22.00", None, "$22"), ("$17.85 - $33.85", None, "$17.85+"), ("Free / 1-drink min", "catch", "Free*"), ("Dance lesson", None, "")):
            self.assertEqual(clean_layout.short_price(text, kind), want)

    def test_times_show_the_start_and_keep_the_end(self):
        for text, want in (("9:30 PM", "9:30<i> PM</i>"),
                           ("8:00–10:30 PM", '8:00<i> PM</i><span class="when-tail">–10:30 PM</span>'),
                           ("11:00 AM–5:00 PM · Final day", '11:00<i> AM</i><span class="when-tail">–5:00 PM · Final day</span>'),
                           ("Time TBA", "Time TBA")):
            self.assertEqual(clean_layout.when_html(text), want)


class TitleTest(unittest.TestCase):
    def test_the_site_title_keeps_the_home_pages_font(self):
        """The trial layouts put it in Barlow Condensed; the original font was preferred (December 2026)."""
        self.assertNotIn(".banner-title {", clean_layout.CSS)


if __name__ == "__main__":
    unittest.main()
