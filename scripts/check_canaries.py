#!/usr/bin/env python3
"""Look for our canary listings (canary_events.json) on other sites. A hit means that site copied
listings from our pages: none of the canaries exists anywhere else.

    python3 scripts/check_canaries.py https://example.com/events https://example.com/api/events.json

Each URL is fetched once and searched for every canary's title, venue and /go/<token>/ link.
Requests are spaced a second apart. (Same check as nyc_events scripts/check_canaries.py, without its
built-in NYC-only Locale lookup.)
"""
import json
import os
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def load_canaries():
    with open(os.path.join(ROOT, "canary_events.json"), encoding="utf-8") as f:
        return json.load(f)["canaries"]


def needles(c):
    return [c["title"].lower(), c["venue"].lower(), f"/go/{c['token']}/"]


def find_hits(text, canaries):
    low = (text or "").lower()
    return [(c["token"], n) for c in canaries for n in needles(c) if n in low]


def check_url(url, canaries):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
    return [(token, needle, url) for token, needle in find_hits(r.text, canaries)]


def main(urls):
    if not urls:
        raise SystemExit(__doc__)
    canaries = load_canaries()
    hits = []
    for i, url in enumerate(urls):
        if i:
            time.sleep(1)
        try:
            hits.extend(check_url(url, canaries))
        except requests.RequestException as exc:
            print(f"Could not fetch {url}: {exc}")
    for token, needle, where in hits:
        print(f"CANARY {token} ({needle!r}) found at {where}")
    if not hits:
        print("No canary listings found anywhere checked.")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
