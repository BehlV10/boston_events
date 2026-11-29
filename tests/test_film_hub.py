"""/film/: showtimes grouped by day, film and cinema; special-screenings carousel; AMC and Gracenote sources."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import film_hub
import scrapers
import template
from scrapers import EASTERN


def _ev(name, venue, when, **kw):
    return dict({"name": name, "venue": venue, "date": when.astimezone(timezone.utc).isoformat(), "_time": when,
                 "url": "https://example.com/" + name.replace(" ", "-"), "category": "film"}, **kw)


class Showtimes(unittest.TestCase):
    def setUp(self):
        self.day = datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=1)

    def test_times_come_from_the_showtimes_line(self):
        e = _ev("Wicked", "Coolidge Corner Theatre", self.day, film_only=True,
                description=f"Showtimes on {self.day.strftime('%b %-d')}: 12:30pm, 3:15pm, 9:00pm")
        self.assertEqual([t.strftime("%H:%M") for t in film_hub._times(e)], ["12:30", "15:15", "21:00"])

    def test_one_film_at_two_cinemas_is_one_card(self):
        evs = [_ev("Wicked", "Coolidge Corner Theatre", self.day, film_only=True),
               _ev("WICKED (35mm)", "Brattle Theatre", self.day)]
        days = film_hub.group_showings(evs, lambda e: "boston")
        films = days[self.day.date()]
        self.assertEqual(len(films), 1)
        f = next(iter(films.values()))
        self.assertEqual(set(f["theaters"]), {"Coolidge Corner Theatre", "Brattle Theatre"})
        self.assertTrue(f["special"])
        self.assertIn("35mm", f["tags"])

    def test_schedule_text_is_not_used_as_a_description(self):
        e = _ev("Wicked", "Alamo Drafthouse Seaport", self.day, film_only=True, description="Also Sat, Nov 28 · Sun, Nov 29")
        f = next(iter(film_hub.group_showings([e])[self.day.date()].values()))
        self.assertEqual(f["desc"], "")


class Carousel(unittest.TestCase):
    def test_a_film_borrows_its_picture_from_another_cinema(self):
        day = datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=1)
        evs = [_ev("Wicked", "AMC Boston Common 19", day, film_only=True),
               _ev("Wicked", "Alamo Drafthouse Seaport", day + timedelta(days=1), film_only=True, image="https://img/w.jpg"),
               _ev("Obscure", "AMC Boston Common 19", day, film_only=True)]
        _hero, _filters, body = film_hub.render_body(evs, today=day.date())
        self.assertIn('src="https://img/w.jpg"', body.split('data-day="')[1])   # the AMC day, too
        self.assertIn("film-poster-ph", body)                                    # no picture anywhere

    def test_day_list_runs_from_most_showings_to_least(self):
        day = datetime.now(EASTERN).replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(days=1)
        many = [day + timedelta(hours=h) for h in (-6, -4, -2, 0)]
        evs = [_ev("Q&A Night", "Brattle Theatre", day),
               _ev("Wicked", "AMC Boston Common 19", day, film_only=True,
                   showtimes=[t.astimezone(timezone.utc).isoformat() for t in many])]
        _hero, _filters, body = film_hub.render_body(evs, today=day.date())
        self.assertLess(body.index("Wicked"), body.index("Q&amp;A Night"))

    def test_specials_at_cinemas_only_one_card_per_film(self):
        today = datetime.now(EASTERN).date()
        t = datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=2)
        evs = [_ev("Vertigo (35mm)", "Brattle Theatre", t), _ev("Vertigo", "Brattle Theatre", t + timedelta(days=1)),
               _ev("Regular Run", "Coolidge Corner Theatre", t, film_only=True),
               _ev("Hold for staff program", "Brookline Public Library", t),
               _ev("Shorts Night with filmmaker Q&A", "Aeronaut Brewing", t)]
        feats = film_hub.featured_screenings(evs, today)
        titles = [f["title"] for f in feats]
        self.assertEqual(len([x for x in titles if "Vertigo" in x]), 1)
        self.assertNotIn("Regular Run", titles)
        self.assertNotIn("Hold for staff program", titles)
        self.assertIn("Shorts Night with filmmaker Q&A", titles)

    def test_page_renders_with_carousel_and_day_tabs(self):
        t = datetime.now(EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=1)
        html = template.render_hub_page("film", [_ev("Vertigo (35mm)", "Brattle Theatre", t)], site_url="https://example.com")
        self.assertIn('class="fh-carousel"', html)
        self.assertIn('class="film-day-tab', html)
        self.assertIn('<a href="../film/" class="active" aria-current="page">Film</a>', html)


class ChainSources(unittest.TestCase):
    def _resp(self, payload, status=200):
        r = mock.Mock(status_code=status)
        r.json.return_value = payload
        r.raise_for_status.return_value = None
        return r

    def test_sources_are_off_without_keys(self):
        names = {v["name"]: v for v in scrapers._ALL_VENUES}
        self.assertEqual(names["AMC Boston (API)"]["requires_env"], "AMC_VENDOR_KEY")
        self.assertEqual(names["Cinema showtimes (Gracenote)"]["requires_env"], "GRACENOTE_API_KEY")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(scrapers.scrape_amc_theatres("https://api.amctheatres.com/v2", "ua"), [])
            self.assertEqual(scrapers.scrape_gracenote_showtimes("https://data.tmsapi.com/v1.1/movies/showings", "ua"), [])

    def test_gracenote_folds_per_film_cinema_and_day_and_skips_own_calendars(self):
        d = datetime.now(EASTERN).date() + timedelta(days=1)
        payload = [{"title": "Wicked: For Good", "showtimes": [
            {"theatre": {"name": "Regal Fenway & RPX"}, "dateTime": f"{d}T13:00", "ticketURI": "https://t/1"},
            {"theatre": {"name": "Regal Fenway & RPX"}, "dateTime": f"{d}T19:30", "ticketURI": "https://t/2"},
            {"theatre": {"name": "Coolidge Corner Theatre"}, "dateTime": f"{d}T19:30"},
        ]}, {"title": "Star Wars Fan Event", "showtimes": [
            {"theatre": {"name": "Showcase SuperLux"}, "dateTime": f"{d}T20:00"}]}]
        with mock.patch.dict(os.environ, {"GRACENOTE_API_KEY": "k"}, clear=True), \
                mock.patch.object(scrapers.requests, "get", return_value=self._resp(payload)) as get:
            evs = scrapers.scrape_gracenote_showtimes("https://data.tmsapi.com/v1.1/movies/showings", "ua")
        self.assertEqual(get.call_args.kwargs["params"]["zip"], "02116")
        regal = [e for e in evs if e["venue"].startswith("Regal")]
        self.assertEqual(len(regal), 1)
        self.assertTrue(regal[0]["film_only"])
        self.assertEqual(len(regal[0]["showtimes"]), 2)
        self.assertEqual(regal[0].get("address"), None)
        self.assertIn("1:00pm, 7:30pm", regal[0]["description"])
        self.assertFalse(any("Coolidge" in e["venue"] for e in evs))
        fan = [e for e in evs if "Fan Event" in e["name"]]
        self.assertEqual(len(fan), 1)
        self.assertNotIn("film_only", fan[0])

    def test_amc_reads_each_day(self):
        d = datetime.now(EASTERN).date() + timedelta(days=1)
        when = datetime(d.year, d.month, d.day, 23, 0, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

        def fake_get(url, **kw):
            self.assertEqual(kw["headers"]["X-AMC-Vendor-Key"], "k")
            if "/showtimes/" not in url:
                return self._resp({"id": 2023})
            if url.endswith(f"/showtimes/{d.month}-{d.day}-{d.year}"):
                return self._resp({"_embedded": {"showtimes": [
                    {"movieName": "Wicked: For Good", "showDateTimeUtc": when, "purchaseUrl": "https://amc/buy"}]}})
            return self._resp({}, status=404)

        with mock.patch.dict(os.environ, {"AMC_VENDOR_KEY": "k"}, clear=True), \
                mock.patch.object(scrapers.requests, "get", side_effect=fake_get):
            evs = scrapers.scrape_amc_theatres("https://api.amctheatres.com/v2", "ua")
        self.assertEqual({e["venue"] for e in evs}, {"AMC Boston Common 19", "AMC Assembly Row 12"})
        self.assertTrue(all(e["film_only"] and e["url"] == "https://amc/buy" for e in evs))


if __name__ == "__main__":
    unittest.main()


class ChainRowsSurviveDedupe(unittest.TestCase):
    """Chain rows share a cinema page URL across films and carry no coordinates, so the calendar's
    de-dup used to fold one film into another at the same cinema, and one cinema into another."""

    def test_each_film_at_each_cinema_kept(self):
        day = (datetime.now(EASTERN) + timedelta(days=2)).replace(hour=12, minute=0, second=0, microsecond=0)

        def row(name, venue, url, minutes=0):
            t = (day + timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat()
            return {"name": name, "venue": venue, "url": url, "date": t, "category": "film", "film_only": True}

        common = "https://www.amctheatres.com/movie-theatres/boston/amc-boston-common-19"
        assembly = "https://www.amctheatres.com/movie-theatres/boston/amc-assembly-row-12"
        venues = [{"venue": "Cinema showtimes (SerpApi)", "url": "https://serpapi.com/", "events": [
            row("The Hunger Games: Sunrise on the Reaping", "AMC Boston Common 19", common),
            row("Wicked: For Good", "AMC Boston Common 19", common, 5),
            row("The Hunger Games: Sunrise on the Reaping", "AMC Assembly Row 12", assembly, 15),
        ]}]
        dated, _, _ = template.group_by_date(venues)
        kept = sorted((e["venue"], e["name"]) for _, evs in dated for e in evs)
        self.assertEqual(kept, [("AMC Assembly Row 12", "The Hunger Games: Sunrise on the Reaping"),
                                ("AMC Boston Common 19", "The Hunger Games: Sunrise on the Reaping"),
                                ("AMC Boston Common 19", "Wicked: For Good")])


class FilmPageKeepsEveryDayAndCinema(unittest.TestCase):
    """The series collapse (title + first word of the venue) folded every AMC into one and kept
    only each film's first day; and today's row was dropped once its first showing had passed."""

    def _row(self, venue, day_offset, hours):
        base = (datetime.now(EASTERN) + timedelta(days=day_offset)).replace(minute=0, second=0, microsecond=0)
        times = [(base.replace(hour=h)).astimezone(timezone.utc).isoformat() for h in hours]
        return {"name": "Club Kid", "venue": venue, "url": f"https://example.com/{venue}", "date": times[0],
                "showtimes": times, "category": "film", "film_only": True}

    def test_every_amc_on_every_day(self):
        import server
        venues = [{"venue": "Cinema showtimes (SerpApi)", "url": "https://serpapi.com/", "events": [
            self._row(v, d, [13, 19]) for v in ("AMC Boston Common 19", "AMC Assembly Row 12") for d in (1, 2)]}]
        f = template.filter_events_for_hub(template.HUBS["film"], server._hub_events(venues))
        self.assertEqual(len(f), 4)

    def test_today_kept_while_a_showing_is_ahead(self):
        import server
        now = datetime.now(EASTERN)
        if now.hour < 3 or now.hour > 21:
            self.skipTest("needs a past and a future showing today")
        venues = [{"venue": "Somerville Theatre", "url": "https://example.com/", "events": [
            self._row("Somerville Theatre", 0, [now.hour - 3, now.hour + 2])]}]
        self.assertEqual(len(server._hub_events(venues)), 1)
