"""A page per Boston-area neighborhood: /neighborhoods/<slug>/, plus the /neighborhoods/ directory.

Ported from nycfunevents.com (nyc_events/neighborhood_pages.py), where neighborhood pages are 4 of the 10
most visited pages: "things to do in Davis Square this week" is how people search, so each page lists the next
NEIGHBORHOOD_DAYS days of events in one place.

Where an event goes (areas_of):
  1. A hand-checked venue pin (venues_geo._pin_of) names its neighborhood ("Harvard Square", "Fenway / Symphony");
     ALIASES turns that label into a page. This is the most reliable, so it wins.
  2. Otherwise the event's map point (venues_geo.resolve_event_geo: pins first, then the feed's own coordinates)
     goes to the closest neighborhood center within that neighborhood's radius, or its feed's neighborhood tag.
  3. With neither, it is on no neighborhood page (it is still on the calendar and the guides).
A point within BORDER_M of being equally close to a second center (a bar on the Central / Kendall line) is listed
on both pages. Centers and radii are drawn from the squares and neighborhood cores people use as landmarks; the
radius keeps a far-off event (a Lowell show) from joining the closest square.

Repeating listings (a gallery show open every day) collapse to one card at their next date, as on the guides.
Fewer than seo.THIN_MIN_EVENTS events or seo.THIN_MIN_VENUES places keeps a page noindex and out of the sitemap.
Each page also gets its own feed.xml and events.ics, and a week.json the page script reads to add a nearby
area's events in place (?with=central-square).
"""

import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime, timedelta
from html import escape

import comedy_hub
import event_pages
import event_panel
import event_rank
import seo
import venue_pages
from scrapers import EASTERN

NEIGHBORHOOD_DAYS = 7
PER_DAY = 100
_SKIP_CATEGORIES = ("services",)
BORDER_M = 120   # listed on a second neighborhood when it is at most this much further from that one's center

CITY_NAMES = {"boston": "Boston", "cambridge": "Cambridge", "somerville": "Somerville", "brookline": "Brookline"}

# slug: name (as people say it), place (for "Things to do in ..."), short, borough (city key; the NYC code's name for it),
# sub (the homepage's area filter, template.SUBAREAS_BY_CITY), center (lat, lng), radius (metres), about.
NEIGHBORHOODS = {
    # Cambridge
    "harvard-square": {"name": "Harvard Square", "borough": "cambridge", "sub": "harvard_sq", "center": (42.3734, -71.1189), "radius": 750,
                       "about": "Mass Ave, Brattle, Church and JFK Streets around the T stop: the Sinclair, Club Passim, the Brattle, "
                                "the Comedy Studio, Harvard Book Store and the Harvard museums and Yard."},
    "central-square": {"name": "Central Square", "borough": "cambridge", "sub": "central_sq", "center": (42.3653, -71.1036), "radius": 650,
                       "about": "Mass Ave between Prospect St and Sidney St: the Middle East, the Cantab, Sonia, the Dance Complex, "
                                "Pandemonium and the bars and clubs along Mass Ave and Brookline St."},
    "kendall-square": {"name": "Kendall Square & MIT", "place": "Kendall Square", "short": "Kendall", "borough": "cambridge", "sub": "kendall_mit",
                       "center": (42.3623, -71.0868), "radius": 750,
                       "about": "Main St, Broadway and Third St around the T stop, the MIT campus and the Cambridge Crossing park."},
    "inman-square": {"name": "Inman Square", "borough": "cambridge", "sub": "inman_sq", "center": (42.3741, -71.1010), "radius": 450,
                     "about": "Cambridge, Hampshire and Prospect Streets where they meet: the Druid, Lilypad and the cafés around them."},
    "porter-square": {"name": "Porter Square", "borough": "cambridge", "sub": "porter_sq", "center": (42.3884, -71.1191), "radius": 700,
                      "about": "Mass Ave north of Harvard to Davis: Toad, Lizard Lounge, the Porter Exchange and the cafés along Mass Ave."},
    "east-cambridge": {"name": "East Cambridge", "borough": "cambridge", "sub": "east_cambridge", "center": (42.3705, -71.0805), "radius": 650,
                       "about": "Cambridge St east of Inman, the CambridgeSide area and Lechmere."},
    # Somerville
    "davis-square": {"name": "Davis Square", "borough": "somerville", "sub": "davis_sq", "center": (42.3967, -71.1223), "radius": 700,
                     "about": "Holland, Elm and College Ave around the T stop: the Somerville Theatre, Crystal Ballroom, the Burren, "
                              "the Rockwell and the bars along Elm St."},
    "union-square": {"name": "Union Square", "borough": "somerville", "sub": "union_sq", "center": (42.3795, -71.0937), "radius": 700,
                     "about": "Somerville Ave, Washington St and Bow St: Bow Market, Arts at the Armory, the Jungle, Sally O'Brien's "
                              "and Boynton Yards."},
    "spring-winter-hill": {"name": "Spring Hill & Winter Hill", "place": "Spring Hill and Winter Hill", "short": "Spring Hill", "borough": "somerville",
                           "sub": "spring_winter_hill", "center": (42.3885, -71.1010), "radius": 800,
                           "about": "Highland Ave and Broadway between Davis and Union: the Central Library, the Growing Center and Magoun Square."},
    "assembly-row": {"name": "Assembly Row & East Somerville", "place": "Assembly Row", "short": "Assembly Row", "borough": "somerville",
                     "sub": "assembly_east", "center": (42.3910, -71.0800), "radius": 900,
                     "about": "Assembly Row on the Mystic, Broadway in East Somerville and the breweries and makers around them."},
    # Boston
    "downtown": {"name": "Downtown & Financial District", "place": "Downtown Boston", "short": "Downtown", "borough": "boston",
                 "sub": "theater_downtown", "center": (42.3567, -71.0577), "radius": 650,
                 "about": "Downtown Crossing, the Financial District, Government Center, Faneuil Hall and Quincy Market."},
    "theater-district": {"name": "Theater District & Chinatown", "place": "the Theater District", "short": "Theater District",
                         "borough": "boston", "sub": "theater_downtown", "center": (42.3511, -71.0637), "radius": 450,
                         "about": "Tremont and Washington Streets below the Common: the Wang, Shubert, Wilbur, Emerson's Colonial "
                                  "and Paramount, the Boch Center and Chinatown."},
    "beacon-hill": {"name": "Beacon Hill & West End", "place": "Beacon Hill", "short": "Beacon Hill", "borough": "boston",
                    "center": (42.3605, -71.0670), "radius": 600,
                    "about": "Beacon Hill, Boston Common and the Public Garden, and the West End around TD Garden and North Station."},
    "north-end": {"name": "North End", "borough": "boston", "sub": "theater_downtown", "center": (42.3647, -71.0545), "radius": 450,
                  "about": "Hanover and Salem Streets, the Old North Church and the harbor side of the North End."},
    "back-bay": {"name": "Back Bay", "borough": "boston", "sub": "back_bay", "center": (42.3500, -71.0805), "radius": 800,
                 "about": "Copley Square, Newbury and Boylston Streets, the Prudential and the Esplanade."},
    "south-end": {"name": "South End", "borough": "boston", "sub": "south_end", "center": (42.3418, -71.0718), "radius": 800,
                  "about": "Tremont St and Washington St from Bay Village to Mass Ave: the BCA, SoWa, Club Café and Wally's."},
    "fenway": {"name": "Fenway & Kenmore", "place": "Fenway and Kenmore", "short": "Fenway", "borough": "boston", "sub": "fenway_kenmore",
               "center": (42.3445, -71.0955), "radius": 950,
               "about": "Fenway Park and Lansdowne St, Kenmore Square, Symphony Hall, the MFA, the Gardner, Berklee and Northeastern."},
    "seaport": {"name": "Seaport & Fort Point", "place": "the Seaport", "short": "Seaport", "borough": "boston", "sub": "seaport_waterfront",
                "center": (42.3500, -71.0450), "radius": 900,
                "about": "Fort Point, the Seaport District, the ICA, Leader Bank Pavilion and the waterfront."},
    "south-boston": {"name": "South Boston", "borough": "boston", "center": (42.3355, -71.0450), "radius": 1300,
                     "about": "Broadway and the bars of Southie, Castle Island and the L Street beaches."},
    "allston": {"name": "Allston", "borough": "boston", "sub": "allston_brighton", "center": (42.3530, -71.1310), "radius": 1000,
                "about": "Harvard Ave, Brighton Ave and Comm Ave: Brighton Music Hall, Paradise, the Allston bars and Boston University's west campus."},
    "brighton": {"name": "Brighton", "borough": "boston", "sub": "allston_brighton", "center": (42.3485, -71.1555), "radius": 1500,
                 "about": "Brighton Center, Oak Square and Cleveland Circle."},
    "jamaica-plain": {"name": "Jamaica Plain", "borough": "boston", "sub": "jp_dorchester", "center": (42.3098, -71.1140), "radius": 1700,
                      "about": "Centre St and South St, Jamaica Pond, the Arnold Arboretum, the Midway Café and Stony Brook."},
    "roxbury": {"name": "Roxbury", "borough": "boston", "sub": "jp_dorchester", "center": (42.3290, -71.0845), "radius": 1300,
                "about": "Nubian Square, Fort Hill and Franklin Park's north side."},
    "dorchester": {"name": "Dorchester", "borough": "boston", "sub": "jp_dorchester", "center": (42.3020, -71.0640), "radius": 2600,
                   "about": "Savin Hill, Fields Corner, Ashmont, Lower Mills and Columbia Point with the JFK Library."},
    "roslindale": {"name": "Roslindale", "borough": "boston", "sub": "jp_dorchester", "center": (42.2860, -71.1290), "radius": 1500,
                   "about": "Roslindale Village and the streets around Adams Park."},
    "charlestown": {"name": "Charlestown", "borough": "boston", "sub": "charlestown_eastie", "center": (42.3765, -71.0600), "radius": 1000,
                    "about": "City Square, the Navy Yard and the USS Constitution, and Bunker Hill."},
    "east-boston": {"name": "East Boston", "borough": "boston", "sub": "charlestown_eastie", "center": (42.3755, -71.0380), "radius": 1500,
                    "about": "Maverick and Central Squares, Piers Park and the waterfront."},
    # Brookline
    "brookline": {"name": "Brookline", "place": "Brookline", "borough": "brookline", "sub": "brookline", "center": (42.3405, -71.1215), "radius": 1500,
                  "about": "Coolidge Corner and the Coolidge Corner Theatre, Brookline Village and Washington Square."},
}
for _slug, _h in NEIGHBORHOODS.items():
    _h.setdefault("place", _h["name"])
    _h.setdefault("short", _h["place"])

