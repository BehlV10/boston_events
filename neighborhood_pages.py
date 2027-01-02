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
area's events in place. Neighborhoods joined by "+" make one page (/neighborhoods/davis+union/): _redirects serves the
mix page for all of them, and its script reads the names from the address (area_aliases). neighborhood_v2.py draws the
pages; this module chooses the events and writes the files.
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
from line_icons import ICONS as _ICONS
from scrapers import EASTERN

NEIGHBORHOOD_DAYS = 7
PER_DAY = 100
_SKIP_CATEGORIES = ("services",)
BORDER_M = 120   # listed on a second neighborhood when it is at most this much further from that one's center

CITY_NAMES = {"boston": "Boston", "cambridge": "Cambridge", "somerville": "Somerville", "brookline": "Brookline",
              "quincy": "Quincy"}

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
    # Ends at the city line: Teele Square and East Arlington are as close
    "north-cambridge": {"name": "North Cambridge", "borough": "cambridge", "sub": "north_cambridge", "center": (42.3955, -71.1340), "radius": 1700, "in_outline": True,
                        "about": "Mass Ave from Porter to the Arlington line, Alewife and the Fresh Pond shops: Tilde, the O'Neill library, Russell Field "
                                 "and the bars and offices on Cambridgepark Drive."},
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
    # Quincy: the whole city, so its outline decides, not only the distance (East Milton is closer than Marina Bay)
    "quincy": {"name": "Quincy", "borough": "quincy", "sub": "quincy", "center": (42.2580, -71.0050), "radius": 6500, "in_outline": True,
               "about": "Quincy Center, Wollaston and North Quincy along the Red Line, and Marina Bay: the Thomas Crane library, "
                        "Break Rock Brewing and trivia nights at the neighborhood pubs."},
}
for _slug, _h in NEIGHBORHOODS.items():
    _h.setdefault("place", _h["name"])
    _h.setdefault("short", _h["place"])

