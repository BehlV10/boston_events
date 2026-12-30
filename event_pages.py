"""One page per event, for Google's event results: /e/<slug>/.

Google's event search experience only uses pages about a single event (a "leaf page" with its own
URL and Event markup); it ignores Event markup on list pages like the calendar and the hubs. These
pages exist mainly for search: the calendar's cards still link straight to each event's own listing,
so a click on the site never gains a step. Someone who finds an event on Google lands here, sees the
date, place and price, and goes on to the organizer's page with one button.

- One page per series: a show that repeats at the same venue is one page listing its upcoming dates,
  with one Event item per date. The URL comes from the name and venue only, so it stays the same from
  day to day and keeps what it has earned in search.
- Built from the same deduplicated events as the hubs (server._hub_events), so a page never says more
  than a card does, and each one tells the reader to check the organizer's page before going.
- Past dates drop off at the next build, and a series with no dates left in the window loses its page
  (and its sitemap entry), so Google stops showing it.
- What the organizer's page doesn't have: the nearest T stations, a map, what else is on around it that day and the
  act's other dates (class Around). A page without a photo opens with the map.
- Share sends the organizer's own link: it has the tickets and stays right when a time changes. Only when that link
  isn't about this one event (a venue's calendar, a search) does it send this page (own_link).
- Size: Cloudflare Pages takes up to 20,000 files per deploy; pages are made for the next WINDOW_DAYS
  days, nearest first, at most MAX_PAGES. Nothing on them changes by the hour, so a deploy only uploads
  pages whose event, or evening, changed.

Day pages (/e/ and /e/<date>/) list every event page by date, so crawlers reach each one by links as
well as through the sitemap. They are noindex: the calendar and the hubs are meant to rank for
"events today" searches.
"""
import calendar
import collections
import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote, quote_plus, urlparse

import hub_theme
import seo
import sitemaps
from newsletter import newsletter_signup_html
from scrapers import EASTERN

SLUG = "e"
SITE_NAME = "Wicked Boston Events"
WINDOW_DAYS = 60
MAX_PAGES = 8000
MAX_DATES = 12          # dates listed (and marked up) on one page
_SKIP_CATEGORIES = ("services", "dance class")
NEARBY_MILES = 0.6           # about a 15 minute walk
STATION_MILES = 0.75
# scripts/update_mbta_stations.py: [name, "Red,Orange,...", lat, lng] per station
STATIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mbta_stations.json")
NEW_URLS_FILE = os.path.join(".cache", "indexnow_new_urls.txt")


def _title(e):
    return (e.get("title") or e.get("name") or "").strip()


def _venue(e):
    return (e.get("venue") or e.get("_source_venue") or "").strip()


def _link(e):
    return (e.get("url") or e.get("link") or "").strip()


def _image(e):
    return e.get("img") or e.get("image") or e.get("page_image") or ""


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _slugify(text, limit):
    s = (text or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-")


def series_key(e):
    return (_norm(_title(e)), _norm(_venue(e)))


def event_slug(e):
    """Stable URL slug from the event's name and venue, with a short hash so two series never collide."""
    name, venue = series_key(e)
    digest = hashlib.sha1(f"{name}|{venue}".encode("utf-8")).hexdigest()[:6]
    parts = [_slugify(_title(e), 60) or "event"]
    vslug = _slugify(_venue(e), 30)
    if vslug and vslug not in parts[0]:
        parts.append(vslug)
    parts.append(digest)
    return "-".join(parts)


def _start(e):
    t = e.get("_time")
    if not isinstance(t, datetime):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=EASTERN)).astimezone(EASTERN)


def tag_pages(events, pages):
    """Mark each event with its page's slug, so the guides' details panel can fetch its picture and description."""
    slugs, links = {series_key(p["events"][0]): slug for slug, p in pages.items()}, link_counts(pages)
    for e in events:
        slug = slugs.get(series_key(e))
        if slug:
            e["_page_slug"] = slug
            e["_share_page"] = not own_link(_link(e), links)


def event_page_index(events, now=None, window_days=WINDOW_DAYS, max_pages=MAX_PAGES):
    """{slug: {"slug", "events": [...]}} for events in the next window_days, nearest series first.
    `events` is the hubs' deduplicated list. Skips movie showtimes, classes and services."""
    from template import over_at

    now = now or datetime.now(EASTERN)
    end = now + timedelta(days=window_days)
    rows = []
    for e in events:
        t = _start(e)
        if not t or t > end or over_at({**e, "_time": t}) <= now:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES:
            continue
        if not _title(e) or not (e.get("url") or e.get("link")):
            continue
        rows.append((t, e))
    rows.sort(key=lambda r: r[0])
    out, by_key = {}, {}
    for _t, e in rows:
        key = series_key(e)
        page = by_key.get(key)
        if page is None:
            if len(out) >= max_pages:
                continue
            slug = event_slug(e)
            page = by_key[key] = out[slug] = {"slug": slug, "events": []}
        if len(page["events"]) < MAX_DATES:
            page["events"].append(e)
    return out


def _timed(e):
    from template import date_only_listing

    t = _start(e)
    return not date_only_listing(e) and bool(t.hour or t.minute)


def _when(e):
    t = _start(e)
    if not _timed(e):
        return t.strftime("%a, %b %-d") + " · time TBA"
    return t.strftime("%a, %b %-d · %-I:%M %p").replace(":00 ", " ")


def _end_time(e):
    """When it ends, if we believe the source and it fits one evening."""
    from template import trusted_end

    if not _timed(e):
        return None
    end = trusted_end(e) or trusted_end(dict(e, end=e.get("ends_at")))
    if end and end.hour == 23 and end.minute >= 50:
        return None  # 11:55 PM is a calendar's way of staying on one day: the band may play until 2
    return end if end and timedelta(minutes=30) <= end - _start(e) <= timedelta(hours=14) else None


def _clock(t):
    return t.strftime("%-I:%M %p").replace(":00 ", " ")


def _when_to_end(e):
    """"Mon, Dec 21 · 10 PM – 11:55 PM", or as _when when there is no end time."""
    end = _end_time(e)
    return _when(e) + (f" – {_clock(end)}" if end else "")


def _miles(a, b):
    r = math.pi / 180
    x = (b[1] - a[1]) * r * math.cos((a[0] + b[0]) / 2 * r)
    return math.hypot(x, (b[0] - a[0]) * r) * 3959


def _walk_min(miles):
    """Minutes on foot: streets run about a quarter longer than the straight line, at 3 mph."""
    return max(1, round(miles * 1.25 * 20))


def _pin(e):
    """(lat, lng) good enough to measure walks from, or None: a building, not a neighborhood ("Harvard Square") or
    coordinates cut to two decimals."""
    from venues_geo import _native_point, resolve_event_geo

    geo = resolve_event_geo(e)
    if not geo or (not re.search(r"\d", geo.get("address") or "") and not _native_point(e)):
        return None
    if all(abs(v * 100 - round(v * 100)) < 1e-6 for v in (geo["lat"], geo["lng"])):
        return None
    return geo["lat"], geo["lng"]