# A venue pin's neighborhood label (venues_geo) -> page. Labels with "/" not listed here try each part in turn.
ALIASES = {
    "harvard square": "harvard-square", "central square": "central-square", "kendall square": "kendall-square",
    "kendall square / mit": "kendall-square", "cambridge / mit": "kendall-square", "mit": "kendall-square",
    "inman square": "inman-square", "porter square": "porter-square", "north cambridge": "porter-square",
    "cambridgeport": "central-square", "riverside": "central-square", "east cambridge": "east-cambridge",
    "lechmere": "east-cambridge",
    "davis square": "davis-square", "union square": "union-square", "boynton yards": "union-square", "somerville ave": "union-square",
    "spring hill": "spring-winter-hill", "winter hill": "spring-winter-hill", "magoun square": "spring-winter-hill",
    "assembly row": "assembly-row", "assembly square": "assembly-row", "east somerville": "assembly-row",
    "downtown": "downtown", "downtown crossing": "downtown", "financial district": "downtown", "government center": "downtown",
    "faneuil hall": "downtown", "downtown / financial district": "downtown", "downtown / waterfront": "downtown",
    "theater district": "theater-district", "theatre district": "theater-district", "chinatown": "theater-district",
    "beacon hill": "beacon-hill", "boston common": "beacon-hill", "public garden": "beacon-hill", "west end": "beacon-hill",
    "west end / north station": "beacon-hill", "north station": "beacon-hill",
    "north end": "north-end", "downtown / north end": "north-end",
    "back bay": "back-bay", "copley square": "back-bay", "esplanade": "back-bay", "back bay / fenway": "back-bay",
    "south end": "south-end", "bay village": "south-end",
    "fenway": "fenway", "kenmore": "fenway", "kenmore square": "fenway", "fenway / symphony": "fenway", "museum district": "fenway",
    "fenway / northeastern": "fenway", "fenway / longwood": "fenway", "longwood": "fenway",
    "seaport": "seaport", "fort point": "seaport", "waterfront": "seaport", "seaport district": "seaport",
    "south boston": "south-boston", "southie": "south-boston",
    "allston": "allston", "bu / allston": "allston", "allston / bu": "allston",
    "brighton": "brighton", "chestnut hill / brighton": "brighton", "cleveland circle": "brighton",
    "jamaica plain": "jamaica-plain", "jp": "jamaica-plain",
    "roxbury": "roxbury", "nubian square": "roxbury",
    "dorchester": "dorchester", "dorchester / columbia point": "dorchester", "lower mills": "dorchester", "columbia point": "dorchester",
    "roslindale": "roslindale",
    "charlestown": "charlestown", "navy yard": "charlestown",
    "east boston": "east-boston", "eastie": "east-boston",
    "brookline": "brookline", "coolidge corner": "brookline", "brookline village": "brookline",
}


def _meters(lat1, lng1, lat2, lng2):
    dy = (lat2 - lat1) * 111_000
    dx = (lng2 - lng1) * 111_000 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def city_areas():
    """No second set of areas in Boston (NYC adds the city's own neighborhood map); kept for the shared code."""
    return {}


def area_info(slug):
    return NEIGHBORHOODS.get(slug)


def slug_for_label(label):
    """The page a neighborhood label belongs to ("Fenway / Symphony" -> fenway), or None."""
    t = " ".join((label or "").lower().split())
    if not t:
        return None
    if t in ALIASES:
        return ALIASES[t]
    for part in re.split(r"\s*/\s*", t):
        if part in ALIASES:
            return ALIASES[part]
    return None


def areas_at(lat, lng):
    """Neighborhoods for a map point: the closest center within its radius, then any other within BORDER_M of tied."""
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return []
    dists = sorted((_meters(y, x, *h["center"]), slug) for slug, h in NEIGHBORHOODS.items())
    inside = [(d, s) for d, s in dists if d <= NEIGHBORHOODS[s]["radius"]]
    if not inside:
        return []
    best = inside[0][0]
    return [s for d, s in inside if d - best <= BORDER_M]


def areas_of(e, geo=None):
    """Every neighborhood page an event is listed on (slugs), the one it is in first."""
    from venues_geo import _pin_of, resolve_event_geo

    if "_hoods" in e and geo is None:
        return e["_hoods"]
    slugs = []
    pin = _pin_of(e)
    named = slug_for_label(pin[1][2]) if pin else None
    if named:
        slugs = [named] + [s for s in areas_at(pin[1][0], pin[1][1]) if s != named][:1]
    else:
        g = geo if geo is not None else resolve_event_geo(e)
        if g and g.get("lat") is not None:
            slugs = areas_at(g["lat"], g["lng"])
            tag = slug_for_label(g.get("neighborhood"))
            if tag and (not slugs or tag in slugs):
                slugs = [tag] + [s for s in slugs if s != tag]
        else:
            tag = slug_for_label(e.get("neighborhood"))
            slugs = [tag] if tag else []
    e["_hoods"] = list(dict.fromkeys(slugs))
    return e["_hoods"]


def area_names(e, geo=None):
    """areas_of as display names, for the API ("Davis Square", "Fenway & Kenmore")."""
    return [area_info(s)["name"] for s in areas_of(e, geo) if area_info(s)]


def neighborhood_of(e, geo=None):
    """The neighborhood an event is in, or None."""
    slugs = areas_of(e, geo)
    return slugs[0] if slugs else None


def _usable_geo(e, geo=None):
    """The event's map point, or None."""
    from venues_geo import resolve_event_geo

    if geo is None:
        geo = resolve_event_geo(e)
    return geo if geo and geo.get("lat") is not None else None


def neighborhood_index(dated, days=NEIGHBORHOOD_DAYS):
    """{slug: {"slug", "events", "near"}} for every neighborhood: the next `days` days, start order. "near" counts
    events shared with each other area (borders)."""
    event_rank.tag(dated)
    out = {slug: {"slug": slug, "events": [], "near": {}} for slug in NEIGHBORHOODS}
    last_day = (datetime.now(EASTERN) + timedelta(days=days)).date()
    for e in seo._upcoming(dated, days=days + 1, live=True):
        if e["_time"].date() > last_day:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or e.get("sold_out"):
            continue
        slugs = [s for s in areas_of(e) if area_info(s)]
        for slug in slugs:
            n = out[slug]
            n["events"].append(e)
            for other in slugs:
                if other != slug:
                    n["near"][other] = n["near"].get(other, 0) + 1
    return out


def event_count(n):
    """Distinct events this week: a listing repeated every day counts once."""
    return len(seo._collapse_series(n["events"], split_weekends=True))


def is_thin_neighborhood(n):
    return seo.is_thin(n["events"])


def page_events(n):
    """What the page shows: repeating listings once, at most PER_DAY a day. A day over the cap keeps listings
    spread over the whole day (not just the earliest), in start order."""
    by_day = {}
    for e in seo._collapse_series(n["events"], split_weekends=True):
        by_day.setdefault(e["_time"].date(), []).append(e)
    out = []
    for evs in by_day.values():
        if len(evs) > PER_DAY:
            step = len(evs) / PER_DAY
            evs = [evs[int(i * step)] for i in range(PER_DAY)]
        out.extend(evs)
    return out


# Category -> (icon, hue). The tile stands in for a photo (most listings don't have one); the hue keeps a
# day of music, comedy and classes easy to scan.
_KINDS = {
    "music": ("music", 265), "clubbing": ("moon", 300), "nightlife": ("moon", 300), "party": ("moon", 300),
    "comedy": ("mic", 20), "theater": ("ticket", 345), "film": ("film", 210), "art": ("palette", 40),
    "books": ("book", 160), "talks": ("book", 160), "tech": ("book", 190), "community": ("people", 150),
    "gaming": ("dice", 230), "sports": ("ball", 120), "outdoors": ("tree", 100), "family": ("balloon", 55),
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
_SPRITE = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
           + "".join(f'<symbol id="i-{k}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
                     f'stroke-linecap="round" stroke-linejoin="round">{v}</symbol>' for k, v in _ICONS.items())
           + "</svg>")
