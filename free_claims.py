"""Is it really free? Many calendars print "$0" or "Free" when they just don't know the price, or sell the tickets on
another site. Before a listing says Free:

agree()        another listing of the same event at the same time names a ticket price: use that price (and sold-out).
own_words()    its own text says it is a ticketed event or names the door price.
check_pages()  its page, and the ticket page that page links to, name a price or say it is sold out.

A page that says nothing leaves the listing as it was. eb_sold_out() and eb_amounts() read Eventbrite's ticket data for
every Eventbrite reader. The same file is used by the NYC and Boston sites: change both copies.
"""
import html
import json
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import urlparse

DAYS, PER_RUN, PER_HOST, TTL = 14, 400, 160, 3 * 86400
_PAID = re.compile(r"^\s*(?:from\s+)?\$\s?(?:[1-9]|0\.[1-9])", re.I)
_SELLERS = ("eventbrite.com", "dice.fm", "tixr.com", "ticketweb.com", "ticketmaster.com", "seetickets.us", "etix.com", "showclix.com",
            "axs.com", "universe.com", "posh.vip", "ra.co", "ovationtix.com", "humanitix.com")
_RESALE = ("seatgeek.com", "stubhub.com", "vividseats.com", "viagogo.com", "ticketcity.com", "luckyseat.com")
# Their "free" comes from a price field that is filled in, or everything they list is free: no page to read.
_NO_PAGE = _SELLERS + _RESALE + ("meetup.com", "nycgovparks.org", "bklynlibrary.org", "nypl.org", "queenslibrary.org", "bpl.org", "cambridgepl.org",
                                 "bibliocommons.com", "libcal.com", "nyctrivialeague.com", "partiful.com", "google.com", "scopely.com", "heylo.com",
                                 "instagram.com", "facebook.com")
_TICKETED = re.compile(r"(?<!not a )(?<!non-)\bticketed (?:event|show|party)\b|\b(?:purchase|buy) (?:your )?tickets\b|"
                       r"\btickets? (?:must|need to|have to|should) be (?:pur\w+|bought)\b", re.I)
_GIVING = re.compile(r"suggested|donat|sliding scale|pay[- ]what|optional|raffle|drink tickets?", re.I)
_LINK = re.compile(r"https?://(?:www\.|link\.)?(?:eventbrite\.com/e|dice\.fm|tixr\.com|ticketweb\.com|seetickets\.us|etix\.com)/[^\s\"'<>\\]+")
_EB_ID = re.compile(r"/e/(?:[^/?#]*-)?(\d{9,14})(?:[/?#]|$)")
_GENERIC = set("york city street avenue brooklyn queens manhattan bronx boston cambridge somerville the and secret location with from this that".split())


# --- Eventbrite's ticket data ---

def _amount(value):
    try:
        return float((value or {}).get("major_value"))
    except (TypeError, ValueError):
        return None


def eb_sold_out(ev):
    """No ticket left. Eventbrite's own is_sold_out stays false for some events whose every ticket type is SOLD_OUT."""
    ta = ev.get("ticket_availability") or {}
    if ta.get("is_sold_out"):
        return True
    kinds = {t.get("on_sale_status") for t in ev.get("ticket_classes") or []}
    return ta.get("has_available_tickets") is False and kinds == {"SOLD_OUT"}


def eb_amounts(ev):
    """(lowest, highest) price of the tickets still on sale, or of all of them when none is: a free RSVP tier that ran
    out isn't what the event costs now."""
    ta = ev.get("ticket_availability") or {}
    lo, hi = _amount(ta.get("available_minimum_ticket_price")), _amount(ta.get("available_maximum_ticket_price"))
    if lo is None:
        lo, hi = _amount(ta.get("minimum_ticket_price")), _amount(ta.get("maximum_ticket_price"))
    return lo, hi


# --- helpers ---

def _host(url):
    return (urlparse(url or "").hostname or "").lower().removeprefix("www.")


def _on(url, hosts):
    host = _host(url)
    return any(host == h or host.endswith("." + h) for h in hosts)


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]{4,}", (text or "").lower())} - _GENERIC


def _is_free(e):
    return str(e.get("price") or "").strip().lower().rstrip("!") in ("free", "$0", "$0.00")


def _when(value):
    import scrapers as S
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(S.EASTERN) if when.tzinfo else when.replace(tzinfo=S.EASTERN)


def _mark_sold_out(e):
    import scrapers as S
    if hasattr(S, "_apply_sold_out"):
        e["sold_out"] = True
    else:   # Boston prints it where the price goes
        e["price"] = "Sold out"


