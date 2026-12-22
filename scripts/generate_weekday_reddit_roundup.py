#!/usr/bin/env python3
"""Generate the weekday (Mon–Thu) or weekend (Fri–Sun) Reddit roundup.

Curates ~5 top events per day for Boston, Cambridge, and Somerville, formatted in Reddit
Markdown with venue, time, price, neighborhood, and 1-line descriptions (highlights.json notes).
The daily build also publishes both as hidden pages (roundup/weekday/, roundup/weekend/) with
copy buttons; see render_roundup_page.

Usage:
    python3 scripts/generate_weekday_reddit_roundup.py                      # this/next Monday–Thursday
    python3 scripts/generate_weekday_reddit_roundup.py 2026-11-09           # week starting that Monday
    python3 scripts/generate_weekday_reddit_roundup.py --weekend            # this/next Friday–Sunday
    python3 scripts/generate_weekday_reddit_roundup.py --weekend 2026-11-13
    python3 scripts/generate_weekday_reddit_roundup.py --weekend --city cambridge   # Cambridge-only post

The weekend post carries up to WEEKEND_PER_CITY picks per city per day. r/CambridgeMA and
r/Somerville asked for their own city's events only, so --city builds a single-city post with up
to CITY_POST_PICKS per day.
"""

import copy
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from template import (  # noqa: E402
    EASTERN, _effective_category, _event_city, _get_event_highlight, _hub_place_label,
    _is_event_free, _load_highlights, _merge_duplicates, title_word_freq,
)
from scrapers import category_bucket  # noqa: E402
from venues_geo import resolve_event_geo  # noqa: E402

SITE = "https://www.wickedbostonevents.com"

MAJOR_VENUES = (
    "td garden", "mgm music hall", "house of blues", "big night live", "roadrunner", "royale",
    "paradise rock", "the sinclair", "brighton music hall", "the wilbur", "orpheum", "agganis",
    "leader bank pavilion", "fenway park", "chevalier", "shubert", "wang theatre",
    "boch center", "emerson colonial", "cutler majestic", "emerson paramount", "huntington",
    "symphony hall", "jordan hall", "berklee performance", "sanders theatre", "laugh boston",
    "nick's comedy", "comedy studio", "improv asylum", "city winery", "crystal ballroom",
    "somerville theatre", "arts at the armory", "the middle east", "club passim",
    "museum of fine arts", "isabella stewart gardner", "ica boston", "institute of contemporary art",
    "museum of science", "harvard art museums", "wbur cityspace", "coolidge corner", "brattle",
    "the burren", "aeronaut", "remnant", "portico", "castle island", "somerville theater",
    "warehouse xi", "the rockwell", "sonia", "lizard lounge", "the lilypad", "regattabar"
)

# Arenas and big theaters: a highlighted show here outranks one at a club the same night
BIG_VENUES = (
    "td garden", "mgm music hall", "roadrunner", "agganis", "leader bank pavilion", "fenway park",
    "orpheum", "wang theatre", "shubert", "emerson colonial", "symphony hall", "house of blues",
)

AGGREGATOR_SOURCES = ("seatgeek", "ticketmaster", "boston shows", "boston calendar", "do617",
                      "eventschaser", "eventbrite")

# Picks per city per day. The first BASE_PICKS fill on score; anything past that must carry a
# highlights.json blurb, so the extra slots go to curated events, never filler.
BASE_PICKS = 5
CITY_CAPS = {"boston": 10, "cambridge": 9, "somerville": 7}
WEEKEND_PER_CITY = 10   # weekend post: up to 10 per city per day, filled on score
CITY_POST_PICKS = 20    # single-city weekend posts (r/CambridgeMA, r/Somerville)
CITY_NAMES = {"boston": "Boston", "cambridge": "Cambridge", "somerville": "Somerville"}
REDDIT_LIMIT = 40000      # Reddit self-post body limit (characters)
SIZE_TARGET = 38500       # leave headroom for hand edits before posting

# Reddit's spam filters (and r/boston mods) block or bury posts linking social networks, so
# those links are swapped for another listing's direct link, the venue's own events page,
# or dropped (title shown in bold, unlinked).
SOCIAL_URL_RE = re.compile(
    r"(?i)^https?://(?:[\w-]+\.)*(?:facebook\.com|fb\.(?:com|me|watch)|instagram\.com|instagr\.am|"
    r"twitter\.com|x\.com|t\.co|threads\.(?:net|com)|tiktok\.com)(?:/|$)"
)
# Ticket-platform links we'd rather not lead with: swapped for another listing's direct link
# (venue, library, university page) when one exists, kept otherwise.
SECONDARY_URL_RE = re.compile(r"(?i)^https?://(?:[\w-]+\.)*(?:eventbrite\.[a-z.]+|evbuc\.com)(?:/|$)")
VENUE_EVENT_PAGES = {
    "aeronaut": "https://www.aeronautbrewing.com/visit/somerville/#events",
}

SKIP_TITLE_RE = re.compile(
    r"(?i)\b(?:class|classes|course|workshop|training|certification|summit|"
    r"conference|webinar|yoga|zoom|exam|prep|figure drawing|infant|toddler|"
    r"storytime|story time|committee|meeting|retirement board|clubhouse|board of health|"
    r"luthier collective|preview session|open house|pose|poses|drawing club|runners|group run|"
    r"stair climb|happy hour deals|virtual|council on aging|pre-show)\b"
)
# Food and drink specials ("$1 Oysters at Vera's", "$5 Margaritas") are deals, not events
DEAL_TITLE_RE = re.compile(r"(?i)^\W*\$\d+(?:\.\d+)?\s+(?:oysters?|wings?|tacos?|margaritas?|drafts?|beers?|pints?|"
                           r"drinks?|shots?|burgers?|pizza|slices?|apps?|appetizers?|mimosas?|wine|cocktails?)\b")

# Places and standing offers, not events: patios, beer gardens, karaoke, bottomless brunch
FIXTURE_TITLE_RE = re.compile(r"(?i)\b(?:karaoke|bottomless|patio|beer garden season|free admission|shut up & write|"
                              r"portrait study|running club|sound bath|fitness|dj at the)\b")