# Filter chip labels for categories whose name isn't what a reader would look for.
_CAT_LABELS = {"clubbing": "Nightlife", "dance class": "Dance classes", "books": "Books", "markets": "Markets",
               "outdoors": "Outdoors", "experiences": "Experiences", "gaming": "Games & trivia"}


def _kind(e):
    return _KINDS.get((e.get("category") or "").lower(), ("calendar", 220))


def _event_id(e):
    import hashlib

    key = f'{e.get("name")}|{e["_time"].isoformat()}|{e.get("venue")}|{e.get("url")}'
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:10]


def _event_json(e):
    """One event of week.json: what the page's script needs to draw the same row as _row."""
    from template import _is_event_free, known_end, over_at

    t = e["_time"]
    timed = (t.hour or t.minute) and not e.get("_time_unknown")
    icon, hue = _kind(e)
    rec = {"id": _event_id(e), "d": t.date().isoformat(), "t": t.isoformat(),
           "w": t.strftime("%-I:%M") if timed else "", "m": t.strftime("%p") if timed else "",
           "n": e.get("name") or "Event", "u": e.get("url") or "", "v": venue_pages.display_venue(
               e.get("venue") or e.get("_source_venue") or ""), "s": venue_pages.street_line(e),
           "c": (e.get("category") or "").lower(), "k": icon, "h": hue}
    if not e.get("_time_unknown"):
        rec["e"] = int(t.timestamp())
    if "_rank" in e:
        rec["q"] = e["_rank"]
    if _is_event_free(e):
        rec["f"] = 1
    elif e.get("price"):
        rec["p"] = str(e["price"])[:24]
    if timed:
        rec["hr"] = t.hour
        end = known_end(e)
        if end:
            rec["x"] = int(end.timestamp())   # said on the row; "o" is when the row goes, a guess when there's no end
    rec["o"] = int(over_at(e).timestamp())
    geo = _usable_geo(e)
    if geo:
        rec["ll"] = f'{float(geo["lat"]):.5f},{float(geo["lng"]):.5f}'
    page, page_has_picture = e.get("_event_page") or ("", False)
    for key, val in (("vh", venue_pages.venue_href(e, "")), ("i", e.get("image")), ("a", e.get("_also")),
                     ("pg", page), ("pi", int(page_has_picture))):
        if val:
            rec[key] = val
    return rec


# What the page script reads off a row: record key -> attribute. _HOOD_JS's row() has the same list.
_ROW_DATA = (("hr", "hr"), ("ll", "ll"), ("x", "end"), ("o", "over"), ("pg", "e"), ("pi", "pic"))


def _row(r, prefix="../../", area=None):
    """One listing: time, photo or category tile, title, venue and street, tags. The page script draws the same
    markup from week.json (see _HOOD_JS's row()), so keep the two in step."""
    url = escape(r["u"] or prefix)
    when = (f'{escape(r["w"])}<small>{escape(r["m"])}</small>' if r["w"] else "All<small>day</small>")
    img = (f'<img src="{escape(r["i"])}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
           f'onerror="this.remove()">' if r.get("i") else "")
    venue = escape(r["v"])
    if r.get("vh") and venue:
        venue = f'<a href="{escape(prefix + r["vh"])}">{venue}</a>'
    where = " · ".join(x for x in (venue, escape(r["s"])) if x)
    tags = ('<span class="tag free">Free</span>' if r.get("f") else
            f'<span class="tag">{escape(r["p"])}</span>' if r.get("p") else "")
    if area:
        tags += f'<span class="tag area">{escape(area)}</span>'
    extra = tags + (f'<span class="also">{escape(r["a"])}</span>' if r.get("a") else "")
    data = "".join(f' data-{name}="{escape(str(r[key]))}"' for key, name in _ROW_DATA if key in r)
    return (f'<li class="ev" data-id="{r["id"]}" data-day="{r["d"]}" data-cat="{escape(r["c"])}"'
            f'{" data-free" if r.get("f") else ""}{data}><time class="ev-t" datetime="{r["t"]}">{when}</time>'
            f'<a class="ev-img" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true" '
            f'style="--h:{r["h"]}"><svg><use href="#i-{r["k"]}"/></svg>{img}</a>'
            f'<div class="ev-b"><h3><a href="{url}" target="_blank" rel="noopener">{escape(r["n"])}</a></h3>'
            + (f'<p class="ev-v">{where}</p>' if where else "")
            + (f'<p class="ev-x">{extra}</p>' if extra else "") + "</div>"
            + comedy_hub.star_html(r["n"], r.get("e"), r["v"], r["u"], r["d"], "ev_" + r["id"]) + "</li>")


def _day_sections(rows):
    out, cur, items = [], None, []

    def flush():
        if items:
            d = datetime.fromisoformat(cur)
            out.append(f'<section class="day" data-day="{cur}"><h2>{d.strftime("%A")}<span>{d.strftime("%B")} {d.day}</span>'
                       f'</h2><ul class="evs">{"".join(items)}</ul></section>')

    for r in rows:
        if r["d"] != cur:
            flush()
            cur, items = r["d"], []
        items.append(_row(r))
    flush()
    return "\n".join(out)


def _without_covered(slug, picks):
    """picks less the areas a combined page ("Prospect Heights & Prospect Park") already covers, whether that is
    this page or another pick. Only whole names joined by "&" count: Harlem isn't part of East Harlem, and the
    city's hyphenated areas ("Upper West Side-Lincoln Square") sit beside their namesake, not around it."""
    covered = set()
    for s in [slug, *picks]:
        parts = area_info(s)["name"].split(" & ")
        if len(parts) > 1:
            covered.update(parts)
    return [s for s in picks if area_info(s)["name"] not in covered]


def neighbors_of(slug, hoods, limit=6):
    """The neighborhoods offered as "add nearby" chips: those whose centers are close to this one's (within the two
    radii plus a kilometre) or that share a listed event with it, busiest first."""
    h = area_info(slug)
    touching = {o for o, oh in NEIGHBORHOODS.items()
                if o != slug and _meters(*h["center"], *oh["center"]) <= h["radius"] + oh["radius"] + 1000}
    touching |= set(hoods.get(slug, {}).get("near", {}))
    picks = sorted((s for s in touching if s != slug and s in hoods and area_info(s) and _listed(s, hoods)),
                   key=lambda s: (-event_count(hoods[s]), s))
    return _without_covered(slug, picks)[:limit]


def page_rows(n):
    """page_events as week.json records (worked out once: the page and its week.json both use them)."""
    if "_rows" not in n:
        n["_rows"] = [_event_json(e) for e in page_events(n)]
    return n["_rows"]


def _venue_strip(n, limit=8, width=105):
    """The places with the most listings here this week, as one line of links to their pages. Only places with a venue
    page (e["_venue_slug"], see venue_pages.venue_index), and as many as fit the line (`width` characters); left out
    when there are fewer than three."""
    from venues_geo import _pin_of

    counts, names = {}, {}
    for e in seo._collapse_series(n["events"], split_weekends=True):
        slug, pin = e.get("_venue_slug"), _pin_of(e)
        if slug and pin:
            counts[slug] = counts.get(slug, 0) + 1
            names[slug] = pin[0]
    top, left = [], width
    for s in sorted(counts, key=lambda s: (-counts[s], names[s])):
        if len(top) < limit and len(names[s]) <= left:
            top.append(s)
            left -= len(names[s]) + 3
    if len(top) < 3:
        return ""
    links = " · ".join(f'<a href="../../venues/{s}/">{escape(names[s])}</a>' for s in top)
    return f'<p class="hood-venues" data-fade aria-label="Venues here">{links}</p>'


def _top_categories(rows, limit=5):
    counts = {}
    for r in rows:
        if r["c"]:
            counts[r["c"]] = counts.get(r["c"], 0) + 1
    return [c for c, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n >= 2][:limit]


