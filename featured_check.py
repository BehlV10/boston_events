"""Check ticket availability for the top 20 featured candidates of the next few days.

Runs near the end of scrape_all() (after eventbrite_check and price enrichment) so that any top
candidate whose ticket page says sold out is marked `sold_out = True` before the HTML is built:
- picks_strip.py, best.py and picks.py automatically leave it out of the featured recommendations,
- template.py still lists it in the normal schedule with the "Sold out" (or "Waitlist") badge.

Fails open on timeouts, bot walls, or ambiguous pages so a live event is never falsely hidden.
The same file can be shared with boston_events.
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urlparse

DAYS = 3            # check today + next 2 days
TOP = 20            # top candidates per day
TTL = 3 * 3600      # re-check a URL after 3 hours
WORKERS = 6
TIMEOUT = 10
BUDGET_SECS = 45

_SKIP_HOSTS = (
    "eventbrite.com",   # already checked via Eventbrite's batch API in eventbrite_check.py
    "meetup.com",
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "youtube.com",
    "x.com",
    "twitter.com",
    "example.com",
    "example.org",
)

_JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_STRIP_NOISE_RE = re.compile(r"<(?:script|style|noscript|svg|nav|header|footer)\b[^>]*>.*?</(?:script|style|noscript|svg|nav|header|footer)>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")

_SOLD_OUT_PHRASE_RE = re.compile(
    r"\b(?:this (?:event|show|performance|screening|concert) is )?sold\s*out\b"
    r"|\bno tickets (?:left|available|remaining)\b"
    r"|\ball tickets (?:have been |are )?(?:sold|claimed)\b",
    re.I,
)
_WAITLIST_RE = re.compile(r"\b(?:join (?:the )?waitlist|waitlist(?: only)?|waiting list)\b", re.I)
_BUY_CTA_RE = re.compile(
    r"\b(?:buy tickets?|get tickets?|purchase tickets?|reserve tickets?|select seats?|add to cart|order tickets?|register now|tickets? from \$)\b",
    re.I,
)
_JSON_SOLDOUT_RE = re.compile(r'"(?:soldOut|isSoldOut|sold_out)"\s*:\s*true\b|"status"\s*:\s*"(?:SOLD_OUT|SOLDOUT)"')
_JSON_AVAILABLE_RE = re.compile(r'"(?:soldOut|isSoldOut|sold_out)"\s*:\s*false\b|"has_available_tickets"\s*:\s*true\b|"availability"\s*:\s*"https?://schema\.org/InStock"')


def _iter_jsonld(raw_html):
    for m in _JSONLD_RE.finditer(raw_html or ""):
        try:
            obj = json.loads(m.group(1).strip())
        except (ValueError, TypeError):
            continue
        stack = obj if isinstance(obj, list) else [obj]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                if "@graph" in item and isinstance(item["@graph"], list):
                    stack.extend(item["@graph"])
                yield item


def _check_jsonld(raw_html, event_date=None):
    """Return (sold_out, waitlist) from schema.org/Event offers, or None if inconclusive."""
    day_iso = event_date.isoformat() if event_date else None
    matched_offers = []
    fallback_offers = []
    for item in _iter_jsonld(raw_html):
        t = item.get("@type")
        types = t if isinstance(t, list) else [t]
        if not any(isinstance(x, str) and "event" in x.lower() for x in types):
            continue
        offers = item.get("offers")
        if not offers:
            continue
        offer_list = offers if isinstance(offers, list) else [offers]
        offer_list = [o for o in offer_list if isinstance(o, dict) and o.get("availability")]
        if not offer_list:
            continue
        start = str(item.get("startDate") or "")[:10]
        if day_iso and start == day_iso:
            matched_offers.extend(offer_list)
        elif not start or not day_iso:
            fallback_offers.extend(offer_list)
    offers = matched_offers or fallback_offers
    if not offers:
        return None
    avails = [str(o.get("availability") or "").rsplit("/", 1)[-1].lower() for o in offers]
    if any(a in ("instock", "limitedavailability", "preorder", "onlineonly") for a in avails):
        return (False, False)
    if all(a == "soldout" for a in avails):
        return (True, bool(_WAITLIST_RE.search(raw_html)))
    return None


def _date_patterns(event_date):
    if not event_date:
        return []
    month_full = event_date.strftime("%B")
    month_abbr = event_date.strftime("%b")
    day_num = event_date.day
    return [
        re.compile(rf"\b{month_full}\s+0?{day_num}\b", re.I),
        re.compile(rf"\b{month_abbr}\.?\s+0?{day_num}\b", re.I),
        re.compile(rf"\b0?{event_date.month}/0?{day_num}(?:/{event_date.year})?\b"),
    ]


def _check_date_scoped(text, event_date):
    """On multi-date pages (e.g. Dec 31 Buy Tickets, Jan 1 SOLD OUT), check right after the event's date."""
    if not event_date:
        return None
    sold_hits = 0
    buy_hits = 0
    for pat in _date_patterns(event_date):
        for m in pat.finditer(text):
            # Look at the short window right after this date mention (stopping before the next date header)
            window = text[m.end():m.end() + 120]
            if _SOLD_OUT_PHRASE_RE.search(window):
                sold_hits += 1
            if _BUY_CTA_RE.search(window):
                buy_hits += 1
    if sold_hits and not buy_hits:
        return (True, bool(_WAITLIST_RE.search(text)))
    if buy_hits:
        return (False, False)
    return None


