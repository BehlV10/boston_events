"""Descriptions, pictures and end times read from events' own pages, for the /e/ pages (event_details.py)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_details  # noqa: E402
import event_pages  # noqa: E402
from scrapers import EASTERN  # noqa: E402
from template import group_by_date  # noqa: E402

START = datetime(2027, 1, 9, 3, 0, tzinfo=timezone.utc)


def _day_at(days, hour):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def _page(desc, image="https://img.example/a.jpg", day="2027-01-08"):
    ld = {"@type": "MusicEvent", "name": "Show", "startDate": f"{day}T22:00:00-05:00", "endDate": f"{day}T23:30:00-05:00",
          "description": desc, "image": image, "location": {"@type": "Place", "name": "Room", "address": "1 Main St, Boston, MA"}}
    return f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head></html>'


class SourceDetailsTest(unittest.TestCase):
    def test_about_text(self):
        self.assertEqual(event_details.about_text("<p>Doors at <b>8</b></p>\\n\\nLive band &amp; dancing all night"), "Doors at 8 Live band & dancing all night")
        self.assertIsNone(event_details.about_text("<p>TBA</p>"))
        self.assertEqual(event_details.about_text("A night of salsa and bachata \U0001d42b\ud835"), "A night of salsa and bachata \U0001d42b")  # text cut mid-letter
        long = event_details.about_text("word " * 400)
        self.assertLessEqual(len(long), event_details.ABOUT_MAX + 1)
        self.assertTrue(long.endswith("word…"))

    def test_plausible_end(self):
        self.assertTrue(event_details.plausible_end(START, START + timedelta(hours=2)))
        for bad in (START, START - timedelta(hours=1), START + timedelta(days=3), "soon", None):
            self.assertIsNone(event_details.plausible_end(START, bad))


class PageDetailsTest(unittest.TestCase):
    DAY = datetime(2027, 1, 8).date()

    def test_event_page(self):
        d = event_details.details_from_page(_page("Hard bounce from Berlin, all night long in Boston."), "https://dice.fm/event/1", self.DAY)
        self.assertEqual(d["about"], "Hard bounce from Berlin, all night long in Boston.")
        self.assertEqual(d["page_image"], "https://img.example/a.jpg")
        self.assertEqual(datetime.fromisoformat(d["ends_at"]), datetime(2027, 1, 9, 4, 30, tzinfo=timezone.utc))

    def test_boilerplate_and_logos_are_not_details(self):
        for text in ("Posh - Get tickets for MIRARI by MIRARI - on Thu, Dec 31, 2026", "Eventbrite - Ecstatic Dance presents a night of dancing",
                     "Tuesday, December 22, 2026 Tue 22 Dec 2026 - Tue 22 Dec 2026", "Alice in Wonderland | Friday, Dec 25, 6:00 PM | The Brattle",
                     "Alex Calabrese at Off The Rails Boston on Tuesday, December 22, 2026.", "The most comprehensive source for Touring Broadway Shows"):
            html = f'<meta property="og:description" content="{text}"><meta property="og:image" content="https://x.example/site-logo.png">'
            self.assertEqual(event_details.details_from_page(html, "https://x.example/e/1", self.DAY), {})

    def test_a_page_about_something_else_is_not_read(self):
        page = '<title>Visit | New England Aquarium</title><meta name="description" content="Each ticket supports our mission to protect the ocean.">'
        get = lambda name: event_details.details_from_page(page, "https://neaq.example/visit", self.DAY, name)
        self.assertEqual(get("Winter Wonder"), {})
        self.assertIn("about", get("Aquarium Late Night"))

    def test_library_notice_is_cut(self):
        self.assertEqual(event_details.about_text("Play chess with Charlie, young or old. Accessibility Notice: We strive to make our events accessible."),
                         "Play chess with Charlie, young or old.")

    def test_posh_page_data(self):
        html = '<script>x("\\"shortDescription\\":\\"Short.\\",\\"description\\":\\"Two hours of open bar, then dancing until four.\\"")</script>'
        self.assertEqual(event_details.details_from_page(html, "https://posh.vip/e/nye", self.DAY)["about"], "Two hours of open bar, then dancing until four.")

    def _run(self, events, pages, **kw):
        with tempfile.TemporaryDirectory() as d:
            asked = []
            event_details.fill([{"venue": "Feed", "url": "https://x.example/list", "events": events}], path=os.path.join(d, "c.json"),
                                         fetch=lambda u: asked.append(u) or pages[u], **kw)
        return asked

    def _event(self, name, n, **kw):
        return dict({"name": name, "date": _day_at(2, 20).astimezone(timezone.utc).isoformat(), "url": f"https://x.example/e/{n}"}, **kw)

    def test_fills_only_what_is_missing(self):
        have = self._event("Has it", 1, description="Ours stays.", image="https://i.example/1.jpg")
        want = self._event("Wants it", 2)
        listing = self._event("Calendar link", 3, url="https://x.example/list")
        asked = self._run([have, want, listing], {"https://x.example/e/2": _page("A long night of new songs and old friends.")})
        self.assertEqual(asked, ["https://x.example/e/2"])
        self.assertEqual(want["about"], "A long night of new songs and old friends.")
        self.assertNotIn("about", have)

    def test_a_sites_own_blurb_is_left_out(self):
        evs = [self._event(f"Show {i}", i) for i in range(3)]
        self._run(evs, {e["url"]: _page("The best comedy club in the whole city, open nightly.", f"https://i.example/{e['name'][-1]}.jpg") for e in evs})
        self.assertTrue(all("about" not in e for e in evs))
        self.assertTrue(all(e["page_image"] for e in evs))

    def test_budget_and_far_off_events(self):
        far = self._event("Far", 9, date=_day_at(70, 20).isoformat(), about="Too early to keep this text in the file.")
        evs = [self._event(f"Show {i}", i) for i in range(4)] + [far]
        asked = self._run(evs, {f"https://x.example/e/{i}": _page(f"Its own story number {i}, told in full.") for i in range(4)}, limit=2)
        self.assertEqual(len(asked), 2)
        self.assertNotIn("about", far)


    def test_a_site_that_keeps_failing_is_left_alone(self):
        evs = [self._event(f"Show {i}", i) for i in range(6)]
        self.assertEqual(len(self._run(evs, {})), 3)


class MergeKeepsDetailsTest(unittest.TestCase):
    def test_text_and_end_survive_a_merge(self):
        t = _day_at(1, 22)
        ev = {"name": "Late Jam Orchestra", "date": t.astimezone(timezone.utc).isoformat(), "venue": "Club Passim", "category": "music"}
        dated, _tba, _ongoing = group_by_date([
            {"venue": "The Boston Calendar", "url": "https://www.thebostoncalendar.com/", "events": [dict(ev, url="https://www.thebostoncalendar.com/events/late-jam")]},
            {"venue": "Club Passim", "url": "https://www.passim.org/", "events": [dict(
                ev, url="https://www.passim.org/events/late-jam", about="Rotating band leaders, nightly.", ends_at=(t + timedelta(hours=1)).isoformat())]},
        ])
        events = [e for _d, evs in dated for e in evs]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["about"], "Rotating band leaders, nightly.")
        self.assertEqual(event_pages._end_time(events[0]), t + timedelta(hours=1))


if __name__ == "__main__":
    unittest.main()