def _genre(e):
    import genre_hubs
    from scrapers import MUSIC_GENRES

    if e.get("category") not in ("music", "clubbing", "classical"):
        return None
    g = e.get("music_genre") or genre_hubs.genre(e)
    return g if g in MUSIC_GENRES else None


_stations = None


def stations_near(pin, limit=2):
    """[(station, [lines], minutes on foot)] for the closest T stations. A station with only Commuter Rail is listed
    when no subway or Silver Line station is in walking distance."""
    global _stations
    if _stations is None:
        try:
            with open(STATIONS_FILE, encoding="utf-8") as f:
                _stations = [(name, lines.split(","), lat, lng) for name, lines, lat, lng in json.load(f)]
        except (OSError, ValueError):
            _stations = []
    if not pin:
        return []
    near = sorted((_miles(pin, (lat, lng)), name, lines) for name, lines, lat, lng in _stations)
    near = [x for x in near if x[0] <= STATION_MILES]
    rapid = [x for x in near if x[2] != ["Commuter Rail"]]
    return [(name, lines, _walk_min(d)) for d, name, lines in (rapid or near[:1])[:limit]]


def link_counts(pages):
    """How many different series each outgoing link serves: a link two series share is a calendar."""
    return collections.Counter(u for p in pages.values() for u in {_link(e) for e in p["events"]})


def own_link(url, links=None):
    """True when an organizer's link is about this one event, so it's the one to share."""
    from template import _is_generic_link

    if not url or (links and links[url] > 1):
        return False
    u = urlparse(url)
    if re.search(r"(?:id|event|showing)[=-]\w*\d{3}", f"{u.query}#{u.fragment}", re.I):
        return True  # one event inside a calendar page: sonyhall.com/shows/?eid=TWL1484845
    if _is_generic_link(url) or u.path.startswith("/calendar/ical/"):
        return False
    return not ("google." in u.netloc and "/search" in u.path) and not re.search(
        r"^/(?:[\w-]+/)?(?:events?|calendar|shows?|schedule|whats-on|tickets|programs?)/?$", u.path, re.I)


# Words that make a night, not an act: a title of only these is on in every other bar.
_FORMAT_WORDS = set("""a an and at the of in on for to with by live music show shows night nights nite open mic stage jam session
    sessions karaoke trivia quiz bingo comedy standup stand up improv jazz blues rock pop latin salsa dj djs dance dancing party
    brunch happy hour concert band bands trio quartet quintet duo group orchestra ensemble late early set sets weekly monthly
    monday tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays fridays saturdays sundays
    new year years eve nye day holiday christmas special free boston city cambridge somerville presents
    all star stars best mixer social showcase irish trad traditional acoustic musical evening disco burlesque drag guestlist merry xmas""".split())


def act_name(e):
    """Who is playing, from the start of a music, comedy or theater title ("Jr Mack Band" from "Jr Mack Band | Late
    Set"), or "" when the title only names a kind of night."""
    if e.get("category") not in ("music", "clubbing", "classical", "comedy", "theater", "stage"):
        return ""
    head = re.split(r"\s*[|:–—(\[]\s*|\s+-\s+|\s+(?:w/|with|feat\.?|ft\.?|featuring|at|live at|presents)\s+", _title(e), maxsplit=1, flags=re.I)[0]
    words = _norm(head).split()
    own = [w for w in words if w not in _FORMAT_WORDS and not w.isdigit()]
    return head if len(words) >= 2 and sum(map(len, own)) >= 5 else ""


class Around:
    """What else is on around each event, from the events that have pages."""

    def __init__(self, pages, now=None):
        from scrapers import category_bucket

        self.links = link_counts(pages)
        self.by_day, self.by_venue, self.by_act = (collections.defaultdict(list) for _ in range(3))
        streets = collections.defaultdict(collections.Counter)
        for slug, p in pages.items():
            for e in p["events"]:
                venue, street = _venue(e), _street(e)
                if street:
                    streets[_norm(venue)][street] += 1
                if not venue:
                    continue
                row = {"e": e, "slug": slug, "t": _start(e), "pin": _pin(e), "venue": venue, "vkey": _norm(venue),
                       "name": _title(e), "bucket": category_bucket(e.get("category")),
                       "kids": e.get("category") in ("family", "kids"), "timed": _timed(e)}
                self.by_day[_start(e).date()].append(row)
                self.by_venue[row["vkey"]].append(row)
                act = act_name(e)
                if act:
                    self.by_act[_norm(act)].append(row)
        self.streets = {v: c.most_common(1)[0][0] for v, c in streets.items() if len(c) == 1 or c.most_common(1)[0][1] >= 2}
        for rows in [r for d in (self.by_day, self.by_venue, self.by_act) for r in d.values()]:
            rows.sort(key=lambda r: (r["t"], r["name"].lower(), r["slug"]))

    def street(self, venue):
        return self.streets.get(_norm(venue), "")

    def at_venue(self, page, venue, limit=5):
        """The next other shows there, one row per show."""
        out, seen = [], {page["slug"]}
        for r in self.by_venue.get(_norm(venue), ()):
            if r["slug"] not in seen and r["t"] >= _start(page["events"][0]) - timedelta(hours=12):
                seen.add(r["slug"])
                out.append(r)
        return out[:limit]

    def more_dates(self, page, venue, limit=4):
        """The same act's next shows in other rooms. A name on at many venues ("Open Stage") is a format, not an act."""
        rows = self.by_act.get(_norm(act_name(page["events"][0]) or ""), ())
        if len({r["vkey"] for r in rows}) > 4:
            return []
        pin, here = _pin(page["events"][0]), set(_norm(venue).split())

        def same_place(r):  # one house under two names: "Beacon Theatre - New York", "Stern Auditorium" at Carnegie Hall
            there = set(r["vkey"].split())
            return here <= there or there <= here or (pin and r["pin"] and _miles(pin, r["pin"]) < 0.06)

        out, seen = [], {page["slug"]}
        for r in rows:
            if r["slug"] not in seen and not same_place(r):
                seen.add(r["slug"])
                out.append(r)
        return out[:limit]

    def that_night(self, page, venue):
        """(before, after, similar): what's a short walk away an hour or more either side, and the same kind of
        event starting around the same time. At most one row per venue in each."""
        e, timed = page["events"][0], _timed(page["events"][0])
        from scrapers import category_bucket

        t, pin, vkey = _start(e), _pin(e), _norm(venue)
        bucket, genre, kids = category_bucket(e.get("category")), _genre(e), e.get("category") in ("family", "kids")
        rows = [dict(r, gap=(r["t"] - t).total_seconds() / 3600, mi=_miles(pin, r["pin"]) if pin and r["pin"] else None)
                for r in self.by_day.get(t.date(), ())
                if r["timed"] and r["slug"] != page["slug"] and r["vkey"] != vkey and r["kids"] == kids]
        end = _end_time(e)
        done = max(1.0, (end - t).total_seconds() / 3600 - 0.25) if end else 1.5
        used, names = set(), {_norm(_title(e))}

        def pick(cands, limit):
            out, venues = [], set()
            for r in cands:
                n = _norm(r["name"])
                if r["slug"] in used or r["vkey"] in venues or n in names:
                    continue
                used.add(r["slug"])
                names.add(n)
                venues.add(r["vkey"])
                out.append(r)
                if len(out) == limit:
                    break
            return out

        close = sorted((r for r in rows if r["mi"] is not None and r["mi"] <= NEARBY_MILES), key=lambda r: (round(r["mi"], 2), r["t"], r["slug"]))
        before = pick([r for r in close if -4 <= r["gap"] <= -1], 3) if timed else []
        after = pick([r for r in close if done <= r["gap"] <= done + 3], 3) if timed else []
        alike = [r for r in rows if r["bucket"] == bucket and (abs(r["gap"]) <= 2 or not timed)]
        same = lambda r: 0 if (genre and _genre(r["e"]) == genre) or (not genre and r["e"].get("category") == e.get("category")) else 1
        similar = pick(sorted(alike, key=lambda r: (same(r), round(r["mi"], 2) if r["mi"] is not None else 99, r["t"], r["slug"])), 4)
        return tuple(sorted(x, key=lambda r: (r["t"], r["slug"])) for x in (before, after, similar))


