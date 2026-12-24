#!/usr/bin/env python3
"""Get a built site ready for Cloudflare Pages: plant the canary listings, then take the bulk data and
the source lists out. Also adds tally.js, the anonymous click totals, to every page.

Canaries (canary_events.json): made-up weekly listings, one hidden card per matching day in index.html,
deferred_days.html and days/*.html, and in /redesign/'s. Each sits inside its own <template>: browsers keep template contents inert
(never rendered, never matched by the page's querySelectorAll, so no counts or map pins), while a
scraper parsing the HTML reads an ordinary event card. (<noscript> is not enough: the homepage clones
its days from a <template>, where noscript contents become live elements.) Its link
is a unique /go/<token>/ address on our domain. If a canary turns up elsewhere, the listings were
copied from our pages: scripts/check_canaries.py looks.

The pages carry everything a visitor needs (each page's HTML, plus the small shows.json / week.json /
areas.json files hub and neighborhood pages load). What stays private:

- events.json and api/v1/: the whole dataset in one download. The MCP connector
  (mcp.nycfunevents.com, city "boston") serves the same day files from Workers KV, so Claude and other
  assistants still get every listing. Same policy as nyc_events #386.
- The lists of what we scrape (discovered venue calendars, Eventbrite organizers, Meetup groups,
  venue pins, snapshots of other sites): a map of the crawl for anyone copying it.

Used by .github/workflows/scrape.yml and ~/sites-ops/daily.sh right after the rsync into the deploy folder.

    python3 scripts/prepare_deploy.py <deploy-dir>
"""
import fnmatch
import hashlib
import html
import json
import os
import re
import shutil
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://www.wickedbostonevents.com"

PRIVATE_DIRS = ["api"]

# Root-level files only (a hub's shows.json is not touched).
PRIVATE_FILES = [
    "events.json",
    "editor_desk.json",
    "*discovered_sources.json",
    "*eventbrite_organizers.json",
    "*meetup_groups.json",
    "local_sources.json",
    "partiful_sources.json",
    "posh_snapshot.json",
    "serpapi_showtimes.json",
    "suggested_venues.json",
    "community_events.json",
    "luckyseat_shows.json",
    "roundup_news.json",
    "theater_deals.json",
    "featured_images.json",
    "market_images.json",
    "film_posters.json",
    "camps.json",
    "mbta_stations.json",
    "affiliates.json",
    "after_3days.json",
    "before_3days.json",
    "canary_events.json",
]


def load_canaries(path=os.path.join(ROOT, "canary_events.json")):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("canaries") or []
    except (OSError, ValueError):
        return []


def _clock(hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def canary_card(c, cat, bucket):
    e = html.escape
    price = f'<span class="price{" free" if c["price"].lower() == "free" else ""}">{e(c["price"])}</span>'
    h, m = (int(x) for x in c["time"].split(":"))
    return (f'<template><li class="event" data-cat="{e(cat)}" data-bucket="{e(bucket)}" '
            f'data-venue="{e(c["venue"])}" data-city="{e(c["city"])}" data-recur="weekly" data-time-mins="{h * 60 + m}">'
            f'<div class="when">{_clock(c["time"])}</div><div class="what">'
            f'<a href="{SITE}/go/{e(c["token"])}/" rel="nofollow noopener" target="_blank">{e(c["title"])}</a>'
            f'<div class="venue-tag">{price} · <span class="venue-link">{e(c["venue"])}</span></div></div></li></template>')


_DAY_RE = re.compile(r'<section class="day[^"]*" data-date="(\d{4}-\d{2}-\d{2})"')
# Boston cards carry data-id first, so match data-cat / data-bucket anywhere in the opening tag.
_LI_RE = re.compile(r'<li class="event"[^>]*? data-cat="([^"]*)"[^>]*? data-bucket="([^"]*)"')


def plant_canaries(text, canaries):
    """Add each canary to the day sections that fall on its weekday, at the top of the first bucket of
    its borough. Returns (new text, number planted)."""
    if not canaries:
        return text, 0
    starts = [(m.start(), m.group(1)) for m in _DAY_RE.finditer(text)]
    if not starts:
        return text, 0
    out, last, planted = [], 0, 0
    for i, (pos, day) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        section = text[pos:end]
        wd = date.fromisoformat(day).weekday()
        for c in (c for c in canaries if c.get("weekday") == wd):
            m_city = re.search(r'<div class="city-section" data-city="%s">' % re.escape(c["city"]), section)
            if not m_city:
                continue
            m_ul = re.compile(r"<ul>").search(section, m_city.end())
            m_li = _LI_RE.search(section, m_ul.end()) if m_ul else None
            if not m_li:
                continue
            card = canary_card(c, html.unescape(m_li.group(1)), html.unescape(m_li.group(2)))
            section = section[:m_ul.end()] + card + section[m_ul.end():]
            planted += 1
        out.append(text[last:pos])
        out.append(section)
        last = end
    out.append(text[last:])
    return "".join(out), planted


def _day_pages(root):
    trial = os.path.join(root, "redesign")   # trial & staging pages carry every listing too
    for folder in (root, trial, os.path.join(trial, "today"), os.path.join(root, "staging")):
        if os.path.isdir(folder):
            yield from _folder_day_pages(folder)


def _folder_day_pages(root):
    for name in sorted(os.listdir(root)):
        if name == "index.html" or re.fullmatch(r"deferred_days(_\d+)?\.html", name):
            yield os.path.join(root, name)
    days = os.path.join(root, "days")
    if os.path.isdir(days):
        for name in sorted(os.listdir(days)):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.html", name):
                yield os.path.join(days, name)


def plant(root, canaries=None):
    canaries = load_canaries() if canaries is None else canaries
    total = 0
    for path in _day_pages(root):
        with open(path, encoding="utf-8") as f:
            text, n = plant_canaries(f.read(), canaries)
        if n:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            total += n
    return total


TALLY_SRC = '<script defer src="/tally.js?v='


def add_tally(root):
    """Load tally.js (the anonymous click totals, see /privacy/) on every full page. Done here, not in each
    page's template, so only the published site counts: test builds, /staging/ and backup copies don't. The address carries a
    version, since browsers keep a script for hours and would go on running the old one after a change."""
    with open(os.path.join(root, "tally.js"), "rb") as f:
        tag = TALLY_SRC + hashlib.sha256(f.read()).hexdigest()[:10] + '"></script>'
    n = 0
    for folder, dirs, names in os.walk(root):
        if folder == root and "staging" in dirs:
            dirs.remove("staging")
        for name in names:
            if not name.endswith(".html"):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            i = text.rfind("</body>")
            if i < 0 or TALLY_SRC in text:   # day fragments have no </body>
                continue
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text[:i] + tag + "\n" + text[i:])
            n += 1
    return n


def prune(root):
    removed = []
    for d in PRIVATE_DIRS:
        path = os.path.join(root, d)
        if os.path.isdir(path):
            shutil.rmtree(path)
            removed.append(d + "/")
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if os.path.isfile(path) and any(fnmatch.fnmatch(name, pat) for pat in PRIVATE_FILES):
            os.remove(path)
            removed.append(name)
    return removed


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        raise SystemExit(__doc__)
    print(f"Canary listings planted: {plant(sys.argv[1])}")
    print(f"Pages with click totals: {add_tally(sys.argv[1])}")
    gone = prune(sys.argv[1])
    print(f"Kept out of the deploy ({len(gone)}): {', '.join(gone) or 'nothing'}")