def _price(amounts):
    amounts = sorted({a for a in amounts if a and 0 < a < 5000})
    text = [f"{a:.2f}".replace(".00", "") for a in amounts]
    return None if not text else f"${text[0]}" if len(text) == 1 else f"${text[0]}–{text[-1]}"


# --- 1. listings of the same event ---

def agree(results):
    paid, n = defaultdict(list), 0
    key = lambda e: (" ".join(re.findall(r"\w+", (e.get("name") or "").lower())), _when(e.get("date")))  # noqa: E731
    for r in results:
        for e in r.get("events") or []:
            if _PAID.match(str(e.get("price") or "")) and not _on(e.get("url"), _RESALE):
                paid[key(e)].append(e)
    for r in results:
        for e in r.get("events") or []:
            if not _is_free(e) or not e.get("date"):
                continue
            k, best = key(e), None
            place = _words(f"{e.get('venue') or ''} {e.get('address') or ''}")
            for p in paid.get(k, ()):
                same_link = bool(e.get("url")) and (p.get("url") or "").split("?")[0] == e["url"].split("?")[0]
                seller = _on(p.get("url"), _SELLERS)
                if not same_link and not (len(k[0].split()) >= 6 or place & _words(f"{p.get('venue') or ''} {p.get('address') or ''}")):
                    continue   # "Tabletop game night" in two different places
                if not same_link and _on(e.get("url"), _SELLERS) and not seller:
                    continue   # the ticket shop says free; the other is a guide
                if best is None or (same_link, seller) > best[0]:
                    best = (same_link, seller), p
            if best:
                e["price"] = best[1]["price"]
                if best[1].get("sold_out"):
                    e["sold_out"] = True
                n += 1
    return n


# --- 2. the listing's own words ---

def _said(text):
    """A door price named in the text; "" when it only says tickets are sold; None when it doesn't argue with Free."""
    import scrapers as S
    if not text or S.mentions_free(text) or _GIVING.search(text):
        return None
    price = S.admission_price(text)
    return price or ("" if _TICKETED.search(text) else None)


def own_words(results):
    n = 0
    for r in results:
        for e in r.get("events") or []:
            if _is_free(e) and not _on(e.get("url"), _SELLERS):
                said = _said(f"{e.get('description') or ''} {e.get('about') or ''}".strip())
                if said is not None and not re.search(r"\bfree\b", e.get("name") or "", re.I):
                    e["price"] = said or None
                    n += 1
    return n


# --- 3. the event's page and the ticket page it links to ---

def _ld_events(page, day):
    found = []

    def walk(x):
        if isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            start = _when(x.get("startDate")) if x.get("startDate") else None
            if start and start.date() == day:
                found.append(x)
            for y in x.values():
                if isinstance(y, (list, dict)):
                    walk(y)
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page or "", re.S | re.I):
        try:
            walk(json.loads(block, strict=False))
        except ValueError:
            pass
    return found


def _offers(events):
    """(price text or None, sold out) from schema.org offers."""
    amounts, stock = [], set()
    for ev in events:
        offers = ev.get("offers") or []
        for o in offers if isinstance(offers, list) else [offers]:
            if not isinstance(o, dict) or str(o.get("priceCurrency") or "USD").upper() != "USD":
                continue
            stock.add(str(o.get("availability") or "").rsplit("/", 1)[-1])
            for k in ("price", "lowPrice", "highPrice"):
                try:
                    amounts.append(float(str(o.get(k)).replace("$", "").replace(",", "")))
                except ValueError:
                    pass
    return _price(amounts), stock == {"SoldOut"}


def eventbrite_event(event_id):
    import scrapers as S
    headers = S._eventbrite_api_headers(S.UA_CHROME) if hasattr(S, "_eventbrite_api_headers") else {"User-Agent": S.UA_CHROME, "Accept": "application/json"}
    r = S._SESSION.get(f"https://www.eventbrite.com/api/v3/events/{event_id}/?expand=ticket_availability,ticket_classes", headers=headers, timeout=12)
    r.raise_for_status()
    return r.json()


