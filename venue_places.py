"""Pins and street addresses for listings that don't bring their own.

Two passes over a finished crawl, after every source has been read:

1. pin_addresses(): a listing with a street address and no usable point gets the building's point from the state's
   address list (MassGIS), or failing that the US Census geocoder's estimate along the street. Both are free, no key.
   A source's own point far from the address it gives is replaced too. Answers are kept in
   .cache/venues/_geocodes.json, so each address is asked once.
2. share_places(): a listing that only names its venue takes the pin and address our other sources give for that
   venue. Meetup's "Ultimate Tango School of Dance (Malden)" comes with 349 Washington St from one feed and with
   nothing from another.

Neither pass moves a venue we already have a good point for, or replaces a street address a source gave.
The counterpart in nyc_events is scrapers._apply_geocodes() and _apply_learned_pins().
"""
import collections
import json
import os
import re
import time
import unicodedata

import venues_geo

MASSGIS = ("https://arcgisserver.digital.mass.gov/arcgisserver/rest/services/MassGISStatewideGeocodeService"
           "/GeocodeServer/findAddressCandidates")
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
GEOCODE_BUDGET_SECS = 150   # the whole crawl has 25 minutes; what doesn't fit is asked on the next run
RETRY_MISS_SECS = 30 * 86400
SAME_PLACE_METERS = 150
OTHER_BRANCH_METERS = 300
WRONG_POINT_METERS = 300    # a source's own point this far from its own address is a mistake (or another town's centre)

# ---- towns and addresses ------------------------------------------------------------------------

_BOSTON = ("boston", "allston", "brighton", "charlestown", "jamaica plain", "dorchester", "dorchester center", "roxbury",
           "roxbury crossing", "south boston", "east boston", "mattapan", "roslindale", "hyde park", "west roxbury",
           "mission hill", "back bay", "beacon hill", "north end", "south end", "fenway", "seaport", "readville")
_NEWTON = ("newton", "newton centre", "newton center", "newtonville", "west newton", "newton highlands",
           "newton upper falls", "newton lower falls", "auburndale", "waban", "nonantum")
_TOWNS = {t: "boston" for t in _BOSTON}
_TOWNS.update({t: "newton" for t in _NEWTON})
_TOWNS.update({t: t for t in (
    "acton", "amesbury", "andover", "arlington", "ashland", "attleboro", "bedford", "belmont", "beverly", "billerica",
    "boxborough", "braintree", "bridgewater", "brockton", "brookline", "burlington", "cambridge", "canton", "carlisle",
    "chelmsford", "chelsea", "chestnut hill", "cohasset", "concord", "danvers", "dedham", "dover", "duxbury", "easton",
    "everett", "foxborough", "framingham", "franklin", "gloucester", "groton", "hanover", "haverhill", "hingham",
    "holbrook", "holliston", "hopkinton", "hudson", "hull", "ipswich", "lawrence", "lexington", "lincoln", "littleton",
    "lowell", "lynn", "lynnfield", "malden", "manchester-by-the-sea", "mansfield", "marblehead", "marlborough",
    "marshfield", "maynard", "medfield", "medford", "medway", "melrose", "methuen", "middleton", "milford", "millis",
    "milton", "nahant", "natick", "needham", "newburyport", "norfolk", "north andover", "north reading", "northborough",
    "norwell", "norwood", "peabody", "pembroke", "plymouth", "quincy", "randolph", "reading", "revere", "rockland",
    "rockport", "salem", "saugus", "scituate", "sharon", "sherborn", "shrewsbury", "somerville", "southborough",
    "stoneham", "stoughton", "stow", "sudbury", "swampscott", "taunton", "tewksbury", "topsfield", "wakefield", "walpole",
    "waltham", "watertown", "wayland", "wellesley", "wenham", "westborough", "westford", "weston", "westwood", "weymouth",
    "wilmington", "winchester", "winthrop", "woburn", "worcester", "wrentham")})
_TOWNS.update({"foxboro": "foxborough", "marlboro": "marlborough", "east walpole": "walpole", "babson park": "wellesley",
               "wellesley hills": "wellesley", "needham heights": "needham", "south weymouth": "weymouth",
               "east weymouth": "weymouth", "north weymouth": "weymouth", "north quincy": "quincy", "west medford": "medford",
               "north billerica": "billerica", "south easton": "easton", "north easton": "easton"})

_SUFFIX = (r"st|street|ave|avenue|av|blvd|boulevard|rd|road|pl|place|pkwy|parkway|dr|drive|ln|lane|ter|terrace|sq|square|"
           r"way|plaza|plz|hwy|highway|ct|court|tpke|turnpike|row|wharf|cir|circle|mall|path|pike|park|broadway|fenway|"
           r"riverway|arborway|jamaicaway")
