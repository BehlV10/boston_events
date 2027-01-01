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

# "Sold out/unavailable" is the key to a seat map or showtime list (Coolidge Corner prints it on every film)
_SOLD_OUT_PHRASE_RE = re.compile(
    r"\bsold[\s-]*out\b(?!\s*/)(?!\s+(?:shows?|crowds?|runs?|tours?|houses?|performances?|audiences?|seasons?|every|in (?:minutes|hours|days)))"
    r"|\bno tickets (?:left|available|remaining)\b"
    r"|\ball tickets (?:have been |are )?(?:sold|claimed)\b",
    re.I,
)
# "VIP tables are sold out", "Early bird: sold out", "last year's sold out show": not the whole event
_PARTIAL_RE = re.compile(
    r"\b(?:early[\s-]?birds?|vip|tables?|tiers?|balcony|front row|first release|phase \d|presale|pre-sale|packages?|general admission|ga"
    r"|last (?:year|month|week)(?:'s|\u2019s)?|previous(?:ly)?|past|may (?:be|sell)|might|will|often|usually|once|until|if|when|before)\b[^.!?|]{0,30}$",
    re.I,
)
_WAITLIST_RE = re.compile(r"\b(?:join (?:the )?waitlist|waitlist(?: only)?|waiting list)\b", re.I)
_BUY_CTA_RE = re.compile(
    r"\b(?:buy tickets?|get tickets?|purchase tickets?|reserve tickets?|select seats?|add to cart|order tickets?|register now|tickets? from \$)\b",
    re.I,
)
_JSON_SOLDOUT_RE = re.compile(r'"(?:soldOut|isSoldOut|sold_out)"\s*:\s*true\b|"status"\s*:\s*"(?:SOLD_OUT|SOLDOUT)"')
# A link or button that sells, whatever short label it has ("Tickets", "Book now", "RSVP"). It becomes a BUY mark in the text.
_LINK_RE = re.compile(r"<(a|button)\b[^>]*>(.*?)</\1>", re.I | re.S)
_BUY_LABEL_RE = re.compile(
    r"(?:(?:buy|get|purchase|reserve|order|select|find|book)\b.{0,30}|(?:tickets?|rsvp|register|sign up|checkout|add to cart)\b.{0,20})", re.I | re.S)
_BUY_MARK = " \u27e6buy\u27e7 "
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_ANY_DATE_RE = re.compile(
    r"\b(?P<m>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\b(?!:)|\b(?P<m2>1[0-2]|0?[1-9])/(?P<d2>3[01]|[12]\d|0?[1-9])(?:/\d{2,4})?\b(?!/)", re.I)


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


def _sold_out_in(text):
    """Whether `text` says the event itself is sold out, not one ticket type or some other show."""
    return any(not _PARTIAL_RE.search(text[max(0, m.start() - 60):m.start()]) for m in _SOLD_OUT_PHRASE_RE.finditer(text))


def _can_buy(text):
    return _BUY_MARK.strip() in text or bool(_BUY_CTA_RE.search(text))


def _visible_text(raw_html):
    """The page's main text, with each link or button that sells tickets turned into a BUY mark."""
    def link(m):
        label = " ".join(_TAG_RE.sub(" ", m.group(2)).split())
        sells = _BUY_LABEL_RE.fullmatch(label) and not _SOLD_OUT_PHRASE_RE.search(label) and not _WAITLIST_RE.search(label)
        return _BUY_MARK if sells else m.group(0)
    return " ".join(_TAG_RE.sub(" ", _LINK_RE.sub(link, _STRIP_NOISE_RE.sub(" ", raw_html))).split())


def _own_text(text, event_date):
    """The part of `text` about event_date: from each mention of it to the next other date. All of it when the page
    names no other date, None when it names only other dates (a calendar or a different night's page)."""
    marks = []
    for m in _ANY_DATE_RE.finditer(text):
        month = _MONTHS.index(m["m"][:3].lower()) + 1 if m["m"] else int(m["m2"])
        marks.append((m.start(), (month, int(m["d"] or m["d2"]))))
    if not marks or not event_date:
        return text
    own = (event_date.month, event_date.day)
    days = {day for _at, day in marks}
    if own not in days:
        return None
    if len(days) == 1:
        return text
    ends = [at for at, _day in marks[1:]] + [len(text)]
    return " | ".join(text[at:end] for (at, day), end in zip(marks, ends) if day == own)