_HOOD_CSS = """
  main { max-width:880px; }
  #hood [hidden] { display:none !important; }
  .hood-hero { padding:28px 0 6px; }
  .hood-crumb { font-size:13px; color:var(--muted); margin:0 0 10px; }
  .hood-crumb a { color:var(--muted); text-decoration:none; } .hood-crumb a:hover { color:var(--fg); }
  .hood-hero h1 { margin:0; font-weight:400; line-height:1.05; }
  .hood-hero h1 .pre, .hood-hero h1 .post { display:block; font-size:15px; color:var(--muted); letter-spacing:.01em;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
  .hood-hero h1 .pre { margin-bottom:6px; } .hood-hero h1 .post { margin-top:8px; }
  .hood-hero h1 .name { font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif;
    font-size:clamp(32px,4.2vw,44px); letter-spacing:-.01em; }
  .hood-meta { color:var(--muted); font-size:14px; margin:4px 0 0; }
  .hood-meta a { color:var(--accent); text-decoration:none; }
  .hood-venues { margin:12px 0 0; font-size:14px; line-height:1.9; color:var(--muted); }
  .hood-venues a { color:var(--fg); text-decoration:none; } .hood-venues a:hover { color:var(--accent); }
  .hood-near { margin:14px 0 0; } #hood .hood-near .lbl { margin-left:0; }
  .hood-bar { display:none; } .hood-js .hood-bar { display:block; }
  .hood-bar { position:sticky; top:0; z-index:5; background:var(--bg); padding:10px 0; margin:6px 0 0; border-bottom:1px solid var(--border); }
  .hood-find input, .hood-find select { font:inherit; font-size:14px; box-sizing:border-box; height:36px; padding:0 12px; border-radius:999px;
    border:1px solid var(--border); background:var(--card); color:var(--fg); }
  .hood-find input { flex:1 1 0; min-width:0; } .hood-find select { flex:0 0 auto; }
  .hood-find .chip { flex:0 0 auto; min-height:36px; padding:0 16px; font-size:14px; }
  .hood-find [aria-pressed="true"], .hood-find select.on { background:var(--fg); color:var(--bg); border-color:var(--fg); }
  .hood-map { margin:14px 0 0; } .hood-map p { margin:6px 0 0; font-size:13px; color:var(--muted); }
  #hood-map { position:relative; z-index:0; height:380px; border:1px solid var(--border); border-radius:12px; overflow:hidden; background:var(--card); }
  html:not([data-theme="light"]) #hood-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  #hood-map .leaflet-popup-content-wrapper, #hood-map .leaflet-popup-tip { background:var(--card); color:var(--fg); }
  #hood-map .leaflet-popup-content { margin:12px 14px; font-size:13px; }
  .pin-list { list-style:none; margin:4px 0 0; padding:0; }
  .pin-list button { display:block; width:100%; padding:7px 0; border:0; background:none; color:var(--fg); font:inherit; line-height:1.35; text-align:left; cursor:pointer; }
  .pin-list button:hover { color:var(--accent); } .pin-list span { color:var(--muted); }
  .hood-top { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin:0 0 10px; }
  .hood-top .hood-crumb { margin:0; }
  #hood .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  .hood-bar .row + .row { margin-top:8px; }
  #hood .hood-chips { gap:6px; } .hood-chips .chip { padding:6px 10px; }   /* one line on a computer */
  #hood .lbl { font-size:12px; color:var(--muted); margin:0 2px 0 6px; white-space:nowrap; }
  .chip { display:inline-flex; align-items:center; gap:6px; padding:6px 12px; border-radius:999px; font:inherit;
    font-size:13px; line-height:1.2; border:1px solid var(--border); background:transparent; color:var(--fg);
    cursor:pointer; text-decoration:none; white-space:nowrap; }
  .chip:hover { border-color:var(--muted); }
  .chip span { color:var(--muted); font-size:12px; }
  .chip.here { background:var(--fg); color:var(--bg); border-color:var(--fg); cursor:default; }
  .chip.near[aria-pressed="true"] { background:color-mix(in srgb, var(--accent) 18%, transparent);
    border-color:var(--accent); color:var(--fg); }
  .chip.near[aria-pressed="true"] span { color:inherit; }
  .chip.f[aria-pressed="true"] { background:var(--fg); color:var(--bg); border-color:var(--fg); }
  .hood-search { margin-left:auto; }
  .hood-search input { font:inherit; font-size:13px; padding:6px 12px; border-radius:999px; width:190px;
    border:1px solid var(--border); background:var(--card); color:var(--fg); }
  .js-only { display:none !important; } .hood-js .js-only { display:flex !important; }
  .hood-count { font-size:13px; color:var(--muted); margin:10px 0 0; }
  .hood-clear { padding:4px 0; border:0; background:none; color:var(--accent); font:inherit; cursor:pointer; text-decoration:underline; }
  .hood-count .hood-clear { margin-left:6px; }
  .day h2 { font-family:"Iowan Old Style","Palatino Linotype",Palatino,Charter,Georgia,serif; font-weight:400;
    font-size:24px; margin:30px 0 4px; display:flex; gap:10px; align-items:baseline; }
  .day h2 span { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; font-size:13px; color:var(--muted); }
  .evs { list-style:none; margin:0; padding:0; }
  .ev { cursor:pointer; display:grid; grid-template-columns:58px 64px minmax(0,1fr) 44px; gap:14px; align-items:start; padding:14px 0;
    border-top:1px solid var(--border); }
  .evs .ev:first-child { border-top:0; }
  .ev-t { font-size:15px; font-weight:600; font-variant-numeric:tabular-nums; padding-top:2px; }
  .ev-t small { display:block; font-size:11px; font-weight:400; color:var(--muted); text-transform:lowercase; }
  .ev-img { position:relative; width:64px; height:64px; border-radius:10px; overflow:hidden; display:flex;
    align-items:center; justify-content:center; background:hsl(var(--h) 55% 55% / .16); color:hsl(var(--h) 70% 72%); }
  [data-theme="light"] .ev-img { background:hsl(var(--h) 60% 50% / .12); color:hsl(var(--h) 55% 34%); }
  .ev-img svg { width:26px; height:26px; }
  .ev-img img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .ev-b h3 { margin:0; font-size:16px; font-weight:600; line-height:1.3; }
  .ev-b h3 a { color:var(--fg); text-decoration:none; } .ev-b h3 a:hover { text-decoration:underline; }
  .ev-v { margin:3px 0 0; font-size:14px; color:var(--muted); }
  .ev-v a { color:inherit; text-decoration:none; border-bottom:1px solid var(--border); }
  .ev-x { margin:6px 0 0; font-size:12px; color:var(--muted); display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .tag { padding:1px 8px; border-radius:999px; background:var(--card); border:1px solid var(--border); color:var(--fg); }
  .tag.free { background:color-mix(in srgb, var(--green) 16%, transparent); border-color:transparent; color:var(--green); }
  .ev-x .also { color:var(--muted); }
  .tag.area { background:color-mix(in srgb, var(--accent) 16%, transparent); border-color:transparent; color:var(--accent); }
  .hood-empty { margin:0; padding:20px 0; color:var(--muted); }
  .hood-about { margin:36px 0 0; color:var(--muted); font-size:14px; }
  .hood-about summary { cursor:pointer; color:var(--fg); }
  .hood-about p { max-width:680px; }
  .nearby { margin-top:36px; }
  .nearby h2 { font-size:18px; margin:0 0 14px; }
  .nearby ul { list-style:none; padding:0; }
  .nearby li a { display:inline-block; }
  @media (max-width:760px) { .nearby li a { padding:11px 14px; } }
  .nearby p { margin:14px 0 0; font-size:14px; } .nearby p a { color:var(--accent); text-decoration:none; }
  .rd-open { margin:14px 0 0; }
  #hood-reddit { margin:12px 0 0; padding:16px; border:1px solid var(--border); border-radius:12px; background:var(--card); font-size:14px; }
  #hood-reddit h2 { margin:0 0 4px; font-size:17px; } #hood-reddit p { margin:0 0 12px; color:var(--muted); }
  #hood-reddit p:last-child { margin:10px 0 0; }
  #hood-reddit select, #hood-reddit .rd-f input, #hood-reddit textarea { font:inherit; font-size:16px; color:var(--fg); background:var(--bg);
    border:1px solid var(--border); border-radius:8px; padding:6px 8px; }
  #hood-reddit .rd-f { display:block; margin:0 0 10px; color:var(--muted); font-size:13px; }
  #hood-reddit .rd-f input, #hood-reddit textarea { display:block; box-sizing:border-box; width:100%; margin-top:4px; }
  #hood-reddit textarea { font:13px/1.45 ui-monospace,Menlo,Consolas,monospace; resize:vertical; }
  #hood-reddit .chip.here { cursor:pointer; } #hood-reddit .chip:disabled { opacity:.5; cursor:default; }
  .rd-row { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:0 0 10px; }
  #hood-reddit .rd-slide span { color:var(--fg); font-size:14px; } #hood-reddit .rd-slide b { margin-left:6px; }
  #hood-reddit .rd-slide input { padding:0; height:28px; border:0; background:none; accent-color:var(--accent); cursor:pointer; }
  #hood-reddit .rd-chars { margin:-4px 0 12px; font-size:13px; font-variant-numeric:tabular-nums; }
  #hood-reddit .rd-chars.over { color:#e5484d; font-weight:600; }
  .rd-check { display:flex; gap:8px; align-items:center; margin:0 0 12px; }
  .rd-on .ev { grid-template-columns:24px 58px 64px minmax(0,1fr) 44px; }
  .ev-pick { width:20px; height:20px; margin:3px 0 0; accent-color:var(--accent); }
  @media (max-width:640px) {
    .ev { grid-template-columns:46px 52px minmax(0,1fr) 44px; gap:10px; }
    .rd-on .ev { grid-template-columns:22px 46px 52px minmax(0,1fr) 44px; }
    .ev-img { width:52px; height:52px; }
    .hood-search input { width:150px; }
    #hood .row { flex-wrap:nowrap; }
    /* Only the search row stays on screen; the chips scroll away with the page */
    .hood-js .hood-bar { display:contents; }
    .hood-find { position:sticky; top:0; z-index:5; background:var(--bg); padding:8px 0; margin:4px 0 0; }
    .hood-find input, .hood-find select { height:44px; font-size:16px; } .hood-find select { width:116px; padding:0 8px 0 12px; }
    .hood-find .chip { min-height:44px; }
    .hood-chips { padding:2px 0 10px; border-bottom:1px solid var(--border); }
    #hood-map { height:300px; } .pin-list button { padding:11px 0; }
    .ev-v, .ev-x { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .ev-x { flex-wrap:nowrap; } .ev-x .tag { flex:0 0 auto; } .ev-x .also { min-width:0; overflow:hidden; text-overflow:ellipsis; }
    /* Rows that scroll sideways fade out at the right until their end (the script sets .more) */
    #hood [data-fade] { overflow-x:auto; white-space:nowrap; scrollbar-width:none; }
    #hood [data-fade]::-webkit-scrollbar { display:none; }
    #hood [data-fade].more { -webkit-mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); }
  }
""" + event_panel.CSS + "  .ev-panel .ev-where a { color:var(--accent); }\n"