def detect_availability(raw_html, url="", event_date=None):
    """Inspect a ticket/event page's HTML and return (sold_out, waitlist).
    Fails open -> (False, False) whenever availability is unclear."""
    if not raw_html or len(raw_html) < 80:
        return (False, False)

    # 1. Structured schema.org/Event offers (most reliable across Ticketmaster, Tixr, Squarespace, etc.)
    jl = _check_jsonld(raw_html, event_date=event_date)
    if jl is not None:
        return jl

    # 2. Embedded ticketing JSON flags (when no available/false flag is also present)
    if _JSON_SOLDOUT_RE.search(raw_html) and not _JSON_AVAILABLE_RE.search(raw_html):
        return (True, bool(_WAITLIST_RE.search(raw_html)))

    # 3. Visible main-body text (strip scripts, styles, nav, header, footer)
    cleaned = _STRIP_NOISE_RE.sub(" ", raw_html)
    text = " ".join(_TAG_RE.sub(" ", cleaned).split())
    if not text:
        return (False, False)

    # 3a. Date-scoped check first (handles multi-date pages cleanly)
    scoped = _check_date_scoped(text, event_date)
    if scoped is not None:
        return scoped

    # 3b. Single-date fallback: explicit sold-out wording and no active Buy CTA in the main content
    if _SOLD_OUT_PHRASE_RE.search(text) and not _BUY_CTA_RE.search(text):
        return (True, bool(_WAITLIST_RE.search(text)))

    return (False, False)


def _should_check_url(url):
    if not url or not url.startswith(("http://", "https://")):
        return False
    host = (urlparse(url).hostname or "").lower()
    if not host or "." not in host:
        return False
    return not any(host == h or host.endswith("." + h) for h in _SKIP_HOSTS)


def _fetch_html(url, ua):
    import scrapers as S
    r = S._SESSION.get(url, headers={"User-Agent": ua}, timeout=TIMEOUT, allow_redirects=True)
    if r.status_code != 200:
        return ""
    ctype = (r.headers.get("Content-Type") or "").lower()
    if ctype and "html" not in ctype and "json" not in ctype and "text" not in ctype:
        return ""
    return r.text[:400_000]


