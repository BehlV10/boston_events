import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guide_pages as gp  # noqa: E402
import highlights_page as hp  # noqa: E402
from scrapers import EASTERN  # noqa: E402


def pick(title, curated=False, sort="19:00", city="boston"):
    return {"title": title, "url": f"https://example.com/{title.replace(' ', '-')}", "venue": "Venue", "time": "7PM",
            "sort": sort, "price": "", "area": "", "city": city, "note": "Why" if curated else "", "curated": curated}


def fake_days(today, days=None):
    days = days or [today]
    return [{"date": d, "picks": [pick(f"Show {d.day} {i}", curated=(i == 11)) for i in range(12)]} for d in days], []


def _along(line):
    """Points every few metres on a drawn route."""
    for (a, b), (c, d) in zip(line, line[1:]):
        n = max(1, int((abs(c - a) * 111200 + abs(d - b) * 82300) / 10))
        for i in range(n + 1):
            yield a + (c - a) * i / n, b + (d - b) * i / n


class GuidePagesTest(unittest.TestCase):
    def test_writes_main_and_three_month_pages_and_removes_old_months(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, gp.SLUG, "october"))
            with mock.patch.object(gp, "build_highlight_days", side_effect=fake_days):
                gp.write_guide_pages(tmp, "https://example.org", today=date(2026, 11, 16))
            root = os.path.join(tmp, gp.SLUG)
            self.assertEqual(sorted(os.listdir(root)), ["december", "index.html", "january", "november"])
            main = open(os.path.join(root, "index.html"), encoding="utf-8").read()
            self.assertEqual(main.count("<title>"), 1)
            self.assertIn("<title>Things to Do in Boston: A Visitor&#x27;s Guide · Wicked Boston Events</title>", main)
            self.assertIn('href="https://example.org/things-to-do/"', main)  # canonical
            ld = json.loads(re.search(r'ld\+json">(.*?)</script>', main, re.S).group(1))
            self.assertEqual({g["@type"] for g in ld["@graph"]}, {"CollectionPage", "ItemList", "FAQPage"})
            dec = open(os.path.join(root, "december", "index.html"), encoding="utf-8").read()
            self.assertIn("Things to Do in Boston in December 2026", dec)
            self.assertIn('href="../../"', dec)  # nav one level deeper
            self.assertIn('href="../january/"', dec)

    def test_visitor_guide_has_contents_and_every_section(self):
        import visitor_guide as vg
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gp, "build_highlight_days", side_effect=fake_days):
                gp.write_guide_pages(tmp, "https://example.org", today=date(2026, 11, 16))
            main = open(os.path.join(tmp, gp.SLUG, "index.html"), encoding="utf-8").read()
        self.assertIn('class="vg-toc"', main)
        for sid, _title in vg.SECTIONS:
            self.assertIn(f'href="#{sid}"', main)
            self.assertIn(f'id="{sid}"', main)
        self.assertIn('href="november/"', main)
        self.assertIn("luckyseat.com", main)

    def test_guide_data_hangs_together(self):
        import neighborhood_pages
        import visitor_guide_data as d
        import visitor_guide as vg
        from visitor_guide_walks import WALKS
        tags = {t for t, _ in d.TAGS}
        for pid, p in d.PLACES.items():
            self.assertTrue(set(p[7].split()) <= tags, pid)
            self.assertTrue(42.2 < p[1] < 42.45 and -71.2 < p[2] < -70.9, pid)
        for plan in d.PLANS:
            for _when, pid, _text in plan["stops"]:
                self.assertIn(pid, d.PLACES)
        for hood in d.HOODS:
            for slug in hood[3]:
                self.assertIn(slug, neighborhood_pages.NEIGHBORHOODS)
        used = [vg.HERO] + [p["photo"] for p in d.PLANS] + [p[4] for p in d.PLACES.values()] + [h[1] for h in d.HOODS]
        used += [m[1] for m in d.MUSEUMS] + [s[1] for s in d.SHOWS if s[1]] + [s[2] for s in d.SEASONS] + [t[1] for t in d.TRIPS]
        used += [s[3] for w in WALKS for s in w["stops"] + w.get("more", {}).get("stops", [])]
        # these have no freely licensed photo yet and draw an icon tile instead
        self.assertEqual(sorted(set(used) - set(vg.PHOTOS)), ["cambcommon", "fanpier", "mapparium", "teaparty"])

    def test_walk_routes_match_the_stops(self):
        """Fails when stops change without running scripts/route_visitor_walks.py."""
        import visitor_guide as vg
        from visitor_guide_walks import WALKS
        for w in WALKS:
            for stops, route in ((w["stops"], vg.ROUTES[w["id"]]), (w.get("more", {}).get("stops", []), vg.ROUTES[w["id"]].get("more"))):
                if not stops:
                    continue
                self.assertEqual(len(route["legs"]), len(stops), w["id"])
                for name, lat, lng, *_rest in stops:
                    gap = min(((a - lat) * 111200) ** 2 + ((b - lng) * 82300) ** 2 for a, b in _along(route["line"])) ** .5
                    self.assertLess(gap, 90, f"{w['id']}: {name} is {gap:.0f} m off its route")
        html = vg.walks_html()
        self.assertIn("Open in Google Maps, part 2", html)   # 16 stops are too many for one link
        self.assertIn("Optional: keep going to Davis Square", html)

    def test_guide_shows_what_is_on(self):
        import visitor_guide as vg
        now = datetime(2026, 11, 16, 12, 0, tzinfo=EASTERN)
        show = {"name": "Big Night", "url": "https://example.com/big", "venue": "Symphony Hall", "category": "music",
                "price": "$20", "image": "https://example.com/a.jpg", "_rank": 100, "_time": now.replace(hour=20)}
        html = vg.body_html(vg.live_data([(now.date(), [show])], None, now))
        self.assertIn("Big Night", html.split('id="first-visit"')[0])

    def test_old_address_redirects_to_things_to_do(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gp, "build_highlight_days", side_effect=fake_days):
                gp.write_guide_pages(tmp, "https://example.org", today=date(2026, 11, 16))
            main = open(os.path.join(tmp, gp.SLUG, "index.html"), encoding="utf-8").read()
            old = open(os.path.join(tmp, "things-to-do-boston", "index.html"), encoding="utf-8").read()
            dec = open(os.path.join(tmp, "things-to-do-boston", "december", "index.html"), encoding="utf-8").read()
            gone = open(os.path.join(tmp, "things-to-do-boston", "june", "index.html"), encoding="utf-8").read()
        self.assertIn("<h1>Things to Do</h1>", main)
        self.assertIn('url=../things-to-do/"', old)
        self.assertIn('href="https://example.org/things-to-do/"', old)
        self.assertIn('url=../../things-to-do/december/"', dec)
        self.assertIn('url=../../things-to-do/"', gone)

    def test_guide_paths_for_sitemap(self):
        self.assertEqual(gp.guide_paths(date(2026, 12, 5)), [
            "things-to-do/", "things-to-do/december/", "things-to-do/january/",
            "things-to-do/february/"])

    def test_highlights_page_has_one_title(self):
        html = hp.render_highlights_page("https://example.org", today=date(2026, 11, 16),
                                         days=[{"date": date(2026, 11, 16), "picks": [pick("A")]}], runs=[])
        self.assertEqual(html.count("<title>"), 1)


if __name__ == "__main__":
    unittest.main()
