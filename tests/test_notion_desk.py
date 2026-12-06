import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import notion_desk as D  # noqa: E402
import scrapers  # noqa: E402


def _t(v):
    return {"type": "rich_text", "rich_text": [{"plain_text": v}]} if v else {"type": "rich_text", "rich_text": []}


def _page(pid, **props):
    out = {}
    for k, v in props.items():
        if k in ("Rule", "Display", "Event"):
            out[k] = {"type": "title", "title": [{"plain_text": v}]}
        elif k in ("Site", "Action", "Category", "Status"):
            out[k] = {"type": "select", "select": {"name": v}}
        elif k in ("Active",):
            out[k] = {"type": "checkbox", "checkbox": v}
        elif k in ("On date", "New start", "Expires", "Opens", "Closes", "Starts"):
            out[k] = {"type": "date", "date": {"start": v}}
        elif k in ("New URL", "Link"):
            out[k] = {"type": "url", "url": v}
        else:
            out[k] = _t(v)
    return {"id": pid, "properties": out}


class FakeNotion:
    def __init__(self, tables):
        self.tables, self.calls = tables, []

    def query_all(self, database_id, filter_=None):
        self.calls.append(("query", database_id, filter_))
        return self.tables.get(database_id, [])

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        return {}


def _ev(name, when, **kw):
    return dict({"name": name, "date": when.astimezone(timezone.utc).isoformat(), "url": f"https://x.test/{name}",
                 "venue": "Bowery Ballroom"}, **kw)


TODAY = date(2026, 12, 8)
AT_8PM = datetime(2026, 12, 8, 20, 0, tzinfo=D.EASTERN)


def _desk(*rules):
    return {"overrides": [D._row(p) for p in rules]}


class LoadTests(unittest.TestCase):
    def test_reads_notion_and_saves_a_copy_then_falls_back_to_it(self):
        fake = FakeNotion({D.DATABASES["overrides"]: [_page("r1", Rule="x", Action="Hide", Active=True,
                                                             **{"Match name": "Spam"})]})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "desk.json")
            desk = D.load(site="Wicked Boston Events", token="tok", cache_path=path, client=fake)
            self.assertEqual(desk["source"], "notion")
            self.assertEqual(desk["overrides"][0]["Match name"], "Spam")
            suggestions_filter = [c for c in fake.calls if c[1] == D.DATABASES["suggestions"]][0][2]
            self.assertIn({"property": "Status", "select": {"equals": "Approved"}}, suggestions_filter["and"])

            broken = mock.Mock(query_all=mock.Mock(side_effect=RuntimeError("Notion down")))
            desk = D.load(site="Wicked Boston Events", token="tok", cache_path=path, client=broken)
            self.assertEqual(desk["source"], "cache")
            self.assertEqual(desk["overrides"][0]["Match name"], "Spam")
            self.assertEqual(D.load(site="NYC Fun Events", token="", cache_path=path)["source"], "none")

    def test_no_token_no_cache_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            desk = D.load(token="", cache_path=os.path.join(d, "missing.json"))
        self.assertEqual(desk["source"], "none")
        self.assertEqual(desk["overrides"], [])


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

    def test_report_writes_counts_and_never_raises(self):
        fake = FakeNotion({})
        self.assertEqual(D.report_matches({"a": 3, "b": 0}, client=fake, today=TODAY), 2)
        self.assertEqual(fake.calls[0][2]["properties"]["Matched"], {"number": 3})
        broken = mock.Mock(call=mock.Mock(side_effect=RuntimeError("down")))
        self.assertEqual(D.report_matches({"a": 1}, client=broken), 0)


class DisplaysAndSuggestionsTests(unittest.TestCase):
    def test_displays_become_holiday_display_sources(self):
        today = datetime.now(D.EASTERN).date()
        desk = {"displays": [
            D._row(_page("d1", Display="Tree", Venue="The Met", Active=True, Category="art",
                         Opens=(today - timedelta(days=3)).isoformat(), Closes=(today + timedelta(days=30)).isoformat(),
                         Link="https://met.test/tree")),
            D._row(_page("d2", Display="Off", Venue="The Met", Active=False,
                         Opens=today.isoformat(), Closes=today.isoformat())),
            D._row(_page("d3", Display="No dates", Venue="The Met", Active=True)),
        ], "suggestions": []}
        out = scrapers._desk_results(desk)
        self.assertEqual(len(out), 1)
        (e,) = out[0]["events"]
        self.assertTrue(e["_exhibition"])
        self.assertEqual(e["url"], "https://met.test/tree")

    def test_approved_future_suggestions_listed(self):
        today = datetime.now(D.EASTERN).date()
        desk = {"displays": [], "suggestions": [
            D._row(_page("s1", Event="Block party", Venue="Fort Greene Park", Starts=(today + timedelta(days=2)).isoformat())),
            D._row(_page("s2", Event="Talk", Venue="Library", Category="community",
                         Starts=f"{(today + timedelta(days=1)).isoformat()}T18:30:00.000-05:00")),
            D._row(_page("s3", Event="Past", Venue="X", Starts=(today - timedelta(days=1)).isoformat())),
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