def _load_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def check(results, days=DAYS, top=TOP, cache_path=None, fetcher=None, budget=BUDGET_SECS):
    """Find the top `top` featured candidates for the next `days` days across `results`,
    check their ticket pages, and mark any sold-out events with `sold_out = True` (and `waitlist = True`
    when a waitlist is offered). Returns a small summary dict."""
    import best
    import event_rank
    import scrapers as S
    import template

    cache_path = cache_path or os.path.join(S.CACHE_DIR, "_featured_check.json")
    fetcher = fetcher or (lambda u: _fetch_html(u, S.UA_CHROME))

    # Build a temporary dated view using the same grouping & ranking as the homepage
    dated_all, _tba, _ongoing = template.group_by_date(results)
    dated = [(d, [e for e in evs if not e.get("film_only")]) for d, evs in dated_all]
    dated = [(d, evs) for d, evs in dated if evs][:days]
    if not dated:
        return {"checked": 0, "sold_out": 0}

    event_rank.tag(dated)
    highlights = template._load_highlights()
    is_pick = lambda e: bool(template._get_event_highlight(e, highlights))
    chosen_days = best.choose_days(dated, is_pick)

    # Map candidate (url, day) -> list of matching raw event dicts in `results`
    by_url_day = {}
    for day, evs in chosen_days:
        for e in evs[:top]:
            url = (e.get("url") or "").strip()
            if e.get("sold_out") or not _should_check_url(url):
                continue
            by_url_day.setdefault((url, day), []).append(e)

    if not by_url_day:
        return {"checked": 0, "sold_out": 0}

    now = time.time()
    cache = _load_cache(cache_path)
    # Prune stale entries (> 24h)
    cache = {k: v for k, v in cache.items() if isinstance(v, dict) and now - v.get("ts", 0) < 86400}

    to_fetch = []
    for url, day in by_url_day:
        ckey = f"{url}|{day.isoformat()}"
        cached = cache.get(ckey)
        if not cached or now - cached.get("ts", 0) >= TTL:
            to_fetch.append((url, day, ckey))

    deadline = time.monotonic() + budget
    if to_fetch:
        # Fetch each unique URL once even if it appears on multiple days
        unique_urls = list(dict.fromkeys(u for u, _d, _c in to_fetch))
        pages = {}
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {}
            for u in unique_urls:
                if time.monotonic() >= deadline:
                    break
                futs[ex.submit(fetcher, u)] = u
            for f in as_completed(futs):
                u = futs[f]
                try:
                    pages[u] = f.result() or ""
                except Exception:
                    pages[u] = ""
        for url, day, ckey in to_fetch:
            if url not in pages:
                continue
            so, wl = detect_availability(pages[url], url=url, event_date=day)
            cache[ckey] = {"sold_out": so, "waitlist": wl, "ts": now}
        _save_cache(cache_path, cache)

    # Apply sold_out flags back onto the original event dicts in `results`
    sold_keys = set()
    for (url, day), _evs in by_url_day.items():
        info = cache.get(f"{url}|{day.isoformat()}")
        if info and info.get("sold_out"):
            sold_keys.add((url, day, bool(info.get("waitlist"))))

    marked = 0
    if sold_keys:
        sold_map = {(u, d): wl for u, d, wl in sold_keys}
        for r in results:
            for e in r.get("events") or []:
                url = (e.get("url") or "").strip()
                raw_date = e.get("date") or ""
                if not url or not raw_date:
                    continue
                try:
                    when = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                except ValueError:
                    continue
                day = (when.astimezone(S.EASTERN) if when.tzinfo else when).date()
                if (url, day) in sold_map and not e.get("sold_out"):
                    e["sold_out"] = True
                    if sold_map[(url, day)]:
                        e["waitlist"] = True
                    marked += 1

    print(f"featured_check: checked {len(to_fetch)} top-{top} candidates ({len(by_url_day)} total), marked {marked} sold out")
    return {"checked": len(to_fetch), "sold_out": marked}
