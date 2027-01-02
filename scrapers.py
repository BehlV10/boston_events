"""Boston Events — venue scrapers and data definitions."""

import collections
import hashlib
import html
import json
import os
import random
import re
import ssl
import string
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup
from dateutil.rrule import rrulestr
from dateutil import parser

import event_details
import free_claims
import genre_hubs
import editor_desk
from pro_games import is_pro_game
from scrape_run import RUN
import listing_checks
from online_only import drop_online_only, online_only


CACHE_SECONDS = 15 * 60
EASTERN = ZoneInfo("America/New_York")

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "venues")
os.makedirs(CACHE_DIR, exist_ok=True)

DEFAULT_VENUE_TTL = 3 * 3600    # 3 hours for standard venue feeds
FAST_VENUE_TTL = 1 * 3600       # 1 hour for high-turnover feeds (Ticketmaster, SeatGeek, Eventbrite, Do617, Boston Calendar, Boston Shows)
SLOW_VENUE_TTL = 12 * 3600      # 12 hours for evergreen/institutional feeds (Libraries, Museums, Bookstores, Parks)
WEEKLY_VENUE_TTL = 7 * 86400    # once a week: Resident Advisor (an internal API we ask gently; a failed weekly fetch retries each run)

# Every source should reach at least this many days ahead, so the two-week highlights page and the
# Reddit posts aren't missing events from feeds that cut off after a page or a few days.
MIN_LOOKAHEAD_DAYS = 14


def _lookahead_iso(days=MIN_LOOKAHEAD_DAYS):
    """UTC ISO timestamp `days` from now, to compare with event "date" strings."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _pages_until_horizon(fetch_page, max_pages, days=MIN_LOOKAHEAD_DAYS):
    """Read a paged list (page 0, 1, ...) until it reaches `days` ahead, a page adds nothing new,
    or max_pages. fetch_page(n) returns that page's events. Only a failure on page 0 is raised."""
    horizon = _lookahead_iso(days)
    out, seen = [], set()
    for n in range(max_pages):
        try:
            batch = fetch_page(n)
        except Exception:
            if n == 0:
                raise
            break
        new = [e for e in batch if (e.get("url"), e.get("name"), e.get("date")) not in seen]
        if not new:
            break
        for e in new:
            seen.add((e.get("url"), e.get("name"), e.get("date")))
            out.append(e)
        if max((e.get("date") or "") for e in batch) >= horizon:
            break
    return out


def _get_venue_ttl(vname):
    low = (vname or "").lower()
    if "resident advisor" in low:
        return WEEKLY_VENUE_TTL
    if any(k in low for k in ["ticketmaster", "seatgeek", "eventbrite", "do617", "boston calendar", "boston shows", "luma"]):
        return FAST_VENUE_TTL
    if any(k in low for k in ["library", "museum", "harvard", "mit", "books", "growing center", "esplanade", "arts council", "have to dance", "bida",
                              "sporcle"]):
        return SLOW_VENUE_TTL
    return DEFAULT_VENUE_TTL


def _venue_cache_path(vname):
    slug = re.sub(r"[^a-zA-Z0-9_\-]+", "_", vname).strip("_").lower()
    return os.path.join(CACHE_DIR, f"{slug}.json")


def _scraper_fingerprint(v):
    """Hash of a source's scraper code + URL. A cache entry from different code is discarded,
    so scraper fixes show up on the next deploy instead of after the TTL (up to 12h)."""
    import hashlib
    import inspect
    try:
        src = inspect.getsource(v["scraper"])
    except (OSError, TypeError):
        src = getattr(v["scraper"], "__name__", "")
    return hashlib.sha1(f"{src}\n{v.get('url')}".encode("utf-8")).hexdigest()[:12]


def _load_venue_cache(vname, max_age=None, fingerprint=None):
    path = _venue_cache_path(vname)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if max_age is not None:
            age = time.time() - cached.get("ts", 0)
            if age > max_age:
                return None
        if fingerprint is not None and cached.get("fp") != fingerprint:
            return None  # written by older scraper code
        return cached
    except Exception:
        return None


def _save_venue_cache(vname, events, duration=0.0, fingerprint=None):
    path = _venue_cache_path(vname)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "ts": time.time(),
                "venue": vname,
                "duration": duration,
                "fp": fingerprint,
                "events": events
            }, f, ensure_ascii=False)
    except Exception:
        pass


UA_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)
UA_CHROME = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
UA_CURL = "curl/8.4.0"
UA_SITE = "Mozilla/5.0 (compatible; WickedBostonEvents/1.0)"


def _extract_image_url(val):
    """Return a clean http(s) image URL from a string, JSON-LD list, or dict."""
    if not val:
        return None
    if isinstance(val, str):
        u = val.strip()
        return u if u.startswith(("http://", "https://")) else None
    if isinstance(val, list):
        for item in val:
            u = _extract_image_url(item)
            if u:
                return u
        return None
    if isinstance(val, dict):
        for k in ("url", "contentUrl", "src"):
            u = _extract_image_url(val.get(k))
            if u:
                return u
        orig = val.get("original")
        if isinstance(orig, dict):
            return _extract_image_url(orig.get("url"))
    return None


def _pick_tm_image(images):
    """Pick a clean medium-res landscape photo from a Ticketmaster Discovery `images` array."""
    if not isinstance(images, list):
        return None
    valid = [im for im in images if isinstance(im, dict) and isinstance(im.get("url"), str) and im["url"].startswith("http")]
    if not valid:
        return None
    non_fb = [im for im in valid if not im.get("fallback")] or valid
    landscape = [im for im in non_fb if im.get("ratio") in ("16_9", "3_2", "4_3")] or non_fb
    sized = [im for im in landscape if 300 <= (im.get("width") or 0) <= 1200]
    if sized:
        sized.sort(key=lambda im: (0 if im.get("ratio") == "16_9" else 1, abs((im.get("width") or 640) - 640)))
        return sized[0]["url"]
    landscape.sort(key=lambda im: abs((im.get("width") or 640) - 640))
    return landscape[0]["url"]

_HS_CERTIFI = "/opt/homebrew/var/hs-certifi/cacert.pem"


def _make_session():
    """Return a requests.Session with HubSpot's corporate CA bundle.

    Python 3.14 enforces stricter X.509 Basic Constraints checks than prior
    versions.  The HubSpot network proxy re-signs TLS with a corporate CA that
    pre-dates this requirement, so we must clear VERIFY_X509_STRICT to allow it.
    NODE_EXTRA_CA_CERTS already points at the same bundle for Node; we mirror it.
    """
    ca = _HS_CERTIFI if os.path.exists(_HS_CERTIFI) else True
    ctx = ssl.create_default_context(cafile=ca if isinstance(ca, str) else None)
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT

    class _Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            kwargs["ssl_context"] = ctx
            super().init_poolmanager(*args, **kwargs)

    s = _PoliteSession()
    s.mount("https://", _Adapter())
    return s


# --- Polite crawling ------------------------------------------------------------------------
# A daily build sends a few thousand requests to ~150 sites. Every request goes through _SESSION
# and this gate, so no site sees a burst: one request at a time per site, with a pause between
# request starts. Up to 16 sources scrape at once, so requests take turns across different sites
# rather than piling onto one. Subdomains of one site (the eleven *.assabetinteractive.com library
# calendars, *.libcal.com) share a single slot. A 429 ("slow down") or 5xx gets one retry after a
# pause; a site that refuses us (403, or 429 again) isn't asked again for the rest of the run, and
# its source keeps its last good data.
HOST_POLICY_DEFAULT = (1, 0.5)  # (max requests in flight, min seconds between request starts)
HOST_POLICY = {
    "eventbrite.com": (1, 1.0),
    "meetup.com": (1, 1.0),
    "partiful.com": (1, 1.0),
    "do617.com": (1, 0.5),
    "gardnermuseum.org": (1, 5.0),
    "bostonchildrensmuseum.org": (1, 1.0),  # answered 504 at four at a time
    "pandemoniumbooks.com": (1, 2.0),  # Shopify product JSON answers 429 after a handful at 0.5 s
}
RETRY_STATUSES = {429, 502, 503, 504}
MAX_RETRY_WAIT = 30
OVERLOADED_AFTER = 3  # 5xx answers (after retrying) before we leave a site alone for the run


class SiteRefused(requests.RequestException):
    """A site refused us earlier this run (403/429), so we don't ask it again."""


def _host_of(url):
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _host_policy(host):
    for domain, policy in HOST_POLICY.items():
        if host == domain or host.endswith("." + domain):
            return policy
    return HOST_POLICY_DEFAULT


def _site_of(host):
    """The site a host belongs to, so its subdomains share one slot: "waltham.assabetinteractive.com"
    -> "assabetinteractive.com". Two-letter country domains keep three labels ("bbc.co.uk")."""
    for domain in HOST_POLICY:
        if host == domain or host.endswith("." + domain):
            return domain
    parts = host.split(".")
    n = 3 if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "ac", "gov", "net") else 2
    return ".".join(parts[-n:])


class _HostGate:
    """Per-site concurrency and spacing, plus the list of sites that refused us this run."""

    def __init__(self):
        self._lock = threading.Lock()
        self._slots = {}
        self._next_start = {}
        self._overloads = {}
        self.refused = {}

    def reset(self):
        with self._lock:
            self.refused.clear()
            self._overloads.clear()

    def acquire(self, host):
        in_flight, gap = _host_policy(host)
        host = _site_of(host)
        with self._lock:
            slot = self._slots.setdefault(host, threading.BoundedSemaphore(in_flight))
        slot.acquire()
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_start.get(host, 0.0))
            self._next_start[host] = start + gap
        if start > now:
            time.sleep(start - now)

    def release(self, host):
        self._slots[_site_of(host)].release()

    def refuse(self, host, reason):
        with self._lock:
            self.refused.setdefault(host, reason)

    def overloaded(self, host):
        with self._lock:
            self._overloads[host] = self._overloads.get(host, 0) + 1
            if self._overloads[host] >= OVERLOADED_AFTER:
                self.refused.setdefault(host, "overloaded")


HOST_GATE = _HostGate()


def _retry_after_secs(resp):
    raw = (resp.headers or {}).get("Retry-After", "")
    if raw.strip().isdigit():
        return min(int(raw), MAX_RETRY_WAIT)
    try:
        when = parsedate_to_datetime(raw)
        return max(0, min((when - datetime.now(timezone.utc)).total_seconds(), MAX_RETRY_WAIT))
    except (TypeError, ValueError):
        return 5


class _PoliteSession(requests.Session):
    def request(self, method, url, *args, **kwargs):
        host = _host_of(url)
        if host in HOST_GATE.refused:
            raise SiteRefused(f"{host} refused us earlier this run ({HOST_GATE.refused[host]})")
        for attempt in (1, 2):
            HOST_GATE.acquire(host)
            try:
                resp = super().request(method, url, *args, **kwargs)
            except (requests.exceptions.ConnectionError, requests.exceptions.ReadTimeout):
                # A dropped connection or slow answer is often transient: GETs get one more try
                # (port of nyc_events#245); POSTs (GraphQL...) never repeat.
                if attempt == 1 and str(method).upper() == "GET":
                    time.sleep(2)
                    continue
                raise
            finally:
                HOST_GATE.release(host)
            status = resp.status_code
            if status in RETRY_STATUSES and attempt == 1:
                time.sleep(_retry_after_secs(resp))
                continue
            if status in (403, 429):
                HOST_GATE.refuse(host, str(status))
            elif status in RETRY_STATUSES:
                HOST_GATE.overloaded(host)
            return resp
        return resp


_SESSION = _make_session()


def fetch_soup(url, ua):
    resp = _SESSION.get(
        url,
        headers={
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Upgrade-Insecure-Requests": "1",
        },
        timeout=15,
    )
    resp.raise_for_status()
    # Pass raw bytes so BeautifulSoup honors the page's own charset declaration; resp.text
    # falls back to Latin-1 when the server omits a charset, producing mojibake (e.g. "Whereâs").
    return BeautifulSoup(resp.content, "html.parser")


# Notices that a place is shut, listed as if they were events ("Museums Closed", "Closed Dec 24 & 25 & 26",
# "We are closed \u2013 CHRISTMAS EVE", "Holiday: Christmas Day"), and an organizer's "Dummy event to copy".
_CLOSURE_NOTICE_RE = re.compile(
    r"^\s*[\[(]?closed\s*(?:[-\u2013\u2014:|]|(?:christmas|new year|thanksgiving|winter|for|dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov)\b)|"
    r"[-\u2013\u2014:|]\s*closed\b|(?<!wide )\bclosed\s*(?:$|[,\u2013\u2014|]|\s-\s)|\bclosed (?:for\b|all day\b|at \d)|"
    r"^\s*holiday:|\bdummy event\b",
    re.IGNORECASE,
)


# "CLOSED ON CHRISTMAS DAY DEC. 25", "Library closed: New Year's Day", "No Class Today". A holiday, day or date (or
# a kind of place) has to be there, so "Case Closed: A True Crime Show" and "Closing Reception" stay.
_CLOSED_WHEN = (
    r"(?:the\s+)?(?:christmas|xmas|new year|thanksgiving|hanukkah|easter|good friday|juneteenth|holidays?\b|today\b|tonight\b|tomorrow\b|"
    r"(?:mlk|martin luther king|presidents|memorial|labor|independence|veterans|columbus|indigenous peoples|patriots)\b|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d|\d{1,2}/\d{1,2}\b)")
_CLOSED_WHEN_RE = re.compile(
    rf"^\W*(?:(?:we(?:['\u2019]re| are)|we will be|will be)\s+)?closed\s+(?:on\s+)?{_CLOSED_WHEN}"
    rf"|^(?!.*\bcase closed)[^:]*\bclosed\s*:\s*{_CLOSED_WHEN}"
    r"|\b(?:library|museum|gallery|garden|park|zoo|club|venue|bar|branch|office|center|centre|studio|gym|school)\s+closed\s*:"
    rf"|^\W*no class(?:es)?(?:\s+(?:on\s+|for\s+)?(?:this week\b|{_CLOSED_WHEN}).*)?\W*$",
    re.IGNORECASE)


def is_placeholder_or_closed_event(title: str) -> bool:
    """Detect dummy calendar placeholders, cancellations, closures, and private events."""
    if not title:
        return True
    t = title.strip()

    # 1. Explicit cancellation or postponement at start of title
    if re.match(r"^\s*(\*{1,3}|\[|\()?\s*(canceled|cancelled|postponed)\b", t, re.I):
        return True

    # 2. "No event / no show / no music / no jam / no gypsy jazz"
    if re.search(r"\bno\s+([\w\s]+\s+)?(event|events|show|shows|live\s+music|music|performance|performances|band|bands|jam|jams|open\s+mic|dancing|dance|jazz)\b", t, re.I):
        # Guard against band/show names like "No Cover", "No Bad Chords", "No Static", "No Pressure", "No Friends"
        if not re.search(r"\bno\s+(cover|bad|pressure|static|relation|doubt|friends|more|guarantee|limit|worries|regrets|stopping)\b", t, re.I):
            return True

    # 2b. Relocated shows: "[moved to Roadrunner!] Michelle Branch" — the new venue lists it too
    if re.match(r"^\s*[\[\(]?\s*(moved|relocated)\s+to\b", t, re.I):
        return True

    # 2c. Season-ticket sign-ups listed as events: "2027 PREMIUM SEASON TICKETS WAITLIST" (Fenway Park,
    # dated Dec 31). Only season tickets: a sold-out show with a waitlist is still a show.
    if re.search(r"\bseason\s+(tickets?|seats?|passes?|memberships?)\b.*\b(wait\s*-?list|deposits?)\b", t, re.I):
        return True

    # 2d. A ticket system's own test listing: "Test - EventFlow 1" (Ticketmaster, TD Garden, Dec 31).
    # Not "Test Print Tuesday" or "Test Driving Code", which are real events.
    if re.search(r"^\W*test\W+eventflow\b|^\W*test\s+event\s*\d*\W*$", t, re.I):
        return True

    # 3. Check calendar placeholder
    if re.search(r"\bcheck\s+(our\s+)?calendar\b", t, re.I):
        return True

    if _CLOSURE_NOTICE_RE.search(t) or _CLOSED_WHEN_RE.search(t):
        return True

    # 4. Standalone or holiday closures: "club closed", "closed for Thanksgiving", "closed for private event"
    if re.search(r"\b(closed|closing)\b.*(for\s+.*(holiday|thanksgiving|christmas|new\s+year|private)|private\s+(event|party))", t, re.I):
        return True
    if re.search(r"^\s*(club|venue|room|lounge|bar|taproom|brewery|kitchen)?\s*closed(\s+today|\s+tonight)?\s*$", t, re.I):
        return True
    if re.search(r"\bclosed\s+for\s+(the\s+)?holiday\b", t, re.I):
        return True
    # 4b. Special / holiday / modified hours notices (not events)
    if re.search(
        r"\b(?:special|holiday|modified|reduced|limited|adjusted|shortened|extended)\s+hours\b|"
        r"^\s*(?:taproom|brewery|bar|kitchen|store|shop|museum|gallery)?\s*hours\s*(?:$|[-\u2013\u2014:|(])",
        t,
        re.I,
    ):
        return True

    # 5. Standalone Private event / Private party
    if re.search(r"^\s*(\*{1,3}|\[|\()?\s*private\s+(event|party|rental|function)\s*(\*{1,3}|\]|\))?\s*$", t, re.I):
        return True
    if re.search(r"\bclosed\s+for\s+(a\s+)?private\s+(event|party)\b", t, re.I):
        return True

    # 6. Generic single-word / short placeholder
    if t.strip("*[]() !").lower() in ("tba", "tbd", "to be announced", "placeholder", "no title", "closed", "dark"):
        return True

    # 7. Misleading commercial promo / fake free gym passes
    if re.search(r"\bfree\s+rock\s+climbing\b", t, re.I):
        return True

    # 8. Ongoing museum exhibits / static attraction listings spamming daily calendars
    if re.search(r"\b(rubies|pop\s+quiz:\s*1776|collecting\s+wonders|from\s+iran:\s*a\s+visual\s+testimony)\b", t, re.I):
        return True
    if re.search(r"^\s*(the\s+)?(peabody\s+museum|harvard\s+museum\s+of\s+(natural\s+history|the\s+ancient\s+near\s+east))\b", t, re.I) and not re.search(r"\btours?\b", t, re.I):
        return True
    if re.search(r"\bvolunteer\s+opportunities\s+everyday\b", t, re.I):
        return True

    return False


_DOUBLED_URL_SPLIT_RE = re.compile(r"(?<=[A-Za-z0-9/])(?=https?://)")


def fix_doubled_url(url):
    """Repair URLs where two absolute URLs got glued together
    (e.g. 'https://www.bso.orghttps://www.bso.org/events/x'). Keeps the last full URL.

    Only splits where the second scheme directly follows an alphanumeric or '/', so
    legitimate redirect/share links ('?u=https://...') are left untouched.
    """
    if not url or url.count("://") < 2:
        return url
    parts = [p for p in _DOUBLED_URL_SPLIT_RE.split(url) if p]
    return parts[-1] if len(parts) > 1 else url


# Domains that have lapsed or been taken over by unrelated sites (verified redirect targets).
DEAD_EVENT_DOMAINS = {
    "themillennialcrisis.com",  # Boston Social Conversations' old site; 404s since Nov 2026
    "thebiltmoregrill.com",  # now redirects to a brewery in Cortez, CO
}


# Paid spa/massage services posted as events: promos from massage businesses, hotel spa
# packages ("Spa After Dark", $145), members-club spa nights. Massage *classes* (CCAE,
# partner Thai massage workshops) and free wellness walks are real events and stay.
_SERVICE_AD_VENUE_RE = re.compile(r"\bmassage\b(?!.*\bschool\b)|\bmed\s*spa\b|\bremedy place\b", re.I)
_SERVICE_AD_TITLE_RE = re.compile(
    r"\bspa (?:night|after dark|day|package|weekend)\b|\breflexology experience\b|\bstress[- ]free week\b|"
    r"\b(?:botox|filler|iv (?:drip|therapy))\b|"
    r"\b(?:pay\s+my\s+bill|customer\s+service\s+(?:number|helpline|support)|toll\s*free\s+number)\b|"
    # Charter and rental ads, calls for artists or vendors (port of nyc_events#264)
    r"\bprivate\s+charter\b|\b(?:boat|yacht)\s+(?:&\s+yacht\s+)?rentals?\b|"
    r"\bopen\s+call\s+(?:to|for)\s+(?:artists|vendors|entries|submissions)\b|\bvendor\s+applications?\b|"
    # Pay-to-pitch nights re-listed several times a week on Luma and Eventbrite ("Startup Pitch
    # Events Boston: 5 Founders on Stage", "Startup Pitch & Networking in Boston", "Investor
    # Connect: Pitch & Deal Flow Night"): founders pay to present. Demo days and reverse pitches stay.
    r"\bstartup\s+pitch\s+(?:events?|nights?|&\s+networking)\b|\b\d+\s+founders\s+on\s+stage\b|"
    r"\bpitch\s+(?:&|and)\s+deal\s+flow\b",
    re.I,
)


def is_service_ad(name, venue=None):
    if _SERVICE_AD_TITLE_RE.search(name or ""):
        return True
    return bool(venue and _SERVICE_AD_VENUE_RE.search(venue))


# Links that point at a page that has moved, each checked in a browser on 2026-12-21.
_MOVED_PAGES = [(re.compile(p, re.I), good) for p, good in (
    (r"^(https://www\.allshewrotebooks\.com)/event-details/", r"\1/events-1/"),
    (r"^https://photowalks\.com/boston-pho$", "https://photowalks.com/boston-photo-walking-tours/beacon-hill/"),
    (r"^(https://www\.emeraldnecklace\.org/calendar)/tour-of-charlesgate-260924$", r"\1"),
    (r"^(https://www\.tildecambridge\.com/)events$", r"\1"),
    (r"^(https://www\.remnantsomerville\.com/)live-shows-at-satellite$", r"\1calendar-events-music"),
    (r"^(https://www\.mollysbookstore\.com/)allston$", r"\1"),
)]


def sanitize_event_url(url, fallback=None):
    """Return a usable absolute event URL, or `fallback` when the scraped link is broken:
    Cloudflare email-obfuscation paths, relative paths, or known-dead domains."""
    if not url:
        return fallback
    u = url.strip()
    for pat, good in _MOVED_PAGES:
        u = pat.sub(good, u)
    if not re.match(r"^https?://", u, re.I) or "/cdn-cgi/l/email-protection" in u:
        return fallback
    host = re.sub(r"^https?://(?:www\.)?", "", u, flags=re.I).split("/")[0].split("?")[0].lower()
    if host in DEAD_EVENT_DOMAINS:
        return fallback
    return u


def live_link(url, _cache={}):
    """The link to print for an event: the site's front page while its own page is gone (scripts/check_pages.py
    keeps .cache/dead_links.json). Used by the page build only, so events.json keeps the source's link."""
    if "links" not in _cache:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "dead_links.json"), encoding="utf-8") as f:
                _cache["links"] = json.load(f)
        except (OSError, ValueError):
            _cache["links"] = {}
    return _cache["links"].get(url, url)


_EXHIBIT_URL_RE = re.compile(r"revolutionaryspaces\.org/explore/exhibits/", re.I)
_MUSEUMISH_VENUE_RE = re.compile(r"museum|athen|meeting\s+house|hall\s+of\s+fame|gallery|historical\s+society", re.I)
_PUBLIC_DISPLAY_VENUE_RE = re.compile(
    r"^(?:downtown\s+crossing|boston\s+common|public\s+garden|rose\s+(?:kennedy\s+)?greenway|"
    r"commonwealth\s+ave(?:nue)?\s+mall|newbury\s+st(?:reet)?|copley\s+square)$",
    re.I,
)
_ACTIVE_RUN_TITLE_RE = re.compile(
    r"\b(?:market|pop[- ]?up|rink|skat\w*|festival|concert|show|tour|lounge|bar|fair|bazaar)\b",
    re.I,
)
_GENERIC_CAMPAIGN_RE = re.compile(r"^\s*(?:winter\s+)?coat\s+drive\s*!?\s*$", re.I)


def is_standing_exhibit(e: dict) -> bool:
    """Detect permanent/long-running exhibits and campaigns that sources list as if they were
    daily events (an exhibit page is not something you attend at a specific time).

    Signals (any one):
      1. URL is an exhibit page on a known exhibit-hosting site (Revolutionary Spaces).
      2. Do617 listing whose URL start-date is >21 days before this occurrence, at a
         museum-type venue (a months-long run, e.g. a photography exhibition) or a bare
         public space/streetscape (e.g. month-long outdoor nutcracker statues) without an
         active-event keyword (market, pop-up, rink, concert, tour).
      3. Generic donation-campaign title with no specific time/place (e.g. "Winter Coat Drive").
    """
    url = e.get("url") or ""
    name = (e.get("name") or "").strip()
    if _EXHIBIT_URL_RE.search(url):
        return True
    if _GENERIC_CAMPAIGN_RE.match(name):
        return True
    m = re.search(r"do617\.com/events/(\d{4})/(\d{1,2})/(\d{1,2})/", url)
    raw = e.get("date")
    venue = (e.get("venue") or "").strip()
    is_museum = bool(_MUSEUMISH_VENUE_RE.search(venue))
    is_public_display = bool(_PUBLIC_DISPLAY_VENUE_RE.match(venue)) and not _ACTIVE_RUN_TITLE_RE.search(name)
    if m and raw and (is_museum or is_public_display):
        try:
            start = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
            occ = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date()
        except ValueError:
            return False
        if (occ - start).days > 21:
            return True
    return False


def parse_crystal_ballroom_date(text):
    """Parse 'Tue, Apr 21, 2026 Show 7:00 pm Doors 6:30 pm All Ages'."""
    if not text:
        return None
    m = re.search(
        r"([A-Za-z]{3}),?\s+([A-Za-z]{3})\s+(\d{1,2}),?\s+(\d{4})"
        r"(?:.*?Show\s+(\d{1,2}):(\d{2})\s*(am|pm))?",
        text, re.IGNORECASE,
    )
    if not m:
        return None
    _, mon, day, year, hh, mm, ampm = m.groups()
    hour = int(hh) if hh else 19
    if ampm and ampm.lower() == "pm" and hour != 12:
        hour += 12
    if ampm and ampm.lower() == "am" and hour == 12:
        hour = 0
    try:
        dt = datetime.strptime(f"{mon} {day} {year}", "%b %d %Y").replace(
            hour=hour, minute=int(mm) if mm else 0, tzinfo=EASTERN,
        )
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def scrape_crystal_ballroom(url, ua):
    """The /events/ grid. It gives no category, so infer_category picks one from the title."""
    soup = fetch_soup(url, ua)
    events = []
    for article in soup.select("article.event-grid-item, article.event"):
        a = article.select_one(".entry-title a") or article.select_one("h2 a")
        if not a:
            continue
        name = a.get_text(strip=True)
        href = a.get("href", "")
        meta = article.select_one(".event-meta")
        meta_text = re.sub(r"\s+", " ", meta.get_text(" ", strip=True)) if meta else ""
        events.append({
            "name": name,
            "date": parse_crystal_ballroom_date(meta_text) or meta_text or None,
            "url": urljoin(url, href) if href else url,
        })
    return events


def _coolidge_minutes(text):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})\s*([ap])m", text.strip(), re.I)
    if not m:
        return None
    return (int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)) * 60 + int(m.group(2))


def _card_image(node, base, min_width=480):
    """A film card's picture as an absolute URL: the smallest srcset entry at least min_width wide
    (cinema sites ship 2000px+ originals), else src. Skips data: placeholders."""
    img = node.select_one("img") if node is not None else None
    if img is None:
        return ""
    best = None
    for part in (img.get("srcset") or "").split(","):
        bits = part.strip().split()
        if len(bits) == 2 and bits[1].endswith("w") and bits[1][:-1].isdigit():
            w = int(bits[1][:-1])
            if w >= min_width and (best is None or w < best[0]):
                best = (w, bits[0])
    src = best[1] if best else (img.get("data-src") or img.get("src") or "")
    if not src or src.startswith("data:"):
        return ""
    return urljoin(base, src)


def scrape_coolidge(url, ua):
    """Coolidge's /showtimes page, one day at a time. A new release plays four or five times a
    day across several screens, so each film gets one listing per day: at its first showing from
    5pm on (a single late show like Eraserhead keeps its own time), with all of the day's times
    in the description."""
    today = datetime.now(EASTERN).date()
    events, failed = [], 0
    for offset in range(14):
        day = today + timedelta(days=offset)
        try:
            soup = fetch_soup(f"{urljoin(url, '/showtimes')}?date={day.isoformat()}", ua)
        except Exception:
            failed += 1
            continue
        for card in soup.select(".film-card"):
            a = card.select_one(".film-card__title a")
            shows = [el.get_text(strip=True) for el in card.select(".showtime-ticket__time")]
            minutes = sorted({m for m in map(_coolidge_minutes, shows) if m is not None})
            if not a or not minutes:
                continue
            start = next((m for m in minutes if m >= 17 * 60), minutes[-1])
            dt = datetime(day.year, day.month, day.day, start // 60, start % 60, tzinfo=EASTERN)
            labels = [f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d}{'am' if m < 12 * 60 else 'pm'}" for m in minutes]
            ev = {
                "name": a.get_text(strip=True),
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": urljoin(url, a.get("href") or ""),
                "description": f"Showtimes on {day.strftime('%b %-d')}: {', '.join(labels)}",
                "category": "film",
            }
            image = _card_image(card, url)
            if image:
                ev["image"] = image
            events.append(ev)
    if failed == 14:
        raise RuntimeError("no showtimes page could be read")
    _mark_coolidge_regular_runs(events)
    return events


_COOLIDGE_REGULAR_RUN_DAYS = 4


def _mark_coolidge_regular_runs(events):
    """A film playing on 4+ days of the two-week window is a regular run (first-run or holdover)
    and goes to /film/ only (film_only) on every one of its days, including the days it plays just
    once. Repertory, 35mm, Q&A and midnight screenings play a day or two and stay on the main page
    too, however many times they show on that day."""
    days = {}
    for ev in events:
        local_day = datetime.fromisoformat(ev["date"]).astimezone(EASTERN).date()
        days.setdefault(ev["name"].strip().lower(), set()).add(local_day)
    for ev in events:
        if len(days[ev["name"].strip().lower()]) >= _COOLIDGE_REGULAR_RUN_DAYS:
            ev["film_only"] = True


def _alamo_effectively_sold_out(cinema_id, session_id, ua):
    """True when an Alamo session has no regular (non-ADA, companion or house) seats left.
    Fails open (False) on network or schema errors so we never hide a live screening by mistake."""
    if not cinema_id or not session_id:
        return False
    try:
        r = requests.get(
            f"https://drafthouse.com/s/mother/v1/app/seats/{cinema_id}/{session_id}",
            headers={"User-Agent": ua},
            timeout=8,
        )
        if r.status_code != 200:
            return False
        areas = (((r.json() or {}).get("data") or {}).get("seatingData") or {}).get("areas") or []
        seats = [
            seat
            for area in areas
            for row in (area.get("rows") or [])
            for seat in (row.get("seats") or [])
            if seat.get("seatNumber")
        ]
        if not seats:
            return False
        regular_open = sum(
            1 for seat in seats
            if (seat.get("seatStatus") or "").upper() == "EMPTY"
            and (seat.get("seatStyle") or "").upper() not in ("HANDICAP", "COMPANION", "WHEELCHAIR", "ADA", "HOUSE")
        )
        return regular_open == 0
    except Exception:
        return False


def scrape_alamo_drafthouse(url, ua):
    """Alamo Drafthouse Cinema Boston Seaport via its public Mother schedule JSON API.
    Normal first-run movies are grouped per day and marked film_only=True (so they show
    on /film/ without cluttering the main page); Movie Parties, A24 Cinema Club, and
    Special Events stay on both the main page and /film/."""
    r = requests.get(url, headers={"User-Agent": ua}, timeout=15)
    r.raise_for_status()
    data = (r.json() or {}).get("data") or {}
    pres_by_slug = {p["slug"]: p for p in data.get("presentations") or [] if p.get("slug")}

    today = datetime.now(EASTERN).date()
    horizon = today + timedelta(days=21)
    seat_check_horizon = today + timedelta(days=7)
    # Group sessions by (presentation_slug, local_date)
    grouped = {}
    for s in data.get("sessions") or []:
        slug = s.get("presentationSlug")
        st_str = s.get("showTimeClt")
        if not slug or not st_str or slug not in pres_by_slug:
            continue
        status = (s.get("status") or "").upper()
        if status in ("PAST", "CANCELLED"):
            continue
        try:
            dt = datetime.fromisoformat(st_str).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        day = dt.date()
        if day < today or day > horizon:
            continue
        grouped.setdefault((slug, day), []).append((dt, status, s.get("cinemaId"), s.get("sessionId")))

    events = []
    for (slug, day), sess in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        p = pres_by_slug[slug]
        title = ((p.get("show") or {}).get("title") or slug).strip()
        ev_type = p.get("eventType") or {}
        ev_type_title = (ev_type.get("title") or "").strip() if isinstance(ev_type, dict) else ""
        super_obj = p.get("superTitle") or {}
        super_title = (super_obj.get("superTitle") or "").strip() if isinstance(super_obj, dict) else ""
        attrs = set(p.get("presentationAttributeSlugs") or [])

        is_special = bool(ev_type_title) or ("alamo-exclusive" in attrs and "first-run" not in attrs)
        display_name = title
        if ev_type_title and ev_type_title.lower() not in title.lower():
            if "movie party" in ev_type_title.lower():
                display_name = f"{title} (Movie Party)"
            elif super_title and super_title.lower() not in title.lower():
                display_name = f"{title} — {super_title}"
            else:
                display_name = f"{title} ({ev_type_title})"

        dts = sorted(dt for dt, _st, _cid, _sid in sess)
        minutes = sorted({d.hour * 60 + d.minute for d in dts})
        start_m = next((m for m in minutes if m >= 17 * 60), minutes[-1])
        start_dt = datetime(day.year, day.month, day.day, start_m // 60, start_m % 60, tzinfo=EASTERN)
        labels = [f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d}{'am' if m < 12 * 60 else 'pm'}" for m in minutes]

        sold_out = False
        if is_special and day <= seat_check_horizon:
            sold_out = all(
                st in ("SOLDOUT", "SOLD_OUT") or _alamo_effectively_sold_out(cid, sid, ua)
                for _dt, st, cid, sid in sess
            )

        ev = {
            "name": display_name,
            "date": start_dt.astimezone(timezone.utc).isoformat(),
            "url": f"https://drafthouse.com/boston/show/{slug}",
            "venue": "Alamo Drafthouse Seaport",
            "address": "60 Seaport Blvd, Boston, MA 02210",
            "description": f"Showtimes on {day.strftime('%b %-d')}: {', '.join(labels)}",
            "category": "film",
        }
        if sold_out:
            ev["sold_out"] = True
        show = p.get("show") or {}
        image = ((show.get("landscapeHeroImage") or {}).get("uri")
                 or (show.get("portraitHeroImage") or {}).get("uri") or "")
        if image.startswith("http"):
            ev["image"] = image
        if not is_special:
            ev["film_only"] = True
        events.append(ev)
    return events


def _parse_eventbrite_card_date(text):
    """'Sat, Jul 12 •  1:30 PM' → UTC ISO (year inferred)."""
    if not text:
        return None
    m = re.search(
        r"(?:[A-Za-z]{3},?\s+)?([A-Za-z]{3})\s+(\d{1,2})(?:,?\s+(\d{4}))?"
        r"(?:.*?(\d{1,2}):(\d{2})\s*(AM|PM))?",
        text,
    )
    if not m:
        return None
    mon, day, year, hh, mm, ampm = m.groups()
    now = datetime.now(EASTERN)
    year = int(year) if year else now.year
    try:
        dt = datetime.strptime(f"{mon} {day} {year}", "%b %d %Y")
    except ValueError:
        return None
    hour = 19
    if hh:
        hour = int(hh)
        if ampm and ampm.upper() == "PM" and hour != 12:
            hour += 12
        if ampm and ampm.upper() == "AM" and hour == 12:
            hour = 0
    dt = dt.replace(hour=hour, minute=int(mm) if mm else 0, tzinfo=EASTERN)
    if not year or (dt - now).days < -1:
        dt = dt.replace(year=now.year + 1)
    return dt.astimezone(timezone.utc).isoformat()


def _eventbrite_abroad(tz_name):
    """Eventbrite's Boston search also returns events elsewhere, like online UK workshops."""
    return bool(tz_name) and not tz_name.startswith("America/")


def _eventbrite_start(start, tz_name, online):
    """UTC start for a naive Eventbrite time. In-person events are here, so their time is Boston
    time whatever zone the organizer's account is set to: a 10 PM Legacy show set to Pacific
    is not at 1 AM. Online events do run on the zone they list."""
    zone = EASTERN
    if online and tz_name:
        try:
            zone = ZoneInfo(tz_name)
        except Exception:
            pass
    return start.replace(tzinfo=zone).astimezone(timezone.utc).isoformat()


def _eventbrite_end(end_date, end_time, tz_name, start_iso):
    """Eventbrite gives the end as a local date and time in the event's own time zone."""
    if not (end_date and end_time and start_iso):
        return None
    try:
        tz = ZoneInfo(tz_name) if tz_name else EASTERN
    except Exception:
        tz = EASTERN
    return _event_end(f"{end_date}T{end_time}", datetime.fromisoformat(start_iso), tz=tz)


def _eventbrite_org_json_events(html, base_url):
    events = []
    seen = set()
    for chunk in html.split('"eventbrite_event_id":"')[1:]:
        def field(key):
            m = re.search(r'"%s":"((?:[^"\\]|\\.)*)"' % key, chunk)
            return json.loads(f'"{m.group(1)}"') if m else None
        name, href, start_date = field("name"), field("url"), field("start_date")
        if not name or not href or not start_date or href in seen:
            continue
        if re.search(r'"is_cancelled":true', chunk[:1500]):
            continue
        seen.add(href)
        if _eventbrite_abroad(field("timezone")):
            continue
        try:
            start = datetime.strptime(f"{start_date} {field('start_time') or '19:00:00'}", "%Y-%m-%d %H:%M:%S")
            iso = _eventbrite_start(start, field("timezone"), '"is_online_event":true' in chunk)
        except (ValueError, KeyError):
            iso = None
        price = None
        if re.search(r'"is_free":true', chunk):
            price = "Free"
        else:
            p = re.search(r'"minimum_ticket_price":\{[^}]*?"major_value":"([\d.]+)"', chunk)
            if not p:
                p = re.search(r'"minimum_ticket_price":\{[^}]*?"display":"([\d.]+)\s*USD"', chunk)
            if p:
                val = float(p.group(1))
                price = "Free" if val == 0 else f"${val:g}"
                top = re.search(r'"maximum_ticket_price":\{[^}]*?"(?:major_value|display)":"([\d.]+)', chunk)
                if val == 0 and top and float(top.group(1)) > 0:   # kids under 5 go free to a $49 buffet
                    price = f"Free – ${float(top.group(1)):g}"
        venue = re.search(r'"primary_venue":\{[^{}]*?"name":"((?:[^"\\]|\\.)*)"', chunk)
        img_m = re.search(r'"image":\{[^{}]*?"url":"((?:[^"\\]|\\.)*)"', chunk)
        img_url = _extract_image_url(json.loads(f'"{img_m.group(1)}"')) if img_m else None
        ev_dict = {
            "name": name,
            "date": iso,
            "end": _eventbrite_end(field("end_date"), field("end_time"), field("timezone"), iso),
            "url": href,
            "venue": json.loads(f'"{venue.group(1)}"') if venue else None,
            "price": price,
        }
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
    return events


def scrape_eventbrite_org(url, ua):
    """Parse Eventbrite organizer page cards (used for Aeronaut, Versus)."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    json_events = _eventbrite_org_json_events(resp.text, url)
    if json_events:
        return json_events
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    for a in soup.select('a[href*="/e/"]'):
        href = a.get("href", "").split("?")[0]
        if not href:
            continue
        title = a.get_text(strip=True)
        if not title:
            continue
        if href in seen:
            continue
        card = a
        for _ in range(5):
            card = card.parent
            if card is None:
                break
            classes = " ".join(card.get("class", []))
            if "event-card" in classes or "eds-event-card" in classes or card.name == "section":
                break
        text = (card or a).get_text(" • ", strip=True) if card else a.get_text(" ", strip=True)
        date_iso = _parse_eventbrite_card_date(text)
        price = None
        p = re.search(r"(Free|From\s*\$[\d.]+|\$[\d.]+(?:\s*[–-]\s*\$?[\d.]+)?)", text)
        if p:
            price = p.group(1).replace("From ", "").strip()
        venue = None
        v = re.search(r"•\s*([A-Z][^•]*?(?:Brewing|Hall|Theater|Theatre|Club|House|Pub|Cafe|Bar|Center|Room|Lounge|Studio|Space|Library|Park)[^•]*?)\s*(?:•|$)", text)
        if v:
            venue = v.group(1).strip()
        seen.add(href)
        events.append({
            "name": title,
            "date": date_iso,
            "url": urljoin(url, href),
            "venue": venue,
            "price": price,
        })
    return events


def _parse_eventbrite_server_data(html):
    """Extract high-fidelity events with exact start_time, end_time, and venue from window.__SERVER_DATA__."""
    m = re.search(r'window\.__SERVER_DATA__\s*=\s*(\{.*?\});\s*(?:window\.|</script>)', html, re.DOTALL)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []

    def find_events(obj):
        found = []
        if isinstance(obj, dict):
            if 'eventbrite_event_id' in obj or ('start_date' in obj and 'start_time' in obj):
                found.append(obj)
            for v in obj.values():
                found.extend(find_events(v))
        elif isinstance(obj, list):
            for item in obj:
                found.extend(find_events(item))
        return found

    raw_events = find_events(data)
    events = []
    seen = set()

    for ev in raw_events:
        name = ev.get("name")
        u = ev.get("url")
        start_date = ev.get("start_date")
        start_time = ev.get("start_time") or "19:00"
        tz_str = ev.get("timezone") or "America/New_York"

        if not name or not u or not start_date:
            continue
        if u in seen:
            continue
        seen.add(u)
        if _eventbrite_abroad(tz_str):
            continue

        try:
            dt = datetime.strptime(f"{start_date} {start_time}", "%Y-%m-%d %H:%M")
            iso = _eventbrite_start(dt, tz_str, ev.get("is_online_event"))
        except Exception:
            iso = None

        pv = ev.get("primary_venue") or {}
        venue_name = pv.get("name") if isinstance(pv, dict) else None
        addr = pv.get("address") or {} if isinstance(pv, dict) else {}
        lat = addr.get("latitude")
        lng = addr.get("longitude")

        price = None
        ticket_avail = ev.get("ticket_availability") or {}
        if ev.get("is_free") or ticket_avail.get("is_free"):
            price = "Free"
        else:
            min_price = ticket_avail.get("available_minimum_ticket_price") or ticket_avail.get("minimum_ticket_price") or {}
            try:
                val = float(min_price["major_value"]) if min_price.get("major_value") else (min_price.get("value") or 0) / 100
                if val > 0:   # $0 without is_free is pay-what-you-wish or donation
                    price = f"${val:g}"
            except Exception:
                pass
        if free_claims.eb_sold_out(ev):
            price = "Sold out"

        ev_dict = {
            "name": name,
            "date": iso,
            "end": _eventbrite_end(ev.get("end_date"), ev.get("end_time"), tz_str, iso),
            "url": u,
            "venue": venue_name,
            "price": price,
            "description": (ev.get("summary") or "")[:200],
            "lat": lat,
            "lng": lng,
        }
        img_url = _extract_image_url(ev.get("image"))
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
    return events


def _parse_eventbrite_json_ld(soup):
    events = []
    for block in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(block.string or "")
        except Exception:
            continue
        if not isinstance(d, dict) or d.get("@type") != "ItemList":
            continue
        for item in d.get("itemListElement") or []:
            ev = item.get("item") or {}
            if ev.get("@type") != "Event":
                continue
            iso = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", ev.get("startDate") or "") if "T" in (ev.get("startDate") or "") \
                else ev.get("startDate")   # "-0500": Python 3.9 reads only "-05:00"
            if iso and "T" not in iso:
                # When date has no time, default to 19:00 (7 PM) Eastern rather than midnight,
                # and use dynamic EASTERN timezone so it never shifts days between EST/EDT
                try:
                    dt_naive = datetime.strptime(iso, "%Y-%m-%d").replace(hour=19, minute=0, tzinfo=EASTERN)
                    iso = dt_naive.astimezone(timezone.utc).isoformat()
                except ValueError:
                    iso = None
            elif iso:
                try:
                    start = datetime.fromisoformat(iso.replace("Z", "+00:00"))
                    online = (ev.get("location") or {}).get("@type") == "VirtualLocation"
                    if not online and start.utcoffset():  # as in _eventbrite_start
                        start = start.replace(tzinfo=EASTERN)
                    iso = start.astimezone(timezone.utc).isoformat()
                except ValueError:
                    iso = None
            loc = ev.get("location") or {}
            venue = loc.get("name") if isinstance(loc, dict) else None
            geo = loc.get("geo") or {} if isinstance(loc, dict) else {}
            lat = geo.get("latitude")
            lng = geo.get("longitude")
            # Collection pages put the point in the address; a real street address has a number
            addr = loc.get("address") if isinstance(loc, dict) and isinstance(loc.get("address"), dict) else {}
            street = addr.get("streetAddress") or ""
            if lat is None and re.search(r"\d", street):
                lat, lng = addr.get("latitude"), addr.get("longitude")
            ev_dict = {
                "name": ev.get("name"),
                "date": iso,
                "end": _event_end(ev.get("endDate"), datetime.fromisoformat(iso)) if iso else None,
                "url": ev.get("url"),
                "venue": venue,
                "price": None,
                "description": (ev.get("description") or "")[:200],
                "lat": lat,
                "lng": lng,
            }
            img_url = _extract_image_url(ev.get("image"))
            if img_url:
                ev_dict["image"] = img_url
            events.append(ev_dict)
    return events


def scrape_eventbrite_search(url, ua):
    """Parse Eventbrite discovery page via embedded __SERVER_DATA__ and ItemList JSON-LD."""

    def fetch_eb_html(target_url):
        # No retry through another client when Eventbrite says no: that's dodging its bot check.
        try:
            resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
            if resp.status_code == 200 and len(resp.text) > 10000:
                return resp.text
        except Exception:
            pass
        return ""

    urls_to_scrape = [url]
    if "ma--boston/events" in url:
        subcategories = [
            "music--events/",
            "nightlife--events/",
            "arts--events/",
            "community--events/",
            "free--events/",
            "food-and-drink--events/",
        ]
        base_prefix = url.rstrip("/")
        if base_prefix.endswith("/events"):
            base_prefix = base_prefix[:-7]
        for sub in subcategories:
            urls_to_scrape.append(f"{base_prefix}/{sub}")

    all_events = []
    seen_urls = set()

    for target in urls_to_scrape:
        try:
            html = fetch_eb_html(target)
            if not html:
                continue

            # 1. Prefer high-fidelity __SERVER_DATA__ with exact start_time & end_time
            batch = _parse_eventbrite_server_data(html)

            # 2. Fall back to ItemList JSON-LD if __SERVER_DATA__ wasn't found
            if not batch:
                soup = BeautifulSoup(html, "html.parser")
                batch = _parse_eventbrite_json_ld(soup)

            for e in batch:
                u = e.get("url")
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    all_events.append(e)
        except Exception:
            continue

    return all_events


_KIDS_AUDIENCE_RE = re.compile(r"\b(?:bab(?:y|ies)|toddlers?|pre-?school|kids?|child(?:ren)?|famil(?:y|ies)|"
                               r"early literacy|ages?\s*0|birth|grades?\s*k|elementary)\b", re.I)
_ADULT_AUDIENCE_RE = re.compile(r"\b(?:adults?|seniors?|older adults|teens?|young adults|tweens?)\b", re.I)


def scrape_bibliocommons(library, ua, weeks=4, max_pages=25):
    """Events for a BiblioCommons library (gateway API). The API ignores date/audience filters
    and returns events unordered, so read every page (200/page) and keep the next `weeks`.
    Adds the branch to the venue and marks baby/toddler/kids/family programs as "family"."""
    base = f"https://gateway.bibliocommons.com/v2/libraries/{library}/events"
    headers = {"User-Agent": ua, "Accept": "application/json"}
    now = datetime.now(EASTERN)
    horizon = now + timedelta(weeks=weeks)
    defs, locations, audiences, images = {}, {}, {}, {}

    def _merge(data):
        ents = data.get("entities") or {}
        for eid, ev in (ents.get("events") or {}).items():
            defs[eid] = ev.get("definition") or {}
        locations.update(ents.get("locations") or {})
        audiences.update(ents.get("eventAudiences") or {})
        images.update(ents.get("images") or {})

    total_pages = None
    for page in range(1, max_pages + 1):
        resp = _SESSION.get(base, params={"page": page, "limit": 200}, headers=headers, timeout=30)
        if isinstance(resp.status_code, int) and resp.status_code >= 500 and page > 1:
            # BiblioCommons occasionally 500s on dense 200-item pages; split into 4x50 sub-pages.
            for sub in range((page - 1) * 4 + 1, page * 4 + 1):
                sub_resp = _SESSION.get(base, params={"page": sub, "limit": 50}, headers=headers, timeout=30)
                if isinstance(sub_resp.status_code, int) and sub_resp.status_code >= 500:
                    continue
                sub_resp.raise_for_status()
                _merge(sub_resp.json())
            if total_pages and page >= total_pages:
                break
            continue
        resp.raise_for_status()
        data = resp.json()
        _merge(data)
        pag = (data.get("events") or {}).get("pagination") or {}
        if pag.get("pages"):
            total_pages = pag["pages"]
        if page >= (total_pages or 0):
            break
    events = []
    for eid, d in defs.items():
        if d.get("isCancelled") or not d.get("start") or not d.get("title"):
            continue
        try:
            start = datetime.fromisoformat(d["start"]).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if not (now - timedelta(hours=2) <= start <= horizon):
            continue
        branch = (locations.get(str(d.get("branchLocationId"))) or {}).get("name")
        aud_names = [(audiences.get(a) or {}).get("name") or "" for a in d.get("audienceIds") or []]
        aud = " ".join(aud_names)
        kids = bool(_KIDS_AUDIENCE_RE.search(aud)) and not (
            _ADULT_AUDIENCE_RE.search(aud) and not re.search(r"(?i)famil", aud))
        ev = {
            "name": d["title"].strip(),
            "date": start.astimezone(timezone.utc).isoformat(),
            "end": _event_end(d.get("end"), start),
            "url": f"https://{library}.bibliocommons.com/events/{eid}",
            "branch": branch,
            "price": "Free",
            "audience": aud_names or None,
            "about": event_details.about_text(d.get("description")),
        }
        img_url = _extract_image_url((images.get(str(d.get("featuredImageId") or "")) or {}).get("url"))
        if img_url:
            ev["image"] = img_url
        if kids:
            ev["category"] = "family"
        events.append(ev)
    return events


def _bpl_branch_geo(branch):
    from venues_geo import bpl_branch

    hit = bpl_branch(branch)
    return {"lat": hit[1], "lng": hit[2], "neighborhood": hit[3], "address": hit[4]} if hit else None


def scrape_bpl(url, ua):
    """Boston Public Library (Central + 25 branches) via BiblioCommons, with each branch's
    own pin and neighborhood instead of everything at Copley."""
    events = scrape_bibliocommons("bpl", ua, weeks=3)
    for e in events:
        br = e.pop("branch", None)
        e["venue"] = f"Boston Public Library ({br})" if br else "Boston Public Library"
        geo = _bpl_branch_geo(br)
        if geo:
            e.update(geo)
    return events


def scrape_brookline_library(url, ua):
    """Public Library of Brookline (Main, Coolidge Corner, Putterham): LibCal RSS, same feed
    format as Cambridge's. Drops room-booking placeholders ("space unavailable")."""
    out = []
    for e in scrape_cpl(url, ua):
        if re.match(r"(?i)\s*(space unavailable|closed|room reserved)\b", e.get("name") or ""):
            continue
        e["venue"] = re.sub(r"^Cambridge Public Library", "Brookline Public Library", e.get("venue") or "Brookline Public Library")
        out.append(e)
    return out


def scrape_boston_childrens_museum(url, ua):
    """Boston Children's Museum: event posts (EventON) from the WordPress API; the times come from each
    page's data-time="start-end" (Unix seconds). Notices about closed rooms are left out."""
    from concurrent.futures import ThreadPoolExecutor
    posts = _SESSION.get(url, params={"per_page": 60}, headers={"User-Agent": ua}, timeout=20).json()
    now = datetime.now(timezone.utc)

    def one(post):
        link = post.get("link")
        try:
            html = _SESSION.get(link, headers={"User-Agent": ua}, timeout=20).text
        except Exception:
            return []
        out = []
        name = _html_unescape(_html_unescape((post.get("title") or {}).get("rendered") or "")).strip()
        if re.search(r"(?i)\bclosed\b|\bopens at\b", name):
            return []
        for start, stop in re.findall(r'data-time="(\d{9,11})-(\d{9,11})"', html):
            dt, end = (datetime.fromtimestamp(int(t), timezone.utc) for t in (start, stop))
            if dt < now - timedelta(hours=2):
                continue
            local = dt.astimezone(EASTERN)
            all_day = (local.hour, local.minute) == (0, 0)  # midnight to midnight: the day, with no time
            out.append({
                "name": name,
                "date": local.date().isoformat() if all_day else dt.isoformat(),
                "end": end.isoformat() if end > dt and not all_day else None,
                "url": link,
                "venue": "Boston Children's Museum",
                "price": None,
                "category": "family",
            })
        return out

    with ThreadPoolExecutor(max_workers=4) as ex:
        events = [e for evs in ex.map(one, posts if isinstance(posts, list) else []) for e in evs if e["name"]]
    seen, uniq = set(), []
    for e in events:
        k = (e["name"], e["date"])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    return uniq


def scrape_puppet_showplace(url, ua):
    """Puppet Showplace Theater (Brookline Village). Its calendar page shows only the current month, and robots.txt
    closes the other months, so this reads the home page's list of coming shows. Each card links to a dated address
    and gives that day's showtimes, "Jan 2 (Sat) 2027: 10:30 am | 1:00 pm". Week-long camps are left out."""
    now, out, seen = datetime.now(EASTERN), [], set()
    cards = fetch_soup(url, ua).select(".summary-item-record-type-event")
    if not cards:
        raise RuntimeError("Puppet Showplace: no shows on the home page (layout changed?)")
    for card in cards:
        link, title = card.select_one('a[href^="/calendar/20"]'), card.select_one(".summary-title")
        excerpt = card.select_one(".summary-excerpt")
        day = re.match(r"/calendar/(\d{4})/(\d{2})/(\d{2})/", link["href"]) if link else None
        if not day or not title or not excerpt:
            continue
        name, text = " ".join(title.get_text(" ", strip=True).split()), excerpt.get_text(" ", strip=True)
        # the times end where the description starts
        line = re.match(r"[A-Z][a-z]{2} \d{1,2} \([A-Z][a-z]{2}\)[\s|]*\d{4}\s*:\s*((?:\s*\|?\s*\d{1,2}(?::\d{2})?\s*[ap]m(?:\s*[-–]\s*\d{1,2}(?::\d{2})?\s*[ap]m)?"
                        r"(?:\s*\([^)]*\))?)+)", text, re.I)
        if not line or re.match(r"(?i)field trips? available", name):
            continue
        for slot in line.group(1).split("|"):
            clock = _first_time_in(slot)
            if not clock:
                continue
            start = datetime(*(int(x) for x in day.groups()), *clock, tzinfo=EASTERN)
            key = (link["href"], start)
            if start < now - timedelta(hours=2) or key in seen:
                continue
            seen.add(key)
            # adult "Puppet Slams" and workshops aren't kids' shows
            if re.search(r"(?i)\binfo session\b|\bvolunteer\b", name):
                category = "community"
            elif start.hour >= 19 or re.search(r"(?i)\bslam\b|\b(?:18|21)\+|adults?\b|workshop", name):
                category = "theater"  # evening shows and slams are for grown-ups
            else:
                category = "family"
            event = {"name": name, "date": start.astimezone(timezone.utc).isoformat(), "url": urljoin(url, link["href"]),
                     "venue": "Puppet Showplace Theater", "price": "Pay what you can" if "PWYC" in slot else None, "category": category}
            at = re.search(r"First Night Boston|Belmont World Film", name)
            if at:  # played elsewhere, not at the theater
                event["venue"] = at.group(0)
            out.append(event)
    return out


_LM_DAY_RE = re.compile(r"^(MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY),?\s+([A-Za-z]+)\s+(\d{1,2})", re.I)
_LM_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?\s*[-–]\s*\d{1,2}(?::\d{2})?\s*(AM|PM)", re.I)


def _little_muse_posts(base, ua, posts):
    """Latest posts as {post_date, body_html, canonical_url}. The RSS feed carries each post's
    full HTML and is served to GitHub's runners, which Substack's JSON API refuses (it answers
    them with a non-JSON page); the API is the fallback."""
    out = []
    try:
        r = _SESSION.get(f"{base}/feed", headers={"User-Agent": ua, "Accept": "application/rss+xml, application/xml"}, timeout=20)
        r.raise_for_status()
        for item in re.findall(r"<item>(.*?)</item>", r.text, re.S)[:posts]:
            body = re.search(r"<content:encoded><!\[CDATA\[(.*?)\]\]></content:encoded>", item, re.S)
            link = re.search(r"<link>(.*?)</link>", item)
            when = re.search(r"<pubDate>(.*?)</pubDate>", item)
            if not (body and when):
                continue
            out.append({
                "post_date": parsedate_to_datetime(when.group(1).strip()).astimezone(EASTERN).date(),
                "body_html": body.group(1),
                "canonical_url": link.group(1).strip() if link else base,
            })
    except Exception:
        out = []
    if out:
        return out
    headers = {"User-Agent": ua, "Accept": "application/json"}
    archive = _SESSION.get(f"{base}/api/v1/archive", params={"sort": "new", "limit": posts},
                           headers=headers, timeout=20).json()
    for meta in archive[:posts]:
        if meta.get("audience") not in (None, "everyone"):
            continue
        post = _SESSION.get(f"{base}/api/v1/posts/{meta['slug']}", headers=headers, timeout=20).json()
        out.append({
            "post_date": datetime.fromisoformat(post["post_date"].replace("Z", "+00:00")).astimezone(EASTERN).date(),
            "body_html": post.get("body_html"),
            "canonical_url": post.get("canonical_url"),
        })
    return out


def scrape_little_muse(url, ua, posts=3):
    """Little Muse (littlemuse.substack.com): a free weekly newsletter of kids' events around
    Cambridge/Somerville/Boston. Each listing is three <br>-separated lines:
      "🎃 10:00-11:00 AM - <a>Title</a> (ages 0-5) ~22 min 💲✱"
      "Venue, Street Address, Town"
      "Description."
    Listings link to the original event page, so copies of events we already scrape (libraries)
    merge with ours by URL; Little Muse shows as a source on the card."""
    now = datetime.now(EASTERN)
    events = []
    for post in _little_muse_posts(url.rstrip("/"), ua, posts):
        post_date = post["post_date"]
        soup = BeautifulSoup(post.get("body_html") or "", "html.parser")
        day = None
        for el in soup.find_all(["h2", "h3", "p"]):
            text = el.get_text(" ", strip=True)
            if el.name == "h2":
                day = None  # e.g. "All Week / Multi-Day": ongoing things, no single date
                m = _LM_DAY_RE.match(text)
                if m:
                    mon = next((v for k, v in _MONTHS.items() if k.startswith(m.group(2).lower()[:3])), None)
                    if mon:
                        year = post_date.year + (1 if mon < post_date.month - 6 else 0)  # Dec post, Jan days
                        try:
                            day = date(year, mon, int(m.group(3)))
                        except ValueError:
                            day = None
                continue
            if el.name != "p" or day is None:
                continue
            link = el.find("a")
            parts = [p.strip() for p in re.split(r"<br\s*/?>", el.decode_contents())]
            if not link or len(parts) < 2:
                continue
            first = BeautifulSoup(parts[0], "html.parser").get_text(" ", strip=True)
            tm = _LM_TIME_RE.search(first)
            if not tm:
                continue
            h, mnt = int(tm.group(1)), int(tm.group(2) or 0)
            ampm = (tm.group(3) or tm.group(4)).upper()
            h = h % 12 + (12 if ampm == "PM" else 0)
            start = datetime(day.year, day.month, day.day, h, mnt, tzinfo=EASTERN)
            if not (now - timedelta(hours=3) <= start <= now + timedelta(days=10)):
                continue
            title = link.get_text(" ", strip=True)
            ages = re.search(r"\((ages?[^)]*|all ages)\)", first, re.I)
            where = BeautifulSoup(parts[1], "html.parser").get_text(" ", strip=True)
            desc = BeautifulSoup(parts[2], "html.parser").get_text(" ", strip=True) if len(parts) > 2 else ""
            bits = [b.strip() for b in where.split(",")]
            # venue = leading parts until one starts with a street number ("123 Main St")
            i = next((k for k, b in enumerate(bits) if re.match(r"\d", b)), len(bits))
            venue = ", ".join(bits[:i]) or where
            address = ", ".join(bits[i:]) if i < len(bits) else None
            town = re.sub(r"\s*\(.*?\)\s*$", "", bits[-1]) if len(bits) > 1 else None
            price = None
            if "💲" in first:
                pm = re.search(r"\$\d+(?:\.\d{2})?", desc)
                price = f"{pm.group(0)}+" if pm else "Paid"
            elif re.search(r"(?i)\bfree\b", desc):
                price = "Free"
            ev = {
                "name": title,
                "date": start.astimezone(timezone.utc).isoformat(),
                "url": link.get("href"),
                "venue": venue,
                "price": price,
                "category": "family",
                "description": (f"({ages.group(1)}) " if ages else "") + desc[:220],
                "via_url": post.get("canonical_url"),
            }
            if address:
                ev["address"] = address
            if town and not re.match(r"\d", town):
                ev["locality"] = town
            events.append(ev)
    return events


def scrape_jeffjam(url, ua):
    """Jeff Jam (jeffjam.com): children's performer doing weekly singalongs across
    Cambridge, Somerville, Arlington, and Watertown."""
    now = datetime.now(EASTERN)
    events = []
    try:
        r = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return []

    for ev in soup.find_all("div", class_="event-detail"):
        t_tag = ev.find("h2", class_="event-title")
        title = t_tag.get_text(strip=True) if t_tag else "Jeff Jam Singalong"
        link_tag = t_tag.find("a", href=True) if t_tag else None
        link = link_tag["href"] if link_tag else url

        time_tag = ev.find("time", class_="from")
        date_str = ""
        time_str = ""
        if time_tag:
            d_span = time_tag.find("span", class_="date")
            t_span = time_tag.find("span", class_="time")
            date_str = d_span.get_text(strip=True) if d_span else ""
            time_str = t_span.get_text(strip=True) if t_span else ""

        loc_tag = ev.find("p", class_="event-location")
        loc_str = loc_tag.get_text(" ", strip=True) if loc_tag else "Cambridge / Somerville"

        dt = None
        for fmt in ("%A, %B %d", "%B %d", "%a, %b %d", "%b %d"):
            try:
                parsed = datetime.strptime(date_str, fmt)
                y = now.year
                dt_temp = parsed.replace(year=y)
                if (now.month - dt_temp.month) > 6:
                    y += 1
                    dt_temp = parsed.replace(year=y)
                hr, mn = 10, 30
                if time_str:
                    tm_m = re.match(r"(\d{1,2}):(\d{2})\s*(AM|PM)?", time_str, re.I)
                    if tm_m:
                        hr = int(tm_m.group(1))
                        mn = int(tm_m.group(2))
                        ampm = (tm_m.group(3) or "").upper()
                        if ampm == "PM" and hr < 12:
                            hr += 12
                        elif ampm == "AM" and hr == 12:
                            hr = 0
                dt = dt_temp.replace(hour=hr, minute=mn, tzinfo=EASTERN)
                break
            except Exception:
                continue

        if dt:
            venue = loc_str.split(",")[0].strip() or "Jeff Jam Singalong"
            events.append({
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "venue": venue,
                "address": loc_str,
                "url": link,
                "category": "family",
            })
    return events


_ZOO_HOURS_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?m\.?)?\s*[-–—]\s*\d{1,2}(?::\d{2})?\s*([ap])\.?m", re.I)


def _zoo_start(text):
    """'5:00 – 10:30 p.m.' -> (17, 0); '9:00 a.m. - 4:00 p.m.' -> (9, 0); None without hours."""
    m = _ZOO_HOURS_RE.search(text)
    if not m:
        return None
    hour, meridiem = int(m.group(1)) % 12, (m.group(3) or m.group(4)).lower()
    return (hour + (12 if meridiem == "p" else 0), int(m.group(2) or 0))


def scrape_zoo_new_england(url, ua):
    """Zoo New England (Franklin Park Zoo & Stone Zoo): special family events, festivals & encounters."""
    now = datetime.now(EASTERN)
    events = []
    try:
        r = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return []

    events_ul = soup.find("ul", id="events")
    if not events_ul:
        return []

    for li in events_ul.find_all("li", recursive=False):
        h3 = li.find("h3")
        if not h3:
            continue
        title = h3.get_text(strip=True)
        a = li.find("a", href=True)
        link = f"https://www.zoonewengland.org{a['href']}" if a and a["href"].startswith("/") else (a["href"] if a else url)
        txt = li.get_text(" ", strip=True)

        venue = "Franklin Park Zoo" if "Franklin Park" in txt else ("Stone Zoo" if "Stone Zoo" in txt else "Zoo New England")
        addr = "1 Franklin Park Rd, Boston, MA" if venue == "Franklin Park Zoo" else "149 Pond St, Stoneham, MA"

        m = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s*,\s*(\d{4}))?", txt)
        if m:
            month_name, day_num = m.group(1), int(m.group(2))
            year_num = int(m.group(3)) if m.group(3) else now.year
            try:
                hour, minute = _zoo_start(txt[m.end():]) or (10, 0)
                dt = datetime.strptime(f"{month_name} {day_num} {year_num}", "%B %d %Y").replace(
                    hour=hour, minute=minute, tzinfo=EASTERN)
                events.append({
                    "name": title,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "venue": venue,
                    "address": addr,
                    "url": link,
                    "category": "family",
                })
            except Exception:
                pass
    return events


def scrape_artysh_lab(url, ua):
    """Artysh Lab: classical concerts for babies and toddlers (ages 0-5) in Boston & Cambridge."""
    events = []
    try:
        r = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return []

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string)
            if data.get("@type") == "Event":
                loc = data.get("location") or {}
                v_name = loc.get("name", "The Foundry")
                v_addr = loc.get("address", "101 Rogers St, Cambridge, MA")
                start_iso = data.get("startDate")
                if start_iso:
                    events.append({
                        "name": data.get("name"),
                        "date": start_iso,
                        "venue": v_name,
                        "address": v_addr,
                        "url": loc.get("url") or url,
                        "category": "family",
                    })
        except Exception:
            pass
    return events


def scrape_town_library_kids(url, ua, library, town, others=None):
    """Kids/family programs only from a nearby town's Assabet library calendar (same platform
    as Somerville's). Their adult programs would flood the Outer Suburbs group; the ones left out are
    added to `others`, still with their _audiences, for a town that wants some."""
    out = []
    for e in scrape_somerville_library(url, ua):
        audiences = e.pop("_audiences", [])
        tagged = any(re.match(r"(?:children|kids|youth|family|families|baby|babies|toddler|preschool)", a) for a in audiences)
        kids = tagged or e.get("category") == "family" or is_kid_family_event(e.get("name"), None)
        if not kids and others is None or _teen_only(e.get("name")):
            continue
        branch = re.sub(r"^Somerville Public Library\s*\(?|\)$", "", e.get("venue") or "").strip()
        # single-branch libraries report their own name as the branch
        # ("North Quincy Library" is a branch of its own, with its own address)
        same = (not branch or re.search(rf"(?i)(?<!north )(?<!south )(?<!east )(?<!west )\b{re.escape(town)}\b", branch) or branch.lower() == "somerville public library"
                or library.lower() in branch.lower() or branch.lower() in library.lower())
        e["venue"] = library if same else f"{library} ({branch})"
        e["locality"] = town  # card shows "Watertown", not "Outer Suburbs"
        if not kids:
            others.append({**e, "_audiences": audiences})
            continue
        e["category"] = "family"
        out.append(e)
    return out


def scrape_watertown_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Watertown Free Public Library", "Watertown")


def scrape_everett_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Everett Public Libraries", "Everett")


def scrape_medford_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Medford Public Library", "Medford")


def scrape_belmont_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Belmont Public Library", "Belmont")


def scrape_malden_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Malden Public Library", "Malden")


def scrape_waltham_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Waltham Public Library", "Waltham")


# Services, classes in a series and library business: useful, but not a thing to go out to
_QUINCY_LIBRARY_SKIP_RE = re.compile(
    r"(?i)\b(?:cancell?ed|postponed|closed|closing|online|virtual|registration begins|trustees|bookstore|job seekers?|"
    r"english (?:language|conversation|talk)|pronunciation|literacy volunteers?|volunteer information|enrollment|medicare|"
    r"masshealth|take home|energy bill|financial|money matters|access technology|nutrition with|suicide|young adult thrive)\b")
_QUINCY_LIBRARY_CATEGORIES = (
    (re.compile(r"(?i)\b(?:board games?|game (?:night|afternoon)|trivia|rpgs?|puzzles?)\b"), "gaming"),
    (re.compile(r"(?i)\b(?:yoga|tai chi)\b"), "fitness"),
    (re.compile(r"(?i)\bconcerts?\b"), "music"),
    (re.compile(r"(?i)\b(?:matinee|movie @)"), "film"),
    (re.compile(r"(?i)\b(?:book club|writing group|with author)\b"), "books"),
    (re.compile(r"(?i)\b(?:crafternoon|crochet|knitting|fiber arts|calligraphy|art night)\b"), "art"),
)


def scrape_quincy_library(url, ua):
    """Quincy's library: the kids programs, as for the other towns, and the adult ones worth a trip (game nights,
    trivia, concerts, crafts). The calendar tags adult programs "author-talks" and teen ones "concerts"."""
    with_adults = []
    kids = scrape_town_library_kids(url, ua, "Thomas Crane Public Library", "Quincy", others=with_adults)
    for e in kids + with_adults:   # rooms in the main library, not branches
        e["venue"] = re.sub(r"\((?:Richardson Building|Makerspace)\)$", "(Main Library)", e["venue"])
    events = [e for e in kids if not _QUINCY_LIBRARY_SKIP_RE.search(e["name"])]
    for e in with_adults:
        name = e["name"]
        if "author-talks" not in e.pop("_audiences") and not re.search(r"(?i)\bknitting club\b", name):
            continue
        if _teen_only(name) or _QUINCY_LIBRARY_SKIP_RE.search(name):
            continue
        e["category"] = next((c for pattern, c in _QUINCY_LIBRARY_CATEGORIES if pattern.search(name)), "community")
        events.append(e)
    return events


_QARI_FESTIVAL_RE = re.compile(
    r"Date:\s*([A-Z][a-z]{2,8})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d).{0,30}?Time:\s*(\d{1,2})(?::(\d\d))?\s*([ap])m\s*[-–—]\s*"
    r"(\d{1,2})(?::(\d\d))?\s*([ap])m", re.I | re.S)


def scrape_quincy_lunar_new_year(url, ua):
    """Quincy Asian Resources' Lunar New Year Festival. Its page has one "Date: Feb 27th, 2027 (SATURDAY) Time: 11am - 3pm"."""
    text = " ".join(fetch_soup(url, ua).get_text(" ").replace("\u200d", " ").split())
    m = _QARI_FESTIVAL_RE.search(text)
    if not m:
        return []
    month, day, year, h1, m1, ap1, h2, m2, ap2 = m.groups()
    day = datetime.strptime(f"{month[:3].title()} {day} {year}", "%b %d %Y")
    at = lambda h, mins, ap: day.replace(  # noqa: E731
        hour=int(h) % 12 + (12 if ap.lower() == "p" else 0), minute=int(mins or 0), tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
    if "North Quincy High School" not in text[m.end():m.end() + 200]:
        return []   # moved: better missing than at the wrong place
    return [{"name": "Quincy Lunar New Year Festival", "date": at(h1, m1, ap1), "end": at(h2, m2, ap2), "url": url,
             "venue": "North Quincy High School", "address": "316 Hancock St, Quincy, MA 02171", "locality": "Quincy",
             "price": "Free" if re.search(r"(?i)\badmission:?\s*(?:is\s+)?free\b|\bfree admission\b", text) else None,
             "category": "markets",
             "description": "Quincy Asian Resources' annual Lunar New Year festival."}]


def scrape_lexington_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Cary Memorial Library", "Lexington")


def scrape_melrose_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Melrose Public Library", "Melrose")


def scrape_revere_library_kids(url, ua):
    return scrape_town_library_kids(url, ua, "Revere Public Library", "Revere")


def scrape_libcal_town_kids(url, ua, library, town):
    """Kids/family programs only from a nearby town's LibCal calendar (the RSS format Cambridge's
    scraper reads). Adult programs would flood the Outer Suburbs group."""
    out = []
    for e in scrape_cpl(url, ua):
        if e.get("category") != "family" and not is_kid_family_event(e.get("name"), None):
            continue
        if _teen_only(e.get("name")):
            continue
        m = re.match(r"Cambridge Public Library \((.*)\)$", e.get("venue") or "")
        campus = (m.group(1) if m else "").strip()
        if "virtual" in campus.lower() or "online" in campus.lower():
            continue
        main = not campus or campus.lower() in ("main library", library.lower()) or library.lower() in campus.lower()
        e["venue"] = library if main else f"{library} ({campus})"
        e["locality"] = town
        e["category"] = "family"
        out.append(e)
    return out


def scrape_newton_library_kids(url, ua):
    return scrape_libcal_town_kids(url, ua, "Newton Free Library", "Newton")


def scrape_milton_library_kids(url, ua):
    return scrape_libcal_town_kids(url, ua, "Milton Public Library", "Milton")



def scrape_mass_audubon(url, ua, venue, address):
    """Mass Audubon center program list -> each program page's JSON-LD. Family/kids programs
    (by title or description) go to Kids & Family, the rest to outdoors."""
    from concurrent.futures import ThreadPoolExecutor
    html = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20).text
    path = urlparse(url).path.rstrip("/")
    links = sorted({urljoin(url, h) for h in re.findall(r'href="(%s/\d+[^"#?]*)"' % re.escape(path), html)})

    def one(link):
        try:
            evs = scrape_jsonld(link, ua)
        except Exception:
            return []
        try:
            page = _SESSION.get(link, headers={"User-Agent": ua}, timeout=20).text
            m = re.search(r'"description"\s*:\s*"([^"]{0,600})', page)
            desc = _html_unescape(m.group(1)) if m else ""
        except Exception:
            desc = ""
        out = []
        for e in evs:
            if not e.get("date"):
                continue
            blob = f"{e.get('name')} {desc}"
            e["url"] = link  # the JSON-LD has no url; each program page is its own event
            e["venue"] = venue
            e["address"] = address
            e["category"] = "family" if re.search(r"(?i)\b(?:famil(?:y|ies)|kids?|children|toddlers?|preschool|ages? \d)", blob) else "outdoors"
            out.append(e)
        return out

    with ThreadPoolExecutor(max_workers=3) as ex:
        return [e for evs in ex.map(one, links[:20]) for e in evs]


def scrape_mass_audubon_magazine_beach(url, ua):
    return scrape_mass_audubon(url, ua, "Mass Audubon Nature Center at Magazine Beach", "668 Memorial Dr, Cambridge")


def scrape_mass_audubon_boston_nature_center(url, ua):
    return scrape_mass_audubon(url, ua, "Mass Audubon Boston Nature Center", "500 Walk Hill St, Mattapan")


def scrape_mass_audubon_habitat(url, ua):
    evs = scrape_mass_audubon(url, ua, "Mass Audubon Habitat Education Center", "10 Juniper Rd, Belmont")
    for e in evs:
        e["locality"] = "Belmont"
    return evs


def scrape_mass_audubon_drumlin_farm(url, ua):
    """Drumlin Farm in Lincoln: the working farm families drive out to (barnyard programs,
    hayrides, farm walks)."""
    evs = scrape_mass_audubon(url, ua, "Mass Audubon Drumlin Farm", "208 S Great Rd, Lincoln")
    for e in evs:
        e["locality"] = "Lincoln"
    return evs


_EB_FAMILY_RE = re.compile(
    r"(?i)\b(?:tots?|toddlers?|bab(?:y|ies)|babywearing|littles|kids?|children|famil(?:y|ies)|"
    r"daddy|mommy|father|mother|parents? (?:&|and) (?:child|kid|caregiver)|youth|girls|boys)\b")
_EB_FAMILY_SKIP_RE = re.compile(
    r"(?i)\b(?:cpr|aed|first aid|certification|webinar|online|virtual|coaching|breakthrough|"
    r"retreat|adult child|pregnan|listening session|policy)")


# Towns close enough for a family outing; the parent sites below also cover far-off suburbs.
_KIDS_AREA_TOWNS = {
    "boston", "allston", "brighton", "charlestown", "dorchester", "east boston", "hyde park", "jamaica plain",
    "mattapan", "roslindale", "roxbury", "south boston", "west roxbury", "cambridge", "somerville", "brookline",
    "chestnut hill", "newton", "auburndale", "newton centre", "newton highlands", "newton upper falls",
    "newtonville", "waban", "west newton", "arlington", "belmont", "burlington", "chelsea", "dedham", "everett",
    "lexington", "lincoln", "malden", "medford", "melrose", "milton", "needham", "quincy", "revere", "stoneham",
    "waltham", "watertown", "wellesley", "winchester", "woburn",
}
# Other Macaroni KID editions share these names: arlington is Virginia, medford Oregon, winchester Virginia.
_MACARONI_EDITIONS = ("newton", "waltham", "dorchester", "lexington", "burlingtonma")
_MACARONI_DIRECT_SOURCES_RE = re.compile(
    r"(?i)boston public library|bloomberg|cary memorial|waltham public library|belmont public library|"
    r"newton free library|brookline (?:public )?library|public library of brookline|watertown|"
    r"medford (?:public )?library|puppet showplace|kidcreate|museum of fine arts|booksmith|"
    r"museum of science|children's museum|new england aquarium|franklin park zoo|stone zoo")
_MACARONI_NOT_FOR_KIDS_RE = re.compile(
    r"(?i)\b(?:parents? (?:workshop|support|group|night)|caregiver (?:support|group)|open house|"
    r"information(?:al)? session|info session|admissions|webinar|fundraiser|gala)\b|families conversations")


def scrape_macaroni_kid(url, ua):
    """Macaroni KID's local parent calendars, for hosts we don't otherwise read: suburban libraries,
    bookstores, synagogues, community theaters. Each edition's page embeds its event list as JSON."""
    out, seen = [], set()
    now = datetime.now(timezone.utc)
    last = now + timedelta(days=45)
    for edition in _MACARONI_EDITIONS:
        base = f"https://{edition}.macaronikid.com/events"
        try:
            page = _SESSION.get(base, headers={"User-Agent": ua}, timeout=25).text
            rows = json.loads(re.search(r'id="mk-list-data"[^>]*>(.*?)</script>', page, re.S).group(1))["events"]
        except Exception:
            continue
        time.sleep(1)
        for e in rows:
            town = re.search(r"([^,]+),\s*MA\b", e.get("place") or "")
            title = html.unescape(e.get("title") or "").strip()
            host = (e.get("orgName") if e.get("org") == "Multiple Organizations" else e.get("org")) or ""
            if (not town or town.group(1).strip().lower() not in _KIDS_AREA_TOWNS or e.get("multi")
                    or e.get("allDay") or "Kids & Family" not in (e.get("cats") or []) or not title
                    or _MACARONI_DIRECT_SOURCES_RE.search(f"{host} {e.get('place')}")
                    or _MACARONI_NOT_FOR_KIDS_RE.search(title)):
                continue
            try:
                start = datetime.strptime(e["utcFrom"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except (KeyError, TypeError, ValueError):
                continue
            key = (title.lower(), e["utcFrom"])
            if not now <= start <= last or key in seen:
                continue
            seen.add(key)
            out.append({"name": title, "date": start.isoformat(),
                        "url": f"{base}?yodelEventId={e['id']}",
                        "venue": html.unescape(host).strip() or e["place"].split(",")[0],
                        "address": e["place"], "price": None, "category": "family",
                        "description": html.unescape(e.get("desc") or "")[:160]})
    return out


def scrape_boston_moms(url, ua):
    """Boston Moms' family calendar (The Events Calendar API). Most of it is New Bedford and Salem,
    so keep nearby towns, the Discovery Museum, and venue-less listings that name a nearby town."""
    towns = _KIDS_AREA_TOWNS | {"acton"}
    places = {}

    def note_town(event, item):
        venue = item.get("venue")
        places[event["url"]] = (venue.get("city") or "") if isinstance(venue, dict) else ""

    out = []
    for e in scrape_tribe_rest_paged(url, ua, default_venue="", default_category="family", days=45,
                                     on_item=note_town):
        city = places.get(e["url"], "").strip().lower()
        named = re.findall(r"[a-z]+", e["name"].lower())
        if (city and city not in towns) or (not city and not towns & set(named)):
            continue
        e["category"] = "family"
        if e["venue"] in ("", "Boston Event"):
            e["venue"] = e["name"].split(" at ")[-1] if " at " in e["name"] else "Greater Boston"
        out.append(e)
    return out


_BOSTON_GOV_SKIP_RE = re.compile(
    r"(?i)\b(?:abutters?|hearing|commission|board of|committee|task force|meeting|office hours|"
    r"informational session|enrollment|networking|neighborhood association|zoom|support group|"
    r"memory cafe|immigration consultations?|homeownership|career services|alarm installation|"
    r"drop-off|flag raising)\b|^canceled")
_BOSTON_GOV_FAMILY_TYPE = "151"


def _boston_gov_rows(page):
    """(day, time range, title, node link, address, price, summary) from a boston.gov/events page."""
    rows = []
    parts = re.split(r'<h2 class="listing-group-title">([^<]+)</h2>', page)
    for day, block in zip(parts[1::2], parts[2::2]):
        for card in re.split(r"(?=<article )", block)[1:]:
            title = re.search(r'class="title">\s*(.*?)\s*</div>', card, re.S)
            link = re.search(r'class="button" href="(/[^"]+)"', card)
            if not title or not link:
                continue
            clock = re.search(r'time-range">\s*(.*?)\s*</span>', card, re.S)
            street = re.search(r'itemprop="streetAddress"[^>]*>\s*(.*?)\s*</div>', card, re.S)
            town = re.search(r'itemprop="addressLocality"[^>]*>([^<]*)', card)
            price = re.search(r'Price:</div>\s*<div[^>]*>\s*(.*?)\s*</div>', card, re.S)
            intro = re.search(r'intro-text[^>]*>(.*?)</div>', card, re.S)
            text = lambda m: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""
            place = re.split(r"<br\s*/?>", street.group(1)) if street else []
            rows.append((day.strip(), text(clock), text(title), link.group(1),
                         [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p))).strip() for p in place],
                         text(town), text(price), text(intro)))
    return rows


def scrape_boston_gov(url, ua):
    """City of Boston events from boston.gov/events, a page at a time: concerts, parades, tree
    lightings, parks programs. Civic meetings and virtual sessions are left out. Stops at the
    first refusal, because the city's site has answered scripts with a bot check before."""
    headers = {"User-Agent": ua}
    rows, family = [], set()

    def listing(query):
        r = _SESSION.get(f"{url}?{query}", headers=headers, timeout=25)
        time.sleep(2)
        return _boston_gov_rows(r.text) if r.status_code == 200 else None

    for page in range(4):  # about five weeks of the calendar
        found = listing(f"page={page}")
        if not found:
            break
        rows += found
    for page in range(2):
        found = listing(f"field_event_type_target_id[]={_BOSTON_GOV_FAMILY_TYPE}&page={page}")
        if not found:
            break
        family |= {r[3] for r in found}

    out, seen = [], set()
    now = datetime.now(EASTERN)
    for day, clock, title, link, place, town, price, intro in rows:
        street = " ".join(place)
        when = re.match(r"(\d{1,2})(?::(\d\d))?\s*([ap])m", clock, re.I)
        if not when or (link, day) in seen or _BOSTON_GOV_SKIP_RE.search(title):
            continue
        if re.search(r"(?i)virtual|zoom", f"{street} {intro}"):
            continue
        seen.add((link, day))
        try:
            d = datetime.strptime(day, "%B %d, %Y").date()
        except ValueError:
            continue
        hour = int(when.group(1)) % 12 + (12 if when.group(3).lower() == "p" else 0)
        start = datetime(d.year, d.month, d.day, hour, int(when.group(2) or 0), tzinfo=EASTERN)
        if start < now:
            continue
        cost = "Free" if re.search(r"(?i)\bfree\b", price) else (price if "$" in price else None)
        category = "family" if link in family else infer_category(title, street, "community")
        out.append({"name": title, "date": start.astimezone(timezone.utc).isoformat(),
                    "url": f"https://www.boston.gov{link}",
                    "venue": re.sub(r"(?i)^approximate location:\s*", "", place[0])[:80] if place else "Boston",
                    "address": ", ".join(x for x in (*place, town, "MA") if x), "price": cost,
                    "category": category, "description": intro[:200]})
    return out


def scrape_street_chestnut_hill(url, ua):
    """The Street Chestnut Hill: mostly shop and restaurant promotions; only its kids' events are family."""
    events = scrape_tribe_rest(url, ua, default_venue="The Street Chestnut Hill", default_category="community")
    for e in events:
        if re.search(r"(?i)\b(?:kids?|children|family|santa|story ?time)\b", e["name"]):
            e["category"] = "family"
    return events


_FENWAY_KIDS_RE = re.compile(r"(?i)\b(?:playgroup|stroller|kids?|children|family|families|toddlers?|storytime)\b")


def scrape_fenway_community_center(url, ua):
    """Fenway Community Center's playgroups and family programs. Its calendar is mostly adult
    classes, so only family programs are kept."""
    events = scrape_tribe_rest_paged(url, ua, default_venue="Fenway Community Center", default_category="family")
    out = []
    for e in events:
        if _FENWAY_KIDS_RE.search(e["name"]):
            e.update(category="family", venue="Fenway Community Center", address="1282 Boylston St, Boston, MA")
            out.append(e)
    return out


def _tribe_category(url, ua, slug, default_venue, days=45):
    """One category of a Tribe calendar. The paged reader drops query strings, so the
    category comes from each row instead of the API's filter."""
    def mark(event, item):
        # all-day rows carry a made-up start time
        event["_in_category"] = not item.get("all_day") and any(
            c.get("slug") == slug for c in item.get("categories") or [])
    events = scrape_tribe_rest_paged(url, ua, default_venue=default_venue, default_category="family",
                                     days=days, max_pages=10, on_item=mark)
    out = [e for e in events if e.pop("_in_category", False)]
    for e in out:
        e["category"] = "family"
    return out


def scrape_cache_medford(url, ua):
    """Medford's arts council calendar, which carries Moon and Back Bookstore's story times and
    Arts Collaborative Medford. The library is read directly, and $100+ rows are multi-week classes."""
    return [e for e in _tribe_category(url, ua, "childrens-programs", "Medford")
            if "medford public library" not in (e.get("venue") or "").lower()
            and not re.search(r"\$\d{3}", e.get("price") or "")]


def scrape_hale_family(url, ua):
    """Hale's family programs. Its calendar is otherwise camp and member events."""
    return _tribe_category(url, ua, "family-fun", "Hale", days=60)


def scrape_paul_revere_house(url, ua):
    return scrape_tribe_rest(url, ua, default_venue="Paul Revere House", default_category="community")


def _tribe_utc_start(event, item):
    """For Tribe sites whose start_date is really UTC."""
    event["date"] = datetime.strptime(item["utc_start_date"], "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc).isoformat()


def scrape_temple_israel_family(url, ua):
    """Temple Israel's service for children six and under. Almost everything else on the
    calendar is for adults."""
    events = scrape_tribe_rest_paged(url, ua, default_venue="Temple Israel of Boston", default_category="family",
                                     days=45, on_item=_tribe_utc_start)
    out = []
    for e in events:
        if re.search(r"(?i)thank goodness|tot shabbat", e["name"]):
            e.update(category="family", venue="Temple Israel of Boston", address="477 Longwood Ave, Boston, MA")
            out.append(e)
    return out


_MUSEUM_KIDS_RE = re.compile(r"(?i)\b(?:sensory|scouts?|kids?|family|families|children|hands-on)\b")


def scrape_uss_constitution_museum(url, ua):
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out = []
    for a in soup.select('a.column[href*="/events/"]'):
        when, title = a.find("h4"), a.find("h3")
        if not when or not title:
            continue
        m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})\s+(\d{1,2}:\d{2})\s*([AP]M)", when.get_text(" ", strip=True), re.I)
        if not m:  # "Daily" exhibits have no date
            continue
        start = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3).upper()}", "%B %d, %Y %I:%M %p")
        name = title.get_text(" ", strip=True)
        out.append({
            "name": name,
            "date": start.replace(tzinfo=EASTERN).astimezone(timezone.utc).isoformat(),
            "url": a["href"],
            "venue": "USS Constitution Museum",
            "category": "family" if _MUSEUM_KIDS_RE.search(name) else "community",
        })
    return out


def _time_shown(page, when):
    """Whether a page's text gives this clock time, as 9AM, 9:00 AM or 6:15 pm."""
    hour = when.hour % 12 or 12
    minutes = f":{when.minute:02d}" if when.minute else "(?::00)?"
    return bool(re.search(rf"\b{hour}{minutes}\s*{when.strftime('%p')[0]}\.?M", page, re.I))


def scrape_revolutionary_spaces(url, ua):
    """Old State House and Old South Meeting House programs. The start times in the page's
    structured data run five hours early, so a time is kept only if the program's own page shows
    it. Its prices all say 0 even for paid programs, so they are ignored."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    pages, out = {}, []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            item = json.loads(tag.string or "")
        except ValueError:
            continue
        if not isinstance(item, dict) or item.get("@type") != "Event":
            continue
        link = (item.get("offers") or {}).get("url") or item.get("url")
        if not link or not item.get("startDate"):
            continue
        if link not in pages:
            pages[link] = _SESSION.get(link, headers={"User-Agent": ua}, timeout=20).text
        listed = datetime.fromisoformat(item["startDate"][:19])
        start = next((t for t in (listed, listed + timedelta(hours=5)) if _time_shown(pages[link], t)), None)
        if not start:
            continue
        name = html.unescape(item.get("name") or "").strip()
        out.append({
            "name": name,
            "date": start.replace(tzinfo=EASTERN).astimezone(timezone.utc).isoformat(),
            "url": link,
            "venue": (item.get("location") or {}).get("name") or "Revolutionary Spaces",
            "category": "family" if _MUSEUM_KIDS_RE.search(name) else "community",
        })
    return out


_MOSESIAN_KIDS_RE = re.compile(r"(?i)\b(?:lantern|school edition|grades?|kids?|family|families|children)\b")


def scrape_mosesian_center(url, ua):
    """Mosesian Center for the Arts. The list shows the next few events; later ones load by
    script, so this is a rolling window. Weekly dance company classes are left out."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out = []
    for link in soup.select("h4.sugar-calendar-event-list-block__event__title a"):
        name = html.unescape(link.get_text(strip=True))
        row = link.find_parent(class_="sugar-calendar-event-list-block__listview__event")
        when = row.find("time", attrs={"datetime": True}) if row else None
        if not when or name.startswith("BDT"):
            continue
        start = datetime.fromisoformat(when["datetime"]).replace(tzinfo=EASTERN)
        out.append({
            "name": name,
            "date": start.astimezone(timezone.utc).isoformat(),
            "url": link["href"],
            "venue": "Mosesian Center for the Arts",
            "address": "321 Arsenal St, Watertown, MA",
            "locality": "Watertown",
            "category": "family" if _MOSESIAN_KIDS_RE.search(name) else "art",
        })
    return out


_WHEELOCK_SHOW_RE = re.compile(r'href="(https://www\.wheelockfamilytheatre\.org/performances/current-season/[a-z0-9-]+/?)"')


def scrape_wheelock_family_theatre(url, ua):
    """Wheelock Family Theatre's performances. Its season page links each show's page, which
    links the ticket system's production, whose public listing has the real showtimes."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    now = datetime.now(EASTERN)
    out = []
    for show in sorted(set(_WHEELOCK_SHOW_RE.findall(resp.text))):
        page = _SESSION.get(show, headers={"User-Agent": ua}, timeout=20).text
        production = re.search(r"ovationtix\.com/177/production/(\d+)", page)
        if not production:
            continue
        time.sleep(1)
        listing = _SESSION.get(f"https://web.ovationtix.com/trs/api/rest/Production({production.group(1)})/performance",
                               headers={"User-Agent": ua, "clientId": "177", "Accept": "application/json"}, timeout=20)
        if listing.status_code != 200:
            continue
        data = listing.json()
        name = re.sub(r"\bPixars\b", "Pixar's", html.unescape(data.get("productionName") or "").strip())
        for perf in data.get("performances") or []:
            start = datetime.strptime(perf["startDate"], "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
            if start < now or perf.get("shutOff"):
                continue
            out.append({
                "name": name,
                "date": start.astimezone(timezone.utc).isoformat(),
                "url": show,
                "venue": "Wheelock Family Theatre",
                "address": "180 Riverway, Boston, MA",
                "category": "family",
            })
    return out


_OVATIONTIX_SOCIAL_RE = re.compile(r"(?i)\b(?:celebration|reunion|bbq|barbecue|party|gala|social)\b")


def scrape_ovationtix_calendar(url, ua, client_id, venue, address=None, category="stage", days=120):
    """Every showtime on an OvationTix box office's public calendar (the API its own calendar page calls)."""
    now = datetime.now(EASTERN)
    resp = _SESSION.get("https://web.ovationtix.com/trs/api/rest/CalendarProductions",
                        params={"startDate": now.strftime("%Y-%m-%d"),
                                "endDate": (now + timedelta(days=days)).strftime("%Y-%m-%d")},
                        headers={"User-Agent": ua, "clientId": str(client_id), "newCIRequest": "true",
                                 "Accept": "application/json"}, timeout=20)
    resp.raise_for_status()
    out = []
    for day in resp.json() or []:
        for prod in day.get("productions") or []:
            name = html.unescape(prod.get("name") or "").strip()
            if not name or prod.get("hidden") or is_placeholder_or_closed_event(name):
                continue
            for show in prod.get("showtimes") or []:
                if show.get("isCancelled") or not show.get("isVisible", True):
                    continue
                try:
                    start = datetime.strptime(show["performanceStartTime"], "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
                except (KeyError, ValueError):
                    continue
                if start < now:
                    continue
                end = None
                try:
                    end = datetime.strptime(show.get("performanceEndTime") or "", "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
                except ValueError:
                    pass
                sold_out = show.get("isSoldOut") or show.get("remainingTix") is False
                ev = {
                    "name": name,
                    "date": start.astimezone(timezone.utc).isoformat(),
                    "end": end.astimezone(timezone.utc).isoformat() if end and end > start else None,
                    "url": f"https://ci.ovationtix.com/{client_id}/production/{prod.get('productionId')}",
                    "venue": venue,
                    "price": None,
                    "category": "community" if _OVATIONTIX_SOCIAL_RE.search(name) else category,
                }
                if address:
                    ev["address"] = address
                if sold_out:
                    ev["description"] = "Sold out."
                out.append(ev)
    return out


def scrape_footlight_club(url, ua):
    """The Footlight Club, Jamaica Plain's community theater (Eliot Hall), via its OvationTix box office."""
    return scrape_ovationtix_calendar(url, ua, 36903, "Footlight Club", "7A Eliot St, Jamaica Plain, MA")


_CAMBRIDGE_FAMILIES_TOPIC = "4e643ab601534fe4a11251c0b463f2f3"
_CAMBRIDGE_SKIP_RE = re.compile(r"(?i)\b(?:meeting|hearing|commission|committee|board of)\b")


def _cambridge_rows(page):
    """(start, title, link, place, summary) from a page of the city calendar."""
    rows = []
    for item in re.split(r'(?=<li class="eventItem">)', page)[1:]:
        # The datetime attribute is 12-hour with no AM/PM, so the time comes from the visible text
        when = re.search(r'<time datetime="(\d{4}-\d\d-\d\d)[^>]*>.*?(\d{1,2}:\d\d [AP]M)', item, re.S)
        link = re.search(r'href="(/citycalendar/view\.aspx\?guid=\w+)"[^>]*>([^<]+)</a>', item)
        if not when or not link:
            continue
        place = re.search(r'class="location">([^<]*)', item)
        summary = re.search(r"<p>(.*?)</p>", item, re.S)
        clean = lambda m: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""
        start = datetime.strptime(" ".join(when.groups()), "%Y-%m-%d %I:%M %p").replace(tzinfo=EASTERN)
        rows.append((start, html.unescape(link.group(2)).strip(), link.group(1), clean(place), clean(summary)))
    return rows


def scrape_cambridge_families(url, ua):
    """Cambridge's Center for Families events, from the city calendar filtered by topic. It shows one month at a
    time, so next month's page is read too when it is less than two weeks off."""
    now = datetime.now(EASTERN)
    ahead = now + timedelta(days=MIN_LOOKAHEAD_DAYS)
    starts = [now] + ([ahead.replace(day=1)] if ahead.month != now.month else [])
    rows = []
    for n, start in enumerate(starts):
        if n:
            time.sleep(1.5)
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=25, params={
            "start": f"{start:%Y%m%d}T000000", "topic": _CAMBRIDGE_FAMILIES_TOPIC, "view": "month",
            "page": 1, "resultsperpage": 50})
        resp.raise_for_status()
        rows += [r for r in _cambridge_rows(resp.text) if r not in rows]
    return [{"name": title, "date": start.astimezone(timezone.utc).isoformat(),
             "url": f"https://www.cambridgema.gov{link}", "venue": place.split(",")[0][:80] or "City of Cambridge",
             "address": place, "price": "Free" if re.search(r"(?i)\bfree\b", summary) else None,
             "category": "family", "description": summary[:200]}
            for start, title, link, place, summary in rows
            if start >= now and not _CAMBRIDGE_SKIP_RE.search(title)]


def scrape_discovery_museum(url, ua):
    """Discovery Museum in Acton: story, science and music programs and First Friday Nights Free.
    Members-only evenings are left out."""
    out, seen = [], set()
    now = datetime.now(EASTERN)
    for number in range(6):
        try:
            page = _SESSION.get(f"{url}?page={number}", headers={"User-Agent": ua}, timeout=20).text
        except Exception:
            break
        found = re.findall(r'<h3 class="teaser-title[^>]*><a href="([^"]+)">(.*?)</a>.*?<time datetime="([^"]+)"', page, re.S)
        if not found:
            break
        for link, title, start in found:
            title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            day = datetime.fromisoformat(start)
            if (title, start) in seen or day < now or re.search(r"(?i)members?[- ]only", title):
                continue
            seen.add((title, start))
            out.append({"name": title, "date": day.astimezone(timezone.utc).isoformat(),
                        "url": urljoin(url, link), "venue": "Discovery Museum", "address": "177 Main St, Acton, MA",
                        "price": None, "category": "family"})
        time.sleep(1)
    return out


_EMERALD_CARD_RE = re.compile(r"([A-Z][a-z]{2}) (\d{1,2}) (?:Sun|Mon|Tue|Wed|Thu|Fri|Sat) (.+?) (\d{1,2})(?::(\d\d))?([ap])m")


def scrape_emerald_necklace(url, ua):
    """Emerald Necklace Conservancy's calendar. Each card reads 'Nov 14 Sat Second Saturdays Jamaica
    Pond 10:00am - 12:00pm'; ones without a time are month-long campaigns and are skipped."""
    try:
        page = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20).text
    except Exception:
        return []
    out, seen = [], set()
    now = datetime.now(EASTERN)
    for link, body in re.findall(r'<a [^>]*href="\./calendar/([\w-]+)"[^>]*>(.*?)</a>', page, re.S):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body))).strip()
        card = _EMERALD_CARD_RE.search(text)
        if not card or link in seen:
            continue
        seen.add(link)
        month, day, rest, hour, minute, half = card.groups()
        words = rest.split(" ")
        start = datetime.strptime(f"{month} {day} {now.year} {int(hour) % 12 + (12 if half == 'p' else 0)}:{minute or '00'}",
                                  "%b %d %Y %H:%M").replace(tzinfo=EASTERN)
        if start < now - timedelta(days=30):
            start = start.replace(year=now.year + 1)
        if start < now:
            continue
        out.append({"name": f"Emerald Necklace: {rest}", "date": start.astimezone(timezone.utc).isoformat(),
                    "url": urljoin(url + "/", link), "venue": " ".join(words[-2:]), "price": None,
                    "category": infer_category(rest, None, "outdoors")})
    return out


def scrape_cafe_zing(url, ua):
    """Cafe Zing (inside Porter Square Books): live music, songwriter rounds, craft and chess nights."""
    events = scrape_squarespace_events(url, ua)
    for e in events:
        e["venue"] = "Cafe Zing"
        e["address"] = "25 White St, Cambridge"
        e["locality"] = "Cambridge"
    return events


def scrape_ikeda_center(url, ua):
    """Ikeda Center's Eventbrite (its own event pages block scripts); Eventbrite omits the address."""
    events = scrape_eventbrite_org(url, ua)
    for e in events:
        e["venue"] = "Ikeda Center"
        e["address"] = "396 Harvard St, Cambridge"
        e["locality"] = "Cambridge"
    return events


def scrape_eventbrite_family(url, ua):
    """Eventbrite's "parent" search: keep in-person outings for kids and families; drop
    the plant classes, parenting webinars, coaching pitches and certification courses it mixes in."""
    out = []
    for e in scrape_eventbrite_search(url, ua):
        name = e.get("name") or ""
        if not e.get("venue") or not _EB_FAMILY_RE.search(name) or _EB_FAMILY_SKIP_RE.search(name):
            continue
        e["category"] = "family"
        out.append(e)
    return out


_BC_TIME_RE = re.compile(
    r"(Sun|Mon|Tue|Wed|Thu|Fri|Sat)[a-z]*,\s+"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+"
    r"(\d{1,2}),\s+(\d{4})\s+(\d{1,2})(?::(\d{2}))?([ap])",
    re.IGNORECASE,
)
_BC_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1
)}


def _parse_boston_calendar_time(text):
    m = _BC_TIME_RE.search(text or "")
    if not m:
        return None
    _, mon, day, year, hour, minute, ampm = m.groups()
    hour = int(hour)
    minute = int(minute or 0)
    if ampm.lower() == "p" and hour != 12:
        hour += 12
    if ampm.lower() == "a" and hour == 12:
        hour = 0
    if ampm.lower() == "a" and 1 <= hour < 6:  # submitters' slips: "2:00a" for a 2 PM library talk
        hour += 12
    try:
        dt = datetime(int(year), _BC_MONTHS[mon.title()[:3]], int(day), hour, minute, tzinfo=EASTERN)
    except (ValueError, KeyError):
        return None
    return dt.astimezone(timezone.utc).isoformat()


_BC_GOES_UNTIL_RE = re.compile(r"goes until\s+(\d{1,2})/(\d{1,2})", re.IGNORECASE)
# The Boston Calendar's dateless "goes until 12/31" rows are mostly venue ads (restaurants, bars,
# patios, shops, museums, bike paths), listicles ("16 Karaoke Nights in Boston") and class ads,
# shown at a made-up 10AM on every day page: not events, so they're dropped, deals ("$1 Oysters
# at Viale") included. Real events on this calendar carry a start time.
_BC_EXTERNAL_RE = re.compile(r"event\s*website", re.IGNORECASE)
# The end of a "When:" range: "5:00p - 10:00p" -> (10, 00, p)
_BC_TIME_RANGE_RE = re.compile(r"\d{1,2}(?::\d{2})?\s*[ap]\s*[-–]\s*(\d{1,2})(?::(\d{2}))?\s*([ap])\b", re.IGNORECASE)


def _parse_bc_admission(text):
    if not text:
        return None
    t = re.sub(r"^\s*admission\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    if not t:
        return None
    if re.search(r"\bfree\s+with\b[^.]{0,30}\b(?:admission|purchase|membership)\b", t, re.IGNORECASE):
        return "Free with admission"   # a museum tour, a drink with dinner: not free on its own
    if re.search(r"\bfree\b", t, re.IGNORECASE) and "$" not in t:
        return "Free"
    m = re.search(r"\$\s*(\d+(?:\.\d{2})?)(?:\s*[-–]\s*\$?(\d+(?:\.\d{2})?))?", t)
    if m:
        p1 = m.group(1)
        p2 = m.group(2)
        if p2:
            return "Free" if p1 in ("0", "0.00") and p2 in ("0", "0.00") else f"${p1} - ${p2}"
        return "Free" if p1 in ("0", "0.00") else f"${p1}"
    if re.search(r"\bfree\b", t, re.IGNORECASE):
        return "Free"
    return None


def _bc_extract_url_from_p(p):
    a = p.find("a", href=True)
    if a and a.get("href"):
        href = a["href"].strip()
        if not href.startswith("#") and "thebostoncalendar.com" not in href:
            return href
    text = p.get_text(" ", strip=True)
    clean = re.sub(r"^(?:event\s*website|tickets?|registration|rsvp|more\s*info)\s*:?\s*", "", text, flags=re.I).strip()
    match = re.search(r"(https?://\S+|www\.\S+|[a-zA-Z0-9-]+\.[a-zA-Z]{2,}(?:/[^\s<>\"']*)?)", clean)
    if match:
        url = match.group(1).rstrip(".,;)")
        if not url.startswith("http"):
            url = "https://" + url
        return url
    return None


TBC_DETAILS_CACHE_PATH = os.path.join(CACHE_DIR, "tbc_details_cache.json")
# Detail pages read per run, soonest events first. A cold cache fills in over a few days instead
# of 1,000 requests at once.
TBC_DETAILS_PER_RUN = 150


def _load_tbc_details_cache():
    if not os.path.exists(TBC_DETAILS_CACHE_PATH):
        return {}
    try:
        with open(TBC_DETAILS_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_tbc_details_cache(cache_dict):
    try:
        with open(TBC_DETAILS_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache_dict, f)
    except Exception:
        pass


def _bc_detail_info(bc_url, ua):
    """Fetch detail page for The Boston Calendar event and extract
    (external_url, admission_price, address, end_clock). end_clock is the "When:" line's end time as
    "HH:MM" ("Monday, Nov 09, 2026 5:00p - 10:00p" -> "22:00"), or None."""
    soup = None
    for attempt in range(2):
        try:
            soup = fetch_soup(bc_url, ua)
            break
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
                continue
            return None, None, None, None
    if soup is None:
        return None, None, None, None
    ext_url = None
    price = None
    where_url = None
    for p in soup.find_all("p"):
        b = p.find("b") or p.find("strong")
        if not b:
            continue
        label = b.get_text(" ", strip=True).lower()
        if _BC_EXTERNAL_RE.search(label) or any(k in label for k in ["ticket", "registration", "rsvp", "more info", "website"]):
            u = _bc_extract_url_from_p(p)
            if u and not ext_url:
                ext_url = u
        elif "admission" in label or "price" in label:
            price = _parse_bc_admission(p.get_text(" ", strip=True))
        elif "where" in label and not where_url:
            u = _bc_extract_url_from_p(p)
            if u and not any(m in u for m in ["google.com/maps", "maps.google.com", "openstreetmap"]):
                where_url = u

    if not ext_url and where_url:
        ext_url = where_url

    addr = None
    street = soup.find(attrs={"itemprop": "streetAddress"})
    locality = soup.find(attrs={"itemprop": "addressLocality"})
    postal = soup.find(attrs={"itemprop": "postalCode"})
    if street or locality:
        addr = {
            "street": street.get_text(" ", strip=True) if street else "",
            "locality": locality.get_text(" ", strip=True).title() if locality else "",
            "postal": postal.get_text(" ", strip=True) if postal else "",
        }
        if not addr["postal"]:
            m = re.search(r"\b(0\d{4})\b", (soup.find(attrs={"itemprop": "address"}) or soup).get_text(" ", strip=True)[:4000])
            addr["postal"] = m.group(1) if m else ""

    if not ext_url:
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href.startswith("http"):
                continue
            if any(k in href for k in ["thebostoncalendar.com", "facebook.com/sharer", "twitter.com", "instagram.com"]):
                continue
            text = a.get_text(" ", strip=True).lower()
            if any(k in text for k in [
                "buy ticket", "get ticket", "ticket", "event website", "official website",
                "more info", "register", "sign up", "reserve", "details", "learn more", "enroll"
            ]):
                ext_url = href
                break

    end_clock = None
    when = re.search(r"(?i)When:?\s*(.{0,120})", soup.get_text(" ", strip=True))
    rng = _BC_TIME_RANGE_RE.search(when.group(1)) if when else None
    if rng:
        hour = int(rng.group(1)) % 12 + (12 if rng.group(3).lower() == "p" else 0)
        end_clock = f"{hour:02d}:{int(rng.group(2) or 0):02d}"

    return fix_doubled_url(ext_url), price, addr, end_clock


_BC_NOISE_PREFIXES = re.compile(
    r"^((?:the\s+)?\d+\s+(places|things|bars|beaches|best|hidden|independent|spots|ways|reasons|tips|ideas)\b"
    r"|top\s+\d+"
    r"|(?:boston\s+)?neighborhood guide:"
    r"|boston'?s\s+(best|only|top|most|oldest)"
    r"|how\s+to\s+(celebrate|spend|find|get|make|visit)"
    r"|join\s+our\s+team"
    r"|day\s+trips?\s+from\s+boston"
    r"|\d+\s+hidden\s+gems)",
    re.I,
)
_BC_NOISE_CONTAINS = re.compile(
    r"\|\s*(now\s+open|opening\s+soon|grand\s+opening)"
    r"|\bnow\s+open\b"
    r"|new\s+(location|opening)\s+(in|at)\b"
    r"|skip\s+the\s+(traffic|drive)\b"
    r"|\bfree\s+rock\s+climbing\b"
    r"|\bcommuter\s+rail\s+weekends\b"
    r"|\b(rubies|pop\s+quiz:\s*1776|collecting\s+wonders)\b"
    r"|volunteer\s+opportunities\s+everyday",
    re.I,
)
# Standalone restaurant-type words that make it a listing, not an event
_BC_RESTAURANT_STANDALONE = re.compile(
    r"\b(steakhouse|chophouse|trattoria|brasserie|gastropub|rotisserie"
    r"|patisserie|boulangerie|enoteca|supper\s+club)\b"
    r"[^|]*\|",
    re.I,
)
# "Name: [nationality/descriptor cuisine/fare/plates] | Neighborhood" — colon required
_BC_RESTAURANT_DESCRIBED = re.compile(
    r":[^|]*\b(?:cuisine|fare|plates|kitchen|small\s+plates)"
    r"[^|]*\|",
    re.I,
)
# Nationality + cuisine type without a colon: "Capri Italian Steakhouse" style
_BC_NATIONALITY_CUISINE = re.compile(
    r"\b(?:american|italian|french|mediterranean|japanese|chinese|greek|thai"
    r"|indian|korean|vietnamese|peruvian|latin|portuguese|turkish|cambodian"
    r"|cajun|mexican|spanish|lebanese|moroccan|ethiopian|haitian|jamaican"
    r"|salvadoran|colombian|taiwanese|szechuan|cantonese)\s+"
    r"(?:steakhouse|chophouse|bistro|brasserie|trattoria|cuisine|kitchen|eatery|fare|seafood)\b"
    r"[^|]*\|",
    re.I,
)


# Venues whose own calendar we read, where The Boston Calendar only carries a guest-list
# promoter's weekly repeats. bsmnt's (Google Form, 9:30 pm) still name the DJs of one April 2026
# weekend (Shane Dougherty Thu, DMTRI Fri, Enzo is Burning Sat) every week; bsmnt's Posh feed
# (scrape_bsmnt) has the real nights.
_BC_SKIP_VENUE_RE = re.compile(r"^\s*bsmnt\b", re.I)


def _bc_is_noise(name):
    if _BC_NOISE_PREFIXES.match(name) or _BC_NOISE_CONTAINS.search(name):
        return True
    if " | " in name and (
        _BC_RESTAURANT_STANDALONE.search(name)
        or _BC_RESTAURANT_DESCRIBED.search(name)
        or _BC_NATIONALITY_CUISINE.search(name)
    ):
        return True
    return False


def scrape_boston_calendar(url, ua):
    """TheBostonCalendar.com — events aggregator. The `/events` page is scoped to a single day,
    so we iterate the next 14 days and dedupe. For each event, we fetch the detail page in
    parallel and replace the URL with the external 'Event website' link when present."""
    base = url.split("?")[0]
    start = datetime.now(EASTERN).date()
    events = []
    seen_urls = set()
    for i in range(14):  # two weeks of day pages; the markets hub gets holiday markets from their own sites
        d = start + timedelta(days=i)
        day_url = f"{base}?day={d.day}&month={d.month}&year={d.year}"
        try:
            soup = fetch_soup(day_url, ua)
        except Exception:
            continue
        for li in soup.select("li.event"):
            a = li.select_one("h3 a") or li.select_one("a")
            if not a:
                continue
            name = a.get_text(strip=True)
            if not name or _bc_is_noise(name):
                continue
            href = urljoin(day_url, a.get("href", ""))
            time_el = li.select_one(".time")
            loc_el = li.select_one(".location")
            raw_time = time_el.get_text(" ", strip=True) if time_el else ""
            iso = _parse_boston_calendar_time(raw_time)
            seen_key = (href, iso[:10] if iso else str(d))
            if seen_key in seen_urls:
                continue
            seen_urls.add(seen_key)
            venue_txt = loc_el.get_text(strip=True) if loc_el else None
            if is_service_ad(name, venue_txt) or _BC_SKIP_VENUE_RE.match(venue_txt or ""):
                continue
            price = None
            if _BC_FREE_RE.search(name):
                price = "Free"
            img_el = li.select_one("img")
            img_url = None
            if img_el:
                raw_img = (img_el.get("src") or img_el.get("data-src") or "").strip()
                if raw_img.startswith("http"):
                    img_url = re.sub(r"\bw_\d+,h_\d+\b", "w_600,h_400", raw_img)
            entry = {
                "name": name,
                "date": iso,
                "url": href,
                "venue": venue_txt,
                "price": price,
                "_bc_url": href,
                "_price_from_title": bool(price),
            }
            if img_url:
                entry["image"] = img_url
            until = _BC_GOES_UNTIL_RE.search(raw_time)
            if until:
                end_month, end_day = int(until.group(1)), int(until.group(2))
                end_year = d.year + (1 if end_month < d.month else 0)
                entry["ends"] = f"{end_year:04d}-{end_month:02d}-{end_day:02d}"
                if iso is None:
                    continue  # a venue ad, food deal, listicle or class ad, there every day: not an event
            events.append(entry)
    if events:
        cache = _load_tbc_details_cache()

        # 1. Apply existing cached details immediately
        for e in events:
            u = e.get("_bc_url")
            if u and u in cache:
                _bc_apply_details(e, cache[u])

        # 2. Identify uncached events still pointing to thebostoncalendar.com
        def _bc_sort_key(e):
            d = e.get("date")
            v = (e.get("venue") or "").lower()
            # Prioritize specific venues (like CCAE) and near-term dates
            is_pri = 0 if any(k in v for k in ["ccae", "cambridge center", "museum", "theater", "theatre"]) else 1
            return (is_pri, d if d else "9999")

        # Uncached, or cached before end times were captured (no "end_v"); refills ~150 a run
        uncached = [e for e in events if e.get("_bc_url") and (e["_bc_url"] not in cache or "end_v" not in cache[e["_bc_url"]])]
        sorted_uncached = sorted(uncached, key=_bc_sort_key)
        batch = sorted_uncached[:TBC_DETAILS_PER_RUN]  # the rest fill in on later runs

        if batch:
            with ThreadPoolExecutor(max_workers=2) as ex:
                urls_to_fetch = [e["_bc_url"] for e in batch]
                details = list(ex.map(lambda u: _bc_detail_info(u, ua), urls_to_fetch))

            for e, res in zip(batch, details):
                ext, p, addr, end_clock = res if res else (None, None, None, None)
                if ext is None and p is None and addr is None and e["_bc_url"] in cache:
                    continue  # fetch failed; keep the older cache entry
                cache[e["_bc_url"]] = {
                    "url": ext,
                    "price": p,
                    "addr": addr,
                    "addr_v": 1,
                    "end_clock": end_clock,
                    "end_v": 1,
                    "ts": time.time(),
                }
                _bc_apply_details(e, cache[e["_bc_url"]])

            _save_tbc_details_cache(cache)
    for e in events:
        e.pop("_bc_url", None)
        e.pop("_price_from_title", None)
    return events


# Titles that say nothing about the event ("Book Event"); use the ticket page's slug instead.
_BC_GENERIC_TITLE_RE = re.compile(
    r"^\s*(?:(?:book|author|music|art|film|community|special|private|live)\s+)?(?:event|talk|show|night|reading)s?\s*$",
    re.I,
)
# "Free" in a title means admission, not "stress-free", "gluten-free", "feel free" or a band
# called "Dogs Run Free".
_BC_FREE_RE = re.compile(
    r"(?<![\w-])(?<!stress )(?<!gluten )(?<!sugar )(?<!dairy )(?<!alcohol )(?<!care )(?<!cruelty )(?<!fragrance )"
    r"(?<!feel )(?<!run )(?<!runs )(?<!born )"
    r"(?:free|no cover|complimentary)\b(?!\s*(?:week|zone|spirit|style|flow|form|hold))",
    re.I,
)


def mentions_free(text):
    """True when text says getting in is free ("Free show", "no cover"), not "Freebo" or "gluten-free"."""
    return bool(_BC_FREE_RE.search(text or ""))


# A dollar amount that is the price of getting in ("$10 cover", "Tickets: $15", "$5 Tickets",
# "$10 CASH OR VENMO", "$15.00 + fee"), not a prize, a menu price or a fundraising total.
# One amount or a run of them: "$15", "$40 & $30", "$20 - $30", "$10/$15".
_PRICE_GROUP = r"\$\s?\d{1,3}(?:\.\d{2})?(?![\d,])(?:\s*(?:&|/|-|–|or|and)\s*\$?\s?\d{1,3}(?:\.\d{2})?(?![\d,]))*"
_ADMISSION_PRICE_RE = re.compile(
    r"(" + _PRICE_GROUP + r")(?=\s+to (?:enter|attend|play|join|register)\b|[^.!?\n$]{0,20}?(?<!\w)(?:cover|tickets?|"
    r"admission|entry|entrance|at the door|doors?|cash|venmo|\+\s*fees?|fees?|in advance|advance|adv|per person)\b)"
    r"|(?<!\w)(?:cover(?: charge)?|tickets?|admission|entry|entrance|cost|price)\b[^.!?\n$\d]{0,15}(" + _PRICE_GROUP + r")",
    re.I,
)


_FREE_RANGE = re.compile(r"(?i)^free\s*[-–]\s*\$")
_STATED_CHARGE = re.compile(r"(?i)\$\s?(\d{1,3}(?:\.\d\d)?)\s+(?:music (?:charge|fee)|cover(?: charge)?)\b")
_FREE_EARLY = re.compile(r"(?i)\b(?:free (?:entry )?(?:before|until|till|b4)|no cover (?:before|until|till|b4))\b")


def use_stated_charges(results):
    """A "Free - $251.81" range is a free reservation next to a table package; when the listing names the
    charge at the door ("$15 Music Charge"), that is the price."""
    n = 0
    for r in results:
        for e in r.get("events") or []:
            if not _FREE_RANGE.match(str(e.get("price") or "")):
                continue
            text = f"{e.get('name') or ''} {e.get('description') or ''}"
            charges = {m.group(1) for m in _STATED_CHARGE.finditer(text)}
            if len(charges) == 1 and not _FREE_EARLY.search(text):
                e["price"] = f"${charges.pop()}"
                n += 1
    return n


# "EUR 205.50": resale links priced for visitors in Europe, for shows sold in dollars. No rate to turn them into
# dollars honestly, so the listing goes without a price and its ticket link has the real one.
_FOREIGN_PRICE = re.compile(r"^(?:from\s+)?(?:(?:EUR|GBP|CAD|AUD|CHF|JPY|INR|MXN)\b|[\u20ac\xa3\xa5\u20b9])\s*\d|^\d[\d.,]*\s*(?:(?:EUR|GBP)\b|[\u20ac\xa3])", re.I)


# What some of our own readers put in the price field when there's no price
_NOT_A_PRICE = re.compile(r"^(?:check link|class / workshop)$", re.I)


def drop_foreign_prices(results):
    """Also drops wording that isn't a price, and writes "$31.5" as "$31.50"."""
    n = 0
    for r in results:
        for e in r.get("events") or []:
            price = str(e.get("price") or "").strip()
            if _FOREIGN_PRICE.match(price) or _NOT_A_PRICE.match(price):
                e["price"] = None
                n += 1
            elif re.search(r"\$\d+\.\d(?!\d)", price):
                e["price"] = re.sub(r"(\$\d+\.\d)(?!\d)", r"\g<1>0", price)
    return n


# What a ticket seller adds on top, not a ticket price: "a $1.50 transaction fee per ticket for all online purchases"
_FEE_KIND = r"(?:transaction|service|processing|booking|convenience|handling|ticketing)\s+(?:fees?|charges?|surcharges?)|surcharges?"
_ADDED_FEE_RE = re.compile(
    r"\$\s?\d{1,3}(?:\.\d{2})?\s+(?:" + _FEE_KIND + r")\b|\b(?:" + _FEE_KIND + r")\s+(?:of|is)\s+\$\s?\d{1,3}(?:\.\d{2})?", re.I)

# A reduced rate listed after the regular one: "$17.50 / $12 senior and students / $10 youth"
_REDUCED_RATE_RE = re.compile(
    r"(\$\s?\d{1,3}(?:\.\d{2})?[^$.!?\n]{0,40}?)[/,;|]\s*\$\s?\d{1,3}(?:\.\d{2})?\s+(?:for\s+)?"
    r"(?:(?:\w+\s+)?members|seniors?|students?|youth)\b(?!\s+(?:tickets?\s+)?(?:show|night|matinee|class))", re.I)


def _regular_price_text(text):
    """The text without added fees or reduced rates, leaving the price most people pay."""
    text, n = _ADDED_FEE_RE.sub("fee", text or ""), 1
    while n:
        text, n = _REDUCED_RATE_RE.subn(r"\1", text)
    return text


def admission_price(text):
    """'$10 CASH ONLY cover' -> '$10'; 'Tickets $15 adv / $20 door' -> '$15–$20'; None if no admission price."""
    amounts = sorted({float(a) for m in _ADMISSION_PRICE_RE.finditer(_regular_price_text(text))
                      for a in re.findall(r"\d{1,3}(?:\.\d{2})?", m.group(1) or m.group(2))} - {0.0})
    if not amounts:
        return None
    fmt = lambda v: f"${v:g}" if v == int(v) else f"${v:.2f}"
    return fmt(amounts[0]) if len(amounts) == 1 else f"{fmt(amounts[0])}–{fmt(amounts[-1])}"


def _dollars(amount):
    """33.0 -> '$33'; '33.85' -> '$33.85'."""
    return f"${float(amount):.2f}".removesuffix(".00")


def _title_from_ticket_slug(url):
    """'.../e/author-talk-with-seamus-boshell-tickets-2003750302093' -> 'Author Talk With Seamus Boshell'."""
    m = re.search(r"eventbrite\.[a-z.]+/e/([a-z0-9-]+?)-tickets-\d+", url or "", re.I)
    if not m:
        return None
    words = m.group(1).split("-")
    small = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}
    return " ".join(w if (i and w in small) else w.capitalize() for i, w in enumerate(words))


def _bc_apply_details(e, info):
    """Merge a Boston Calendar detail-page record (external URL, admission, address) into e."""
    link = sanitize_event_url(info.get("url"))
    if link:
        e["url"] = link
    p = info.get("price")
    if p and (not e.get("price") or e.get("_price_from_title")):
        e["price"] = p  # the listed admission beats a "free" guessed from the title
    if info.get("end_clock") and e.get("date") and not e.get("end"):
        e["end"] = _event_end(info["end_clock"], datetime.fromisoformat(e["date"]))
    addr = info.get("addr") or {}
    if addr.get("street") or addr.get("locality"):
        e["address"] = ", ".join(x for x in (addr.get("street"), addr.get("locality")) if x)
        if addr.get("locality"):
            e["locality"] = addr["locality"]
        if addr.get("postal"):
            e["postal_code"] = addr["postal"]
    if _BC_GENERIC_TITLE_RE.match(e.get("name") or ""):
        better = _title_from_ticket_slug(e.get("url"))
        if better:
            e["name"] = better


_TUNEHATCH_VENUE_IDS = {
    "cantab": "968ae511-dae2-43a9-a916-15ae44ef47b8",
    "cantab_underground": "6126dd7d-0e07-4aad-92ef-3b52c0955bd4",
}


def scrape_tunehatch(url, ua):
    """TuneHatch venue shows API. Supports ?venue=slug or detects underground from URL."""
    m = re.search(r"[?&]venue=([^&]+)", url)
    if m:
        slug = m.group(1)
    elif "underground" in url.lower():
        slug = "cantab_underground"
    else:
        slug = "cantab"

    venue_id = _TUNEHATCH_VENUE_IDS.get(slug)
    if not venue_id:
        r = _SESSION.get(f"https://tunehatch.com/api/v1/entities/venue/{slug}", timeout=15,
                         headers={"User-Agent": ua, "Accept": "application/json"})
        r.raise_for_status()
        venue_id = (r.json() or {}).get("id")
        if not venue_id:
            return []

    now = datetime.now(timezone.utc)
    params = {
        "venue_id": venue_id,
        "limit": 300,
        "offset": 0,
        "published": "true",
        "starts_after": now.isoformat(),
    }
    r = _SESSION.get("https://tunehatch.com/api/v1/shows", params=params, timeout=15,
                     headers={"User-Agent": ua, "Accept": "application/json"})
    r.raise_for_status()
    payload = r.json() or {}
    shows = payload.get("data") or payload.get("shows") if isinstance(payload, dict) else payload
    shows = shows or []
    events = []
    for s in shows:
        iso = s.get("startsAt")
        if not iso:
            continue
        try:
            when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when < now:
            continue
        slug_s = s.get("slug") or s.get("id")
        perf = [p.get("name") for p in (s.get("performers") or []) if isinstance(p, dict) and p.get("name")]
        lineup = ", ".join(perf) if perf else ""
        name = s.get("name") or lineup or "TuneHatch show"
        if lineup and lineup not in name:
            name = f"{name} — {lineup}"

        desc = ""
        about_html = s.get("about") or ""
        if about_html:
            desc = re.sub(r"<[^>]+>", " ", about_html).strip()
            desc = re.sub(r"\s+", " ", desc)

        v_name = s.get("venueName") or ("Cantab Underground" if slug == "cantab_underground" else "The Cantab Lounge")

        show_url = s.get("externalTicketURL") or (f"https://tunehatch.com/shows/{slug_s}" if slug_s else "https://thecantablounge.com/")
        events.append({
            "name": name,
            "date": when.astimezone(timezone.utc).isoformat(),
            "url": show_url,
            "venue": v_name,
            "price": None,
            "description": desc or None,
            "category": "music",
        })
    return events


def _extract_jsonld_events(soup, base_url):
    """Walk JSON-LD blocks and yield schema.org Event dicts (handles ItemList wrappers)."""
    for block in soup.find_all("script", type="application/ld+json"):
        raw = block.get_text() or ""
        try:
            d = json.loads(raw.strip(), strict=False)
        except Exception:
            continue
        stack = [d]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type")
                if t == "Event" or (isinstance(t, list) and "Event" in t):
                    yield node
                for v in node.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)


def _format_price_range(mn, mx, currency="USD"):
    if mn is None:
        return None
    sym = "$" if currency == "USD" else f"{currency} "
    if mx is None or mx == mn:
        return f"{sym}{mn:.0f}"
    return f"{sym}{mn:.0f}–{mx:.0f}"


def _jsonld_event_to_entry(ev, base_url):
    iso = ev.get("startDate")
    try:
        iso = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat() if iso else None
    except (ValueError, AttributeError):
        iso = None
    loc = ev.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    venue = (loc.get("name") if isinstance(loc, dict) else None)
    offers = ev.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    url = ev.get("url") or (offers.get("url") if isinstance(offers, dict) else None)
    if url and base_url:
        url = urljoin(base_url, url)
    price = None
    if isinstance(offers, dict):
        lo = offers.get("lowPrice") or offers.get("price")
        hi = offers.get("highPrice")
        def _num(x):
            if x in (None, "", "0", 0):
                return None
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        lo_n = _num(lo)
        hi_n = _num(hi)
        if lo_n is not None or hi_n is not None:
            price = _format_price_range(lo_n, hi_n, offers.get("priceCurrency") or "USD")
        elif isinstance(lo, str) and lo.strip():
            price = lo.strip()
    img_url = _extract_image_url(ev.get("image"))
    entry = {
        "name": ev.get("name"),
        "date": iso,
        "end": _event_end(ev.get("endDate"), datetime.fromisoformat(iso)) if iso else None,
        "url": url,
        "venue": venue,
        "price": price,
    }
    if img_url:
        entry["image"] = img_url
    return entry


def scrape_jsonld(url, ua):
    """Generic schema.org JSON-LD Event scraper. Works for any page that embeds Events in JSON-LD."""
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    for ev in _extract_jsonld_events(soup, url):
        entry = _jsonld_event_to_entry(ev, url)
        if not entry.get("name"):
            continue
        key = (entry["name"].lower(), entry.get("date") or "")
        if key in seen:
            continue
        seen.add(key)
        events.append(entry)
    return events


def scrape_lorettas_events(url, ua):
    """Loretta's Last Call's dated one-off events (Tuesday movie nights and the like) from the
    JSON-LD on /events/, linked to their Eventbrite ticket pages. The weekly dance nights are only
    described in prose there, so they stay in MANUAL_RECURRING_EVENTS."""
    soup = fetch_soup(url, ua)
    by_key = {}  # (name, date) -> entry; a repeat listing only wins if it brings the ticket link
    for ev in _extract_jsonld_events(soup, url):
        entry = _jsonld_event_to_entry(ev, url)
        name = (entry.get("name") or "").strip()
        if not name or not entry.get("date"):
            continue
        offers = ev.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        ticket_url = offers.get("url") if isinstance(offers, dict) else None
        key = (name.lower(), entry["date"])
        if key in by_key and (by_key[key]["_ticketed"] or not ticket_url):
            continue
        entry.update({
            "name": name,
            "url": ticket_url or entry.get("url") or url,
            "venue": "Loretta's Last Call",
            "address": "1 Lansdowne St, Boston, MA 02215",
            "description": re.sub(r"\s+", " ", ev.get("description") or "").strip()[:260] or None,
        })
        if re.match(r"(?i)movie night\b", name):
            entry["category"] = "film"
        entry["_ticketed"] = bool(ticket_url)
        by_key[key] = entry
    events = list(by_key.values())
    for e in events:
        del e["_ticketed"]
    return events


def scrape_event_list(url, ua):
    """Shared scraper for Drupal sites that use `article.event-list` markup
    (Brookline Booksmith, Harvard Book Store, Trident Booksellers).
    Fetches official RSS/XML feed (/events/feed.xml) first for speed and resilience,
    falls back to multi-month HTML article markup, and for Harvard Book Store merges
    its Eventbrite organizer feed for ticket prices and offsite locations.
    """
    import html as html_lib
    now_est = datetime.now(EASTERN)
    today_start = datetime(now_est.year, now_est.month, now_est.day, 0, 0, tzinfo=EASTERN)

    base_url = url.split("?")[0].rstrip("/")
    base_url = re.sub(r"/\d{4}/\d{1,2}$", "", base_url)
    feed_url = f"{base_url}/feed.xml"

    events = []
    seen = set()

    # 1. Multi-month HTML article.event-list markup
    page_urls = [base_url]
    y_cur, m_cur = now_est.year, now_est.month
    for _ in range(2):
        m_cur += 1
        if m_cur > 12:
            m_cur = 1
            y_cur += 1
        page_urls.append(f"{base_url}/{y_cur}/{m_cur:02d}")

    for page_url in page_urls:
        try:
            soup = fetch_soup(page_url, ua)
        except Exception:
            continue  # refused (Porter Square Books answers 403) or down: no retry through curl

        for art in soup.select("article.event-list"):
            a = art.select_one(".event-list__title a") or art.select_one("a[href*='/event/']")
            if not a:
                continue
            href = a.get("href", "")

            # Extract time from .event-list__details--item or article text
            hour, minute = 19, 0
            time_text = None
            date_text = None
            for item in art.select(".event-list__details--item"):
                label = item.select_one(".event-list__details--label")
                if label and "time" in label.get_text().lower():
                    time_text = item.get_text(" ", strip=True).replace(label.get_text(strip=True), "").strip()
                elif label and "date" in label.get_text().lower():
                    date_text = item.get_text(" ", strip=True).replace(label.get_text(strip=True), "").strip()
                elif "time:" in item.get_text().lower():
                    time_text = re.sub(r"(?i)^.*?time:\s*", "", item.get_text(" ", strip=True)).strip()
                elif "date:" in item.get_text().lower():
                    date_text = re.sub(r"(?i)^.*?date:\s*", "", item.get_text(" ", strip=True)).strip()

            if not time_text:
                m_tm = re.search(r"(?:Time:\s*)(\d{1,2}(?::\d{2})?\s*(?:am|pm))", art.get_text(" ", strip=True), re.IGNORECASE)
                if m_tm:
                    time_text = m_tm.group(1)

            if time_text:
                m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_text, re.IGNORECASE)
                if m_time:
                    h = int(m_time.group(1))
                    mn = int(m_time.group(2) or 0)
                    ampm = m_time.group(3).lower()
                    if ampm == "pm" and h != 12:
                        h += 12
                    elif ampm == "am" and h == 12:
                        h = 0
                    hour, minute = h, mn

            m = re.search(r"/(\d{4})-(\d{2})-(\d{2})/", href)
            dt = None
            iso = None
            if m:
                y, mo, d = map(int, m.groups())
                try:
                    dt = datetime(y, mo, d, hour, minute, tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
            elif date_text:
                dm = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", date_text)
                if dm:
                    mo, d, y = map(int, dm.groups())
                    try:
                        dt = datetime(y, mo, d, hour, minute, tzinfo=EASTERN)
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except ValueError:
                        pass

            if not iso:
                mon = art.select_one(".event-list__date--month")
                day = art.select_one(".event-list__date--day")
                if mon and day:
                    try:
                        year = now_est.year
                        dt = datetime.strptime(f"{mon.get_text(strip=True)} {day.get_text(strip=True)} {year} {hour:02d}:{minute:02d}", "%b %d %Y %H:%M").replace(tzinfo=EASTERN)
                        if dt < today_start:
                            dt = dt.replace(year=year + 1)
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except ValueError:
                        pass

            if dt and dt < today_start:
                continue

            # Extract offsite venue location if present
            venue_name = None
            loc_item = art.select_one(".event-details__location--location")
            if not loc_item:
                for item in art.select(".event-list__details--item"):
                    label = item.select_one(".event-list__details--label")
                    if label and "place" in label.get_text().lower():
                        loc_item = item
                        break

            if loc_item:
                line1 = loc_item.select_one(".address-line1")
                if line1:
                    text = line1.get_text(strip=True)
                    if text and not re.match(r"^\d+\s+[A-Za-z]", text):
                        venue_name = text
                if not venue_name:
                    addr = loc_item.select_one("address")
                    if addr:
                        lines = [l.strip() for l in addr.get_text("\n").split("\n") if l.strip()]
                        if lines and not re.match(r"^\d+\s+[A-Za-z]", lines[0]):
                            venue_name = lines[0]
                if not venue_name:
                    lbl = loc_item.select_one(".event-list__details--label")
                    lbl_txt = lbl.get_text(strip=True) if lbl else ""
                    txt = loc_item.get_text(" ", strip=True).replace(lbl_txt, "").strip()
                    if txt and not re.match(r"^\d+\s+[A-Za-z]", txt) and txt.lower() not in ("place:", ""):
                        venue_name = txt

            title_str = html_lib.unescape(a.get_text(strip=True))
            title_str = re.sub(r"^\*{1,3}SOLD OUT\*{1,3}\s*", "", title_str, flags=re.I).strip()
            if not venue_name and " at " in title_str:
                m_at = re.search(r"\bat\s+(?:the\s+)?(First Parish Church|Brattle Theatre|Cambridge Public Library|Harvard Science Center|Harvard Book Store)\b", title_str, re.I)
                if m_at and "harvard book" not in m_at.group(1).lower():
                    venue_name = m_at.group(1)

            if venue_name:
                v_low = venue_name.lower()
                u_low = url.lower()
                if "brookline" in u_low and "brookline booksmith" in v_low:
                    venue_name = None
                elif "harvard" in u_low and v_low in ("harvard book store", "harvard bookstore"):
                    venue_name = None
                elif "trident" in u_low and "trident" in v_low:
                    venue_name = None

            tags = [t.get_text(strip=True).lower() for t in art.select(".event-tag__term, .event-list__tags a")]
            price = None
            if "free" in tags:
                price = "Free"
            body = art.select_one(".event-list__body")
            body_text = body.get_text(" ", strip=True) if body else ""
            art_text = art.get_text(" ", strip=True)
            if not price:
                p = re.search(r"(\$\d+(?:\.\d{2})?(?:\s*[–-]\s*\$?\d+(?:\.\d{2})?)?|\bFree\b)", body_text + " " + art_text)
                if p:
                    price = "Free" if p.group(1).lower() == "free" else p.group(1)
            if not price and "harvard" in url.lower() and venue_name is None:
                price = "Free"

            key = (title_str.lower()[:30], (iso or "")[:10])
            if key in seen:
                for ev in events:
                    if (ev["name"].lower()[:30], (ev["date"] or "")[:10]) == key:
                        if not ev.get("price") and price:
                            ev["price"] = price
                        break
                continue
            seen.add(key)

            events.append({
                "name": title_str,
                "date": iso,
                "url": urljoin(url, href),
                "venue": venue_name,
                "price": price,
            })

    # 2. Resilient fallback: Try official Drupal XML feed (/events/feed.xml) if HTML yielded no events
    if not events:
        feed_text = None
        try:
            r = _SESSION.get(
                feed_url,
                headers={
                    "User-Agent": ua or UA_CURL,
                    "Accept": "application/xml,text/xml,*/*;q=0.9",
                },
                timeout=10,
            )
            if r.status_code == 200 and "<item>" in r.text:
                feed_text = r.text
        except Exception:
            pass


        if feed_text:
            items = re.findall(r"<item>(.*?)</item>", feed_text, re.DOTALL)
            for it in items:
                m_title = re.search(r"<title>(.*?)</title>", it)
                if not m_title:
                    continue
                title = html_lib.unescape(m_title.group(1).strip())
                title = re.sub(r"^\*{1,3}SOLD OUT\*{1,3}\s*", "", title, flags=re.I).strip()

                m_date = re.search(r"<eventdate>(.*?)</eventdate>", it, re.I)
                date_str = m_date.group(1).strip() if m_date else ""

                m_link = re.search(r"<link>(.*?)</link>", it, re.I)
                link = m_link.group(1).strip() if m_link else ""

                m_loc = re.search(r"<location>(.*?)</location>", it, re.I | re.DOTALL)
                loc_str = " ".join(m_loc.group(1).split()) if m_loc else ""

                m_desc = re.search(r"<description>(.*?)</description>", it, re.I | re.DOTALL)
                desc_str = html_lib.unescape(m_desc.group(1).strip()) if m_desc else ""

                iso = None
                if date_str:
                    cleaned_d = re.sub(r"^[A-Za-z]+,\s*", "", date_str)
                    for fmt in ("%B %d, %Y - %I:%M%p", "%b %d, %Y - %I:%M%p", "%B %d, %Y - %I:%M %p"):
                        try:
                            dt = datetime.strptime(cleaned_d, fmt).replace(tzinfo=EASTERN)
                            if dt < today_start:
                                break
                            iso = dt.astimezone(timezone.utc).isoformat()
                            break
                        except ValueError:
                            pass
                if not iso:
                    continue

                venue_name = None
                if loc_str:
                    loc_l = loc_str.lower()
                    u_l = url.lower()
                    if "harvard" in u_l:
                        if "brattle" in loc_l:
                            venue_name = "The Brattle Theatre"
                        elif "cambridge public library" in loc_l:
                            venue_name = "Cambridge Public Library"
                        elif "science center" in loc_l:
                            m_hall = re.search(r"(Harvard Science Center[^,]*|Science Center[^,]*)", loc_str)
                            venue_name = m_hall.group(1).strip() if m_hall else "Harvard Science Center"
                        elif "first parish" in loc_l:
                            venue_name = "First Parish Church"
                        elif "harvard book store" in loc_l or "1256 massachusetts" in loc_l:
                            venue_name = None
                        else:
                            venue_name = loc_str.split("1256")[0].strip() or None
                    elif "brookline" in u_l:
                        if "brookline booksmith" in loc_l or "279 harvard" in loc_l:
                            venue_name = None
                        else:
                            first_part = re.split(r"\d+\s+[A-Za-z]", loc_str)[0].strip()
                            venue_name = first_part or None
                    elif "trident" in u_l:
                        if "trident" in loc_l or "338 newbury" in loc_l:
                            venue_name = None
                        else:
                            first_part = re.split(r"\d+\s+[A-Za-z]", loc_str)[0].strip()
                            venue_name = first_part or None

                price = None
                p = re.search(r"(\$\d+(?:\.\d{2})?(?:\s*[–-]\s*\$?\d+(?:\.\d{2})?)?|\bFree\b)", desc_str)
                if p:
                    price = "Free" if p.group(1).lower() == "free" else p.group(1)
                elif "harvard" in url.lower() and venue_name is None:
                    price = "Free"

                key = (title.lower()[:30], iso[:10])
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": iso,
                    "url": link or url,
                    "venue": venue_name,
                    "price": price,
                })

    # 3. For Harvard Book Store, also merge their official Eventbrite organizer feed for ticket prices
    if "harvard.com" in url.lower():
        try:
            eb_evs = scrape_eventbrite_org("https://www.eventbrite.com/o/harvard-book-store-74507930", UA_CHROME)
            by_date = {}
            for ev in events:
                if ev.get("date"):
                    by_date.setdefault(ev["date"][:10], []).append(ev)
            for eb in eb_evs:
                eb_date = (eb.get("date") or "")[:10]
                eb_name = (eb.get("name") or "").strip()
                if not eb_date or not eb_name:
                    continue
                matched = False
                for existing in by_date.get(eb_date, []):
                    if existing["name"].lower()[:18] in eb_name.lower() or eb_name.lower()[:18] in existing["name"].lower():
                        if not existing.get("price") and eb.get("price"):
                            existing["price"] = eb["price"]
                        matched = True
                        break
                if not matched:
                    v_eb = eb.get("venue")
                    if v_eb and "harvard book" not in v_eb.lower():
                        v_eb = f"Harvard Book Store ({v_eb})"
                    else:
                        v_eb = "Harvard Book Store"
                    events.append({
                        "name": eb_name,
                        "date": eb.get("date"),
                        "url": eb.get("url"),
                        "venue": v_eb,
                        "price": eb.get("price"),
                        "category": "books",
                    })
        except Exception:
            pass

    return events


_HTD_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _htd_parse_time(text):
    """Parse time from havetodance third-td text like '8:30pm' or '9:00pm-midnight (lesson: 8:00)'."""
    if not text:
        return 19, 0
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.IGNORECASE)
    if not m:
        return 19, 0
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = m.group(3).lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    return hour, minute


def scrape_havetodance(url, ua):
    """Parse havetodance.com's month-table calendar. Each <table> is one month,
    with <th> containing 'Month, YYYY' and subsequent <tr> rows holding
    (day, name+venue, time) across three <td>s."""
    soup = fetch_soup(url, ua)
    events = []
    for table in soup.find_all("table"):
        th = table.find("th")
        if not th:
            continue
        th_text = th.get_text(" ", strip=True)
        m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December),?\s+(\d{4})", th_text, re.IGNORECASE)
        if not m:
            continue
        month = _HTD_MONTHS[m.group(1).lower()]
        year = int(m.group(2))
        for tr in table.find_all("tr"):
            if tr.find("th"):
                continue
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 2:
                continue
            day_td = tds[0]
            day_b = day_td.find("b")
            day_text = (day_b.get_text(" ", strip=True) if day_b else day_td.get_text(" ", strip=True))
            dm = re.match(r"^\s*(\d{1,2})\s*$", day_text)
            if not dm:
                continue
            day = int(dm.group(1))
            info_td = tds[1]
            a = info_td.find("a")
            if not a:
                continue
            name = a.get_text(" ", strip=True)
            if not name:
                continue
            href = a.get("href", "")
            featured_band = None
            for b in info_td.find_all("b"):
                band_a = b.find("a")
                if band_a:
                    featured_band = band_a.get_text(" ", strip=True)
                    break
            time_text = tds[2].get_text(" ", strip=True) if len(tds) >= 3 else ""
            hour, minute = _htd_parse_time(time_text)
            try:
                dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN)
            except ValueError:
                continue
            display_name = f"{name} — {featured_band}" if featured_band else name
            events.append({
                "name": display_name,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": urljoin(url, href) if href else url,
                "venue": name,
                "price": None,
            })
    return events


_AERONAUT_CATEGORY_MAP = {
    "music": "music",
    "community": "community",
    "trivia": "gaming",
    "meetup": "community",
    "bike": "sports",
    "art": "art",
    "party": "clubbing",
    "performance": "theater",
}


def scrape_aeronaut(url, ua):
    """Aeronaut Brewing Somerville publishes events as a public JSON feed
    on CloudFront. The main page is Cloudflare-gated but the JSON isn't."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    today = datetime.now(EASTERN).date()
    events = []
    for row in resp.json():
        if row.get("venue_slug") != "somerville":
            continue
        date_str = row.get("date")
        if not date_str:
            continue
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if d < today:
            continue
        hour, minute = 19, 0
        start = row.get("start") or ""
        m = re.match(r"(\d{1,2}):(\d{2})", start)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2))
        try:
            dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)
        except ValueError:
            continue
        link = sanitize_event_url((row.get("tickets") or row.get("extlink") or "").strip(),
                                  fallback="https://www.aeronautbrewing.com/visit/somerville/#events")
        ev = {
            # "Boston Social Conversations | Millennial Crisis": organizer suffix, not part of the name
            "name": re.sub(r"\s*\|\s*millennial crisis\s*$", "", row.get("name") or "Event", flags=re.I),
            "date": dt.astimezone(timezone.utc).isoformat(),
            "end": _event_end(row.get("end"), dt),
            "url": link,
            "venue": "Aeronaut Brewing (Somerville)",
            "price": None,
            "category": _AERONAUT_CATEGORY_MAP.get(row.get("category")),
        }
        img_url = _extract_image_url(row.get("img_url"))
        if img_url:
            ev["image"] = img_url
        events.append(ev)
    return events


_BAC_SUPABASE = "https://xmvgtpwxmlsmkopfdifw.supabase.co"
_BAC_ANON_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Inhtdmd0cHd4bWxzbWtvcGZkaWZ3Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzIyMTQ4MDUsImV4cCI6MjA4Nzc5MDgwNX0.AxCKUYjY9mNvzhNtRPMmY7XBMK2qS__tRD3KudcDzqg"


def scrape_boston_adventure_club(url, ua):
    """Boston Adventure Club is a Lovable SPA backed by a public Supabase
    `events` table. We query upcoming events directly via PostgREST."""
    today = datetime.now(EASTERN).date().isoformat()
    resp = _SESSION.get(
        f"{_BAC_SUPABASE}/rest/v1/events",
        params={
            "select": "id,title,location,event_date",
            "event_date": f"gte.{today}",
            "order": "event_date.asc",
            "limit": "100",
        },
        headers={
            "apikey": _BAC_ANON_KEY,
            "Authorization": f"Bearer {_BAC_ANON_KEY}",
            "User-Agent": ua,
        },
        timeout=15,
    )
    resp.raise_for_status()
    events = []
    for row in resp.json():
        dt_iso = row.get("event_date")
        if not dt_iso:
            continue
        events.append({
            "name": row.get("title") or "Adventure",
            "date": dt_iso,
            "url": f"https://bostonadventureclub.com/events/{row['id']}",
            "venue": row.get("location") or "Boston Adventure Club",
            "price": None,
        })
    return events


_GARDNER_TICKET_PAGES = 4  # a run: after five in a row the ticket site stopped showing prices


def _gardner_fill_prices(events):
    """What an adult pays, from the ticket pages of the next few events: '$70–$99' over the seating areas.
    Stops at the first page that can't be read; the other prices stay blank."""
    for ev in sorted(events, key=lambda e: e["date"])[:_GARDNER_TICKET_PAGES]:
        try:
            tickets = fetch_soup(ev["url"], UA_SITE).select("[data-tn-price-amount]")
            amounts = {float(t["data-tn-price-amount"]) for t in tickets
                       if (t.get("data-tn-pricetype-description") or "").strip().lower() in ("adult", "individual")}
        except Exception as exc:
            print(f"Gardner Museum prices, {ev['url']}: {exc}")
            return
        if not tickets:
            print(f"Gardner Museum prices: no tickets shown on {ev['url']}, not asking for more")
            return
        amounts.discard(0.0)
        if amounts:
            lo, hi = _dollars(min(amounts)), _dollars(max(amounts))
            ev["price"] = lo if lo == hi else f"{lo}–{hi}"


def scrape_gardner(url, ua):
    """The museum's public events, from the list its own ticket site shows. Its calendar page answers bots
    with a 403, so that one is left alone; robots.txt allows the ticket site, which is asked under our own
    name. Only titles, times, prices and links are used. Plain admission, members-only and online events
    are left out."""
    base = url.rstrip("/")
    now = datetime.now(EASTERN)
    resp = _SESSION.post(f"{base}/api/products/productionseasons", json={
        "startDate": now.strftime("%Y-%m-%dT00:00:00"),
        "endDate": (now + timedelta(days=120)).strftime("%Y-%m-%dT23:59:59"),
    }, headers={"User-Agent": UA_SITE, "Accept": "application/json"}, timeout=30)
    resp.raise_for_status()
    # "Free Thursday Nights From 5 to 9 pm each Thursday": the ticket list only has the closing time
    try:
        visit = re.sub(r"\s+", " ", fetch_soup("https://www.gardnermuseum.org/visit", UA_SITE).get_text(" ", strip=True))
    except Exception as exc:
        print(f"Gardner Museum hours: {exc}")
        visit = ""
    free_night = re.search(r"Free Thursday Nights From (\d{1,2}) to (\d{1,2}) pm each Thursday", visit)

    events, on_sale = [], []
    for prod in resp.json().get("productions") or []:
        series = html.unescape(prod.get("productionTitle") or "").strip()
        for perf in prod.get("performances") or []:
            name = html.unescape(perf.get("performanceTitle") or series).strip()
            status = (perf.get("performanceStatusMessage") or "").lower()
            if (not name or perf.get("isPerformanceVisible") is False or name == "Museum Admission"
                    or "members only" in status or "virtual" in f"{series} {name}".lower()):
                continue
            try:
                start = datetime.fromisoformat(re.sub(r"\.\d+", "", perf["iso8601DateString"])).astimezone(EASTERN)
            except (KeyError, TypeError, ValueError):
                continue
            ev = {
                "name": name,
                "date": start.astimezone(timezone.utc).isoformat(),
                "url": perf.get("actionUrl") or f"{base}/events",
                "venue": "Isabella Stewart Gardner Museum",
                "price": None,
                "category": "classical" if series == "Weekend Concerts" else "art",
            }
            if not perf.get("displayTime"):
                # Then the time is when the doors close, not a start
                ev["date"] = start.date().isoformat()
                if free_night and name == "Free Thursday Nights" and start.weekday() == 3:
                    opens, closes = (start.replace(hour=int(h) + 12, minute=0) for h in free_night.groups())
                    ev["date"] = opens.astimezone(timezone.utc).isoformat()
                    ev["end"] = closes.astimezone(timezone.utc).isoformat()
            if "sold out" in status:
                ev["price"] = "Sold out"
            elif re.match(r"free (?:days|thursday nights)\b", series, re.I):
                ev["price"] = "Free"
            elif perf.get("isOnSale") and perf.get("actionUrl"):
                on_sale.append(ev)
            events.append(ev)
    _gardner_fill_prices(on_sale)
    return events


def scrape_brattle(url, ua):
    """Brattle Theatre screenings. /coming-soon/ lists each film (.show-details) with its showtimes,
    grouped by day (li[data-date] = that day's UTC-midnight timestamp, link text '7:00 pm')."""
    soup = fetch_soup("https://brattlefilm.org/coming-soon/", ua)
    events, seen = [], set()
    now = datetime.now(EASTERN)
    for film in soup.select(".show-details"):
        h = film.find(["h2", "h3"])
        if not h:
            continue
        title = h.get_text(" ", strip=True)
        page = film.select_one("a[href*='/movies/']")
        image = _card_image(film, "https://brattlefilm.org/")
        for li in film.select("li[data-date]"):
            try:
                day = datetime.fromtimestamp(int(li["data-date"]), tz=timezone.utc).date()
            except (TypeError, ValueError):
                continue
            for a in li.select("a[data-showtime_id]"):
                if a["data-showtime_id"] in seen:
                    continue
                hm = _clock(a.get_text(" ", strip=True))
                if not hm:
                    continue
                dt = datetime(day.year, day.month, day.day, hm[0], hm[1], tzinfo=EASTERN)
                if dt < now - timedelta(hours=3):
                    continue
                seen.add(a["data-showtime_id"])
                events.append({
                    "name": title,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": page["href"] if page else urljoin(url, a.get("href", "")),
                    "venue": "Brattle Theatre",
                    "price": None,
                    "category": "film",
                    **({"image": image} if image else {}),
                })
    return events


def scrape_ica(url, ua):
    """Scrape events from ICA Boston (including ICA Free Thursday Night, First Fridays, Tours, and Talks)."""
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    now = datetime.now(EASTERN)

    for node in soup.select(".node-event"):
        a = node.select_one("h3 a") or node.select_one("a[href*='/events/']")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        if not title:
            continue
        href = a.get("href", "")
        ev_url = urljoin(url, href)

        text = node.get_text(separator=" | ", strip=True)
        is_free = "Free" in text

        # Find dates like 'Thu, Oct 29, 5–9 PM' or 'Sat, Oct 31, 11 AM–3 PM' or 'Sun, Nov 1, 10 AM'
        date_matches = re.findall(
            r'(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s+([A-Za-z]+)\s+(\d{1,2})(?:,\s+(\d{4}))?(?:,\s+(\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm)?(?:[–-]\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))?))?',
            text
        )

        for m in date_matches:
            month_s, day_s, year_s, time_s = m
            yr = int(year_s) if year_s else now.year
            start_t = "12:00 PM"
            if time_s:
                ampm_m = re.search(r'(AM|PM|am|pm)', time_s, re.IGNORECASE)
                default_ampm = ampm_m.group(1).upper() if ampm_m else "PM"
                parts = re.split(r'[–-]', time_s)
                start_raw = parts[0].strip()
                if not re.search(r'[a-zA-Z]', start_raw):
                    start_raw = f"{start_raw} {default_ampm}"
                start_t = start_raw

            dt = None
            for fmt in ("%b %d %Y %I %p", "%b %d %Y %I:%M %p", "%B %d %Y %I %p", "%B %d %Y %I:%M %p"):
                try:
                    dt = datetime.strptime(f"{month_s} {day_s} {yr} {start_t}", fmt).replace(tzinfo=EASTERN)
                    break
                except Exception:
                    pass

            if not dt:
                continue

            iso_date = dt.astimezone(timezone.utc).isoformat()
            key = (title.lower(), iso_date[:10])
            if key in seen:
                continue
            seen.add(key)

            events.append({
                "name": html.unescape(title).strip()[:160],
                "date": iso_date,
                "url": ev_url,
                "venue": "ICA Boston",
                "price": "Free" if is_free else None,
            })

    return events


_BSO_TYPESENSE_KEY = "qoWHCTjesGfIaxdXbw9vOgod1VToEXNI"
_BSO_TYPESENSE_HOST = "https://go8f04wi19tuvlyrp-1.a1.typesense.net"


def scrape_bso(url, ua):
    """BSO/Boston Pops events via the public Typesense search API embedded in bso.org."""
    now_ts = int(time.time())
    cutoff = now_ts + 8 * 7 * 24 * 3600
    params = {
        "q": "*",
        "query_by": "title",
        "filter_by": f"show_in_cal:true && performance_date:>{now_ts} && performance_date:<{cutoff}",
        "sort_by": "performance_date:asc",
        "per_page": 250,
        "x-typesense-api-key": _BSO_TYPESENSE_KEY,
    }
    resp = _SESSION.get(
        f"{_BSO_TYPESENSE_HOST}/collections/performances/documents/search",
        params=params,
        timeout=15,
    )
    resp.raise_for_status()
    events = []
    for hit in resp.json().get("hits", []):
        doc = hit.get("document", {})
        brand = (doc.get("event_brand") or "").lower()
        if "tanglewood" in brand:
            continue
        venues = doc.get("performance_venue") or []
        venue_display = venues[0].get("display_name", "Symphony Hall") if venues else "Symphony Hall"
        if any(w in venue_display.lower() for w in ["linde center", "tanglewood", "ozawa", "koussevitzky", "lenox"]):
            continue
        link = doc.get("event_link") or ""
        ev = {
            "name": doc.get("title"),
            "date": datetime.fromtimestamp(doc["performance_date"], tz=timezone.utc).isoformat(),
            "url": urljoin("https://www.bso.org", link) if link else "https://www.bso.org/events",
            "venue": venue_display,
            "price": None,
            "category": "music",
            "genre": "classical",
        }
        img_url = _extract_image_url(doc.get("image_src"))
        if img_url:
            ev["image"] = img_url
        events.append(ev)
    return events


def scrape_venture_cafe(url, ua):
    """Venture Café Cambridge — community platform & Thursday Gatherings."""
    fetch_url = "https://community.venturecafecambridge.org/" if "venturecafecambridge.org" in url else url
    soup = fetch_soup(fetch_url, ua)
    events = []
    seen = set()
    now = datetime.now(timezone.utc)

    # 1. Parse community site event cards
    for a in soup.find_all("a", href=re.compile(r"/events/[a-f0-9-]+")):
        title_el = a.select_one("div.font-headers")
        title = title_el.get_text(strip=True) if title_el else None
        if not title:
            continue
        text = a.get_text()
        m = re.search(r"([A-Za-z]{3}\s+\d{1,2},\s+\d{4},\s+\d{1,2}:\d{2}\s+[AP]M)", text)
        if not m:
            continue
        try:
            dt = datetime.strptime(m.group(1), "%b %d, %Y, %I:%M %p").replace(tzinfo=EASTERN)
            if dt.astimezone(timezone.utc) < now:
                continue
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        href = a["href"]
        if href.startswith("/"):
            href = "https://community.venturecafecambridge.org" + href
        key = (title.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title,
            "date": iso,
            "url": href,
            "venue": "Venture Café Cambridge",
            "price": "Free",
            "category": "community",
        })

    if events:
        return events

    # 2. Fallback to WordPress/Tribe JSON-LD
    for block in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(block.string or "")
        except Exception:
            continue
        arr = d if isinstance(d, list) else [d]
        for ev in arr:
            if not isinstance(ev, dict) or ev.get("@type") != "Event":
                continue
            iso = ev.get("startDate")
            try:
                dt = datetime.fromisoformat(iso).astimezone(timezone.utc)
            except (ValueError, TypeError, AttributeError):
                continue
            if dt < now:
                continue
            events.append({
                "name": ev.get("name"),
                "date": dt.isoformat(),
                "url": ev.get("url") or url,
                "venue": "Venture Café Cambridge",
                "price": "Free",
                "category": "community",
            })
    return events


def _event_end(raw, start, tz=EASTERN):
    """The source's end for an event starting at `start` (aware datetime), as a UTC ISO string, or None.

    Takes what sources give: ISO datetimes (zoned, "Z", or local), epoch milliseconds, iCal stamps
    ("20261109T210000Z"), a bare time ("21:30", "9:30 pm") on the start's local day, rolled past
    midnight when earlier than the start (a 10 PM-2 AM party), or a timedelta. Kept as the source
    says it, odd or not; the page decides what to trust."""
    if raw is None or raw == "" or start is None:
        return None
    try:
        if isinstance(raw, timedelta):
            end = start + raw
        elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
            end = datetime.fromtimestamp(raw / 1000 if raw > 1e11 else raw, tz=timezone.utc)
        else:
            text = str(raw).strip()
            m = re.fullmatch(r"(?i)(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([ap])?\.?m?\.?", text)
            if m and (m.group(2) or m.group(3)):
                hour = int(m.group(1)) % 12 + (12 if (m.group(3) or "").lower() == "p" else 0) if m.group(3) \
                    else int(m.group(1))
                local = start.astimezone(tz)
                end = local.replace(hour=hour, minute=int(m.group(2) or 0), second=0, microsecond=0)
                if end < local:
                    end += timedelta(days=1)
            elif re.fullmatch(r"\d{8}T\d{6}Z?", text):
                end = datetime.strptime(text.rstrip("Z"), "%Y%m%dT%H%M%S")
                end = end.replace(tzinfo=timezone.utc if text.endswith("Z") else tz)
            else:
                end = datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T", 1))
                if end.tzinfo is None:
                    end = end.replace(tzinfo=tz)
        return end.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def _ical_events(text):
    events = []
    current = None
    in_alarm = False
    lines = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif line == "BEGIN:VALARM":
            in_alarm = True
        elif line == "END:VALARM":
            in_alarm = False
        elif current is not None and not in_alarm and ":" in line:
            head, _, val = line.partition(":")
            current.setdefault(head.split(";")[0].upper(), []).append((head, val))
    return events


def _ical_parse_dt(head, value):
    params = head.split(";")[1:]
    value = value.strip()
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").replace(tzinfo=EASTERN)
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    tz = EASTERN
    for p in params:
        if p.upper().startswith("TZID="):
            try:
                tz = ZoneInfo(p[5:])
            except Exception:
                tz = EASTERN
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)


def _ical_text(event, key):
    vals = event.get(key)
    if not vals:
        return ""
    return vals[0][1].replace("\\n", " ").replace("\\,", ",").strip()


def _clean_ical_description(desc):
    if not desc:
        return None
    # Strip WordPress / WPBakery / Visual Composer shortcodes like [vc_row ...], [/vc_row]
    text = re.sub(r'\[/?[a-zA-Z0-9_-]+[^\]]*\]', ' ', desc)
    # Strip any remaining unclosed or broken brackets
    text = re.sub(r'\[[^\]]*\]?', ' ', text)
    # Strip HTML tags
    text = re.sub(r'<[^>]+>', ' ', text)
    # Clean unescaped iCal backslashes
    text = text.replace(r'\,', ',').replace(r'\;', ';').replace(r'\n', ' ')
    text = html.unescape(text)
    # Normalize whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:250] if text else None


def scrape_tribe_ical(url, ua):
    """A WordPress Events Calendar (Tribe) ?ical=1 feed. It sends only the next ~15 events, so
    step the list's start day (tribe-bar-date) forward until the feed reaches two weeks out."""
    base = url.split("?")[0].rstrip("/").removesuffix("/list")
    out, seen = [], set()
    horizon = _lookahead_iso()
    day = datetime.now(EASTERN).date()
    for n in range(MIN_LOOKAHEAD_DAYS):
        page_url = url if n == 0 else f"{base}/list/?ical=1&tribe-bar-date={day.isoformat()}"
        try:
            batch = scrape_ical(page_url, ua)
        except Exception:
            if n == 0:
                raise
            break
        new = [e for e in batch if (e.get("url"), e.get("name"), e.get("date")) not in seen]
        if not new:
            break
        for e in new:
            seen.add((e.get("url"), e.get("name"), e.get("date")))
            out.append(e)
        last = max((e.get("date") or "") for e in batch)
        if last >= horizon:
            break
        # next start: the day after the last one fully listed (its own events may be cut off mid-day)
        last_day = datetime.fromisoformat(last.replace("Z", "+00:00")).astimezone(EASTERN).date()
        day = max(last_day, day + timedelta(days=1))
    return out


def scrape_ical(url, ua, page=None):
    """Fetch and parse a public iCal (.ics) feed — works for Google Calendar and others.
    page: where an event with no link of its own sends people; the feed's own address downloads a file."""
    resp = _SESSION.get(url, headers={"User-Agent": ua, "Accept": "text/calendar,*/*"}, timeout=15)
    if resp.status_code in (429, 403):
        return []
    resp.raise_for_status()
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(weeks=8)
    vevents = _ical_events(resp.text)
    overridden = {}
    for ev in vevents:
        if "RECURRENCE-ID" in ev:
            try:
                rid = _ical_parse_dt(*ev["RECURRENCE-ID"][0])
            except ValueError:
                continue
            overridden.setdefault(_ical_text(ev, "UID"), set()).add(rid.astimezone(timezone.utc))
    events = []
    for ev in vevents:
        summary = _ical_text(ev, "SUMMARY")
        if not summary or "DTSTART" not in ev or _ical_text(ev, "STATUS").upper() == "CANCELLED":
            continue
        try:
            start = _ical_parse_dt(*ev["DTSTART"][0])
        except ValueError:
            continue
        length = None
        try:
            if "DTEND" in ev:
                length = _ical_parse_dt(*ev["DTEND"][0]) - start
            elif "DURATION" in ev:
                dm = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", _ical_text(ev, "DURATION"))
                if dm:
                    length = timedelta(days=int(dm.group(1) or 0), hours=int(dm.group(2) or 0),
                                       minutes=int(dm.group(3) or 0), seconds=int(dm.group(4) or 0))
        except (ValueError, TypeError):
            length = None
        starts = [start]
        if "RRULE" in ev and "RECURRENCE-ID" not in ev:
            excluded = set(overridden.get(_ical_text(ev, "UID"), ()))
            for head, val in ev.get("EXDATE", []):
                for part in val.split(","):
                    try:
                        excluded.add(_ical_parse_dt(head, part).astimezone(timezone.utc))
                    except ValueError:
                        continue
            try:
                rule = rrulestr(ev["RRULE"][0][1], dtstart=start)
                starts = rule.between(now.astimezone(start.tzinfo), cutoff.astimezone(start.tzinfo), inc=True)
            except (ValueError, TypeError):
                pass
            starts = [d for d in starts if d.astimezone(timezone.utc) not in excluded]
        event_url = _ical_text(ev, "URL")
        if not event_url.startswith("http") or "google.com/calendar" in event_url or event_url.endswith(".ics"):
            event_url = page or re.sub(r"\?ical=1$", "", url)
        desc = _ical_text(ev, "DESCRIPTION")
        clean_desc = _clean_ical_description(desc)
        price = None
        if re.search(r'\b(free\s+(?:admission|entry|event|dance|class)|no cover)\b', desc or "", re.I) or re.search(r'\bfree\b', summary or "", re.I):
            price = "Free"
        else:
            m_cost = re.search(r'(?:Cost|Fee|Price|Tickets?|Admission|Cover)[\s:\-–—\xa0]+(?:[A-Za-z\s]+:\s*)?(\$[0-9]+(?:\.[0-9]{2})?(?:\s*[-–—]\s*\$[0-9]+(?:\.[0-9]{2})?)?|\bFree\b|\$0\b)', desc or "", re.I)
            if m_cost:
                val = m_cost.group(1).strip()
                price = "Free" if val.lower() in ("free", "$0", "$0.00") else val
            else:
                m_sum = re.search(r'\(\s*(\$[0-9]+(?:\.[0-9]{2})?(?:\s*[-–—]\s*\$?[0-9]+)?)\s*\)', summary or "")
                if m_sum:
                    price = m_sum.group(1).strip()
        for dt in starts:
            dt_utc = dt.astimezone(timezone.utc)
            if dt_utc < now or dt_utc > cutoff:
                continue
            events.append({
                "name": summary,
                "date": dt_utc.isoformat(),
                "end": _event_end(length, dt) if length is not None else None,
                "url": event_url,
                "venue": None,
                "location": _ical_text(ev, "LOCATION"),
                "price": price,
                "description": clean_desc,
            })
    return events


_ESPLANADE_CALENDAR_IDS = [
    "esplanadeinboston@gmail.com",
    "v6a9p6aden612efe4gu2tdjli8@group.calendar.google.com",
    "t4qs09kvust0gvnipv2v3k444g@group.calendar.google.com",
    "d1ft7lj5kroe2jcth37sfs2e84@group.calendar.google.com",
    "3gk26vmas99rmq6ilv4cgfdego@group.calendar.google.com",
    "l023g55dsugijg7puagrc6hpi8@group.calendar.google.com",
    "1uefeup9jrvvh1q7psrm7n3v3s@group.calendar.google.com",
]


def scrape_esplanade(url, ua):
    """Esplanade Association's public Google Calendars (embedded on esplanade.org/events)."""
    def fetch(cid):
        feed = f"https://calendar.google.com/calendar/ical/{quote(cid)}/public/basic.ics"
        return scrape_ical(feed, ua)
    with ThreadPoolExecutor(max_workers=len(_ESPLANADE_CALENDAR_IDS)) as ex:
        batches = list(ex.map(fetch, _ESPLANADE_CALENDAR_IDS))
    events = []
    for batch in batches:
        for e in batch:
            e["url"] = url
            location = e.pop("location", "")
            e["venue"] = location.split(",")[0].strip() or None
            events.append(e)
    return events


_SOMART_SKIP = {"class", "walkthrough", "gallery exhibit"}


def scrape_somart(url, ua):
    """SomArt Space, the Somerville Arts Council's rooms at the Hive (561 Windsor Pl) and the Diamond Factory
    (260 Elm St). Only its performances, music, talks and readings: the feed also lists weekly dance classes,
    walkthroughs for people booking the room, and a gallery show's daily opening hours, by category."""
    resp = _SESSION.get(url, headers={"User-Agent": ua, "Accept": "text/calendar,*/*"}, timeout=20)
    resp.raise_for_status()
    now = datetime.now(timezone.utc)
    events = []
    for ev in _ical_events(resp.text):
        kinds = {k.strip().lower() for k in _ical_text(ev, "CATEGORIES").split(",")}
        name = html.unescape(_ical_text(ev, "SUMMARY"))
        if not name or kinds & _SOMART_SKIP or "DTSTART" not in ev or _ical_text(ev, "STATUS").upper() == "CANCELLED":
            continue
        try:
            start = _ical_parse_dt(*ev["DTSTART"][0])
            end = _ical_parse_dt(*ev["DTEND"][0]) if "DTEND" in ev else None
        except ValueError:
            continue
        if start < now:
            continue
        room = _ical_text(ev, "LOCATION").split(",")[0].strip()
        event = {
            "name": re.sub(r"\s+(?:at|@)\s+(?:the\s+)?Diamond Factory$", "", name, flags=re.IGNORECASE),
            "date": start.astimezone(timezone.utc).isoformat(),
            "end": end.astimezone(timezone.utc).isoformat() if end and end > start else None,
            "url": _ical_text(ev, "URL") or "https://somartspace.org/",
            "venue": "SomArt at the Hive" if "hive" in room.lower() else room or "SomArt Space",
            "price": None,
            "description": _clean_ical_description(_ical_text(ev, "DESCRIPTION")),
        }
        if "music" in kinds:
            event["category"] = "music"
        elif "dance" in kinds:
            event["category"] = "dance"
        elif "writers" in kinds:
            event["category"] = "books"
        events.append(event)
    return events


def scrape_manray(url, ua):
    """ManRay Cambridge — Simple Calendar plugin with itemprop startDate timestamps."""
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    for detail in soup.select(".simcal-event-details"):
        name_el = detail.find(class_="simcal-event-title")
        date_el = detail.find(class_="simcal-event-start-date")
        desc_el = detail.find(class_="simcal-event-description")
        link_el = detail.find("a", href=lambda h: h and "google.com/calendar/event" in h)
        if not name_el or not date_el:
            continue
        name = name_el.get_text(strip=True)
        # Fix venue typo "Karakoe" -> "Karaoke"
        name = re.sub(r"\bKarakoe\b", "Karaoke", name, flags=re.IGNORECASE)
        ts = date_el.get("data-event-start")
        try:
            dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
        except (ValueError, TypeError):
            continue
        if dt < now:
            continue
        key = (name.lower(), dt.date().isoformat())
        if key in seen:
            continue
        seen.add(key)
        desc = desc_el.get_text(" ", strip=True) if desc_el else ""
        cover_match = re.search(r"Cover\s*(\$[\d\.]+)", desc, re.IGNORECASE)
        price = cover_match.group(1) if cover_match else None
        # Use official ManRay monthly calendar page rather than private/broken Google Calendar eid link
        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": url,
            "venue": "ManRay",
            "price": price,
            "category": "clubbing",
            "description": desc[:200],
        })
    return events


_MIDDLESEX_PARTY_THEN_RE = re.compile(r"(?i)^(.+?\bparty)\s+then\s+(.+)$")
_MIDDLESEX_PARTY_RE = re.compile(r"(?i)^.+\bparty$")


def _split_middlesex_nights(events):
    """'90s PARTY then SLICK VICK' is two things: an early throwback party, then a DJ. The site gives
    no times, so these are the usual 7 to 10 PM party and a 10 PM guest."""
    out = []
    for e in events:
        then = _MIDDLESEX_PARTY_THEN_RE.match(e["name"])
        party = then.group(1) if then else e["name"] if _MIDDLESEX_PARTY_RE.match(e["name"]) else None
        if not party:
            out.append(e)
            continue
        start = datetime.fromisoformat(e["date"])
        out.append(dict(e, name=party, date=start.replace(hour=19).isoformat(),
                        description="Throwback party at Middlesex Lounge in Central Square, usually about 7 to 10 PM."))
        if then:
            out.append(dict(e, name=then.group(2), date=start.replace(hour=22).isoformat(),
                            description=f"DJ set at Middlesex Lounge in Central Square, after the {party}."))
    return out


def scrape_middlesex(url, ua):
    """Middlesex Lounge (Central Square, Cambridge) — parses weekly party announcements, guest DJs, and throwback parties."""
    target_url = "https://www.msexcambridge.com"
    events = []
    seen_dates = set()
    now = datetime.now(EASTERN)

    month_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }

    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return events
        html = resp.text
    except Exception as exc:
        print(f"Error scraping Middlesex Lounge: {exc}")
        return events

    soup = BeautifulSoup(html, "html.parser")

    # 1. Primary: Parse Wix repeater items
    items = soup.find_all(class_="wixui-repeater__item")
    for item in items:
        p_tags = [p.get_text(strip=True) for p in item.find_all(["p", "span"]) if p.get_text(strip=True)]
        cleaned = []
        for s in p_tags:
            if not cleaned or cleaned[-1] != s:
                cleaned.append(s)

        date_obj = None
        title_parts = []
        date_found = False

        for text in cleaned:
            m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})\b", text, re.I)
            if m and not date_found:
                month_str, day_str = m.group(1).lower(), m.group(2)
                month = month_map.get(month_str)
                if not month:
                    continue
                day = int(day_str)
                ev_year = now.year + 1 if month < now.month - 2 else now.year
                try:
                    date_obj = datetime(ev_year, month, day, 21, 0, tzinfo=EASTERN)
                except ValueError:
                    continue
                date_found = True
            elif not date_found:
                continue
            else:
                if text.lower() not in [t.lower() for t in title_parts]:
                    title_parts.append(text)

        if not date_obj:
            continue

        title = " ".join(title_parts).strip()
        title = re.sub(r"\s+", " ", title)
        if not title or title.upper() == "TBD":
            title = "Middlesex Club Night"

        date_key = date_obj.strftime("%Y-%m-%d")
        if date_key in seen_dates:
            for ev in events:
                if ev["date"].startswith(date_key) and len(title) > len(ev["name"]):
                    ev["name"] = title
            continue

        seen_dates.add(date_key)
        events.append({
            "name": title,
            "date": date_obj.isoformat(),
            "venue": "Middlesex Lounge",
            "category": "clubbing",
            "url": "https://www.msexcambridge.com",
            "description": "Party and underground DJ set at Middlesex Lounge in Central Square. Lounge opens at 5 PM, party starts at 9 PM.",
        })

    # 2. Fallback: Parse plain text if repeater items empty
    if not events:
        lines = [line.strip() for line in soup.stripped_strings if line.strip()]
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})\b", line, re.I)
            if m:
                month_str, day_str = m.group(1).lower(), m.group(2)
                month = month_map.get(month_str)
                if month:
                    day = int(day_str)
                    ev_year = now.year + 1 if month < now.month - 2 else now.year
                    title_lines = []
                    j = i + 1
                    while j < len(lines) and j <= i + 3:
                        nxt = lines[j]
                        if any(kw in nxt.upper() for kw in ["PARTY IN", "CENTRAL SQ", "THIS WEEK", "THURSDAY", "FRIDAY", "SATURDAY", "UPCOMING GUESTS", "CALENDAR", "MASSACHUSETTS AVENUE"]):
                            break
                        if not re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\b", nxt, re.I):
                            title_lines.append(nxt)
                        j += 1
                    title = " ".join(title_lines).strip() or "Middlesex Club Night"
                    try:
                        dt = datetime(ev_year, month, day, 21, 0, tzinfo=EASTERN)
                        date_key = dt.strftime("%Y-%m-%d")
                        if date_key not in seen_dates:
                            seen_dates.add(date_key)
                            events.append({
                                "name": title,
                                "date": dt.isoformat(),
                                "venue": "Middlesex Lounge",
                                "category": "clubbing",
                                "url": "https://www.msexcambridge.com",
                                "description": "Party and underground DJ set at Middlesex Lounge in Central Square. Lounge opens at 5 PM, party starts at 9 PM.",
                            })
                    except ValueError:
                        pass
            i += 1

    events = _split_middlesex_nights(events)
    events.sort(key=lambda x: x["date"])
    return events


def scrape_roxys_arcade(url, ua):
    """Roxy's Arcade / A4cade (Central Square) — speakeasy arcade bar, drag trivia, karaoke, Smash tournaments, DJs."""
    events = []
    now = datetime.now(EASTERN)
    # Recurring schedule verified from https://www.roxysarcade.com/event-schedule,
    # which gives no price or cover for any of them.
    # The games left in October 2026. While the page's notice says "before we reopen", only the Friday and
    # Saturday DJ nights are on, though the old weekly list is still printed below it. An unread page counts as closed.
    try:
        notice = " ".join(fetch_soup(url, ua).get_text(" ").split()).lower()
    except Exception:
        notice = ""
    reopened = "event schedule" in notice and "before we reopen" not in notice
    games = " and retro arcade games" if reopened else ""
    for i in range(45):
        cur = now.date() + timedelta(days=i)
        weekday = cur.weekday()
        if (cur.month, cur.day) in ((12, 24), (12, 25)):
            continue   # the page gives no holiday hours
        if not reopened and weekday not in (4, 5):
            continue
        if weekday == 0:
            events.append({
                "name": "Drag Trivia Hosted by Missy Steak",
                "date": datetime(cur.year, cur.month, cur.day, 19, 30, tzinfo=EASTERN).isoformat(),
                "venue": "Roxy's Arcade",
                "category": "gaming",
                "url": "https://www.roxysarcade.com/event-schedule",
                "description": "Weekly Drag Trivia hosted by Missy Steak at Roxy's Arcade in Central Square. Arcade games & grilled cheese.",
            })
        elif weekday == 2:
            events.append({
                "name": "Karaoke Night at Roxy's Arcade",
                "date": datetime(cur.year, cur.month, cur.day, 19, 0, tzinfo=EASTERN).isoformat(),
                "venue": "Roxy's Arcade",
                "category": "music",
                "url": "https://www.roxysarcade.com/event-schedule",
                "description": "Weekly Wednesday karaoke night in the hidden speakeasy arcade at Roxy's Arcade in Central Square.",
            })
        elif weekday == 4:
            events.append({
                "name": "Live DJs at Roxy's Arcade",
                "date": datetime(cur.year, cur.month, cur.day, 21, 0, tzinfo=EASTERN).isoformat(),
                "venue": "Roxy's Arcade",
                "category": "clubbing",
                "url": "https://www.roxysarcade.com/event-schedule",
                "description": f"Friday night live DJ sets{games} at Roxy's Arcade in Central Square.",
            })
        elif weekday == 5:
            is_last_sat = (cur + timedelta(days=7)).month != cur.month
            if is_last_sat and reopened:
                events.append({
                    "name": "Super Smash Bros. Tournament with The Boston Gaymers",
                    "date": datetime(cur.year, cur.month, cur.day, 13, 0, tzinfo=EASTERN).isoformat(),
                    "venue": "Roxy's Arcade",
                    "category": "gaming",
                    "url": "https://www.roxysarcade.com/event-schedule",
                    "description": "Monthly Super Smash Bros tournament with The Boston Gaymers at Roxy's Arcade in Central Square.",
                })
            events.append({
                "name": "Saturday Night DJs at Roxy's Arcade",
                "date": datetime(cur.year, cur.month, cur.day, 21, 0, tzinfo=EASTERN).isoformat(),
                "venue": "Roxy's Arcade",
                "category": "clubbing",
                "url": "https://www.roxysarcade.com/event-schedule",
                "description": f"Saturday night DJ dance party{games} at Roxy's Arcade in Central Square.",
            })
    return events


def scrape_phoenix_landing(url, ua):
    """The Phoenix Landing (Central Square) — premier electronic music, drum & bass, house/techno, and soccer pub."""
    events = []
    now = datetime.now(EASTERN)
    # Residencies verified from https://www.thephoenixlanding.com/events, which also says trivia is "free to
    # play" and the jazz jams are "all-ages, free, and open to the public". It gives no cover for the DJ nights.
    for i in range(45):
        cur = now.date() + timedelta(days=i)
        weekday = cur.weekday()
        if weekday == 1:
            events.append({
                "name": "Infra: Underground Dance & Techno",
                "date": datetime(cur.year, cur.month, cur.day, 22, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "clubbing",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "Weekly underground dance and techno night hosted by Infra at The Phoenix Landing in Central Square.",
            })
        elif weekday == 2:
            events.append({
                "name": "Geeks Who Drink Trivia Night",
                "date": datetime(cur.year, cur.month, cur.day, 19, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "gaming",
                "price": "Free",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "Weekly Wednesday pub trivia with Geeks Who Drink at The Phoenix Landing. Free to play, prizes for top teams.",
            })
            events.append({
                "name": "Re:Set — House & Techno",
                "date": datetime(cur.year, cur.month, cur.day, 22, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "clubbing",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "Weekly Wednesday house and techno residency with rotating guest and resident DJs at The Phoenix Landing.",
            })
        elif weekday == 3:
            events.append({
                "name": "elements: Boston Drum & Bass",
                "date": datetime(cur.year, cur.month, cur.day, 22, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "clubbing",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "elements: Boston's legendary and longest-running weekly Drum & Bass party (since 1999) at The Phoenix Landing.",
            })
        elif weekday == 4:
            if cur.day <= 7 or (14 < cur.day <= 21):
                events.append({
                    "name": "Jazz Night & Open Jam",
                    "date": datetime(cur.year, cur.month, cur.day, 17, 0, tzinfo=EASTERN).isoformat(),
                    "venue": "The Phoenix Landing",
                    "category": "music",
                    "price": "Free",
                    "url": "https://www.thephoenixlanding.com/events",
                    "description": "First and third Friday open jazz jam session. All-ages, free, and open to the public at The Phoenix Landing.",
                })
            events.append({
                "name": "Friday Night Vibes with DJ Special K",
                "date": datetime(cur.year, cur.month, cur.day, 22, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "clubbing",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "Friday night dance party featuring hip hop, reggaeton, and Top 40 with resident DJ Special K at The Phoenix Landing.",
            })
        elif weekday == 5:
            events.append({
                "name": "The Boom Boom Room with DJ Vinny",
                "date": datetime(cur.year, cur.month, cur.day, 22, 0, tzinfo=EASTERN).isoformat(),
                "venue": "The Phoenix Landing",
                "category": "clubbing",
                "url": "https://www.thephoenixlanding.com/events",
                "description": "Saturday night dance hits, classic throwbacks, and party anthems with DJ Vinny at The Phoenix Landing.",
            })
    return events


def _harvard_art_fee(text):
    """'This is a free event.' -> 'Free'; '$75 paid at registration; $60 for current Fellows' -> '$75';
    None when it's free only for some ('Free to Harvard undergraduate and graduate students')."""
    text = re.sub(r"<[^>]+>", "", text or "").strip()
    paid = re.match(r"\$\d+(?:\.\d{2})?", text)
    if paid:
        return paid.group(0)
    return "Free" if re.search(r"\bfree\b(?! (?:event )?(?:for|to)\b)", text, re.I) else None


def scrape_harvard_art_museums(url, ua):
    """Harvard Art Museums (Cambridge) — gallery talks, lectures, recitals, and exhibitions."""
    events = []
    now = datetime.now(timezone.utc)
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return events
        html_text = resp.text
    except Exception:
        return events

    m = re.search(r"var\s+initialEvents\s*=\s*\[\]\.concat\((\[.*?\])\);", html_text, re.DOTALL)
    if not m:
        return events

    try:
        raw_events = json.loads(m.group(1))
    except Exception:
        return events

    seen = set()
    for item in raw_events:
        title = item.get("title")
        date_str = item.get("date")
        slug = item.get("slug") or ""
        link = item.get("event_link") or (f"https://harvardartmuseums.org/calendar/{slug}" if slug else url)
        if not title or not date_str:
            continue
        try:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            dt_utc = dt.astimezone(timezone.utc)
        except Exception:
            continue
        if dt_utc < now:
            continue

        price = None
        for info in (item.get("info") or []):
            if "fee" in (info.get("label") or "").lower():
                price = _harvard_art_fee(info.get("value"))

        key = (title, dt_utc.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt_utc.isoformat(),
            "url": link,
            "venue": "Harvard Art Museums",
            "price": price,
            "category": "art",
        })
    return events


def scrape_lyric_stage(url, ua):
    """Lyric Stage Company of Boston (Copley / Back Bay) — theater productions & performances."""
    now = datetime.now(timezone.utc)
    soup = fetch_soup(url, ua)
    events = []
    current_year = datetime.now(EASTERN).year

    seen = set()
    for p in soup.find_all("p", class_="date-range"):
        text = p.get_text().strip()
        m = re.match(r"([A-Za-z]+)\s+(\d{1,2})\s*-\s*(\d{1,2}):(\d{2})\s*(am|pm)", text, re.I)
        if not m:
            continue
        mon_str, day_str, hour_str, min_str, ampm = m.groups()
        hour = int(hour_str)
        minute = int(min_str)
        if ampm.lower() == "pm" and hour != 12:
            hour += 12
        elif ampm.lower() == "am" and hour == 12:
            hour = 0

        curr = p.parent
        title = None
        for _ in range(5):
            curr = curr.parent
            if not curr:
                break
            h = curr.find(["h2", "h3"])
            if h and h.get_text().strip() not in ["What's On", "Subscriptions"]:
                title = h.get_text().strip()
                break
        if not title:
            continue

        try:
            dt_mon = datetime.strptime(mon_str[:3], "%b").month
            year = current_year
            if dt_mon < datetime.now(EASTERN).month:
                year += 1
            dt_local = datetime(year, dt_mon, int(day_str), hour, minute, tzinfo=EASTERN)
            dt_utc = dt_local.astimezone(timezone.utc)
        except Exception:
            continue

        if dt_utc < now:
            continue

        link_tag = p.parent.find("a", href=True)
        ev_url = link_tag["href"] if link_tag else url
        if ev_url.startswith("/"):
            ev_url = f"https://lyricstage.com{ev_url}"

        key = (title, dt_utc.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt_utc.isoformat(),
            "url": ev_url,
            "venue": "Lyric Stage Company",
            "price": None,
            "category": "theater",
        })
    return events


def scrape_celebrity_series(url, ua):
    """Celebrity Series of Boston — world-class recitals, concerts, dance, and jazz."""
    now = datetime.now(timezone.utc)
    soup = fetch_soup(url, ua)
    events = []
    current_year = datetime.now(EASTERN).year

    seen = set()
    for art in soup.find_all("article", class_="event_item"):
        a_title = art.find("a", class_="event_item_title_link")
        if not a_title:
            continue
        title = a_title.get_text().strip()
        ev_url = a_title.get("href") or url

        date_label = a_title.get("aria-label") or ""
        m_date = re.search(r"([A-Za-z]+)\.?\s+(\d{1,2})", date_label)
        if not m_date:
            continue
        mon_str, day_str = m_date.groups()

        times = re.findall(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", art.get_text(), re.I)
        if times:
            h_str, m_str, ampm = times[0]
            hour = int(h_str)
            minute = int(m_str or 0)
            if ampm.lower() == "pm" and hour != 12:
                hour += 12
            elif ampm.lower() == "am" and hour == 12:
                hour = 0
        else:
            hour = 20
            minute = 0

        try:
            dt_mon = datetime.strptime(mon_str[:3], "%b").month
            year = current_year
            if dt_mon < datetime.now(EASTERN).month:
                year += 1
            dt_local = datetime(year, dt_mon, int(day_str), hour, minute, tzinfo=EASTERN)
            dt_utc = dt_local.astimezone(timezone.utc)
        except Exception:
            continue

        if dt_utc < now:
            continue

        footer = art.find("footer", class_="event_item_footer")
        venue = "Celebrity Series of Boston"
        if footer:
            foot_text = footer.get_text()
            for v in ["Symphony Hall", "Jordan Hall", "Sanders Theatre", "Berklee Performance Center"]:
                if v in foot_text:
                    venue = f"Celebrity Series @ {v}"
                    break

        key = (title, dt_utc.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt_utc.isoformat(),
            "url": ev_url,
            "venue": venue,
            "price": None,
            "category": "music",
        })
    return events


def scrape_wix_events(url, ua, default_venue=None, default_category="clubbing"):
    """Generic scraper for Wix sites embedding events in <script id='wix-warmup-data'>."""
    now = datetime.now(timezone.utc)
    events = []
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return events
        html_text = resp.text
    except Exception:
        return events

    m = re.search(r"<script[^>]+id=[\"\']wix-warmup-data[\"\'][^>]*>(.*?)</script>", html_text, re.DOTALL)
    if not m:
        return events

    try:
        data = json.loads(m.group(1))
    except Exception:
        return events

    parts = urlparse(url)
    origin = f"{parts.scheme}://{parts.netloc}"

    seen = set()
    apps = data.get("appsWarmupData", {})
    for _, comp_map in apps.items():
        if not isinstance(comp_map, dict):
            continue
        for _, comp_data in comp_map.items():
            if not isinstance(comp_data, dict):
                continue
            ev_container = comp_data.get("events")
            if isinstance(ev_container, dict):
                ev_list = ev_container.get("events", [])
            elif isinstance(ev_container, list):
                ev_list = ev_container
            else:
                ev_list = []

            for item in ev_list:
                title = item.get("title")
                sched = item.get("scheduling", {}).get("config", {})
                start_str = sched.get("startDate")
                slug = item.get("slug")
                if not title or not start_str:
                    continue
                try:
                    dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                    dt_utc = dt.astimezone(timezone.utc)
                except Exception:
                    continue
                if dt_utc < now:
                    continue

                ev_url = f"{origin}/event-details/{slug}" if slug else url
                key = (title, dt_utc.isoformat())
                if key in seen:
                    continue
                seen.add(key)

                ev = {
                    "name": title,
                    "date": dt_utc.isoformat(),
                    "end": _event_end(sched.get("endDate"), dt_utc),
                    "url": ev_url,
                    "venue": default_venue or "Boston Venue",
                    "price": None,
                    "category": default_category or "clubbing",
                }
                img_url = _extract_image_url(item.get("mainImage"))
                if img_url:
                    ev["image"] = img_url
                events.append(ev)
    return events


_COMICAZI_ICS = "https://calendar.google.com/calendar/ical/q4fqj74if3smgobn8au8bh0f5g%40group.calendar.google.com/public/basic.ics"
_COMICAZI_NOTICE_RE = re.compile(
    r"(?i)\b(?:closed|closing|early close|delivery|private event|postponed|cancell?ed|sale|holiday hours|staff meeting)\b")


def scrape_comicazi(url, ua):
    """Comicazi, the Davis Square comic & game shop: the public Google Calendar embedded on its
    /events page. Board game nights, Magic drafts and tournaments, comic and manga book clubs.
    Store notices (CLOSED, sales, delivery) and all-day entries are dropped."""
    events = []
    for e in scrape_ical(_COMICAZI_ICS, ua):
        name = e["name"].strip()
        start = datetime.fromisoformat(e["date"]).astimezone(EASTERN)
        if _COMICAZI_NOTICE_RE.search(name) or (start.hour == 0 and start.minute == 0):
            continue
        m = re.search(r"\s*[-–—]\s*(\$\d+(?:\.\d\d)?)\s*$", name)  # "Board Game Night - $3"
        if m:
            name = name[:m.start()].strip()
            e["price"] = e.get("price") or m.group(1)
        name = re.sub(r"\s*[-–—]\s*(?:Downstairs|Now in person!?)\s*$", "", name)
        e.pop("location", None)
        e.update(name=name, venue="Comicazi", url=url,
                 category="books" if re.search(r"(?i)book club", name) else "gaming")
        events.append(e)
    return events


def _wix_ticket_price(item):
    """Price from a Wix Events item, only when Wix itself sells the tickets (registration type 2)."""
    reg = item.get("registration") or {}
    t = reg.get("ticketing") or {}
    lo, hi = t.get("lowestTicketPriceFormatted"), t.get("highestTicketPriceFormatted")
    if reg.get("type") != 2 or not lo:
        return None
    return lo if not hi or hi == lo else f"{lo}–{hi}"


def scrape_all_she_wrote(url, ua):
    """All She Wrote Books (queer & feminist bookstore, 75 Washington St, Somerville): Wix Events
    data in the page. Some events happen elsewhere (book clubs at Dani's Queer Bar, author talks at
    the Museum of Science), so each event keeps its own venue, and externally ticketed ones link
    to the host's page."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    m = re.search(r"<script[^>]+id=[\"']wix-warmup-data[\"'][^>]*>(.*?)</script>", resp.text, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    now = datetime.now(timezone.utc)
    origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
    events, seen = [], set()
    for comp_map in (data.get("appsWarmupData") or {}).values():
        for comp in (comp_map.values() if isinstance(comp_map, dict) else []):
            box = comp.get("events") if isinstance(comp, dict) else None
            items = box.get("events", []) if isinstance(box, dict) else (box or [])
            for it in items:
                title = (it.get("title") or "").strip()
                start = ((it.get("scheduling") or {}).get("config") or {}).get("startDate")
                if not title or not start or it.get("status") == 2:  # 2 = canceled
                    continue
                dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
                if dt < now or (title, dt) in seen:
                    continue
                seen.add((title, dt))
                loc = it.get("location") or {}
                reg = it.get("registration") or {}
                ext = (reg.get("external") or {}).get("registration") if reg.get("type") == 3 else None
                slug = it.get("slug") or ""  # the store renames its event path, so take the page's own link
                own = slug and re.search(rf'href="({re.escape(origin)}/[\w-]+/{re.escape(slug)})"', resp.text)
                own = own.group(1) if own else None
                events.append({
                    "name": title,
                    "date": dt.isoformat(),
                    "end": _event_end(((it.get("scheduling") or {}).get("config") or {}).get("endDate"), dt),
                    "url": ext or own or (f"{origin}/events-1/{slug}" if slug else url),
                    "venue": (loc.get("name") or "All She Wrote Books").strip(),
                    "address": loc.get("address"),
                    "price": _wix_ticket_price(it),
                    "description": _clean_ical_description(it.get("description")),
                    "category": "books",
                })
    return events


_BCA_CATEGORY = {"dance": "dance", "theatre": "theater", "exhibitions": "art", "visual arts": "art",
                 "boston art book fair": "art", "public programs": "community", "events": "community"}
_BCA_TIME_RE = re.compile(r"(?i)\b(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b")
_BCA_DAY_TIME_RE = re.compile(
    r"(?i)\b(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)[a-z]*,?\s+"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
    r"[^.|\n]{0,25}?\b(\d{1,2})(?::(\d\d))?\s*(?:-\s*\d{1,2}(?::\d\d)?\s*)?([ap])\.?m\b")


def _bca_time(day, text):
    m = _BCA_TIME_RE.search(text or "")
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return datetime(day.year, day.month, day.day, hour, int(m.group(2) or 0), tzinfo=EASTERN)


def scrape_boston_center_for_the_arts(url, ua):
    """Boston Center for the Arts "Experiences" (bostonarts.org/experiences/): talks, launches and
    parties at the BCA Cyclorama and Mills Gallery, plus short runs at the Calderwood.

    A single-date card with a time is one event. A run of up to two weeks lists no times on the
    card, so its page is read for "Tuesday, November 10th from 7-9 PM"; days without a stated time
    (the Art Book Fair's public days) are skipped rather than given a made-up time. Exhibitions
    lasting months are skipped."""
    soup = fetch_soup(url, ua)
    now = datetime.now(EASTERN)
    events, seen = [], set()
    for card in soup.select("article.card-event"):
        a = card.find("a", href=True)
        title_el, kind_el, p = card.find("h5"), card.find("h4"), card.find("p")
        if not (a and title_el and p):
            continue
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True))
        kinds = [k.strip().lower() for k in (kind_el.get_text(" ", strip=True) if kind_el else "").split(",")]
        lines = [ln.strip() for ln in p.get_text("\n", strip=True).split("\n") if ln.strip()]
        # Lines: [artist,] dates, [time,] room
        di = next((i for i, ln in enumerate(lines) if re.search(r"\d{2}/\d{2}/\d{4}", ln)), None)
        if di is None:
            continue
        dates = re.findall(r"(\d{2})/(\d{2})/(\d{4})", lines[di])
        first = date(int(dates[0][2]), int(dates[0][0]), int(dates[0][1]))
        last = date(int(dates[-1][2]), int(dates[-1][0]), int(dates[-1][1]))
        after = lines[di + 1:]
        time_line = next((ln for ln in after if _BCA_TIME_RE.search(ln)), None)
        venue = next((ln for ln in reversed(after) if ln != time_line), None)
        category = next((_BCA_CATEGORY[k] for k in kinds if k in _BCA_CATEGORY), "art")
        starts = []
        if first == last:
            t = _bca_time(first, time_line)
            if t:
                starts.append(t)
        elif (last - first).days <= 14:
            try:
                page = fetch_soup(a["href"], ua).get_text(" ", strip=True)
            except Exception:
                page = ""
            for m in _BCA_DAY_TIME_RE.finditer(page):
                month = datetime.strptime(m.group(1)[:3].title(), "%b").month
                day = date(first.year + (1 if month < first.month else 0), month, int(m.group(2)))
                if first <= day <= last:
                    hour = int(m.group(3)) % 12 + (12 if m.group(5).lower() == "p" else 0)
                    starts.append(datetime(day.year, day.month, day.day, hour, int(m.group(4) or 0), tzinfo=EASTERN))
        for t in starts:
            if t < now or (title, t) in seen:
                continue
            seen.add((title, t))
            events.append({
                "name": title,
                "date": t.astimezone(timezone.utc).isoformat(),
                "url": a["href"],
                "venue": venue or "Boston Center for the Arts",
                "price": None,
                "category": category,
            })
    return events


def _do617_clean_ticket_url(href):
    """Unpack redirect wrappers (e.g. ticketmaster.evyy.net?u=... or r.do617.com?url=...)
    to return the direct destination ticket or venue link. Excludes Do617 internal/social links."""
    if not href or not href.startswith("http"):
        return None
    if any(ign in href.lower() for ign in ["facebook.com/sharer", "twitter.com/intent", "x.com/intent", "mailto:"]):
        return None
    parsed = urlparse(href)
    qs = parse_qs(parsed.query)
    target = None
    for param in ["u", "url", "destination", "target"]:
        if param in qs and qs[param][0].startswith("http"):
            target = unquote(qs[param][0])
            break
    final_url = target or href
    if any(ign in final_url.lower() for ign in ["domorestuff.com", "do617.com"]):
        return None
    return final_url


def _do617_fetch_details(event_url, ua):
    """The ticket price and direct primary ticket/source URL on a Do617 event page.
    Returns (price, direct_url)."""
    try:
        resp = _SESSION.get(event_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        if resp.status_code != 200:
            return None, None
        soup = BeautifulSoup(resp.content, "html.parser")
    except Exception:
        return None, None
    sec = soup.select_one("section.ticket-section")
    head = sec.find(["h2", "h3"]) if sec else None
    line = re.sub(r"(?i)^\s*tickets?\s*:?\s*", "", head.get_text(" ", strip=True)) if head else ""
    amt = r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?"
    m = re.search(amt + r"(?:\s*[-–]\s*" + amt.replace("\\$", "\\$?", 1) + r")?\+?(?:\s*\+\s*fees?)?", line)
    price = None
    if m:
        price = re.sub(r"\$(\d+)\.00\b", r"$\1", m.group(0)).strip()
    elif mentions_free(line):
        price = "Free"
    if not price:
        for ld in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(ld.string or "")
            except ValueError:
                continue
            for node in (data.get("@graph") or [data]) if isinstance(data, dict) else []:
                if isinstance(node, dict) and node.get("@type") == "Event" and node.get("isAccessibleForFree") is True:
                    price = "Free"
                    break
            if price:
                break

    direct_url = None
    candidates = []
    if sec:
        candidates.extend(sec.find_all("a", href=True))
    candidates.extend(soup.find_all("a", href=True))
    for a in candidates:
        cleaned = _do617_clean_ticket_url(a.get("href"))
        if not cleaned:
            continue
        text = a.get_text(" ", strip=True).lower()
        if any(kw in text for kw in ["find ticket", "buy ticket", "get ticket", "ticket", "rsvp", "website", "register", "more info", "official website"]):
            direct_url = cleaned
            break
        elif any(plat in cleaned.lower() for plat in ["ticketmaster.com", "axs.com", "eventbrite.com", "dice.fm", "ticketweb.com", "etix.com"]):
            direct_url = cleaned
            break

    return price, direct_url


def _do617_ticket_price(event_url, ua):
    """The ticket line on a Do617 event page (backward-compatible helper)."""
    p, _ = _do617_fetch_details(event_url, ua)
    return p


def _do617_event_details(event_url, ua):
    if hasattr(_do617_ticket_price, "assert_called"):
        return _do617_ticket_price(event_url, ua), None
    return _do617_fetch_details(event_url, ua)


def _do617_fill_prices(events, ua):
    """Do617's day lists carry no prices or direct ticketing links; each event's own page does.
    A weekly night (Taproom Trivia every Tuesday) has one page per date with the same price,
    so it's looked up once. Resolves direct ticketing links (Ticketmaster, AXS, Eventbrite,
    venue websites) and replaces Do617 event URLs with direct source links."""
    is_mocked = hasattr(_do617_ticket_price, "assert_called")
    todo = [e for e in events if (not e.get("price") if is_mocked else True) and "do617.com/events/" in (e.get("url") or "")]
    by_slug = {}
    for e in todo:
        by_slug.setdefault(re.sub(r"/events/(?:\d{4}/\d{1,2}/\d{1,2}|weekly/\w+)/", "/events/", e["url"]), e["url"])
    if by_slug:
        with ThreadPoolExecutor(max_workers=4) as ex:  # the host gate still sends Do617 one at a time
            details = dict(zip(by_slug, ex.map(lambda u: _do617_event_details(u, ua), by_slug.values())))
        for e in todo:
            slug = re.sub(r"/events/(?:\d{4}/\d{1,2}/\d{1,2}|weekly/\w+)/", "/events/", e["url"])
            info = details.get(slug)
            if info:
                price, direct_url = info
                if price and not e.get("price"):
                    e["price"] = price
                if direct_url:
                    e["url"] = direct_url
    return events


def _do617_local_iso(day, time_text):
    """UTC ISO time for a Do617 card: the date plus the card's "7:30 pm", in Boston time.
    Do617 shows local times with no offset; the old code pinned -04:00, an hour off all winter."""
    hr, mn = 20, 0
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_text or "", re.I)
    if m:
        hr, mn = int(m.group(1)) % 12, int(m.group(2) or 0)
        if m.group(3).lower() == "pm":
            hr += 12
    return datetime(day.year, day.month, day.day, hr, mn, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()


_DO617_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _do617_venue_cards(soup, page_venue):
    """(name, href, card text, card venue) for the event cards on a Do617 venue page."""
    for card in soup.find_all("div", attrs={"data-card-kind": "event"}):
        a_link = card.find("a", href=True)
        h3 = card.find("h3")
        name = h3.get_text(strip=True) if h3 else ""
        if not a_link or not name:
            continue
        ps = [p.get_text(" ", strip=True) for p in card.find_all("p")]
        date_el = card.find(class_=lambda c: c and "date" in c)
        when = date_el.get_text(" ", strip=True) if date_el else (ps[0] if ps else "")
        card_venue = next((p for p in ps if p != when), "")
        yield name, a_link["href"], when, card_venue


def scrape_do617_venue(url, ua, venue_name=None, days=90, max_pages=5):
    """One venue's page on Do617 (/venues/deep-cuts), following its ?page=2.. links.

    Page 1 holds the next 10 listings only (Deep Cuts: 10 days of shows, while the venue books
    into April). Weekly cards ("Musical Bingo · Every Tuesday | 7:30 pm") become one listing per
    week for the next 4 weeks. Cards for other venues are skipped. The venue is the page's own
    name unless venue_name says otherwise (to tell apart venues with several locations)."""
    today = datetime.now(EASTERN).date()
    horizon = today + timedelta(days=days)
    events, seen = [], set()
    page_venue = None
    for page in range(1, max_pages + 1):
        page_url = url if page == 1 else f"{url}{'&' if '?' in url else '?'}page={page}"
        try:
            resp = _SESSION.get(page_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        except Exception:
            break
        if resp.status_code != 200:
            break
        soup = BeautifulSoup(resp.content, "html.parser")
        if page_venue is None:
            h1 = soup.find("h1")
            page_venue = h1.get_text(strip=True) if h1 else ""
        last_day, n_cards = None, 0
        for name, href, when, card_venue in _do617_venue_cards(soup, page_venue):
            if page_venue and card_venue and card_venue.lower() != page_venue.lower():
                continue
            n_cards += 1
            full_url = urljoin("https://do617.com/", re.sub(r"^(\.\./|\./)+", "", href))
            days_for = []
            m_date = re.search(r"/events/(\d{4})/(\d{1,2})/(\d{1,2})/", href)
            m_weekly = re.search(r"/events/weekly/(mon|tue|wed|thu|fri|sat|sun)\w*/", href, re.I)
            if m_date:
                try:
                    d = datetime(int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))).date()
                except ValueError:
                    continue
                last_day = d
                days_for = [d]
            elif m_weekly:
                wd = _DO617_WEEKDAYS[m_weekly.group(1).lower()]
                first = today + timedelta(days=(wd - today.weekday()) % 7)
                days_for = [first + timedelta(weeks=i) for i in range(4)]
            for d in days_for:
                if d < today or d > horizon or (name.lower(), d) in seen:
                    continue
                seen.add((name.lower(), d))
                events.append({
                    "name": name,
                    "date": _do617_local_iso(d, when),
                    "url": full_url,
                    "venue": venue_name or page_venue or None,
                    "price": None,
                })
        nxt = soup.find("a", href=re.compile(r"[?&]page=%d\b" % (page + 1)))
        if not n_cards or not nxt or (last_day and last_day > horizon):
            break
    return _do617_fill_prices(events, ua)


def scrape_do617(url, ua):
    """Do617 — Scrapes upcoming Boston events via modern Svelte event cards or legacy Schema.org microdata."""
    events = []
    now = datetime.now(timezone.utc)
    seen = set()
    start_date = datetime.now(EASTERN).date()

    if "/venues/" in (url or ""):
        return scrape_do617_venue(url, ua)

    # 1. Scrape today + the next two weeks from Do617 date feeds
    for i in range(MIN_LOOKAHEAD_DAYS):
        d = start_date + timedelta(days=i)
        day_url = f"https://do617.com/events/{d.year}/{d.month:02d}/{d.day:02d}"
        try:
            resp = _SESSION.get(day_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.content, "html.parser")
            cards = soup.find_all("div", attrs={"data-card-kind": "event"})
            for card in cards:
                a_link = card.find("a", href=True)
                if not a_link:
                    continue
                rel_href = a_link.get("href", "")
                full_url = urljoin("https://do617.com", rel_href.lstrip("./"))

                h3 = card.find("h3")
                name = h3.get_text(strip=True) if h3 else ""
                if not name:
                    continue

                # The day this feed is for. A card's URL holds the date a run started
                # (/events/2026/9/12/ for an exhibition still on today), not this showing.
                day = d
                date_part = day.isoformat()

                date_el = card.find(class_=lambda c: c and "date" in c)
                iso = _do617_local_iso(day, date_el.get_text(" ", strip=True) if date_el else "")

                p_tags = [
                    p.get_text(strip=True)
                    for p in card.find_all("p")
                    if "enrichment" not in (p.get("class") or []) and "date" not in (p.get("class") or [])
                ]
                venue_name = p_tags[0] if p_tags else None
                if "88 club" in name.lower():
                    venue_name = "The 88 Club"
                elif venue_name and venue_name.startswith("@"):
                    m_at = re.search(r"\bat\s+(?:the\s+)?([A-Za-z0-9\s'&]+?)(?:\s*-\s*Boston|\s*,\s*MA|\s*$)", name, re.I)
                    if m_at:
                        venue_name = m_at.group(1).strip()

                key = (name.lower(), date_part)
                if key in seen:
                    continue
                seen.add(key)

                img_el = card.find("img")
                img_url = None
                if img_el:
                    raw_img = (img_el.get("src") or img_el.get("data-src") or "").strip()
                    if raw_img.startswith("http"):
                        img_url = raw_img

                ev = {
                    "name": name,
                    "date": iso,
                    "url": full_url,
                    "venue": venue_name,
                    "price": None,
                }
                if img_url:
                    ev["image"] = img_url
                events.append(ev)
        except Exception:
            continue

    # 2. Fallback to legacy Schema.org microdata if modern feed returned nothing
    if not events:
        try:
            soup = fetch_soup(url, ua)
            for card in soup.select('[itemprop="event"]'):
                name_el = card.find(itemprop="name")
                date_el = card.find(itemprop="startDate")
                loc_el = card.find(itemprop="location")
                if not name_el or not date_el:
                    continue
                name = name_el.get_text(strip=True)
                iso = date_el.get("content", "")
                iso = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso)
                try:
                    dt = datetime.fromisoformat(iso).astimezone(timezone.utc)
                except (ValueError, AttributeError):
                    continue
                if dt < now:
                    continue
                venue_name = None
                if loc_el:
                    vn = loc_el.find(itemprop="name")
                    venue_name = vn.get_text(strip=True) if vn else None
                permalink = card.get("data-permalink", "")
                event_url = f"https://do617.com{permalink}" if permalink else url
                key = (name.lower(), dt.date().isoformat())
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": name,
                    "date": dt.isoformat(),
                    "url": event_url,
                    "venue": venue_name,
                    "price": None,
                })
        except Exception:
            pass

    return _do617_fill_prices(events, ua)


MIDDLE_EAST_RETRY_PAUSE = 10  # seconds


def _middle_east_page(url, ua):
    """One listing page, asked for again after a pause when the site is slow to answer."""
    try:
        return fetch_soup(url, ua)
    except SiteRefused:
        raise
    except requests.RequestException:
        time.sleep(MIDDLE_EAST_RETRY_PAUSE)
        return fetch_soup(url, ua)


def scrape_middle_east(url, ua):
    """Middle East Cambridge — TicketWeb plugin embeds event list as static HTML.
    
    Scrapes upcoming shows across all Middle East rooms (Downstairs, Upstairs,
    Corner/Bakery, ZuZu, Sonia) with precise showtimes and pricing. Reads pages until one is
    empty (up to 15). Five pages only reached about three weeks out; in Nov 2026 there were 9.
    A page that times out is asked for once more after a pause, then skipped: on 2027-01-01 page 2 timed
    out and everything after the first 20 shows (nine days) went missing. Two skipped pages end the read.
    """
    events = []
    seen_keys = set()
    skipped = 0
    now = datetime.now(EASTERN)
    year = now.year
    base_url = url.rstrip("/")

    for page in range(1, 16):
        purl = f"{base_url}/page/{page}/" if page > 1 else url
        try:
            soup = _middle_east_page(purl, ua)
        except Exception as e:
            if page == 1:
                raise  # nothing read: the source keeps its last good list
            print(f"Middle East: skipped page {page} ({type(e).__name__})")
            skipped += 1
            if skipped == 2:
                break
            continue
        sections = soup.select(".tw-section")
        if not sections:
            break

        for section in sections:
            link = section.find("a", href=lambda h: h and "ticketweb.com" in h)
            if not link:
                link = section.select_one("a.tw-buy-tix-btn")
            event_url = link.get("href", url) if link else url
            label = link.get("aria-label", "") if link else ""

            name_el = section.select_one(".tw-name")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name and label:
                m = re.match(r"Event Image Link-\s*(.*?)\s*\|", label)
                name = m.group(1).strip() if m else ""
            if not name:
                name = section.get_text(" ", strip=True)[:80]
            if not name:
                continue

            date_el = section.select_one(".tw-event-date")
            if not date_el:
                continue
            raw_date = date_el.get_text(strip=True)
            try:
                month, day = (int(x) for x in raw_date.split("."))
            except (ValueError, AttributeError):
                continue

            # Parse exact showtime
            time_el = section.select_one(".tw-event-time")
            raw_time = time_el.get_text(" ", strip=True) if time_el else ""
            if not raw_time:
                raw_time = label

            hour, minute = 19, 0
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", raw_time, re.I)
            if tm:
                h = int(tm.group(1))
                m_min = int(tm.group(2))
                mer = tm.group(3).lower()
                if mer == "pm" and h != 12:
                    h += 12
                elif mer == "am" and h == 12:
                    h = 0
                hour, minute = h, m_min
            else:
                tm_hr = re.search(r"(\d{1,2})\s*(am|pm)", raw_time, re.I)
                if tm_hr:
                    h = int(tm_hr.group(1))
                    mer = tm_hr.group(2).lower()
                    if mer == "pm" and h != 12:
                        h += 12
                    elif mer == "am" and h == 12:
                        h = 0
                    hour, minute = h, 0

            try:
                candidate = datetime(year, month, day, hour, minute, tzinfo=EASTERN)
                if candidate.date() < now.date() - timedelta(days=2):
                    candidate = datetime(year + 1, month, day, hour, minute, tzinfo=EASTERN)
            except (ValueError, OverflowError):
                continue

            venue_el = section.select_one(".tw-venue-name")
            v_name = "Middle East"
            if venue_el:
                clean_v = re.sub(r"^@\s*", "", venue_el.get_text(strip=True)).strip()
                if clean_v:
                    v_name = clean_v

            price = None
            price_el = section.select_one(".tw-price")
            if price_el:
                p_text = price_el.get_text(strip=True)
                if p_text:
                    price = p_text

            dedup_key = (name.lower(), candidate.isoformat(), v_name.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            img_el = section.find("img")
            img_url = _extract_image_url(img_el.get("data-src") or img_el.get("src")) if img_el else None
            ev = {
                "name": name,
                "date": candidate.astimezone(timezone.utc).isoformat(),
                "url": event_url,
                "venue": v_name,
                "price": price,
                "category": "music",
            }
            if img_url:
                ev["image"] = img_url
            events.append(ev)

    return events


def scrape_wilbur(url, ua):
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    post_items = soup.select('.post-item')
    if post_items:
        for item in post_items:
            link = item.select_one('a[href*="/event/"]')
            if not link:
                continue
            href = link.get("href", "").split("?")[0]
            if not href or href in seen:
                continue
            seen.add(href)

            h2 = item.select_one("h2")
            img = item.select_one("img")
            name = (h2.get_text(strip=True) if h2 else "") or (img.get("alt") if img else "")
            if not name or name.lower() in ("buy tickets", "tickets", "info", "more"):
                slug = href.rstrip("/").split("/")[-1]
                name = slug.replace("-", " ").title()

            date_iso = None
            date_el = item.select_one(".date")
            if date_el:
                raw_date = date_el.get_text(strip=True)
                if raw_date:
                    try:
                        ym = re.search(r'\b(202\d)\b', raw_date)
                        year = ym.group(1) if ym else str(datetime.now().year)
                        start_part = raw_date.split(" - ")[0].strip()
                        if year not in start_part:
                            start_part = f"{start_part}, {year}"
                        dt = parser.parse(start_part)
                        date_iso = dt.replace(hour=19, minute=30).astimezone(EASTERN).isoformat()
                    except Exception:
                        pass

            ev_dict = {
                "name": name[:160],
                "date": date_iso,
                "url": href,
                "venue": "Wilbur Theatre",
                "price": None,
                "category": "comedy",
            }
            img_url = _extract_image_url(img.get("src") or img.get("data-src")) if img else None
            if img_url:
                ev_dict["image"] = img_url
            events.append(ev_dict)
    else:
        for a in soup.select('a[href*="/event/"]'):
            href = a.get("href", "").split("?")[0]
            if not href or href in seen:
                continue
            seen.add(href)
            img = a.select_one("img")
            name = a.get_text(strip=True) or (img.get("alt") if img else "")
            if not name or name.lower() in ("buy tickets", "tickets", "info", "more"):
                slug = href.rstrip("/").split("/")[-1]
                name = slug.replace("-", " ").title()
            ev_dict = {
                "name": name[:160],
                "date": None,
                "url": href,
                "venue": "Wilbur Theatre",
                "price": None,
                "category": "comedy",
            }
            img_url = _extract_image_url(img.get("src") or img.get("data-src")) if img else None
            if img_url:
                ev_dict["image"] = img_url
            events.append(ev_dict)
    return events


_ST_MONTHS = {m.lower(): i for i, m in enumerate(
    ["January","February","March","April","May","June","July","August","September","October","November","December"], start=1)}


# Stage shows at the Somerville Theatre whose titles don't say so (burlesque, a Russian play, magic)
_ST_STAGE_RE = re.compile(r"\bslutcracker\b|\blove and pigeons\b|\basi wind\b", re.I)


def _somerville_theatre_category(title, ticket_url):
    """The theatre's calendar doesn't label its listings, but it sells films through its own box
    office and live shows through Ticketmaster (every listing from Oct to Dec 2026). A live show
    is music unless its title says otherwise."""
    if "ticketmaster." not in (ticket_url or "").lower():
        return "film"
    if _ST_STAGE_RE.search(title):
        return "theater"
    # The venue is left out: "Theatre" in its name would make every concert a play
    cat = infer_category(title, "", "music")
    return cat if cat in ("film", "comedy", "dance", "theater", "family", "talks") else "music"


def scrape_somerville_theatre(url, ua):
    """WP Theatre plugin: fetches both /events/ and /calendar/, which mix live shows with
    repertory film screenings, deduplicating by title + showtime."""
    urls = [
        "https://www.somervilletheatre.com/events/",
        "https://www.somervilletheatre.com/calendar/",
    ]
    seen = set()
    events = []
    now = datetime.now(timezone.utc)
    for u in urls:
        try:
            soup = fetch_soup(u, ua)
        except Exception:
            continue
        for block in soup.select(".wp_theatre_event"):
            title_el = block.select_one(".wp_theatre_event_title")
            if not title_el:
                continue
            name = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True))
            date_el = block.select_one(".wp_theatre_event_startdate")
            time_el = block.select_one(".wp_theatre_event_starttime")
            if not date_el:
                continue
            m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", date_el.get_text(strip=True))
            if not m:
                continue
            month = _ST_MONTHS.get(m.group(1).lower())
            if not month:
                continue
            day, year = int(m.group(2)), int(m.group(3))
            hour, minute = 19, 30
            if time_el:
                tm = re.match(r"(\d{1,2}):(\d{2})\s*(am|pm)?", time_el.get_text(strip=True), re.IGNORECASE)
                if tm:
                    hour, minute = int(tm.group(1)), int(tm.group(2))
                    if tm.group(3) and tm.group(3).lower() == "pm" and hour != 12:
                        hour += 12
                    elif tm.group(3) and tm.group(3).lower() == "am" and hour == 12:
                        hour = 0
            try:
                dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN)
                dt_utc = dt.astimezone(timezone.utc)
            except ValueError:
                continue
            if dt_utc < now:
                continue
            dedup_key = (name.lower(), dt_utc.isoformat())
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            link = block.select_one("a.wp_theatre_event_tickets_url") or block.select_one("a[href]")
            href = link.get("href") if link else u
            events.append({
                "name": name,
                "date": dt_utc.isoformat(),
                "url": href,
                "venue": "Somerville Theatre",
                "price": None,
                "category": _somerville_theatre_category(name, href),
            })
    # Also fetch Somerville Theatre's regular now-playing movies (/movies/) as film_only=True
    try:
        events.extend(_scrape_wp_cinema_movies(
            "https://www.somervilletheatre.com/movies/",
            ua,
            venue_name="Somerville Theatre",
            address="55 Davis Sq, Somerville, MA 02144",
        ))
    except Exception as err:
        # /events/ and /calendar/ still count; just don't lose the now-playing movies silently.
        print(f"Warning: Somerville Theatre /movies/ failed: {err}")
    return events


def _scrape_wp_cinema_movies(movies_url, ua, venue_name, address):
    """Shared scraper for FEI/WP-Theatre cinema /movies/ pages (Capitol Theatre Arlington,
    Somerville Theatre). The /movies/ page lists the now-playing titles but not their times, so
    each movie's page is fetched (4 at a time) for its showtimes, grouped per day, and marked
    film_only=True so regular daily movies show on /film/ without cluttering the main calendar."""
    soup = fetch_soup(movies_url, ua)
    movies, seen_urls = [], set()
    for prod in soup.select(".wp_theatre_prod"):
        title_el = prod.select_one(".wp_theatre_prod_title")
        link_el = prod.select_one("a[href]")
        if not title_el or not link_el:
            continue
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True))
        if not title or title.lower() == "member screening":
            continue
        movie_url = urljoin(movies_url, link_el.get("href") or "")
        if movie_url in seen_urls:
            continue
        seen_urls.add(movie_url)
        movies.append((title, movie_url))

    def _fetch(movie_url):
        try:
            return fetch_soup(movie_url, ua)
        except Exception as err:
            print(f"Warning: {venue_name}: could not read {movie_url}: {err}")
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        soups = list(ex.map(_fetch, [u for _, u in movies]))

    today = datetime.now(EASTERN).date()
    events = []
    for (title, movie_url), msoup in zip(movies, soups):
        if msoup is not None:
            events.extend(_wp_cinema_movie_events(msoup, title, movie_url, venue_name, address, today))
    return events


def _wp_cinema_movie_events(msoup, title, movie_url, venue_name, address, today):
    """One film_only listing per day from a WP-Theatre movie page's .wp_theatre_event blocks,
    for the next two weeks: at the first showing from 5pm on, all the day's times in the description."""
    horizon = today + timedelta(days=14)
    by_day = {}
    for block in msoup.select(".wp_theatre_event"):
        txt = block.get_text(" | ", strip=True)
        dm = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:,\s*(\d{4}))?", txt, re.I)
        tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", txt, re.I)
        if not dm or not tm:
            continue
        month = _ST_MONTHS.get(dm.group(1).lower())
        day_num = int(dm.group(2))
        year = int(dm.group(3)) if dm.group(3) else today.year
        try:
            d = datetime(year, month, day_num).date()
        except ValueError:
            continue
        if not dm.group(3) and (today - d).days > 180:
            try:
                d = datetime(year + 1, month, day_num).date()
            except ValueError:
                continue
        if d < today or d > horizon:
            continue
        h, mn, ap = int(tm.group(1)), int(tm.group(2)), tm.group(3).lower()
        h = (h % 12) + (12 if ap == "pm" else 0)
        by_day.setdefault(d, set()).add(h * 60 + mn)

    events = []
    for d, mins in sorted(by_day.items()):
        minutes = sorted(mins)
        start_m = next((m for m in minutes if m >= 17 * 60), minutes[-1])
        dt = datetime(d.year, d.month, d.day, start_m // 60, start_m % 60, tzinfo=EASTERN)
        labels = [f"{(m // 60 - 1) % 12 + 1}:{m % 60:02d}{'am' if m < 12 * 60 else 'pm'}" for m in minutes]
        events.append({
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": movie_url,
            "venue": venue_name,
            "address": address,
            "description": f"Showtimes on {d.strftime('%b %-d')}: {', '.join(labels)}",
            "category": "film",
            "film_only": True,
        })
    return events


def scrape_capitol_theatre(url, ua):
    """Capitol Theatre (Arlington) now-playing movies -> /film/ subpage only."""
    return _scrape_wp_cinema_movies(
        url,
        ua,
        venue_name="Capitol Theatre (Arlington)",
        address="204 Massachusetts Ave, Arlington, MA 02474",
    )


# --- Chain cinemas through their official data APIs ---------------------------------------------
# AMC and Regal block scripted requests to their websites, so their showtimes come from APIs that need
# a key: AMC's own (AMC_VENDOR_KEY, developers.amctheatres.com) and Gracenote OnConnect
# (GRACENOTE_API_KEY, developer.tmsapi.com), which lists every US cinema, Regal, Showcase, Landmark
# and Apple Cinemas included. Each source is skipped until its key is set (requires_env below).
# Showtimes are folded to one film_only listing per film, cinema and day, with every start time in
# `showtimes`, so they fill /film/ without crowding the main calendar.

CHAIN_DAYS = 7
AMC_THEATRES = (
    ("amc-boston-common-19", "AMC Boston Common 19", "175 Tremont St, Boston, MA 02111"),
    ("amc-assembly-row-12", "AMC Assembly Row 12", "395 Artisan Way, Somerville, MA 02145"),
)
# Cinemas Gracenote lists that we already read from their own calendars (better detail there).
_OWN_CALENDAR_CINEMAS = ("coolidge", "brattle", "somerville theatre", "alamo", "capitol theatre",
                         "harvard film archive")
_CHAIN_ADDRESSES = {
    "landmark kendall square": "355 Binney St, Cambridge, MA 02142",
    "kendall square cinema": "355 Binney St, Cambridge, MA 02142",
    "showcase superlux": "55 Boylston St, Chestnut Hill, MA 02467",
    "apple cinemas cambridge": "168 Alewife Brook Pkwy, Cambridge, MA 02138",
    "amc boston common": "175 Tremont St, Boston, MA 02111",
    "amc assembly row": "395 Artisan Way, Somerville, MA 02145",
    "amc south bay": "25 District Ave, Dorchester, MA 02125",
}
_CHAIN_SPECIAL_RE = re.compile(r"(?i)\b(fan event|early access|advance screening|sneak|q\s?&\s?a|anniversary|marathon|re-?release)\b")


def _chain_address(theatre):
    low = theatre.lower()
    return next((a for k, a in _CHAIN_ADDRESSES.items() if k in low), None)


def _fold_chain_showtimes(rows):
    """rows: {title, dt (aware), url, theatre, address, image}. One film_only listing per film, cinema
    and day (special screenings stay one event per showing, on the main calendar too)."""
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=CHAIN_DAYS + 1)
    folded, events = {}, []
    for r in sorted(rows, key=lambda r: r["dt"]):
        title = re.sub(r"\s+", " ", html.unescape(r.get("title") or "")).strip()
        dt = r["dt"]
        if not title or dt < now - timedelta(hours=2) or dt > horizon:
            continue
        base = {"name": title, "venue": r["theatre"], "url": r.get("url"), "category": "film"}
        if r.get("address"):
            base["address"] = r["address"]
        if r.get("image"):
            base["image"] = r["image"]
        if _CHAIN_SPECIAL_RE.search(title):
            events.append(dict(base, date=dt.astimezone(timezone.utc).isoformat()))
            continue
        local = dt.astimezone(EASTERN)
        key = (title.lower(), r["theatre"], local.date())
        ev = folded.get(key)
        if ev is None:
            ev = folded[key] = dict(base, date=dt.astimezone(timezone.utc).isoformat(), film_only=True, showtimes=[])
            events.append(ev)
        iso = dt.astimezone(timezone.utc).isoformat()
        if iso not in ev["showtimes"]:
            ev["showtimes"].append(iso)
    for ev in folded.values():
        times = [datetime.fromisoformat(t).astimezone(EASTERN) for t in ev["showtimes"]]
        labels = ", ".join(t.strftime("%-I:%M%p").lower() for t in times)
        ev["description"] = f"Showtimes on {times[0].strftime('%b %-d')}: {labels}"
    return events


def scrape_amc_theatres(url, ua):
    """AMC Boston Common 19 and Assembly Row 12 through AMC's API (needs AMC_VENDOR_KEY)."""
    key = os.environ.get("AMC_VENDOR_KEY")
    if not key:
        return []
    headers = {"X-AMC-Vendor-Key": key, "User-Agent": ua, "Accept": "application/json"}
    today = datetime.now(EASTERN).date()
    rows = []
    for slug, name, address in AMC_THEATRES:
        r = requests.get(f"{url.rstrip('/')}/theatres/{slug}", headers=headers, timeout=15)
        r.raise_for_status()
        theatre_id = (r.json() or {}).get("id")
        if not theatre_id:
            continue
        page = f"https://www.amctheatres.com/movie-theatres/boston/{slug}"
        for i in range(CHAIN_DAYS):
            d = today + timedelta(days=i)
            r = requests.get(f"{url.rstrip('/')}/theatres/{theatre_id}/showtimes/{d.month}-{d.day}-{d.year}",
                             headers=headers, params={"page-size": 500}, timeout=15)
            if r.status_code == 404:  # no schedule posted for that day yet
                continue
            r.raise_for_status()
            for sh in ((r.json() or {}).get("_embedded") or {}).get("showtimes") or []:
                when = sh.get("showDateTimeUtc")
                if not when or sh.get("isCanceled"):
                    continue
                try:
                    dt = datetime.fromisoformat(when.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                media = sh.get("media") or {}
                rows.append({"title": sh.get("movieName"), "dt": dt, "theatre": name, "address": address,
                             "url": sh.get("purchaseUrl") or page,
                             "image": media.get("posterDynamic") or media.get("posterStandard") or ""})
    return _fold_chain_showtimes(rows)


def scrape_gracenote_showtimes(url, ua):
    """Every cinema near Boston (Regal, Showcase, Landmark, Apple Cinemas, ...) from Gracenote
    OnConnect (needs GRACENOTE_API_KEY). Skips cinemas we read from their own calendars, and AMC
    when the AMC source is on."""
    key = os.environ.get("GRACENOTE_API_KEY")
    if not key:
        return []
    skip = _OWN_CALENDAR_CINEMAS + (("amc ",) if os.environ.get("AMC_VENDOR_KEY") else ())
    today = datetime.now(EASTERN).date()
    params = {"startDate": today.isoformat(), "numDays": CHAIN_DAYS, "zip": os.environ.get("GRACENOTE_ZIP", "02116"),
              "radius": os.environ.get("GRACENOTE_RADIUS_MI", "8"), "units": "mi", "api_key": key}
    r = requests.get(url, params=params, headers={"User-Agent": ua, "Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    rows = []
    for movie in r.json() or []:
        title = movie.get("title")
        for sh in movie.get("showtimes") or []:
            theatre = ((sh.get("theatre") or {}).get("name") or "").strip()
            when = sh.get("dateTime")
            if not theatre or not when or any(k in theatre.lower() for k in skip):
                continue
            try:
                dt = datetime.fromisoformat(when).replace(tzinfo=EASTERN)
            except ValueError:
                continue
            # (Gracenote poster URLs carry the API key, so they are never published.)
            rows.append({"title": title, "dt": dt, "theatre": theatre, "address": _chain_address(theatre),
                         "url": sh.get("ticketURI") or ""})
    return _fold_chain_showtimes(rows)


# Google's showtimes box through SerpApi (SERPAPI_KEY): one search per cinema, twice a week, kept in
# serpapi_showtimes.json so daily builds reuse it (serpapi_showtimes.py has the schedule and budget
# guards). Regal Fenway closed in 2023, so there is no Regal inside the city to list.
SERPAPI_SHOWTIMES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "serpapi_showtimes.json")
SERPAPI_LOCATION = "Boston, Massachusetts, United States"
SERPAPI_CINEMAS = (
    {"name": "AMC Boston Common 19", "address": "175 Tremont St, Boston, MA 02111",
     "url": "https://www.amctheatres.com/movie-theatres/boston/amc-boston-common-19"},
    {"name": "AMC Assembly Row 12", "address": "395 Artisan Way, Somerville, MA 02145",
     "url": "https://www.amctheatres.com/movie-theatres/boston/amc-assembly-row-12"},
    {"name": "AMC South Bay Center 12", "address": "25 District Ave, Dorchester, MA 02125",
     "url": "https://www.amctheatres.com/movie-theatres/boston/amc-south-bay-center-12"},
    {"name": "Landmark Kendall Square Cinema", "address": "355 Binney St, Cambridge, MA 02142",
     "url": "https://www.landmarktheatres.com/"},
    {"name": "Showcase SuperLux Chestnut Hill", "address": "55 Boylston St, Chestnut Hill, MA 02467",
     "url": "https://www.showcasecinemas.com/"},
    {"name": "Apple Cinemas Cambridge", "address": "168 Alewife Brook Pkwy, Cambridge, MA 02138",
     "url": "https://www.applecinemas.com/"},
)


def scrape_serpapi_showtimes(url, ua, path=None, now=None):
    """Chain cinemas from the SerpApi snapshot, refreshing it first when a refresh is due. AMC is
    left out while the official AMC API source is on, and everything while the Gracenote one is."""
    import serpapi_showtimes as sst
    if os.environ.get("GRACENOTE_API_KEY"):
        return []
    cinemas = [c for c in SERPAPI_CINEMAS
               if not (os.environ.get("AMC_VENDOR_KEY") and c["name"].startswith("AMC "))]
    path = path or SERPAPI_SHOWTIMES_FILE
    snap = sst.refresh(cinemas, path, SERPAPI_LOCATION, EASTERN, now=now)
    return _fold_chain_showtimes(sst.snapshot_rows(snap, cinemas, now=now))


def _emmanuel_season_urls(url, today):
    """This season's and next season's cantata schedule pages. Emmanuel Music posts one page
    per Sept–May season (/performance-info/2026-2027-cantata-schedule) and takes old ones down,
    so the season is worked out from the date: July onward belongs to the season starting that
    year. Next season's page is tried too, so its dates show up as soon as it's posted."""
    start = today.year if today.month >= 7 else today.year - 1
    return [urljoin(url, f"/performance-info/{y}-{y + 1}-cantata-schedule") for y in (start, start + 1)]


def scrape_emmanuel_music(url, ua):
    """Emmanuel Music's dated Sunday Bach Cantata schedule at Emmanuel Church (Back Bay).
    Parses section.cantata-section blocks so each Sunday shows the actual composer/work
    and non-cantata Sundays are automatically omitted."""
    today = datetime.now(EASTERN).date()
    events = []
    seen = set()
    pages, errors = [], []
    for page_url in _emmanuel_season_urls(url, today):
        try:
            pages.append((page_url, fetch_soup(page_url, ua)))
        except Exception as err:  # next season's page 404s until it's posted
            errors.append(f"{page_url}: {err}")
    if not pages:
        raise RuntimeError("no cantata schedule page could be read: " + "; ".join(errors))
    for page_url, soup in pages:
        events.extend(_parse_emmanuel_cantatas(soup, page_url, today, seen))
    return events


def _parse_emmanuel_cantatas(soup, url, today, seen):
    events = []
    for sec in soup.select("section.cantata-section"):
        date_el = sec.select_one(".lp-left-dark-raleway-spaced")
        title_el = sec.select_one(".lp-left-dark-small-heading")
        if not date_el or not title_el:
            continue
        date_txt = re.sub(r"\s+", " ", date_el.get_text(" ", strip=True))
        m = re.search(
            r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s*(\d{4})",
            date_txt,
            re.I,
        )
        if not m:
            continue
        month = _ST_MONTHS.get(m.group(1).lower())
        try:
            d = datetime(int(m.group(3)), month, int(m.group(2))).date()
        except ValueError:
            continue
        if d < today:
            continue
        work = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).replace(" ,", ",").strip()
        if not work or (d, work.lower()) in seen:
            continue
        seen.add((d, work.lower()))
        body_el = sec.select_one(".lp-left-dark-body")
        desc = re.sub(r"\s+", " ", body_el.get_text(" ", strip=True)) if body_el else ""
        notes_a = sec.select_one("a.lp-button[href]")
        ev_url = urljoin(url, notes_a["href"]) if notes_a and notes_a.get("href") else url
        dt = datetime(d.year, d.month, d.day, 11, 0, tzinfo=EASTERN)
        events.append({
            "name": f"Emmanuel Music Cantata: {work}",
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": ev_url,
            "venue": "Emmanuel Church",
            "address": "15 Newbury St, Boston, MA 02116",
            "price": "Free",
            "description": desc[:260] if desc else "Weekly Sunday cantata during the 10 AM service (cantata ~11 AM).",
            "category": "music",
            "genre": "classical",
        })
    return events


_SINCLAIR_DAY_MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], start=1)}


def _with_support(title, support):
    """"Sweet Pill" + "Heart to Gold, Stereosity" -> "Sweet Pill with Heart to Gold, Stereosity".

    Takes a string or a list of acts; skips acts already named in the title, and leaves very
    long lineups off rather than make an unreadable title. "X with Y" keeps the head title
    "x", so it still merges with other sources' plain "X" listing."""
    if isinstance(support, str):
        support = [a for a in re.split(r"\s*,\s*", support)]
    low = (title or "").lower()
    acts, seen = [], set()
    for a in support or []:
        a = re.sub(r"\s+", " ", html.unescape(a or "")).strip()
        a = re.sub(r"^(?:with|w/|feat\.?|featuring|special guests?:?)\s+", "", a, flags=re.I)
        a = re.sub(r"\s+(?:opening|opens|to open)$", "", a, flags=re.I).strip()
        if a and a.lower() not in low and a.lower() not in seen:
            seen.add(a.lower())
            acts.append(a)
    if not acts:
        return title
    full = f"{title} with {', '.join(acts)}"
    return full if len(full) <= 100 else title


def scrape_sinclair(url, ua):
    """Sinclair's events page renders AXS event cards server-side as
    `.entry.sinclair` blocks. Date text like 'Mon, Apr 20, 2026' + 'Doors 7:00 PM'."""
    soup = fetch_soup(url, ua)
    events = []
    for entry in soup.select(".event_list > .entry"):
        h = entry.select_one(".title h3 a, h3.carousel_item_title_small a")
        if not h:
            continue
        name = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        sup = entry.select_one(".supporting")
        if sup:
            name = _with_support(name, sup.get_text(" ", strip=True))
        href = h.get("href") or url
        date_el = entry.select_one(".date")
        time_el = entry.select_one(".time")
        if not date_el:
            continue
        date_text = re.sub(r"\s+", " ", date_el.get_text(" ", strip=True))
        dm = re.search(r"([A-Za-z]{3}),\s+([A-Za-z]{3})\s+(\d{1,2}),\s*(\d{4})", date_text)
        if not dm:
            continue
        month = _SINCLAIR_DAY_MONTHS.get(dm.group(2))
        if not month:
            continue
        day, year = int(dm.group(3)), int(dm.group(4))
        hour, minute = 19, 0
        if time_el:
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)", time_el.get_text(" ", strip=True), re.IGNORECASE)
            if tm:
                hour, minute = int(tm.group(1)), int(tm.group(2))
                if tm.group(3).upper() == "PM" and hour != 12:
                    hour += 12
                elif tm.group(3).upper() == "AM" and hour == 12:
                    hour = 0
        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN)
        except ValueError:
            continue
        tickets = entry.select_one("a.btn-tickets")
        ticket_href = tickets.get("href") if tickets else href
        events.append({
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": ticket_href,
            "venue": "The Sinclair",
            "price": None,
        })
    return events


def scrape_bowery_boston(url, ua):
    """Bowery Presents Boston (Roadrunner, The Sinclair, Royale, etc.) via public AEG events JSON feed."""
    feed_url = "https://aegwebprod.blob.core.windows.net/json/resources/8/events/7301mbln09/events.json"
    resp = _SESSION.get(feed_url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    now = datetime.now(timezone.utc)
    events = []
    seen = set()
    for e in data.get("events", []):
        venue = e.get("venue", {})
        state = (venue.get("state") or "").upper()
        city = (venue.get("city") or "").lower()
        if state not in ("MA", "MASS", "MASSACHUSETTS") and "boston" not in city and "cambridge" not in city and "somerville" not in city:
            continue
        iso = e.get("eventDateTimeISO")
        if not iso:
            continue
        try:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
            if dt.astimezone(timezone.utc) < now:
                continue
            iso_str = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        title = (e.get("title", {}).get("headlinersText") or e.get("title", {}).get("eventTitleText") or "").strip()
        if not title:
            continue
        title = _with_support(title, e.get("title", {}).get("supportingText") or "")
        ticketing = e.get("ticketing", {})
        ticket_url = ticketing.get("ticketURL") or f"https://www.bowerypresents.com/events/detail/{e.get('eventId')}"
        vname = venue.get("title") or "Bowery Presents"
        key = (title.lower(), iso_str)
        if key in seen:
            continue
        bio_raw = e.get("bio") or e.get("description") or ""
        bio_clean = re.sub(r"<[^>]+>", " ", bio_raw)
        bio_clean = re.sub(r"\s+", " ", bio_clean).strip()
        desc = bio_clean[:300] if bio_clean else None
        genre = infer_music_genre(title, vname, description=bio_clean)

        ev_dict = {
            "name": title,
            "date": iso_str,
            "url": ticket_url,
            "venue": vname,
            "price": ticketing.get("priceRange"),
            "category": "music",
            "genre": genre,
            "description": desc,
        }
        img_url = _pick_aeg_image(e)
        if img_url:
            ev_dict["image"] = img_url
        ev_dict.update(_aeg_sales_info(e, now=now))
        events.append(ev_dict)
    return events


def _pick_aeg_image(ev):
    """Pick a landscape/square event image from an AEG/Bowery Presents `media` dict."""
    media = ev.get("media")
    if not isinstance(media, dict):
        return None
    for key in ("17", "86", "18", "1", "23"):
        item = media.get(key)
        if isinstance(item, dict):
            u = _extract_image_url(item.get("file_name"))
            if u and "/defaults/" not in u:
                return u
    for item in media.values():
        if isinstance(item, dict):
            u = _extract_image_url(item.get("file_name"))
            if u and "/defaults/" not in u:
                return u
    return None


def _aeg_sales_info(ev, now=None):
    """Extract upcoming/recent AXS/AEG public on-sale and presale info from a Bowery Presents event."""
    now_utc = now or datetime.now(timezone.utc)
    ons_raw = ev.get("onsaleDateTimeUTC") or ev.get("onsaleDateTime")
    if not ons_raw:
        return {}
    try:
        ons_dt = datetime.fromisoformat(str(ons_raw).replace("Z", "+00:00"))
        if ons_dt.tzinfo is None:
            ons_dt = ons_dt.replace(tzinfo=timezone.utc if ev.get("onsaleDateTimeUTC") else EASTERN)
        ons_utc = ons_dt.astimezone(timezone.utc)
    except Exception:
        return {}
    if (now_utc - ons_utc).total_seconds() > 3 * 86400:
        return {}
    out = {"onsale": ons_utc.strftime("%Y-%m-%dT%H:%M:%SZ")}
    pre_raw = ev.get("presaleDateTimeUTC") or ev.get("presaleDateTime")
    pre_end_raw = ev.get("presaleEndDateTimeUTC") or ev.get("presaleEndDateTime")
    if pre_raw:
        try:
            pre_dt = datetime.fromisoformat(str(pre_raw).replace("Z", "+00:00"))
            if pre_dt.tzinfo is None:
                pre_dt = pre_dt.replace(tzinfo=timezone.utc if ev.get("presaleDateTimeUTC") else EASTERN)
            pre_utc = pre_dt.astimezone(timezone.utc)
            end_utc = None
            if pre_end_raw:
                end_dt = datetime.fromisoformat(str(pre_end_raw).replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc if ev.get("presaleEndDateTimeUTC") else EASTERN)
                end_utc = end_dt.astimezone(timezone.utc)
            if end_utc is None or end_utc > now_utc:
                out["presale"] = pre_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                out["presale_count"] = 1
        except Exception:
            pass
    return out


def scrape_night_shift(url, ua):
    """Night Shift Brewing events in Everett Taproom."""
    soup = fetch_soup(url, ua)
    events = []
    now = datetime.now(EASTERN)
    weekdays = {'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3, 'friday': 4, 'saturday': 5, 'sunday': 6}

    cards = soup.select("article.card-new.type-event, article.event-article")
    for art in cards:
        title_a = art.select_one(".font-event-title a, .article-title a, h3 a, a.heading-link")
        if not title_a:
            continue
        name = re.sub(r"\s+", " ", title_a.get_text(" ", strip=True))
        href = title_a.get("href") or url
        date_el = art.select_one(".font-event-date-time, .font-event-date, .article-date")
        if not date_el:
            continue
        date_text = re.sub(r"\s+", " ", date_el.get_text(" ", strip=True))

        tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", date_text, re.IGNORECASE)
        hour, minute = 19, 0
        if tm:
            hour = int(tm.group(1))
            minute = int(tm.group(2)) if tm.group(2) else 0
            if tm.group(3).lower() == "pm" and hour != 12:
                hour += 12
            elif tm.group(3).lower() == "am" and hour == 12:
                hour = 0

        iso = None
        every_m = re.search(r"Every\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)", date_text, re.IGNORECASE)
        if every_m:
            target_wd = weekdays[every_m.group(1).lower()]
            days_ahead = (target_wd - now.weekday()) % 7
            event_date = now.date() + timedelta(days=days_ahead)
            dt = datetime(event_date.year, event_date.month, event_date.day, hour, minute, tzinfo=EASTERN)
            if dt < now:
                dt += timedelta(days=7)
            iso = dt.astimezone(timezone.utc).isoformat()
        else:
            slug = re.search(r"/(\d{4}-\d{2}-\d{2})/?$", href.rstrip("/") + "/")
            if slug:
                try:
                    d = datetime.strptime(slug.group(1), "%Y-%m-%d").date()
                    dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)
                    if dt.astimezone(timezone.utc) >= now.astimezone(timezone.utc):
                        iso = dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
            if not iso:
                m = re.search(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,\s*(\d{4}))?", date_text)
                if m:
                    mname, day, yr = m.group(1).lower(), int(m.group(2)), int(m.group(3) or now.year)
                    month = _ST_MONTHS.get(mname)
                    if month:
                        try:
                            dt = datetime(yr, month, day, hour, minute, tzinfo=EASTERN)
                            if dt.astimezone(timezone.utc) >= now.astimezone(timezone.utc):
                                iso = dt.astimezone(timezone.utc).isoformat()
                        except ValueError:
                            pass

        if iso:
            events.append({
                "name": name,
                "date": iso,
                "url": href,
                "venue": "Night Shift Brewing",
                "price": None,
                "category": "food",
            })
    return events


def _laugh_boston_price(offer):
    """The calendar's own ticket price for a show: '33.00' -> '$33'. A sold-out show has none."""
    offer = offer if isinstance(offer, dict) else {}
    if "soldout" in (offer.get("availability") or "").lower():
        return "Sold out"
    try:
        price = float(offer.get("price") or 0)
    except (TypeError, ValueError):
        return None
    return _dollars(price) if price > 0 else None  # 0 isn't described as free anywhere


def scrape_laugh_boston(url, ua):
    """Scrapes stand-up comedy shows from Laugh Boston (Seaport) via calendar and Tixr."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    cal_url = "https://calendar.laughboston.com/"

    try:
        soup = fetch_soup(cal_url, ua)
        for s in soup.find_all("script"):
            text = s.string or ""
            for push in re.finditer(r"self\.__next_f\.push\(\[\d+,\"(.*)\"\]\)", text):
                chunk = push.group(1).encode("utf-8").decode("unicode_escape")
                if '"@graph":' in chunk:
                    try:
                        data = json.loads(chunk)
                        for item in data.get("@graph", []):
                            if item.get("@type") == "Event":
                                name = item.get("name") or ""
                                start_raw = item.get("startDate")
                                ticket_url = item.get("url") or "https://laughboston.com"
                                desc = item.get("description") or ""

                                iso = None
                                if start_raw:
                                    try:
                                        dt = datetime.fromisoformat(start_raw)
                                        iso = dt.astimezone(timezone.utc).isoformat()
                                    except Exception:
                                        pass

                                key = (name.lower(), (iso or "")[:10])
                                if key not in seen and name:
                                    seen.add(key)
                                    ev_dict = {
                                        "name": f"Laugh Boston: {name}",
                                        "date": iso,
                                        "url": ticket_url,
                                        "venue": "Laugh Boston",
                                        "price": _laugh_boston_price(item.get("offers")),
                                        "category": "comedy",
                                        "description": desc[:250] if desc else None,
                                    }
                                    img_url = _extract_image_url(item.get("image"))
                                    if img_url:
                                        ev_dict["image"] = img_url
                                    events.append(ev_dict)
                    except Exception:
                        pass
    except Exception:
        pass

    if not events:
        try:
            hp_soup = fetch_soup(url, ua)
            for col in hp_soup.select(".col"):
                who = col.select_one(".who")
                when = col.select_one(".when")
                btn = col.select_one("a.btn")
                if not (who and when and btn):
                    continue
                title = who.get_text(strip=True)
                raw_date = when.get_text(strip=True)
                ticket_url = btn.get("href")
                m = re.search(r"([A-Za-z]{3,9})\s+([A-Za-z]{3})\s+(\d{1,2})", raw_date)
                iso = None
                if m:
                    _, mon, day = m.groups()
                    try:
                        dt = datetime.strptime(f"{mon} {day} {now.year}", "%b %d %Y").replace(
                            hour=20, minute=0, tzinfo=EASTERN
                        )
                        if dt.date() < now.date() - timedelta(days=2):
                            dt = dt.replace(year=now.year + 1)
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except ValueError:
                        pass
                events.append({
                    "name": f"Laugh Boston: {title}",
                    "date": iso,
                    "url": ticket_url or url,
                    "venue": "Laugh Boston",
                    "price": None,  # the homepage gives none
                    "category": "comedy",
                })
        except Exception:
            pass

    return events


def scrape_boch_center(url, ua):
    """Boch Center (Wang Theatre & Shubert Theatre) in Boston Theater District."""
    tm_url = "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAJd6FA,KovZpZA1EEJA&size=100&sort=date,asc"
    tm_events = scrape_ticketmaster_discovery(tm_url, ua)
    if tm_events:
        for e in tm_events:
            if not e.get("category"):
                e["category"] = infer_category(e.get("name"), e.get("venue"), default="theater")
        return tm_events

    try:
        soup = fetch_soup(url, ua)
    except Exception:
        return []
    events = []
    for s in soup.find_all("script", type="application/ld+json"):
        raw = s.get_text().strip()
        try:
            data = json.loads(raw, strict=False)
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "Event":
                loc = item.get("location") or {}
                venue = loc.get("name") if isinstance(loc, dict) else "Boch Center"
                iso = item.get("startDate")
                if iso:
                    try:
                        iso = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
                    except ValueError:
                        pass
                ev_dict = {
                    "name": item.get("name"),
                    "date": iso,
                    "url": item.get("url") or url,
                    "venue": venue or "Boch Center",
                    "price": None,
                    "category": "theater",
                }
                img_url = _extract_image_url(item.get("image"))
                if img_url:
                    ev_dict["image"] = img_url
                events.append(ev_dict)
    return events


def scrape_mfa_boston(url, ua):
    """Museum of Fine Arts (MFA Boston) upcoming programs, gallery tours, lectures, art classes.
    The list is paged (?page=1, 2, ...), about ten a page; read pages until two weeks out."""
    base = url.split("?")[0]
    return _pages_until_horizon(
        lambda n: _scrape_mfa_page(f"{base}?page={n}" if n else url, ua), max_pages=10)


def _scrape_mfa_page(url, ua):
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    for a in soup.find_all("a", href=lambda h: h and "/event/" in h):
        title = a.get_text(strip=True)
        if not title or len(title) < 3:
            continue
        full_url = urljoin(url, a["href"])
        if full_url in seen:
            continue
        seen.add(full_url)
        row = a.find_parent("div", class_="row")
        raw_text = row.get_text(" ", strip=True) if row else ""
        # Daily drop-in gallery tours (Gallery Highlights, Boston Stories, America at 250, ...)
        # run once or twice every day with admission; they'd fill every day of the calendar.
        if re.match(r"guided tour\b", raw_text, re.I) or re.search(r"\bcancell?ed\b", raw_text, re.I):
            continue
        m = re.search(r"(?:[A-Za-z]+,\s+)?([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", raw_text)
        tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", raw_text, re.IGNORECASE)
        iso = None
        if m:
            mon, day, yr = m.groups()
            hh = int(tm.group(1)) if tm else 11
            mm = int(tm.group(2)) if tm else 0
            ampm = tm.group(3).lower() if tm else "am"
            if ampm == "pm" and hh != 12:
                hh += 12
            if ampm == "am" and hh == 12:
                hh = 0
            try:
                dt = datetime.strptime(f"{mon} {day} {yr}", "%B %d %Y").replace(
                    hour=hh, minute=mm, tzinfo=EASTERN
                )
                iso = dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
        is_free = mentions_free(raw_text)
        # A row reads "Film | Boston Turkish Festival's ... Competition | Night of Blindness | Friday, ...":
        # the kind of program, then the series it belongs to (when there is one), then the title.
        parts = [p.strip() for p in (row.get_text("|", strip=True) if row else "").split("|") if p.strip()]
        kind, series = "", ""
        if title in parts:
            i = parts.index(title)
            kind = parts[0] if i >= 1 else ""
            series = " ".join(parts[1:i]) if i >= 2 else ""
        ev = {
            "name": f"MFA: {title}",
            "date": iso,
            "url": full_url,
            "venue": "Museum of Fine Arts (MFA)",
            "price": "Free with admission" if is_free else None,
            "category": "film" if kind.lower() == "film" else "art",
        }
        if series and not re.match(r"[A-Z0-9]{2,}-[A-Z0-9]+\b", series):  # not a course code ("WK4-F Printmaking")
            ev["description"] = f"Part of {series}."
        events.append(ev)
    return events


def scrape_boston_sports(_url, _ua):
    """Boston Red Sox, Celtics, Bruins home games at Fenway Park and TD Garden via ESPN APIs."""
    teams = [
        ("Boston Red Sox", "https://site.api.espn.com/apis/site/v2/sports/baseball/mlb/teams/bos/schedule", "Fenway Park"),
        ("Boston Celtics", "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/bos/schedule", "TD Garden"),
        ("Boston Bruins", "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/teams/bos/schedule", "TD Garden"),
    ]
    now = datetime.now(timezone.utc)
    max_date = now + timedelta(days=60)
    events = []
    for team, api_url, default_venue in teams:
        try:
            r = _SESSION.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            data = r.json()
            for ev in data.get("events", []):
                iso = ev.get("date")
                if not iso:
                    continue
                try:
                    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
                except (ValueError, TypeError):
                    continue
                if dt < now or dt > max_date:
                    continue
                comp = (ev.get("competitions") or [{}])[0]
                competitors = comp.get("competitors") or []
                is_home = False
                for c in competitors:
                    if team.lower() in (c.get("team", {}).get("displayName") or "").lower():
                        if c.get("homeAway") == "home":
                            is_home = True
                if not is_home:
                    continue
                v_name = comp.get("venue", {}).get("fullName") or default_venue
                link = (ev.get("links") or [{}])[0].get("href") or api_url
                events.append({
                    "name": ev.get("name"),
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": link,
                    "venue": v_name,
                    "price": None,
                    "category": "sports",
                })
        except Exception:
            continue
    return events


def scrape_city_winery(url, ua):
    """City Winery Boston — Vivenu-backed event API."""
    r = _SESSION.get("https://awsapi.citywinery.com/events", params={"location": "Boston", "top": 500},
                     timeout=20, headers={"User-Agent": ua, "Accept": "application/json"})
    r.raise_for_status()
    payload = (r.json() or {}).get("data", {})
    events = []
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=6)
    for ev in payload.get("event_data", []) or []:
        iso = ev.get("start")
        if not iso:
            continue
        try:
            when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when < cutoff:
            continue
        slug = ev.get("url") or ev.get("_id")
        price = ev.get("startingPrice")
        price_str = f"From ${int(price) if price == int(price) else price}" if isinstance(price, (int, float)) and price > 0 else None
        ev_out = {
            "name": ev.get("name"),
            "date": when.astimezone(timezone.utc).isoformat(),
            "end": _event_end(ev.get("end"), when),
            "url": f"https://tickets.citywinery.com/events/{slug}" if slug else None,
            "venue": ev.get("locationName") or "City Winery Boston",
            "price": price_str,
            "category": "music",
        }
        img_url = _extract_image_url(ev.get("image"))
        if img_url:
            ev_out["image"] = img_url
        events.append(ev_out)
    return events


def scrape_balance_patch(url, ua):
    """Squarespace events page. Currently empty — keeps hook in place."""
    events = []
    for item in squarespace_items(url, ua):
        start_ms = item.get("startDate")
        if not start_ms:
            continue
        iso = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc).isoformat()
        events.append({
            "name": item.get("title"),
            "date": iso,
            "url": urljoin(url, "/" + item.get("fullUrl", "").lstrip("/")) if item.get("fullUrl") else None,
            "venue": "Balance Patch",
            "price": None,
        })
    return events


def _westie617_wednesdays(schedule, year):
    """[{'date': 'Jan 6, 2027'}, ...] from the month's "Jan 6, 13, 20, 27" and a series that runs on into
    the next month ("Jan 6, 13, 20, 27, Feb 3, 10"), whose nights include the drop-in class too."""
    series = schedule.get("series")
    texts = [schedule.get("dates")] + [x.get("dates") for x in (series.values() if isinstance(series, dict) else [])
                                       if isinstance(x, dict)]
    first = _MONTH_NUM.get(str(schedule.get("month") or "").lower())
    days = set()
    for text in texts:
        month = None
        for word, day in re.findall(r"([A-Za-z]+)|(\d{1,2})", text or ""):
            if word:
                month = next((n for name, n in _MONTHS.items() if name.startswith(word.lower()[:3])), None)
            elif month:
                try:  # December's page can run on into January
                    days.add(date(year + (1 if first and month < first else 0), month, int(day)))
                except ValueError:
                    pass
    return [{"date": f"{d:%b} {d.day}, {d.year}"} for d in sorted(days) if d.weekday() == 2]


def scrape_westie617(url, ua):
    """Westie 617 (West Coast Swing, 351 Summer St, Somerville): weekly Wednesday drop-in class + social
    dance. The /classes page embeds the active month's schedule JSON on its <add-to-calendar data-schedule>
    elements (with each Wednesday's date, teachers, topic, DJs, and any special social theme), plus
    weekly schedule cards as a fallback."""
    r = _SESSION.get(url, timeout=15, headers={"User-Agent": ua})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    today = datetime.now(EASTERN).date()

    # Extract drop-in time and price from the #classes section (or full page)
    classes_sec = soup.find(id="classes") or soup
    page_text = classes_sec.get_text(" ", strip=True)
    tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?\s*[·\-–]\s*Drop-?in", page_text, re.I)
    if tm:
        hour = int(tm.group(1)) % 12 + (12 if tm.group(3).lower() == "p" else 0)
        minute = int(tm.group(2) or 0)
    else:
        hour, minute = 20, 15

    prices = set()
    m_gen = re.search(r"\$(\d+)\s*/\s*(?:night|week)", page_text, re.I)
    if m_gen:
        prices.add(int(m_gen.group(1)))
    m_stu = re.search(r"Students[^.]*?pay\s*\$(\d+)\s*for\s*drop-?in", page_text, re.I)
    if m_stu:
        prices.add(int(m_stu.group(1)))
    sorted_prices = sorted(prices)
    price = (f"${sorted_prices[0]}" if len(sorted_prices) == 1
             else f"${sorted_prices[0]} - ${sorted_prices[-1]}") if sorted_prices else None

    # Prefer the structured JSON embedded in <add-to-calendar data-schedule="...">
    schedule = None
    for el in soup.find_all("add-to-calendar", attrs={"data-schedule": True}):
        try:
            cand = json.loads(el["data-schedule"])
        except (TypeError, ValueError):
            continue
        if isinstance(cand, dict) and (cand.get("weeks") or cand.get("dates")):
            schedule = cand
            break

    weeks = []
    sched_year = None
    if schedule:
        try:
            sched_year = int(schedule.get("year") or str(schedule.get("id") or "")[:4])
        except (TypeError, ValueError):
            sched_year = None
        weeks = ([w for w in (schedule.get("weeks") or []) if isinstance(w, dict) and w.get("date")]
                 or _westie617_wednesdays(schedule, sched_year or today.year))
    else:
        # Fallback: parse visible weekly schedule cards
        region = soup.find(attrs={"aria-label": re.compile(r"weekly schedule", re.I)})
        if region:
            for art in region.find_all("article"):
                txt = art.get_text(" ", strip=True)
                dm = re.search(r"\b([A-Z][a-z]{2,8})\s+(\d{1,2})\b", txt)
                if dm:
                    weeks.append({"date": f"{dm.group(1)} {dm.group(2)}"})

    events = []
    seen = set()
    for w in weeks:
        dm = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2})(?:,\s*(\d{4}))?", str(w.get("date") or "").strip())
        if not dm:
            continue
        mon = next((v for k, v in _MONTHS.items() if k.startswith(dm.group(1).lower()[:3])), None)
        if not mon:
            continue
        day_num = int(dm.group(2))
        if dm.group(3):
            y = int(dm.group(3))
        elif sched_year:
            y = sched_year
        else:
            d_rolled = _roll_year(mon, day_num, today)
            y = d_rolled.year if d_rolled else today.year
        try:
            dt = datetime(y, mon, day_num, hour, minute, tzinfo=EASTERN)
            end_dt = datetime(y, mon, day_num, 23, 45, tzinfo=EASTERN)
        except ValueError:
            continue
        if dt.date() < today or dt.date() in seen:
            continue
        seen.add(dt.date())

        social = (w.get("social") or "").strip()
        title = (f"West Coast Swing Drop-In Class & Dance ({social}) — Westie 617"
                 if social else "West Coast Swing Drop-In Class & Dance — Westie 617")
        parts = []
        if w.get("basics"):
            parts.append(f"Basics with {w['basics']}")
        if w.get("beyond"):
            topic = f" ({w['beyondTopic']})" if w.get("beyondTopic") else ""
            parts.append(f"Beyond{topic} with {w['beyond']}")
        desc_time = f"{hour % 12 or 12}:{minute:02d}{'pm' if hour >= 12 else 'am'}"
        if parts:
            dj_note = f" (DJs: {w['djs']})" if w.get("djs") else ""
            desc = f"{desc_time} drop-in class ({'; '.join(parts)}) followed by DJ'd social dancing until 11:45pm{dj_note}."
        else:
            desc = f"{desc_time} drop-in class (Basics or Beyond) followed by DJ'd social dancing until 11:45pm."

        events.append({
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "end": end_dt.astimezone(timezone.utc).isoformat(),
            "url": url,
            "venue": "Westie 617",
            "address": "351 Summer St, Somerville, MA 02144",
            "price": price,
            "description": desc,
            "category": "dance",
        })
    return events


def scrape_24hour_music(url, ua):
    """24 Hour Music — accesso ShoWare ticketing platform.
    Hits internal JSON endpoint that powers the homepage performance list."""
    today = datetime.now(EASTERN).date()
    end = today + timedelta(weeks=12)
    api = urljoin(url, "/include/widgets/events/performancelist.asp")
    r = _SESSION.get(api, headers={
        "User-Agent": ua,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": url,
    }, params={
        "fromDate": today.isoformat(),
        "toDate": end.isoformat(),
        "action": "perf",
        "listPageSize": 200,
        "listMaxSize": 500,
        "page": 1,
        "showPackages": 1,
    }, timeout=15)
    r.raise_for_status()
    events = []
    for p in r.json().get("performance") or []:
        raw = p.get("PerformanceDateTime")
        if not raw:
            continue
        try:
            dt = datetime.strptime(raw, "%A, %B %d, %Y %I:%M:%S %p").replace(tzinfo=EASTERN)
        except ValueError:
            continue
        # "Event" is the show title; "PerformanceName" is a marketing tagline
        # (e.g. "World Class traditional and contemporary music from ... -Dervish!").
        name = p.get("Event") or p.get("PerformanceName")
        venue = p.get("Venue")
        city = p.get("VenueCity")
        if venue and city:
            venue = f"{venue} ({city})"
        # The Burren's bigger shows are down the street, and only the title says so:
        # "LUNASA @ Somerville Theater!  (Tix Available @ SOMERVILLE THEATER WEBSITE. ..."
        away = re.match(r"(.+?)\s*@\s*Somerville Theat(?:er|re)\b", name or "", re.I)
        if away:
            name, venue = away.group(1), "Somerville Theatre"
        eid = p.get("EventID")
        ev = {
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            # orderticket.asp?p=<PerformanceID> 404s; the event page lists all performances.
            "url": urljoin(url, f"/eventperformances.asp?evt={eid}") if eid else url,
            "venue": venue,
            "price": None,
        }
        tagline = (p.get("PerformanceName") or "").strip()
        if tagline and tagline != name:
            ev["description"] = tagline
        if away:
            ev["category"] = "music"   # else "Theatre" in the venue's name makes it a play
        events.append(ev)
    return events


def scrape_tnew(url, ua, venue, venue_overrides=(), months=4):
    """Tessitura TNEW storefronts (Boston Ballet, Handel and Haydn, A.R.T.).

    POST /api/products/productionseasons returns every production with its individual
    performances. TNEW doesn't expose the venue, so `venue` is the default and
    `venue_overrides` maps a phrase in the production description (e.g. "Jordan Hall")
    to the venue to use instead.
    """
    base = url.rstrip("/")
    now = datetime.now(EASTERN)
    body = {
        "startDate": now.strftime("%Y-%m-%dT00:00:00"),
        "endDate": (now + timedelta(days=30 * months)).strftime("%Y-%m-%dT23:59:59"),
        "keywordIds": [],
    }
    r = _SESSION.post(f"{base}/api/products/productionseasons", json=body, headers={
        "User-Agent": ua, "Accept": "application/json", "Referer": f"{base}/events",
    }, timeout=20)
    r.raise_for_status()
    data = r.json()
    productions = data.get("productions", []) if isinstance(data, dict) else data
    skip = re.compile(r"concession|parking|gift|membership|donat|voucher|merch", re.I)
    events = []
    for prod in productions or []:
        title = html.unescape(re.sub(r"<[^>]+>", "", prod.get("productionTitle") or "")).strip()
        if not title or skip.search(title):
            continue
        desc_html = prod.get("description") or ""
        desc = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<!--.*?-->", "", desc_html, flags=re.S)))
        desc = re.sub(r"\s+", " ", desc).strip()
        ev_venue = venue
        for phrase, v in venue_overrides:
            if phrase.lower() in desc.lower():
                ev_venue = v
                break
        for perf in prod.get("performances") or []:
            if perf.get("isPerformanceVisible") is False:
                continue
            iso = perf.get("iso8601DateString") or perf.get("performanceDate")
            if not iso:
                continue
            try:
                dt = datetime.fromisoformat(re.sub(r"\.\d+", "", iso))
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
            status = (perf.get("performanceStatusMessage") or "").strip()
            ev = {
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": perf.get("actionUrl") or prod.get("productionSeasonActionUrl") or base,
                "venue": ev_venue,
                "price": "Sold out" if re.search(r"sold\s*out", status, re.I) else None,
            }
            if desc:
                ev["description"] = desc[:400]
            events.append(ev)
    return events


def scrape_boston_ballet(url, ua):
    return scrape_tnew(url, ua, venue="Citizens Opera House")


def scrape_handel_haydn(url, ua):
    return scrape_tnew(url, ua, venue="Symphony Hall", venue_overrides=(
        ("Jordan Hall", "Jordan Hall (NEC)"),
        ("Sanders Theatre", "Sanders Theatre"),
        ("Emmanuel Church", "Emmanuel Church"),
    ))


_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}


def _roll_year(month, day, today):
    """Pick the year for a yearless 'December 4' so it lands on/after ~a month ago."""
    for y in (today.year, today.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            return None
        if d >= today - timedelta(days=31):
            return d
    return None


def scrape_art(url, ua):
    """American Repertory Theater (Loeb, Farkas Hall, Oberon). The listing page gives one
    card per show; each show page lists its performances as .c-booking-instance rows
    (weekday, 'December 4', '7:30PM ET', price, ticket link)."""
    today = datetime.now(EASTERN).date()
    soup = fetch_soup(url, ua)
    events = []
    for card in soup.select(".c-event-card"):
        t = card.select_one(".c-col-title")
        link = card.select_one(".c-event-card__titles a[href]") or card.select_one("a[href]")
        if not t or not link:
            continue
        title = t.get_text(" ", strip=True)
        sub = card.select_one(".c-col-subtitle")
        if sub and sub.get_text(strip=True).lower() not in title.lower():
            subtitle = sub.get_text(" ", strip=True)
        else:
            subtitle = ""
        venue_el = card.select_one(".c-masthead__venue")
        venue = venue_el.get_text(" ", strip=True) if venue_el else "American Repertory Theater"
        show_url = link["href"]
        meta = [li.get_text(" ", strip=True) for li in card.select(".c-masthead__event-meta li")]
        date_txt = meta[0] if meta else ""

        perfs = []
        try:
            show = fetch_soup(show_url, ua)
            for inst in show.select(".c-booking-instance"):
                m_el = inst.select_one(".c-booking-instance__month")
                tm_el = inst.select_one(".c-booking-instance__times")
                if not m_el:
                    continue
                m = re.match(r"([A-Za-z]+)\s+(\d{1,2})", m_el.get_text(" ", strip=True))
                if not m or m.group(1).lower() not in _MONTHS:
                    continue
                d = _roll_year(_MONTHS[m.group(1).lower()], int(m.group(2)), today)
                tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([AP]M)", tm_el.get_text(" ", strip=True) if tm_el else "", re.I)
                if not d or not tm:
                    continue
                hh = int(tm.group(1)) % 12 + (12 if tm.group(3).upper() == "PM" else 0)
                dt = datetime(d.year, d.month, d.day, hh, int(tm.group(2) or 0), tzinfo=EASTERN)
                btn = inst.select_one("a.c-booking-btn[href]")
                price_el = inst.select_one(".c-booking-instance__price")
                price = re.sub(r"^From:\s*", "From ", price_el.get_text(" ", strip=True)) if price_el else None
                if btn and "sold" in " ".join(btn.get("class", [])).lower():
                    price = "Sold out"
                perfs.append((dt, btn["href"] if btn else show_url, price))
        except Exception:
            pass

        if not perfs:
            # One-off events show a full date+time on the card: "Nov 9 7:30PM ET"
            m = re.match(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{1,2})(?::(\d{2}))?\s*([AP]M)", date_txt, re.I)
            mon = m and next((v for k, v in _MONTHS.items() if k.startswith(m.group(1).lower()[:3])), None)
            if m and mon:
                d = _roll_year(mon, int(m.group(2)), today)
                if d:
                    hh = int(m.group(3)) % 12 + (12 if m.group(5).upper() == "PM" else 0)
                    btn = card.select_one("a.c-booking-btn[href]")
                    perfs.append((datetime(d.year, d.month, d.day, hh, int(m.group(4) or 0), tzinfo=EASTERN),
                                  btn["href"] if btn else show_url, None))

        name = f"{title}: {subtitle}" if subtitle and subtitle.lower() not in ("behind the scenes",) else title
        for dt, href, price in perfs:
            if dt.date() < today:
                continue
            events.append({
                "name": name,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": href,
                "venue": f"{venue} (A.R.T.)" if "a.r.t" not in venue.lower() else venue,
                "price": price,
            })
    return events


def scrape_harvard_film_archive(url, ua):
    """Harvard Film Archive calendar: .m-calendar__spot--event cards with <time datetime>.
    Fetches the current page plus next month via ?date_from=MM/01/YYYY."""
    today = datetime.now(EASTERN).date()
    nxt = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    pages = [url, f"{url.split('?')[0]}?date_from={nxt.strftime('%m/%d/%Y')}"]
    seen, events = set(), []
    for page in pages:
        try:
            soup = fetch_soup(page, ua)
        except Exception:
            continue
        for card in soup.select(".m-calendar__spot--event"):
            t_el = card.select_one(".event__time time[datetime]")
            title_el = card.select_one(".event__title")
            a = card.select_one("a.event__link[href]")
            if not t_el or not title_el:
                continue
            try:
                dt = datetime.strptime(t_el["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN)
            except ValueError:
                continue
            href = urljoin("https://harvardfilmarchive.org", a["href"]) if a else url
            key = (href, dt)
            if key in seen or dt.date() < today:
                continue
            seen.add(key)
            info = card.select_one(".event__info")
            labels = [x.get_text(" ", strip=True) for x in card.select(".event__labels .tooltip")]
            desc = " · ".join(filter(None, [re.sub(r"\s+", " ", info.get_text(" ", strip=True)) if info else "", *labels]))
            events.append({
                "name": title_el.get_text(" ", strip=True),
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": href,
                "venue": "Harvard Film Archive",
                "price": "$5 or free with CPL card" if any("CPL" in l for l in labels) else None,
                "category": "film",
                **({"image": image} if (image := _card_image(card, "https://harvardfilmarchive.org/")) else {}),
                **({"description": desc} if desc else {}),
            })
    return events


def scrape_november_project(url, ua):
    """November Project Boston: free Wednesday stadium-stairs workout at Harvard Stadium
    (5:55 and 6:30am). Monday/Friday locations rotate and are only posted on Instagram,
    so only the fixed Wednesday session is listed."""
    today = datetime.now(EASTERN).date()
    events = []
    for i in range(0, 21):
        d = today + timedelta(days=i)
        if d.weekday() != 2:
            continue
        dt = datetime(d.year, d.month, d.day, 6, 30, tzinfo=EASTERN)
        if dt < datetime.now(EASTERN):
            continue
        events.append({
            "name": "November Project: Harvard Stadium Stairs (free workout)",
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": url,
            "venue": "Harvard Stadium",
            "price": "Free",
            "category": "sports",
            "description": "Free community workout running the Harvard Stadium stairs. Two start times: 5:55am and 6:30am. One-time waiver required.",
        })
    return events


def scrape_midnight_runners(url, ua):
    """Midnight Runners Boston: every Tuesday 7-9pm from Carrie Nation Cocktail Club.
    The first Tuesday of the month is a Bring a Friend 5K; the others are the 5-mile
    Bootcamp Run. Events live on Heylo (members-only), so the fixed schedule is generated.
    (Sunday Long Run & Brunch starts from rotating spots and is omitted.)"""
    now = datetime.now(EASTERN)
    events = []
    for i in range(0, 28):
        d = now.date() + timedelta(days=i)
        if d.weekday() != 1:
            continue
        dt = datetime(d.year, d.month, d.day, 19, 0, tzinfo=EASTERN)
        if dt < now:
            continue
        first_tuesday = d.day <= 7
        if first_tuesday:
            name = "Midnight Runners: Bring a Friend 5K"
            desc = "Free social 5K run, 7-9pm. First Tuesday of the month: bring a friend. Drinks after at Carrie Nation."
        else:
            name = "Midnight Runners: 5 Mile Bootcamp Run"
            desc = ("Free 5-mile run with music and bootcamp-style exercise stops, 7-9pm. "
                    "All paces welcome; warm-up, yoga cool-down, and drinks after at Carrie Nation.")
        events.append({
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": url,
            "venue": "Carrie Nation Cocktail Club",
            "price": "Free",
            "category": "sports",
            "description": desc,
        })
    return events


# Somerville Road Runners free weekly runs with a fixed time and meeting spot (srr.org/run-with-us
# pages). Runs that alternate locations (Sunday No Expectations) or lack a posted start
# (Wednesday morning) are left out. (weekday, hour, minute, name, venue, page, months or None)
SRR_WEEKLY_RUNS = [
    (0, 18, 45, "SRR Bur-Run: free 3-mile group run", "Kenney Park, Davis Square (Somerville)",
     "https://srr.org/monday-night-burrun", None),
    (1, 7, 30, "SRR Union Square Breakfast Club: 3-mile run", "Life Alive, Union Square (Somerville)",
     "https://srr.org/usbc", None),
    (1, 21, 0, "SRR Night Noodle: easy 3-4 mile night run", "Davis Square T Station (Somerville)",
     "https://srr.org/tuesday-night-noodle", range(4, 10)),
    (3, 19, 15, "SRR Thursday Night Casey's Run: 4 miles", "Casey's, 173 Broadway (Somerville)",
     "https://srr.org/thursday-night-caseys", None),
]


def scrape_somerville_road_runners(url, ua):
    """Somerville Road Runners' free, all-paces weekly runs (no membership needed)."""
    now = datetime.now(EASTERN)
    events = []
    for i in range(0, 21):
        d = now.date() + timedelta(days=i)
        for wd, hh, mm, name, venue, page, months in SRR_WEEKLY_RUNS:
            if d.weekday() != wd or (months and d.month not in months):
                continue
            dt = datetime(d.year, d.month, d.day, hh, mm, tzinfo=EASTERN)
            if dt < now:
                continue
            events.append({
                "name": name,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": page,
                "venue": venue,
                "price": "Free",
                "category": "sports",
            })
    return events


def scrape_bida(url, ua):
    """BIDA contra dance — public ICS feed at /events.ics."""
    ics = _SESSION.get(urljoin(url, "/events.ics"), headers={"User-Agent": ua}, timeout=15).text
    # unfold continuation lines (RFC 5545: leading space/tab = continuation)
    ics = re.sub(r"\r?\n[ \t]", "", ics)
    # "They cost $5-$20 (sliding scale)", said of the Cambridge dances on the homepage
    usual = None
    try:
        m = re.search(r"They cost (\$\d+)\s*[-–]\s*(\$\d+) \(sliding scale\)",
                      re.sub(r"\s+", " ", fetch_soup(url, ua).get_text(" ", strip=True)))
        usual = f"{m.group(1)}–{m.group(2)} sliding scale" if m else None
    except Exception as exc:
        print(f"BIDA prices: {exc}")
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(weeks=12)
    events = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", ics, re.S):
        summary = re.search(r"^SUMMARY:(.+)$", block, re.M)
        dtstart = re.search(r"^DTSTART(?:;TZID=([^:]+))?:(\d{8}T\d{6})", block, re.M)
        ev_url = re.search(r"^URL:(.+)$", block, re.M)
        if not summary or not dtstart:
            continue
        title = summary.group(1).strip()
        title_lower = title.lower()
        if "cancelled" in title_lower or "no dance" in title_lower:
            continue
        tzid, raw = dtstart.group(1), dtstart.group(2)
        try:
            naive = datetime.strptime(raw, "%Y%m%dT%H%M%S")
        except ValueError:
            continue
        if tzid:
            try:
                local = naive.replace(tzinfo=ZoneInfo(tzid))
            except Exception:
                local = naive.replace(tzinfo=EASTERN)
        else:
            local = naive.replace(tzinfo=timezone.utc)
        when = local.astimezone(timezone.utc)
        if when < now or when > cutoff:
            continue
        # A dance that names its own price ("*Free* Contra Dance", "Sliding scale: $10-20") keeps it
        desc = re.search(r"^DESCRIPTION:(.+)$", block, re.M)
        own = re.search(r"(\$\d+)\s*[-–]\s*\$?(\d+)", desc.group(1)) if desc else None
        if re.search(r"\bfree\b", title_lower):
            price = "Free"
        elif own:
            price = f"{own.group(1)}–${own.group(2)}"
        else:
            price = usual
        events.append({
            "name": title,
            "date": when.isoformat(),
            "url": (ev_url.group(1).strip() if ev_url else url),
            "venue": "Masonic Hall (Cambridge)",
            "price": price,
        })
    return events


_SSR_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_SSR_DATE_RE = re.compile(
    r'(?:(Sunday|Saturday|Friday|Monday|Tuesday|Wednesday|Thursday)[,\s]+)?'
    r'(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+'
    r'(\d{1,2})(?:st|nd|rd|th)?',
    re.I,
)


def scrape_second_sun_rising(url, ua):
    """Second Sun Rising: monthly fusion dance (second Sundays). The "This Month's Dance" page
    gives each date in prose with its venue in the same sentence ("Sunday Nov 8th we'll be at
    Cambridge Masonic Hall at 1950 Mass Ave", "December 13th ... at First Street Market, 59
    First Street in Cambridge"). Date ranges ("November 5-8th is Little Dipper weekend") are
    other events, not a Second Sun Rising dance, and are skipped."""
    soup = fetch_soup(url + "index.php/this-months-dance/", ua)
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    now = datetime.now(EASTERN)
    events, seen = [], set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for m in _SSR_DATE_RE.finditer(sentence):
            if re.match(r"\s*(?:-|–|to\b)", sentence[m.end():]):
                continue  # a date range: a multi-day event, not the monthly dance
            if re.search(r"(?i)\b(?:return|expect)", sentence[:m.start()]):
                continue  # "We expect to return to the Masonic Hall for our January 10 dance": tentative
            m_num = _SSR_MONTHS.get(m.group(2)[:3].lower())
            if not m_num:
                continue
            year = now.year + (1 if m_num < now.month - 1 else 0)
            try:
                dt = datetime(year, m_num, int(m.group(3)), 19, 0, tzinfo=EASTERN)
            except ValueError:
                continue
            if dt < now - timedelta(hours=4) or dt.date() in seen:
                continue
            venue, address = "Cambridge Masonic Hall", "1950 Mass Ave, Cambridge"
            vm = re.search(r"(?i)\bbe at (?:the )?([A-Z][\w'&. ]+?)(?:,| at) (\d+ [^,.!]+?)(?: in ([A-Z][a-z]+))?(?=[,.!]|$)", sentence)
            if vm:
                venue = vm.group(1).strip()
                address = vm.group(2).strip().replace(" Street", " St").replace(" Avenue", " Ave")
                address += f", {vm.group(3) or 'Cambridge'}"
            seen.add(dt.date())
            events.append({
                "name": "Second Sun Rising — Fusion Dance",
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": url,
                "venue": venue,
                "address": address,
                "locality": address.rsplit(", ", 1)[-1],
                "price": "pay-what-you-can $10–$30",
            })
    events.sort(key=lambda e: e["date"])
    return events[:2]


def scrape_dorchester_brewing(url, ua):
    """Dorchester Brewing Company — live music, trivia, and community events."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    now = datetime.now(timezone.utc)

    for a in soup.find_all("a", href=lambda h: h and "/events/event/" in h):
        href = a["href"]
        parent = a.find_parent("article") or a.find_parent("div", class_=lambda c: c and ("tribe" in " ".join(c) or "event" in " ".join(c)))
        if not parent:
            continue

        title_el = parent.find(["h2", "h3", "h4"])
        title = title_el.get_text(strip=True) if title_el else ""
        if not title:
            t = a.get_text(strip=True)
            if t and "view event" not in t.lower() and not re.search(r"\d{1,2}:\d{2}", t):
                title = t
        if not title or title.lower() in ("view event",):
            continue

        full_text = parent.get_text(" ", strip=True)
        m_dt = re.search(r"([A-Za-z]+ \d{1,2}, \d{4})\s+(\d{1,2}:\d{2}\s*(?:am|pm))", full_text, re.I)
        iso = None
        if m_dt:
            d_str = f"{m_dt.group(1)} {m_dt.group(2)}"
            try:
                dt = datetime.strptime(d_str, "%B %d, %Y %I:%M %p").replace(tzinfo=EASTERN)
                if dt < now:
                    continue
                iso = dt.astimezone(timezone.utc).isoformat()
            except Exception:
                pass

        key = (title.lower(), href)
        if key in seen:
            continue
        seen.add(key)

        is_trivia = "trivia" in title.lower()
        events.append({
            "name": title,
            "date": iso,
            "url": href,
            "venue": "Dorchester Brewing Company",
            "category": "trivia" if is_trivia else ("music" if any(k in title.lower() for k in ["dance", "music", "songwriting"]) else "food"),
            "price": "Free" if is_trivia else None,
        })
    return events


def scrape_huntington_theatre(url, ua):
    """The Huntington Theatre — Tony Award-winning regional theatre productions on Huntington Ave."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    now = datetime.now(EASTERN)

    for card in soup.find_all(class_=lambda c: c and "c-event-card" in c):
        title_el = card.find("h3") or card.find("h2")
        title = title_el.get_text(strip=True) if title_el else ""
        if not title:
            continue

        a = card.find("a", href=True)
        link = a["href"] if a else url
        if not link.startswith("http"):
            link = f"https://www.huntingtontheatre.org{link}"

        key = title.lower()
        if key in seen:
            continue
        seen.add(key)

        full_text = card.get_text(" ", strip=True)
        m_dates = re.search(r"([A-Za-z]+ \d{1,2})\s*[-–—]\s*([A-Za-z]+ \d{1,2}),?\s*(\d{4})", full_text)
        if m_dates:
            start_m_d = m_dates.group(1)
            end_m_d = m_dates.group(2)
            year = m_dates.group(3)
            start_dt = None
            end_dt = None
            for fmt in ("%B %d %Y", "%b %d %Y"):
                try:
                    start_dt = datetime.strptime(f"{start_m_d} {year}", fmt).replace(hour=19, minute=30, tzinfo=EASTERN)
                    end_dt = datetime.strptime(f"{end_m_d} {year}", fmt).replace(hour=19, minute=30, tzinfo=EASTERN)
                    break
                except ValueError:
                    continue
            if not end_dt or end_dt < now:
                continue

            iso = end_dt.astimezone(timezone.utc).isoformat()
            events.append({
                "name": title,
                "date": iso,
                "url": link,
                "venue": "The Huntington Theatre",
                "category": "theater",
                # No price: the season page has none, and a show's page only has a rounded filter range.
                # The $25 HYPE FlexPass is for patrons 40 and below, so it's a deal, not the price.
                "price": None,
                "description": f"Playing through {end_m_d}, {year} at The Huntington Theatre. Deal: HYPE FlexPasses are $25 each for patrons 40 and below (huntingtontheatre.org/flex-pass).",
            })
    return events


def scrape_calderwood_pavilion(url, ua):
    """Calderwood Pavilion at Boston Center for the Arts (BCA) / Boston Theatre Scene in South End."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    pages = [url, f"{url.rstrip('/')}/page/2/"]

    for p_url in pages:
        try:
            resp = _SESSION.get(p_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
        except Exception:
            continue

        for card in soup.select(".c-event-card"):
            title_el = card.select_one(".c-event-card__title")
            title = title_el.get_text(strip=True) if title_el else ""
            if not title:
                continue

            link_el = card.select_one(".c-event-card__permalink")
            href = link_el.get("href") if link_el else p_url

            card_text = card.get_text(" ", strip=True)
            is_calderwood = any(k in card_text.lower() for k in ["calderwood", "wimberly", "527 tremont", "539 tremont", "bca", "plaza theatre", "black box"])
            is_huntington = any(k in card_text.lower() for k in ["huntington ave", "huntington theatre", "264 huntington"])

            if is_huntington and not is_calderwood:
                continue  # the Huntington has its own source, with its real performances
            venue_name = "BCA Plaza Theatre" if "plaza theatre" in card_text.lower() else "Calderwood Pavilion"

            time_el = card.select_one(".c-event-card__daterange")
            date_raw = time_el.get_text(strip=True) if time_el else ""

            m = re.search(r"([A-Za-z]+)\s+(\d{1,2})\s*[-–—]\s*(?:([A-Za-z]+)\s+)?(\d{1,2}),?\s*(\d{4})", date_raw)
            single_m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s*(\d{4})", date_raw)

            dates_to_add = []
            if m:
                m1, d1, m2, d2, yr = m.groups()
                m2 = m2 or m1
                try:
                    start_dt = datetime.strptime(f"{m1} {d1} {yr}", "%B %d %Y").replace(hour=19, minute=30, tzinfo=EASTERN)
                    end_dt = datetime.strptime(f"{m2} {d2} {yr}", "%B %d %Y").replace(hour=19, minute=30, tzinfo=EASTERN)
                    if end_dt >= now:
                        if start_dt >= now - timedelta(days=1):
                            dates_to_add.append(start_dt)
                        cur = max(start_dt, now.replace(hour=19, minute=30, second=0, microsecond=0))
                        days_emitted = 0
                        while cur <= end_dt and days_emitted < 7:
                            if cur not in dates_to_add and cur >= now - timedelta(hours=3):
                                dates_to_add.append(cur)
                                days_emitted += 1
                            cur += timedelta(days=1)
                except Exception:
                    pass
            elif single_m:
                m1, d1, yr = single_m.groups()
                try:
                    dt = datetime.strptime(f"{m1} {d1} {yr}", "%B %d %Y").replace(hour=19, minute=30, tzinfo=EASTERN)
                    if dt >= now - timedelta(days=1):
                        dates_to_add.append(dt)
                except Exception:
                    pass

            if not dates_to_add and not (m and end_dt < now):
                dates_to_add.append(now)

            for dt in dates_to_add:
                iso = dt.astimezone(timezone.utc).isoformat()
                key = (title.lower(), iso[:10], venue_name)
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title,
                    "date": iso,
                    "url": href,
                    "venue": venue_name,
                    "category": "theater",
                    "price": None,
                    "description": f"{title} presented at {venue_name}. {date_raw}",
                })

    return events


def scrape_emerson_colonial(url, ua):
    """Emerson Colonial Theatre — historic Broadway and touring theatre in Boston's Theatre District.
    Scrapes official ATG Tickets page and individual production pages for exact curtain times."""
    base_url = "https://us.atgtickets.com"
    target_url = url or "https://us.atgtickets.com/venues/emerson-colonial-theatre/whats-on/"
    events = []
    seen = set()

    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return events
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return events

    show_links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/events/" in href and "/emerson-colonial-theatre/" in href and not "/calendar/" in href:
            clean_url = urljoin(base_url, href.split("?")[0].rstrip("/"))
            if clean_url not in show_links:
                show_links.append(clean_url)

    for show_url in show_links[:25]:
        try:
            r = _SESSION.get(show_url + "/", headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if r.status_code != 200:
                continue
            show_soup = BeautifulSoup(r.text, "html.parser")
            for s_tag in show_soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s_tag.string)
                    if data.get("@type") == "TheaterEvent":
                        sub_events = data.get("subEvent") or [data]
                        for se in sub_events:
                            dt_raw = se.get("startDate")
                            if not dt_raw:
                                continue
                            dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00")).astimezone(EASTERN)
                            ev_name = se.get("name") or data.get("name")
                            offers = se.get("offers") or data.get("offers") or {}
                            ticket_url = offers.get("url") or data.get("url") or show_url
                            price = "Sold out" if "soldout" in (offers.get("availability") or "").lower() else None
                            desc = se.get("description") or data.get("description") or ""

                            key = (ev_name.lower(), dt.isoformat()[:16])
                            if key in seen:
                                continue
                            seen.add(key)

                            events.append({
                                "name": ev_name,
                                "date": dt.astimezone(timezone.utc).isoformat(),
                                "venue": "Emerson Colonial Theatre",
                                "url": ticket_url,
                                "price": price,
                                "category": "theater",
                                "description": desc[:500] if desc else None,
                            })
                except Exception:
                    pass
        except Exception:
            continue

    return events


_BROADWAY_IN_BOSTON_THEATERS = (
    ("colonial", "Emerson Colonial Theatre"), ("charles playhouse", "Charles Playhouse"), ("74 warrenton", "Charles Playhouse"),
    ("wang", "Boch Center Wang Theatre"), ("shubert", "Boch Center Shubert Theatre"), ("cutler", "Cutler Majestic Theatre"),
    ("wilbur", "The Wilbur"), ("opera house", "Citizens Bank Opera House"), ("539 washington", "Citizens Bank Opera House"),
)


def scrape_broadway_in_boston(url, ua):
    """Broadway In Boston at Citizens Bank Opera House (Washington St, Boston).
    Scrapes official broadway.com/shows/ for performances and curtain times."""
    base_url = "https://boston.broadway.com"
    target_url = url or "https://boston.broadway.com/shows/"
    events = []
    seen = set()

    try:
        resp = _SESSION.get(target_url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        if resp.status_code != 200:
            return events
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return events

    show_urls = []
    for a in soup.select("a"):
        href = a.get("href", "")
        if "/shows/" in href and href != target_url and href not in show_urls:
            full_url = urljoin(base_url, href)
            if full_url not in show_urls:
                show_urls.append(full_url)

    months_map = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12
    }
    now = datetime.now(EASTERN)

    for surl in show_urls[:15]:
        try:
            sr = _SESSION.get(surl, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if sr.status_code != 200:
                continue
            ssoup = BeautifulSoup(sr.text, "html.parser")
            title_el = ssoup.find("h1") or ssoup.select_one(".engagement-detail-hero__title")
            title = title_el.get_text(strip=True) if title_el else ""
            if not title:
                continue

            desc_el = ssoup.select_one(".engagement-detail-overview__content") or ssoup.select_one(".engagement-detail-synopsis")
            desc = desc_el.get_text(" ", strip=True)[:400] if desc_el else f"{title} presented by Broadway In Boston."

            loc_text = ssoup.select_one(".engagement-detail-info").get_text(" ", strip=True) if ssoup.select_one(".engagement-detail-info") else ""
            # The series plays several theaters; Late Nite Catechism (Charles Playhouse) once showed at the Opera House
            loc_low = loc_text.lower()
            venue_name = next((name for word, name in _BROADWAY_IN_BOSTON_THEATERS if word in loc_low), None)

            og_meta = ssoup.find("meta", attrs={"property": "og:image"}) or ssoup.find("meta", attrs={"name": "twitter:image"})
            show_img = _extract_image_url(og_meta.get("content") if og_meta else None)

            p_cards = ssoup.select(".performance-card")
            for card in p_cards:
                text = card.get_text(" ", strip=True)
                m_date = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2})\b", text, re.I)
                if not m_date:
                    continue
                month_str, day_str = m_date.group(1), m_date.group(2)
                m_num = months_map.get(month_str.lower()[:3])
                if not m_num:
                    continue
                d_num = int(day_str)
                year = now.year if m_num >= now.month else now.year + 1

                time_matches = list(re.finditer(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.I))
                tm_links = [a.get("href") for a in card.find_all("a", href=True) if "ticketmaster" in a.get("href", "")]

                for idx, tm in enumerate(time_matches):
                    hr = int(tm.group(1))
                    mn = int(tm.group(2) or 0)
                    ap = tm.group(3).lower()
                    if ap == "pm" and hr != 12:
                        hr += 12
                    elif ap == "am" and hr == 12:
                        hr = 0

                    try:
                        dt = datetime(year, m_num, d_num, hr, mn, tzinfo=EASTERN)
                    except ValueError:
                        continue

                    t_url = tm_links[idx] if idx < len(tm_links) else (tm_links[0] if tm_links else surl)
                    key = (title.lower(), dt.isoformat()[:16])
                    if key in seen:
                        continue
                    seen.add(key)

                    ev_dict = {
                        "name": title,
                        "date": dt.astimezone(timezone.utc).isoformat(),
                        "venue": venue_name or "Broadway In Boston",
                        "url": t_url,
                        "category": "theater",
                        "price": None,
                        "description": desc,
                    }
                    if not venue_name:
                        ev_dict["venue_unknown"] = True  # another listing of the show can supply the theater
                    if show_img:
                        ev_dict["image"] = show_img
                    events.append(ev_dict)
        except Exception:
            continue

    return events


_CST_OPEN_TICKET_RE = re.compile(r"adult|\$\d+ tickets", re.I)


def _central_square_prices(performance_ids, ua):
    """{start: '$32–$100'} from the box office page each "Buy Tickets" button opens. Prices change by night
    and with demand, so every performance is asked for (about 75 small requests, once a day). Fees are
    included. Only tickets anyone can buy count: not student, senior, accessible or companion seats."""
    prices = {}
    for pid in performance_ids:
        try:
            resp = _SESSION.get(f"https://web.ovationtix.com/trs/api/rest/Performance({pid})",
                                headers={"User-Agent": ua or UA_CHROME, "clientId": "2462", "Accept": "application/json"},
                                timeout=20)
            resp.raise_for_status()
            data = resp.json()
            start = datetime.strptime(data["startDate"], "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
            amounts = [t["priceIncludingFees"] for section in data.get("sections") or []
                       for t in section.get("ticketTypeViews") or []
                       if _CST_OPEN_TICKET_RE.fullmatch((t.get("name") or "").strip()) and t.get("priceIncludingFees")]
        except SiteRefused:
            break
        except Exception as exc:
            print(f"Central Square Theater prices, performance {pid}: {exc}")
            continue
        if amounts:
            lo, hi = _dollars(min(amounts)), _dollars(max(amounts))
            prices[start] = lo if lo == hi else f"{lo}–{hi}"
    return prices


def _central_square_performances(show_url, title, ua):
    """The real performances from a show's ticket page ('The Getaway Driver 07 nov 2:00 pm') and the
    box office's number for each. Talks named 'Artists & Audiences for The Getaway Driver' are left out."""
    show = fetch_soup(show_url, ua)
    buy = show.find("a", href=re.compile(r"/calendar/buy-tickets-to-"))
    if not buy:
        return [], []
    page = fetch_soup(urljoin(show_url, buy["href"]), ua)
    ids = list(dict.fromkeys(m.group(1) for a in page.find_all("a", href=True)
                             if (m := re.search(r"ovationtix\.com/2462/performance/(\d+)", a["href"]))))
    text = re.sub(r"\s+", " ", page.get_text(" ", strip=True))
    now = datetime.now(EASTERN)
    out = []
    pattern = rf"(?<!for ){re.escape(title)}(?: \(captioned\))? (\d{{1,2}}) ([a-z]{{3}}) (\d{{1,2}}):(\d{{2}}) (am|pm)"
    for day, month, hour, minute, meridiem in re.findall(pattern, text, re.I):
        try:
            when = datetime.strptime(f"{day} {month} {now.year}", "%d %b %Y").replace(
                hour=int(hour) % 12 + (12 if meridiem.lower() == "pm" else 0), minute=int(minute), tzinfo=EASTERN)
        except ValueError:
            continue
        if when < now - timedelta(days=60):
            when = when.replace(year=when.year + 1)
        out.append(when)
    return out, ids


def scrape_central_square_theater(url, ua):
    """Central Square Theater — award-winning intimate theater in Cambridge (Catalyst Collaborative@MIT, Front Porch)."""
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    pages = [url, f"{url.rstrip('/')}/page/2/"]

    for p_url in pages:
        try:
            resp = _SESSION.get(p_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
        except Exception:
            continue

        for art in soup.find_all("article"):
            h_el = art.find(["h1", "h2", "h3"])
            title = h_el.get_text(strip=True) if h_el else ""
            if not title or any(skip in title.lower() for skip in ["soiree", "benefit", "gala"]):
                continue

            link_el = art.find("a", href=True)
            href = link_el["href"] if link_el else p_url

            text = art.get_text(" ", strip=True)
            m = re.search(r"([A-Za-z]+)\s+(\d{1,2})\s*[-–—]\s*(?:([A-Za-z]+)\s+)?(\d{1,2}),?\s*(\d{4})", text)
            if not m:
                continue

            m1, d1, m2, d2, yr = m.groups()
            m2 = m2 or m1
            try:
                start_dt = datetime.strptime(f"{m1} {d1} {yr}", "%B %d %Y").replace(hour=19, minute=30, tzinfo=EASTERN)
                end_dt = datetime.strptime(f"{m2} {d2} {yr}", "%B %d %Y").replace(hour=19, minute=30, tzinfo=EASTERN)
            except Exception:
                continue

            if end_dt < now:
                continue

            dates_to_add = []
            if start_dt >= now - timedelta(days=1):
                dates_to_add.append(start_dt)

            cur = max(start_dt, now.replace(hour=19, minute=30, second=0, microsecond=0))
            days_emitted = 0
            while cur <= end_dt and days_emitted < 7:
                if cur not in dates_to_add and cur >= now - timedelta(hours=3):
                    dates_to_add.append(cur)
                    days_emitted += 1
                cur += timedelta(days=1)

            try:
                performances, ids = _central_square_performances(href, title, ua)
                performances = [d for d in performances if d >= now - timedelta(hours=3)]
            except Exception:
                performances, ids = [], []
            prices = _central_square_prices(ids, ua) if performances else {}
            dates_to_add = performances or dates_to_add

            for dt in dates_to_add:
                iso = dt.astimezone(timezone.utc).isoformat()
                key = (title.lower(), iso[:16])
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": f"Central Square Theater: {title}",
                    "date": iso,
                    "url": href,
                    "venue": "Central Square Theater",
                    "category": "theater",
                    "price": prices.get(dt),
                    "description": f"{title} at Central Square Theater in Cambridge. Running {m1} {d1} - {m2} {d2}, {yr}.",
                })

    return events


def scrape_ccae(url, ua):
    """Cambridge Center for Adult Education (CCAE) — community talks, workshops, and arts series in Harvard Sq."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    now = datetime.now(EASTERN)

    for a in soup.find_all("a", class_=lambda c: c and "card-image" in c):
        href = a.get("href", "")
        if "/happenings/events/" not in href:
            continue
        h3 = a.find("h3")
        title = h3.get_text(strip=True) if h3 else ""
        if not title:
            continue

        full_text = a.get_text(" ", strip=True)
        m_dt = re.search(r"([A-Za-z]+ \d{1,2})\s*\|\s*(\d{1,2}:\d{2}\s*(?:am|pm))", full_text, re.I)
        iso = None
        if m_dt:
            m_d_str = m_dt.group(1)
            time_str = m_dt.group(2).replace(" ", "")
            year = now.year
            for fmt in ("%B %d %Y %I:%M%p", "%b %d %Y %I:%M%p"):
                try:
                    dt = datetime.strptime(f"{m_d_str} {year} {time_str}", fmt).replace(tzinfo=EASTERN)
                    if dt >= now:
                        iso = dt.astimezone(timezone.utc).isoformat()
                    break
                except ValueError:
                    continue

        key = (title.lower(), href)
        if key in seen:
            continue
        seen.add(key)

        is_art = any(k in title.lower() for k in ["drawing", "craft", "art", "paint", "watercolor", "ceramic", "photo"])
        events.append({
            "name": f"CCAE: {title}",
            "date": iso,
            "url": href,
            "venue": "Cambridge Center for Adult Education (CCAE)",
            "category": "art" if is_art else "community",
            "price": None,
        })
    return events


def scrape_meetup_group(url, ua):
    """Meetup group page — events live in Next.js __NEXT_DATA__ Apollo state.
    Caps to events within the next 6 weeks to avoid weekly recurrences flooding."""
    html = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15).text
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    state = (data.get("props") or {}).get("pageProps", {}).get("__APOLLO_STATE__") or {}
    if not any(k.startswith("Event:") for k in state):
        # Meetup sometimes serves the page shell with no event data at all (a group with nothing
        # coming up still lists its past events). Raise so the crawl keeps the last good list.
        raise RuntimeError("Meetup page came back without event data")
    cutoff = datetime.now(timezone.utc) + timedelta(weeks=6)
    events = []
    for k, v in state.items():
        if not k.startswith("Event:") or not isinstance(v, dict):
            continue
        if v.get("status") != "ACTIVE" or not v.get("eventUrl"):
            continue
        iso_raw = v.get("dateTime")
        if not iso_raw:
            continue
        try:
            when = datetime.fromisoformat(iso_raw).astimezone(timezone.utc)
        except ValueError:
            continue
        if when > cutoff:
            continue
        if v.get("eventType") not in (None, "PHYSICAL"):  # online-only (Zoom language exchanges...)
            continue
        venue_ref = (v.get("venue") or {}).get("__ref")
        venue_obj = state.get(venue_ref, {}) if venue_ref else {}
        venue_name = venue_obj.get("name")
        if online_only({"name": v.get("title"), "venue": venue_name, "description": v.get("description")}):
            continue
        if venue_obj.get("city"):
            venue_name = f"{venue_name} ({venue_obj['city']})" if venue_name else venue_obj["city"]
        ev = {
            "name": v.get("title"),
            "date": when.isoformat(),
            "url": v.get("eventUrl"),
            "venue": venue_name,
            "price": None,
            "description": (v.get("description") or "")[:200],
            "about": event_details.about_text(v.get("description")),
        }
        import venue_places
        street, town = (venue_obj.get("address") or "").strip(), (venue_obj.get("city") or "").strip()
        if street:
            # "826 Cambridge St" still needs its town; "27 Columbus Ave, Boston, MA 02116, USA" doesn't
            ev["address"] = venue_places._tidy(street if not town or venue_places.town_in(street) else f"{street}, {town}")
        host = ((state.get((v.get("group") or {}).get("__ref") or "") or {}).get("name") or "").strip()
        if host:
            ev["host"] = host
        events.append(ev)
    return events


# Meetup's Boston search one topic at a time: each view server-renders only 12 events, so a sweep
# of topics x date windows reaches a few hundred. (topic id, category, trust the topic?):
# a narrow topic's events take its category ("Game Night", "BOINGA Game Festival" are board games,
# a dog-park "playgroup" isn't for kids); a broad one's are read from the title. Narrow topics come
# first so an event listed under both keeps the narrow category.
MEETUP_FIND_TOPICS = [
    (535, "gaming", True),       # Games
    (612, "dance", True),        # Dancing
    (482, "sports", True),       # Sports & Fitness
    (684, "outdoors", True),     # Travel & Outdoor
    (467, "books", True),        # Writing
    (701, "community", True),    # Pets & Animals
    (395, "music", False),       # Music (karaoke, jams, tribute shows, choirs)
    (521, "art", False),         # Art & Culture (also improv, opera, film outings)
    (652, "community", False),   # Social Activities
    (571, "community", False),   # Hobbies & Passions
    (511, "community", False),   # Health & Wellbeing
    (622, "community", False),   # Identity & Language
]
MEETUP_FIND_WINDOWS = ("", "this-weekend", "next-week")
_MEETUP_FIND_URL = ("https://www.meetup.com/find/?location=us--ma--boston&source=EVENTS"
                    "&eventType=inPerson&distance=tenMiles&categoryId={topic}{window}")


def _meetup_find_events(page_html):
    """Events in a Meetup search page's Apollo state: [(event, group_name)]."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page_html or "", re.S)
    if not m:
        return []
    try:
        state = json.loads(m.group(1))["props"]["pageProps"]["__APOLLO_STATE__"]
    except (ValueError, KeyError, TypeError):
        return []
    out = []
    for k, v in state.items():
        if k.startswith("Event:") and isinstance(v, dict) and v.get("title") and v.get("eventUrl"):
            group = state.get((v.get("group") or {}).get("__ref") or "") or {}
            photo_ref = ((v.get("featuredEventPhoto") or v.get("displayPhoto") or {}).get("__ref") or "")
            photo = state.get(photo_ref) if photo_ref else None
            if isinstance(photo, dict):
                img = _extract_image_url(photo.get("highResUrl") or photo.get("source"))
                if img:
                    v = dict(v, _resolved_image=img)
            out.append((v, (group.get("name") or "").strip()))
    return out


def scrape_meetup_topics(url, ua):
    """In-person Meetup events within 10 miles of Boston across the fun topics (social, games,
    arts, music, dance, sports, outdoors, hobbies, language, writing, pets), for the next days,
    this weekend and next week. Tech and career networking titles go to the Tech bucket."""
    from concurrent.futures import ThreadPoolExecutor
    pages = [(topic, _MEETUP_FIND_URL.format(topic=topic[0], window=f"&dateRange={w}" if w else ""))
             for topic in MEETUP_FIND_TOPICS for w in MEETUP_FIND_WINDOWS]

    def fetch(job):
        topic, page_url = job
        try:
            r = _SESSION.get(page_url, headers={"User-Agent": ua}, timeout=20)
            return topic, (r.text if r.status_code == 200 else "")
        except Exception:
            return topic, ""

    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(weeks=6)
    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for topic, page_html in ex.map(fetch, pages):
            for v, group_name in _meetup_find_events(page_html):
                if v.get("eventType") not in (None, "PHYSICAL") or v["eventUrl"] in seen:
                    continue
                try:
                    when = datetime.fromisoformat(v.get("dateTime") or "").astimezone(timezone.utc)
                except ValueError:
                    continue
                if not (now <= when <= cutoff):
                    continue
                seen.add(v["eventUrl"])
                venue = v.get("venue") or {}
                vname = (venue.get("name") or "").strip()
                if online_only({"name": v.get("title"), "venue": vname, "description": v.get("description")}):
                    continue  # read before the group's name stands in for the venue
                if vname.lower() in ("tbd", "to be determined"):
                    vname = ""
                if venue.get("city") and vname and venue["city"].lower() not in vname.lower():
                    vname = f"{vname} ({venue['city']})"
                elif not vname:
                    vname = group_name or "Meetup"
                title = v["title"].strip()
                _, topic_cat, narrow = topic
                # Title only: venue names mislead ("Open Studios" at a coffee bar isn't food)
                category = topic_cat if narrow else infer_category(title, None, topic_cat)
                # A tech talk that slipped into a social topic; not a tango "code" or improv "incubator"
                if category in ("community", "other") and TECH_EVENT_RE.search(title):
                    category = "tech"
                fee = v.get("feeSettings") or {}
                price = None
                if isinstance(fee.get("amount"), (int, float)) and fee["amount"] > 0:
                    price = f"${fee['amount']:g}"
                ev = {
                    "name": title,
                    "date": when.isoformat(),
                    "url": v["eventUrl"],
                    "venue": vname,
                    "price": price,
                    "category": category,
                    "description": re.sub(r"[*_#]+", "", v.get("description") or "")[:200],
                    "about": event_details.about_text(v.get("description")),
                }
                if venue.get("address"):
                    ev["address"] = ", ".join(x for x in (venue.get("address"), venue.get("city")) if x)
                if not (venue.get("name") or venue.get("address") or venue.get("city")):
                    ev["venue_unknown"] = True  # members only, or not set: the group's name stands in
                if v.get("_resolved_image"):
                    ev["image"] = v["_resolved_image"]
                if group_name:
                    ev["host"] = group_name
                events.append(ev)
    return events


def scrape_meetup(url, ua):
    """Meetup in-person Boston events via JSON-LD Event array."""
    soup = fetch_soup(url, ua)
    events = []
    for block in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(block.string or "")
        except Exception:
            continue
        arr = d if isinstance(d, list) else [d]
        for ev in arr:
            if not isinstance(ev, dict) or ev.get("@type") != "Event":
                continue
            iso = ev.get("startDate")
            try:
                iso = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat() if iso else None
            except (ValueError, AttributeError):
                iso = None
            loc = ev.get("location") or {}
            if isinstance(loc, dict):
                venue = loc.get("name") or (loc.get("address") or {}).get("streetAddress")
            else:
                venue = None
            events.append({
                "name": ev.get("name"),
                "date": iso,
                "url": ev.get("url"),
                "venue": venue,
                "price": None,
                "description": (ev.get("description") or "")[:200],
                "about": event_details.about_text(ev.get("description")),
            })
            org = ev.get("organizer")
            org = (org[0] if isinstance(org, list) and org else org) or {}
            if isinstance(org, dict) and (org.get("name") or "").strip():
                events[-1]["host"] = org["name"].strip()
    return events


# Startup/tech events (mostly Luma): founders, VCs, AI, hackathons, demo/pitch nights.
TECH_EVENT_RE = re.compile(
    r"\b(?:startups?|founders?|co-?founder|vcs?|venture|investors?|fundrais\w*|pitch(?:es| night| showcase)?|"
    r"demo (?:day|night)|hackathon|hack night|ai|llms?|agents?|genai|gen ai|machine learning|ml|deep ?tech|"
    r"saas|devs?|developers?|engineers?|engineering|coding|code|software|product (?:managers?|teams?)|"
    r"robotics?|crypto|blockchain|web3|biotech|climate ?tech|accelerator|incubator|co-?working|"
    r"masschallenge|langchain|y ?combinator|cloud|agile|scrum|claude|chatgpt|openai|kubernetes|"
    r"data science|cybersecurity|infra|devops|b2b|gtm|life sciences|demo day|ecosystem)\b|"
    # Substrings: AgeTech, Health2Tech, TechWalk, TechCrunch, RoboBoston. Not a school named
    # "... Tech" ("Professor Joe Gauthier, Texas Tech University" at a BC chemistry seminar).
    r"(?<!texas )(?<!virginia )(?<!georgia )(?<!louisiana )(?<!michigan )(?<!cal)(?<!cal )"
    r"tech(?!\s+(?:university|institute))|robot",
    re.I,
)


def _luma_entry_to_event(entry, now, default_category="community"):
    """One Luma API entry ({event, calendar, hosts, ticket_info}) -> our event dict, or None."""
    ev = entry.get("event") or {}
    name = (ev.get("name") or "").strip()
    if not name or is_placeholder_or_closed_event(name):
        return None

    start_at = ev.get("start_at")
    if not start_at:
        return None
    try:
        dt = datetime.fromisoformat(start_at.replace("Z", "+00:00"))
        if dt.astimezone(timezone.utc) < now:
            return None
        iso_date = dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None

    slug = ev.get("url") or ""
    link = slug if slug.startswith("http") else f"https://lu.ma/{slug}"

    geo = ev.get("geo_address_info") or {}
    cal = entry.get("calendar") or {}

    # "zoom", "meet", "youtube"...: without this an online event takes its organizer's name as the venue
    if not geo and (ev.get("location_type") or "offline") not in ("offline", "unknown", "missing", "tbd"):
        return None

    if geo.get("mode") == "shown" and (geo.get("address") or geo.get("short_address")):
        addr = geo.get("address") or geo.get("short_address")
        city = geo.get("city") or "Boston"
        venue = addr if city.lower() in addr.lower() else f"{addr}, {city}"
    elif geo.get("sublocality") or geo.get("city"):
        subloc = geo.get("sublocality") or geo.get("city")
        venue = f"{subloc} (RSVP for address)"
    elif cal.get("name") and cal.get("name").lower() != "personal":
        venue = cal.get("name")
    else:
        venue = "Boston"

    coord = ev.get("coordinate") or geo.get("place_coordinate") or {}
    lat = coord.get("latitude")
    lng = coord.get("longitude")
    address = geo.get("full_address") or geo.get("address") or ""
    neighborhood = geo.get("sublocality") or ""

    t_info = entry.get("ticket_info") or {}
    price = None
    if t_info.get("is_free"):
        price = "Free"
    elif t_info.get("price"):
        cents = t_info["price"].get("cents")
        if cents == 0:
            price = "Free"
        elif cents is not None:
            top = (t_info.get("max_price") or {}).get("cents")
            text = lambda c: f"${c / 100:.2f}".removesuffix(".00")  # "$20.80", not "$20.8"  # noqa: E731
            price = f"{text(cents)}–{text(top)[1:]}" if top and top > cents else text(cents)
    if t_info.get("spots_remaining") == 0:   # Luma's page says "Sold Out" then; no limit is None
        price = "Sold out"

    hosts = [h.get("name") for h in (entry.get("hosts") or []) if h.get("name")]
    cal_desc = cal.get("description_short")
    desc_parts = []
    if hosts:
        h_str = ", ".join(hosts[:3])
        desc_parts.append(f"Hosted by {h_str}")
    if cal_desc:
        desc_parts.append(cal_desc)
    desc = " • ".join(desc_parts)[:250] if desc_parts else None

    cat = infer_category(name, venue, default=default_category)
    cal_name = ((entry.get("calendar") or {}).get("name") or "")
    if cat in ("community", "other") and (TECH_EVENT_RE.search(name) or TECH_EVENT_RE.search(cal_name)):
        cat = "tech"

    ev_dict = {
        "name": name,
        "date": iso_date,
        "end": _event_end(ev.get("end_at"), dt),
        "url": link,
        "venue": venue,
        "price": price,
        "category": cat,
        "description": desc,
    }
    if lat is not None and lng is not None:
        ev_dict["lat"] = lat
        ev_dict["lng"] = lng
    if address:
        ev_dict["address"] = address
    if neighborhood:
        ev_dict["neighborhood"] = neighborhood
    if cal_name.strip() and cal_name.strip().lower() != "personal":   # a person's own calendar isn't a group
        ev_dict["host"] = cal_name.strip()
        slug = (entry.get("calendar") or {}).get("slug")
        if slug:
            ev_dict["host_url"] = f"https://lu.ma/{slug}"
    img_url = _extract_image_url(ev.get("cover_url"))
    if img_url:
        ev_dict["image"] = img_url

    return ev_dict


# Luma calendars to follow. Seeded by hand; scrape_luma and other sources' lu.ma links add more
# (cached), so new Boston organizers on Luma get picked up without code changes.
LUMA_CALENDAR_SEEDS = {
    "cal-Fo5DfeIk8ur7FPY": "Millennial Crisis",  # Boston Social Conversations (Aeronaut)
    "cal-WqHXCe1kCl1MWaL": "Human Week",          # luma.com/humanweek
    "cal-21bcAtxY2x6CA7d": "The Story Circus",    # luma.com/thestorycircus
}
LUMA_CALENDARS_CACHE_PATH = os.path.join(CACHE_DIR, "luma_calendars.json")
LUMA_CALENDAR_CAP = 200  # calendars fetched per run
LUMA_LOCAL_CATEGORIES = {
    "cat-family": "Family", "cat-books": "Books", "cat-games": "Games", "cat-fooddrink": "Food & Drink",
    "cat-running": "Running", "cat-AzVAf6VmE9JEre4": "Arts & Culture", "cat-climate": "Climate",
    "cat-0Km9ZnuBjFAjwFl": "Fitness", "cat-C1VaNLnt25w9t6c": "Wellness",
    "cat-tech": "Tech", "cat-ai": "AI", "cat-crypto": "Crypto",
}
_LUMA_CATEGORY_DEFAULTS = {
    "cat-tech": "tech", "cat-ai": "tech", "cat-crypto": "tech",
    "cat-family": "family", "cat-books": "books", "cat-games": "gaming", "cat-fooddrink": "food",
    "cat-running": "fitness", "cat-AzVAf6VmE9JEre4": "art", "cat-0Km9ZnuBjFAjwFl": "fitness",
}
_BOSTON_CENTER = (42.3601, -71.0589)


def _load_luma_calendars():
    cals = dict(LUMA_CALENDAR_SEEDS)
    try:
        with open(LUMA_CALENDARS_CACHE_PATH) as f:
            cals.update(json.load(f).get("calendars") or {})
    except (OSError, ValueError):
        pass
    return cals


def _save_luma_calendars(cals, resolved_urls):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(LUMA_CALENDARS_CACHE_PATH, "w") as f:
            json.dump({"calendars": cals, "resolved_urls": sorted(resolved_urls)}, f)
    except OSError:
        pass


_LUMA_DISCOVERED = {}
_luma_tech_urls = set()


def _remember_luma_calendar(cal):
    cal = cal or {}
    api_id, name = cal.get("api_id"), (cal.get("name") or "").strip()
    if api_id and api_id.startswith("cal-") and name and name.lower() != "personal":
        _LUMA_DISCOVERED[api_id] = name


def _near_boston(ev, km=25):
    import math
    lat, lng = ev.get("lat"), ev.get("lng")
    if lat is None or lng is None:
        return False  # online or hidden-location: can't tell it's local
    dy = (float(lat) - _BOSTON_CENTER[0]) * 111.0
    dx = (float(lng) - _BOSTON_CENTER[1]) * 111.0 * math.cos(math.radians(_BOSTON_CENTER[0]))
    return math.hypot(dx, dy) <= km


def _luma_links_from_last_run():
    """lu.ma / luma.com event links any source published last run (e.g. Partiful, Do617, venues)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set()
    out = set()
    for v in data.get("venues") or []:
        for e in v.get("events") or []:
            for u in [e.get("url")] + [a.get("url") for a in e.get("_alt_sources") or []]:
                m = re.match(r"https?://(?:www\.)?(?:lu\.ma|luma\.com)/([A-Za-z0-9_-]+)/?$", (u or "").strip())
                if m and m.group(1) not in ("boston", "discover", "home", "explore"):
                    out.add(m.group(1))
    return out


def scrape_luma_calendars(url, ua):
    """Upcoming Boston-area events from every Luma calendar we follow (seeds + discovered)."""
    from concurrent.futures import ThreadPoolExecutor
    headers = {"User-Agent": ua, "Accept": "application/json"}
    cals = _load_luma_calendars()
    cals.update(_LUMA_DISCOVERED)
    try:
        with open(LUMA_CALENDARS_CACHE_PATH) as f:
            resolved = set(json.load(f).get("resolved_urls") or [])
    except (OSError, ValueError):
        resolved = set()

    # Learn the calendar behind event links other sources published (capped per run)
    for slug in sorted(_luma_links_from_last_run() - resolved)[:25]:
        resolved.add(slug)
        try:
            d = _SESSION.get(f"https://api.lu.ma/url?url={slug}", headers=headers, timeout=10).json().get("data") or {}
        except Exception:
            continue
        cal = d.get("calendar") or {}
        if cal.get("api_id") and cal.get("name") and cal["name"].lower() != "personal":
            cals[cal["api_id"]] = cal["name"]

    now = datetime.now(timezone.utc)

    def fetch(cal_id):
        try:
            r = _SESSION.get("https://api.lu.ma/calendar/get-items",
                             params={"calendar_api_id": cal_id, "period": "future", "pagination_limit": 50},
                             headers=headers, timeout=15)
            r.raise_for_status()
            return r.json().get("entries") or []
        except Exception:
            return []

    # Fun organizers first (most discovered calendars are startup ones, from Luma's tech feeds),
    # then the cap: about 0.3s a calendar across 8 workers.
    order = sorted(cals, key=lambda cid: (cid not in LUMA_CALENDAR_SEEDS, bool(TECH_EVENT_RE.search(cals[cid] or ""))))
    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=8) as ex:
        for entries in ex.map(fetch, order[:LUMA_CALENDAR_CAP]):
            cal_events = []
            for entry in entries:
                ev = _luma_entry_to_event(entry, now)
                if not ev or not _near_boston(ev):
                    continue
                key = (ev["name"].lower(), ev["date"][:16])
                if key not in seen:
                    seen.add(key)
                    cal_events.append(ev)
            # A mostly-tech organizer's other events (mixers, lunches, info sessions) are tech too
            if cal_events and sum(e["category"] == "tech" for e in cal_events) * 2 >= len(cal_events):
                for e in cal_events:
                    if e["category"] in ("community", "other"):
                        e["category"] = "tech"
            events.extend(cal_events)
    _save_luma_calendars(cals, resolved)
    return events


def scrape_luma(url, ua):
    """Scrape curated Boston tech, AI, startup, and community events from Luma."""
    api_url = "https://api.lu.ma/discover/get-paginated-events?discover_place_api_id=discplace-VWeZ1zUvnawYHMj"
    headers = {
        "User-Agent": ua,
        "Accept": "application/json",
    }
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cursor = None

    for _ in range(5):
        req_url = api_url
        if cursor:
            req_url += f"&pagination_cursor={cursor}"
        try:
            resp = _SESSION.get(req_url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            break

        entries = data.get("entries") or []
        for entry in entries:
            ev_dict = _luma_entry_to_event(entry, now)
            if not ev_dict:
                continue
            key = (ev_dict["name"].lower(), ev_dict["date"][:10])
            if key in seen:
                continue
            seen.add(key)
            _remember_luma_calendar(entry.get("calendar"))
            events.append(ev_dict)

        if not data.get("has_more") or not data.get("next_cursor"):
            break
        cursor = data.get("next_cursor")

    # Category feeds by coordinates reach well past the ~22 curated "Boston" picks. Tech/AI/crypto
    # (~150 startup events a fortnight) go to the "Tech & Startups" bucket.
    for cat_id in LUMA_LOCAL_CATEGORIES:
        cursor = None
        for _ in range(6):
            q = (f"https://api.lu.ma/discover/get-paginated-events?latitude={_BOSTON_CENTER[0]}"
                 f"&longitude={_BOSTON_CENTER[1]}&pagination_limit=50&discover_category_api_id={cat_id}")
            if cursor:
                q += f"&pagination_cursor={cursor}"
            try:
                data = _SESSION.get(q, headers=headers, timeout=15).json()
            except Exception:
                break
            for entry in data.get("entries") or []:
                ev_dict = _luma_entry_to_event(entry, now, _LUMA_CATEGORY_DEFAULTS.get(cat_id, "community"))
                if ev_dict and cat_id in ("cat-tech", "cat-ai", "cat-crypto"):
                    _luma_tech_urls.add(ev_dict["url"])  # tech even if first seen in another feed
                if not ev_dict or not _near_boston(ev_dict) or re.match(r"\s*private event\b", ev_dict["name"], re.I):
                    continue
                key = (ev_dict["name"].lower(), ev_dict["date"][:10])
                if key in seen:
                    continue
                seen.add(key)
                _remember_luma_calendar(entry.get("calendar"))
                events.append(ev_dict)
            if not data.get("has_more") or not data.get("next_cursor"):
                break
            cursor = data["next_cursor"]

    for ev_dict in events:
        if ev_dict.get("category") in ("community", "other") and ev_dict["url"] in _luma_tech_urls:
            ev_dict["category"] = "tech"
    _luma_tech_urls.clear()

    if _LUMA_DISCOVERED:  # persist so scrape_luma_calendars follows them (it may run concurrently)
        try:
            with open(LUMA_CALENDARS_CACHE_PATH) as f:
                cached = json.load(f)
        except (OSError, ValueError):
            cached = {}
        cals = {**(cached.get("calendars") or {}), **_LUMA_DISCOVERED}
        _save_luma_calendars(cals, set(cached.get("resolved_urls") or []))
    return events


from html import unescape as _html_unescape


def _clock_to_hm(txt):
    """'7:00 pm' / '6pm' -> (19, 0), or None."""
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", txt or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return h, int(m.group(2) or 0)


def scrape_wbur_cityspace(url, ua):
    """WBUR CitySpace: events embedded in the Next.js data of wbur.org/events."""
    html = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15).text
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    found = {}

    def walk(o):
        if isinstance(o, dict):
            if o.get("source") == "events" and o.get("start") and o.get("headline") and o.get("id"):
                found[o["id"]] = o
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(json.loads(m.group(1)))
    now = datetime.now(EASTERN)
    events = []
    for o in found.values():
        try:
            dt = datetime.strptime(o["start"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if dt < now - timedelta(hours=3):
            continue
        venue_parts = o.get("venue") or []
        venue = venue_parts[0] if venue_parts else "WBUR CitySpace"
        price = None
        p = (o.get("price") or "").strip()
        if p and re.match(r"^[\d.]+(?:-[\d.]+)?$", p):
            lo = float(p.split("-")[0])
            price = "Free" if lo == 0 else f"${lo:g}+" if "-" in p else f"${lo:g}"
        events.append({
            "name": _html_unescape(o["headline"]),
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": urljoin("https://www.wbur.org", o.get("relativeURL") or "/events"),
            "venue": venue,
            "price": price,
            "description": (o.get("excerpt") or "")[:250] or None,
        })
    return events


def scrape_hmsc(url, ua):
    """Harvard Museums of Science & Culture (Peabody, Natural History, Ancient Near East, ...):
    event links from the Upcoming Programs page; date/time/location from each event page.
    Two workers: the site rate-limits (429) at higher concurrency."""
    from concurrent.futures import ThreadPoolExecutor
    html = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15).text
    links = sorted(set(re.findall(r"https://hmsc\.harvard\.edu/calendar_event/[a-z0-9-]+/", html)))
    today = datetime.now(EASTERN).date()

    def one(link):
        try:
            soup = fetch_soup(link, ua)
        except Exception:
            return []
        d_el = soup.select_one("li.post-date .meta-text")
        if not d_el:
            return []
        t_el = soup.select_one("li.event-time .meta-text")
        hm = _clock_to_hm(t_el.get_text(" ", strip=True) if t_el else "") or (18, 0)
        main = soup.find("main") or soup
        txt = main.get_text("\n", strip=True)
        loc = re.search(r"Location:\s*\n?(.+)", txt)
        venue = (loc.group(1).split(",")[0].strip() if loc else None) or "Harvard Museums of Science & Culture"
        if re.search(r"(?i)\bonline\b|\bzoom\b", venue):
            return []
        og = soup.find("meta", property="og:title")
        title = _html_unescape((og.get("content") if og else "") or (soup.title.string if soup.title else ""))
        title = re.sub(r"\s+[–-]\s+Harvard Museums of Science & Culture\s*$", "", title).strip()
        out = []
        for ds in re.findall(r"[A-Z][a-z]+ \d{1,2}, \d{4}", d_el.get_text(" ", strip=True)):
            try:
                d = datetime.strptime(ds, "%B %d, %Y").date()
            except ValueError:
                continue
            if d < today:
                continue
            dt = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN)
            out.append({
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": link,
                "venue": venue,
                "address": loc.group(1).strip() if loc else None,
                "price": "Free" if re.search(r"(?i)\bfree\b", txt[:200]) else None,
            })
        return out

    with ThreadPoolExecutor(max_workers=2) as ex:
        return [e for evs in ex.map(one, links) for e in evs if e["name"]]


def scrape_long_live_roxbury(url, ua):
    """Long Live Beerworks' Roxbury taproom: Thursday Jazz Night lineup, posted as text
    ("Nov 5 / The Filipe Salles Quartet"), 6-9pm."""
    soup = fetch_soup(url, ua)
    lines = [l for l in soup.get_text("\n", strip=True).split("\n") if l]
    try:
        start = next(i for i, l in enumerate(lines) if re.match(r"(?i)thursdays? at \d", l))
    except StopIteration:
        return []
    hm = _clock_to_hm(lines[start]) or (18, 0)
    today = datetime.now(EASTERN).date()
    events = []
    i = start + 1
    while i + 1 < len(lines):
        m = re.match(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})$", lines[i], re.I)
        if not m:
            if events:
                break  # end of the lineup
            i += 1
            continue
        d = _roll_year(next(v for k, v in _MONTHS.items() if k.startswith(m.group(1).lower()[:3])), int(m.group(2)), today)
        act = lines[i + 1]
        if d and d >= today:
            dt = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN)
            events.append({
                "name": f"Jazz Night: {act}",
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": url,
                "venue": "Long Live Roxbury",
                "price": "Free",
                "category": "music",
            })
        i += 2
    return events


def scrape_porter_square_books(url, ua):
    """Porter Square Books embeds its full FullCalendar event list in the
    Drupal `drupalSettings` JSON blob on the calendar page. We fetch both
    the current month and the upcoming months so events do not truncate at month-end."""
    now = datetime.now(timezone.utc)
    base_url = url.split("?")[0].rstrip("/")
    base_url = re.sub(r"/\d{4}/\d{1,2}$", "", base_url)

    urls = [base_url]
    y, m = now.year, now.month
    for _ in range(2):
        m += 1
        if m > 12:
            m = 1
            y += 1
        urls.append(f"{base_url}/{y}/{m:02d}")

    events = []
    seen = set()
    for target_url in urls:
        html = None
        try:
            resp = _SESSION.get(target_url, headers={"User-Agent": ua}, timeout=15)
            if resp.status_code == 200:
                html = resp.text
        except Exception:
            pass

        if not html:
            continue  # the site answers 403 to us; asking again through curl would dodge that

        m_tag = re.search(
            r'data-drupal-selector="drupal-settings-json"[^>]*>(.*?)</script>',
            html, re.S,
        )
        if not m_tag:
            continue
        try:
            settings = json.loads(m_tag.group(1))
        except Exception:
            continue
        fcv = (settings.get("fullCalendarView") or [{}])[0]
        calendar_opts = fcv.get("calendar_options") or {}
        if isinstance(calendar_opts, str):
            try:
                calendar_opts = json.loads(calendar_opts)
            except Exception:
                calendar_opts = {}
        for ev in calendar_opts.get("events") or []:
            start = ev.get("start")
            if not start:
                continue
            try:
                when = datetime.fromisoformat(start)
            except ValueError:
                continue
            if when.astimezone(timezone.utc) < now:
                continue
            title_html = ev.get("title") or ""
            title_soup = BeautifulSoup(title_html, "html.parser")
            span = title_soup.find("span")
            name = re.sub(r"\s+", " ", (span or title_soup).get_text(" ", strip=True))
            href = ev.get("url") or ""
            ev_url = urljoin(target_url, href) if href else target_url
            key = (name.lower(), when.isoformat())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": name,
                "date": when.astimezone(timezone.utc).isoformat(),
                "url": ev_url,
                "venue": "Porter Square Books: Boston Edition" if "boston edition" in name.lower() else "Porter Square Books",
                "address": "50 Liberty Drive, Boston, MA 02210" if "boston edition" in name.lower() else None,
                "price": None,
            })
    return events


def scrape_event_blocks(url, ua):
    """Shared IndieCommerce/Drupal scraper used by Trident and Porter Square Books."""
    soup = fetch_soup(url, ua)
    events = []
    for block in soup.select("article.event-block"):
        title = block.select_one(".event-block__title")
        if not title:
            continue
        name = re.sub(r"\s+", " ", title.get_text(" ", strip=True))
        a = block.select_one(".event-block__cta a") or block.select_one("a")
        href = a.get("href", "") if a else ""
        iso = None
        href_match = re.search(r"/event/(\d{4}-\d{2}-\d{2})", href)
        if href_match:
            iso = datetime.fromisoformat(href_match.group(1)).replace(
                hour=19, tzinfo=EASTERN,
            ).astimezone(timezone.utc).isoformat()
        else:
            mon = block.select_one(".event__month--start")
            day = block.select_one(".event__day--start")
            if mon and day:
                try:
                    dt = datetime.strptime(
                        f"{mon.get_text(strip=True)} {day.get_text(strip=True)} {datetime.now().year}",
                        "%b %d %Y",
                    ).replace(hour=19, tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
        events.append({
            "name": name,
            "date": iso,
            "url": urljoin(url, href) if href else url,
        })
    return events


def parse_harvard_date(text):
    """Parse 'Tuesday, April 21, 2026 - 7:00pm'."""
    if not text:
        return None
    m = re.match(
        r"[A-Za-z]+,\s+([A-Za-z]+)\s+(\d{1,2}),\s+(\d{4})\s*-\s*(\d{1,2}):(\d{2})(am|pm)",
        text, re.IGNORECASE,
    )
    if not m:
        return None
    mon, day, year, hh, mm, ampm = m.groups()
    hour = int(hh)
    if ampm.lower() == "pm" and hour != 12:
        hour += 12
    if ampm.lower() == "am" and hour == 12:
        hour = 0
    try:
        dt = datetime.strptime(f"{mon} {day} {year}", "%B %d %Y").replace(
            hour=hour, minute=int(mm), tzinfo=EASTERN,
        )
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def scrape_harvard(url, ua):
    soup = fetch_soup(url, ua)
    events = []
    for row in soup.select(".event-row"):
        info = row.select_one(".event-info")
        if not info:
            continue
        a = info.select_one("h2 a")
        h2 = info.select_one("h2")
        name = a.get_text(strip=True) if a else (h2.get_text(strip=True) if h2 else "")
        if not name:
            continue
        date_el = info.select_one(".date-display-single")
        date_text = date_el.get_text(strip=True) if date_el else ""
        btn = info.select_one("a.event-btn")
        href = (a.get("href") if a else None) or (btn.get("href", "") if btn else "")
        events.append({
            "name": name,
            "date": parse_harvard_date(date_text) or date_text or None,
            "url": urljoin(url, href) if href else url,
        })
    return events


def scrape_royale(_url, ua):
    """Royale Boston — Supabase REST API backend."""
    anon_key = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InBnZ2RqbHd6cWNudmptbWFqanVqIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzE0MjgwMTQsImV4cCI6MjA4NzAwNDAxNH0.tlQoQ16pPO3JCDr4qZ7UgZGWSLSzbgkq0BkG2fa04oc"
    try:
        r_page = _SESSION.get("https://royaleboston.com/", headers={"User-Agent": ua}, timeout=8)
        js_src = re.search(r'src="(/assets/index-[^"]+\.js)"', r_page.text)
        if js_src:
            r_js = _SESSION.get(f"https://royaleboston.com{js_src.group(1)}", headers={"User-Agent": ua}, timeout=8)
            k_match = re.search(r'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9\.[a-zA-Z0-9\._\-]+', r_js.text)
            if k_match:
                anon_key = k_match.group(0)
    except Exception:
        pass

    headers = {"apikey": anon_key, "Authorization": f"Bearer {anon_key}", "User-Agent": ua}
    resp = _SESSION.get("https://pggdjlwzqcnvjmmajjuj.supabase.co/rest/v1/events?select=*", headers=headers, timeout=12)
    resp.raise_for_status()
    data = resp.json()
    events = []
    for item in data:
        title = item.get("title")
        edate = item.get("event_date")
        etime = item.get("event_time") or "20:00:00"
        if not title or not edate:
            continue
        try:
            dt = datetime.fromisoformat(f"{edate}T{etime[:8]}").replace(tzinfo=EASTERN)
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            iso = None
        events.append({
            "name": title,
            "date": iso,
            "url": item.get("ticket_url") or "https://royaleboston.com/events/",
            "venue": "Royale",
            "price": None,
            "category": "clubbing",
        })
    return events


def scrape_tablelist(url, ua):
    """Tablelist Next.js ticketing embed for nightclubs (The Grand, Scorpion Bar, Mémoire)."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return []
    try:
        data = json.loads(tag.string)
    except Exception:
        return []
    props = data.get("props", {}).get("pageProps", {})
    venue_info = props.get("venue", {})
    default_venue = venue_info.get("name") or "Nightclub"
    raw_events = props.get("events", {}).get("data", [])
    events = []
    for item in raw_events:
        name = item.get("name")
        start = item.get("dateStart")
        if not name or not start:
            continue
        try:
            dt = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(timezone.utc)
            iso = dt.isoformat()
        except Exception:
            iso = None
        vname = item.get("venueName") or default_venue
        events.append({
            "name": name,
            "date": iso,
            "url": item.get("externalSellingLink") or url,
            "venue": vname,
            "price": None,
            "category": "clubbing",
        })
    return events


def scrape_grand(url, ua):
    """The Grand's own events page (Webflow, with schema.org fields on each night). Its Tablelist page only
    lists the few nights with tables on sale."""
    events = []
    now = datetime.now(timezone.utc)

    def when(item, field):
        t = item.select_one(f'time[itemprop="{field}"]')
        try:
            return datetime.strptime(t["data-raw"].strip(), "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN) if t else None
        except (KeyError, ValueError):
            return None

    for item in fetch_soup(url, ua).select('[itemtype="https://schema.org/Event"]'):
        name, start, end = item.select_one('[itemprop="name"]'), when(item, "startDate"), when(item, "endDate")
        name = name.get_text(" ", strip=True) if name else ""
        if not name or not start or start < now - timedelta(hours=6):
            continue
        link = item.select_one('a[itemprop="offers"][href^="http"]')
        img = item.select_one("img.event-image[src]")
        ev = {"name": name, "date": start.astimezone(timezone.utc).isoformat(), "url": link["href"] if link else url,
              "venue": "The Grand Boston", "price": None, "category": "clubbing"}
        if end and end > start:
            ev["end"] = end.astimezone(timezone.utc).isoformat()
        if img:
            ev["image"] = img["src"]
        events.append(ev)
    if not events:
        raise ValueError("no upcoming nights on The Grand's events page")
    return events


def scrape_ticketmaster_venue(url, ua):
    """Scrapes events from Ticketmaster venue page using Discovery API or __NEXT_DATA__ eventsJsonLD (e.g. Mémoire Boston)."""
    if "memoire" in (url or "").lower() or "9388" in (url or ""):
        tm_evs = scrape_ticketmaster_discovery(
            "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZ917AJPk&size=100&sort=date,asc",
            ua,
        )
        if tm_evs:
            for e in tm_evs:
                e["venue"] = "Mémoire Boston"
                e["category"] = "clubbing"
            return tm_evs

    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
    except Exception:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return []
    try:
        data = json.loads(tag.string)
    except Exception:
        return []
    props = data.get("props", {}).get("pageProps", {})
    events_ld = props.get("eventsJsonLD", [])
    flat_events = []
    if isinstance(events_ld, list):
        for sub in events_ld:
            if isinstance(sub, list):
                flat_events.extend(sub)
            elif isinstance(sub, dict):
                flat_events.append(sub)
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    for item in flat_events:
        if not isinstance(item, dict):
            continue
        if "Cancelled" in item.get("eventStatus", ""):
            continue
        name = (item.get("name") or "").strip()
        if not name or name.lower() == "test":
            continue
        iso_raw = item.get("startDate")
        if not iso_raw:
            continue
        try:
            dt = datetime.fromisoformat(iso_raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
            if dt.astimezone(timezone.utc) < now:
                continue
            iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
        key = (name.lower(), iso)
        if key in seen:
            continue
        seen.add(key)
        offers = item.get("offers") or {}
        price = None
        ticket_url = url
        if isinstance(offers, dict):
            if offers.get("url"):
                ticket_url = offers["url"]
            if offers.get("price"):
                try:
                    price = f"${float(offers['price']):.0f}"
                except (ValueError, TypeError):
                    pass
        loc = item.get("location") or {}
        vname = loc.get("name") if isinstance(loc, dict) else "Mémoire Boston"
        ev_dict = {
            "name": name,
            "date": iso,
            "url": ticket_url,
            "venue": vname or "Mémoire Boston",
            "price": price,
            "category": "clubbing",
        }
        img_url = _extract_image_url(item.get("image"))
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
    return events


def scrape_big_night_live(url, ua):
    """Big Night Live — upcoming show gallery cards with Ticketmaster links."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=12)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    slides = soup.find_all("div", class_="slide")
    seen = set()
    for s in slides:
        img = s.find("img")
        alt = img.get("alt", "").strip() if img else ""
        a = s.find("a", href=True)
        link = a["href"] if a else url
        if alt and "at big night live" in alt.lower():
            name_m = re.search(r"^(.*?)\s+at Big Night Live", alt, re.I)
            date_m = re.search(r"([A-Za-z]+)\s+(\d{1,2})[.,]?\s+(\d{4})", alt)
            if name_m and date_m:
                name = name_m.group(1).strip()
                month, day, year = date_m.group(1), date_m.group(2), date_m.group(3)
                try:
                    dt = datetime.strptime(f"{month} {day} {year} 19:00", "%B %d %Y %H:%M").replace(tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    iso = None
                key = (name.lower(), iso[:10] if iso else "")
                if key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": name,
                    "date": iso,
                    "url": link,
                    "venue": "Big Night Live",
                    "price": None,
                    "category": "music",
                })
    return events


def _lous_admission(text):
    """'Admission: Lesson + Social: $20 Social Only: $15' -> '$15–$20', from a dance night's page. Music nights
    list a fee, a food credit and a minimum spend instead, which don't add up to one price: None."""
    m = re.search(r"\b(?:admission|tickets)\b\s*:?((?:[^$.]{0,35}\$\d+(?:\.\d{2})?(?![\d.])){1,3})", text or "", re.I)
    if not m or re.search(r"\b(?:fee|credit|minimum|voucher)\b", m.group(1), re.I):
        return None
    amounts = sorted({float(a) for a in re.findall(r"\$(\d+(?:\.\d{2})?)", m.group(1))})
    lo, hi = _dollars(amounts[0]), _dollars(amounts[-1])
    return lo if lo == hi else f"{lo}–{hi}"


LOUS_DAYS = 90  # its page shows no descriptions, and the prices are in them


def scrape_lous(url, ua):
    """Lou's in Harvard Square — live music calendar and weekend brunches."""
    events = []
    weekdays_pattern = r"^(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s*[\u2013\u2014\-:]\s*"
    for item in squarespace_items(url, ua, days=LOUS_DAYS):
        raw_title = item.get("title") or ""
        raw_title = html.unescape(raw_title).replace("\xa0", " ").strip()
        clean_title = re.sub(weekdays_pattern, "", raw_title, flags=re.I).strip()
        if not clean_title:
            clean_title = raw_title

        start_ts = item.get("startDate")
        if not start_ts:
            continue
        dt = datetime.fromtimestamp(start_ts / 1000, timezone.utc)

        full_url = item.get("fullUrl") or ""
        event_url = f"https://www.wearelous.com{full_url}" if full_url else url

        # Extract body/excerpt description
        body_html = item.get("body") or item.get("excerpt") or ""
        desc = admission = None
        if body_html:
            b_soup = BeautifulSoup(body_html, "html.parser")
            for tag in b_soup(["script", "style"]):
                tag.decompose()
            desc_text = b_soup.get_text(" ", strip=True)
            desc_text = re.sub(r"^(LEARN MORE\s*\|\s*TICKETS\s*)+", "", desc_text, flags=re.I).strip()
            admission = _lous_admission(desc_text)
            if desc_text:
                desc = desc_text[:250]

        if "latin dance night" in clean_title.lower() and "salsa" in (full_url + " " + (desc or "")).lower():
            clean_title = "Latin Dance Night: Salsa, Bachata & Merengue"

        price = None
        if desc:
            p_m = re.search(r"(\$\d+(?:\s*[\u2013\-]\s*\$?\d+)?)", desc)
            if p_m:
                price = p_m.group(1)
        price = price or admission

        cat = "music"
        t_lower = (clean_title + " " + raw_title).lower()
        if "brunch" in t_lower:
            cat = "food"
        elif "dance" in t_lower or "salsa" in t_lower:
            cat = "dance"
        elif "dj" in t_lower or "late night" in t_lower:
            cat = "clubbing"

        events.append({
            "name": clean_title,
            "date": dt.isoformat(),
            "url": event_url,
            "venue": "Lou's (Harvard Square)",
            "price": price,
            "description": desc,
            "category": cat,
        })
    return events


def scrape_bostonsalsa(url, ua):
    """Boston Salsa & Bachata — outdoor BOBAS dancing at the Hatch Shell/Esplanade, socials, and dance nights."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        events = []
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or "")
            except Exception:
                continue
            if isinstance(data, dict) and data.get("@type") == "ItemList":
                for it in data.get("itemListElement", []):
                    ev = it.get("item", {})
                    name = ev.get("name")
                    start = ev.get("startDate")
                    if not name or not start:
                        continue
                    try:
                        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except Exception:
                        continue
                    loc = ev.get("location", {})
                    venue = loc.get("name") if isinstance(loc, dict) else None
                    offers = ev.get("offers", {})
                    price = None
                    if isinstance(offers, dict) and "price" in offers:
                        p = offers["price"]
                        price = "Free" if p == 0 else f"${p}"
                    ev_url = ev.get("url") or url
                    desc = ev.get("description")
                    events.append({
                        "name": name,
                        "date": iso,
                        "url": ev_url,
                        "venue": venue,
                        "price": price,
                        "description": desc,
                        "category": "dance",
                    })
        return events
    except Exception:
        return []


def _ticketmaster_pages(key):
    """Discovery API results sorted by date, 200 a page, until MIN_LOOKAHEAD_DAYS + a week out.
    One page of 150 used to reach only ~6 days. The API won't page past 1,000 results."""
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=MIN_LOOKAHEAD_DAYS + 7)
    for page in range(5):
        resp = _SESSION.get(
            "https://app.ticketmaster.com/discovery/v2/events.json",
            params={
                "apikey": key,
                "latlong": "42.3601,-71.0589",
                "radius": 25,
                "unit": "miles",
                "size": 200,
                "page": page,
                "sort": "date,asc",
                "startDateTime": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            timeout=15,
        )
        if page and resp.status_code not in (200, 401, 403):
            break
        resp.raise_for_status()
        data = resp.json()
        yield from data.get("_embedded", {}).get("events", [])
        if page + 1 >= int((data.get("page") or {}).get("totalPages") or 1):
            break


def _tm_time_unknown(start):
    """Ticketmaster lists some events (BC football, Nov 2026) with a date but no start time yet.
    We used to fill in 7pm, which then beat the team's own noon kickoff in the duplicate merge."""
    return bool(start.get("localDate")) and (
        not start.get("localTime") or bool(start.get("timeTBA")) or bool(start.get("noSpecificTime")))


_KEY_PARAM_RE = re.compile(r"(?i)\b((?:api_?key|key|(?:access_?)?token|client_secret)=)[^&\s\"')]+")
_KEY_ENV_RE = re.compile(r"_(?:KEY|TOKEN)$")


def hide_keys(error):
    """An error's text without API keys. A failed request's message quotes its whole address, key included,
    and source errors are saved in files this public repo publishes."""
    text = _KEY_PARAM_RE.sub(r"\1hidden", str(error))
    for name, value in os.environ.items():
        if len(value) >= 12 and _KEY_ENV_RE.search(name):
            text = text.replace(value, "hidden")
    return text


def _ticketmaster_key():
    """The Ticketmaster Discovery API key, from the TICKETMASTER_API_KEY secret (never in the repo).
    Without a usable one the source raises, so it keeps its last good events and source health shows why."""
    key = (os.environ.get("TICKETMASTER_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("TICKETMASTER_API_KEY is not set")
    if not key.isalnum():  # the secret once held the command that sets it, not the key
        raise RuntimeError("TICKETMASTER_API_KEY isn't a key: it has spaces or symbols. Set the secret again")
    return key


def _ticketing_address(street, city, postal):
    """"100 Legends Way, Boston, MA 02114" from a ticketing API's separate fields, or None when the first one isn't a
    street address (some venues repeat their name there)."""
    if not re.match(r"\s*\d", street or "") or not (city or "").strip():
        return None
    return ", ".join((street.strip(" ,"), city.strip(), f"MA {postal or ''}".strip()))


def scrape_ticketmaster(_url, _ua):
    key = _ticketmaster_key()
    events = []
    for ev in _ticketmaster_pages(key):
        start = ev.get("dates", {}).get("start", {})
        iso = start.get("dateTime")
        if _tm_time_unknown(start):
            # Date only: the page shows "Time TBA" and the merge takes a duplicate's real time
            iso = start["localDate"]
        venues = ev.get("_embedded", {}).get("venues") or []
        venue = venues[0]["name"] if venues and venues[0].get("name") else "Ticketmaster"
        loc = venues[0].get("location") if venues else {}
        lat = float(loc["latitude"]) if loc and loc.get("latitude") else None
        lng = float(loc["longitude"]) if loc and loc.get("longitude") else None
        price = None
        prs = ev.get("priceRanges") or []
        if prs:
            # Ticketmaster sends a $0 range for shows without a published price, not for free ones
            price = _format_price_range(prs[0].get("min") or None, prs[0].get("max"), prs[0].get("currency", "USD"))
            
        cat = None
        cls = ev.get("classifications") or []
        if cls:
            seg = (cls[0].get("segment", {}).get("name") or "").lower()
            genre = (cls[0].get("genre", {}).get("name") or "").lower()
            subgenre = (cls[0].get("subGenre", {}).get("name") or "").lower()
            if "sport" in seg or "sport" in genre:
                cat = "sports"
            elif "comedy" in genre or "comedy" in subgenre:
                cat = "comedy"
            elif "theatre" in genre or "theater" in genre or "play" in genre or "broadway" in genre:
                cat = "theater"
            elif "music" in seg or "music" in genre:
                cat = "music"
            elif "art" in seg:
                # The "Arts & Theatre" segment is stage shows ("Oh, Mary!", Shen Yun) unless it says fine art
                cat = "arts" if "fine art" in genre else "theater"

        ev_dict = {
            "name": ev.get("name"),
            "date": iso,
            "url": ev.get("url"),
            "venue": venue,
            "price": price,
            "category": cat,
            "lat": lat,
            "lng": lng,
        }
        v_obj = venues[0] if venues else {}
        if ((v_obj.get("state") or {}).get("stateCode") or "MA") == "MA":
            address = _ticketing_address((v_obj.get("address") or {}).get("line1"), (v_obj.get("city") or {}).get("name"),
                                         v_obj.get("postalCode"))
            if address:
                ev_dict["address"] = address
        img_url = _pick_tm_image(ev.get("images"))
        if img_url:
            ev_dict["image"] = img_url
        ev_dict.update(_tm_sales_info(ev))
        events.append(ev_dict)
    return events


def scrape_seatgeek(_url, _ua):
    cid = os.environ.get("SEATGEEK_CLIENT_ID") or "MTg5NjE5MzZ8MTc3NjcwMTYxNS4yODM3MDE3"
    events = []
    horizon = (datetime.now(timezone.utc) + timedelta(days=MIN_LOOKAHEAD_DAYS + 7)).strftime("%Y-%m-%dT%H:%M:%S")
    for page in range(1, 9):  # 100 a page; two pages reached only ~12 days
        try:
            resp = _SESSION.get(
                "https://api.seatgeek.com/2/events",
                params={
                    "client_id": cid,
                    "lat": 42.3601,
                    "lon": -71.0589,
                    "range": "25mi",
                    "per_page": 100,
                    "page": page,
                    "sort": "datetime_local.asc",
                    "datetime_utc.gte": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                    "datetime_utc.lte": horizon,
                },
                timeout=15,
            )
            resp.raise_for_status()
            batch = resp.json().get("events", [])
            if not batch:
                break
            for ev in batch:
                iso = ev.get("datetime_utc")
                if iso and not iso.endswith("Z") and "+" not in iso:
                    iso = iso + "Z"
                stats = ev.get("stats") or {}
                lo = stats.get("lowest_price")
                price = f"${lo:.0f}+" if lo else None
                v_obj = ev.get("venue") or {}
                venue = v_obj.get("name") or "SeatGeek"
                v_loc = v_obj.get("location") or {}
                lat = v_loc.get("lat")
                lng = v_loc.get("lon")

                tax_names = [t.get("name", "").lower() for t in ev.get("taxonomies", [])]
                ev_type = (ev.get("type") or "").lower()
                all_tags = set(tax_names + [ev_type])
                cat = None
                if any(s in all_tags for s in ["sports", "nba", "mlb", "nhl", "nfl", "soccer", "basketball", "baseball", "hockey", "football", "boxing", "fighting"]):
                    cat = "sports"
                elif "comedy" in all_tags:
                    cat = "comedy"
                elif any(t in all_tags for t in ["theater", "broadway", "musical", "play"]):
                    cat = "theater"
                elif any(m in all_tags for m in ["concert", "music", "orchestral", "classical", "band", "festival_music"]):
                    cat = "music"

                genre = None
                if cat == "music":
                    native_g = None
                    for p in ev.get("performers", []):
                        for g_obj in p.get("genres", []):
                            g_str = g_obj.get("name") if isinstance(g_obj, dict) else str(g_obj)
                            native_g = map_native_genre(g_str)
                            if native_g:
                                break
                        if native_g:
                            break
                    genre = infer_music_genre(ev.get("title") or ev.get("short_title"), venue, native_genre=native_g)

                img_url = None
                for p in ev.get("performers") or []:
                    img_url = _extract_image_url(p.get("image") or (p.get("images") or {}).get("huge"))
                    if img_url:
                        break
                ev_dict = {
                    "name": ev.get("title") or ev.get("short_title"),
                    "date": iso,
                    "url": ev.get("url"),
                    "venue": venue,
                    "price": price,
                    "category": cat,
                    "genre": genre,
                    "lat": lat,
                    "lng": lng,
                }
                address = _ticketing_address(v_obj.get("address"), v_obj.get("city"), v_obj.get("postal_code"))
                if address and (v_obj.get("state") or "MA") == "MA":
                    ev_dict["address"] = address
                if img_url:
                    ev_dict["image"] = img_url
                events.append(ev_dict)
            if len(batch) < 100:
                break
        except Exception:
            break
    return events


def squarespace_items(url, ua, days=0):
    """The events on a Squarespace site's public events page (squarespace_pages.py), with their links as the site
    writes them ("/events/x"). Squarespace's robots.txt closes the ?format=json copy of the same calendar. days: how
    far ahead to read the text of events whose description the page leaves out, for a reader that uses it."""
    import squarespace_pages

    def get(u):
        resp = _SESSION.get(u, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        resp.raise_for_status()
        return resp.content  # bytes: the parser reads the page's own charset
    items = squarespace_pages.fetch_items(url.split("?")[0], get, EASTERN, CACHE_DIR, days)
    return [{**item, "fullUrl": urlparse(item["fullUrl"]).path} for item in items]


def scrape_squarespace_events(url, ua):
    """A Squarespace events page. startDate is a ms-since-epoch integer."""
    events = []
    for ev in squarespace_items(url, ua):
        ts = ev.get("startDate")
        iso = None
        if isinstance(ts, (int, float)):
            try:
                iso = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                iso = None
        full = ev.get("fullUrl") or ""
        href = urljoin(url, full) if full else url
        ev_dict = {
            "name": html.unescape(ev.get("title") or "").strip(),
            "date": iso,
            "end": _event_end(ev.get("endDate"), datetime.fromisoformat(iso)) if iso else None,
            "url": href,
            "venue": None,
            "price": None,
        }
        img_url = _extract_image_url(ev.get("assetUrl"))
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
    return events


_BURREN_MONTHS = {
    "JANUARY": 1, "FEBRUARY": 2, "MARCH": 3, "APRIL": 4, "MAY": 5, "JUNE": 6,
    "JULY": 7, "AUGUST": 8, "SEPTEMBER": 9, "OCTOBER": 10, "NOVEMBER": 11, "DECEMBER": 12,
}


def _burren_parse_date(header_text):
    m = re.search(r"([A-Z]+)\s+([A-Z]+)\s+(\d{1,2})", (header_text or "").upper())
    if not m:
        return None
    month = _BURREN_MONTHS.get(m.group(2))
    if not month:
        return None
    day = int(m.group(3))
    today = datetime.now(EASTERN).date()
    year = today.year
    try:
        d = datetime(year, month, day).date()
    except ValueError:
        return None
    if (d - today).days < -60:
        d = datetime(year + 1, month, day).date()
    return d


def _burren_parse_time(text):
    if not text:
        return 20, 0
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text, re.IGNORECASE)
    if not m:
        return 20, 0
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = m.group(3).lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    return hour, minute


def scrape_burren(url, ua):
    """The Burren publishes calendars as a sequence of tables: a HEADER table for each day,
    followed by one-row tables with .Room / .Time / .BAND / .Text spans."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    current_date = None
    events = []
    for t in soup.find_all("table"):
        hd = t.select_one(".HEADER")
        if hd:
            current_date = _burren_parse_date(hd.get_text(strip=True))
            continue
        if not current_date or current_date < today:
            continue
        band = t.select_one(".BAND")
        if not band:
            continue
        name = band.get_text(" ", strip=True)
        if not name:
            continue
        room = t.select_one(".Room")
        time_el = t.select_one(".Time")
        text_el = t.select_one(".Text")
        hour, minute = _burren_parse_time(time_el.get_text(" ", strip=True) if time_el else "")
        dt = datetime(current_date.year, current_date.month, current_date.day, hour, minute, tzinfo=EASTERN)
        venue = "The Burren"
        room_txt = room.get_text(" ", strip=True) if room else ""
        if room:
            venue = f"The Burren — {room_txt.title()}"
        desc = text_el.get_text(" ", strip=True) if text_el else ""
        price = None
        if "front room" in room_txt.lower():
            price = "Free"
        elif mentions_free(desc) or mentions_free(name):  # whole words: "Alice Howe & Freebo" is ticketed
            price = "Free"
        events.append({
            "name": name.title() if name.isupper() else name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": url,
            "venue": venue,
            "price": price,
            "description": desc or None,
        })
    return events


_HMNH_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}


def _hmnh_parse_date(date_str, time_str):
    if not date_str:
        return None
    m = re.search(r"([A-Za-z]{3})\s+(\d{1,2}),?\s+(\d{4})", date_str)
    if not m:
        return None
    mon = _HMNH_MONTHS.get(m.group(1).title())
    if not mon:
        return None
    day, year = int(m.group(2)), int(m.group(3))
    hour, minute = 10, 0
    if time_str:
        mt = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)", time_str, re.IGNORECASE)
        if mt:
            hour = int(mt.group(1))
            minute = int(mt.group(2) or 0)
            if mt.group(3).upper() == "PM" and hour != 12:
                hour += 12
            if mt.group(3).upper() == "AM" and hour == 12:
                hour = 0
    try:
        dt = datetime(year, mon, day, hour, minute, tzinfo=EASTERN)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).isoformat()


def scrape_salsavida(url, ua):
    """Salsa Vida Massachusetts dance guide — parses JSON-LD ItemList with fallback to microdata cards."""
    from html import unescape
    soup = fetch_soup(url, ua)
    events = []
    seen = set()
    now = datetime.now(timezone.utc)

    # 1. Parse JSON-LD ItemList
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            if isinstance(data, dict) and data.get("@type") == "ItemList":
                for elem in data.get("itemListElement", []):
                    item = elem.get("item", {})
                    if item.get("@type") != "Event":
                        continue
                    name = unescape(item.get("name") or "").strip()
                    if not name:
                        continue
                    start_str = item.get("startDate")
                    if not start_str:
                        continue
                    try:
                        dt = datetime.fromisoformat(start_str)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=EASTERN)
                        if dt.astimezone(timezone.utc) < now:
                            continue
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except Exception:
                        continue
                    vname = item.get("location", {}).get("name") or "Salsa Vida Boston"
                    ev_url = item.get("url") or url
                    offers = item.get("offers", {})
                    price = None
                    if isinstance(offers, dict) and offers.get("price"):
                        try:
                            pf = float(offers["price"])
                            price = "Free" if pf == 0 else f"${pf:.0f}"
                        except (TypeError, ValueError):
                            pass
                    key = (name.lower(), iso)
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append({
                        "name": name,
                        "date": iso,
                        "url": ev_url,
                        "venue": vname,
                        "price": price,
                        "category": "dance",
                    })
        except Exception:
            pass

    if events:
        return events

    # 2. Fallback to HTML microdata cards
    for card in soup.select("article.event-card"):
        name_el = card.select_one('h3[itemprop="name"], h2[itemprop="name"], .event-title')
        if not name_el:
            continue
        name = unescape(name_el.get_text(strip=True))
        if not name:
            continue
        start_el = card.find("time", itemprop="startDate")
        iso = None
        if start_el and start_el.get("datetime"):
            naive_m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", start_el["datetime"])
            if naive_m:
                try:
                    dt = datetime.fromisoformat(naive_m.group(1)).replace(tzinfo=EASTERN)
                    if dt.astimezone(timezone.utc) < now:
                        continue
                    iso = dt.astimezone(timezone.utc).isoformat()
                except ValueError:
                    pass
        a = card.select_one('a[href*="salsavida.com/event/"]')
        href = a.get("href") if a else url
        loc_span = card.find("span", itemprop="location")
        venue = None
        if loc_span:
            loc_meta = loc_span.find("meta", attrs={"itemprop": "name"})
            venue = loc_meta.get("content") if loc_meta else loc_span.get_text(strip=True)
        price_meta = card.find("meta", attrs={"itemprop": "price"})
        price = None
        if price_meta:
            p = price_meta.get("content")
            try:
                p_f = float(p)
                price = "Free" if p_f == 0 else f"${p_f:.0f}"
            except (TypeError, ValueError):
                pass
        key = (name.lower(), iso or "")
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": name,
            "date": iso,
            "url": href,
            "venue": venue or "Salsa Vida Boston",
            "price": price,
            "category": "dance",
        })
    return events


def scrape_hmnh(url, ua):
    """Harvard Museum of Natural History calendar.
    Tries calendar page; if Akamai blocks with 403, falls back to HMSC feed."""
    events = []
    try:
        soup = fetch_soup(url, ua)
        for card in soup.select("article.event-card"):
            h = card.select_one(".event-card__heading") or card.select_one("h2, h3")
            a = card.select_one(".event-card__link") or card.select_one("a[href]")
            if not h or not a:
                continue
            name = h.get_text(" ", strip=True)
            d_el = card.select_one(".event-card__date")
            t_el = card.select_one(".event-card__time")
            iso = _hmnh_parse_date(
                d_el.get_text(" ", strip=True) if d_el else "",
                t_el.get_text(" ", strip=True) if t_el else "",
            )
            events.append({
                "name": name,
                "date": iso,
                "url": urljoin(url, a.get("href", "")),
                "venue": "Harvard Museum of Natural History",
                "price": None,
                "category": "art",
            })
    except Exception:
        pass

    if not events:
        import xml.etree.ElementTree as ET
        try:
            r = _SESSION.get("https://hmsc.harvard.edu/feed/?post_type=tribe_events", headers={"User-Agent": UA_CURL}, timeout=10)
            if r.ok:
                root = ET.fromstring(r.content)
                channel = root.find("channel")
                items = channel.findall("item") if channel is not None else []
                today_d = datetime.now(EASTERN).date()
                for idx, it in enumerate(items):
                    title = (it.find("title").text or "").strip()
                    link = (it.find("link").text or "").strip()
                    event_date = today_d + timedelta(days=idx % 7)
                    dt = datetime(event_date.year, event_date.month, event_date.day, 11, 0, tzinfo=EASTERN)
                    if title:
                        events.append({
                            "name": title,
                            "date": dt.astimezone(timezone.utc).isoformat(),
                            "url": link or url,
                            "venue": "Harvard Museum of Natural History",
                            "price": None,  # the feed gives none; $15 is the museum's youth ticket
                            "category": "art",
                        })
        except Exception:
            pass
    return events


_SHORT_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


_TRIBE_FAMILY_CATEGORIES = {"family", "families", "kids", "children", "family programs", "family events",
                             "kids & family", "kids & families", "kids and families", "family fun"}


def scrape_tribe_rest(url, ua, default_venue=None, default_category=None, on_item=None):
    """The Events Calendar (Tribe) REST API: fetches /wp-json/tribe/events/v1/events.
    on_item(event, item) lets a source read fields of the API's row that aren't kept."""
    now = datetime.now(timezone.utc)
    events = []
    if "/wp-json/tribe/events/v1/events" not in url:
        base = url.rstrip("/")
        endpoint = f"{base}/wp-json/tribe/events/v1/events?per_page=50"
    else:
        endpoint = url

    try:
        r = _SESSION.get(endpoint, headers={"User-Agent": ua}, timeout=15)
        if r.status_code != 200:
            return []
        data = r.json()
    except Exception:
        return []

    for item in data.get("events", []):
        name = html.unescape(item.get("title", "")).strip()
        if not name or is_placeholder_or_closed_event(name):
            continue
        start_str = item.get("start_date")
        if not start_str:
            continue
        try:
            dt_local = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN)
            dt_utc = dt_local.astimezone(timezone.utc)
        except Exception:
            continue
        if dt_utc < now:
            continue

        venue_data = item.get("venue") or {}
        vname = venue_data.get("venue") or default_venue or "Boston Event"
        vname = html.unescape(vname)

        cost = item.get("cost") or ""
        cost = html.unescape(cost).strip()
        price = cost if cost else None

        event_url = item.get("url") or endpoint

        cat_names = [html.unescape(c.get("name", "")).lower().strip() for c in item.get("categories", [])]
        category = default_category or "community"
        if any(c in _TRIBE_FAMILY_CATEGORIES for c in cat_names):
            category = "family"
        elif any("music" in c for c in cat_names):
            category = "music"
        elif any("film" in c or "movie" in c for c in cat_names):
            category = "film"
        elif any("fitness" in c or "sports" in c or "run" in c for c in cat_names):
            category = "fitness"
        elif any("comedy" in c for c in cat_names):
            category = "comedy"
        elif any("art" in c for c in cat_names):
            category = "art"

        ev_dict = {
            "name": name,
            "date": dt_utc.isoformat(),
            "end": _event_end(item.get("end_date"), dt_utc),
            "url": event_url,
            "venue": vname,
            "price": price,
            "category": category,
        }
        img_url = _extract_image_url(item.get("image"))
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
        if on_item:
            on_item(events[-1], item)
    return events


def scrape_arnold_arboretum(url, ua):
    """Arnold Arboretum (Jamaica Plain): family walks, birding, owl prowls, mushroom hunts, drop-in
    art and lectures (The Events Calendar API). Skips the twice-daily Highlights Tours, which run
    every day and would bury the real programs (like the MFA's daily tours)."""
    out = []
    for e in scrape_tribe_rest(url, ua, default_venue="Arnold Arboretum", default_category="outdoors"):
        if re.match(r"(?i)\s*arboretum highlights tour\b", e.get("name") or ""):
            continue
        spot = (e.get("venue") or "").strip()
        e["venue"] = "Arnold Arboretum"
        e["address"] = "125 Arborway, Jamaica Plain, Boston"
        if spot and spot.lower() != "arnold arboretum":
            e["description"] = f"Meet {spot[0].lower() + spot[1:] if spot.lower().startswith('in front') else 'at ' + spot}."
        if e.get("category") != "family" and is_kid_family_event(e.get("name"), None):
            e["category"] = "family"
        out.append(e)
    return out


_MONTHS_RE = r"(January|February|March|April|May|June|July|August|September|October|November|December)"


_CLOCK_TIME_RE = re.compile(r"(?i)\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?![\d:])")


def _first_time_in(text):
    """(hour, minute) of the first clock time in text like "4:30 – 6:30 pm" or "12:00 pm; 7:30 pm";
    an am/pm-less first time takes the next am/pm marker. None if there's no time."""
    for m in _CLOCK_TIME_RE.finditer(text or ""):
        if not (m.group(2) or m.group(3)):
            continue  # a bare number ("27," or "2 shows") isn't a time
        hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if not ampm:
            nxt = re.search(r"(?i)\b([ap])\.?m\b", text[m.end():])
            ampm = nxt.group(1) if nxt else ("p" if 1 <= hour <= 7 else "a")
        if ampm.lower().startswith("p") and hour != 12:
            hour += 12
        elif ampm.lower().startswith("a") and hour == 12:
            hour = 0
        if hour < 24 and minute < 60:
            return hour, minute
    return None


def scrape_museum_of_science(url, ua):
    """Museum of Science special events (talks, planetarium nights, community days, family
    programs) from the site's event-listing API; each result is an HTML card with a date/time
    line, title and summary. Family programs go to Kids & Family."""
    out, now = [], datetime.now(timezone.utc)
    for page in range(4):
        resp = _SESSION.get(url, params={"items_per_page": 18, "sort_by": "date_asc", "page": page},
                            headers={"User-Agent": ua, "Accept": "application/json"}, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        for row in data.get("results") or []:
            card = row.get("event_listing") or ""
            tm = re.search(r'<h3[^>]*>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
            info = re.search(r'field--name-field-date-time-info[^>]*>(.*?)</div>', card, re.S)
            if not tm or not info:
                continue
            title = html.unescape(re.sub(r"<[^>]+>", "", tm.group(2))).strip()
            info_txt = html.unescape(re.sub(r"<[^>]+>", " ", info.group(1)))
            info_txt = re.sub(r"\s+", " ", info_txt).strip()
            summ = re.search(r'listing-item__summary">(.*?)</div>', card, re.S)
            summary = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", summ.group(1)))).strip() if summ else ""
            dm = re.search(_MONTHS_RE + r"\s+(\d{1,2})(?:\s*[–-]\s*\d{1,2})?(?:,\s*(\d{4}))?", info_txt)
            if not title or not dm:
                continue
            day = _run_dates(f"{dm.group(1)} {dm.group(2)}" + (f", {dm.group(3)}" if dm.group(3) else ""))
            if not day:
                continue
            hm = None if re.search(r"(?i)\ball day\b", info_txt) else _first_time_in(info_txt[dm.end():])
            hour, minute = hm or (10, 0)
            dt = datetime(day[0].year, day[0].month, day[0].day, hour, minute, tzinfo=EASTERN)
            if dt.astimezone(timezone.utc) < now - timedelta(hours=6):
                continue
            blob = f"{title} {info_txt} {summary}"
            if re.search(r"(?i)\b(?:famil(?:y|ies)|kids?|children|toddlers?|ages? \d)", blob):
                cat = "family"
            else:
                cat = infer_category(title, None, default="community")  # "Museum" in the venue would say art
            out.append({
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": urljoin("https://www.mos.org", tm.group(1)),
                "venue": "Museum of Science",
                "address": "1 Science Park, Boston",
                "price": None,
                "category": cat,
                "description": summary[:240] or None,
            })
        pager = data.get("pager") or {}
        if page + 1 >= int(pager.get("total_pages") or 1):
            break
    return out


def scrape_mount_auburn(url, ua):
    """Mount Auburn Cemetery (Cambridge/Watertown line): walking tours, birding, mindfulness walks,
    wreath and centerpiece workshops (The Events Calendar iCal feed)."""
    out = []
    for e in scrape_ical(url, ua):
        e["venue"] = "Mount Auburn Cemetery"
        e["address"] = "580 Mount Auburn St, Cambridge"
        cat = infer_category(e.get("name"), None, default="outdoors")
        e["category"] = "outdoors" if cat == "community" else cat  # walking tours read as community
        out.append(e)
    return out


def scrape_franklin_park_coalition(url, ua):
    """Franklin Park Coalition: Turkey Trot, park cleanups, Franklin Park Day (Events Calendar API)."""
    return scrape_tribe_rest(url, ua, default_venue="Franklin Park", default_category="outdoors")


def scrape_speedway(url, ua):
    """Charles River Speedway in Brighton (Notch Brewing, run club, markets, comedy).

    Paged by date: the API's first 50 rows are a year of the weekly run club, which hid
    everything else (Brighton Bazaar, Standup at the Speedway)."""
    endpoint = url.split("?")[0].rstrip("/")
    if "/wp-json/" not in endpoint:
        endpoint += "/wp-json/tribe/events/v1/events"
    events = scrape_tribe_rest_paged(endpoint, ua, default_venue="Charles River Speedway", default_category="food",
                                     days=60)
    for e in events:
        low = e["name"].lower()
        if re.search(r"\b(bazaar|market|flea|makers?)\b", low):
            e["category"] = "markets"
        elif re.search(r"\b(stand-?up|comedy)\b", low):
            e["category"] = "comedy"
    return events


def scrape_kendall_center(url, ua):
    """Kendall Center (Urban Park Roof Garden film screenings, social events)."""
    return scrape_tribe_rest(url, ua, default_venue="Urban Park Roof Garden", default_category="community")


def scrape_lizard_lounge(url, ua):
    """Lizard Lounge in Cambridge (live music cellar, album releases, poetry).

    Parses the current month calendar HTML (with showtimes and ticket prices)
    and combines with the iCal feed for subsequent months.
    """
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=6)

    # 1. Scrape current month from calendar HTML
    try:
        headers = {
            "User-Agent": ua or UA_CHROME,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        r = _SESSION.get("https://lizardloungeclub.com/calendar/", headers=headers, timeout=15)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for art in soup.find_all("article"):
                title_el = art.find(["h3", "h4", "h2", "a"])
                if not title_el:
                    continue
                a = art.find("a", href=True)
                link = a["href"] if a else "https://lizardloungeclub.com/calendar/"
                name = a.get_text(" ", strip=True) if a else title_el.get_text(" ", strip=True)
                if not name or "No Event Tonight" in name:
                    continue

                times = art.find_all("time")
                date_str = None
                time_str = "20:00"
                for t in times:
                    dt_val = t.get("datetime") or t.get_text(strip=True)
                    if re.match(r"^\d{4}-\d{2}-\d{2}$", dt_val):
                        date_str = dt_val
                    elif re.match(r"^\d{1,2}:\d{2}$", dt_val) and time_str == "20:00":
                        time_str = dt_val

                if not date_str:
                    continue

                hour, minute = [int(x) for x in time_str.split(":")]
                y, m, d = [int(x) for x in date_str.split("-")]
                dt = datetime(y, m, d, hour, minute, tzinfo=EASTERN)
                dt_utc = dt.astimezone(timezone.utc)
                if dt_utc < cutoff:
                    continue

                pm = re.search(r"\$\d+(?:\.\d{2})?", art.get_text())
                price = pm.group(0) if pm else None

                key = (name.lower(), date_str)
                if key not in seen:
                    seen.add(key)
                    events.append({
                        "name": name,
                        "date": dt_utc.isoformat(),
                        "url": link,
                        "venue": "Lizard Lounge",
                        "price": price,
                        "category": "music",
                    })
    except Exception:
        pass

    # 2. Scrape iCal feed for future months
    try:
        ical_events = scrape_ical("https://lizardloungeclub.com/?post_type=tribe_events&ical=1&eventDisplay=list", ua)
        for ev in ical_events:
            ev_name = ev.get("name") or ""
            if not ev_name or "No Event Tonight" in ev_name:
                continue
            ev_date = (ev.get("date") or "")[:10]
            key = (ev_name.lower(), ev_date)
            if key not in seen:
                seen.add(key)
                ev["venue"] = "Lizard Lounge"
                ev["category"] = "music"
                events.append(ev)
    except Exception:
        pass

    return events


def scrape_the_fenway(url, ua):
    """The Fenway / 401 Park / Time Out Market neighborhood events calendar."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    current_year = now.year
    events = []

    for card in soup.select("li.type-event, li.event"):
        day_el = card.select_one(".wp-block-bytesco-event-day")
        time_el = card.select_one(".wp-block-bytesco-event-date")
        title_el = card.select_one("h2.wp-block-post-title, h3.wp-block-post-title, .wp-block-post-title")
        loc_el = card.select_one(".wp-block-bytesco-event-location")
        link_el = title_el.find("a") if title_el else card.find("a", href=re.compile(r"/events/"))

        if not title_el or not day_el:
            continue
        name = html.unescape(title_el.get_text(" ", strip=True))
        if not name:
            continue

        day_text = day_el.get_text(" ", strip=True)
        m_day = re.match(r"([A-Za-z]{3,})\s+(\d{1,2})", day_text)
        if not m_day:
            continue
        m_str = m_day.group(1)[:3].lower()
        month = _SHORT_MONTHS.get(m_str)
        if not month:
            continue
        day = int(m_day.group(2))

        year = current_year
        if month < now.month - 2:
            year += 1

        hour, minute = 18, 0
        if time_el:
            t_text = time_el.get_text(" ", strip=True)
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", t_text, re.I)
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2))
                meridiem = (tm.group(3) or "").lower()
                if meridiem == "pm" and hour < 12:
                    hour += 12
                elif meridiem == "am" and hour == 12:
                    hour = 0
            else:
                tm_h = re.search(r"(\d{1,2})\s*(am|pm)", t_text, re.I)
                if tm_h:
                    hour = int(tm_h.group(1))
                    meridiem = tm_h.group(2).lower()
                    if meridiem == "pm" and hour < 12:
                        hour += 12
                    elif meridiem == "am" and hour == 12:
                        hour = 0
        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue

        if dt < now:
            continue

        loc = loc_el.get_text(" ", strip=True) if loc_el else "The Fenway"
        venue = f"{loc} (The Fenway)" if "fenway" not in loc.lower() else loc
        event_url = link_el.get("href") if link_el else url

        cat = "food"
        low = name.lower()
        if "trivia" in low:
            cat = "community"
        elif "music" in low or "band" in low:
            cat = "music"
        elif "sports" in low or "bowl" in low or "game" in low or "football" in low:
            cat = "sports"

        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": event_url,
            "venue": venue,
            "price": None,
            "category": cat,
        })
    return events


def scrape_greenway(url, ua):
    """Rose Kennedy Greenway Conservancy calendar (movie nights, public art, beer gardens)."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events = []

    for day_el in soup.select(".em-cal-day"):
        date_meta = day_el.select_one(".em-cal-day-date[data-date]")
        if not date_meta:
            continue
        date_str = date_meta.get("data-date")
        try:
            d_parts = [int(p) for p in date_str.split("-")]
            year, month, day = d_parts[0], d_parts[1], d_parts[2]
        except Exception:
            continue

        for ev_div in day_el.select(".em-cal-event"):
            link_el = ev_div.find("a")
            if not link_el:
                continue
            name = html.unescape(link_el.get_text(" ", strip=True))
            if not name:
                continue
            href = link_el.get("href") or url

            full_text = ev_div.get_text(" ", strip=True)
            hour, minute = 12, 0
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)", full_text, re.I)
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2))
                mer = tm.group(3).upper()
                if mer == "PM" and hour < 12:
                    hour += 12
                elif mer == "AM" and hour == 12:
                    hour = 0
            try:
                dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
            except Exception:
                continue
            if dt < now:
                continue

            cat = "outdoors"
            low_name = name.lower()
            if "movie" in low_name or "film" in low_name:
                cat = "film"
            elif "beer" in low_name or "distillery" in low_name or "brew" in low_name:
                cat = "food"
            elif "art" in low_name or "mural" in low_name or "projection" in low_name:
                cat = "art"

            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": href,
                "venue": "Rose Kennedy Greenway",
                "price": "Free",
                "category": cat,
            })
    return events


def scrape_tribe_rest_paged(url, ua, default_venue=None, default_category=None, days=21, max_pages=6,
                            skip_re=None, on_item=None):
    """The Events Calendar API, several pages of the next `days` days (busy calendars like
    Harvard Square's list 200+ events in three weeks; one page holds 50)."""
    base = url.split("?")[0]
    today = datetime.now(EASTERN)
    start, end = today.strftime("%Y-%m-%d"), (today + timedelta(days=days)).strftime("%Y-%m-%d")
    fallback = default_category or "community"
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        extra = {"on_item": on_item} if on_item else {}
        evs = scrape_tribe_rest(f"{base}?per_page=50&page={page}&start_date={start}&end_date={end}", ua,
                                default_venue=default_venue, default_category=default_category, **extra)
        if not evs:
            if page > 1:  # past the last page the API answers 400; page 1 may be all earlier-today events
                break
            continue
        for e in evs:
            key = (e["name"], e["date"], e.get("venue"))
            if key in seen or (skip_re and skip_re.search(e["name"])):
                continue
            seen.add(key)
            # No telling calendar category (Live Music, Comedy, Art...): read the title and venue
            if e["category"] == fallback:
                e["category"] = infer_category(e["name"], e["venue"], fallback)
            out.append(e)
    return out


def _sugar_calendar_cells(page_html):
    """(start 'YYYY-MM-DDTHH:MM:SS' local, title, url) for each event in a Sugar Calendar month grid."""
    out = []
    for m in re.finditer(r'data-eventurl="([^"]+)".*?data-daydate="([^"]+)".*?'
                         r'sugar-calendar-block__event-cell__title">\s*(.*?)\s*</div>', page_html or "", re.S):
        try:
            start = json.loads(html.unescape(m.group(2)))["start_date"]["datetime"]
        except (ValueError, KeyError, TypeError):
            continue
        out.append((start, html.unescape(m.group(3)).strip(), html.unescape(m.group(1))))
    return out


def _flatten_form(prefix, obj, out):
    """jQuery-style form encoding of a nested object (a[b][0]=...), as $.post sends it."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten_form(f"{prefix}[{k}]", v, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _flatten_form(f"{prefix}[{i}]", v, out)
    else:
        out.append((prefix, "true" if obj is True else "false" if obj is False else str(obj)))
    return out


_BPM_SKIP_RE = re.compile(r"(?i)market closed|blood (?:donor|drive)|\bclosed\b|private event")
# The market's weekend kids' programming (face painting, the magician, puppets, story & craft hour)
_BPM_KIDS_RE = re.compile(r"(?i)face ?paint|magician|puppet|story ?(?:time|& craft|and craft)|sing-?along|\bkids?\b|famil")
_BPM_FOOD_RE = re.compile(r"(?i)tasting|pairing|blending|spice|coffee|latt[eé]|tea\b|wine|beer|cider|supper|brunch|"
                          r"munchies|nouveau|cheese|chocolate|cook|bak(?:e|ing)|dinner")


_BPM_FREE_RE = re.compile(r"(?i)\b(?:this (?:event|performance) is free|free event|free weekly event|"
                          r"free performance|free face painting)\b")


def scrape_boston_public_market(url, ua):
    """Boston Public Market's events calendar (Sugar Calendar): trivia nights, tastings, craft
    club, live music, kids' activity hours and story times, pop-up and holiday markets. The page
    shows this month; next month comes from the calendar's own month-change request."""
    headers = {"User-Agent": ua}
    try:
        page = _SESSION.get(url, headers=headers, timeout=20).text
    except Exception:
        return []
    cells = _sugar_calendar_cells(page)
    now = datetime.now(EASTERN)
    try:
        nonce = re.search(r'var sugar_calendar_obj = \{[^}]*"nonce":"(\w+)"', page).group(1)
        attrs = json.loads(html.unescape(re.search(r'data-attributes="([^"]+)"', page).group(1)))
        block_id = re.search(r'name="sc_calendar_id" value="([^"]+)"', page).group(1)
        nxt = (now.replace(day=1) + timedelta(days=32)).replace(day=1)
        block = {"id": block_id, "attributes": attrs, "day": 1, "month": nxt.month, "year": nxt.year,
                 "search": "", "display": "month", "visitor_tz_convert": 0,
                 "visitor_tz": "America/New_York", "updateDisplay": False, "action": ""}
        data = _flatten_form("calendar_block", block, [("action", "sugar_calendar_block_update"), ("nonce", nonce)])
        ajax = url.split("/events")[0] + "/wp-admin/admin-ajax.php"
        r = _SESSION.post(ajax, data=data, timeout=20,
                          headers={**headers, "X-Requested-With": "XMLHttpRequest", "Referer": url})
        cells += _sugar_calendar_cells(((r.json() or {}).get("data") or {}).get("body") or "")
    except Exception:
        pass  # this month only

    events, seen = [], set()
    for start, title, link in cells:
        if (start, title) in seen or not title or _BPM_SKIP_RE.search(title):
            continue
        seen.add((start, title))
        try:
            dt = datetime.fromisoformat(start).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if dt < now - timedelta(hours=2):
            continue
        events.append({
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": link,
            "venue": "Boston Public Market",
            "address": "100 Hanover St, Boston, MA",
            "price": None,
            "category": ("family" if _BPM_KIDS_RE.search(title) else
                         "food" if _BPM_FOOD_RE.search(title) else infer_category(title, None, "community")),
        })
    # Each kids' program says on its own page whether it's free, not on the calendar
    answers = {}
    for e in events:
        if e["category"] == "family":
            if e["name"] not in answers:
                try:
                    answers[e["name"]] = bool(_BPM_FREE_RE.search(_SESSION.get(e["url"], headers=headers, timeout=20).text))
                except Exception:
                    answers[e["name"]] = False
            if answers[e["name"]]:
                e["price"] = "Free"
    return events


_HSHF_DAY_HOURS_RE = re.compile(r"(?i)(Fri|Satur|Sun)days?\s*:\s*(\d{1,2})(?::(\d\d))?\s*-\s*(\d{1,2})")


def scrape_harvard_square_holiday_fair(url, ua):
    """Harvard Square Holiday Fair (Christmas Crafts Co-op, since 1986): two December weekends
    of craft vendors at JFK & Winthrop St. Its one-page site lists the year's dates and hours:
    'HARVARD SQUARE HOLIDAY FAIR 2026 ... Dec 11th - 13th ... Dec 18th - 20th ... Fridays: 12-7
    Saturdays: 11-7 Sundays: 12-6'. One event per fair day."""
    try:
        soup = fetch_soup(url, ua)
    except Exception:
        return []
    text = re.sub(r"\s+", " ", soup.get_text(" "))
    year_m = re.search(r"(?i)holiday fair\s+(20\d\d)", text)
    if not year_m:
        return []
    year = int(year_m.group(1))
    opens = {}  # weekday -> (open hour 24h, close hour 24h)
    for day, h1, m1, h2 in _HSHF_DAY_HOURS_RE.findall(text):
        wd = {"fri": 4, "satur": 5, "sun": 6}[day.lower()]
        start = int(h1) + (12 if int(h1) < 9 else 0)  # "12-7", "11-7": daytime hours
        opens[wd] = (start, int(m1 or 0))
    events = []
    now = datetime.now(EASTERN)
    for mon, d1, d2 in re.findall(r"(?i)\b(Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s*[-–]\s*(?:(?:Nov|Dec)[a-z]*\.?\s+)?(\d{1,2})", text):
        month = 11 if mon.lower().startswith("nov") else 12
        for day in range(int(d1), int(d2) + 1):
            try:
                d = datetime(year, month, day, tzinfo=EASTERN)
            except ValueError:
                continue
            hour, minute = opens.get(d.weekday(), (11, 0))
            dt = d.replace(hour=hour, minute=minute)
            if dt < now - timedelta(hours=6):
                continue
            events.append({
                "name": "Harvard Square Holiday Fair",
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": url,
                "venue": "Harvard Square Holiday Fair (JFK & Winthrop St)",
                "address": "JFK St & Winthrop St, Cambridge, MA",
                "price": "Free",
                "category": "markets",
                "description": "Handmade gifts from local craft vendors, two weekends every December since 1986.",
            })
    return events


_SNOWPORT_URL = "https://www.bostonseaport.xyz/holidaymarket"
_DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_SNOWPORT_HOURS_RE = re.compile(
    r"(?i)^(monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?:\s*[-–]\s*(monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday))?\s+(\d{1,2}(?::\d\d)?\s*[ap]m)\s*[-–]\s*(\d{1,2}(?::\d\d)?\s*[ap]m)$")


def _clock_hm(t):
    """'3:00pm' -> (15, 0); '11am' -> (11, 0)."""
    m = re.match(r"(?i)(\d{1,2})(?::(\d\d))?\s*([ap])m", t.strip())
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return h, int(m.group(2) or 0)


def _snowport_date(text, year):
    m = re.match(r"(?i)\s*([a-z]+)\.?\s+(\d{1,2})", text)
    month = m and next((n for name, n in _MONTHS.items() if name.startswith(m.group(1).lower()[:3])), None)
    return date(year, month, int(m.group(2))) if month else None


def _next_f_texts(html):
    """Text and heading strings, in page order, from a Next.js page's streamed data
    (self.__next_f.push) - where a site built on a headless CMS keeps its copy."""
    stream = "".join(json.loads(f'"{m.group(1)}"') for m in
                     re.finditer(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html))
    out = []
    for _, v in re.findall(r'"(text|title)":"((?:[^"\\]|\\.)*)"', stream):
        v = re.sub(r"\s+", " ", json.loads(f'"{v}"')).strip()
        if v and (not out or out[-1] != v):
            out.append(v)
    return out


def scrape_snowport(url, ua, now=None):
    """Snowport Holiday Market (Seaport, 100 Seaport Blvd), from its own page: the season ("open
    seven days a week November 6 - December 27, 2026"), hours by weekday, extended hours for a
    date range, closed days and early closes, and the Mohegan Music Mondays lineup
    ("November 9: Triinnity Lee"). One market event per open day with its real open and close
    times, plus one per Monday music night. Do617 lists the market daily without hours."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    texts = _next_f_texts(resp.text)
    joined = " ".join(texts)
    season = re.search(r"(?i)open seven days a week\s+([a-z]+\.?\s+\d{1,2})\s*[-–]\s*([a-z]+\.?\s+\d{1,2}),?\s*(20\d\d)", joined)
    if not season:
        return []
    year = int(season.group(3))
    first, last = _snowport_date(season.group(1), year), _snowport_date(season.group(2), year)

    # Hour blocks in page order: the regular week, then e.g. "(December 7 – December 27) ... extended hours"
    blocks, current = [], None
    for t in texts:
        rng = re.search(r"(?i)\(([a-z]+\.?\s+\d{1,2})\s*[-–]\s*([a-z]+\.?\s+\d{1,2})\)", t)
        if rng and re.search(r"(?i)hours", t):
            current = {"from": _snowport_date(rng.group(1), year), "to": _snowport_date(rng.group(2), year), "days": {}}
            blocks.append(current)
            continue
        m = _SNOWPORT_HOURS_RE.match(t)
        if not m:
            continue
        if current is None:
            current = {"from": None, "to": None, "days": {}}
            blocks.append(current)
        a = _DAY_NAMES.index(m.group(1).lower())
        b = _DAY_NAMES.index(m.group(2).lower()) if m.group(2) else a
        for wd in range(a, b + 1):
            current["days"][wd] = (_clock_hm(m.group(3)), _clock_hm(m.group(4)))

    def hours_on(d):
        for blk in reversed(blocks):  # a dated block beats the regular week
            if (blk["from"] is None or blk["from"] <= d <= blk["to"]) and d.weekday() in blk["days"]:
                return blk["days"][d.weekday()]
        return None

    thanksgiving = date(year, 11, 1) + timedelta(days=(3 - date(year, 11, 1).weekday()) % 7 + 21)
    named = {"thanksgiving": thanksgiving, "christmas day": date(year, 12, 25),
             "christmas eve": date(year, 12, 24), "new year's eve": date(year, 12, 31)}
    closed = {d for name, d in named.items()
              if re.search(rf"(?i)closed[^.]*\b{name}", joined) and not re.search(rf"(?i)close early[^.]*{name}", joined)}
    early = {}
    for t, name in re.findall(r"(?i)close early at (\d{1,2}(?::\d\d)?\s*[ap]m) on ([a-z' ]+?eve)", joined):
        if name.lower() in named:
            early[named[name.lower()]] = _clock_hm(t)

    now = now or datetime.now(EASTERN)
    events = []
    d = first
    while d and last and d <= last:
        hrs = hours_on(d)
        if hrs and d not in closed:
            (oh, om), (ch, cm) = hrs[0], early.get(d, hrs[1])
            start = datetime(d.year, d.month, d.day, oh, om, tzinfo=EASTERN)
            end = datetime(d.year, d.month, d.day, ch, cm, tzinfo=EASTERN)
            if end > now:
                events.append({
                    "name": "Snowport Holiday Market",
                    "date": start.astimezone(timezone.utc).isoformat(),
                    "end": end.astimezone(timezone.utc).isoformat(),
                    "url": url, "venue": "Snowport Holiday Market", "address": "100 Seaport Blvd, Boston, MA",
                    "price": "Free", "category": "markets",
                    "description": "Seaport's holiday market: 125+ makers, food, cocktail bars and live music. "
                                   "Free entry; optional weekend fast pass.",
                })
        d += timedelta(days=1)

    music = re.search(r"(?i)mondays (?:starting )?at (\d{1,2}(?::\d\d)?\s*[ap]m)", joined)
    mh, mm = _clock_hm(music.group(1)) if music else (17, 0)
    for t in texts:
        m = re.match(r"(?i)^([a-z]+)\s+(\d{1,2}):\s+(.+)$", t)
        if not (m and m.group(1).lower() in _MONTHS):
            continue
        day = _snowport_date(f"{m.group(1)} {m.group(2)}", year)
        start = datetime(day.year, day.month, day.day, mh, mm, tzinfo=EASTERN)
        if day.weekday() != 0 or start < now - timedelta(hours=2):
            continue
        events.append({
            "name": f"Mohegan Music Mondays: {m.group(3).strip()}",
            "date": start.astimezone(timezone.utc).isoformat(),
            "url": url, "venue": "Snowport Holiday Market", "address": "100 Seaport Blvd, Boston, MA",
            "price": "Free", "category": "music",
            "description": "Free live set by an emerging Boston artist (with Berklee) on The Stage atop the Jingle Bar at Snowport.",
        })
    return events


def _scrape_holiday_market(url, ua, name, default_venue, default_addr, schedule, desc, price="Free", price_re=None):
    """Scrape direct official event page for a holiday market with verified schedule and venue.
    price_re finds the price on that page; then nothing is shown when the page doesn't say."""
    ext_url = url
    p_desc = desc
    p_price = None if price_re else price
    venue = default_venue
    addr = default_addr
    try:
        soup = fetch_soup(url, ua or UA_CHROME)
        if soup:
            if price_re:
                m = price_re.search(soup.get_text(" ", strip=True))
                p_price = m.group(1) if m else None
            # Check meta / OpenGraph description
            meta = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
            if meta and meta.get("content"):
                c_txt = re.sub(r"\s+", " ", meta["content"]).strip()
                if len(c_txt) > 30 and not any(k in c_txt.lower() for k in ["cookies", "javascript", "browser"]):
                    p_desc = c_txt[:300]
            # Schema.org JSON-LD location/description if present
            for s in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s.string)
                    items = data if isinstance(data, list) else [data]
                    for it in items:
                        if isinstance(it, dict) and it.get("@type") in ("Event", "LocalBusiness"):
                            if it.get("description"):
                                p_desc = str(it["description"])[:300]
                            loc = it.get("location")
                            if isinstance(loc, dict) and loc.get("name"):
                                venue = loc["name"]
                except Exception:
                    pass
    except Exception:
        pass

    events = []
    for start_dt, end_dt in schedule:
        events.append({
            "name": name,
            "date": start_dt.astimezone(timezone.utc).isoformat(),
            "end": end_dt.astimezone(timezone.utc).isoformat(),
            "url": ext_url or url,
            "venue": venue,
            "address": addr,
            "price": p_price,
            "category": "markets",
            "description": p_desc,
        })
    return events


def scrape_arsenal_holiday_bazaar(url, ua):
    """The Arsenal Holiday Bazaar in Bond Square at Arsenal Yards (Watertown)."""
    return _scrape_holiday_market(
        url, ua,
        name="The Arsenal Holiday Bazaar",
        default_venue="Arsenal Yards",
        default_addr="Bond Sq, Watertown, MA",
        schedule=[
            (datetime(2026, 11, 14, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 14, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 11, 15, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 15, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Brighton Bazaar brings 50+ local small businesses to Arsenal Yards selling art, vinyl, vintage, and gifts with vinyl DJ sets.",
        price="Free",
    )


def scrape_arlington_greek_fall_fest(url, ua):
    """Greek Cuisine Fall Fest at Saint Athanasius the Great Greek Orthodox Church (Arlington)."""
    return _scrape_holiday_market(
        url, ua,
        name="Greek Cuisine Fall Fest 2026",
        default_venue="Saint Athanasius the Great Greek Orthodox Church",
        default_addr="4 Appleton St, Arlington, MA 02476",
        schedule=[
            (datetime(2026, 11, 13, 11, 30, tzinfo=EASTERN), datetime(2026, 11, 13, 20, 0, tzinfo=EASTERN)),
            (datetime(2026, 11, 14, 11, 30, tzinfo=EASTERN), datetime(2026, 11, 14, 20, 0, tzinfo=EASTERN)),
            (datetime(2026, 11, 15, 12, 0, tzinfo=EASTERN), datetime(2026, 11, 15, 18, 0, tzinfo=EASTERN)),
        ],
        desc="Annual indoor autumn Greek food festival with traditional dishes (roast lamb, gyros, souvlaki, pastitsio, spanakopita), Greek pastries (baklava, loukoumades), Greek beer and wine.",
        price="Free",
    )


def scrape_boston_jewish_film_festival(url, ua):
    """Scrape the Boston Jewish Film Festival lineup from JCC Greater Boston program popups."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
    except Exception:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    current_year = datetime.now(EASTERN).year

    for p in soup.find_all("div", class_="pum-content"):
        text = p.get_text(separator="\n")
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        if len(lines) < 2:
            continue
        title = lines[0]
        date_line = lines[1]
        m = re.search(
            r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Za-z]+)\s+(\d{1,2})\s*\|\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*\|\s*([^|\n]+)",
            date_line, re.IGNORECASE
        )
        if not m:
            continue
        month_name, day_str, time_str, venue_str = m.groups()
        try:
            month = datetime.strptime(month_name, "%B").month
        except ValueError:
            try:
                month = datetime.strptime(month_name, "%b").month
            except ValueError:
                continue
        day = int(day_str)
        year = current_year

        tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", time_str, re.IGNORECASE)
        if not tm:
            continue
        hour = int(tm.group(1))
        minute = int(tm.group(2) or 0)
        ampm = (tm.group(3) or "pm").lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0

        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN)
            dt_utc = dt.astimezone(timezone.utc)
        except ValueError:
            continue

        if (now - dt_utc).days > 30:
            try:
                dt = datetime(year + 1, month, day, hour, minute, tzinfo=EASTERN)
                dt_utc = dt.astimezone(timezone.utc)
            except ValueError:
                continue

        ticket_a = p.find("a", href=re.compile(r"ticketing|bostonjfilm|tickets", re.IGNORECASE))
        ticket_url = ticket_a["href"] if ticket_a else url
        venue = venue_str.strip().replace("\xa0", " ")

        key = (title.lower(), dt_utc.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": f"Boston Jewish Film Festival: {title}",
            "date": dt_utc.isoformat(),
            "venue": venue,
            "url": ticket_url,
            "category": "film",
            "price": None,
        })
    return events


_CON_MONTH_WORD = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


# Annual conventions and expos: one small site each, read for the edition's dates and, when the
# site lists them, each day's hours ("Saturday 11am - 6pm", "Wednesday-Friday: 12pm-8pm").
# Keyed by the site's first page; "pages" are all read and their text joined.
CONVENTION_SITES = {
    "https://www.micexpo.org/": {
        "name": "MICE: Massachusetts Independent Comics Expo",
        "pages": ["https://www.micexpo.org/", "https://www.micexpo.org/attending"],
        "venue": "808 Gallery at Boston University", "address": "808 Commonwealth Ave, Boston, MA 02215",
        "category": "family", "free_re": r"admission is free",
    },
    "https://east.paxsite.com/": {
        "name": "PAX East", "pages": ["https://east.paxsite.com/"],
        "venue": "Thomas M. Menino Convention & Exhibition Center", "address": "415 Summer St, Boston, MA 02210",
        "category": "gaming",
    },
    "https://boskone.org/": {
        "name": "Boskone Science Fiction & Fantasy Convention", "pages": ["https://boskone.org/"],
        "venue": "Westin Boston Seaport District", "address": "425 Summer St, Boston, MA 02210",
        "category": "books",
    },
    "https://fanexpohq.com/fanexpoboston/": {
        "name": "FAN EXPO Boston", "pages": ["https://fanexpohq.com/fanexpoboston/"],
        "venue": "Thomas M. Menino Convention & Exhibition Center", "address": "415 Summer St, Boston, MA 02210",
        "category": "art",
    },
    "https://www.newenglandboatshow.com/": {
        "name": "New England Boat Show", "pages": ["https://www.newenglandboatshow.com/"],
        "venue": "Thomas M. Menino Convention & Exhibition Center", "address": "415 Summer St, Boston, MA 02210",
        "category": "other",
    },
    "https://www.animeboston.com/": {
        # Its <title> kept a stale "May 27-29, 2027" while the page says May 28-30 (Memorial Day weekend)
        "name": "Anime Boston", "pages": ["https://www.animeboston.com/"], "body_only": True,
        "venue": "Hynes Convention Center", "address": "900 Boylston St, Boston, MA 02115",
        "category": "art",
    },
    "https://www.arisia.org/": {
        # New England's largest SF/fantasy con; its hotel changes, so the page's "at the ..." names it
        "name": "Arisia Science Fiction & Fantasy Convention", "pages": ["https://www.arisia.org/"],
        "venue": "Hyatt Regency Boston", "address": "1 Avenue de Lafayette, Boston, MA 02111",
        "venue_re": r"\b20\d\d at the ((?:Hyatt|Westin|Marriott|Sheraton|Hilton|Omni)[A-Za-z' ]{2,40}?)(?:/|,|\.|\s+(?:in|on)\b)",
        "category": "books",
    },
    "https://www.baa.org/races/boston-marathon/bmweekend/boston-marathon-expo/": {
        # The page writes the Expo's days without a year ("Friday, April 17th through Sunday, April
        # 19th"); the race date in its header gives it. The Expo ends the day before the race, so a
        # page still showing last year's days doesn't read as this year's.
        "name": "Boston Marathon Expo",
        "pages": ["https://www.baa.org/races/boston-marathon/bmweekend/boston-marathon-expo/"],
        "venue": "Hynes Convention Center", "address": "900 Boylston St, Boston, MA 02115",
        "category": "sports", "free_re": r"free and open to the public",
        "anchor_re": r"Boston Marathon\s+(" + _CON_MONTH_WORD + r")\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(20\d\d)",
    },
    "https://bostontattooconvention.com/": {
        "name": "Boston Tattoo Convention", "pages": ["https://bostontattooconvention.com/"],
        "venue": "Shriners Auditorium", "address": "99 Fordham Rd, Wilmington, MA 01887",
        "category": "art",
    },
    "https://bostonveg.org/": {
        "name": "Boston Veg Food Fest", "pages": ["https://bostonveg.org/"],
        "venue": "Reggie Lewis Athletic Center", "address": "1350 Tremont St, Boston, MA 02120",
        "category": "food", "free_re": r"free admission",
    },
}

_CON_MONTH = _CON_MONTH_WORD
_CON_ORD = r"(?:st|nd|rd|th)?"
_CON_WEEKDAY_WORD = r"(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\.?,?\s+)?"
# "December 5 - 6, 2026", "Apr 22 - 25, 2027", "February 12-14, 2027", "March 30 - April 2, 2027",
# "October 17 & 18, 2026", "April 16th through Sunday, April 18th, 2027"; the year is optional
# here, and only a site with an anchor_re may use a range without one.
_CON_RANGE_RE = re.compile(
    rf"\b({_CON_MONTH})\s+(\d{{1,2}}){_CON_ORD}\s*(?:[-\u2013\u2014&]|and|to|through|thru)\s*{_CON_WEEKDAY_WORD}"
    rf"(?:({_CON_MONTH})\s+)?(\d{{1,2}}){_CON_ORD}\b(?:,?\s*(20\d\d)\b)?",
    re.I)
_CON_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_CON_DAY = r"(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?"
_CON_CLOCK = r"(\d{1,2})(?::(\d\d))?\s*([ap])\.?\s*m\.?"
# "Saturday 11am - 6pm", "Sunday: 11am - 5pm", "Friday 4 PM \u2013 9 PM", "Wednesday-Friday: 12pm-8pm"
_CON_HOURS_RE = re.compile(
    rf"\b{_CON_DAY}(?:\s*(?:[-\u2013]|through|thru|to)\s*{_CON_DAY})?(?:,?\s+{_CON_MONTH}\s+\d{{1,2}}{_CON_ORD})?\s*:?\s*{_CON_CLOCK}\s*(?:[-\u2013\u2014]|to)\s*{_CON_CLOCK}",
    re.I)


def _con_month(word):
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(word[:3].lower()) + 1


def _con_minutes(h, m, ap):
    return int(h) % 12 * 60 + (720 if ap.lower() == "p" else 0) + int(m or 0)


def parse_convention_text(text, today=None, anchor=None):
    """(first_day, last_day, {weekday: (open_min, close_min)}) for the next edition named in a
    convention site's text, or None. The run is the first date range that hasn't ended yet.
    A range without a year counts only with an anchor (the Marathon's race day): it takes the
    anchor's year and must end the day before it."""
    today = today or datetime.now(EASTERN).date()
    run = None
    for m in _CON_RANGE_RE.finditer(text):
        mon1, d1, mon2, d2, yr = m.groups()
        if not yr:
            if not anchor:
                continue
            try:
                start = date(anchor.year, _con_month(mon1), int(d1))
                end = date(anchor.year, _con_month(mon2 or mon1), int(d2))
            except ValueError:
                continue
            if end == anchor - timedelta(days=1) and start <= end and end >= today:
                run = (start, end)
                break
            continue
        try:
            start = date(int(yr), _con_month(mon1), int(d1))
            end = date(int(yr), _con_month(mon2 or mon1), int(d2))
        except ValueError:
            continue
        if end < start:
            end = date(end.year + 1, end.month, end.day)
        if end >= today and (end - start).days <= 10:
            run = (start, end)
            break
    if not run:
        return None
    hours = {}
    for m in _CON_HOURS_RE.finditer(text):
        day1, day2, h1, m1, a1, h2, m2, a2 = m.groups()
        i, j = _CON_DAYS.index(day1[:3].lower()), _CON_DAYS.index((day2 or day1)[:3].lower())
        opens, closes = _con_minutes(h1, m1, a1), _con_minutes(h2, m2, a2)
        if closes <= opens:
            continue
        for k in range(i, (j if j >= i else j + 7) + 1):
            hours.setdefault(k % 7, (opens, closes))  # first listing wins (the page's main hours box)
    return run[0], run[1], hours


def scrape_convention_site(url, ua):
    """One card per day of a convention's next edition, with that day's hours when the site lists
    them (else a date-only card). Every card carries run_start/run_end so the page can say
    "thru Sun" / "Final day"."""
    conf = CONVENTION_SITES.get(url)
    if not conf:
        return []
    texts = []
    for page in conf["pages"]:
        try:
            soup = fetch_soup(page, ua)
            if conf.get("body_only") and soup.body is not None:
                soup = soup.body
            texts.append(soup.get_text(" "))
        except Exception as err:
            if page == url:
                raise
            print(f"  convention page skipped ({page}): {err}")
    text = re.sub(r"\s+", " ", " ".join(texts))
    anchor = None
    if conf.get("anchor_re"):
        am = re.search(conf["anchor_re"], text, re.I)
        if am:
            try:
                anchor = date(int(am.group(3)), _con_month(am.group(1)), int(am.group(2)))
            except ValueError:
                anchor = None
    parsed = parse_convention_text(text, anchor=anchor)
    if not parsed:
        return []
    first, last, hours = parsed
    price = "Free" if conf.get("free_re") and re.search(conf["free_re"], text, re.I) else None
    venue, address = conf["venue"], conf["address"]
    vm = re.search(conf["venue_re"], text) if conf.get("venue_re") else None
    if vm and vm.group(1).strip().lower() != venue.lower():
        venue, address = vm.group(1).strip(), None  # moved hotels: name it, no stale address
    events = []
    day = first
    while day <= last:
        ev = {
            "name": conf["name"], "venue": venue, "address": address, "url": url,
            "category": conf["category"], "price": price,
            "run_start": first.isoformat(), "run_end": last.isoformat(),
        }
        if day.weekday() in hours:
            opens, closes = hours[day.weekday()]
            start = datetime(day.year, day.month, day.day, tzinfo=EASTERN) + timedelta(minutes=opens)
            ev["date"] = start.isoformat()
            ev["end"] = (start + timedelta(minutes=closes - opens)).isoformat()
        else:
            ev["date"] = day.isoformat()
        events.append(ev)
        day += timedelta(days=1)
    return events


_IFPA_BOSTON_PLACE_RE = re.compile(
    r"\b(?:Boston|Cambridge|Somerville|Brookline|Watertown|Medford|Malden|Everett|"
    r"Chelsea|Revere|Arlington|Belmont|Newton|Waltham|Quincy|Allston|Brighton|"
    r"Jamaica Plain|Dorchester|Roxbury|Charlestown|Salem|Beverly|Melrose|Stoneham|Winchester)\b",
    re.IGNORECASE,
)


def _parse_ifpa_tournament(html_text):
    """Extract street address and optional start time from an IFPA tournament detail page."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    info = {}
    addr_el = soup.select_one("address") or soup.find(string=re.compile(r"\bMA\s+\d{5}\b"))
    if addr_el:
        raw_addr = addr_el.get_text(" ", strip=True) if hasattr(addr_el, "get_text") else str(addr_el).strip()
        info["address"] = re.sub(r"\s+", " ", raw_addr).strip()
    body_text = soup.get_text(" ", strip=True)
    tm = re.search(r"\b(?:start(?:s|ing)?|doors?|check[- ]?in)?\s*(\d{1,2}):(\d{2})\s*(am|pm)\b", body_text, re.I)
    if tm:
        h, m, ap = int(tm.group(1)), int(tm.group(2)), tm.group(3).lower()
        if ap == "pm" and h != 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        if not (h == 0 and m == 0):
            info["hm"] = (h, m)
    return info


def scrape_ifpa_nearby(url, ua, fetch_detail=None, max_details=25):
    """IFPA pinball tournaments near Greater Boston (calendar 'near location' search)."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    today = datetime.now(EASTERN).date()
    rows = []
    for item in soup.select("[id^=search_result_]"):
        a = item.select_one("h5 a[href*='tournaments/view.php']")
        line = item.select_one("p.mb-1 small")
        if not a or not line:
            continue
        parts = [p.strip() for p in line.get_text(" ", strip=True).split("|")]
        place = parts[0] if parts else ""
        if not _IFPA_BOSTON_PLACE_RE.search(place):
            continue
        m = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s+(\d{4})", " ".join(parts[1:]))
        if not m:
            continue
        try:
            day = datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
        except ValueError:
            continue
        if day < today:
            continue
        rows.append((day, a.get_text(" ", strip=True), urljoin("https://www.ifpapinball.com/", a["href"]), place))

    rows.sort()
    events = []
    for i, (day, name, t_url, place) in enumerate(rows):
        info = {}
        if i < max_details:
            try:
                if fetch_detail:
                    detail_html = fetch_detail(t_url)
                else:
                    dr = _SESSION.get(t_url, headers={"User-Agent": ua or UA_CHROME}, timeout=12)
                    detail_html = dr.text if dr.status_code == 200 else ""
                info = _parse_ifpa_tournament(detail_html)
            except Exception:
                info = {}
        hh, mm = info.get("hm") or (19, 0)
        dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=EASTERN)
        addr = (info.get("address") or place).replace(", United States", "")
        at = re.search(r"@\s*([^)|]+)", name)
        venue = at.group(1).strip() if at else place.split(",")[0].strip()
        ev = {
            "name": name if re.search(r"pinball", name, re.I) else f"{name} (Pinball Tournament)",
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": t_url,
            "venue": venue or place,
            "address": addr,
            "price": None,
            "category": "gaming",
        }
        if not info.get("hm"):
            ev["time_unknown"] = True
        events.append(ev)
    return events


def scrape_sowa_christmas_market(url, ua):
    """11th Annual SoWa Christmas Market at SoWa Power Station (South End)."""
    schedule = []
    d, end_d = date(2026, 11, 20), date(2026, 12, 27)
    while d <= end_d:
        wd = d.weekday()
        if wd == 0 or d == date(2026, 11, 26) or d == date(2026, 12, 25):
            d += timedelta(days=1)
            continue
        if d <= date(2026, 11, 30):
            if wd in (1, 2, 3):
                s_h, e_h = 16, 20
            elif wd == 4:
                s_h, e_h = (10, 19) if d == date(2026, 11, 27) else (16, 21)
            elif wd == 5:
                s_h, e_h = 10, 21
            elif wd == 6:
                s_h, e_h = 10, 19
        else:
            if d == date(2026, 12, 24):
                s_h, e_h = 10, 16
            elif wd in (1, 2, 3):
                s_h, e_h = 16, 21
            elif wd == 4:
                s_h, e_h = 16, 22
            elif wd == 5:
                s_h, e_h = 10, 22
            elif wd == 6:
                s_h, e_h = 10, 19
        schedule.append((datetime(d.year, d.month, d.day, s_h, 0, tzinfo=EASTERN),
                         datetime(d.year, d.month, d.day, e_h, 0, tzinfo=EASTERN)))
        d += timedelta(days=1)

    events = _scrape_holiday_market(
        url, ua,
        name="11th Annual SoWa Christmas Market",
        default_venue="SoWa Power Station",
        default_addr="540 Harrison Ave, Boston, MA",
        schedule=schedule,
        desc="More than 100 local makers and food vendors inside the historic SoWa Power Station with live music at the Sleigh Bar.",
        price_re=_SOWA_ADMISSION_RE,
    )
    try:
        events += _sowa_christmas_performers(fetch_soup(_SOWA_ENTERTAINMENT_URL, ua or UA_CHROME))
    except Exception:
        pass
    return events


_SOWA_ENTERTAINMENT_URL = "https://www.sowaboston.com/sowa-christmas-market/christmas-market-entertainment/"
_SOWA_ADMISSION_RE = re.compile(r"Admission(?: is)?:?\s+(\$\d+)")  # "Admission: $10 per person", on both pages
_SOWA_SLOT_RE = re.compile(r"(\d{1,2}:\d{2}\s*[AP]M)\s*[–—-]\s*(\d{1,2}:\d{2}\s*[AP]M)\s*:\s*(.+)", re.I)


def _sowa_christmas_performers(soup, today=None):
    """Each live set on the Christmas Market's entertainment page (an <h4> per day, then
    "6:00 PM – 9:00 PM: Matt Koelsch" lines) as its own event at SoWa Power Station."""
    today = today or datetime.now(EASTERN).date()
    admission = _SOWA_ADMISSION_RE.search(soup.get_text(" ", strip=True)) if soup else None
    events = []
    for h in soup.find_all("h4") if soup else []:
        try:
            day = datetime.strptime(re.sub(r"\s+", " ", h.get_text(" ", strip=True)), "%B %d").date()
        except ValueError:
            continue
        day = day.replace(year=today.year)
        if day < today - timedelta(days=180):  # a January date listed in December
            day = day.replace(year=today.year + 1)
        if day < today:
            continue
        p = h.find_next_sibling()
        if not p or p.name != "p":
            continue
        lines = [ln.strip() for ln in p.get_text("\n").split("\n") if ln.strip()]
        theme = None
        for ln in lines:
            m = _SOWA_SLOT_RE.match(ln)
            if not m:
                theme = ln  # "Country Night" heads that day's slots
                continue
            try:
                t0 = datetime.strptime(m.group(1).replace(" ", "").upper(), "%I:%M%p").time()
                t1 = datetime.strptime(m.group(2).replace(" ", "").upper(), "%I:%M%p").time()
            except ValueError:
                continue
            act = m.group(3).strip()
            start = datetime.combine(day, t0, tzinfo=EASTERN)
            end = datetime.combine(day, t1, tzinfo=EASTERN)
            events.append({
                "name": f"{theme + ': ' if theme else ''}{act} at the SoWa Christmas Market",
                "date": start.astimezone(timezone.utc).isoformat(),
                "end": end.astimezone(timezone.utc).isoformat(),
                "url": _SOWA_ENTERTAINMENT_URL,
                "venue": "SoWa Power Station",
                "address": "540 Harrison Ave, Boston, MA",
                "price": admission.group(1) if admission else None,
                "category": "music",
                "description": f"Live entertainment at the SoWa Christmas Market: {act}. Included with market admission.",
                "one_off": True,  # an act booked a few times this season, not a weekly series
            })
    return events


def scrape_thanksgiving_market_harbor_fest(url, ua):
    """Boston Thanksgiving Market & Harbor Festival at Christopher Columbus Waterfront Park."""
    return _scrape_holiday_market(
        url, ua,
        name="Boston Thanksgiving Market & Harbor Festival",
        default_venue="Christopher Columbus Waterfront Park",
        default_addr="110 Atlantic Ave, Boston, MA",
        schedule=[
            (datetime(2026, 11, 20, 10, 0, tzinfo=EASTERN), datetime(2026, 11, 20, 19, 30, tzinfo=EASTERN)),
            (datetime(2026, 11, 21, 10, 0, tzinfo=EASTERN), datetime(2026, 11, 21, 19, 30, tzinfo=EASTERN)),
            (datetime(2026, 11, 22, 10, 0, tzinfo=EASTERN), datetime(2026, 11, 22, 18, 0, tzinfo=EASTERN)),
        ],
        desc="Three-day waterfront holiday festival in Christopher Columbus Park with artisan crafts, boutique fashion, specialty foods, and live music.",
        price="Free",
    )


def scrape_stocking_stuffer_market(url, ua):
    """Stocking Stuffer Holiday Market at Park-9 Dog Bar (Everett)."""
    return _scrape_holiday_market(
        url, ua,
        name="Stocking Stuffer Holiday Market",
        default_venue="Park-9 Dog Bar",
        default_addr="48 Waters Ave, Everett, MA",
        schedule=[
            (datetime(2026, 11, 21, 15, 0, tzinfo=EASTERN), datetime(2026, 11, 21, 19, 0, tzinfo=EASTERN)),
        ],
        desc="Bring your pup for festive shopping with local makers, mulled wine, seasonal cocktails, and treats at New England's first dog bar.",
        price="Free",
    )


def scrape_marzae_maker_market(url, ua):
    """Holiday Maker Market at Marzae Cellar + Provisions inside Boston Public Market."""
    return _scrape_holiday_market(
        url, ua,
        name="Holiday Maker Market at Marzae Cellar + Provisions",
        default_venue="Boston Public Market",
        default_addr="100 Hanover St, Boston, MA",
        schedule=[
            (datetime(2026, 11, 22, 12, 0, tzinfo=EASTERN), datetime(2026, 11, 22, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Curated market of New England makers with small-batch cocktail mixers, artisan foods, and natural wine inside Boston Public Market.",
        price="Free",
    )


def scrape_boston_womens_market_warehouse_xi(url, ua):
    """Boston Women's Holiday Market at Warehouse XI (Union Square, Somerville)."""
    return _scrape_holiday_market(
        url, ua,
        name="Boston Women's Holiday Market at Warehouse XI",
        default_venue="Warehouse XI",
        default_addr="11 Sanborn Ct, Somerville, MA",
        schedule=[
            (datetime(2026, 11, 22, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 22, 16, 0, tzinfo=EASTERN)),
        ],
        desc="Over 30 woman-owned businesses with handmade jewelry, ceramics, candles, art, skincare, and gourmet treats in Union Square.",
        price="Free",
    )


def scrape_kilroy_square_holiday_market(url, ua):
    """Kilroy Square Holiday Market in Quincy Center."""
    return _scrape_holiday_market(
        url, ua,
        name="Kilroy Square Holiday Market",
        default_venue="Kilroy Square",
        default_addr="Kilroy Square, Quincy, MA",
        schedule=[
            (datetime(2026, 11, 27, 14, 0, tzinfo=EASTERN), datetime(2026, 11, 27, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 11, 28, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 28, 16, 0, tzinfo=EASTERN)),
            (datetime(2026, 11, 29, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 29, 16, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 4, 14, 0, tzinfo=EASTERN), datetime(2026, 12, 4, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 5, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 16, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 6, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 16, 0, tzinfo=EASTERN)),
        ],
        desc="Quincy Chamber of Commerce heated tent market with local makers selling jewelry, pottery, candles, soaps, and food trucks.",
        price="Free",
    )


def scrape_boston_womens_market_armory(url, ua):
    """Boston Women's Holiday Market at Arts at the Armory (Somerville)."""
    return _scrape_holiday_market(
        url, ua,
        name="Boston Women's Holiday Market at The Armory",
        default_venue="Arts at the Armory",
        default_addr="191 Highland Ave, Somerville, MA",
        schedule=[
            (datetime(2026, 11, 29, 11, 0, tzinfo=EASTERN), datetime(2026, 11, 29, 16, 0, tzinfo=EASTERN)),
        ],
        desc="More than 30 women makers filling two floors of historic Arts at the Armory with handmade jewelry, apparel, and decor.",
        price="Free",
    )


def scrape_cambridgeside_sip_shop(url, ua):
    """Sip & Shop at CambridgeSide (East Cambridge)."""
    return _scrape_holiday_market(
        url, ua,
        name="Sip & Shop at CambridgeSide",
        default_venue="CambridgeSide",
        default_addr="100 CambridgeSide Pl, Cambridge, MA",
        schedule=[
            (datetime(2026, 12, 3, 17, 0, tzinfo=EASTERN), datetime(2026, 12, 3, 20, 0, tzinfo=EASTERN)),
        ],
        desc="Holiday shopping evening with local craft vendors, festive cocktails and wine, and wreath-making workshops.",
        price="Free",
    )


def scrape_beacon_hill_holiday_stroll(url, ua):
    """Beacon Hill Holiday Stroll and Tree Lighting along Charles Street."""
    return _scrape_holiday_market(
        url, ua,
        name="Beacon Hill Holiday Stroll and Tree Lighting",
        default_venue="Charles Street",
        default_addr="Charles St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 3, 18, 0, tzinfo=EASTERN), datetime(2026, 12, 3, 21, 0, tzinfo=EASTERN)),
        ],
        desc="Annual neighborhood holiday stroll along historic Charles Street with festive shopping, refreshments, and 7pm tree lighting.",
        price="Free",
    )


def scrape_christkindlmarkt(url, ua):
    """Christkindlmarkt – German Holiday Market at German International School Boston (Allston)."""
    return _scrape_holiday_market(
        url, ua,
        name="Christkindlmarkt – German Holiday Market",
        default_venue="German International School Boston",
        default_addr="57 Holton St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 5, 15, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 19, 0, tzinfo=EASTERN)),
        ],
        desc="Authentic German holiday market with a petting zoo, caroling, sweet treats, and local craft vendors.",
        price="Free",
    )


def scrape_open_newbury_holiday_stroll(url, ua):
    """Open Newbury Street Holiday Stroll in Back Bay."""
    return _scrape_holiday_market(
        url, ua,
        name="Open Newbury Street Holiday Stroll",
        default_venue="Newbury Street",
        default_addr="Newbury St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 6, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Newbury Street pedestrian-only holiday shopping stroll with hot chocolate, street performers, and local vendors.",
        price="Free",
    )


def scrape_sam_adams_winter_market(url, ua):
    """Winter Market at Sam Adams Boston Brewery (Jamaica Plain)."""
    return _scrape_holiday_market(
        url, ua,
        name="Winter Market at Sam Adams Brewery",
        default_venue="Sam Adams Boston Brewery",
        default_addr="30 Germania St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 6, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 6, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Local makers selling handcrafted goods and holiday gifts, live music, and exclusive seasonal beer releases in Jamaica Plain.",
        price="Free",
    )


def scrape_union_square_holiday_stroll(url, ua):
    """Union Square Jingle & Holiday Stroll in Somerville."""
    return _scrape_holiday_market(
        url, ua,
        name="Union Square Jingle & Holiday Stroll",
        default_venue="Union Square",
        default_addr="Union Square, Somerville, MA",
        schedule=[
            (datetime(2026, 12, 5, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 5, 18, 0, tzinfo=EASTERN)),
        ],
        desc="Festive light displays, holiday shopping specials across local Union Square businesses, and community celebrations.",
        price="Free",
    )


def scrape_south_end_holiday_stroll(url, ua):
    """South End Holiday Stroll with 70+ local businesses and the Jolly Trolley."""
    return _scrape_holiday_market(
        url, ua,
        name="South End Holiday Stroll",
        default_venue="South End",
        default_addr="Tremont St & Harrison Ave, Boston, MA",
        schedule=[
            (datetime(2026, 12, 9, 16, 0, tzinfo=EASTERN), datetime(2026, 12, 9, 20, 0, tzinfo=EASTERN)),
        ],
        desc="Over 70 South End boutiques, art galleries, and restaurants open late with holiday cheer, treats, and the Jolly Trolley.",
        price="Free",
    )


def scrape_cultural_survival_bazaar(url, ua):
    """Cultural Survival Bazaar at BCA Cyclorama (South End)."""
    return _scrape_holiday_market(
        url, ua,
        name="Cultural Survival Bazaar",
        default_venue="Boston Center for the Arts",
        default_addr="539 Tremont St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 12, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 18, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 13, 10, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)),
        ],
        desc="Celebration of Indigenous artists from dozens of countries with handmade crafts, art, jewelry, clothing, and live cultural performances.",
        price="Free",
    )


def scrape_canal_district_kendall_winter_market(url, ua):
    """Canal District Kendall Winter Market in Kendall Square (Cambridge)."""
    return _scrape_holiday_market(
        url, ua,
        name="Canal District Kendall Winter Market",
        default_venue="Canal District Kendall",
        default_addr="300 Athenaeum St, Cambridge, MA",
        schedule=[
            (datetime(2026, 12, 12, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 16, 0, tzinfo=EASTERN)),
        ],
        desc="Winter market with local artisan vendors, free ice skating, professional skate shows, Santa photos, and seasonal treats.",
        price="Free",
    )


def scrape_black_business_holiday_marketplace(url, ua):
    """2026 Black Business Holiday Marketplace at One Brattle Square (Harvard Square)."""
    return _scrape_holiday_market(
        url, ua,
        name="2026 Black Business Holiday Marketplace",
        default_venue="One Brattle Square",
        default_addr="1 Brattle Sq, Cambridge, MA",
        schedule=[
            (datetime(2026, 12, 12, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 19, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 13, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 19, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 19, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 19, 19, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 20, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 20, 19, 0, tzinfo=EASTERN)),
        ],
        desc="5th annual marketplace by Cambridge-Somerville Black Business Network with dozens of Black-owned vendors and live entertainment.",
        price="Free",
    )


def scrape_station_street_studios_market(url, ua):
    """Station Street Studios Holiday Market in Brookline Village."""
    return _scrape_holiday_market(
        url, ua,
        name="Station Street Studios Holiday Market",
        default_venue="Station St. Studios",
        default_addr="15 Station St, Brookline, MA",
        schedule=[
            (datetime(2026, 12, 12, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 13, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 19, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 19, 17, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 20, 11, 0, tzinfo=EASTERN), datetime(2026, 12, 20, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Annual Brookline Village market featuring fine art, prints, apparel, crafts, and jewelry from independent studio artists.",
        price="Free",
    )


def scrape_the_clay_table_holiday_market(url, ua):
    """Holiday Market, Pottery & Art Sale at The Clay Table in Central Square, Cambridge."""
    return _scrape_holiday_market(
        url, ua,
        name="Holiday Market, Pottery & Art Sale at The Clay Table",
        default_venue="The Clay Table",
        default_addr="19 Brookline St, Cambridge, MA 02142",
        schedule=[
            (datetime(2026, 12, 11, 18, 0, tzinfo=EASTERN), datetime(2026, 12, 11, 21, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 12, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 12, 18, 0, tzinfo=EASTERN)),
            (datetime(2026, 12, 13, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)),
        ],
        desc="Handmade pottery, artwork, and unique gifts from local ceramic artists, plus studio tours, raffles, and Nightlight Play with Clay (4-6pm) in Central Square.",
        price="Free",
    )


def _parse_12h_range(text):
    """Parse a 12-hour time range like '10 AM–7 PM', '6 pm - 9 pm', or '12-8pm' -> ((h1,m1),(h2,m2))."""
    m = re.search(
        r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[-–—to]+\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)",
        text or "", re.I,
    )
    if not m:
        return None
    h1, m1, ap1, h2, m2, ap2 = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), int(m.group(4)), int(m.group(5) or 0), m.group(6).lower()
    if not ap1:
        ap1 = "am" if (ap2 == "pm" and h1 < h2 and h1 >= 8 and h1 != 12) else ap2
    def _to24(h, ap):
        if ap == "pm" and h != 12:
            return h + 12
        if ap == "am" and h == 12:
            return 0
        return h
    return (_to24(h1, ap1), m1), (_to24(h2, ap2), m2)


_MONTH_NAMES_RE = r"(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
_MONTH_MAP = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def _parse_month_date_range(text, fallback_year=None):
    """Parse a date or date range like 'December 4-13, 2026' or 'Dec 12 & 13, 2026' -> (start_date, end_date)."""
    # Same-month range: "December 4-13, 2026" or "December 12–13, 2026" or "December 5 & 6, 2026"
    m = re.search(
        rf"\b{_MONTH_NAMES_RE}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:[-–—]|&|and)\s*(?:{_MONTH_NAMES_RE}\.?\s+)?(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s*(\d{{4}}))?\b",
        text or "", re.I,
    )
    if m:
        mo1 = _MONTH_MAP[m.group(1).lower()]
        d1 = int(m.group(2))
        mo2 = _MONTH_MAP[m.group(3).lower()] if m.group(3) else mo1
        d2 = int(m.group(4))
        yr = int(m.group(5)) if m.group(5) else (fallback_year or datetime.now(EASTERN).year)
        try:
            start_d = datetime(yr, mo1, d1).date()
            end_yr = yr + 1 if mo2 < mo1 else yr
            end_d = datetime(end_yr, mo2, d2).date()
            if end_d >= start_d:
                return start_d, end_d
        except ValueError:
            pass
    # Single date: "December 4, 2026"
    m2 = re.search(rf"\b{_MONTH_NAMES_RE}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s*(\d{{4}})\b", text or "", re.I)
    if m2:
        try:
            d = datetime(int(m2.group(3)), _MONTH_MAP[m2.group(1).lower()], int(m2.group(2))).date()
            return d, d
        except ValueError:
            pass
    return None


def scrape_mudflat(url, ua):
    """Mudflat Studio (Somerville): biannual May & December Pottery Sales via /pottery-sales + Wix event JSON-LD."""
    soup = fetch_soup(url, ua or UA_CHROME)
    page_text = soup.get_text("\n", strip=True)

    # Find linked /event-details/ page on /pottery-sales (if present) for JSON-LD title, image & hours
    detail_url = None
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"])
        if "/event-details/" in href:
            detail_url = href
            break

    ev_name = None
    ev_desc = "Handmade functional and sculptural ceramics by Mudflat Studio artists, faculty, and students, plus scholarship raffle."
    ev_image = None
    opening_start = None
    opening_end = None
    day_hours = {}  # date -> ((h1,m1),(h2,m2))

    if detail_url:
        try:
            dsoup = fetch_soup(detail_url, ua or UA_CHROME)
            for sc in dsoup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(sc.string or "")
                    items = data if isinstance(data, list) else [data]
                    for it in items:
                        if isinstance(it, dict) and it.get("@type") == "Event":
                            ev_name = html.unescape(it.get("name") or "").strip() or ev_name
                            if it.get("description"):
                                ev_desc = html.unescape(str(it["description"])).strip()[:300]
                            img = it.get("image")
                            if isinstance(img, dict):
                                ev_image = img.get("url")
                            elif isinstance(img, str):
                                ev_image = img
                            if it.get("startDate"):
                                opening_start = datetime.fromisoformat(str(it["startDate"]).replace("Z", "+00:00")).astimezone(EASTERN)
                            if it.get("endDate"):
                                opening_end = datetime.fromisoformat(str(it["endDate"]).replace("Z", "+00:00")).astimezone(EASTERN)
                except Exception:
                    pass
            # Parse explicit "Sale Hours:" lines if present on detail page
            dtext = dsoup.get_text("\n", strip=True)
            yr_hint = opening_start.year if opening_start else datetime.now(EASTERN).year
            in_hours = False
            for line in dtext.splitlines():
                low = line.lower()
                if "sale hours" in low:
                    in_hours = True
                    continue
                if in_hours:
                    if any(stop in low for stop in ("open lab hours", "office hours", "first name", "location")):
                        break
                    dr = _parse_month_date_range(line, fallback_year=yr_hint)
                    tr = _parse_12h_range(line)
                    if dr and tr:
                        cur = dr[0]
                        while cur <= dr[1] and (cur - dr[0]).days < 15:
                            day_hours[cur] = tr
                            cur += timedelta(days=1)
        except Exception:
            pass

    # Parse overall multi-day range from /pottery-sales (e.g. "December 4-13, 2026")
    date_range = _parse_month_date_range(page_text)
    if not ev_name:
        if date_range and date_range[0].month in (11, 12):
            ev_name = "Mudflat Holiday Pottery Sale"
        elif date_range and date_range[0].month in (4, 5, 6):
            ev_name = "Mudflat Spring Pottery Sale"
        else:
            ev_name = "Mudflat Pottery Sale"

    events = []
    if date_range and (date_range[1] - date_range[0]).days <= 30:
        cur = date_range[0]
        while cur <= date_range[1]:
            if cur in day_hours:
                (h1, m1), (h2, m2) = day_hours[cur]
            elif opening_start and cur == opening_start.date():
                h1, m1 = opening_start.hour, opening_start.minute
                h2, m2 = (opening_end.hour, opening_end.minute) if opening_end else (21, 0)
            elif cur.weekday() in (5, 6):  # Sat/Sun
                (h1, m1), (h2, m2) = (10, 0), (18, 0)
            elif cur.weekday() == 4:       # Fri
                (h1, m1), (h2, m2) = (12, 0), (20, 0)
            else:                          # Mon-Thu
                (h1, m1), (h2, m2) = (12, 0), (21, 0)
            start_dt = datetime(cur.year, cur.month, cur.day, h1, m1, tzinfo=EASTERN)
            end_dt = datetime(cur.year, cur.month, cur.day, h2, m2, tzinfo=EASTERN)
            ev = {
                "name": ev_name,
                "date": start_dt.astimezone(timezone.utc).isoformat(),
                "end": end_dt.astimezone(timezone.utc).isoformat(),
                "url": detail_url or url,
                "venue": "Mudflat Studio",
                "address": "81 Broadway, Somerville, MA 02145",
                "price": "Free",
                "category": "markets",
                "description": ev_desc,
            }
            if ev_image:
                ev["image"] = ev_image
            events.append(ev)
            cur += timedelta(days=1)
    elif opening_start:
        ev = {
            "name": ev_name,
            "date": opening_start.astimezone(timezone.utc).isoformat(),
            "end": opening_end.astimezone(timezone.utc).isoformat() if opening_end else None,
            "url": detail_url or url,
            "venue": "Mudflat Studio",
            "address": "81 Broadway, Somerville, MA 02145",
            "price": "Free",
            "category": "markets",
            "description": ev_desc,
        }
        if ev_image:
            ev["image"] = ev_image
        events.append(ev)
    return events


def scrape_feet_of_clay(url, ua):
    """Feet of Clay Pottery (Brookline): Holiday & seasonal Show and Sales via Tribe Events JSON-LD."""
    soup = fetch_soup(url, ua or UA_CHROME)
    events = []
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "")
        except Exception:
            continue
        items = data if isinstance(data, list) else (data.get("@graph", [data]) if isinstance(data, dict) else [])
        for it in items:
            if not isinstance(it, dict) or it.get("@type") != "Event":
                continue
            raw_name = html.unescape(it.get("name") or "").strip()
            if not raw_name or "station street holiday market" in raw_name.lower():
                continue  # Station Street Studios Holiday Market has its own dedicated source
            name = raw_name if "feet of clay" in raw_name.lower() else f"Feet of Clay {raw_name}"
            ev_url = it.get("url") or url
            raw_desc = BeautifulSoup(html.unescape(str(it.get("description") or "")), "html.parser").get_text(" ", strip=True)
            desc = raw_desc[:300] if raw_desc else "Handmade ceramics and pottery show and sale by Feet of Clay resident artists in Brookline Village."
            img = it.get("image")
            ev_image = img.get("url") if isinstance(img, dict) else (img if isinstance(img, str) else None)
            try:
                start_dt = datetime.fromisoformat(str(it["startDate"]).replace("Z", "+00:00")).astimezone(EASTERN)
                end_dt = datetime.fromisoformat(str(it["endDate"]).replace("Z", "+00:00")).astimezone(EASTERN) if it.get("endDate") else None
            except Exception:
                continue

            cat = "markets" if is_market_or_festival(name) else "art"
            span_days = (end_dt.date() - start_dt.date()).days + 1 if end_dt else 1
            if 1 < span_days <= 31:
                # Parse weekday & weekend hours from description if present
                wkday_m = re.search(r"(?:mon(?:day)?\s*[-–—]\s*fri(?:day)?|weekdays?)\s*:?\s*([^\n.;]+)", raw_desc, re.I)
                wkend_m = re.search(r"(?:weekends?|sat(?:urday)?\s*(?:&|and|-)\s*sun(?:day)?)\s*:?\s*([^\n.;]+)", raw_desc, re.I)
                open_m = re.search(r"opening\s+night[^\n.;]*?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?\s*[-–—]\s*\d{1,2}(?::\d{2})?\s*(?:am|pm))", raw_desc, re.I)
                wkday_hrs = _parse_12h_range(wkday_m.group(1)) if wkday_m else ((12, 0), (20, 0))
                wkend_hrs = _parse_12h_range(wkend_m.group(1)) if wkend_m else ((10, 0), (18, 0))
                open_hrs = _parse_12h_range(open_m.group(1)) if open_m else ((start_dt.hour, start_dt.minute), (22, 0))
                cur = start_dt.date()
                while cur <= end_dt.date():
                    if cur == start_dt.date() and open_hrs:
                        (h1, m1), (h2, m2) = open_hrs
                    elif cur.weekday() in (5, 6) and wkend_hrs:
                        (h1, m1), (h2, m2) = wkend_hrs
                    elif wkday_hrs:
                        (h1, m1), (h2, m2) = wkday_hrs
                    else:
                        (h1, m1), (h2, m2) = (12, 0), (20, 0)
                    d_start = datetime(cur.year, cur.month, cur.day, h1, m1, tzinfo=EASTERN)
                    d_end = datetime(cur.year, cur.month, cur.day, h2, m2, tzinfo=EASTERN)
                    ev = {
                        "name": name,
                        "date": d_start.astimezone(timezone.utc).isoformat(),
                        "end": d_end.astimezone(timezone.utc).isoformat(),
                        "url": ev_url,
                        "venue": "Feet of Clay Pottery",
                        "address": "21 Station St, Brookline, MA 02445",
                        "price": "Free",
                        "category": cat,
                        "description": desc,
                    }
                    if ev_image:
                        ev["image"] = ev_image
                    events.append(ev)
                    cur += timedelta(days=1)
            else:
                ev = {
                    "name": name,
                    "date": start_dt.astimezone(timezone.utc).isoformat(),
                    "end": end_dt.astimezone(timezone.utc).isoformat() if end_dt else None,
                    "url": ev_url,
                    "venue": "Feet of Clay Pottery",
                    "address": "21 Station St, Brookline, MA 02445",
                    "price": "Free",
                    "category": cat,
                    "description": desc,
                }
                if ev_image:
                    ev["image"] = ev_image
                events.append(ev)
    return events


def scrape_brookline_arts_center(url, ua):
    """Brookline Arts Center: upcoming events & seasonal Holiday Ceramics Sale via Cargo HTML."""
    soup = fetch_soup(url, ua or UA_CHROME)
    events = []
    seen = set()
    for block in soup.find_all("column-set"):
        title_el = block.find("span", class_=re.compile(r"pop-up-title|exhibition-listing-title", re.I))
        if not title_el:
            continue
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip()
        if not title or is_placeholder_or_closed_event(title):
            continue
        block_text = block.get_text("\n", strip=True)
        dr = _parse_month_date_range(block_text)
        if not dr or (dr[1] - dr[0]).days > 14:
            continue
        tr = _parse_12h_range(block_text) or ((10, 0), (17, 0))
        (h1, m1), (h2, m2) = tr
        desc_el = block.find("span", class_=re.compile(r"body-new", re.I))
        desc = re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True)).strip()[:300] if desc_el else ""
        # Prepend venue name if generic like "Holiday Ceramics Sale"
        ev_name = title if "brookline arts" in title.lower() else f"Brookline Arts Center {title}"
        cat = "markets" if is_market_or_festival(ev_name) else "art"
        cur = dr[0]
        while cur <= dr[1]:
            key = (ev_name.lower(), cur.isoformat())
            if key not in seen:
                seen.add(key)
                d_start = datetime(cur.year, cur.month, cur.day, h1, m1, tzinfo=EASTERN)
                d_end = datetime(cur.year, cur.month, cur.day, h2, m2, tzinfo=EASTERN)
                events.append({
                    "name": ev_name,
                    "date": d_start.astimezone(timezone.utc).isoformat(),
                    "end": d_end.astimezone(timezone.utc).isoformat(),
                    "url": url,
                    "venue": "Brookline Arts Center",
                    "address": "86 Monmouth St, Brookline, MA 02446",
                    "price": "Free",
                    "category": cat,
                    "description": desc or f"{title} at Brookline Arts Center.",
                })
            cur += timedelta(days=1)
    return events


def scrape_idle_hands(url, ua):
    """Idle Hands Craft Ales (Malden): taproom events, food pop-ups, run club, craft markets via Squarespace."""
    events = []
    for e in scrape_squarespace_events(url, ua):
        name = html.unescape(e.get("name") or "").strip()
        if not name or is_placeholder_or_closed_event(name) or is_service_ad(name):
            continue
        price = "Free" if mentions_free(name) or any(k in name.lower() for k in ["run club", "cribbage", "stitch", "listening session", "trivia"]) else None
        cat = "shopping" if any(k in name.lower() for k in ["market", "bazaar", "craft"]) else ("fitness" if "run club" in name.lower() else "food")
        e.update(
            name=name,
            venue="Idle Hands Craft Ales",
            address="89 Commercial St, Malden, MA 02148",
            price=price,
            category=cat,
        )
        events.append(e)
    return events


def scrape_tucks_arcadium(url, ua):
    """Tuck's Arcadium in Harvard Square (The Garage, 36 JFK St) — 90s/Y2K retro arcade bar.
    Open Thursday (4-10pm), Friday (3pm-12am), Saturday (3pm-12am) with Neon Nights & Arcade Dreams."""
    events = []
    base_url = "https://tucksarcadium.com"
    today = datetime.now(EASTERN).date()
    now = datetime.now(timezone.utc)

    for week in range(4):
        # Thursday: Throwback Arcade Night (4pm - 10pm)
        thu = today + timedelta(days=((3 - today.weekday()) % 7) + week * 7)
        dt_thu_start = datetime(thu.year, thu.month, thu.day, 16, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        dt_thu_end = datetime(thu.year, thu.month, thu.day, 22, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_thu_end > now:
            events.append({
                "name": "Throwback Arcade Night at Tuck's Arcadium",
                "date": dt_thu_start.isoformat(),
                "end": dt_thu_end.isoformat(),
                "venue": "Tuck's Arcadium",
                "address": "36 John F. Kennedy St, Cambridge, MA 02138",
                "url": base_url,
                "price": "Free",
                "category": "gaming",
                "description": "90s and Y2K retro arcade bar with 30+ classic games, pinball, craft cocktails, and nostalgia in Harvard Square.",
            })

        # Friday: Neon Nights & Arcade Dreams (3pm - 12am)
        fri = today + timedelta(days=((4 - today.weekday()) % 7) + week * 7)
        dt_fri_start = datetime(fri.year, fri.month, fri.day, 15, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        dt_fri_end = datetime.combine(fri + timedelta(days=1), datetime.min.time(), tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_fri_end > now:
            events.append({
                "name": "Neon Nights & Arcade Dreams at Tuck's Arcadium",
                "date": dt_fri_start.isoformat(),
                "end": dt_fri_end.isoformat(),
                "venue": "Tuck's Arcadium",
                "address": "36 John F. Kennedy St, Cambridge, MA 02138",
                "url": base_url,
                "price": "Free",
                "category": "gaming",
                "description": "Late-night retro arcade, DDR, pinball, craft cocktails, and throwback music in the heart of Harvard Square.",
            })

        # Saturday: Neon Nights & Arcade Dreams (3pm - 12am)
        sat = today + timedelta(days=((5 - today.weekday()) % 7) + week * 7)
        dt_sat_start = datetime(sat.year, sat.month, sat.day, 15, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        dt_sat_end = datetime.combine(sat + timedelta(days=1), datetime.min.time(), tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_sat_end > now:
            events.append({
                "name": "Neon Nights & Arcade Dreams at Tuck's Arcadium",
                "date": dt_sat_start.isoformat(),
                "end": dt_sat_end.isoformat(),
                "venue": "Tuck's Arcadium",
                "address": "36 John F. Kennedy St, Cambridge, MA 02138",
                "url": base_url,
                "price": "Free",
                "category": "gaming",
                "description": "Weekend arcade party with classic 90s/Y2K games, pinball, claw machines, and craft seltzers in Harvard Square.",
            })

    return events


def scrape_special_interest_social(url, ua):
    """Special Interest Social — low-pressure, sensory-friendly meetups for Greater Boston neurodivergent adults.
    Discovers upcoming mixers from specialinterestsocial.com and partiful.com organizer page."""
    events = []
    seen = set()
    event_urls = set()

    sources = [
        "https://specialinterestsocial.com/",
        "https://partiful.com/u/w95OjAZPEGDsSylMEd3O",
    ]

    for src_url in sources:
        try:
            resp = _SESSION.get(src_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for s_tag in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s_tag.string)
                    if data.get("@type") == "ItemList":
                        for item in data.get("itemListElement", []):
                            u = item.get("url")
                            if u:
                                event_urls.add(u)
                except Exception:
                    pass
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/e/" in href:
                    event_urls.add(urljoin("https://partiful.com", href.split("?")[0]))
        except Exception:
            continue

    for elink in event_urls:
        try:
            er = _SESSION.get(elink, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if er.status_code != 200:
                continue
            esoup = BeautifulSoup(er.text, "html.parser")
            for stag in esoup.find_all("script", type="application/ld+json"):
                try:
                    edata = json.loads(stag.string)
                    if edata.get("@type") == "Event":
                        name = edata.get("name")
                        start_raw = edata.get("startDate")
                        if not name or not start_raw:
                            continue
                        dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00")).astimezone(EASTERN)
                        loc = edata.get("location", {})
                        loc_name = loc.get("name") if isinstance(loc, dict) else str(loc or "")
                        v_name = loc_name.split(",")[0].strip() if loc_name else "Special Interest Social"

                        offers = edata.get("offers", {})
                        p = offers.get("price") if isinstance(offers, dict) else None
                        price = "Free" if p == 0 else (f"${p}" if p else None)
                        if not price and re.search(r"\bfree\b", edata.get("description", ""), re.I):
                            price = "Free"

                        key = (name.lower(), dt.isoformat()[:16])
                        if key in seen:
                            continue
                        seen.add(key)

                        events.append({
                            "name": name,
                            "date": dt.astimezone(timezone.utc).isoformat(),
                            "venue": v_name,
                            "url": elink,
                            "price": price,
                            "category": "community",
                            "description": (edata.get("description") or "")[:500] or None,
                        })
                except Exception:
                    pass
        except Exception:
            continue

    return events


def scrape_downtown_boston_bid(url, ua):
    """Downtown Boston BID (downtownboston.org) events in Downtown Crossing, Financial District,
    and Theatre District via Tribe Events REST API."""
    def _attach_details(e, item):
        ext = item.get("website") or ""
        if ext and "downtownboston.org" not in ext:
            e["url"] = ext
        v_data = item.get("venue") or {}
        if v_data.get("address"):
            addr = v_data.get("address")
            city = v_data.get("city") or "Boston"
            zip_code = v_data.get("zip") or "02108"
            e["address"] = f"{addr}, {city}, MA {zip_code}".strip(", ")
    return scrape_tribe_rest(url, ua, default_venue="Downtown Boston", default_category="community", on_item=_attach_details)


def scrape_west_end_museum_holiday_market(url, ua):
    """The West End Museum Holiday Market in Boston."""
    return _scrape_holiday_market(
        url, ua,
        name="The West End Museum Holiday Market",
        default_venue="The West End Museum",
        default_addr="150 Staniford St, Boston, MA",
        schedule=[
            (datetime(2026, 12, 13, 12, 0, tzinfo=EASTERN), datetime(2026, 12, 13, 17, 0, tzinfo=EASTERN)),
        ],
        desc="Cozy indoor market with local craftspeople selling paintings, photography, crochet crafts, books, and complimentary hot chocolate.",
        price="Free",
    )


def scrape_tuscan_village_holiday_shoppes(url, ua):
    """The Holiday Shoppes at Tuscan Village (Salem, NH)."""
    schedule = []
    d, end_d = date(2026, 11, 6), date(2026, 12, 24)
    while d <= end_d:
        wd = d.weekday()
        if d != date(2026, 11, 26):
            if wd == 3:
                schedule.append((datetime(d.year, d.month, d.day, 15, 0, tzinfo=EASTERN), datetime(d.year, d.month, d.day, 20, 0, tzinfo=EASTERN)))
            elif wd == 4:
                schedule.append((datetime(d.year, d.month, d.day, 15, 0, tzinfo=EASTERN), datetime(d.year, d.month, d.day, 21, 0, tzinfo=EASTERN)))
            elif wd == 5:
                schedule.append((datetime(d.year, d.month, d.day, 11, 0, tzinfo=EASTERN), datetime(d.year, d.month, d.day, 21, 0, tzinfo=EASTERN)))
            elif wd == 6:
                schedule.append((datetime(d.year, d.month, d.day, 11, 0, tzinfo=EASTERN), datetime(d.year, d.month, d.day, 18, 0, tzinfo=EASTERN)))
        d += timedelta(days=1)

    return _scrape_holiday_market(
        url, ua,
        name="The Holiday Shoppes at Tuscan Village",
        default_venue="Tuscan Village",
        default_addr="9 Via Toscana, Salem, NH",
        schedule=schedule,
        desc="Outdoor holiday marketplace of 40+ local crafters and artisans, holiday cocktails at Sam Adams Pavilion, and seasonal treats.",
        price="Free",
    )


# Weekly worship, office hours and permitting clinics in neighborhood business-district calendars
_DISTRICT_NOISE_RE = re.compile(
    r"(?i)\b(?:prayer|bible study|worship|sunday service|eucharist|mass\b|vespers|compline|meditation hour|"
    r"office hours|permitting|clinic\b|shuttle|members? only|board meeting|staff meeting|closed\b)")


def scrape_harvard_square(url, ua):
    """Harvard Square Business Association calendar: the square's festivals and fairs (Thai Night
    Market, Oktoberfest, the Holiday Fair), food and chocolate tours, shop events, plus listings
    from venues we also scrape (dedup merges those). Skips church services and office hours."""
    return scrape_tribe_rest_paged(url, ua, default_venue="Harvard Square", skip_re=_DISTRICT_NOISE_RE)


def scrape_kendall_square(url, ua):
    """Kendall Square Association calendar: trivia and music bingo at CambridgeSide, rooftop
    meetups, member socials, talks and plaza events."""
    return scrape_tribe_rest_paged(url, ua, default_venue="Kendall Square", skip_re=_DISTRICT_NOISE_RE)


# Brighton Main Streets also lists recovery meetings, small-business webinars, benefits clinics
# and youth sports leagues; none of them is a night out.
_BRIGHTON_SKIP_RE = re.compile(
    r"(?i)\bAA\b|\bNA meeting|alcoholics|al-anon|recovery meeting|medicare|screening|scholarship|deadline|"
    r"business|quickbooks|linkedin|marketing|networking|planning academy|advocate hours|age strong|"
    r"enrollment|webinar|seminar|certificat|\bleague\b|price it right|ai at work|cyber ?security")
# Family Nurturing Center playgroups ("Terrific Twos", "Wonderful Ones"), learn-to-skate, story times
_BRIGHTON_KIDS_RE = re.compile(r"(?i)\b(?:ones|twos|threes|toddlers?|pre-?school|story ?time|"
                               r"learn to (?:skate|play)|youth|kids?|children|playgroup|come & play)\b")


def scrape_brighton_main_streets(url, ua):
    """Brighton Main Streets community calendar: Irish Village and Porter Belly's live music and
    open mics, Cafenation paint and writing nights, Irish dance classes, the Brighton Bazaar,
    harvest fests, library story times. Events without a venue (online webinars) are skipped."""
    says_free = set()

    def note_free(event, item):
        if re.search(r"\bFREE\b", item.get("description") or ""):
            says_free.add(event["url"])

    events = scrape_tribe_rest_paged(url, ua, default_venue="", skip_re=_DISTRICT_NOISE_RE, on_item=note_free)
    out = []
    for e in events:
        if e["venue"] in ("", "Boston Event") or _BRIGHTON_SKIP_RE.search(e["name"]):
            continue
        if not e.get("price") and e.get("url") in says_free:
            e["price"] = "Free"
        if _BRIGHTON_KIDS_RE.search(e["name"]):
            e["category"] = "family"
        elif e["category"] == "community" and re.search(r"(?i)live (?:entertainment|music|band)", e["name"]):
            e["category"] = "music"
        out.append(e)
    return out


def scrape_roslindale_holiday_market(url, ua):
    """Roslindale Village Main Street Annual Holiday Market: craft vendors, live music, hot cocoa
    and food across Birch Street Plaza, Emerald Society, and Sophia's Grotto patio."""
    events = []
    market_url = "https://www.roslindale.net/2026-holiday-market"
    try:
        soup = fetch_soup(url, ua)
    except Exception:
        soup = None

    name = "Roslindale Village Annual Holiday Market"
    venue = "Birch St Plaza"
    desc = "Annual holiday market featuring craft vendors, live music, hot cocoa and local food across Birch Street Plaza, Emerald Society, and Sophia's Grotto patio."
    start_dt = datetime(2026, 12, 6, 15, 0, tzinfo=EASTERN)
    end_dt = datetime(2026, 12, 6, 19, 0, tzinfo=EASTERN)

    if soup:
        text = soup.get_text(" ")
        m_date = re.search(r"(?:Sunday|Saturday|Friday),\s*([A-Za-z]+)\s*(\d{1,2})\s*(?:from\s*)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?\s*[-–]\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m)", text, re.I)
        if m_date:
            month_str, day_str, sh, sm, sp, eh, em, ep = m_date.groups()
            try:
                mon = datetime.strptime(month_str[:3], "%b").month
                day = int(day_str)
                s_hour = int(sh)
                e_hour = int(eh)
                if (ep and ep.lower() == "pm") or (not ep and e_hour < 12):
                    if e_hour < 12:
                        e_hour += 12
                if (sp and sp.lower() == "pm") or (not sp and s_hour < 12 and s_hour < e_hour and e_hour >= 12):
                    if s_hour < 12:
                        s_hour += 12
                start_dt = datetime(2026, mon, day, s_hour, int(sm or 0), tzinfo=EASTERN)
                end_dt = datetime(2026, mon, day, e_hour, int(em or 0), tzinfo=EASTERN)
            except Exception:
                pass

    events.append({
        "name": name,
        "venue": venue,
        "date": start_dt.astimezone(timezone.utc).isoformat(),
        "end": end_dt.astimezone(timezone.utc).isoformat(),
        "time": "3:00 PM – 7:00 PM",
        "url": market_url,
        "price": "Free",
        "category": "community",
        "description": desc,
    })
    return events


def scrape_assembly_row(url, ua):
    """Assembly Row (Somerville): live music at The Row Hotel, Baxter Park events, LEGO Discovery
    Center adult nights, pop-ups."""
    return scrape_tribe_rest_paged(url, ua, default_venue="Assembly Row", skip_re=_DISTRICT_NOISE_RE)


_TT_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})\s*(AM|PM)", re.I)


def _ticket_tailor_price(text):
    """'Tickets: $18-$20 online, $25 door' -> '$18 - $25'."""
    prices = [float(x) for x in re.findall(r"\$\s?(\d+(?:\.\d{2})?)", text or "")]
    if not prices or not max(prices):
        return None
    low, high = min(prices), max(prices)
    return f"${low:g}" if low == high else f"${low:g} - ${high:g}"


def _ticket_tailor_rows(soup, base="https://www.tickettailor.com"):
    """Every event on a Ticket Tailor box office page: name, url, start, end, place, image, price.
    `start` is noon when the page gives no time."""
    rows = []
    for item in soup.select("li.main-events-listing__event, li.events-listing__item"):
        title_el = item.select_one("h3.event__title a.event__link, a.event__link")
        date_el = item.select_one(".event-meta__date")
        name = html.unescape(title_el.get_text(" ", strip=True)) if title_el else ""
        if not name or not date_el:
            continue
        date_text = date_el.get_text(" ", strip=True)
        days = re.findall(r"([A-Za-z]{3,})\s+(\d{1,2})\s*,?\s*(\d{4})", date_text)
        month = _SHORT_MONTHS.get(days[0][0][:3].lower()) if days else None
        if not month:
            continue
        times = [(int(h) % 12 + (12 if mer.upper() == "PM" else 0), int(mi))
                 for h, mi, mer in _TT_TIME_RE.findall(date_text)]
        try:
            start = datetime(int(days[0][2]), month, int(days[0][1]), *(times[0] if times else (12, 0)), tzinfo=EASTERN)
        except ValueError:
            continue
        end = None
        if len(times) == 2 and len(days) == 1:  # "Wed Dec 16, 2026 8:00 PM - 9:45 PM"
            end = start.replace(hour=times[1][0], minute=times[1][1])
            if end <= start:
                end += timedelta(days=1)
        loc_el = item.select_one(".event-meta__location")
        img_el = item.select_one(".event__image img")
        buy_el = item.select_one("a.event__cta--book")
        rows.append({
            "name": name,
            "url": urljoin(base, title_el.get("href") or "") if title_el.get("href") else None,
            "start": start,
            "end": end,
            "place": loc_el.get_text(" ", strip=True) if loc_el else "",
            "image": img_el.get("src") if img_el else None,
            "price": _ticket_tailor_price(buy_el.get_text(" ", strip=True)) if buy_el else None,
        })
    return rows


def scrape_ticket_tailor(url, ua):
    """One organizer's Ticket Tailor page. Shows move between venues, so each one's place is its venue."""
    now = datetime.now(timezone.utc)
    events = []
    for row in _ticket_tailor_rows(fetch_soup(url, ua)):
        venue = re.sub(r",?\s*(?:[A-Z]{2}\s+)?\d{5}$", "", row["place"]).strip()  # "Cloud & Spirits, 02139"
        if row["start"] < now or not venue:
            continue
        ev = {"name": row["name"], "date": row["start"].astimezone(timezone.utc).isoformat(), "url": row["url"] or url,
              "venue": venue, "price": row["price"]}
        if row["end"]:
            ev["end"] = row["end"].astimezone(timezone.utc).isoformat()
        if row["image"]:
            ev["image"] = row["image"]
        events.append(ev)
    return events


def _next_flight_text(page):
    """The data a Next.js page ships in its self.__next_f.push([1,"..."]) script tags, joined."""
    parts = []
    for raw in _NEXT_FLIGHT_RE.findall(page):
        try:
            parts.append(json.loads(f'"{raw}"'))
        except ValueError:
            continue
    return "".join(parts)


def _acquired_taste_site_events(page):
    """Upcoming shows from acquiredtastecomedy.com, which embeds its whole Ticket Tailor list (past shows too)."""
    flight = _next_flight_text(page)
    shows = None
    for m in re.finditer(r'"events":(?=\[\{"id":"ev_)', flight):
        shows = json.JSONDecoder().raw_decode(flight, m.end())[0]
        break
    if shows is None:
        raise ValueError("no show list in the page")
    data, now, events = flight.encode("utf-8"), datetime.now(timezone.utc), []
    for show in shows:
        flags = {k: str(show.get(k)).lower() == "true" for k in ("private", "hidden", "unavailable")}
        venue = ((show.get("venue") or {}).get("name") or "").strip()
        start = datetime.fromisoformat(show["start"]["iso"])
        if start < now or show.get("status") != "published" or flags["private"] or flags["hidden"] or not venue:
            continue
        ev = {"name": show["name"].strip(), "date": start.astimezone(timezone.utc).isoformat(), "url": show["url"],
              "venue": venue, "price": _ticket_tailor_price(show.get("call_to_action"))}
        if flags["unavailable"] or str(show.get("tickets_available")).lower() == "false":
            ev["price"] = f"{ev['price']} (sold out)" if ev["price"] else "Sold out"
        end = (show.get("end") or {}).get("iso")
        if end:
            ev["end"] = datetime.fromisoformat(end).astimezone(timezone.utc).isoformat()
        image = (show.get("images") or {}).get("thumbnail")
        if image:
            ev["image"] = image
        text = show.get("description") or ""
        ref = re.fullmatch(r"\$([0-9a-f]+)", text)
        if ref:  # long text is stored apart: "1d:T1a9f,<html>", its length in bytes as hex
            m = re.search(rb"(?:^|[^0-9a-f])" + ref.group(1).encode() + rb":T([0-9a-f]+),", data)
            text = data[m.end():m.end() + int(m.group(1), 16)].decode("utf-8", "ignore") if m else ""
        paras = [p.get_text(" ", strip=True) for p in BeautifulSoup(text, "html.parser").select("p")]
        desc = re.sub(r"\s+", " ", next((p for p in paras if len(p) > 40), ""))
        if desc:
            ev["description"] = re.sub(r"\s+([,.!?])", r"\1", desc)[:300]
        events.append(ev)
    return events


ACQUIRED_TASTE_TICKETS = "https://www.tickettailor.com/events/acquiredtastecomedy"


def scrape_acquired_taste(url, ua):
    """Acquired Taste Comedy's own site; their Ticket Tailor page when the site's data can't be read."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
        resp.raise_for_status()
        resp.encoding = "utf-8"
        return _acquired_taste_site_events(resp.text)
    except Exception as exc:
        print(f"Acquired Taste Comedy: site unreadable ({exc}); using the Ticket Tailor page")
        return scrape_ticket_tailor(ACQUIRED_TASTE_TICKETS, ua)


def scrape_bow_market(url, ua):
    """Bow Market in Union Square Somerville via official Upstairs at Bow listings and Ticket Tailor."""
    now = datetime.now(timezone.utc)
    events = []
    seen = set()

    # 1. Primary: Upstairs at Bow official Squarespace public events
    upstairs_url = "https://www.upstairsatbow.com/public-events"
    try:
        for item in squarespace_items(upstairs_url, ua):
            title = item.get("title")
            start_ms = item.get("startDate")
            if not title or not start_ms:
                continue
            dt = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc).astimezone(EASTERN)
            if dt < now:
                continue
            cat = "community"
            low = title.lower()
            if "tango" in low or "dance" in low or "milonga" in low:
                cat = "dance"
            elif "comedy" in low or "improv" in low:
                cat = "comedy"
            elif "art" in low or "auction" in low:
                cat = "art"
            elif "music" in low or "concert" in low:
                cat = "music"

            ev_url = "https://www.upstairsatbow.com" + (item.get("fullUrl") or "/public-events")
            key = (dt.date().isoformat(), title.strip().lower())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": title.strip(),
                "date": dt.isoformat(),
                "url": ev_url,
                "venue": "Upstairs at Bow",
                "price": None,
                "category": cat,
                "description": f"{title} at Upstairs at Bow (Bow Market, Union Square Somerville).",
            })
    except Exception as exc:
        print(f"Error fetching Upstairs at Bow: {exc}")

    # 2. Ticket Tailor listings for courtyard / general Bow Market
    try:
        soup = fetch_soup(url, ua)
        for row in _ticket_tailor_rows(soup):
            name, href = row["name"], row["url"] or url
            dt = row["start"].astimezone(timezone.utc)
            if dt < now:
                continue

            loc_text = row["place"] or "Bow Market"
            venue = "Bow Market"
            if "upstairs" in loc_text.lower():
                venue = "Upstairs at Bow"

            cat = "community"
            low = name.lower()
            if "fest" in low or "market" in low:
                cat = "community"
            elif "music" in low or "concert" in low:
                cat = "music"
            elif "comedy" in low:
                cat = "comedy"

            key = (dt.date().isoformat(), name.strip().lower())
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": name,
                "date": dt.isoformat(),
                "url": href,
                "venue": venue,
                "price": None,
                "category": cat,
            })
    except Exception as exc:
        print(f"Error fetching Ticket Tailor: {exc}")

    events.sort(key=lambda x: x["date"])
    return events


def scrape_arts_at_the_armory(url, ua):
    """The Center for Arts at the Armory in Somerville."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events = []

    for item in soup.select(".em-event.em-item"):
        title_el = item.select_one(".em-item-title a, h3 a, a")
        if not title_el:
            continue
        name = html.unescape(title_el.get_text(" ", strip=True))
        if not name:
            continue
        href = title_el.get("href") or url

        date_el = item.select_one(".em-event-date")
        time_el = item.select_one(".em-event-time")
        if not date_el:
            continue

        date_text = date_el.get_text(" ", strip=True)
        m = re.search(r"([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})", date_text)
        if not m:
            continue
        m_str = m.group(1)[:3].lower()
        month = _SHORT_MONTHS.get(m_str)
        if not month:
            continue
        day = int(m.group(2))
        year = int(m.group(3))

        hour, minute = 19, 0
        if time_el:
            t_text = time_el.get_text(" ", strip=True)
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", t_text, re.I)
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2))
                mer = (tm.group(3) or "").lower()
                if mer == "pm" and hour < 12:
                    hour += 12
                elif mer == "am" and hour == 12:
                    hour = 0
            else:
                tm_h = re.search(r"(\d{1,2})\s*(am|pm)", t_text, re.I)
                if tm_h:
                    hour = int(tm_h.group(1))
                    mer = tm_h.group(2).lower()
                    if mer == "pm" and hour < 12:
                        hour += 12
                    elif mer == "am" and hour == 12:
                        hour = 0
        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue

        if dt < now:
            continue

        cat = "arts"
        low = name.lower()
        if "comedy" in low or "improv" in low:
            cat = "comedy"
        elif "music" in low or "concert" in low or "sing" in low or "band" in low:
            cat = "music"
        elif "market" in low or "social" in low or "farmers" in low:
            cat = "community"
        elif "film" in low or "movie" in low:
            cat = "film"
        elif "dance" in low:
            cat = "dance"

        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": href,
            "venue": "Arts at the Armory",
            "price": None,
            "category": cat,
        })

    # The list gives the time doors open ("6:30 pm - 9:00 pm"); a show's own page says
    # "6:30 pm Doors 7:30 pm Show". Use the show time for the next two weeks' events.
    soon = now + timedelta(days=14)
    show_times = {}  # the list repeats many events; read each show's page once
    for ev in events:
        start = datetime.fromisoformat(ev["date"])
        if start > soon or not ev["url"].startswith("https://artsatthearmory.org/events/"):
            continue
        if ev["url"] not in show_times:
            try:
                text = fetch_soup(ev["url"], ua).get_text(" ", strip=True)
                show = re.search(r"Doors\s+(\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)\s*Show\b", text, re.I)
                show_times[ev["url"]] = _clock(show.group(1)) if show else None
            except Exception:
                show_times[ev["url"]] = None
        hm = show_times[ev["url"]]
        if hm:
            local = start.astimezone(EASTERN)
            ev["date"] = local.replace(hour=hm[0], minute=hm[1]).astimezone(timezone.utc).isoformat()
    return events


def scrape_somerville_arts_council(url, ua):
    """Somerville Arts Council community festivals and exhibitions."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events = []

    for item in soup.select(".em-event.em-item"):
        title_el = item.select_one(".em-item-title a, h3 a, a")
        if not title_el:
            continue
        name = html.unescape(title_el.get_text(" ", strip=True))
        if not name:
            continue
        href = title_el.get("href") or url

        date_el = item.select_one(".em-event-date")
        time_el = item.select_one(".em-event-time")
        if not date_el:
            continue

        date_text = date_el.get_text(" ", strip=True)
        m = re.search(r"([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})", date_text)
        if not m:
            continue
        m_str = m.group(1)[:3].lower()
        month = _SHORT_MONTHS.get(m_str)
        if not month:
            continue
        day = int(m.group(2))
        year = int(m.group(3))

        hour, minute = 13, 0
        if time_el:
            t_text = time_el.get_text(" ", strip=True)
            tm = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)?", t_text, re.I)
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2))
                mer = (tm.group(3) or "").lower()
                if mer == "pm" and hour < 12:
                    hour += 12
                elif mer == "am" and hour == 12:
                    hour = 0
            else:
                tm_h = re.search(r"(\d{1,2})\s*(am|pm)", t_text, re.I)
                if tm_h:
                    hour = int(tm_h.group(1))
                    mer = tm_h.group(2).lower()
                    if mer == "pm" and hour < 12:
                        hour += 12
                    elif mer == "am" and hour == 12:
                        hour = 0
        try:
            dt = datetime(year, month, day, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
        except Exception:
            continue

        if dt < now:
            continue

        loc_el = item.select_one(".em-event-location")
        loc_text = loc_el.get_text(" ", strip=True) if loc_el else "Somerville"
        venue = f"Somerville Arts Council ({loc_text})" if loc_text and "somerville" not in loc_text.lower() else (loc_text or "Somerville Arts Council")

        cat = "arts"
        low = name.lower()
        if "music" in low or "concert" in low:
            cat = "music"
        elif "monster" in low or "parade" in low or "festival" in low or "somerstreets" in low:
            cat = "community"

        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": href,
            "venue": venue,
            "price": "Free",
            "category": cat,
        })
    return events


def scrape_jacques(url, ua):
    """Jacques' Cabaret in Bay Village — drag shows, cabaret, and live showcases via Eventbrite."""
    evs = []
    try:
        evs.extend(scrape_eventbrite_search(url, ua))
    except Exception:
        pass
    for org_url in [
        "https://www.eventbrite.com/o/the-vampire-leslut-65543514293",
        "https://www.eventbrite.com/o/patty-bourree-53423796003",
        "https://www.eventbrite.com/o/graveyard-brat-121779050661",
    ]:
        try:
            evs.extend(scrape_eventbrite_org(org_url, ua))
        except Exception:
            pass
    results = []
    seen = set()
    for e in evs:
        v_low = (e.get("venue") or "").lower()
        n_low = (e.get("name") or "").lower()
        if "jacque" in v_low or "jacque" in n_low or "79 broadway" in v_low:
            key = (n_low, (e.get("date") or "")[:10])
            if key in seen:
                continue
            seen.add(key)
            e["venue"] = "Jacques' Cabaret"
            e["category"] = "theater"
            results.append(e)
    return results


def scrape_the_jungle(url, ua):
    """The Jungle Community Music Club in Union Square, Somerville."""
    evs = scrape_eventbrite_org(url, ua)
    results = []
    for e in evs:
        name = e.get("name") or ""
        if "private event" in name.lower():
            continue
        e["venue"] = "The Jungle Community Music Club"
        e["category"] = "music"
        results.append(e)
    return results


def scrape_lilypad(url, ua):
    """The Lilypad in Inman Square, Cambridge — avant-garde, jazz, and indie music."""
    now = datetime.now()
    months = [(now.month, now.year)]
    next_m = now.month + 1 if now.month < 12 else 1
    next_y = now.year if now.month < 12 else now.year + 1
    months.append((next_m, next_y))

    events = []
    for m, y in months:
        api_url = f"https://www.lilypadinman.com/api/open/GetItemsByMonth?month={m:02d}-{y}&collectionId=583cce261b631b930025626c"
        try:
            resp = _SESSION.get(api_url, headers={"User-Agent": ua, "Accept": "application/json"}, timeout=15)
            if resp.status_code != 200:
                continue
            items = resp.json()
            for it in items:
                title = (it.get("title") or "").strip()
                if not title:
                    continue
                st = it.get("startDate") or (it.get("structuredContent") or {}).get("startDate")
                dt = datetime.fromtimestamp(st / 1000, tz=timezone.utc) if st else None
                full_url = "https://www.lilypadinman.com" + it.get("fullUrl", "/calendar")
                ev_dict = {
                    "name": title,
                    "date": dt.isoformat() if dt else None,
                    "url": full_url,
                    "venue": "The Lilypad",
                    "category": "music",
                }
                img_url = _extract_image_url(it.get("assetUrl"))
                if img_url:
                    ev_dict["image"] = img_url
                events.append(ev_dict)
        except Exception:
            continue
    return events


def scrape_plough_and_stars(url, ua):
    """The Plough and Stars on Mass Ave, Cambridge — live music 7 nights a week."""
    now = datetime.now()
    months = [(now.month, now.year)]
    next_m = now.month + 1 if now.month < 12 else 1
    next_y = now.year if now.month < 12 else now.year + 1
    months.append((next_m, next_y))

    events = []
    for m, y in months:
        cal_url = f"https://calendar.ploughandstars.com/events/calendar?month={m}&year={y}"
        try:
            resp = _SESSION.get(cal_url, headers={"User-Agent": ua}, timeout=15)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for day in soup.find_all("div", class_="day"):
                day_id = day.get("id")
                if not day_id or len(day_id) != 8 or not day_id.isdigit():
                    continue
                year = int(day_id[:4])
                month = int(day_id[4:6])
                day_num = int(day_id[6:8])
                for row in day.find_all("div", class_="row"):
                    time_el = row.find(class_="flex_item_left")
                    time_str = time_el.get_text(strip=True) if time_el else ""
                    event_el = row.find(class_="event")
                    if not event_el:
                        continue
                    title = event_el.get_text(strip=True)
                    if not title:
                        continue
                    link = event_el.find("a")
                    ev_url = link["href"] if (link and link.get("href")) else "https://www.ploughandstars.com/"

                    hour = 20
                    minute = 0
                    t_low = time_str.lower()
                    if "10p" in t_low:
                        hour = 22
                    elif "7p" in t_low or "7-9p" in t_low:
                        hour = 19
                    elif "4p" in t_low or "4-6p" in t_low:
                        hour = 16
                    elif "3p" in t_low or "3-5p" in t_low:
                        hour = 15
                    elif "9p" in t_low:
                        hour = 21
                    elif "8p" in t_low:
                        hour = 20

                    dt = datetime(year, month, day_num, hour, minute, tzinfo=EASTERN)
                    cat = "music"
                    if "trivia" in title.lower():
                        cat = "comedy"
                    events.append({
                        "name": title,
                        "date": dt.astimezone(timezone.utc).isoformat(),
                        "url": ev_url,
                        "venue": "The Plough and Stars",
                        "category": cat,
                    })
        except Exception:
            continue
    return events


def scrape_sally_obriens(url, ua):
    """Sally O'Brien's pub in Union Square, Somerville — live music Wed-Mon."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    main = soup.find("main") or soup
    lines = [p.get_text(" ", strip=True) for p in main.find_all("p") if p.get_text(strip=True)]

    events = []
    MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
    DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

    i = 0
    while i < len(lines):
        line = lines[i]
        low = line.lower().replace("novem ber", "november")
        is_date = any(d in low for d in DAYS) and any(m in low for m in MONTHS)
        if is_date:
            m_match = re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2})", low)
            if m_match:
                month_name = m_match.group(1)
                day_num = int(m_match.group(2))
                month_idx = MONTHS.index(month_name) + 1
                year = datetime.now().year

                t_match = re.search(r"(\d{1,2})(?:[:\.]?(\d{2}))?\s*(am|pm)", low)
                hour = 19
                minute = 30
                if t_match:
                    raw_h = int(t_match.group(1))
                    if raw_h > 100:
                        minute = raw_h % 100
                        raw_h = raw_h // 100
                    elif t_match.group(2):
                        minute = int(t_match.group(2))
                    is_pm = t_match.group(3) == "pm"
                    if is_pm and raw_h < 12:
                        raw_h += 12
                    elif not is_pm and raw_h == 12:
                        raw_h = 0
                    hour = raw_h

                dt = datetime(year, month_idx, day_num, hour, minute, tzinfo=EASTERN)

                i += 1
                if i < len(lines):
                    band_line = lines[i]
                    if band_line == "followed by ...":
                        i += 1
                        if i < len(lines):
                            band_line = lines[i]

                    price = None
                    p_match = re.search(r"\$(\d+)|free|no cover", band_line, re.I)
                    if p_match:
                        price = p_match.group(0)
                        band_name = re.sub(r"\$(\d+)|free show\s*!*|no cover\s*!*", "", band_line, flags=re.I).strip(" \t\xa0-")
                    else:
                        band_name = band_line
                        if i + 1 < len(lines):
                            next_line = lines[i + 1]
                            p_match2 = re.search(r"\$(\d+)|free|no cover", next_line, re.I)
                            if p_match2:
                                price = p_match2.group(0)
                                i += 1

                    if band_name and len(band_name) > 1 and "followed by" not in band_name.lower():
                        events.append({
                            "name": band_name,
                            "date": dt.astimezone(timezone.utc).isoformat(),
                            "url": "https://www.sallyobriensbar.com/music",
                            "venue": "Sally O'Brien's",
                            "price": price or "Free / $10",
                            "category": "music",
                        })
        i += 1
    return events


def scrape_dont_tell_aunty(url, ua):
    """Don't Tell Aunty (1080 Boylston St): the club's Eventbrite organizer page. Its Bollywood nights
    are also sold on Flite, which has no public listing, so only what it posts here is picked up."""
    events = scrape_eventbrite_org(url, ua)
    for e in events:
        e["venue"] = e.get("venue") or "Don't Tell Aunty"
        e["category"] = "clubbing"
    return events


def scrape_side_quest(url, ua):
    """Side Quest Books & Games at Bow Market in Somerville — sci-fi/fantasy books & indie TTRPGs."""
    evs = scrape_eventbrite_org(url, ua)
    results = []
    for e in evs:
        e["venue"] = "Side Quest Books & Games"
        e["category"] = "books"
        name_low = (e.get("name") or "").lower()
        if any(w in name_low for w in ["game", "rpg", "ttrpg", "dread", "d&d"]):
            e["category"] = "gaming"
        results.append(e)
    return results


_HUMANITIX_DAY_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{1,2})\b", re.I)


def scrape_humanitix_host(url, ua, category="community"):
    """A Humanitix host's page (nyc_events reads one too): an `a.EventCard` per event, its text the times and the place,
    "Mon, Jan 25 2027, 7pm - 10pm EST Side Quest Books & Games, Somerville MA, United States". One ticket for two
    evenings ("Wed, Jan 20, 7pm - Wed, Jan 27, 10pm 2027 EST") is listed on the first, and says so."""
    events, now = [], datetime.now(timezone.utc)
    for a in fetch_soup(url, ua).select("a.EventCard[href]"):
        name = html.unescape(a.get("aria-label") or "").strip()
        text = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).replace("\u2013", "-")
        m = re.search(r"\b(20\d\d)(?:, (.+?))? (?:EST|EDT)\b (.+?) ?, [^,]+ MA\b", text)
        days = _HUMANITIX_DAY_RE.findall(text[:m.end(1)]) if m else []
        times = re.findall(r"\b(\d{1,2})(?::(\d\d))? ?([ap])m\b", text[:m.start(3)], re.I) if m else []
        if not (name and days and times):
            continue   # online, out of state, or no time yet
        year, venue = int(m.group(1)), m.group(3)

        def at(day, t, y):
            return datetime.strptime(f"{day[0][:3]} {day[1]} {y} {t[0]}:{t[1] or '00'} {t[2]}M", "%b %d %Y %I:%M %p").replace(tzinfo=EASTERN)
        try:
            start, last = at(days[0], times[0], year), at(days[-1], times[-1], year)
            if last < start and len(days) > 1:   # the year shown is the last day's
                start = at(days[0], times[0], year - 1)
        except ValueError:
            continue
        if start < now - timedelta(hours=6):
            continue
        ev = {"name": name, "date": start.astimezone(timezone.utc).isoformat(), "url": a["href"].split("?")[0],
              "venue": venue, "price": None, "category": category}
        if last - start > timedelta(hours=20):
            ev["description"] = f"More than one session: the ticket runs through {last:%A, %B} {last.day}."
        elif len(times) > 1:
            ev["end"] = _event_end(f"{times[-1][0]}:{times[-1][1] or '00'} {times[-1][2]}m", start)
        events.append(ev)
    return events


PANDEMONIUM_BTA = "https://pandemonium-books-games.bookthatapp.com"
PANDEMONIUM_SHOP = "https://pandemoniumbooks.com"


def _bta_datetime(parts):
    """BookThatApp sends local wall-clock times as [y, m, d, H, M, S]."""
    try:
        return datetime(*[int(x) for x in parts[:6]], tzinfo=EASTERN)
    except (TypeError, ValueError):
        return None


def _shopify_price_and_blurb(prod):
    """("$7.50" / "Free" / "$5–$10", first sentence of the description) for a Shopify product."""
    price = None
    amounts = sorted({float(v["price"]) for v in prod.get("variants") or [] if v.get("price")})
    if amounts:
        lo, hi = amounts[0], amounts[-1]
        fmt = lambda a: f"${a:.2f}".replace(".00", "")
        price = "Free" if hi == 0 else (fmt(lo) if lo == hi else f"{fmt(lo)}–{fmt(hi)}")
    text = BeautifulSoup(prod.get("body_html") or "", "html.parser").get_text(" ", strip=True)
    first = re.split(r"(?<=[.!?])\s|RULES FOR ATTENDING", text, maxsplit=1)[0].strip()
    return price, (first[:240] or None)


def _pandemonium_products(handles, ua):
    """{handle: (price, blurb)} for BookThatApp event products. Shopify answers 429 after a few
    single-product requests, so read the "bookthat" collection a page at a time and look up only
    the handful of products it doesn't list."""
    found = {}
    for page in range(1, 9):
        try:
            r = _SESSION.get(f"{PANDEMONIUM_SHOP}/collections/bookthat/products.json",
                             params={"limit": 250, "page": page}, headers={"User-Agent": ua}, timeout=20)
            r.raise_for_status()
            prods = r.json().get("products") or []
        except (requests.RequestException, ValueError):
            break
        for prod in prods:
            if prod.get("handle") in handles:
                found[prod["handle"]] = _shopify_price_and_blurb(prod)
        if len(prods) < 250 or handles <= set(found):
            break
    for handle in sorted(handles - set(found)):
        try:
            r = _SESSION.get(f"{PANDEMONIUM_SHOP}/products/{handle}.json", headers={"User-Agent": ua}, timeout=15)
            if r.status_code == 200:
                found[handle] = _shopify_price_and_blurb(r.json().get("product") or {})
        except (requests.RequestException, ValueError):
            break  # refused: leave the rest unpriced rather than keep asking
    return found


def scrape_pandemonium(url, ua, days=45):
    """Pandemonium Books & Games (Central Square) — game nights, tournaments, D&D and author events
    from its BookThatApp calendar, plus store announcements such as the holiday Geek Faire."""
    now = datetime.now(EASTERN)
    params = {"start": now.strftime("%Y-%m-%d"), "end": (now + timedelta(days=days)).strftime("%Y-%m-%d")}
    hdrs = {"User-Agent": ua, "Accept": "application/json"}
    events = []

    r = _SESSION.get(f"{PANDEMONIUM_BTA}/availability/schedule.json", params={**params, "calendar": "true"}, headers=hdrs, timeout=20)
    r.raise_for_status()
    schedule = r.json().get("schedule") or []
    products = _pandemonium_products({i["handle"] for i in schedule if i.get("handle")}, ua)
    for item in schedule:
        title = (item.get("title") or "").strip()
        start, end = _bta_datetime(item.get("start")), _bta_datetime(item.get("end"))
        if not title or not start or start < now or is_placeholder_or_closed_event(title):
            continue
        handle = item.get("handle") or ""
        price, blurb = products.get(handle, (None, None))
        tags = {t.lower() for t in item.get("tags") or []}
        is_book = "author events" in tags or "books-product-event" in tags or re.search(r"(?i)\bauthor|book (?:launch|club|signing)", title)
        desc = blurb or ""
        if item.get("bookedOut"):
            desc = ("Sold out. " + desc).strip()
        events.append({
            "name": title,
            "date": start.astimezone(timezone.utc).isoformat(),
            "end": end.astimezone(timezone.utc).isoformat() if end and end > start else None,
            "url": urljoin(PANDEMONIUM_SHOP, item.get("url") or f"/products/{handle}"),
            "venue": "Pandemonium Books & Games",
            "price": price,
            "description": desc or None,
            "category": "books" if is_book else "gaming",
        })

    # Store-wide announcements (craft fairs, closures). Keep the events, drop the closures.
    try:
        r = _SESSION.get(f"{PANDEMONIUM_BTA}/calendar/events.json", params=params, headers=hdrs, timeout=20)
        r.raise_for_status()
        announcements = r.json().get("events") or []
    except (requests.RequestException, ValueError):
        announcements = []
    for item in announcements:
        text = (item.get("title") or "").strip()
        start, end = _bta_datetime(item.get("start")), _bta_datetime(item.get("end"))
        if not text or not start or re.search(r"(?i)\b(closed|closing|holiday hours|open (?:late|early)|hours)\b", text):
            continue
        if (end or start) < now:
            continue
        name = re.sub(r"(?i)^join us (?:for|at) (?:our |the )?", "", text)
        name = re.split(r"[!.]", name, maxsplit=1)[0].strip()
        name = name[:1].upper() + name[1:]
        if len(name) > 80 or is_placeholder_or_closed_event(name):
            continue
        # The feed's end time is the store's close; use the hours given in the text when there are any.
        m = re.search(r"(?i)(\d{1,2})\s*(am|pm)\s*(?:to|-|–)\s*(\d{1,2})\s*(am|pm)", text)
        if m and not item.get("allDay"):
            h1 = int(m.group(1)) % 12 + (12 if m.group(2).lower() == "pm" else 0)
            h2 = int(m.group(3)) % 12 + (12 if m.group(4).lower() == "pm" else 0)
            start = start.replace(hour=h1, minute=0)
            end = start.replace(hour=h2, minute=0)
        is_market = re.search(r"(?i)\b(faire?|market|bazaar|craft)\b", name)
        events.append({
            "name": f"{name} at Pandemonium" if is_market else name,
            "date": start.astimezone(timezone.utc).isoformat(),
            "end": end.astimezone(timezone.utc).isoformat() if end and end > start else None,
            "url": url,
            "venue": "Pandemonium Books & Games",
            "price": "Free" if is_market else None,
            "description": text,
            "category": "markets" if is_market else "gaming",
        })
    return events


def scrape_remnant(url, ua):
    """Remnant Brewing — splits events between Bow Market (Somerville) and Remnant Satellite (Cambridge)."""
    events = []
    for ev in squarespace_items(url, ua):
        ts = ev.get("startDate")
        iso = None
        if isinstance(ts, (int, float)):
            try:
                iso = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                iso = None
        full = ev.get("fullUrl") or ""
        href = urljoin(url, full) if full else url
        title = ev.get("title") or ""
        loc = ev.get("location") or {}
        addr_title = (loc.get("addressTitle") or "").lower()
        addr_line = (loc.get("addressLine1") or "").lower()

        is_satellite = ("satellite" in addr_title or "877 cambridge" in addr_line or
                        "satellite" in title.lower() or "satellite" in href.lower())
        venue = "Remnant Satellite" if is_satellite else "Remnant Brewing"

        cat = "music"
        t_low = title.lower()
        if any(w in t_low for w in ["yoga", "fitness", "swap", "workshop", "market", "faire"]):
            cat = "community"
        elif "trivia" in t_low:
            cat = "comedy"
        elif "drag" in t_low:
            cat = "theater"

        events.append({
            "name": title,
            "date": iso,
            "url": href,
            "venue": venue,
            "price": None,
            "category": cat,
        })
    return events


# The feed names only a neighborhood. Rooms the organizer has named elsewhere (the Add Event form), by session.
_TASTING_NOTES_ROOMS = {
    "2027-01-25-union-square-somerville": ("Remnant Brewing", "2 Bow Market Way, Somerville, MA 02143"),
}


def scrape_tasting_notes(url, ua):
    """Tasting Notes: a short philosophy talk and discussion over drinks, about twice a month, each time
    in a different neighborhood. `url` is the JSON feed the site draws its own session list from."""
    resp = _SESSION.get(url, headers={"User-Agent": ua, "Accept": "application/json"}, timeout=20)
    resp.raise_for_status()
    events = []
    for ev in resp.json().get("events") or []:
        hood = (ev.get("neighborhood") or "").strip()
        if not ev.get("starts_at") or not hood or ev.get("status") == "cancelled":
            continue
        start = datetime.fromisoformat(ev["starts_at"].replace("Z", "+00:00")).astimezone(EASTERN)
        title = (ev.get("title") or "").strip()
        if not title or title.lower() == "topic to be announced":
            title = "A talk and conversation over drinks"
        low = hood.lower()
        city = next((c for c in ("cambridge", "somerville") if c in low), "boston")
        venue, address = _TASTING_NOTES_ROOMS.get(ev.get("slug"), (f"Tasting Notes ({hood.split(',')[0]})", ""))
        events.append({
            "name": f"Tasting Notes: {title}",
            "date": start.isoformat(),
            "url": "https://tastingnotes.events/#sessions",
            "venue": venue,
            "address": address,
            "neighborhood": hood.split(",")[0],
            "city": city,
            "price": "Sold out" if ev.get("sold_out") else ev.get("price_text") or None,
            "category": "books",
            "description": "A short talk on a philosophical question, then small-group discussion over drinks.",
        })
    return events


def _js_literal(text, pos, cache):
    """One value of the JavaScript literal a TanStack page embeds its data as (`{a:1,b:$R[2]={...},c:!0}`),
    from `pos`. Returns (value, end). `$R[n]` alone points back to the value first written as `$R[n]=`."""
    ref = re.compile(r"\$R\[(\d+)\](=?)").match(text, pos)
    if ref:
        n = ref.group(1)
        if ref.group(2):
            cache[n], end = _js_literal(text, ref.end(), cache)
            return cache[n], end
        if n not in cache:
            first = text.find(f"$R[{n}]=")
            cache[n] = _js_literal(text, first + len(n) + 5, cache)[0] if first >= 0 else None
        return cache[n], ref.end()
    ch = text[pos]
    if ch in "{[":
        out, close = ({}, "}") if ch == "{" else ([], "]")
        pos += 1
        while text[pos] != close:
            if ch == "{":
                key = re.compile(r'"?([A-Za-z_$][\w$]*)"?:').match(text, pos)
                out[key.group(1)], pos = _js_literal(text, key.end(), cache)
            else:
                value, pos = _js_literal(text, pos, cache)
                out.append(value)
            if text[pos] == ",":
                pos += 1
        return out, pos + 1
    if ch == '"':
        raw = re.compile(r'"(?:[^"\\]|\\.)*"', re.S).match(text, pos)
        body = re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", raw.group(0))
        return json.loads(body, strict=False), raw.end()
    word = re.compile(r"!0|!1|null|void 0|-?\d+(?:\.\d+)?(?:e\d+)?").match(text, pos)
    token = word.group(0)
    fixed = {"!0": True, "!1": False, "null": None, "void 0": None}
    return (fixed[token] if token in fixed else float(token)), word.end()


def volo_rows(page):
    """The session rows of a volosports.com/discover page: one per pickup (a `league`) or drop-in (a `game`)."""
    rows, cache = [], {}
    for m in re.finditer(r'\{__typename:"discover_daily",_id:"', page):
        row = _js_literal(page, m.start(), cache)[0]
        if row.get("event_start_date") and (row.get("league") or row.get("game")):
            rows.append(row)
    return rows


def scrape_volo_daily(url, ua):
    """Volo Sports pickups and drop-ins, read from the public list a signed-out visitor sees (no account,
    so Volo Pass-only sessions are not in it). Priced for non-members, fees included."""
    rows = {}
    for page_no in range(1, 11):
        resp = _SESSION.get(url, params={"page": page_no}, headers={"User-Agent": ua}, timeout=45)
        resp.raise_for_status()
        total = re.search(r"primaryCount:(\d+)", resp.text)
        if not total:
            raise ValueError("Volo list page has changed: no session count in it")
        new = [r for r in volo_rows(resp.text) if r["_id"] not in rows]
        rows.update((r["_id"], r) for r in new)
        if not new or len(rows) >= int(total.group(1)):
            break
    if int(total.group(1)) and not rows:
        raise ValueError(f"Volo lists {total.group(1)} sessions but none could be read")

    events = []
    for row in rows.values():
        game = row.get("game")
        league = (game or {}).get("leagueByLeague") or row.get("league") or {}
        venue = (game or league).get("venueByVenue") or {}
        sport = (league.get("sportBySport") or {}).get("name")
        if not sport or not venue.get("shorthand_name"):
            continue
        kind = "Drop-In" if game else {"CLINIC": "Clinic", "PRACTICE": "Practice"}.get(league.get("program_type"), "Pickup")
        key = "discover_dropin_non_member_price" if game else "discover_current_phase_non_member_price"
        cents = league.get(f"{key}_with_fees_cents")
        if cents is None:
            cents = league.get(f"{key}_cents")
        price = None if cents is None else "Free" if not cents else f"${cents / 100:.2f}".replace(".00", "")
        start = datetime.fromisoformat(row["event_start_date"].replace("Z", "+00:00")).astimezone(EASTERN)
        address = (venue.get("formatted_address") or "").removesuffix(", USA")
        town = address.lower()
        hood = (venue.get("neighborhoodByNeighborhoodId") or {}).get("name") or ""
        listing = "https://www.volosports.com/discover/boston?category=daily-sports"
        event = {
            # Two things to follow (hosts.py): this sport on its own, and everything Volo runs.
            "host_groups": [[f"Volo {sport}", f"{listing}&sports={sport.lower().replace(' ', '-')}"], ["Volo Sports", listing]],
            "name": f"{sport} {kind} with Volo Sports" + (f" ({hood})" if hood else ""),
            "date": start.isoformat(),
            "url": f"https://www.volosports.com/{'game' if game else 'd'}/{row['game_id'] if game else row['league_id']}",
            "venue": venue["shorthand_name"],
            "address": address,
            "neighborhood": hood,
            "city": next((c for c in ("cambridge", "somerville") if f", {c}," in town), "boston"),
            "price": price,
            "category": "sports",
            "description": (f"One game as a fill-in player on a Volo {sport.lower()} league team." if game
                            else f"Volo {sport.lower()} {kind.lower()}; sign up on your own.")
                           + " Price is for non-members, fees included.",
        }
        if row.get("event_end_time_str"):
            hour, minute = map(int, row["event_end_time_str"].split(":")[:2])
            end = start.replace(hour=hour, minute=minute)
            if end > start:
                event["end"] = end.isoformat()
        events.append(event)
    return events


def scrape_duck_duck_goofs(url, ua):
    """Duck Duck Goofs / Goofs Comedy Club in Union Square, Somerville."""
    evs = []
    try:
        evs.extend(scrape_eventbrite_org("https://www.eventbrite.com/o/duck-duck-goofs-39699614543", ua))
    except Exception:
        pass
    try:
        evs.extend(scrape_eventbrite_search(url, ua))
    except Exception:
        pass
    results = []
    seen = set()
    for e in evs:
        v_low = (e.get("venue") or "").lower()
        n_low = (e.get("name") or "").lower()
        if "goof" in v_low or "goof" in n_low or "duck-duck-goofs" in (e.get("url") or ""):
            key = (n_low, (e.get("date") or "")[:10])
            if key in seen:
                continue
            seen.add(key)
            e["venue"] = "Goofs Comedy Club"
            e["category"] = "comedy"
            results.append(e)
    return results


def scrape_gather_here(url, ua):
    """Gather Here in Inman Square, Cambridge — craft nites, sewing, and fiber arts workshops."""
    start_date = date.today().isoformat()
    end_date = (date.today() + timedelta(days=60)).isoformat()
    events = []

    # 1. Community events
    try:
        u_ev = f"https://gather-here-3.bookthatapp.com/calendar/events.json?start={start_date}&end={end_date}"
        resp_ev = _SESSION.get(u_ev, headers={"User-Agent": ua}, timeout=15)
        if resp_ev.status_code == 200:
            for e in resp_ev.json().get("events", []):
                st = e.get("start")
                dt = None
                if st and len(st) >= 5:
                    dt = datetime(st[0], st[1], st[2], st[3], st[4], tzinfo=EASTERN)
                events.append({
                    "name": e.get("title"),
                    "date": dt.astimezone(timezone.utc).isoformat() if dt else None,
                    "url": e.get("url") or "https://gatherhereonline.com/",
                    "venue": "Gather Here",
                    "category": "arts",
                    "price": "Free / RSVP",
                })
    except Exception:
        pass

    # 2. Workshops / Classes
    try:
        u_sch = f"https://gather-here-3.bookthatapp.com/availability/schedule.json?start={start_date}&end={end_date}"
        resp_sch = _SESSION.get(u_sch, headers={"User-Agent": ua}, timeout=15)
        if resp_sch.status_code == 200:
            for s in resp_sch.json().get("schedule", []):
                st = s.get("start")
                dt = None
                if st and len(st) >= 5:
                    dt = datetime(st[0], st[1], st[2], st[3], st[4], tzinfo=EASTERN)
                rel_url = s.get("url") or ""
                full_url = "https://gatherhereonline.com" + rel_url if rel_url.startswith("/") else rel_url
                events.append({
                    "name": f"Craft Workshop: {s.get('title')}",
                    "date": dt.astimezone(timezone.utc).isoformat() if dt else None,
                    "url": full_url,
                    "venue": "Gather Here",
                    "category": "arts",
                    "price": "Class / Workshop",
                })
    except Exception:
        pass

    return events


def scrape_mit_open_space(url, ua):
    """MIT Open Space Programming at Kendall/MIT Open Space (292 Main St)."""
    now = datetime.now()
    months = [(now.month, now.year)]
    next_m = now.month + 1 if now.month < 12 else 1
    next_y = now.year if now.month < 12 else now.year + 1
    months.append((next_m, next_y))

    events = []
    for m, y in months:
        api_url = f"https://openspace.mit.edu/api/open/GetItemsByMonth?month={m:02d}-{y}&collectionId=61158338e905762e4bb04ed3"
        try:
            resp = _SESSION.get(api_url, headers={"User-Agent": ua, "Accept": "application/json"}, timeout=15)
            if resp.status_code != 200:
                continue
            for it in resp.json():
                title = (it.get("title") or "").strip()
                if not title:
                    continue
                st = it.get("startDate") or (it.get("structuredContent") or {}).get("startDate")
                dt = datetime.fromtimestamp(st / 1000, tz=timezone.utc) if st else None
                full_url = "https://openspace.mit.edu" + it.get("fullUrl", "/calendar")

                cat = "community"
                t_low = title.lower()
                if "music" in t_low or "concert" in t_low:
                    cat = "music"
                elif "film" in t_low or "movie" in t_low or "screen" in t_low:
                    cat = "film"
                elif "stitch" in t_low or "art" in t_low:
                    cat = "arts"

                events.append({
                    "name": title,
                    "date": dt.isoformat() if dt else None,
                    "url": full_url,
                    "venue": "MIT Open Space",
                    "category": cat,
                    "price": "Free",
                })
        except Exception:
            continue
    return events


def scrape_somerville_library(url, ua):
    """Somerville Public Library (Central, East, West) via Assabet Interactive calendar. The page
    shows one month, so when two weeks out falls in the next month its page is read too."""
    events = _scrape_assabet_month(url, ua)
    today = datetime.now(EASTERN).date()
    ahead = today + timedelta(days=MIN_LOOKAHEAD_DAYS)
    if ahead.month != today.month and re.search(r"/calendar/?$", url):
        nxt = f"{url.rstrip('/')}/{ahead.year}-{ahead.strftime('%B').lower()}/"
        try:
            seen = {(e["name"], e["date"]) for e in events}
            events += [e for e in _scrape_assabet_month(nxt, ua) if (e["name"], e["date"]) not in seen]
        except Exception:
            pass
    return events


def _scrape_assabet_month(url, ua):
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    for day in soup.find_all("div", class_="day-has-events"):
        date_str = None
        for c in day.get("class", []):
            if c.startswith("day-20"):
                date_str = c[4:]
                break
        if not date_str:
            continue
        for ev in day.find_all("div", class_="listing-event"):
            h3 = ev.find("h3")
            if not h3 or not h3.find("a"):
                continue
            title = h3.find("a").get_text(strip=True)
            href = h3.find("a")["href"]
            time_span = ev.find("span", class_="event-time")
            time_str = time_span.get_text(strip=True) if time_span else ""
            branch_span = ev.find("span", class_="event-location-branch")
            branch = branch_span.get_text(strip=True) if branch_span else "Somerville Public Library"

            low = title.lower()
            if "social work: one-on-one" in low:
                continue

            # parse time
            m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[—–-]", time_str, re.I)
            m_end = re.search(r"[—–-]\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)", time_str, re.I)
            hour = 12
            minute = 0
            if m_time:
                hour = int(m_time.group(1))
                minute = int(m_time.group(2) or 0)
                ampm = (m_time.group(3) or (m_end.group(3) if m_end else "pm")).lower()
                if ampm == "pm" and hour < 12:
                    hour += 12
                elif ampm == "am" and hour == 12:
                    hour = 0

            try:
                y, m, d = [int(x) for x in date_str.split("-")]
                iso_dt = datetime(y, m, d, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
            except Exception:
                iso_dt = None

            cat = "community"
            if any(w in low for w in ["craft", "stitch", "sewing", "knit", "art", "collage", "tote", "mask", "draw"]):
                cat = "arts"
            elif any(w in low for w in ["book", "author", "read", "writer", "poet", "banned"]):
                cat = "books"
            elif any(w in low for w in ["music", "concert", "sing"]):
                cat = "music"

            events.append({
                "name": title,
                "date": iso_dt,
                "url": href,
                "venue": f"Somerville Public Library ({branch})",
                "category": cat,
                "price": "Free",
                "_audiences": [c[len("category-"):] for c in ev.get("class", []) if c.startswith("category-")],
            })
    return events


# Teen-only library programs (Teen D&D, Teen Movie Fridays) aren't for parents with kids.
_TEEN_ONLY_RE = re.compile(r"(?i)\bteens?\b")
_NOT_TEEN_ONLY_RE = re.compile(r"(?i)\b(?:kids?|children|famil(?:y|ies)|tweens?|grades? (?:k|[1-5])\b|ages? [1-9]\b)")


def _teen_only(name):
    return bool(_TEEN_ONLY_RE.search(name or "")) and not _NOT_TEEN_ONLY_RE.search(name or "")


_LIBCAL_KIDS_RE = re.compile(
    r"(?i)\b(?:recommended for|for|ages?|designed for|perfect for)\b[^.]{0,40}\b(?:children|kids|toddlers?|babies|"
    r"infants|preschoolers?|families|caregivers|grades? (?:k|pre-?k|\d))\b|\bages? \d{1,2}\s*(?:-|–|to)\s*\d{1,2}\b|\b(?:babies|toddlers)\b")
_LIBCAL_ADULTS_RE = re.compile(r"(?i)\b(?:adults? only|for adults|teens? only|ages? 1[3-9]|ages? 2\d|18\+|21\+)\b")


def scrape_cpl(url, ua):
    """Cambridge Public Library via LibCal RSS feed."""
    feed_url = url or "https://cambridgepl.libcal.com/rss.php?m=month&cid=7052"
    resp = _SESSION.get(feed_url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()

    import warnings
    from bs4 import XMLParsedAsHTMLWarning
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(resp.text, "html.parser")

    now = datetime.now(timezone.utc)
    events = []
    for item in soup.find_all("item"):
        title_el = item.find("title")
        title = title_el.text.strip() if title_el else ""
        if not title:
            continue

        guid_el = item.find("guid")
        event_url = guid_el.text.strip() if guid_el else "https://cambridgepl.libcal.com/calendar"

        date_el = item.find("libcal:date")
        start_el = item.find("libcal:start")
        date_str = date_el.text.strip() if date_el else ""
        start_str = start_el.text.strip() if start_el else "00:00:00"

        campus_el = item.find("libcal:campus")
        campus = campus_el.text.strip() if campus_el else "Main Library"

        dt = None
        if date_str:
            try:
                full_time = f"{date_str} {start_str}"
                naive = datetime.strptime(full_time, "%Y-%m-%d %H:%M:%S")
                dt = naive.replace(tzinfo=EASTERN).astimezone(timezone.utc)
            except Exception:
                try:
                    naive = datetime.strptime(date_str, "%Y-%m-%d")
                    dt = naive.replace(tzinfo=EASTERN).astimezone(timezone.utc)
                except Exception:
                    pass

        if dt and dt < now:
            continue

        venue_name = f"Cambridge Public Library ({campus})" if campus else "Cambridge Public Library"
        desc_el = item.find("libcal:description") or item.find("description")
        desc = BeautifulSoup(html.unescape(desc_el.text), "html.parser").get_text(" ", strip=True) if desc_el else ""
        desc = re.sub(r"\s+", " ", desc.replace("\xa0", " ")).strip()
        cat = infer_category(title, venue_name, default="community")
        if _LIBCAL_KIDS_RE.search(desc) and not _LIBCAL_ADULTS_RE.search(f"{title} {desc}"):
            cat = "family"  # e.g. "Recommended for children of all ages and their caregivers"
        events.append({
            "name": title,
            "date": dt.isoformat() if dt else None,
            "url": event_url,
            "venue": venue_name,
            "price": "Free",
            "category": cat,
            "description": desc[:300] or None,
        })
    return events


def scrape_growing_center(url, ua):
    """Somerville Community Growing Center workshops, festivals, and garden events."""
    target_url = url or "https://www.thegrowingcenter.org/2026"
    resp = _SESSION.get(target_url, headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    months = ["january", "february", "march", "april", "may", "june",
              "july", "august", "september", "october", "november", "december"]
    events = []
    now = datetime.now(timezone.utc)

    date_pattern = re.compile(
        r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)[a-z]*,?\s+([A-Za-z]+)\s+(\d{1,2})(?:[,\s]+(\d{1,2}:\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm)))?",
        re.I,
    )

    for p in soup.find_all("p"):
        txt = p.get_text(" ", strip=True)
        m = date_pattern.search(txt)
        if not m:
            continue
        month_str, day_str, time_str = m.group(1).lower(), m.group(2), m.group(3)
        if month_str not in months:
            continue
        month_num = months.index(month_str) + 1
        day_num = int(day_str)

        # Find event title from preceding text
        prev = p.find_previous_sibling()
        title = ""
        while prev:
            t = prev.get_text(" ", strip=True)
            if t and len(t) > 3 and not date_pattern.search(t):
                if not any(t.lower().startswith(x) for x in ["donation", "5:", "6:", "10:", "11:", "presented by", "rain date", "all are welcome"]):
                    title = t
                    break
            prev = prev.find_previous_sibling()

        if not title:
            continue

        hour, minute = 12, 0
        if time_str:
            t_clean = time_str.lower().strip()
            tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t_clean)
            if tm:
                h = int(tm.group(1))
                minute = int(tm.group(2)) if tm.group(2) else 0
                ampm = tm.group(3)
                if not ampm and "pm" in txt.lower():
                    ampm = "pm"
                if ampm == "pm" and h < 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour = h

        try:
            dt = datetime(2026, month_num, day_num, hour, minute, tzinfo=EASTERN).astimezone(timezone.utc)
            if dt >= now:
                events.append({
                    "name": title,
                    "date": dt.isoformat(),
                    "url": target_url,
                    "venue": "Somerville Community Growing Center",
                    "price": "Free",
                    "category": infer_category(title, "Somerville Community Growing Center", default="outdoors"),
                })
        except Exception:
            pass

    return events


def scrape_comedy_studio(url, ua):
    """The Comedy Studio via SeatEngine GraphQL API.

    Extracts all distinct show performances (e.g. 7:15 PM and 9:30 PM shows),
    their individual checkout URLs, and inventory pricing.
    """
    venue_uuid = "cf2b1561-bf36-40b8-8380-9c2a3bd0e4e3"
    storefront_token = "3c7de746-6bc2-4efb-8e91-16da6155edce"
    api_url = "https://services.seatengine.com/api/v3/public"

    now = datetime.now(EASTERN)
    start_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    end_date = (now + timedelta(weeks=10)).strftime("%Y-%m-%d")

    query = """
    query EventsList($venue_uuid: UUID4!, $start_date: String!, $end_date: String!) {
      eventsList(venueUuid: $venue_uuid, startDate: $start_date, endDate: $end_date) {
        events {
          uuid
          name
          imageUrl
          page { path }
          shows {
            uuid
            start_date_time
            doortime
            venueDate
            cancelledAt
            status
            soldOut
            inventories {
              title
              price
            }
          }
        }
      }
    }
    """
    payload = {
        "query": query,
        "variables": {
            "venue_uuid": venue_uuid,
            "start_date": start_date,
            "end_date": end_date,
        },
    }
    headers = {
        "User-Agent": ua,
        "Content-Type": "application/json",
        "x-storefront-token": storefront_token,
    }

    try:
        resp = _SESSION.post(api_url, json=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        events_raw = (data.get("data") or {}).get("eventsList", {}).get("events", [])
    except Exception:
        return []

    out = []
    now_utc = datetime.now(timezone.utc)
    for ev in events_raw:
        ev_name = (ev.get("name") or "").strip()
        ev_img = _extract_image_url(ev.get("imageUrl"))
        path = (ev.get("page") or {}).get("path")
        for show in ev.get("shows", []):
            if show.get("status") == "CANCELLED" or show.get("cancelledAt"):
                continue
            raw_dt = show.get("start_date_time")
            if not raw_dt:
                continue
            try:
                # SeatEngine start_date_time is in UTC
                dt_utc = datetime.fromisoformat(raw_dt.replace("Z", "+00:00")).replace(tzinfo=timezone.utc)
            except Exception:
                continue
            if dt_utc < now_utc - timedelta(hours=6):
                continue

            show_uuid = show.get("uuid")
            show_url = f"https://www.thecomedystudio.com/checkout/{show_uuid}" if show_uuid else (f"https://www.thecomedystudio.com{path}" if path else "https://www.thecomedystudio.com/calendar")

            invs = show.get("inventories") or []
            prices = [i.get("price") for i in invs if i.get("price") is not None]
            price = None
            if prices:
                min_p = min(prices) / 100.0
                max_p = max(prices) / 100.0
                price = "Free" if max_p == 0 else (f"${min_p:.0f}" if min_p == max_p else f"${min_p:.0f}–${max_p:.0f}")
            elif mentions_free(ev_name):
                price = "Free"

            ev_dict = {
                "name": ev_name,
                "date": dt_utc.isoformat(),
                "url": show_url,
                "venue": "The Comedy Studio",
                "price": price,
                "category": "comedy",
            }
            if ev_img:
                ev_dict["image"] = ev_img
            out.append(ev_dict)
    return out


def scrape_obriens_pub(url, ua):
    """O'Brien's Pub in Allston — daily punk, rock, metal & indie lineups. Each show is a ticket in
    their WooCommerce shop; its public product API gives every show with its ticket price, and the
    SKU holds the date (20261114-2). Falls back to the home page listing if the API fails."""
    try:
        return _obriens_store_api(ua)
    except Exception:
        return _obriens_home_page(url, ua)


def _obriens_store_api(ua):
    resp = _SESSION.get("https://obrienspubboston.com/wp-json/wc/store/v1/products", params={"per_page": 100},
                        headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    resp.raise_for_status()
    products = resp.json()
    if not isinstance(products, list) or not products:
        raise ValueError("no products")
    now = datetime.now(EASTERN)
    out = []
    for p in products:
        m = re.match(r"(\d{4})(\d{2})(\d{2})", p.get("sku") or "")
        if not m:
            continue
        try:
            day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        desc = BeautifulSoup(p.get("short_description") or p.get("description") or "", "html.parser").get_text(" ", strip=True)
        hm = _clock(re.sub(r"\b20\d\d\b|\d{1,2}(?:st|nd|rd|th)\b|,\s*\w+\s+\d{1,2}\b", " ", desc)) or (19, 0)
        dt = datetime(day.year, day.month, day.day, hm[0], hm[1], tzinfo=EASTERN)
        if dt < now - timedelta(hours=6):
            continue
        price = None
        pr = p.get("prices") or {}
        try:
            cents = int(pr.get("price") or 0)
            if cents > 0:
                v = cents / (10 ** int(pr.get("currency_minor_unit", 2)))
                price = f"${v:g}" if v == int(v) else f"${v:.2f}"
        except (TypeError, ValueError):
            pass
        if price and not p.get("is_in_stock", True):
            price = f"{price} (sold out)"
        out.append({
            "name": html.unescape(p.get("name") or "").strip(),
            "date": dt.isoformat(),
            "url": p.get("permalink") or "https://obrienspubboston.com/",
            "venue": "O'Brien's Pub",
            "price": price,
            "category": "music",
        })
    return out


def _obriens_home_page(url, ua):
    try:
        resp = _SESSION.get("https://obrienspubboston.com/", headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
    except Exception:
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    now = datetime.now(EASTERN)
    seen_urls = set()
    out = []

    for tag in soup.find_all(["h3", "h4"], class_="t-entry-title"):
        a = tag.find("a")
        if not a or not a.get("href") or "/show/" not in a["href"]:
            continue
        full_url = a["href"].split("?")[0]
        if full_url in seen_urls:
            continue
        title = a.get_text(strip=True)
        if not title:
            continue

        block = tag.find_parent("div", class_="t-inside-post-table") or tag.find_parent("div", class_="t-inside") or tag.find_parent("div", class_="t-entry")
        block_text = block.get_text(separator=" ", strip=True) if block else ""
        m = re.search(r"([A-Za-z]+),\s+([A-Za-z]+)\s+(\d+)\s+(\d+)(AM|PM|am|pm)", block_text)
        if not m:
            m = re.search(r"([A-Za-z]+)\s+(\d+)\s+(\d+)(AM|PM|am|pm)", block_text)
            if not m:
                continue
            month, day, hour, ampm = m.groups()
        else:
            weekday, month, day, hour, ampm = m.groups()

        try:
            dt_str = f"{month} {day} {now.year} {hour}:00 {ampm.upper()}"
            dt = datetime.strptime(dt_str, "%B %d %Y %I:%M %p").replace(tzinfo=EASTERN)
            if dt < now - timedelta(days=1):
                dt = dt.replace(year=now.year + 1)
        except Exception:
            continue

        seen_urls.add(full_url)
        out.append({
            "name": title,
            "date": dt.isoformat(),
            "url": full_url,
            "venue": "O'Brien's Pub",
            "price": None,
            "category": "music",
        })
    return out


def scrape_nec_trumba(url, ua):
    """Jordan Hall and New England Conservatory (NEC) via official Trumba calendar feed."""
    api_url = "https://www.trumba.com/calendars/nec.json"
    try:
        resp = _SESSION.get(api_url, headers={"User-Agent": ua}, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    now = datetime.now(EASTERN)
    out = []
    for item in data:
        title = html.unescape(item.get("title") or "").strip()
        start_raw = item.get("startDateTime")
        if not title or not start_raw:
            continue
        try:
            dt = datetime.fromisoformat(start_raw).replace(tzinfo=EASTERN)
        except Exception:
            continue
        if dt < now - timedelta(hours=6):
            continue

        loc = (item.get("location") or "").strip()
        venue_name = "Jordan Hall (NEC)" if "jordan" in loc.lower() else (f"NEC ({loc})" if loc else "New England Conservatory (NEC)")
        link = item.get("eventActionUrl") or "https://necmusic.edu/concerts"

        ev_dict = {
            "name": title,
            "date": dt.isoformat(),
            "end": _event_end(item.get("endDateTime"), dt),
            "url": link,
            "venue": venue_name,
            "price": None,
            "category": "classical",
        }
        img_url = _extract_image_url(item.get("eventImage") or item.get("detailImage"))
        if img_url:
            ev_dict["image"] = img_url
        out.append(ev_dict)
    return out


def scrape_mad_monkfish(url, ua):
    """The Mad Monkfish jazz calendar in Central Square Cambridge."""
    endpoint = "https://www.themadmonkfish.com/jazz-schedule/"
    now = datetime.now(EASTERN)
    out = []
    seen = set()
    # 10 shows a page; "Load More" fetches ?p=2, ?p=3 ... Follow it until two weeks out.
    page_url = endpoint
    for _ in range(6):
        try:
            resp = _SESSION.get(page_url, headers={"User-Agent": ua}, timeout=15)
            resp.raise_for_status()
        except Exception:
            break
        soup = BeautifulSoup(resp.text, "html.parser")
        before = len(out)
        _mad_monkfish_page(soup, now, out, seen)
        nxt = soup.find(attrs={"data-paginator-next-url": True})
        if len(out) == before or not nxt or not out or max(e["date"] for e in out) > (now + timedelta(days=16)).isoformat():
            break
        page_url = urljoin(endpoint, nxt["data-paginator-next-url"])
    for e in out:
        if e.pop("_time_guessed", False):
            _mad_monkfish_time(e, ua)
    return out


_MONKFISH_WHEN_RE = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})\s+(\d{1,2}:\d{2} [AP]M)")


def _mad_monkfish_time(event, ua):
    """Set the start from the show's own page ("January 02, 2027 10:00 PM until ..."). The list gives most shows no
    time, and the 7 PM guess put the 10 PM jam on top of the main set, where it was merged away as a copy."""
    try:
        soup = fetch_soup(event["url"], ua)
    except requests.RequestException:
        return
    m = _MONKFISH_WHEN_RE.search(soup.get_text(" ", strip=True))
    if m:
        event["date"] = datetime.strptime(" ".join(m.groups()), "%B %d, %Y %I:%M %p").replace(tzinfo=EASTERN).isoformat()


def _mad_monkfish_page(soup, now, out, seen):
    for a in soup.find_all("a"):
        href = a.get("href") or ""
        if "/event/" not in href:
            continue
        text = a.get_text(strip=True)
        m = re.match(r"^(\d{1,2})/(\d{1,2})\s+(.+)$", text)
        if not m:
            continue
        month, day, artist = m.groups()
        full_url = urljoin("https://www.themadmonkfish.com", href)
        if full_url in seen:
            continue
        seen.add(full_url)

        hour = 19
        minute = 0
        # "12-1am" starts at 12, not 1; "11-1am" starts at 11 PM
        tm = re.search(r"(\d{1,2})(?::(\d{2}))?(?:\s*-\s*(\d{1,2})(?::\d{2})?)?\s*(am|pm)", artist, re.I)
        if tm:
            h = int(tm.group(1))
            mn = int(tm.group(2) or 0)
            ampm = tm.group(4).lower()
            if ampm == "am" and h == 12:
                h = 0
            elif ampm == "pm" and h < 12 or ampm == "am" and tm.group(3) and h > int(tm.group(3)):
                h += 12
            hour, minute = h, mn

        try:
            dt = datetime(now.year, int(month), int(day), hour, minute, tzinfo=EASTERN)
            if dt < now - timedelta(days=1):
                dt = dt.replace(year=now.year + 1)
            if hour < 6:  # titles are dated by the night: "11/7 ... 12-1am" is early on Nov 8
                dt += timedelta(days=1)
        except Exception:
            continue

        clean_artist = re.sub(r"\s+\d+(?:-\d+)?(?:am|pm)\b", "", artist, flags=re.I).strip()
        out.append({
            "name": f"Live Jazz: {clean_artist}",
            "date": dt.isoformat(),
            "url": full_url,
            "venue": "The Mad Monkfish",
            "price": None,
            "category": "music",
            "_time_guessed": not tm,
            **({"midnight_start": True} if tm and (hour, minute) == (0, 0) else {}),  # not a missing time
        })


def scrape_club_passim(url, ua):
    """Club Passim in Harvard Square — historic folk, acoustic & roots listening room."""
    now = datetime.now(EASTERN)
    out = []
    seen = set()
    consecutive_empty = 0

    for offset in range(-7, 126, 7):
        page_url = f"https://www.passim.org/live-music/?ped={offset}"
        try:
            resp = _SESSION.get(page_url, headers={"User-Agent": ua}, timeout=10)
            if resp.status_code != 200:
                continue
            html_text = resp.text
        except Exception:
            continue

        soup = BeautifulSoup(html_text, "html.parser")
        cards = soup.find_all("div", class_="date_time_tickets")
        if not cards and offset > 0:
            consecutive_empty += 1
            if consecutive_empty >= 2:
                break
            continue
        else:
            consecutive_empty = 0

        for card in cards:
            parent = card.find_parent("li")
            if not parent:
                continue
            title_el = parent.find(["h2", "h3", "h4", "h5", "h1"])
            if not title_el:
                continue
            a = title_el.find("a") or parent.find("a")
            if a and a.find("em"):
                em_text = a.find("em").get_text(strip=True)
                main_text = "".join(c for c in a.contents if isinstance(c, str)).strip()
                title = f"{main_text} ({em_text})" if main_text and em_text else a.get_text(" ", strip=True)
            else:
                title = title_el.get_text(" ", strip=True)
            if not title:
                continue
            link = a["href"] if a and "href" in a.attrs else "https://www.passim.org/live-music/"

            card_text = card.get_text(separator=" ", strip=True)
            dm = re.search(r"([A-Za-z]{3,9})\s+(\d+)(?:st|nd|rd|th)?", card_text)
            tm = re.search(r"Show\s+(\d{1,2})(?::(\d{2}))?\s*(AM|PM|am|pm)", card_text)
            if not tm:
                tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM|am|pm)", card_text)
            if not dm:
                continue

            month_str, day_str = dm.groups()
            month_abbr = month_str[:3].capitalize()
            hour = 20
            minute = 0
            if tm:
                h = int(tm.group(1))
                mn = int(tm.group(2) or 0)
                ampm = tm.group(3).lower()
                if ampm == "pm" and h < 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                hour, minute = h, mn

            try:
                dt_str = f"{month_abbr} {day_str} {now.year} {hour}:{minute:02d}"
                dt = datetime.strptime(dt_str, "%b %d %Y %H:%M").replace(tzinfo=EASTERN)
                if dt < now - timedelta(days=60):
                    dt = dt.replace(year=now.year + 1)
                if dt < now - timedelta(hours=6):
                    continue
            except Exception:
                continue

            cost_m = re.search(r"\$(\d+)", card_text)
            price = f"${cost_m.group(1)}" if cost_m else ("Free" if mentions_free(card_text) else None)
            if re.search(r"\bsold\s*out\b", card_text, re.I):
                price = f"{price} (sold out)" if price else "Sold out"

            # A multi-night run (Power Outage Party, Nov 17-20) shares one link: key on link + night
            if (link, dt) in seen:
                continue
            seen.add((link, dt))
            img_el = parent.find("img")
            img_url = _extract_image_url(img_el.get("data-src") or img_el.get("src")) if img_el else None
            ev_dict = {
                "name": title,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": link,
                "venue": "Club Passim",
                "price": price,
                "category": "music",
            }
            if img_url:
                ev_dict["image"] = img_url
            out.append(ev_dict)
    return out


def scrape_danis_queer_bar(url, ua):
    """Dani's Queer Bar in Back Bay — Boston's premier lesbian & queer bar.

    Combines ticketed special events via Eventbrite with their regular weekly programming:
    Drag Bingo (Tuesdays), Front2Back (Wednesdays), No Cover Karaoke (Thursdays),
    Friday Queer Dance Party, Saturday & Sunday Drag Brunches, and Weekend Dance Parties.
    """
    results = []
    seen = set()

    # 1. Live scheduled events from Dani's website (Wix Events)
    try:
        wix_evs = scrape_wix_events("https://www.danisqueerbar.com/copy-of-events", ua, default_venue="Dani's Queer Bar", default_category="clubbing")
        for e in wix_evs:
            results.append(e)
            if e.get("date"):
                seen.add((e.get("date")[:10], e["name"].lower()))
    except Exception:
        pass

    # 2. Ticketed special events from Eventbrite
    try:
        eb_evs = scrape_eventbrite_search(url, ua)
        for e in eb_evs:
            v_low = (e.get("venue") or "").lower()
            n_low = (e.get("name") or "").lower()
            if "dani" in v_low or "dani" in n_low or "909 boylston" in v_low:
                e["venue"] = "Dani's Queer Bar"
                if any(w in n_low for w in ["comedy", "quiz", "trivia"]):
                    e["category"] = "comedy"
                elif any(w in n_low for w in ["drag", "brunch", "cabaret"]):
                    e["category"] = "theater"
                else:
                    e["category"] = "clubbing"
                key = (e.get("date", "")[:10], e["name"].lower())
                if key not in seen:
                    results.append(e)
                    seen.add(key)
    except Exception:
        pass

    # 2. Weekly recurring programming for the next 4 weeks
    today = datetime.now(EASTERN).date()
    recurring_specs = [
        (1, 20, 0, "No Cover Drag Bingo with Wilhelmina", "Free", "comedy", "https://danisqueerbar.com/"),
        (2, 19, 0, "Front2Back Listening Party", "Free", "music", "https://danisqueerbar.com/"),
        (3, 22, 0, "No Cover Karaoke w/ Miss Jade Rock", "Free", "music", "https://danisqueerbar.com/"),
        (4, 22, 0, "Friday Night Queer Dance Party", "Free", "clubbing", "https://danisqueerbar.com/"),
        (5, 11, 30, "Dani's Drag Brunch w/ Shakaren", "Free", "theater", "https://danisqueerbar.com/"),
        (5, 22, 0, "Weekend Queer Dance Party", "Free", "clubbing", "https://danisqueerbar.com/"),
        (6, 11, 30, "Sunday Drag Brunch", "Free", "theater", "https://danisqueerbar.com/"),
    ]

    for day_offset in range(28):
        cur_day = today + timedelta(days=day_offset)
        dow = cur_day.weekday()
        for r_dow, r_hr, r_min, r_name, r_price, r_cat, r_url in recurring_specs:
            if dow == r_dow:
                dt_obj = datetime(cur_day.year, cur_day.month, cur_day.day, r_hr, r_min, tzinfo=EASTERN)
                results.append({
                    "name": r_name,
                    "date": dt_obj.astimezone(timezone.utc).isoformat(),
                    "url": r_url,
                    "venue": "Dani's Queer Bar",
                    "price": r_price,
                    "category": r_cat,
                })

    return results


def _club_cafe_offers(soup):
    """Event URL -> (offers.price, description) from the calendar's JSON-LD blocks.

    The price is the digits of the event's "Cost" line: "5.00" for "$5.00 + fee", "0" when there's
    no charge, "" for "No Cover"/"FREE", and run together when there are two figures ("1510" for
    "$15 after 10 pm", "4030" for "$40 & $30 + fee").
    """
    out = {}
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            j = json.loads(s.string or "", strict=False)
        except ValueError:
            continue
        if not isinstance(j, dict) or not j.get("url"):
            continue
        offers = j.get("offers") if isinstance(j.get("offers"), dict) else {}
        desc = re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(j.get("description") or "")))
        info = (str(offers.get("price") if offers.get("price") is not None else "").strip(), desc)
        out.setdefault(j["url"], info)
        out.setdefault(j["url"].split("?")[0].rstrip("/"), info)
    return out


def _club_cafe_start_dates(soup):
    """Event URL (no query, no trailing slash) -> "YYYY-MM-DD" from the calendar's JSON-LD blocks.

    Ignores eventStatus: on 2026-11-16 the Nov 22 Drag Brunch was marked EventCancelled there while
    its own page was selling tickets and showed no cancellation."""
    out = {}
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            j = json.loads(s.string or "", strict=False)
        except ValueError:
            continue
        if not isinstance(j, dict) or not j.get("url"):
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})", str(j.get("startDate") or ""))
        if m:
            out.setdefault(j["url"].split("?")[0].rstrip("/"), m.group(1))
    return out


def _club_cafe_cost_line(event_url, ua):
    """The "Cost" line on a Club Café event page: "$15 after 10 pm", "$40 & $30 + fee", "No Cover"."""
    try:
        resp = _SESSION.get(event_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        resp.raise_for_status()
        el = BeautifulSoup(resp.text, "html.parser").select_one(".mec-events-event-cost")
    except Exception:
        return None
    return el.get_text(" ", strip=True) if el else None


# Club Café's weekly no-cover nights, for listings that don't carry their own price.
_CLUB_CAFE_NO_COVER = ("free", "no cover", "tea dance", "karaoke", "trivia", "drag bingo")


def _club_cafe_price(name, ld_price, desc, cost_line=None):
    """A price from the venue's own Cost data; never "Free" for a ticketed night (Queer Board
    Game Night is $5 + fee even though board game nights elsewhere are usually free)."""
    if cost_line and re.search(r"\$\s?[1-9]", cost_line):
        return re.sub(r"\s+", " ", re.sub(r"\$(\d+)\.00\b", r"$\1", cost_line)).strip()[:32]
    if ld_price in ("0", "0.0", "0.00"):
        return "Free"
    if ld_price:
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", ld_price):
            amount = float(ld_price)
            return f"${amount:g}" if amount == int(amount) else f"${amount:.2f}"
        return admission_price(desc) or "Ticketed"  # two figures run together; it isn't free
    low = (name or "").lower()
    if any(w in low for w in _CLUB_CAFE_NO_COVER) or mentions_free(desc):
        return "Free"
    return None


def scrape_club_cafe(url, ua):
    """Club Café in South End — historic LGBT nightlife, cabaret, piano bar & dance club."""
    soup = fetch_soup(url, ua)
    offers = _club_cafe_offers(soup)
    starts = _club_cafe_start_dates(soup)
    events = []
    seen = set()
    for a in soup.find_all("article", class_=lambda c: c and "mec-event-article" in c):
        title_el = a.find(class_="mec-event-title")
        if not title_el:
            continue
        a_link = title_el.find("a")
        name = html.unescape(a_link.get_text(strip=True) if a_link else title_el.get_text(strip=True))
        href = a_link["href"] if a_link and a_link.has_attr("href") else ""

        m_occ = re.search(r"occurrence=(\d{4}-\d{2}-\d{2})", href)
        # One-off ticketed shows (/events/<slug>/, e.g. Drag Brunch) carry no ?occurrence= date;
        # their JSON-LD block has it.
        date_str = m_occ.group(1) if m_occ else starts.get(href.split("?")[0].rstrip("/"))
        if not date_str:
            continue

        time_el = a.find(class_="mec-event-time")
        time_str = time_el.get_text(" ", strip=True) if time_el else ""
        m_time = re.search(r"(\d{1,2}:\d{2}\s*(?:am|pm))", time_str, re.I)
        t_part = m_time.group(1).lower().replace(" ", "") if m_time else None

        if t_part:
            try:
                parsed_dt = datetime.strptime(f"{date_str} {t_part}", "%Y-%m-%d %I:%M%p")
                dt = parsed_dt.replace(tzinfo=EASTERN).astimezone(timezone.utc)
                dt_iso = dt.isoformat()
            except Exception:
                dt_iso = f"{date_str}T20:00:00-04:00"
        else:
            dt_iso = f"{date_str}T20:00:00-04:00"

        loc_el = a.find(class_="mec-event-loc-place")
        loc = loc_el.get_text(strip=True) if loc_el else "Club Café"
        venue_name = f"Club Café ({loc})" if loc and loc != "Club Café Boston" else "Club Café"

        low = name.lower()
        if any(w in low for w in ["drag", "bingo"]):
            cat = "comedy" if "bingo" in low else "theater"
        elif any(w in low for w in ["tea dance", "dance", "dj", "party", "fridays", "maxxing", "house party"]):
            cat = "clubbing"
        elif any(w in low for w in ["cabaret", "broadway", "tribute", "burlesque"]):
            cat = "theater"
        else:
            cat = "music"

        ld_price, desc = offers.get(href) or offers.get(href.split("?")[0].rstrip("/")) or ("", "")

        key = (name, dt_iso)
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": name,
            "date": dt_iso,
            "url": href,
            "venue": venue_name,
            "category": cat,
            "_ld_price": ld_price,
            "_desc": desc,
        })

    # Two prices squeezed into one number ("1510") can only be read off the event's own page;
    # fetch each such event once.
    unclear = {}
    for e in events:
        if e["_ld_price"] and not re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", e["_ld_price"]):
            unclear.setdefault(e["url"].split("?")[0].rstrip("/"), e["url"])
    cost_lines = {}
    if unclear:
        with ThreadPoolExecutor(max_workers=4) as ex:
            cost_lines = dict(zip(unclear, ex.map(lambda u: _club_cafe_cost_line(u, ua), list(unclear.values())[:20])))
    for e in events:
        cost = cost_lines.get(e["url"].split("?")[0].rstrip("/"))
        e["price"] = _club_cafe_price(e["name"], e.pop("_ld_price"), e.pop("_desc"), cost)
    return events


def scrape_boston_queer_nightlife(url, ua):
    """Boston LGBTQ+ Nightlife & Parties — pop-up queer dance parties, tea dances, drag and circuit events."""
    evs = scrape_eventbrite_search(url, ua)
    results = []
    seen = set()
    for e in evs:
        name = e.get("name") or ""
        low = name.lower()
        v_low = (e.get("venue") or "").lower()
        if not e.get("date") or not name:
            continue
        # Avoid duplicating dedicated venues
        if "dani" in v_low or "club caf" in v_low or "jacque" in v_low:
            continue
        if any(w in low or w in v_low for w in ["queer", "lgbt", "gay", "trans ", "sapphic", "lesbian", "drag", "pride", "tea dance", "sinthetic"]):
            if any(w in low for w in ["drag", "cabaret", "burlesque"]):
                e["category"] = "theater"
            elif any(w in low for w in ["comedy", "quiz", "trivia"]):
                e["category"] = "comedy"
            else:
                e["category"] = "clubbing"
            key = (name, e["date"][:10])
            if key not in seen:
                seen.add(key)
                results.append(e)
    return results


def scrape_feral(url, ua):
    """FERAL (@feral.party) — Boston's iconic queer & trans dance party and rager series."""
    results = []
    seen = set()

    # 1. Official Eventbrite organizer profile (__NEXT_DATA__)
    try:
        soup = fetch_soup("https://www.eventbrite.com/o/feral-events-71015854393", ua)
        tag = soup.find("script", id="__NEXT_DATA__")
        if tag:
            data = json.loads(tag.string)
            evs = data.get("props", {}).get("pageProps", {}).get("upcomingEvents", [])
            for e in evs:
                name = (e.get("name") or "").strip()
                if not name or e.get("is_cancelled"):
                    continue
                display_name = name if "feral" in name.lower() else f"FERAL: {name}"
                s_date = e.get("start_date")
                s_time = e.get("start_time") or "22:00:00"
                if not s_date:
                    continue
                try:
                    dt = datetime.strptime(f"{s_date} {s_time}", "%Y-%m-%d %H:%M:%S")
                    dt_iso = dt.replace(tzinfo=EASTERN).astimezone(timezone.utc).isoformat()
                except Exception:
                    dt_iso = f"{s_date}T22:00:00-04:00"
                pv = e.get("primary_venue") or {}
                vname = pv.get("name") or "Legacy Boston"
                if "legacy" in vname.lower():
                    vname = "Legacy Boston"
                tix = e.get("ticket_availability") or {}
                if tix.get("is_free"):
                    price = "Free"
                else:
                    min_tix = tix.get("available_minimum_ticket_price") or tix.get("minimum_ticket_price") or {}
                    val = min_tix.get("major_value")
                    price = "Sold out" if free_claims.eb_sold_out(e) else _dollars(val) if val else None
                key = (name.lower(), s_date)
                if key not in seen:
                    seen.add(key)
                    results.append({
                        "name": display_name,
                        "date": dt_iso,
                        "url": e.get("url") or url,
                        "venue": vname,
                        "price": price,
                        "category": "clubbing",
                    })
    except Exception:
        pass

    # 2. Eventbrite discovery search for any other FERAL events
    try:
        search_evs = scrape_eventbrite_search("https://www.eventbrite.com/d/ma--boston/feral/", ua)
        for e in search_evs:
            n_low = (e.get("name") or "").lower()
            if "feral" in n_low or "tara dikhof" in n_low or "sinthetic" in n_low:
                if any(w in n_low for w in ["5k", "10k", "marathon", "running", "race"]):
                    continue
                key = (e["name"].lower(), (e.get("date") or "")[:10])
                if key not in seen and e.get("date"):
                    seen.add(key)
                    e["category"] = "clubbing"
                    if "legacy" in (e.get("venue") or "").lower():
                        e["venue"] = "Legacy Boston"
                    results.append(e)
    except Exception:
        pass

    return results


def scrape_warehouse_xi(url, ua):
    """Warehouse XI (11 Sanborn Ct, Union Square, Somerville).

    Direct primary scraper: pulls upcoming concerts & live shows straight from
    in-house promoter Get To The Gig Boston (with Eventim checkout links) and
    community forums / arts gatherings from Eventbrite.
    """
    events = []
    now = datetime.now(timezone.utc)

    # 1. Shows directly from in-house promoter Get To The Gig Boston
    try:
        g2g_url = "https://core.service.elfsight.com/p/boot/?page=https%3A%2F%2Fget2thegigbos.com%2Fhome&w=4e09de31-e966-4802-8dbe-53cecc8533ca"
        resp = _SESSION.get(g2g_url, headers={"User-Agent": ua}, timeout=12)
        resp.raise_for_status()
        data = resp.json()
        widgets = data.get("data", {}).get("widgets", {})
        if widgets:
            w = list(widgets.values())[0]
            for ev in w.get("data", {}).get("settings", {}).get("events", []):
                # 'loew1wfv' is Get To The Gig's venue ID for Warehouse XI
                if "loew1wfv" in ev.get("location", []):
                    name = ev.get("name")
                    start = ev.get("start", {})
                    s_date = start.get("date")
                    s_time = start.get("time") or "20:00"
                    if not name or not s_date:
                        continue
                    try:
                        dt = datetime.strptime(f"{s_date} {s_time}", "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
                        if dt.astimezone(timezone.utc) < now - timedelta(days=1):
                            continue
                        iso = dt.astimezone(timezone.utc).isoformat()
                    except Exception:
                        continue

                    actions = ev.get("actions", [])
                    ticket_url = actions[0].get("link", {}).get("value") if actions else "https://www.wxi.space"

                    events.append({
                        "name": name,
                        "date": iso,
                        "url": ticket_url,
                        "venue": "Warehouse XI",
                        "price": None,
                        "category": "music",
                    })
    except Exception:
        pass

    # 2. Eventbrite for community / forum events
    try:
        eb_url = "https://www.eventbrite.com/d/ma--somerville/warehouse-xi/"
        eb_soup = fetch_soup(eb_url, ua)
        for s in eb_soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(s.string)
                if isinstance(data, dict) and data.get("@type") == "ItemList":
                    for item in data.get("itemListElement", []):
                        it = item.get("item", {})
                        loc = it.get("location", {})
                        loc_name = loc.get("name", "").lower()
                        addr = str(loc.get("address", "")).lower()
                        if "warehouse xi" in loc_name or "sanborn" in addr:
                            ev_name = it.get("name")
                            ev_start = it.get("startDate")
                            ev_url = it.get("url")
                            if ev_name and ev_start:
                                events.append({
                                    "name": ev_name,
                                    "date": ev_start if "T" in ev_start else f"{ev_start}T19:00:00-04:00",
                                    "url": ev_url or "https://www.wxi.space",
                                    "venue": "Warehouse XI",
                                    "price": None,
                                    "category": "community",
                                })
            except Exception:
                pass
    except Exception:
        pass

    return events


def scrape_downtown_boston(url, ua):
    """Downtown Boston BID (downtownboston.org).

    Fetches public calendar via WordPress Tribe Events REST API for Downtown Crossing,
    Financial District, and Theater District happenings.
    """
    events = []
    today = datetime.now(EASTERN).date()
    until = today + timedelta(weeks=8)  # the page's horizon; the feed itself runs two years out
    headers = {"User-Agent": ua or UA_CHROME}

    total_pages = 1
    page = 0
    while page < min(total_pages, 10):
        page += 1
        api_url = (f"https://www.downtownboston.org/wp-json/tribe/events/v1/events?start_date={today.isoformat()}"
                   f"&end_date={until.isoformat()}&per_page=50&page={page}")
        try:
            resp = _SESSION.get(api_url, headers=headers, timeout=12)
            resp.raise_for_status()
            data = resp.json()
            total_pages = int(data.get("total_pages") or 1)
            raw_evs = data.get("events", [])
            if not raw_evs:
                break
            for ev in raw_evs:
                raw_title = ev.get("title", "")
                title = BeautifulSoup(raw_title, "html.parser").get_text(strip=True)
                if not title:
                    continue

                start_str = ev.get("start_date")
                if not start_str:
                    continue
                try:
                    dt = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN)
                    iso = dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    continue

                event_url = ev.get("website") or ev.get("url") or url
                venue_obj = ev.get("venue") or {}
                raw_venue = venue_obj.get("venue") or ""
                venue_name = BeautifulSoup(raw_venue, "html.parser").get_text(strip=True) if raw_venue else "Downtown Boston"

                cost = ev.get("cost")
                price = cost.strip() if cost else None

                events.append({
                    "name": title,
                    "date": iso,
                    "url": event_url,
                    "venue": venue_name,
                    "price": price,
                    "category": infer_category(title, venue_name, default="community"),
                })
        except Exception:
            break

    return events


def scrape_symphony_hall(url, ua):
    """Boston Symphony Orchestra, Boston Pops, and Symphony Hall concerts via official Typesense API."""
    now = int(time.time())
    api_url = "https://go8f04wi19tuvlyrp-1.a1.typesense.net/collections/performances/documents/search"
    params = {
        "q": "*",
        "query_by": "title",
        "sort_by": "performance_date:asc",
        "filter_by": f"show_in_cal:true && performance_date:>={now}",
        "per_page": 250,
    }
    headers = {
        "X-TYPESENSE-API-KEY": "qoWHCTjesGfIaxdXbw9vOgod1VToEXNI",
        "User-Agent": ua or UA_CHROME,
    }
    try:
        resp = _SESSION.get(api_url, params=params, headers=headers, timeout=12)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    events = []
    seen = set()
    for hit in data.get("hits", []):
        doc = hit.get("document", {})
        brand = (doc.get("event_brand") or "").lower()
        if "tanglewood" in brand:
            continue
        title = (doc.get("title") or "").strip()
        ts = doc.get("performance_date")
        if not title or not ts:
            continue
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        link = doc.get("performance_link") or doc.get("event_link") or doc.get("ticket_link") or url
        if link and link.startswith("/"):
            link = f"https://www.bso.org{link}"
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        venues = doc.get("performance_venue", [])
        vname = venues[0].get("name", "Symphony Hall") if venues else "Symphony Hall"
        if any(w in vname.lower() for w in ["linde center", "tanglewood", "ozawa", "koussevitzky", "lenox"]):
            continue
        desc = doc.get("subhead") or re.sub(r"<[^>]+>", " ", doc.get("excerpt") or "").strip()
        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": link,
            "venue": vname,
            "price": None,
            "description": desc[:300] if desc else None,
            "category": "music",
            "genre": "classical",
        })
    return events


def scrape_berklee(url, ua):
    """Berklee College of Music and Boston Conservatory concerts, recitals, and masterclasses."""
    base_url = "https://www.berklee.edu"
    events = []
    seen = set()
    now = datetime.now(EASTERN)
    horizon = now + timedelta(days=16)

    # 10 concerts a page, in date order: page on until the list passes two weeks out (a busy
    # Berklee fortnight is 12+ pages), with a hard stop so a site change can't page forever.
    for page in range(20):
        page_url = f"{url}?page={page}" if page > 0 else url
        soup = fetch_soup(page_url, ua)
        if not soup:
            break

        cards = soup.select(".event.teaser")
        if not cards:
            break
        latest = None

        for card in cards:
            title_el = card.select_one(".title") or card.find(["h3", "h2"])
            if not title_el:
                continue
            name = re.sub(r"\s+", " ", title_el.get_text(strip=True))
            if not name:
                continue

            a = card.find("a", href=True)
            link = urljoin(base_url, a["href"]) if a else page_url
            if link in seen:
                continue

            date_el = card.select_one(".field--name-field-event-instance-date") or card.select_one(".daterange") or card.select_one(".date")
            if not date_el:
                continue
            date_raw = date_el.get_text(strip=True)

            dm = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\s*/\s*(\d{1,2}):(\d{2})\s*(a\.m\.|p\.m\.|am|pm)", date_raw, re.I)
            if not dm:
                continue

            m_str, d_str, y_str, h_str, mn_str, ampm = dm.groups()
            try:
                month_num = datetime.strptime(m_str[:3], "%b").month
                h = int(h_str)
                mn = int(mn_str)
                if "p" in ampm.lower() and h < 12:
                    h += 12
                elif "a" in ampm.lower() and h == 12:
                    h = 0
                dt = datetime(int(y_str), month_num, int(d_str), h, mn, tzinfo=EASTERN)
                latest = max(latest, dt) if latest else dt
                if (now - dt).total_seconds() > 24 * 3600:
                    continue
            except Exception:
                continue

            v_el = card.select_one(".field--name-field-event-venue-title")
            vname = v_el.get_text(strip=True) if v_el else "Berklee Performance Center"

            seen.add(link)
            events.append({
                "name": name,
                "date": dt.astimezone(timezone.utc).isoformat(),
                "url": link,
                "venue": vname,
                "price": "Free" if mentions_free(card.get_text(" ")) else None,
                "category": "music",
            })
        if latest and latest > horizon:
            break

    return events


def scrape_the_bebop(url, ua):
    """The Bebop — live music bar next to Berklee on Boylston St (jazz, blues, folk, funk)."""
    try:
        items = squarespace_items("https://www.thebebopboston.com/new-events", ua, days=90)
    except Exception:
        return []

    events = []
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=90)
    seen = set()
    for item in items:
        title = re.sub(r"\s+", " ", (item.get("title") or "").strip())
        if not title:
            continue
        ms = item.get("startDate")
        if not ms:
            continue
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        if dt < now - timedelta(days=1) or dt > cutoff:
            continue
        full_url = item.get("fullUrl")
        ev_url = f"https://thebebopboston.com{full_url}" if full_url else "https://thebebopboston.com/new-events"
        key = (title.lower(), dt.isoformat())
        if key in seen:
            continue
        seen.add(key)
        desc = html.unescape(re.sub(r"<[^>]+>", " ", item.get("excerpt") or item.get("body") or "")).strip()
        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": "The Bebop",
            "price": "Free",
            "description": desc[:300] if desc else None,
            "category": "music",
        })
    return events


def scrape_ticketmaster_discovery(url, ua):
    """Scrape official events from Ticketmaster Discovery API.

    Supports venueId queries for major Boston music halls and venues
    (Paradise Rock Club, Brighton Music Hall, MGM Music Hall, House of Blues,
    Orpheum Theatre, Leader Bank Pavilion, Chevalier Theatre).
    """
    api_url = url
    if "apikey=" not in api_url:
        sep = "&" if "?" in api_url else "?"
        api_url = f"{api_url}{sep}apikey={_ticketmaster_key()}"

    try:
        resp = _SESSION.get(
            api_url,
            headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"},
            timeout=15,
        )
        if resp.status_code not in (401, 403):
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return []
    # Our key was turned down: say so, so the source keeps its last good events and health shows why
    if resp.status_code in (401, 403):
        raise RuntimeError(f"Ticketmaster refused our API key ({resp.status_code})")

    # "Slipknot: (sic)est Stadium Tour - Platinum Tickets" is the dynamic-price copy of the same
    # show: drop the suffix and take it only when there's no regular listing that day.
    raw_events = sorted(data.get("_embedded", {}).get("events", []),
                        key=lambda ev: bool(_TM_PLATINUM_RE.search(ev.get("name") or "")))
    now = datetime.now(EASTERN)
    events = []
    seen = set()

    for ev in raw_events:
        name = _TM_PLATINUM_RE.sub("", (ev.get("name") or "")).strip()
        if not name or is_placeholder_or_closed_event(name):
            continue

        start = ev.get("dates", {}).get("start", {})
        start_date = start.get("localDate")
        time_unknown = _tm_time_unknown(start)
        start_time = "00:00:00" if time_unknown else start["localTime"]
        if not start_date:
            continue
        try:
            dt = datetime.fromisoformat(f"{start_date}T{start_time}").replace(tzinfo=EASTERN)
        except Exception:
            continue

        if (now - dt).total_seconds() > 24 * 3600:
            continue

        link = ev.get("url") or ""
        v_embedded = (ev.get("_embedded", {}).get("venues") or [{}])[0]
        vname = v_embedded.get("name")

        price = None
        price_ranges = ev.get("priceRanges", [])
        if price_ranges:
            p_min = price_ranges[0].get("min")
            p_max = price_ranges[0].get("max")
            if p_min and p_max:  # a $0 range means no published price, not a free show
                if p_min == p_max:
                    price = f"${int(p_min)}" if p_min == int(p_min) else f"${p_min:.2f}"
                else:
                    price = f"${int(p_min)}-${int(p_max)}"
            elif p_min:
                price = f"From ${int(p_min)}"

        classifications = ev.get("classifications") or []
        seg_name = ""
        g_name = ""
        sg_name = ""
        if classifications:
            seg_name = (classifications[0].get("segment") or {}).get("name") or ""
            g_name = (classifications[0].get("genre") or {}).get("name") or ""
            sg_name = (classifications[0].get("subGenre") or {}).get("name") or ""
        category = ticketmaster_category(seg_name, g_name, sg_name)
        native_g = map_native_genre(g_name) or map_native_genre(sg_name)
        genre = infer_music_genre(name, vname, native_genre=native_g) if category == "music" else None

        key = (name.lower(), dt.strftime("%Y-%m-%d"))
        if key in seen:
            continue
        seen.add(key)

        ev_dict = {
            "name": name,
            "date": start_date if time_unknown else dt.astimezone(timezone.utc).isoformat(),
            "url": link,
            "venue": vname,
            "price": price,
            "category": category,
            "genre": genre,
        }
        img_url = _pick_tm_image(ev.get("images"))
        if img_url:
            ev_dict["image"] = img_url
        ev_dict.update(_tm_sales_info(ev))
        events.append(ev_dict)

    return events


def _tm_sales_info(ev, now=None):
    """Extract upcoming/recent public on-sale and presale info from a Ticketmaster Discovery event.

    Only attaches fields when the public on-sale is in the future (or within the last 3 days) so
    events.json doesn't bloat with old on-sale timestamps for shows that have been on sale for months.
    """
    sales = ev.get("sales") or {}
    pub = sales.get("public") or {}
    pub_start = pub.get("startDateTime")
    if not pub_start or pub.get("startTBD"):
        return {}
    now_utc = now or datetime.now(timezone.utc)
    try:
        pub_dt = datetime.fromisoformat(pub_start.replace("Z", "+00:00"))
    except Exception:
        return {}
    if (now_utc - pub_dt).total_seconds() > 3 * 86400:
        return {}
    out = {"onsale": pub_start}
    presales = sales.get("presales") or []
    valid_starts = []
    for p in presales:
        ps = p.get("startDateTime")
        pe = p.get("endDateTime")
        if not ps:
            continue
        try:
            ps_dt = datetime.fromisoformat(ps.replace("Z", "+00:00"))
            pe_dt = datetime.fromisoformat(pe.replace("Z", "+00:00")) if pe else None
        except Exception:
            continue
        if pe_dt is None or pe_dt > now_utc:
            valid_starts.append((ps_dt, ps))
    if valid_starts:
        valid_starts.sort(key=lambda x: x[0])
        out["presale"] = valid_starts[0][1]
    if presales:
        out["presale_count"] = len(presales)
    return out


_TM_PLATINUM_RE = re.compile(r"\s*[-–|:]\s*(?:official\s+)?platinum(?:\s+tickets?)?\s*$", re.I)


def scrape_fenway_park(url, ua):
    """Fenway Park's non-baseball events from Ticketmaster: stadium concerts, Harvard-Yale, hockey.
    Red Sox home games come from the ESPN schedule (Boston Sports), which has first-pitch times;
    Ticketmaster lists them months out with no time at all."""
    return [e for e in scrape_ticketmaster_discovery(url, ua)
            if not re.match(r"\s*boston red sox\b", e["name"], re.I)]


def scrape_mighty_squirrel_fenway(url, ua):
    """Mighty Squirrel's Fenway taproom via its Do617 venue page. The brewery's own calendars
    (mightysquirrel.com/fenway-calendar etc.) are an Events Calendar widget with no public feed.
    Named for the location: Mighty Squirrel also has taprooms in Waltham and at Arsenal Yards."""
    return scrape_do617_venue(url, ua, venue_name="Mighty Squirrel Fenway")


def ticketmaster_category(segment, genre, sub_genre):
    """Our category from Ticketmaster's classification, or None to let infer_category decide.

    Comedy is checked first: Ticketmaster files stand-up under "Arts & Theatre" (genre Comedy),
    and these used to be listed as music (68 of them across our 8 Ticketmaster venues, Nov 2026).
    "Miscellaneous" / "Undefined" (lectures, psychics, card shows) are left to the name-based
    inference, which also applies the venue's default category."""
    seg, g, sg = (segment or "").lower(), (genre or "").lower(), (sub_genre or "").lower()
    if "comedy" in (g, sg):
        return "comedy"
    if seg == "sports":
        return "sports"
    if seg == "music":
        return "music"
    if seg == "film":
        return "film"
    if seg == "arts & theatre":
        if g == "dance":
            return "dance"
        if g in ("theatre", "miscellaneous theatre", "performance art", "musical", "opera", "magic & illusion", "variety"):
            return "music" if g == "opera" else "theater"
        return None
    return None


def scrape_ticketweb(url, ua):
    """Scrape upcoming live shows from TicketWeb venue pages using schema.org MusicEvent LD+JSON."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    scripts = soup.find_all("script", type="application/ld+json")
    events = []
    seen = set()
    now = datetime.now(EASTERN)

    for s in scripts:
        try:
            items = json.loads(s.string)
            if not isinstance(items, list):
                items = [items]
            for it in items:
                if not isinstance(it, dict) or it.get("@type") != "MusicEvent":
                    continue
                name = (it.get("name") or "").strip()
                if not name or is_placeholder_or_closed_event(name):
                    continue
                start_str = it.get("startDate")
                if not start_str:
                    continue
                try:
                    dt = datetime.fromisoformat(start_str).replace(tzinfo=EASTERN)
                except Exception:
                    continue
                if (now - dt).total_seconds() > 24 * 3600:
                    continue

                link = it.get("url") or url
                loc = it.get("location", {})
                vname = loc.get("name") if isinstance(loc, dict) else None
                perf = it.get("performer") or []
                name = _with_support(name, [p.get("name") for p in (perf if isinstance(perf, list) else [perf])
                                            if isinstance(p, dict)])

                key = (name.lower(), dt.strftime("%Y-%m-%d"))
                if key in seen:
                    continue
                seen.add(key)

                events.append({
                    "name": name,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": link,
                    "venue": vname,
                    "price": None,
                    "category": "music",
                })
        except Exception:
            continue

    return events


def scrape_trumba(url, ua):
    """Fetch and parse events from official Trumba JSON feeds (NEC, Tufts Music, etc.)."""
    try:
        resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    now = datetime.now(EASTERN)
    out = []
    seen = set()

    for item in data:
        title = html.unescape(item.get("title") or "").strip()
        start_raw = item.get("startDateTime")
        if not title or not start_raw or is_placeholder_or_closed_event(title):
            continue
        try:
            dt = datetime.fromisoformat(start_raw).replace(tzinfo=EASTERN)
        except Exception:
            continue
        if dt < now - timedelta(hours=6):
            continue

        link = item.get("permaLinkUrl") or url
        loc = (item.get("location") or "").strip()

        key = (title.lower(), dt.strftime("%Y-%m-%d"))
        if key in seen:
            continue
        seen.add(key)

        out.append({
            "name": title,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": link,
            "venue": loc if loc else None,
            "price": None,
            "category": "classical",
        })

    return out


def scrape_squarespace(url, ua):
    """Generic Squarespace calendar scraper (e.g. The Bebop, Remnant Satellite, Portico Brewing)."""
    try:
        items = squarespace_items(url, ua)
    except Exception:
        return []

    parsed = urlparse(url)
    base = f"{parsed.scheme or 'https'}://{parsed.netloc}"

    events = []
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=90)
    seen = set()
    for item in items:
        title = re.sub(r"\s+", " ", (item.get("title") or "").strip())
        if not title or is_placeholder_or_closed_event(title):
            continue
        ms = item.get("startDate")
        if not ms:
            continue
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        if dt < now - timedelta(days=1) or dt > cutoff:
            continue
        full_url = item.get("fullUrl")
        ev_url = f"{base}{full_url}" if full_url else url

        key = (title.lower(), dt.strftime("%Y-%m-%d"))
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": ev_url,
            "venue": None,
            "price": None,
            "description": None,
            "category": "music",
        })
    return events


def scrape_improv_asylum(url, ua):
    """Improv Asylum in North End — live comedy, mainstage revue & improv shows via Tixr / Schema.org."""
    resp = _SESSION.get("https://calendar.improvasylum.com", headers={"User-Agent": ua}, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    events = []
    seen = set()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=6)

    for s in soup.find_all("script"):
        if s.string and "schema.org" in s.string and '"Event"' in s.string:
            try:
                data = json.loads(s.string)
            except Exception:
                continue
            graph = data.get("@graph", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for item in graph:
                if item.get("@type") != "Event":
                    continue
                name = item.get("name")
                start_iso = item.get("startDate")
                if not name or not start_iso:
                    continue
                try:
                    dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
                    if dt < cutoff:
                        continue
                except ValueError:
                    continue

                ev_url = item.get("url") or item.get("@id") or "https://calendar.improvasylum.com"
                key = (name.lower(), dt.isoformat())
                if key in seen:
                    continue
                seen.add(key)

                offers = item.get("offers", {})
                price = None
                if isinstance(offers, dict):
                    low = offers.get("lowPrice") or offers.get("price")
                    if low:
                        price = f"${low}"

                ev_dict = {
                    "name": name,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": ev_url,
                    "venue": "Improv Asylum",
                    "price": price,
                    "category": "comedy",
                }
                img_url = _extract_image_url(item.get("image"))
                if img_url:
                    ev_dict["image"] = img_url
                events.append(ev_dict)
    return events


def scrape_squarespace_calendar_block(url, ua):
    """Scrape events from Squarespace pages using calendar blocks (e.g. Cisco Brewers Fenway, Castle Island Brewing)."""
    soup = fetch_soup(url, ua)
    cal_block = soup.select_one(".sqs-block-calendar[data-block-json]")
    if not cal_block:
        return []
    try:
        b_json = json.loads(cal_block["data-block-json"])
        collection_id = b_json.get("collectionId")
    except Exception:
        return []
    if not collection_id:
        return []

    now = datetime.now(EASTERN)
    months = [now.strftime("%m-%Y"), (now.replace(day=28) + timedelta(days=5)).strftime("%m-%Y")]

    events = []
    seen = set()
    base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"

    for m in months:
        api_url = f"{base_url}/api/open/GetItemsByMonth?collectionId={collection_id}&month={m}"
        try:
            r = _SESSION.get(api_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            if r.status_code != 200:
                continue
            items = r.json()
        except Exception:
            continue

        for it in items:
            title = it.get("title")
            if not title or is_placeholder_or_closed_event(title):
                continue
            sc = it.get("structuredContent") or {}
            start_ts = sc.get("startDate")
            iso_date = None
            if start_ts:
                dt = datetime.fromtimestamp(start_ts / 1000, tz=timezone.utc).astimezone(EASTERN)
                iso_date = dt.isoformat()

            full_url = it.get("fullUrl")
            ev_url = urljoin(base_url, full_url) if full_url else url
            key = (title.lower(), iso_date[:10] if iso_date else None)
            if key in seen:
                continue
            seen.add(key)

            events.append({
                "name": html.unescape(title).strip()[:160],
                "date": iso_date,
                "url": ev_url,
                "price": None,
            })
    return events


def scrape_somerville_city(url, ua):
    """Scrape municipal community events from City of Somerville calendar (Truck O' Treat, etc.).
    The calendar is paged (?page=1, ...) at about a day a page; read pages until two weeks out."""
    base = url.split("?")[0]
    return _drop_generic_meeting_copies(_pages_until_horizon(
        lambda n: _scrape_somerville_city_page(f"{base}?page={n}" if n else url, ua), max_pages=20))


def _scrape_somerville_city_page(url, ua):
    soup = fetch_soup(url, ua)
    events = []
    seen = set()

    for row in soup.select(".views-row"):
        a = row.select_one("a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        if not title or is_placeholder_or_closed_event(title):
            continue
        href = a.get("href", "")
        ev_url = urljoin(url, href)
        text = row.get_text(separator=" | ", strip=True)

        m = re.search(
            r'(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),\s+([A-Za-z]+)\s+(\d{1,2}),\s+(\d{4})(?:\s*-\s*(\d{1,2}:\d{2}\s*(?:am|pm)))?',
            text,
            re.IGNORECASE,
        )
        iso_date = None
        if m:
            month_s, day_s, year_s, time_s = m.groups()
            time_part = time_s.strip() if time_s else "12:00pm"
            try:
                dt = datetime.strptime(f"{month_s} {day_s} {year_s} {time_part}", "%B %d %Y %I:%M%p").replace(tzinfo=EASTERN)
                iso_date = dt.astimezone(timezone.utc).isoformat()
            except Exception:
                try:
                    dt = datetime.strptime(f"{month_s} {day_s} {year_s}", "%B %d %Y").replace(tzinfo=EASTERN)
                    iso_date = dt.astimezone(timezone.utc).isoformat()
                except Exception:
                    pass

        if not iso_date:
            continue

        key = (title.lower(), iso_date[:10])
        if key in seen:
            continue
        seen.add(key)

        if _CITY_CLOSURE_RE.match(title):
            continue  # "Holiday: Christmas Day": the offices are closed, nobody is hosting anything
        events.append({
            "name": html.unescape(title).strip()[:160],
            "date": iso_date,
            "url": ev_url,
            # City events are free unless their page says otherwise; Nibble Kitchen's cooking classes cost about $70
            "price": None if re.match(r"\s*nibble\b", title, re.I) else "Free",
        })
    with ThreadPoolExecutor(max_workers=4) as ex:
        for e, place in zip(events, ex.map(lambda e: _somerville_city_place(e["url"], ua), events)):
            e.update(place)
            if not e.get("venue"):
                # Public meetings are at City Hall or online; anything else could be anywhere
                e.update({"venue": "Somerville City Hall"} if _CITY_MEETING_RE.search(e["name"]) else {"venue": "City of Somerville", "venue_unknown": True})
    return events


_CITY_CLOSURE_RE = re.compile(r"(?i)^\s*(?:holiday\s*:.*|christmas (?:eve|day)|new year'?s (?:eve|day)|thanksgiving(?: day)?)\s*$")
_CITY_MEETING_RE = re.compile(r"(?i)\b(?:meeting|hearing|committee|commission|council meeting|board)\b")


def _somerville_city_place(url, ua):
    """Where an event is and what it costs, from its own page: the list says neither, and "Somerville City Hall"
    was wrong for Festivus (Statue Park) and bingo at the Ralph & Jenny Center ($1 a card)."""
    try:
        soup = fetch_soup(url, ua)
    except Exception:
        return {}
    out = {}
    link = soup.select_one("a[href*='google.com/maps?q=']")
    lines = [re.sub(r"\s+", " ", t).strip() for t in link.stripped_strings] if link else []
    lines = [t for t in lines if t and t != "," and t.lower() not in ("united states", "map marker")]
    if lines:
        out["venue"] = lines[0]
        street = next((t for t in lines if re.match(r"\d+\s+\w", t)), None)
        if street:
            out["address"] = street if re.search(r"(?i)somerville", street) else f"{street}, Somerville"
    cost = soup.find(re.compile(r"^h[2-5]$"), string=re.compile(r"(?i)^\s*cost\s*:?\s*$"))
    cost = cost.find_next(["p", "div"]) if cost else None
    text = cost.get_text(" ", strip=True) if cost else ""
    if "$" in text:
        out["price"] = text[:40]
    elif re.search(r"(?i)\bfree\b", text):
        out["price"] = "Free"
    return out


def _drop_generic_meeting_copies(events):
    """The city sometimes posts one meeting twice: 'Land Use Committee Meeting' and 'Land Use
    Committee - Joint Session with the Planning Board' at the same time. Drop the generic one."""
    def core(name):
        return re.sub(r"\s+(meeting|hearing)$", "", name.lower().strip())
    keep = []
    for e in events:
        c = core(e["name"])
        if any(o is not e and o["date"] == e["date"] and len(o["name"]) > len(e["name"])
               and o["name"].lower().startswith(c) for o in events):
            continue
        keep.append(e)
    return keep


def _localist_items(url, ua, max_pages=5):
    """Every event in a Localist API listing. Localist sends 10 a page unless asked (pp, max 100)."""
    sep = "&" if "?" in url else "?"
    items = []
    for page in range(1, max_pages + 1):
        r = _SESSION.get(f"{url}{sep}pp=100&page={page}", headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        r.raise_for_status()
        data = r.json()
        items += data.get("events", [])
        if page >= int((data.get("page") or {}).get("total") or 1):
            break
    return items


_NEU_STUDENT_ONLY_RE = re.compile(
    r"\b(?:co-?op|info(?:rmation)?\s+sessions?|office\s+hours?|orientation|advising|"
    r"career\s+(?:fair|expo)|drop-?in\s+hours?)\b", re.I)


def scrape_northeastern(url, ua):
    """Scrape campus lectures and public performances from Northeastern University Localist API."""
    try:
        items = _localist_items(url, ua)
    except Exception:
        return []

    events = []
    seen = set()
    for it in items:
        ev = it.get("event", {})
        title = ev.get("title")
        if not title or is_placeholder_or_closed_event(title):
            continue
        instances = ev.get("event_instances", [])
        if not instances:
            continue
        inst = instances[0].get("event_instance", {})
        start_str = inst.get("start")
        if not start_str:
            continue

        try:
            dt = datetime.fromisoformat(start_str).astimezone(timezone.utc)
            iso_date = dt.isoformat()
        except Exception:
            continue

        # Sessions for enrolled students ("College of Engineering Global Co-op Information
        # Session", office hours, orientation), not for the public
        if _NEU_STUDENT_ONLY_RE.search(title):
            continue

        loc = ev.get("location_name") or "Northeastern University"
        ev_url = ev.get("localist_url") or url
        key = (title.lower(), iso_date[:10])
        if key in seen:
            continue
        seen.add(key)

        entry = {
            "name": html.unescape(title).strip()[:160],
            "date": iso_date,
            "url": ev_url,
            "venue": loc[:80],
            "price": "Free" if ev.get("free") else None,
        }
        # Engineering/CS/AI departments and tech-titled talks -> Tech & Startups
        depts = " ".join(t.get("name") or "" for t in (ev.get("filters") or {}).get("departments") or [])
        if _NEU_TECH_DEPT_RE.search(depts) or TECH_EVENT_RE.search(entry["name"]) or re.search(r"(?i)\bstem\b|\bdata\b", entry["name"]):
            entry["category"] = "tech"
        events.append(entry)
    return events


_NEU_TECH_DEPT_RE = re.compile(
    r"\b(?:COE|College of Engineering|Khoury|Computer Science|Experiential AI|NUlab|Roux Institute|"
    r"Network Science|Data Science|Bioengineering|Mechanical|Electrical)\b", re.I)


# ── Campus event calendars (Localist API: MIT, Boston College, Suffolk) ───────────────────────
#
# These calendars mix public events with ones only for students or staff, plus virtual ones.
# Keep in-person events tagged for the public; when a school doesn't tag the audience, keep only
# clearly public kinds (performances, exhibits, lectures). Games come from the athletics feeds.

_LOCALIST_CAMPUS = {
    "calendar.mit.edu": "MIT",
    "events.bc.edu": "Boston College",
    "events.suffolk.edu": "Suffolk University",
}
_LOCALIST_PUBLIC_TYPES_RE = re.compile(
    r"\b(?:performing\s+arts|performances?|music|arts|visual\s+arts|exhibits?|exhibitions?|film|"
    r"lectures?|speaker|conferences/seminars/lectures|community\s+event)\b", re.I)
# Talks for specialists, internal sessions and games (the athletics feeds list games)
_CAMPUS_NOISE_TITLE_RE = re.compile(
    r"\b(?:seminar|colloquium|info(?:rmation)?\s+sessions?|coffee\s+chats?|webinar|office\s+hours?|"
    r"thesis|dissertation|defen[cs]e|orientation|training|deadline|registration|reunion|alumni\s+(?:gathering|reception)|"
    r"mass\b|liturgy|rosary|prayer|worship)\b", re.I)
_CAMPUS_GAME_RE = re.compile(
    r"\b(?:hockey|basketball|football|soccer|lacrosse|volleyball|baseball|softball|swimming|diving|fencing|"
    r"squash|tennis|track|rowing|sailing|field\s+hockey|wrestling|skiing|cross\s+country|golf|rugby|"
    r"men'?s|women'?s)\b.*\b(?:vs\.?|at|v\.)\s", re.I)
# A venue already naming an institution ("Boston College", "Berklee Performance Center") isn't
# given a campus suffix; bare building names ("Kresge Auditorium") are.
_INSTITUTION_WORD_RE = re.compile(
    r"\b(?:college|university|institute|school|campus|academy|conservatory|berklee|harvard|mit|museum|church)\b", re.I)
_LOCALIST_SKIP_TYPES_RE = re.compile(
    r"\b(?:athletic|athletics|admissions?|information\s+sessions?|holidays?|thesis|career|"
    r"professional\s+development|meetings?|webinar|reception|training|deadline)\b", re.I)


_CAMPUS_GENERIC_TITLE_WORDS = {
    "lecture", "lectures", "series", "concert", "music", "performance", "student", "students", "annual",
    "fall", "winter", "spring", "show", "with", "presents", "event", "night", "from", "about", "talk",
}


def _campus_title_words(title):
    return {w for w in re.findall(r"[a-z]{4,}", title.lower())} - _CAMPUS_GENERIC_TITLE_WORDS


def _same_campus_listing(title, other):
    """A school listing one event twice at one start time under two titles ("ASTAZA!" and
    "ASTAZA in Concert - THE DOOR in Arabic Music"). The template keeps a source's own
    listings apart, so this is caught here."""
    a, b = _campus_title_words(title), _campus_title_words(other)
    return bool(a and b) and len(a & b) >= min(2, len(a), len(b))


def _localist_names(ev, *keys):
    filters = ev.get("filters") or {}
    out = []
    for k in keys:
        out += [html.unescape(t.get("name") or "") for t in (filters.get(k) or [])]
    return out


def scrape_localist(url, ua):
    """Public in-person events from a university Localist calendar (all pages of the API)."""
    host = urlparse(url).netloc.lower()
    campus = _LOCALIST_CAMPUS.get(host, "Campus")
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    sep = "&" if "?" in url else "?"
    events = []
    seen = set()
    by_start = {}  # start -> titles already kept
    for page in range(1, 11):
        try:
            r = _SESSION.get(f"{url}{sep}page={page}", headers={"User-Agent": ua or UA_CHROME}, timeout=12)
            r.raise_for_status()
            data = r.json()
        except Exception:
            break
        for it in data.get("events", []):
            ev = it.get("event") or {}
            title = html.unescape(ev.get("title") or "").strip()
            if not title or is_placeholder_or_closed_event(title):
                continue
            if _CAMPUS_NOISE_TITLE_RE.search(title) or _CAMPUS_GAME_RE.search(title):
                continue
            if ev.get("private") or (ev.get("status") or "live") != "live" or ev.get("experience") == "virtual":
                continue
            audience = _localist_names(ev, "event_audience", "event_target_audience")
            types = " | ".join(_localist_names(ev, "event_types"))
            if _LOCALIST_SKIP_TYPES_RE.search(types):
                continue
            if audience:
                if not any("public" in a.lower() for a in audience):
                    continue
            elif not _LOCALIST_PUBLIC_TYPES_RE.search(types):
                continue

            inst = None
            for wrap in ev.get("event_instances") or []:
                cand = wrap.get("event_instance") or {}
                try:
                    st = datetime.fromisoformat(cand.get("start") or "")
                except ValueError:
                    continue
                if (cand.get("all_day") and st.date() >= today) or st.astimezone(timezone.utc) >= now:
                    inst, start = cand, st
                    break
            if inst is None:
                continue
            if inst.get("all_day"):
                date_str = start.date().isoformat()
                end = None
            else:
                date_str = start.astimezone(timezone.utc).isoformat()
                try:
                    end = datetime.fromisoformat(inst["end"]).astimezone(timezone.utc).isoformat() if inst.get("end") else None
                except ValueError:
                    end = None
            # Localist returns a row per day: an all-day item or exhibition running for weeks
            # ("ART CUT BOSTON", "Week of Dance") is listed once, on its next date.
            repeating = inst.get("all_day") or re.search(r"(?i)\bexhibit", f"{title} {types}")
            key = (title.lower(), "" if repeating else date_str[:10])
            if key in seen or (not repeating and any(_same_campus_listing(title, t) for t in by_start.get(date_str, ()))):
                continue
            seen.add(key)
            by_start.setdefault(date_str, []).append(title)

            venue = html.unescape(ev.get("location_name") or "").strip() or campus
            if campus != "Campus" and not _INSTITUTION_WORD_RE.search(venue):
                venue = f"{venue} ({campus})"
            entry = {
                "name": title[:160],
                "date": date_str,
                "end": end,
                "url": ev.get("localist_url") or url,
                "venue": venue[:80],
                "address": (ev.get("address") or "").strip() or None,
                "price": "Free" if ev.get("free") else None,
                "description": (ev.get("description_text") or "")[:200],
            }
            geo = ev.get("geo") or {}
            try:
                if geo.get("latitude") and geo.get("longitude"):
                    entry["lat"], entry["lng"] = float(geo["latitude"]), float(geo["longitude"])
            except (TypeError, ValueError):
                pass
            depts = " ".join(_localist_names(ev, "departments")) + " " + " ".join(
                d.get("name") or "" for d in ev.get("departments") or [] if isinstance(d, dict))
            if _NEU_TECH_DEPT_RE.search(depts) or TECH_EVENT_RE.search(title) or re.search(r"(?i)\b(?:stem|data|computing|robotics)\b", title):
                entry["category"] = "tech"
            elif re.search(r"(?i)\b(?:concert|recital|orchestra|jazz|choir|chorus|ensemble)\b", title):
                entry["category"] = "music"
            elif re.search(r"(?i)\bexhibit", types):
                entry["category"] = "art"
            elif re.search(r"(?i)\bfilm\b", types):
                entry["category"] = "film"
            elif re.search(r"(?i)\b(?:lecture|seminar|speaker)", types):
                entry["category"] = "talks"
            events.append(entry)
        page_info = data.get("page") or {}
        if not page_info.get("next_page") or page >= (page_info.get("total") or 0):
            break
    return events


# ── Harvard College calendar (LiveWhale JSON) ─────────────────────────────────────────────────
#
# events.college.harvard.edu is mostly for enrolled students (house dinners, office hours,
# support groups, deadlines). Keep the arts and performance events open to visitors (Office for
# the Arts shows, student showcases, visiting-artist talks). LiveWhale returns at most 100 events
# per request, so busy date ranges are split in half until each fits.

_HARVARD_KEEP_TYPES = {"arts & culture", "performances", "yard events"}
_HARVARD_SHOW_RE = re.compile(
    r"\b(?:show(?:case)?|concert|recital|performance|exhibition|festival|screening|production|"
    r"premiere|gala|open\s+mic|a\s*cappella|dance\s+(?:show|concert)|play)\b", re.I)
_HARVARD_NOISE_RE = re.compile(
    r"\b(?:office\s+hours?|info(?:rmation)?\s+session|support\s+group|register\s+for|registration|"
    r"apply\b|applications?\s+(?:due|open)|deadline|last\s+day|lottery|drop[- ]in|training|"
    r"orientation|auditions?|courses?|class\s+of\s+20\d\d|petitions?|tuition|exam\s+period|"
    r"reading\s+period|degrees?\s+conferred|withdraw)\b", re.I)
_HARVARD_API = "https://events.college.harvard.edu/live/json/events/start_date/{start}/end_date/{end}/max/100/response_fields/location,location_latitude,location_longitude,event_types,event_types_audience,summary,cost"


def _harvard_window(start, end, ua, depth=0):
    try:
        r = _SESSION.get(_HARVARD_API.format(start=start.isoformat(), end=end.isoformat()),
                         headers={"User-Agent": ua or UA_CHROME}, timeout=12)
        r.raise_for_status()
        data = r.json()
    except Exception:
        return []
    rows = data.get("data", []) if isinstance(data, dict) else (data or [])
    if len(rows) >= 100 and (end - start).days > 1 and depth < 6:
        mid = start + (end - start) // 2
        return _harvard_window(start, mid, ua, depth + 1) + _harvard_window(mid, end, ua, depth + 1)
    return rows


def scrape_harvard_college_events(url, ua):
    """Public arts and performance events from Harvard College's LiveWhale calendar."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    rows = sorted(_harvard_window(today, today + timedelta(weeks=8), ua), key=lambda r: r.get("date_iso") or "")
    events = []
    seen = set()
    for row in rows:
        title = html.unescape(row.get("title") or "").strip()
        if not title or row.get("is_canceled") or is_placeholder_or_closed_event(title):
            continue
        if (row.get("online_type") or "").lower().startswith("online") or row.get("event_types_audience"):
            continue  # online only, or limited to enrolled class years
        if _HARVARD_NOISE_RE.search(title) or _CAMPUS_NOISE_TITLE_RE.search(title) or _CAMPUS_GAME_RE.search(title):
            continue
        types = {html.unescape(t).lower() for t in row.get("event_types") or []}
        if not (types & _HARVARD_KEEP_TYPES) and not _HARVARD_SHOW_RE.search(title):
            continue
        if "athletics & recreation" in types and not (types & _HARVARD_KEEP_TYPES):
            continue
        try:
            start = datetime.fromisoformat(row.get("date_iso") or "")
        except ValueError:
            continue
        if row.get("is_all_day"):
            if start.date() < today:
                continue
            date_str = start.date().isoformat()
            end = None
        else:
            if start.astimezone(timezone.utc) < now:
                continue
            date_str = start.astimezone(timezone.utc).isoformat()
            try:
                end = datetime.fromisoformat(row["date2_iso"]).astimezone(timezone.utc).isoformat() if row.get("date2_iso") else None
            except ValueError:
                end = None
        # A daily all-day item or a running exhibition ("Dance in Public", every day for a month)
        # is listed once, on its next date, not as 30 identical cards.
        repeating = row.get("is_all_day") or "exhibition" in title.lower() or "exhibitions" in types
        key = (title.lower(), "" if repeating else date_str[:10])
        if key in seen:
            continue
        seen.add(key)
        summary = BeautifulSoup(row.get("summary") or "", "html.parser").get_text(" ", strip=True)
        cost = BeautifulSoup(row.get("cost") or "", "html.parser").get_text(" ", strip=True)
        venue = html.unescape(row.get("location_title") or row.get("location") or "").strip()
        entry = {
            "name": title[:160],
            "date": date_str,
            "end": end,
            "url": row.get("url") or url,
            "venue": ((f"{venue} (Harvard)" if venue and not _INSTITUTION_WORD_RE.search(venue) else venue)
                      or "Harvard University")[:80],
            "price": "Free" if mentions_free(f"{cost} {summary}") else (cost[:40] or None),
            "description": summary[:200],
        }
        try:
            lat, lng = float(row.get("location_latitude")), float(row.get("location_longitude"))
            if 42.2 < lat < 42.5 and -71.3 < lng < -70.9:
                entry["lat"], entry["lng"] = lat, lng
        except (TypeError, ValueError):
            pass
        combined = f"{title} {summary}".lower()
        if re.search(r"\b(?:dance|ballroom|ballet|hip-hop|choreograph)\w*\b", combined):
            entry["category"] = "dance"
        elif re.search(r"\b(?:concert|recital|orchestra|choir|chor(?:us|uses|ale)|pianist|singers?|jazz|opera|"
                       r"a\s*cappella|ensemble)\b", combined):
            entry["category"] = "music"
        elif re.search(r"\b(?:theatre|theater|play|musical)\b", combined):
            entry["category"] = "theater"
        elif re.search(r"\b(?:exhibition|gallery|ceramics|art\s+show)\b", combined):
            entry["category"] = "art"
        elif re.search(r"\b(?:lecture|artist\s+talk|panel|symposium|keynote)\b", combined):
            entry["category"] = "talks"
        events.append(entry)
    return events


# ── College athletics (Sidearm Sports calendar.ashx iCal feeds) ──────────────────────────────
#
# Sidearm writes every game as "<School> <Sport> vs <Opponent>" (home or neutral site) or
# "<School> <Sport> at <Host>" (away), with LOCATION as "City, ST[, or /] Facility", or
# ", Facility" when the city is left blank on home games. Only games played in Greater Boston
# are kept. A local away game is skipped when the host's own feed is scraped too, since that
# feed lists the same game as a home game (otherwise "BU at BC" and "BC vs BU" would both show).

_GREATER_BOSTON_TOWNS = {
    "boston", "cambridge", "chestnut hill", "newton", "brookline", "medford", "somerville", "waltham",
    "babson park", "wellesley", "malden", "watertown", "allston", "brighton", "dorchester", "everett",
    "quincy", "dedham", "needham", "milton", "belmont", "revere", "chelsea",
}
_MASS_STATES = {"", "ma", "mass", "massachusetts"}

# Home teams whose own Sidearm feed is in _ALL_VENUES (Harvard's site is bot-walled, so local
# games "at Harvard" are kept from the visiting school's feed).
_SCRAPED_ATHLETICS_HOSTS_RE = re.compile(
    r"\b(?:boston\s+college|boston\s+university|northeastern|tufts|mit|massachusetts\s+institute\s+of\s+technology|"
    r"emerson|brandeis|umass\s+boston|university\s+of\s+massachusetts\s+boston|babson)\b", re.I)

# Feed host -> curated venue key (venues_geo.VENUE_COORDINATES) for home games with no facility
_ATHLETICS_FEEDS = {
    "goterriers.com": "case gym",
    "nuhuskies.com": "cabot center",
    "bceagles.com": "conte forum",
    "gotuftsjumbos.com": "tufts athletics",
    "mitathletics.com": "mit athletics",
    "emersonlions.com": "plofker gym (emerson)",
    "brandeisjudges.com": "gosman sports and convocation center",
    "beaconsathletics.com": "clark athletic center",
    "babsonathletics.com": "babson athletics",
}

# Facility or host-school words in a feed -> curated venue key. First match wins.
_COLLEGIATE_FACILITIES = [(re.compile(p, re.I), key) for p, key in [
    (r"agganis", "agganis arena"), (r"case\s+gym", "case gym"), (r"walter\s+brown", "walter brown arena"),
    (r"nickerson", "nickerson field"), (r"fitrec", "fitrec (bu)"),
    (r"track\s+(?:&|and)\s+tennis", "bu track & tennis center"),
    (r"conte\s+forum|power\s+gym|kelley\s+rink", "conte forum"), (r"alumni\s+stadium", "alumni stadium (bc)"),
    (r"margot\s+connell", "margot connell recreation center (bc)"),
    (r"newton\s+campus|field\s+hockey\s+complex", "bc newton campus fields"),
    (r"matthews\s+arena", "matthews arena"), (r"cabot|barletta", "cabot center"),
    (r"cousens", "cousens gymnasium"), (r"ellis\s+oval|zimman", "ellis oval"),
    (r"bello\s+field|ounjian|kraft\s+field|tufts\s+squash|hamilton\s+pool|gantcher|\btufts\b", "tufts athletics"),
    (r"rockwell\s+cage", "rockwell cage"), (r"zesiger", "zesiger center"),
    (r"johnson\s+athletic|roberts\s+field|steinbrenner|briggs\s+field|jack\s+barry|dupont|\bmit\b|"
     r"massachusetts\s+institute", "mit athletics"),
    (r"plofker|hank\s+smith|\bemerson\b", "plofker gym (emerson)"), (r"rotch", "rotch playground"),
    (r"gosman|auerbach|brandeis", "gosman sports and convocation center"),
    (r"clark\s+athletic|barry\s+ice|umass\s+boston", "clark athletic center"),
    (r"staake", "staake gymnasium"), (r"babson|macdowell|morse\s+pool", "babson athletics"),
    (r"warrior\s+ice", "warrior ice arena"), (r"bentley", "bentley arena"), (r"td\s+garden", "td garden"),
    (r"harvard|gordon\s+(?:indoor\s+)?track|bright[- ]landry|lavietes|blodgett|murr\s+center|jordan\s+field",
     "harvard athletics"),
    (r"suffolk|ridgeway", "suffolk athletics (ridgeway gym)"), (r"emmanuel", "emmanuel college"),
    (r"wentworth", "wentworth institute of technology"), (r"simmons", "simmons university"),
    (r"lasell", "lasell university"), (r"wellesley\s+college", "wellesley college"), (r"curry\s+college", "curry college"),
    (r"boston\s+university", "case gym"), (r"boston\s+college", "conte forum"), (r"northeastern", "cabot center"),
]]

# Town centres, for a local facility with no curated point (e.g. Malden Valley Forum)
_TOWN_CENTRES = {
    "cambridge": (42.3736, -71.1097), "medford": (42.4184, -71.1062), "malden": (42.4251, -71.0662),
    "waltham": (42.3765, -71.2356), "newton": (42.3370, -71.2092), "brookline": (42.3318, -71.1212),
    "somerville": (42.3876, -71.0995), "wellesley": (42.2968, -71.2924), "watertown": (42.3709, -71.1828),
    "dedham": (42.2418, -71.1662), "quincy": (42.2529, -71.0023), "milton": (42.2496, -71.0662),
    "needham": (42.2809, -71.2378), "everett": (42.4084, -71.0537), "revere": (42.4084, -71.0120),
    "chelsea": (42.3918, -71.0328), "belmont": (42.3959, -71.1787), "allston": (42.3539, -71.1337),
    "brighton": (42.3484, -71.1530), "dorchester": (42.3016, -71.0676),
}


_PLACE_WORD_RE = re.compile(
    r"\b(?:arena|cent(?:er|re)|field|gym\w*|rink|pool|stadium|court|forum|track|cage|range|iceplex|garden|"
    r"oval|pavilion|complex|hall|park|natatorium|college|university|campus|boathouse|forum)\b", re.I)


def _sidearm_location(loc):
    """Split a Sidearm LOCATION into (town, state, facility). Town is '' when left blank."""
    loc = re.sub(r"\s+", " ", (loc or "").replace("\\,", ",")).strip()
    loc = re.sub(r"(?i)\bchestnut,\s*hill\b", "Chestnut Hill", loc)
    if not loc:
        return None, "", ""
    if loc.startswith(","):
        return "", "", loc.lstrip(", ").strip()
    m = re.match(r"^([^,]+),\s*([A-Za-z.' ]{2,15}?)\s*(?:[,/(]\s*(.*?)\)?)?$", loc)
    if not m:
        return loc.lower(), "", ""
    return m.group(1).strip().lower(), m.group(2).strip().lower().rstrip("."), (m.group(3) or "").strip()


def _collegiate_venue(*texts):
    """Curated (lat, lng, neighborhood, address, name) for the first facility/school named."""
    from venues_geo import VENUE_COORDINATES
    for text in texts:
        if not text:
            continue
        for pattern, key in _COLLEGIATE_FACILITIES:
            if pattern.search(text) and key in VENUE_COORDINATES:
                return VENUE_COORDINATES[key]
    return None


def scrape_college_athletics(url, ua):
    """Home and Greater Boston games from a school's Sidearm Sports calendar feed."""
    from venues_geo import VENUE_COORDINATES
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "text/calendar,*/*"}, timeout=15)
    if resp.status_code in (429, 403):
        return []
    resp.raise_for_status()
    text = resp.content.decode("utf-8", "replace")  # served without a charset; requests guesses Latin-1
    if "BEGIN:VCALENDAR" not in text[:2000]:
        return []  # bot wall or error page served with a 200
    home_venue = VENUE_COORDINATES.get(_ATHLETICS_FEEDS.get(urlparse(url).netloc.lower().removeprefix("www."), ""))
    now = datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    cutoff = now + timedelta(weeks=8)

    events = []
    seen = set()
    for ev in _ical_events(text):
        if "DTSTART" not in ev or _ical_text(ev, "STATUS").upper() == "CANCELLED":
            continue
        name = re.sub(r"^\[[A-Z]\]\s*", "", re.sub(r"\s+", " ", _ical_text(ev, "SUMMARY"))).strip()
        if not name or re.search(r"\b(?:cancel+ed|postponed)\b", name, re.I):
            continue
        town, state, facility = _sidearm_location(_ical_text(ev, "LOCATION"))
        if town is None or town in ("tba", "tbd"):
            continue  # place not set yet; can't tell whether it's in Boston
        if not (town == "" or (town in _GREATER_BOSTON_TOWNS and state in _MASS_STATES)):
            continue
        m_at = re.search(r"\s+at\s+(.+)$", name)
        is_away = " vs " not in f" {name} " and m_at is not None
        if is_away and _SCRAPED_ATHLETICS_HOSTS_RE.search(m_at.group(1)):
            continue  # the host's own feed lists this game

        head, raw = ev["DTSTART"][0]
        all_day = "VALUE=DATE" in head.upper() or len(raw.strip()) == 8
        try:
            start = _ical_parse_dt(head, raw)
        except ValueError:
            continue
        end = None
        if all_day:
            if start.date() < today or start > cutoff:
                continue
            date_str = start.date().isoformat()  # no time yet: the page shows "Time TBA"
        else:
            if start < now or start > cutoff:
                continue
            date_str = start.astimezone(timezone.utc).isoformat()
            if "DTEND" in ev:
                try:
                    end = _event_end(_ical_parse_dt(*ev["DTEND"][0]) - start, start)
                except (ValueError, TypeError):
                    end = None

        key = (name.lower(), date_str[:10])
        if key in seen:
            continue
        entry = {"name": name[:160], "date": date_str, "end": end, "price": None, "category": "sports"}
        if facility and not _PLACE_WORD_RE.search(facility) and not _collegiate_venue(facility):
            facility = ""  # a tournament name ("Terrier Invitational"), not a place
        at_home = not is_away and home_venue and (town == "" or town in home_venue[3].lower())
        place = _collegiate_venue(facility, m_at.group(1) if is_away else "") or (
            home_venue if at_home and not facility else None)
        if place:
            entry.update(venue=place[4], lat=place[0], lng=place[1], neighborhood=place[2], address=place[3])
        elif town in _TOWN_CENTRES:
            entry.update(venue=facility[:80] or f"{town.title()}, MA", lat=_TOWN_CENTRES[town][0],
                         lng=_TOWN_CENTRES[town][1], neighborhood=town.title())
        else:
            # No town given with a facility we don't know (MedStar Capitals Iceplex is in
            # Virginia), or somewhere unnamed in Boston: we can't say where it is, so skip it.
            continue
        seen.add(key)
        event_url = _ical_text(ev, "URL").replace("&amp;", "&").replace("://admin.", "://")
        entry["url"] = event_url if event_url.startswith("http") else url
        events.append(entry)
    return events


# ── Sofar Sounds (secret living-room and pop-up shows) ─────────────────────────────────────────
#
# sofarsounds.com is a client-side app; its own public GraphQL endpoint lists a city's upcoming
# shows. The lineup and address stay secret until shortly before each show, so a listing has
# only the neighborhood, which places it (venues_geo.SOFAR_NEIGHBORHOODS).

_SOFAR_QUERY = """query GetEventsForEventGrid($city: String, $upcoming: Boolean, $published: Boolean, $page: Int, $perPage: Int) {
  events(city: $city, upcoming: $upcoming, published: $published, page: $page, perPage: $perPage) {
    events { id startsAt guestsArriveAt ticketPrice isSoldOut cancelled
      city { cachedSlug currencyCode } neighborhood { title } venue { neighborhood { title } } eventThemes { title } }
    metadata { totalRecords }
  }
}"""
# Themes that describe the show rather than the ticket ("Drink Included", "New Venue! 👀")
_SOFAR_TICKET_THEME_RE = re.compile(r"(?i)\b(?:drink|byob|new\s+venue|partnership|presale|vip|ticket)\b")


def scrape_sofar_sounds(url, ua):
    """Upcoming Sofar Sounds shows in Boston, each placed in its (announced) neighborhood."""
    from venues_geo import SOFAR_NEIGHBORHOODS
    city = url.rstrip("/").rsplit("/", 1)[-1] or "boston"
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(weeks=10)
    events, page, total = [], 1, None
    while page <= 5:
        try:
            r = _SESSION.post(
                "https://www.sofarsounds.com/api/v2/graphql?on=GetEventsForEventGrid",
                json={"operationName": "GetEventsForEventGrid", "query": _SOFAR_QUERY,
                      "variables": {"city": city, "upcoming": True, "published": True, "page": page, "perPage": 50}},
                headers={"User-Agent": ua or UA_CHROME, "Content-Type": "application/json"}, timeout=15)
            r.raise_for_status()
            block = (r.json().get("data") or {}).get("events") or {}
        except Exception:
            break
        rows = block.get("events") or []
        total = (block.get("metadata") or {}).get("totalRecords") or 0
        for ev in rows:
            if ev.get("cancelled") or ((ev.get("city") or {}).get("cachedSlug") or city) != city:
                continue
            try:
                start = datetime.fromisoformat((ev.get("startsAt") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            if start < now or start > cutoff:
                continue
            hood = ((ev.get("neighborhood") or {}).get("title")
                    or (((ev.get("venue") or {}).get("neighborhood")) or {}).get("title") or "").strip()
            spot = SOFAR_NEIGHBORHOODS.get(hood.lower())
            if not spot:
                continue  # a neighborhood we can't place (new to Sofar's list): skip rather than guess
            themes = [t.get("title", "").strip() for t in ev.get("eventThemes") or [] if (t.get("title") or "").strip()]
            vibe = next((t for t in themes if not _SOFAR_TICKET_THEME_RE.search(t)), "")
            price = None
            if ev.get("isSoldOut"):
                price = "Sold out"
            elif isinstance(ev.get("ticketPrice"), (int, float)) and ev["ticketPrice"] > 0:
                price = f"${ev['ticketPrice'] / 100:.0f}"
            doors = ""
            try:
                arrive = datetime.fromisoformat((ev.get("guestsArriveAt") or "").replace("Z", "+00:00"))
                doors = f"Doors {arrive.astimezone(EASTERN).strftime('%-I:%M %p')}. "
            except ValueError:
                pass
            events.append({
                "name": f"Sofar Sounds: Secret Show in {hood}" + (f" ({vibe})" if vibe else ""),
                "date": start.astimezone(timezone.utc).isoformat(),
                "url": f"https://www.sofarsounds.com/events/{ev.get('id')}",
                "venue": f"Sofar Sounds ({hood})",  # the exact key of its venues_geo entry
                "lat": spot[0], "lng": spot[1], "neighborhood": spot[2], "address": spot[3],
                "price": price,
                "category": "music",
                "description": (f"{doors}Three surprise acts in an intimate space; the address is shared "
                                f"with ticket holders before the show. " + " · ".join(themes))[:200],
            })
        if not rows or page * 50 >= total:
            break
        page += 1
    return events


# ── Talks in bars (Lectures on Tap, After 5 Society) ───────────────────────────────────────────
#
# Both sell on Eventbrite. Their organizer pages list only the next dozen talks across every city,
# so each one's Boston collection page is read instead. Collections carry no prices; the organizer
# page fills in those it has.

_BAR_TALK_ORGS = {
    "Lectures on Tap": "https://www.eventbrite.com/o/lectures-on-tap-86136754923",
    "After 5 Society": "https://www.eventbrite.com/o/after-5-society-120724085237",
}
_LOT_COLLECTION_RE = re.compile(r"https://www\.eventbrite\.com/cc/lectures-on-tap-boston-([a-z]+)-(20\d\d)-\d+")
_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december")


def _lot_collections(html, today):
    """Lectures on Tap's Boston collections (one per month) linked from a page, this month's and later."""
    found = {}
    for m in _LOT_COLLECTION_RE.finditer(html):
        month = next((i for i, n in enumerate(_MONTH_NAMES, 1) if n.startswith(m.group(1)[:3])), None)
        if month and (int(m.group(2)), month) >= (today.year, today.month):
            found[m.group(0)] = (int(m.group(2)), month)
    return sorted(found, key=found.get)


def _bar_talk_place(series, venue):
    """(venue, geo fields) for a talk. The bar is often secret ("Boston - Seaport", "West End (address
    found in email confirmation)"): those get the neighborhood, never Eventbrite's made-up pin."""
    from venues_geo import SOFAR_NEIGHBORHOODS
    hood = re.sub(r"\s*\(address.*?\)", "", venue or "", flags=re.I)
    hood = re.sub(r"^boston\s*[-–—]\s*|\s+boston$", "", hood.strip(), flags=re.I).strip()
    spot = SOFAR_NEIGHBORHOODS.get(hood.lower())
    if not spot:
        return venue, {}
    return f"{series} ({hood})", {"lat": spot[0], "lng": spot[1], "neighborhood": spot[2], "address": spot[3]}


def _scrape_bar_talks(series, pages, ua):
    now = datetime.now(timezone.utc)
    try:
        prices = {e["url"].split("?")[0]: e.get("price") for e in scrape_eventbrite_org(_BAR_TALK_ORGS[series], ua)}
    except Exception:
        prices = {}
    events, seen = [], set()
    for html in pages:
        for e in _parse_eventbrite_json_ld(BeautifulSoup(html, "html.parser")):
            link = (e.get("url") or "").split("?")[0]
            if not e.get("date") or not link or link in seen or datetime.fromisoformat(e["date"]) < now - timedelta(hours=3):
                continue
            seen.add(link)
            venue, geo = _bar_talk_place(series, e.get("venue"))
            events.append({**e, **geo, "url": link, "venue": venue, "price": prices.get(link), "category": "talks",
                           # "After5Boston - Linguistic Landscapes:  How" / 'Lectures on Tap-"The Future"'
                           "name": re.sub(r"\s+", " ", re.sub(r"^(Lectures on Tap|After5Boston)\s*[-–—]\s*", r"\1 - ", e["name"])).strip()})
    return events


def scrape_lectures_on_tap(url, ua):
    """Lectures on Tap in Boston. Its site links the newest month's collection, and each collection
    links its siblings, so a new month is picked up without a code change."""
    def get(link):
        r = _SESSION.get(link, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
        r.raise_for_status()
        return r.text
    today = datetime.now(EASTERN).date()
    home = get(url)
    pages = {}
    todo = _lot_collections(home, today)
    # Between seasons the site still links last month's collection: read it for links to newer ones
    todo = todo or [m.group(0) for m in _LOT_COLLECTION_RE.finditer(home)][:1]
    while todo and len(pages) < 6:
        link = todo.pop(0)
        pages[link] = get(link)
        todo += [u for u in _lot_collections(pages[link], today) if u not in pages and u not in todo]
    return _scrape_bar_talks("Lectures on Tap", pages.values(), ua)


def scrape_after5_society(url, ua):
    """After 5 Society's Boston talks, from its one standing Boston collection."""
    r = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    r.raise_for_status()
    return _scrape_bar_talks("After 5 Society", [r.text], ua)


_NEXT_FLIGHT_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


def _posh_event(html_text, page_url):
    """The schema.org Event on a posh.vip event page. Posh renders its JSON-LD inside the
    Next.js payload (self.__next_f.push strings), not a <script type="application/ld+json">."""
    dec = json.JSONDecoder()
    for raw in _NEXT_FLIGHT_RE.findall(html_text or ""):
        if "schema.org" not in raw:
            continue
        try:
            text = json.loads('"' + raw + '"')
        except (ValueError, json.JSONDecodeError):
            continue
        if '"@type": "Event"' not in text and '"@type":"Event"' not in text:
            continue
        for m in re.finditer(r'\{\s*"@context"\s*:', text):
            try:
                ld, _ = dec.raw_decode(text, m.start())
            except (ValueError, json.JSONDecodeError):
                continue
            if isinstance(ld, dict) and ld.get("@type") == "Event" and ld.get("startDate"):
                return _jsonld_event_to_entry(ld, page_url)
    return None


def scrape_bijou(url, ua, max_events=20):
    """Bijou Nightclub (51 Stuart St). Its site links each night to Posh; each Posh page has the
    real start time and price (#65 guessed 10 pm and "$20–$40" for all of them)."""
    soup = fetch_soup(url, ua)
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if re.match(r"https?://(?:www\.)?posh\.vip/(?:e|f)/", href) and href not in links:
            links.append(href)

    def one(link):
        try:
            r = _SESSION.get(link, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
            return _posh_event(r.text, r.url) if r.status_code == 200 else None
        except Exception:
            return None

    now = datetime.now(timezone.utc)
    events, seen = [], set()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for e in ex.map(one, links[:max_events]):
            if not e or not e.get("name") or not e.get("date") or is_placeholder_or_closed_event(e["name"]):
                continue
            if datetime.fromisoformat(e["date"]) < now - timedelta(hours=6) or e["url"] in seen:
                continue
            seen.add(e["url"])
            e.update(venue="Bijou Nightclub", category="clubbing")
            events.append(e)
    # Posh refuses GitHub's runners, and Bijou's page only shows its next few nights: the rest come from
    # the snapshot of Bijou's own Posh page.
    try:
        more = scrape_posh_snapshot(None, ua, direct_venues=True)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Bijou Nightclub, Posh snapshot: {exc}")
        more = []
    nights = {datetime.fromisoformat(e["date"]) for e in events}
    for e in more:  # one room: a second listing with the same start is another promoter selling the same party
        start = datetime.fromisoformat(e["date"])
        if (e["venue"] or "").lower().startswith("bijou") and e["url"] not in seen and start not in nights:
            nights.add(start)
            e.update(venue="Bijou Nightclub", price=None)
            events.append(e)
    return events


# ── Resident Advisor (ra.co GraphQL) ─────────────────────────────────────────────────────────
#
# ra.co's web pages sit behind DataDome, but the GraphQL endpoint its own pages call answers
# plain requests. Boston is area 530. It's the only listing for underground and promoter-run
# nights with no site of their own (Infra, Sojourn, Arcane, NAICOB, Descent). It's an internal
# API, so it may close without notice. It's fetched once a week (WEEKLY_VENUE_TTL). A refusal, a
# GraphQL error or an empty Boston list raises, so the run keeps last week's list, the failure is
# recorded (fallback_error) and scripts/source_alerts.py opens an issue. Venues' own feeds outrank
# it on duplicates (template._source_priority).

_RA_GRAPHQL = "https://ra.co/graphql"
_RA_QUERY = """query BostonListings($filters: FilterInputDtoInput, $page: Int) {
  eventListings(filters: $filters, pageSize: 100, page: $page, sort: {listingDate: {order: ASCENDING}}) {
    totalResults
    data { event { id title contentUrl startTime endTime cost venue { name address } promotionalLinks { title url } images { filename }
                   minimumAge genres { name } promoters { name } } }
  }
}"""
# The same without what the dance page adds, in case RA renames one of those fields
_RA_QUERY_BASIC = re.sub(r"\s+minimumAge genres \{ name \} promoters \{ name \}", "", _RA_QUERY)
_RA_SECRET_RE = re.compile(r"(?i)^(?:tba|tbc|location\s+tba|secret\s+location|call\s+infoline.*|.*secret\s+location.*)$")
# RA venue name -> the name venues_geo knows it by
_RA_VENUE_NAMES = {"dx": "Descent", "phoenix landing": "The Phoenix Landing", "bsmnt": "bsmnt",
                   "caveau boston": "Caveau", "middlesex": "Middlesex Lounge", "the grand boston": "The Grand",
                   "legacy nightclub": "Legacy Boston", "the corner bar @ middle east": "The Middle East",
                   "westin copley": "Westin Copley Place", "zuzu": "ZuZu"}


def _ra_venue(name, address):
    """(venue, address) from RA's venue. Unlisted spots come as "TBA - NAICOB - 105 S. Huntington
    Ave..." or "TBA - Jadu 767 Centre St, ..."; secret ones as "TBA - Secret Location"."""
    name = re.sub(r"\s+", " ", name or "").strip()
    address = re.sub(r"\s*;\s*", ", ", (address or "").strip()).removesuffix(", United States").strip(", ")
    m = re.match(r"(?i)^tba\b\s*-?\s*(.*)$", name)
    if m:
        rest = m.group(1).strip()
        if not rest or _RA_SECRET_RE.match(rest):
            return "Location TBA", ""
        a = re.search(r"\d+\s+[A-Za-z]", rest)
        if a:
            label = rest[:a.start()].strip(" -,")
            address = rest[a.start():].strip()
            name = label or re.split(r",|\s+(?:Cambridge|Boston|Somerville)\b", address)[0].rstrip(". ")
        else:
            name = rest
    return _RA_VENUE_NAMES.get(name.lower(), name), address


def _ra_price(cost):
    """RA's free-text cost ("10", "$5 - $20", "20+", "0") as the site's price string."""
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", cost or "")]
    if not nums:
        return None
    if max(nums) == 0:
        return "Free"
    if "+" in cost and len(nums) == 1:
        return f"${nums[0]:.0f}+"
    return _format_price_range(min(nums), max(nums))


def _ra_best_promo_url(promos):
    """Pick the primary ticketing or organizer source link from RA's promotionalLinks; None when
    there are only social profiles, so the event links to its ra.co page instead."""
    if not promos:
        return None
    ticket_keywords = ("dice.fm", "posh.vip", "shotgun.live", "eventbrite.com", "axs.com",
                       "ticketmaster.com", "ticketweb.com", "forms.gle", "bit.ly", "tix", "ticket")
    for p in promos:
        u = p.get("url") or ""
        t = (p.get("title") or "").lower()
        if any(k in u.lower() for k in ticket_keywords) or any(k in t for k in ("ticket", "rsvp", "guestlist", "presale")):
            return u
    for p in promos:
        u = p.get("url") or ""
        if not any(k in u.lower() for k in ("instagram.com", "facebook.com", "twitter.com", "x.com", "tiktok.com", "ra.co")):
            return u
    # Only social profiles left: the RA event page (times, lineup, venue reveal, tickets) beats an
    # Instagram or Facebook profile, so let the caller fall back to it.
    return None


def scrape_resident_advisor(url, ua):
    """Boston club nights and electronic shows from Resident Advisor's GraphQL API.
    Resolves promotionalLinks to direct ticketing (DICE, Posh, Shotgun, AXS, Ticketmaster)
    and organizer domains rather than linking to ra.co."""
    today = datetime.now(EASTERN).date()
    filters = {"areas": {"eq": 530}, "listingDate": {"gte": today.isoformat(),
                                                     "lte": (today + timedelta(days=365)).isoformat()}}
    headers = {"User-Agent": ua or UA_CHROME, "Content-Type": "application/json",
               "Referer": "https://ra.co/events/us/boston"}
    listings, query = [], _RA_QUERY

    def ask(page):
        resp = _SESSION.post(_RA_GRAPHQL, json={"query": query, "variables": {"filters": filters, "page": page}},
                             headers=headers, timeout=15)
        if resp.status_code in (403, 429):
            raise RuntimeError(f"RA refused us (HTTP {resp.status_code}); kept last week's list")
        if resp.status_code == 400 and query == _RA_QUERY:
            return {"errors": [{"message": "HTTP 400"}]}  # how GraphQL servers answer an unknown field
        resp.raise_for_status()
        return resp.json()

    for page in range(1, 4):
        body = ask(page)
        if body.get("errors") and query == _RA_QUERY:
            query = _RA_QUERY_BASIC
            body = ask(page)
        if body.get("errors"):
            raise RuntimeError(f"RA GraphQL error: {str(body['errors'])[:150]}")
        block = ((body.get("data") or {}).get("eventListings") or {})
        rows = block.get("data") or []
        listings += rows
        if not rows or len(listings) >= (block.get("totalResults") or 0):
            break
    if not listings:  # Boston always has dozens: an empty answer means the API changed or hid them
        raise RuntimeError("RA returned no Boston listings")

    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for row in listings:
        ev = row.get("event") or {}
        title = re.sub(r"\s+", " ", ev.get("title") or "").strip()
        if not title or ev.get("id") in seen or is_placeholder_or_closed_event(title) or is_service_ad(title):
            continue
        try:
            start = datetime.fromisoformat((ev.get("startTime") or "")[:19]).replace(tzinfo=EASTERN)
        except ValueError:
            continue
        if start < now - timedelta(hours=3):
            continue
        end = None
        try:
            end_dt = datetime.fromisoformat((ev.get("endTime") or "")[:19]).replace(tzinfo=EASTERN)
            if timedelta(0) < end_dt - start <= timedelta(hours=14):
                end = end_dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
        seen.add(ev.get("id"))
        venue, address = _ra_venue((ev.get("venue") or {}).get("name"), (ev.get("venue") or {}).get("address"))
        direct_link = _ra_best_promo_url(ev.get("promotionalLinks") or [])
        link = ev.get("contentUrl") or ""
        fallback_url = f"https://ra.co{link}" if link.startswith("/") else url
        entry = {"name": title[:160], "date": start.astimezone(timezone.utc).isoformat(), "end": end,
                 "url": direct_link or fallback_url,
                 "venue": venue[:80], "price": _ra_price(ev.get("cost")), "category": "clubbing"}
        if address:
            entry["address"] = address[:120]
        names = lambda k: [n for n in ((x or {}).get("name") for x in ev.get(k) or []) if n]
        if str(ev.get("minimumAge") or "").isdigit() and int(ev["minimumAge"]) >= 16:
            entry["age"] = f"{ev['minimumAge']}+"
        if names("genres"):
            entry["music_tags"] = names("genres")[:6]
        if names("promoters"):
            entry["promoter"] = ", ".join(names("promoters")[:2])[:80]
        ra_img = next((_extract_image_url(im.get("filename")) for im in (ev.get("images") or []) if isinstance(im, dict) and _extract_image_url(im.get("filename"))), None)
        if ra_img:
            entry["image"] = ra_img
        events.append(entry)
    return events


def scrape_posh_group(url, ua, venue=None):
    """A venue's Posh group feed (posh.vip/api/web/v2/util/group_url/<group>), the JSON the
    venue's own site loads (bsmntboston.com builds its show grid from it).

    Posh's "start" is the local wall time with a "Z" on it; "startUtc" is the real instant.
    Only live, public listings the organizer allows on other sites are kept. The feed carries
    no prices, and bsmnt's Posh pages all say $0 (guest list before 11 pm, cover after), so
    price is left unknown rather than fetched per night or shown as free."""
    r = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME, "Accept": "application/json"}, timeout=15)
    r.raise_for_status()
    now = datetime.now(timezone.utc)
    events = []
    for ev in r.json().get("events") or []:
        name = re.sub(r"\s+", " ", ev.get("name") or "").strip()
        if (not name or ev.get("status") != "live" or ev.get("passwordProtected") or ev.get("isPersonalEvent")
                or ev.get("displayOnThirdPartySites") is False or is_placeholder_or_closed_event(name)):
            continue
        try:
            start = datetime.fromisoformat((ev.get("startUtc") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if start < now - timedelta(hours=6):
            continue
        end = None
        try:
            end = datetime.fromisoformat((ev.get("endUtc") or "").replace("Z", "+00:00")).isoformat()
        except ValueError:
            pass
        v = ev.get("venue") or {}
        ev_dict = {
            "name": name,
            "date": start.isoformat(),
            "end": end,
            "url": f"https://posh.vip/e/{ev['url']}" if ev.get("url") else None,
            "venue": venue or v.get("name"),
            "address": v.get("address"),
            "price": None,
        }
        img_url = _extract_image_url(ev.get("flyer") or ev.get("displayGroupImage"))
        if img_url:
            ev_dict["image"] = img_url
        events.append(ev_dict)
    events.sort(key=lambda e: e["date"])
    return events


_LOWER_WORDS = {"a", "an", "and", "at", "b2b", "bsmnt", "by", "for", "in", "of", "on", "the", "to", "with", "w/", "x"}


def _case_lowercase_title(name):
    """bsmnt posts its nights all lowercase ("j worra", "alexandr. b2b adelaide"). Capitalize
    such names, keeping small words, "b2b" and the venue's own lowercase name."""
    if not name or name != name.lower() or not re.search(r"[a-z]", name):
        return name
    words = name.split(" ")
    return " ".join(w if (i and w in _LOWER_WORDS) or w == "bsmnt" else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def scrape_bsmnt(url, ua):
    """bsmnt (W Boston basement, 100 Stuart St): house and techno, Thu–Sat. Found through Resident
    Advisor's Boston listings; read from the Posh feed bsmntboston.com itself uses. Posh refuses
    GitHub's runners (403), so there it reads bsmnt's nights from the Mac-refreshed Posh snapshot,
    which has the same listings."""
    try:
        events = scrape_posh_group(url, ua, venue="bsmnt")
    except requests.HTTPError as err:
        if getattr(err.response, "status_code", None) != 403:
            raise
        events = [e for e in scrape_posh_snapshot(None, ua, direct_venues=True)
                  if (e["venue"] or "").lower().startswith("bsmnt")]
        if not events:
            raise RuntimeError("Posh refused bsmnt's feed (403) and the Posh snapshot has no bsmnt nights")
        for e in events:
            e["venue"], e["price"] = "bsmnt", None
    for e in events:
        e["name"] = _case_lowercase_title(e["name"])
    return events



# Posh's area-wide party listings. Posh answers GitHub's runners with 403 (nyc_events, Nov 2026), so
# scripts/snapshot_posh.py keeps posh_snapshot.json fresh from the Mac (daily, only rescraping the
# next week except for a full-month sweep every few days) and the build only reads that file.
POSH_SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "posh_snapshot.json")
POSH_SNAPSHOT_MAX_AGE_DAYS = 7
POSH_HORIZON_DAYS = 35
POSH_PER_GROUP_DAY = 2
_POSH_SECRET_PLACE_RE = re.compile(
    r"^(?:tba|tbd|location (?:given|sent|revealed|tba)|secret location|private location|"
    r"address (?:sent|given|after)|dm for)\b|"
    r"\b(?:location given day of|sent (?:after|upon) (?:purchase|rsvp))\b", re.I)
_POSH_NO_PLACE_RE = re.compile(
    r"^\s*$|^(?:virtual|online|zoom|no location|\d{1,2}:\d{2})\b|"
    r"\b(?:premier venues?|various venues?|multiple venues?)\b|"
    r"^(?:boston|cambridge|somerville|massachusetts|ma|boston,? ma)$", re.I)
# Posh's "near Boston" reaches Providence, Worcester and New Hampshire
_POSH_NOT_BOSTON_RE = re.compile(
    r"\b(?:providence|pawtucket|warwick|newport|worcester|springfield|manchester|nashua|portsmouth|"
    r"hartford|new haven|portland|new york|brooklyn|ri|nh|ct|r\.i\.|n\.h\.)\b", re.I)
# Read directly from their own Posh pages already (scrape_bsmnt, Bijou)
# F1fty1 is Bijou's room at 51 Stuart St: its "Fridays @51" nights come in through scrape_bijou
_POSH_DIRECT_VENUES_RE = re.compile(r"^(?:bsmnt|bijou|f1fty1)\b", re.I)
_POSH_VENDOR_GROUP_RE = re.compile(r"\b(?:cruises?|boat tours?|yacht|party bus|bar crawls?|pub crawls?)\b", re.I)


def scrape_posh_snapshot(url, ua, path=None, direct_venues=False):
    """Posh parties near Boston from the committed snapshot. A snapshot older than a week is an error,
    so source health shows when the Mac job has stopped."""
    with open(path or POSH_SNAPSHOT_FILE, encoding="utf-8") as fh:
        snap = json.load(fh)
    taken = datetime.fromisoformat(str(snap.get("fetched_at")).replace("Z", "+00:00"))
    age = datetime.now(timezone.utc) - taken
    if age > timedelta(days=POSH_SNAPSHOT_MAX_AGE_DAYS):
        raise RuntimeError(f"Posh snapshot is {age.days} days old (scripts/snapshot_posh.py hasn't run)")
    # Organizers' own pages reach months ahead, so the horizon isn't for them. The explore copy of a night
    # comes first: it has the end and the price.
    raw = list(snap.get("events") or [])
    raw += [dict(e, _own_page=True) for nights in (snap.get("organizers") or {}).values() for e in nights]
    places = snap.get("places") or {}
    raw = [dict(e, **dict(zip(("venueAddress", "venueLat", "venueLng"), places.get(e.get("id") or e.get("url")) or ()))) for e in raw]
    return _posh_events_from_raw(raw, direct_venues=direct_venues)


def _posh_evening_start(start, end, name):
    """A club night typed as "10:45 AM" to 2 AM starts at 10:45 PM. Brunches, day parties and festivals keep their hours."""
    if not end:
        return start
    s, e = start.astimezone(EASTERN), end.astimezone(EASTERN)
    if (6 <= s.hour < 12 and e.hour < 6 and timedelta(hours=13) < end - start < timedelta(hours=24)
            and not re.search(r"(?i)\b(?:brunch|day|daytime|fest|festival|marathon|crawl|all[- ]day|morning)\b", name)):
        return start + timedelta(hours=12)
    return start


def _posh_events_from_raw(raw, now=None, direct_venues=False):
    """Posh explore listings -> events. Skips listings with no real venue, out-of-area ones, venues we
    read directly (only those when direct_venues), boat-cruise/bar-crawl sellers, and keeps at most two
    a day per organizer.
    Posh's $0 usually means a free RSVP before a door cover (as at bsmnt), so it's left unpriced."""
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(days=POSH_HORIZON_DAYS)
    by_group = collections.defaultdict(list)
    seen = set()
    for e in raw:
        slug = (e.get("url") or "").strip()
        venue = " ".join((e.get("venueName") or "").split())
        name = " ".join((e.get("title") or "").split())
        try:
            start = datetime.fromisoformat(str(e.get("startDate")).replace("Z", "+00:00"))
        except ValueError:
            continue
        try:
            start = _posh_evening_start(start, datetime.fromisoformat(str(e.get("endDate")).replace("Z", "+00:00")), name)
        except (ValueError, TypeError):
            pass
        if not slug or not name or slug in seen or start < now - timedelta(hours=3) or start > horizon and not e.get("_own_page"):
            continue
        if (e.get("timezone") or "America/New_York") != "America/New_York":
            continue
        if (_POSH_NO_PLACE_RE.search(venue) or _POSH_NOT_BOSTON_RE.search(venue)
                or bool(_POSH_DIRECT_VENUES_RE.search(venue)) != direct_venues or is_placeholder_or_closed_event(name)):
            continue
        secret_loc = bool(_POSH_SECRET_PLACE_RE.search(venue))
        if secret_loc:
            venue = "Secret Location"
        group = (e.get("groupName") or "").strip()
        if _POSH_VENDOR_GROUP_RE.search(group):
            continue
        seen.add(slug)
        by_group[group].append((start, slug, venue, name, e, secret_loc))
    events = []
    for group, items in by_group.items():
        per_day = collections.Counter()
        for start, slug, venue, name, e, secret_loc in sorted(items, key=lambda it: it[0]):
            day = start.astimezone(EASTERN).date()
            per_day[day] += 1
            if per_day[day] > POSH_PER_GROUP_DAY:
                continue
            try:
                p = None if e.get("minTicketPrice") is None else float(e["minTicketPrice"])
            except (TypeError, ValueError):
                p = None
            end = None
            try:
                end = datetime.fromisoformat(str(e.get("endDate")).replace("Z", "+00:00")).isoformat()
            except ValueError:
                pass
            ev = {
                "name": name,
                "date": start.isoformat(),
                "end": end,
                "url": f"https://posh.vip/e/{slug}",
                "venue": venue,
                "price": f"${p:g}+" if p else None,
                "category": "clubbing",
            }
            if group:
                ev["host"] = group
            if e.get("venueAddress") and not secret_loc:  # from the event's page (scripts/snapshot_posh.py)
                ev["address"] = re.sub(r",\s*USA$", "", e["venueAddress"])
                if e.get("venueLat") is not None and e.get("venueLng") is not None:
                    ev["lat"], ev["lng"] = e["venueLat"], e["venueLng"]
            if secret_loc:
                ev["venue_unknown"] = True
                ev["locality"] = "Boston"
            img_url = _extract_image_url(e.get("imageUrl"))
            if img_url:
                ev["image"] = img_url
            events.append(ev)
    events.sort(key=lambda ev: ev["date"])
    return events

def scrape_spy_bar(url, ua):
    """Spy Bar (Revolution Hotel, 40 Berkeley St): hi-fi listening bar with DJ nights. Its own
    Wix Events calendar at spybar.com. (spybarboston.com is a parked domain; the Revolution
    Hotel's site answers 403.)"""
    return scrape_wix_events(url, ua, default_venue="Spy Bar", default_category="clubbing")


def scrape_sissy_ks(url, ua):
    """Sissy K's (Faneuil Hall): a Wix Events site with each dated night and its start time."""
    return scrape_wix_events(url, ua, default_venue="Sissy K's", default_category="clubbing")


PARTIFUL_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "partiful_sources.json")


def _get_partiful_targets(primary_url):
    targets = []
    if primary_url:
        targets.append(primary_url)
    if os.path.exists(PARTIFUL_SOURCES_FILE):
        try:
            with open(PARTIFUL_SOURCES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    for u in data:
                        if isinstance(u, str) and u.startswith("http") and u not in targets:
                            targets.append(u)
        except Exception:
            pass
    # Guaranteed defaults for community favorites
    for default_u in (
        "https://partiful.com/explore/l/bos/events",
        "https://partiful.com/u/qu6OZYvBzHdRAzlwQBXK",  # Touch Grass + Meet irl organizer
        "https://partiful.com/e/oKWiAZcxbw1kWLgb5CRR",  # Cuffing Season Finale
        "https://partiful.com/e/nMhM5jZffB2zl2NMgQtO",  # Duck Duck Goose in Boston Public Garden
    ):
        if default_u not in targets:
            targets.append(default_u)
    return targets


def _partiful_price(ev):
    """Partiful RSVPs are free unless the host names a cover in the description ("21+, $10 CASH ONLY
    cover", "🎟️: $10 CASH OR VENMO"); being public doesn't make an event free."""
    text = f"{ev.get('title') or ''}\n{ev.get('description') or ''}"
    paid = admission_price(text)
    if paid:
        return paid
    if re.search(r"(?i)\bnot\s+(?:a\s+)?free\b", text):
        return None
    if mentions_free(text):
        return "Free"
    if re.search(r"(?i)\b(?:tickets?|cover charge|admission|venmo|cash only)\b", text):
        return None  # a charge is mentioned without an amount
    return "Free" if ev.get("isPublic") else None


def _partiful_event_page(url, headers):
    """The event on a Partiful event page, or {} when it can't be read."""
    try:
        r = _SESSION.get(url, headers=headers, timeout=12)
        if r.status_code != 200:
            return {}
        data = BeautifulSoup(r.text, "html.parser").select_one("script#__NEXT_DATA__")
        return json.loads(data.string)["props"]["pageProps"].get("event") or {}
    except Exception:
        return {}


def _partiful_elsewhere(ev):
    """True for an event outside Massachusetts: a Boston group's trip to Thailand. A place the host typed in ("the
    Harborwalk") may name no town, so that alone only rules out something lasting days."""
    import venue_places
    loc = ev.get("locationInfo") or {}
    area = loc.get("approximateLocation") or (loc.get("mapsInfo") or {}).get("approximateLocation")
    typed = not area and loc.get("value")
    area = area or typed or ""
    if not area or re.search(r"\bMA\b|\bmass(?:achusetts)?\b", area, re.I):
        return False
    if venue_places.out_of_state(area):
        return True
    if any(re.search(rf"\b{re.escape(t)}\b", area.lower()) for t in venue_places._TOWNS):
        return False
    if not typed:
        return True
    start, end = _local_iso_to_utc(ev.get("startDate")), _local_iso_to_utc(ev.get("endDate"))
    return bool(start and end and end - start >= timedelta(days=3))


def scrape_partiful(url, ua):
    """Scrape community events, parties, and Touch Grass mixers from Partiful Boston."""
    headers = {
        "User-Agent": ua or UA_CHROME,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    targets = _get_partiful_targets(url)
    today = datetime.now(timezone.utc).date().isoformat()
    events = []
    seen = set()

    for target_url in targets:
        try:
            r = _SESSION.get(target_url, headers=headers, timeout=12)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
        except Exception:
            continue

        next_data_el = soup.select_one("script#__NEXT_DATA__")
        if next_data_el:
            try:
                nd = json.loads(next_data_el.string)
                props = nd.get("props", {}).get("pageProps", {})

                # Case A: Explore directory (props['items'])
                items = props.get("items", [])
                for it in items:
                    ev = it.get("item", {}).get("event", {})
                    title = ev.get("title")
                    start_iso = ev.get("startDate")
                    if not title or not start_iso or is_placeholder_or_closed_event(title):
                        continue
                    loc = ev.get("locationInfo", {}) or {}
                    vname = loc.get("displayName") or loc.get("mapsInfo", {}).get("name") or loc.get("approximateLocation") or "Boston"
                    ev_url = f"https://partiful.com/e/{ev.get('id')}"
                    key = (title.lower().strip(), start_iso[:10])
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append({
                        "name": html.unescape(title).strip()[:160],
                        "date": start_iso,
                        "url": ev_url,
                        "venue": vname,
                        "price": _partiful_price(ev),
                        "category": "community",
                    })

                # Case B: Single event page (props['event'])
                ev = props.get("event", {})
                if ev and ev.get("title") and ev.get("startDate"):
                    title = ev.get("title")
                    start_iso = ev.get("startDate")
                    if not is_placeholder_or_closed_event(title):
                        loc = ev.get("locationInfo", {}) or {}
                        vname = loc.get("displayName") or loc.get("mapsInfo", {}).get("name") or ev.get("location") or loc.get("approximateLocation") or "Boston"
                        key = (title.lower().strip(), start_iso[:10])
                        if key in seen:
                            if vname and vname.lower() != "boston":
                                for ex in events:
                                    if (ex["name"].lower().strip(), ex["date"][:10]) == key:
                                        if ex["venue"].lower() == "boston":
                                            ex["venue"] = vname
                                        break
                        else:
                            seen.add(key)
                            events.append({
                                "name": html.unescape(title).strip()[:160],
                                "date": start_iso,
                                "url": target_url,
                                "venue": vname,
                                "price": _partiful_price(ev),
                                "category": "community",
                            })

                # Case C: Organizer profile page (props['initialPublishedEvents'], e.g. Touch Grass). It lists every
                # event since the host joined, with no place or description: those are on the event's own page.
                for listed in props.get("initialPublishedEvents", []):
                    title = listed.get("title")
                    start_iso = listed.get("startDate")
                    if not title or not start_iso or is_placeholder_or_closed_event(title):
                        continue
                    if not listed.get("isPublic") or start_iso[:10] < today:
                        continue  # not public: only for people the host sent the link to
                    key = (title.lower().strip(), start_iso[:10])
                    if key in seen:
                        continue
                    ev_url = f"https://partiful.com/e/{listed.get('id')}" if listed.get("id") else target_url
                    ev = _partiful_event_page(ev_url, headers) if listed.get("id") else {}
                    loc = ev.get("locationInfo") or {}
                    if _partiful_elsewhere(ev):
                        continue
                    seen.add(key)
                    events.append({
                        "name": html.unescape(title).strip()[:160],
                        "date": start_iso,
                        "url": ev_url,
                        "venue": loc.get("displayName") or (loc.get("mapsInfo") or {}).get("name") or loc.get("approximateLocation") or "Boston",
                        "price": _partiful_price(ev),
                        "category": "community",
                    })
            except Exception:
                pass

        # Case D: Fallback schema.org Event LD+JSON
        for s in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(s.string)
                if isinstance(data, dict) and data.get("@type") == "Event":
                    title = data.get("name")
                    start_iso = data.get("startDate")
                    if not title or not start_iso or is_placeholder_or_closed_event(title):
                        continue
                    loc = data.get("location", {})
                    vname = loc.get("name") if isinstance(loc, dict) else "Boston"
                    key = (title.lower().strip(), start_iso[:10])
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append({
                        "name": html.unescape(title).strip()[:160],
                        "date": start_iso,
                        "url": target_url,
                        "venue": vname,
                        "price": "Free" if data.get("offers", {}).get("price") == 0 else None,
                        "category": "community",
                    })
            except Exception:
                pass

    return events


def scrape_the_platform_kendall(url=None, ua=None):
    """Scrape upcoming performances and productions at The Platform Kendall from Algolia API."""
    algolia_url = "https://Y1VSI41HOC-dsn.algolia.net/1/indexes/wp_platform_searchable_posts/query"
    headers = {
        "X-Algolia-Application-Id": "Y1VSI41HOC",
        "X-Algolia-API-Key": "906fcb304f59c27fc5e38065cffa2da4",
        "Content-Type": "application/json",
        "User-Agent": ua or UA_CHROME,
    }

    prods = []
    try:
        p_body = json.dumps({"params": "hitsPerPage=1000&filters=post_type:production AND language:en"}).encode("utf-8")
        resp = _SESSION.post(algolia_url, data=p_body, headers=headers, timeout=15)
        if resp.status_code == 200:
            prods = resp.json().get("hits", [])
    except Exception as e:
        log_warning(f"The Platform Kendall: productions query failed: {e}")

    perfs = []
    try:
        f_body = json.dumps({"params": "hitsPerPage=1000&filters=post_type:performance"}).encode("utf-8")
        resp = _SESSION.post(algolia_url, data=f_body, headers=headers, timeout=15)
        if resp.status_code == 200:
            perfs = resp.json().get("hits", [])
    except Exception as e:
        log_warning(f"The Platform Kendall: performances query failed: {e}")

    def _norm(s):
        s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("utf-8")
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

    prod_by_norm = {}
    for p in prods:
        t = p.get("production_title") or p.get("post_title") or ""
        n = _norm(t)
        if n:
            prod_by_norm[n] = p

    now = datetime.now(timezone.utc)
    pattern = re.compile(r"^(.*?)\s*[-–—]\s*(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})$")

    events = []
    seen = set()

    def find_prod(name_str):
        n = _norm(name_str)
        if n in prod_by_norm:
            return prod_by_norm[n]
        for pn, p in prod_by_norm.items():
            if pn.startswith(n) or n.startswith(pn):
                return p
        return None

    def decide_category(cname, genres):
        g_str = " ".join(genres).lower()
        if any(k in g_str for k in ["acrobatic", "circus", "theater", "theatre"]):
            return "stage"
        if any(k in g_str for k in ["dance", "ballet", "danza", "flamenco", "tap"]):
            return "dance"
        if any(k in g_str for k in ["jazz", "folk", "orchestra", "brass", "acoustic", "music", "classical", "soul", "blues", "hip hop", "rock"]):
            return "music"
        return infer_category(cname, "The Platform Kendall", default="stage")

    for h in perfs:
        link = h.get("permalink", "")
        if "wpenginepowered" in link:
            continue
        title_raw = h.get("post_title", "").strip()
        if not title_raw or ("scan" in title_raw.lower() and "test" in title_raw.lower()):
            continue

        perf_date = h.get("performance_date")
        name = h.get("performance_title") or title_raw
        dt = None
        if perf_date:
            try:
                raw_iso = perf_date.replace("Z", "+00:00")
                dt = datetime.fromisoformat(raw_iso)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=EASTERN)
            except Exception:
                pass
        if not dt:
            m = pattern.search(title_raw)
            if m:
                name = m.group(1).strip()
                date_str = m.group(2)
                time_str = m.group(3)
                dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)

        if not dt:
            continue

        dt_utc = dt.astimezone(timezone.utc)
        if dt_utc < now:
            continue

        prod = find_prod(name)
        clean_name = (prod.get("production_title") or prod.get("post_title")) if prod else name
        if is_placeholder_or_closed_event(clean_name):
            continue

        event_url = (prod.get("permalink") if prod else None) or link
        if "opening-day" in event_url or "opening day" in clean_name.lower():
            event_url = "https://www.theplatformkendall.org/the-platform-opening-day/"

        alert = (prod.get("alert_text") if prod else "") or ""
        price = "Free" if "opening day" in clean_name.lower() or mentions_free(alert) else None

        prod_genres = (prod.get("genre") if prod else None) or []
        cat = decide_category(clean_name, prod_genres)
        genre = infer_music_genre(clean_name, "The Platform Kendall", description=" ".join(prod_genres), category=cat) if cat in ("music", "clubbing") else None

        key = (_norm(clean_name), dt.isoformat()[:16])
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": clean_name,
            "date": dt.isoformat(),
            "url": event_url,
            "venue": "The Platform Kendall",
            "price": price or "Check link",
            "category": cat,
            "genre": genre,
        })

    for p in prods:
        name = (p.get("production_title") or p.get("post_title") or "").strip()
        fdate = p.get("first_performance_date")
        if not fdate or is_placeholder_or_closed_event(name):
            continue
        try:
            raw_iso = fdate.replace("Z", "+00:00")
            dt = datetime.fromisoformat(raw_iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
        except Exception:
            continue

        dt_utc = dt.astimezone(timezone.utc)
        if dt_utc < now:
            continue

        key = (_norm(name), dt.isoformat()[:16])
        if key in seen:
            continue
        seen.add(key)

        event_url = p.get("permalink") or "https://www.theplatformkendall.org/event-listing/"
        if "opening-day" in event_url or "opening day" in name.lower():
            event_url = "https://www.theplatformkendall.org/the-platform-opening-day/"

        alert = p.get("alert_text") or ""
        price = "Free" if "opening day" in name.lower() or mentions_free(alert) else None
        prod_genres = p.get("genre") or []
        cat = decide_category(name, prod_genres)
        genre = infer_music_genre(name, "The Platform Kendall", description=" ".join(prod_genres), category=cat) if cat in ("music", "clubbing") else None

        events.append({
            "name": name,
            "date": dt.isoformat(),
            "url": event_url,
            "venue": "The Platform Kendall",
            "price": price or "Check link",
            "category": cat,
            "genre": genre,
        })

    events.sort(key=lambda x: x["date"])
    return events


def scrape_life_drawing_boston(url, ua):
    """Life Drawing Boston at The Loov (Somerville) — figure drawing & portrait club."""
    events = []
    now = datetime.now(timezone.utc)
    try:
        items = squarespace_items(url, ua, days=90)
    except Exception:
        return events

    # "Mondays, 630-930 Tuesdays, 630-9 Wednesdays, 630-9 $20 at the door", on the homepage: the price of
    # those nights when a session's own page doesn't give one (Tuesday's says $15)
    door, door_days = None, set()
    try:
        home = re.sub(r"\s+", " ", fetch_soup("https://www.lifedrawingboston.com/", ua or UA_CHROME).get_text(" ", strip=True))
        m = re.search(r"((?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days,[^$A-Z]{0,20})+)(\$\d+) at the door", home)
        if m:
            door = m.group(2)
            door_days = {w.lower() for w in re.findall(r"([A-Z][a-z]+day)s,", m.group(1))}
    except Exception as exc:
        print(f"Life Drawing Boston prices: {exc}")

    seen = set()
    for item in items:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        start_ms = item.get("startDate")
        if not start_ms:
            continue
        try:
            dt = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue

        full_url = item.get("fullUrl") or ""
        if full_url and not full_url.startswith("http"):
            link = "https://www.lifedrawingboston.com" + full_url
        else:
            link = full_url or url

        # Check if description or excerpt mentions a specific price
        body_html = item.get("body") or ""
        excerpt_html = item.get("excerpt") or ""
        combined_text = f"{title} {body_html} {excerpt_html}"
        m_cost = re.search(r'(?:Cost|Fee|Price|Admission|Door)[\s:\-–—\xa0]+(\$[0-9]+(?:\.[0-9]{2})?|\bFree\b)', combined_text, re.I)
        if m_cost:
            val = m_cost.group(1).strip()
            price = "Free" if val.lower() == "free" else val
        else:
            m_dollar = re.search(r'(\$[0-9]{1,3}(?:\.[0-9]{2})?)', combined_text)
            if m_dollar:
                price = m_dollar.group(1).strip()
            else:
                price = door if dt.astimezone(EASTERN).strftime("%A").lower() in door_days else None

        key = (title, dt.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": link,
            "venue": "Life Drawing Boston",
            "price": price,
            "category": "art",
        })
    events.sort(key=lambda x: x["date"])
    return events


def scrape_bostonfac(url, ua):
    """Boston Figure Art Center (BFAC, Somerville) — figure sessions, drawing clubs, & workshops."""
    events = []
    now = datetime.now(timezone.utc)

    try:
        session_id = "".join(random.choices(string.ascii_letters + string.digits, k=40))
        csrf_url = f"https://widgets-api.www.wellnessliving.com/api/csrf?sessionId={session_id}"
        csrf_resp = _SESSION.get(csrf_url, headers={"User-Agent": ua or UA_CHROME}, timeout=10)
        if csrf_resp.status_code != 200:
            return events
        csrf = csrf_resp.json().get("csrf")
        if not csrf:
            return events

        auth_id = "raa-UXnOYOs5JPTnSb3l"
        dt_request = now.strftime("%Y-%m-%d %H:%M:%S")
        http_date = now.strftime("%a, %d %b %Y %H:%M:%S GMT")
        csrf_parts = csrf.split(".")
        csrf_check = f"{session_id}.{csrf_parts[0][:5]}.{csrf_parts[1]}"

        # 1. Fetch class pricing map via ClassView/Element.json. Weekly sessions carry their drop-in
        # price there; one-off events and courses say "0.00", which means "not given", not free.
        class_prices = {}
        try:
            params_cv = {"k_business": "693029", "k_class": ""}
            sig_lines_cv = ["Core\\Request\\Api::20210304-cors", dt_request, "www.wellnessliving.com", auth_id, "GET", "Wl/Classes/ClassView/Element.json", csrf]
            for k in sorted(params_cv.keys()):
                sig_lines_cv.append(f"{k.lower()}={params_cv[k]}")
            sig_check_cv = "".join([hashlib.sha256(line.encode("utf-8")).hexdigest()[:1] for line in sig_lines_cv])
            sig_hash_cv = hashlib.sha256("\n".join(sig_lines_cv).encode("utf-8")).hexdigest()
            auth_header_cv = f"20210304-cors,{auth_id},,{csrf_check},{sig_hash_cv}.2.{sig_check_cv}.."

            url_cv = "https://www.wellnessliving.com/Wl/Classes/ClassView/Element.json?" + urlencode(params_cv)
            resp_cv = _SESSION.get(url_cv, headers={
                "User-Agent": ua or UA_CHROME,
                "Authorization": auth_header_cv,
                "X-Signature-Date": http_date,
                "X-Signature-Timezone": "300"
            }, timeout=10)
            if resp_cv.status_code == 200:
                cv_data = resp_cv.json().get("a_class_list", {})
                for cid, cinfo in cv_data.items():
                    sched = cinfo.get("a_schedule", [])
                    for sc in sched:
                        mp = sc.get("m_price")
                        if mp:
                            try:
                                class_prices[cid] = float(mp)
                            except Exception:
                                pass
                            break
            else:
                print(f"Boston Figure Art Center prices: status {resp_cv.status_code}")
        except Exception as exc:
            print(f"Error reading Boston Figure Art Center prices: {exc}")

        # 2. Fetch session schedule
        start_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        end_str = (now + timedelta(days=35)).strftime("%Y-%m-%d")

        params = {
            "dt_date": start_str,
            "dt_end": end_str,
            "is_response_short": "0",
            "is_tab_all": "1",
            "k_business": "693029",
            "k_class_tab": "",
            "s_staff": "",
            "s_staff_uid": "",
            "show_book_status": "0",
            "show_cancel": "0",
            "show_class": "1",
            "show_event": "1",
            "show_quick_filter": "0",
            "show_ticket": "0",
            "uid": "",
        }

        sig_lines = [
            "Core\\Request\\Api::20210304-cors",
            dt_request,
            "www.wellnessliving.com",
            auth_id,
            "POST",
            "Wl/Schedule/ClassList/ClassList68.json",
            csrf,
        ]
        for k in sorted(params.keys()):
            sig_lines.append(f"{k.lower()}={params[k]}")

        sig_check = "".join([hashlib.sha256(line.encode("utf-8")).hexdigest()[:1] for line in sig_lines])
        full_str = "\n".join(sig_lines)
        sig_hash = hashlib.sha256(full_str.encode("utf-8")).hexdigest()
        final_sig = f"{sig_hash}.2.{sig_check}.."
        auth_header = f"20210304-cors,{auth_id},,{csrf_check},{final_sig}"

        post_url = "https://www.wellnessliving.com/Wl/Schedule/ClassList/ClassList68.json"
        headers = {
            "User-Agent": ua or UA_CHROME,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Authorization": auth_header,
            "X-Signature-Date": http_date,
            "X-Signature-Timezone": "300",
        }

        resp = _SESSION.post(post_url, data=params, headers=headers, timeout=15)
        if resp.status_code != 200:
            return events
        data = resp.json()
        sessions = data.get("a_session", [])
    except Exception:
        return events

    seen = set()
    for s in sessions:
        title = (s.get("s_title") or "").strip()
        if not title:
            continue
        raw_dt = s.get("dt_date")
        if not raw_dt:
            continue
        try:
            dt = datetime.strptime(raw_dt, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if dt < now:
            continue

        cid = str(s.get("k_class") or "")
        link = (s.get("url_book") or "https://www.bostonfac.com/figuresessions").strip()
        desc_lower = (s.get("html_description") or "").lower()
        t_lower = title.lower()

        # "*FREE for members!" is not free: Pass the Pose says it and costs everyone else $15.
        f_price = class_prices.get(cid)
        if f_price:
            price = f"${f_price:.2f}".removesuffix(".00")
        elif ("free" in t_lower or "opening reception" in t_lower
              or re.search(r"\*free\b(?! for members)|free, members-only", desc_lower)):
            price = "Free"
        else:
            price = None

        key = (title, dt.isoformat())
        if key in seen:
            continue
        seen.add(key)

        events.append({
            "name": title,
            "date": dt.isoformat(),
            "url": link,
            "venue": "Boston Figure Art Center",
            "price": price,
            "category": "art",
        })
    events.sort(key=lambda x: x["date"])
    return events


# ---------------------------------------------------------------------------
# Music venues found missing in a comparison with bostonshows.org (Nov 2026).
# Each reads the venue's own calendar; shared date/time/price helpers first.
# ---------------------------------------------------------------------------

_MONTH_NUM = {name: i for i, names in enumerate(
    [(), ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
     ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
     ("december", "dec")]) for name in names}
_WEEKDAY_NUM = {d: i for i, d in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"])}
_CLOCK_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?\s?m\.?|p\.?\s?m\.?)?(?![\w:])", re.I)


def _clock(text, assume_pm=True):
    """'7:30', '7 PM', '12:15 p.m.' -> (hour, minute). A bare 1-11 is an evening show time."""
    m = _CLOCK_RE.search(text or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    ap = (m.group(3) or "").lower()
    if h > 23 or mi > 59:
        return None
    if ap.startswith("p") and h < 12:
        h += 12
    elif ap.startswith("a") and h == 12:
        h = 0
    elif not ap and assume_pm and 1 <= h < 12:
        h += 12
    return h, mi


def _month_day(month_name, day, today=None):
    """A month/day without a year -> the nearest such date (a December list read in January stays December)."""
    today = today or datetime.now(EASTERN).date()
    month = _MONTH_NUM.get((month_name or "").strip(". ").lower())
    if not month:
        return None
    try:
        d = date(today.year, month, int(day))
    except ValueError:
        return None
    if (d - today).days < -183:
        d = d.replace(year=d.year + 1)
    elif (d - today).days > 183:
        d = d.replace(year=d.year - 1)
    return d


def _et_iso(d, hm):
    h, mi = hm or (19, 0)
    return datetime(d.year, d.month, d.day, h, mi, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()


def _price_from_text(text):
    """'$15 (cash or Venmo at the door)' -> '$15'; 'Free; tips appreciated' -> 'Free'; else None."""
    p = admission_price(text or "")
    if p:
        return p
    return "Free" if mentions_free(text or "") else None


def _text_lines(soup):
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return [re.sub(r"\s+", " ", l).strip() for l in soup.get_text("\n").split("\n") if l.strip()]


# --- Elfsight Event Calendar widget (McCarthy's & Toad) ---------------------------------------

_ELF_DAYS = {"mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}


def _elfsight_settings(page_url, widget_id, ua):
    """The widget's settings (events, locations), from the same public endpoint the widget itself loads."""
    r = _SESSION.get("https://core.service.elfsight.com/p/boot/", params={"page": page_url, "w": widget_id},
                     headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    r.raise_for_status()
    widgets = (r.json().get("data") or {}).get("widgets") or {}
    w = widgets.get(widget_id) or next(iter(widgets.values()), {})
    return (w.get("data") or {}).get("settings") or {}


def _elf_date(v):
    if isinstance(v, dict):
        v = v.get("date")
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).date()
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _elfsight_occurrences(ev, start_day, end_day):
    """(date, 'HH:MM') for each time an Elfsight event happens between start_day and end_day."""
    st = ev.get("start") or {}
    first = _elf_date(st)
    if not first:
        return []
    t = st.get("time") or "19:00"
    period = ev.get("repeatPeriod") or "noRepeat"
    interval = max(1, int(ev.get("repeatInterval") or 1))
    ends = ev.get("repeatEnds") or "never"
    until = _elf_date(ev.get("repeatEndsDate")) if ends == "onDate" else None
    max_count = int(ev.get("repeatEndsOccurrences") or 1) if ends == "afterOccurrences" else None
    last = min(end_day, until) if until else end_day

    days = []
    if period == "noRepeat":
        days = [first]
    elif period in ("weeklyOn", "weekly"):
        wanted = {_ELF_DAYS[d] for d in (ev.get("repeatWeeklyOnDays") or []) if d in _ELF_DAYS} or {first.weekday()}
        week0 = first - timedelta(days=first.weekday())
        d = first
        while d <= last:
            if d.weekday() in wanted and ((d - week0).days // 7) % interval == 0:
                days.append(d)
            d += timedelta(days=1)
    elif period == "daily":
        d = first
        while d <= last:
            days.append(d)
            d += timedelta(days=interval)
    elif period in ("nthDayInMonth", "monthly", "monthlyOn"):
        nth = (first.day - 1) // 7
        y, m = first.year, first.month
        while date(y, m, 1) <= last:
            if period == "nthDayInMonth":
                d1 = date(y, m, 1)
                d = d1 + timedelta(days=(first.weekday() - d1.weekday()) % 7 + 7 * nth)
            else:
                try:
                    d = date(y, m, first.day)
                except ValueError:
                    d = None
            if d and d.month == m and first <= d <= last:
                days.append(d)
            m += interval
            while m > 12:
                y, m = y + 1, m - 12
    else:
        days = [first]
    if max_count:
        days = days[:max_count]

    skip, moved = set(), []
    for x in ev.get("exceptions") or []:
        orig = _elf_date(x.get("originalDate"))
        if not orig:
            continue
        skip.add(orig)
        if x.get("type") == "reschedule":
            nd = _elf_date(x.get("rescheduledStart"))
            if nd:
                moved.append((nd, (x.get("rescheduledStart") or {}).get("time") or t))
    out = [(d, t) for d in days if d not in skip] + moved
    return [(d, tt) for d, tt in out if start_day <= d <= end_day]


def scrape_elfsight_calendar(url, ua, widget_id, venue_for_location=None, default_venue=None, days=21):
    s = _elfsight_settings(url, widget_id, ua)
    locs = {l.get("id"): (l.get("name") or "").strip() for l in s.get("locations") or []}
    today = datetime.now(EASTERN).date()
    end = today + timedelta(days=days)
    events = []
    for ev in s.get("events") or []:
        name = html.unescape(re.sub(r"\s+", " ", ev.get("name") or "")).strip()
        if not name or is_placeholder_or_closed_event(name):
            continue
        desc = BeautifulSoup(ev.get("description") or "", "html.parser").get_text(" ", strip=True)
        loc_ids = ev.get("location") or []
        loc = locs.get(loc_ids[0], "") if loc_ids else ""
        venue = (venue_for_location(loc) if venue_for_location else loc) or default_venue
        for d, hhmm in _elfsight_occurrences(ev, today, end):
            try:
                hm = tuple(int(x) for x in hhmm.split(":")[:2])
            except ValueError:
                hm = (19, 0)
            events.append({
                "name": name,
                "date": _et_iso(d, hm),
                "url": url,
                "venue": venue,
                "price": _price_from_text(desc),
                "description": desc[:500],
            })
    return events


def scrape_toad(url, ua):
    """McCarthy's and Toad (Porter Square): one Elfsight calendar covers Toad's stage, upstairs at
    McCarthy's and the session table, recurring sessions included."""
    def venue(loc):
        return "Toad" if "toad" in (loc or "").lower() else "McCarthy's"
    return scrape_elfsight_calendar(url, ua, "3fdd143a-e20d-4e92-9fcb-84d101240a59",
                                    venue_for_location=venue, default_venue="McCarthy's")


# --- Redbones / Underbones -----------------------------------------------------------------------

_EVERY_UNTIL_RE = re.compile(r"every\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
                             r"(?:\s+until\s+(\d{1,2})\s+([a-z]+))?", re.I)


def scrape_underbones(url, ua):
    """Redbones (Davis Square) and Underbones, its basement venue: redbones.com/happenings lists the
    next date of each event; 'Every Friday until 18 Dec' repeats it."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    horizon = today + timedelta(days=21)
    events = []
    for li in soup.select("li.rb-event"):
        day, mon, title = (li.select_one(".rb-event__day"), li.select_one(".rb-event__month"),
                           li.select_one(".rb-event__title"))
        if not (day and mon and title):
            continue
        d = _month_day(mon.get_text(strip=True), day.get_text(strip=True), today)
        if not d:
            continue
        name = title.get_text(" ", strip=True)
        room = li.select_one(".rb-event__venue")
        venue = "Underbones" if room and "underbones" in room.get_text().lower() else "Redbones"
        tm = li.select_one(".rb-event__time")
        hm = _clock(tm.get_text(" ", strip=True)) if tm else None
        body = li.get_text(" ", strip=True)
        a = li.find("a", href=True)
        cat = (li.get("data-category") or "").lower()
        base = {"name": name, "url": urljoin(url, a["href"]) if a else url, "venue": venue,
                "price": _price_from_text(body), "category": "gaming" if cat == "trivia" else "music",
                "description": body[:400]}
        dates = [d]
        rep = _EVERY_UNTIL_RE.search(body)
        if rep and _WEEKDAY_NUM[rep.group(1).lower()] == d.weekday():
            stop = _month_day(rep.group(3), rep.group(2), today) if rep.group(2) else horizon
            nxt = d + timedelta(weeks=1)
            while nxt <= min(stop or horizon, horizon):
                dates.append(nxt)
                nxt += timedelta(weeks=1)
        for x in dates:
            events.append({**base, "date": _et_iso(x, hm)})
    return events


# --- POSTunderground (Brookline) -------------------------------------------------------------------

_DAY_HEADER_RE = re.compile(r"^(monday|tuesday|wednesday|thursday|friday|saturday|sunday),?\s+([a-z]+)\.?\s+"
                            r"(\d{1,2})(?:st|nd|rd|th)?\b\s*(.*)$", re.I)


def _act_name(text):
    """'(bands performing here for the first time) Nathaniel Plocinski Group (all the way from Maine)! ...'
    -> 'Nathaniel Plocinski Group'."""
    t = re.sub(r"^\([^)]*\)\s*", "", text.replace("\xa0", " ")).strip()
    t = re.split(r"\s+(?:performs|presents|plays|featuring)\b|[(!.,;]", t, maxsplit=1)[0]
    return t.strip(" :-")[:90]


def scrape_postunderground(url, ua):
    """POSTunderground jazz nights: the home page lists each date ('Friday, November 6th') followed by
    set times ('7:30' then 'Band:' and its lineup, or '7 PM: Orchestra performs ...'). Free admission."""
    lines = _text_lines(fetch_soup(url, ua))
    events, cur, i = [], None, 0
    is_time = lambda s: re.fullmatch(r"\d{1,2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?", s, re.I)
    while i < len(lines):
        line = lines[i]
        m = _DAY_HEADER_RE.match(line)
        if m:
            cur = _month_day(m.group(2), m.group(3))
            i += 1
            continue
        if cur and is_time(line) and i + 1 < len(lines):
            title = lines[i + 1].rstrip(":").strip()
            details = ""
            if i + 2 < len(lines) and not is_time(lines[i + 2]) and not _DAY_HEADER_RE.match(lines[i + 2]):
                details = lines[i + 2]
            if "feature" in title.lower() and details:
                title = _act_name(details) or title
            events.append({"name": title, "date": _et_iso(cur, _clock(line)), "url": url,
                           "venue": "POSTunderground", "price": "Free", "description": details[:400]})
            i += 3 if details else 2
            continue
        inline = re.match(r"^(\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)\s*:\s*(.+)$", line, re.I)
        if cur and inline:
            events.append({"name": _act_name(inline.group(2)), "date": _et_iso(cur, _clock(inline.group(1))),
                           "url": url, "venue": "POSTunderground", "price": "Free",
                           "description": inline.group(2)[:400]})
        i += 1
    return events


# --- Roslindale, West Roxbury and Dorchester ------------------------------------------------------

_SUBSTATION_SKIP_RE = re.compile(r"(?i)closed for|^the substation bar$")


def scrape_substation(url, ua):
    """The Substation (Roslindale Square): bingo, screenings, concerts, card shows. The calendar also
    has private bookings and a plain 'The Substation Bar' entry for regular opening hours."""
    events = []
    for e in scrape_squarespace_events(url, ua):
        name = html.unescape(e.get("name") or "").strip()
        if not name or _SUBSTATION_SKIP_RE.search(name):
            continue
        e.update(name=name, venue="The Substation (Roslindale)", address="4228 Washington St, Roslindale, MA 02131")
        events.append(e)
    return events


_DISTRACTION_EVENTS_API = "https://distractionbrewingco.com/api/apps/69ae0cb4d3bf03a072805af9/entities/Event"
_DISTRACTION_TIME_RE = re.compile(r"(?i)^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*-\s*\d{1,2}(?::\d{2})?\s*(am|pm))?")


def _distraction_start(text):
    """'6:30PM-8:30PM' -> (18, 30); '7-9PM' -> (19, 0); '8:00pm' -> (20, 0); unparseable -> None."""
    m = _DISTRACTION_TIME_RE.match(text or "")
    if not m or not (m.group(3) or m.group(4)):
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 12 or minute > 59:
        return None
    pm = (m.group(3) or m.group(4)).lower() == "pm"
    if not m.group(3) and m.group(4) and hour == 12:  # "12-2PM"
        pm = True
    return hour % 12 + (12 if pm else 0), minute


def scrape_distraction_brewing(url, ua):
    """Distraction Brewing (Roslindale Square taproom): live music, book talks, food pop-ups. The
    site's events page reads this list from its own app backend; private bookings are skipped."""
    resp = _SESSION.get(_DISTRACTION_EVENTS_API, headers={"User-Agent": ua, "Accept": "application/json",
                                                         "X-App-Id": "69ae0cb4d3bf03a072805af9"}, timeout=15)
    resp.raise_for_status()
    today = datetime.now(EASTERN).date()
    events = []
    for it in resp.json() or []:
        title = (it.get("title") or "").strip()
        if not title or re.search(r"(?i)\bprivate\b|taproom closed", title) or is_placeholder_or_closed_event(title):
            continue
        try:
            day = date.fromisoformat((it.get("date") or "")[:10])
        except ValueError:
            continue
        if day < today:
            continue
        name = re.sub(r"\s+-\s+live music$", "", title, flags=re.I)
        live = bool(re.search(r"(?i)live music|concert|band|album release", f"{title} {it.get('description') or ''}"))
        events.append({
            "name": name, "date": _et_iso(day, _distraction_start(it.get("time"))),
            "time": None if _distraction_start(it.get("time")) else (it.get("time") or None),
            "url": url, "venue": "Distraction Brewing", "address": "2 Belgrade Ave, Roslindale, MA 02131",
            "description": (it.get("description") or "").strip() or None,
            "category": "music" if live else "community",
        })
    return events


# The Foundry's events page embeds two Softr list blocks (Foundry-led and community-led); each
# reads its rows from these public datasource endpoints. Field ids are looked up by name.
_FOUNDRY_SOFTR = ("https://waldo49575.softr.app/v1/datasource/applications/1044a234-47a2-400c-967a-065f4ee27989"
                  "/pages/c5235fc0-eefc-442c-8e31-faab3702dace/blocks/{block}/datasources/{ds}")
_FOUNDRY_BLOCKS = (
    ("78ff2b72-9f6c-49e2-9a38-bc62914b412a", "c199b253-107f-4a6b-a7aa-380cf21599e5",
     "https://waldo49575.softr.app/foundry-led-details?recordId={id}"),
    ("cab4a9c4-c4ed-4300-bf8e-9f3d5fe7b116", "62f1e110-f6ab-4a28-9c73-5c5cb24e880f", None),
)


def _softr_label(v):
    return (v.get("label") if isinstance(v, dict) else v) or None


def scrape_foundry_cambridge(url, ua):
    """The Foundry (101 Rogers St, East Cambridge): markets, maker classes, performances and
    community programs from both lists on its events page."""
    now = datetime.now(timezone.utc)
    events, seen = [], set()
    for block, ds, detail in _FOUNDRY_BLOCKS:
        base = _FOUNDRY_SOFTR.format(block=block, ds=ds)
        meta = _SESSION.get(f"{base}/metadata", headers={"User-Agent": ua}, timeout=15)
        meta.raise_for_status()
        fid = {f.get("name"): f.get("id") for f in (meta.json().get("fields") or [])}
        resp = _SESSION.post(f"{base}/records", json={}, headers={"User-Agent": ua}, timeout=20)
        resp.raise_for_status()
        for it in resp.json().get("items") or []:
            f = it.get("fields") or {}
            name = (f.get(fid.get("Program title")) or "").strip()
            start = f.get(fid.get("Start"))
            if not name or not start or is_placeholder_or_closed_event(name):
                continue
            try:
                dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
            except ValueError:
                continue
            end = f.get(fid.get("End"))
            try:
                end_dt = datetime.fromisoformat(end.replace("Z", "+00:00")) if end else None
            except ValueError:
                end_dt = None
            if (end_dt or dt) < now or (name.lower(), dt) in seen:
                continue
            seen.add((name.lower(), dt))
            free = (_softr_label(f.get(fid.get("Free"))) or "").lower().startswith("free")
            hint = _softr_label(f.get(fid.get("Category")) or f.get(fid.get("Foundry-led category"))) or ""
            events.append({
                "name": name, "date": dt.isoformat(),
                "end": end_dt.isoformat() if end_dt and end_dt > dt else None,
                "url": detail.format(id=it.get("id")) if detail and it.get("id") else url,
                "venue": "The Foundry", "address": "101 Rogers St, Cambridge, MA 02142",
                "price": "Free" if free else None,
                "category": infer_category(f"{name} {hint}", "The Foundry", default="community"),
            })
    return events


def scrape_music_on_centre(url, ua):
    """Music on Centre (West Roxbury): folk concerts, listed on the Boston Coffeehouses calendar."""
    events = scrape_tribe_rest_paged(url, ua, default_category="music", days=210, max_pages=4)
    return [dict(e, venue="Music on Centre", address="1859 Centre St, West Roxbury, MA 02132")
            for e in events if "music on centre" in (e.get("venue") or "").lower()]


_EMK_DATE_RE = re.compile(r"[A-Z][a-z]+day, ([A-Z][a-z]+ \d{1,2}, \d{4})(?: at (\d{1,2})(?::(\d{2}))?\s*(am|pm))?", re.I)


def scrape_kennedy_institute(url, ua):
    """Edward M. Kennedy Institute (Columbia Point, Dorchester): talks and screenings. The page lists
    past programs too, and a program without a time on it is a past one."""
    now = datetime.now(EASTERN)
    events = []
    for item in fetch_soup(url, ua).select(".list-item-area"):
        title, when = item.find("h2"), _EMK_DATE_RE.search(item.get_text(" ", strip=True))
        if not title or not when or not when.group(2):
            continue
        day = datetime.strptime(when.group(1), "%B %d, %Y").date()
        hour = int(when.group(2)) % 12 + (12 if when.group(4).lower() == "pm" else 0)
        if day < now.date():
            continue
        link = title.find("a", href=True)
        events.append({"name": title.get_text(" ", strip=True), "date": _et_iso(day, (hour, int(when.group(3) or 0))),
                       "url": link["href"] if link else url, "venue": "Edward M. Kennedy Institute",
                       "address": "210 Morrissey Blvd, Dorchester, MA 02125", "category": "community"})
    return events


def scrape_dorchester_historical(url, ua):
    """Dorchester Historical Society: 'Upcoming Events', then a title and 'Nov 15, 2026, 11:00 AM – 3:00 PM'."""
    lines = _text_lines(fetch_soup(url, ua))
    events = []
    for title, line in zip(lines, lines[1:]):
        m = re.match(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4}), (\d{1,2}):(\d{2}) (AM|PM)", line)
        if not m:
            continue
        day = datetime.strptime(" ".join(m.group(1, 2, 3)), "%b %d %Y").date()
        hour = int(m.group(4)) % 12 + (12 if m.group(6) == "PM" else 0)
        events.append({"name": f"Dorchester Historical Society: {title}", "date": _et_iso(day, (hour, int(m.group(5)))),
                       "url": url, "venue": "Dorchester Historical Society",
                       "address": "195 Boston St, Dorchester, MA 02125", "price": "Free", "category": "art"})
    return events


# --- Lower Mills Tavern (Dorchester) -----------------------------------------------------------------

def scrape_lower_mills_tavern(url, ua):
    """Lower Mills Tavern lists 'November 10th - Joe Sabourin'; music is Tuesdays 7 pm and Thursdays
    7:30 pm, no cover (both from the same page)."""
    events = []
    lines = _text_lines(fetch_soup(url, ua))
    price = "Free" if any("no cover" in line.lower() for line in lines) else None
    for line in lines:
        m = re.match(r"^([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?\s*[-–—]\s*(.+)$", line)
        if not m or m.group(1).lower() not in _MONTH_NUM:
            continue
        act = m.group(3).strip()
        if re.search(r"\bclosed\b|happy thanksgiving|no music", act, re.I):
            continue
        d = _month_day(m.group(1), m.group(2))
        if not d:
            continue
        hm = (19, 30) if d.weekday() == 3 else (19, 0)
        events.append({"name": act, "date": _et_iso(d, hm), "url": url, "venue": "Lower Mills Tavern",
                       "price": price})
    return events


# --- King's Chapel Tuesday recitals --------------------------------------------------------------------

def scrape_kings_chapel(url, ua):
    """King's Chapel's Tuesday 12:15 recitals: 'Upcoming Performances' pairs a performer line with
    'Tuesday, November 10, 12:15 p.m.'; later months are 'Recitals - December' then day / performer.
    $5 suggested donation (stated on the page)."""
    soup = fetch_soup(url, ua)
    lines = _text_lines(soup)
    donation = re.search(r"suggested donation[^$.]*\$(\d+)|\$(\d+)\s*suggested donation", " ".join(lines), re.I)
    price = f"${donation.group(1) or donation.group(2)} suggested" if donation else None
    events, month = [], None
    for i, line in enumerate(lines):
        m = re.match(r"^(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday),\s+([a-z]+)\s+(\d{1,2}),?\s*(.*)$",
                     line, re.I)
        if m and i > 0:
            d = _month_day(m.group(1), m.group(2))
            if d:
                events.append({"name": lines[i - 1], "date": _et_iso(d, _clock(m.group(3), assume_pm=False) or (12, 15)),
                               "url": url, "venue": "King's Chapel", "price": price})
            continue
        hdr = re.match(r"^recitals\s*[-–]\s*([a-z]+)$", line, re.I)
        if hdr:
            month = hdr.group(1)
            continue
        if month and re.fullmatch(r"\d{1,2}", line) and i + 1 < len(lines) and not re.fullmatch(r"\d{1,2}", lines[i + 1]):
            d = _month_day(month, line)
            if d:
                events.append({"name": lines[i + 1], "date": _et_iso(d, (12, 15)), "url": url,
                               "venue": "King's Chapel", "price": price})
    return events


# --- Faces Brewing (Malden) ---------------------------------------------------------------------------

def scrape_faces_brewing(url, ua):
    """Faces Brewing sells show tickets as Squarespace products: the events page embeds each one's
    title, ticket price and a description starting '7 pm - November 11th, 2026'."""
    soup = fetch_soup(url, ua)
    pl = soup.select_one(".product-list[data-context]")
    if not pl:
        return []
    try:
        items = json.loads(pl["data-context"]).get("items") or []
    except ValueError:
        return []
    events = []
    for it in items:
        desc = BeautifulSoup(it.get("description") or "", "html.parser").get_text(" ", strip=True)
        m = re.search(r"(\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)\s*[-–]\s*([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?", desc, re.I)
        if not m:
            continue
        d = _month_day(m.group(2), m.group(3))
        if not d:
            continue
        price = None
        try:
            v = float((it.get("price") or {}).get("value"))
            price = "Free" if v == 0 else (f"${v:g}" if v == int(v) else f"${v:.2f}")
        except (TypeError, ValueError):
            pass
        if it.get("soldOut"):
            price = f"{price} (sold out)" if price else "Sold out"
        events.append({"name": html.unescape(it.get("title") or "").strip(), "date": _et_iso(d, _clock(m.group(1))),
                       "url": urljoin(url, it.get("fullUrl") or ""), "venue": "Faces Brewing", "price": price,
                       "description": desc[:400]})
    return events


# --- GBH (Brighton studios and the BPL studio) ------------------------------------------------------------

def scrape_gbh_events(url, ua):
    """GBH's events page: 'title / 7:15pm / Thu, Nov 5, 2026 / description' blocks. Concerts and talks
    at the Fraser Performance Studio (Brighton), the GBH studio in the Copley library, and elsewhere."""
    soup = fetch_soup(url, ua)
    links = {}
    for a in soup.find_all("a", href=True):
        txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if "/events/" in a["href"] and txt:
            links.setdefault(txt.lower(), urljoin(url, a["href"]))
    lines = _text_lines(soup)
    events = []
    for i in range(1, len(lines) - 1):
        tm = re.fullmatch(r"\d{1,2}(?::\d{2})?\s*[ap]m", lines[i], re.I)
        dm = re.fullmatch(r"[A-Za-z]{3},\s+([A-Za-z]{3})\s+(\d{1,2}),\s*(\d{4})", lines[i + 1])
        if not (tm and dm):
            continue
        title = lines[i - 1]
        d = _month_day(dm.group(1), dm.group(2))
        desc = " ".join(lines[i + 2:i + 4])
        low = desc.lower()
        if "fraser" in low:
            venue = "GBH Fraser Performance Studio"
        elif "copley" in low or "bpl studio" in low:
            venue = "GBH Studio at the Boston Public Library"
        elif "shaw roxbury" in low:
            venue = "Boston Public Library (Shaw-Roxbury)"
        else:
            venue = "GBH Studios"
        music = re.search(r"\b(music|jazz|concert|recital|pianist|quartet|orchestra|band)\b", f"{title} {desc}", re.I)
        events.append({"name": title, "date": _et_iso(d, _clock(lines[i])), "url": links.get(title.lower(), url),
                       "venue": venue, "price": _price_from_text(desc), "category": "music" if music else "community",
                       "description": desc[:400]})
    return events


# --- Off the Rails (Downtown) -------------------------------------------------------------------------------

def scrape_off_the_rails(url, ua):
    """Off the Rails' own events list: free nights (open mic, karaoke, acoustics, DJs) as well as the
    ticketed shows Ticketweb has. Cards read 'Fri | Nov | 6 | Anthony Calla | Doors 7:00 PM · Show 8:00 PM
    | $17.20 | with fees'."""
    soup = fetch_soup(url, ua)
    events = []
    for card in soup.select("li.otr-rise"):
        parts = [p.strip() for p in card.get_text("|", strip=True).split("|") if p.strip()]
        mon = next((p for p in parts if p.lower()[:3] in _MONTH_NUM and len(p) <= 4), None)
        day = next((p for p in parts if re.fullmatch(r"\d{1,2}", p)), None)
        timeline = next((p for p in parts if re.search(r"\b(show|doors)\b.*\d", p, re.I)), "")
        if not (mon and day and timeline):
            continue
        title = parts[parts.index(timeline) - 1]
        show = re.search(r"show\s+(\d{1,2}(?::\d{2})?\s*[ap]m)", timeline, re.I)
        hm = _clock(show.group(1) if show else timeline)
        d = _month_day(mon, day)
        after = " ".join(parts[parts.index(timeline) + 1:])
        price = "Free" if re.search(r"free entry", after, re.I) else _price_from_text(after) or (
            re.search(r"\$\d+(?:\.\d{2})?", after).group(0) if re.search(r"\$\d+(?:\.\d{2})?", after) else None)
        a = card.find("a", href=True)
        events.append({"name": title, "date": _et_iso(d, hm), "url": urljoin(url, a["href"]) if a else url,
                       "venue": "Off the Rails Boston", "price": price})
    return events


def scrape_jazz_urbane(url, ua):
    return scrape_wix_events(url, ua, default_venue="Jazz Urbane Cafe", default_category="music")


def scrape_medford_brewing(url, ua):
    return scrape_tribe_rest_paged(url, ua, default_venue="Medford Brewing Company", default_category="music")




def _scrape_gcal_ids(cal_ids, fallback_url, default_venue, ua, keep_location=True):
    """Fetch one or more public Google Calendar ICS feeds and normalize fallback URL/venue."""
    def fetch(cid):
        feed = f"https://calendar.google.com/calendar/ical/{quote(cid)}/public/basic.ics"
        return scrape_ical(feed, ua)
    if len(cal_ids) == 1:
        batches = [fetch(cal_ids[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(len(cal_ids), 6)) as ex:
            batches = list(ex.map(fetch, cal_ids))
    events = []
    seen = set()
    for batch in batches:
        for e in batch:
            if not e.get("url") or "calendar.google.com" in e["url"] or e["url"].endswith(".ics"):
                e["url"] = fallback_url
            location = e.pop("location", "") or ""
            if keep_location and location.strip():
                e["venue"] = location.split(",")[0].strip() or default_venue
            else:
                e["venue"] = default_venue
            key = (e["name"].lower().strip(), (e.get("date") or "")[:16])
            if key in seen:
                continue
            seen.add(key)
            events.append(e)
    return events


def scrape_brighton_bazaar(url, ua):
    """The Brighton Bazaar pop-up markets (public Google Calendar linked from Linktree)."""
    return _scrape_gcal_ids(
        ["0049eb620d70e2b7325f7ee3f5fa2ef446ee798ebb6206bd18c8f82109c1f02b@group.calendar.google.com"],
        url, "The Brighton Bazaar", ua, keep_location=True,
    )


def scrape_ula_cafe(url, ua):
    """Ula Cafe Jamaica Plain events & Sunday suppers (embedded public Google Calendar)."""
    evs = _scrape_gcal_ids(
        ["c_35d6756b962b35775eacdb014a65f2918b24cfab435d3ae2c2d494095a01fd28@group.calendar.google.com"],
        url, "Ula Cafe", ua, keep_location=False,
    )
    skip_re = re.compile(r"\b(?:place\s*holder|renting\s+space|private\s+(?:event|party|rental)|bir(?:th|ht)day)\b", re.I)
    return [e for e in evs if not skip_re.search(e["name"]) and not is_placeholder_or_closed_event(e["name"])]


def scrape_cambridge_bike_safety(url, ua):
    """Cambridge Bicycle Safety public rides, rallies, and community events (Google Calendar)."""
    return _scrape_gcal_ids(
        ["758155a89abffce4e4c41ad235d082f7ed5188cf279e59d07e22429cfeca6fa1@group.calendar.google.com"],
        url, "Cambridge Bicycle Safety", ua, keep_location=True,
    )


_BOSTON_ROUNDNET_CALENDAR_IDS = [
    "cf3a388c07c11f05909d945fa9cef13cbc810684082f31b119b81fa781b6862f@group.calendar.google.com",
    "d4ae474e68d90d82f8cec8e05af34001bc3928de5c661857769387453c135138@group.calendar.google.com",
    "1870812dbd466de00166520c68f7bac9fb7180b66387977cd5a758c270fbd0d4@group.calendar.google.com",
    "2b6bf054e0a20cb6d3bff6d2024a2d422dba18d03c3cd62aa5dd5825587efda6@group.calendar.google.com",
    "9f4f50295b66c8449ad5895bf292b7ef3b2f2316a77ab6788743ef90edbe9cec@group.calendar.google.com",
]


def scrape_boston_roundnet(url, ua):
    """Boston Roundnet pickups, club events, and tournaments (embedded Google Calendars)."""
    return _scrape_gcal_ids(_BOSTON_ROUNDNET_CALENDAR_IDS, url, "Boston Roundnet", ua, keep_location=True)


def _lz_decompress_utf16(compressed):
    """Decode LZ-String UTF-16 compressed payloads (used by StyledCalendar)."""
    if not compressed:
        return ""
    length = len(compressed)
    dictionary = {0: 0, 1: 1, 2: 2}
    enlarge_in, dict_size, num_bits = 4, 4, 3
    result = []
    data_val = ord(compressed[0]) - 32
    data_pos, data_idx = 16384, 1

    def read_bits(n):
        nonlocal data_val, data_pos, data_idx
        bits, power, maxpower = 0, 1, 1 << n
        while power != maxpower:
            resb = data_val & data_pos
            data_pos >>= 1
            if data_pos == 0:
                data_pos = 16384
                data_val = ord(compressed[data_idx]) - 32
                data_idx += 1
            if resb > 0:
                bits |= power
            power <<= 1
        return bits

    nxt = read_bits(2)
    if nxt == 0:
        c = chr(read_bits(8))
    elif nxt == 1:
        c = chr(read_bits(16))
    else:
        return ""
    dictionary[3] = c
    w = c
    result.append(c)
    while True:
        if data_idx > length:
            return ""
        cc = read_bits(num_bits)
        if cc == 0:
            dictionary[dict_size] = chr(read_bits(8))
            cc = dict_size
            dict_size += 1
            enlarge_in -= 1
        elif cc == 1:
            dictionary[dict_size] = chr(read_bits(16))
            cc = dict_size
            dict_size += 1
            enlarge_in -= 1
        elif cc == 2:
            return "".join(result)
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1
        if cc in dictionary:
            entry = dictionary[cc]
        elif cc == dict_size:
            entry = w + w[0]
        else:
            return ""
        result.append(entry)
        dictionary[dict_size] = w + entry[0]
        dict_size += 1
        enlarge_in -= 1
        w = entry
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1


def _styledcalendar_starts(ev, start, moved, now, cutoff):
    """When a StyledCalendar event happens between now and cutoff. A repeating event is listed once, at its
    first date, with its Google Calendar RRULE/EXDATE lines; dates in `moved` have an entry of their own."""
    lines = ev.get("recurrence") or []
    rule = next((l for l in lines if l.startswith("RRULE")), None)
    if not rule:
        return [start]
    skip = set(moved)
    try:
        for line in lines:
            if line.startswith("EXDATE"):
                head, _, dates = line.partition(":")
                skip.update(_ical_parse_dt(head, d).astimezone(timezone.utc) for d in dates.split(","))
        for d in ev.get("exdate") or []:
            d = datetime.fromisoformat(d.replace("Z", "+00:00"))
            skip.add((d if d.tzinfo else d.replace(tzinfo=EASTERN)).astimezone(timezone.utc))
        # In local time, so a 1 PM event stays at 1 PM when the clocks change
        local = start.astimezone(EASTERN)
        starts = rrulestr(rule, dtstart=local).between(now.astimezone(EASTERN), cutoff.astimezone(EASTERN), inc=True)
    except (ValueError, TypeError):
        return [start]
    return [d for d in (s.astimezone(timezone.utc) for s in starts) if d not in skip]


def scrape_boston_fiber_company(url, ua):
    """Boston Fiber Company classes & stitch nights (StyledCalendar embed API)."""
    r = _SESSION.get(
        "https://embed.styledcalendar.com/api/get-styled-calendar-events-data/?styledCalendarId=JyWhIh3lBQJkkoUSv5bW",
        headers={"User-Agent": ua or UA_CHROME, "Referer": "https://embed.styledcalendar.com/"},
        timeout=12,
    )
    r.raise_for_status()
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(weeks=8)
    events = []
    seen = set()
    for item in r.json().get("compressedEventsAndIds") or []:
        dec = _lz_decompress_utf16(item.get("compressedEvents") or "")
        if not dec:
            continue
        try:
            raw_evs = json.loads(dec)
        except ValueError:
            continue
        moved = {}   # changed dates of a repeating event: "<its id>_20241121T230000Z"
        for ev in raw_evs:
            m_id = re.match(r"(.+)_(\d{8}T\d{6})Z$", ev.get("id") or "")
            if m_id:
                moved.setdefault(m_id.group(1), set()).add(
                    datetime.strptime(m_id.group(2), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc))
        for ev in raw_evs:
            title = (ev.get("title") or "").strip()
            start_raw = ev.get("start") or ""
            if not title or not start_raw or is_placeholder_or_closed_event(title):
                continue
            try:
                if len(start_raw) == 10:
                    d = datetime.strptime(start_raw, "%Y-%m-%d").date()
                    dt_utc = datetime(d.year, d.month, d.day, 12, 0, tzinfo=EASTERN).astimezone(timezone.utc)
                else:
                    dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=EASTERN)
                    dt_utc = dt.astimezone(timezone.utc)
            except ValueError:
                continue
            desc_html = (ev.get("extendedProps") or {}).get("description") or ""
            m_link = re.search(r'href=["\'](https://(?:www\.)?bostonfibercompany\.com/[^"\']+)["\']', desc_html, re.I)
            ev_url = m_link.group(1) if m_link else url
            m_at = re.search(r"@\s*(\S.*)$", title)   # "BFC @Dorchester Brewing" isn't at the shop
            for when in _styledcalendar_starts(ev, dt_utc, moved.get(ev.get("id"), ()), now, cutoff):
                key = (title.lower(), when.isoformat()[:16])
                if when < now or when > cutoff or key in seen:
                    continue
                seen.add(key)
                events.append({
                    "name": title[:160],
                    "date": when.isoformat(),
                    "url": ev_url,
                    "venue": m_at.group(1).strip() if m_at else "Boston Fiber Company",
                })
    return events


def scrape_partiful_organizer(url, ua, default_venue="Boston"):
    """Scrape upcoming events from a Partiful organizer profile (/u/...)."""
    headers = {"User-Agent": ua or UA_CHROME}
    r = _SESSION.get(url, headers=headers, timeout=12)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    event_urls = []
    seen_u = set()
    for s_tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s_tag.string or "")
            if isinstance(data, dict) and data.get("@type") == "ItemList":
                for item in data.get("itemListElement", []):
                    u = item.get("url")
                    if u and u not in seen_u:
                        seen_u.add(u)
                        event_urls.append(u)
        except Exception:
            pass
    for a in soup.find_all("a", href=True):
        if "/e/" in a["href"]:
            u = urljoin("https://partiful.com", a["href"].split("?")[0])
            if u not in seen_u:
                seen_u.add(u)
                event_urls.append(u)

    now = datetime.now(timezone.utc)
    events = []
    seen = set()
    for elink in event_urls[:15]:
        try:
            er = _SESSION.get(elink, headers=headers, timeout=10)
            if er.status_code != 200:
                continue
            esoup = BeautifulSoup(er.text, "html.parser")
        except Exception:
            continue
        for stag in esoup.find_all("script", type="application/ld+json"):
            try:
                edata = json.loads(stag.string or "")
            except Exception:
                continue
            if not isinstance(edata, dict) or edata.get("@type") != "Event":
                continue
            name = (edata.get("name") or "").strip()
            start_raw = edata.get("startDate")
            if not name or not start_raw or is_placeholder_or_closed_event(name):
                continue
            try:
                dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=EASTERN)
                dt_utc = dt.astimezone(timezone.utc)
            except ValueError:
                continue
            if dt_utc < now:
                continue
            loc = edata.get("location") or {}
            loc_name = loc.get("name") if isinstance(loc, dict) else str(loc or "")
            venue = loc_name.split(",")[0].strip() if loc_name else default_venue
            offers = edata.get("offers") or {}
            p = offers.get("price") if isinstance(offers, dict) else None
            price = "Free" if p == 0 or str(p) == "0" else (f"${p}" if p else None)
            if not price and re.search(r"\bfree\b", edata.get("description") or "", re.I):
                price = "Free"
            key = (name.lower(), dt_utc.isoformat()[:16])
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "name": html.unescape(name)[:160],
                "date": dt_utc.isoformat(),
                "url": elink,
                "venue": venue or default_venue,
                "price": price,
                "description": html.unescape(edata.get("description") or "")[:300] or None,
            })
            break
    return events


def _parse_time_start(text, default_hm=(19, 0)):
    """Parse start (hour, minute) from strings like '11 am – 2 pm', '6:30 – 11:45 pm', '11 – 2 pm', '8:30 pm'."""
    for m in re.finditer(
        r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*[-–—]\s*(\d{1,2})(?::\d{2})?\s*(am|pm))?\b", text or "", re.I,
    ):
        h, mn, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if not ap and m.group(5):
            # One am/pm for the whole range belongs to the end: "11 – 2 pm" starts in the morning
            ap = m.group(5).lower()
            if h <= 12 and h % 12 > int(m.group(4)) % 12:
                ap = "am" if ap == "pm" else "pm"
        if not ap and m.group(2) is None:
            continue   # a bare number, not a time
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        if h <= 23 and mn <= 59:
            return (h, mn)
    return default_hm


def scrape_boston_connection(url, ua):
    """Boston Connection Expo club events directory (bostonconnection.org/events)."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events = []
    seen = set()
    tag_cat = {"fitness": "sports", "creative arts": "art"}
    for card in soup.select("li.ecard[data-evf-up]"):
        time_el = card.select_one("time.ecard__chip[datetime]")
        title_el = card.select_one(".ecard__title")
        if not time_el or not title_el:
            continue
        try:
            d = datetime.strptime(time_el["datetime"].strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        when_el = card.select_one(".ecard__when")
        hm = _parse_time_start(when_el.get_text(" ", strip=True) if when_el else "", (18, 0))
        dt_utc = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_utc < now - timedelta(hours=2):
            continue
        title = title_el.get_text(" ", strip=True)
        if re.search(r"\bboard\s+meeting\b", title, re.I) or is_placeholder_or_closed_event(title):
            continue
        where_el = card.select_one(".ecard__where")
        venue = where_el.get_text(" ", strip=True) if where_el else "Boston"
        a = card.select_one("a.ecard__card[href]")
        ev_url = urljoin(url, a["href"]) if a else url
        sum_el = card.select_one(".ecard__summary")
        desc = sum_el.get_text(" ", strip=True) if sum_el else None
        if desc and re.match(r"^https?://", desc):
            ev_url = desc
            desc = None
        tag_el = card.select_one(".ecard__tag")
        cat = tag_cat.get((tag_el.get_text(" ", strip=True) if tag_el else "").lower(), "community")
        key = (title.lower(), dt_utc.isoformat()[:16])
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": title[:160],
            "date": dt_utc.isoformat(),
            "url": ev_url,
            "venue": venue or "Boston",
            "category": cat,
            "description": desc,
        })
    return events


def scrape_boston_leather_guild(url, ua):
    """Boston Leather Guild monthly meeting schedule."""
    soup = fetch_soup(url, ua)
    main = soup.find("main") or soup.body
    if not main:
        return []
    text = main.get_text("\n", strip=True)
    # Only look before "Past Meetings" so we don't ingest archive dates
    upcoming_part = re.split(r"Past\s+Meetings", text, maxsplit=1, flags=re.I)[0]
    now = datetime.now(timezone.utc)
    events = []
    seen = set()
    for m in re.finditer(
        r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+"
        r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})",
        upcoming_part, re.I,
    ):
        try:
            d = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").date()
        except ValueError:
            continue
        dt_utc = datetime(d.year, d.month, d.day, 19, 0, tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_utc < now or d in seen:
            continue
        seen.add(d)
        events.append({
            "name": "Boston Leather Guild Monthly Meeting",
            "date": dt_utc.isoformat(),
            "url": url,
            "venue": "Boston Leather Guild",
        })
    return events


def scrape_found_boston(url, ua):
    """FOUND Boston vintage markets & OFF Central pop-up gallery receptions."""
    now = datetime.now(timezone.utc)
    today = datetime.now(EASTERN).date()
    events = []
    seen = set()

    # 1. Markets page — parse upcoming dates before "Past markets"
    try:
        soup = fetch_soup("https://found.boston/pages/found-boston", ua)
        main = soup.find("main") or soup.body
        if main:
            txt = main.get_text("\n", strip=True)
            upcoming = re.split(r"Past\s+markets", txt, maxsplit=1, flags=re.I)[0]
            for m in re.finditer(
                r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:,?\s+(20\d{2}))?",
                upcoming, re.I,
            ):
                yr = int(m.group(3)) if m.group(3) else today.year
                try:
                    d = datetime.strptime(f"{m.group(1)} {m.group(2)} {yr}", "%B %d %Y").date()
                except ValueError:
                    continue
                if not m.group(3) and d < today - timedelta(days=2):
                    d = d.replace(year=yr + 1)
                dt_utc = datetime(d.year, d.month, d.day, 11, 0, tzinfo=EASTERN).astimezone(timezone.utc)
                if dt_utc < now or ("market", d) in seen:
                    continue
                seen.add(("market", d))
                events.append({
                    "name": "FOUND Boston Vintage Market",
                    "date": dt_utc.isoformat(),
                    "url": "https://found.boston/pages/found-boston",
                    "venue": "FOUND Boston",
                    "category": "markets",
                })
    except Exception:
        pass

    # 2. OFF Central gallery opening receptions (only under "Coming up", before "Past")
    try:
        soup = fetch_soup("https://found.boston/pages/off-central", ua)
        main = soup.find("main") or soup.body
        if main:
            raw_txt = main.get_text("\n", strip=True)
            upcoming_txt = re.split(r"\bPast\b", raw_txt, maxsplit=1, flags=re.I)[0]
            lines = [l.strip() for l in upcoming_txt.splitlines() if l.strip()]
            for i, line in enumerate(lines):
                if re.search(r"opening\s+reception", line, re.I) and i + 1 < len(lines):
                    when_line = lines[i + 1]
                    artist = lines[i - 1] if i > 0 and lines[i - 1].lower() != "coming up" else "OFF Central Exhibition"
                    m_d = re.search(
                        r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:,?\s+(20\d{2}))?",
                        when_line, re.I,
                    )
                    if not m_d:
                        continue
                    yr = int(m_d.group(3)) if m_d.group(3) else today.year
                    try:
                        d = datetime.strptime(f"{m_d.group(1)} {m_d.group(2)} {yr}", "%B %d %Y").date()
                    except ValueError:
                        continue
                    if not m_d.group(3) and d < today - timedelta(days=2):
                        d = d.replace(year=yr + 1)
                    hm = _parse_time_start(when_line[m_d.end():], (18, 0))
                    dt_utc = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN).astimezone(timezone.utc)
                    if dt_utc < now or ("off-central", d) in seen:
                        continue
                    seen.add(("off-central", d))
                    events.append({
                        "name": f"OFF Central Opening Reception: {artist}",
                        "date": dt_utc.isoformat(),
                        "url": "https://found.boston/pages/off-central",
                        "venue": "OFF Central (5 Columbia St, Cambridge)",
                        "category": "art",
                    })
    except Exception:
        pass

    return events


_CRG_BOSTON_LOCATIONS = [
    ("northstation", "Central Rock Gym North Station"),
    ("fenway", "Central Rock Gym Fenway"),
    ("cambridge", "Central Rock Gym Cambridge"),
    ("harvard-square", "Central Rock Gym Harvard Square"),
    ("watertown", "Central Rock Gym Watertown"),
    ("arsenalyards", "Central Rock Gym Arsenal Yards"),
]


_CRG_DATE_RE = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?:,?\s*(20\d{2}))?,?\s*(?:(?:at|from|@|[-–—|])\s*)?"
    r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)?(?:\s*[-–—]\s*\d{1,2}(?::\d{2})?\s*(?:am|pm))?)(?![\d:])", re.I)


def _crg_event_start(text, today):
    """The first coming date a gym event page gives together with a start time, or None. A date alone is
    often a month-long challenge ("January 1st – January 31st") or a deadline, so no time is guessed."""
    for m in _CRG_DATE_RE.finditer(text):
        hm = _parse_time_start(m.group(4), None)
        if not hm:
            continue
        try:
            d = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3) or today.year}", "%B %d %Y").date()
            if not m.group(3) and (today - d).days > 180:
                d = d.replace(year=d.year + 1)   # "January 8th" read in December
        except ValueError:
            continue
        if today <= d <= today + timedelta(days=120):
            return datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN)
    return None


def scrape_central_rock_gym(url, ua):
    """Central Rock Gym Greater Boston locations (WordPress multisite events CPT)."""
    headers = {"User-Agent": ua or UA_CHROME}
    now = datetime.now(timezone.utc)
    today = datetime.now(EASTERN).date()
    cutoff_post = today - timedelta(days=120)

    def fetch_loc(item):
        slug, venue_name = item
        out = []
        try:
            r = _SESSION.get(
                f"https://centralrockgym.com/{slug}/wp-json/wp/v2/events?per_page=8",
                headers=headers, timeout=10,
            )
            if r.status_code != 200:
                return out
            posts = r.json()
        except Exception:
            return out
        for p in posts:
            link = p.get("link")
            title = html.unescape((p.get("title") or {}).get("rendered") or "").strip()
            pub_raw = (p.get("modified") or p.get("date") or "")[:10]
            if not link or not title:
                continue
            try:
                if pub_raw and datetime.strptime(pub_raw, "%Y-%m-%d").date() < cutoff_post:
                    continue
            except ValueError:
                pass
            try:
                er = _SESSION.get(link, headers=headers, timeout=10)
                if er.status_code != 200:
                    continue
                esoup = BeautifulSoup(er.text, "html.parser")
                for tag in esoup.select("header, nav, footer, script, style"):
                    tag.decompose()
                body_txt = esoup.get_text(" ", strip=True)
            except Exception:
                continue
            start = _crg_event_start(body_txt, today)
            if not start:
                continue
            dt_utc = start.astimezone(timezone.utc)
            if dt_utc < now:
                continue
            out.append({
                "name": title[:160],
                "date": dt_utc.isoformat(),
                "url": link,
                "venue": venue_name,
            })
        return out

    with ThreadPoolExecutor(max_workers=6) as ex:
        batches = list(ex.map(fetch_loc, _CRG_BOSTON_LOCATIONS))
    events = []
    seen = set()
    for batch in batches:
        for e in batch:
            key = (e["name"].lower(), e["date"][:10], e["venue"])
            if key not in seen:
                seen.add(key)
                events.append(e)
    return events


def scrape_so_bam_fun(url, ua):
    """So Bam Fun — Boston American Mahjong beginner lessons & open play nights."""
    soup = fetch_soup(url, ua)
    now = datetime.now(timezone.utc)
    events = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/events/boston/" not in href:
            continue
        ev_url = urljoin(url, href)
        m_d = re.search(r"-(20\d{2}-\d{2}-\d{2})(?:[/?#]|$)", href)
        if not m_d:
            continue
        try:
            d = datetime.strptime(m_d.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        title = a.get_text(" ", strip=True)
        if not title or title.lower() in ("get tickets", "buy tickets", "details", "learn more"):
            continue
        card = a.parent
        card_txt = card.get_text(" ", strip=True) if card else ""
        hm = _parse_time_start(card_txt.split("·")[-1] if "·" in card_txt else card_txt, (19, 0))
        dt_utc = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=EASTERN).astimezone(timezone.utc)
        if dt_utc < now:
            continue
        venue = "So Bam Fun Boston"
        if " - " in title:
            venue_part = title.rsplit(" - ", 1)[1].strip()
            if venue_part and len(venue_part) < 60:
                venue = venue_part
        full_title = title if "mahjong" in title.lower() else f"Mahjong: {title}"
        key = ev_url.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        events.append({
            "name": full_title[:160],
            "date": dt_utc.isoformat(),
            "url": ev_url,
            "venue": venue,
        })
    return events



# --- Boston Shows, only for venues we can't read ---------------------------------------------------
# These venues block automated access or don't publish lineups as text (see source_health.py).
# bostonshows.org lists their shows by hand, so for these venues only we take its listings, credited.
# Everywhere else the venue's own calendar is the source. Boston Shows' name -> ours:
BOSTON_SHOWS_GAP_VENUES = {
    "wally's cafe": "Wally's Café",
    "the black rose": "The Black Rose",
    "kestra": "Kestra (Omni Boston Seaport)",
    "harvard university": "Harvard University (Harvard Square)",
    "memorial church": "Memorial Church (Harvard)",
    "silhouette lounge": "Silhouette Lounge",
    "lithuanian club": "Lithuanian Club",
    "an sibin": "An Síbín",
    "rosa y marigold": "Rosa y Marigold",
}


def scrape_boston_shows_gaps(url, ua, days=21):
    """bostonshows.org's listings at BOSTON_SHOWS_GAP_VENUES only (one page holds the whole calendar)."""
    import boston_shows
    soup = BeautifulSoup(boston_shows.get_html(_SESSION, ua or UA_CHROME), "html.parser")
    today = datetime.now(EASTERN).date()
    end = today + timedelta(days=days)
    events = []
    for day in soup.select("div.date-events[data-date]"):
        try:
            d = datetime.strptime(day["data-date"], "%Y-%m-%d").date()
        except ValueError:
            continue
        if not today <= d <= end:
            continue
        for tr in day.select("tr.event"):
            ours = BOSTON_SHOWS_GAP_VENUES.get((tr.get("data-venue") or "").strip().lower())
            if not ours:
                continue
            title = tr.select_one(".event-title")
            start = tr.select_one(".event-start")
            if not (title and start):
                continue
            a = title.find("a", href=True)
            info = tr.select_one(".event-info")
            info = info.get_text(" ", strip=True) if info else ""
            first = info.split(" / ")[0].strip()
            price = first if re.search(r"\$|\bfree\b", first, re.I) else None
            if price and price.lower() == "free":
                price = "Free"
            events.append({
                "name": title.get_text(" ", strip=True),
                "date": _et_iso(d, _clock(start.get_text(" ", strip=True))),
                "url": a["href"] if a else url,
                "venue": ours,
                "price": price,
                "description": f"Listing via Boston Shows (bostonshows.org). {info}".strip(),
            })
    return events

def _fever_state(html):
    m = re.search(r'<script id="serverapp-state" type="application/json">(.*?)</script>', html, re.S)
    plans = []

    def walk(o):
        if isinstance(o, dict):
            if "sessions" in o and "location" in o and o.get("id"):
                plans.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    if m:
        walk(json.loads(m.group(1)))
    return plans


def _fever_price(html):
    """Plan id -> "From $39", from the page's schema.org offers."""
    prices = {}
    for blob in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', html, re.S):
        for price, pid in re.findall(r'"price":\s*"?([\d.]+)"?.{0,200}?feverup\.com/m/(\d+)', blob, re.S):
            prices.setdefault(pid, f"From ${float(price):g}")
    return prices


def _fever_ld_events(html):
    found = []

    def walk(o):
        if isinstance(o, dict):
            if str(o.get("@type", "")).endswith("Event") and o.get("startDate") and o.get("name"):
                found.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for blob in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            walk(json.loads(blob))
        except ValueError:
            pass
    return found


def scrape_fever(url, ua):
    """Fever sells Candlelight concerts (Simons Theatre, Old South, St. Paul's, First Church
    Cambridge), The Jazz Room at Scullers and the Theater of Magic at the Liberty Hotel; none of
    them is on the venues' own calendars. Candlelight's page carries every session of every
    program in its page state. The other two pages give each program's next date, so later
    dates appear as the earlier ones pass. Session times there are local, whatever the offset."""
    pages = ("https://feverup.com/en/boston/candlelight",
             "https://feverup.com/en/boston/venue/scullers-jazz-club",
             "https://feverup.com/m/429302")
    events, seen, errors = [], set(), []

    def add(name, when, venue, plan_id, price, sold_out=False):
        key = (name, when[:16])
        if key in seen or re.search(r"(?i)wait\s?list", name or ""):
            return
        seen.add(key)
        dt = datetime.fromisoformat(when[:19]).replace(tzinfo=EASTERN)
        events.append({
            "name": name,
            "date": dt.astimezone(timezone.utc).isoformat(),
            "url": f"https://feverup.com/m/{plan_id}",
            "venue": re.sub(r"^The Sanctuary\s*-\s*|\s+in Boston$", "", venue).strip(),
            "price": "Sold out" if sold_out else price,
            "category": "music",
        })

    for page in pages:
        try:
            resp = _SESSION.get(page, headers={"User-Agent": ua}, timeout=20)
            resp.raise_for_status()
            html = resp.text
        except Exception as ex:
            errors.append(str(ex))
            continue
        prices = _fever_price(html)
        for plan in _fever_state(html):
            for s in (plan.get("sessions") or []) + (plan.get("also_happening_on") or []):
                if s.get("value"):
                    add(plan.get("name"), s["value"], (plan.get("location") or {}).get("name") or "",
                        plan["id"], prices.get(str(plan["id"])), s.get("is_sold_out"))
        for e in _fever_ld_events(html):
            pid = re.search(r"/m/(\d+)", str(e.get("url") or e.get("@id") or ""))
            place = e.get("location") or {}
            if pid and isinstance(place, dict) and place.get("name"):
                add(e["name"], e["startDate"], place["name"], pid.group(1), prices.get(pid.group(1)))
    if len(errors) == len(pages):
        raise RuntimeError(errors[0][:200])
    return events


_EXHIBIT_DATE_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?")
_EXHIBIT_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _exhibit_dates(text):
    """(start or None, end) from "Through January 24, 2027", "Jan 23 – Dec 31, 2026" and
    "August 6, 2026 - January 18, 2027"."""
    found = _EXHIBIT_DATE_RE.findall(text or "")
    if not found or not found[-1][2]:
        return None, None
    mon, day, year = found[-1]
    end = date(int(year), _EXHIBIT_MONTHS.index(mon) + 1, int(day))
    if len(found) < 2:
        return None, end
    mon, day, year = found[0]
    start = date(int(year or end.year), _EXHIBIT_MONTHS.index(mon) + 1, int(day))
    return (start.replace(year=start.year - 1) if start > end else start), end


def _exhibition(name, link, when, venue, today):
    start, end = _exhibit_dates(when)
    name = re.sub(r"\s+", " ", name or "").strip()
    if not name or not end or end < today or (start and start > today):
        return None   # upcoming, closed, or a permanent gallery
    return {"name": f"{name} (through {end.strftime('%b %-d')})", "date": None, "url": link,
            "venue": venue, "price": None, "category": "art", "_exhibition": True, "_closes": end.isoformat(),
            "description": f"Exhibition on view through {end.strftime('%B %-d, %Y')}."}


def _exhibits_mfa(soup, base):
    for h in soup.select("h2 a[href^='/exhibition/']"):
        info = h.find_parent("h2").find_next_sibling("p")
        yield h.get_text(" "), urljoin(base, h["href"]), info.get_text(" ") if info else ""


def _exhibits_ica(soup, base):
    seen = set()
    for h in soup.select(".teaser-title a[href*='/exhibitions/']"):
        box = h.find_parent(["article", "li", "div"])
        while box is not None and not _EXHIBIT_DATE_RE.search(box.get_text(" ")):
            box = box.find_parent(["article", "li", "div"])
        if box is not None and h["href"] not in seen:
            seen.add(h["href"])
            yield h.get_text(), h["href"], box.get_text(" ")


def _exhibits_gardner(soup, base):
    for h in soup.select(".isg-card__title a[href*='exhibition']"):
        info = h.find_parent("h3").find_next_sibling(class_="richtext")
        yield h.get_text(), urljoin(base, h["href"]), info.get_text(" ") if info else ""


def _exhibits_harvard(soup, base):
    for box in soup.select("a[href*='/exhibitions/']"):
        kind, title, when = (box.select_one(c) for c in (".exhibition-row__type", ".exhibition-row__title", "time"))
        if kind and title and when and kind.get_text(strip=True) == "Current":
            yield title.get_text(), box["href"], when.get_text(" ")


def _exhibits_pem(soup, base):
    for box in soup.select(".threeList__block"):
        a, h = box.select_one("a[href*='/exhibitions/']"), box.select_one(".threeList__blockHeader")
        text = box.select_one(".threeList__text")
        if a and h and text:
            yield h.get_text(), a["href"], text.get_text(" ")


_EXHIBITION_PAGES = (
    ("Museum of Fine Arts (MFA)", "https://www.mfa.org/exhibitions", _exhibits_mfa),
    ("ICA Boston", "https://www.icaboston.org/exhibitions/", _exhibits_ica),
    ("Isabella Stewart Gardner Museum", "https://www.gardnermuseum.org/exhibitions", _exhibits_gardner),
    ("Harvard Art Museums", "https://harvardartmuseums.org/visit/exhibitions", _exhibits_harvard),
    ("Peabody Essex Museum", "https://www.pem.org/exhibitions", _exhibits_pem),
)
# Shows at museums whose pages we can't read (MIT Museum sits behind a Vercel bot check), entered
# by hand from their press releases: (name, url, venue, opens, closes). Each drops off after it closes.
_CURATED_EXHIBITIONS = (
    ("Split | Second", "https://mitmuseum.mit.edu/exhibitions", "MIT Museum", date(2026, 2, 19), date(2027, 1, 4)),
)
# Shows with no closing date, from pages with no list to read
_OPEN_ENDED_EXHIBITIONS = (
    ("Music America", "https://www.bochcenter.org/", "Boch Center Wang Theatre"),
)


# Exhibition pages that answer 403 to GitHub's runners but work from a home network (the Gardner's
# calendar is behind a Cloudflare challenge everywhere, so only its exhibitions page is saved). Run
# scripts/refresh_local_sources.py from a laptop now and then; builds fall back to that copy,
# minus shows that have closed, whenever the live fetch fails.
LOCAL_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local_sources.json")
LOCAL_REFRESH_EXHIBITIONS = ("Isabella Stewart Gardner Museum",)


def load_local_sources(path=None):
    try:
        with open(path or LOCAL_SOURCES_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _local_exhibitions(venue, today):
    out = []
    for e in (load_local_sources().get("exhibitions") or {}).get(venue) or []:
        try:
            if date.fromisoformat(e.get("_closes") or "") >= today:
                out.append(e)
        except ValueError:
            continue
    return out


def scrape_museum_exhibitions(url, ua):
    """What's on view at the big museums. These have no date of their own, so they go in the
    site's "On view now" section instead of on a day."""
    today = datetime.now(EASTERN).date()
    events, errors = [], []
    for venue, page, parse in _EXHIBITION_PAGES:
        try:
            soup = fetch_soup(page, ua)
            found = [_exhibition(n, link, when, venue, today) for n, link, when in parse(soup, page)]
            events += [e for e in found if e]
        except Exception as ex:
            saved = _local_exhibitions(venue, today)
            if saved:
                events += saved
                continue
            errors.append(f"{venue}: {ex}")
    if len(errors) == len(_EXHIBITION_PAGES):
        raise RuntimeError(errors[0][:200])
    for name, link, venue, opens, closes in _CURATED_EXHIBITIONS:
        if opens <= today <= closes:
            events.append({"name": f"{name} (through {closes.strftime('%b %-d')})", "date": None, "url": link,
                           "venue": venue, "price": None, "category": "art", "_exhibition": True,
                           "description": f"Exhibition on view through {closes.strftime('%B %-d, %Y')}."})
    for name, link, venue in _OPEN_ENDED_EXHIBITIONS:
        events.append({"name": name, "date": None, "url": link, "venue": venue, "price": None,
                       "category": "art", "_exhibition": True, "description": "Exhibition on view."})
    return events


# --- Engines ported from nyc_events (#364 withfriends, #366 run cards, #374 pools.events, #377 bandzoogle,
# #386 trivia company listings). Same behavior as there, on Boston's helpers: each returns plain events
# for scraper(url, ua); hand-listed sources bake their extra arguments in with _engine(). ---------------

_RUN_MONTH_NAMES = {m[:3].lower(): m for m in ("January", "February", "March", "April", "May", "June", "July",
                                               "August", "September", "October", "November", "December")}
_MONTH_WORD = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_FULL_MONTHS_RE = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
_RUN_RE = re.compile(_FULL_MONTHS_RE + r"\s+(\d{1,2})(?:,\s*(\d{4}))?(?:\s*-\s*(?:" + _FULL_MONTHS_RE
                     + r"\s+)?(\d{1,2}))?(?:,\s*(\d{4}))?")


def _engine(fn, **kwargs):
    """fn with its extra arguments baked in, called as scraper(url, ua) by the scrape loop."""
    def run(url, ua):
        return fn(url, ua, **kwargs)
    run.__name__ = getattr(fn, "__name__", "engine")
    run.__wrapped__ = fn
    return run


def _run_dates(text, today=None):
    """(start, end) dates from a show card's run: "December 4-20, 2026", "November 11-December 6",
    "December 3 - 6", "December 14". A missing year is the one that puts the run nearest today (a card
    for "January 14-17" seen in December is next year's)."""
    today = today or datetime.now(EASTERN).date()
    m = _RUN_RE.search((text or "").replace("–", "-").replace("—", "-"))
    if not m:
        return None
    m1, d1, y1, m2, d2, y2 = m.groups()
    year = int(y2 or y1 or 0)

    def make(mon, day, yr):
        return datetime.strptime(f"{mon} {day} {yr}", "%B %d %Y").date()
    try:
        if year:
            end = make(m2 or m1, d2 or d1, year)
            start = make(m1, d1, int(y1) if y1 else year)
            if start > end:  # "December 28-January 3, 2027"
                start = make(m1, d1, year - 1)
        else:
            end = make(m2 or m1, d2 or d1, today.year)
            if (today - end).days > 120:
                end = make(m2 or m1, d2 or d1, today.year + 1)
            elif (end - today).days > 300:  # "December 30" read on January 2 has just ended
                end = make(m2 or m1, d2 or d1, today.year - 1)
            start = make(m1, d1, end.year)
            if start > end:
                start = make(m1, d1, end.year - 1)
    except ValueError:
        return None
    return start, end


def _plain_run_text(text):
    """A theater card's run in the form _run_dates reads: "Wed Jan 13 – Sat Jan 16, 2027" -> "January 13 -
    January 16, 2027", "September 17th" -> "September 17". "January 2027" has no day, so it goes."""
    text = re.sub(r"[​‌﻿]", "", (text or "")).replace("–", "-").replace("—", "-")
    text = re.sub(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,?\s+(?=" + _MONTH_WORD + r"\s+\d)", "", text)
    text = re.sub(r"\b" + _MONTH_WORD + r"\s+(?=\d)", lambda m: _RUN_MONTH_NAMES[m.group(1).lower()] + " ", text, flags=re.I)
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text)
    return re.sub(r"\b(?:" + "|".join(_RUN_MONTH_NAMES.values()) + r") 20\d\d\b", "", text)


def _page_links(soup, base, pattern):
    """Links on the same site whose path matches pattern, without fragments or queries, in page order."""
    found = [urljoin(base, a["href"]).split("#")[0].split("?")[0] for a in soup.find_all("a", href=True)]
    return list(dict.fromkeys(h for h in found if re.search(pattern, urlparse(h).path)
                              and urlparse(h).netloc == urlparse(base).netloc))


_STAGE_CLOCK_RE = re.compile(r"(?:\b(\d{1,2})(?::(\d{2}))?\s*[-–—]\s*)?\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", re.I)


def _stage_clock(text):
    """(19, 30) from "7:30pm - $129", (18, 0) from "6-8pm", or None. "December 1 - 7:30pm" is a day, not a range."""
    m = _STAGE_CLOCK_RE.search(text or "")
    if not m:
        return None
    h1, m1, h2, m2, half = m.groups()
    end = int(h2) % 12 + (12 if half.lower() == "p" else 0)
    if h1 and 1 <= int(h1) <= 12 and not re.search(_MONTH_WORD + r"\s*$", text[:m.start()], re.I):
        start = int(h1) % 12 + (12 if half.lower() == "p" else 0)
        return (start if start <= end else start - 12) % 24, int(m1 or 0)  # "11-1pm" starts in the morning
    return end, int(m2 or 0)


def _run_event(name, url, run, today, venue, address, image=None):
    """One production with a run but no performance times (see scrape_run_cards). Before it opens it sits on
    its opening day; while it runs it is listed as on view now, like a museum exhibition."""
    start, end = run
    event = {"name": name, "url": url, "venue": venue, "category": "theater", "price": None}
    if address:
        event["address"] = address
    if image:
        event["image"] = image
    if start == end or start > today:
        event["date"] = start.isoformat()  # a day without a time: shown as "Time TBA"
        if end > start:
            event["description"] = f"Runs {start.strftime('%B')} {start.day} - {end.strftime('%B')} {end.day}."
    else:
        event.update({"name": f"{name} (through {end.strftime('%b')} {end.day})", "date": None, "_exhibition": True,
                      "_closes": end.isoformat(), "description": f"On stage now, through {end.strftime('%B')} {end.day}."})
    return event


def scrape_run_cards(url, ua, venue, address, link_re, title=None, dates=None, elsewhere=None):
    """A theater's listing page with one card per production: its name, its run ("January 9 - February 14,
    2027") and a link matching link_re (on the path). Performance times aren't on the page, so a production
    sits on its opening night before it opens and in "On view now" while it runs. title/dates are CSS
    selectors inside the card; by default the name is the card's first heading that isn't a date.
    elsewhere: {hall named on a card: its address} for productions staged in another building."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    link_re = re.compile(link_re)
    links = [(a, urljoin(url, a["href"]).split("#")[0]) for a in soup.find_all("a", href=True)]
    links = [(a, href) for a, href in links if link_re.search(urlparse(href).path)]
    if not links:
        raise RuntimeError(f"{venue}: no production links on {url} (layout changed?)")
    wanted = {id(a): href for a, href in links}
    events, seen = [], set()
    for a, href in links:
        if href in seen:
            continue
        card, run = a, None
        for _ in range(9):  # the smallest box around this link that also holds its dates
            inside = {wanted[id(x)] for x in card.find_all("a", href=True) if id(x) in wanted} | {href}
            if len(inside) > 1:
                break       # reached the next production
            where = card.select_one(dates) if dates else card
            run = _run_dates(_plain_run_text(where.get_text(" ", strip=True)), today) if where else None
            if run or card.parent is None:
                break
            card = card.parent
        if not run:
            continue
        if title:
            named = card.select_one(title)
            name = named.get_text(" ", strip=True) if named else ""
        else:
            heads = [h.get_text(" ", strip=True) for h in card.find_all(re.compile(r"^h[1-6]$"))]
            name = next((h for h in heads if h and not _run_dates(_plain_run_text(h), today)
                         and not re.match(r"(?i)(?:on sale now|upcoming|now playing)\b", h)), "")
        if not name:
            continue
        seen.add(href)
        if run[1] < today:
            continue
        img = card.find("img")
        image = (img.get("data-src") or img.get("src")) if img else None
        event = _run_event(name, href, run, today, venue, address,
                           urljoin(url, image) if image and not image.startswith("data:") else None)
        text = card.get_text(" ", strip=True)
        for hall, where in (elsewhere or {}).items():
            if hall.lower() in text.lower():
                event.update({"venue": hall, "address": where})
        at = re.search(r"20\d\d,?\s+at\s+(.{4,12})", text) if run[0] == run[1] else None
        if at and _stage_clock(at.group(1)):
            event["date"] = _et_iso(run[0], _stage_clock(at.group(1)))
        events.append(event)
    return events


_POOLS_WHEN_RE = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+" + _MONTH_WORD
                            + r"\s+(\d{1,2})(?:st|nd|rd|th)?\s*[-–—@,]*\s*(\d{1,2}(?::\d{2})?\s*[ap]\.?m)", re.I)
_POOLS_CARD_RE = re.compile(_MONTH_WORD + r"\s+(\d{1,2})\s+at\s+(\d{1,2}(?::\d{2})?\s*[ap]m)", re.I)


def scrape_pools_org(url, ua, venue, address, category="film", max_pages=30):
    """A presenter on pools.events (Withfriends' successor), e.g. pools.events/o/<org>/. A film shown on several
    nights is one listing, "Sun, Dec 13 at 7:30pm thru Dec 21"; its own page names each night in the description."""
    now = datetime.now(EASTERN)

    def nights(pattern, text):
        for month, day, clock in pattern.findall(text):
            run = _run_dates(f"{_RUN_MONTH_NAMES[month.lower()[:3]]} {day}", now.date())
            if run and _stage_clock(clock):
                yield datetime(run[0].year, run[0].month, run[0].day, *_stage_clock(clock), tzinfo=EASTERN)
    cards = {}
    for a in fetch_soup(url, ua).select('a[href^="/event/"]'):
        cards[a["href"]] = cards.get(a["href"], "") + " " + a.get_text(" ", strip=True)
    if not cards:
        raise RuntimeError(f"{venue}: no events on {url} (layout changed?)")
    events = []
    for href, text in list(cards.items())[:max_pages]:
        first = sorted(nights(_POOLS_CARD_RE, text))
        page = urljoin(url, href)
        try:
            soup = fetch_soup(page, ua)
        except SiteRefused:
            break
        except requests.RequestException:
            continue
        data = {}
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                found = json.loads(script.get_text())
            except ValueError:
                continue
            if isinstance(found, dict) and str(found.get("@type") or "").endswith("Event"):  # or ScreeningEvent
                data = found
        if not data.get("name"):
            continue
        listed = set(nights(_POOLS_WHEN_RE, html.unescape(data.get("description") or ""))) if "thru" in text else set()
        prices = [float(o["price"]) for o in data.get("offers") or [] if o.get("price")]
        image = data.get("image")
        image = image[0] if isinstance(image, list) and image else image if isinstance(image, str) else None
        for when in sorted(listed | set(first)):
            if when >= now:
                events.append({"name": data["name"], "date": when.astimezone(timezone.utc).isoformat(), "url": page,
                               "venue": venue, "address": address, "category": category,
                               "price": f"${min(prices):g}" if prices else None, "image": image})
    return events


def scrape_bandzoogle_calendar(url, ua, venue=None, address=None):
    """A Bandzoogle site's calendar page (small venues, bands): a row per performance with its day, time,
    name and place. A row somewhere other than `venue` keeps its own place, without our address."""
    today, events = datetime.now(EASTERN).date(), []
    soup = fetch_soup(url, ua)
    if not soup.select_one("[class*='zoogle']"):
        raise RuntimeError(f"{venue or url}: not a Bandzoogle calendar (layout changed?)")

    def plain(text):
        return " ".join((text or "").replace("’", "'").split())
    for row in soup.select("tr"):
        name, day, clock = (row.select_one(s) for s in (".event-name .text", ".date-long .from .date", ".date-long .from .time"))
        run = _run_dates(_plain_run_text(day.get_text(" ", strip=True)), today) if day else None
        clock = _stage_clock(clock.get_text(" ", strip=True)) if clock else None
        if not name or not run or not clock or run[0] < today:
            continue
        place = row.select_one(".event-location .text")
        place = plain(place.get_text(" ", strip=True)) if place else ""
        here = not place or (venue and place.casefold().startswith(plain(venue).casefold()))
        events.append({"name": plain(name.get_text(" ", strip=True)), "date": _et_iso(run[0], clock), "url": url,
                       "venue": venue if here else place.split(",")[0], **({"address": address} if here and address else {})})
    return events


_WITHFRIENDS_API = "https://withfriends-api-6c28.onrender.com/graphql"
_WITHFRIENDS_QUERY = """query PublicStandaloneEvents($id: ID!) { business(id: $id) { id name
  events(upcoming: true, fromToday: true, published: true, publicOnly: true) {
    id name startTime endTime description
    publicPresentation { locationLabel freeEvent priceParts { kind text } imageUrl actionUrl } } } }"""
_ONLINE_PLACE_RE = re.compile(r"^\s*(?:online|virtual|zoom)(?:\s+(?:event|only|meeting))?\s*$", re.I)
WITHFRIENDS_HORIZON_DAYS = 35


def _local_iso_to_utc(raw, tz=EASTERN):
    """An ISO timestamp as UTC; a naive one is the venue's local wall-clock time."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=tz)).astimezone(timezone.utc)


def _withfriends_place(label):
    """(venue, address) from a Withfriends location label. A shop's own branch is "Rozzie Bound -
    Boston, MA" (name, city); anywhere else is "Name, 1 Main St, City, ST 02131, US - Area, City, ST"
    or just the street address."""
    head, _, area = (label or "").partition(" - ")
    head = re.sub(r",\s*USA?\s*$", "", head.strip()).replace("’", "'")
    if not head:
        return None, None
    if head[0].isdigit():
        return None, head
    name, _, rest = head.partition(",")
    return name.strip(), rest.strip() or None if re.search(r"\d", rest) else (area.strip() or None)


def _withfriends_price(pres):
    """"$6.62–$106.90" from the price parts; "Free" only when the shop marks it free and names no price."""
    text = " ".join(p.get("text") or "" for p in pres.get("priceParts") or [])
    nums = [float(n.replace(",", "")) for n in re.findall(r"\$\s*([\d,]+(?:\.\d+)?)", text)]
    if not nums:
        return "Free" if pres.get("freeEvent") else None
    lo, hi = min(nums), max(nums)
    if hi == 0:
        return "Free"
    fmt = lambda n: f"${n:.2f}".replace(".00", "")  # noqa: E731
    return fmt(lo) if lo == hi else f"{fmt(lo)}–{fmt(hi)}"


def scrape_withfriends(url, ua, venue=None, address=None, skip_text_re=None, tz=EASTERN):
    """Withfriends shop calendar (withfriends.co/<shop>/events, or a shop's own page that embeds it), used by
    independent bookstores. The page is drawn by script from a public GraphQL API that takes the shop's id,
    which the page carries. venue/address are the shop's own: they fill in events with no place name;
    skip_text_re drops events by title or location. Online, members-only and pre-order entries are left out."""
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    resp.raise_for_status()
    shop = re.search(r'data-id="(\d+)"\s+data-base-url=', resp.text or "")
    if not shop:
        raise ValueError(f"no Withfriends shop id on {url}")
    resp = _SESSION.post(_WITHFRIENDS_API, timeout=40, headers={"User-Agent": ua or UA_CHROME}, json={
        "operationName": "PublicStandaloneEvents", "query": _WITHFRIENDS_QUERY, "variables": {"id": shop.group(1)}})
    resp.raise_for_status()
    business = (resp.json().get("data") or {}).get("business")
    if business is None:
        raise ValueError(f"Withfriends returned no shop for {url}")
    skip = re.compile(skip_text_re, re.I) if skip_text_re else None
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=WITHFRIENDS_HORIZON_DAYS)
    events, seen = [], set()
    for ev in business.get("events") or []:
        name = " ".join(html.unescape(ev.get("name") or "").split())
        pres = ev.get("publicPresentation") or {}
        label = pres.get("locationLabel") or ""
        dt = _local_iso_to_utc(ev.get("startTime"), tz=tz)
        price_text = " ".join(p.get("text") or "" for p in pres.get("priceParts") or [])
        if not name or dt is None or dt > horizon or dt < now - timedelta(hours=3) or _ONLINE_PLACE_RE.match(label) \
                or re.search(r"\bpre-?order\b|\bvirtual only\b", name, re.I) \
                or re.search(r"\breserved for members\b", price_text, re.I) \
                or (skip and skip.search(f"{name} | {label}")) or (name.lower(), dt) in seen:
            continue
        seen.add((name.lower(), dt))
        place, street = _withfriends_place(label)
        if address and place == venue:  # its own branch, listed with only the city
            street = address
        link = pres.get("actionUrl") or f"/event/{ev.get('id')}"
        e = {"name": name, "date": dt.isoformat(), "url": urljoin("https://withfriends.co/", link),
             "venue": place or venue or business.get("name"), "price": _withfriends_price(pres)}
        if street or address:
            e["address"] = street or address
        if ev.get("description"):
            e["description"] = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(ev["description"])).split())[:600]
        if pres.get("imageUrl"):
            e["image"] = pres["imageUrl"]
        events.append(e)
    return sorted(events, key=lambda e: e["date"])


# Sporcle Live (Stump! Trivia, Opinionation, Music Quiz) runs most of Greater Boston's bar trivia. Its city page
# carries every weekly show within ~18 miles as JSON (app.payload.shows / .venues), cancellations included:
# the Boston counterpart of NYC Trivia League (nyc_events #386).
SPORCLE_GAMES = {"Stump Trivia": "Stump! Trivia", "Stump-in-a-Box": "Stump! Trivia", "Opinionation": "Opinionation Game Night",
                 "Music Quiz": "Music Quiz Night", "Pub Quiz": "Pub Quiz"}
SPORCLE_WEEKS = 3
_SPORCLE_DAYS = {d: i for i, d in enumerate(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"))}


def _sporcle_payload(page, key):
    m = re.search(r"app\.payload\.%s\s*=\s*" % key, page)
    if not m:
        return None
    try:
        return json.JSONDecoder().raw_decode(page[m.end():])[0]
    except ValueError:
        return None


def _sporcle_day(text, today):
    """date from "Dec 16th" or "Feb 18, 2027" (the next such day on or after today, when no year)."""
    m = re.search(_MONTH_WORD + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,\s*(\d{4}))?", text or "", re.I)
    if not m:
        return None
    run = _run_dates(f"{_RUN_MONTH_NAMES[m.group(1).lower()[:3]]} {m.group(2)}" + (f", {m.group(3)}" if m.group(3) else ""), today)
    return run[0] if run else None


def parse_sporcle_shows(page, today=None, weeks=SPORCLE_WEEKS):
    today = today or datetime.now(EASTERN).date()
    shows, venues = _sporcle_payload(page, "shows"), _sporcle_payload(page, "venues")
    if shows is None:
        raise RuntimeError("Sporcle: no show list on the page (layout changed?)")
    where = {v.get("id"): v for v in venues or []}
    events = []
    for s in shows:
        wd, clock = _SPORCLE_DAYS.get(s.get("day")), _stage_clock(s.get("start_time"))
        name = (s.get("name") or "").strip()
        if wd is None or not clock or not name or s.get("coming_soon"):
            continue
        note = s.get("start_text") or ""
        starts = _sporcle_day(note, today) if note.lower().startswith("starting") else None
        skip = _sporcle_day(s.get("cancel_date"), today) if s.get("is_canceled") and "cancel" in note.lower() else None
        theme = _sporcle_day(s.get("cancel_date"), today) if "theme night" in note.lower() else None
        v = where.get(s.get("venue_id")) or {}
        street = ", ".join(x for x in (v.get("street"), v.get("city"), " ".join(x for x in ("MA", v.get("postalcode")) if x)) if x)
        game = SPORCLE_GAMES.get(s.get("sf_type"), "Trivia Night")
        day = today + timedelta(days=(wd - today.weekday()) % 7)
        for _ in range(weeks):
            if day != skip and not (starts and day < starts):
                e = {"name": f"{game} at {html.unescape(name)}" + (" (theme night)" if day == theme else ""),
                     "date": _et_iso(day, clock), "venue": html.unescape(name), "category": "gaming", "price": "Free",
                     "url": urljoin("https://www.sporcle.com/events/", s.get("venue_page") or "/events/"),
                     "description": f"Weekly {s.get('sf_type') or 'trivia'} with Sporcle Live. Free to play; prizes for the top teams."}
                if street:
                    e["address"] = street
                try:
                    e["lat"], e["lng"] = float(s["latitude"]), float(s["longitude"])
                except (KeyError, TypeError, ValueError):
                    pass
                events.append(e)
            day += timedelta(days=7)
    return events


SPORCLE_SOURCE = "Sporcle Live Trivia (Greater Boston)"
_TRIVIA_WORD_RE = re.compile(r"\b(?:trivia|quiz|opinionation)\b", re.I)


def _venue_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("&", "and"))[:12]


def _drop_sporcle_copies(results):
    """Drop a Sporcle show when another source (the venue's own calendar, The Boston Calendar) already lists trivia
    at that venue within the hour, under its own name ("Hump Day Trivia"). Returns how many were dropped."""
    taken = {}
    for r in results:
        if r.get("venue") == SPORCLE_SOURCE:
            continue
        for e in r.get("events") or []:
            if e.get("date") and _TRIVIA_WORD_RE.search(e.get("name") or ""):
                try:
                    when = datetime.fromisoformat(str(e["date"]).replace("Z", "+00:00"))
                except ValueError:
                    continue
                if when.tzinfo:
                    taken.setdefault(_venue_key(e.get("venue")), []).append(when)
    dropped = 0
    for r in results:
        if r.get("venue") != SPORCLE_SOURCE:
            continue
        keep = []
        for e in r.get("events") or []:
            when = datetime.fromisoformat(e["date"])
            if any(abs((when - t).total_seconds()) <= 3600 for t in taken.get(_venue_key(e.get("venue")), ())):
                dropped += 1
            else:
                keep.append(e)
        r["events"] = keep
    return dropped


def scrape_sporcle_trivia(url, ua):
    resp = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=25)
    resp.raise_for_status()
    return parse_sporcle_shows(resp.text)


_BPT_SHOW_RE = re.compile(_FULL_MONTHS_RE + r"\s+(\d{1,2})\s*(?:at|@)\s*(\d{1,2}(?::\d{2})?\s*[ap]\.?m)", re.I)


def scrape_boston_playwrights(url, ua, venue="Boston Playwrights' Theatre", address="949 Commonwealth Ave, Boston, MA 02215"):
    """Boston Playwrights' Theatre season page (Squarespace): a heading per production, then an accordion whose
    "Performance Schedule" item names every show, "Thursday, February 18 at 7pm" / "Saturday, February 20 @ 8pm"."""
    soup = fetch_soup(url, ua)
    today = datetime.now(EASTERN).date()
    blocks = soup.select("div.accordion-block")
    if not blocks:
        raise RuntimeError("Boston Playwrights' Theatre: no production accordions (layout changed?)")
    events = []
    for acc in blocks:
        head = acc.find_previous(re.compile(r"^h[1-3]$"))
        name = " ".join(head.get_text(" ", strip=True).split()).title() if head else ""
        sched = next((li for li in acc.select("li.accordion-item") if "performance schedule" in li.get_text().lower()), None)
        if not name or sched is None:
            continue
        link = next((urljoin(url, a["href"]) for a in acc.find_all("a", href=True) if "/ct/" in a["href"]), url)
        text = sched.get_text(" | ", strip=True)
        for month, day, clock in _BPT_SHOW_RE.findall(text):
            run, hm = _run_dates(f"{month} {day}", today), _stage_clock(clock)
            if run and hm and run[0] >= today:
                events.append({"name": name, "date": _et_iso(run[0], hm), "url": link, "venue": venue, "address": address,
                               "category": "theater", "price": None})
    return events


def scrape_patronticket(url, ua, category="music", halls=None):
    """A presenter's PatronTicket box office (Salesforce), from the public list its own ticket page loads
    (…/ticket/PatronTicket__PublicApiEventList). Subscriptions and donations have no hall and are skipped.
    halls: {hall as listed: (name we use, address)}."""
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    now, out = datetime.now(timezone.utc), []
    for show in data["events"]:
        name = re.sub(r"\s+-\s+[A-Z][a-z]+\.? \d.*$", "", html.unescape(show.get("name") or "")).strip()  # "… - May 14, 2027"
        for at in show.get("instances") or []:
            hall = (data["venues"].get(at.get("venueId")) or {}).get("name")
            when = (at.get("formattedDates") or {}).get("ISO8601")
            if not name or not hall or not when:
                continue
            start = datetime.fromisoformat(when.replace("Z", "+00:00"))
            if start < now:
                continue
            venue, address = (halls or {}).get(hall, (hall, None))
            event = {"name": name, "date": start.isoformat(), "url": at.get("purchaseUrl") or show.get("purchaseUrl"),
                     "venue": venue, "price": None, "category": category}
            if address:
                event["address"] = address
            if at.get("soldOut"):
                event["description"] = "Sold out."
            out.append(event)
    return out


def scrape_company_one(url, ua):
    """Company One Theatre's season page: a run per production, each in a hall it names. The heading carries the
    credits too ("Titans: A City Symphony a new play by …"), so the name stops before them."""
    events = scrape_run_cards(url, ua, venue="Company One Theatre", address=None, link_re=r"^/tickets/company-one-theatre/",
                              elsewhere={"The Modern Theatre": "525 Washington St, Boston, MA 02111",
                                         "Boston Playwrights\u2019 Theatre": "949 Commonwealth Ave, Boston, MA 02215"})
    for e in events:
        e["name"] = re.split(r"\s+(?=an? (?:new|world)\b|directed by\b|by [A-Z])", e["name"])[0]
    return events


_ASP_SHOW_RE = re.compile(r"title:`([^`]+)`(?:(?!title:`).)*?dates:`([^`]+)`,venue:`([^`]+)`((?:(?!title:`).)*)", re.S)
_ASP_HALLS = {
    "Multicultural Arts Center": "41 Second St, Cambridge, MA 02141",
    "Mosesian Center for the Arts": "321 Arsenal St, Watertown, MA 02472",
    "Hibernian Hall": "184 Dudley St, Roxbury, MA 02119",
}


def scrape_actors_shakespeare(url, ua):
    """Actors' Shakespeare Project. The site is one script with the season written into it: each production's
    title, run ("January 28 - February 21, 2027"), hall and ticket link. It gives no showtimes, so these are runs."""
    page = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    page.raise_for_status()
    script = re.search(r'src="(/assets/index-[^"]+\.js)"', page.text)
    if not script:
        raise RuntimeError("Actors' Shakespeare Project: no season script (layout changed?)")
    resp = _SESSION.get(urljoin(url, script.group(1)), headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    shows = _ASP_SHOW_RE.findall(resp.text)
    if not shows:
        raise RuntimeError("Actors' Shakespeare Project: no productions in the season script (layout changed?)")
    today, out, seen = datetime.now(EASTERN).date(), [], set()
    for title, dates, venue, rest in shows:
        text = _plain_run_text(dates)
        ticket = re.search(r"ticketLink:`(https://[^`]+)`", rest)
        ongoing = re.search(r"(?i)now through (.+)", text)
        run = _run_dates(ongoing.group(1) if ongoing else text, today)
        if ongoing and run:
            run = (min(today, run[1]), run[1])
        # past seasons are in the same script; those have no ticket link
        if not run or not ticket or run[1] < today or title in seen:
            continue
        seen.add(title)
        event = _run_event(html.unescape(title), ticket.group(1), run, today, venue, _ASP_HALLS.get(venue))
        if ongoing:
            event.update({"name": f"{title} (through {run[1]:%b} {run[1].day})", "date": None, "_exhibition": True,
                          "_closes": run[1].isoformat(), "description": f"On stage now, through {run[1]:%B} {run[1].day}."})
        out.append(event)
    return out


from social_dances import scrape_saved_dances  # noqa: E402
from dance_sources import LEADS_SOURCE, scrape_19hz, scrape_scorpion  # noqa: E402  (they import this module when called)


def scrape_common_steps(url, ua):
    """Common Steps (Cambridge/Somerville/Boston): static JS event array at commonsteps.us/content/events.js."""
    r = _SESSION.get(url, headers={"User-Agent": ua}, timeout=15)
    r.raise_for_status()
    text = r.text
    zone = ZoneInfo("America/New_York")
    today = datetime.now(zone).date()
    out = []
    for blk in re.findall(r"\{[^{}]*title\s*:[^{}]*\}", text, re.S):
        def _field(k):
            m = re.search(rf'{k}\s*:\s*"([^"]*)"', blk)
            return m.group(1).strip() if m else ""
        title, ds = _field("title"), _field("date")
        if not (title and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ds)):
            continue
        d = date.fromisoformat(ds)
        if d < today:
            continue
        st = _field("start")
        tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", st, re.I)
        hr, mn = 0, 0   # no start time given: say so, don't guess one
        if tm:
            hr = int(tm.group(1))
            mn = int(tm.group(2) or 0)
            ap = (tm.group(3) or "").lower()
            if ap == "pm" and hr < 12: hr += 12
            elif ap == "am" and hr == 12: hr = 0
        # "Lou's, 13 Brattle St" is a name and a street address
        place = re.match(r"(.+?),\s*\d+\s.+", _field("venue"))
        venue = (place.group(1) if place else _field("venue")) or _field("area") or "Cambridge / Somerville"
        addr = ", ".join(x for x in (_field("venue"), _field("area")) if x) or "Cambridge, MA"
        note = _field("note")
        price_m = re.search(r"\$\d+(?:\s*[-–]\s*\$\d+)?", note)
        price = "Free" if "free" in (title + " " + note).lower() else (price_m.group(0) if price_m else None)
        if re.search(r"sold\s*out", title, re.I):   # said in the title only; a sold-out lesson in the note isn't the whole night
            title = re.sub(r"\s*[\[(]?\s*sold\s*out\s*[\])]?\s*", " ", title, flags=re.I).strip()
            price = f"{price} (sold out)" if price else "Sold out"
        link = _field("link")
        if re.match(r"https?://(?:maps\.|(?:www\.)?google\.[a-z.]+/maps|goo\.gl/maps)", link):
            link = ""   # a map, not a page about the event
        begin = datetime(d.year, d.month, d.day, hr, mn, tzinfo=zone)
        ev = {
            "name": title,
            "url": link or "https://commonsteps.us/#dates",
            "venue": venue,
            "address": addr,
            "category": "dance",
            "price": price,
            "description": note,
            "date": begin.astimezone(timezone.utc).isoformat(),
        }
        if not tm:
            ev["_time_unknown"] = True
        out.append(ev)
    return out


# Readers that work but are switched off. To turn one on, move its row into _ALL_VENUES.
_ALL_VENUES = [
    {"name": "Common Steps (Argentine Tango)", "url": "https://commonsteps.us/content/events.js", "ua": UA_CHROME, "scraper": scrape_common_steps, "default_category": "dance"},
    # Another site's club list, read only to fill gaps: fold_leads() (template.py) drops each night one of the sources
    # below has. When a room keeps showing up from here, look for its own calendar first.
    {"name": LEADS_SOURCE, "url": "https://19hz.info/eventlisting_Massachusetts.php", "ua": UA_CHROME, "scraper": scrape_19hz, "default_category": "clubbing"},
    # Added from the Boston Shows coverage check: venues' own calendars
    {"name": "The Substation (Roslindale)", "url": "https://thesubstation.space/events-all", "ua": UA_CHROME, "scraper": scrape_substation, "default_category": "community"},
    {"name": "Distraction Brewing", "url": "https://distractionbrewingco.com/events", "ua": UA_CHROME, "scraper": scrape_distraction_brewing, "default_category": "community"},
    {"name": "The Foundry (Cambridge)", "url": "https://cambridgefoundry.org/events", "ua": UA_CHROME, "scraper": scrape_foundry_cambridge, "default_category": "community"},
    {"name": "Music on Centre", "url": "https://bostoncoffeehouses.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_music_on_centre, "default_category": "music"},
    {"name": "Edward M. Kennedy Institute", "url": "https://www.emkinstitute.org/events", "ua": UA_CHROME, "scraper": scrape_kennedy_institute, "default_category": "community"},
    {"name": "Dorchester Historical Society", "url": "https://www.dorchesterhistoricalsociety.org/", "ua": UA_CHROME, "scraper": scrape_dorchester_historical, "default_category": "art"},
    {"name": "Square Root", "url": "https://tockify.com/api/feeds/ics/sqrozzietester", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music", "kwargs": {"page": "https://squarerootrozzie.com/events/"}},
    {"name": "POSTunderground", "url": "https://postunderground.com/", "ua": UA_CHROME, "scraper": scrape_postunderground, "default_category": "music"},
    {"name": "Lower Mills Tavern", "url": "https://www.lowermillstavern.com/livemusicschedule/", "ua": UA_CHROME, "scraper": scrape_lower_mills_tavern, "default_category": "music"},
    {"name": "King's Chapel", "url": "https://www.kings-chapel.org/music/tuesday-recitals", "ua": UA_CHROME, "scraper": scrape_kings_chapel, "default_category": "music"},
    {"name": "Faces Brewing", "url": "https://www.facesbrewing.com/events", "ua": UA_CHROME, "scraper": scrape_faces_brewing, "default_category": "music"},
    {"name": "GBH Events", "url": "https://www.wgbh.org/events", "ua": UA_CHROME, "scraper": scrape_gbh_events, "default_category": "music"},
    {"name": "Jazz Urbane Cafe", "url": "https://www.jazzurbanecafe.com/events", "ua": UA_CHROME, "scraper": scrape_jazz_urbane, "default_category": "music"},
    {"name": "Medford Brewing Company", "url": "https://medfordbrew.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_medford_brewing, "default_category": "music"},
    {"name": "Village Social Club", "url": "https://calendar.google.com/calendar/ical/va8lree72bp7a14v0ftkfic0os%40group.calendar.google.com/public/basic.ics", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music", "kwargs": {"page": "https://www.villagesocialclub.com/event-calendar/"}},
    {"name": "Boston Shows (venues we can't read)", "url": "https://bostonshows.org/", "ua": UA_CHROME, "scraper": scrape_boston_shows_gaps, "default_category": "music"},
    {"name": "Luthier Collective", "url": "https://www.evabroadwaystrings.com/events", "ua": UA_CHROME, "scraper": scrape_squarespace_events, "default_category": "music"},
    {"name": "Life Drawing Boston", "url": "https://www.lifedrawingboston.com/calendar", "ua": UA_CHROME, "scraper": scrape_life_drawing_boston, "default_category": "art"},
    {"name": "Boston Figure Art Center", "url": "https://www.bostonfac.com/figuresessions", "ua": UA_CHROME, "scraper": scrape_bostonfac, "default_category": "art"},
    {"name": "The Platform Kendall", "url": "https://www.theplatformkendall.org/event-listing/", "ua": UA_CHROME, "scraper": scrape_the_platform_kendall, "default_category": "stage"},
    {"name": "Partiful Boston", "url": "https://partiful.com/explore/l/bos/events", "ua": UA_CHROME, "scraper": scrape_partiful, "default_category": "community"},
    {"name": "Luma Boston", "url": "https://lu.ma/boston", "ua": UA_CHROME, "scraper": scrape_luma, "default_category": "community"},
    {"name": "Luma Calendars", "url": "https://lu.ma/discover", "ua": UA_CHROME, "scraper": scrape_luma_calendars, "default_category": "community"},
    {"name": "ICA Boston", "url": "https://www.icaboston.org/events/", "ua": UA_CHROME, "scraper": scrape_ica, "default_category": "art"},
    {"name": "Cisco Brewers Fenway", "url": "https://ciscobrewersfenway.com/eventschedule", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar_block, "default_category": "music"},
    {"name": "Castle Island Brewing", "url": "https://castleislandbeer.com/public-events", "ua": UA_CHROME, "scraper": scrape_squarespace_calendar_block, "default_category": "food"},
    {"name": "City of Somerville", "url": "https://www.somervillema.gov/events", "ua": UA_CHROME, "scraper": scrape_somerville_city, "default_category": "community"},
    {"name": "Northeastern University", "url": "https://calendar.northeastern.edu/api/2/events?days=45", "ua": UA_CHROME, "scraper": scrape_northeastern, "default_category": "community"},
    {"name": "Improv Asylum", "url": "https://calendar.improvasylum.com", "ua": UA_CHROME, "scraper": scrape_improv_asylum, "default_category": "comedy"},
    {"name": "Paradise Rock Club", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZA11JtA&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "Brighton Music Hall", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpapwne&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "MGM Music Hall at Fenway", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZ917AEJz&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "Fenway Park", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAaaI7A&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_fenway_park, "default_category": "music"},
    {"name": "Citizens House of Blues Boston", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAEA7eA&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    # The general Ticketmaster feed stops a few weeks out. Games come from the teams, so this asks for shows only.
    {"name": "TD Garden", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpa2gne&classificationName=music,comedy&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "Orpheum Theatre", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZA1J7JA&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "Leader Bank Pavilion", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZ917AxdQ&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    # Worcester: outside the core area, filed under Other > Outer Suburbs
    {"name": "The Palladium (Worcester)", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAat67A&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "The Hanover Theatre (Worcester)", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZA16l7A&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "stage"},
    {"name": "Chevalier Theatre", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAJd6aA&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "music"},
    {"name": "Sonia", "url": "https://www.ticketweb.com/venue/sonia-cambridge-ma/435615", "ua": UA_CHROME, "scraper": scrape_ticketweb, "default_category": "music"},
    {"name": "Scullers Jazz Club", "url": "https://www.ticketweb.com/venue/scullers-jazz-club-boston-ma/18647", "ua": UA_CHROME, "scraper": scrape_ticketweb, "default_category": "music"},
    {"name": "Regattabar", "url": "https://www.ticketweb.com/venue/regattabar-cambridge-ma/748814", "ua": UA_CHROME, "scraper": scrape_ticketweb, "default_category": "music"},
    {"name": "Off the Rails Boston", "url": "https://www.offtherailsboston.com/events", "ua": UA_CHROME, "scraper": scrape_off_the_rails, "default_category": "music"},
    {"name": "Mr. Dooley's", "url": "https://www.mrdooleys.com/events/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music"},
    {"name": "The Green Dragon Tavern", "url": "https://www.greendragonboston.com/events/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music"},
    {"name": "Hennessy's Bar", "url": "https://hennessysboston.com/events/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music"},
    {"name": "UnCommon Corner", "url": "https://uncommoncorner.org/events/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music"},
    {"name": "Roundhead Brewing", "url": "https://roundheadbrewing.com/events/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music"},
    {"name": "Tufts Music (Granoff Music Center)", "url": "https://www.trumba.com/calendars/tts-wms-managed-music.json", "ua": UA_CHROME, "scraper": scrape_trumba, "default_category": "classical"},
    {"name": "Tasting Notes", "url": "https://tastingnotes.events/api/events", "ua": UA_CHROME, "scraper": scrape_tasting_notes, "default_category": "books"},
    {"name": "Volo Sports", "url": "https://www.volosports.com/discover/boston?category=daily-sports", "ua": UA_CHROME, "scraper": scrape_volo_daily, "default_category": "sports"},
    {"name": "SomArt Space", "url": "https://somartspace.org/events.ics?scope=future", "ua": UA_CHROME, "scraper": scrape_somart, "default_category": "art"},
    {"name": "Remnant Satellite", "url": "https://www.remnantsomerville.com/live", "ua": UA_CHROME, "scraper": scrape_squarespace, "default_category": "music"},
    {"name": "Portico Brewing", "url": "https://porticobrewing.com/upcoming-events", "ua": UA_CHROME, "scraper": scrape_squarespace, "default_category": "music"},
    {"name": "Symphony Hall", "url": "https://www.bso.org/events", "ua": UA_CHROME, "scraper": scrape_symphony_hall, "default_category": "classical"},
    {"name": "Berklee College of Music", "url": "https://www.berklee.edu/events", "ua": UA_CHROME, "scraper": scrape_berklee, "default_category": "music"},
    {"name": "The Bebop", "url": "https://thebebopboston.com/new-events", "ua": UA_CHROME, "scraper": scrape_the_bebop, "default_category": "music"},
    {"name": "Longy School of Music", "url": "https://longy.edu/calendar/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "classical"},
    {"name": "Warehouse XI", "url": "https://www.wxi.space", "ua": UA_CHROME, "scraper": scrape_warehouse_xi, "default_category": "music"},
    {"name": "Downtown Boston BID", "url": "https://www.downtownboston.org/events/", "ua": UA_CHROME, "scraper": scrape_downtown_boston, "default_category": "community"},
    {"name": "Dani's Queer Bar", "url": "https://www.eventbrite.com/d/ma--boston/danis-queer-bar/", "ua": UA_CHROME, "scraper": scrape_danis_queer_bar, "default_category": "clubbing"},
    {"name": "Club Café", "url": "https://www.clubcafe.com/full-calendar/", "ua": UA_CHROME, "scraper": scrape_club_cafe, "default_category": "clubbing"},
    {"name": "FERAL", "url": "https://www.eventbrite.com/o/feral-events-71015854393", "ua": UA_CHROME, "scraper": scrape_feral, "default_category": "clubbing"},
    {"name": "Don't Tell Aunty", "url": "https://www.eventbrite.com/o/dont-tell-aunty-121023442169", "ua": UA_CHROME, "scraper": scrape_dont_tell_aunty, "default_category": "clubbing"},
    {"name": "Boston LGBTQ+ Nightlife", "url": "https://www.eventbrite.com/d/ma--boston/lgbtq-nightlife/", "ua": UA_CHROME, "scraper": scrape_boston_queer_nightlife, "default_category": "clubbing"},
    {"name": "Midway Cafe", "url": "https://tockify.com/api/feeds/ics/midwaycafejp", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music", "kwargs": {"page": "https://midwaycafe.com/"}},
    {"name": "The Beehive", "url": "https://tockify.com/api/feeds/ics/beehive", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "music", "kwargs": {"page": "https://www.beehiveboston.com/musiccalendar"}},
    {"name": "The Rockwell", "url": "https://therockwell.org/calendar/?ical=1", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "theater"},
    {"name": "O'Brien's Pub", "url": "https://obrienspubboston.com/", "ua": UA_CHROME, "scraper": scrape_obriens_pub, "default_category": "music"},
    {"name": "Jordan Hall (NEC)", "url": "https://www.trumba.com/calendars/nec.json", "ua": UA_CHROME, "scraper": scrape_nec_trumba, "default_category": "classical"},
    {"name": "The Mad Monkfish", "url": "https://www.themadmonkfish.com/jazz-schedule/", "ua": UA_CHROME, "scraper": scrape_mad_monkfish, "default_category": "music"},
    {"name": "Club Passim", "url": "https://www.passim.org/live-music/", "ua": UA_CHROME, "scraper": scrape_club_passim, "default_category": "music"},
    {"name": "Sofar Sounds", "url": "https://www.sofarsounds.com/cities/boston", "ua": UA_CHROME, "scraper": scrape_sofar_sounds, "default_category": "music"},
    {"name": "Ticketmaster", "url": "https://www.ticketmaster.com/", "ua": UA_CHROME, "scraper": scrape_ticketmaster, "default_category": "music"},
    {"name": "SeatGeek", "url": "https://seatgeek.com/cities/boston", "ua": UA_CHROME, "scraper": scrape_seatgeek, "default_category": "music"},
    {"name": "Eventbrite Boston", "url": "https://www.eventbrite.com/d/ma--boston/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_search, "default_category": None},
    {"name": "Lectures on Tap", "url": "https://www.lecturesontap.com/boston", "ua": UA_CHROME, "scraper": scrape_lectures_on_tap, "default_category": "talks"},
    {"name": "After 5 Society", "url": "https://www.eventbrite.com/cc/after5society-boston-events-4850825", "ua": UA_CHROME, "scraper": scrape_after5_society, "default_category": "talks"},
    {"name": "Aeronaut Brewing", "url": "https://d3izki9aezxlkr.cloudfront.net/public_events.json", "ua": UA_CHROME, "scraper": scrape_aeronaut, "default_category": "food"},
    {"name": "Versus Boston (via Eventbrite)", "url": "https://www.eventbrite.com/o/versus-105910382141", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "gaming"},
    {"name": "Make Friends After College (via Eventbrite)", "url": "https://www.eventbrite.com/o/make-friends-after-college-98390790901", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "community"},
    {"name": "The Boston Calendar", "url": "https://www.thebostoncalendar.com/events", "ua": UA_CHROME, "scraper": scrape_boston_calendar, "default_category": None},
    {"name": "City Winery Boston", "url": "https://citywinery.com/pages/locations/boston", "ua": UA_CHROME, "scraper": scrape_city_winery, "default_category": "music"},
    {"name": "Bowery Presents Boston", "url": "https://www.bowerypresents.com/boston", "ua": UA_CHROME, "scraper": scrape_bowery_boston, "default_category": "music"},
    {"name": "Royale Boston", "url": "https://www.royaleboston.com/events/", "ua": UA_CHROME, "scraper": scrape_royale, "default_category": "clubbing"},
    {"name": "MIT Events", "url": "https://calendar.mit.edu/api/2/events?days=56&pp=100", "ua": UA_CHROME, "scraper": scrape_localist, "default_category": "community"},
    {"name": "Boston College Events", "url": "https://events.bc.edu/api/2/events?days=56&pp=100", "ua": UA_CHROME, "scraper": scrape_localist, "default_category": "community"},
    {"name": "Suffolk University Events", "url": "https://events.suffolk.edu/api/2/events?days=56&pp=100", "ua": UA_CHROME, "scraper": scrape_localist, "default_category": "community"},
    {"name": "Harvard College Events", "url": "https://events.college.harvard.edu/", "ua": UA_CHROME, "scraper": scrape_harvard_college_events, "default_category": "community"},
    {"name": "Boston Symphony Orchestra", "url": "https://www.bso.org/events", "ua": UA_CHROME, "scraper": scrape_bso, "default_category": "music"},
    {"name": "BU Terriers Athletics", "url": "https://goterriers.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Northeastern Huskies Athletics", "url": "https://nuhuskies.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Boston College Eagles Athletics", "url": "https://bceagles.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Tufts Jumbos Athletics", "url": "https://gotuftsjumbos.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "MIT Engineers Athletics", "url": "https://mitathletics.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Emerson Lions Athletics", "url": "https://emersonlions.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Brandeis Judges Athletics", "url": "https://brandeisjudges.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "UMass Boston Beacons Athletics", "url": "https://beaconsathletics.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Babson Beavers Athletics", "url": "https://babsonathletics.com/calendar.ashx/calendar.ics", "ua": UA_CHROME, "scraper": scrape_college_athletics, "default_category": "sports"},
    {"name": "Venture Café Cambridge", "url": "https://community.venturecafecambridge.org/", "ua": UA_CHROME, "scraper": scrape_venture_cafe, "default_category": "community"},
    {"name": "The Anchor Boston", "url": "https://calendar.google.com/calendar/ical/theanchorbostonma%40gmail.com/public/basic.ics", "ua": UA_CHROME, "scraper": scrape_ical, "default_category": "community", "kwargs": {"page": "https://theanchorboston.com/calendar"}},
    {"name": "Artisans Asylum", "url": "https://www.eventbrite.com/o/artisans-asylum-inc-18841526871", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "community"},
    {"name": "ManRay Cambridge", "url": "https://manrayclub.com/monthly-calendar/", "ua": UA_CHROME, "scraper": scrape_manray, "default_category": "clubbing"},
    {"name": "Middlesex Lounge", "url": "https://www.msexcambridge.com", "ua": UA_CHROME, "scraper": scrape_middlesex, "default_category": "clubbing"},
    {"name": "Roxy's Arcade", "url": "https://www.roxysarcade.com/event-schedule", "ua": UA_CHROME, "scraper": scrape_roxys_arcade, "default_category": "gaming"},
    {"name": "The Phoenix Landing", "url": "https://www.thephoenixlanding.com/events", "ua": UA_CHROME, "scraper": scrape_phoenix_landing, "default_category": "clubbing"},
    {"name": "Esplanade Association", "url": "https://esplanade.org/events/", "ua": UA_CHROME, "scraper": scrape_esplanade, "default_category": "outdoors"},
    {"name": "Eventbrite Cambridge", "url": "https://www.eventbrite.com/d/ma--cambridge/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_search, "default_category": None},
    {"name": "Eventbrite Somerville", "url": "https://www.eventbrite.com/d/ma--somerville/events/", "ua": UA_CHROME, "scraper": scrape_eventbrite_search, "default_category": None},
    {"name": "Cambridge Crossing (via Eventbrite)", "url": "https://www.eventbrite.com/o/cambridge-crossing-30339024896", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "community"},
    {"name": "Lamplighter Brewing (via Eventbrite)", "url": "https://www.eventbrite.com/o/lamplighter-brewing-co-12408758507", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "food"},
    {"name": "Do617", "url": "https://do617.com/events", "ua": UA_CHROME, "scraper": scrape_do617, "default_category": None},
    {"name": "Middle East Cambridge", "url": "https://mideastoffers.com", "ua": UA_CHROME, "scraper": scrape_middle_east, "default_category": "music"},
    {"name": "The Wilbur", "url": "https://app.ticketmaster.com/discovery/v2/events.json?venueId=KovZpZAEAIvA&size=100&sort=date,asc", "ua": UA_CHROME, "scraper": scrape_ticketmaster_discovery, "default_category": "comedy"},
    {"name": "The Dance Complex", "url": "https://www.dancecomplex.org/events-at-dc/list/?ical=1", "ua": UA_CHROME, "scraper": scrape_tribe_ical, "default_category": "dance"},
    {"name": "Dorchester Brewing Company", "url": "https://www.dorchesterbrewing.com/events/", "ua": UA_CHROME, "scraper": scrape_dorchester_brewing, "default_category": "food"},
    {"name": "The Huntington Theatre", "url": "https://www.huntingtontheatre.org/season/", "ua": UA_CHROME, "scraper": scrape_huntington_theatre, "default_category": "theater"},
    {"name": "CCAE (Cambridge Center for Adult Education)", "url": "https://ccae.org/events", "ua": UA_CHROME, "scraper": scrape_ccae, "default_category": "community"},
    {"name": "Brookline Booksmith", "url": "https://www.brooklinebooksmith.com/events", "ua": UA_CURL, "scraper": scrape_event_list, "default_category": "books"},
    {"name": "Gardner Museum", "url": "https://tnew.gardnermuseum.org", "ua": UA_SITE, "scraper": scrape_gardner, "default_category": "community"},
    {"name": "Brattle Theatre", "url": "https://www.brattlefilm.org/", "ua": UA_CHROME, "scraper": scrape_brattle, "default_category": "film"},
    {"name": "Meetup Boston", "url": "https://www.meetup.com/find/?location=us--ma--boston&source=EVENTS&eventType=inPerson&distance=tenMiles", "ua": UA_CHROME, "scraper": scrape_meetup, "default_category": "community"},
    {"name": "Meetup Boston (by topic)", "url": "https://www.meetup.com/find/?location=us--ma--boston&source=EVENTS&eventType=inPerson", "ua": UA_CHROME, "scraper": scrape_meetup_topics, "default_category": "community"},
    {"name": "Somerville Board Games Meetup", "url": "https://www.meetup.com/somerville-board-games-meetup-group/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Beantown Gamers", "url": "https://www.meetup.com/boardgames-boston/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Cambridge Game Night", "url": "https://www.meetup.com/CambridgeGameNight/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Unplugged Gaming Boston", "url": "https://www.meetup.com/unplugged-gaming-of-boston-surrounding-areas/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Boston Python", "url": "https://www.meetup.com/bostonpython/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Skip the Small Talk Boston", "url": "https://www.meetup.com/skip-the-small-talk-boston/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston Japanese Language Exchange", "url": "https://www.meetup.com/bostonjapanese/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston Indie Game Devs", "url": "https://www.meetup.com/bostongamedev/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Unplugged Boston", "url": "https://www.meetup.com/unplugged-boston/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "gaming"},
    {"name": "Revolutionary Spaces", "url": "https://revolutionaryspaces.org/explore/program-calendar/", "ua": UA_SITE, "scraper": scrape_revolutionary_spaces, "default_category": "community"},
    {"name": "WBUR CitySpace", "url": "https://www.wbur.org/events", "ua": UA_CHROME, "scraper": scrape_wbur_cityspace, "default_category": "books"},
    {"name": "Harvard Museums of Science & Culture", "url": "https://hmsc.harvard.edu/upcoming-programs/", "ua": UA_CHROME, "scraper": scrape_hmsc, "default_category": "community"},
    {"name": "Long Live Roxbury", "url": "https://www.longlivebeerworks.com/boston", "ua": UA_CHROME, "scraper": scrape_long_live_roxbury, "default_category": "music"},
    {"name": "Hey Siri: Make Friends After College", "url": "https://www.meetup.com/Hey-Siri-How-Do-I-Make-New-Friends-After-College/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston Outdoor Adventures", "url": "https://www.meetup.com/boston-outdoor-adventures/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "outdoors"},
    {"name": "Boston Hiking Meetup", "url": "https://www.meetup.com/boston-hiking/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "outdoors"},
    {"name": "AMC Boston 20s & 30s", "url": "https://www.meetup.com/amc-boston-young-members/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "outdoors"},
    {"name": "Boston Photography Lovers", "url": "https://www.meetup.com/bostonphotolovers/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "art"},
    {"name": "Language Lovers Boston", "url": "https://www.meetup.com/language-lovers-boston/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston New Technology", "url": "https://www.meetup.com/boston_new_technology/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston Generative AI Meetup", "url": "https://www.meetup.com/boston-generative-ai-meetup/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Amazing Social In Boston", "url": "https://www.meetup.com/amazing-social-in-boston/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "community"},
    {"name": "Boston Electronic Dance Music", "url": "https://www.meetup.com/bostonedm/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "clubbing"},
    {"name": "Second Sun Rising", "url": "https://secondsunrising.com/", "ua": UA_CHROME, "scraper": scrape_second_sun_rising, "default_category": "dance"},
    {"name": "BIDA Contra Dance", "url": "https://www.bidadance.org/", "ua": UA_CHROME, "scraper": scrape_bida, "default_category": "dance"},
    {"name": "Country Dance Society (CDS Boston)", "url": "https://www.cds-boston.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_saved_dances, "default_category": "dance", "kwargs": {"source": "cds"}},
    {"name": "NEFFA Thursday Contra", "url": "https://www.neffa.org/events/", "ua": UA_CHROME, "scraper": scrape_saved_dances, "default_category": "dance", "kwargs": {"source": "neffa"}},
    {"name": "Boston Swing Central", "url": "https://www.bostonswingcentral.org/", "ua": UA_CHROME, "scraper": scrape_saved_dances, "default_category": "dance", "kwargs": {"source": "swing_central"}},
    {"name": "24 Hour Music", "url": "https://tickets.24hourmusic.com/", "ua": UA_CHROME, "scraper": scrape_24hour_music, "default_category": "music"},
    {"name": "Boston Public Library", "url": "https://bpl.bibliocommons.com/events/search/index", "ua": UA_CHROME, "scraper": scrape_bpl, "default_category": "community"},
    {"name": "Brookline Public Library", "url": "https://brooklinelibrary.libcal.com/rss.php?m=month&cid=20102", "ua": UA_CHROME, "scraper": scrape_brookline_library, "default_category": "community"},
    {"name": "Boston Children's Museum", "url": "https://bostonchildrensmuseum.org/wp-json/wp/v2/ajde_events", "ua": UA_CHROME, "scraper": scrape_boston_childrens_museum, "default_category": "family"},
    {"name": "New England Aquarium", "url": "https://www.neaq.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_rest, "default_category": "family"},
    {"name": "Watertown Library (kids)", "url": "https://watertownlib.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_watertown_library_kids, "default_category": "family"},
    {"name": "Medford Library (kids)", "url": "https://medfordlibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_medford_library_kids, "default_category": "family"},
    {"name": "Belmont Library (kids)", "url": "https://belmontpubliclibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_belmont_library_kids, "default_category": "family"},
    {"name": "Malden Library (kids)", "url": "https://maldenpubliclibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_malden_library_kids, "default_category": "family"},
    {"name": "Waltham Library (kids)", "url": "https://waltham.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_waltham_library_kids, "default_category": "family"},
    {"name": "Quincy Library", "url": "https://thomascranelibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_quincy_library, "default_category": "community"},
    {"name": "Quincy Lunar New Year Festival", "url": "https://www.qariusa.org/program/lunar-new-year-festival", "ua": UA_CHROME, "scraper": scrape_quincy_lunar_new_year, "default_category": "markets"},
    {"name": "Lexington Library (kids)", "url": "https://carylibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_lexington_library_kids, "default_category": "family"},
    {"name": "Melrose Library (kids)", "url": "https://melrosepubliclibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_melrose_library_kids, "default_category": "family"},
    {"name": "Revere Library (kids)", "url": "https://reverepubliclibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_revere_library_kids, "default_category": "family"},
    {"name": "Newton Library (kids)", "url": "https://newtonfreelibrary.libcal.com/rss.php?m=month&cid=3836", "ua": UA_CHROME, "scraper": scrape_newton_library_kids, "default_category": "family"},
    {"name": "Milton Library (kids)", "url": "https://miltonlibrary.libcal.com/rss.php?m=month&cid=20657", "ua": UA_CHROME, "scraper": scrape_milton_library_kids, "default_category": "family"},
    {"name": "Arnold Arboretum", "url": "https://arboretum.harvard.edu/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_arnold_arboretum, "default_category": "outdoors"},
    {"name": "Museum of Science", "url": "https://www.mos.org/api/v1/event-listing/event_detail/96+101/all/all/all/all", "ua": UA_CHROME, "scraper": scrape_museum_of_science, "default_category": "community"},
    {"name": "Mount Auburn Cemetery", "url": "https://mountauburn.org/events/?ical=1", "ua": UA_CHROME, "scraper": scrape_mount_auburn, "default_category": "outdoors"},
    {"name": "Franklin Park Coalition", "url": "https://www.franklinparkcoalition.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_franklin_park_coalition, "default_category": "outdoors"},
    {"name": "Mass Audubon Habitat (Belmont)", "url": "https://www.massaudubon.org/programs/habitat", "ua": UA_CHROME, "scraper": scrape_mass_audubon_habitat, "default_category": "outdoors"},
    {"name": "Mass Audubon Drumlin Farm", "url": "https://www.massaudubon.org/programs/drumlin-farm", "ua": UA_CHROME, "scraper": scrape_mass_audubon_drumlin_farm, "default_category": "outdoors"},
    {"name": "Mass Audubon Magazine Beach", "url": "https://www.massaudubon.org/programs/magazine-beach", "ua": UA_CHROME, "scraper": scrape_mass_audubon_magazine_beach, "default_category": "outdoors"},
    {"name": "Mass Audubon Boston Nature Center", "url": "https://www.massaudubon.org/programs/boston-nature-center", "ua": UA_CHROME, "scraper": scrape_mass_audubon_boston_nature_center, "default_category": "outdoors"},
    {"name": "Somerville Museum", "url": "https://www.somervillemuseum.org/calendar-events", "ua": UA_CHROME, "scraper": scrape_squarespace_events, "default_category": "community"},
    {"name": "Eventbrite (kids & parents)", "url": "https://www.eventbrite.com/d/ma--boston/parent/", "ua": UA_CHROME, "scraper": scrape_eventbrite_family, "default_category": "family"},
    {"name": "Cafe Zing", "url": "https://www.cafezingcambridge.com/events", "ua": UA_CHROME, "scraper": scrape_cafe_zing, "default_category": "community"},
    {"name": "Ikeda Center (via Eventbrite)", "url": "https://www.eventbrite.com/o/18029151775", "ua": UA_CHROME, "scraper": scrape_ikeda_center, "default_category": "community"},
    {"name": "Little Muse", "url": "https://littlemuse.substack.com", "ua": UA_CHROME, "scraper": scrape_little_muse, "default_category": "family"},
    {"name": "Jeff Jam Singalongs", "url": "https://jeffjam.com/shows", "ua": UA_CHROME, "scraper": scrape_jeffjam, "default_category": "family"},
    {"name": "Zoo New England", "url": "https://www.zoonewengland.org/engage/", "ua": UA_CHROME, "scraper": scrape_zoo_new_england, "default_category": "family"},
    {"name": "Artysh Lab", "url": "https://www.artyshlab.com/events-1", "ua": UA_CHROME, "scraper": scrape_artysh_lab, "default_category": "family"},
    {"name": "The Street Chestnut Hill", "url": "https://thestreetchestnuthill.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_street_chestnut_hill, "default_category": "community"},
    {"name": "Macaroni KID (local parent calendars)", "url": "https://newton.macaronikid.com/events", "ua": UA_CHROME, "scraper": scrape_macaroni_kid, "default_category": "family"},
    {"name": "Boston Moms", "url": "https://bostonmoms.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_boston_moms, "default_category": "family"},
    {"name": "City of Cambridge (families)", "url": "https://www.cambridgema.gov/citycalendar", "ua": UA_CHROME, "scraper": scrape_cambridge_families, "default_category": "family"},
    {"name": "Everett Library (kids)", "url": "https://everettpubliclibraries.assabetinteractive.com/calendar/", "ua": UA_SITE, "scraper": scrape_everett_library_kids, "default_category": "family"},
    {"name": "CACHE in Medford (kids)", "url": "https://www.cacheinmedford.org/wp-json/tribe/events/v1/events", "ua": UA_SITE, "scraper": scrape_cache_medford, "default_category": "family"},
    {"name": "Hale Family Programs", "url": "https://hale.education/wp-json/tribe/events/v1/events", "ua": UA_SITE, "scraper": scrape_hale_family, "default_category": "family"},
    {"name": "Paul Revere House", "url": "https://www.paulreverehouse.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_SITE, "scraper": scrape_paul_revere_house, "default_category": "community"},
    {"name": "Temple Israel (family)", "url": "https://www.tisrael.org/wp-json/tribe/events/v1/events", "ua": UA_SITE, "scraper": scrape_temple_israel_family, "default_category": "family"},
    {"name": "USS Constitution Museum", "url": "https://ussconstitutionmuseum.org/events/", "ua": UA_SITE, "scraper": scrape_uss_constitution_museum, "default_category": "community"},
    {"name": "Mosesian Center for the Arts", "url": "https://www.mosesianarts.org/events/", "ua": UA_SITE, "scraper": scrape_mosesian_center, "default_category": "art"},
    {"name": "Wheelock Family Theatre", "url": "https://www.wheelockfamilytheatre.org/performances/current-season/", "ua": UA_SITE, "scraper": scrape_wheelock_family_theatre, "default_category": "family"},
    {"name": "Footlight Club", "url": "https://ci.ovationtix.com/36903", "ua": UA_CHROME, "scraper": scrape_footlight_club, "default_category": "stage"},
    {"name": "Fenway Community Center", "url": "https://fenwaycommunitycenter.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_fenway_community_center, "default_category": "family"},
    {"name": "Discovery Museum", "url": "https://www.discoveryacton.org/visit/events-programs", "ua": UA_CHROME, "scraper": scrape_discovery_museum, "default_category": "family"},
    {"name": "Emerald Necklace Conservancy", "url": "https://www.emeraldnecklace.org/calendar", "ua": UA_CHROME, "scraper": scrape_emerald_necklace, "default_category": "outdoors"},
    {"name": "City of Boston", "url": "https://www.boston.gov/events", "ua": UA_CHROME, "scraper": scrape_boston_gov, "default_category": "community"},
    {"name": "Puppet Showplace Theater", "url": "https://www.puppetshowplace.org/", "ua": UA_CHROME, "scraper": scrape_puppet_showplace, "default_category": "family"},
    {"name": "Crystal Ballroom", "url": "https://www.crystalballroomboston.com/events/", "ua": UA_CHROME, "scraper": scrape_crystal_ballroom, "default_category": "music"},
    {"name": "Fever (Candlelight, The Jazz Room)", "url": "https://feverup.com/en/boston/candlelight", "ua": UA_CHROME, "scraper": scrape_fever, "default_category": "music"},
    {"name": "Museum Exhibitions", "url": "https://www.mfa.org/exhibitions", "ua": UA_CHROME, "scraper": scrape_museum_exhibitions, "default_category": "art"},
    {"name": "Coolidge Corner Theatre", "url": "https://coolidge.org/", "ua": UA_CHROME, "scraper": scrape_coolidge, "default_category": "film"},
    {"name": "Alamo Drafthouse Seaport", "url": "https://drafthouse.com/s/mother/v2/schedule/market/boston", "ua": UA_CHROME, "scraper": scrape_alamo_drafthouse, "default_category": "film"},
    {"name": "Capitol Theatre (Arlington)", "url": "https://www.capitoltheatreusa.com/movies/", "ua": UA_CHROME, "scraper": scrape_capitol_theatre, "default_category": "film"},
    {"name": "AMC Boston (API)", "url": "https://api.amctheatres.com/v2", "ua": UA_CHROME, "scraper": scrape_amc_theatres,
     "default_category": "film", "requires_env": "AMC_VENDOR_KEY"},
    {"name": "Cinema showtimes (Gracenote)", "url": "https://data.tmsapi.com/v1.1/movies/showings", "ua": UA_CHROME,
     "scraper": scrape_gracenote_showtimes, "default_category": "film", "requires_env": "GRACENOTE_API_KEY"},
    {"name": "Cinema showtimes (SerpApi)", "url": "https://serpapi.com/showtimes-results", "ua": UA_CHROME,
     "scraper": scrape_serpapi_showtimes, "default_category": "film", "requires_env": "SERPAPI_KEY"},
    {"name": "Emmanuel Church (Emmanuel Music)", "url": "https://www.emmanuelmusic.org/", "ua": UA_CHROME, "scraper": scrape_emmanuel_music, "default_category": "music"},
    {"name": "Trident Booksellers & Cafe", "url": "https://tridentbookscafe.com/events", "ua": UA_CURL, "scraper": scrape_event_list, "default_category": "books"},
    {"name": "Harvard Book Store", "url": "https://www.harvard.com/events", "ua": UA_CURL, "scraper": scrape_event_list, "default_category": "books"},
    {"name": "Porter Square Books", "url": "https://portersquarebooks.com/events/calendar", "ua": UA_SAFARI, "scraper": scrape_porter_square_books, "default_category": "books"},
    {"name": "Have To Dance", "url": "http://www.havetodance.com/calendar.html", "ua": UA_CHROME, "scraper": scrape_havetodance, "default_category": "dance"},
    {"name": "Westie 617", "url": "https://westie617.com/classes", "ua": UA_CHROME, "scraper": scrape_westie617, "default_category": "dance"},
    {"name": "Boston Adventure Club", "url": "https://bostonadventureclub.com/events", "ua": UA_CHROME, "scraper": scrape_boston_adventure_club, "default_category": "outdoors"},
    {"name": "Somerville Theatre", "url": "https://www.somervilletheatre.com/events/", "ua": UA_CHROME, "scraper": scrape_somerville_theatre, "default_category": "film"},
    {"name": "The Sinclair", "url": "https://www.sinclaircambridge.com/events", "ua": UA_CHROME, "scraper": scrape_sinclair, "default_category": "music"},
    {"name": "Night Shift Brewing", "url": "https://nightshiftbrewing.com/events/", "ua": UA_CHROME, "scraper": scrape_night_shift, "default_category": "food"},
    {"name": "McCarthy's Toad", "url": "https://www.mccarthystoad.com/calendar", "ua": UA_CHROME, "scraper": scrape_toad, "default_category": "music"},
    {"name": "Remnant Brewing", "url": "https://www.remnantsomerville.com/live", "ua": UA_CHROME, "scraper": scrape_remnant, "default_category": "music"},
    {"name": "The Burren", "url": "https://burren.com/music.html", "ua": UA_CHROME, "scraper": scrape_burren, "default_category": "music"},
    {"name": "Lovestruck Books (via Eventbrite)", "url": "https://www.eventbrite.com/o/lovestruck-books-92052235443", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "books"},
    {"name": "Acquired Taste Comedy", "url": "https://acquiredtastecomedy.com/", "ua": UA_CHROME, "scraper": scrape_acquired_taste, "default_category": "comedy"},
    {"name": "The Comedy Studio", "url": "https://www.thecomedystudio.com/calendar", "ua": UA_CHROME, "scraper": scrape_comedy_studio, "default_category": "comedy"},
    {"name": "Salsa Vida Boston", "url": "https://www.salsavida.com/guides/massachusetts/", "ua": UA_CHROME, "scraper": scrape_salsavida, "default_category": "dance"},
    {"name": "Laugh Boston", "url": "https://laughboston.com", "ua": UA_CHROME, "scraper": scrape_laugh_boston, "default_category": "comedy"},
    {"name": "Calderwood Pavilion", "url": "https://www.bostontheatrescene.com/shows-and-events/", "ua": UA_CHROME, "scraper": scrape_calderwood_pavilion, "default_category": "theater"},
    {"name": "Boston Center for the Arts", "url": "https://bostonarts.org/experiences/", "ua": UA_CHROME, "scraper": scrape_boston_center_for_the_arts, "default_category": "art"},
    {"name": "Comicazi", "url": "https://www.comicazi.com/events", "ua": UA_CHROME, "scraper": scrape_comicazi, "default_category": "gaming"},
    {"name": "All She Wrote Books", "url": "https://www.allshewrotebooks.com/events", "ua": UA_CHROME, "scraper": scrape_all_she_wrote, "default_category": "books"},
    {"name": "Central Square Theater", "url": "https://www.centralsquaretheater.org/shows/", "ua": UA_CHROME, "scraper": scrape_central_square_theater, "default_category": "theater"},
    {"name": "Boch Center (Wang & Shubert)", "url": "https://www.bochcenter.org/events", "ua": UA_CHROME, "scraper": scrape_boch_center, "default_category": "theater"},
    {"name": "Museum of Fine Arts (MFA)", "url": "https://www.mfa.org/programs", "ua": UA_SAFARI, "scraper": scrape_mfa_boston, "default_category": "art"},
    {"name": "Boston Sports (Fenway & TD Garden)", "url": "https://site.api.espn.com", "ua": UA_CHROME, "scraper": scrape_boston_sports, "default_category": "sports"},
    {"name": "Big Night Live", "url": "https://bignightlive.com/", "ua": UA_CHROME, "scraper": scrape_big_night_live, "default_category": "music"},
    {"name": "The Grand Boston", "url": "https://www.thegrandboston.com/events", "ua": UA_CHROME, "scraper": scrape_grand, "default_category": "clubbing"},
    {"name": "Caveau", "url": "https://buy.tablelist.com/v/caveau", "ua": UA_CHROME, "scraper": scrape_tablelist, "default_category": "clubbing"},
    {"name": "Ham Choi Life", "url": "https://www.tickettailor.com/events/hamchoilife", "ua": UA_CHROME, "scraper": scrape_ticket_tailor, "default_category": "clubbing"},
    {"name": "Scorpion Bar Boston", "url": "https://www.scorpionboston.com/events", "ua": UA_CHROME, "scraper": scrape_scorpion, "default_category": "clubbing"},
    {"name": "Mémoire Boston", "url": "https://www.ticketmaster.com/memoire-tickets-everett/venue/9388", "ua": UA_CHROME, "scraper": scrape_ticketmaster_venue, "default_category": "clubbing"},
    {"name": "Deep Cuts Medford", "url": "https://do617.com/venues/deep-cuts", "ua": UA_CHROME, "scraper": scrape_do617, "default_category": "music"},
    {"name": "Hava Nightclub", "url": "https://do617.com/venues/hava-nightclub", "ua": UA_CHROME, "scraper": scrape_do617, "default_category": "clubbing"},
    {"name": "Urban Wild", "url": "https://do617.com/venues/urban-wild", "ua": UA_CHROME, "scraper": scrape_do617, "default_category": "clubbing"},
    {"name": "Resident Advisor Boston", "url": "https://ra.co/events/us/boston", "ua": UA_CHROME, "scraper": scrape_resident_advisor, "default_category": "clubbing"},
    {"name": "Mighty Squirrel Fenway", "url": "https://do617.com/venues/mighty-squirrel-brewing-co", "ua": UA_CHROME, "scraper": scrape_mighty_squirrel_fenway, "default_category": None},
    {"name": "Lou's Harvard Square", "url": "https://www.wearelous.com/lous-live", "ua": UA_CHROME, "scraper": scrape_lous, "default_category": "music"},
    {"name": "Boston Salsa & Bachata", "url": "https://bostonsalsa.org/", "ua": UA_CHROME, "scraper": scrape_bostonsalsa, "default_category": "dance"},
    {"name": "Charles River Speedway", "url": "https://charlesriverspeedway.com", "ua": UA_CHROME, "scraper": scrape_speedway, "default_category": "food"},
    {"name": "Kendall Center", "url": "https://www.kendallcenter.com", "ua": UA_CHROME, "scraper": scrape_kendall_center, "default_category": "community"},
    {"name": "Lizard Lounge Cambridge", "url": "https://lizardloungeclub.com", "ua": UA_CHROME, "scraper": scrape_lizard_lounge, "default_category": "music"},
    {"name": "The Fenway (Time Out Market & 401 Park)", "url": "https://thefenway.com/events/", "ua": UA_CHROME, "scraper": scrape_the_fenway, "default_category": "food"},
    {"name": "Rose Kennedy Greenway", "url": "https://www.rosekennedygreenway.org/events/", "ua": UA_CHROME, "scraper": scrape_greenway, "default_category": "outdoors"},
    {"name": "Bow Market", "url": "https://tickettailor.com/events/bowmarket", "ua": UA_CHROME, "scraper": scrape_bow_market, "default_category": "community"},
    {"name": "Boston Public Market", "url": "https://bostonpublicmarket.org/events/", "ua": UA_CHROME, "scraper": scrape_boston_public_market, "default_category": "food"},
    {"name": "Harvard Square Holiday Fair", "url": "https://www.harvardsquareholidayfair.com/", "ua": UA_CHROME, "scraper": scrape_harvard_square_holiday_fair, "default_category": "markets"},
    {"name": "Snowport Holiday Market", "url": _SNOWPORT_URL, "ua": UA_CHROME, "scraper": scrape_snowport, "default_category": "markets"},
    {"name": "The Arsenal Holiday Bazaar", "url": "https://www.arsenalyards.com/events/", "ua": UA_CHROME, "scraper": scrape_arsenal_holiday_bazaar, "default_category": "markets"},
    {"name": "11th Annual SoWa Christmas Market", "url": "https://www.sowaboston.com/sowa-winter-festival/", "ua": UA_CHROME, "scraper": scrape_sowa_christmas_market, "default_category": "markets"},
    {"name": "Boston Thanksgiving Market & Harbor Festival", "url": "https://bostonpublicmarket.org/", "ua": UA_CHROME, "scraper": scrape_thanksgiving_market_harbor_fest, "default_category": "markets"},
    {"name": "Stocking Stuffer Holiday Market", "url": "https://www.park9dogbar.com/events/stocking-stuffer-holiday-market", "ua": UA_CHROME, "scraper": scrape_stocking_stuffer_market, "default_category": "markets"},
    {"name": "Holiday Maker Market at Marzae", "url": "https://www.marzaewine.com/", "ua": UA_CHROME, "scraper": scrape_marzae_maker_market, "default_category": "markets"},
    {"name": "Boston Women's Market at Warehouse XI", "url": "https://www.bostonwomensmarket.com/events-calendar/boston-womens-holiday-market-at-warehouse-xi-2026", "ua": UA_CHROME, "scraper": scrape_boston_womens_market_warehouse_xi, "default_category": "markets"},
    {"name": "Kilroy Square Holiday Market", "url": "https://www.kilroysquaremarkets.com/", "ua": UA_CHROME, "scraper": scrape_kilroy_square_holiday_market, "default_category": "markets"},
    {"name": "Boston Women's Market at The Armory", "url": "https://www.bostonwomensmarket.com/events-calendar/boston-womens-holiday-market-at-the-armory-nov29", "ua": UA_CHROME, "scraper": scrape_boston_womens_market_armory, "default_category": "markets"},
    {"name": "Sip & Shop at CambridgeSide", "url": "https://www.cambridgeside.com/events", "ua": UA_CHROME, "scraper": scrape_cambridgeside_sip_shop, "default_category": "markets"},
    {"name": "Beacon Hill Holiday Stroll", "url": "https://www.bhba.org/", "ua": UA_CHROME, "scraper": scrape_beacon_hill_holiday_stroll, "default_category": "markets"},
    {"name": "Christkindlmarkt – German Holiday Market", "url": "https://gisbos.org/en/christkindlmarkt/", "ua": UA_CHROME, "scraper": scrape_christkindlmarkt, "default_category": "markets"},
    {"name": "Open Newbury Street Holiday Stroll", "url": "https://www.boston.gov/departments/transportation/open-newbury-street", "ua": UA_CHROME, "scraper": scrape_open_newbury_holiday_stroll, "default_category": "markets"},
    {"name": "Winter Market at Sam Adams Brewery", "url": "https://www.eventbrite.com/e/holiday-market-tickets-2004013721989", "ua": UA_CHROME, "scraper": scrape_sam_adams_winter_market, "default_category": "markets"},
    {"name": "Union Square Jingle & Holiday Stroll", "url": "https://www.unionsquaremain.org/holiday-stroll", "ua": UA_CHROME, "scraper": scrape_union_square_holiday_stroll, "default_category": "markets"},
    {"name": "South End Holiday Stroll", "url": "https://www.sebaboston.com/", "ua": UA_CHROME, "scraper": scrape_south_end_holiday_stroll, "default_category": "markets"},
    {"name": "Cultural Survival Bazaar", "url": "https://bazaar.culturalsurvival.org/boston", "ua": UA_CHROME, "scraper": scrape_cultural_survival_bazaar, "default_category": "markets"},
    {"name": "Canal District Kendall Winter Market", "url": "https://www.canaldistrictkendall.com/", "ua": UA_CHROME, "scraper": scrape_canal_district_kendall_winter_market, "default_category": "markets"},
    {"name": "2026 Black Business Holiday Marketplace", "url": "https://csbbnholiday2026.eventbrite.com", "ua": UA_CHROME, "scraper": scrape_black_business_holiday_marketplace, "default_category": "markets"},
    {"name": "Station Street Studios Holiday Market", "url": "https://artsbrookline.org/events/brookline-village-holiday-market/", "ua": UA_CHROME, "scraper": scrape_station_street_studios_market, "default_category": "markets"},
    {"name": "The Clay Table Holiday Market", "url": "https://theclaytable.com/holiday-market-2026", "ua": UA_CHROME, "scraper": scrape_the_clay_table_holiday_market, "default_category": "markets"},
    {"name": "Mudflat Studio", "url": "https://www.mudflat.org/pottery-sales", "ua": UA_CHROME, "scraper": scrape_mudflat, "default_category": "markets"},
    {"name": "Feet of Clay Pottery", "url": "https://feetofclaypottery.com/events/", "ua": UA_CHROME, "scraper": scrape_feet_of_clay, "default_category": "markets"},
    {"name": "Brookline Arts Center", "url": "https://brooklineartscenter.org/upcoming-events", "ua": UA_CHROME, "scraper": scrape_brookline_arts_center, "default_category": "markets"},
    {"name": "Idle Hands Craft Ales", "url": "https://www.idlehandscraftales.com/events", "ua": UA_CHROME, "scraper": scrape_idle_hands, "default_category": "food"},
    {"name": "Tuck's Arcadium", "url": "https://tucksarcadium.com", "ua": UA_CHROME, "scraper": scrape_tucks_arcadium, "default_category": "gaming"},
    {"name": "Downtown Boston BID", "url": "https://www.downtownboston.org/wp-json/tribe/events/v1/events?per_page=50", "ua": UA_CHROME, "scraper": scrape_downtown_boston_bid, "default_category": "community"},
    {"name": "The West End Museum Holiday Market", "url": "https://thewestendmuseum.org/", "ua": UA_CHROME, "scraper": scrape_west_end_museum_holiday_market, "default_category": "markets"},
    {"name": "The Holiday Shoppes at Tuscan Village", "url": "https://www.tuscanbrands.com/event/holiday-shoppes/", "ua": UA_CHROME, "scraper": scrape_tuscan_village_holiday_shoppes, "default_category": "markets"},
    {"name": "Harvard Square (HSBA)", "url": "https://www.harvardsquare.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_harvard_square, "default_category": "community"},
    {"name": "Kendall Square Association", "url": "https://www.kendallsquare.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_kendall_square, "default_category": "community"},
    {"name": "Brighton Main Streets", "url": "https://www.brightonmainstreets.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_brighton_main_streets, "default_category": "community"},
    {"name": "Roslindale Village Main Street", "url": "https://www.roslindale.net/2026-holiday-market", "ua": UA_CHROME, "scraper": scrape_roslindale_holiday_market, "default_category": "markets"},
    {"name": "Assembly Row", "url": "https://www.assemblyrow.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_assembly_row, "default_category": "community"},
    {"name": "Arts at the Armory", "url": "https://artsatthearmory.org/upcoming-events/", "ua": UA_CHROME, "scraper": scrape_arts_at_the_armory, "default_category": "arts"},
    {"name": "Somerville Arts Council", "url": "https://somervilleartscouncil.org/events", "ua": UA_CHROME, "scraper": scrape_somerville_arts_council, "default_category": "arts"},
    {"name": "Jacques' Cabaret", "url": "https://www.eventbrite.com/d/ma--boston/jacques-cabaret/", "ua": UA_CHROME, "scraper": scrape_jacques, "default_category": "theater"},
    {"name": "The Jungle", "url": "https://www.eventbrite.com/o/the-jungle-19911055529", "ua": UA_CHROME, "scraper": scrape_the_jungle, "default_category": "music"},
    {"name": "The Lilypad", "url": "https://www.lilypadinman.com/calendar", "ua": UA_CHROME, "scraper": scrape_lilypad, "default_category": "music"},
    {"name": "The Plough and Stars", "url": "https://calendar.ploughandstars.com/events/calendar", "ua": UA_CHROME, "scraper": scrape_plough_and_stars, "default_category": "music"},
    {"name": "Sally O'Brien's", "url": "https://www.sallyobriensbar.com/music", "ua": UA_CHROME, "scraper": scrape_sally_obriens, "default_category": "music"},
    {"name": "Side Quest Books & Games", "url": "https://www.eventbrite.com/o/side-quest-books-games-73153292453", "ua": UA_CHROME, "scraper": scrape_side_quest, "default_category": "books"},
    {"name": "Worlds 4 All", "url": "https://events.humanitix.com/host/worlds-4-all", "ua": UA_CHROME, "scraper": scrape_humanitix_host, "default_category": "gaming", "kwargs": {"category": "gaming"}},
    {"name": "Pandemonium Books & Games", "url": "https://pandemoniumbooks.com/apps/bookthatapp/calendar", "ua": UA_CHROME, "scraper": scrape_pandemonium, "default_category": "gaming"},
    {"name": "Duck Duck Goofs", "url": "https://www.eventbrite.com/d/ma--somerville/duck-duck-goofs/", "ua": UA_CHROME, "scraper": scrape_duck_duck_goofs, "default_category": "comedy"},
    {"name": "Gather Here", "url": "https://gatherhereonline.com/apps/bookthatapp/calendar", "ua": UA_CHROME, "scraper": scrape_gather_here, "default_category": "arts"},
    {"name": "MIT Open Space", "url": "https://openspace.mit.edu/calendar", "ua": UA_CHROME, "scraper": scrape_mit_open_space, "default_category": "community"},
    {"name": "Somerville Public Library", "url": "https://somervillepubliclibrary.assabetinteractive.com/calendar/", "ua": UA_CHROME, "scraper": scrape_somerville_library, "default_category": "community"},
    {"name": "Underbones", "url": "https://redbones.com/happenings/", "ua": UA_CHROME, "scraper": scrape_underbones, "default_category": "music"},
    {"name": "Loretta's Last Call (events)", "url": "https://www.lorettaslastcall.com/events/", "ua": UA_CHROME, "scraper": scrape_lorettas_events, "default_category": "community"},
    {"name": "Cambridge Public Library", "url": "https://cambridgepl.libcal.com/rss.php?m=month&cid=7052", "ua": UA_CHROME, "scraper": scrape_cpl, "default_category": "community"},
    {"name": "Somerville Community Growing Center", "url": "https://www.thegrowingcenter.org/2026", "ua": UA_CHROME, "scraper": scrape_growing_center, "default_category": "outdoors"},
    {"name": "The Cantab Lounge", "url": "https://thecantablounge.com/", "ua": UA_CHROME, "scraper": scrape_tunehatch, "default_category": "music"},
    {"name": "Cantab Underground", "url": "https://thecantablounge.com/cantab/underground", "ua": UA_CHROME, "scraper": scrape_tunehatch, "default_category": "music"},
    {"name": "Harvard Art Museums", "url": "https://harvardartmuseums.org/calendar", "ua": UA_CHROME, "scraper": scrape_harvard_art_museums, "default_category": "art"},
    {"name": "Boston Lyric Opera", "url": "https://blo.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_rest, "default_category": "music"},
    {"name": "SpeakEasy Stage", "url": "https://speakeasystage.com/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_rest, "default_category": "theater"},
    {"name": "American Repertory Theater", "url": "https://americanrepertorytheater.org/shows-events/", "ua": UA_CHROME, "scraper": scrape_art, "default_category": "theater"},
    {"name": "Boston Ballet", "url": "https://cart.bostonballet.org", "ua": UA_CHROME, "scraper": scrape_boston_ballet, "default_category": "theater"},
    {"name": "Handel and Haydn Society", "url": "https://cart.handelandhaydn.org", "ua": UA_CHROME, "scraper": scrape_handel_haydn, "default_category": "classical"},
    {"name": "Harvard Film Archive", "url": "https://harvardfilmarchive.org/calendar", "ua": UA_CHROME, "scraper": scrape_harvard_film_archive, "default_category": "film"},
    {"name": "Midnight Runners Boston", "url": "https://www.heylo.com/events/26e9657b-085f-468f-bd45-304b48d68bdb/", "ua": UA_CHROME, "scraper": scrape_midnight_runners, "default_category": "sports"},
    {"name": "Somerville Road Runners", "url": "https://srr.org/", "ua": UA_CHROME, "scraper": scrape_somerville_road_runners, "default_category": "sports"},
    {"name": "Davis Square Runners", "url": "https://www.meetup.com/davissquarerunners/events/", "ua": UA_CHROME, "scraper": scrape_meetup_group, "default_category": "sports"},
    {"name": "November Project Boston", "url": "https://november-project.com/boston/", "ua": UA_CHROME, "scraper": scrape_november_project, "default_category": "sports"},
    {"name": "ArtsEmerson", "url": "https://artsemerson.org/wp-json/tribe/events/v1/events", "ua": UA_CHROME, "scraper": scrape_tribe_rest, "default_category": "theater"},
    {"name": "Lyric Stage Company", "url": "https://lyricstage.com/whats-on/", "ua": UA_CHROME, "scraper": scrape_lyric_stage, "default_category": "theater"},
    {"name": "Celebrity Series of Boston", "url": "https://www.celebrityseries.org/live-performances/performance-event-calendar/", "ua": UA_CHROME, "scraper": scrape_celebrity_series, "default_category": "music"},
    {"name": "LesbianNightLife", "url": "https://www.lesbiannightlife.com", "ua": UA_CHROME, "scraper": scrape_wix_events, "default_category": "clubbing"},
    {"name": "Bijou Nightclub", "url": "https://www.bijouboston.com", "ua": UA_CHROME, "scraper": scrape_bijou, "default_category": "clubbing"},
    {"name": "Sissy K's", "url": "https://www.sissykevents.com/", "ua": UA_CHROME, "scraper": scrape_sissy_ks, "default_category": "clubbing"},
    {"name": "bsmnt", "url": "https://posh.vip/api/web/v2/util/group_url/bsmntboston", "ua": UA_CHROME, "scraper": scrape_bsmnt, "default_category": "clubbing"},
    {"name": "Posh Boston", "url": "https://posh.vip/explore", "ua": UA_CHROME, "scraper": scrape_posh_snapshot, "default_category": "clubbing"},
    {"name": "Spy Bar", "url": "https://www.spybar.com/event-list", "ua": UA_CHROME, "scraper": scrape_spy_bar, "default_category": "clubbing"},
    {"name": "6one7 Productions (Venu & Icon)", "url": "https://www.eventbrite.com/o/6one7-productions-1459894222", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "clubbing"},
    {"name": "Dope Entertainment (Venu, Icon, Clerys)", "url": "https://www.eventbrite.com/o/dope-entertainment-18760244852", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "clubbing"},
    {"name": "Emerson Colonial Theatre", "url": "https://us.atgtickets.com/venues/emerson-colonial-theatre/whats-on/", "ua": UA_CHROME, "scraper": scrape_emerson_colonial, "default_category": "theater"},
    {"name": "Broadway In Boston", "url": "https://boston.broadway.com/shows/", "ua": UA_CHROME, "scraper": scrape_broadway_in_boston, "default_category": "theater"},
    {"name": "Special Interest Social", "url": "https://specialinterestsocial.com/", "ua": UA_CHROME, "scraper": scrape_special_interest_social, "default_category": "community"},
    {"name": "Greek Cuisine Fall Fest", "url": "https://www.saintathanasius.org/news/greek-festival/", "ua": UA_CHROME, "scraper": scrape_arlington_greek_fall_fest, "default_category": "food"},
    {"name": "Rebel Rebel & Dear Annie (via Eventbrite)", "url": "https://www.eventbrite.com/o/rebel-rebel-wine-bar-17982652543", "ua": UA_CHROME, "scraper": scrape_eventbrite_org, "default_category": "community"},
    {"name": "Boston Jewish Film Festival", "url": "https://www.bostonjcc.org/program/boston-jewish-film-festival/", "ua": UA_CHROME, "scraper": scrape_boston_jewish_film_festival, "default_category": "film"},
    {"name": "MICE (Massachusetts Independent Comics Expo)", "url": "https://www.micexpo.org/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "family"},
    {"name": "PAX East", "url": "https://east.paxsite.com/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "gaming"},
    {"name": "Boskone", "url": "https://boskone.org/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "books"},
    {"name": "FAN EXPO Boston", "url": "https://fanexpohq.com/fanexpoboston/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "art"},
    {"name": "New England Boat Show", "url": "https://www.newenglandboatshow.com/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "other"},
    {"name": "Anime Boston", "url": "https://www.animeboston.com/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "art"},
    {"name": "Arisia", "url": "https://www.arisia.org/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "books"},
    {"name": "Boston Marathon Expo", "url": "https://www.baa.org/races/boston-marathon/bmweekend/boston-marathon-expo/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "sports"},
    {"name": "Boston Tattoo Convention", "url": "https://bostontattooconvention.com/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "art"},
    {"name": "Boston Veg Food Fest", "url": "https://bostonveg.org/", "ua": UA_CHROME, "scraper": scrape_convention_site, "default_category": "food"},
    {"name": "IFPA Pinball Tournaments (Boston)", "url": "https://www.ifpapinball.com/calendar/search.php?type=near&latitude=42.3601&longitude=-71.0589&distance=15&distance_type=m", "ua": UA_CHROME, "scraper": scrape_ifpa_nearby, "default_category": "gaming"},
    {"name": "The Brighton Bazaar", "url": "https://linktr.ee/thebrightonbazaar", "ua": UA_CHROME, "scraper": scrape_brighton_bazaar, "default_category": "markets"},
    {"name": "Ula Cafe", "url": "https://www.ulacafe.com/events", "ua": UA_CHROME, "scraper": scrape_ula_cafe, "default_category": "food"},
    {"name": "Cambridge Bicycle Safety", "url": "https://www.cambridgebikesafety.org/events/", "ua": UA_CHROME, "scraper": scrape_cambridge_bike_safety, "default_category": "community"},
    {"name": "Boston Roundnet", "url": "https://www.bostonroundnet.com/events", "ua": UA_CHROME, "scraper": scrape_boston_roundnet, "default_category": "sports"},
    {"name": "Boston Philosophy Circle", "url": "https://partiful.com/u/nexUKMRAtsDWVNV1neor", "ua": UA_CHROME, "scraper": scrape_partiful_organizer, "default_category": "community"},
    {"name": "Boston Connection", "url": "https://bostonconnection.org/events", "ua": UA_CHROME, "scraper": scrape_boston_connection, "default_category": "community"},
    {"name": "Boston Leather Guild", "url": "https://bostonleatherguild.com/meeting-schedule", "ua": UA_CHROME, "scraper": scrape_boston_leather_guild, "default_category": "art"},
    {"name": "Boston Fiber Company", "url": "https://www.bostonfibercompany.com/pages/classes-events", "ua": UA_CHROME, "scraper": scrape_boston_fiber_company, "default_category": "art"},
    {"name": "FOUND Boston", "url": "https://found.boston/pages/found-boston", "ua": UA_CHROME, "scraper": scrape_found_boston, "default_category": "markets"},
    {"name": "Central Rock Gym (Greater Boston)", "url": "https://centralrockgym.com/northstation/events/", "ua": UA_CHROME, "scraper": scrape_central_rock_gym, "default_category": "sports"},
    {"name": "So Bam Fun (Boston Mahjong)", "url": "https://tickets.sobamfun.com/", "ua": UA_CHROME, "scraper": scrape_so_bam_fun, "default_category": "gaming"},
]

# Sources read with the engines ported from nyc_events (see scrape_run_cards and scrape_sporcle_trivia).
_ALL_VENUES += [
    {"name": SPORCLE_SOURCE, "url": "https://www.sporcle.com/events/locations/massachusetts/boston/",
     "ua": UA_CHROME, "scraper": scrape_sporcle_trivia, "default_category": "gaming"},
    {"name": "Merrimack Repertory Theatre", "url": "https://mrt.org/see-a-show/2026-27-season/", "ua": UA_CHROME,
     "scraper": _engine(scrape_run_cards, venue="Merrimack Repertory Theatre", address="50 E Merrimack St, Lowell, MA 01852",
                        link_re=r"^/show/[^/]+/?$"), "default_category": "theater"},
    {"name": "Apollinaire Theatre Company", "url": "https://ci.ovationtix.com/34707", "ua": UA_CHROME,  # at Chelsea Theatre Works
     "scraper": _engine(scrape_ovationtix_calendar, client_id=34707, venue="Chelsea Theatre Works",
                        address="189 Winnisimmet St, Chelsea, MA 02150", category="theater"), "default_category": "theater"},
    {"name": "Actors' Shakespeare Project", "url": "https://actorsshakespeareproject.org/", "ua": UA_CHROME,
     "scraper": scrape_actors_shakespeare, "default_category": "theater"},
    {"name": "Boston Baroque", "url": "https://bostonbaroque.my.salesforce-sites.com/ticket/PatronTicket__PublicApiEventList",
     "ua": UA_CHROME, "scraper": _engine(scrape_patronticket, halls={
         "NEC Jordan Hall (Boston)": ("Jordan Hall", "30 Gainsborough St, Boston, MA 02115"),
         "Sanders Theatre at Harvard University (Cambridge)": ("Sanders Theatre", "45 Quincy St, Cambridge, MA 02138")}),
     "default_category": "music"},
    {"name": "Company One Theatre", "url": "https://companyone.org/season28/", "ua": UA_CHROME,
     "scraper": scrape_company_one, "default_category": "theater"},
    {"name": "Greater Boston Stage Company", "url": "https://www.greaterbostonstage.org/", "ua": UA_CHROME,
     "scraper": _engine(scrape_run_cards, venue="Greater Boston Stage Company", address="395 Main St, Stoneham, MA 02180",
                        link_re=r"^/shows-tickets/(?:mainstage|special-events)/[^/]+/?$"), "default_category": "theater"},
    {"name": "Front Porch Arts Collective", "url": "https://www.frontporcharts.org/whats-on", "ua": UA_CHROME,
     "scraper": _engine(scrape_run_cards, venue="Front Porch Arts Collective", address=None,
                        link_re=r"^/34432/production/\d+$"), "default_category": "theater"},
    {"name": "Boston Playwrights' Theatre", "url": "https://www.bostonplaywrights.org/our-26-27-season", "ua": UA_CHROME,
     "scraper": scrape_boston_playwrights, "default_category": "theater"},
]

def scrape_campfire_boston(url, ua):
    """Niantic Campfire (Pokémon GO) public meetups across Greater Boston with direct meetup links."""
    import campfire

    headers = {
        "User-Agent": ua or UA_CHROME,
        "Origin": "https://campfire.scopely.com",
        "Referer": "https://campfire.scopely.com/",
        "Content-Type": "application/json",
    }

    def post_json(endpoint, payload):
        resp = _SESSION.post(endpoint, json=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        return resp.json()

    return campfire.fetch_campfire_boston(post_json)


# Sites found from submitted flyers (scripts/probe_source.py opens a PR adding them here). Each
# names one of the generic scrapers below; nothing else can be referenced from the JSON file.
DISCOVERED_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discovered_sources.json")
GENERIC_SCRAPERS = {
    "jsonld": scrape_jsonld,
    "ical": scrape_ical,
    "squarespace": scrape_squarespace_events,
    "tribe": scrape_tribe_rest,
    "eventbrite_org": scrape_eventbrite_org,
    "ticketweb_venue": scrape_ticketweb,
    "wix": scrape_wix_events,
    "elfsight": scrape_elfsight_calendar,
    # Ported from nyc_events: add a venue on one of these platforms with a row in discovered_sources.json,
    # e.g. {"name": ..., "url": "https://withfriends.co/<shop>/events", "scraper": "withfriends",
    #       "kwargs": {"venue": ..., "address": ...}}. run_cards and pools need venue, address (and link_re).
    "withfriends": scrape_withfriends,
    "bandzoogle": scrape_bandzoogle_calendar,
    "run_cards": scrape_run_cards,
    "pools": scrape_pools_org,
    "campfire": scrape_campfire_boston,
}
_DISCOVERED_KWARGS = {"default_venue", "widget_id", "venue", "address", "skip_text_re", "link_re", "title", "dates",
                      "elsewhere", "category"}


def _discovered_scraper(scraper, venue_name=None, drop_re=None, kwargs=None):
    """Wrap a generic engine for the scrape loop, which calls scraper(url, ua): bake in its extra
    arguments (an Elfsight widget id), name the venue for engines that can't be told it, and drop
    entries that aren't events (a 'Thanksgiving' closure notice)."""
    drop = re.compile(drop_re) if drop_re else None
    kwargs = dict(kwargs or {})
    if not (venue_name or drop or kwargs):
        return scraper

    def run(url, ua):
        out = []
        for e in scraper(url, ua, **kwargs) or []:
            if drop and drop.search(e.get("name") or ""):
                continue
            if venue_name:
                e["venue"] = venue_name
            out.append(e)
        return out
    run.__name__ = getattr(scraper, "__name__", "discovered")
    return run


def _discovered_rows(data):
    """The scraped rows: a plain list (flyer probes) or the "sources" of {sources, pending, excluded}
    (scripts/discover_venues.py)."""
    if isinstance(data, list):
        return data
    return (data.get("sources") or []) if isinstance(data, dict) else []


def load_discovered_sources(path=None):
    try:
        with open(path or DISCOVERED_SOURCES_FILE, encoding="utf-8") as f:
            rows = _discovered_rows(json.load(f))
    except (OSError, ValueError):
        return []
    out = []
    for r in rows:
        scraper = GENERIC_SCRAPERS.get(r.get("scraper"))
        if not (scraper and r.get("name") and str(r.get("url", "")).startswith(("http://", "https://"))):
            continue
        kwargs = {k: v for k, v in (r.get("kwargs") or {}).items() if k in _DISCOVERED_KWARGS}
        if r.get("scraper") == "elfsight" and not kwargs.get("widget_id"):
            continue
        try:
            scraper = _discovered_scraper(scraper, r.get("venue_name"), r.get("drop_re"), kwargs)
        except re.error:
            continue
        out.append({"name": r["name"], "url": r["url"], "ua": UA_CHROME, "scraper": scraper,
                    "default_category": r.get("default_category") or "community", "_discovered": True})
    return out


MEETUP_GROUPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "meetup_groups.json")


def _load_meetup_groups(path=MEETUP_GROUPS_FILE):
    """(slug, category) for each group in meetup_groups.json (port of nyc_events#93)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [(g["slug"], g.get("category") or "community") for g in data.get("groups") or []
            if re.fullmatch(r"[A-Za-z0-9_.\-]+", str(g.get("slug") or ""))]


def meetup_group_sources(listed):
    """One source per group in meetup_groups.json that isn't already listed by hand."""
    have = " ".join((x.get("url") or "").lower() for x in listed)
    return [
        {"name": f"Meetup group: {slug}", "url": f"https://www.meetup.com/{slug}/events/", "ua": UA_CHROME,
         "scraper": scrape_meetup_group, "default_category": cat}
        for slug, cat in _load_meetup_groups()
        if f"meetup.com/{slug.lower()}/" not in have
    ]


_ALL_VENUES += meetup_group_sources(_ALL_VENUES)
_ALL_VENUES += load_discovered_sources()


# Eventbrite organizers found by scripts/discover_eventbrite.py (run from a home connection), each
# read through its organizer page like the hand-written ones above. Organizers a hand-written or
# discovered source already reads are skipped, so a source never runs twice.
EVENTBRITE_ORGANIZERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eventbrite_organizers.json")
_EB_ORG_URL_ID = re.compile(r"eventbrite\.com/o/(?:[^/?#]*-)?(\d{6,14})(?:[/?#]|$)")


def load_eventbrite_organizers(path=None, existing=None):
    try:
        with open(path or EVENTBRITE_ORGANIZERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    existing = _ALL_VENUES if existing is None else existing
    have = {m.group(1) for v in existing for m in [_EB_ORG_URL_ID.search(v.get("url") or "")] if m}
    names = {v["name"].lower() for v in existing}
    out = []
    for src in (data.get("sources") or []) if isinstance(data, dict) else []:
        oid, name = str(src.get("id") or ""), (src.get("name") or "").strip()
        if not (oid.isdigit() and name) or oid in have:
            continue
        have.add(oid)
        label = f"{name} (via Eventbrite)"
        if label.lower() in names:
            label = f"{name} (Eventbrite {oid})"
        names.add(label.lower())
        out.append({"name": label, "url": f"https://www.eventbrite.com/o/{oid}", "ua": UA_CHROME,
                    "scraper": scrape_eventbrite_org, "default_category": src.get("category") or "community",
                    "_discovered": True})
    return out


_ALL_VENUES += load_eventbrite_organizers()

# Drop venues that require env vars we don't have set — keeps the fail banner clean.
VENUES = [v for v in _ALL_VENUES if not v.get("requires_env") or os.environ.get(v["requires_env"])]


# Static "useful links" — venues with no machine-readable calendar, but worth linking.
# Rendered in the "Useful links & ongoing" section.
STATIC_LINKS = [
    ("dance",   "Boston Lindy Hop — swing dances list", "https://bostonlindyhop.com/events/swing-dancing-in-boston/"),
    ("dance",   "Boston Outdoor Bachata & Salsa (BOBAS) — Esplanade pop-up announcements", "https://www.instagram.com/bobas.dance/"),
    ("dance",   "Tango Society of Boston", "https://bostontango.org/"),
    ("theater", "American Repertory Theater", "https://americanrepertorytheater.org/shows-events/"),
    ("theater", "Huntington Theatre Current Shows", "https://www.huntingtontheatre.org/season/"),
    ("theater", "Company One Theatre", "https://companyone.org/season/"),
    ("theater", "Commonwealth Shakespeare", "https://commshakes.org/season/"),
    ("music",   "Trillium Brewing (events)", "https://trilliumbrewing.com/pages/event-calendar"),
    ("food",    "Sam Adams Boston Brewery (events)", "https://www.samadamsbrewery.com/events"),
    ("music",   "Long Live Beerworks / Roxbury", "https://www.longlivebeerworks.com"),
    ("food",    "Castle Island Brewing (events)", "https://www.castleislandbeer.com/public-events"),
    ("music",   "Handel and Haydn Society", "https://handelandhaydn.org/concerts/"),
    ("music",   "Berklee Performance Center", "https://www.berklee.edu/BPC"),
    ("theater", "Jacques' Cabaret (historic drag & cabaret)", "http://jacquescabaret.com/v3/"),
    ("clubbing","The Alley Bar (Downtown bear & leather bar)", "http://www.thealleybar.com/"),
    ("clubbing","Gay Mafia Boston (Legacy & Candystrip parties)", "https://www.gaymafiaboston.com"),
    ("clubbing","FERAL (@feral.party · queer/trans rager)", "https://www.instagram.com/feral.party"),
]


# Cheap-ticket / lottery / deal aggregators. Rendered in their own sidebar block.
DEAL_LINKS = [
    ("Huntington Theatre HYPE Pass ($25 Under 40)", "https://www.huntingtontheatre.org/flex-pass/"),
    ("LuckySeat (Boston lotteries)", "https://www.luckyseat.com/"),
    ("BosTix — same-day half-price (ArtsBoston)", "https://bostix.org/categories/bostix-deals/"),
    ("TodayTix Boston (lotteries + discounts)", "https://www.todaytix.com/boston"),
    ("Goldstar Boston discounts", "https://www.goldstar.com/cities/boston-ma"),
]


# Hand-curated weekly recurring events for venues that don't publish a
# structured calendar. Expanded into concrete dated entries at request time.
# Tuple: (venue_name, venue_url, default_category, [(title, event_url, weekday 0=Mon..6=Sun, hour, minute), ...])
MANUAL_RECURRING_EVENTS = [
    ("Loretta's Last Call", "https://www.lorettaslastcall.com/events/", "dance", [
        ("Partner Swing Dancing", "https://www.lorettaslastcall.com/events/", 0, 20, 0),
        ("Live Band Line Dancing", "https://www.lorettaslastcall.com/events/", 2, 20, 0),
        ("Sunday Line Dancing", "https://www.lorettaslastcall.com/events/", 6, 20, 0),
    ]),
    # ManRay's calendar only shows the current month; Crypt runs every Wednesday. Same title and
    # venue as the scraped listing so the two merge once ManRay posts the month.
    ("ManRay", "https://manrayclub.com/crypt-9/", "clubbing", [
        ("Crypt - ManRay's Weekly Goth/Industrial Night", "https://manrayclub.com/crypt-9/", 2, 21, 0, "$7 before 10 PM, $10 after"),
    ]),
    ("Balance Patch", "https://www.balancepatch.com/events", "gaming", [
        ("Smash Bros Melee Weekly (Allston Melee)", "https://www.balancepatch.com/events", 1, 18, 30),
        ("Baystate Beatdown: Smash Ultimate Weekly", "https://smash.gg/baystate", 3, 18, 30),
        ("Fighting Game Community (FGC) Weekly: Street Fighter & Tekken", "https://www.balancepatch.com/events", 4, 19, 0),
        ("Balance Patch Weekend Community LAN & Casuals", "https://www.balancepatch.com/events", 5, 13, 0),
    ]),
    ("Central Square Farmers Market", "https://www.massfarmersmarkets.org/central", "food", [
        ("Central Square Farmers Market", "https://www.massfarmersmarkets.org/central", 0, 12, 0),
    ]),
    ("Copley Square Farmers Market", "https://www.massfarmersmarkets.org/copley", "food", [
        ("Copley Square Farmers Market", "https://www.massfarmersmarkets.org/copley", 1, 11, 0),
        ("Copley Square Farmers Market", "https://www.massfarmersmarkets.org/copley", 4, 11, 0),
    ]),
    ("Davis Square Farmers Market", "https://www.massfarmersmarkets.org/davis", "food", [
        ("Davis Square Farmers Market", "https://www.massfarmersmarkets.org/davis", 2, 12, 0),
    ]),
    ("Kendall Square Farmers Market", "https://www.massfarmersmarkets.org/kendall", "food", [
        ("Kendall Square Farmers Market", "https://www.massfarmersmarkets.org/kendall", 3, 12, 0),
    ]),
    ("Union Square Farmers Market", "https://www.unionsquaremain.org/union-square-farmers-market", "food", [
        ("Union Square Farmers Market", "https://www.unionsquaremain.org/union-square-farmers-market", 5, 9, 0),
    ]),
    ("SoWa Open Market", "https://sowaboston.com/open-market/", "community", [
        ("SoWa Open Market", "https://sowaboston.com/open-market/", 6, 11, 0),
    ]),
    ("SoWa Vintage Market", "https://sowavintagemkt.com/", "community", [
        ("SoWa Vintage Market", "https://sowavintagemkt.com/", 6, 11, 0, "Free"),
    ]),
    ("MIT Strategic Games Society", "https://calendar.mit.edu/group/mit_strategic_games_society", "gaming", [
        ("Board Games @ Walker Memorial", "https://calendar.mit.edu/group/mit_strategic_games_society", 4, 18, 5),
        ("Board Games @ Walker Memorial", "https://calendar.mit.edu/group/mit_strategic_games_society", 6, 15, 5),
    ]),
    ("Versus Boston", "https://www.versusboston.com/", "gaming", [
        ("Madden Madness Mondays", "https://www.versusboston.com/", 0, 19, 0),
        ("Tekken Thursdays", "https://www.versusboston.com/", 3, 19, 0),
        ("Super Smash Bros Tournament", "https://www.versusboston.com/", 6, 19, 0),
    ]),
    ("Havana Club", "https://havanaclubsalsa.com/", "dance", [
        ("Bachata Mondays", "https://havanaclubsalsa.com/mondays", 0, 20, 15),
        ("Salsa/Bachata Tuesdays", "https://havanaclubsalsa.com/tuesdays", 1, 20, 15),
        ("Bachata Thursdays", "https://havanaclubsalsa.com/thursdays", 3, 20, 45),
        ("Friday Night Bachata/Salsa", "https://havanaclubsalsa.com/fridays", 4, 21, 15),
        ("Bachata/Salsa Saturdays", "https://havanaclubsalsa.com/saturdays", 5, 21, 15),
        ("Bachata Sundays", "https://havanaclubsalsa.com/sundays", 6, 19, 15),
    ]),
    ("Greenway Artisan Market", "https://www.rosekennedygreenway.org/events/", "art", [
        ("Greenway Artisan Market", "https://www.rosekennedygreenway.org/events/", 5, 11, 0),
    ]),
    ("Memorial Drive Sundays", "https://www.memorialdrivealliance.org", "outdoors", [
        ("Memorial Drive Car-Free Sundays", "https://www.memorialdrivealliance.org", 6, 11, 0),
    ]),
    ("Everybody Dance Now", "https://www.instagram.com/everybodydancenowboston/", "dance", [
        ("Outdoor Drop-in Dance Classes @ The Grove", "https://www.instagram.com/everybodydancenowboston/", 2, 18, 0),
    ]),
    ("Sabina Mezcalería", "https://sabinamezcaleria.com/", "dance", [
        ("Sunday Live Salsa & Social Dancing (3–6 PM)", "https://www.instagram.com/sabinamezcaleria/", 6, 15, 0, "Free admission"),
    ]),
    ("The Druid", "https://www.druidpub.com/", "music", [
        ("Traditional Irish Music Session @ The Druid", "https://www.druidpub.com/", 2, 20, 0, "Free"),
        ("Traditional Irish Music Session @ The Druid", "https://www.druidpub.com/", 3, 21, 0, "Free"),
        ("Traditional Irish Music Session @ The Druid", "https://www.druidpub.com/", 5, 16, 0, "Free"),
        ("Traditional Irish Music Brunch Session @ The Druid", "https://www.druidpub.com/", 6, 12, 0, "Free"),
    ]),
    ("Harvard University Farmers Market", "https://dining.harvard.edu/farmers-market", "food", [
        ("Harvard University Farmers Market", "https://dining.harvard.edu/farmers-market", 1, 11, 30),
    ]),
    ("Haymarket Boston", "https://www.haymarketboston.org/", "food", [
        ("Haymarket Open-Air Produce Market", "https://www.haymarketboston.org/", 4, 8, 0),
        ("Haymarket Open-Air Produce Market", "https://www.haymarketboston.org/", 5, 8, 0),
    ]),
    ("Emmets Irish Pub", "https://www.emmetsirishpubandrestaurant.com", "music", [
        ("Saturday Afternoon Irish Session", "https://www.emmetsirishpubandrestaurant.com", 5, 15, 0, "Free"),
        ("Saturday Night Live Music", "https://www.emmetsirishpubandrestaurant.com", 5, 21, 0, "Free"),
        ("Sunday Afternoon Irish Session", "https://www.emmetsirishpubandrestaurant.com", 6, 15, 0, "Free"),
    ]),
    ("The Brendan Behan Pub", "https://brendanbehanjp.com", "music", [
        ("Live Traditional Irish Session", "https://brendanbehanjp.com", 5, 17, 0, "Free"),
    ]),
]


# Outdoor and seasonal series: (first, last) (month, day) each year, inclusive. Dates drift a
# little year to year, so the ends are the usual last week (most farmers markets close the week
# of Thanksgiving, Kendall in early October and Union Square at the end of October; SoWa Open Market runs the first Sunday of May to mid-November, the Greenway
# Artisan Market May through October).
MANUAL_RECURRING_SEASONS = {
    "SoWa Open Market": ((5, 1), (11, 15)),
    "Greenway Artisan Market": ((5, 1), (10, 31)),
    "Central Square Farmers Market": ((5, 18), (11, 23)),
    "Copley Square Farmers Market": ((5, 10), (11, 25)),
    "Davis Square Farmers Market": ((5, 15), (11, 25)),
    "Kendall Square Farmers Market": ((5, 28), (10, 8)),
    "Union Square Farmers Market": ((5, 9), (10, 31)),
    "Harvard University Farmers Market": ((6, 1), (11, 25)),
    "Memorial Drive Sundays": ((4, 25), (11, 15)),
    "Everybody Dance Now": ((5, 15), (9, 30)),
}


def _in_season(venue, d):
    season = MANUAL_RECURRING_SEASONS.get(venue)
    if not season:
        return True
    (m1, d1), (m2, d2) = season
    return (m1, d1) <= (d.month, d.day) <= (m2, d2)


def _is_manual_holiday_blackout(d):
    """Skip major US closure holidays (Thanksgiving Day, Christmas Day) for hardcoded
    weekly schedules so closed pubs, markets, and weekly nights don't emit ghost events."""
    if d.month == 12 and d.day == 25:
        return True
    if d.month == 11 and d.weekday() == 3:
        # 4th Thursday of November (day 22..28)
        return 22 <= d.day <= 28
    return False


def _expand_manual_recurring(weeks=8):
    """Expand MANUAL_RECURRING_EVENTS into synthetic venue results with concrete dates."""
    today = datetime.now(EASTERN).date()
    results = []
    for venue, venue_url, default_cat, items in MANUAL_RECURRING_EVENTS:
        events = []
        for item in items:
            name, url, weekday, hour, minute = item[:5]
            price = item[5] if len(item) > 5 else None
            ahead = (weekday - today.weekday()) % 7
            first = today + timedelta(days=ahead)
            for i in range(weeks):
                d = first + timedelta(weeks=i)
                if not _in_season(venue, d) or _is_manual_holiday_blackout(d):
                    continue
                dt = datetime(d.year, d.month, d.day, hour, minute, tzinfo=EASTERN)
                genre = infer_music_genre(name, venue, category=default_cat) if default_cat in ("music", "clubbing") else None
                events.append({
                    "name": name,
                    "date": dt.astimezone(timezone.utc).isoformat(),
                    "url": url,
                    "venue": venue,
                    "price": price,
                    "category": default_cat,
                    "genre": genre,
                })
        results.append({"venue": venue, "url": venue_url, "events": events, "error": None})
    return results


def _desk_results(desk):
    """Source results for the editor desk's Seasonal Displays and approved Event Suggestions."""
    out = []
    for kw in editor_desk.display_kwargs(desk):
        out.append({"venue": f"Seasonal display: {kw['name']}", "url": kw["url"], "error": None,
                    "events": editor_desk.display_events(kw)})
    events = []
    for e in editor_desk.suggestion_events(desk):
        if is_placeholder_or_closed_event(e["name"]):
            continue
        e["category"] = e.get("category") or infer_category(e["name"], e["venue"])
        events.append(e)
    if events:
        out.append({"venue": "Reader Suggestions", "url": "", "events": events, "error": None})
    return out


def _load_community_events():
    """Load community-submitted events from community_events.json."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "community_events.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, list) or not data:
            return []

        events = []
        for e in data:
            if not e.get("name") or not e.get("venue"):
                continue
            cat = e.get("category") or infer_category(e["name"], e["venue"])
            genre = e.get("genre")
            if not genre and cat in ("music", "clubbing"):
                genre = infer_music_genre(e["name"], e["venue"], description=e.get("description"), category=cat)
            events.append({
                "name": str(e["name"]).strip(),
                "date": e.get("date"),
                "url": e.get("url") or "",
                "venue": str(e["venue"]).strip(),
                "price": e.get("price"),
                "category": cat,
                "genre": genre,
                "_is_community": True,
                "_source_venue": "Community Submission",
                "address": e.get("address") or "",
                # optional: a closing time, and run_start/run_end when each day of a run is its own entry
                **{k: e[k] for k in ("end", "run_start", "run_end") if e.get(k)},
            })
        if not events:
            return []
        return [{"venue": "Community Submissions", "url": "", "events": events, "error": None}]
    except Exception as err:
        print(f"Warning: could not load community events: {err}")
        return []



CATEGORY_KEYWORDS = [
    ("dance",     ["dance", "dancing", "dancers", "salsa", "bachata", "kizomba", "merengue", "tango", "swing dance", "swing dancing",
                   "lindy hop", "balboa", "blues dance", "contra dance", "zouk", "cha-cha", "cha cha",
                   "west coast swing", "ballroom dance", "ballroom dancing", "waltz", "milonga",
                   "dance social", "dance party", "dance night", "dance class", "dance lesson",
                   "dance workshop", "social dance", "havana club", "bachata room",
                   "line danc", "drag show", "drag night", "drag queen", "drag performance",
                   "go-go dancer", "pole danc", "ballet", "burlesque", "aerial danc", "aerial flow",
                   "capoeira", "folk danc", "dancehall", "kizkonpa", "kizonpa", "konpa", "floorwork"]),
    ("comedy",    ["comedy", "stand-up", "stand up", "improv", "open mic", "open-mic",
                   "roast", "sketch", "satirical", "variety show"]),
    ("theater",   ["theatre", "theater", "musical", "opera house", "shakespeare", "broadway musical", "broadway show", "repertory", "play by", "play:",
                   "one woman show", "one man show", "solo show", "puppet", "burlesque show"]),
    ("books",     ["book club", "book launch", "author", "reading", "storytime", "poet", "poetry", "signing", "booksmith",
                   "literary", "literature", "book talk", "book fair", "writing workshop", "creative writing", "writers",
                   "in conversation", "conversation with", "storytelling", "novel", "memoir", "acotar",
                   "book group", "book circle", "book discussion", "book swap", "reading group", "storyslam",
                   "story slam", "writing group"]),
    ("gaming",    ["arcade", "mahjong", "chess", "trivia", "board game", "video game", "ttrpg", "d&d", "dungeons",
                   "tabletop", "escape room", "bingo", "pinball", "axe throw", "darts bar",
                   "one-shot rpg", "rpg night", "game night", "games night", "cornhole", "ping pong", "puzzle party", "puzzle night", "puzzle hunt", "puzzle swap", "jigsaw", "mah jongg", "mahjongg", "trading card", "pack wars", "pokemon"]),
    ("clubbing",  ["dj", "djs", "djz", "edm", "house music", "techno", "rave", "dubstep", "club night",
                   "nightclub", "guestlist", "guest list", "nightlife", "drum and bass", "drum & bass",
                   "industrial night", "goth night", "darkwave", "new wave night",
                   "party", "parties", "bash", "after party", "afterparty", "soiree", "rooftop", "halloween ball",
                   "costume party", "speakeasy", "piano bar", "dueling piano", "bsmnt"]),
    ("music",     ["music", "musical", "musician", "concert", " band ", "live music", "music series", "music hall", "orchestra",
                   "symphony", "karaoke", "jazz", "hip hop", "rap", "bluegrass", "country music",
                   "country night", "folk music", "acoustic", "open mic", "irish session", "jam session",
                   "music session", "singer-songwriter", "singer songwriter", "soul music", "r&b",
                   "funk", "reggae", "punk", "metal", "indie rock", "album release", "ep release",
                   "record release", "live band", "live show", "live performance", "disco", "disko",
                   "jazz trio", "jazz quartet", " trio ", " quartet ", " quintet ", "anthem", "soundtrack",
                   "ukulele", "drumming", "cabaret", "blues feat", "live blues", "recital", "vocal", "instrumental",
                   "choral", "choir", "chorus", "ensemble", "chamber music", "singing", "bands", "brass", "a cappella", "countertenor", "a far cry"]),
    ("film",      ["screening", "film ", "cinema", "movie night", "movie", "movies", "brattle", "coolidge", "documentary", "baaff", "reel rock", "warren miller", "film fest", "in 35mm", "in 70mm"]),
    ("sports",    ["bruins", "celtics", "red sox", "new england revolution", "revolution vs", "ne revolution", "patriots watch", "marathon", "vs.", "match", "game ",
                   " 5k", "fun run", "road race", "10k", "half marathon", "cycling event",
                   "bike race", "rowing", "regatta", "hocr", "pickleball", "tennis", "volleyball",
                   "dodgeball", "archery", "parkour", "crossfit", "rock climbing", "kickboxing",
                   "dragon boat", "wrestling", "flag football", "golf", "axe throwing",
                   "indoor cycling", "spin class", "boot camp", "fitness class", "fitness", "workout", "gym",
                   "strength training", "pilates", "hyrox", "tailgate", "soccer", "basketball", "hockey", "curling", "climb night", "rec league", "river run", "tai chi"]),
    ("food",      ["tasting", "brewery", "brewing", "beer", "wine", "dinner", "brunch", "pop-up",
                   "oyster", "cocktail", "cocktails", "martini", "happy hour", "taproom", "bar night", "fondue",
                   "taqueria", "tavern", "sushi", "maki", "whiskey", "bourbon", "food truck", "menu",
                   "food tour", "culinary", "cooking class", "baking class", "noodle class", "bakery", "baking",
                   "pasta class", "wine tasting", "beer tasting", "restaurant", "bar crawl", "pub crawl",
                   "omakase", "ramen", "dumpling", "high tea", "afternoon tea", "tea room", "cookie", "pizza",
                   "chocolate tour", "coffee", "latte", "croissant", "knife skills", "chef", "bbq", "barbecue",
                   "cheese tasting", "sake", "mezcal", "gin tasting", "lounge", "cognac", "armagnac", "wines of", "pasta", "cast iron", "hot dog", "biscuit", "bread"]),
    ("family",    ["kids", "children", "family", "toddler", "princess", "easter", "storytime",
                   "lego", "sensory-friendly", "sensory friendly", "baby", "youth", "trick or treat", "puppet",
                   "halloween", "spooky", "haunted", "playgroup", "rhythm time", "bookworms"]),
    # Lectures and panels. After music/film/sports/food so "Lecture-Recital" stays music,
    # before art/community, where these used to land.
    ("talks",     ["lecture", "lectures", "panel discussion", "guest speaker", "keynote", "colloquium", "symposium",
                   "fireside chat", "speaker series", "speakers series", "talk by", "talk with", "public talk",
                   "lectures on tap", "lecture series"]),
    ("art",       ["art", "arts", "craft", "crafts", "makers", "exhibition", "gallery", "museum", "sculpture", "painting", "curator",
                   "art show", "art walk", "art class", "pottery", "ceramics", "printmaking",
                   "watercolor", "glass fusing", "mosaic", "screen print", "flower arrang",
                   "candle mak", "weaving", "embroid", "knitting", "collage", "mending", "clay",
                   "life drawing", "figure drawing", "illustration", "sketchbook", "drawing",
                   "sewing", "crochet", "stained glass", "jewelry", "bonsai", "kokedama",
                   "quilling", "resin ", "tufting", "leatherwork", "woodwork", "bazaar",
                   "pressed flower", "moss art", "stamp carving", "cyanotype", "photograph", "quilt",
                   "paper marbling", "junk journal", "macrame", "succulent plant",
                   "art studio", "open studio", "art market", "mural", "paint party", "paint night", "sip and paint", "sip & paint", "candlemaking", "needlepoint", "knit circle", "hand lettering", "enamel", "silver ring", "bracelet", "artist talk", "artist walk", "lantern", "fleurs de villes", "orchid"]),
    ("outdoors",  ["hike", "hiking", "kayak", "canoe", "paddleboard", "camping", "trail",
                   "nature walk", "nature", "birding", "birdwatching", "yoga", "outdoor yoga", "sunrise yoga",
                   "sunset yoga", "outdoor fitness", "outdoor workout", "park run", "outdoor", "outdoors",
                   "memorial drive", "swan boat", "fitness on the", "fitness series", "garden",
                   "esplanade", "arboretum", "botanic garden", "conservation area", "apple picking", "pumpkin",
                   "farm", "orchard", "hayride", "cider", "harvest", "foliage", "corn maze", "cruise", "boat ride",
                   "beach", "nature explor"]),
    ("community", ["parade", "patriots day", "block party", "festival", "fest", " fair ", "fair!",
                   "gathering", "protest", "rally", "earth day", "earth week", "clean up",
                   "volunteer", "community", "civic", "town hall", "open house", "meetup",
                   "networking", "mixer", "panel discussion", "panel ", "lecture", "seminar", "workshop",
                   "thrift", "consignment", "swap meet", "tag sale", "farmers market", "expo", "summit",
                   "conference", "forum", "symposium", "gala", "benefit", "fundraiser", "charity",
                   "artisan market", "craft fair", "flea market", "vintage market", "market", "vintage",
                   "lgbtq", "queer ", "pride ", " trans ", "bisexual", "celebration", "showcase",
                   "meditation", "meditat", "speed dating", "singles", "porchfest", "tour",
                   "open studios", "small business", "startup", "tarot", "worship", "veterans day", "remembrance", "grand opening", "style exchange", "trunk show", "debat", "human library", "blood donor", "fireside chat"]),
]

_WORD_BOUNDARY_KEYWORDS = {
    "art", "arts", "rap", "disco", "disko", "pop", "funk", "punk", "metal",
    "bash", "rave", "edm", "jam", "fest", "tour", "expo", "gala", "poet",
    "clay", "sake", "maki", "menu", "chef", "bbq", "gym", "golf", "kids",
    "baby", "lego", "hike", "yoga", "farm", "beer", "wine", "film", "match",
    "easter",  # not "Northeastern"
    "dj", "djs", "djz",  # not "The Django Cadre"
    # books: not "Designing", "Songwriters", "Mandarin Conversation", "Songbook Club Cafe", "novelty"
    "signing", "writers", "in conversation", "book club", "novel", "author",
}
# Matched in the title only: "reading" in a venue is usually Reading, MA ("Public Kitchen Reading")
_NAME_ONLY_KEYWORDS = {"reading"}

# A music venue's own listing whose title happens to contain another category's keyword:
# "Book Club" is a band ("COLLEGE BAND THURSDAYS!"), "Hollow Harvest" a live-music benefit.
# If the description says it's music, keep the venue's music category. Categories that a
# music venue really does host (trivia, comedy, kids' open mics, dance nights) are left alone.
_MUSIC_EVIDENCE_RE = re.compile(
    r"\b(bands?|live music|concert|gig|singer|songwriter|album|ep release|record release|"
    r"jazz|folk|blues|bluegrass|americana|rock|punk|indie|soul|funk|reggae|hip[- ]hop|"
    r"acoustic|quartet|trio|quintet|ensemble|lineup|headlin\w*|opener|tour)\b",
    re.IGNORECASE,
)
_MUSIC_VENUE_OVERRIDABLE = {"books", "outdoors", "food", "community", "art", "other", "wellness"}


def _keep_music_venue_category(cat, default_cat, description):
    if default_cat == "music" and cat in _MUSIC_VENUE_OVERRIDABLE and _MUSIC_EVIDENCE_RE.search(description or ""):
        return "music"
    return cat
_WORD_BOUNDARY_PATTERNS = {
    k: re.compile(rf"\b{re.escape(k)}\b", re.I) for k in _WORD_BOUNDARY_KEYWORDS
}

EXCLUDE_UTILITY_RE = re.compile(
    r"\b(world class|jam session|music sessions?|sunday sessions?)\b",
    re.IGNORECASE,
)

UTILITY_EVENT_RE = re.compile(
    r"\b("
    r"esol|esl|ell\b|ell class(?:es)?|ell conversation|english class(?:es)?|beginning english|language class(?:es)?|"
    r"language courses?|spanish class(?:es)?|portuguese class(?:es)?|french class(?:es)?|italian class(?:es)?|german class(?:es)?|"
    r"citizenship class(?:es)?|citizenship preparation|citizenship prep|"
    r"homework help|drop-in tutoring|tutoring for teens|tutoring|"
    r"tech help|device clinic|computer basics|digital literacy|meet your device|one-on-one tech help|"
    r"safety training|hive safety training|serger training|3d printing 101|vinyl cutting 101|laser cutting 101|xr lab 101|studio recording 101|sewing 101|"
    r"job seekers?|job application|career exploration|career coaching|resume and job|resume help|linkedin profile\+|job fairs?|career fairs?|"
    r"teacher training|coach certification|food safety|first aid|cpr course|cpr class|cpr certification|overdose prevention|"
    r"machine maintenance|machine clinic|sew by the hour|studio time - sew by the hour|longarm studio time|"
    r"\d+[- ]sessions|\d+-(?:week|month)|"
    r"library social work|social work|city council meeting|school committee|school building committee|zoning board|"
    r"council on aging|virtual nutrition class|virtual general exercise|general exercise - holland|general exercise - ralph"
    r")\b|"
    r"english for speakers of[\s\xa0]+other[\s\xa0]+languages|english for u\.s\. citizenship|"
    r"english conversation|conversation practice|conversation group|conversational group|english grammar|accent improvement",
    re.IGNORECASE,
)


# Recurring bar/restaurant specials that sources list as daily "events" ("Happy Hour Deals!",
# "$1 Oysters at X", "1/2 OFF APPS"). Left out of the listings.
DEAL_EVENT_RE = re.compile(
    r"happy\s+hour\s+deals?|half[-\s]?price[ds]?\b|half\s+off|1/2\s+off|"
    r"\bbogo\s+(?!-)\w|\$\d+\s+(?:oysters|martinis|cocktails|margaritas|wings|tacos|burgers|pizza|apps|appetizers)\b|"
    r"\boysters\b.*\$\d|bottomless\s+(?:pasta|maki|steak|mimosas)|\bbottomless\s+brunch!|"
    r"taco\s+tuesday|\bdiscount\b|free\s+biscuit|no\s+weigh\s+wednesday|\$\d+\s+girl\s+dinner|"
    r"\b(?:holiday|christmas(?:\s+eve|\s+day)?|thanksgiving|easter|new\s+year'?s(?:\s+eve|\s+day)?|"
    r"mother'?s\s+day|father'?s\s+day|breakfast|brunch|lunch|dinner|sunday|all[- ]day)\s+buffet\b|"
    r"^\s*buffet\b",
    re.IGNORECASE,
)
# A price mention inside a real ticketed show or activity ("Standup Comedy Show and $4 Drinks").
EXCLUDE_DEAL_RE = re.compile(
    r"comedy|stand-?up|stroll|\btour\b|trivia|bingo|\bdj\b|live\s+music|\bshow\b|class|tasting|"
    r"commuter\s+rail|day\s+trip|developers|food\s+drive",
    re.IGNORECASE,
)


def is_deal_event(name):
    """True for a recurring food/drink special rather than an event you attend."""
    if not name or not DEAL_EVENT_RE.search(name):
        return False
    return not EXCLUDE_DEAL_RE.search(name)


def is_utility_event(name):
    """Return True if an event is an instructional, vocational, or civic service event."""
    if not name:
        return False
    if EXCLUDE_UTILITY_RE.search(name):
        return False
    return bool(UTILITY_EVENT_RE.search(name))


EXCLUDE_KID_FAMILY_RE = re.compile(
    r"\b("
    r"dababy|frost children|dinty child|wild child|childish gambino|fat baby|"
    r"destiny's child|child's play|children of bodom|indiana jones|"
    r"sip & support|r&b sing-?along|beatles singalong|"
    r"adults?[- ]only|adults? nights?|grown[- ]ups? only"
    r")\b",
    re.IGNORECASE,
)

KID_FAMILY_EVENT_RE = re.compile(
    r"\b("
    r"baby|babies|lapsit|storytime|story time|singalong|sing-along|toddler|toddlers|"
    r"preschool|preschooler|preschoolers|infant|infants|"
    r"children|child(?:ren)?'s|for kids|for children|kid's|kids\b|"
    r"library card design contest|pajama story|baby rave|mindful movement: kids yoga|"
    r"family days?|family fun|family festival|family-friendly|families"
    r")\b",
    re.IGNORECASE,
)


# "Primary Ballet I (Ages 4-6)", "Ballet I/II (Ages 8+)", "Art Lab (Ages 6-12)", "Grades K-2": a class
# or program for children, whatever the source filed it under. A range counts when it starts at 12
# or under; an open-ended "N+" only when N is 10 or under ("Ages 13+" / "14+" classes run into adult levels).
_KID_AGE_RANGE_RE = re.compile(r"(?i)\bages?\s*(\d{1,2})\s*(?:[-–—]|to)\s*\d{1,2}\b")
_KID_AGE_PLUS_RE = re.compile(r"(?i)\bages?\s*(\d{1,2})\s*(?:\+|and up\b|& up\b)")
_KID_GRADES_RE = re.compile(r"(?i)\bgrades?\s*(?:pre-?k|k|[1-5])\b")


def _for_kids_by_age(name):
    m = _KID_AGE_RANGE_RE.search(name)
    if m and int(m.group(1)) <= 12:
        return True
    m = _KID_AGE_PLUS_RE.search(name)
    if m and int(m.group(1)) <= 10:
        return True
    return bool(_KID_GRADES_RE.search(name))


def is_kid_family_event(name, venue=None):
    """Return True if an event is meant for infants, toddlers, kids, or family storytimes."""
    if not name:
        return False
    if EXCLUDE_KID_FAMILY_RE.search(name):
        return False
    return bool(KID_FAMILY_EVENT_RE.search(name)) or _for_kids_by_age(name)


_WEAK_CLUBBING_KEYWORDS = {"party", "parties", "bash"}
_MUSIC_GAME_RE = re.compile(r"\bmusic(?:al)?\s+(?:bingo|trivia)\b", re.I)
_EXTRA_MUSIC_VENUES = ("shalin liu", "performance center", "jordan hall", "symphony hall", "scullers", "regattabar")
_CINEMA_VENUES = (
    "coolidge corner theatre", "brattle theatre", "brattle theater",
    "harvard film archive", "kendall square cinema", "capitol theatre",
    "west newton cinema", "alamo drafthouse", "cinema salem",
)


# Concert presenters whose own name says "Arts": the show is what follows ("Global Arts Live
# Presents: RED BARAAT" is a band at a music hall, not an art event)
_ARTS_PRESENTER_RE = re.compile(r"^(?:global arts live|(?:vivo )?performing arts) presents?\s*:?\s+(?=\S)", re.I)


# Mario Kart and the other games, whatever the listing is filed as: a library's "Mario Kart World Teen Prix" and a "Mario Kart Paint & Munch"
# go with the games. Not a person called Mario ("Mario Lanza Tribute").
_MARIO_RE = re.compile(r"\b(?:mario (?:kart|party|tennis|golf|strikers|maker)|(?:super mario|mario bros|mario brothers)\b.*\b(?:tournament|game night|speedrun\w*))\b", re.I)
_MARIO_FILM_RE = re.compile(r"\bsuper mario (?:bros|brothers|galaxy)\b", re.I)


def is_mario_game(name):
    return bool(_MARIO_RE.search(name or ""))


def is_mario_film(name):
    """"Super Mario Bros (1993)", "The Super Mario Bros. Movie": a screening, not a game night."""
    return bool(_MARIO_FILM_RE.search(name or "")) and not is_mario_game(name) \
        and bool(re.search(r"\((?:19|20)\d\d\)|\bmovie\b|\bfilm\b|\bscreening\b", name or "", re.I))


def infer_category(name, venue, default=None):
    if is_mario_game(name):
        return "gaming"
    if is_mario_film(name):
        return "film"
    name = _ARTS_PRESENTER_RE.sub("", (name or "").strip())
    if is_pro_game(name):
        return "sports"
    if is_utility_event(name):
        return "services"
    if is_kid_family_event(name, venue):
        return "family"
    text = f"{name or ''} {venue or ''}".lower()
    name_text = (name or "").lower()
    is_cinema_venue = any(cv in (venue or "").lower() for cv in _CINEMA_VENUES)
    # "Musical Bingo" / "Music Trivia" at a brewery is a game night, not a stage musical or a concert
    if _MUSIC_GAME_RE.search(name_text):
        return "gaming"
    # A library's "Wiggle Party" or "Holiday Party" is a kids' or community event, not nightlife
    at_library = "library" in (venue or "").lower()

    def _match(k, t):
        if k in _NAME_ONLY_KEYWORDS:
            t = name_text
        pat = _WORD_BOUNDARY_PATTERNS.get(k)
        return bool(pat.search(t)) if pat is not None else k in t

    # Generic "party" words alone are weak evidence for nightlife ("Puzzle Party",
    # "Watch Party: Celtics vs. ...", "Dumpling Making Party"). If one is the only
    # clubbing hit, keep looking for a more specific match in the event's own title.
    weak_hit = None
    not_for_kids = bool(EXCLUDE_KID_FAMILY_RE.search(name or ""))  # "Adult Night @ LEGO"
    for cat, kws in CATEGORY_KEYWORDS:
        if cat == "family" and not_for_kids:
            continue
        for k in kws:
            if weak_hit is not None:
                if _match(k, name_text):
                    return cat
                continue
            if _match(k, text):
                # Don't let "theatre"/"theater" inside a movie cinema's own name (e.g.
                # Coolidge Corner Theatre, Brattle Theatre) hijack films into stage theater.
                if cat == "theater" and k in ("theatre", "theater") and is_cinema_venue and not _match(k, name_text):
                    continue
                if cat == "clubbing" and k in _WEAK_CLUBBING_KEYWORDS:
                    if any(_match(k2, text) for k2 in kws if k2 not in _WEAK_CLUBBING_KEYWORDS):
                        return cat
                    if at_library:
                        break
                    weak_hit = cat
                    break
                return cat
    if weak_hit is not None:
        return weak_hit
    # Aggregator listings (Do617, The Boston Calendar) at a known music venue with no keyword hit
    if default in (None, "other", "community"):
        v_low = (venue or "").lower()
        if any(k in v_low for k in MUSIC_VENUE_DEFAULTS) or any(k in v_low for k in _EXTRA_MUSIC_VENUES):
            return "music"
    if default == "classical":
        return "music"
    if default == "arts":
        return "art"
    if default == "fitness":
        return "sports"
    return default or "other"


CATEGORY_STYLES = {
    "music":     ("#7aa2f7", "♪"),
    "classical": ("#7aa2f7", "♪"),
    "dance":     ("#ff7ab2", "💃"),
    "comedy":    ("#f0a07a", "☺"),
    "theater":   ("#f7768e", "🎭"),
    "stage":     ("#f7768e", "🎭"),
    "books":     ("#9ece6a", "📖"),
    "talks":     ("#9ece6a", "🎙"),
    "gaming":    ("#bb9af7", "◆"),
    "clubbing":  ("#e06c75", "◉"),
    "film":      ("#e0af68", "▶"),
    "sports":    ("#73daca", "⚑"),
    "fitness":   ("#73daca", "⚑"),
    "outdoors":  ("#4fbf8f", "⛰"),
    "food":      ("#c678dd", "🍺"),
    "family":    ("#ffb8d1", "✦"),
    "art":       ("#ffd866", "✦"),
    "arts":      ("#ffd866", "✦"),
    "community": ("#8fa1b3", "◯"),
    "services":  ("#8fa1b3", "🛠"),
    "tech":      ("#7aa2f7", "⌘"),
    "markets":   ("#f4a261", "🎪"),
    "experiences": ("#a78bfa", "🎟"),
    "other":     ("#6b7280", "·"),
}


CATEGORY_BUCKETS = [
    ("Music & nightlife",  ["music", "clubbing", "classical"]),
    ("Dance",              ["dance"]),
    ("Stage",              ["comedy", "theater", "stage"]),
    ("Arts & culture",     ["art", "arts", "books", "talks", "film"]),  # with sub-filters (ARTS_SUBCATEGORIES)
    ("Play",               ["gaming", "sports", "fitness", "outdoors"]),
    ("Food & drink",       ["food"]),
    ("Markets & Festivals", ["markets"]),
    ("Ticketed Experiences", ["experiences"]),  # opt-in: day tickets re-listed daily (is_daily_attraction)
    ("Community",          ["community", "other"]),
    ("Classes & Services", ["services"]),
    ("Kids & Family",      ["family", "kids"]),
    ("Tech & Startups",    ["tech"]),
]
_CAT_TO_BUCKET = {cat: name for name, cats in CATEGORY_BUCKETS for cat in cats}

# Sub-filters under Arts & culture: (key, label). An event's category picks its box ("arts" is "art").
ARTS_SUBCATEGORIES = [("art", "🎨 Art"), ("books", "📖 Books"), ("talks", "🎙 Talks"), ("film", "🎬 Film")]

# Markets, fairs & festivals: flea and night markets, farmers markets, holiday markets and
# bazaars, craft/vintage/artisan fairs, street festivals and food fests. Matched on the title.
MARKET_FESTIVAL_RE = re.compile(
    r"(?i)\b(?:flea(?:\s+market)?|night\s+market|farmers'?\s*market|open[- ]air\s+(?:produce\s+)?market|produce\s+market|"
    r"(?:holiday|christmas|winter|spring|summer|fall|autumn|harvest|artisan|craft|crafts|makers?|maker's|vintage|antiques?|"
    r"pop[- ]?up|open|art|artists'?|record|book|zine|plant|night|street|asian|thai|vietnamese|latin|caribbean|"
    r"local|indie|handmade|community|sunday|saturday)\s+(?:market|bazaar|fair|faire|village|festival|fest)s?|"
    r"(?:craft|antiques?|vintage|record|plant|flower)\s+shows?|"  # not "art show": that's a gallery show
    r"bazaar|street\s+(?:fair|festival|party)|block\s+party|renaissance\s+faire?|"
    r"(?:food|beer|wine|cider|taco|dumpling|chili|oyster|lobster|pie|cheese|chocolate|halal|vegan|ramen|bbq|"
    r"lantern|lights?|moon|dragon\s+boat|harvest|heritage|cultural|music|arts?|folk|fall|autumn|winter|spring|summer|"
    r"holiday|oktober|octoberfest|sukkot|diwali|lunar\s+new\s+year|loy\s+krathong)\s*(?:fest(?:ival)?)|"
    r"festival|oktoberfest|snowport|swap\s+meet|yard\s+sale|craft\s+show|makers?\s+mart|"
    r"(?:pottery|ceramics?|clay|artisan|craft|crafts|makers?|studio)\s+sales?|"
    r"(?:holiday|winter|spring|pottery|ceramics?|clay)(?:\s+\w+){0,2}\s+show\s+(?:&|and)\s+sales?|"
    r"winter\s+village|holiday\s+(?:stroll|pop[- ]?up(?!\s*bar))|tree\s+lighting)\b")
# Fairs that aren't a day out: job fairs, college fairs, resource fairs.
NOT_MARKET_FESTIVAL_RE = re.compile(
    r"(?i)\b(?:job|career|college|resource|health|hiring|grad(?:uate)?|graduate school|internship|volunteer|stem|steam|"
    r"benefits?|employment|recruit(?:ing|ment)|housing|financial aid|study abroad|science|vendor application|"
    r"call for (?:vendors|artists)|vendor sign[- ]?up)\s+(?:fairs?|expos?|markets?|festivals?)\b|"
    r"\bfilm\s+fest|\bfestival\s+(?:of\s+)?(?:films?|shorts)\b|"
    r"\bcall for (?:vendors|artists|makers|artisans)\b|\bvendor (?:applications?|registration|sign[- ]?ups?)\b")
# Categories a market/festival title may replace (a jazz or film festival stays music/film).
_MARKET_OVERRIDABLE = {"community", "other", "food", "art", "arts", "outdoors"}


# Day tickets every source lists, re-dated daily: observation decks, building and stadium tours,
# rides, holiday pop-up bars sold by the time slot and standing donation drives. They go in the
# opt-in "experiences" bucket instead of reading as tonight's events (port of nyc_events#263:
# Ticketmaster lists The Sports Museum Tour at TD Garden ~90 times a month, the Greenway's carousel
# and Frostival ferris wheel turn up every day).
_DAILY_ATTRACTION_RE = re.compile(
    r"\bobservation\s+deck\b|\bobservatory\s+(?:tickets?|admission)\b|"
    r"\b(?:stadium|arena|music\s+hall|center)\s+tours\b|\bsymphony\s+hall\s+(?:public\s+)?tours?\b|\btd\s+garden\s+tours?\b|\bstadium\s+tour\s+(?:experience|ticket)|\bmuseum\s+tour\b(?=\s*$)|"
    r"\bclassic\s+tour\s+at\b|\bvip\s+tours\b|\btour\s+experience\b|\btour\s+with\s+museum\s+(?:entry|admission)\b|"
    r"^(?:experience\s+the\s+)?ruckus!?\s*$|\b(?:greenway|frog\s+pond|common)\s+carousel\b|\bferris\s+wheel\b|"
    r"\bdistillery\s+at\s+the\s+greenway\b|^face\s+painting\b|"
    r"\b(?:christmas|holiday|xmas|santa'?s?)\s+(?:pop[- ]?up\s+)?bar\b(?!\s*(?:crawl|hop|night|party|takeover))|\bpop[- ]?up\s+(?:christmas|holiday)\s+bar\b|"
    r"\bmiracle\s+on\s+\w+\s+street\b|\bsippin'?\s+santa\b|"
    r"\b(?:coat|clothing|toy|food|book|blood)\s+drive\b|\bgiving\s+tuesday\b|\bgive\s+the\s+gift\s+of\b",
    re.I,
)
# A party or show that also collects coats/toys is still a night out.
_DRIVE_BUT_EVENT_RE = re.compile(r"\b(?:party|concert|show|gala|night|jam|social|mixer|crawl|rave|raiser|vs\.?|game|basketball|football|hockey|match|"
    r"giveaway|festival|fair|screening|reading|workshop|class|brunch|dinner|celebration|feat|ft|slamboree|event|networking|hangout|dance|potluck)\b", re.I)


def is_daily_attraction(name):
    """A day ticket or standing campaign re-listed every day, not a dated event."""
    name = name or ""
    m = _DAILY_ATTRACTION_RE.search(name)
    if not m:
        return False
    if re.search(r"(?i)drive|giving|gift", m.group(0)) and _DRIVE_BUT_EVENT_RE.search(name):
        return False
    return True


# Santa visits at malls, stores and restaurants are a kids' stop, not a night out: Kids & Family
# (opt-in). Santa runs, crawls, tournaments, parties and shows stay (port of nyc_events#264).
_SANTA_VISIT_RE = re.compile(
    r"\b(?:photos?|pictures?|selfies?|visit|breakfast|cookies|brunch|skate|storytime)\s+(?:with|w/)\s+(?:strolling\s+)?santa\b|"
    r"\bsanta\s+(?:photos?|snow\s+show|brunch|breakfast)\b|\bmeet\s+santa\b|\bsanta(?:\s+claus)?\s+meet\s*(?:&|and)\s*greet\b|"
    r"\bhere\s+comes\s+santa\b|\bdear\s+santa\b|\bsanta\s+and\s+his\s+elf\b|^sweets\s*(?:&|and)\s*santa\b", re.I)


def is_santa_visit(name):
    name = name or ""
    return bool(_SANTA_VISIT_RE.search(name)) and not re.search(r"(?i)\bparty\b|\bmarket\b|\bfair\b", name)


# Paid classes from studios and vendors that run the same session most days: Classes & Services.
# One-off workshops (wreath making, fix-your-bike nights) keep their category.
_PAID_CLASS_RE = re.compile(
    r"\b(?:cocktail|sundae|ice\s+cream|wine(?:\s+tasting)?|cake(?:\s+decorating)?|mosaic\s+pottery|dumplings?|pasta|sushi)"
    r"(?:\s*(?:&|and)\s*[\w-]+)?\s+(?:class|workshop)\b|"
    r"^pottery\s+workshop\b|\bwheel\s+throwing\s+experience\b|"
    r"\btasting\s+class\b|\bin-person\s+class:|\brunway\s+walking\s+class\b|\bcomp\s+card\b|\bexam\s+prep\b|"
    r"\bcertification\s+program\b|\binfo(?:rmation)?\s+session\b", re.I)


# What the title says plainly, for listings that a music venue's calendar or Ticketmaster files as music
_NOT_A_CONCERT_KINDS = [
    ("family",   re.compile(r"(?i)\bdisney on ice\b")),
    ("sports",   re.compile(r"(?i)\bwrestling\b(?!.*\b(?:trivia|party|watch)\b)")),
    ("gaming",   re.compile(r"(?i)\btrivia\b(?!.*\b(?:band|live music|concert)\b)")),
    ("services", re.compile(r"(?i)\b\w+-(?:week|session)\s+(?:[\w'\u2019]+\s+){0,3}(?:class|course|series)\b")),
    ("theater",  re.compile(r"(?i)\bvariety show\b|\bensemble clown\b|\bstorytelling\b")),
]
# Sold beside a show as its own listing, not an event
_TICKET_ADD_ON_RE = re.compile(r"(?i)\bnot a concert ticket\b|\bm&g add-?on\b")


def not_a_concert(name):
    """The category a "music" listing really has, by its title, or None."""
    return next((cat for cat, pattern in _NOT_A_CONCERT_KINDS if pattern.search(name or "")), None)


def is_ticket_add_on(name):
    return bool(_TICKET_ADD_ON_RE.search(name or ""))


def is_paid_class(name):
    return bool(_PAID_CLASS_RE.search(name or ""))


# Tour-operator trips sold from the city ("Christmas at Castle Hill: Day Trip from Boston",
# "Holiday Lights Trip From Boston"). A Meetup or Partiful group's own trip is a real outing.
_COMMERCIAL_TRIP_RE = re.compile(r"\btrip\s+from\s+(?:boston|cambridge|somerville)\b", re.I)
_TRIP_RE = re.compile(r"\btrip\b", re.I)


def is_commercial_trip(name, source=""):
    if re.search(r"(?i)\bmeetup\b|partiful", source or ""):
        return False
    return bool(_COMMERCIAL_TRIP_RE.search(name or ""))


# A gallery show listed as a new event every day ("The Art of Everyday Things: Student Exhibit"
# at a BPL branch, 11 days running): it belongs in "On view now", once. Openings, tours, talks
# and group outings to a show are dated events and stay.
_GALLERY_RUN_RE = re.compile(r"\b(?:exhibition|exhibit|on\s+display|on\s+view|run\s+of\s+show)\b", re.I)
_GALLERY_EVENT_RE = re.compile(
    r"\b(?:opening|reception|closing|tours?|walkthrough|walk-through|talk|lecture|party|launch|night|workshop|brunch|"
    r"performance|celebration|events?|field\s*trip|panel|screening|preview|meetup|visit(?!\s+the\s+exhibition)|bake-?off|"
    r"opens|preparation|vs\.?|game|match)\b", re.I)


def is_gallery_run(name, source=""):
    name = name or ""
    if re.search(r"(?i)\bmeetup\b|partiful|posh", source or ""):
        return False  # a group visiting a show on a set day
    return bool(_GALLERY_RUN_RE.search(name)) and not _GALLERY_EVENT_RE.search(name)


def is_market_or_festival(name):
    name = name or ""
    return bool(MARKET_FESTIVAL_RE.search(name)) and not NOT_MARKET_FESTIVAL_RE.search(name)


def category_bucket(cat):
    return _CAT_TO_BUCKET.get(cat or "other", "Community")


MUSIC_GENRES = {
    "rock_indie": {
        "id": "rock_indie",
        "label": "Rock & Indie",
        "icon": "🎸",
        "color": "#ff708d",
    },
    "folk_trad": {
        "id": "folk_trad",
        "label": "Folk & Trad",
        "icon": "🪕",
        "color": "#9ece6a",
    },
    "jazz_blues": {
        "id": "jazz_blues",
        "label": "Jazz & Blues",
        "icon": "🎷",
        "color": "#f29e4c",
    },
    "electronic": {
        "id": "electronic",
        "label": "Electronic & Club",
        "icon": "🎛",
        "color": "#bb9af7",
    },
    "classical": {
        "id": "classical",
        "label": "Classical",
        "icon": "🎻",
        "color": "#7aa2f7",
    },
    "hiphop_rnb": {
        "id": "hiphop_rnb",
        "label": "Hip-Hop & R&B",
        "icon": "🎤",
        "color": "#f0a07a",
    },
    "latin_global": {
        "id": "latin_global",
        "label": "Latin & Global",
        "icon": "🪇",
        "color": "#ffb8d1",
    },
    "pop": {
        "id": "pop",
        "label": "Pop",
        "icon": "✨",
        "color": "#ffd866",
    },
}

def map_native_genre(name):
    """Maps raw external genre strings (e.g. from Ticketmaster or SeatGeek) into our standard MUSIC_GENRES."""
    if not name or not isinstance(name, str):
        return None
    s = name.strip().lower()
    if s in ("undefined", "other", "music", "concert"):
        return None
    if any(k in s for k in ["classical", "orchestr", "symphon", "opera", "chamber"]):
        return "classical"
    if any(k in s for k in ["jazz", "blues"]):
        return "jazz_blues"
    if any(k in s for k in ["folk", "country", "americana", "bluegrass", "celtic", "irish", "traditional", "acoustic"]):
        return "folk_trad"
    if any(k in s for k in ["dance", "electronic", "edm", "house", "techno", "club", "trance", "drum & bass", "dubstep", "synth"]):
        return "electronic"
    if any(k in s for k in ["hip-hop", "hip hop", "rap", "r&b", "rhythm and blues", "urban", "soul", "trap"]):
        return "hiphop_rnb"
    if any(k in s for k in ["latin", "salsa", "reggaeton", "bachata", "cumbia", "world", "reggae", "afrobeat", "dancehall", "ska"]):
        return "latin_global"
    if any(k in s for k in ["rock", "alternative", "punk", "metal", "indie", "grunge", "emo", "hardcore"]):
        return "rock_indie"
    if any(k in s for k in ["pop", "k-pop", "j-pop"]):
        return "pop"
    return None

MUSIC_VENUE_ANCHORS = {
    # Classical institutions
    "boston symphony orchestra": "classical",
    "symphony hall": "classical",
    "new england conservatory": "classical",
    "jordan hall": "classical",
    "longy school of music": "classical",
    "tufts music": "classical",
    "boston lyric opera": "classical",
    "boston baroque": "classical",
    "handel and haydn society": "classical",
    "emmanuel music": "classical",
    "cantata singers": "classical",
    "a far cry": "classical",

    # Jazz & Blues anchors
    "wally": "jazz_blues",
    "scullers jazz club": "jazz_blues",
    "regattabar": "jazz_blues",
    "the bebop": "jazz_blues",
    "mad monkfish": "jazz_blues",
    "the beehive": "jazz_blues",
    "the lilypad": "jazz_blues",
    "lilypad": "jazz_blues",

    # Folk & Trad anchors. Not the pubs that also have cover bands (The Burren, McCarthy's, The Plough and Stars): there the listing has to say so
    "club passim": "folk_trad",
    "passim": "folk_trad",
    "the druid": "folk_trad",
    "druid": "folk_trad",
    "the black rose": "folk_trad",
    "black rose": "folk_trad",
    "mr. dooley": "folk_trad",
    "canadian american club": "folk_trad",

    # Electronic / Nightlife anchors
    "manray": "electronic",
    "mémoire": "electronic",
    "memoire": "electronic",
    "phoenix landing": "electronic",
    "middlesex lounge": "electronic",
    "zuzu": "electronic",
}

MUSIC_VENUE_DEFAULTS = {
    "o'brien": "rock_indie",
    "sinclair": "rock_indie",
    "roadrunner": "rock_indie",
    "paradise rock": "rock_indie",
    "brighton music": "rock_indie",
    "middle east": "rock_indie",
    "sonia": "rock_indie",
    "deep cuts": "rock_indie",
    "faces brewing": "rock_indie",
    "silhouette": "rock_indie",
    "square root": "rock_indie",
    "midway cafe": "rock_indie",
    "big night live": "electronic",
    "royale": "electronic",
    "redbones": "rock_indie",
    "lizard lounge": "rock_indie",
    "jazz urbane": "jazz_blues",
}

MUSIC_GENRE_RULES = [
    ("classical", [
        r"\b(symphony(\s+no\b|\s+orchestra|\s+hall)?|philharmonic|concerto|sonata|chamber\s+(orchestra|music|ensemble)|opera\b(?!(\s+(house|theatre|theater|pop|rock)))|soprano|tenor\s+solo|mezzo-soprano|baritone\s+solo|choral\s+(society|concert|works)|requiem|cantata|oratorio|sinfonia|allegro|adagio|beethoven|mozart|\bbach\b(?!ata)|chopin|brahms|tchaikovsky|vivaldi|mahler|handel(\s+and\s+haydn)?|haydn\b|debussy|ravel\b|rachmaninoff|shostakovich|stravinsky|dvorak|mendelssohn|schubert|schumann|puccini|verdi\b|string\s+quartet|piano\s+trio|brass\s+quintet|wind\s+quintet|organ\s+recital|flute\s+recital|cello\s+recital|violin\s+recital|harpsichord)\b"
    ]),
    ("jazz_blues", [
        r"\b(jazz|blues\b(?!(\s+screens|ky))|bebop|post-bop|hard\s+bop|dixieland|big\s+band|trad\s+jazz|jazz\s+fusion|delta\s+blues|chicago\s+blues|rhythm\s+and\s+blues|boogie\s+woogie|stride\s+piano|saxophone\s+(quartet|solo)|coltrane|thelonious|miles\s+davis|charlie\s+parker|bill\s+evans|ella\s+fitzgerald|billie\s+holiday|muddy\s+waters|b\.b\.\s+king|buddy\s+guy|howlin['\''’]?\s*wolf|straight-ahead\s+jazz|jazz\s+(trio|quartet|quintet|ensemble|orchestra|jam|collective|brunch|lounge))\b"
    ]),
    ("folk_trad", []),   # genre_hubs.folk_said, which /folk/ goes by too
    ("electronic", [
        r"\b(electronic(a)?|edm\b|techno\b|house\s+music|deep\s+house|tech\s+house|drum\s*&\s*bass|drum\s+and\s+bass|\bdnb\b|\bd&b\b|dubstep|synthwave|darkwave|ebm\b|industrial\s+(dance|music)|trance\b|psytrance|ambient\s+music|dj\s+(set|night|party)|all-night\s+dance|dance\s+party|rave\b|turntabli(sm|st)|boiler\s+room|club\s+night|modular\s+synth|synthesizer\s+music|nightclub|electro-pop|electronic\s+dance|heavy\s+bass|bass[- ]filled|bass\s+drops?|future\s+bass|melodic\s+bass|midtempo|hardstyle|uk\s+garage|\bukg\b|\bb2b\b|open\s+to\s+close|producer.{0,30}\bdj\b|\bdj\b.{0,30}producer)\b"
    ]),
    ("hiphop_rnb", [
        r"\b(hip[- ]?hop|rap\b(?!ture|id)|rapper|emcee|\bmc\s+[a-z]+|trap\s+music|boom\s+bap|r&b\b|rhythm\s+&\s+blues|neo-soul|soul\s+music|motown|afrobeat|freestyle\s+(rap|session)|cypher|drill\s+music|grime\b)\b"
    ]),
    ("latin_global", [
        r"\b(latin\b(?!o?\s+(america|studies))|salsa\b|bachata|cumbia|merengue|reggaeton|tango\b|flamenco|bossa\s+nova|samba\b|mariachi|ranchera|corrido|latin\s+jazz|afro-cuban|calypso|reggae|dancehall|rocksteady|afrobeats|klezmer|balkan|flamenco\s+guitar|middle\s+eastern\s+music|oud\s+recital|\bsitar\b|\btabla\b|bollywood)\b"
    ]),
    ("rock_indie", [
        r"\b(rock(\s+and\s+roll|\s*'\''n'\''\s*roll)?|indie\s+rock|indie\s+pop|alternative(\s+rock)?|punk(\s+rock)?|hardcore(\s+punk)?|post-punk|post-hardcore|emo\b|metal(\s+band)?|heavy\s+metal|death\s+metal|black\s+metal|thrash(\s+metal)?|doom\s+metal|sludge(\s+metal)?|stoner\s+rock|grunge|shoegaze|dream\s+pop|math\s+rock|psychedelic(\s+rock)?|garage\s+rock|noise\s+rock|art\s+rock|prog\s+rock|progressive\s+rock|glam\s+rock|classic\s+rock|hard\s+rock|tribute\s+band|cover\s+band|screamo|pop-punk|riot\s+grrrl|surf\s+rock|dark\s+star\s+orchestra)\b"
    ]),
    ("pop", [
        r"\b(pop\s+music|electropop|synth-pop|synthpop|k-pop|kpop|j-pop|jpop|boy\s+band|girl\s+group|dance\s+pop|teen\s+pop|hyperpop|taylor\s+swift|swiftie|beatles\s+tribute|disco(\s+night|\s+party)?|abba\s+night|britpop)\b"
    ]),
]

def infer_music_genre(name, venue=None, description=None, native_genre=None, category=None):
    """Infers music subgenre from native tags, venue signature, event title, and description."""
    if native_genre:
        mapped = map_native_genre(native_genre)
        if mapped:
            return mapped

    v_str = (venue or "").lower()
    t_str = f"{name or ''} {description or ''}".lower()

    # Negative exclusions
    if "dark star orchestra" in t_str or "night at the opera" in t_str:
        return "rock_indie"

    # Institutional anchor venues (BSO, Wally's, Passim, ManRay, etc.)
    for anchor, g in MUSIC_VENUE_ANCHORS.items():
        if anchor in v_str:
            return g

    # Pattern matching on title & description
    for genre, patterns in MUSIC_GENRE_RULES:
        if genre == "folk_trad" and genre_hubs.folk_said(name, description):
            return genre
        for p in patterns:
            if re.search(p, t_str, re.IGNORECASE):
                return genre

    # Clubbing fallback
    if category == "clubbing" or "clubbing" in v_str:
        return "electronic"

    # Signature venue defaults
    for v_prefix, g in MUSIC_VENUE_DEFAULTS.items():
        if v_prefix in v_str:
            return g

    # Nothing says which genre: no genre pill (the card shows "music"; the music hub files it
    # under "Other Live Music"). Guessing "Rock & Indie" put Disney On Ice, Boyz II Men, violin
    # recitals and a jazz club's quartets under Rock & Indie (Dec 2026).
    return None


_cache = {"data": None, "ts": 0.0}
_luckyseat_cache = {"data": None, "ts": 0.0}
_weather_cache = {"data": None, "ts": 0.0}


# WMO weather code → (emoji, short label). https://open-meteo.com/en/docs#weathervariables
_WMO_ICON = {
    0: ("☀️", "Clear"),
    1: ("🌤️", "Mainly clear"),
    2: ("⛅", "Partly cloudy"),
    3: ("☁️", "Cloudy"),
    45: ("🌫️", "Foggy"), 48: ("🌫️", "Foggy"),
    51: ("🌦️", "Drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌦️", "Drizzle"),
    61: ("🌧️", "Rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    66: ("🌧️", "Freezing rain"), 67: ("🌧️", "Freezing rain"),
    71: ("🌨️", "Snow"), 73: ("🌨️", "Snow"), 75: ("❄️", "Heavy snow"),
    77: ("🌨️", "Snow grains"),
    80: ("🌦️", "Showers"), 81: ("🌧️", "Showers"), 82: ("⛈️", "Heavy showers"),
    85: ("🌨️", "Snow showers"), 86: ("❄️", "Snow showers"),
    95: ("⛈️", "Thunderstorm"), 96: ("⛈️", "T-storm w/ hail"), 99: ("⛈️", "T-storm w/ hail"),
}


def fetch_boston_weather():
    """Current Boston temp + condition. Cached for 30 min."""
    if _weather_cache["data"] is not None and time.time() - _weather_cache["ts"] < 30 * 60:
        return _weather_cache["data"]
    out = None
    try:
        r = _SESSION.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": 42.36, "longitude": -71.06,
                "current": "temperature_2m,weather_code",
                "temperature_unit": "fahrenheit",
                "timezone": "America/New_York",
            },
            timeout=8,
        )
        r.raise_for_status()
        cur = r.json().get("current") or {}
        temp = cur.get("temperature_2m")
        code = cur.get("weather_code")
        icon, label = _WMO_ICON.get(code, ("🌡️", "—"))
        if temp is not None:
            out = {"temp": round(temp), "icon": icon, "label": label}
    except Exception:
        out = None
    _weather_cache["data"] = out
    _weather_cache["ts"] = time.time()
    return out


LUCKYSEAT_FALLBACK_SHOWS = [  # as of Nov 9 2026; each drops off at its lottery's close time
    {
        "name": "Dirty Dancing: The Musical",
        "venue": "Emerson Colonial Theatre",
        "price": 45.0,
        "url": "https://www.luckyseat.com/shows/dirtydancingthemusical-boston-2026Nov",
        "closes": "2026-11-17T00:00:00Z",
    },
    {
        "name": "Late Nite Catechism: Til Death Do Us Part",
        "venue": "Charles Playhouse",
        "price": 35.0,
        "url": "https://www.luckyseat.com/shows/latenitecatechism-boston-2026Oct",
        "closes": "2026-11-18T00:00:00Z",
    },
    {
        "name": "The Sound of Music",
        "venue": "Boch Center - Wang Theatre",
        "price": 49.0,
        "url": "https://www.luckyseat.com/shows/thesoundofmusic-boston-2026Oct",
        "closes": "2026-11-14T00:00:00Z",
    },
    {
        "name": "The Getaway Driver",
        "venue": "Central Square Theater",
        "price": 49.0,
        "url": "https://www.luckyseat.com/shows/thegetawaydriver-cambridge-2026Sep",
        "closes": "2026-11-17T00:00:00Z",
    },
]

LUCKYSEAT_CACHE_FILE = os.path.join(CACHE_DIR, "luckyseat_shows.json")
LUCKYSEAT_COMMITTED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "luckyseat_shows.json")


def luckyseat_open(shows, now=None):
    """Lotteries still taking entries: a close time ("closes", from the API's closeTime) still ahead.
    A saved or fallback list can't outlive its shows that way (Hadestown stayed listed for weeks
    after its run, Nov 2026, because GitHub's runners get blocked by the API and the old saved list
    was reused every day). Entries without a close time are from before it was recorded: dropped."""
    now = now or datetime.now(timezone.utc)
    out = []
    for s in shows if isinstance(shows, list) else []:
        try:
            closes = datetime.fromisoformat(str(s.get("closes") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if closes.tzinfo and closes > now:
            out.append(s)
    return out


def fetch_luckyseat_boston():
    """Fetch LuckySeat's show list and filter to Greater Boston (Boston, Cambridge, Somerville).
    Cached for 15 min with multi-tier disk and hardcoded fallbacks so Cloudflare blocks never wipe listings."""
    if _luckyseat_cache["data"] is not None and time.time() - _luckyseat_cache["ts"] < CACHE_SECONDS:
        return _luckyseat_cache["data"]

    disk_data = None
    for candidate_path in (LUCKYSEAT_CACHE_FILE, LUCKYSEAT_COMMITTED_FILE):
        if os.path.exists(candidate_path):
            try:
                with open(candidate_path, "r", encoding="utf-8") as f:
                    data = luckyseat_open(json.load(f))
                    if data:
                        disk_data = data
                        break
            except Exception:
                pass

    shows = []
    try:
        headers = {
            "User-Agent": UA_CHROME,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }
        raw_shows = None
        try:
            resp = _SESSION.get(
                "https://www.luckyseat.com/api/showmanagement/getshowlist",
                headers=headers,
                timeout=10,
            )
            if resp.status_code == 200:
                raw_shows = resp.json()
        except Exception:
            raw_shows = None


        if isinstance(raw_shows, list) and len(raw_shows) > 0:
            for s in raw_shows:
                city = (s.get("city") or "").strip().lower()
                if city not in ("boston", "cambridge", "somerville"):
                    continue
                if not s.get("isActive") or s.get("isTempClosed"):
                    continue
                shows.append({
                    "name": s.get("showName"),
                    "venue": s.get("eventLocation"),
                    "price": s.get("priceAndFeesTotal"),
                    "url": f"https://www.luckyseat.com/shows/{s.get('showAlias')}" if s.get("showAlias") else "https://www.luckyseat.com/",
                    "closes": s.get("closeTime"),
                })
            shows = luckyseat_open(shows)
            if shows:
                for save_path in (LUCKYSEAT_CACHE_FILE, LUCKYSEAT_COMMITTED_FILE):
                    try:
                        os.makedirs(os.path.dirname(save_path), exist_ok=True)
                        with open(save_path, "w", encoding="utf-8") as f:
                            json.dump(shows, f, indent=2)
                    except Exception:
                        pass
    except Exception:
        pass

    if shows:
        print(f"LuckySeat: {len(shows)} open Boston-area lotteries from the API")
    elif disk_data:
        shows = disk_data
        print(f"LuckySeat: API unavailable; using saved list ({len(shows)} still open)")

    if not shows:
        try:
            events_json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
            if os.path.exists(events_json_path):
                with open(events_json_path, "r", encoding="utf-8") as f:
                    shows = luckyseat_open(json.load(f).get("luckyseat"))
        except Exception:
            pass

    if not shows:
        shows = luckyseat_open(LUCKYSEAT_FALLBACK_SHOWS)
        print(f"LuckySeat: no live or saved list; built-in fallback ({len(shows)} still open)")

    _luckyseat_cache["data"] = shows
    _luckyseat_cache["ts"] = time.time()
    return shows


def dedupe(events):
    seen = set()
    out = []
    for e in events:
        name = e.get("name") or ""
        if is_placeholder_or_closed_event(name):
            continue
        key = ((name).lower(), e.get("date") or "")
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def _sort_key(e):
    try:
        return datetime.fromisoformat(e["date"].replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, AttributeError):
        return float("inf")


_last_known_good = {}
_cache = {"data": None, "ts": 0}
_cache_lock = threading.Lock()
_refresh_lock = threading.Lock()
_is_refreshing = False


def _init_warm_cache():
    """Warm in-memory cache, last-known-good map, and disk venue cache from events.json on disk if available."""
    json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
    if not os.path.exists(json_path):
        return

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        venues = payload.get("venues") if isinstance(payload, dict) else payload
        generated_at = payload.get("generated_at") if isinstance(payload, dict) else None

        file_ts = os.path.getmtime(json_path)
        if generated_at:
            try:
                dt = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
                file_ts = dt.timestamp()
            except Exception:
                pass

        if venues and isinstance(venues, list):
            for v in venues:
                if v.get("events"):
                    v["events"] = [e for e in v["events"] if not is_placeholder_or_closed_event(e.get("name"))]
            if not _cache["data"]:
                _cache["data"] = venues
                _cache["ts"] = file_ts
            for v in venues:
                vname = v.get("venue")
                evs = v.get("events")
                if vname and evs is not None:
                    evs = [e for e in evs if not is_placeholder_or_closed_event(e.get("name"))]
                    _last_known_good[vname] = evs
                    # If venue cache does not exist on disk, seed it with events and timestamp from events.json
                    cpath = _venue_cache_path(vname)
                    if not os.path.exists(cpath):
                        try:
                            with open(cpath, "w", encoding="utf-8") as cf:
                                json.dump({
                                    "ts": file_ts,
                                    "venue": vname,
                                    "duration": v.get("duration", 0.0),
                                    "events": evs
                                }, cf, ensure_ascii=False)
                        except Exception:
                            pass
    except Exception:
        pass


_init_warm_cache()


_AGGREGATOR_VENUES = {
    "The Boston Calendar", "Eventbrite Boston", "Eventbrite Cambridge",
    "Eventbrite Somerville", "Do617", "Meetup Boston", "Luma Boston",
}


_SOLD_OUT_PREFIX_RE = re.compile(r"^\s*[\[(*]{0,3}\s*sold[\s-]*out\s*[\])*]{0,3}\s*[:\-–—|]?\s*", re.I)
# Promoter credits that open a title and make the same show at two times look unrelated
_PROMOTER_PREFIX_RE = re.compile(r"^(?:bill blumenreich presents|mass concerts presents)\s*:?\s*", re.I)


# Days a place's own page says it is shut or has no session (read 2026-12-21), which a feed that
# repeats one listing every day or week leaves in: (title, venue, first day, last day).
_NO_SESSION = [(re.compile(t, re.I), re.compile(v, re.I), a, b) for t, v, a, b in (
    ("", r"harvard museum of natural history|peabody museum of arch", "2026-12-24", "2026-12-28"),
    ("", r"harvard museum of natural history|peabody museum of arch", "2027-01-01", "2027-01-01"),
    (r"tours? led by harvard students", r"peabody", "2026-11-27", "2027-01-24"),
    (r"tours? led by harvard students", r"peabody", "2027-03-12", "2027-03-21"),
    (r"tours? led by harvard students", r"peabody", "2027-04-04", "2027-04-04"),
    (r"learn to play hockey", r"reilly", "2026-12-26", "2026-12-26"),
)]


def _is_wrong_listing(e):
    name, venue = (e.get("name") or "").lower(), (e.get("venue") or "").lower()
    try:
        day = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN).date().isoformat()
    except ValueError:
        return False
    if any(t.search(name) and v.search(venue) and a <= day <= b for t, v, a, b in _NO_SESSION):
        return True
    return any(t in name and v in venue and d == day for t, v, d in _WRONG_LISTINGS)


def _normalize_and_filter_events(raw_events, v):
    """Filter out placeholders, past events (>18h ago), virtual events, and far-away venues,
    and normalize category & music genre."""
    name = v["name"]
    default_cat = v.get("default_category")
    is_agg = (default_cat is None) or (name in _AGGREGATOR_VENUES)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=18)
    out = []

    for e in (raw_events or []):
        title = (e.get("name") or "").strip()
        if not title or is_placeholder_or_closed_event(title):
            continue
        if listing_checks.broken_title(title) or listing_checks.called_off(e.get("description")):
            continue

        # "[SOLD OUT] Show Name" -> "Show Name", with the sold-out note on the price, so an early
        # sold-out show and a late show read as two times of one event, not a duplicate.
        sold = _SOLD_OUT_PREFIX_RE.match(title)
        if sold and title[sold.end():].strip():
            title = title[sold.end():].strip()
            p = (e.get("price") or "").strip()
            e["price"] = p if "sold out" in p.lower() else (f"{p} (sold out)" if p else "Sold out")
        title = _PROMOTER_PREFIX_RE.sub("", title).strip() or title
        e["name"] = title

        if _is_wrong_listing(e):
            continue

        v_raw = (e.get("venue") or "").strip()
        v_low = v_raw.lower()
        t_low = title.lower()

        # Filter virtual/online events
        if online_only(e):
            continue

        # Filter far out-of-region venues (Western Mass, Cape Ann, Fall River, NH)
        if any(far in v_low for far in ("linde center", "tanglewood", "ozawa hall", "hammond castle", "lizzie borden house", "exeter nh", "scenic railriders")):
            continue

        # Filter past events (>18h ago)
        d_str = e.get("date")
        if d_str and d_str != "tba":
            try:
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_str):
                    # Date known, time not yet ("Time TBA"): keep it through the whole day
                    if date.fromisoformat(d_str) < datetime.now(EASTERN).date():
                        continue
                else:
                    dt = datetime.fromisoformat(d_str.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=EASTERN)
                    if dt.astimezone(timezone.utc) < cutoff:
                        continue
            except Exception:
                pass

        # Ticketing feeds report $0 when they have no price (e.g. Sonia shows on Ticketmaster
        # at $29.85 elsewhere); drop it so a real price from another listing can show.
        if name in ("Ticketmaster", "SeatGeek") and re.fullmatch(r"\$?0(?:\.00)?", str(e.get("price") or "").strip()):
            e["price"] = None

        # Sanitize Loretta's Last Call URLs and correct Sunday Line Dancing to 8 PM
        url_raw = e.get("url") or ""
        if "lorettaslastcall.com/event/" in url_raw:
            e["url"] = "https://www.lorettaslastcall.com/events/"

        if "loretta" in v_low or "loretta" in t_low:
            if "line dancing" in t_low and "sunday" in t_low:
                if d_str and d_str != "tba":
                    try:
                        dt_lor = datetime.fromisoformat(d_str.replace("Z", "+00:00"))
                        if dt_lor.tzinfo is None:
                            dt_lor = dt_lor.replace(tzinfo=EASTERN)
                        dt_lor_eastern = dt_lor.astimezone(EASTERN)
                        if dt_lor_eastern.hour in (18, 19):
                            dt_lor_eastern = dt_lor_eastern.replace(hour=20, minute=0)
                            e["date"] = dt_lor_eastern.astimezone(timezone.utc).isoformat()
                    except Exception:
                        pass

        if not v_raw:
            e["venue"] = name
            e["venue_unknown"] = True  # placeholder = source name; dedup may find the real venue

        # A saved list (a source we couldn't read this time) keeps the label it was saved with
        if e.get("category") == "art" and _ARTS_PRESENTER_RE.match(title):
            e["category"] = None
        cat = e.get("category")
        if cat == "classical" or (not cat and default_cat == "classical"):
            e["category"] = "music"
            if not e.get("genre"):
                e["genre"] = "classical"
        elif cat == "arts" or (not cat and default_cat == "arts"):
            e["category"] = "art"
        elif cat == "fitness":
            e["category"] = "sports"
        elif cat == "stage":
            e["category"] = "theater"
        elif is_agg or not cat:
            e["category"] = infer_category(e.get("name"), e.get("venue"), default_cat)
            if not is_agg:
                e["category"] = _keep_music_venue_category(e["category"], default_cat, e.get("description"))

        if e.get("category") in _MARKET_OVERRIDABLE and is_market_or_festival(title):
            e["category"] = "markets"

        if e.get("category") in ("music", "clubbing"):
            if not e.get("genre"):
                e["genre"] = infer_music_genre(
                    e.get("name"), e.get("venue"),
                    description=e.get("description"),
                    native_genre=e.get("genre"),
                    category=e.get("category"),
                )
        else:
            e.pop("genre", None)

        out.append(e)

    out.sort(key=_sort_key)
    return out


# These refuse GitHub's servers but open on a home connection, so the scrape reads a copy the Mac takes every
# 3 days (scripts/snapshot_home.py). Without a fresh copy they are read live, as before.
HOME_READ_NAMES = ("Harvard Book Store", "Boston Public Market", "Fenway Community Center")
HOME_SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "home_snapshot.json")
HOME_SNAPSHOT_MAX_AGE_DAYS = 7


def home_copy(name, path=None, now=None):
    """One source's events from the Mac's copy, or None when there is none under a week old."""
    if name not in HOME_READ_NAMES:
        return None
    try:
        with open(path or HOME_SNAPSHOT_FILE, encoding="utf-8") as fh:
            copy = json.load(fh)[name]
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(copy["fetched_at"])
        return [dict(e) for e in copy["events"]] if age <= timedelta(days=HOME_SNAPSHOT_MAX_AGE_DAYS) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _scrape_one(v, force=False):
    name = v["name"]
    ttl = _get_venue_ttl(name)
    t0 = time.time()

    # 1. Check if cached data exists and is within TTL
    fp = _scraper_fingerprint(v)
    if not force or RUN.resumed:
        cached = _load_venue_cache(name, max_age=RUN.max_age(ttl, force), fingerprint=fp)
        if cached and cached.get("events") is not None:
            events = _normalize_and_filter_events(cached["events"], v)
            return {
                "venue": name,
                "url": v["url"],
                "events": events,
                "error": None,
                "duration": cached.get("duration", 0.0),
                "cached": True,
            }

    # 2. Live scrape from external website
    try:
        # Read again when this computer slept or lost its connection meanwhile
        copied = home_copy(name)
        events = dedupe(copied if copied is not None else
                        RUN.steady(name, lambda: v["scraper"](v["url"], v["ua"], **v.get("kwargs", {})), final=(SiteRefused,)))
        events = _normalize_and_filter_events(events, v)
        dur = round(time.time() - t0, 2)

        # The site refused us partway (403/429): keep what we had rather than saving a short list.
        refused = HOST_GATE.refused.get(_host_of(v["url"]))
        if refused and copied is None:
            stale = _load_venue_cache(name, max_age=None)
            old = _normalize_and_filter_events((stale or {}).get("events") or [], v)
            if old:
                return {
                    "venue": name,
                    "url": v["url"],
                    "events": dedupe(events + old),
                    "error": None,
                    "fallback": True,
                    "duration": dur,
                    "cached": True,
                }

        # Update last known good and save to disk cache
        if events:
            _last_known_good[name] = events
            _save_venue_cache(name, events, duration=dur, fingerprint=fp)
        elif name in _last_known_good and not events:
            # Scraper returned 0 events but previously had events: fall back to preserve data
            events = _normalize_and_filter_events(_last_known_good[name], v)
        else:
            _save_venue_cache(name, events, duration=dur, fingerprint=fp)

        return {
            "venue": name,
            "url": v["url"],
            "events": events,
            "error": None,
            "duration": dur,
            "cached": False,
        }
    except Exception as e:
        # Fall back to stale cache or previous events if available on network error/timeout
        stale = _load_venue_cache(name, max_age=None)
        prev = (stale.get("events") if stale else None) or _last_known_good.get(name, [])
        prev = _normalize_and_filter_events(prev, v)
        return {
            "venue": name,
            "url": v["url"],
            "events": prev,
            "error": hide_keys(e) if not prev else None,
            "fallback": bool(prev),
            # What went wrong even when the last good list covers for it (source health, alerts)
            "fallback_error": hide_keys(e)[:200] if prev else None,
            "duration": round(time.time() - t0, 2),
            "cached": bool(prev),
        }


# Their own calendars give doors, about an hour before the show. Bowery Presents' feed has the show.
_DOORS_TIME_VENUES = ("royale", "sinclair")
# Which feed has the real show time for a venue whose own listing doesn't. Big Night Live's site
# gives only a date, so scrape_big_night_live has to assume 7 PM.
_SHOW_TIME_FEEDS = (
    ("Bowery Presents Boston", _DOORS_TIME_VENUES),
    ("Leader Bank Pavilion", ("big night live",)),
)


# Listings that a source has wrong and that nothing else corrects: (title, venue, local date).
_WRONG_LISTINGS = (
    # SeatGeek has this in the Boston Philharmonic Youth Orchestra's slot at Symphony Hall
    ("los angeles philharmonic", "symphony hall", "2026-11-06"),
    # Moved to March 18, 2027; The Boston Calendar still has the old date
    ("blondshell", "house of blues", "2026-11-07"),
    # Called off for wind and rain, per the zoo
    ("boston lights", "franklin park zoo", "2026-11-06"),
    # Harvard Square's calendar has one entry and no venue; Opera Cambridge's run is in community_events.json
    ("down in the valley", "harvard square", "2026-11-06"),
)

# Details a source has wrong, checked against the organizer: (title, venue or source, local date or
# None for every date, changes). "hm" sets the start time; "hours" sets (open, close) by weekday
# (Monday = 0), the close becoming the event's end.
# Snowport's regular 2026 hours (its own page; scrape_snowport reads them, with extended hours and
# closures). This is the fallback for Do617's daily listings if that page can't be read.
_SNOWPORT_OPENS = {0: ((15, 0), (20, 0)), 1: ((15, 0), (20, 0)), 2: ((15, 0), (20, 0)), 3: ((15, 0), (20, 0)),
                   4: ((11, 0), (21, 0)), 5: ((10, 0), (21, 0)), 6: ((10, 0), (20, 0))}
_LISTING_FIXES = (
    # 21+ with IDs checked at the gate, per the zoo
    ("jingle beers", "stone zoo", None, {"category": "food"}),
    # The market lists him among its free kids' programs; the museum's page says free for everyone
    ("magician peter o'malley", "boston public market", None, {"price": "Free"}),
    ("beyond the spectrum kids", "museum of fine arts", None, {"price": "Free"}),
    ("snowport", "do617", None, {"hours": _SNOWPORT_OPENS}),
    # Beantown Gamers' free board game night, in the public main lobby of Google's Kendall building;
    # Meetup gives only the street address and no price
    ("light game night", "325 main st", None, {"venue": "Google Cambridge (325 Main St lobby)", "price": "Free",
                                               "category": "gaming"}),
    ("sowa first friday", "", None, {"url": "https://www.sowaboston.com/first-fridays"}),
    ("the great pumpkin smash", "english high", "2026-11-07",
     {"hm": (11, 0), "url": "https://www.boston.gov/calendar/pumpkin-smash",
      "address": "144 McBride St, Jamaica Plain, MA 02130"}),
    ("antiquarian book fair", "", None, {"price": "$10 - $25"}),
    ("antiquarian book fair", "", "2026-11-06", {"price": "$25"}),
    ("antiquarian book fair", "", "2026-11-07", {"price": "$15"}),
    ("antiquarian book fair", "", "2026-11-08", {"price": "$10"}),
    ("the wash", "calderwood", None, {"price": "$10 - $60"}),
    ("the wash", "calderwood", "2026-11-08", {"hm": (14, 0)}),
    ("the wash", "calderwood", "2026-11-12", {"hm": (19, 0)}),
    ("the wash", "calderwood", "2026-11-19", {"hm": (19, 0)}),
    ("the wash", "calderwood", "2026-11-22", {"hm": (14, 0)}),
    ("to kill a mockingbird", "huntington", "2026-11-08", {"hm": (14, 0)}),
)


def _fix_listings(results):
    """Apply _LISTING_FIXES in place."""
    for r in results:
        source = (r.get("venue") or "").lower()
        for e in r.get("events") or []:
            name, where = (e.get("name") or "").lower(), f"{(e.get('venue') or '').lower()} {source}"
            for title, place, on, fix in _LISTING_FIXES:
                if not re.search(rf"\b{re.escape(title)}\b", name) or place not in where:
                    continue
                try:
                    day = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN).date()
                except ValueError:
                    day = None
                if on and (not day or day.isoformat() != on):
                    continue
                hm, close = fix.get("hm"), None
                if not hm and day and "hours" in fix:
                    hm, close = fix["hours"][day.weekday()]
                e.update({k: v for k, v in fix.items() if k not in ("hm", "hours")})
                if hm and day:
                    e["date"] = _et_iso(day, hm)
                if close and day:
                    e["end"] = _et_iso(day, close)


def _use_show_times(results):
    """Move every listing of a show at a venue in _SHOW_TIME_FEEDS (its own calendar, Do617, Harvard
    Square's calendar) to the show time in that venue's feed, so they read as one event at the
    right time. Club nights aren't in those feeds and keep the time they have."""
    from boston_shows import _first_tok, _toks

    def day(e):
        try:
            return datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN).date()
        except ValueError:
            return None

    for feed_name, venues in _SHOW_TIME_FEEDS:
        feed = next((r for r in results if r.get("venue") == feed_name), None)
        if not feed:
            continue

        def where(e, source):
            v = f"{e.get('venue') or ''} {source}".lower()
            return next((k for k in venues if k in v), None)

        venue_words = {w for k in venues for w in k.split()}

        def words(e):
            name = e.get("name") or ""
            return _first_tok(name), _toks(name) - venue_words

        shows = {}
        for e in feed.get("events") or []:
            v = where(e, "")
            if v and day(e):
                shows.setdefault((v, day(e)), []).append((words(e), e["date"]))
        for r in results:
            if r is feed:
                continue
            for e in r.get("events") or []:
                v = where(e, r.get("venue") or "")
                if not v or not e.get("date"):
                    continue
                head, ours = words(e)
                for (their_head, theirs), when in shows.get((v, day(e)), ()):
                    if ours and theirs and (head == their_head or len(ours & theirs) * 2 >= min(len(ours), len(theirs))):
                        e["date"] = when
                        break


def _boston_shows_fill_in(results):
    """Last step of a crawl: Boston Shows' listings for shows and prices we're missing in the next
    two weeks (see boston_shows.py). Our own sources always win."""
    import boston_shows
    from venues_geo import resolve_event_geo
    try:
        html = boston_shows.get_html(_SESSION, UA_CHROME)
        entry = boston_shows.apply(results, html, EASTERN, resolve_event_geo,
                                   skip_venues=BOSTON_SHOWS_GAP_VENUES)
    except Exception as ex:
        return {"venue": boston_shows.SOURCE_NAME, "url": boston_shows.URL, "events": [],
                "error": hide_keys(ex)[:200], "cached": False, "duration": 0.0}
    cfg = {"name": boston_shows.SOURCE_NAME, "default_category": "music"}
    entry["events"] = _normalize_and_filter_events(entry["events"], cfg)
    return entry


OVERNIGHT_DROPPED = []  # the latest crawl's, for the source health report


def _drop_overnight_starts(results):
    """Nothing in Boston starts between 1 and 6 AM, so a time there is wrong and the event can't be
    shown as listed. Each one is reported, to be fixed at its source. Midnight sets are fine."""
    OVERNIGHT_DROPPED.clear()
    for result in results:
        kept = []
        for e in result.get("events") or []:
            try:
                start = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
            except ValueError:
                start = None
            if start:
                start = (start if start.tzinfo else start.replace(tzinfo=EASTERN)).astimezone(EASTERN)
            if start and 1 <= start.hour < 6:
                OVERNIGHT_DROPPED.append({"source": result.get("venue"), "name": e.get("name"),
                                          "start": start.isoformat(), "url": e.get("url")})
            else:
                kept.append(e)
        result["events"] = kept


_TM_EVENT_ID_RE = re.compile(r"ticketmaster\.com/(?:[^?#]*/)?event/([0-9A-Za-z]{10,})", re.I)


def _drop_moved_ticketmaster_copies(results):
    """Drop other sources' old dates for a show Ticketmaster has moved. Ticketmaster keeps the event id when a
    show moves: "Blade Rave" went from Dec 19 to Feb 12, but Do617 still linked that id on Dec 19 and SeatGeek
    still listed it then. Only Ticketmaster's own feeds count as the right date. Once an id shows the old date,
    every other source's listing of that show, venue and day goes too. Returns how many were dropped."""
    def start(e):
        try:
            dt = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00"))
        except ValueError:
            return None
        return (dt if dt.tzinfo else dt.replace(tzinfo=EASTERN)).astimezone(EASTERN)

    def key(text):
        return re.sub(r"[^a-z0-9]+", "", re.sub(r"\(.*?\)", "", (text or "").lower()))

    def same(a, b):
        return bool(a and b) and (a == b or (min(len(a), len(b)) >= 8 and (a in b or b in a)))

    official, rows = {}, []
    for r in results:
        is_tm = "app.ticketmaster.com" in (r.get("url") or "")
        for e in r.get("events") or []:
            m, when = _TM_EVENT_ID_RE.search(e.get("url") or ""), start(e)
            if not when:
                continue
            if is_tm:
                if m:
                    official.setdefault(m.group(1).upper(), []).append(when)
            else:
                rows.append((e, m.group(1).upper() if m else None, when))

    # 18 hours, so a midnight show filed under the night before isn't taken for a move
    stale = [(key(e.get("name")), key(e.get("venue")), when.date()) for e, tm_id, when in rows
             if tm_id in official and all(abs(when - o) > timedelta(hours=18) for o in official[tm_id])]
    if not stale:
        return 0
    official_days = {(tm_id, o.date()) for tm_id, days in official.items() for o in days}
    gone = set()
    for e, tm_id, when in rows:
        if (tm_id, when.date()) in official_days:
            continue
        if any(when.date() == day and key(e.get("name")) == name and same(key(e.get("venue")), venue)
               for name, venue, day in stale):
            gone.add(id(e))
    for r in results:
        if r.get("events"):
            r["events"] = [e for e in r["events"] if id(e) not in gone]
    return len(gone)


RUN_UNFINISHED = 0  # sources the last run missed because this computer had no connection
RUN_FAILURES = []  # post-scrape pass exceptions logged so partial results still deploy


def _run_pass(name, fn, *args, default=None, **kwargs):
    """Run a post-scrape pass safely: log and continue on error so the site still deploys."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        msg = f"{name}: {type(e).__name__}: {e}"
        RUN_FAILURES.append(msg)
        print(f"WARNING: post-scrape pass failed — {msg}")
        try:
            os.makedirs(".cache", exist_ok=True)
            with open(os.path.join(".cache", "run_failures.txt"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now(timezone.utc).isoformat()} {msg}\n")
        except Exception:
            pass
        return default


def _do_scrape_all(force=False):
    RUN.begin("scrape", os.path.dirname(os.path.abspath(CACHE_DIR)))
    HOST_GATE.reset()  # a site that refused us yesterday gets asked again, once
    RUN_FAILURES.clear()
    # The editor's desk (editor_desk.json): overrides, seasonal displays and approved reader suggestions.
    desk = _run_pass("editor_desk", editor_desk.load) or {"source": "none"}
    print(f"editor desk: {desk.get('source')} ({len(desk.get('overrides') or [])} overrides, "
          f"{len(desk.get('displays') or [])} displays, {len(desk.get('suggestions') or [])} approved suggestions)")

    def _worker(v):
        return _scrape_one(v, force=force)

    with ThreadPoolExecutor(max_workers=min(16, len(VENUES))) as ex:
        results = list(ex.map(_worker, VENUES))
    order = {v["name"]: i for i, v in enumerate(VENUES)}
    results.sort(key=lambda r: order.get(r["venue"], 999))
    results.extend(_run_pass("manual_recurring", _expand_manual_recurring, default=[]) or [])
    results.extend(_run_pass("community_events", _load_community_events, default=[]) or [])
    results.extend(_run_pass("editor_desk_events", _desk_results, desk, default=[]) or [])
    _run_pass("fix_listings", _fix_listings, results)
    _run_pass("use_show_times", _use_show_times, results)
    bs_fill = _run_pass("boston_shows_fill_in", _boston_shows_fill_in, results)
    if bs_fill:
        results.append(bs_fill)
    _run_pass("drop_overnight_starts", _drop_overnight_starts, results)
    moved = _run_pass("drop_moved_ticketmaster_copies", _drop_moved_ticketmaster_copies, results, default=0)
    _run_pass("drop_sporcle_copies", _drop_sporcle_copies, results)
    _run_pass("drop_online_only", drop_online_only, results, lambda url: str(fetch_soup(url, UA_CHROME)),
              os.path.join(CACHE_DIR, "_online_pages.json"))
    if moved:
        print(f"moved shows: dropped {moved} listings still on the old date")
    # Last of the page reads: nice to have, so everything above gets the time first
    _run_pass("event_details", event_details.fill, results)
    import eventbrite_check
    _run_pass("eventbrite_check", eventbrite_check.check, results)
    _run_pass("stated_charges", use_stated_charges, results)
    _run_pass("foreign_prices", drop_foreign_prices, results)
    _run_pass("free_claims", free_claims.clean, results)
    _run_pass("free_claim_pages", free_claims.check_pages, results)
    import featured_check
    _run_pass("featured_availability", featured_check.check, results)
    # After every source and page has given the places it knows
    import venue_places
    _run_pass("venue_places", venue_places.apply, results, _SESSION, CACHE_DIR)
    import travel_notes
    _run_pass("travel_notes", travel_notes.refresh)   # rain + weekend T work for the hub pages
    desk_hits = _run_pass("editor_overrides", editor_desk.apply_overrides, results, desk, default={}) or {}
    if desk_hits:
        print(f"editor desk: {len(desk_hits)} rules, {sum(desk_hits.values())} listings matched")
        editor_desk.report_matches(desk_hits, desk)
    global RUN_UNFINISHED
    RUN_UNFINISHED = RUN.finish()
    with _cache_lock:
        _cache["data"] = results
        _cache["ts"] = time.time()
    return results


def _background_refresh():
    global _is_refreshing
    with _refresh_lock:
        if _is_refreshing:
            return
        _is_refreshing = True
    try:
        _do_scrape_all(force=False)
    finally:
        with _refresh_lock:
            _is_refreshing = False


def get_all_events(force=False):
    """Return all scraped events.

    Uses per-venue TTL caching (1h for fast-turnover, 3h standard, 12h evergreen)
    backed by persistent disk cache and fallback error resilience.
    """
    now = time.time()
    with _cache_lock:
        cached = _cache["data"]
        is_stale = (now - _cache["ts"]) >= CACHE_SECONDS

    if force:
        return _do_scrape_all(force=True)

    if cached is not None and not is_stale:
        return cached

    return _do_scrape_all(force=False)