def _source_name(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _price_line(e):
    from template import _is_event_free

    if _is_event_free(e):
        return "Free"
    return str(e.get("price") or "").strip()[:60]


def _place(e):
    """(Place dict, locality or None, street or "") for an event."""
    from template import CITY_LABELS, _event_city, _ld_locality
    from venues_geo import resolve_event_geo

    geo = resolve_event_geo(e)
    city = _event_city(_venue(e), e.get("_source_venue"), e)
    locality = _ld_locality(CITY_LABELS.get(city, "Boston"), geo)
    address = {"@type": "PostalAddress", "addressRegion": "MA", "addressCountry": "US"}
    if locality:
        address["addressLocality"] = locality
    street = _street(e)
    if street:
        address["streetAddress"] = street
    place = {"@type": "Place", "name": _venue(e) or "Boston area venue", "address": address}
    if geo:
        place["geo"] = {"@type": "GeoCoordinates", "latitude": geo["lat"], "longitude": geo["lng"]}
    return place, locality, street


def _street(e):
    """The numbered street address we hold for an event, the one checked by hand first, or ""."""
    from venues_geo import resolve_event_geo

    for text in ((resolve_event_geo(e) or {}).get("address"), e.get("address")):
        text = re.sub(r"\s+", " ", str(text or "")).strip(" ,")
        if re.match(r"\d", text) and _norm(text.split(",")[0]) != _norm(_venue(e)):
            return re.sub(r"(?:,? (?:MA|Massachusetts))?(?:,? \d{5}(?:-\d{4})?)?(?:, (?:USA|United States))?$", "", text)
    return ""


def _ld_events(page, site_url, path):
    from template import _ld_dates

    items = []
    for e in page["events"]:
        start, end = _ld_dates(e)
        if not start:
            continue
        place, _loc, _street = _place(e)
        canonical = seo.page_url(path, site_url)
        src = seo.schema_url(e.get("url") or e.get("link"))
        img = seo.schema_url(_image(e)) or f"{site_url}/og-image.jpg"
        organizer = {"@type": "Organization", "name": e.get("_source_venue") or _venue(e)}
        if src:
            organizer["url"] = src
        item = {"@context": "https://schema.org", "@type": "Event", "name": _title(e), "startDate": start,
                "eventStatus": "https://schema.org/EventScheduled",
                "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                "location": place, "url": canonical, "offers": seo.event_offer(e, src or canonical),
                "image": [img],
                "organizer": organizer}
        end = end or (_end_time(e) and _end_time(e).isoformat(timespec="seconds"))
        if end:
            item["endDate"] = end
        desc = re.sub(r"\s+", " ", e.get("description") or e.get("about") or "").strip()
        item["description"] = desc[:300] or f"{_title(e)} at {_venue(e)}."
        items.append(item)
    return items


_PAGE_CSS = """
  main { max-width:760px; }
  .crumbs { font-size:13px; color:var(--muted); margin:0 0 14px; }
  .crumbs a { color:var(--muted); }
  h1 { font-size:28px; line-height:1.2; margin:0 0 6px; }
  .where { color:var(--muted); margin:0 0 18px; }
  .ev-hero { width:100%; max-height:360px; object-fit:cover; border-radius:12px; margin:0 0 18px; display:block; }
  .facts { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin:0 0 18px; }
  .facts dt { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin-top:10px; }
  .facts dt:first-child { margin-top:0; }
  .facts dd { margin:2px 0 0; }
  .dates { list-style:none; margin:0; padding:0; }
  .dates li { padding:2px 0; }
  .go { display:inline-block; background:var(--accent); color:#0c0e14; font-weight:700; text-decoration:none;
        padding:12px 20px; border-radius:10px; margin:4px 0 8px; }
  [data-theme="light"] .go { color:#fff; }
  .go:hover { filter:brightness(1.08); }
  .acts { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 20px; }
  .acts .go { margin:0; } .acts .ev-star { margin-left:0; }
  .act { display:inline-flex; align-items:center; min-height:44px; padding:0 18px; border:1px solid var(--border); border-radius:999px;
    background:var(--card); color:var(--fg); font:inherit; font-weight:700; font-size:15px; cursor:pointer; text-decoration:none; }
  .act:hover { border-color:var(--accent); }
  .cal .y { display:none; }
  .cal { position:relative; } .cal summary { list-style:none; } .cal summary::-webkit-details-marker { display:none; }
  .cal div { position:absolute; z-index:5; top:50px; left:0; min-width:190px; background:var(--card); border:1px solid var(--border);
    border-radius:12px; padding:6px; box-shadow:0 12px 34px rgba(0,0,0,.35); }
  .cal div a, .cal div button { display:block; width:100%; box-sizing:border-box; text-align:left; padding:11px 12px; border:0; background:none; color:var(--fg);
    font:inherit; font-size:15px; text-decoration:none; cursor:pointer; border-radius:8px; }
  .cal div a:hover, .cal div button:hover { background:var(--card-hover); }
  .when1 { font-size:17px; font-weight:600; margin:0 0 14px; }
  @media (max-width:520px) { .acts .go { width:100%; box-sizing:border-box; text-align:center; padding:12px; } .acts .act, .acts .ev-star { padding:0 14px; } .cal .x { display:none; } .cal .y { display:inline; } }
  .dates a { color:var(--accent); font-size:14px; margin-left:8px; }
  main h2 { font-size:19px; margin:28px 0 10px; }
  .facts a { color:var(--accent); }
  .sub { display:block; margin-top:4px; } .rt { display:inline-block; padding:0 8px; border-radius:10px; background:#da291c; color:#fff; font-size:12px;
    font-weight:700; line-height:20px; margin-right:4px; } .rOrange { background:#ed8b00; color:#000; } .rGreen { background:#00843d; } .rBlue { background:#003da5; }
  .rSilver { background:#7c878e; color:#000; } .rCommuter { background:#80276c; }
  .ev-map.top { margin:0 0 18px; }
  .ev-map { position:relative; height:240px; max-width:720px; overflow:hidden; border:1px solid var(--border); border-radius:12px; background:var(--card); }
  .ev-map img { position:absolute; max-width:none; } .ev-map > a, .tiles { position:absolute; inset:0; }
  [data-theme="dark"] .tiles, :root:not([data-theme]) .tiles { filter:invert(.92) hue-rotate(180deg) saturate(.6); }
  .ev-map .dot { position:absolute; left:50%; top:50%; width:18px; height:18px; margin:-11px 0 0 -11px; border:3px solid #fff; border-radius:50%; background:#e5383b; box-shadow:0 1px 6px rgba(0,0,0,.6); }
  .ev-map small { position:absolute; right:0; bottom:0; padding:2px 6px; font-size:11px; background:rgba(255,255,255,.85); color:#222; } .ev-map small a { color:#222; }
  .rows { list-style:none; margin:0; padding:0; }
  .rows a { display:flex; gap:12px; align-items:center; padding:10px 0; border-top:1px solid var(--border); color:var(--fg); text-decoration:none; overflow-wrap:anywhere; }
  .rows a > div { min-width:0; }
  .pic { position:relative; flex:none; width:52px; height:52px; border-radius:10px; overflow:hidden; display:flex; align-items:center; justify-content:center;
    background:hsl(var(--h) 55% 55% / .16); color:hsl(var(--h) 70% 72%); }
  [data-theme="light"] .pic { background:hsl(var(--h) 60% 50% / .12); color:hsl(var(--h) 55% 34%); }
  .pic svg { width:22px; height:22px; } .pic img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .chips { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 16px; padding:0; list-style:none; }
  .chips a, .chips span { display:inline-block; padding:5px 12px; border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--fg); font-size:14px; text-decoration:none; }
  .chips a:hover { border-color:var(--accent); }
  .v-about { margin:0 0 6px; } .v-links { margin:0 0 22px; font-size:14px; color:var(--muted); } .v-links a { color:var(--accent); }
  .rows li:first-child a { border-top:0; } .rows a:hover b { color:var(--accent); }
  .rows div span { display:block; font-size:14px; color:var(--muted); }
  .rows-t { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:14px 0 0; }
  .check { font-size:14px; color:var(--muted); margin:0 0 22px; }
  .about { white-space:pre-line; margin:0 0 22px; }
  .v-about { margin:0 0 22px; } .v-links { margin:-14px 0 22px; font-size:14px; color:var(--muted); } .v-links a { color:var(--accent); }
  .more { font-size:14px; }
  .ev-star { display:inline-flex; align-items:center; gap:8px; min-height:44px; padding:0 18px; margin-left:8px; border:1px solid var(--border);
    border-radius:999px; background:var(--card); font-weight:700; font-size:15px; vertical-align:middle; } .ev-star-i { font-size:18px; }
  footer { max-width:760px; margin:0 auto; padding:20px 16px; font-size:13px; color:var(--muted); }
  footer a { color:var(--muted); }
"""


def _shell(site_url, path, title, description, ld_blocks, main_html, depth, image=None, noindex=False, css=""):
    from highlights_page import PAGE_CSS
    from template import _main_hub_nav, build_seo_meta_tags

    meta = build_seo_meta_tags(site_url=site_url, title=title, description=description, path=path,
                               image_url=image or f"{site_url}/og-image.jpg?v=2")
    if noindex:
        meta = meta.replace('content="index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"',
                            'content="noindex, follow"')
    up = "../" * depth
    nav = hub_theme.with_toggle(_main_hub_nav(None)).replace('href="../', f'href="{up}')
    ld = "\n".join('<script type="application/ld+json">' + json.dumps(b, ensure_ascii=False).replace("</", "<\\/")
                   + "</script>" for b in ld_blocks)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ld}
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{hub_theme.TOGGLE_CSS}{_PAGE_CSS}{css}
</style>
</head>
<body>
<header>
  <a class="logo" href="{up}"><span>Wicked</span> Boston Events</a>
{nav}
</header>
<main>
{main_html}
</main>
{newsletter_signup_html(up)}
<footer><a href="{up}">{SITE_NAME}</a> · gathered from 300+ local calendars · <a href="{up}{SLUG}/">Events by date</a></footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def _crumbs(site_url, *trail):
    items = [(SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": f"{site_url}/{p}"}
                                for i, (n, p) in enumerate(items)]}


