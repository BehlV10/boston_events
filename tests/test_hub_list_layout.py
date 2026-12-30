"""The guides that were plain lists (talks, boston, ...) share the layout of /comedy/: by day, then city."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import template as T  # noqa: E402


def _ev(name, venue, address, day, hour):
    t = (datetime.now(T.EASTERN) + timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return {"name": name, "venue": venue, "address": address, "url": "https://example.com/" + name.replace(" ", "-"),
            "category": "talks", "price": "Free", "_time": t, "date": t.isoformat()}


EVENTS = [
    _ev("Boston Talk", "Paradise Rock Club", "967 Commonwealth Ave, Boston, MA 02215", 1, 19),
    _ev("Cambridge Talk", "The Sinclair", "52 Church St, Cambridge, MA 02138", 1, 20),
    _ev("Somerville Talk", "The Rockwell", "255 Elm St, Somerville, MA 02144", 1, 21),
    _ev("Next Day Talk", "The Sinclair", "52 Church St, Cambridge, MA 02138", 2, 20),
]


class HubListLayoutTest(unittest.TestCase):
    def test_multi_city_guide_groups_each_day_by_city(self):
        html = T.render_hub_page("talks", list(EVENTS))
        self.assertIn('class="comedy-hub ch-talks look"', html)
        days = html.split("document.getElementById('ch-list')")[0].split('<h2 class="ch-day-hdr">')[1:]
        self.assertEqual(len(days), 2)
        order = re.findall(r'<h3 class="ch-boro-hdr">[^<]*?(\w+)</h3>', days[0])
        self.assertEqual(order, ["Boston", "Cambridge", "Somerville"])  # the order of the other guides

    def test_single_city_guide_has_no_city_headings(self):
        self.assertTrue(T.HUBS["boston"]["city_filter"])
        html = T.render_hub_page("boston", list(EVENTS))
        self.assertIn('class="comedy-hub ch-boston look"', html)
        self.assertNotIn('<h3 class="ch-boro-hdr">', html.split("<script>\n(function () {\n  var listEl")[0])

    def test_special_hubs_keep_their_own_layout(self):
        for slug in ("college", "free"):
            html = T.render_hub_page(slug, list(EVENTS))
            self.assertNotIn('class="list-hub"', html, slug)
            self.assertIn(f'class="comedy-hub ch-{slug} look"', html, slug)


if __name__ == "__main__":
    unittest.main()
