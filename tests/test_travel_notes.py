"""'Before you go' box: rain warnings and weekend T work, read from the scrape's saved notes."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import template  # noqa: E402
import travel_notes as T  # noqa: E402

E = T.EASTERN


def _alert(effect, header, start, end, routes):
    return {"type": "alert", "attributes": {
        "effect": effect, "header": header,
        "active_period": [{"start": start.isoformat() if start else None, "end": end.isoformat() if end else None}],
        "informed_entity": [{"route": r, "route_type": 0 if r.startswith("Green") else 1} for r in routes]}}


class Window(unittest.TestCase):
    def test_weekend_window(self):
        for today, friday in ((date(2026, 12, 7), date(2026, 12, 11)), (date(2026, 12, 11), date(2026, 12, 11)),
                              (date(2026, 12, 12), date(2026, 12, 11)), (date(2026, 12, 13), date(2026, 12, 11))):
            start, end = T.weekend_window(today)
            self.assertEqual((start.date(), start.hour), (friday, 21))
            self.assertEqual((end.date(), end.hour), (date(2026, 12, 14), 5))
            self.assertEqual(T.weekend_dates(today), {friday, date(2026, 12, 12), date(2026, 12, 13)})


class Subway(unittest.TestCase):
    def test_keeps_major_weekend_work_only(self):
        sat = datetime(2026, 12, 12, 3, tzinfo=E)
        tue = datetime(2026, 12, 15, 3, tzinfo=E)
        fri_noon = datetime(2026, 12, 11, 12, tzinfo=E)
        feed = {"data": [
            _alert("SUSPENSION", "Blue Line: No trains between Orient Heights & Bowdoin", sat, tue, ["Blue"]),
            _alert("SUSPENSION", "Blue Line: No trains between Orient Heights & Bowdoin", sat, tue, ["Blue"]),
            _alert("STATION_CLOSURE", "Green Line E Branch: Symphony station is closed", datetime(2026, 6, 6, tzinfo=E), None, ["Green-E"]),
            _alert("SHUTTLE", "Red Line: Shuttle buses replace trains between JFK/UMass & Braintree", sat, sat.replace(hour=23), ["Red"]),
            _alert("STATION_ISSUE", "Jackson Square stairway closed", sat, None, ["Orange"]),
            _alert("NOTICE", "Premium parking at Oak Grove", None, None, ["Orange"]),
            _alert("SUSPENSION", "Orange Line: weeknight suspension", tue, tue.replace(hour=23), ["Orange"]),
            _alert("SHUTTLE", "Mattapan: Friday-day shuttle", datetime(2026, 12, 11, 5, tzinfo=E), fri_noon, ["Mattapan"]),
        ]}
        start, end = T.weekend_window(date(2026, 12, 9))
        got = T.subway_changes(feed, start, end)
        self.assertEqual([c["text"] for c in got], [
            "Red Line: Shuttle buses replace trains between JFK/UMass & Braintree",
            "Blue Line: No trains between Orient Heights & Bowdoin",
            "Green Line E Branch: Symphony station is closed"])
        self.assertEqual(got[2]["names"], ["Green E"])

    def test_caps_at_ten(self):
        sat = datetime(2026, 12, 12, 9, tzinfo=E)
        feed = {"data": [_alert("SHUTTLE", f"Shuttle {i}", sat, None, ["Red"]) for i in range(15)]}
        self.assertEqual(len(T.subway_changes(feed, *T.weekend_window(date(2026, 12, 9)))), 10)


class Box(unittest.TestCase):
    NOTES = {"rain": {"2026-12-11": 10, "2026-12-12": 80, "2026-12-13": 60},
             "subway": {"weekend_of": "2026-12-11", "changes": [
                 {"routes": ["Blue"], "names": ["Blue"], "type": "SUSPENSION",
                  "text": "Blue Line: Dec 12–20, No trains between Orient Heights & Bowdoin"}]}}

    def test_weekend_box(self):
        today = date(2026, 12, 9)
        out = T.box_html(self.NOTES, T.weekend_dates(today), subway=True, today=today,
                         now=datetime(2026, 12, 9, 9, tzinfo=E))
        self.assertIn("Saturday: 80% chance of rain", out)
        self.assertIn("Sunday: 60% chance of rain", out)
        self.assertNotIn("Friday", out)
        self.assertIn('style="background:#003da5">Blue</span>Dec 12–20, No trains between Orient Heights &amp; Bowdoin', out)
        self.assertIn('href="https://www.mbta.com/alerts"', out)

    def test_evening_skips_today(self):
        notes = {"rain": {"2026-12-12": 90, "2026-12-13": 90}}
        sat = date(2026, 12, 12)
        days = T.weekend_dates(sat)
        morning = T.box_html(notes, days, today=sat, now=datetime(2026, 12, 12, 9, tzinfo=E))
        evening = T.box_html(notes, days, today=sat, now=datetime(2026, 12, 12, 19, tzinfo=E))
        self.assertIn("Today: 90%", morning)
        self.assertNotIn("Today", evening)
        self.assertIn("Tomorrow: 90%", evening)

    def test_nothing_to_say(self):
        today = date(2026, 12, 9)
        self.assertEqual(T.box_html(None, {today}, today=today), "")
        dry = {"rain": {"2026-12-12": 20}, "subway": self.NOTES["subway"]}
        self.assertEqual(T.box_html(dry, T.weekend_dates(today), subway=False, today=today), "")
        stale = {"rain": {}, "subway": {"weekend_of": "2026-12-04", "changes": self.NOTES["subway"]["changes"]}}
        self.assertEqual(T.box_html(stale, T.weekend_dates(today), subway=True, today=today), "")

    def test_refresh_saves_both_halves(self):
        def get(url, **kw):
            body = ({"daily": {"time": ["2026-12-12"], "precipitation_probability_max": [70]}}
                    if "open-meteo" in url else
                    {"data": [_alert("SUSPENSION", "Blue Line: closed", datetime(2026, 12, 12, 3, tzinfo=E), None, ["Blue"])]})
            return mock.Mock(json=mock.Mock(return_value=body), raise_for_status=mock.Mock())
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notes.json")
            notes = T.refresh(path=path, session=mock.Mock(get=mock.Mock(side_effect=get)),
                              now=datetime(2026, 12, 9, 9, tzinfo=E))
            self.assertEqual(T.load(path), notes)
        self.assertEqual(notes["rain"], {"2026-12-12": 70})
        self.assertEqual(notes["subway"]["weekend_of"], "2026-12-11")
        self.assertEqual([c["routes"] for c in notes["subway"]["changes"]], [["Blue"]])

    def test_refresh_keeps_old_halves_when_a_fetch_fails(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "notes.json")
            with open(path, "w") as f:
                json.dump(self.NOTES, f)
            broken = mock.Mock(get=mock.Mock(side_effect=OSError("offline")))
            notes = T.refresh(path=path, session=broken, now=datetime(2026, 12, 9, 9, tzinfo=E))
        self.assertEqual(notes["rain"], self.NOTES["rain"])
        self.assertEqual(notes["subway"], self.NOTES["subway"])

    def test_hub_pages_show_it(self):
        self.assertEqual(template.TRAVEL_NOTE_HUBS, {"this-weekend", "free-this-weekend", "markets-festivals"})
        for slug, weekend in (("this-weekend", True), ("free-this-weekend", True), ("markets-festivals", False)):
            with mock.patch.object(T, "load", return_value=self.NOTES), \
                    mock.patch.object(T, "box_html", return_value='<aside class="before-you-go">X</aside>') as box:
                page = template.render_hub_page(slug, [])
            self.assertIn('<aside class="before-you-go">X</aside>', page, slug)
            self.assertIn(".before-you-go {", page, slug)
            self.assertEqual(box.call_args.kwargs["subway"], weekend, slug)
        with mock.patch.object(T, "box_html") as box:
            template.render_hub_page("music", [])
        box.assert_not_called()


if __name__ == "__main__":
    unittest.main()
