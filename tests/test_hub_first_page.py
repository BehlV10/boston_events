"""comedy_hub first page: all of the first day (late shows included), and started shows drop off on show pages."""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub as C  # noqa: E402


def row(i, day, hour=20):
    return {"title": f"Show {i}", "url": f"https://tix.example/{i}", "venue": "The Sinclair", "vpage": "",
            "area": "Cambridge", "image": "", "borough": C.BOROUGH_ORDER[0], "date": day, "date_hdr": "x",
            "date_short": "x", "time_lbl": "8:00 PM", "hour": hour, "price": "$20", "price_num": 20, "free": False,
            "soldout": False, "cta": "Tickets", "style": "standup", "pick": False, "major": False, "desc": "",
            "lat": 42.37, "lng": -71.12}


class FirstPageTest(unittest.TestCase):
    def test_whole_first_day(self):
        rows = [row(i, "2026-12-04", 12 + i // 12) for i in range(120)] + [row(200 + i, "2026-12-05") for i in range(40)]
        html, shown, total = C.initial_list_html(C.compact_payload(rows, date(2026, 12, 4)))
        self.assertEqual((shown, total), (120, 160))
        self.assertIn(">Show 119<", html)
        self.assertNotIn("Saturday, December 5", html)

    def test_size_rules(self):
        days = lambda *n: [{"d": f"2026-12-{i + 1:02d}"} for i, k in enumerate(n) for _ in range(k)]
        self.assertEqual(C.first_page_size(days(5, 50)), C.INITIAL_PAGE_SIZE)
        self.assertEqual(C.first_page_size(days(90, 50)), 90)
        self.assertEqual(C.first_page_size(days(700)), C.FIRST_PAGE_MAX)
        self.assertEqual(C.first_page_size([]), 0)

    def test_js_placeholders_filled(self):
        self.assertIn(f"|| {C.INITIAL_PAGE_SIZE}, FIRST_MAX = +listEl.getAttribute('data-first-max') || {C.FIRST_PAGE_MAX};", C.COMEDY_JS)
        self.assertNotRegex(C.COMEDY_JS, r"__[A-Z_]+__")

    def test_started_shows_drop_off_only_on_show_pages(self):
        import template  # noqa: F401 - adds the guides' profiles
        for kind in list(C.PROFILES):
            _h, _f, body = C.render_body([], kind=kind)
            self.assertEqual(f'data-ended="{C.ENDED_AFTER_HOURS}"' in body, kind in C.ENDED_KINDS, kind)


if __name__ == "__main__":
    unittest.main()