# A venue pin's neighborhood label (venues_geo) -> page. Labels with "/" not listed here try each part in turn.
ALIASES = {
    "harvard square": "harvard-square", "central square": "central-square", "kendall square": "kendall-square",
    "kendall square / mit": "kendall-square", "cambridge / mit": "kendall-square", "mit": "kendall-square",
    "inman square": "inman-square", "porter square": "porter-square", "north cambridge": "north-cambridge", "alewife": "north-cambridge", "fresh pond": "north-cambridge",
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
    "quincy": "quincy", "quincy center": "quincy", "north quincy": "quincy", "wollaston": "quincy", "marina bay": "quincy",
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


def area_aliases():
    """{word in an address: [slug]} for names that aren't a page's own: venue neighborhood labels (ALIASES), and each
    page's short name with and without "Square" ("davis", "fort-point", "jp")."""
    if not hasattr(area_aliases, "_cache"):
        out = {}
        for slug, h in NEIGHBORHOODS.items():
            short = venue_pages.venue_slug(h["short"]).removeprefix("the-")
            for a in (short, short.removesuffix("-square"), *(venue_pages.venue_slug(p) for p in h["name"].split(" & "))):
                out.setdefault(a, [slug])
        for label, slug in ALIASES.items():
            out.setdefault(venue_pages.venue_slug(label), [slug])
        area_aliases._cache = {a: s for a, s in out.items() if a and a not in NEIGHBORHOODS}
    return area_aliases._cache


def area_token(slug):
    """The short name for an area in a combined address: "davis" for Davis Square."""
    short = venue_pages.venue_slug(NEIGHBORHOODS[slug]["short"]).removeprefix("the-").removesuffix("-square")
    return short if area_aliases().get(short) == [slug] else slug


def _in_outline(slug, lat, lng):
    """False for a point outside the outline of a page that ends at its town line ("in_outline")."""
    if not NEIGHBORHOODS[slug].get("in_outline"):
        return True
    import neighborhood_themes as T

    return any(T._in_ring(lng, lat, r) or T._dist_to_ring_m(lng, lat, r) <= 60 for r in T.polys_for(slug))


def areas_at(lat, lng):
    """Neighborhoods for a map point: the closest center within its radius, then any other within BORDER_M of tied."""
    try:
        y, x = float(lat), float(lng)
    except (TypeError, ValueError):
        return []
    dists = sorted((_meters(y, x, *h["center"]), slug) for slug, h in NEIGHBORHOODS.items())
    inside = [(d, s) for d, s in dists if d <= NEIGHBORHOODS[s]["radius"] and _in_outline(s, y, x)]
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


def region_events(dated, days=NEIGHBORHOOD_DAYS):
    """Every upcoming Boston-area event (Boston, Cambridge, Somerville, Brookline and beyond) for the next `days` days."""
    event_rank.tag(dated)
    last_day = (datetime.now(EASTERN) + timedelta(days=days)).date()
    events = []
    for e in seo._upcoming(dated, days=days + 1, live=True):
        if e["_time"].date() > last_day:
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES or e.get("sold_out"):
            continue
        events.append(e)
    return {"slug": "greater-boston", "events": events, "near": {}}


def _event_place(e):
    """Neighborhood or city name or town for an event on the Greater Boston page ('Davis Square', 'Cambridge', 'Salem')."""
    slugs = areas_of(e)
    if slugs and area_info(slugs[0]):
        return area_info(slugs[0])["name"]
    import template
    city = template._event_city(e.get("venue"), e.get("_source_venue"), e)
    if city and city != "other":
        return template.CITY_LABELS.get(city, city.title())
    return template.infer_suburb_town(e)


def event_count(n):
    """Distinct events this week: a listing repeated every day counts once."""
    return len(seo._collapse_series(n["events"], split_weekends=True))


def is_thin_neighborhood(n):
    return seo.is_thin(n["events"])


def page_events(n, per_day=PER_DAY):
    """What the page shows: repeating listings once, at most `per_day` a day (or uncapped when None). A day over
    the cap keeps listings spread over the whole day (not just the earliest), in start order."""
    by_day = {}
    for e in seo._collapse_series(n["events"], split_weekends=True):
        by_day.setdefault(e["_time"].date(), []).append(e)
    out = []
    for evs in by_day.values():
        if per_day is not None and len(evs) > per_day:
            step = len(evs) / per_day
            evs = [evs[int(i * step)] for i in range(per_day)]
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
    "cycling class": ("ball", 200), "pilates class": ("spark", 330), "yoga class": ("spark", 265), "strength class": ("ball", 15),   # studio_classes.py
    "boxing class": ("ball", 0), "fitness class": ("ball", 120),
}
_SPRITE = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
           + "".join(f'<symbol id="i-{k}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
                     f'stroke-linecap="round" stroke-linejoin="round">{v}</symbol>' for k, v in _ICONS.items())
           + "</svg>")
# Filter chip labels for categories whose name isn't what a reader would look for.
_CAT_LABELS = {"clubbing": "Nightlife", "dance class": "Dance classes", "books": "Books", "markets": "Markets",
               "outdoors": "Outdoors", "experiences": "Experiences", "gaming": "Games & trivia",
               "cycling class": "Cycling", "pilates class": "Pilates, barre & sculpt", "yoga class": "Yoga", "strength class": "Strength & HIIT",
               "boxing class": "Boxing", "fitness class": "Workout class"}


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
                     ("pg", page), ("pi", int(page_has_picture)), ("sp", int(bool(page) and e.get("_share_page", False)))):
        if val:
            rec[key] = val
    if e.get("_groups"):   # as text: it goes into an attribute the way it is
        rec["gr"] = json.dumps(e["_groups"], ensure_ascii=False, separators=(",", ":"))
    return rec


# What the page scripts read off a row: record key -> attribute. row() in ROW_JS has the same list.
_ROW_DATA = (("hr", "hr"), ("ll", "ll"), ("x", "end"), ("o", "over"), ("pg", "e"), ("pi", "pic"), ("sp", "sp"), ("gr", "h"))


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


def page_rows(n, per_day=PER_DAY, include_place=False):
    """page_events as week.json records (worked out once: the page and its week.json both use them)."""
    if "_rows" not in n:
        rows = []
        for e in page_events(n, per_day=per_day):
            rec = _event_json(e)
            if include_place:
                place = _event_place(e)
                if place:
                    rec["ar"] = place
            rows.append(rec)
        n["_rows"] = rows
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


