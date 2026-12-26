"""Tests for the /film/ subpage, film_only filtering, and cinema scrapers."""
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

import scrapers
import template

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "generate_weekday_reddit_roundup", os.path.join(_ROOT, "scripts", "generate_weekday_reddit_roundup.py"))
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def _soup(html):
    return BeautifulSoup(html, "html.parser")


def _coolidge_day_html(films):
    """films: [(title, ["7:00pm", ...]), ...] -> a Coolidge /showtimes page."""
    cards = "".join(
        f'<div class="film-card"><h3 class="film-card__title"><a href="/films/{t.lower().replace(" ", "-")}">{t}</a></h3>'
        + "".join(f'<span class="showtime-ticket__time">{x}</span>' for x in times) + "</div>"
        for t, times in films)
    return f"<html><body>{cards}</body></html>"


def _wp_movie_html(showings):
    """showings: ["November 23, 2026 7:30 pm", ...] -> a WP-Theatre movie page."""
    blocks = "".join(f'<div class="wp_theatre_event">{x}</div>' for x in showings)
    return f"<html><body>{blocks}</body></html>"


def _fmt_day(d):
    return d.strftime("%B %-d, %Y")


class FilmSubpageTests(unittest.TestCase):
    def test_coolidge_movies_classify_as_film_not_theater(self):
        self.assertEqual(
            scrapers.infer_category("I Play Rocky", "Coolidge Corner Theatre", default="film"),
            "film",
        )
        self.assertEqual(
            scrapers.infer_category("Paper Tiger (2026)", "Coolidge Corner Theatre", default="film"),
            "film",
        )
        self.assertEqual(
            scrapers.infer_category("Story Time and Screening: The Polar Express", "Coolidge Corner Theatre", default="film"),
            "family",
        )

    def test_brattle_movies_classify_as_film(self):
        self.assertEqual(
            scrapers.infer_category("The Maltese Falcon", "Brattle Theatre", default="film"),
            "film",
        )

    def test_matches_niche_film_includes_recurring_and_special_screenings(self):
        coolidge_legacy = {
            "name": "I Play Rocky",
            "venue": "Coolidge Corner Theatre",
            "category": "theater",
            "description": "Showtimes on Nov 23: 12:15pm, 3:15pm, 6:15pm, 9:00pm",
        }
        mfa_film = {
            "name": "Boston Turkish Film Festival",
            "venue": "Museum of Fine Arts (MFA)",
            "category": "film",
        }
        brattle_rep = {
            "name": "Chopping Mall",
            "venue": "Brattle Theatre",
            "category": "film",
        }
        kids_movie = {
            "name": "Story Time and Screening: The Polar Express",
            "venue": "Coolidge Corner Theatre",
            "category": "family",
        }
        magic_show = {
            "name": "The BJ Hickman Magic Show",
            "venue": "Coolidge Corner Theatre",
            "category": "theater",
            "description": "Showtimes on Nov 22: 10:30am",
        }
        self.assertTrue(template._matches_niche("film", coolidge_legacy))
        self.assertTrue(template._matches_niche("film", mfa_film))
        self.assertTrue(template._matches_niche("film", brattle_rep))
        self.assertFalse(template._matches_niche("film", kids_movie))
        self.assertFalse(template._matches_niche("film", magic_show))

    def test_film_hub_keeps_daily_rows_and_collapses_series(self):
        hub = template.HUBS["film"]
        events = [
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
                "film_only": True,
                "description": "Showtimes on Nov 23: 6:15pm, 9:00pm",
                "_time": datetime(2026, 11, 23, 18, 15, tzinfo=template.EASTERN),
            },
            {
                "name": "I Play Rocky",
                "venue": "Coolidge Corner Theatre",
                "category": "film",
                "film_only": True,
                "description": "Showtimes on Nov 24: 6:15pm, 9:00pm",
                "_time": datetime(2026, 11, 24, 18, 15, tzinfo=template.EASTERN),
            },
            {
                "name": "Chopping Mall",
                "venue": "Brattle Theatre",
                "category": "film",
                "_time": datetime(2026, 11, 27, 13, 0, tzinfo=template.EASTERN),
            },
        ]
        events += [
            {"name": "Midnight Movie Club", "venue": "Brattle Theatre", "category": "film",
             "_time": datetime(2026, 11, 25, 23, 0, tzinfo=template.EASTERN)},
            {"name": "Midnight Movie Club", "venue": "Brattle Theatre", "category": "film",
             "_time": datetime(2026, 11, 26, 23, 0, tzinfo=template.EASTERN)},
        ]
        filtered = template.filter_events_for_hub(hub, events)
        # Daily showtime rows (film_only) stay one per day: /film/ lays them out on its day grid.
        self.assertEqual([e["name"] for e in filtered if e["name"] == "I Play Rocky"], ["I Play Rocky"] * 2)
        # A repeating special series still collapses to its next date.
        clubs = [e for e in filtered if e["name"] == "Midnight Movie Club"]
        self.assertEqual(len(clubs), 1)
        self.assertIn("Also Thu, Nov 26.", clubs[0]["description"])

    def test_film_only_excluded_from_main_page_and_other_hubs_but_included_on_film(self):
        tomorrow = (datetime.now(template.EASTERN) + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
        normal_movie = {
            "name": "Normal Multiplex Movie XYZ",
            "venue": "Alamo Drafthouse Seaport",
            "date": tomorrow.isoformat(),
            "_time": tomorrow,
            "category": "film",
            "film_only": True,
            "url": "https://drafthouse.com/boston/show/normal-xyz",
        }
        special_screening = {
            "name": "Pearl (Alamo Drafthouse x A24 Cinema Club)",
            "venue": "Alamo Drafthouse Seaport",
            "date": tomorrow.isoformat(),
            "_time": tomorrow,
            "category": "film",
            "url": "https://drafthouse.com/boston/show/pearl",
        }

        # /film/ includes both
        film_names = {e["name"] for e in template.filter_events_for_hub(template.HUBS["film"], [normal_movie, special_screening])}
        self.assertIn("Normal Multiplex Movie XYZ", film_names)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", film_names)

        # /boston/ excludes film_only
        boston_names = {e["name"] for e in template.filter_events_for_hub(template.HUBS["boston"], [normal_movie, special_screening])}
        self.assertNotIn("Normal Multiplex Movie XYZ", boston_names)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", boston_names)

        # Main page render_page excludes film_only
        html = template.render_page(
            [{"venue": "Alamo Drafthouse Seaport", "url": "https://drafthouse.com/boston", "events": [normal_movie, special_screening]}],
            weather={},
            luckyseat_shows=[],
        )
        self.assertNotIn("Normal Multiplex Movie XYZ", html)
        self.assertIn("Pearl (Alamo Drafthouse x A24 Cinema Club)", html)

    def test_scrape_alamo_drafthouse_marks_first_run_film_only_and_keeps_specials(self):
        tomorrow = (datetime.now(scrapers.EASTERN) + timedelta(days=1)).date()
        payload = {
            "data": {
                "presentations": [
                    {
                        "slug": "hunger-games",
                        "show": {"title": "The Hunger Games"},
                        "eventType": None,
                        "superTitle": None,
                        "presentationAttributeSlugs": ["first-run"],
                    },
                    {
                        "slug": "elf-party",
                        "show": {"title": "Elf"},
                        "eventType": {"title": "Movie Party"},
                        "superTitle": {"superTitle": "Movie Parties"},
                        "presentationAttributeSlugs": ["alamo-exclusive"],
                    },
                ],
                "sessions": [
                    {"presentationSlug": "hunger-games", "showTimeClt": f"{tomorrow.isoformat()}T15:30:00", "status": "ONSALE"},
                    {"presentationSlug": "hunger-games", "showTimeClt": f"{tomorrow.isoformat()}T19:00:00", "status": "ONSALE"},
                    {"presentationSlug": "elf-party", "showTimeClt": f"{tomorrow.isoformat()}T19:30:00", "status": "ONSALE"},
                ],
            }
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status.return_value = None
        with patch("scrapers.requests.get", return_value=mock_resp):
            evs = scrapers.scrape_alamo_drafthouse("https://drafthouse.com/s/mother/v2/schedule/market/boston", "UA")
        by_name = {e["name"]: e for e in evs}
        self.assertIn("The Hunger Games", by_name)
        self.assertTrue(by_name["The Hunger Games"].get("film_only"))
        self.assertIn("3:30pm, 7:00pm", by_name["The Hunger Games"]["description"])
        self.assertIn("Elf (Movie Party)", by_name)
        self.assertFalse(by_name["Elf (Movie Party)"].get("film_only"))


class CoolidgeRegularRunTests(unittest.TestCase):
    """A film's whole two-week run decides film_only, not how many times it shows on one day."""

    def _scrape(self, schedule):
        """schedule: {day offset: [(title, [times])]} over the 14 days scrape_coolidge reads."""
        today = datetime.now(scrapers.EASTERN).date()

        def fake_fetch(url, ua):
            d = datetime.strptime(url.split("date=")[1], "%Y-%m-%d").date()
            return _soup(_coolidge_day_html(schedule.get((d - today).days, [])))

        with patch("scrapers.fetch_soup", side_effect=fake_fetch):
            return scrapers.scrape_coolidge("https://coolidge.org/", "UA")

    def test_long_run_is_film_only_on_every_day_even_single_showing_days(self):
        # A first-run film plays every day, but only once on its last two days
        schedule = {i: [("Hamnet", ["1:00pm", "4:00pm", "7:00pm"] if i < 12 else ["7:00pm"])] for i in range(14)}
        evs = self._scrape(schedule)
        self.assertEqual(len(evs), 14)
        self.assertTrue(all(e.get("film_only") for e in evs))

    def test_repertory_screening_with_two_shows_in_a_day_stays_on_main_page(self):
        schedule = {
            **{i: [("Hamnet", ["7:00pm"])] for i in range(14)},
            3: [("Hamnet", ["7:00pm"]), ("Vertigo in 70mm", ["2:00pm", "7:30pm"])],
            4: [("Hamnet", ["7:00pm"]), ("Vertigo in 70mm", ["7:30pm"])],
        }
        evs = self._scrape(schedule)
        vertigo = [e for e in evs if e["name"] == "Vertigo in 70mm"]
        self.assertEqual(len(vertigo), 2)
        self.assertFalse(any(e.get("film_only") for e in vertigo))
        self.assertTrue(all(e.get("film_only") for e in evs if e["name"] == "Hamnet"))

    def test_late_shows_count_by_local_day_not_utc_date(self):
        # 9pm and 11pm Eastern fall on the next UTC date; three local days must stay three days
        # (not film_only), and four local days must become film_only.
        three = self._scrape({0: [("Midnight Movie", ["11:00pm"])], 1: [("Midnight Movie", ["5:00pm"])],
                              2: [("Midnight Movie", ["9:00pm"])]})
        self.assertFalse(any(e.get("film_only") for e in three))
        four = self._scrape({i: [("Holdover", ["9:30pm"])] for i in range(4)})
        self.assertTrue(all(e.get("film_only") for e in four))


class WpCinemaMoviesTests(unittest.TestCase):
    """_scrape_wp_cinema_movies: Capitol Theatre & Somerville Theatre /movies/ pages."""

    MOVIES_URL = "https://www.capitoltheatreusa.com/movies/"

    def _listing(self):
        return _soup("""
            <div class="wp_theatre_prod"><a href="/movie/wicked/"><span class="wp_theatre_prod_title">Wicked:  For Good</span></a></div>
            <div class="wp_theatre_prod"><a href="/movie/wicked/"><span class="wp_theatre_prod_title">Wicked: For Good</span></a></div>
            <div class="wp_theatre_prod"><a href="/movie/member/"><span class="wp_theatre_prod_title">Member Screening</span></a></div>
            <div class="wp_theatre_prod"><a href="/movie/bugonia/"><span class="wp_theatre_prod_title">Bugonia</span></a></div>
            <div class="wp_theatre_prod"><a href="/movie/broken/"><span class="wp_theatre_prod_title">Broken Page</span></a></div>
        """)

    def test_groups_showtimes_per_day_and_skips_dupes_member_screenings_and_out_of_window(self):
        today = datetime.now(scrapers.EASTERN).date()
        d1, d2 = today + timedelta(days=1), today + timedelta(days=2)
        pages = {
            "https://www.capitoltheatreusa.com/movie/wicked/": _wp_movie_html([
                f"{_fmt_day(d1)} | 1:15 pm", f"{_fmt_day(d1)} | 7:00 pm", f"{_fmt_day(d1)} | 7:00 pm",
                f"{_fmt_day(d2)} | 12:00 pm",
                f"{_fmt_day(today - timedelta(days=3))} | 7:00 pm",   # past
                f"{_fmt_day(today + timedelta(days=30))} | 7:00 pm",  # beyond the 14-day horizon
            ]),
            "https://www.capitoltheatreusa.com/movie/bugonia/": _wp_movie_html([
                f"{d1.strftime('%B %-d')} | 9:45 pm",  # no year: inferred
            ]),
        }
        fetched = []

        def fake_fetch(url, ua):
            fetched.append(url)
            if url == self.MOVIES_URL:
                return self._listing()
            if url.endswith("/broken/"):
                raise RuntimeError("HTTP 500")
            return _soup(pages[url])

        out = io.StringIO()
        with patch("scrapers.fetch_soup", side_effect=fake_fetch), redirect_stdout(out):
            evs = scrapers.scrape_capitol_theatre(self.MOVIES_URL, "UA")

        self.assertEqual(fetched.count("https://www.capitoltheatreusa.com/movie/wicked/"), 1)
        self.assertNotIn("https://www.capitoltheatreusa.com/movie/member/", fetched)
        self.assertIn("could not read https://www.capitoltheatreusa.com/movie/broken/", out.getvalue())

        self.assertEqual([(e["name"], e["description"]) for e in evs], [
            ("Wicked: For Good", f"Showtimes on {d1.strftime('%b %-d')}: 1:15pm, 7:00pm"),
            ("Wicked: For Good", f"Showtimes on {d2.strftime('%b %-d')}: 12:00pm"),
            ("Bugonia", f"Showtimes on {d1.strftime('%b %-d')}: 9:45pm"),
        ])
        self.assertTrue(all(e["film_only"] and e["category"] == "film" for e in evs))
        self.assertTrue(all(e["venue"] == "Capitol Theatre (Arlington)" for e in evs))
        # Listed at the first showing from 5pm on, else the day's last showing
        first = datetime.fromisoformat(evs[0]["date"]).astimezone(scrapers.EASTERN)
        second = datetime.fromisoformat(evs[1]["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((first.hour, first.minute), (19, 0))
        self.assertEqual((second.hour, second.minute), (12, 0))

    def test_somerville_keeps_calendar_events_and_warns_when_movies_page_fails(self):
        tomorrow = datetime.now(scrapers.EASTERN).date() + timedelta(days=1)
        calendar = _soup(f"""
            <div class="wp_theatre_event"><div class="wp_theatre_event_title">The Thing (35mm)</div>
              <div class="wp_theatre_event_startdate">{_fmt_day(tomorrow)}</div>
              <div class="wp_theatre_event_starttime">9:30 pm</div></div>""")

        def fake_fetch(url, ua):
            if url.endswith("/movies/"):
                raise RuntimeError("HTTP 503")
            return calendar

        out = io.StringIO()
        with patch("scrapers.fetch_soup", side_effect=fake_fetch), redirect_stdout(out):
            evs = scrapers.scrape_somerville_theatre("https://www.somervilletheatre.com/", "UA")
        self.assertEqual([e["name"] for e in evs], ["The Thing (35mm)"])
        self.assertFalse(evs[0].get("film_only"))
        self.assertIn("Somerville Theatre /movies/ failed: HTTP 503", out.getvalue())

    def test_somerville_live_shows_are_not_films(self):
        tm, box = "https://www.ticketmaster.com/event/01", "https://internet-ticketing.com/websales/sales/CSBSOM/book?perfcode=1"
        rows = [("Cornelius", tm, "music"), ("Global Arts Live Presents: JOHN SCOFIELD", tm, "music"),
                ("The Slutcracker", tm, "theater"), ("Love and Pigeons", tm, "theater"),
                ("Fusion Dance Collective presents Resonance", tm, "dance"),
                ("Boston Comedy Festival Contest Finals", tm, "comedy"),
                ("Eraserhead in 35mm", box, "film"), ("Pet Sematary", box, "film"),
                ("The Blues Brothers in 35mm", box, "film"),
                ("Warren Miller's Days Off", "https://events.humanitix.com/warren-miller", "film")]
        day = _fmt_day(datetime.now(scrapers.EASTERN).date() + timedelta(days=1))
        page = _soup("".join(f"""
            <div class="wp_theatre_event"><div class="wp_theatre_event_title"><a href="/production/x/">{name}</a></div>
              <div class="wp_theatre_event_startdate">{day}</div><div class="wp_theatre_event_starttime">8:00 pm</div>
              <a class="wp_theatre_event_tickets_url" href="{link}">Tickets</a></div>""" for name, link, _c in rows))
        with patch("scrapers.fetch_soup", side_effect=lambda u, ua: page), \
             patch("scrapers._scrape_wp_cinema_movies", return_value=[]):
            evs = scrapers.scrape_somerville_theatre("https://www.somervilletheatre.com/events/", "UA")
        source = next(v for v in scrapers.VENUES if v["name"] == "Somerville Theatre")
        evs = scrapers._normalize_and_filter_events(evs, source)
        self.assertEqual({e["name"]: e["category"] for e in evs}, {name: cat for name, _l, cat in rows})


class FilmOnlyKeptOutOfOtherOutputsTests(unittest.TestCase):
    def test_roundup_and_highlights_never_pick_film_only(self):
        def venues(film_only):
            film = {"name": "Mystery Film XYZ", "date": "2026-11-14T20:00:00-05:00", "venue": "The Sinclair",
                    "url": "https://example.com/film", "price": "$15"}
            if film_only:
                film["film_only"] = True
            return [{"venue": "The Sinclair", "events": [
                film,
                {"name": "Donny Benet", "date": "2026-11-14T21:00:00-05:00", "venue": "The Sinclair",
                 "url": "https://example.com/donny", "price": "$40"},
            ]}]

        def post(vs):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "events.json"), "w") as f:
                    json.dump({"venues": vs}, f)
                with patch.object(R, "ROOT", d):
                    return R.build_roundup("weekend", "2026-11-13", city="cambridge")[1]

        self.assertIn("Mystery Film XYZ", post(venues(film_only=False)))  # control: pickable when not flagged
        flagged = post(venues(film_only=True))
        self.assertNotIn("Mystery Film XYZ", flagged)
        self.assertIn("Donny Benet", flagged)

    def test_rss_and_ics_feeds_exclude_film_only(self):
        import export_feeds
        import highlights_page
        import guide_pages
        import server

        tomorrow = (datetime.now(template.EASTERN) + timedelta(days=1)).replace(hour=19, minute=0, second=0, microsecond=0)
        normal_movie = {"name": "Normal Movie", "date": tomorrow.isoformat(), "film_only": True, "category": "film"}
        special = {"name": "Special Screening", "date": tomorrow.isoformat(), "category": "film"}
        payload = {"venues": [{"venue": "Alamo Drafthouse Seaport", "url": "https://drafthouse.com/boston",
                               "events": [normal_movie, special]}], "weather": {}, "luckyseat": [{}]}

        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "events.json")
            with open(src, "w") as f:
                json.dump(payload, f)
            with patch.object(server, "render_page", return_value=""), \
                    patch.object(server, "HUBS", {}), \
                    patch.object(server, "write_sitemap"), \
                    patch("event_pages._live_urls", return_value=None), \
                    patch.object(server, "generate_all_og_cards"), \
                    patch.object(highlights_page, "write_highlights_page"), \
                    patch.object(guide_pages, "write_guide_pages"), \
                    patch("importlib.util.spec_from_file_location", side_effect=RuntimeError("skip roundup")), \
                    patch.object(export_feeds, "export_rss_feed") as rss, \
                    patch.object(export_feeds, "export_ics_calendar") as ics, \
                    redirect_stdout(io.StringIO()):
                server.export_html(os.path.join(d, "index.html"), source_json=src)

        for mock in (rss, ics):
            self.assertEqual([e["name"] for e in mock.call_args[0][0]], ["Special Screening"])


if __name__ == "__main__":
    unittest.main()
