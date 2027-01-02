"""/new-years-eve/ (new_years.py): what gets on the page, where it goes, and what each day of the season shows."""
import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import guide_hubs  # noqa: E402
import new_years as N  # noqa: E402

TZ = ZoneInfo("America/New_York")
CITY = "boston"
AREA = N.CITIES[CITY]["areas"][0][0]
EVE = date(2026, 12, 31)


def ev(name, hour=21, category="community", venue="The Room", day=EVE, minute=0, **kw):
    return {"name": name, "category": category, "venue": venue, "url": "https://example.com/" + str(abs(hash(name + str(hour)))), "_rank": 50,
            "_time": datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ), **kw}


def build(events, today=date(2026, 12, 26), picks=()):
    days = {}
    for e in events:
        days.setdefault(e["_time"].date(), []).append(e)
    note = lambda e: next(({"note": n, "start_date": d, "expires": d} for t, n, d in picks if t in e["name"].lower()), None)
    return N.build(sorted(days.items()), CITY, today, highlight_of=note, is_free=lambda e: e.get("price") == "Free",
                   area_of=lambda e: AREA, sold_out=lambda e: bool(e.get("sold_out")))


def names(rows):
    return [r["e"]["name"] for r in rows]


class Dates(unittest.TestCase):
    def test_january_first_still_means_the_night_before(self):
        self.assertEqual(N.eve_for(date(2027, 1, 1)), EVE)
        self.assertEqual(N.eve_for(date(2027, 1, 2)), date(2027, 12, 31))

    def test_season(self):
        self.assertEqual([N.in_season(d) for d in (date(2026, 12, 9), date(2026, 12, 10), EVE, date(2027, 1, 1), date(2027, 1, 2))],
                         [False, True, True, True, False])


class Belongs(unittest.TestCase):
    def test_kept(self):
        for e in (ev("NYE at the Room"), ev("New Year\u2019s Eve Dinner", 17, "food"), ev("Noon Year's Eve", 11, "family"), ev("Some Band", 20, "music"),
                  ev("NYE After Party", 1, "clubbing", day=date(2027, 1, 1))):
            self.assertTrue(N.belongs(e, EVE), e["name"])

    def test_left_out(self):
        for e in (ev("Morning Yoga", 9, "fitness"), ev("Closed for New Year's Eve"), ev("Avengers", 19, "film", film_only=True), ev("Salsa 101", 19, "dance class"),
                  ev("New Year's Day Hike", 10, "outdoors", day=date(2027, 1, 1)), ev("Winter 2027 Apprenticeship", 0, "art"), ev("Some Band", 14, "music")):
            self.assertFalse(N.belongs(e, EVE), e["name"])

    def test_sold_out_is_left_out(self):
        self.assertEqual(build([ev("NYE Gala", sold_out=True)])["total"], 0)


class Sections(unittest.TestCase):
    def test_each_kind(self):
        for want, e in (("public", ev("New Year's Eve Fireworks in the Park", 22)), ("dinner", ev("New Year's Eve Fireworks Cruise", 20, "cruises")),
                        ("games", ev("Fireworks: a Paint Night", 15, "art", "Muse Paintbar")), ("bars", ev("New Year's Eve Bar Crawl", 18, "music")),
                        ("quiet", ev("NYE at The Maze: An Alcohol-Free Celebration", 20, "family")), ("kids", ev("Noon Year's Eve", 11, "family")),
                        ("shows", ev("New Year's Eve Comedy at the Mass Arts Center", 17, "comedy")), ("shows", ev("Stop Making Sense", 18, "film")),
                        ("dance", ev("NYE 2027", 22, "clubbing")), ("kids", ev("NYE Dance Party", 11, "clubbing", "Staten Island Children's Museum")),
                        ("bars", ev("Polish New Year's Eve Celebration", 20, "family")), ("bars", ev("90s NYE Party", 20, "sports", "Time Out Market")), ("bars", ev("New Year's Eve at the Tavern", 21))):
            self.assertEqual(N.section_of(e), want, e["name"])