# Scripts shared by the neighborhood pages (neighborhood_v2.py) and /feed/ (follow_pages.py). `base` is the way to the front page.
ROW_JS = r"""function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function today(){return new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York'}).format(new Date());}
function iso(d){return d.toISOString().slice(0,10);}
function weekend(){var t=today(),d=new Date(t+'T12:00:00Z'),out={},n=0;
  for(var i=0;i<8;i++){var w=d.getUTCDay(); if(w===5||w===6||w===0){out[iso(d)]=1;n++;} else if(n&&w===1) break; d.setUTCDate(d.getUTCDate()+1);} return out;}
function row(r,area,opts){
  opts=opts||{};
  var url=esc(r.u||base), when=r.w?esc(r.w)+'<small>'+esc(r.m)+'</small>':'All<small>day</small>';
  var hasImg=!!r.i;
  var imgHtml=hasImg?'<a class="ev-img" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><svg><use href="#i-'+r.k+'"/></svg><img src="'+esc(r.i)+'" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()"></a>'
    :opts.tile?'<a class="ev-img ev-tile" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><svg><use href="#i-'+r.k+'"/></svg></a>':'';   // its category's icon where the picture would be
  var icoHtml=hasImg?'':'<svg class="ev-ico" aria-hidden="true"><use href="#i-'+r.k+'"/></svg>';
  var v=esc(r.v); if(r.vh&&v) v='<a href="'+esc(base+r.vh)+'">'+v+'</a>';
  var where=[v,esc(r.s)].filter(Boolean).join(' · ');
  var tags=r.f?'<span class="tag free">Free</span>':(r.p?'<span class="tag">'+esc(r.p)+'</span>':'');
  if(opts.border) tags+='<span class="tag border-tag">On border</span>';
  if(area) tags+='<span class="tag area">'+esc(area)+'</span>';
  var extra=icoHtml+tags+(r.a?'<span class="also">'+esc(r.a)+'</span>':'');
  var data=[['hr','hr'],['ll','ll'],['x','end'],['o','over'],['pg','e'],['pi','pic'],['sp','sp'],['gr','h']].map(function(k){return k[0] in r?' data-'+k[1]+'="'+esc(r[k[0]])+'"':'';}).join('');
  var cls='ev'+(opts.stripe?' has-stripe':'');
  var noImg=hasImg?'':' data-no-img';
  var st=opts.accent?' style="--row-accent:'+esc(opts.accent)+'"':'';
  var areaAttr=opts.slug?' data-area-slug="'+esc(opts.slug)+'"':'';
  var bAttr=opts.border?' data-border="1"':'';
  return '<li class="'+cls+'"'+noImg+' data-id="'+r.id+'" data-day="'+r.d+'" data-cat="'+esc(r.c)+'"'+(r.f?' data-free':'')+areaAttr+bAttr+data+st+'><time class="ev-t" datetime="'+r.t+'">'+when+'</time>'
   +imgHtml+'<div class="ev-b"><h3><a href="'+url+'" target="_blank" rel="noopener">'+esc(r.n)+'</a></h3>'
   +(where?'<p class="ev-v">'+where+'</p>':'')+(extra?'<p class="ev-x">'+extra+'</p>':'')+'</div>'
   +'<button type="button" class="ev-star" data-star="'+esc(JSON.stringify([r.n,r.e||0,r.v||'',r.u||'',r.d,'ev_'+r.id]))+'" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button></li>';
}
"""
# Telling areas apart by color, and the map around them. The page has shapes (shapes.json) and hoodHref(slug).
MAP_JS = r"""// Many areas share a subway line's color. Areas shown together each need their own: the first keeps its color, and
// a later one too close to it takes the spare that is furthest from those in use. [light theme, dark theme]
var SPARE=[['#1D4ED8','#60A5FA'],['#15803D','#4ADE80'],['#B45309','#FBBF24'],['#7E22CE','#C084FC'],['#BE123C','#FB7185'],['#0F766E','#2DD4BF'],['#4B5563','#CBD5E1'],['#C2410C','#FB923C']];
function rgb(c){var m=/^#([0-9a-f]{6})$/i.exec(c); return m?[0,2,4].map(function(i){return parseInt(m[1].substr(i,2),16);}):null;}
function apart(a,b){a=rgb(a); b=rgb(b); return a&&b?Math.sqrt(Math.pow(a[0]-b[0],2)+Math.pow(a[1]-b[1],2)+Math.pow(a[2]-b[2],2)):0;}
var hoodBoxes={};
function areaBox(s){var h=shapes.hoods[s], b=hoodBoxes[s]; if(!b){b=hoodBoxes[s]=[999,999,-999,-999]; h.p.forEach(function(r){r.forEach(function(p){b[0]=Math.min(b[0],p[0]); b[1]=Math.min(b[1],p[1]); b[2]=Math.max(b[2],p[0]); b[3]=Math.max(b[3],p[1]);});});} return b;}
function inArea(s,p){
  var q=areaBox(s); if(p[0]<q[0]||p[0]>q[2]||p[1]<q[1]||p[1]>q[3]) return false;
  return shapes.hoods[s].p.some(function(r){var c=false; for(var i=0,j=r.length-1;i<r.length;j=i++) if((r[i][1]>p[1])!==(r[j][1]>p[1])&&p[0]<(r[j][0]-r[i][0])*(p[1]-r[i][1])/(r[j][1]-r[i][1])+r[i][0]) c=!c; return c;});
}
function ctxArea(s,proj){
  var h=shapes.hoods[s], d=h.p.map(function(r){return 'M'+r.map(function(p){return proj(p).join(',');}).join('L')+'Z';}).join('');
  return h.t?'<a href="'+esc(hoodHref(s))+'" class="ctx" tabindex="-1" data-map-add="'+esc(s)+'" data-name="'+esc(h.n)+'" data-short="'+esc(h.t)+'"><title>'+esc(h.n)+'</title><path d="'+d+'"/></a>':'<path class="ctx" d="'+d+'"/>';
}
// What's around the neighborhoods on the map, faintly and by name (surroundings_svg() in neighborhood_themes.py: keep in step)
function around(active,proj,unproj,W,H,taken){
  var a=unproj(0,H), b=unproj(W,0), S=shapes.hoods, cells={}, used={}, out='', names='';
  function ours(p){return active.some(function(s){return inArea(s,p);});}
  var seen=Object.keys(S).filter(function(s){var q=areaBox(s); return active.indexOf(s)<0&&q[0]<b[0]&&q[2]>a[0]&&q[1]<b[1]&&q[3]>a[1];});
  seen.slice().reverse().forEach(function(s){out+=ctxArea(s,proj);});
  function owner(x,y){var at=unproj(x,y); if(ours(at)) return ''; for(var i=0;i<seen.length;i++) if(inArea(seen[i],at)) return seen[i]; return null;}   // '': one of ours, null: water
  for(var x=6;x<W;x+=12) for(var y=6;y<H;y+=12){var o=owner(x,y); if(o) (cells[o]=cells[o]||[]).push([x,y]);}
  var n0=taken.length;
  Object.keys(cells).sort(function(m,n){return cells[n].length-cells[m].length;}).forEach(function(s){
    var spots=cells[s], h=S[s], mx=0, my=0; if(spots.length<5||taken.length-n0>=14||!h.t) return;
    spots.forEach(function(p){mx+=p[0]/spots.length; my+=p[1]/spots.length;});
    function far(p){return Math.pow(p[0]-mx,2)+Math.pow(p[1]-my,2);}
    spots.sort(function(p,q){return far(p)-far(q);});
    // The full name if it stays inside its area (or runs over water), else a nickname such as LES or LIC
    [[h.s,true],[h.k||h.s,false]].some(function(l){
      var text=l[0], half=text.length*2.15+2; if(used[text]||(text===h.s&&spots.length<9)) return false;
      return spots.some(function(p){
        if(p[0]-half<2||p[0]+half>W-2||p[1]<10||p[1]>H-6||taken.some(function(t){return Math.abs(p[0]-t[0])<half+t[2]&&Math.abs(p[1]-t[1])<11;})) return false;
        if([-1,-.6,-.3,0,.3,.6,1].some(function(k){var o=owner(p[0]+k*half,p[1]); return o===''||(l[1]&&o&&o!==s);})) return false;
        used[text]=1; taken.push([p[0],p[1],half]); names+='<text class="ctx-name" x="'+p[0]+'" y="'+(p[1]+2)+'">'+esc(text.toUpperCase())+'</text>'; return true;});
    });
  });
  return [out,names];
}
"""
INFO_JS = r"""// A listing's details, for the panel and the map
function dayWord(iso,epoch){return window.evDayWord?evDayWord(iso,epoch,today(),'America/New_York'):'';}
function info(li){
  var s=JSON.parse(li.querySelector('.ev-star').getAttribute('data-star')), ll=(li.getAttribute('data-ll')||'0,0').split(',').map(Number);
  var v=li.querySelector('.ev-v'), also=li.querySelector('.also'), price=li.querySelector('.tag:not(.area):not(.border-tag):not(.now)'), t=li.querySelector('.ev-t');
  return {title:s[0], epoch:li.hasAttribute('data-hr')?s[1]:0, venue:s[2], url:s[3], iso:s[4], endEpoch:+li.getAttribute('data-end')||0, lat:ll[0], lng:ll[1],
    when:li.hasAttribute('data-hr')?t.firstChild.nodeValue.replace(':00','')+' '+t.lastChild.textContent:s[1]?'all day':'time not listed',
    price:price?price.textContent:'', paid:!!price&&!li.hasAttribute('data-free'), cal:true, slug:li.getAttribute('data-e')||'', sharePage:li.hasAttribute('data-sp'), pic:li.hasAttribute('data-pic'),
    about:'', altHTML:also?also.innerHTML:'', whereHTML:v?v.innerHTML:'', noteHTML:'', hosts:JSON.parse(li.getAttribute('data-h')||'[]'), cat:li.getAttribute('data-cat')||''};
}
function star(li){return li.querySelector('.ev-star');}
"""


