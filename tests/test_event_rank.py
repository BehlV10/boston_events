"""event_rank: the order the homepage picks, the API's "rank" and the Reddit post tools take events in."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_rank  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402

DAY = (datetime.now(EASTERN) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)


def ev(name, days=0, **kw):
    t = kw.pop("_time", DAY + timedelta(days=days))
    return {"name": name, "venue": "Corner Bar", "_source_venue": "Corner Bar", "category": "music",
            "_time": t, "date": t.isoformat(), **kw}


class Rank(unittest.TestCase):
    def ranks(self, events, venues=None, highlights=()):
        with mock.patch.object(event_rank, "_venue_posts", lambda: venues or {}), \
                mock.patch.object(template, "_load_highlights", lambda *a: list(highlights)):
            by_day = {}
            for e in events:
                by_day.setdefault(e["_time"].date(), []).append(e)
            event_rank.tag(sorted(by_day.items()))
        return {e["name"]: e["_rank"] for e in events}

    def test_order(self):
        r = self.ranks(
            [ev("Picked", venue="Elsewhere"), ev("Sinclair Show", venue="The Sinclair, Cambridge"), ev("Once"),
             ev("Weekly"), ev("Weekly", 7), *[ev("Run", i) for i in range(6)], ev("Boat Tour", category="cruises"),
             ev("Feed Listing", _source_venue="The Boston Calendar"), ev("Breakfast", _time=DAY.replace(hour=8))],
            venues={"sinclair": 5},
            highlights=[{"match": {"name_contains": "picked"}, "spotlight": True}])
        self.assertGreater(r["Picked"], r["Sinclair Show"])
        self.assertGreater(r["Sinclair Show"], r["Once"])
        for weaker in ("Weekly", "Run", "Boat Tour", "Feed Listing", "Breakfast"):
            self.assertGreater(r["Once"], r[weaker], weaker)
        self.assertGreater(r["Weekly"], r["Run"])
        self.assertTrue(all(0 <= v <= 100 for v in r.values()))

    def test_listing_sites(self):
        for s in ("The Boston Calendar", "Do617", "Ticketmaster", "Eventbrite: Some Org", "SeatGeek"):
            self.assertTrue(event_rank.is_listing_site(s), s)
        self.assertFalse(event_rank.is_listing_site("The Sinclair"))

    def test_venue_key(self):
        self.assertEqual(event_rank.venue_key("The Sinclair, Cambridge"), event_rank.venue_key("Sinclair (Harvard Square)"))
        self.assertEqual(event_rank.venue_key("Café Nero"), "café nero")
        self.assertEqual(event_rank.venue_key(None), "")

    def test_rank_reaches_the_api(self):
        import export_api

        e = ev("Show", url="https://x.example/", _rank=63)
        self.assertEqual(export_api.event_record(e, "boston")["rank"], 63)
        self.assertNotIn("rank", export_api.event_record(ev("Plain", url="https://x.example/"), "boston"))

    def test_raw_feed_events_get_the_pages_rank(self):
        tagged = [ev("Show", _rank=70)]
        raw = {"name": "Show ", "date": tagged[0]["_time"].isoformat(), "venue": "Corner Bar"}
        other = {"name": "Dropped", "date": DAY.isoformat()}
        event_rank.apply_ranks([raw, other], event_rank.rank_lookup([(DAY.date(), tagged)]))
        self.assertEqual(raw["_rank"], 70)
        self.assertNotIn("_rank", other)

    def test_export_keeps_the_scraped_sources(self):
        """export_html ranks the API's events from `venues` last. Venue pages once reused that name for their own
        index, so ranking failed quietly and every API record lost its rank."""
        import ast

        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and "rank_lookup" in ast.dump(n))
        rendered = min(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "render_page")
        rebound = [n.lineno for n in ast.walk(fn)
                   if isinstance(n, ast.Name) and n.id == "venues" and isinstance(n.ctx, ast.Store) and n.lineno > rendered]
        self.assertEqual(rebound, [])

    def test_roundup_venues_file_reads(self):
        if hasattr(event_rank._venue_posts, "_cache"):
            del event_rank._venue_posts._cache
        posts = event_rank._venue_posts()
        self.assertIsInstance(posts, dict)
        self.assertTrue(all(isinstance(v, int) for v in posts.values()))


if __name__ == "__main__":
    unittest.main()
