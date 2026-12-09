#!/usr/bin/env python3
"""Find venues we only know through aggregators and check whether their own calendars can be scraped.

Aggregators (Ticketmaster, Meetup, Posh, AllEvents...) give thin or wrong details: Posh
reports only the cheapest tier, Meetup calls paid events Free, Ticketmaster has no descriptions.
A venue's own calendar is better, so this works through the venues the aggregators list, busiest
first:

  1. Rank: every venue name in events.json that no direct source covers, by events in the next
     60 days and how many aggregators list it.
  2. Website: a domain the venue's own listings link to (one used by a handful of venues at most,
     so not a ticketing site), else the venue's OpenStreetMap entry (name match within 1.5km).
  3. Probe: the generic engines in order (WordPress Events Calendar, Squarespace, JSON-LD
     events, iCal, and a plain-HTML parser as a last resort) on the site and its /events and
     /calendar pages.
  4. Verify: keep a hit only when it lists the same shows the aggregators do (same day, similar
     title) -- 2+ matches for the plain-HTML parser -- and say what it adds: descriptions,
     prices, events the aggregators missed.

Hits are written to discovered_sources.json under "pending", which the scrape doesn't read.
Move each to "sources" after a look (or to "excluded" so it is never suggested again).
Venues with a website but no working engine are listed in the report for a hand-written scraper.

usage:
  python3 scripts/discover_venues.py --top 300             # rank, find sites, probe, write report + pending
  python3 scripts/discover_venues.py --top 300 --dry-run   # same, but don't touch discovered_sources.json
  python3 scripts/discover_venues.py --rank-only --top 50  # just print the ranked venues
  python3 scripts/discover_venues.py --top 300 --render 60  # also render the 60 busiest misses (needs playwright)
  python3 scripts/discover_venues.py --osm-kinds breweries,wine_bars,game_shops,bookstores,bars,music_venues
      # no aggregator listings to start from: every OpenStreetMap place of those kinds with a website,
      # probed with the structured readers only and kept with 2+ upcoming events

The OpenStreetMap download (one Overpass query) is cached in .cache/ (OSM_CACHE_NAME) for a month.
"""
import argparse
import collections
import concurrent.futures
import json
import math
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# --- Per-site settings (the NYC copy of this file differs only here) -----------------------
REGION_BBOX = "42.05,-71.45,42.70,-70.55"          # south,west,north,east: Greater Boston to Cape Ann
OSM_CACHE_NAME = "osm_boston_websites.json"
HOME_STATES = {"MA", "Massachusetts"}
_REGION_ZIP = re.compile(r"^0(?:1[789]\d\d|2[0-4]\d\d)$")   # eastern Massachusetts
_OUT_OF_STATE = re.compile(r",\s*(?:NH|RI|CT|ME|VT|NY|New Hampshire|Rhode Island|Connecticut|Maine|Vermont)\b")
_REGION_TEXT = re.compile(r"(?i)boston|cambridge|somerville|brookline|massachusetts|\bma\s+0[12]\d{3}")
_PLACE_NAMES = (r"boston|cambridge|somerville|greater boston|boston,? ma|massachusetts|allston|brighton|"
                r"dorchester|jamaica plain|back bay|south end|seaport")
_PLACE_WORDS = {"boston", "cambridge", "somerville", "ma", "bos", "greater"}
_NAME_SUFFIX = re.compile(r"\s*-\s*(?:boston|ma)$|\s+boston$")   # 'House of Blues Boston'
GUESS_SUFFIXES = ("", "boston", "bos", "cambridge", "ma")
GUESS_TLDS = (".com",)
LOCAL_LISTING_SITES = set()
DICE_BROWSE_ATTR = None   # no DICE reader in this repo
EVENTBRITE_ORG_URL = "https://www.eventbrite.com/o/{id}"   # scrape_eventbrite_org reads organizer pages


def _in_region(p):
    """Inside Greater Boston (a bounding box)."""
    s, w, n, e = (float(x) for x in REGION_BBOX.split(","))
    return s <= p[0] <= n and w <= p[1] <= e
# ---------------------------------------------------------------------------------------------

EVENTS_FILE = os.path.join(ROOT, "events.json")
DISCOVERED_FILE = os.path.join(ROOT, "discovered_sources.json")
OSM_CACHE = os.path.join(ROOT, ".cache", OSM_CACHE_NAME)
OSM_MAX_AGE = 30 * 86400
OVERPASS = "https://overpass-api.de/api/interpreter"
UA_TOOL = "events-venue-discovery/1.0"

AGGREGATOR_MIN_VENUES = 15   # a source listing this many different venues is an aggregator
SHARED_DOMAIN_VENUES = 4     # a domain linked from this many venues' events is a ticketing/listing site
WINDOW_DAYS = 60
OSM_MAX_KM = 1.5

# Never the venue's own calendar, however few venues link to them
NOT_A_VENUE_SITE = {
    "google.com", "goo.gl", "bit.ly", "tinyurl.com", "linktr.ee", "linkin.bio", "instagram.com",
    "facebook.com", "fb.me", "x.com", "twitter.com", "tiktok.com", "youtube.com", "youtu.be",
    "eventbrite.com", "meetup.com", "posh.vip", "partiful.com", "lu.ma", "luma.com", "dice.fm",
    "ticketmaster.com", "livenation.com", "seatgeek.com", "axs.com", "ticketweb.com", "etix.com",
    "seetickets.us", "tixr.com", "universe.com", "showclix.com", "eventim.us", "fareharbor.com",
    "feverup.com", "allevents.in", "ra.co", "songkick.com", "bandsintown.com", "kyd.to", "venmo.com",
    "paypal.com", "squareup.com", "square.site", "tockify.com", "wix.com", "forms.gle",
    "tickettailor.com", "humanitix.com",
    "hunttickets.us", "myspace.com", "sofarsounds.com", "dostuffmedia.com", "ticketleap.com", "prekindle.com",
    "opendate.io", "holdmyticket.com", "venuepilot.co", "simpletix.com", "eventcreate.com", "zeffy.com",
    "withfriends.co", "shopify.com", "carrd.co", "spotify.com", "soundcloud.com", "bandcamp.com",
} | LOCAL_LISTING_SITES

_GENERIC_VENUE = re.compile(
    r"(?i)^(?:tba|tbd|online|virtual|various|multiple|see .*|private|secret|undisclosed|"
    rf"{_PLACE_NAMES}|location .*|address .*|zoom|.*\brsvp\b.*)$")
_SMALL = {"the", "a", "an", "and", "of", "at", "inc", "llc", "venue", "bar", "club"} | _PLACE_WORDS