# "Make a Reddit post": hidden unless connector/reddit_post.js is here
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
    var got={}, top={}, all=shown().map(function(li){return recs[li.getAttribute('data-id')];})
      .filter(function(r){if(!r||got[r.id]) return false; got[r.id]=1; return true;});
    // Side by side (neighborhood_v2.py) lists one area's week and then the other's: back to the order of one list
    if(list.querySelector('.split-col')) all.sort(function(a,b){return a.t<b.t?-1:a.t>b.t?1:a.n<b.n?-1:1;});
    var most=rank(all);   // also works out `best`
    best.slice(0,most).forEach(function(p){top[p.id]=1;});
    var on={}, rows=all.filter(function(r){return on[r.id]=r.id in byHand?byHand[r.id]:!!top[r.id];});
    list.querySelectorAll('.ev-pick').forEach(function(x){var id=x.parentNode.getAttribute('data-id'); if(id in on) x.checked=on[id];});
    slide.max=all.length; slide.value=rows.length; $('rd-n').textContent=rows.length+' of '+all.length;
    slide.setAttribute('aria-valuetext',rows.length+' of '+all.length+' events');
    msg.textContent=''; $('rd-copy').disabled=$('rd-copy-title').disabled=!rows.length;
    var names=api.names(), place=names.length>1?names.slice(0,-1).join(', ')+' and '+names[names.length-1]:(root.getAttribute('data-place')||names[0]||'');
    var post=rows.length?redditPost({place:place,from:from.value,to:to.value,picks:collapseRepeats(rows.map(pick)),
      site:$('rd-site').checked?{name:root.getAttribute('data-site'),url:root.getAttribute('data-url')||location.href.split('#')[0],area:root.getAttribute('data-name')||place}:null}):{title:'',body:''};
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
    city = {"cambridge": "cambridge", "somerville": "somerville", "quincy": "other"}.get(h["borough"], "boston")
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


