"""Cached og:image / twitter:image lookup for featured /markets-festivals/ cards that arrive
without an image from their source scraper.

Modeled after film_posters.py: results (including misses) are saved to market_images.json so
each URL is fetched at most once; misses are retried after RETRY_DAYS. Only HTTP 200 pages are
accepted, and obvious logos/icons/SVGs are skipped so cards keep their emoji placeholder rather
than showing a broken or generic site logo.
"""
import json
import os
import re
from datetime import date, timedelta
from urllib.parse import urljoin

import requests

CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "market_images.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; WickedBostonEvents/1.0; +https://www.wickedbostonevents.com/)"}
MAX_LOOKUPS = 20
RETRY_DAYS = 14
TIMEOUT = 8

_META_PATTERNS = (
    re.compile(r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image(?::secure_url)?["\']', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image(?::src)?["\']', re.I),
)
_SKIP_IMG_RE = re.compile(r"(?i)(?:favicon|sprite|spacer|pixel|1x1|\.svg(?:\?|$)|/logo[-_.]|notag)")

_cache = None


def _load_cache():
    global _cache
    if _cache is not None:
        return _cache
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
            _cache = data if isinstance(data, dict) else {}
    except Exception:
        _cache = {}
    return _cache


def _save_cache(cache):
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, sort_keys=True)
    except Exception:
        pass


def extract_meta_image(html, base_url=""):
    """Return the first usable og:image / twitter:image URL from HTML, or ''."""
    if not html:
        return ""
    for rx in _META_PATTERNS:
        m = rx.search(html)
        if not m:
            continue
        raw = m.group(1).strip().replace("&amp;", "&")
        if not raw or raw.startswith("data:"):
            continue
        url = urljoin(base_url, raw) if base_url else raw
        if not url.startswith(("http://", "https://")):
            continue
        if _SKIP_IMG_RE.search(url):
            continue
        return url
    return ""


# Boston Theatre Scene (Calderwood, Huntington) pages carry no og:image, only the show picture in the page
_BTS_IMG_RE = re.compile(r'<img[^>]+src="(https://images\.bostontheatrescene\.com/uploads/[^"?]+)')


def extract_page_image(html):
    """A show picture from the page body, for sites whose pages carry no og:image (Boston Theatre Scene)."""
    for m in _BTS_IMG_RE.finditer(html or ""):
        if not _SKIP_IMG_RE.search(m.group(1)) and "thumbnail" not in m.group(1).lower():
            return m.group(1)
    return ""


def _fetch_og_image(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        if resp.status_code != 200:
            return ""
        return extract_meta_image(resp.text[:120_000], base_url=resp.url or url) or extract_page_image(resp.text[:120_000])
    except Exception:
        return ""


def cached_image(url):
    """Return a previously cached image URL for `url`, or '' without making network requests."""
    if not url or not isinstance(url, str):
        return ""
    entry = _load_cache().get(url)
    return entry.get("image") or "" if isinstance(entry, dict) else ""


def fill_featured_images(cards, fetch=True):
    """Populate missing `image` fields on featured market card dicts in place using cache + og:image."""
    cache = _load_cache()
    today_iso = date.today().isoformat()
    cutoff = (date.today() - timedelta(days=RETRY_DAYS)).isoformat()
    lookups = 0
    dirty = False

    for c in cards:
        if c.get("image"):
            continue
        url = next((u for _, u in (c.get("times") or []) if u and u.startswith("http")), "")
        if not url:
            continue
        entry = cache.get(url)
        if isinstance(entry, dict):
            if entry.get("image"):
                c["image"] = entry["image"]
                continue
            if (entry.get("checked") or "") >= cutoff:
                continue
        if not fetch or lookups >= MAX_LOOKUPS:
            continue
        lookups += 1
        img = _fetch_og_image(url)
        cache[url] = {"image": img, "checked": today_iso}
        dirty = True
        if img:
            c["image"] = img

    if dirty:
        _save_cache(cache)
    return cards