# Hand cuts: listings that read like events but aren't one (a vague recurring "hike")
SKIP_TITLES = ("self care sunday",)
# Low-key listings (gallery tours, seminars, book clubs, "Plant Care 101"): kept, ranked below shows
LOW_KEY_RE = re.compile(r"(?i)\b(?:tours?|seminar|book club|discussion|101|meetup|meet-up|swap|study|hackathon|"
                        r"watch party|recital)\b|\bSBC\b")
# Past this many picks a day, a listing has to clear MIN_SCORE: a thin day gets fewer, better picks
SURE_PICKS = 8
MIN_SCORE = 30
STANDING_DAYS = 7  # a listing "through" a date more than a week out is a place or exhibit
WEEKLY_REPEATS = 3  # same title at the same room on this many dates = a weekly fixture, ranked down

NEWS_PATH = os.path.join(ROOT, "roundup_news.json")
NEWS_DAYS = 7  # a "what's new" item shows in roundups starting within a week of its date
# City posts link the main r/boston post; the posting page swaps in the real link before copying.
BOSTON_POST_PLACEHOLDER = "https://www.reddit.com/r/boston/PASTE_YOUR_R_BOSTON_POST_LINK"


def whats_new(first_day, path=NEWS_PATH):
    """Markdown bullets for site news dated within NEWS_DAYS before the roundup's first day."""
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
    except (OSError, ValueError):
        return []
    out = []
    for it in items:
        try:
            d = date.fromisoformat(it["date"])
        except (KeyError, ValueError):
            continue
        if timedelta(0) <= first_day - d <= timedelta(days=NEWS_DAYS) and it.get("text"):
            label = f"**{it['label']}:** " if it.get("label") else ""
            out.append(f"* {label}{it['text']}")
    return out


def _week_start(arg=None):
    if arg:
        d = date.fromisoformat(arg)
        return d - timedelta(days=d.weekday())
    today = datetime.now(EASTERN).date()
    # Monday-Thursday: this week's Monday; Friday-Sunday (the weekend post's turn): next Monday
    if today.weekday() < 4:
        return today - timedelta(days=today.weekday())
    return today + timedelta(days=(7 - today.weekday()))


def _weekend_start(arg=None):
    """Friday of the weekend to cover: this weekend through Saturday, next weekend from Sunday."""
    d = date.fromisoformat(arg) if arg else datetime.now(EASTERN).date()
    if arg:
        return d + timedelta(days=(4 - d.weekday()) % 7) if d.weekday() < 4 else d - timedelta(days=d.weekday() - 4)
    if d.weekday() == 6:
        return d + timedelta(days=5)
    return d + timedelta(days=4 - d.weekday())


def _clean_title(name):
    t = re.sub(r"\s+", " ", unescape(name or "")).strip()
    t = re.sub(r"^(?:The )?Bowery Presents:?\s*", "", t, flags=re.I)
    t = re.sub(r"\s+presented by .*$", "", t, flags=re.I)
    t = re.sub(r"\s+[-–]\s+(?:Ages 18\+|21\+|Boston|MA).*$", "", t, flags=re.I)
    return t if len(t) <= 75 else t[:72].rstrip() + "…"


# A venue that names another town ("110 S Border Rd (Medford)") isn't in the city it was filed under.
OTHER_TOWN_RE = re.compile(r"(?i)\((?:Medford|Malden|Arlington|Everett|Watertown|Brookline|Newton|Belmont|"
                           r"Quincy|Chelsea|Revere|Lexington|Waltham|Dedham|Milton)\)")
_TRACKING_RE = re.compile(r"(?i)([?&])(?:_gl|_ga|fbclid|gclid|mc_cid|mc_eid)=[^&#]*&?")


def _clean_url(url):
    """Drop analytics junk (_gl=…, fbclid=…) so links stay short; the page works without it."""
    u = _TRACKING_RE.sub(lambda m: m.group(1), url)
    return re.sub(r"[?&]+(#|$)", r"\1", u)


def _link(text, url):
    text = text.replace("[", "(").replace("]", ")")
    if not url or not url.startswith("http"):
        return f"**{text}**"
    url = _clean_url(url)
    return f"**[{text}]({url.replace(')', '%29').replace(' ', '%20')})**"


def _price(e):
    if _is_event_free(e):
        return "Free"
    p = str(e.get("price") or "").strip()
    if not p or re.fullmatch(r"\$?0(?:\.00)?", p) or len(p) > 20 or not re.search(r"\d", p):
        return ""
    return re.sub(r"\.00\b", "", p)


def _time(e):
    t = e.get("_time")
    if not isinstance(t, datetime):
        return e.get("time") or ""
    return "" if (t.hour, t.minute) == (0, 0) else t.strftime("%-I:%M%p").replace(":00", "")


