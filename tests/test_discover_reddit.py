"""scripts/discover_reddit.py: Reddit links -> uncovered venue/organizer leads (offline, no API)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))  # after the repo, so scripts/ never shadows tests/

import discover_reddit as R  # noqa: E402


def post(pid, title="", selftext="", url="", comments=0, author="someone", removed=None):
    return {"kind": "t3", "data": {"id": pid, "title": title, "selftext": selftext, "author": author,
                                   "url_overridden_by_dest": url, "num_comments": comments,
                                   "permalink": f"/r/nyc/comments/{pid}/x/", "created_utc": 1764460800,
                                   "removed_by_category": removed}}


def listing(*children):
    return {"kind": "Listing", "data": {"children": list(children)}}


def comment(body, *replies):
    return {"kind": "t1", "data": {"body": body, "replies": listing(*replies) if replies else ""}}


DUMP = {
    "listings": [{"sub": "nyc", "listing": listing(
        post("a1", "Free jazz tonight", "Details at https://smallbasementjazz.nyc/calendar and "
             "https://www.eventbrite.com/o/basement-sessions-98765432101"),
        post("a2", "Photo of a bridge", url="https://i.imgur.com/x.jpg"),
        post("a3", "Deleted", "https://deleted-venue.com/", author="[deleted]"),
        post("a4", "What's happening this weekend?", comments=12),
    )}],
    "threads": [{"sub": "nyc", "thread": [
        listing(post("a4", "What's happening this weekend?", comments=12)),
        listing(comment("Go to https://smallbasementjazz.nyc/ !",
                        comment("Also [this](https://lu.ma/brooklyn-makers) and https://lu.ma/x7k2ab9d")),
                comment("Sold out: https://www.eventbrite.com/e/big-show-tickets-12345678901?aff=reddit"),
                comment("https://dice.fm/venue/tiny-room-xk9z and https://instagram.com/somebar")),
    ]}],
}


class ExtractTest(unittest.TestCase):
    def test_links_keep_only_urls_and_post_ids(self):
        found = R.links(DUMP)
        urls = [u for u, *_ in found]
        self.assertIn("https://smallbasementjazz.nyc/calendar", urls)
        self.assertTrue(any("lu.ma/brooklyn-makers" in u for u in urls))
        self.assertFalse(any("deleted-venue" in u for u in urls), "deleted posts are skipped")
        for row in found:
            self.assertEqual(len(row), 5)  # url, sub, post id, permalink, created: no text, no usernames
            self.assertNotIn("someone", json.dumps(row))

    def test_pick_threads_wants_event_titles_with_comments(self):
        picked = [p["id"] for _, p in R.pick_threads(DUMP["listings"])]
        self.assertEqual(picked, ["a4"])

    def test_lead_for(self):
        self.assertEqual(R.lead_for("https://www.eventbrite.com/o/basement-sessions-98765432101")[:2],
                         ("eventbrite_organizer", "98765432101"))
        self.assertEqual(R.lead_for("https://www.eventbrite.com/e/big-show-tickets-12345678901?aff=x")[:2],
                         ("eventbrite_event", "12345678901"))
        self.assertEqual(R.lead_for("https://dice.fm/venue/tiny-room-xk9z")[:2], ("dice_venue", "tiny-room-xk9z"))
        self.assertEqual(R.lead_for("https://lu.ma/brooklyn-makers)")[:2], ("luma_calendar", "brooklyn-makers"))
        self.assertIsNone(R.lead_for("https://lu.ma/x7k2ab9d"), "a single Luma event isn't a calendar")
        self.assertEqual(R.lead_for("https://smallbasementjazz.nyc/calendar")[:2], ("site", "smallbasementjazz.nyc"))
        for skip in ("https://instagram.com/somebar", "https://i.imgur.com/x.jpg", "https://www.reddit.com/r/nyc",
                     "https://dice.fm/event/abc", "https://nycfunevents.com/today/"):
            self.assertIsNone(R.lead_for(skip), skip)
        self.assertEqual(R.lead_for("https://www.google.com/url?q=https://venue.example.org/events")[:2],
                         ("site", "example.org"))


class RankTest(unittest.TestCase):
    def test_uncovered_leads_ranked_by_posts(self):
        leads = R.rank(R.links(DUMP), {"eventbrite_organizer": {"98765432101"}})
        keys = [(L["kind"], L["key"]) for L in leads]
        self.assertEqual(keys[0], ("site", "smallbasementjazz.nyc"))  # two different posts
        self.assertEqual(leads[0]["posts"], 2)
        self.assertEqual(leads[0]["mentions"], 2)
        self.assertEqual(len(leads[0]["permalinks"]), 2)
        self.assertTrue(all(u.startswith("https://www.reddit.com/r/") for u in leads[0]["permalinks"]))
        self.assertNotIn(("eventbrite_organizer", "98765432101"), keys, "already followed")
        self.assertIn(("dice_venue", "tiny-room-xk9z"), keys)
        self.assertIn(("eventbrite_event", "12345678901"), keys)

    def test_known_sites_and_listed_events_are_skipped(self):
        known = {"site": {"smallbasementjazz.nyc"},
                 "event_url": {"https://www.eventbrite.com/e/big-show-tickets-12345678901"}}
        keys = {(L["kind"], L["key"]) for L in R.rank(R.links(DUMP), known)}
        self.assertNotIn(("site", "smallbasementjazz.nyc"), keys)
        self.assertNotIn(("eventbrite_event", "12345678901"), keys)

    def test_min_posts(self):
        leads = R.rank(R.links(DUMP), {}, min_posts=2)
        self.assertEqual([L["key"] for L in leads], ["smallbasementjazz.nyc"])


class CoveredTest(unittest.TestCase):
    def test_reads_sources_organizers_and_calendar(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "eventbrite_organizers.json"), "w") as f:
                json.dump({"sources": [{"id": "111"}], "excluded": [{"id": "222"}]}, f)
            with open(os.path.join(d, "discovered_sources.json"), "w") as f:
                json.dump({"pending": [{"url": "https://pending-venue.com/events"}]}, f)
            with open(os.path.join(d, "events.json"), "w") as f:
                json.dump({"venues": [{"events": [{"url": "https://dice.fm/event/xyz?ref=1"}]}]}, f)
            fake = mock.Mock(_ALL_VENUES=[{"name": "A", "url": "https://www.known-venue.com/calendar"},
                                          {"name": "B", "url": "https://dice.fm/venue/known-room"}])
            k = R.covered(root=d, scrapers_mod=fake)
        self.assertTrue({"known-venue.com", "pending-venue.com"} <= k["site"])
        self.assertEqual(k["eventbrite_organizer"], {"111", "222"})
        self.assertIn("known-room", k["dice_venue"])
        self.assertIn("https://dice.fm/event/xyz", k["event_url"])


class MainTest(unittest.TestCase):
    def test_offline_run_writes_report(self):
        with tempfile.TemporaryDirectory() as d:
            dump = os.path.join(d, "dump.json")
            with open(dump, "w") as f:
                json.dump(DUMP, f)
            md, js = os.path.join(d, "r.md"), os.path.join(d, "r.json")
            with mock.patch.object(R, "covered", return_value={}):
                self.assertEqual(R.main(["--from-json", dump, "--report", md, "--json-out", js]), 0)
            with open(md) as f:
                text = f.read()
            self.assertIn("smallbasementjazz.nyc", text)
            self.assertIn("Reddit is evidence only", text)
            self.assertNotIn("Free jazz tonight", text, "post titles aren't kept")
            with open(js) as f:
                self.assertEqual(json.load(f)[0]["key"], "smallbasementjazz.nyc")

    def test_needs_api_credentials(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(R.main(["--report", os.devnull, "--json-out", os.devnull]), 2)


class FakeNotion:
    rows = []
    calls = []

    def __init__(self, token, session=None, pause=0.35):
        pass

    def query_all(self, database_id, filter_=None):
        FakeNotion.calls.append(("query", filter_))
        return FakeNotion.rows

    def call(self, method, path, body=None):
        FakeNotion.calls.append((method, path, body))
        return {}


class NotionTest(unittest.TestCase):
    def setUp(self):
        FakeNotion.calls = []
        FakeNotion.rows = [{"id": "page-1", "properties": {"Key": {"rich_text": [
            {"plain_text": "site:smallbasementjazz.nyc"}]}}}]

    def test_adds_new_rows_and_updates_existing_without_touching_status(self):
        leads = R.rank(R.links(DUMP), {})
        with mock.patch("notion_failure_log.Notion", FakeNotion):
            added, updated = R.to_notion(leads, "tok", "db", today="2026-11-30")
        self.assertEqual((added, updated), (len(leads) - 1, 1))
        self.assertEqual(FakeNotion.calls[0][1]["select"]["equals"], R.SITE_NAME)
        patch = [c for c in FakeNotion.calls if c[0] == "PATCH"][0]
        self.assertEqual(patch[1], "/pages/page-1")
        self.assertNotIn("Status", patch[2]["properties"])
        self.assertNotIn("First seen", patch[2]["properties"])
        self.assertEqual(patch[2]["properties"]["Posts"]["number"], 2)
        self.assertTrue(patch[2]["properties"]["Reddit post 1"]["url"].startswith("https://www.reddit.com/r/"))
        posts = [c for c in FakeNotion.calls if c[0] == "POST"]
        props = posts[0][2]["properties"]
        self.assertEqual(posts[0][2]["parent"], {"database_id": "db"})
        self.assertEqual(props["Status"]["select"]["name"], "New")
        self.assertEqual(props["First seen"]["date"]["start"], "2026-11-30")
        self.assertIn(props["Kind"]["select"]["name"], set(R._KIND_LABEL.values()))
        self.assertIsNone(props["Reddit post 2"]["url"])

    def test_max_new(self):
        FakeNotion.rows = []
        with mock.patch("notion_failure_log.Notion", FakeNotion):
            added, _ = R.to_notion(R.rank(R.links(DUMP), {}), "tok", "db", max_new=2)
        self.assertEqual(added, 2)

    def test_notion_flag_needs_token(self):
        with tempfile.TemporaryDirectory() as d:
            dump = os.path.join(d, "dump.json")
            with open(dump, "w") as f:
                json.dump({**DUMP, "errors": ["r/gone: HTTPError"]}, f)
            md = os.path.join(d, "r.md")
            with mock.patch.object(R, "covered", return_value={}), mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(R.main(["--from-json", dump, "--report", md, "--json-out", os.devnull,
                                         "--notion"]), 2)
            with open(md) as f:
                self.assertIn("Couldn't read: r/gone", f.read())


if __name__ == "__main__":
    unittest.main()