# The page works without this (rows, links to the nearby pages); with it the nearby chips add those areas'
# events to the list in place (from their week.json), and the day and category chips filter.
_HOOD_JS = r"""<script>
(function(){
var root=document.getElementById('hood'); if(!root) return;
document.documentElement.classList.add('hood-js');
var me=root.getAttribute('data-slug'), base=root.getAttribute('data-base');
var list=document.getElementById('hood-list'), countEl=document.getElementById('hood-count');
var serverHTML=list.innerHTML, on=[], day='week', cat='', free=false, words=[], hours='', cache={}, names={}, rd=null;
var find=document.getElementById('hood-find'), hourSel=document.getElementById('hood-hours'), clears=document.querySelectorAll('.hood-clear');
var mapBox=document.getElementById('hood-map'), mapBtn=document.getElementById('hood-map-btn'), mapNote=document.getElementById('hood-map-note'), map=null, pins=null, panel=null;
document.querySelectorAll('.chip.near').forEach(function(a){names[a.getAttribute('data-slug')]=a.getAttribute('data-name');});
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function today(){return new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York'}).format(new Date());}
function iso(d){return d.toISOString().slice(0,10);}
function weekend(){var t=today(),d=new Date(t+'T12:00:00Z'),out={},n=0;
  for(var i=0;i<8;i++){var w=d.getUTCDay(); if(w===5||w===6||w===0){out[iso(d)]=1;n++;} else if(n&&w===1) break; d.setUTCDate(d.getUTCDate()+1);} return out;}
function row(r,area){
  var url=esc(r.u||base), when=r.w?esc(r.w)+'<small>'+esc(r.m)+'</small>':'All<small>day</small>';
  var img=r.i?'<img src="'+esc(r.i)+'" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">':'';
  var v=esc(r.v); if(r.vh&&v) v='<a href="'+esc(base+r.vh)+'">'+v+'</a>';
  var where=[v,esc(r.s)].filter(Boolean).join(' · ');
  var tags=r.f?'<span class="tag free">Free</span>':(r.p?'<span class="tag">'+esc(r.p)+'</span>':'');
  if(area) tags+='<span class="tag area">'+esc(area)+'</span>';
  var extra=tags+(r.a?'<span class="also">'+esc(r.a)+'</span>':'');
  var data=[['hr','hr'],['ll','ll'],['x','end'],['o','over'],['pg','e'],['pi','pic']].map(function(k){return k[0] in r?' data-'+k[1]+'="'+esc(r[k[0]])+'"':'';}).join('');
  return '<li class="ev" data-id="'+r.id+'" data-day="'+r.d+'" data-cat="'+esc(r.c)+'"'+(r.f?' data-free':'')+data+'><time class="ev-t" datetime="'+r.t+'">'+when+'</time>'
   +'<a class="ev-img" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true" style="--h:'+r.h+'"><svg><use href="#i-'+r.k+'"/></svg>'+img+'</a>'
   +'<div class="ev-b"><h3><a href="'+url+'" target="_blank" rel="noopener">'+esc(r.n)+'</a></h3>'
   +(where?'<p class="ev-v">'+where+'</p>':'')+(extra?'<p class="ev-x">'+extra+'</p>':'')+'</div>'
   +'<button type="button" class="ev-star" data-star="'+esc(JSON.stringify([r.n,r.e||0,r.v||'',r.u||'',r.d]))+'" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button></li>';
}
function load(slug){
  if(!cache[slug]) cache[slug]=fetch('../'+slug+'/week.json').then(function(r){return r.ok?r.json():[];}).catch(function(){return [];});
  return cache[slug];
}
// Search: every word typed has to start a word of the listing (title, place, street, category, area), accents aside
function plain(s){return (String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g))||[];}
function matches(li){
  if(!words.length) return true;
  if(!li._t) li._t=' '+plain(li.querySelector('.ev-b').textContent+' '+li.getAttribute('data-cat')).join(' ');
  return words.every(function(w){return li._t.indexOf(' '+w)>=0;});
}
// Morning to noon, afternoon to 5, evening to 9, late until 6 AM: the start times on the home page's buttons
function partOf(h){return h<6||h>=21?'late':h<12?'morning':h<17?'afternoon':'evening';}
function inHours(li){var h=li.getAttribute('data-hr'); return !hours||(h!==null&&partOf(+h)===hours);}
function draw(){
  if(!on.length){list.innerHTML=serverHTML; apply(); return;}
  var slugs=[me].concat(on);
  Promise.all(slugs.map(load)).then(function(all){
    var seen={},rows=[];
    all.forEach(function(rs,i){rs.forEach(function(r){if(!seen[r.id]){seen[r.id]=1;rows.push([r,i?names[slugs[i]]:null]);}});});
    rows.sort(function(a,b){return a[0].t<b[0].t?-1:a[0].t>b[0].t?1:(a[0].n<b[0].n?-1:1);});
    var html='',cur=null,dt;
    rows.forEach(function(x){var r=x[0]; if(r.d!==cur){ if(cur) html+='</ul></section>'; cur=r.d; dt=new Date(r.d+'T12:00:00Z');
      html+='<section class="day" data-day="'+r.d+'"><h2>'+dt.toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})
        +'<span>'+dt.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'})+'</span></h2><ul class="evs">';}
      html+=row(r,x[1]);});
    if(cur) html+='</ul></section>';
    list.innerHTML=html; apply();
  });
}
function apply(){
  var t=today(), we=day==='weekend'?weekend():null, n=0;
  list.querySelectorAll('.day').forEach(function(sec){
    var d=sec.getAttribute('data-day'), dayOk=d>=t&&(day==='week'||(day==='today'&&d===t)||(we&&we[d])), any=false;
    sec.querySelectorAll('.ev').forEach(function(li){
      var ok=dayOk&&(!rd||rd.dayOk(d))&&(!cat||li.getAttribute('data-cat')===cat)&&(!free||li.hasAttribute('data-free'))&&inHours(li)&&matches(li);
      li.hidden=!ok; if(ok){any=true;n++;}
    });
    sec.hidden=!any;
  });
  var where=[root.getAttribute('data-name')].concat(on.map(function(s){return names[s];}));
  var span={week:'in the next 7 days',weekend:'this weekend',today:'today'}[day];
  var narrowed=day!=='week'||cat||free||hours||words.length, custom=on.length||narrowed;
  countEl.textContent=!custom?'':n?(n+' event'+(n===1?'':'s')+' '+span+' in '+(where.length>1?where.slice(0,-1).join(', ')+' and '+where[where.length-1]:where[0])):'';
  var empty=document.getElementById('hood-empty'); empty.hidden=!!n;
  clears.forEach(function(b){b.hidden=!narrowed||(!n&&!empty.contains(b));});
  drawMap();
  var q=on.length?'?with='+on.join(','):location.pathname;
  if(history.replaceState) history.replaceState(null,'',q+location.hash);
  if(rd) rd.sync();
}
// The bar stays on screen, so a filter used halfway down the list goes back to the top of the results.
function results(){
  apply();
  var off=countEl.parentNode.getBoundingClientRect().top-find.parentNode.getBoundingClientRect().bottom; if(off<0) window.scrollBy(0,off);
}
find.addEventListener('input',function(){words=plain(find.value); results();});
hourSel.addEventListener('change',function(){hours=hourSel.value; hourSel.classList.toggle('on',!!hours); results();});
function press(k,v){document.querySelectorAll('.chip.f[data-k='+k+']').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')===v?'true':'false');});}
clears.forEach(function(b){b.addEventListener('click',function(){
  find.value=hourSel.value=hours=cat=''; words=[]; free=false; day='week'; hourSel.classList.remove('on');
  press('day','week'); press('cat',''); press('free',''); results(); find.focus({preventScroll:true});});});

// The map: one pin a place, for whatever the list shows. Leaflet is loaded when it's first opened.
function drawMap(){
  if(!map||mapBox.parentNode.hidden) return;
  var places={}, pts=[], left=0;
  list.querySelectorAll('.day:not([hidden]) .ev:not([hidden])').forEach(function(li){
    var ll=li.getAttribute('data-ll'); if(!ll){left++; return;}
    if(!places[ll]){places[ll]=[]; pts.push(ll.split(',').map(Number));} places[ll].push(li);});
  pins.clearLayers();
  var color=getComputedStyle(root).getPropertyValue('--accent').trim();
  Object.keys(places).forEach(function(ll){
    var lis=places[ll];
    L.circleMarker(ll.split(',').map(Number),{radius:Math.min(13,6+Math.sqrt(lis.length)),weight:1.5,color:'#fff',fillColor:color,fillOpacity:.9})
      .bindPopup(function(){return popup(lis);},{maxWidth:250,minWidth:190,maxHeight:190}).addTo(pins);});
  mapNote.textContent=left?left+(left===1?' event has':' events have')+' no exact address, so '+(left===1?'it isn\'t':'they aren\'t')+' on the map. ':'';
  if(pts.length) map.fitBounds(pts,{padding:[28,28],maxZoom:16,animate:false});
}
function popup(lis){
  var box=document.createElement('div'), name=document.createElement('b'), ul=document.createElement('ul');
  name.textContent=info(lis[0]).venue; ul.className='pin-list'; box.appendChild(name); box.appendChild(ul);
  lis.forEach(function(li){
    var ev=info(li), item=document.createElement('li'), b=document.createElement('button'), when=document.createElement('span');
    b.type='button'; when.textContent=[dayWord(ev.iso,0),ev.when].filter(Boolean).join(', ')+' '; b.appendChild(when); b.appendChild(document.createTextNode(ev.title));
    b.addEventListener('click',function(){if(panel) panel.open(li); else window.open(ev.url,'_blank','noopener');});
    item.appendChild(b); ul.appendChild(item);});
  return box;
}
function openMap(){
  mapBox.parentNode.hidden=false; mapBtn.setAttribute('aria-pressed','true');
  if(!map){
    map=L.map(mapBox,{scrollWheelZoom:false}).setView([40.73,-73.95],12);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
    pins=L.layerGroup().addTo(map);
  }
  map.invalidateSize(); drawMap();
  // All of the map in view, under the bar
  var box=mapBox.getBoundingClientRect(), off=Math.min(box.top-find.parentNode.getBoundingClientRect().height-60,Math.max(0,box.bottom+12-innerHeight));
  if(off) window.scrollBy({top:off,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
}
mapBtn.addEventListener('click',function(){
  if(!mapBox.parentNode.hidden){mapBox.parentNode.hidden=true; mapBtn.setAttribute('aria-pressed','false'); return;}
  if(window.L){openMap(); return;}
  if(mapBtn.disabled) return; mapBtn.disabled=true;
  var css=document.createElement('link'), js=document.createElement('script');
  css.rel='stylesheet'; css.href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'; js.src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
  js.onload=function(){mapBtn.disabled=false; openMap();};
  js.onerror=function(){mapBtn.disabled=false; js.remove(); countEl.textContent='The map could not load. Try again in a moment.';};
  document.head.appendChild(css); document.head.appendChild(js);
});

// A listing's details, for the panel and the map
function dayWord(iso,epoch){return window.evDayWord?evDayWord(iso,epoch,today(),'America/New_York'):'';}
function info(li){
  var s=JSON.parse(li.querySelector('.ev-star').getAttribute('data-star')), ll=(li.getAttribute('data-ll')||'0,0').split(',').map(Number);
  var v=li.querySelector('.ev-v'), also=li.querySelector('.also'), price=li.querySelector('.tag:not(.area)'), t=li.querySelector('.ev-t');
  return {title:s[0], epoch:li.hasAttribute('data-hr')?s[1]:0, venue:s[2], url:s[3], iso:s[4], endEpoch:+li.getAttribute('data-end')||0, lat:ll[0], lng:ll[1],
    when:li.hasAttribute('data-hr')?t.firstChild.nodeValue.replace(':00','')+' '+t.lastChild.textContent:s[1]?'all day':'time not listed',
    price:price?price.textContent:'', paid:!!price&&!li.hasAttribute('data-free'), cal:true, slug:li.getAttribute('data-e')||'', pic:li.hasAttribute('data-pic'),
    about:'', altHTML:also?also.innerHTML:'', whereHTML:v?v.innerHTML:'', noteHTML:''};
}
function star(li){return li.querySelector('.ev-star');}
if(window.eventPanel) panel=eventPanel({card:'#hood-list .ev', root:function(){return new URL(base,location.href);},
  link:function(li){return li.querySelector('h3 a');}, opens:function(li,el){return !!el.closest('h3 a, .ev-img');}, ready:function(){return true;},
  key:function(li){return li.getAttribute('data-id');}, sameDay:function(iso){return list.querySelectorAll('.day[data-day="'+iso+'"] .ev:not([hidden])');},
  at:function(li){var i=info(li); return {epoch:i.epoch,lat:i.lat,lng:i.lng};}, info:info, dayWord:dayWord,
  saved:function(li){return star(li).getAttribute('aria-pressed')==='true';}, save:function(li){star(li).click();}});

// Rows that scroll sideways on phones fade at the right until their end
var fades=document.querySelectorAll('#hood [data-fade]');
function fade(el){el.classList.toggle('more',el.scrollWidth-el.clientWidth-el.scrollLeft>4);}
fades.forEach(function(el){el.addEventListener('scroll',function(){fade(el);},{passive:true}); fade(el);});
window.addEventListener('resize',function(){fades.forEach(fade);});

var rdBtn=document.getElementById('hood-rd-btn');
function reddit(){
  if(rd){rd.toggle(); return;}
  if(rdBtn.disabled) return; rdBtn.disabled=true;
  var s=document.createElement('script'); s.src=rdBtn.getAttribute('data-src');
  s.onerror=function(){rdBtn.disabled=false; s.remove();};
  s.onload=function(){rdBtn.disabled=false; rd=window.hoodReddit({root:root,list:list,esc:esc,today:today,apply:apply,
    names:function(){return [root.getAttribute('data-name')].concat(on.map(function(x){return names[x];}));},
    records:function(){var slugs=[me].concat(on); return Promise.all(slugs.map(load)).then(function(all){var seen={},out=[];
      all.forEach(function(rs,i){rs.forEach(function(r){if(!seen[r.id]){seen[r.id]=1; out.push(Object.assign({},r,{_area:i?names[slugs[i]]:''}));}});}); return out;});}});
    rd.toggle();};
  document.head.appendChild(s);
}
if(rdBtn) rdBtn.addEventListener('click',reddit);
document.querySelectorAll('.chip.near').forEach(function(a){
  a.setAttribute('role','button'); a.setAttribute('aria-pressed','false');
  a.addEventListener('click',function(ev){ev.preventDefault(); var s=a.getAttribute('data-slug'), i=on.indexOf(s);
    if(i<0) on.push(s); else on.splice(i,1); a.setAttribute('aria-pressed',i<0?'true':'false'); draw();});
});
document.querySelectorAll('.chip.f').forEach(function(b){
  b.addEventListener('click',function(){
    var k=b.getAttribute('data-k'), v=b.getAttribute('data-v');
    if(k==='day'){day=v; press('day',v);}
    else if(k==='free'){free=!free; b.setAttribute('aria-pressed',free?'true':'false');}
    else {cat=cat===v?'':v; press('cat',cat);}
    results();
  });
});
var input=document.getElementById('hood-q'), areas=null;
if(input){
  input.addEventListener('focus',function(){ if(areas) return; areas={};
    fetch('../areas.json').then(function(r){return r.json();}).then(function(m){areas=m; var dl=document.getElementById('hood-dl');
      dl.innerHTML=Object.keys(m).sort().map(function(k){return '<option value="'+esc(k)+'">';}).join('');}).catch(function(){});});
  function go(){var v=input.value.trim().toLowerCase(); if(!areas) return;
    for(var k in areas){ if(k.toLowerCase()===v){ location.href='../'+areas[k]+'/'; return; } } }
  input.addEventListener('change',go); input.addEventListener('keydown',function(e){if(e.key==='Enter') go();});
}
var want=(new URLSearchParams(location.search).get('with')||'').split(',').filter(function(s){return names[s];});
want.forEach(function(s){on.push(s); var a=document.querySelector('.chip.near[data-slug="'+s+'"]'); if(a) a.setAttribute('aria-pressed','true');});
if(on.length) draw(); else apply();
function unlisted(){ if(!rdBtn||location.hash!=='#reddit') return; rdBtn.parentNode.hidden=false; if(!rd||document.getElementById('hood-reddit').hidden) reddit(); }
unlisted(); window.addEventListener('hashchange',unlisted);
})();
</script>"""


