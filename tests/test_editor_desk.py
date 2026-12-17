import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import editor_desk as D  # noqa: E402
import scrapers  # noqa: E402


def _page(pid, **props):
    """One desk row as it sits in editor_desk.json (plus the id load() gives it)."""
    return dict(props, id=pid)


def _ev(name, when, **kw):
    return dict({"name": name, "date": when.astimezone(timezone.utc).isoformat(), "url": f"https://x.test/{name}",
                 "venue": "Bowery Ballroom"}, **kw)


TODAY = date(2026, 12, 8)
AT_8PM = datetime(2026, 12, 8, 20, 0, tzinfo=D.EASTERN)


def _desk(*rules):
    return {"overrides": list(rules)}


class LoadTests(unittest.TestCase):
    def _write(self, d, data):
        path = os.path.join(d, "editor_desk.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_reads_the_file_gives_ids_and_keeps_only_approved_suggestions(self):
        with tempfile.TemporaryDirectory() as d:
            desk = D.load(self._write(d, {
                "overrides": [{"Rule": "spam", "Action": "Hide", "Active": True, "Match name": "Spam"},
                              {"Rule": "spam", "Action": "Hide", "Active": True, "Match name": "Promo"},
                              {"Action": "Hide"}],
                "displays": [{"Display": "Tree"}],
                "suggestions": [{"Event": "Yes", "Status": "Approved"}, {"Event": "No", "Status": "New"}]}))
        self.assertEqual(desk["source"], "file")
        self.assertEqual([r["id"] for r in desk["overrides"]], ["spam", "spam #2", "overrides-3"])
        self.assertEqual(desk["displays"][0]["id"], "Tree")
        self.assertEqual([r["Event"] for r in desk["suggestions"]], ["Yes"])

    def test_missing_or_broken_file_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(D.load(os.path.join(d, "missing.json"))["source"], "none")
            desk = D.load(self._write(d, "{not json"))
        self.assertEqual(desk["source"], "none")
        self.assertEqual(desk["overrides"], [])

    def test_repo_desk_file_loads(self):
        desk = D.load()
        self.assertEqual(desk["source"], "file")
        for kw in D.display_kwargs(desk):
            self.assertTrue(kw["name"] and kw["venue"] and kw["start"] <= kw["end"])


class OverrideTests(unittest.TestCase):
    def test_hide_fix_and_note(self):
        desk = _desk(
            _page("hide", Rule="r", Action="Hide", Active=True, **{"Match name": "promo night"}),
            _page("fix", Rule="r", Action="Fix", Active=True, **{"Match URL": "x.test/Yo La Tengo",
                  "New start": "2026-12-08T19:30:00.000-05:00", "New price": "$45"}),
            _page("note", Rule="r", Action="Add note", Active=True, Note="Moved indoors.",
                  **{"Match venue": "bowery", "On date": "2026-12-08"}),
        )
        results = [{"venue": "Mercury East", "events": [
            _ev("PROMO NIGHT open bar", AT_8PM), _ev("Yo La Tengo", AT_8PM, end="x"),
            _ev("Other show", AT_8PM + timedelta(days=1))]}]
        counts = D.apply_overrides(results, desk, today=TODAY)
        names = [e["name"] for e in results[0]["events"]]
        self.assertEqual(names, ["Yo La Tengo", "Other show"])
        ylt = results[0]["events"][0]
        self.assertEqual(datetime.fromisoformat(ylt["date"]).astimezone(D.EASTERN).hour, 19)
        self.assertEqual(ylt["price"], "$45")
        self.assertNotIn("end", ylt)
        self.assertTrue(ylt["description"].startswith("Moved indoors."))
        self.assertNotIn("description", results[0]["events"][1])  # other day: no note
        self.assertEqual(counts, {"hide": 1, "fix": 1, "note": 1})

    def test_inactive_expired_and_matchless_rules_do_nothing(self):
        desk = _desk(
            _page("off", Rule="r", Action="Hide", Active=False, **{"Match name": "show"}),
            _page("old", Rule="r", Action="Hide", Active=True, Expires="2026-12-01", **{"Match name": "show"}),
            _page("all", Rule="r", Action="Hide", Active=True),
        )
        results = [{"venue": "v", "events": [_ev("show", AT_8PM)]}]
        self.assertEqual(D.apply_overrides(results, desk, today=TODAY), {})
        self.assertEqual(len(results[0]["events"]), 1)

    def test_date_only_fix_keeps_the_time(self):
        desk = _desk(_page("f", Rule="r", Action="Fix", Active=True,
                           **{"Match name": "Yo La", "New start": "2026-12-10"}))
        results = [{"venue": "v", "events": [_ev("Yo La Tengo", AT_8PM)]}]
        D.apply_overrides(results, desk, today=TODAY)
        when = datetime.fromisoformat(results[0]["events"][0]["date"]).astimezone(D.EASTERN)
        self.assertEqual((when.date(), when.hour), (date(2026, 12, 10), 20))

    def test_report_prints_each_rule_and_flags_dead_ones(self):
        desk = _desk(_page("a", Rule="Hide promo"), _page("b", Rule="Old fix"))
        with mock.patch("builtins.print") as p:
            self.assertEqual(D.report_matches({"a": 3, "b": 0}, desk), 2)
        lines = [c.args[0] for c in p.call_args_list]
        self.assertTrue(any("Old fix: 0 listings" in l and "matched nothing" in l for l in lines))
        self.assertTrue(any("Hide promo: 3 listings" in l for l in lines))


class DisplaysAndSuggestionsTests(unittest.TestCase):
    def test_displays_become_holiday_display_sources(self):
        today = datetime.now(D.EASTERN).date()
        desk = {"displays": [
            (_page("d1", Display="Tree", Venue="The Met", Active=True, Category="art",
                         Opens=(today - timedelta(days=3)).isoformat(), Closes=(today + timedelta(days=30)).isoformat(),
                         Link="https://met.test/tree")),
            (_page("d2", Display="Off", Venue="The Met", Active=False,
                         Opens=today.isoformat(), Closes=today.isoformat())),
            (_page("d3", Display="No dates", Venue="The Met", Active=True)),
        ], "suggestions": []}
        out = scrapers._desk_results(desk)
        self.assertEqual(len(out), 1)
        (e,) = out[0]["events"]
        self.assertTrue(e["_exhibition"])
        self.assertEqual(e["url"], "https://met.test/tree")

    def test_approved_future_suggestions_listed(self):
        today = datetime.now(D.EASTERN).date()
        desk = {"displays": [], "suggestions": [
            (_page("s1", Event="Block party", Venue="Fort Greene Park", Starts=(today + timedelta(days=2)).isoformat())),
            (_page("s2", Event="Talk", Venue="Library", Category="community",
                         Starts=f"{(today + timedelta(days=1)).isoformat()}T18:30:00.000-05:00")),
            (_page("s3", Event="Past", Venue="X", Starts=(today - timedelta(days=1)).isoformat())),
        ]}
        (res,) = scrapers._desk_results(desk)
        by = {e["name"]: e for e in res["events"]}
        self.assertEqual(set(by), {"Block party", "Talk"})
        self.assertEqual(by["Block party"]["date"], (today + timedelta(days=2)).isoformat())   # Time TBA
        self.assertTrue(by["Block party"]["category"])
        self.assertIn("T", by["Talk"]["date"])
        self.assertTrue(by["Talk"]["_is_community"])

    def test_display_opens_then_on_view_then_gone(self):
        today = date(2026, 12, 8)
        kw = {"name": "Tree", "url": "u", "venue": "v", "address": "", "category": "art", "price": None,
              "description": "", "start": "2026-12-10", "end": "2026-12-20"}
        (e,) = D.display_events(kw, today=today)
        self.assertEqual(e["date"], "2026-12-10")
        (e,) = D.display_events(dict(kw, start="2026-12-01"), today=today)
        self.assertEqual((e["date"], e["ends"], e["_exhibition"]), (None, "2026-12-20", True))
        self.assertEqual(D.display_events(dict(kw, end="2026-12-07"), today=today), [])


if __name__ == "__main__":
    unittest.main()