def _venue(e):
    v = re.sub(r"\s+", " ", e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s+presented by .*$", "", v, flags=re.I)
    v = re.sub(r"\s*\((?:Boston|Cambridge|Somerville)\)$", "", v)
    v = re.sub(r"^Downtown Boston - ", "", v)
    v = re.sub(r"^Main Stage,\s*", "", v)
    return v


def _area(e):
    g = resolve_event_geo(e)
    if g and g.get("neighborhood"):
        return g["neighborhood"].replace(" Square", " Sq")
    city = _event_city(e.get("venue"), e.get("_source_venue"), e)
    lbl = _hub_place_label(city, e).split(",")[0].replace(" Square", " Sq")
    return "" if lbl in ("Greater Boston",) else lbl


def _line(e):
    # **[Title](url)** @ Venue · 7PM · $26-$36 · Allston & Brighton
    extra = [x for x in (_time(e), _price(e), _area(e)) if x]
    s = "* " + _link(_clean_title(e["name"]), e.get("url")) + f" @ {_venue(e)}" + "".join(f" · {x}" for x in extra)
    note = (e.get("_highlight") or {}).get("note")
    if note:
        s += f"  \n  {note}"
    return s


_BLURB_JUNK_RE = re.compile(r"(?i)^(?:eventbrite\b|listing via\b|powered by\b|tickets?\b|doors?\b|\$|\d{1,2}(?::\d\d)?\s*[ap]m\b)"
                            r"|this event is at capacity|enable javascript|know before you go")


def _blurb(e, boilerplate=frozenset()):
    """The hand-written highlights.json note for this pick, or "". Listings' own descriptions
    (Eventbrite boilerplate, "Hosted by ...", ticket details) read worse than no blurb, so they
    aren't used; picks without a note are listed on the posting page so one can be written."""
    note = (e.get("_highlight") or {}).get("note")
    return note.strip() if note else ""


def _city_venue(e):
    """'Tuck's Arcadium, 36 John F. Kennedy St, Cambridge, MA 02138' -> "Tuck's Arcadium"."""
    v = re.sub(r"\s+[—–]\s+(.+)$", r" (\1)", _venue(e))  # "The Burren — The Back Room": the dash leads the blurb
    head, _, rest = v.partition(",")
    return head.strip() if rest and re.search(r"\d", rest) and not re.match(r"\d", head) else v


def _city_line(e, boilerplate=frozenset()):
    # * [**Title**](url) @ Venue · 7PM · $20 · Harvard Sq — what it's like, on the same line
    extra = [x for x in (_time(e), _price(e), _area(e)) if x]
    title = _clean_title(e["name"]).replace("[", "(").replace("]", ")")
    url = e.get("url") or ""
    head = (f"[**{title}**]({_clean_url(url).replace(')', '%29').replace(' ', '%20')})"
            if url.startswith("http") else f"**{title}**")
    s = f"* {head} @ {_city_venue(e)}" + "".join(f" · {x}" for x in extra)
    blurb = _blurb(e, boilerplate)
    return s + (f" — {blurb}" if blurb else "")


def _is_standing(e, day):
    """A dateless listing that runs for weeks (The Boston Calendar's "Through 12/31" rows for
    museums, patios, bike paths): there every day, so it's not an event for a roundup."""
    if re.match(r"(?i)through\b", (e.get("time") or "").strip()):
        return True
    try:
        ends = date.fromisoformat((e.get("ends") or "")[:10])
    except ValueError:
        return False
    return (ends - day).days > STANDING_DAYS


def _fix_mojibake(text):
    """UTF-8 read as cp1252 ("Brian OâDonovan", "â¢"): decode it back when that cleanly works."""
    if not text or not re.search("[âÃ]", text):
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return text


_TITLE_STOP = {"the", "a", "an", "and", "of", "at", "in", "with", "w", "on", "for", "to", "presents"}


def _title_words(name):
    n = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z0-9]+", n) if w not in _TITLE_STOP and len(w) > 1}


def _similar_titles(a, b):
    """Two listings of one event with different titles: "Loy Kra Thong Thai Night Market @ Harvard
    Square" / "Loy Ka Thong Thai Night Market (Cambridge)"."""
    wa, wb = _title_words(a), _title_words(b)
    common = wa & wb
    return len(common) >= 4 and len(common) >= 0.6 * min(len(wa), len(wb))


def _repeat_key(e, vname):
    t = re.sub(r"[^a-z0-9]", "", (e.get("name") or "").lower())[:24]
    v = re.sub(r"[^a-z]", "", re.sub(r"(?i)^the\s+", "", (e.get("venue") or vname or "")).lower())[:12]
    return t, v


def _norm_key(title):
    t = re.sub(r"[^a-z0-9]+", "", (title or "").lower())
    return t[:20]


def build_weekday_roundup(start_monday=None):
    return build_roundup("weekday", start_monday)


def roundup_days(mode, start=None):
    if mode == "weekend":
        fri = _weekend_start(start)
        return [fri + timedelta(days=i) for i in range(3)]  # Fri, Sat, Sun
    mon = _week_start(start)
    return [mon + timedelta(days=i) for i in range(4)]  # Mon, Tue, Wed, Thu (Friday is the weekend post's)


