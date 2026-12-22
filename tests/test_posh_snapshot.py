"""Posh Boston: the Mac-side snapshot updater (only rescrapes what can change) and the build-side reader."""
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import scrapers

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("snapshot_posh", os.path.join(_HERE, "..", "scripts", "snapshot_posh.py"))
snap_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snap_mod)

NOW = datetime(2026, 11, 21, 17, 0, tzinfo=timezone.utc)


def _ev(i, days, title=None, venue="Hava Nightclub", group="Night Crew", price=20, hours=3):
    start = (NOW + timedelta(days=days)).replace(hour=3, minute=0)
    return {"id": f"id{i}", "url": f"slug-{i}", "title": title or f"Party {i}", "venueName": venue,
            "startDate": start.isoformat().replace("+00:00", "Z"),
            "endDate": (start + timedelta(hours=hours)).isoformat().replace("+00:00", "Z"),
            "timezone": "America/New_York", "groupName": group, "minTicketPrice": price}


def _pages(events, size=2):
    chunks = [events[i:i + size] for i in range(0, len(events), size)] or [[]]
    asked = []

    def get_json(params):
        asked.append(params)
        n = len(asked) - 1
        return {"events": chunks[n], "nextCursor": None if n == len(chunks) - 1 else (n + 1) * size}
    return get_json, asked


def _organizer_page(rows):
    data = json.dumps({"events": {"upcoming": rows, "past": [{"startUtc": "2020-01-01T00:00:00.000Z"}]}}, separators=(",", ":"))
    return f"<title>Night Crew</title><script>self.__next_f.push([1,{json.dumps(data)}])</script>"


def _no_organizers(url):
    raise OSError("offline")


class Organizers(unittest.TestCase):
    ROW = {"id": "far", "url": "far-night", "title": "Far Night", "venueName": "bsmnt", "startUtc": "2027-02-28T03:00:00.000Z",
           "timezone": "America/New_York", "imageUrl": "https://images.posh.vip/x"}

    def test_upcoming_nights_only_and_only_the_venue_wanted(self):
        [e] = snap_mod.parse_organizer(_organizer_page([self.ROW]))
        self.assertEqual((e["url"], e["startDate"], e["groupName"]), ("far-night", self.ROW["startUtc"], "Night Crew"))
        self.assertEqual(snap_mod.parse_organizer(_organizer_page([dict(self.ROW, venueName="A roof in DC")]), r"\bcaveau\b"), [])

    def test_a_refusal_keeps_the_last_lists_and_stops_asking(self):
        asked = []

        def get_text(url):
            asked.append(url)
            if len(asked) == 2:
                raise OSError("HTTP Error 403")
            return _organizer_page([self.ROW])
        names = list(snap_mod.ORGANIZERS)
        got = snap_mod.fetch_organizers({names[1]: ["kept"], "dropped": []}, gap=0, get_text=get_text)
        self.assertEqual(len(asked), 2)
        self.assertEqual((len(got[names[0]]), got[names[1]], set(got)), (1, ["kept"], set(names[:2])))

    def test_the_site_shows_them_past_the_explore_horizon(self):
        far = datetime.now(timezone.utc) + timedelta(days=scrapers.POSH_HORIZON_DAYS + 30)
        row = {"id": "far", "url": "far-night", "title": "Far Night", "venueName": "bsmnt", "startDate": far.isoformat(), "timezone": "America/New_York"}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "snap.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"fetched_at": datetime.now(timezone.utc).isoformat(), "events": [dict(row, url="explore-night")], "organizers": {"bsmntboston": [row]}}, f)
            self.assertEqual([e["name"] for e in scrapers.scrape_posh_snapshot(None, "UA", path=path, direct_venues=True)], ["Far Night"])