def _lines_html(lines):
    """Line badges: "Red", "Green B C D", "Commuter Rail"."""
    green = [x[6:] for x in lines if x.startswith("Green-")]
    names = ["Green " + " ".join(green)] if green else []
    names += [x for x in lines if not x.startswith("Green-")]
    names.sort(key=lambda n: ("Red Mattapan Orange Green Blue Silver Commuter".split()).index(n.split()[0]))
    return "".join(f'<span class="rt r{n.split()[0]}">{escape(n)}</span>' for n in names)


# /e/ (a calendar of days) and /e/<date>/ (everything on one day)
_DAY_CSS = """
  main { max-width:1100px; }
  .lead { color:var(--muted); margin:0 0 18px; max-width:640px; }
  .day-nav { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 18px; }
  .day-nav a { display:inline-flex; align-items:center; min-height:44px; box-sizing:border-box; padding:0 16px; border:1px solid var(--border); border-radius:999px;
    background:var(--card); color:var(--fg); font-size:14.5px; font-weight:600; text-decoration:none; }
  .day-nav a:hover { border-color:var(--accent); }
  .jump { position:sticky; top:0; z-index:4; display:flex; gap:8px; margin:0 -16px 8px; padding:10px 16px; overflow-x:auto; scrollbar-width:none;
    background:var(--bg); border-bottom:1px solid var(--border); }
  .jump::-webkit-scrollbar { display:none; }
  .jump a { flex:none; padding:8px 14px; border-radius:999px; background:var(--card); border:1px solid var(--border); color:var(--fg);
    font-size:14px; font-weight:600; text-decoration:none; }
  .jump a:hover { border-color:var(--accent); } .jump small, .part h2 small { color:var(--muted); font-weight:500; font-size:13px; margin-left:4px; }
  .part { scroll-margin-top:64px; } .part h2 { font-size:21px; margin:26px 0 12px; }
  .part .rows { display:grid; gap:10px; grid-template-columns:repeat(auto-fill, minmax(min(100%, 320px), 1fr)); }
  .part .rows li { min-width:0; content-visibility:auto; contain-intrinsic-size:auto 84px; }
  .part .rows a, .part .rows li:first-child a { height:100%; box-sizing:border-box; padding:10px 12px; border:1px solid var(--border); border-radius:12px; background:var(--card); }
  .part .rows a:hover { border-color:var(--accent); background:var(--card-hover); }
  .part .pic { width:64px; height:64px; }
  .part .rows b { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; font-size:15.5px; line-height:1.3; }
  .part .rows div .at { color:var(--accent); font-size:13px; font-weight:700; }
  .part .rows div span:last-child { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .part details { margin-top:10px; } .part summary { list-style:none; }
  .part summary::-webkit-details-marker { display:none; }
  .part details[open] summary { display:none; }
  @media (max-width:520px) { .day-nav { gap:6px; } .day-nav a { padding:0 12px; font-size:14px; } .part .pic { width:52px; height:52px; } .part .rows { gap:8px; } }
  .months { display:grid; gap:20px; grid-template-columns:repeat(auto-fill, minmax(min(100%, 440px), 1fr)); align-items:start; }
  .month { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:16px; }
  .month h2 { margin:0 0 12px; font-size:19px; }
  .grid { display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); gap:4px; list-style:none; margin:0; padding:0; text-align:center; }
  .grid .wd { font-size:12px; font-weight:600; color:var(--muted); padding-bottom:4px; }
  .grid a, .grid .off { display:flex; flex-direction:column; justify-content:center; min-height:52px; border-radius:10px; }
  .grid a { background:color-mix(in srgb, var(--accent) var(--v), var(--card)); color:var(--fg); text-decoration:none; font-weight:700; font-size:16px; line-height:1.2; }
  .grid a:hover, .grid a:focus-visible { outline:2px solid var(--accent); }
  .grid small { font-size:12px; font-weight:500; opacity:.85; }
  .grid .off { color:var(--muted); opacity:.55; }
  @media (max-width:520px) { .month { padding:12px 8px; } }
"""


