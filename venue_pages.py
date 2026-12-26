"""A page per Boston-area venue: /venues/<slug>/, plus the /venues/ directory. Ported from nyc_events/venue_pages.py.

Events are gone the day after they happen, so they don't get URLs of their own. Venues last for
years, and "Bell House events" or "Smalls Jazz Club tonight" is how people actually search, so
the venue is the entity that gets a page.

Venues with a hand-checked pin come first (venues_geo._pin_of: VENUE_COORDINATES and
VENUE_RULES). Those have a canonical name and street address, so one venue
spelled five ways by five feeds is still one page, and a page never sits under a feed's
misspelling. Any other place whose listings give its name, street address and map location gets
one too (auto_venues.py). Venues in other towns get pages too, filed under "Nearby towns" on /venues/; a pin that is only
an area ("Harvard Square", no street number) is a neighborhood, not a venue, and gets none.

A venue with at least one upcoming event gets a page. Fewer than VENUE_MIN_EVENTS keeps it
noindex and out of the sitemap (the same thin-page rule as the guides, see seo.is_thin), so a
venue that has a quiet month doesn't 404 but isn't put in front of search engines either.
Each hand-checked venue's page also gets its own feed.xml and events.ics.

The page shows what kind of place it is and a short description we wrote (venue_info.json, see venue_info.py),
hours, website and phone where known, facts worked out from the listings (when events start, ticket prices,
which nights), the events with category filters, and the closest other venues. Pages are static and rebuilt a
few times a day, so a small script drops listings that have ended since the build.
"""

import json
import os
import re
import shutil
from datetime import datetime
from html import escape
from urllib.parse import quote

import auto_venues
import follow_pages
import hub_theme
import seo
import venue_info
from newsletter import newsletter_signup_html
from scrapers import EASTERN

VENUE_MIN_EVENTS = 3
MAX_CARDS = 150
_SKIP_CATEGORIES = ("services", "dance class")