def build_roundup(mode="weekday", start=None, city=None, days=None, picks_only=False, with_unnoted=False):
    """(title, markdown body) for the weekday (Mon–Thu) or weekend (Fri–Sun) post; with `city`
    ("cambridge"/"somerville"), a post of that city's events only.

    mode="range" with `days` (a list of dates) and picks_only=True is the highlights page: each
    day filled to CITY_CAPS on score (Sat/Sun scored as weekend days); returns
    {"days": {date: {city: [events]}}, "runs": {highlight id: [events]}, "boilerplate": set}."""
    weekend = mode == "weekend"
    weekdays = list(days) if days else roundup_days(mode, start)
    mon = weekdays[0]
    highlights = _load_highlights()

    with open(os.path.join(ROOT, "events.json"), encoding="utf-8") as f:
        data = json.load(f)
        venues = data["venues"] if isinstance(data, dict) and "venues" in data else data
    # Regular daily movie showtimes (film_only) live on /film/ only; never pick them.
    venues = [dict(v, events=[e for e in v.get("events", []) if not e.get("film_only")]) for v in venues]

    # Filter events to the post's days and target cities
    city_keys = (city,) if city else ("boston", "cambridge", "somerville")
    raw_events_by_day = {d: [] for d in weekdays}
    runs = defaultdict(list)  # highlight id -> listings of a multi-night theater run
    sold_out = set()  # (start time, venue) of sold-out listings; other listings of that show go too

    def _room_key(v):
        v = re.sub(r"^the\s+", "", (v or "").lower())
        return re.sub(r"[^a-z]", "", v)[:12]

    def _head_slug(name):
        n = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().strip()
        n = re.sub(r"^.{0,40}?\bpresents:\s*", "", n)  # "Boston Comedy Festival Presents: Emo Philips"
        n = re.sub(r"^(?:the\s+bowery\s+presents:?\s*|an\s+evening\s+with\s+|a\s+conversation\s+with\s+|sold\s+out:?\s*|!\s*)", "", n)
        n = re.sub(r"\s+(?:with|w/|ft\.|feat\.|presents|opened by)\s+.*$", "", n)
        n = re.sub(r"\s+[-–—:]\s+.*$", "", n)
        n = re.sub(r"\s*\((?:18\+|21\+|ages?\s+\d+\+?|boston|cambridge|somerville)\)$", "", n)
        n = re.sub(r"[^a-z0-9]+", "", n)
        return n[:16]

    # Weekly fixtures (the same title in the same room on several dates): open sessions, DJ
    # nights, karaoke. They still fill gaps, but one-off shows rank first.
    repeat_dates = defaultdict(set)
    for v in venues:
        for e in v.get("events", []):
            if (e.get("date") or "tba") != "tba":
                repeat_dates[_repeat_key(e, v["venue"])].add(e["date"][:10])

    for v in venues:
        vname = v["venue"]
        vurl = v.get("url", "")
        for e in v.get("events", []):
            d_str = e.get("date")
            if not d_str or d_str == "tba":
                continue
            try:
                ev_time = datetime.fromisoformat(d_str.replace("Z", "+00:00")).astimezone(EASTERN)
                ev_date = ev_time.date()
            except Exception:
                continue

            if ev_date not in raw_events_by_day:
                continue

            ev_city = _event_city(e.get("venue"), vname, e)
            if ev_city not in city_keys or OTHER_TOWN_RE.search(e.get("venue") or ""):
                continue
            if re.search(r"(?i)medford/somerville campus", e.get("venue") or ""):  # Tufts, mostly Medford
                continue

            name = _fix_mojibake(e.get("name") or e.get("title") or "")
            # Hand-picked events skip the title filters ("AJ Lee & Blue Summit" isn't a summit)
            picked = _get_event_highlight(dict(e, name=name, venue=e.get("venue") or vname, _source_venue=vname,
                                               _time=ev_time), highlights)
            if not picked and (FIXTURE_TITLE_RE.search(name) or any(t in name.lower() for t in SKIP_TITLES)):
                continue
            if _is_standing(e, ev_date) and not picked:
                continue
            if not picked and (SKIP_TITLE_RE.search(name) or DEAL_TITLE_RE.search(name)):
                continue
            if re.search(r"(?i)\b(?:closed|closure|canceled|cancelled|postponed)\b", name):
                continue
            if re.search(r"(?i)\bsold[ -]?out\b", f"{name} {e.get('price') or ''}"):
                sold_out.add((ev_time.replace(second=0, microsecond=0), _room_key(e.get("venue") or vname)))
                continue

            ev = dict(e)
            ev["name"] = name
            ev["_time"] = ev_time
            ev["_source_venue"] = vname
            ev["venue"] = e.get("venue") or vname
            ev["_city"] = ev_city
            ev["_highlight"] = _get_event_highlight(ev, highlights)
            ev["_weekly"] = len(repeat_dates[_repeat_key(e, vname)]) >= WEEKLY_REPEATS
            if ev["_highlight"] and ev["_highlight"].get("run"):
                runs[ev["_highlight"]["id"]].append(ev)  # listed once under "Running all week"
                continue
            raw_events_by_day[ev_date].append(ev)

    def score(e):
        s = 0
        if e.get("_highlight"):
            s += 120
        v_low = f"{e.get('venue')} {e.get('_source_venue')}".lower()
        if any(mv in v_low for mv in MAJOR_VENUES):
            s += 40
        if e.get("_highlight") and any(bv in v_low for bv in BIG_VENUES):
            s += 25
        if _is_event_free(e):
            s += 15
        # Library book groups / craft hours are free but rarely Reddit-worthy unless curated
        if ("public library" in v_low or "city hall" in v_low) and not e.get("_highlight"):
            s -= 40
        if not e.get("_highlight"):
            if e.get("_weekly"):
                s -= 35
            if LOW_KEY_RE.search(e.get("name") or ""):
                s -= 25
        if e.get("price"):
            s += 10
        if _time(e):
            s += 10
        # Deprioritize aggregator duplicates or missing times
        wk = weekend or (mode == "range" and e["_time"].weekday() >= 5)
        if not _time(e):
            s -= 15
        # Weekday post is for after work: daytime talks/matinees only fill gaps.
        # On weekends daytime is prime time; only very early listings sink.
        elif not wk and e["_time"].hour < 17:
            s -= 60
        elif wk and e["_time"].hour < 9:
            s -= 30
        elif wk and e["_time"].hour >= 17:
            s += 10  # the night out is the main event
        src = (e.get("_source_venue") or "").lower()
        if src in ("ticketmaster", "seatgeek", "eventschaser"):
            s -= 5
        return s

    def _venue_key(e):
        v = _venue(e).lower()
        v = re.split(r"\s+[—–-]\s+", v)[0]
        v = re.sub(r"^the\s+|\s+(?:company|co\.?)$", "", v)
        return v.strip()

    def _same_listing(a, b):
        if a["_time"].replace(second=0, microsecond=0) != b["_time"].replace(second=0, microsecond=0):
            return False
        an, bn = a["name"].lower(), b["name"].lower()
        return _venue_key(b) in an or _venue_key(a) in bn

    def _is_trivia(e):
        return bool(re.search(r"(?i)\btrivia\b", e.get("name") or ""))

    # Other listings of the same event: same start minute and same room, or same start minute
    # and same title opening (venue names vary across calendars).
    def _alt_keys(e):
        t = e["_time"].replace(second=0, microsecond=0)
        title = re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", e["name"]).encode("ascii", "ignore").decode().lower())
        return [(t, "room", _room_key(e["venue"])), (t, "title", title[:12])]

    direct_urls = defaultdict(list)  # alt key -> direct (non-social, non-ticket-platform) links
    all_raw = [e for evs in raw_events_by_day.values() for e in evs] + [e for evs in runs.values() for e in evs]
    for e in all_raw:
        u = e.get("url") or ""
        if u.startswith("http") and not SOCIAL_URL_RE.match(u) and not SECONDARY_URL_RE.match(u):
            # the venue's own calendar first (source "Cambridge Public Library" for a CPL talk)
            own = _room_key(e.get("_source_venue"))[:8] == _room_key(e["venue"])[:8]
            for k in _alt_keys(e):
                direct_urls[k].append((0 if own else 1, u))
    for e in all_raw:
        u = e.get("url") or ""
        social, secondary = SOCIAL_URL_RE.match(u), SECONDARY_URL_RE.match(u)
        if not (social or secondary):
            continue
        alt = min((x for k in _alt_keys(e) for x in direct_urls.get(k, [])), default=(None, None))[1]
        if alt:
            e["url"] = alt
        elif social:
            v_low = f"{e.get('venue')} {e.get('_source_venue')}".lower()
            # venue's events page, else None -> rendered as bold text without a link
            e["url"] = next((pg for k, pg in VENUE_EVENT_PAGES.items() if k in v_low), None)

    picked_by_day_city = {d: {c: [] for c in city_keys} for d in weekdays}

    for d in weekdays:
        day_events = [e for e in raw_events_by_day[d]
                      if (e["_time"].replace(second=0, microsecond=0), _room_key(e["venue"])) not in sold_out]
        if not day_events:
            continue
        # One act can't play two cities the same night: when aggregators put a show somewhere
        # the venue's own calendar doesn't, drop the aggregator-only city.
        head_cities = defaultdict(lambda: defaultdict(bool))
        for e in day_events:
            src = (e.get("_source_venue") or "").lower()
            first_party = not any(a in src for a in AGGREGATOR_SOURCES)
            head_cities[_head_slug(e["name"])][e["_city"]] |= first_party
        def _wrong_city(e):
            cities = head_cities[_head_slug(e["name"])]
            return len(cities) > 1 and not cities[e["_city"]] and any(cities.values())
        day_events = [e for e in day_events if not _wrong_city(e)]
        day_heads = set()
        w_freq = title_word_freq(day_events)
        merged_day = _merge_duplicates(day_events, w_freq)
        # The merged listing may carry another calendar's title; keep the hand pick on it either way.
        hl_by_key = {k: e["_highlight"] for e in day_events if e.get("_highlight") for k in _alt_keys(e)}
        for e in merged_day:
            if not e.get("_highlight"):
                e["_highlight"] = next((hl_by_key[k] for k in _alt_keys(e) if k in hl_by_key), None)

        # Group by city
        city_pools = {c: [] for c in city_keys}
        for e in merged_day:
            c = e.get("_city") or _event_city(e.get("venue"), e.get("_source_venue"), e)
            if c in city_pools:
                city_pools[c].append(e)

        for c in city_keys:
            evs = city_pools[c]
            # The highlights page takes every hand-picked event first; scored listings only fill what's left.
            evs.sort(key=lambda e: (mode == "range" and not e.get("_highlight"), -score(e), e["_time"]))
            day_picked = []
            seen_heads = day_heads
            seen_venue = Counter()

            cap = CITY_POST_PICKS if city else (WEEKEND_PER_CITY if weekend else CITY_CAPS[c])

            def _dup_of_picked(e, slug):
                # same headliner ("andreagibson" / "andreagibsonslov"), or a reworded title
                if slug and any(slug == h or (min(len(slug), len(h)) >= 8 and (slug.startswith(h) or h.startswith(slug)))
                                for h in seen_heads):
                    return True
                return any(_similar_titles(e["name"], p["name"]) for p in day_picked)

            n_curated = sum(1 for e in evs if e.get("_highlight"))
            if mode == "range":
                cap = max(cap, n_curated)  # every hand-picked event makes the highlights page

            def _room_for(e):
                if mode == "range" and n_curated >= BASE_PICKS and not e.get("_highlight"):
                    return False  # a hand-picked day: no automatic filler
                if weekend or city or mode == "range":  # fill to the cap on score, but not with filler
                    return len(day_picked) < cap and (len(day_picked) < SURE_PICKS or score(e) >= MIN_SCORE
                                                      or (mode == "range" and bool(e.get("_highlight"))))
                return len(day_picked) < BASE_PICKS or (len(day_picked) < cap and e.get("_highlight"))

            # First pass: try strictly 1 event per venue and unique headliner
            for e in evs:
                if len(day_picked) >= cap:
                    break
                if not _room_for(e):
                    continue
                slug = _head_slug(e["name"])
                v_clean = _venue_key(e)
                if _dup_of_picked(e, slug):
                    continue
                if seen_venue[v_clean] >= 1 and not (mode == "range" and e.get("_highlight")):
                    continue
                if _is_trivia(e) and any(_is_trivia(p) for p in day_picked):
                    continue
                if any(_same_listing(e, p) for p in day_picked):
                    continue

                if slug:
                    seen_heads.add(slug)
                seen_venue[v_clean] += 1
                day_picked.append(e)

            # Second pass: if slots remain, allow up to 2 per venue if different headliner
            if len(day_picked) < cap:
                for e in evs:
                    if len(day_picked) >= cap:
                        break
                    if not _room_for(e):
                        continue
                    slug = _head_slug(e["name"])
                    v_clean = _venue_key(e)
                    if e in day_picked:
                        continue
                    if _is_trivia(e) and any(_is_trivia(p) for p in day_picked):
                        continue
                    if any(_same_listing(e, p) for p in day_picked):
                        continue
                    if _dup_of_picked(e, slug):
                        continue
                    if seen_venue[v_clean] >= 2 and not (mode == "range" and e.get("_highlight")):
                        continue  # (the highlights page keeps every hand-picked event at a venue)
                    if slug:
                        seen_heads.add(slug)
                    seen_venue[v_clean] += 1
                    day_picked.append(e)

            picked_by_day_city[d][c] = day_picked  # pick order ~ rank; trimmed to fit, then time-sorted

    # Venue stock text ("Sally's is a friendly neighborhood bar...") repeats across a venue's
    # different events, so it says nothing about any one of them: no blurb from it.
    desc_names = defaultdict(set)
    for evs in raw_events_by_day.values():
        for x in evs:
            dd = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", x.get("description") or ""))).strip()
            if dd:
                desc_names[dd].add(frozenset(_title_words(x["name"])))
    boilerplate = frozenset(dd for dd, names in desc_names.items() if len(names) > 1)
    if picks_only:
        return {"days": picked_by_day_city, "runs": dict(runs), "boilerplate": boilerplate}

    def _render(caps):
        # Format Markdown
        fri = weekdays[-1]
        span = f"{mon.strftime('%b %-d')}–{fri.strftime('%-d') if fri.month == mon.month else fri.strftime('%b %-d')}"
        if city:
            title = (f"Things to do in {CITY_NAMES[city]} this weekend ({span})" if weekend else
                     f"Things to do in {CITY_NAMES[city]} this week ({span})")
        elif weekend:
            title = f"Things to do in Boston, Cambridge & Somerville this weekend ({span}) · Weekend Guide"
        else:
            title = f"Things to do in Boston, Cambridge & Somerville this week ({span}) · Weekday Guide"

        city_display = {
            "boston": "🏙️ BOSTON",
            "cambridge": "🎓 CAMBRIDGE",
            "somerville": "🎨 SOMERVILLE",
        }

        if city:
            name = CITY_NAMES[city]
            out = [
                f"Hey {name}! Here's what's happening **in {name}** from **{mon.strftime('%A %b %-d')} through "
                f"{fri.strftime('%A %b %-d')}**.",
                "",
            ]
        elif weekend:
            out = [
                f"Hi Boston! Here are up to {max(caps.values())} things to do each day for **Friday {mon.strftime('%b %-d')} through "
                f"Sunday {fri.strftime('%b %-d')}**, broken down by city (**Boston**, **Cambridge**, and **Somerville**).",
                "",
                "Concerts, comedy, markets, museum days, 35mm films and more for the weekend. "
                "Add anything else happening below!",
                "",
            ]
        else:
            out = [
                f"Hi Boston! Here are 5–9 curated things to do each day for **Monday {mon.strftime('%b %-d')} through "
                f"{fri.strftime('%A %b %-d')}**, broken down by city (**Boston**, **Cambridge**, and **Somerville**).",
                "",
                "Whether you're looking for live music, comedy, 35mm films, pub trivia, or free museum nights after work, "
                "here are the top picks for the week! Add anything else happening below.",
                "",
            ]

        news = whats_new(mon)
        if city:
            out += [f"Visit [**wickedbostonevents.com**]({SITE}) for a full list of events"
                    + (" - here are some updates this week:" if news else "."), ""]
            if news:
                out += [*news, ""]
        elif news:
            out += [f"**New on [wickedbostonevents.com]({SITE}) this week:**", "", *news, ""]
        if city and weekend:
            out += [f"For the top picks across Boston, Cambridge & Somerville this weekend, see "
                    f"[this weekend's post on r/boston]({BOSTON_POST_PLACEHOLDER}).", ""]

        if runs:
            out += ["## 🎭 RUNNING ALL WEEKEND" if weekend else "## 🎭 RUNNING ALL WEEK", ""]
            for evs in sorted(runs.values(), key=lambda v: min(e["_time"] for e in v)):
                evs = sorted(evs, key=lambda e: e["_time"])
                days = sorted({e["_time"].date() for e in evs})
                day_lbl = (days[0].strftime("%a") if len(days) == 1 else
                           f"{days[0].strftime('%a')}–{days[-1].strftime('%a')}")
                e = evs[0]
                price = next((_price(x) for x in evs if _price(x)), "")
                if e.get("_city") not in city_keys:
                    continue
                line = "* " + _link(_clean_title(e["name"]), e.get("url")) + f" @ {_venue(e)} · {day_lbl}"
                line += "".join(f" · {x}" for x in (price, _area(e)) if x)
                note = e["_highlight"].get("note")
                out.append(line + (f"  \n  {note}" if note else ""))
            out.append("")

        for d in weekdays:
            day_heading = f"{'#' if city else '##'} 📅 {d.strftime('%A, %b %-d').upper()}"
            out.append(day_heading)
            out.append("")

            for c in city_keys:
                picks = sorted(picked_by_day_city[d][c][:caps[c]], key=lambda e: e["_time"])
                if not city:
                    out.append(f"### {city_display[c]}")
                if picks:
                    for e in picks:
                        out.append(_city_line(e, boilerplate) if city else _line(e))
                else:
                    out.append("* *Check the calendar for local shows tonight.*")
                out.append("")

        if city:
            out += [f"Curated from 300+ local venue calendars at [**wickedbostonevents.com**]({SITE})."]
            return title, "\n".join(out) + "\n"
        out += [
            "---",
            "",
            "### 🔗 More on Wicked Boston Events",
            f"- **Our picks** for tonight and this weekend: [{SITE}/picks/]({SITE}/picks/)",
            f"- **Full calendar** (filter by neighborhood & T line): [{SITE}]({SITE})",
            f"- **For parents** (kids & family events): [{SITE}/kids-family/]({SITE}/kids-family/)",
            "",
            f"*Curated from 200+ local venue, theatre, museum, and community calendars at **[wickedbostonevents.com]({SITE})** (ad-free & independent).*",
        ]
        return title, "\n".join(out) + "\n"

    # Use the extra slots only as far as Reddit's limit allows: trim the lowest-ranked
    # curated extras (largest city first) until the body fits.
    if city:
        caps = {city: CITY_POST_PICKS}
    elif weekend:
        caps = {c: WEEKEND_PER_CITY for c in city_keys}
    else:
        caps = dict(CITY_CAPS)
    title, body = _render(caps)
    while len(body) > SIZE_TARGET and any(v > BASE_PICKS for v in caps.values()):
        c = max(caps, key=lambda k: caps[k])
        caps[c] -= 1
        title, body = _render(caps)
    social = re.findall(r"\]\((https?://[^)\s]+)\)", body)
    assert not any(SOCIAL_URL_RE.match(u) for u in social), "social-network link left in post"
    assert len(body) <= REDDIT_LIMIT, f"post is {len(body):,} chars, over Reddit's {REDDIT_LIMIT:,}"
    if with_unnoted:  # picks in the post with no highlights.json note, for the posting page
        unnoted = [(d, e) for d in weekdays for c in city_keys
                   for e in sorted(picked_by_day_city[d][c][:caps[c]], key=lambda x: x["_time"]) if not e.get("_highlight")]
        return title, body, unnoted
    return title, body