class Rows(unittest.TestCase):
    def test_two_sets_are_one_row(self):
        rows = N.merge([ev("In Bed by 1:00", 19, "comedy"), ev("In Bed by 1:00", 21, "comedy")])
        self.assertEqual((len(rows), N._times(rows[0])), (1, "7 PM & 9 PM"))

    def test_a_date_with_no_time_is_not_midnight(self):
        self.assertEqual(N.clock(datetime(2026, 12, 31, 0, 0)), "Time TBA")
        self.assertEqual(N.clock(datetime(2027, 1, 1, 0, 0)), "Midnight")

    def test_prices(self):
        for price, want in (("$70.84 - $3286.41", "$70.84+"), ("$105", "$105"), ("Free", "Free"), (None, "")):
            e = ev("x", price=price)
            self.assertEqual(N.price_text(e, N.low_price(e, lambda e: e["price"] == "Free")), want)

    def test_picks_lead_and_an_everyday_pick_does_not(self):
        data = build([ev("NYE Ball"), ev("Light Game Night", 19, "gaming"), ev("Big NYE Show", 20, "music")] + [ev(f"NYE number {i}", venue=f"Bar {i}") for i in range(N.MIN_LISTINGS)],
                     picks=(("big nye", "Go for *the band*.", "2026-12-31"), ("light game", "Weekly games.", "2026-12-24")))
        self.assertEqual(names(data["picks"]), ["Big NYE Show"])
        self.assertIn("Go for <i>the band</i>.", N.body_html(data))

    def test_browse_list_has_everything_once_and_opens_mixed(self):
        data = build([ev(f"NYE number {i}", venue=f"Bar {i}") for i in range(40)] + [ev("Noon Year's Eve", 11, "family")])
        html = N.body_html(data)
        listed = html.split('id="ny-list">')[1].split("</ul>")[0]
        self.assertEqual(listed.count('class="ny-c"'), data["total"])
        self.assertEqual(listed.count(" hidden>"), data["total"] - N.SHOWN)
        self.assertIn("Noon Year&#x27;s Eve", listed.split("</li>")[0] + listed.split("</li>")[1])   # one of each kind first

    def test_cards_carry_what_the_filters_use(self):
        html = N.body_html(build([ev("NYE at 1 AM", 1, "clubbing", day=date(2027, 1, 1), price="$20", lat=40.7, lng=-73.9)] + [ev(f"NYE number {i}", venue=f"Bar {i}") for i in range(20)]))
        card = next(c for c in html.split("<li ") if "NYE at 1 AM" in c)
        self.assertIn('data-m="1500"', card)   # minutes from the start of Dec 31
        self.assertIn('data-p="20"', card)
        self.assertIn('data-ll="40.70000,-73.90000"', card)

    def test_both_bars_carry_the_link_in_season(self):
        import guide_hubs, seo, template
        from unittest import mock
        for on in (True, False):
            with mock.patch.object(guide_hubs, "_new_years_on", return_value=on):
                for nav in (seo._hub_nav("feed"), seo._hub_nav("venues"), template._main_hub_nav("music")):
                    self.assertEqual("nav-nye" in nav, on)

    def test_email_box_follows_the_listings(self):
        html = N.body_html(build([ev(f"NYE number {i}", venue=f"Bar {i}") for i in range(20)]), "<b>SIGNUP</b>")
        self.assertEqual(html.count("SIGNUP"), 1)
        self.assertLess(html.index('id="ny-list"'), html.index("SIGNUP"))
        self.assertLess(html.index("SIGNUP"), html.index('id="getting-around"'))

    def test_stand_in_pictures_are_not_used(self):
        for url in ("https://x.org/logoblue.png", "https://x.org/og-default.jpg", "https://x.org/a.svg", "javascript:alert(1)", ""):
            self.assertEqual(N._picture({"image": url}), "", url)
        self.assertEqual(N._picture({"image": "https://x.org/a.jpg"}), "https://x.org/a.jpg")

    def test_countdown_ends_at_midnight_in_the_city(self):
        self.assertIn(f'data-midnight="{int(datetime(2027, 1, 1, tzinfo=TZ).timestamp())}"', N._countdown_html(EVE))

    def test_page_escapes_titles_and_drops_bad_links(self):
        html = N.body_html({**build([ev("<b>NYE</b>", url="javascript:alert(1)")] + [ev(f"NYE number {i}", venue=f"Bar {i}") for i in range(20)])})
        self.assertNotIn("<b>NYE</b>", html.replace("<b><b>", ""))
        self.assertNotIn("javascript:", html)