# Category -> icon and hue of its tile in the lists
_KINDS = {
    "music": ("music", 265), "clubbing": ("moon", 300), "nightlife": ("moon", 300), "party": ("moon", 300),
    "comedy": ("mic", 20), "theater": ("ticket", 345), "film": ("film", 210), "art": ("palette", 40),
    "books": ("book", 160), "talks": ("book", 160), "tech": ("book", 190), "community": ("people", 150),
    "gaming": ("dice", 230), "trivia": ("dice", 230), "fitness": ("ball", 120), "classical": ("music", 265), "sports": ("ball", 120), "outdoors": ("tree", 100), "family": ("balloon", 55),
    "markets": ("bag", 30), "food": ("bag", 30), "dance": ("spark", 320), "dance class": ("spark", 320),
    "experiences": ("spark", 190), "cruises": ("wave", 200),
}
_ICONS = {
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "mic": '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v4M8 21h8"/>',
    "ticket": '<path d="M3 7a2 2 0 0 0 2-2h14a2 2 0 0 0 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 0-2 2H5a2 2 0 0 0-2-2v-3a2 2 0 0 0 0-4z"/><path d="M14 5v2M14 11v2M14 17v2"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    "palette": '<path d="M12 21a9 9 0 1 1 9-9c0 2-1.5 3-3.5 3H15a2 2 0 0 0-1.5 3.3A1.6 1.6 0 0 1 12 21z"/><circle cx="7.5" cy="10.5" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16.5" cy="10.5" r="1"/>',
    "book": '<path d="M4 19V5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2 2 2 0 0 0 2 2h14"/>',
    "people": '<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.5a5 5 0 0 1 5 5.5"/>',
    "dice": '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1"/><circle cx="15" cy="15" r="1"/><circle cx="15" cy="9" r="1"/><circle cx="9" cy="15" r="1"/>',
    "ball": '<circle cx="12" cy="12" r="9"/><path d="M3.5 9h17M3.5 15h17M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "tree": '<path d="M12 3l6 9h-3l4 6H5l4-6H6z"/><path d="M12 18v3"/>',
    "balloon": '<path d="M12 3a6 6 0 0 1 6 6c0 4-3 7-6 7s-6-3-6-7a6 6 0 0 1 6-6z"/><path d="M12 16l-1 2h2l-1-2v5"/>',
    "bag": '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    "wave": '<path d="M3 15c2 0 2-2 4.5-2s2.5 2 4.5 2 2-2 4.5-2 2.5 2 4.5 2M3 19c2 0 2-2 4.5-2s2.5 2 4.5 2 2-2 4.5-2 2.5 2 4.5 2M12 3v9M12 3l5 6h-5"/>',
    "calendar": '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
}
_CAT_LABELS = {"clubbing": "Nightlife", "markets": "Markets & festivals", "food": "Food & drink", "gaming": "Games & trivia",
               "books": "Books", "family": "Kids & family", "art": "Art", "services": "Classes"}


def _pic_html(e):
    """The event's picture, small, over a tile in its category's color and icon."""
    icon, hue = _KINDS.get((e.get("category") or "").lower(), ("calendar", 220))
    src = _image(e)
    img = (f'<img src="{escape(src)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">' if src else "")
    return (f'<span class="pic" style="--h:{hue}" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round">{_ICONS[icon]}</svg>{img}</span>')


# The guide for a kind of event: music genre or category -> page slug
_GUIDES = {"rock_indie": "rock", "folk_trad": "folk", "jazz_blues": "jazz", "electronic": "edm", "classical": "classical", "latin_global": "latin", "music": "music", "comedy": "comedy",
           "theater": "theater", "film": "film", "art": "art", "books": "book", "talks": "talks", "tech": "tech", "family": "kids-family",
           "kids": "kids-family", "markets": "markets-festivals", "food": "food-drink", "dance": "dance", "gaming": "board-games"}
_CITY_GUIDES = {"boston": "Boston", "cambridge": "Cambridge", "somerville": "Somerville"}


def _chips_html(e, prefix):
    """What it is and where, each linking to that guide or neighborhood page."""
    import neighborhood_pages as NP
    from scrapers import MUSIC_GENRES
    from template import _event_city

    cat, genre = (e.get("category") or "").lower(), _genre(e)
    chips = []
    if genre in MUSIC_GENRES:
        guide = _GUIDES.get(genre) or ("music" if cat == "music" else "")
        if guide == "edm":   # feeds call every club night electronic
            import dance_parties
            import edm_hub
            guide = "edm" if edm_hub.is_edm_event(e) else "dance-parties" if cat == "clubbing" or dance_parties.is_dance_party(e) else "music"
        chips.append((f'{MUSIC_GENRES[genre]["icon"]} {MUSIC_GENRES[genre]["label"]}', guide))
    elif cat in _KINDS and cat not in ("other", "community"):
        chips.append((_CAT_LABELS.get(cat) or cat.title(), _GUIDES.get(cat, "")))
    hood = next((s for s in NP.areas_of(e) if NP.area_info(s)), None)
    city = _event_city(_venue(e), e.get("_source_venue"), e)
    if hood:
        chips.append((NP.area_info(hood)["name"], f"neighborhoods/{hood}"))
    if city in _CITY_GUIDES and not (hood and NP.area_info(hood)["name"] == _CITY_GUIDES[city]):
        chips.append((_CITY_GUIDES[city], city))
    return ('<ul class="chips">' + "".join(
        "<li>" + (f'<a href="{prefix}{slug}/">{escape(label)}</a>' if slug else f"<span>{escape(label)}</span>") + "</li>"
        for label, slug in chips) + "</ul>") if chips else ""