def main():
    argv = sys.argv[1:]
    city = None
    if "--city" in argv:
        i = argv.index("--city")
        city = argv[i + 1].lower()
        del argv[i:i + 2]
        if city not in CITY_NAMES:
            sys.exit(f"--city must be one of {', '.join(CITY_NAMES)}")
    args = [a for a in argv if not a.startswith("--")]
    mode = "weekend" if "--weekend" in argv else "weekday"
    start_arg = args[0] if args else None
    title, body = build_roundup(mode, start_arg, city=city)
    first = roundup_days(mode, start_arg)[0]
    out_dir = os.path.join(ROOT, "reddit")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"{mode}{'-' + city if city else ''}-roundup-{first.isoformat()}.md")

    with open(out_file, "w", encoding="utf-8") as f:
        f.write(f"<!-- Title: {title} -->\n\n{body}")

    print(f"Title: {title}")
    print(f"Saved: {out_file} ({len(body):,} characters)")

    # The same post, as the body of the weekly email (email/<name>.html)
    from reddit_to_email import report as write_email_version
    write_email_version(out_file)


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------------------------
# Hidden posting pages (roundup/weekday/, roundup/weekend/), rebuilt by every daily build.
# noindex + robots.txt Disallow + not in the sitemap: they're tools for posting, not site pages.