# "Make a Reddit post" (for a neighborhood subreddit's moderator): not shown to ordinary visitors. Only a link to the
# page's #reddit shows the button and loads this. reddit_post.js is the layout, shared with the connector's make_reddit_post tool; this is the panel.
_REDDIT_PANEL_JS = r"""
window.hoodReddit=function(api){
  var root=api.root, list=api.list, panel=document.getElementById('hood-reddit'), btn=document.getElementById('hood-rd-btn');
  var recs={}, open=false, run=0, count=null, byHand={}, best=[], bestKey='';   // count: the slider, null until it's moved
  panel.innerHTML='<h2>Make a Reddit post</h2>'
    +'<p>Slide to choose how many events, tick or untick any below, then copy. The filters, nearby neighborhoods and dates all apply.</p>'
    +'<div class="rd-row"><label>From <select id="rd-from"></select></label><label>To <select id="rd-to"></select></label>'
    +'</div>'
    +'<label class="rd-f rd-slide"><span>How many events <b id="rd-n"></b></span><input type="range" id="rd-count" min="0" step="1" aria-describedby="rd-how"></label>'
    +'<p id="rd-how">The strongest are added first: our roundup picks, places our roundups keep choosing, then one-off events, with something for every day that has a good one. Weekly nights, classes, support groups and links we avoid on Reddit (Eventbrite, Instagram, Posh) come last.</p>'
    +'<label class="rd-check"><input type="checkbox" id="rd-site" checked> Include one line linking to '+api.esc(root.getAttribute('data-site'))+'</label>'
    +'<label class="rd-f">Title<input id="rd-title" readonly></label>'
    +'<label class="rd-f">Post<textarea id="rd-body" rows="10" readonly aria-describedby="rd-chars"></textarea></label>'
    +'<p id="rd-chars" class="rd-chars"></p>'
    +'<div class="rd-row"><button type="button" class="chip here" id="rd-copy">Copy post</button><button type="button" class="chip" id="rd-copy-title">Copy title</button>'
    +'<button type="button" class="chip" id="rd-close">Close</button><span id="rd-msg" role="status"></span></div>'
    +'<p>On Reddit, switch the post box to Markdown before pasting.</p>';
  function $(id){return document.getElementById(id);}
  var from=$('rd-from'), to=$('rd-to'), body=$('rd-body'), title=$('rd-title'), msg=$('rd-msg'), slide=$('rd-count'), chars=$('rd-chars');
  function pick(r){
    return {title:r.n,url:r.u,venue:r.v,date:r.d,time:r.w?r.t.slice(11,16):null,price:r.p,free:!!r.f,category:r.c,place:r._area,
      also:r.a?r.a.charAt(0).toLowerCase()+r.a.slice(1).replace(/\.$/,''):''};
  }
  // The listed events from strongest to weakest, and how many of them to start with.
  function rank(rows){
    var key=rows.map(function(r){return r.id;}).join();
    if(key!==bestKey){bestKey=key; best=rankPicks(rows.map(function(r){var p=pick(r); p.id=r.id; p.rank=r.q; return p;}));}
    if(count!==null) return Math.min(count,best.length);
    var days={}, good=0;
    best.forEach(function(p){days[p.date]=1; if(postableLink(p.url)&&!isRoutine(p)) good++;});
    return Math.min(good,defaultCount(Object.keys(days).length));
  }
  function shown(){
    var out=[]; list.querySelectorAll('.day').forEach(function(s){ if(!s.hidden) s.querySelectorAll('.ev').forEach(function(li){ if(!li.hidden) out.push(li); }); });
    return out;
  }
  function write(){
    var all=shown().map(function(li){return recs[li.getAttribute('data-id')];}).filter(Boolean), top={};
    var most=rank(all);   // also works out `best`
    best.slice(0,most).forEach(function(p){top[p.id]=1;});
    var on={}, rows=all.filter(function(r){return on[r.id]=r.id in byHand?byHand[r.id]:!!top[r.id];});
    list.querySelectorAll('.ev-pick').forEach(function(x){var id=x.parentNode.getAttribute('data-id'); if(id in on) x.checked=on[id];});
    slide.max=all.length; slide.value=rows.length; $('rd-n').textContent=rows.length+' of '+all.length;
    slide.setAttribute('aria-valuetext',rows.length+' of '+all.length+' events');
    msg.textContent=''; $('rd-copy').disabled=$('rd-copy-title').disabled=!rows.length;
    var names=api.names(), place=names.length>1?names.slice(0,-1).join(', ')+' and '+names[names.length-1]:root.getAttribute('data-place');
    var post=rows.length?redditPost({place:place,from:from.value,to:to.value,picks:collapseRepeats(rows.map(pick)),
      site:$('rd-site').checked?{name:root.getAttribute('data-site'),url:root.getAttribute('data-url'),area:root.getAttribute('data-name')}:null}):{title:'',body:''};
    title.value=post.title; body.value=post.body;
    var n=postLength(post.body), over=n>REDDIT_MAX_CHARS;
    chars.textContent=n.toLocaleString('en-US')+' of '+REDDIT_MAX_CHARS.toLocaleString('en-US')+' characters allowed in a Reddit post'+(over?'. Too long: choose fewer events.':'');
    chars.classList.toggle('over',over);
  }
  function sync(){
    if(!open) return;
    var mine=++run;
    api.records().then(function(rs){
      if(mine!==run||!open) return;
      recs={}; rs.forEach(function(r){recs[r.id]=r;});
      list.querySelectorAll('.ev').forEach(function(li){
        var r=recs[li.getAttribute('data-id')], box=li.querySelector('.ev-pick');
        if(!r) return;
        if(!box){box=document.createElement('input'); box.type='checkbox'; box.className='ev-pick'; box.setAttribute('aria-label','Include '+r.n); li.insertBefore(box,li.firstChild);}
      });
      write();
    });
  }
  function copy(field,what){
    function done(ok){msg.textContent=ok?what+' copied':'Copy didn\u2019t work here: select the text and copy it'; if(!ok){field.focus(); field.select();}}
    if(navigator.clipboard&&navigator.clipboard.writeText) navigator.clipboard.writeText(field.value).then(function(){done(true);},function(){done(false);});
    else {field.focus(); field.select(); var ok=false; try{ok=document.execCommand('copy');}catch(e){} done(ok);}
  }
  function toggle(v){
    open=v; panel.hidden=!v; btn.setAttribute('aria-expanded',v?'true':'false'); root.classList.toggle('rd-on',v);
    if(v) fillDates(); else list.querySelectorAll('.ev-pick').forEach(function(x){x.remove();});
    api.apply();
  }
  function fillDates(){
    if(from.options.length) return;
    var t=api.today(), d=new Date(t+'T12:00:00Z'), html='';
    for(var i=0;i<=7;i++){var iso=d.toISOString().slice(0,10); html+='<option value="'+iso+'">'+shortDate(iso)+'</option>'; d.setUTCDate(d.getUTCDate()+1);}
    from.innerHTML=to.innerHTML=html; to.selectedIndex=6;
  }
  list.addEventListener('change',function(e){ if(e.target.className!=='ev-pick') return;
    byHand[e.target.parentNode.getAttribute('data-id')]=e.target.checked; write(); });
  slide.addEventListener('input',function(){count=Number(slide.value); byHand={}; write();});
  from.addEventListener('change',function(){if(to.value<from.value) to.value=from.value; api.apply();});
  to.addEventListener('change',function(){if(to.value<from.value) from.value=to.value; api.apply();});
  $('rd-site').addEventListener('change',write); $('rd-close').addEventListener('click',function(){toggle(false); btn.focus();});
  $('rd-copy').addEventListener('click',function(){copy(body,'Post');}); $('rd-copy-title').addEventListener('click',function(){copy(title,'Title');});
  return {toggle:function(){toggle(!open);}, sync:sync, dayOk:function(d){return !open||(d>=from.value&&d<=to.value);}};
};
"""