def _at_place(venue, place):
    """Whether a listing's venue is the place itself or a room in it ("Main Stage, City Winery Boston"), not one that
    only has its name in it ("AMC Boston Common 19")."""
    def words(text):
        text = re.sub(r"['’]", "", text or "")
        return re.sub(r"\bthe ", "", f"at {_norm(re.sub(r'[,@(:|-]', ' at ', text))} ".replace("at at ", "at "))

    return bool(place) and re.search(rf"\b(?:at|in|of|inside) {re.escape(words(place)[3:])}", words(venue)) is not None


def _venue_html(venue, info):
    """What we know about the place: a line of our own, its site and phone, and wheelchair access."""
    if not info.get("about"):
        return ""
    links = []
    if info.get("website"):
        links.append(f'<a href="{escape(info["website"])}" target="_blank" rel="noopener">Venue website</a>')
    if info.get("phone"):
        links.append(f'<a href="tel:{escape(re.sub(r"[^0-9+]", "", info["phone"]))}">{escape(info["phone"])}</a>')
    access = {"yes": "Wheelchair accessible", "limited": "Limited wheelchair access", "no": "No wheelchair access"}.get(info.get("wheelchair"))
    if access:
        links.append(access)
    return (f'<h2>About {escape(venue)}</h2><p class="v-about">{escape(info["about"])}</p>'
            + (f'<p class="v-links">{" · ".join(links)}</p>' if links else ""))


def _rows_html(rows, day=False, where=False):
    """Other events, each linking to its page here. day: with the date (rows on other days); where: and the venue too."""
    out = []
    for r in rows:
        bits = [_when(r["e"]) if day else _clock(r["t"])]
        if where:
            bits.append(r["venue"])
        if not day:
            bits.append(r["venue"])
            if r.get("mi") is not None and r["mi"] <= 1.2:
                bits.append(f"{_walk_min(r['mi'])} min walk")
        bits.append(_price_line(r["e"]))
        out.append(f'<li><a href="../{r["slug"]}/">{_pic_html(r["e"])}<div><b>{escape(r["name"])}</b>'
                   f'<span>{escape(" · ".join(b for b in bits if b))}</span></div></a></li>')
    return f'<ul class="rows">{"".join(out)}</ul>'