SUBREDDITS = (  # (name, who it's for)
    ("boston", "the main city sub"),
    ("CambridgeMA", "Cambridge"),
    ("Somerville", "Somerville"),
    ("BostonSocialClub", "people looking for things to do and company"),
)


def _md_inline(text):
    from html import escape as esc
    t = esc(text, quote=False)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{esc(m.group(2))}" target="_blank" rel="noopener">{m.group(1)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def markdown_to_html(md):
    """The small Markdown subset the roundup uses: ##/### headings, * and - bullets with an
    indented second line, ---, paragraphs, links, bold and italics."""
    out, in_list = [], False
    for line in md.split("\n"):
        if line.startswith("  ") and in_list and line.strip():
            out[-1] = out[-1][:-5] + "<br>" + _md_inline(line.strip()) + "</li>"
            continue
        is_item = line.startswith(("* ", "- "))
        if in_list and not is_item:
            out.append("</ul>")
            in_list = False
        if is_item:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_md_inline(line[2:].rstrip())}</li>")
        elif line.startswith("### "):
            out.append(f"<h3>{_md_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            out.append(f"<h2>{_md_inline(line[3:])}</h2>")
        elif line.strip() == "---":
            out.append("<hr>")
        elif line.strip():
            out.append(f"<p>{_md_inline(line.strip())}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


# The posting pages: (directory under roundup/, mode, city, heading, subreddits to post it to)
ROUNDUP_PAGES = (
    ("weekday", "weekday", None, "Weekday Reddit roundup", None),
    ("weekend", "weekend", None, "Weekend Reddit roundup", ("boston", "BostonSocialClub")),
    ("weekend-cambridge", "weekend", "cambridge", "Cambridge weekend roundup", ("CambridgeMA",)),
    ("weekend-somerville", "weekend", "somerville", "Somerville weekend roundup", ("Somerville",)),
)


def render_roundup_page(mode, title, body, built_at=None, page=None, unnoted=None):
    from html import escape as esc
    from urllib.parse import quote
    slug, _, _, heading, only_subs = next((r for r in ROUNDUP_PAGES if r[0] == (page or mode)), ROUNDUP_PAGES[0])
    others = " · ".join(f'<a href="../{r[0]}/">{esc(r[3].replace(" Reddit roundup", "").replace(" roundup", ""))}</a>'
                        for r in ROUNDUP_PAGES if r[0] != slug)
    days = roundup_days(mode)
    span = f"{days[0].strftime('%a %b %-d')} – {days[-1].strftime('%a %b %-d')}"
    link_field = "" if BOSTON_POST_PLACEHOLDER not in body else f"""
  <div class="field">
    <label class="label" for="bostonLink">Your main post's link</label>
    <input id="bostonLink" type="url" placeholder="https://www.reddit.com/r/boston/comments/…" autocomplete="off">
    <p class="muted" style="margin:0">Post the main roundup first (r/boston, r/BostonSocialClub…), then paste its link here; the copied post uses it. Until then the post links to a placeholder.</p>
  </div>"""
    built = (built_at or datetime.now(EASTERN)).strftime("%a %b %-d, %-I:%M %p")
    subs = "\n".join(
        f'      <li><a class="sub" href="https://old.reddit.com/r/{n}/submit?selftext=true&amp;title={esc(quote(title))}" '
        f'target="_blank" rel="noopener">Post to r/{n}</a> <span class="muted">{esc(why)} · '
        f'<a href="https://www.reddit.com/r/{n}/about/rules" target="_blank" rel="noopener">rules</a></span></li>'
        for n, why in SUBREDDITS if not only_subs or n in only_subs)
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<title>{esc(heading)}</title>
<style>
:root{{--bg:#f6f7f9;--panel:#fff;--fg:#1c2230;--muted:#5d6676;--line:#dde1e8;--accent:#c2410c;--accent-fg:#fff;--code:#f0f2f5;color-scheme:light}}
@media (prefers-color-scheme:dark){{:root{{--bg:#12151b;--panel:#1a1e26;--fg:#e6e9ef;--muted:#9aa3b2;--line:#2c323d;--accent:#fb923c;--accent-fg:#1a1006;--code:#151920;color-scheme:dark}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,-apple-system,sans-serif}}
.wrap{{max-width:820px;margin:0 auto;padding:28px 16px 64px;display:grid;gap:18px}}
.eyebrow{{font-size:12px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}}
h1{{font:600 clamp(22px,4vw,30px)/1.2 Georgia,serif;margin:6px 0 0}}
.row{{display:flex;flex-wrap:wrap;gap:10px;align-items:center}}
.field{{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px;display:grid;gap:8px;min-width:0}}
.label{{font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}}
.titletext{{font-weight:600;overflow-wrap:anywhere}}
button{{font:600 14px/1 inherit;font-family:inherit;border-radius:6px;padding:10px 14px;cursor:pointer;border:1px solid var(--line);background:var(--panel);color:var(--fg)}}
button.primary{{background:var(--accent);border-color:var(--accent);color:var(--accent-fg)}}
.muted,.status{{color:var(--muted);font-size:13px}}
.subs{{list-style:none;margin:0;padding:0;display:grid;gap:8px}}
a{{color:var(--accent)}}
a.sub{{font-weight:600}}
.tabs{{display:flex;gap:4px;border-bottom:1px solid var(--line)}}
.tab{{border:0;border-bottom:2px solid transparent;border-radius:0;background:none;color:var(--muted)}}
.tab[aria-selected="true"]{{color:var(--fg);border-bottom-color:var(--accent)}}
input[type=url]{{width:100%;font:14px/1.4 inherit;font-family:inherit;padding:9px 10px;border:1px solid var(--line);border-radius:6px;background:var(--code);color:var(--fg)}}
textarea{{width:100%;min-height:60vh;font:13px/1.5 ui-monospace,Menlo,monospace;background:var(--code);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:12px}}
.preview{{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:4px 18px 18px;overflow-wrap:anywhere}}
.preview h2{{font:600 18px/1.3 Georgia,serif;margin:24px 0 6px}}
.preview h3{{font-size:13px;letter-spacing:.06em;color:var(--muted);margin:14px 0 4px}}
.preview ul{{padding-left:20px;margin:4px 0}} .preview li{{margin:5px 0}}
[hidden]{{display:none!important}}
</style>
</head><body>
<div class="wrap">
  <header>
    <div class="eyebrow">{esc(span)} · rebuilt {esc(built)} · also: {others}</div>
    <h1>{esc(heading)}</h1>
  </header>
  <div class="field">
    <div class="label">Post title</div>
    <div class="titletext" id="t">{esc(title)}</div>
    <div class="row"><button id="copyTitle">Copy title</button></div>
  </div>
{link_field}
  <div class="row">
    <button class="primary" id="copyBody">Copy post body (Markdown)</button>
    <span class="status" id="status" role="status"></span>
    <span class="status">{len(body):,} of 40,000 characters</span>
  </div>
  <div class="field">
    <div class="label">Where to post</div>
    <ul class="subs">
{subs}
    </ul>
    <p class="muted" style="margin:0">Each link opens old Reddit's text-post form with the title filled in; paste the body (old Reddit takes Markdown as is). On new Reddit, switch the editor to Markdown mode first. Check each sub's rules on self-promotion, and space posts out rather than cross-posting all at once.</p>
  </div>
{_unnoted_html(unnoted, body)}
  <div class="tabs" role="tablist">
    <button class="tab" role="tab" id="tabPrev" aria-selected="true">Preview</button>
    <button class="tab" role="tab" id="tabMd" aria-selected="false">Markdown</button>
  </div>
  <div class="preview" id="preview">
{markdown_to_html(body)}
  </div>
  <textarea id="md" spellcheck="false" hidden>{esc(body)}</textarea>
</div>
<script>
const ta = document.getElementById('md'), pv = document.getElementById('preview'), status = document.getElementById('status');
async function copy(text, label, fallback) {{
  try {{ await navigator.clipboard.writeText(text); status.textContent = label + ' copied'; }}
  catch (e) {{ if (fallback) {{ showMd(); ta.focus(); ta.select(); }} status.textContent = 'Copy was blocked: select the text and press Ctrl/Cmd+C.'; }}
}}
const PLACEHOLDER = {json.dumps(BOSTON_POST_PLACEHOLDER)}, original = ta.value, linkIn = document.getElementById('bostonLink');
const LINK_KEY = 'roundup-boston-link-{days[0].isoformat()}';
function applyLink() {{
  const v = (linkIn && linkIn.value.trim()) || '';
  const url = /^https:\/\/(www\.|old\.)?reddit\.com\//.test(v) ? v : PLACEHOLDER;
  const sub = (url.match(/reddit\.com\/r\/([A-Za-z0-9_]+)/) || [])[1] || 'boston';
  ta.value = original.split(PLACEHOLDER).join(url).split("post on r/boston](").join(`post on r/${{sub}}](`);
  pv.querySelectorAll('a[data-ph]').forEach(a => {{ a.href = url; a.textContent = a.textContent.replace(/post on r\/\w+/, 'post on r/' + sub); }});
  try {{ if (linkIn) localStorage.setItem(LINK_KEY, v); }} catch (e) {{}}
}}
pv.querySelectorAll('a').forEach(a => {{ if (a.getAttribute('href') === PLACEHOLDER) a.setAttribute('data-ph', ''); }});
if (linkIn) {{
  try {{ linkIn.value = localStorage.getItem(LINK_KEY) || ''; }} catch (e) {{}}
  linkIn.addEventListener('input', applyLink);
  applyLink();
}}
document.getElementById('copyBody').onclick = () => copy(ta.value, 'Post body', true);
document.getElementById('copyTitle').onclick = () => copy(document.getElementById('t').textContent, 'Title', false);
const tp = document.getElementById('tabPrev'), tm = document.getElementById('tabMd');
function showMd() {{ ta.hidden = false; pv.hidden = true; tm.setAttribute('aria-selected', 'true'); tp.setAttribute('aria-selected', 'false'); }}
function showPv() {{ ta.hidden = true; pv.hidden = false; tp.setAttribute('aria-selected', 'true'); tm.setAttribute('aria-selected', 'false'); }}
tm.onclick = showMd; tp.onclick = showPv;
</script>
</body></html>
"""


def _unnoted_html(unnoted, body):
    """A fold listing the post's picks that have no hand-written note yet (add them to highlights.json)."""
    from html import escape as esc
    if not unnoted:
        return ""
    total = body.count("\n* ") + body.startswith("* ")
    rows = "\n".join(f'      <li>{esc(d.strftime("%a %b %-d"))} · {esc(_clean_title(e["name"]))} '
                     f'<span class="muted">@ {esc(_venue(e))}</span></li>' for d, e in unnoted)
    return f"""  <details class="field">
    <summary class="label" style="cursor:pointer">{len(unnoted)} of ~{total} picks have no note yet</summary>
    <p class="muted" style="margin:0">Blurbs come only from highlights.json. Add a note for any of these (or ask Claude to draft them) and the next build includes it.</p>
    <ul class="muted" style="margin:0;padding-left:18px">
{rows}
    </ul>
  </details>"""


def write_roundup_pages(base_dir):
    """Write each posting page in ROUNDUP_PAGES as roundup/<slug>/index.html under base_dir."""
    for slug, mode, city, _, _ in ROUNDUP_PAGES:
        title, body, unnoted = build_roundup(mode, city=city, with_unnoted=True)
        d = os.path.join(base_dir, "roundup", slug)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(render_roundup_page(mode, title, body, page=slug, unnoted=unnoted))
        print(f"wrote roundup/{slug}/: {title} ({len(body):,} chars)")
