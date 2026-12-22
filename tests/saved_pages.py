"""Saved copies of other sites' pages, so no test depends on somebody else's site being up.

The scrape runs this suite before it scrapes and deploys, so a test that read a venue's live page
stopped the whole site when that page went away. Such a test now reads tests/data/pages/ (saved
Dec 22 2026, cut down to the parts the reader looks at; index.json maps each address to its file):

    @saved_pages()                  # keeps the test module's own clock
    @saved_pages(clock="saved")     # runs scrapers.py at the moment the pages were saved
    def test_middlesex_lounge(self): ...

An address that isn't saved fails the test by name, even where the scraper swallows the error.

The same tests can still be pointed at the real sites, by hand and never before a deploy:
    python scripts/check_live_sources.py
"""
import contextlib
import datetime as _dt
import functools
import json
import os
from unittest import mock

import requests

PAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pages")
LIVE = os.environ.get("LIVE_PAGES") == "1"

with open(os.path.join(PAGES_DIR, "index.json"), encoding="utf-8") as _f:
    _INDEX = json.load(_f)
SAVED_AT = _dt.datetime.fromisoformat(_INDEX["saved"])


class _SavedDatetime(_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        n = SAVED_AT.astimezone(tz)
        return cls.combine(n.date(), n.timetz() if tz else n.time())

    @classmethod
    def today(cls):
        return cls.now()


class _SavedDate(_dt.date):
    @classmethod
    def today(cls):
        return SAVED_AT.astimezone(_dt.timezone(_dt.timedelta(hours=-5))).date()


def _entry(method, url):
    key = f"{method.upper()} {url}"
    if key in _INDEX["pages"]:
        return _INDEX["pages"][key]
    # "?sessionId=*" in the index: the reader makes up a new value on every request
    return next((v for k, v in _INDEX["pages"].items() if k.endswith("*") and key.startswith(k[:-1])), None)


@contextlib.contextmanager
def _replay():
    import scrapers
    missing = []

    def request(_session, method, url, *args, **kwargs):
        entry = _entry(method, url)
        if entry is None:
            missing.append(f"{method.upper()} {url}")
            raise requests.RequestException(f"no saved page for {method.upper()} {url}")
        if entry["status"] is None:
            raise requests.RequestException(f"{url} could not be reached when the pages were saved")
        resp = requests.Response()
        resp.status_code, resp.url = entry["status"], url
        resp.headers["Content-Type"] = entry["type"]
        resp.encoding = "utf-8"
        resp._content = b""
        if entry["file"]:
            with open(os.path.join(PAGES_DIR, entry["file"]), "rb") as f:
                resp._content = f.read()
        return resp

    # A gate of its own: a saved 403 must not mark the site as refused for the tests that follow
    with mock.patch.object(requests.Session, "request", request), \
            mock.patch.object(scrapers, "HOST_GATE", scrapers._HostGate()):
        yield
    if missing:
        raise AssertionError("not saved in tests/data/pages/index.json: " + ", ".join(sorted(set(missing))))


def saved_pages(clock=None):
    def decorate(test):
        @functools.wraps(test)
        def run(*args, **kwargs):
            import scrapers
            with contextlib.ExitStack() as stack:
                if clock == "saved":
                    # Live, the sites answer for the real date (Boston FAC's booking API rejects
                    # a request signed days in the past)
                    dt, d = (_dt.datetime, _dt.date) if LIVE else (_SavedDatetime, _SavedDate)
                    stack.enter_context(mock.patch.object(scrapers, "datetime", dt))
                    stack.enter_context(mock.patch.object(scrapers, "date", d))
                if not LIVE:
                    stack.enter_context(_replay())
                return test(*args, **kwargs)
        run.uses_saved_pages = True
        return run
    return decorate
