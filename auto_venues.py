"""Venue pages for places nobody has pinned by hand: any venue whose listings give its name, street address and map
location ("Tasty Burger (1301 Boylston St)"). venue_pages.venue_index asks here for events venues_geo._pin_of can't place.

One place is one page however its listings spell it: names at the same address (or within 80 m) are one venue when one
name's words are all in the other's ("Lilypad", "The Lilypad Inman"), and a hand-checked venue there takes them over.
Two places with one name (two Starbucks) are told apart by street. A page keeps its address on the site: they're
remembered in PATH, which the scrape keeps between runs, so what someone follows doesn't change under them.

Not a venue: someone's home, a clinic, an address on its own, "RSVP for address", a street or a corner, a whole neighborhood.
"""
import json
import math
import os
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

import venues_geo as G
from scrapers import EASTERN  # noqa: F401 - server.py dates remember() with it

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "venues", "_auto_venues.json")
MAX_PAGES = 2000       # two files each: Cloudflare Pages takes 20,000 files, and the rest of the site is under 10,000
FORGET_DAYS = 365
_NEAR_M = 80
_GENERIC = set("the at a an and of in on by boston cambridge somerville brookline allston brighton ma mass massachusetts bar club lounge restaurant "
               "cafe grill pub tavern venue theater theatre llc inc".split())
_SAME_STREET_M = 400   # one street address, give or take a town with the same street name
_NOT_A_PLACE = re.compile(
    r"\b(?:tba|tbd|tbc|rsvp|private|secret|undisclosed|location|address|residence|my (?:place|home|apartment)|(?:'s|s') (?:home|house|apartment|apt|place|loft|studio apartment|crib)|"
    r"apartment|apt|clinics?|register|registration|various|multiple|online|virtual|zoom|to be|meet(?:ing)? (?:at|point|up)|corner of|entrance|between|near|outside|in front|parking|"
    r"subway|station|bus stop|pier \d+ meeting)\b|[@#]|https?:|&.*\b(?:st|ave)\b|\b(?:st|street|ave|avenue)\b.*\b(?:and|&)\b", re.I)
_HOME = re.compile(r"\b(?:apt|apartment|unit)\b\.?\s*#?\s*\w+|#\s*\d+[a-z]\b", re.I)
_HOUSE = re.compile(r"^\s*(\d+[a-z]?(?:-\d+)?)\s+(\S.*)$", re.I)


def _words(name):
    t = "".join(c for c in unicodedata.normalize("NFKD", name or "") if not unicodedata.combining(c)).lower()
    t = re.sub(r"['’`.]", "", t.replace("&", " "))
    return re.findall(r"[^\W_]+", t)


def _key_words(name):
    w = _words(name)
    return frozenset(x for x in w if x not in _GENERIC) or frozenset(w)


def _alike(a, b):
    """The same name with a letter or two off ("Jouvay", "Jouvey")? Only asked of places at one address."""
    a, b = " ".join(sorted(a)), " ".join(sorted(b))
    return min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= .8


def _meters(a, b):
    return math.hypot((a[0] - b[0]) * 111000, (a[1] - b[1]) * 111000 * math.cos(math.radians(a[0])))


def place_of(e):
    """(name, lat, lng, street) when an event's venue can have a page, else None."""
    import venue_pages as V

    if e.get("_venue_unknown") or "partiful.com" in str(e.get("url") or ""):   # mostly people's homes
        return None
    raw, address = str(e.get("venue") or ""), str(e.get("address") or "")
    name = V.display_venue(raw)
    if name.count("(") > name.count(")"):
        name = name[:name.rindex("(")].strip()
    street = V.street_line(e)
    if not street or not _HOUSE.match(street) or len(name) < 3 or len(name) > 70 or "," in name:
        return None
    if _HOUSE.match(name) and V._streetish(name) or V._place_only(name) or _NOT_A_PLACE.search(name) or _HOME.search(f"{raw} {address}"):
        return None
    if set(_words(name)) <= set(_words(street)) or not any(c.isalpha() for c in name):
        return None
    point = G._native_point(e)   # none when it's out of the area, or a stand-in several places share
    if not point or any(s in (e.get("_source_venue") or "").lower() for s in G.LOW_TRUST_COORD_SOURCES):
        return None
    return name, *point, street


def area_name(spot):
    """The neighborhood page a place is on, by name ("Davis Square"), or ""."""
    import neighborhood_pages as N
    import neighborhood_themes as T

    if city_of(spot) == "other":
        return ""   # a town of its own
    at = [slug for slug, rings in T.outlines().items() if N.area_info(slug) and any(T._in_ring(spot["lng"], spot["lat"], r) for r in rings)]
    at = at or [slug for slug in N.areas_at(spot["lat"], spot["lng"]) if slug != "brookline"]   # Brookline ends at its town line
    return N.area_info(at[0])["name"] if at else ""


def city_of(spot):
    """The city filter a place is under, by its address: a name can sound like another town ("Cambridge Trust, Boston")."""
    from template import _city_from_address

    return _city_from_address({"address": address_of(spot)}) or "other"


def address_of(spot):
    """"69 Church St, Cambridge, MA": the street, and the town its listings give."""
    import venue_places

    towns = Counter(t for t in (venue_places.town_in(e.get("address")) or venue_places.town_in(e.get("locality")) for e in spot["events"]) if t)
    town = towns.most_common(1)[0][0].title() if towns else ""
    return ", ".join(x for x in (spot["street"], town, "MA") if x)