_STREET_RE = re.compile(
    r"(?<![\w.-])(\d{1,5})(?:\s?[-–]\s?\d{1,5})?[A-Da-d]?\s+((?:[NSEW]\.?\s+)?(?:(?:broadway|fenway|riverway|arborway|jamaicaway)"
    r"|(?:[A-Za-z0-9.'’&-]+\s+){1,4}?(?:" + _SUFFIX + r"))(?:\s+(?:N|S|E|W|North|South|East|West))?)\b\.?(?!['’])", re.I)
_ZIP_RE = re.compile(r"\b(0[12]\d{3})\b")
_ELSEWHERE_RE = re.compile(r",\s*(?!MA\b)(?:NH|RI|CT|ME|VT|NY|NJ|PA|CA|FL|TX|IL|DC)\b(?:\s+\d{5})?\s*(?:,|$)"
                           r"|\b(?:new hampshire|rhode island|connecticut|new york)\b", re.I)
# Too far for a night out: outside New England (a ski group's Vermont weekend leaves from here)
_FAR_RE = re.compile(r",\s*(?!(?:MA|NH|RI|CT|ME|VT)\b)(?:A[KLRZ]|C[AO]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[DINOST]|N[CDEJMVY]|O[HKR]|PA|"
                     r"S[CD]|T[NX]|UT|VA|W[AIVY])\b(?:\s+\d{5})?\s*(?:,|$)|\b[A-Z][a-z]+,? (?:FL|TX|CA|NY|IL|NC|DC) \d{5}\b|\bCanada\b")
_ABBREVIATED = ((re.compile(r"^mass\.?\s+(ave\b)", re.I), r"Massachusetts \1"),
                (re.compile(r"^comm\.?\s+(ave\b)", re.I), r"Commonwealth \1"),
                (re.compile(r"^jfk\s", re.I), "John F Kennedy "))


