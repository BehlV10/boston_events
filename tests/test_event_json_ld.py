"""Event JSON-LD must carry valid ISO 8601 dates and no internal "Other" locality.

Google ignores Event markup whose startDate it can't parse. Before this test, the homepage glued
a second time onto the UTC timestamp ("2026-12-20T05:00:00+00:00T00:00:00-05:00") on every event.
"""
import json
import re
import unittest
from datetime import datetime

import template
from scrapers import EASTERN

ISO = re.compile(r"\d{4}-\d\d-\d\d(T\d\d:\d\d:\d\d[+-]\d\d:\d\d)?")


def _events_from(html_blocks):
    for block in re.findall(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', html_blocks, re.S):
        data = json.loads(block)
        if data.get("@type") == "ItemList":
            return [li["item"] for li in data["itemListElement"]]
    return []


class LdDatesTest(unittest.TestCase):
    def _ev(self, date, end=None, **kw):
        e = {"title": "Show", "venue": "The Sinclair", "date": date, **kw}
        if end:
            e["end"] = end
        if "T" in date:
            e["_time"] = datetime.fromisoformat(date).astimezone(EASTERN)
        return e

    def test_utc_timestamp_becomes_eastern(self):
        start, end = template._ld_dates(self._ev("2026-12-20T01:00:00+00:00"))
        self.assertEqual(start, "2026-12-19T20:00:00-05:00")
        self.assertIsNone(end)

    def test_summer_uses_daylight_offset(self):
        start, _ = template._ld_dates(self._ev("2026-07-04T23:00:00+00:00"))
        self.assertEqual(start, "2026-07-04T19:00:00-04:00")

    def test_date_only_stays_a_date(self):
        self.assertEqual(template._ld_dates(self._ev("2027-02-12")), ("2027-02-12", None))

    def test_trusted_end_is_included(self):
        start, end = template._ld_dates(self._ev("2026-12-20T00:00:00+00:00", end="2026-12-20T02:30:00+00:00"))
        self.assertEqual((start, end), ("2026-12-19T19:00:00-05:00", "2026-12-19T21:30:00-05:00"))

    def test_locality_never_other(self):
        self.assertEqual(template._ld_locality("Other", {"address": "55 Boylston St, Chestnut Hill"}), "Chestnut Hill")
        self.assertIsNone(template._ld_locality("Other", {"address": "55 Boylston St"}))
        self.assertEqual(template._ld_locality("Cambridge", None), "Cambridge")

    def test_homepage_markup_dates_parse(self):
        events = [self._ev("2026-12-20T01:00:00+00:00"), self._ev("2027-02-12", title="Tba show"),
                  self._ev("2026-12-21T00:30:00+00:00", title="Late", venue="Somewhere Else")]
        items = _events_from(template.build_json_ld(events, site_url="https://www.wickedbostonevents.com"))
        self.assertEqual(len(items), 3)
        for it in items:
            self.assertRegex(it["startDate"], ISO)
            self.assertNotEqual(it["location"]["address"].get("addressLocality"), "Other")


if __name__ == "__main__":
    unittest.main()