def venue_slug(name):
    s = (name or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def venue_href(e, prefix="../"):
    """Link to the event's venue page (see venue_index), or None."""
    slug = e.get("_venue_slug")
    return f"{prefix}venues/{slug}/" if slug else None


# Words that only say which city or neighborhood a place is in ("Cambridge, MA 02139 United States").
_PLACE_WORDS = {"boston", "cambridge", "somerville", "ma", "mass", "massachusetts", "city", "united", "states", "usa", "us",
                "of", "america", "the", "allston", "brighton", "dorchester", "roxbury", "charlestown", "brookline",
                "jamaica", "plain", "south", "east", "county", "suffolk", "middlesex", "norfolk"}
_STREET_END = re.compile(r"\b(?:st|street|ave|avenue|av|blvd|boulevard|rd|road|pl|place|pkwy|parkway|dr|drive|ln|lane|"
                         r"way|ter|terrace|sq|square|plaza|hwy|highway|broadway|bowery)\.?$", re.I)
_NUMBERED = re.compile(r"^\d+[a-z]?(?:-\d+)?\s+\S", re.I)
_STREET_ABBR = (("avenue", "Ave"), ("street", "St"), ("place", "Pl"), ("road", "Rd"), ("boulevard", "Blvd"),
                ("parkway", "Pkwy"), ("drive", "Dr"), ("lane", "Ln"), ("terrace", "Ter"))


def _place_only(text):
    words = re.findall(r"[a-z]+|\d+", text.lower())
    return bool(words) and all(w in _PLACE_WORDS or re.fullmatch(r"\d{5}|\d{4}", w) for w in words)


def _streetish(text):
    t = text.strip()
    return bool(_NUMBERED.match(t) or _STREET_END.search(t))


def display_venue(name):
    """A feed's venue name tidied for a listing: "Bar Bayeux (Brooklyn, NY)" -> "Bar Bayeux", "1561 Bedford Ave
    Brooklyn, NY 11225 United States" -> "1561 Bedford Ave", "Salon on Kingston, Kingston Avenue, Brooklyn, NY,
    USA" -> "Salon on Kingston", "THE BLUE ROOM BAR" -> "The Blue Room Bar". Parentheses that say something
    ("in St. John's Park", "RSVP for address") stay."""
    s = re.sub(r"\s+", " ", (name or "")).strip()
    while True:
        m = re.search(r"\s*\(([^()]*)\)\s*$", s)
        if not m or m.start() == 0:
            break
        inner = m.group(1)
        if not all(_place_only(p) or _streetish(p) for p in inner.split(",") if p.strip()):
            break
        s = s[:m.start()].strip()
    segs = [p.strip() for p in s.split(",") if p.strip()]
    while len(segs) > 1 and _place_only(segs[-1]):
        segs.pop()
    if len(segs) > 1 and not _NUMBERED.match(segs[0]):
        segs = [segs[0]] + [p for p in segs[1:] if not _streetish(p)]
    s = ", ".join(segs) or s
    if _NUMBERED.match(s):  # an address standing in for the name: keep the street
        s = re.sub(r"\s*#.*$", "", s)
        words = s.split()
        while len(words) > 2 and _place_only(words[-1]):
            words.pop()
        s = " ".join(words)
    if s.isupper() and " " in s:
        s = re.sub(r"\b([a-z])", lambda m: m.group(1).upper(), s.lower())
    return s.rstrip(" ,") or (name or "").strip()


def street_line(e):
    """The street address of an event's venue for a listing ("1066 Nostrand Ave"), or "" when there is no
    numbered street address or the venue name already is one."""
    if _NUMBERED.match(display_venue(e.get("venue") or "")):
        return ""
    for seg in (e.get("address") or "").split(","):
        seg = re.sub(r"\s*#.*$", "", seg.strip())
        if _NUMBERED.match(seg) and _streetish(seg):
            if seg.isupper():
                seg = re.sub(r"\b([a-z])", lambda m: m.group(1).upper(), seg.lower())
            for long, short in _STREET_ABBR:
                seg = re.sub(rf"\b{long}\b\.?", short, seg, flags=re.I)
            return seg
    return ""


def venue_key(e):
    """The venue page slug an event belongs to, or None when its venue has no hand-checked pin."""
    from venues_geo import _pin_of

    hit = _pin_of(e)
    return venue_slug(hit[0]) if hit else None


def venue_index(dated, known=None):
    """{slug: venue} for every venue with upcoming events, events in start order: the hand-checked pins, then places
    known only from their listings (auto_venues, "auto": True). `known` is the file of the latter's page addresses.
    A venue is {"slug", "name", "address", "neighborhood", "city", "lat", "lng", "events"}.
    Each event listed on a venue page is tagged e["_venue_slug"], so the calendar and the guides
    link a venue name to its page only when that page exists and lists the event."""
    from template import _event_city
    from venues_geo import _pin_of

    def page(slug, name, lat, lng, neigh, addr):
        """The venue at this address on the site, made when it's new. None for a pin that is only an area."""
        if not slug or not re.search(r"\d", addr or ""):
            return None   # "Harvard Square, Cambridge": its neighborhood page covers it
        if slug not in out:
            out[slug] = {"slug": slug, "name": name, "address": addr or "", "neighborhood": neigh or "",
                         "city": _event_city(name, "", {"venue": name, "address": addr}), "lat": lat, "lng": lng, "events": []}
        return out[slug]

    out, unplaced = {}, []
    for e in seo._upcoming(dated, live=True):
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or e.get("sold_out"):
            continue
        hit = _pin_of(e)
        if not hit:
            unplaced.append(e)
            continue
        name, (lat, lng, neigh, addr, _cname) = hit
        v = page(venue_slug(name), name, lat, lng, neigh, addr)
        if v:
            v["events"].append(e)
            e["_venue_slug"] = v["slug"]
    for spot in auto_venues.find(unplaced, known):
        pin = spot.get("pin")
        if pin:
            v = page(venue_slug(pin[4]), pin[4], pin[0], pin[1], pin[2], pin[3])
        else:
            v = page(spot["slug"], spot["name"], spot["lat"], spot["lng"], auto_venues.area_name(spot), auto_venues.address_of(spot))
            if v and v["slug"] == spot["slug"]:
                v.update(auto=True, street=spot["street"], city=auto_venues.city_of(spot))
        if v:
            v["events"] = sorted(v["events"] + spot["events"], key=lambda e: e["_time"])
            for e in spot["events"]:
                e["_venue_slug"] = v["slug"]
    return out


def is_thin_venue(v):
    return len(v["events"]) < VENUE_MIN_EVENTS


def _borough(v):
    from template import CITY_LABELS

    return CITY_LABELS.get(v["city"], "") if v["city"] not in ("citywide", "other") else ""


def _where_line(v):
    # A town without neighborhoods of its own is both ("Somerville, Somerville"): once is enough
    return ", ".join(dict.fromkeys(x for x in (v["neighborhood"], _borough(v)) if x))


def _maps_url(v):
    q = f"{v['name']}, {v['address']}" if v["address"] else f"{v['lat']},{v['lng']}"
    return "https://www.google.com/maps/search/?api=1&query=" + quote(q)


def _directions_url(v):
    return "https://www.google.com/maps/dir/?api=1&destination=" + quote(
        f"{v['name']}, {v['address']}" if v["address"] else f"{v['lat']},{v['lng']}")


def _miles(a, b):
    """Straight-line miles between two venues."""
    import math

    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def _end_of(e):
    """When a listing is over, for the page scripts that hide past events (template.over_at, the site's one rule)."""
    from template import over_at

    return over_at(e)


# Tags a row that's on right now, "Happening now · until 5 AM" (no "until" when we don't know its end), and takes
# the tag off again. Times are epoch seconds. Shared with the neighborhood pages.
MARK_NOW_JS = r"""function markNow(li,now,over,until){
  var t=li.querySelector('.ev-t'), tag=li.querySelector('.tag.now'), x=li.querySelector('.ev-x');
  if(!li.hasAttribute('data-hr')||now<Date.parse(t.getAttribute('datetime'))/1000||now>=over){if(tag){tag.remove(); if(!x.childNodes.length) x.remove();} return;}
  if(tag) return;
  if(!x){x=document.createElement('p'); x.className='ev-x'; li.querySelector('.ev-b').appendChild(x);}
  tag=document.createElement('span'); tag.className='tag now';
  tag.textContent='Happening now'+(until?' \u00b7 until '+new Date(until*1000).toLocaleTimeString('en-US',{timeZone:'America/New_York',hour:'numeric',minute:'2-digit'}).replace(':00',''):'');
  x.insertBefore(tag,x.firstChild);
}
"""


def _row(e):
    """One listing: time, picture or category tile, title, category and price. Same look as the neighbourhood pages."""
    import comedy_hub
    from neighborhood_pages import _cat_label, _kind
    from template import _event_stable_id, _is_event_free, known_end

    t = e["_time"]
    timed = (t.hour or t.minute) and not e.get("_time_unknown")
    when = f'{t.strftime("%-I:%M")}<small>{t.strftime("%p").lower()}</small>' if timed else "All<small>day</small>"
    url = escape(e.get("url") or "../../")
    icon, hue = _kind(e)
    img = (f'<img src="{escape(e["image"])}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
           f'onerror="this.remove()">' if e.get("image") else "")
    cat = (e.get("category") or "").lower()
    free = _is_event_free(e)
    tags = ('<span class="tag free">Free</span>' if free else
            f'<span class="tag">{escape(str(e["price"]))[:24]}</span>' if e.get("price") else "")
    label = _cat_label(cat) if cat else ""
    meta = " · ".join(x for x in (escape(label), escape(e.get("_also") or "")) if x)
    star = comedy_hub.star_html(e.get("name") or "Event", 0 if e.get("_time_unknown") else int(t.timestamp()),
                                display_venue(e.get("venue") or e.get("_source_venue") or ""), e.get("url") or "", t.date().isoformat(),
                                _event_stable_id(e))
    end = known_end(e) if timed else None
    now_data = (f' data-hr="{t.hour}"' if timed else "") + (f' data-until="{int(end.timestamp())}"' if end else "")
    return (f'<li class="ev" data-cat="{escape(cat)}" data-end="{_end_of(e).isoformat()}"{now_data}{" data-free" if free else ""}>'
            f'<time class="ev-t" datetime="{t.isoformat()}">{when}</time>'
            f'<a class="ev-img" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true" '
            f'style="--h:{hue}"><svg><use href="#i-{icon}"/></svg>{img}</a>'
            f'<div class="ev-b"><h3><a href="{url}" target="_blank" rel="noopener">{escape(e.get("name") or "Event")}</a></h3>'
            + (f'<p class="ev-v">{meta}</p>' if meta else "")
            + (f'<p class="ev-x">{tags}</p>' if tags else "") + f"</div>{star}</li>")


def _day_sections(events):
    out, cur, items = [], None, []

    def flush():
        if items:
            out.append(f'<section class="day" data-day="{cur.isoformat()}"><h2>{cur.strftime("%A")}'
                       f'<span>{cur.strftime("%B")} {cur.day}</span></h2><ul class="evs">{"".join(items)}</ul></section>')

    for e in events:
        d = e["_time"].date()
        if d != cur:
            flush()
            cur, items = d, []
        items.append(_row(e))
    flush()
    return "\n".join(out)


# --- facts worked out from the listings -----------------------------------------------------------------------

def _start_text(events):
    """When shows usually start: "Usually 7 PM", "Usually 7–9 PM", or None when listings have no times."""
    from collections import Counter

    hours = Counter(e["_time"].hour for e in events
                    if (e["_time"].hour or e["_time"].minute) and not e.get("_time_unknown"))
    n = sum(hours.values())
    if n < 2:
        return None

    def h(x):
        return f"{x % 12 or 12} {'AM' if x < 12 else 'PM'}"

    top, k = hours.most_common(1)[0]
    if k / n >= 0.6:
        return f"Usually {h(top)}"
    common = sorted(x for x, c in hours.items() if c / n >= 0.15) or [top]
    lo, hi = common[0], common[-1]
    if lo == hi:
        return f"Usually {h(lo)}"
    if (lo < 12) == (hi < 12):
        return f"Mostly {lo % 12 or 12}–{h(hi)}"
    return f"Mostly {h(lo)}–{h(hi)}"


def _price_text(events):
    """Ticket prices seen in the listings: "Free", "Often free", "Free–$25", "$10–$25", "$40", or None."""
    from template import _is_event_free

    n = len(events)
    free = sum(1 for e in events if _is_event_free(e))
    nums = sorted(float(m[0]) for m in (re.findall(r"\$\s?(\d+(?:\.\d\d)?)", str(e.get("price") or ""))
                                        for e in events if not _is_event_free(e)) if m)
    if n and free == n:
        return "Free"
    if not nums:
        return "Often free" if n and free / n >= 0.4 else None
    lo, hi = nums[len(nums) // 10], nums[min(len(nums) - 1, (len(nums) * 9) // 10)]
    if free / n >= 0.25:
        return f"Free–${hi:,.0f}"
    text = f"${lo:,.0f}" if lo == hi else f"${lo:,.0f}–${hi:,.0f}"
    return f"Mostly {text}" if nums[0] < lo or nums[-1] > hi else text


def _nights_text(events):
    """Which days have listings: "Most nights", "Fridays & Saturdays", or None."""
    from collections import Counter

    days = Counter(e["_time"].weekday() for e in events)
    if len(events) < 3:
        return None
    if len(days) >= 6:
        return "Most nights" if all(e["_time"].hour >= 17 for e in events if e["_time"].hour) else "Most days"
    names = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")
    top = [d for d, c in sorted(days.items()) if c / len(events) >= 0.2]
    if not top or len(top) > 4:
        return None
    return " & ".join([", ".join(names[d] for d in top[:-1]), names[top[-1]]]) if len(top) > 1 else names[top[0]]


_SCHEMA_TYPES = (("jazz", "MusicVenue"), ("music", "MusicVenue"), ("concert", "MusicVenue"), ("comedy", "ComedyClub"),
                 ("improv", "ComedyClub"), ("cinema", "MovieTheater"), ("museum", "Museum"), ("garden", "Park"),
                 ("park", "Park"), ("library", "Library"), ("bookstore", "BookStore"), ("café", "CafeOrCoffeeShop"),
                 ("nightclub", "NightClub"), ("club", "NightClub"), ("theater", "PerformingArtsTheater"),
                 ("opera", "PerformingArtsTheater"), ("arena", "StadiumOrArena"), ("stadium", "StadiumOrArena"),
                 ("bar", "BarOrPub"), ("pub", "BarOrPub"), ("brewery", "BarOrPub"), ("beer", "BarOrPub"))


def _schema_type(kind):
    k = (kind or "").lower()
    return next((t for word, t in _SCHEMA_TYPES if word in k), "EventVenue")


def _neighborhood_link(v):
    """(name, href) of the venue's neighbourhood page, or None."""
    try:
        import neighborhood_pages as NP

        for s in NP.areas_of(v["events"][0]):
            info = NP.area_info(s)
            if info:
                return info["name"], f"../../neighborhoods/{s}/"
    except Exception:  # noqa: BLE001 - the link is extra
        return None
    return None


def _nearby(v, venues, limit=8, radius=1.2):
    """[(venue, miles)]: other venues with indexable pages, closest first: those within `radius` miles,
    else at least the four closest within five miles."""
    others = sorted(((o, _miles(v, o)) for o in venues.values()
                     if o["slug"] != v["slug"] and not is_thin_venue(o)),
                    key=lambda x: (round(x[1], 3), -len(x[0]["events"])))
    seen, uniq = {(round(v["lat"], 4), round(v["lng"], 4))}, []
    for o, mi in others:  # one place listed under two names (same pin) shows once, the busier name
        key = (round(o["lat"], 4), round(o["lng"], 4))
        if key not in seen:
            seen.add(key)
            uniq.append((o, mi))
    others = uniq
    close = [x for x in others if x[1] <= radius][:limit]
    return close if len(close) >= 4 else [x for x in others if x[1] <= 5][:max(4, len(close))]


_VENUE_CSS = """
  main { max-width:1040px; }
  [hidden] { display:none !important; }
  .v-hero { padding:28px 0 8px; }
  .v-crumb { font-size:13px; color:var(--muted); margin:0 0 14px; }
  .v-crumb a { color:var(--muted); text-decoration:none; } .v-crumb a:hover { color:var(--fg); }
  .v-kind { display:inline-flex; align-items:center; gap:8px; font-size:13px; letter-spacing:.04em; text-transform:uppercase;
    color:hsl(var(--h) 70% 72%); margin:0 0 6px; }
  [data-theme="light"] .v-kind { color:hsl(var(--h) 55% 36%); }
  .v-kind svg { width:18px; height:18px; }
  .v-hero h1 { margin:0; font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400;
    font-size:clamp(38px,6.5vw,60px); line-height:1.04; letter-spacing:-.01em; }
  .v-where { color:var(--muted); font-size:15px; margin:10px 0 0; }
  .v-where a { color:var(--accent); text-decoration:none; }
  .v-follow { margin:14px 0 0; }
  .v-about { font-size:17px; line-height:1.55; max-width:680px; margin:16px 0 0; }
  .v-grid { display:grid; grid-template-columns:minmax(0,1fr) 300px; gap:36px; align-items:start; margin-top:22px; }
  .v-side { position:sticky; top:16px; display:flex; flex-direction:column; gap:14px; }
  .v-card { border:1px solid var(--border); border-radius:14px; background:var(--card); padding:16px 18px; }
  .v-card h2 { font-size:13px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:0 0 10px; font-weight:600; }
  .v-card h2.fold-head { display:flex; align-items:center; justify-content:space-between; }
  @media (max-width:820px) { .v-card.folded h2.fold-head { margin:0; } }
  .v-facts { margin:0; display:grid; gap:12px; }
  .v-facts div { display:grid; gap:2px; }
  .v-facts dt { font-size:12px; color:var(--muted); }
  .v-facts dd { margin:0; font-size:15px; overflow-wrap:anywhere; }
  .v-facts a { color:var(--accent); text-decoration:none; } .v-facts a:hover { text-decoration:underline; }
  .v-open { display:inline-block; font-size:13px; font-weight:600; margin:0 0 8px; padding:2px 10px; border-radius:999px;
    background:color-mix(in srgb, var(--muted) 16%, transparent); }
  .v-open.on { background:color-mix(in srgb, var(--green) 18%, transparent); color:var(--green); }
  .v-hours { width:100%; border-collapse:collapse; font-size:14px; }
  .v-hours td { padding:3px 0; vertical-align:top; } .v-hours td + td { text-align:right; color:var(--muted); }
  .v-hours tr.today td { font-weight:600; color:var(--fg); }
  .v-note { font-size:12px; color:var(--muted); margin:10px 0 0; }
  .v-note a { color:inherit; }
  .v-btns { display:flex; flex-wrap:wrap; gap:8px; }
  .v-btn { display:inline-flex; align-items:center; gap:6px; padding:7px 14px; border-radius:999px; font-size:14px;
    border:1px solid var(--border); color:var(--fg); text-decoration:none; background:transparent; }
  .v-btn:hover { border-color:var(--accent); color:var(--accent); }
  .v-btn.primary { background:var(--accent); border-color:var(--accent); color:var(--bg); }
  .v-btn.primary:hover { color:var(--bg); filter:brightness(1.08); }
  .v-bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 4px; }
  .chip { display:inline-flex; align-items:center; gap:6px; padding:6px 12px; border-radius:999px; font:inherit; font-size:13px;
    border:1px solid var(--border); background:transparent; color:var(--fg); cursor:pointer; }
  .chip:hover { border-color:var(--muted); }
  .chip[aria-pressed="true"] { background:var(--fg); color:var(--bg); border-color:var(--fg); }
  .chip span { color:var(--muted); font-size:12px; } .chip[aria-pressed="true"] span { color:inherit; }
  .v-count { font-size:14px; color:var(--muted); margin:6px 0 0; }
  .day h2 { font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400;
    font-size:24px; margin:28px 0 4px; display:flex; gap:10px; align-items:baseline; }
  .day h2 span { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; font-size:13px; color:var(--muted); }
  .evs { list-style:none; margin:0; padding:0; }
  .ev { display:grid; grid-template-columns:58px 64px minmax(0,1fr) 44px; gap:14px; align-items:start; padding:14px 0;
    border-top:1px solid var(--border); }
  .evs .ev:first-child { border-top:0; }
  .ev-t { font-size:15px; font-weight:600; font-variant-numeric:tabular-nums; padding-top:2px; }
  .ev-t small { display:block; font-size:11px; font-weight:400; color:var(--muted); }
  .ev-img { position:relative; width:64px; height:64px; border-radius:10px; overflow:hidden; display:flex;
    align-items:center; justify-content:center; background:hsl(var(--h) 55% 55% / .16); color:hsl(var(--h) 70% 72%); }
  [data-theme="light"] .ev-img { background:hsl(var(--h) 60% 50% / .12); color:hsl(var(--h) 55% 34%); }
  .ev-img svg { width:26px; height:26px; }
  .ev-img img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .ev-b h3 { margin:0; font-size:16px; font-weight:600; line-height:1.3; }
  .ev-b h3 a { color:var(--fg); text-decoration:none; } .ev-b h3 a:hover { text-decoration:underline; }
  .ev-v { margin:3px 0 0; font-size:14px; color:var(--muted); }
  .ev-x { margin:6px 0 0; font-size:12px; display:flex; flex-wrap:wrap; gap:6px; }
  .tag { padding:1px 8px; border-radius:999px; background:var(--card); border:1px solid var(--border); color:var(--fg); }
  .tag.free { background:color-mix(in srgb, var(--green) 16%, transparent); border-color:transparent; color:var(--green); }
  .tag.now { background:color-mix(in srgb, var(--accent) 16%, transparent); border-color:transparent; color:var(--accent); font-weight:600; }
  .v-empty { padding:24px 0; color:var(--muted); }
  .v-more { margin:22px 0 0; font-size:14px; color:var(--muted); }
  .v-near { margin:44px 0 0; }
  .v-near h2 { font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400; font-size:26px; margin:0 0 14px; }
  .v-near ul { list-style:none; padding:0; margin:0; display:grid; gap:12px; grid-template-columns:repeat(auto-fill, minmax(220px, 1fr)); }
  .v-near ul a { display:flex; gap:12px; align-items:center; padding:12px 14px; border:1px solid var(--border); border-radius:12px;
    background:var(--card); color:var(--fg); text-decoration:none; height:100%; box-sizing:border-box; }
  .v-near ul a:hover { border-color:var(--accent); }
  .v-near .v-more a { color:var(--accent); text-decoration:none; }
  .v-near .ic { flex:none; width:40px; height:40px; border-radius:10px; display:flex; align-items:center; justify-content:center;
    background:hsl(var(--h) 55% 55% / .16); color:hsl(var(--h) 70% 72%); }
  [data-theme="light"] .v-near .ic { background:hsl(var(--h) 60% 50% / .12); color:hsl(var(--h) 55% 34%); }
  .v-near .ic svg { width:20px; height:20px; }
  .v-near b { display:block; font-size:15px; } .v-near small { display:block; color:var(--muted); font-size:12px; margin-top:2px; }
  .ev-star { width:44px; height:44px; margin:-6px 0 0; border:0; background:none; font-size:20px; }
  .v-find { font:inherit; font-size:15px; padding:9px 14px; border-radius:999px; width:min(360px,100%); box-sizing:border-box;
    border:1px solid var(--border); background:var(--card); color:var(--fg); margin:16px 0 0; }
  @media (max-width:820px) {
    .v-grid { grid-template-columns:minmax(0,1fr); gap:20px; }
    .v-side { position:static; order:-1; }
    .v-facts { grid-template-columns:1fr 1fr; gap:12px 16px; }
    .v-facts .wide { grid-column:1 / -1; }
    .v-about { font-size:16px; }
    .ev { grid-template-columns:46px 52px minmax(0,1fr) 44px; gap:10px; }
    .ev-img { width:52px; height:52px; }
    .v-bar { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
  }
"""

# Hides listings that have ended since the page was built (pages are rebuilt a few times a day), filters by
# category, and marks whether the venue is open now. The page works without it.
_VENUE_JS = r"""<script>
(function(){
""" + MARK_NOW_JS + r"""
var list=document.getElementById('v-list'); if(!list) return;
var countEl=document.getElementById('v-count'), empty=document.getElementById('v-empty'), cat='', free=false;
function apply(){
  var now=Date.now(), n=0;
  list.querySelectorAll('.day').forEach(function(sec){
    var any=false;
    sec.querySelectorAll('.ev').forEach(function(li){
      var past=Date.parse(li.getAttribute('data-end'))<now;
      if(past){li.remove(); return;}
      markNow(li,now/1000,Date.parse(li.getAttribute('data-end'))/1000,+li.getAttribute('data-until')||0);
      var ok=(!cat||li.getAttribute('data-cat')===cat)&&(!free||li.hasAttribute('data-free'));
      li.hidden=!ok; if(ok){any=true;n++;}
    });
    if(!sec.querySelector('.ev')){sec.remove(); return;}
    sec.hidden=!any;
  });
  if(countEl) countEl.textContent=n?(n+' upcoming '+(countEl.getAttribute('data-word')||'event events').split(' ')[n===1?0:1]+(cat||free?' match':'')):'';
  if(empty) empty.hidden=!!n;
}
document.querySelectorAll('.chip[data-k]').forEach(function(b){
  b.addEventListener('click',function(){
    if(b.getAttribute('data-k')==='free'){free=!free; b.setAttribute('aria-pressed',free?'true':'false');}
    else {var v=b.getAttribute('data-v'); cat=cat===v?'':v;
      document.querySelectorAll('.chip[data-k=cat]').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')===cat?'true':'false');});}
    apply();
  });
});
apply(); setInterval(apply,5*60*1000);
var hrs=document.getElementById('v-hours');
if(hrs){
  var week=JSON.parse(hrs.getAttribute('data-week')), badge=document.getElementById('v-open');
  var p=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',weekday:'short',hour:'numeric',minute:'numeric',hourCycle:'h23'}).formatToParts(new Date());
  var g={}; p.forEach(function(x){g[x.type]=x.value;});
  var d=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].indexOf(g.weekday), m=(+g.hour)*60+(+g.minute);
  function clock(x){x%=1440; var h=Math.floor(x/60), mm=x%60; if(!h&&!mm) return 'midnight'; if(h===12&&!mm) return 'noon';
    return (h%12||12)+(mm?':'+(mm<10?'0':'')+mm:'')+(h<12?' AM':' PM');}
  var open=null, next=null, yd=(d+6)%7;
  (week[yd]||[]).forEach(function(s){ if(s[1]>1440&&m<s[1]-1440) open=s[1]-1440; });
  (week[d]||[]).forEach(function(s){ if(m>=s[0]&&m<s[1]) open=s[1]; else if(m<s[0]&&next===null) next=s[0]; });
  var rows=hrs.querySelectorAll('tr[data-days]');
  rows.forEach(function(r){ if(r.getAttribute('data-days').split(',').indexOf(String(d))>=0) r.classList.add('today'); });
  if(badge&&d>=0&&week[d]!==null){
    badge.hidden=false;
    if(open!==null){badge.classList.add('on'); badge.textContent=(open>=1440&&week[d]&&week[d][0]&&week[d][0][0]===0&&week[d][0][1]===1440)?'Open now':'Open now · until '+clock(open);}
    else badge.textContent=next!==null?'Closed now · opens '+clock(next):'Closed now';
  }
}
})();
</script>"""


def _shell(meta, ld_blocks, main_html, footer_lead, prefix, directory=None, nav=None, look=None):
    """directory: the slug of a list page in the guides' layout (directory_pages.py). nav: the open item of the top bar, if it isn't that.
    look: (head, css, body classes) of a page that lays itself out like a guide (studio_pages.py)."""
    from neighborhood_pages import _SPRITE

    head, css, body = "", "", "<body>"
    if directory:
        import comedy_hub
        import directory_pages
        head, css = comedy_hub.COMEDY_HEAD, comedy_hub.COMEDY_CSS + directory_pages.CSS
        body = f'<body class="comedy-hub dir-page ch-{directory}">'
    elif look:
        head, css, body = look[0], look[1], f'<body class="{look[2]}">'

    ld = "\n".join(f'<script type="application/ld+json">{json.dumps(b, ensure_ascii=False).replace("</", "<\\/")}</script>' for b in ld_blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{hub_theme.THEME_HEAD_JS}
{ld}
{head}
<style>{seo._HUB_CSS}{hub_theme.BASE_CSS}{_VENUE_CSS}{css}</style>
</head>
{body}
{_SPRITE}
<header>
  <a href="{prefix}" class="logo"><span>Wicked</span> Boston Events</a>
  <nav class="hub-nav">
    {seo._hub_nav(nav or directory, prefix)}
  </nav>
  {hub_theme.THEME_TOGGLE_HTML}
</header>
<main>
{main_html}
</main>
{newsletter_signup_html(prefix)}
<footer>{footer_lead}
  {seo.site_footer_links(prefix)}</footer>
{_VENUE_JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>"""


def _crumbs(site_url, *trail):
    items = [(seo.SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": seo.page_url(p, site_url)}
                                for i, (n, p) in enumerate(items)]}


def venue_kind(v):
    """What the place is, for the page and the nearby cards: the hand-written kind, else from its listings."""
    from collections import Counter

    from neighborhood_pages import _cat_label

    kind = (v.get("info") or venue_info.info_for(v["slug"])).get("kind")
    if kind:
        return kind
    cats = Counter((e.get("category") or "").lower() for e in v["events"] if e.get("category"))
    return f"{_cat_label(cats.most_common(1)[0][0])} venue" if cats else "Venue"


def _main_kind(v):
    """(icon, hue) of the venue's most common listing category, for its tiles."""
    from collections import Counter

    from neighborhood_pages import _KINDS

    cats = Counter((e.get("category") or "").lower() for e in v["events"])
    for c, _ in cats.most_common():
        if c in _KINDS:
            return _KINDS[c]
    return ("calendar", 220)


def _fallback_about(v):
    """A plain description from the listings for a venue with no hand-written one."""
    from collections import Counter

    from neighborhood_pages import _cat_label

    cats = [_cat_label(c).lower() for c, _ in Counter((e.get("category") or "").lower()
                                                       for e in v["events"] if e.get("category")).most_common(3)]
    where = _where_line(v)
    what = (", ".join(cats[:-1]) + f" and {cats[-1]}" if len(cats) > 1 else cats[0]) if cats else "events"
    return f"{v['name']} is a venue{f' in {where}' if where else ''}. Its listings here are mostly {what}."


def _hours_card(info):
    week = venue_info.parse_hours(info.get("hours"))
    if not week:
        return "", None
    rows = []
    labels = venue_info.hours_rows(week)
    # data-days lets the script bold today's row: work out which day numbers each row covers.
    day_of = {name: n for n, name in enumerate(venue_info.DAY_LABELS)}
    for label, text in labels:
        if label == "Every day":
            days = list(range(7))
        elif "–" in label:
            a, b = label.split("–")
            days = list(range(day_of[a], day_of[b] + 1))
        else:
            days = [day_of[label]]
        rows.append(f'<tr data-days="{",".join(map(str, days))}"><td>{escape(label)}</td><td>{escape(text)}</td></tr>')
    data = json.dumps([[list(s) for s in d] if d is not None else None for d in week], separators=(",", ":"))
    src = ('<p class="v-note">Hours from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">'
           'OpenStreetMap</a>. Check with the venue before you go.</p>') if info.get("source") == "osm" else (
           '<p class="v-note">Check with the venue before you go.</p>')
    html = (f'<section class="v-card" id="v-hours" data-week=\'{data}\'><h2>Hours</h2>'
            f'<span class="v-open" id="v-open" hidden></span><table class="v-hours">{"".join(rows)}</table>{src}</section>')
    return html, week


def render_venue_page(v, venues, site_url=None):
    site_url = site_url or seo.get_site_url()
    path = f"venues/{v['slug']}/"
    events = v["events"]
    n = len(events)
    studio = v.get("studio")   # a workout studio (studio_pages.py): classes, not events
    info = v.get("info") or venue_info.info_for(v["slug"])
    kind = venue_kind(v)
    word = ("class", "classes") if studio else ("event", "events")
    about = info.get("about") or _fallback_about(v)
    where = _where_line(v)
    icon, hue = _main_kind(v)
    sample = "; ".join(dict.fromkeys(e.get("name") or "" for e in events[:4]))[:120]
    desc = (f"{about} {n:,} upcoming {word[n != 1]}"
            f"{f', including {sample}' if sample else ''}.")
    if len(desc) > 300:
        desc = desc[:297].rsplit(" ", 1)[0] + "…"
    meta = seo.build_seo_meta_tags(
        title=f"{v['name']} {'Class Schedule' if studio else 'Events & Tickets'} · {seo.SITE_NAME}", description=desc, path=path,
        site_url=site_url, noindex=is_thin_venue(v), feed_path="feed.xml" if v.get("auto") else f"{path}feed.xml",
        feed_title=None if v.get("auto") else f"{v['name']} · {seo.SITE_NAME}")
    hours_html, week = _hours_card(info)
    place = {"@context": "https://schema.org", "@type": _schema_type(kind), "name": v["name"],
             "url": seo.page_url(path, site_url), "description": about,
             "geo": {"@type": "GeoCoordinates", "latitude": v["lat"], "longitude": v["lng"]},
             "address": {"@type": "PostalAddress", "streetAddress": v["address"], "addressLocality": v.get("town") or _borough(v) or "Boston",
                         "addressRegion": "MA", "addressCountry": "US"}}
    if info.get("website"):
        place["sameAs"] = info["website"]
    if info.get("phone"):
        place["telephone"] = info["phone"]
    if week:
        place["openingHours"] = venue_info.schema_hours(week)
    items = [] if studio else [s for s in (seo.event_schema(e, site_url) for e in events[:50]) if s]
    if items:
        place["event"] = items
    crumbs = _crumbs(site_url, ("Classes", "classes/") if studio else ("Venues", "venues/"), (v["name"], path))

    # Header: crumb, kind, name, where, about.
    hood = _neighborhood_link(v)
    crumb = ['<a href="../../classes/">Classes</a>' if studio else '<a href="../">Venues</a>']
    if _borough(v):
        crumb.append(escape(_borough(v)))
    if hood:
        crumb.append(f'<a href="{escape(hood[1])}">{escape(hood[0])}</a>')
    addr = escape(v["address"]) if v["address"] else "Map"
    where_html = (f'<p class="v-where">{escape(where)}{" · " if where else ""}'
                  f'<a href="{escape(_maps_url(v))}" target="_blank" rel="noopener">{addr}</a></p>')

    # Side panel: hours, then the facts.
    facts = []
    if v["address"]:
        facts.append(("Address", f'<a href="{escape(_maps_url(v))}" target="_blank" rel="noopener">{escape(v["address"])}</a>'))
    if info.get("website"):
        host = re.sub(r"^https?://(www\.)?", "", info["website"]).split("/")[0]
        facts.append(("Website", f'<a href="{escape(info["website"])}" target="_blank" rel="noopener">{escape(host)}</a>'))
    if info.get("phone"):
        tel = re.sub(r"[^\d+]", "", info["phone"])
        facts.append(("Phone", f'<a href="tel:{escape(tel)}">{escape(info["phone"])}</a>'))
    for label, text in () if studio else (("Events start", _start_text(events)), ("Tickets", _price_text(events)),
                                          ("When", _nights_text(events))):
        if text:
            facts.append((label, escape(text)))
    if studio and v.get("price"):
        price = escape(v["price"])
        facts.append(("Drop-in", f'<a href="{escape(v["price_url"])}" target="_blank" rel="noopener">{price}</a>' if v.get("price_url") else price))
    if info.get("wheelchair"):
        facts.append(("Wheelchair access", {"yes": "Yes", "limited": "Limited", "no": "No"}[info["wheelchair"]]))
    wide = {"Address", "Website", "Wheelchair access"}
    facts_html = "".join(f'<div{" class=\"wide\"" if k in wide else ""}><dt>{escape(k)}</dt><dd>{val}</dd></div>'
                         for k, val in facts)
    btns = [f'<a class="v-btn primary" href="{escape(_directions_url(v))}" target="_blank" rel="noopener">Directions</a>',
            '<a class="v-btn" href="events.ics">Add to calendar</a>']
    if v.get("auto"):   # no feeds of its own (write_venue_pages)
        btns.pop()
    if studio:
        btns.insert(0, f'<a class="v-btn primary" href="{escape(info["website"])}" target="_blank" rel="noopener">Book on their site</a>')
        btns[1] = btns[1].replace("v-btn primary", "v-btn")
    side = (f'<aside class="v-side">{hours_html}'
            f'<section class="v-card fold-narrow" data-foldbox="venue-facts"><h2 class="fold-head">Good to know{hub_theme.fold_button("the venue")}</h2><dl class="v-facts">{facts_html}</dl></section>'
            f'<div class="v-btns">{"".join(btns)}</div></aside>')

    # Events, with category chips when there's more than one kind of listing.
    from collections import Counter

    from neighborhood_pages import _cat_label
    from template import _is_event_free

    shown = events[:MAX_CARDS]
    cats = Counter((e.get("category") or "").lower() for e in shown if e.get("category"))
    chips = [f'<button type="button" class="chip" data-k="cat" data-v="{escape(c)}" aria-pressed="false">'
             f'{escape(_cat_label(c))}<span>{k}</span></button>' for c, k in cats.most_common(6) if k >= 2]
    if len(chips) < 2:  # one kind of listing: nothing to choose between
        chips = []
    n_free = sum(1 for e in shown if _is_event_free(e))
    if 0 < n_free < len(shown):
        chips.append(f'<button type="button" class="chip" data-k="free" aria-pressed="false">Free<span>{n_free}</span></button>')
    bar = f'<div class="v-bar" role="group" aria-label="Filter events">{"".join(chips)}</div>' if chips else ""
    more = (f'<p class="v-more">Showing the next {len(shown):,} of {n:,} listings.'
            f'{"" if v.get("auto") else " <a href=\"events.ics\">The calendar feed</a> has them all."}</p>') if n > len(shown) else ""
    nb = _nearby(v, venues)
    near_html = ""
    if nb:
        lis = []
        for o, mi in nb:
            oi, oh = _main_kind(o)
            dist = f"{mi:.1f} mi" if mi >= 0.05 else "under 0.1 mi"
            lis.append(f'<li><a href="../{o["slug"]}/"><span class="ic" style="--h:{oh}"><svg><use href="#i-{oi}"/></svg></span>'
                       f'<span><b>{escape(o["name"])}</b><small>{escape(venue_kind(o))} · {dist} · '
                       f'{len(o["events"]):,} upcoming</small></span></a></li>')
        near_html = (f'<nav class="v-near" aria-label="{'Studios' if studio else 'Venues'} nearby"><h2>Nearby {'studios' if studio else 'venues'}</h2><ul>{"".join(lis)}</ul>'
                     + (f'<p class="v-more"><a href="{escape(hood[1])}">Everything happening in {escape(hood[0])} →</a></p>' if hood else "")
                     + "</nav>")
    empty = (f'<p class="v-empty" id="v-empty" hidden>No upcoming {word[1]} listed here right now'
             + (f' — check <a href="{escape(info["website"])}" target="_blank" rel="noopener">the venue\'s website</a>'
                if info.get("website") else "") + '.</p>')
    main_html = f"""  <div class="v-hero" style="--h:{hue}">
    <p class="v-crumb">{" › ".join(crumb)}</p>
    <p class="v-kind"><svg><use href="#i-{icon}"/></svg>{escape(kind)}</p>
    <h1>{escape(v['name'])}</h1>
    {where_html}
    <p class="v-follow">{follow_pages.button('v', v['slug'], v['name'], follow_pages.pin_text(v))}</p>
    <p class="v-about">{escape(about)}</p>
  </div>
  <div class="v-grid">
    <div class="v-main">
      {bar}
      <p class="v-count" id="v-count" data-word="{" ".join(word)}">{n:,} upcoming {word[n != 1]}</p>
      <div id="v-list">{_day_sections(shown)}</div>
      {empty}
      {more}
    </div>
    {side}
  </div>
  {near_html}"""
    lead = "" if v.get("auto") else f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, v["name"])}</p>'
    return _shell(meta, [place, crumbs], main_html, lead, "../../")


# The buttons on /venues/: a place can be in more than one ("Bar & music venue")
_KIND_GROUPS = (
    ("music", "Music", re.compile(r"music|jazz|concert|arena|opera|amphitheat|piano|ballroom", re.I)),
    ("club", "Nightclubs", re.compile(r"nightclub|dance club|^club$|disco|rave", re.I)),
    ("comedy", "Comedy", re.compile(r"comedy|improv", re.I)),
    ("theater", "Theater", re.compile(r"(?<!comedy )theat(?:er|re)|cabaret|playhouse", re.I)),
    ("bar", "Bars", re.compile(r"\bbar\b|\bpub\b|brewery|taproom|beer|lounge|tavern|cider|wine", re.I)),
    ("art", "Museums & art", re.compile(r"museum|galler|\bart\b|arts", re.I)),
    ("film", "Film", re.compile(r"cinema|movie|film", re.I)),
    ("books", "Books", re.compile(r"book|librar|literary|poetry", re.I)),
    ("games", "Games", re.compile(r"game|arcade|chess|bowling", re.I)),
    ("dance", "Dance", re.compile(r"dance (?:studio|school|hall)|social dance", re.I)),
    ("parks", "Parks & outdoors", re.compile(r"park|garden|plaza|beach|pier|farm|running", re.I)),
)


def _kind_groups(v):
    kind = venue_kind(v) or ""
    return " ".join(k for k, _lbl, rx in _KIND_GROUPS if rx.search(kind))


def render_venue_directory(venues, site_url=None):
    """/venues/: every venue that has an indexable page, by city, busiest first, with a search box."""
    import directory_pages
    from template import CITY_LABELS

    site_url = site_url or seo.get_site_url()
    listed = [v for v in venues.values() if not is_thin_venue(v)]
    meta = seo.build_seo_meta_tags(
        title=f"Boston Venues: Upcoming Events at {len(listed):,} Clubs, Bars, Theaters & Stages · {seo.SITE_NAME}",
        description=f"Upcoming concerts, comedy, theater, and parties at {len(listed):,} venues in Boston, "
                    "Cambridge and Somerville, from rock clubs and comedy rooms to museums and concert halls. Updated several times a day.",
        path="venues/", site_url=site_url)
    kinds = {k for v in listed for k in _kind_groups(v).split()}
    places = []
    for v in listed:
        icon, hue = _main_kind(v)
        places.append({"slug": v["slug"], "name": v["name"], "city": v["city"], "ll": (v["lat"], v["lng"]), "events": v["events"],
                       "line": " · ".join(x for x in (venue_kind(v), v["neighborhood"]) if x), "count": len(v["events"]), "count_word": "upcoming",
                       "icon": icon, "hue": hue, "group": icon, "kinds": _kind_groups(v), "alt": CITY_LABELS.get(v["city"], "")})
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "Boston-area venues",
          "url": seo.page_url("venues/", site_url),
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": seo.page_url(f"venues/{v['slug']}/", site_url),
                               "name": v["name"]}
                              for i, v in enumerate(sorted(listed, key=lambda v: -len(v["events"]))[:100])]}
    main_html = directory_pages.render(
        "venues", "Boston Venues", "Clubs, theaters, bars, museums and parks, with what's on next at each. Open one for its full list, "
        "hours where we know them and its own calendar feed.", places,
        [(len(listed), "venues"), (sum(len(v["events"]) for v in listed), "upcoming events")], "venue", "Busy this week",
        "Venue, neighborhood or kind of place", kinds=[(k, lbl) for k, lbl, _rx in _KIND_GROUPS if k in kinds])
    return _shell(meta, [ld, _crumbs(site_url, ("Venues", "venues/"))], main_html, "", "../", directory="venues")


def write_venue_pages(base_dir, venues, site_url=None, keep=()):
    """Write /venues/ and every venue's page + feeds. Returns (files written, sitemap rows).
    Folders under venues/ left over from an earlier local build are removed, but for `keep` (the studios', studio_pages.py)."""
    from page_feeds import write_page_feeds

    site_url = site_url or seo.get_site_url()
    root = os.path.join(base_dir, "venues")
    os.makedirs(root, exist_ok=True)
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in venues and name not in keep:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], [("venues/", "daily", "0.7")]
    path = os.path.join(root, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_venue_directory(venues, site_url))
    written.append(path)
    for slug, v in venues.items():
        d = os.path.join(root, slug)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_venue_page(v, venues, site_url))
        written.append(path)
        if not v.get("auto"):   # there are many of them, and a deploy has room for so many files
            written.extend(write_page_feeds(d, v["events"], f"venues/{slug}/", v["name"],
                                            f"Upcoming events at {v['name']}, {_borough(v) or 'Greater Boston'}.", site_url))
        if not is_thin_venue(v):
            sitemap.append((f"venues/{slug}/", "daily", "0.6"))
    return written, sitemap