def _calendar_html(e, name, place, url):
    """Google Calendar link and an .ics file (built in the page) for the next date."""
    t = _start(e)
    if _timed(e):
        end = _end_time(e) or t + timedelta(hours=2)
        dates = [x.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") for x in (t, end)]
    else:
        dates = [x.strftime("%Y%m%d") for x in (t, t + timedelta(days=1))]
    google = ("https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + quote_plus(name) + "&dates=" + "/".join(dates)
              + "&details=" + quote_plus(url) + "&location=" + quote_plus(place))
    data = json.dumps([name, *dates, place, url], ensure_ascii=False)
    return (f'<details class="cal"><summary class="act" aria-label="Add to calendar"><span class="x">Add to calendar</span><span class="y">Calendar</span></summary><div><a href="{escape(google)}" target="_blank" rel="noopener">Google Calendar</a>'
            f'<button type="button" data-ics="{escape(data)}">Apple or Outlook</button></div></details>')


_PAGE_JS = r"""<script>
(function () {
  document.addEventListener('click', function (ev) {
    var cal = document.querySelector('.cal'), ics = ev.target.closest('[data-ics]'), sh = ev.target.closest('[data-share]');
    if (cal && cal.open && !ev.target.closest('.cal summary')) cal.open = false;
    if (ics) {
      var d = JSON.parse(ics.dataset.ics), day = d[1].length === 8 ? ';VALUE=DATE' : '';
      var x = function (s) { return s.replace(/([\\;,])/g, '\\$1').replace(/\r?\n/g, ' '); };
      var stamp = new Date().toISOString().replace(/[-:]|\.\d+/g, '');
      var text = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Wicked Boston Events//EN', 'BEGIN:VEVENT', 'UID:' + location.pathname.split('/').filter(Boolean).pop() + '-' + d[1] + '@wickedbostonevents.com',
        'DTSTAMP:' + stamp, 'DTSTART' + day + ':' + d[1], 'DTEND' + day + ':' + d[2], 'SUMMARY:' + x(d[0]), 'LOCATION:' + x(d[3]), 'URL:' + d[4], 'DESCRIPTION:' + x(d[4]),
        'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/calendar' }));
      a.download = 'event.ics';
      document.body.appendChild(a); a.click(); a.remove();
    }
    if (sh) {
      var u = sh.dataset.share || location.href.split(/[?#]/)[0], done = function () { sh.textContent = 'Copied'; setTimeout(function () { sh.textContent = 'Share'; }, 1800); };
      if (navigator.share && matchMedia('(pointer: coarse)').matches) navigator.share({ title: sh.dataset.title, url: u }).catch(function () {});
      else if (navigator.clipboard) navigator.clipboard.writeText(u).then(done, function () { prompt('Copy this link:', u); });
      else prompt('Copy this link:', u);
    }
  });
})();
</script>"""


def _map_html(pin, venue, link, top=False):
    """A still map centered on the place, from OpenStreetMap's tiles: plain pictures, so nothing to load or run.
    (OpenStreetMap's own embed needs WebGL and stays blank without it.) Opens directions."""
    z, half_w, half_h = 16, 360, 120  # the box is at most 720 x 240
    n = 2 ** z
    lat, lng = pin
    x = (lng + 180) / 360 * n * 256
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n * 256
    tiles = "".join(
        f'<img src="https://tile.openstreetmap.org/{z}/{tx}/{ty}.png" alt="" width="256" height="256" loading="lazy" decoding="async" '
        f'style="left:calc(50% + {tx * 256 - x:.0f}px);top:{ty * 256 - y + half_h:.0f}px">'
        for ty in range(int((y - half_h) // 256), int((y + half_h) // 256) + 1)
        for tx in range(int((x - half_w) // 256), int((x + half_w) // 256) + 1))
    return (f'{"" if top else "<h2>Getting there</h2>"}<div class="ev-map{" top" if top else ""}"><a href="{link}" target="_blank" rel="noopener" '
            f'aria-label="Directions to {escape(venue or "the event")}"><span class="tiles">{tiles}</span><span class="dot"></span></a>'
            '<small>© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors</small></div>')


def render_event_page(page, site_url, around=None):
    import comedy_hub
    import venue_info
    from template import _event_stable_id
    from venues_geo import _pin_of

    around = around or Around({page["slug"]: page})
    prefix = "../../"
    path = f"{SLUG}/{page['slug']}/"
    events = page["events"]
    first = events[0]
    name = _title(first) or "Event"
    venue = _venue(first)
    _place_ld, locality, street = _place(first)
    street = street or around.street(venue)
    url = _link(first)
    source = _source_name(url) or "the organizer's site"
    price = _price_line(first)
    # Each date has its own ticket page on most sites; the main button only opens the next one's.
    date_items = "".join(
        f'<li><time datetime="{_start(e).isoformat()}">{escape(_when_to_end(e))}</time>'
        + (f'<a href="{escape(_link(e))}" target="_blank" rel="noopener" aria-label="Details for {escape(_when(e))}">Details</a>'
           if len({_link(x) for x in events}) > 1 and own_link(_link(e)) else "") + "</li>"
        for e in events)
    shown_locality = locality if locality and locality.lower() not in street.lower() and locality.lower() not in venue.lower() else ""
    where_bits = [escape(b) for b in (venue, street, shown_locality) if b]
    # The venue's own page here, and what we know about the place
    vslug = first.get("_venue_slug") if _at_place(venue, (_pin_of(first) or ("",))[0]) else None
    if vslug:
        where_bits[0] = f'<a href="{prefix}venues/{vslug}/">{escape(venue)}</a>'
    day = _start(first).date()
    desc_text = max((re.sub(r"\s+", " ", first.get(k) or "").strip() for k in ("description", "about")), key=len)
    about = f'<p class="about">{escape(desc_text[:700])}{"…" if len(desc_text) > 700 else ""}</p>' if desc_text else ""
    img = _image(first)
    pin = _pin(first)
    # Some feeds name no venue because it is their own ("Mr. Dooley's"): then only an address checked by hand will do
    shows_pin = pin and (street or not (first.get("venue_unknown") or first.get("_venue_unknown")))
    hero = (f'<img class="ev-hero" src="{escape(img)}" alt="" loading="lazy" decoding="async" '
            f'referrerpolicy="no-referrer" onerror="this.remove()" onload="if(this.naturalWidth&lt;400)this.remove()">' if img else "")
    facts = [f'<dt>{"Dates" if len(events) > 1 else "When"}</dt><dd><ul class="dates">{date_items}</ul></dd>']
    place = ", ".join(x for x in (venue, street, shown_locality, "MA") if x)
    maps_link = f"https://www.google.com/maps/dir/?api=1&amp;destination={quote(place)}"
    if where_bits:
        directions = f' · <a href="{maps_link}" target="_blank" rel="noopener">Directions</a>' if shows_pin or street else ""
        facts.append(f"<dt>Where</dt><dd>{' · '.join(where_bits)}{directions}</dd>")
    stations = stations_near(pin) if shows_pin else []
    if stations:
        facts.append("<dt>The T</dt><dd>" + "".join(
            f'<span class="sub">{_lines_html(lines)} {escape(station)} · {mins} min walk</span>' for station, lines, mins in stations) + "</dd>")
    if price:
        facts.append(f"<dt>Price</dt><dd>{escape(price)}</dd>")
    ep = 0 if first.get("_time_unknown") else int(first["_time"].timestamp())
    star = (comedy_hub.star_html(name, ep, venue, url, day.isoformat(), _event_stable_id(first))
            .replace(">☆</button>", '><span class="ev-star-i">☆</span><span class="ev-star-t">Save</span></button>'))
    share = url if own_link(url, around.links) else ""
    before, after, similar = around.that_night(page, venue)
    more_act, more_here = around.more_dates(page, venue), around.at_venue(page, venue)
    about_venue = _venue_html(venue, venue_info.info_for(vslug)) if vslug else ""
    extra = about_venue if about else ""
    if shows_pin and img:
        extra += _map_html(pin, venue, maps_link)
    if before or after:
        extra += ("<h2>Make a night of it</h2>"
                  + (f'<p class="rows-t">Before, close by</p>{_rows_html(before)}' if before else "")
                  + (f'<p class="rows-t">After, close by</p>{_rows_html(after)}' if after else ""))
    if more_act:
        extra += f"<h2>More dates for {escape(act_name(first))}</h2>{_rows_html(more_act, day=True, where=True)}"
    if more_here:
        extra += f"<h2>Also at {escape(venue)}</h2>{_rows_html(more_here, day=True)}"
    if similar:
        extra += f"<h2>Similar that {'night' if _start(first).hour >= 17 else 'day'}</h2>{_rows_html(similar)}"
    main = f"""<p class="crumbs"><a href="{prefix}">All events</a> › <a href="{prefix}{SLUG}/{day.isoformat()}/">{escape(day.strftime('%A, %B %-d'))}</a></p>
<h1>{escape(name)}</h1>
<p class="when1">{escape(_when(first))}{f" · {escape(venue)}" if venue else ""}{f" · {escape(price)}" if price else ""}</p>
{_chips_html(first, prefix)}
<div class="acts"><a class="go" href="{escape(url)}" target="_blank" rel="noopener">Tickets &amp; details on {escape(source)} →</a>
{star}
{_calendar_html(first, name, place, url)}
<button type="button" class="act" data-share="{escape(share)}" data-title="{escape(name)}">Share</button></div>
{hero or (_map_html(pin, venue, maps_link, top=True) if shows_pin else "")}
{about or about_venue}
<dl class="facts">{''.join(facts)}</dl>
<p class="check">We list this event from {escape(source)}. Times, prices and tickets can change, so check there before you go.</p>
{extra}
<p class="more">More: <a href="{prefix}today/">Today in Boston</a> · <a href="{prefix}this-weekend/">This weekend</a> · <a href="{prefix}free/">Free events</a>{f' · <a href="{prefix}venues/{vslug}/">All events at {escape(venue)}</a>' if vslug else ""}</p>
{_PAGE_JS}"""
    when_short = _when(first).replace(" · ", ", ")
    title = f"{name} at {venue} · {when_short}" if venue else f"{name} · {when_short}"
    description = (f"{name}{f' at {venue}' if venue else ''}{f', {locality}' if locality else ''}. "
                   f"{'Next: ' if len(events) > 1 else ''}{when_short}."
                   f"{f' {price}.' if price else ''} Tickets and details from {source}.")
    ld = _ld_events(page, site_url, path) + [
        _crumbs(site_url, (day.strftime("%A, %B %-d"), f"{SLUG}/{day.isoformat()}/"), (name, path))]
    return _shell(site_url, path, f"{title} · {SITE_NAME}", description[:300], ld, main, 2, image=img)


def _days(pages):
    by_day = {}
    for p in pages.values():
        for e in p["events"]:
            by_day.setdefault(_start(e).date(), []).append((e, p["slug"]))
    return dict(sorted(by_day.items()))


# Parts of a day, by the hour an event starts (untimed listings go last)
_PARTS = (("after-midnight", "After midnight", 0, 5), ("morning", "Morning", 5, 12), ("afternoon", "Afternoon", 12, 17),
          ("evening", "Evening", 17, 21), ("late", "Late night", 21, 24))


_PART_SHOWN = 24   # listings of a part shown before "Show more" (the rest are in the page, folded)


def _part(e):
    if not _timed(e):
        return "any-time"
    return next(key for key, _label, lo, hi in _PARTS if lo <= _start(e).hour < hi)


def _day_row(e, slug):
    time = _clock(_start(e)) if _timed(e) else ("All day" if e.get("all_day") else "Time TBA")
    price = _price_line(e)
    bits = [_venue(e), price if len(price) <= 24 else ""]
    return (f'<li><a href="../{slug}/">{_pic_html(e)}<div><span class="at">{escape(time)}</span><b>{escape(_title(e) or "Event")}</b>'
            f'<span>{escape(" · ".join(b for b in bits if b))}</span></div></a></li>')


def _part_html(key, label, items):
    head, rest = items[:_PART_SHOWN], items[_PART_SHOWN:]
    more = (f'<details><summary>{len(rest):,} more</summary><ul class="rows">{"".join(rest)}</ul></details>' if rest else "")
    return f'<section class="part" id="{key}"><h2>{label} <small>{len(items):,}</small></h2><ul class="rows">{"".join(head)}</ul>{more}</section>'


def render_day_page(day, rows, site_url, before=None, after=None):
    """Everything on one day, by part of the day. before, after: the nearest days that have a page."""
    prefix = "../../"
    rows = sorted(rows, key=lambda r: (_start(r[0]), _title(r[0]).lower()))
    parts = {}
    for e, slug in rows:
        parts.setdefault(_part(e), []).append(_day_row(e, slug))
    shown = [(key, label, parts[key]) for key, label in [p[:2] for p in _PARTS] + [("any-time", "All day or time to be announced")] if key in parts]
    jump = "".join(f'<a href="#{key}">{"Any time" if key == "any-time" else label}<small>{len(items):,}</small></a>' for key, label, items in shown)
    body = "".join(_part_html(*part) for part in shown)
    nav = "".join(f'<a href="../{d.isoformat()}/">{text}</a>' for d, text in (
        (before, before and f"← {before.strftime('%a, %b %-d')}"), (after, after and f"{after.strftime('%a, %b %-d')} →")) if d)
    label = day.strftime("%A, %B %-d")
    main = (f'<p class="crumbs"><a href="{prefix}">All events</a> › <a href="../">Events by date</a></p>'
            f"<h1>Boston events on {escape(label)}</h1>"
            f'<p class="lead">{len(rows):,} {"event" if len(rows) == 1 else "events"}, by the time they start.</p>'
            f'<nav class="day-nav" aria-label="Other days">{nav}<a href="../">Pick a date</a></nav>'
            f'<nav class="jump" aria-label="Time of day">{jump}</nav>{body}')
    return _shell(site_url, f"{SLUG}/{day.isoformat()}/", f"Boston events on {label} · {SITE_NAME}",
                  f"Every event on {label} in Boston, Cambridge and Somerville.", [], main, 2, noindex=True, css=_DAY_CSS)


def render_day_directory(days, site_url):
    """/e/: a calendar for each month that has events, each day with its count. Busier days are drawn stronger."""
    most = max((len(rows) for rows in days.values()), default=1)
    months = []
    for year, month in sorted({(d.year, d.month) for d in days}):
        cells = [f'<li class="wd">{w}</li>' for w in ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")]
        for d in calendar.Calendar(firstweekday=6).itermonthdates(year, month):
            if d.month != month:
                cells.append("<li></li>" if d.day > 20 else "")   # the days before the 1st hold their place
            elif d in days:
                n = len(days[d])
                cells.append(f'<li><a href="{d.isoformat()}/" style="--v:{8 + round(math.sqrt(n / most) * 26)}%" '
                             f'aria-label="{escape(d.strftime("%A, %B %-d"))}, {n:,} {"event" if n == 1 else "events"}">{d.day}<small>{n:,}</small></a></li>')
            else:
                cells.append(f'<li><span class="off">{d.day}</span></li>')
        name = datetime(year, month, 1).strftime("%B %Y")
        months.append(f'<section class="month"><h2>{name}</h2><ul class="grid">{"".join(cells)}</ul></section>')
    main = ('<p class="crumbs"><a href="../">All events</a></p><h1>Boston events by date</h1>'
            '<p class="lead">Pick a day to see everything on. The small number is how many events we list.</p>'
            '<nav class="day-nav" aria-label="Shortcuts"><a href="../today/">Today</a><a href="../this-weekend/">This weekend</a>'
            f'<a href="../picks/">Our picks</a></nav><div class="months">{"".join(months)}</div>')
    return _shell(site_url, f"{SLUG}/", f"Boston events by date · {SITE_NAME}",
                  "Every upcoming event in Boston, Cambridge and Somerville, by date.", [], main, 1, noindex=True, css=_DAY_CSS)


def page_paths(pages):
    return [f"{SLUG}/{slug}/" for slug in pages]


def _live_urls(site_url):
    """Page URLs in the sitemaps that are live now (before this deploy), or None. Only in CI."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        return sitemaps.live_urls(site_url)
    except Exception as exc:  # noqa: BLE001 - only decides which URLs IndexNow hears about first
        print(f"Warning: couldn't read the live sitemap for IndexNow: {exc}")
        return None


def write_event_pages(base_dir, events, site_url, now=None, pages=None):
    """Write /e/, its day pages and every event page. Returns the event page paths ("e/<slug>/") for the
    sitemap. Event folders from an earlier build that aren't in this one are removed. pages: event_page_index,
    if already made."""
    site_url = site_url.rstrip("/")
    pages = event_page_index(events, now=now) if pages is None else pages
    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    days = _days(pages)
    around = Around(pages, now)
    keep = set(pages) | {d.isoformat() for d in days}
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in keep:
            shutil.rmtree(os.path.join(root, name))

    def put(rel, html):
        d = os.path.join(root, rel)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8", errors="replace") as f:  # one bad character mustn't stop every later page
            f.write(html)

    put("", render_day_directory(days, site_url))
    order = list(days)
    for i, (day, rows) in enumerate(days.items()):
        put(day.isoformat(), render_day_page(day, rows, site_url, order[i - 1] if i else None, order[i + 1] if i + 1 < len(order) else None))
    for slug, page in pages.items():
        put(slug, render_event_page(page, site_url, around))
    paths = page_paths(pages)
    live = _live_urls(site_url)
    if live is not None:
        os.makedirs(os.path.dirname(NEW_URLS_FILE), exist_ok=True)
        with open(NEW_URLS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(u for u in (f"{site_url}/{p}" for p in paths) if u not in live))
    print(f"Event pages: {len(pages)} pages over {len(days)} days")
    return paths