def _json_says_sold_out(raw_html, name):
    """A sold-out flag in the page's data counts only on the record with this event's name: the same flag also sits
    on single ticket types and on other events the page suggests."""
    want = re.sub(r"\W+", "", name or "").lower()
    if not want:
        return False
    for m in _JSON_SOLDOUT_RE.finditer(raw_html):
        depth, at = 0, m.start()
        for at in range(m.start() - 1, max(-1, m.start() - 5000), -1):
            depth += {"}": 1, "{": -1}.get(raw_html[at], 0)
            if depth < 0:
                break
        else:
            continue
        try:
            record = json.JSONDecoder().raw_decode(raw_html, at)[0]
        except ValueError:
            continue
        if any(re.sub(r"\W+", "", str(record.get(k) or "")).lower() == want for k in ("name", "title", "eventName")):
            return True
    return False


def detect_availability(raw_html, url="", event_date=None, name=None, several=False):
    """Inspect a ticket/event page's HTML and return (sold_out, waitlist).
    Fails open -> (False, False) whenever availability is unclear. several: the page sells more than one showtime
    that day, so only offers that cover them all can say the day is sold out."""
    if not raw_html or len(raw_html) < 80:
        return (False, False)

    # 1. Structured schema.org/Event offers (most reliable across Ticketmaster, Tixr, Squarespace, etc.)
    jl = _check_jsonld(raw_html, event_date=event_date)
    if jl is not None:
        return jl
    if several:
        return (False, False)

    text = _visible_text(raw_html)
    own = _own_text(text, event_date)
    if own is None or _can_buy(own):
        return (False, False)
    # 2. The event's own record in the page's data, or 3. the words next to its date
    if _json_says_sold_out(raw_html, name) or _sold_out_in(own):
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


def _start(e):
    """An event's start in the city's time, or None."""
    import scrapers as S
    try:
        when = datetime.fromisoformat((e.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(S.EASTERN) if when.tzinfo else when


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

    # A temporary dated view with the homepage's grouping and ranking. Only the days being checked go in: merging
    # copies over New York's whole calendar takes minutes.
    today = datetime.now(S.EASTERN).date()
    soon = []
    for r in results:
        near = [e for e in r.get("events") or [] if (when := _start(e)) and -1 <= (when.date() - today).days <= days]
        if near:
            soon.append({**r, "events": near})
    dated_all, _tba, _ongoing = template.group_by_date(soon)
    dated = [(d, [e for e in evs if not e.get("film_only")]) for d, evs in dated_all]
    dated = [(d, evs) for d, evs in dated if evs][:days]
    if not dated:
        return {"checked": 0, "sold_out": 0}

    event_rank.tag(dated)
    highlights = template._load_highlights()
    is_pick = lambda e: bool(template._get_event_highlight(e, highlights))
    chosen_days = best.choose_days(dated, is_pick)

    # Map candidate (url, day) -> its ranked copies
    by_url_day = {}
    for day, evs in chosen_days:
        for e in evs[:top]:
            url = (e.get("url") or "").strip()
            if e.get("sold_out") or not _should_check_url(url):
                continue
            by_url_day.setdefault((url, day), []).append(e)

    if not by_url_day:
        return {"checked": 0, "sold_out": 0}

    starts = {}   # {(url, day): the different start times sold on that page}
    for r in results:
        for e in r.get("events") or []:
            when = _start(e)
            if when and e.get("url"):
                starts.setdefault((e["url"].strip(), when.date()), set()).add((when.hour, when.minute))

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

        def read(u):   # None: out of time, so leave it for the next run
            return None if time.monotonic() >= deadline else fetcher(u)

        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(read, u): u for u in unique_urls}
            for f in as_completed(futs):
                u = futs[f]
                try:
                    page = f.result()
                except Exception:
                    page = ""
                if page is not None:
                    pages[u] = page
        for url, day, ckey in to_fetch:
            if url not in pages:
                continue
            so, wl = detect_availability(pages[url], url=url, event_date=day, name=by_url_day[(url, day)][0].get("name"),
                                         several=len(starts.get((url, day), ())) > 1)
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
                url, when = (e.get("url") or "").strip(), _start(e)
                if not url or not when:
                    continue
                day = when.date()
                if (url, day) in sold_map and not e.get("sold_out"):
                    e["sold_out"] = True
                    if sold_map[(url, day)]:
                        e["waitlist"] = True
                    marked += 1

    print(f"featured_check: checked {len(to_fetch)} top-{top} candidates ({len(by_url_day)} total), marked {marked} sold out")
    return {"checked": len(to_fetch), "sold_out": marked}