def read_page(page, name, day, fetch, eventbrite=eventbrite_event):
    """{"price": "$41.32"}, {"price": None} (tickets are sold, price unknown) and/or {"sold_out": True}; {} when the
    page doesn't argue with Free."""
    text = html.unescape(page or "").replace("\\/", "/")
    links = list(dict.fromkeys(m.group(0) for m in _LINK.finditer(text)))
    ids = list(dict.fromkeys(m.group(1) for m in map(_EB_ID.search, links) if m))
    slug = {i: next(u for u in links if i in u) for i in ids}
    if len(ids) > 1:   # a calendar page links to other nights too
        ids = [i for i in ids if len(_words(slug[i]) & _words(name)) >= 2][:3]
    for i in ids:
        ev = eventbrite(i)
        start = _when((ev.get("start") or {}).get("utc"))
        if not start or start.date() != day or ev.get("status") in ("canceled", "cancelled"):
            continue
        out = {"sold_out": True} if eb_sold_out(ev) else {}
        price = None if ev.get("is_free") else _price(eb_amounts(ev))
        return {**out, "price": price} if price else out
    others = [u for u in links if "eventbrite.com" not in u]
    if len(others) == 1:
        price, gone = _offers(_ld_events(fetch(others[0]), day))
        if price or gone:
            return {**({"price": price} if price else {}), **({"sold_out": True} if gone else {})}
    events = _ld_events(page, day)
    price, gone = _offers(events)
    out = {"sold_out": True} if gone else {}
    if price:
        return {**out, "price": price}
    metas = [m.group(0) for m in re.finditer(r"<meta[^>]+>", page or "") if re.search(r"""["'](?:og:)?description["']""", m.group(0))]
    plain = lambda t: re.sub(r"<[^>]+>", " ", html.unescape(t))  # noqa: E731
    said = _said(plain(" ".join(str(ev.get("description") or "") for ev in events)))
    if not said:   # a site's own slogan can say "buy tickets", so only a price counts here
        said = _said(plain(" ".join(m.group(1) for m in (re.search(r'content="([^"]*)"', x) for x in metas) if m))) or said
    return out if said is None else {**out, "price": said or None}


def _get(url):
    import scrapers as S
    if hasattr(S, "fetch_text"):
        return S.fetch_text(url, headers={"User-Agent": S.UA_CHROME})[1]
    return str(S.fetch_soup(url, S.UA_CHROME))


def check_pages(results, limit=PER_RUN, path=None, fetch=None, eventbrite=eventbrite_event):
    import scrapers as S
    path = path or os.path.join(S.CACHE_DIR, "_free_claims.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today = time.time(), datetime.now(S.EASTERN).date()
    todo, names = [], defaultdict(set)
    for r in results:
        for e in r.get("events") or []:
            names[(e.get("url") or "").split("#")[0]].add(e.get("name"))
    for r in results:
        for e in r.get("events") or []:
            url, when = (e.get("url") or "").split("#")[0], _when(e.get("date")) if e.get("date") else None
            if not when or not _is_free(e) or not today <= when.date() <= today + timedelta(days=DAYS) or not url.startswith("http") \
                    or not urlparse(url).path.strip("/") or len(names[url]) > 2 or _on(url, _NO_PAGE):
                continue
            todo.append((when.date(), url, e))
    todo.sort(key=lambda x: x[0])
    ask, per_host = {}, defaultdict(int)
    for day, url, e in todo:
        key = f"{url}|{day}"
        if key in ask or now - (cache.get(key) or {}).get("ts", 0) < TTL or len(ask) >= limit or per_host[_host(url)] >= PER_HOST:
            continue
        ask[key] = url, day, e.get("name") or ""
        per_host[_host(url)] += 1
    get = fetch or _get
    late = getattr(S, "_past_run_deadline", lambda: False)

    def one(item):
        key, (url, day, name) = item
        if late():
            return key, None
        try:
            return key, read_page(get(url), name, day, get, eventbrite)
        except Exception:   # refused or down: asked again next run
            return key, None

    with ThreadPoolExecutor(max_workers=8) as ex:
        for key, found in ex.map(one, ask.items()):
            if found is not None:
                cache[key] = {"ts": now, "found": found}
    priced = gone = 0
    for day, url, e in todo:
        found = (cache.get(f"{url}|{day}") or {}).get("found") or {}
        if "price" in found:
            e["price"] = found["price"]
            priced += 1
        if found.get("sold_out"):
            _mark_sold_out(e)
            gone += 1
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * TTL}, f)
    except OSError:
        pass
    print(f"Free claims: {len(todo)} listings to check, {len(ask)} pages read, {priced} not free, {gone} sold out")
    return priced + gone


def clean(results):
    """The two passes that need no page, for builds between crawls too."""
    n = agree(results), own_words(results)
    print(f"Free claims: {n[0]} priced from another listing of the event, {n[1]} by their own text")
    return sum(n)
