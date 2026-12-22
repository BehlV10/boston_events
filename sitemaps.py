"""The sitemaps, with a true "last changed" date for every page.

sitemap.xml is an index: one file per kind of page (guides, places, events). Search Console's page
indexing report can be filtered by sitemap, so it shows how many guides Google has taken in next to
how many event pages, instead of one number for thousands of pages.

Google only uses <lastmod> when it is consistently right. The site is rebuilt several times a day, and
stamping every page with the build time says "all 8,600 pages changed", which teaches it to ignore the
dates. So each page's date moves only when what search reads on it changes (fingerprint: title,
description and structured data; a layout change doesn't count). The dates live in STATE_FILE on the
site itself: each build reads the published copy, carries the dates over, and ships a new one.

This file is the same in nyc_events and boston_events.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from html import escape

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = "sitemap_dates.json"
_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_HEAD = [re.compile(p, re.S | re.I) for p in (
    r"<title>(.*?)</title>", r'<meta name="description" content="([^"]*)"',
    r'<script type="application/ld\+json">(.*?)</script>')]


def _get(url):
    import requests

    return requests.get(url, timeout=15)


def fingerprint(html):
    """A short hash of what search engines read on a page. Pages with no structured data use their text."""
    parts = [m for pattern in _HEAD for m in pattern.findall(html)]
    if "application/ld+json" not in html:
        text = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
        parts.append(" ".join(re.sub(r"<[^>]+>", " ", text).split()))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def published_dates(base_dir, site_url):
    """{path: [fingerprint, date or None]} as published now. {} when the site has none yet, None when it
    couldn't be read. Only a build in the repo folder looks: tests write to temporary folders."""
    if os.path.abspath(base_dir) != ROOT:
        return {}
    try:
        resp = _get(f"{site_url.rstrip('/')}/{STATE_FILE}")
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        dates = resp.json()
        return dates if isinstance(dates, dict) else None
    except Exception as exc:  # noqa: BLE001 - dates are a hint to crawlers; never block the build
        print(f"Warning: couldn't read {STATE_FILE}: {exc}")
        return None


def page_dates(base_dir, paths, published, now=None):
    """{path: [fingerprint, date or None]} for the pages just written. A page keeps its date while its
    fingerprint is the same. With no published copy to compare with (None), the date is unknown: None,
    and the page goes without a lastmod until it next changes."""
    now = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    dates = {}
    for path in paths:
        try:
            with open(os.path.join(base_dir, path, "index.html"), encoding="utf-8") as f:
                mark = fingerprint(f.read())
        except OSError:
            continue
        old = (published or {}).get(path)
        if isinstance(old, list) and len(old) == 2 and old[0] == mark:
            dates[path] = old
        else:
            dates[path] = [mark, None if published is None else now]
    return dates


def _urlset(site_url, paths, dates):
    rows = []
    for path in paths:
        date = (dates.get(path) or [None, None])[1]
        mod = f"<lastmod>{escape(date)}</lastmod>" if date else ""
        rows.append(f"  <url><loc>{escape(site_url + '/' + path)}</loc>{mod}</url>\n")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="{_NS}">\n{"".join(rows)}</urlset>\n'


def write_sitemaps(base_dir, site_url, groups, now=None):
    """groups: {"guides": [path, ...], "events": [...]}, paths relative to the site ("" is the home page).
    Call it after the pages are written. Returns the files written."""
    site_url = site_url.rstrip("/")
    groups = {name: list(dict.fromkeys(paths)) for name, paths in groups.items() if paths}
    published = published_dates(base_dir, site_url)
    dates = page_dates(base_dir, [p for paths in groups.values() for p in paths], published, now)
    files, index = {}, []
    for name, paths in groups.items():
        files[f"sitemap-{name}.xml"] = _urlset(site_url, paths, dates)
        newest = max((dates[p][1] for p in paths if p in dates and dates[p][1]), default=None)
        mod = f"<lastmod>{newest}</lastmod>" if newest else ""
        index.append(f"  <sitemap><loc>{escape(site_url)}/sitemap-{name}.xml</loc>{mod}</sitemap>\n")
    # The index is written last, so it never names a file that isn't there
    files["sitemap.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="{_NS}">\n'
                            f'{"".join(index)}</sitemapindex>\n')
    files[STATE_FILE] = json.dumps(dates, separators=(",", ":"), sort_keys=True)
    written = []
    for name, content in files.items():
        path = os.path.join(base_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(path)
    changed = sum(1 for p, d in dates.items() if (published or {}).get(p) != d)
    print(f"Sitemaps: {len(dates)} pages in {len(groups)} files, {changed} new or changed")
    return written


def live_urls(site_url):
    """Every page URL in the published sitemaps. Raises when one can't be read."""
    def locs(url):
        resp = _get(url)
        resp.raise_for_status()
        return resp.text, re.findall(r"<loc>([^<]+)</loc>", resp.text)

    text, found = locs(f"{site_url.rstrip('/')}/sitemap.xml")
    if "<sitemapindex" in text:
        found = [u for child in found for u in locs(child)[1]]
    return set(found)