def reddit_js():
    """/neighborhoods/reddit.js: the shared post layout and the page's panel, or "" when the layout file isn't here."""
    if not hasattr(reddit_js, "_cache"):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector", "reddit_post.js")
        try:
            with open(path, encoding="utf-8") as f:
                layout = re.sub(r"(?m)^export ", "", f.read())
            reddit_js._cache = "(function(){\n" + layout + _REDDIT_PANEL_JS + "})();\n"
        except OSError:
            reddit_js._cache = ""
    return reddit_js._cache


def _version(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def _reddit_button():
    js = reddit_js()
    if not js:
        return ""
    return (f'<button type="button" class="chip" id="hood-rd-btn" data-src="../reddit.js?v={_version(js)}" aria-expanded="false" '
            f'aria-controls="hood-reddit">Make a Reddit post</button>')


def _cat_label(c):
    return _CAT_LABELS.get(c) or c.title()


def _borough_label(slug):
    from template import CITY_LABELS

    return CITY_NAMES.get(area_info(slug)["borough"], "")


def _calendar_href(slug):
    h = area_info(slug)
    city = h["borough"] if h["borough"] in ("boston", "cambridge", "somerville") else "boston"
    return f"../../#city={city}&sub={h['sub']}" if h.get("sub") else f"../../#city={city}"


def _listed(slug, hoods):
    """On the directory and in "nearby" lists: a neighborhood when its page isn't thin."""
    return slug in hoods and not is_thin_neighborhood(hoods[slug])


def _others_html(slug, hoods, limit=10):
    """Neighborhoods sharing events with this one, the ones nearby, then the busiest others in the same city."""
    near = sorted(hoods.get(slug, {}).get("near", {}).items(), key=lambda kv: -kv[1])
    order = [s for s, _ in near] + neighbors_of(slug, hoods, limit=20)
    order += sorted((s for s in hoods if area_info(s) and area_info(s)["borough"] == area_info(slug)["borough"]),
                    key=lambda s: -len(hoods[s]["events"]))
    picks = [s for s in dict.fromkeys(order) if s != slug and _listed(s, hoods)]
    picks = _without_covered(slug, picks)[:limit]
    lis = "".join(f'<li><a href="../{o}/">{escape(area_info(o)["name"])} <span>{escape(_borough_label(o))} · '
                  f'{event_count(hoods[o]) if o in hoods else 0:,} this week</span></a></li>' for o in picks)
    return (f'<nav class="nearby" aria-label="Other neighborhoods"><h2>Nearby and other neighborhoods</h2><ul class="hub-hoods">{lis}</ul>'
            f'<p><a href="../">All neighborhoods</a></p></nav>')


def render_neighborhood_page(n, hoods, site_url=None):
    site_url = site_url or seo.get_site_url()
    slug = n["slug"]
    h = area_info(slug)
    path = f"neighborhoods/{slug}/"
    borough = _borough_label(slug)
    shown = page_events(n)
    total = event_count(n)
    sample = "; ".join(dict.fromkeys(e.get("name") or "" for e in shown[:5]))[:150]
    desc = (f"Things to do in {h['short']}, {borough} this week: {total:,} event{'s' if total != 1 else ''}"
            f"{f', including {sample}' if sample else ''}. Updated several times a day.")
    meta = seo.build_seo_meta_tags(
        title=f"Things to Do in {h['place']} This Week · {h['name']}, {borough} Events",
        description=desc, path=path, site_url=site_url, noindex=is_thin_neighborhood(n),
        feed_path=f"{path}feed.xml", feed_title=f"{h['name']} · {seo.SITE_NAME}")
    lst = {"@context": "https://schema.org", "@type": "ItemList", "name": f"Events in {h['name']}, {borough}",
           "url": seo.page_url(path, site_url),
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": s}
                               for i, s in enumerate(x for x in (seo.event_schema(e, site_url) for e in shown[:50]) if x)]}
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), (h["name"], path))
    rows = page_rows(n)
    near = neighbors_of(slug, hoods)
    near_html = "".join(
        f'<a class="chip near" href="../{s}/" data-slug="{s}" data-name="{escape(area_info(s)["name"])}">'
        f'+ {escape(area_info(s)["name"])} <span>{event_count(hoods[s]):,}</span></a>' for s in near)
    near_row = (f'<div class="row hood-near" data-fade><span class="lbl">Add nearby</span>{near_html}</div>'
                if near_html else "")
    day_html = "".join(f'<button type="button" class="chip f" data-k="day" data-v="{v}" aria-pressed="{str(v == "week").lower()}">'
                       f'{label}</button>' for v, label in (("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days")))
    cat_html = '<button type="button" class="chip f" data-k="free" aria-pressed="false">Free</button>' + "".join(
        f'<button type="button" class="chip f" data-k="cat" data-v="{escape(c)}" aria-pressed="false">{escape(_cat_label(c))}</button>'
        for c in _top_categories(rows))
    more = (f" The busiest days show the first {PER_DAY}; the calendar has them all." if total > len(shown) else "")
    count = (f"{total:,} event{'s' if total != 1 else ''} in the next {NEIGHBORHOOD_DAYS} days." if shown else
             "Nothing listed here in the next week yet. The calendar updates several times a day.")
    about = (f'<details class="hood-about"><summary>What counts as {escape(h["name"])}</summary>'
             f'<p>{escape(h["about"])} Places within a block or two of the edge are listed on both neighborhoods\' pages.</p></details>'
             if h.get("about") else "")
    main_html = f"""  {_SPRITE}
  <div id="hood" data-slug="{slug}" data-name="{escape(h['name'])}" data-place="{escape(h['place'])}" data-base="../../"
    data-site="{escape(seo.SITE_NAME)}" data-url="{escape(seo.page_url(path, site_url))}">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / {escape(borough)}</p>
      <label class="hood-search js-only"><input id="hood-q" list="hood-dl" placeholder="Find an area" aria-label="Go to another neighborhood"><datalist id="hood-dl"></datalist></label></div>
    <h1><span class="pre">Things to do in</span><span class="name">{escape(h['name'])}</span><span class="post">this week</span></h1>
    <p class="hood-meta">{count}{more} <a href="{escape(_calendar_href(slug))}">Full calendar</a></p>
    {_venue_strip(n)}
  </div>
  {near_row}
  <div class="hood-bar">
    <div class="row hood-find"><input type="search" id="hood-find" placeholder="Search events" aria-label="Search the events on this page" autocomplete="off">
      <select id="hood-hours" aria-label="Start time"><option value="">Any time</option><option value="morning">Morning</option><option value="afternoon">Afternoon</option><option value="evening">Evening</option><option value="late">Late</option></select>
      <button type="button" class="chip" id="hood-map-btn" aria-pressed="false">Map</button></div>
    <div class="row hood-chips" data-fade>{day_html}<span class="lbl"></span>{cat_html}</div>
  </div>
  <p class="hood-count"><span id="hood-count" aria-live="polite"></span> <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <p class="hood-empty" id="hood-empty" hidden>Nothing matches. Try fewer words, another day or a nearby neighborhood. <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <div class="hood-map" hidden><div id="hood-map" role="region" aria-label="Map of the events listed"></div><p id="hood-map-note" role="status"></p></div>
  <div class="rd-open js-only" hidden>{_reddit_button() if shown else ""}</div>
  <section id="hood-reddit" aria-label="Make a Reddit post" hidden></section>
  <div id="hood-list">{_day_sections(rows)}</div>
  {about}
  {_others_html(slug, hoods)}
  </div>
<script src="../panel.js?v={_version(event_panel.script())}"></script>
{_HOOD_JS}"""
    lead = f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, h["name"])}</p>'
    return _shell(meta, [lst, crumbs], main_html, lead, "../../")