class SnapshotUpdater(unittest.TestCase):
    def test_first_run_pages_the_whole_month(self):
        get_json, asked = _pages([_ev(1, 1), _ev(2, 12), _ev(3, 25)])
        new, summary = snap_mod.run({}, NOW, gap=0, get_json=get_json, get_text=_no_organizers)
        self.assertEqual({p["when"] for p in asked}, {"This Month"})
        self.assertEqual(len(new["events"]), 3)
        self.assertEqual(new["full_at"], new["fetched_at"])
        self.assertIn("3 new", summary)

    def test_later_runs_only_reread_this_week_and_keep_later_listings(self):
        old = {"fetched_at": (NOW - timedelta(days=1)).isoformat(), "full_at": (NOW - timedelta(days=1)).isoformat(),
               "events": [_ev(1, 1), _ev(2, 3), _ev(3, 12), _ev(4, 25)]}
        moved = dict(_ev(1, 1), minTicketPrice=25)  # price went up
        get_json, asked = _pages([moved, _ev(5, 4)])  # id2 (in range) is gone, id5 is new
        new, summary = snap_mod.run(old, NOW, gap=0, get_json=get_json, get_text=_no_organizers)
        self.assertEqual({p["when"] for p in asked}, {"This Week"})
        ids = [e["id"] for e in new["events"]]
        self.assertEqual(sorted(ids), ["id1", "id3", "id4", "id5"])  # 12/25 days out kept from last run
        self.assertEqual(next(e for e in new["events"] if e["id"] == "id1")["minTicketPrice"], 25)
        self.assertIn("1 new, 1 changed, 1 gone", summary)
        self.assertEqual(new["full_at"], old["full_at"])

    def test_nothing_changed_writes_nothing(self):
        events = [_ev(1, 1), _ev(2, 12)]
        old = {"fetched_at": (NOW - timedelta(days=1)).isoformat(), "full_at": (NOW - timedelta(days=1)).isoformat(),
               "events": events}
        get_json, _ = _pages([_ev(1, 1)])
        new, summary = snap_mod.run(old, NOW, gap=0, get_json=get_json, get_text=_no_organizers)
        self.assertIsNone(new)
        self.assertIn("no changes", summary)

    def test_heartbeat_and_full_sweep_come_due(self):
        stale = (NOW - timedelta(days=snap_mod.FULL_EVERY_DAYS)).isoformat()
        old = {"fetched_at": stale, "full_at": stale, "events": [_ev(1, 1)]}
        get_json, asked = _pages([_ev(1, 1)])
        new, _ = snap_mod.run(old, NOW, gap=0, get_json=get_json, get_text=_no_organizers)
        self.assertEqual({p["when"] for p in asked}, {"This Month"})
        self.assertIsNotNone(new)  # rewritten so the build's stale alarm stays quiet

    def test_finished_listings_drop_out(self):
        old = {"fetched_at": NOW.isoformat(), "full_at": NOW.isoformat(), "events": [_ev(1, -2), _ev(2, 20)]}
        events, (added, changed, removed) = snap_mod.merge(old["events"], [_ev(3, 1)], NOW)
        self.assertEqual([e["id"] for e in events], ["id3", "id2"])

    def test_a_failed_page_raises_so_nothing_partial_is_saved(self):
        def get_json(params):
            if params.get("cursor"):
                raise OSError("HTTP Error 403")
            return {"events": [_ev(1, 1)], "nextCursor": 20}
        with self.assertRaises(OSError):
            snap_mod.run({}, NOW, gap=0, get_json=get_json, get_text=_no_organizers)


class SnapshotReader(unittest.TestCase):
    def _read(self, events, fetched_at=None):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"fetched_at": (fetched_at or datetime.now(timezone.utc)).isoformat(), "events": events}, fh)
        try:
            return scrapers.scrape_posh_snapshot("u", "ua", path=fh.name)
        finally:
            os.unlink(fh.name)

    def test_filters(self):
        now = datetime.now(timezone.utc)

        def ev(i, **kw):
            e = _ev(i, 2, **kw)
            start = now + timedelta(days=2)
            e["startDate"] = start.isoformat()
            e["endDate"] = (start + timedelta(hours=4)).isoformat()
            return e
        events = [
            ev(1, title="Supreme Island", price=0),
            ev(2, title="Secret Rave", venue="Location given day of", group="Underground"),
            ev(3, title="Providence Night", venue="Fete Ballroom Providence RI"),
            ev(4, title="BIJOU SATURDAYS", venue="Bijou Nightclub & Lounge"),
            ev(5, title="Harbor Booze Cruise", group="Boston Party Cruises"),
            ev(6, title="Late One", group="Venu"), ev(7, title="Later One", group="Venu"),
            ev(8, title="Latest One", group="Venu"),
            ev(9, title="Virtual Mixer", venue="Virtual"),
            ev(10, title="Private Launch", venue="Private Location", group="RedEye Boston"),
        ]
        out = self._read(events)
        names = sorted(e["name"] for e in out)
        self.assertEqual(names, ["Late One", "Later One", "Private Launch", "Secret Rave", "Supreme Island"])
        island = next(e for e in out if e["name"] == "Supreme Island")
        self.assertEqual((island["url"], island["price"], island["category"]),
                         ("https://posh.vip/e/slug-1", None, "clubbing"))  # $0 RSVP isn't shown as free
        self.assertEqual(next(e for e in out if e["name"] == "Late One")["price"], "$20+")
        for secret_name in ("Secret Rave", "Private Launch"):
            sec = next(e for e in out if e["name"] == secret_name)
            self.assertEqual(sec["venue"], "Secret Location")
            self.assertTrue(sec["venue_unknown"])
            self.assertEqual(sec["locality"], "Boston")

    def test_stale_snapshot_is_a_source_error(self):
        with self.assertRaises(RuntimeError):
            self._read([], fetched_at=datetime.now(timezone.utc) - timedelta(days=8))

    def test_build_never_calls_posh(self):
        src = next(s for s in scrapers.VENUES if s["name"] == "Posh Boston")
        self.assertIs(src["scraper"], scrapers.scrape_posh_snapshot)


if __name__ == "__main__":
    unittest.main()