def _bar_html(rows):
    """Search, time of day, map, day and category chips, and the notes under them."""
    day_html = "".join(f'<button type="button" class="chip f" data-k="day" data-v="{v}" aria-pressed="{str(v == "week").lower()}">'
                       f'{label}</button>' for v, label in (("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days")))
    cat_html = '<button type="button" class="chip f" data-k="free" aria-pressed="false">Free</button>' + "".join(
        f'<button type="button" class="chip f" data-k="cat" data-v="{escape(c)}" aria-pressed="false">{escape(_cat_label(c))}</button>'
        for c in _top_categories(rows))
    return f"""  <div class="hood-bar">
    <div class="row hood-find"><input type="search" id="hood-find" placeholder="Search events" aria-label="Search the events on this page" autocomplete="off">
      <select id="hood-hours" aria-label="Start time"><option value="">Any time</option><option value="morning">Morning</option><option value="afternoon">Afternoon</option><option value="evening">Evening</option><option value="late">Late</option></select>
      <button type="button" class="chip" id="hood-map-btn" aria-pressed="false">Map</button></div>
    <div class="row hood-chips" data-fade>{day_html}<span class="lbl"></span>{cat_html}</div>
  </div>
  <p class="hood-count"><span id="hood-count" aria-live="polite"></span> <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <p class="hood-empty" id="hood-empty" hidden>Nothing matches. Try fewer words, another day or a nearby neighborhood. <button type="button" class="hood-clear" hidden>Clear filters</button></p>
  <div class="hood-map" hidden><div id="hood-map" role="region" aria-label="Map of the events listed"></div><p id="hood-map-note" role="status"></p></div>
"""


