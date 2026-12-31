"""scripts/home_reader.py: the Mac's polite reader for calendars that refuse GitHub's servers."""
import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock  # noqa: F401  (unittest.mock)
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import home_reader as h  # noqa: E402
import scrapers  # noqa: E402

NOW = datetime(2027, 1, 4, 18, tzinfo=timezone.utc)


def ev(days, **more):
    return {"name": f"in {days} days", "date": (NOW + timedelta(days=days)).isoformat(), **more}


def refuse(url, ua):
    raise RuntimeError("403")


class Quiet(unittest.TestCase):
    def setUp(self):
        for to in (contextlib.redirect_stdout, contextlib.redirect_stderr):
            c = to(io.StringIO())
            c.__enter__()
            self.addCleanup(c.__exit__, None, None, None)


class FakeScrapers(types.SimpleNamespace):
    """The parts of scrapers.py the reader touches, with a real gate."""

    def __init__(self):
        super().__init__(HOST_POLICY_DEFAULT=(2, 0.5), HOST_POLICY={"slow.org": (2, 9.0), "quick.org": (4, 1.0)},
                         HOST_GATE=types.SimpleNamespace(refused={}, acquire=lambda host: None, release=lambda host: None),
                         _host_of=scrapers._host_of)

    def _host_policy(self, host):
        return next((p for d, p in self.HOST_POLICY.items() if host == d or host.endswith("." + d)), self.HOST_POLICY_DEFAULT)


class Politeness(Quiet):
    def test_every_site_gets_one_request_at_a_time_and_a_gap(self):
        s = FakeScrapers()
        h.slow_down(s)
        self.assertEqual(s.HOST_POLICY_DEFAULT, (1, 5.0))
        self.assertEqual(s.HOST_POLICY, {"slow.org": (1, 9.0), "quick.org": (1, 5.0)})

    def test_robots_rules_for_everyone_only(self):
        rules, delay = h.robots_rules("User-agent: BadBot\nDisallow: /\n\nUser-agent: Other\nUser-agent: *\n"
                                      "Disallow: /private # no\nDisallow:\nAllow: /private/ok\nCrawl-delay: 10\n")
        self.assertEqual((rules, delay), ([(False, "/private"), (True, "/private/ok")], 10.0))
        self.assertTrue(h.robots_allow(rules, "https://a.org/events"))
        self.assertFalse(h.robots_allow(rules, "https://a.org/private/x"))
        self.assertTrue(h.robots_allow(rules, "https://a.org/private/ok"))

    def test_robots_wildcards(self):
        rules = [(False, "/*?format=json"), (False, "/*.pdf$")]
        self.assertFalse(h.robots_allow(rules, "https://a.org/calendar?format=json"))
        self.assertFalse(h.robots_allow(rules, "https://a.org/x.pdf"))
        self.assertTrue(h.robots_allow(rules, "https://a.org/x.pdf?y=1"))
        self.assertTrue(h.robots_allow(rules, "https://a.org/calendar"))

    def ask(self, status, text=""):
        s = FakeScrapers()
        h.ask_robots(s, "https://www.quick.org/events", "ua", get=lambda *a, **k: types.SimpleNamespace(status_code=status, text=text))
        return s

    def test_robots_answers(self):
        self.assertEqual(self.ask(404).HOST_POLICY["quick.org"], (4, 1.0))
        self.assertEqual(self.ask(200, "User-agent: *\nCrawl-delay: 20")._host_policy("www.quick.org"), (4, 20.0))
        for status, text in ((503, ""), (200, "User-agent: *\nDisallow: /events")):
            with self.assertRaises(RuntimeError):
                self.ask(status, text)


class Taking(Quiet):
    def test_a_refusal_the_reader_swallowed_keeps_the_old_copy(self):
        s, old = FakeScrapers(), {"A": {"fetched_at": "x", "events": [1, 2]}}

        def partial(url, ua):
            s.HOST_GATE.refused["a.org"] = "403"
            return [ev(1)]
        with unittest.mock.patch.object(h, "ask_robots"):
            snap, failed = h.take(old, {"A": ("https://a.org/x", partial)}, now=NOW, scrapers=s)
        self.assertEqual((snap, failed), (old, ["A"]))

    def test_undated_events_stay_while_they_run(self):
        events = [{"name": "on", "date": None, "ends": "2027-02-01"}, {"name": "over", "date": None, "ends": "2026-12-01"}, {"name": "?", "date": None}]
        snap, _ = h.take({}, {"A": ("u", lambda url, ua: events)}, now=NOW)
        self.assertEqual([e["name"] for e in snap["A"]["events"]], ["on"])

    def test_due_reads_only_old_or_missing_copies(self):
        fresh, stale = [{"fetched_at": (NOW - timedelta(days=d)).isoformat(), "events": [d]} for d in (1, 3)]
        asked = []

        def reader(url, ua):
            asked.append(url)
            return [ev(2)]
        snap, _ = h.take({"A": fresh, "B": stale}, {n: (n, reader) for n in "ABC"}, now=NOW, due_only=True)
        self.assertEqual(sorted(asked), ["B", "C"])
        self.assertEqual(snap["A"], fresh)

    def test_each_source_is_saved_as_it_is_read(self):
        saved = []
        h.take({}, {"A": ("u", lambda url, ua: [ev(1)]), "B": ("u", refuse), "C": ("u", lambda url, ua: [ev(1)])},
               now=NOW, save=lambda snap: saved.append(list(snap)), workers=1)
        self.assertEqual(saved, [["A"], ["A", "C"]])

    def test_sites_take_turns(self):
        """With a real gate, two sites' requests interleave, and one site's keep their distance."""
        gate, calls, lock = scrapers._HostGate(), [], threading.Lock()

        def reader(url, ua):
            for _ in range(3):
                gate.acquire(url)
                with lock:
                    calls.append((url, time.monotonic()))
                gate.release(url)
            return [ev(1)]
        with unittest.mock.patch.object(scrapers, "HOST_POLICY_DEFAULT", (1, 0.2)):
            h.take({}, {"A": ("a.org", reader), "B": ("b.org", reader)}, now=NOW)
        self.assertEqual({u for u, _ in calls[:2]}, {"a.org", "b.org"})
        for site in ("a.org", "b.org"):
            t = [at for u, at in calls if u == site]
            self.assertTrue(all(b - a >= 0.15 for a, b in zip(t, t[1:])), t)


class File(Quiet):
    def test_run_writes_and_reports_failures(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(h, "ask_robots"):
            path, s = os.path.join(d, "copy.json"), FakeScrapers()
            s.UA_CHROME = "ua"
            soon = {"name": "x", "date": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()}
            code = h.run(path, {"A": ("https://a.org", lambda u, a: [soon]), "B": ("https://b.org", refuse)}, s,
                         lambda name: contextlib.nullcontext(), keep_days=40)
            self.assertEqual(code, 1)
            self.assertEqual(list(h.load(path)), ["A"])


if __name__ == "__main__":
    unittest.main()