def norm(name):
    """'The Sinclair (Cambridge)' -> 'sinclair'; matching key for venue names."""
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    t = t.lower().replace("&", " and ").replace("'", "").replace("\u2019", "")
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"\s+[-–—|,:]\s+.*$", "", t)          # 'Union Pool - Brooklyn', 'Venue, 123 Main St'
    t = _NAME_SUFFIX.sub("", t.strip())
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [w for w in t.split() if w not in ("the", "a", "an")]
    return " ".join(words)


def _domain(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _base_domain(dom):
    parts = dom.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("co", "com", "org") and len(parts[-1]) == 2 \
        else ".".join(parts[-2:])


def _skip_domain(dom):
    b = _base_domain(dom)
    return not dom or b in NOT_A_VENUE_SITE or dom in NOT_A_VENUE_SITE


def _km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    return 6371 * math.hypot(x, math.radians(la2 - la1))


_ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")


def _address_outside_region(address):
    """True/False when the address says, None when it doesn't."""
    if not address:
        return None
    if _OUT_OF_STATE.search(address):
        return True
    zips = _ZIP.findall(address)
    return (not _REGION_ZIP.match(zips[-1])) if zips else None


class _Covered:
    """Venue names we already scrape, matched loosely: 'S.O.B.'s' = "SOB's", 'Warsaw (Brooklyn, NY)' =
    'Warsaw Brooklyn' (place words dropped), and one name a word-prefix of the other ('Fiction' /
    'Fiction Bar/Cafe', "Dizzy's Club" / "Dizzy's Club at Jazz at Lincoln Center") when the shared
    words include one of 4+ letters."""

    def __init__(self):
        self.squashed, self.full, self.prefixes = set(), set(), set()

    @staticmethod
    def _words(key):
        return tuple(w for w in (key or "").split() if w not in _PLACE_WORDS) or tuple((key or "").split())

    @staticmethod
    def _distinctive(words):
        return any(len(w) >= 4 for w in words)

    def add(self, key):
        words = self._words(key)
        if not words:
            return
        self.squashed.add("".join(words))
        self.full.add(words)
        for i in range(1, len(words)):
            if self._distinctive(words[:i]):
                self.prefixes.add(words[:i])

    def update(self, keys):
        for k in keys:
            self.add(k)

    def __contains__(self, key):
        words = self._words(key)
        if not words:
            return False
        if "".join(words) in self.squashed or words in self.full:
            return True
        if self._distinctive(words) and words in self.prefixes:
            return True  # we scrape a longer name that starts with this one
        return any(words[:i] in self.full for i in range(1, len(words)) if self._distinctive(words[:i]))


def _when(e):
    try:
        dt = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --- 1. rank ---------------------------------------------------------------------------------

def rank(sources, now=None, days=WINDOW_DAYS, known_domains=()):
    """[candidate] busiest first. candidate = {name, key, events, aggregators, coords, sample, domains}."""
    now = now or datetime.now(timezone.utc)
    until = now + timedelta(days=days)
    venues_per_source = {s["venue"]: {norm(e.get("venue")) for e in s.get("events") or []} for s in sources}
    aggregators = {k for k, v in venues_per_source.items() if len(v) >= AGGREGATOR_MIN_VENUES}

    known_domains = set(known_domains)
    covered = _Covered()
    for s in sources:
        for e in s.get("events") or []:
            # An event that links to a calendar we already scrape came from the venue's own system
            # (a city parks calendar, a chain's site), whichever source carried it
            d = _domain(e.get("url"))
            if d in known_domains and not _skip_domain(d):
                covered.add(norm(e.get("venue")))
    for s in sources:
        if s["venue"] not in aggregators:
            covered.add(norm(re.sub(r"(?i)\((?:own )?calendar\)|\(.*?\)", "", s["venue"])))
            covered.update(norm(e.get("venue")) for e in s.get("events") or [])

    # Which domains are shared by many venues (ticketing, listing sites)
    dom_venues = collections.defaultdict(set)
    for s in sources:
        for e in s.get("events") or []:
            for u in (e.get("url"), e.get("ticket_url"), e.get("venue_url")):
                if u:
                    dom_venues[_domain(u)].add(norm(e.get("venue")))

    c = {}
    for s in sources:
        if s["venue"] not in aggregators:
            continue
        for e in s.get("events") or []:
            raw = (e.get("venue") or "").strip()
            key = norm(raw)
            if (e.get("venue_unknown") or len(key) < 3 or _GENERIC_VENUE.match(raw.strip()) or _GENERIC_VENUE.match(key)
                    or key in covered):
                continue
            when = _when(e)
            if not when or not (now <= when <= until):
                continue
            v = c.setdefault(key, {"name": raw, "key": key, "seen": set(), "titles": set(), "aggregators": set(), "coords": [],
                                   "outside": collections.Counter(), "ticketweb_events": set(),
                                   "sample": [], "domains": collections.Counter(), "names": collections.Counter()})
            v["names"][raw] += 1
            v["aggregators"].add(s["venue"].split(":")[0].split(" (")[0])
            v["outside"][_address_outside_region(e.get("address"))] += 1
            for u in (e.get("url"), e.get("ticket_url")):
                if u and "ticketweb.com/event/" in u and len(v["ticketweb_events"]) < 3:
                    v["ticketweb_events"].add(u.split("?")[0])
            if e.get("lat") and e.get("lng"):
                v["coords"].append((float(e["lat"]), float(e["lng"])))
            ident = (norm(e.get("name")), when.date())
            if ident in v["seen"]:
                continue
            v["seen"].add(ident)
            v["titles"].add(ident[0])
            v["sample"].append({"name": e.get("name"), "date": when.isoformat(), "price": e.get("price"),
                                "has_description": bool(e.get("description"))})
            for u in (e.get("venue_url"), e.get("url"), e.get("ticket_url")):
                d = _domain(u)
                if d and not _skip_domain(d) and len(dom_venues[d]) < SHARED_DOMAIN_VENUES and d not in known_domains:
                    v["domains"][d] += 1
    out = []
    for v in c.values():
        coords = v.pop("coords")
        outside = v.pop("outside")
        if coords and sum(1 for p in coords if _in_region(p)) < len(coords) / 2:
            continue  # New Jersey, Long Island, Westchester
        if outside[True] > outside[False]:
            continue  # the address says so (no coordinates to go on)
        v["coords"] = (sorted(p[0] for p in coords)[len(coords) // 2],
                       sorted(p[1] for p in coords)[len(coords) // 2]) if coords else None
        v["name"] = v.pop("names").most_common(1)[0][0]
        v["events"] = len(v.pop("seen"))
        v["shows"] = len(v.pop("titles"))
        v["aggregators"] = sorted(v["aggregators"])
        v["ticketweb_events"] = sorted(v["ticketweb_events"])
        # Distinct shows, not performances: a Broadway house running one show 8 times a week gains
        # nothing from its own site; a club with 30 different nights does.
        v["score"] = v["shows"] + 3 * len(v["aggregators"])
        out.append(v)
    out.sort(key=lambda v: (-v["score"], v["key"]))
    return out


def _site_lock(site):
    """The shared one-run-per-site lock (scripts/home_lock.py), so two home crawls of one site never overlap."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from home_lock import site_lock
    return site_lock(site)


# --- 2. website ------------------------------------------------------------------------------

def _overpass(query):
    """The Overpass answer as text, or None (one Overpass query from this Mac at a time)."""
    with _site_lock("overpass"):
        return _overpass_unlocked(query)


def _overpass_unlocked(query):
    """Falls back to curl: some Pythons' SSL can't reach Overpass."""
    import subprocess
    try:
        import requests
        resp = requests.post(OVERPASS, data={"data": query}, headers={"User-Agent": UA_TOOL}, timeout=200)
        resp.raise_for_status()
        return resp.text
    except Exception:
        pass
    try:
        out = subprocess.run(["curl", "-sf", "-m", "200", "-A", UA_TOOL, "--data-urlencode", f"data={query}", OVERPASS],
                             capture_output=True, text=True, timeout=220)
        return out.stdout if out.returncode == 0 and out.stdout.startswith("{") else None
    except (OSError, subprocess.SubprocessError):
        return None


def load_osm(path=OSM_CACHE, refresh=False):
    """{norm(name): [(website, (lat, lng))]} from OpenStreetMap, fetched once and cached."""
    if refresh or not os.path.exists(path) or time.time() - os.path.getmtime(path) > OSM_MAX_AGE:
        q = (f'[out:json][timeout:170];(nwr["name"]["website"]({REGION_BBOX});'
             f'nwr["name"]["contact:website"]({REGION_BBOX}););out center tags;')
        text = _overpass(q)
        if text is None:
            print("OpenStreetMap download failed; finding websites without it", flush=True)
            return {}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(path, encoding="utf-8") as f:
        elements = json.load(f).get("elements") or []
    idx = collections.defaultdict(list)
    for el in elements:
        tags = el.get("tags") or {}
        site = tags.get("website") or tags.get("contact:website")
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if not site:
            continue
        if not site.startswith("http"):
            site = "https://" + site
        for n in {tags.get("name"), tags.get("alt_name"), tags.get("official_name")} - {None}:
            idx[norm(n)].append((site, (lat, lng) if lat and lng else None))
    return idx


_PARKED = re.compile(r"(?i)domain (?:is|may be) for sale|buy this domain|parked free|godaddy|this domain|hugedomains|sedo")


def _guesses(cand):
    words = [w for w in cand["key"].split() if w not in ("and", "of", "at")]
    if not words or len("".join(words)) < 4:
        return []
    joined = "".join(words)
    stems = [joined] + ([joined[:-len(words[-1])]] if len(words) > 1 and words[-1] in
                        {"bar", "club", "lounge", "theater", "theatre", "hall"} | set(GUESS_SUFFIXES[1:]) else [])
    out = []
    for tld in GUESS_TLDS:
        for suf in GUESS_SUFFIXES:
            for stem in stems:
                if not (suf and stem.endswith(suf)):
                    out.append(f"https://{stem}{suf}{tld}/")
    return list(dict.fromkeys(out))[:12]


def guess_website(cand, ua):
    """A domain spelled from the name ('Club Passim' -> clubpassim.com) whose home page names the venue
    and a local place, and isn't parked."""
    import scrapers
    need = [w for w in cand["key"].split() if w not in _SMALL and len(w) > 2] or cand["key"].split()
    for url in _guesses(cand):
        r = None
        for u in (url, url.replace("https://", "https://www.")):
            try:
                r = scrapers._SESSION.get(u, headers={"User-Agent": ua}, timeout=8)
                break
            except Exception:
                continue
        if r is None:
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        text = r.text[:400_000]
        low = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
        low = re.sub(r"[^a-z0-9 ]+", " ", low.replace("'", "").replace("&#39;", "").replace("&#8217;", ""))
        if _PARKED.search(text[:20000]) or _skip_domain(_domain(r.url)):
            continue
        if all(re.search(rf"\b{re.escape(w)}", low) for w in need) and _REGION_TEXT.search(text):
            return f"https://{_domain(r.url)}/"
    return None


def find_website(cand, osm_idx):
    """(url, how) or (None, None)."""
    if cand["domains"]:
        d = cand["domains"].most_common(1)[0][0]
        return f"https://{d}/", "linked from its listings"
    hits = osm_idx.get(cand["key"]) or []
    if cand["coords"]:
        hits = [h for h in hits if h[1] and _km(h[1], cand["coords"]) <= OSM_MAX_KM]
    elif len({_domain(h[0]) for h in hits}) > 1:
        hits = []  # same name, different places, and nothing to tell them apart
    hits = [h for h in hits if not _skip_domain(_domain(h[0]))]
    if hits:
        return hits[0][0], "OpenStreetMap"
    return None, None


# --- ticket platforms: find a venue's page there from data we already have -------------------

_TW_VENUE = re.compile(r"https?://(?:www\.)?ticketweb\.com/venue/[a-z0-9-]+/\d+")


def ticketweb_venue_page(event_urls, ua):
    """The TicketWeb venue page an event page links to ('venue/night-club-101-new-york-ny/686683')."""
    import scrapers
    for u in event_urls[:2]:
        try:
            r = scrapers._SESSION.get(u, headers={"User-Agent": ua}, timeout=12)
        except Exception:
            continue
        m = re.search(r"ticketweb\.com/venue/([a-z0-9-]+/\d+)", r.text) if r.status_code == 200 else None
        if m:
            return f"https://www.ticketweb.com/venue/{m.group(1)}"
    return None


def dice_venues(ua, gap=1.0):
    """{norm(name): (dice.fm/venue/<id>, name)} for every venue on the city's DICE browse pages.
    dice.fm/venue/<numeric id> serves the same page as the venue's slug URL."""
    import scrapers
    if not DICE_BROWSE_ATTR or not hasattr(scrapers, DICE_BROWSE_ATTR[0]):
        return {}
    base = getattr(scrapers, DICE_BROWSE_ATTR[0])
    pages = [base + f for f in getattr(scrapers, DICE_BROWSE_ATTR[1], ("",))]
    try:
        pages += [base + f for f in scrapers._dice_genre_suffixes(ua)]
    except Exception:
        pass
    out = {}
    for page in dict.fromkeys(pages):
        try:
            events = scrapers._dice_events_from_page(page, ua)
        except Exception:
            continue
        for ev in events:
            for v in ev.get("venues") or []:
                if v.get("id") and v.get("name"):
                    out.setdefault(norm(v["name"]), (f"https://dice.fm/venue/{v['id']}", v["name"]))
        time.sleep(gap)
    return out


# --- 3. probe --------------------------------------------------------------------------------

def _engines():
    import scrapers
    return scrapers.GENERIC_SCRAPERS


def _site_root(website):
    p = urlparse(website)
    return f"{p.scheme or 'https'}://{p.netloc}"


def _get(url, ua):
    import scrapers
    try:
        resp = scrapers._SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
    except Exception:
        return None
    if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
        return None
    return resp


_DICE_VENUE = re.compile(r"https?://(?:www\.)?dice\.fm/venue/[a-z0-9-]+")
_EB_ORG = re.compile(r"eventbrite\.com/o/[^\s\"'<>?#]*?-(\d{8,14})\b")
_ELFSIGHT = re.compile(r"elfsight-app-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


_OUTBOUND = [
    ("TicketWeb venue page", re.compile(r"ticketweb\.com/venue/")),
    ("TicketWeb", re.compile(r"ticketweb\.com/event/")),
    ("DICE widget", re.compile(r"dice-event-list-widget|DiceEventListWidget")),
    ("DICE", re.compile(r"dice\.fm/(?:partner/tickets/)?event/")),
    ("Resident Advisor", re.compile(r"ra\.co/(?:events|clubs)/")),
    ("Ticketmaster", re.compile(r"ticketmaster\.com/")),
    ("SeeTickets", re.compile(r"seetickets\.us/")),
    ("Etix", re.compile(r"etix\.com/")),
    ("Tixr", re.compile(r"tixr\.com/")),
    ("AXS", re.compile(r"axs\.com/")),
    ("Eventbrite", re.compile(r"eventbrite\.com/e/")),
    ("OpenDate", re.compile(r"opendate\.io/")),
    ("Prekindle", re.compile(r"prekindle\.com/")),
    ("Ticket Tailor", re.compile(r"tickettailor\.com/")),
    ("Posh", re.compile(r"posh\.vip/")),
]


def outbound(texts):
    """Ticket platforms a site's pages link to, most links first (where a hand-written scraper should look)."""
    c = collections.Counter()
    for t in texts:
        for label, rx in _OUTBOUND:
            n = len(rx.findall(t))
            if n:
                c[label] += n
    return [k for k, _ in c.most_common(3)]


_STATE_ZIP = re.compile(r"\b(NY|NJ|CT|PA|MA|NH|RI|VT|ME|New York|New Jersey|Connecticut|Massachusetts|"
                        r"Rhode Island|New Hampshire)\.?,?\s+(\d{5})\b")


def page_outside_region(text):
    """True when the addresses on a page are mostly outside the five boroughs."""
    hits = _STATE_ZIP.findall(text or "")
    if not hits:
        return False
    out = sum(1 for st, z in hits if st not in HOME_STATES or not _REGION_ZIP.match(z))
    return out > len(hits) / 2


def platforms(resp):
    """Ticketing/calendar widgets a page embeds that we have readers for: [(engine, url, kwargs)]."""
    t, out = resp.text, []
    for m in dict.fromkeys(_TW_VENUE.findall(t)):
        out.append(("ticketweb_venue", m, {}))
    for m in dict.fromkeys(_DICE_VENUE.findall(t)):
        out.append(("dice_venue", m, {}))
    for org in dict.fromkeys(_EB_ORG.findall(t)):
        out.append(("eventbrite_org", EVENTBRITE_ORG_URL.format(id=org), {}))
    if "venuepilot" in t.lower() and re.search(r"accountIds\s*:\s*\[\s*\d+", t):
        out.append(("venuepilot", resp.url, {}))
    if re.search(r'\{\s*"events"\s*:\s*\{\s*"events"\s*:\s*\[', t):
        out.append(("wix", resp.url, {}))
    for wid in dict.fromkeys(_ELFSIGHT.findall(t)):
        out.append(("elfsight", resp.url.split("#")[0], {"widget_id": wid}))
    return out


def _page_calendar_links(url, ua, resp=None):
    """Calendar pages and .ics feeds the venue's home page links to ('Events', 'Calendar', 'Shows')."""
    from bs4 import BeautifulSoup
    resp = resp or _get(url, ua)
    if resp is None:
        return [], []
    soup = BeautifulSoup(resp.text, "html.parser")
    root, pages, feeds = _site_root(resp.url), [], []
    for link in soup.select('link[type="text/calendar"][href]'):
        feeds.append(requests_join(resp.url, link["href"]))
    for a in soup.select("a[href]"):
        text = a.get_text(" ", strip=True).lower()
        href = requests_join(resp.url, a["href"])
        if href.lower().endswith(".ics") or "ical=1" in href.lower():
            feeds.append(href)
        elif _domain(href) == _domain(root) and re.fullmatch(
                r"(?:upcoming |all )?(?:events?|calendar|shows?|schedule|what'?s on|lineup|concerts|performances|programs?)",
                text):
            pages.append(href.split("#")[0])
    return list(dict.fromkeys(pages))[:3], list(dict.fromkeys(feeds))[:2]


def requests_join(base, href):
    from urllib.parse import urljoin
    return urljoin(base, href)


def candidates(website, ua, seen_pages=None):
    """[(engine, url, kwargs)] to try, most specific first: widgets the pages embed, then the
    platform APIs, then structured data, then the plain-HTML parser. seen_pages collects the
    HTML fetched along the way."""
    root = _site_root(website)
    home = _get(website, ua)
    seen_pages = seen_pages if seen_pages is not None else []
    pages, feeds = _page_calendar_links(website, ua, home)
    embedded = []
    if home is not None:
        seen_pages.append(home.text)
        embedded += platforms(home)
    for p in pages:
        r = _get(p, ua)
        if r is not None:
            seen_pages.append(r.text)
            embedded += platforms(r)
    listing_pages = list(dict.fromkeys(pages + [f"{root}/events", f"{root}/calendar", website]))
    out = embedded + [("tribe", f"{root}/wp-json/tribe/events/v1/events", {})]
    out += [("ical", f, {}) for f in feeds]
    out += [("squarespace", u, {}) for u in listing_pages]
    out += [("jsonld", u, {}) for u in listing_pages]
    out += [("html_cards", u, {}) for u in pages]  # only pages the site itself calls its calendar
    engines = _engines()
    seen, uniq = set(), []
    for k, u, kw in out:
        ident = (k, u.rstrip("/"), tuple(sorted(kw.items())))
        if k in engines and ident not in seen:
            seen.add(ident)
            uniq.append((k, u, kw))
    return uniq


def _kwargs(key, cand, extra):
    """Extra arguments for an engine: the venue name, under whatever name the engine calls it."""
    import inspect
    kw = dict(extra)
    try:
        params = inspect.signature(_engines()[key]).parameters
    except (KeyError, TypeError, ValueError):
        return kw
    for name in ("venue", "default_venue"):
        if name in params:
            kw[name] = cand["name"]
            break
    return {k: v for k, v in kw.items() if k in params}


def _upcoming(events, now=None):
    now = now or datetime.now(timezone.utc)
    out = []
    for e in events or []:
        w = _when(e)
        if w and w >= now and e.get("name"):
            out.append(e)
    return out


# --- 4. verify -------------------------------------------------------------------------------

_STOP = {"the", "a", "an", "and", "with", "of", "at", "in", "on", "for", "live", "presents", "nyc",
         "night", "show", "tickets", "w", "feat", "featuring", "tour", "pm", "am"}


def _words(title):
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if w not in _STOP and len(w) > 1}


def same_show(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    common = wa & wb
    return len(common) >= min(2, len(wa), len(wb)) or len(common) / min(len(wa), len(wb)) >= 0.6


def verify(found, cand):
    """{matched, own_events, extra, with_description, with_price} comparing the site's events to the aggregators'."""
    by_day = collections.defaultdict(list)
    for s in cand["sample"]:
        by_day[s["date"][:10]].append(s["name"])
    matched, extra = 0, 0
    for e in found:
        w = _when(e)
        days = {w.astimezone(timezone(timedelta(hours=-5))).date().isoformat(), w.date().isoformat()} if w else set()
        if any(same_show(e.get("name"), n) for d in days for n in by_day.get(d, [])):
            matched += 1
        else:
            extra += 1
    return {"matched": matched, "own_events": len(found), "extra": extra,
            "with_description": sum(1 for e in found if (e.get("description") or "").strip()),
            "with_price": sum(1 for e in found if e.get("price"))}


def try_candidates(cands, cand, ua, now=None, tried=None):
    """The first candidate whose events match the aggregators' listings: a hit dict, an
    {"outside": True} dict, or None."""
    engines = _engines()
    tried = tried if tried is not None else []
    for key, url, extra in cands:
        if key not in engines:
            continue
        kw = _kwargs(key, cand, extra)
        try:
            found = _upcoming(engines[key](url, ua, **kw), now)
        except Exception as ex:
            tried.append(f"{key} {url}: {type(ex).__name__}")
            continue
        if not found:
            tried.append(f"{key} {url}: 0")
            continue
        v = verify(found, cand)
        tried.append(f"{key} {url}: {len(found)} upcoming, {v['matched']} match")
        where = collections.Counter(_address_outside_region(e.get("address")) for e in found)
        if where[True] > where[False]:
            return {"found": False, "outside": True, "tried": tried + ["its events are outside the area"]}
        need = 2 if key == "html_cards" else 1
        if v["matched"] >= min(need, cand["events"]) and len(found) <= 400:
            found.sort(key=lambda e: e.get("date") or "")
            return {"found": True, "scraper": key, "url": url, "kwargs": kw, **v,
                    "sample": [{"name": e.get("name"), "date": e.get("date"), "price": e.get("price"),
                                "url": e.get("url")} for e in found[:6]], "tried": tried}
    return None


def probe(cand, ua, now=None):
    tried, pages = [], []
    cands = list(cand.get("direct") or [])
    if cand.get("website"):
        cands += candidates(cand["website"], ua, pages)
        if pages and page_outside_region(pages[0]):
            return {"found": False, "outside": True, "tried": ["home page address is outside the area"]}
    hit = try_candidates(cands, cand, ua, now, tried)
    return hit or {"found": False, "tried": tried, "links_to": outbound(pages)}


# --- 3b. render: sites whose calendar only appears after JavaScript runs ---------------------

# Requests a page makes while it loads that point at a feed the regular scrape can read
_FEED_REQUESTS = [
    ("ical", re.compile(r"\.ics(?:\?|$)|[?&](?:ical|format=ical)=?1?|/ical/")),
    ("tribe", re.compile(r"/wp-json/tribe/events/v1/events")),
    ("eventbrite_org", re.compile(r"eventbrite\.com/api/v3/organizers/\d{6,14}")),
]
_ELFSIGHT_BOOT = re.compile(r"core\.service\.elfsight\.com/p/boot/.*?[?&]w=([0-9a-f-]{36})")
_TW_EVENT = re.compile(r"https?://(?:www\.)?ticketweb\.com/event/[^\s\"'<>?#]+")
_JSONLD_EVENT = re.compile(r'"@type"\s*:\s*"(?:\w*Event)"')


def render_findings(page_url, html, requests_seen):
    """What a rendered page reveals: [(engine, url, kwargs)] the regular scrape can read, TicketWeb
    event links to resolve, and whether the events exist only in the rendered page."""
    found = platforms(SimpleNamespace(text=html, url=page_url))
    for u in requests_seen:
        for key, rx in _FEED_REQUESTS:
            if rx.search(u):
                if key == "tribe":
                    u = u.split("/wp-json/")[0] + "/wp-json/tribe/events/v1/events"
                elif key == "eventbrite_org":
                    u = EVENTBRITE_ORG_URL.format(id=re.search(r"organizers/(\d+)", u).group(1))
                found.append((key, u, {}))
        m = _ELFSIGHT_BOOT.search(u)
        if m:
            found.append(("elfsight", page_url.split("#")[0], {"widget_id": m.group(1)}))
    seen, uniq = set(), []
    for k, u, kw in found:
        ident = (k, u.rstrip("/"), tuple(sorted(kw.items())))
        if ident not in seen:
            seen.add(ident)
            uniq.append((k, u, kw))
    return {"candidates": uniq, "ticketweb_events": list(dict.fromkeys(_TW_EVENT.findall(html)))[:3],
            "jsonld_events": len(_JSONLD_EVENT.findall(html)), "links_to": outbound([html])}


_TRACKING = re.compile(r"(?i)analytics|pixel|collect|ingest|eventbus|telemetry|beacon|track|_serverless|cee=no|"
                       r"private-events|/formperma/|//capig\.")
_FEED_PATH = re.compile(r"(?i)/(?:api/[^?]*)?(?:events?|calendar(?:-events)?|shows|schedule|performances|lineup)(?:/|\.json|$)")


def _looks_like_event_api(url, content_type, page_url):
    """A JSON response from the venue's own domain that is probably its event list
    (backend.honeys.nyc/api/events/), not a tracker or another company's API."""
    return ("json" in content_type and _base_domain(_domain(url)) == _base_domain(_domain(page_url))
            and not _TRACKING.search(url) and bool(_FEED_PATH.search(urlparse(url).path)))


class Renderer:
    """One headless Chromium for the whole run; images, fonts and media are never loaded."""

    def __init__(self, ua, timeout_ms=15000):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._ctx = self._browser.new_context(user_agent=ua, java_script_enabled=True)
        self._ctx.route("**/*", lambda route: route.abort()
                        if route.request.resource_type in ("image", "font", "media") else route.continue_())
        self.timeout_ms = timeout_ms

    def render(self, url):
        """(final_url, html, [request urls], [JSON event-feed urls]) or None."""
        page = self._ctx.new_page()
        reqs, feeds = [], []
        page.on("request", lambda r: reqs.append(r.url))
        page.on("response", lambda r: feeds.append(r.url)
                if any(_looks_like_event_api(r.url, r.headers.get("content-type", ""), p) for p in {url, page.url})
                else None)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass  # chat widgets and trackers keep some pages busy forever
            return page.url, page.content(), reqs, list(dict.fromkeys(feeds))
        except Exception:
            return None
        finally:
            page.close()

    def close(self):
        self._ctx.close()
        self._browser.close()
        self._pw.stop()


def render_probe(cand, renderer, ua, now=None):
    """Render the venue's home page and the calendar pages it links to; try whatever they reveal."""
    root = _site_root(cand["website"])
    pages = [cand["website"]]
    pages += [p for p in (_page_calendar_links(cand["website"], ua)[0] or [f"{root}/events"])][:2]
    tried, needs_browser, links_to, cands, tw_events, event_apis = [], 0, [], [], [], []
    for url in dict.fromkeys(pages):
        got = renderer.render(url)
        if not got:
            tried.append(f"render {url}: failed")
            continue
        final, html, reqs, feeds = got
        f = render_findings(final, html, reqs)
        event_apis += feeds
        tried.append(f"render {url}: {len(f['candidates'])} feeds/widgets, {f['jsonld_events']} JSON-LD events")
        cands += f["candidates"]
        tw_events += f["ticketweb_events"]
        needs_browser = max(needs_browser, f["jsonld_events"])
        links_to += f["links_to"]
    if tw_events:
        page = ticketweb_venue_page(tw_events, ua)
        if page:
            cands.insert(0, ("ticketweb_venue", page, {}))
    hit = try_candidates(cands, cand, ua, now, tried)
    if hit:
        hit["found_by"] = "rendering"
        return hit
    return {"found": False, "tried": tried, "needs_browser": needs_browser,
            "links_to": list(dict.fromkeys(links_to))[:3], "event_api": list(dict.fromkeys(event_apis))[:2]}


# --- output ----------------------------------------------------------------------------------

def load_discovered(path=DISCOVERED_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if isinstance(d, list):
        d = {"sources": d}
    return {"sources": d.get("sources") or [], "pending": d.get("pending") or [], "excluded": d.get("excluded") or []}


def add_pending(results, path=DISCOVERED_FILE, today=None):
    d = load_discovered(path)
    known = {r.get("url") for k in ("sources", "pending", "excluded") for r in d[k]} | \
            {_domain(r.get("from_website")) for k in ("sources", "pending", "excluded") for r in d[k]}
    added = 0
    for c in results:
        p = c.get("probe") or {}
        if not p.get("found") or p.get("outside"):
            continue  # misses (including venues with no website, whose probe has no url) aren't pending
        site = c.get("website") or p["url"]
        if p["url"] in known or (c.get("website") and _domain(site) in known):
            continue
        kw = p.get("kwargs") or {}
        row = {
            "name": f"{c['name']} (own calendar)", "venue": c["name"], "url": p["url"], "scraper": p["scraper"],
            "kwargs": kw,
            "default_category": None, "from_website": c.get("website"), "website_from": c.get("website_how"),
            "added": (today or datetime.now(timezone.utc).date()).isoformat(),
            "check": f"{p['own_events']} upcoming, {p['matched']} match aggregator listings, "
                     f"{p['extra']} not on aggregators, {p['with_description']} with descriptions, "
                     f"{p['with_price']} with prices"}
        if not {"venue", "default_venue"} & set(kw):
            row["venue_name"] = c["name"]  # the scrape loop stamps it on each event
        d["pending"].append(row)
        added += 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return added


def _tickets_via(p):
    via = list(p.get("links_to") or [])
    for u in p.get("event_api") or []:
        via.append(f"its own JSON feed {u}")
    if p.get("needs_browser"):
        via.append(f"needs a browser ({p['needs_browser']} events once rendered)")
    return ", ".join(via) or "-"


def report(results, ranked_total):
    results = [c for c in results if not (c.get("probe") or {}).get("outside")]
    hits = [c for c in results if (c.get("probe") or {}).get("found")]
    nosite = [c for c in results if not c.get("website") and not (c.get("probe") or {}).get("found")]
    manual = [c for c in results if c.get("website") and not (c.get("probe") or {}).get("found")]
    lines = [f"# Venue discovery, {datetime.now().date()}", "",
             f"Ranked {ranked_total} venues listed only by aggregators; checked the top {len(results)}.", "",
             f"- **{len(hits)}** have a calendar a generic engine can read (added to `pending`)",
             f"- **{len(manual)}** have a website but need a hand-written scraper",
             f"- **{len(nosite)}** have no website we could find", "",
             "## Readable calendars", "",
             "| # | Venue | Shows (60d) | Reader | Matches | Not on aggregators | Descriptions | Prices | URL |",
             "|---|---|---|---|---|---|---|---|---|"]
    for c in hits:
        p = c["probe"]
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {p['scraper']}{' (found by rendering)' if p.get('found_by') else ''} | {p['matched']}/{p['own_events']} "
                     f"| {p['extra']} | {p['with_description']} | {p['with_price']} | {p['url']} |")
    lines += ["", "## Needs a hand-written scraper (busiest first)", "",
              "| # | Venue | Shows (60d) | Listed by | Website | Tickets via | Found via |", "|---|---|---|---|---|---|---|"]
    # 'needs a browser': the rendered page shows events as structured data, but nothing a plain fetch can read
    for c in manual:
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {', '.join(c['aggregators'][:3])} "
                     f"| {c['website']} | {_tickets_via(c['probe'])} | {c['website_how']} |")
    lines += ["", "## No website found", "",
              "| # | Venue | Shows (60d) | Listed by |", "|---|---|---|---|"]
    for c in nosite:
        lines.append(f"| {c['rank']} | {c['name']} | {c['shows']} | {', '.join(c['aggregators'][:3])} |")
    return "\n".join(lines) + "\n"


# --- OpenStreetMap kinds: places that host events but rarely show up on aggregators ----------

OSM_KINDS = {
    "breweries": ['nwr["craft"="brewery"]', 'nwr["microbrewery"="yes"]', 'nwr["industrial"="brewery"]',
                  'nwr["amenity"~"^(bar|pub|biergarten)$"]["name"~"brew|taproom|beer garden",i]'],
    "wine_bars": ['nwr["amenity"="bar"]["bar"="wine"]', 'nwr["amenity"~"^(bar|pub)$"]["name"~"wine|vino",i]',
                  'nwr["shop"="wine"]["name"~"bar|tasting|cellar",i]', 'nwr["craft"="winery"]'],
    "game_shops": ['nwr["shop"~"^(games|board_games|hobby|comics)$"]', 'nwr["leisure"="adult_gaming_centre"]',
                   'nwr["amenity"~"^(cafe|bar|pub)$"]["name"~"game|arcade|board|dice|meeple",i]'],
    "bookstores": ['nwr["shop"="books"]'],
    "bars": ['nwr["amenity"~"^(bar|pub)$"]'],
    "music_venues": ['nwr["amenity"~"^(music_venue|nightclub|theatre|arts_centre|events_venue|community_centre)$"]'],
}


def osm_kind_places(kinds, refresh=False):
    """[{name, website, coords, address}] for named OpenStreetMap places of these kinds that list a website."""
    elements = []
    for kind in kinds:  # one query per kind: a combined region-wide query times out
        path = os.path.join(ROOT, ".cache", f"osm_boston_{kind}.json")
        if refresh or not os.path.exists(path) or time.time() - os.path.getmtime(path) > OSM_MAX_AGE:
            parts = "".join(f'{sel}["name"]({REGION_BBOX});' for sel in OSM_KINDS[kind])
            text = _overpass(f"[out:json][timeout:170];({parts});out center tags;")
            if text is None:
                print(f"OpenStreetMap download failed for {kind}", flush=True)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        with open(path, encoding="utf-8") as f:
            elements += json.load(f).get("elements") or []
    out, seen = [], set()
    for el in elements:
        tags = el.get("tags") or {}
        site = tags.get("website") or tags.get("contact:website")
        if not site or not tags.get("name"):
            continue
        site = site if site.startswith("http") else "https://" + site
        dom = _domain(site)
        if _skip_domain(dom) or dom in seen:
            continue
        seen.add(dom)
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        addr = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
        city = tags.get("addr:city")
        out.append({"name": tags["name"], "website": site, "coords": (lat, lng) if lat and lng else None,
                    "address": ", ".join(x for x in (addr, city, "MA" if city else None) if x) or None})
    return out


def probe_place(place, ua, now=None, min_events=2):
    """A place's own calendar with no aggregator listings to check it against: structured engines
    only (no plain-HTML guessing), and at least min_events upcoming events."""
    cand = {"name": place["name"], "key": norm(place["name"]), "events": 0, "sample": []}
    pages = []
    try:
        cands = [c for c in candidates(place["website"], ua, pages) if c[0] != "html_cards"]
    except Exception as ex:
        return {"found": False, "tried": [f"error: {type(ex).__name__}"]}
    if pages and page_outside_region(pages[0]):
        return {"found": False, "outside": True, "tried": ["home page address is outside the area"]}
    engines, tried = _engines(), []
    for key, url, extra in cands:
        kw = _kwargs(key, cand, extra)
        try:
            found = _upcoming(engines[key](url, ua, **kw), now)
        except Exception as ex:
            tried.append(f"{key} {url}: {type(ex).__name__}")
            continue
        tried.append(f"{key} {url}: {len(found)} upcoming")
        if len(found) < min_events or len(found) > 400:
            continue
        where = collections.Counter(_address_outside_region(e.get("address")) for e in found)
        if where[True] > where[False]:
            return {"found": False, "outside": True, "tried": tried}
        found.sort(key=lambda e: e.get("date") or "")
        return {"found": True, "scraper": key, "url": url, "kwargs": kw, "matched": 0, "own_events": len(found),
                "extra": len(found), "with_description": sum(1 for e in found if (e.get("description") or "").strip()),
                "with_price": sum(1 for e in found if e.get("price")),
                "sample": [{"name": e.get("name"), "date": e.get("date"), "url": e.get("url")} for e in found[:6]],
                "tried": tried}
    return {"found": False, "tried": tried, "links_to": outbound(pages)}


def main_osm_kinds(args):
    import scrapers
    kinds = [k.strip() for k in args.osm_kinds.split(",") if k.strip()]
    bad = [k for k in kinds if k not in OSM_KINDS]
    if bad:
        print(f"unknown kinds: {', '.join(bad)}")
        return 2
    known = {_domain(v.get("url")) for v in scrapers._ALL_VENUES if v.get("url")}
    known |= {_domain(r.get("from_website") or r.get("url")) for rows in load_discovered().values() for r in rows}
    known_urls = {v.get("url") for v in scrapers._ALL_VENUES}
    places = [p for p in osm_kind_places(kinds) if _domain(p["website"]) not in known
              and (not p["coords"] or _in_region(p["coords"]))][:args.top]
    print(f"{len(places)} {'/'.join(kinds)} with a website we don't read yet; probing...", flush=True)
    results = []
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(probe_place, p, scrapers.UA_CHROME): p for p in places}
        for n, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            p = futs[fut]
            try:
                r = fut.result()
            except Exception as ex:
                r = {"found": False, "tried": [f"error: {ex}"]}
            if r.get("found") and r.get("url") in known_urls:   # its feed is one we read already
                r = {"found": False, "tried": r.get("tried", []) + [f"already read: {r['url']}"]}
            c = {"name": p["name"], "website": p["website"], "website_how": "OpenStreetMap", "probe": r,
                 "rank": n, "shows": 0, "aggregators": ["OpenStreetMap"], "domains": {}}
            results.append(c)
            if r.get("found"):
                print(f"  [{n}/{len(places)}] {p['name']}: {r['scraper']} {r['own_events']} upcoming", flush=True)
    results.sort(key=lambda c: c["name"])
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report(results, len(places)))
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, default=str)
    print(f"Report: {args.report}")
    if not args.dry_run:
        print(f"Added {add_pending(results)} to discovered_sources.json (pending)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--events", default=EVENTS_FILE)
    ap.add_argument("--osm-kinds", default=None, metavar="KINDS",
                    help="instead of aggregator venues, probe OpenStreetMap places of these kinds "
                         f"(comma-separated: {', '.join(OSM_KINDS)}) for their own event calendars")
    ap.add_argument("--top", type=int, default=300)
    ap.add_argument("--rank-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--render", type=int, default=0, metavar="N",
                    help="render the N busiest sites no reader could handle in headless Chromium (0 = off; needs playwright)")
    ap.add_argument("--report", default=os.path.join(ROOT, ".cache", "venue_discovery.md"))
    ap.add_argument("--json-out", default=os.path.join(ROOT, ".cache", "venue_discovery.json"))
    args = ap.parse_args(argv)

    import scrapers
    if args.osm_kinds:
        return main_osm_kinds(args)
    with open(args.events, encoding="utf-8") as f:
        data = json.load(f)
    known = {_domain(v.get("url")) for v in scrapers._ALL_VENUES if v.get("url")}
    known |= {_domain(r.get("from_website") or r.get("url")) for k, rows in load_discovered().items() for r in rows}
    ranked = rank(data["venues"], known_domains=known)
    top = ranked[:args.top]
    for i, c in enumerate(top, 1):
        c["rank"] = i
    if args.rank_only:
        for c in top:
            print(f"{c['rank']:4} {c['shows']:4} shows {c['events']:4} ev  {len(c['aggregators'])} agg  {c['name']}"
                  f"  {c['domains'].most_common(1)[0][0] if c['domains'] else ''}")
        return 0

    osm = load_osm()
    for c in top:
        c["website"], c["website_how"] = find_website(c, osm)
        c["already"] = bool(c["website"]) and _domain(c["website"]) in known  # scraped under another name
    top = [c for c in top if not c["already"]]
    for i, c in enumerate(top, 1):
        c["rank"] = i
    missing = [c for c in top if not c["website"]]
    print(f"{len(top)} venues, {len(top) - len(missing)} with a known website; guessing the other {len(missing)}...",
          flush=True)
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        for c, site in zip(missing, pool.map(lambda c: guess_website(c, scrapers.UA_CHROME), missing)):
            if site and _domain(site) not in known:
                c["website"], c["website_how"] = site, "guessed from the name, checked against its home page"
    # Ticket-platform pages, found from our own data rather than the venue's site
    print("Looking up DICE venue ids and TicketWeb venue pages...", flush=True)
    dice = dice_venues(scrapers.UA_CHROME)
    known_urls = {(v.get("url") or "").rstrip("/") for v in scrapers._ALL_VENUES}
    # Platform pages are cheap to find, so every ranked venue gets them, not just the top N
    rest = [c for c in ranked[args.top:] if not (c.get("website") and _domain(c["website"]) in known)]
    for c in rest:
        c.setdefault("website", None)
        c.setdefault("website_how", None)
    for c in top + rest:
        c["direct"] = []
        if c["key"] in dice and dice[c["key"]][0] not in known_urls:
            c["direct"].append(("dice_venue", dice[c["key"]][0], {}))
    tw_todo = [c for c in top + rest if c["ticketweb_events"]]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for c, page in zip(tw_todo, pool.map(lambda c: ticketweb_venue_page(c["ticketweb_events"], scrapers.UA_CHROME),
                                             tw_todo)):
            if page and page.rstrip("/") not in known_urls:
                c["direct"].insert(0, ("ticketweb_venue", page, {}))
    print(f"  DICE pages for {sum(1 for c in top if any(k == 'dice_venue' for k, _, _ in c['direct']))}, "
          f"TicketWeb pages for {sum(1 for c in top if any(k == 'ticketweb_venue' for k, _, _ in c['direct']))}", flush=True)
    extra = [c for c in rest if c["direct"]]
    for i, c in enumerate(extra, len(top) + 1):
        c["rank"] = i
    top = top + extra
    todo = [c for c in top if c["website"] or c["direct"]]
    print(f"{len(todo)} with a website or ticket-platform page; probing...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(probe, c, scrapers.UA_CHROME): c for c in todo}
        for n, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            c = futs[fut]
            try:
                c["probe"] = fut.result()
            except Exception as ex:
                c["probe"] = {"found": False, "tried": [f"error: {ex}"]}
            if c["probe"]["found"]:
                print(f"  [{n}/{len(todo)}] #{c['rank']} {c['name']}: {c['probe']['scraper']} "
                      f"{c['probe']['matched']}/{c['probe']['own_events']} match", flush=True)

    if args.render:
        failed = sorted((c for c in todo if c.get("website") and not c["probe"].get("found")
                         and not c["probe"].get("outside")), key=lambda c: c["rank"])[:args.render]
        try:
            renderer = Renderer(scrapers.UA_CHROME)
        except Exception as ex:
            print(f"Skipping the render step ({type(ex).__name__}: {ex}); pip install playwright && "
                  f"python -m playwright install chromium", flush=True)
            failed = []
        if failed:
            print(f"Rendering {len(failed)} sites in headless Chromium...", flush=True)
        for n, c in enumerate(failed, 1):
            try:
                r = render_probe(c, renderer, scrapers.UA_CHROME)
            except Exception as ex:
                r = {"found": False, "tried": [f"render error: {type(ex).__name__}"]}
            r["tried"] = c["probe"].get("tried", []) + r.get("tried", [])
            r["links_to"] = r.get("links_to") or c["probe"].get("links_to")
            c["probe"] = r
            if r.get("found"):
                print(f"  [{n}/{len(failed)}] #{c['rank']} {c['name']}: {r['scraper']} "
                      f"{r['matched']}/{r['own_events']} match (after rendering)", flush=True)
        if failed:
            renderer.close()

    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report(top, len(ranked)))
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump([{**c, "domains": dict(c["domains"])} for c in top], f, indent=1, default=str)
    print(f"Report: {args.report}")
    if not args.dry_run:
        print(f"Added {add_pending(top)} to discovered_sources.json (pending)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