def _middle(n):
    """(lat, lng) in the middle of a neighborhood's listings, for Near me and the map on /neighborhoods/."""
    from venues_geo import resolve_event_geo

    pts = [(g["lat"], g["lng"]) for g in (resolve_event_geo(e) or {} for e in n["events"]) if g.get("lat") and g.get("lng")]
    if not pts:
        return None
    mid = len(pts) // 2
    return sorted(p[0] for p in pts)[mid], sorted(p[1] for p in pts)[mid]


def _mostly(events, limit=3):
    """ "Comedy, music and theater": what a neighborhood has most of this week."""
    from collections import Counter

    cats = Counter(_cat_label(c) for c in ((e.get("category") or "").lower() for e in events) if c and c != "other")
    top = [c if i == 0 else c.lower() for i, (c, _n) in enumerate(cats.most_common(limit))]
    return ", ".join(top[:-1]) + f" and {top[-1]}" if len(top) > 1 else "".join(top)


def render_neighborhood_directory(hoods, site_url=None):
    import directory_pages
    from template import CITY_LABELS

    site_url = site_url or seo.get_site_url()
    listed = [s for s in hoods if area_info(s) and _listed(s, hoods)]
    meta = seo.build_seo_meta_tags(
        title=f"Boston Neighborhoods: Things to Do This Week · {seo.SITE_NAME}",
        description=f"This week's events neighborhood by neighborhood across {len(listed):,} neighborhoods and squares in Boston, "
                    "Cambridge, Somerville and Brookline, including " + ", ".join(NEIGHBORHOODS[s]["name"] for s in listed[:6])
                    + ". Updated several times a day.",
        path="neighborhoods/", site_url=site_url)
    places = []
    for s in listed:
        info, events = area_info(s), seo._collapse_series(hoods[s]["events"])
        icon, hue = venue_pages._main_kind({"events": events})
        places.append({"slug": s, "name": info["name"], "city": info["borough"], "ll": _middle(hoods[s]), "events": events,
                       "line": _mostly(events), "count": len(events), "count_word": "this week", "icon": icon, "hue": hue,
                       "group": info["borough"], "alt": CITY_NAMES.get(info["borough"], "")})
    # Each listing once, though border places are in two neighborhoods and a daily one repeats all week
    week = sorted({id(e): e for s in listed for e in hoods[s]["events"]}.values(), key=lambda e: e["_time"])
    main_html = directory_pages.render(
        "neighborhoods", "Boston Neighborhoods", f"What's on over the next {NEIGHBORHOOD_DAYS} days, area by area. "
        "Places on a border count in both.", places,
        [(len(listed), "neighborhoods"), (len(seo._collapse_series(week)), "events this week")],
        "neighborhood", "Busy this week", "Find a neighborhood")
    return venue_pages._shell(meta, [venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"))], main_html, "", "../",
                              directory="neighborhoods")


def _shell(meta, ld_blocks, main_html, footer_lead, prefix):
    html = venue_pages._shell(meta, ld_blocks, main_html, footer_lead, prefix)
    return html.replace("</style>", _HOOD_CSS + "</style>", 1)


def write_neighborhood_pages(base_dir, hoods, site_url=None, pages=None):
    """Write /neighborhoods/ and every neighbourhood's page + feeds. Returns (files written, sitemap rows).
    pages: event_pages.event_page_index, so each listing knows the event page its details come from."""
    from page_feeds import write_page_feeds

    by_series = {event_pages.series_key(p["events"][0]): (slug, bool(p["events"][0].get("image"))) for slug, p in (pages or {}).items()}
    for n in hoods.values():
        for e in n["events"]:
            e["_event_page"] = by_series.get(event_pages.series_key(e))

    site_url = site_url or seo.get_site_url()
    root = os.path.join(base_dir, "neighborhoods")
    os.makedirs(root, exist_ok=True)
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in hoods:
            shutil.rmtree(os.path.join(root, name))
    written, sitemap = [], [("neighborhoods/", "daily", "0.7")]
    path = os.path.join(root, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_neighborhood_directory(hoods, site_url))
    written.append(path)
    path = os.path.join(root, "areas.json")  # {name: slug} for the "another neighborhood" box
    with open(path, "w", encoding="utf-8") as f:
        json.dump({area_info(s)["name"]: s for s in hoods if area_info(s) and _listed(s, hoods)}, f,
                  ensure_ascii=False, separators=(",", ":"))
    written.append(path)
    for name, js in (("reddit.js", reddit_js()), ("panel.js", event_panel.script())):
        if js:
            path = os.path.join(root, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(js)
            written.append(path)
    for slug, n in hoods.items():
        h = area_info(slug)
        if not h:
            continue
        d = os.path.join(root, slug)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_neighborhood_page(n, hoods, site_url))
        written.append(path)
        path = os.path.join(d, "week.json")  # the page script reads a nearby area's events from here
        with open(path, "w", encoding="utf-8") as f:
            json.dump(page_rows(n), f, ensure_ascii=False, separators=(",", ":"))
        written.append(path)
        written.extend(write_page_feeds(d, n["events"], f"neighborhoods/{slug}/", h["name"],
                                        f"This week's events in {h['name']}, {_borough_label(slug)}.", site_url))
        if not is_thin_neighborhood(n):
            sitemap.append((f"neighborhoods/{slug}/", "daily", "0.7"))
    return written, sitemap