def _clean(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip()


def town_in(text):
    """The town that a comma, bracket or dash part of `text` is: "Harvard Ave, Allston, MA" -> "boston". A town inside a
    longer part doesn't count: "Lexington St" and "Concord Conservatory" aren't in those towns."""
    parts = re.split(r"[,()]| [-–—] ", _clean(text).lower())
    for part in reversed(parts):
        part = re.sub(r"\b(?:massachusetts|ma|usa|us|united states)\b\.?|\b0\d{4}(?:-\d{4})?\b", " ", part).strip(" .")
        if part in _TOWNS:
            return _TOWNS[part]
    return None


def out_of_state(text):
    text = _clean(text)
    return bool(_ELSEWHERE_RE.search(text) or _FAR_RE.search(text))


# A promoter's night in another city, listed with no address: the venue and the title both name the city
_FAR_CITY_RE = re.compile(r"\b(?:san diego|los angeles|san francisco|las vegas|new york|brooklyn|philadelphia|chicago|miami|atlanta|"
                          r"washington dc|seattle|denver|austin|dallas|houston|nashville|new orleans|toronto|montreal)\b")


def far_away(event):
    """True when the event's own address is outside New England, or it has none and its venue and title name a city that is."""
    address = _clean(event.get("address"))
    if address:
        return bool(_FAR_RE.search(address))
    cities = lambda text: set(_FAR_CITY_RE.findall(_clean(text).lower()))
    return bool(cities(event.get("venue")) & cities(event.get("name")))


def other_state_party(event):
    """A Partiful party in New Hampshire or Rhode Island: its Boston page reaches that far, as Posh's does. Ski trips and
    hikes that leave from here come from other sources and stay."""
    return "partiful.com/" in (event.get("url") or "") and out_of_state(event.get("address"))


def street_address(text):
    """{"house", "street", "town", "zip", "area"} of a street address in Massachusetts, or None. "area" is the part of
    Boston or Newton it names: 690 Washington St is a different building in Dorchester than downtown."""
    text = _clean(text)
    if not text or _ELSEWHERE_RE.search(text):
        return None
    m = _STREET_RE.search(text)
    if not m:
        return None
    street = re.sub(r"\s+", " ", m.group(2)).strip()
    for rx, full in _ABBREVIATED:
        street = rx.sub(full, street)
    rest = text[m.end():]
    zips = _ZIP_RE.findall(rest)
    town = town_in(rest) or town_in(text[:m.start()])
    if not town and not zips:
        return None
    parts = [re.sub(r"\bma\b\.?|\b0\d{4}\b", " ", p).strip(" .") for p in re.split(r"[,()]", rest.lower())]
    area = next((p for p in parts if p in _TOWNS and p not in _TOWNS.values()), None)
    return {"house": m.group(1), "street": street, "town": town, "zip": zips[0] if zips else None, "area": area}


_STREET_WORDS = {"street": "st", "avenue": "ave", "av": "ave", "boulevard": "blvd", "road": "rd", "place": "pl",
                 "parkway": "pkwy", "drive": "dr", "lane": "ln", "terrace": "ter", "square": "sq", "plaza": "plz",
                 "highway": "hwy", "court": "ct", "turnpike": "tpke", "circle": "cir", "saint": "st", "mount": "mt",
                 "wharf": "whrf",
                 "north": "n", "south": "s", "east": "e", "west": "w"}


def _street_words(street):
    words = [_STREET_WORDS.get(w, w) for w in re.sub(r"[^a-z0-9 ]", " ", _clean(street).lower().replace("'", "")).split()]
    return tuple(w for w in words if w not in ("n", "s", "e", "w"))


def _address_id(parts):
    return parts["house"], _street_words(parts["street"])[:-1] or _street_words(parts["street"])


# ---- geocoding ----------------------------------------------------------------------------------

def _query(parts, town):
    return f"{parts['house']} {parts['street']}, {town.title() if town else ''} MA {parts['zip'] or ''}".replace("  ", " ").strip()


def _accept(parts, match):
    """The point of a Census match, if it is the address we asked for: same house, street and town (or ZIP)."""
    got = _clean(match.get("matchedAddress"))
    fields = [f.strip() for f in got.split(",")]
    if len(fields) < 4 or fields[-2].upper() != "MA":
        return None
    house, _, street = fields[0].partition(" ")
    want, have = _street_words(parts["street"]), _street_words(street)
    if house != parts["house"] or not want or not have:
        return None
    core = [w for w in want if w not in _STREET_WORDS.values()] or list(want)
    if any(w not in have for w in core):
        return None
    there = _TOWNS.get(fields[-3].lower())
    same_town = parts["town"] and there and (parts["town"] == there or "chestnut hill" in (parts["town"], there))
    if not same_town and parts["zip"] != fields[-1]:
        return None
    try:
        lat, lng = float(match["coordinates"]["y"]), float(match["coordinates"]["x"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (venues_geo.MIN_LAT <= lat <= venues_geo.MAX_LAT and venues_geo.MIN_LNG <= lng <= venues_geo.MAX_LNG):
        return None
    return [round(lat, 6), round(lng, 6)]


def _directions(street):
    return {w[0] for w in re.findall(r"\b(north|south|east|west|[nsew])\b", street.lower())}


def _same_street(a, b):
    """N Harvard St isn't Harvard St, and Elm St isn't Elm Ave; "Commercial Street" is "Commercial St"."""
    kinds = set(_STREET_WORDS.values())
    a_words, b_words = _street_words(a), _street_words(b)
    a_name, b_name = ([w for w in words if w not in kinds] or list(words) for words in (a_words, b_words))
    if not a_name or a_name != b_name or _directions(a) != _directions(b):
        return False
    a_kind, b_kind = (words[-1] if words[-1] in kinds else None for words in (a_words, b_words))
    return not (a_kind and b_kind) or a_kind == b_kind


def state_point(parts, session, timeout=10):
    """([lat, lng] or None, True when that's final) from the state's address list, which has the building itself. The
    service also offers near misses (Bolton St for Holton St), so the house, street and town must be the ones we asked
    for. Several such addresses far apart ("690 Washington St, Boston") are no answer."""
    query = f"{parts['house']} {parts['street']}, {parts.get('area') or parts['town'] or ''}, MA {parts['zip'] or ''}".strip()
    r = session.get(MASSGIS, params={"SingleLine": query, "outSR": 4326, "outFields": "Addr_type", "maxLocations": 20,
                                     "f": "json"}, timeout=timeout)
    r.raise_for_status()
    found = []
    for c in r.json().get("candidates") or []:
        fields = [f.strip() for f in _clean(c.get("address")).split(",")]
        if (c.get("attributes") or {}).get("Addr_type") != "PointAddress" or len(fields) < 4:
            continue
        house, _, street = fields[0].partition(" ")
        place, zip_code = fields[1].lower(), fields[-1]
        if house != parts["house"] or not _same_street(parts["street"], street):
            continue
        if parts["town"] and _TOWNS.get(place) != parts["town"] and zip_code != parts["zip"]:
            continue
        found.append((place, zip_code, _street_words(street) == _street_words(parts["street"]), [round(float(c["location"]["y"]), 6), round(float(c["location"]["x"]), 6)]))
    # The exact name first: "1 Broadway" before "1 Broadway Court"
    for i, want in ((2, True), (1, parts["zip"]), (0, parts.get("area"))):
        if want and any(f[i] == want for f in found):
            found = [f for f in found if f[i] == want]
    found = [f[3] for f in found]
    if not found:
        return None, False
    lat, lng = found[0]
    if any(venues_geo._meters(lat, lng, *p) > SAME_PLACE_METERS for p in found) \
            or not (venues_geo.MIN_LAT <= lat <= venues_geo.MAX_LAT and venues_geo.MIN_LNG <= lng <= venues_geo.MAX_LNG):
        return None, True
    return [lat, lng], True


def locate(parts, session):
    """What we remember for an address: {"at": [lat, lng] or None, "by": who said so}. "by" is None while the state's
    list couldn't be read, so it is asked again next time."""
    try:
        at, final = state_point(parts, session)
        by = "state" if final else "census"
    except Exception:
        at, final, by = None, False, None
    return {"at": at if final else geocode(parts, session), "by": by}


def geocode(parts, session, timeout=10):
    """[lat, lng] for street_address() parts, or None when the Census doesn't know that exact address."""
    r = session.get(CENSUS, params={"address": _query(parts, parts["town"]), "benchmark": "Public_AR_Current",
                                    "format": "json"}, timeout=timeout)
    r.raise_for_status()
    points = [p for p in (_accept(parts, m) for m in (r.json().get("result") or {}).get("addressMatches") or []) if p]
    if not points or any(venues_geo._meters(*points[0], *p) > SAME_PLACE_METERS for p in points):
        return None
    return points[0]


def _place_now(e, source):
    """(what we'd show for this listing, True when that point is one we can rely on). Not reliable: Ticketmaster's own
    points, and places guessed from a word in the title or the source's name (a "Pops Spectacular" in Stoneham was put at
    Symphony Hall)."""
    geo = venues_geo.resolve_event_geo(dict(e, _source_venue=source))
    if not geo:
        return None, False
    own = venues_geo._native_point(e)
    from_feed = own and abs(own[0] - geo["lat"]) < 2e-5 and abs(own[1] - geo["lng"]) < 2e-5
    if from_feed:
        return geo, bool(e.get("pin_from_address")) or not any(s in source.lower() for s in venues_geo.LOW_TRUST_COORD_SOURCES)
    by_name = venues_geo.resolve_event_geo({"venue": e.get("venue"), "address": e.get("address")})
    return geo, by_name is not None and (by_name["lat"], by_name["lng"]) == (geo["lat"], geo["lng"])


def pin_addresses(results, session, cache_path, budget=GEOCODE_BUDGET_SECS, gap=0.15, now=None):
    """Pin listings that have a street address and no reliable point, or a point of their own that is somewhere else.
    Returns how many were pinned."""
    now = now or time.time()
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    wanted = []
    for r in results:
        source = r.get("venue") or ""
        for e in r.get("events") or []:
            geo, solid = _place_now(e, source)
            own = venues_geo._native_point(e) if solid and not e.get("pin_from_address") else None
            if solid and not (own and abs(own[0] - geo["lat"]) < 2e-5 and abs(own[1] - geo["lng"]) < 2e-5):
                continue  # one of our curated venues
            parts = street_address(e.get("address")) or (None if solid else street_address(e.get("venue")))
            if parts:
                wanted.append((e, _query(parts, parts["area"] or parts["town"]).lower(), parts, own))
    started, asked, failures = time.monotonic(), 0, 0
    # Listings with no point of their own first
    for key, parts in {key: parts for _, key, parts, _ in sorted(wanted, key=lambda w: w[3] is not None)}.items():
        hit = cache.get(key)
        if hit and hit.get("by") and (hit.get("at") or now - hit.get("ts", 0) < RETRY_MISS_SECS):
            continue
        if time.monotonic() - started > budget or failures >= 3:
            break
        if asked and gap:
            time.sleep(gap)
        asked += 1
        try:
            cache[key] = {**locate(parts, session), "ts": now}
            failures = 0
        except Exception:  # service trouble: asked again next run
            failures += 1
    pinned = 0
    for e, key, _parts, own in wanted:
        hit = cache.get(key) or {}
        at = hit.get("at")
        if own and (hit.get("by") != "state" or not at or venues_geo._meters(*own, *at) <= WRONG_POINT_METERS):
            continue
        if at:
            e["lat"], e["lng"] = at
            e["pin_from_address"] = True
            pinned += 1
    if asked:
        try:
            os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(cache, f)
        except OSError:
            pass
    print(f"places: {pinned} of {len(wanted)} listings pinned from their address ({asked} looked up, {len(cache)} remembered)")
    return pinned


# ---- the event's own page ------------------------------------------------------------------------

PAGES_PER_RUN = 150
PAGES_PER_HOST = 60
PAGE_SECONDS = 90
PAGE_TTL = 14 * 86400
PAGE_MISS_TTL = 2 * 86400
# Refuse scripts, never say, or (Posh) refuse GitHub: scripts/snapshot_posh.py reads those from the Mac
_NO_PLACE_PAGES = ("meetup.com", "posh.vip", "ra.co", "ticketmaster.com", "seatgeek.com", "instagram.com", "facebook.com",
                   "do617.com", "thebostoncalendar.com", "opentable.com", "amctheatres.com", "exploretock.com")


def place_from_page(page, day):
    """{"venue", "address", "lat", "lng"} from the schema.org event on `day` in its own page, or None. A page whose events
    that day are in different places gives None rather than a guess."""
    import html
    from bs4 import BeautifulSoup
    from event_details import _events_in
    from scrapers import EASTERN, _local_iso_to_utc
    found = {}
    for ev in _events_in(BeautifulSoup(page or "", "html.parser")):
        start, end = _local_iso_to_utc(ev.get("startDate")), _local_iso_to_utc(ev.get("endDate"))
        first = start and start.astimezone(EASTERN).date()
        if not first or not first <= day <= max(first, end.astimezone(EASTERN).date() if end else first):
            continue
        locs = ev.get("location") if isinstance(ev.get("location"), list) else [ev.get("location")]
        for loc in locs:
            if not isinstance(loc, dict) or loc.get("@type") == "VirtualLocation":
                continue
            a = loc.get("address")
            if isinstance(a, dict):
                street = str(a.get("streetAddress") or "")
                town = str(a.get("addressLocality") or "")
                a = street if town_in(street) else ", ".join(x for x in (street, town) if x)
                state = str((loc["address"].get("addressRegion")) or "")
                zip_code = str(loc["address"].get("postalCode") or "")
                if state and not re.search(r"\b[A-Z]{2}\b", a):
                    a += f", {'MA' if state.lower() == 'massachusetts' else state} {zip_code}".rstrip()
            a = _tidy(re.sub(r"\s*\n\s*", ", ", html.unescape(str(a or ""))).strip())
            geo = loc.get("geo") if isinstance(loc.get("geo"), dict) else {}
            exact = street_address(a) or out_of_state(a)
            if exact or (geo.get("latitude") and geo.get("longitude") and loc.get("name")):
                a = a if exact else ""
                found[a.lower() or str(geo)] = {"venue": html.unescape(str(loc.get("name") or "")).strip(), "address": a,
                                    "lat": geo.get("latitude"), "lng": geo.get("longitude")}
    return next(iter(found.values())) if len(found) == 1 else None


def _use_place(e, place):
    if place["address"]:
        e["address"] = place["address"]
    try:
        at = float(place["lat"]), float(place["lng"])
    except (KeyError, TypeError, ValueError):
        at = None
    if at and venues_geo.MIN_LAT <= at[0] <= venues_geo.MAX_LAT and venues_geo.MIN_LNG <= at[1] <= venues_geo.MAX_LNG:
        e["lat"], e["lng"] = at
    if place.get("venue") and (e.get("venue_unknown") or _NO_VENUE_RE.match(e.get("venue") or "")):
        e["venue"] = place["venue"]
        e.pop("venue_unknown", None)


def read_pages(results, session, cache_path, fetch=None, now=None):
    """Give listings with no pin and no address the place their own page names, soonest first. Returns how many."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime
    from urllib.parse import urlparse
    from event_details import _on
    from scrapers import EASTERN, UA_CHROME, _host_of, _local_iso_to_utc
    now = now or time.time()
    today = datetime.fromtimestamp(now, EASTERN).date()
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    checked = {venue_key(v)[0] for v in CHECKED_ADDRESSES}   # share_places() has these
    todo = []
    for r in results:
        listing = (r.get("url") or "").rstrip("/")
        for e in r.get("events") or []:
            url, when = (e.get("url") or "").split("#")[0], _local_iso_to_utc(e.get("date"))
            day = when.astimezone(EASTERN).date() if when else None
            if not day or day < today or not url.startswith("http") or url.rstrip("/") == listing \
                    or not urlparse(url).path.strip("/") or _on(_host_of(url), _NO_PLACE_PAGES) \
                    or re.search(r"eventbrite\.com/(?:o|cc)/", url) or venue_key(e.get("venue"))[0] in checked - {None} \
                    or venues_geo.address_town(e.get("address") or "") \
                    or venues_geo.resolve_event_geo(dict(e, _source_venue=r.get("venue"))):
                continue
            todo.append((day, url, e))
    todo.sort(key=lambda t: t[0])
    by_host, picked = collections.defaultdict(dict), 0
    for day, url, _e in todo:
        key, group = f"{url}|{day}", by_host[_host_of(url)]
        hit = cache.get(key)
        if (hit and now - hit.get("ts", 0) <= (PAGE_TTL if hit.get("place") else PAGE_MISS_TTL)) or key in group \
                or picked >= PAGES_PER_RUN or len(group) >= PAGES_PER_HOST:
            continue
        group[key] = url, day
        picked += 1
    started = time.monotonic()

    def _page(url):
        resp = session.get(url, headers={"User-Agent": UA_CHROME}, timeout=15)
        resp.raise_for_status()
        return resp.text

    def _read(group):
        out, misses = [], 0
        for key, (url, day) in group.items():
            if misses >= 3 or time.monotonic() - started > PAGE_SECONDS:
                break
            try:
                out.append((key, place_from_page((fetch or _page)(url), day)))
                misses = 0
            except Exception:  # refused or down: asked again next run
                misses += 1
        return out

    with ThreadPoolExecutor(max_workers=12) as ex:
        for answers in ex.map(_read, by_host.values()):
            cache.update((key, {"ts": now, "place": place}) for key, place in answers)
    placed = 0
    for day, url, e in todo:
        place = (cache.get(f"{url}|{day}") or {}).get("place")
        if place:
            _use_place(e, place)
            placed += 1
    if picked:
        try:
            os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 3 * PAGE_TTL}, f)
        except OSError:
            pass
    print(f"places: {placed} of {len(todo)} listings with no location got it from their own page ({picked} pages asked)")
    return placed


def drop_unreachable(results):
    """Drop Meetup events that show no location (private groups, test posts) and events outside New England (a national
    Meetup group's New York and Vancouver nights, a college's Houston reception)."""
    from scrapers import _host_of
    hidden = far = 0
    for r in results:
        keep = []
        for e in r.get("events") or []:
            if far_away(e) or other_state_party(e):
                far += 1
            elif e.get("venue_unknown") and (_host_of(e.get("url") or "") or "").endswith("meetup.com"):
                hidden += 1
            else:
                keep.append(e)
        if len(keep) != len(r.get("events") or []):
            r["without_place"] = len(r["events"]) - len(keep)  # source_health: the source itself still works
            r["events"] = keep
    print(f"places: dropped {hidden} Meetup listings with no public location and {far} events outside New England")
    return hidden + far


# ---- sharing between sources --------------------------------------------------------------------

_GENERIC = {"lobby", "rooftop", "main stage", "gallery", "auditorium", "online", "tbd", "tba", "location tba", "main hall",
            "secret location", "ballroom", "theater", "theatre", "studio", "the bar", "backyard", "various locations",
            "private residence", "community center", "meeting spot", "multiple locations", "function room", "black box",
            "main library", "school library", "community room", "childrens room", "great hall", "main street", "boston metro area",
            "the common", "town common", "harvard square", "central square", "davis square", "union square", "copley square",
            "porter square", "seaport", "kendall square", "inman square", "downtown crossing", "assembly row", "boston common"}
# There's one of these in every town, so both listings have to be in the same one
_IN_EVERY_TOWN_RE = re.compile(
    r"^(?:first|second|third|st|saint|our lady|holy|trinity|grace|christ|unitarian|masonic|american legion|legion|vfw|elks|"
    r"knights|temple|congregation|city|town|public|senior|barnes|panera|starbucks|whole foods|dunkin|target|ikea|"
    r"michaels|lululemon|trader|caffe nero|tatte|amc|regal|showcase|planet fitness|ymca|boys and girls)\b"
    r"|\b(?:church|parish|town hall|city hall|high school|middle school|elementary school|senior center|post office|ymca|"
    r"public library|community center)$")
# Names of a promoter or a whole campus: they turn up in many places
_NOT_ONE_PLACE_RE = re.compile(r"\b(?:guide|events|entertainment|productions|presents|meetup|university|college|campus)$")
_NO_VENUE_RE = re.compile(r"^\s*(?:tba|tbd|location tba|boston|cambridge|somerville|boston,? ma)?\s*$", re.I)
_AFTER_VENUE_WORDS = {"in", "on", "by", "with", "w", "ft", "feat", "featuring", "for", "from", "presents"}


def _norm(text):
    text = _clean(text).lower().replace("&", " and ").replace("'", "")
    return re.sub(r"^the ", "", re.sub(r"[^a-z0-9]+", " ", text).strip())


def venue_key(venue):
    """(name, town or None): "Masonic Hall (Cambridge)" -> ("masonic hall", "cambridge"). Rooms and branches stay part
    of the name: "Thomas Crane Public Library (Adams Shore Library)" is not the main library."""
    text = _clean(venue)
    town = town_in(text)
    while True:
        m = re.match(r"^(.+?)\s*(?:\(([^()]*)\)|(?:,| [-–—] )\s*([^,()]*?))\s*$", text)
        if not m:
            break
        tail = (m.group(2) if m.group(2) is not None else m.group(3)).strip()
        rest = re.sub(r"\b(?:massachusetts|ma|usa|us)\b\.?|\b0\d{4}\b", " ", tail.lower()).strip(" .,")
        if rest and rest not in _TOWNS and not street_address(f"{tail}, {town or 'boston'}"):
            break
        text = m.group(1)
    name = _norm(text)
    if not name or name in _GENERIC or name in _TOWNS or _NOT_ONE_PLACE_RE.search(name) or street_address(f"{text}, boston"):
        return None, town
    return name, town


def _tidy(address):
    """"253 Summer St,, Boston" and "777 Boylston St, Boston, MA 02116)" as they should read. Meetup adds the town again
    after a full address: "27 Columbus Ave, Boston, MA 02116, USA, Boston"."""
    a = re.sub(r"\s*,(?:\s*,)+", ",", address or "")
    a = re.sub(r"(\bMA(?: 0\d{4})?), (?:USA|United States)(?:, [A-Za-z .]+)?$", r"\1", a).strip(" ,")
    return a if a.count("(") == a.count(")") else a.strip("() ,")


def _known_places(results):
    """{name: [{lat, lng, address, town, venue}]}, one per town, from every listing we can place. A place counts only when
    the pins seen for it agree (80% within 150 m); a one-word name needs three sources and no disagreement."""
    seen = collections.defaultdict(list)
    for r in results:
        source = r.get("venue") or ""
        for e in r.get("events") or []:
            name, town = venue_key(e.get("venue"))
            if not name or e.get("venue_unknown"):
                continue
            geo, solid = _place_now(e, source)
            own, curated = e.get("address") or "", geo["address"] or "" if solid else ""
            address = _tidy(next((a for a in (own, curated) if street_address(a)), ""))
            town = town_in(address) or town
            if (geo and solid) or address:
                seen[name].append({"at": (geo["lat"], geo["lng"]) if geo and solid else None, "address": address,
                                   "town": town, "source": source,
                                   "only_one": source == CHECKED and not town_in(e["venue"]), "venue": re.sub(r"\s*\([^()]*\)\s*$", "", e["venue"]).strip()})
    places = collections.defaultdict(list)
    for name, rows in seen.items():
        towns = {row["town"] for row in rows if row["town"]}
        for town in towns or {None}:
            here = [row for row in rows if row["town"] == town or (row["town"] is None and len(towns) == 1)]
            sources = {row["source"] for row in here}
            points = [row["at"] for row in here if row["at"]]
            at = None
            if points:
                mid = (sorted(p[0] for p in points)[len(points) // 2], sorted(p[1] for p in points)[len(points) // 2])
                near = [p for p in points if venues_geo._meters(*mid, *p) <= SAME_PLACE_METERS]
                if len(near) < 0.8 * len(points):
                    continue  # one name, several places
                at = mid
            spelled = collections.defaultdict(collections.Counter)
            for row in here:
                if row["address"]:
                    spelled[_address_id(street_address(row["address"]))][row["address"]] += 1
            same = max(spelled.values(), key=lambda c: sum(c.values()), default=collections.Counter())
            total = sum(sum(c.values()) for c in spelled.values())
            address = ""
            if same and sum(same.values()) >= 0.8 * total:
                address = max(same, key=lambda a: (bool(_ZIP_RE.search(a)), same[a], -len(a)))
            if " " not in name and CHECKED not in sources and (len(sources) < 3 or len(spelled) > 1 or (points and len(near) < len(points))):
                continue
            if at or address:
                places[name].append({"lat": at[0] if at else None, "lng": at[1] if at else None, "address": address,
                                     "town": town, "only_one": any(row["only_one"] for row in here),
                                     "venue": collections.Counter(row["venue"] for row in here).most_common(1)[0][0]})
    return places


def _pick(places, name, town):
    found = places.get(name) or []
    if town:
        # "Chestnut Hill" is in Newton, Brookline and Boston
        found = [p for p in found if p["town"] in (town, None)
                 or ("chestnut hill" in (town, p["town"]) and {town, p["town"]} & {"newton", "brookline", "boston"})]
    if len(found) != 1:
        return None
    place = found[0]
    if _IN_EVERY_TOWN_RE.search(name) and not place["only_one"] and not (town and place["town"] == town) \
            and not (place["town"] and re.search(rf"\b{re.escape(place['town'])}\b", name)):
        return None
    return place


def _place_in_title(title, places):
    """The known venue a title names after "at": "Holiday Party at Notch Brewing" -> Notch Brewing."""
    for m in re.finditer(r"(?:\bat\b|@)\s+(?=\S)", title or "", re.I):
        words = _norm(title[m.end():]).split()
        for size in range(min(len(words), 8), 1, -1):
            place = _pick(places, " ".join(words[:size]), None)
            if place and (size == len(words) or words[size] in _AFTER_VENUE_WORDS):
                return place
    return None


def share_places(results, known=()):
    """Give listings that only name their venue the pin and address other sources have for it.
    Returns (listings pinned, listings given an address)."""
    venues_geo.flag_shared_source_points(results)
    places = _known_places([*known, *results])
    pinned = addressed = 0
    for r in results:
        source = r.get("venue") or ""
        for e in r.get("events") or []:
            own = e.get("address") or ""
            if _ELSEWHERE_RE.search(f"{_clean(e.get('venue'))}, {_clean(own)}"):
                continue
            geo, solid = _place_now(e, source)
            unknown = e.get("venue_unknown") or _NO_VENUE_RE.match(e.get("venue") or "")
            place = None
            if not unknown:
                name, town = venue_key(e.get("venue"))
                place = name and _pick(places, name, town_in(own) or town)
            elif not geo and not own:
                place = _place_in_title(e.get("name"), places)
                if place:
                    e["venue"] = place["venue"]
                    e.pop("venue_unknown", None)
            if not place:
                continue
            if not solid and place["lat"] is not None:
                if e.get("lat") is None or not geo:
                    pinned += 1
                e["lat"], e["lng"] = place["lat"], place["lng"]
                e["pin_from_address"] = True
            elif geo and place["lat"] is not None \
                    and venues_geo._meters(geo["lat"], geo["lng"], place["lat"], place["lng"]) > OTHER_BRANCH_METERS:
                continue  # another branch of the same name
            # A corner or an entrance ("Hanover + Cross Streets") is more exact than the building's address
            vague = not own or _norm(own) in _TOWNS or not re.search(r"\d|\+|&| and | at |\bst\b|street|\bave\b|avenue", own, re.I)
            if place["address"] and vague and not (geo and street_address(geo.get("address"))):
                e["address"] = place["address"]
                addressed += 1
    print(f"places: {pinned} listings pinned and {addressed} given an address from the same venue in other sources")
    return pinned, addressed


# Regular venues whose sources only give a name. Addresses read on each venue's own site (or, for East Regiment,
# Farthest Star, Break Rock and the Shute library, in news stories and map listings), 2026-12-22.
CHECKED = "checked addresses"
CHECKED_ADDRESSES = {
    "Cary Memorial Library": "1874 Massachusetts Ave, Lexington, MA 02420",
    "Waltham Public Library": "735 Main St, Waltham, MA 02451",
    "Melrose Public Library": "69 W Emerson St, Melrose, MA 02176",
    "Revere Public Library": "179 Beach St, Revere, MA 02151",
    "Milton Public Library": "476 Canton Ave, Milton, MA 02186",
    "Thomas Crane Public Library": "40 Washington St, Quincy, MA 02169",
    "Thomas Crane Public Library (Main Library)": "40 Washington St, Quincy, MA 02169",
    "Thomas Crane Public Library (Adams Shore Library)": "519 Sea St, Quincy, MA 02169",
    "Thomas Crane Public Library (North Quincy Library)": "381 Hancock St, Quincy, MA 02171",
    "Thomas Crane Public Library (Wollaston Library)": "41 Beale St, Quincy, MA 02171",
    "Everett Public Libraries (Parlin Memorial Library)": "410 Broadway, Everett, MA 02149",
    "Everett Public Libraries (Shute Memorial Library)": "781 Broadway, Everett, MA 02149",
    "East Regiment Beer Company": "30 Church St, Salem, MA 01970",
    "Farthest Star Sake": "120 N Meadows Rd, Medfield, MA 02052",
    "Masonic Hall (Cambridge)": "1950 Massachusetts Ave, Cambridge, MA 02140",
    "Formaggio Kitchen (Cambridge)": "358 Huron Ave, Cambridge, MA 02138",
    "Newton Free Library": "330 Homer St, Newton, MA 02459",
    "Knight Moves Cafe Brookline": "1402 Beacon St, Brookline, MA 02446",
    "Break Rock Brewing": "534 Victory Rd, Quincy, MA 02171",
}


def name_library_branches(results):
    """"Cambridge Public Library (Cambridge)" at 449 Broadway -> "Cambridge Public Library (Main Library)", the name the
    library's own calendar uses. Only from the listing's own address: without one we can't tell which branch it is."""
    branches = {_address_id(street_address(entry[3])): name.title()
                for name, entry in venues_geo.VENUE_COORDINATES.items() if name.startswith("cambridge public library (")}
    named = 0
    for r in results:
        for e in r.get("events") or []:
            if venue_key(e.get("venue"))[0] != "cambridge public library":
                continue
            parts = street_address(e.get("address"))
            branch = parts and parts["town"] in ("cambridge", None) and branches.get(_address_id(parts))
            if branch:
                e["venue"] = branch
                named += 1
    return named


def apply(results, session, cache_dir):
    """All the passes, for the end of a crawl."""
    name_library_branches(results)  # first: share_places() fills in addresses that are only a guess at the branch
    venues_geo.flag_shared_source_points(results)
    known = {"venue": CHECKED, "events": [{"name": "", "venue": v, "address": a} for v, a in CHECKED_ADDRESSES.items()]}
    read_pages(results, session, os.path.join(cache_dir, "_event_places.json"))
    pin_addresses([known, *results], session, os.path.join(cache_dir, "_geocodes.json"))
    shared = share_places(results, known=[known])
    drop_unreachable(results)  # last: another source can still name the venue
    return shared
