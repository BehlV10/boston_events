import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

_spec = importlib.util.spec_from_file_location("export_api", os.path.join(os.path.dirname(__file__), "..", "export_api.py"))
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)
ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=ET)


def ev(name, date, venue="Caveat", price=None, **kw):
    return {"name": name, "date": date, "venue": venue, "url": f"https://x/{name}", "price": price, "category": "comedy",
            "_source_venue": "Caveat (own calendar)", **kw}


class ExportApiTest(unittest.TestCase):
    def test_description_is_one_short_plain_line(self):
        at = "2026-11-28T23:00:00+00:00"
        long = "Jazz &amp; <b>blues</b>\n with " + "friends " * 60
        events = [ev("A", at, description=long), ev("B", at), ev("C", at, description="\\*GET TICKETS AT - (https://x.org/e/1?a=b) Chess night"),
                  ev("D", at, description="<p> </p>")]
        _index, days = A.build_api(events, "boston", "https://x", now=NOW)
        a, b, c, d = days["2026-11-28"]["events"]
        self.assertTrue(a["description"].startswith("Jazz & blues with friends"))
        self.assertTrue(a["description"].endswith("friends…"))   # cut at a word
        self.assertLessEqual(len(a["description"]), 240)
        self.assertNotIn("description", b)
        self.assertEqual(c["description"], "GET TICKETS AT - Chess night")
        self.assertNotIn("description", d)

    def test_days_window_dedupe_and_fields(self):
        events = [
            ev("Show A", "2026-11-28T23:00:00+00:00", price="Free"),
            ev("Show A", "2026-11-28T23:00:00+00:00", price="Free"),  # same title/time/venue: once
            ev("Show B", "2026-11-29T02:30:00+00:00", price="$15", sold_out=True),
            ev("Too far", "2027-01-30T23:00:00+00:00"),
            ev("Long gone", "2026-11-27T23:00:00+00:00"),
            ev("Film", "2026-11-29T23:00:00+00:00", film_only=True),
            {"name": "No link", "date": "2026-11-29T23:00:00+00:00"},
        ]
        geo = lambda e: {"lat": 40.72043219, "lng": -73.98412, "neighborhood": "Lower East Side"}
        index, days = A.build_api(events, "nyc", "https://nycfunevents.com/", area_fn=lambda e, g: "manhattan", geo_fn=geo, now=NOW)
        self.assertEqual(sorted(days), ["2026-11-28"])  # Show B is 9:30 PM on the 28th Eastern
        recs = days["2026-11-28"]["events"]
        self.assertEqual([r["title"] for r in recs], ["Show A", "Show B"])
        a, b = recs
        self.assertTrue(a["free"])
        self.assertEqual(a["start"], "2026-11-28T18:00:00-05:00")
        self.assertEqual((a["lat"], a["lng"], a["area"], a["neighborhood"]), (40.72043, -73.98412, "manhattan", "Lower East Side"))
        self.assertTrue(b["sold_out"])
        self.assertNotIn("sold_out", a)
        self.assertEqual(len(a["id"]), 12)
        self.assertEqual(index["days"], [{"date": "2026-11-28", "count": 2, "url": "https://nycfunevents.com/api/v1/days/2026-11-28.json"}])
        self.assertEqual(index["areas"], {"manhattan": 2})
        self.assertEqual((index["first_day"], index["last_day"]), ("2026-11-28", "2026-12-18"))

    def test_helper_failures_do_not_drop_events(self):
        def boom(*a):
            raise RuntimeError("geocoder down")
        _, days = A.build_api([ev("Show", "2026-11-29T00:00:00+00:00")], "nyc", "https://x", area_fn=boom, geo_fn=boom, now=NOW)
        rec = days["2026-11-28"]["events"][0]
        self.assertNotIn("area", rec)
        self.assertNotIn("lat", rec)

    def test_write_api_replaces_old_day_files(self):
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "api", "v1", "days")
            os.makedirs(stale)
            open(os.path.join(stale, "2020-01-01.json"), "w").close()
            out = A.write_api(d, [ev("Show", "2026-11-29T00:00:00+00:00")], "nyc", "https://x", now=NOW)
            self.assertEqual(sorted(os.listdir(stale)), ["2026-11-28.json"])
            with open(os.path.join(d, "api", "v1", "index.json")) as f:
                self.assertEqual(json.load(f)["city"], "nyc")
            self.assertEqual(len(out), 2)

    def test_page_slug_links_the_event_page(self):
        e = ev("Show", "2026-11-29T00:00:00+00:00", _page_slug="show-caveat-abc123")
        self.assertEqual(A.event_record(e, "boston")["page_slug"], "show-caveat-abc123")
        self.assertNotIn("page_slug", A.event_record(ev("Show", "2026-11-29T00:00:00+00:00"), "boston"))

    def test_connector_refreshes_only_after_a_full_scrape(self):
        # Workers KV allows about 1,000 writes a day; a rebuild from the saved listings must not use 22 of them.
        path = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "scrape.yml")
        with open(path, encoding="utf-8") as f:
            step = f.read().split("- name: Refresh the AI event search data (Workers KV)", 1)[1].split("- name:", 1)[0]
        self.assertIn("publish_api_kv.py --city boston", step)
        self.assertIn("github.event_name != 'push'", step)
        self.assertIn("inputs.reuse_listings != true", step)


if __name__ == "__main__":
    unittest.main()
