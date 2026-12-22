"""Links and listings checked by hand against the source's own page on 2026-12-21."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class CheckedLinksTest(unittest.TestCase):
    def test_moved_pages(self):
        fix = scrapers.sanitize_event_url
        self.assertEqual(fix("https://www.allshewrotebooks.com/event-details/a-b"), "https://www.allshewrotebooks.com/events-1/a-b")
        self.assertEqual(fix("https://photowalks.com/boston-pho"), "https://photowalks.com/boston-photo-walking-tours/beacon-hill/")
        self.assertEqual(fix("https://www.tildecambridge.com/events"), "https://www.tildecambridge.com/")

    def test_no_session_days(self):
        tour = {"name": "Peabody Museum Tours Led by Harvard Students", "venue": "Peabody Museum of Archaeology & Ethnology"}
        gold = {"name": "Au: Origins Unearthed", "venue": "Harvard Museum of Natural History"}
        wrong = lambda e, day: scrapers._is_wrong_listing({**e, "date": f"{day}T19:00:00+00:00"})
        self.assertTrue(wrong(tour, "2027-01-03"))
        self.assertFalse(wrong(tour, "2027-01-29"))
        self.assertTrue(wrong(gold, "2026-12-25"))
        self.assertFalse(wrong(gold, "2026-12-29"))
        hockey = {"name": "Allston Brighton Youth Hockey’s Learn to Play Hockey Program", "venue": "Reilly Memorial Skating Rink"}
        self.assertTrue(wrong(hockey, "2026-12-26"))
        self.assertFalse(wrong(hockey, "2027-01-02"))

    def test_all_she_wrote_uses_the_pages_own_link(self):
        start = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
        items = [{"title": t, "slug": s, "scheduling": {"config": {"startDate": start}}} for t, s in (("Linked", "linked"), ("Unlinked", "unlinked"))]
        page = ('<a href="https://www.allshewrotebooks.com/new-path/linked">x</a><script id="wix-warmup-data">'
                + json.dumps({"appsWarmupData": {"a": {"b": {"events": {"events": items}}}}}) + "</script>")
        with mock.patch.object(scrapers._SESSION, "get", return_value=mock.Mock(text=page)):
            got = scrapers.scrape_all_she_wrote("https://www.allshewrotebooks.com/events", "ua")
        self.assertEqual([e["url"].split(".com")[1] for e in got], ["/new-path/linked", "/events-1/unlinked"])


if __name__ == "__main__":
    unittest.main()