def _events_ld(name, borough, shown, path, site_url):
    return {"@context": "https://schema.org", "@type": "ItemList", "name": f"Events in {name}, {borough}",
            "url": seo.page_url(path, site_url),
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": s}
                                for i, s in enumerate(x for x in (seo.event_schema(e, site_url) for e in shown[:50]) if x)]}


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
                    "Cambridge, Somerville, Brookline and Quincy, including " + ", ".join(NEIGHBORHOODS[s]["name"] for s in listed[:6])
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
        "neighborhood", "Busy this week", "Find a neighborhood",
        extra='<a class="ch-qk" href="mix/" style="text-decoration:none">Combine areas</a>')
    return venue_pages._shell(meta, [venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"))], main_html, "", "../",
                              directory="neighborhoods")


def write_neighborhood_pages(base_dir, hoods, site_url=None, pages=None, region=None):
    """Write /neighborhoods/ and every neighbourhood's page + feeds. Returns (files written, sitemap rows).
    pages: event_pages.event_page_index, so each listing knows the event page its details come from.
    region: optional region_events() dict for /neighborhoods/greater-boston/ (falls back to all events in hoods)."""
    import neighborhood_themes
    import neighborhood_v2
    from page_feeds import write_page_feeds

    if region is None:
        seen, evs = set(), []
        for n in hoods.values():
            for e in n["events"]:
                if id(e) not in seen:
                    seen.add(id(e))
                    evs.append(e)
        evs.sort(key=lambda e: (e["_time"], e.get("name") or ""))
        region = {"slug": "greater-boston", "events": evs, "near": {}}

    by_series = {event_pages.series_key(p["events"][0]): (slug, bool(p["events"][0].get("image"))) for slug, p in (pages or {}).items()}
    links = event_pages.link_counts(pages or {})
    for n in (*hoods.values(), region):
        for e in n["events"]:
            e["_event_page"] = by_series.get(event_pages.series_key(e))
            e["_share_page"] = not event_pages.own_link(e.get("url"), links)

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
    os.makedirs(os.path.join(root, "mix"), exist_ok=True)
    path = os.path.join(root, "mix", "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(neighborhood_v2.render_mix_page(hoods, site_url))
    written.append(path)
    try:
        files = {"index.html": neighborhood_v2.render_region_page(region, hoods, site_url),
                 "week.json": json.dumps(page_rows(region, per_day=None, include_place=True), ensure_ascii=False, separators=(",", ":"))}
        reg_dir = os.path.join(root, "greater-boston")
        os.makedirs(reg_dir, exist_ok=True)
        for name, text in files.items():
            path = os.path.join(reg_dir, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            written.append(path)
    except Exception as e:  # noqa: BLE001 - an unlisted extra; never block the neighborhoods' own pages
        print(f"Warning: failed to write the Greater Boston page: {e}")
    path = os.path.join(root, "areas.json")  # {name: slug} for the "another neighborhood" box
    with open(path, "w", encoding="utf-8") as f:
        json.dump({area_info(s)["name"]: s for s in hoods if area_info(s) and _listed(s, hoods)}, f,
                  ensure_ascii=False, separators=(",", ":"))
    written.append(path)
    # Outlines for the maps of combined neighborhoods, and which listings could be a standout there
    for name, data in (("shapes.json", neighborhood_themes.shapes_payload(hoods)), ("standouts.json", neighborhood_v2.standouts_payload(hoods))):
        path = os.path.join(root, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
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
            f.write(neighborhood_v2.render_page(n, hoods, site_url))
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
