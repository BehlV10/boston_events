import importlib.util
import json
import os
import tempfile
import unittest

_spec = importlib.util.spec_from_file_location(
    "notion_failure_log", os.path.join(os.path.dirname(__file__), "..", "scripts", "notion_failure_log.py"))
nfl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nfl)


class FakeResp:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.headers, self.text = data, status, {}, json.dumps(data)

    def json(self):
        return self._data


class FakeNotion:
    """Records calls; serves a canned Scrape Failures query."""

    def __init__(self, existing, runs=()):
        self.headers, self.calls, self.existing, self.runs, self.n = {}, [], existing, list(runs), 0

    def request(self, method, url, data=None, timeout=None):
        body = json.loads(data) if data else None
        self.calls.append((method, url.replace(nfl.API, ""), body))
        if url.endswith("/query"):
            rows = self.runs if "/databases/RUNS/" in url else self.existing
            return FakeResp({"results": rows, "has_more": False})
        self.n += 1
        return FakeResp({"id": f"page-{self.n}"})


def page(pid, name, status="Empty", follow="To do", times=1, runs=()):
    return {"id": pid, "properties": {
        "Source": {"title": [{"plain_text": name}]},
        "Status": {"select": {"name": status}},
        "Follow-up": {"status": {"name": follow}},
        "Times failed": {"number": times},
        "Runs": {"relation": [{"id": r} for r in runs]},
    }}


class NotionFailureLogTest(unittest.TestCase):
    def setUp(self):
        self.report = {"generated_at": "2026-11-29T10:00:00+00:00", "sources": [
            {"source": "New Broken", "url": "https://www.example.com/x", "status": "error", "events": 0, "error": "boom"},
            {"source": "Still Broken", "url": "https://www.meetup.com/find/?k=1", "status": "empty", "events": 0},
            {"source": "Regressed", "url": "https://a.org", "status": "refused", "events": 0},
            {"source": "Back Up", "url": "https://b.org", "status": "ok", "events": 9},
            {"source": "EB Detail Refused", "url": "https://www.eventbrite.com/o/1", "status": "refused", "events": 12},
        ]}
        fd, self.path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump(self.report, f)

    def tearDown(self):
        os.remove(self.path)

    def test_a_scrape_is_logged_once(self):
        fake = FakeNotion([], runs=[{"id": "already"}])
        out = nfl.run(self.path, "Wicked Boston Events", "Local Mac", True, "t", "RUNS", "FAILS", session=fake)
        self.assertTrue(out["already_logged"])
        self.assertEqual([c[0] for c in fake.calls], ["POST"])   # the one lookup, nothing written

    def test_failure_rules(self):
        s = self.report["sources"]
        self.assertEqual([nfl.is_failure(r) for r in s], [True, True, True, False, False])
        self.assertEqual(nfl.policy_of("https://www.meetup.com/find/?k=1"), "Robots.txt disallows /find/; ToS bans scrapers")
        self.assertEqual(nfl.platform_of("https://www.example.com/x"), "example.com")

    def test_creates_updates_regresses_and_recovers(self):
        fake = FakeNotion([
            page("p-still", "Still Broken", times=2, runs=["old-run"]),
            page("p-reg", "Regressed", status="Error", follow="Fixed"),
            page("p-back", "Back Up", status="Error"),
        ])
        out = nfl.run(self.path, "Wicked Boston Events", "Local Mac", True, "t", "RUNS", "FAILS", session=fake)
        self.assertEqual(out, {"failing": 3, "created": 1, "updated": 2, "recovered": 1})

        run_call = [c for c in fake.calls if c[0] == "POST" and c[1] == "/pages"][0]
        self.assertEqual(run_call[2]["parent"], {"database_id": "RUNS"})
        self.assertEqual(run_call[2]["properties"]["Errors"], {"number": 1})
        self.assertTrue(run_call[2]["properties"]["Deployed"]["checkbox"])

        patches = {url: body for m, url, body in fake.calls if m == "PATCH"}
        still = patches["/pages/p-still"]["properties"]
        self.assertEqual(still["Times failed"], {"number": 3})
        self.assertEqual(still["Runs"]["relation"], [{"id": "old-run"}, {"id": "page-1"}])
        self.assertNotIn("Follow-up", still)
        self.assertEqual(patches["/pages/p-reg"]["properties"]["Follow-up"], {"status": {"name": "To do"}})
        self.assertEqual(patches["/pages/p-back"]["properties"]["Status"], {"select": {"name": "Recovered"}})

        new = [b for m, url, b in fake.calls if m == "POST" and url == "/pages" and b["parent"] == {"database_id": "FAILS"}]
        self.assertEqual(len(new), 1)
        props = new[0]["properties"]
        self.assertEqual(props["Source"]["title"][0]["text"]["content"], "New Broken")
        self.assertEqual(props["Follow-up"], {"status": {"name": "To do"}})
        self.assertEqual(props["Link"], {"url": "https://www.example.com/x"})

    def test_main_skips_without_token(self):
        os.environ.pop("NOTION_TOKEN", None)
        self.assertEqual(nfl.main(["--site", "Wicked Boston Events", "--status", self.path]), 0)

    def test_main_never_raises_on_notion_errors(self):
        os.environ["NOTION_TOKEN"] = "bad"
        try:
            orig = nfl.run

            def boom(*a, **k):
                raise RuntimeError("Notion down")
            nfl.run = boom
            self.assertEqual(nfl.main(["--site", "Wicked Boston Events", "--status", self.path]), 0)
        finally:
            nfl.run = orig
            os.environ.pop("NOTION_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