class MustHaves(unittest.TestCase):
    def test_one_event_listed_twice_is_one_pick(self):
        if CITY == "nyc":
            two = [ev("New Year\u2019s Eve Celebration in Prospect Park", 22, "outdoors", v) for v in ("Grand Army Plaza", "Prospect Park")]
        else:
            two = [ev("First Night Boston 2027", 10, "other", "Boston City Hall Plaza"), ev("First Night Boston", 12, "other", "Copley Square")]
        data = build(two)
        self.assertEqual((len(data["picks"]), len(data["sections"]["public"])), (1, 1))


class Seasons(unittest.TestCase):
    def test_off_season_page_is_kept_out_of_search(self):
        data = build([], today=date(2027, 6, 1))
        self.assertTrue(N.thin(data))
        self.assertIn("from November", N.body_html(data))
        self.assertNotIn("Checked December", N.body_html(data))   # 2026's trains aren't next year's

    def test_january_first_leads_with_the_day(self):
        data = build([ev("New Year's Day Plunge", 13, day=date(2027, 1, 1))], today=date(2027, 1, 1))
        self.assertFalse(N.thin(data))
        self.assertIn("New Year's Day 2027", N.body_html(data))
        self.assertIn("New Year&#x27;s Day Plunge", N.body_html(data))

    def test_menu_link_only_in_season(self):
        self.assertIn('href="../new-years-eve/"', guide_hubs.new_years_link_html(today=date(2026, 12, 26)))
        self.assertEqual(guide_hubs.new_years_link_html(today=date(2027, 1, 2)), "")

    def test_top_bar_and_more_menu_follow_the_season(self):
        import template
        for on in (True, False):
            with mock.patch("guide_hubs._new_years_on", return_value=on):
                bar, more = template._main_hub_nav("music").split('class="hub-more-btn"', 1)
            self.assertEqual("nav-nye" in bar, on)
            self.assertEqual("new-years-eve/" in more, on)


class OutOfSeason(unittest.TestCase):
    def test_sends_visitors_home_and_stays_out_of_search(self):
        html = N.away_html("https://site.test/")
        self.assertIn('content="0; url=../"', html)
        self.assertIn('content="noindex, follow"', html)
        self.assertIn('<link rel="canonical" href="https://site.test/">', html)

    def test_written_only_in_season(self):
        import tempfile
        import new_years_page
        for day, up in ((date(2026, 12, 26), True), (date(2027, 1, 1), True), (date(2027, 1, 2), False), (date(2027, 12, 9), False), (date(2027, 12, 10), True)):
            with tempfile.TemporaryDirectory() as d:
                in_sitemap = new_years_page.write(d, "https://site.test", (), day)
                with open(os.path.join(d, "new-years-eve", "index.html"), encoding="utf-8") as f:
                    html = f.read()
            self.assertEqual("ny-main" in html, up, day)
            self.assertEqual('http-equiv="refresh"' in html, not up, day)
            self.assertFalse(in_sitemap and not up, day)


if __name__ == "__main__":
    unittest.main()