def _pins():
    pins = list(G.VENUE_COORDINATES.values()) + [p for _n, p in G.VENUE_RULES]
    return {p[4]: p for p in pins if re.search(r"\d", p[3] or "")}.values()   # not the ones that are only an area ("Harvard Square")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return {s: r for s, r in d.items() if isinstance(r, dict) and r.get("name")} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _street_key(street):
    return re.sub(r"[^a-z0-9]+", " ", street.lower()).strip()


class _Spots:
    """Places looked up by where they are: a grid of about 110 m squares, and the street address."""

    def __init__(self):
        self.grid, self.street = {}, {}

    def add(self, spot):
        self.grid.setdefault((round(spot["lat"], 3), round(spot["lng"], 3)), []).append(spot)
        if spot.get("street"):
            self.street.setdefault(_street_key(spot["street"]), []).append(spot)

    def find(self, name, lat, lng, street):
        words, la, ln = _key_words(name), round(lat, 3), round(lng, 3)
        near = [s for i in (-1, 0, 1) for j in (-1, 0, 1) for s in self.grid.get((round(la + i / 1000, 3), round(ln + j / 1000, 3)), ())
                if _meters((lat, lng), (s["lat"], s["lng"])) <= _NEAR_M]
        same = [s for s in self.street.get(_street_key(street), ()) if _meters((lat, lng), (s["lat"], s["lng"])) <= _SAME_STREET_M]
        hits = [s for s in [*same, *near] if words <= s["words"] or s["words"] <= words]
        hits = hits or [s for s in same if _alike(words, s["words"])]
        return max(hits, key=lambda s: (s["words"] == words, bool(s.get("pin")), len(s["words"] & words)), default=None)


def _pinned():
    """(the hand-checked venues as _Spots, their page slugs)"""
    import venue_pages as V

    spots, slugs = _Spots(), set()
    for p in _pins():
        spots.add({"name": p[4], "words": _key_words(p[4]), "lat": p[0], "lng": p[1], "street": (p[3] or "").split(",")[0], "pin": p})
        slugs.add(V.venue_slug(p[4]))
    return spots, slugs


def _known(path, spots, pinned):
    """The remembered places, less those that have since been pinned by hand: their followers are moved to that page."""
    return {s: r for s, r in _load(path or PATH).items()
            if s not in pinned and not spots.find(r["name"], r["lat"], r["lng"], r.get("street", ""))}


def find(events, path=None):
    """[(venue, events)] for events no hand-checked pin places. venue: {"slug", "name", "lat", "lng", "street", "pin"};
    "pin" is the hand-checked venue these listings belong to, if it's one spelled another way."""
    import venue_pages as V

    (spots, pinned), order = _pinned(), []
    known = _known(path, spots, pinned)
    for slug, r in known.items():
        spots.add({"slug": slug, "name": r["name"], "words": _key_words(r["name"]), "lat": r["lat"], "lng": r["lng"], "street": r.get("street", "")})
    groups = {}
    for e in events:
        p = place_of(e)
        if p:
            groups.setdefault((p[0].lower(), round(p[1], 3), round(p[2], 3)), []).append((p, e))
    taken = set(pinned) | set(known)
    for _k, rows in sorted(groups.items(), key=lambda x: (-len(x[1]), x[0])):
        name, lat, lng, street = rows[0][0]
        spot = spots.find(name, lat, lng, street)
        if spot is None:
            slug = V.venue_slug(name)[:70].strip("-")
            if not slug:
                continue
            if slug in taken:
                slug = f"{slug}-{V.venue_slug(street)}"[:88].strip("-")
            if slug in taken:
                continue
            taken.add(slug)
            spot = {"slug": slug, "name": name, "words": _key_words(name), "lat": lat, "lng": lng, "street": street}
            spots.add(spot)
        if "events" not in spot:
            spot["events"], spot["names"] = [], Counter()
            order.append(spot)
        spot["events"] += [e for _p, e in rows]
        spot["names"].update(p[0] for p, _e in rows)
    for s in order:
        if not s.get("pin"):
            s["name"] = s["names"].most_common(1)[0][0]
    keep = sorted((s for s in order if not s.get("pin")), key=lambda s: (s["slug"] not in known, -len(s["events"]), s["slug"]))
    if len(keep) > MAX_PAGES:
        print(f"Warning: {len(keep)} venues without a hand-checked pin, pages for {MAX_PAGES}")
    return [s for s in order if s.get("pin")] + sorted(keep, key=lambda s: -len(s["events"]))[:MAX_PAGES]


def remember(venues, today, path=None):
    """Keep the page addresses given out, so a place still has its own next time. `today` is an ISO date. Returns the file written."""
    from datetime import date

    path = path or PATH
    known = _load(path)
    for v in venues.values():
        if v.get("auto"):
            known[v["slug"]] = {"name": v["name"], "lat": v["lat"], "lng": v["lng"], "street": v["street"], "seen": today}
    limit = date.fromisoformat(today).toordinal() - FORGET_DAYS
    known = {s: r for s, r in known.items() if date.fromisoformat(r.get("seen") or today).toordinal() >= limit}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(known, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(path + ".tmp", path)
    return [path]


def known_slugs(path=None):
    return set(_known(path, *_pinned()))
