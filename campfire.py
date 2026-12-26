"""Niantic Campfire (Pokémon GO) public meetup reader for Greater Boston.

Reads the same unauthenticated GraphQL endpoint used by https://campfire.scopely.com/discover
and emits direct public meetup links (https://campfire.scopely.com/discover/meetup/<id>).

Queries two public discovery surfaces:
1. A 4x4 Greater Boston tile grid via ``realityChannelMapObjectsInLatLngBounds`` (covering
   Boston, Cambridge/Harvard Square, Somerville, Brookline, Allston/Brighton, Malden, Medford,
   Revere, Quincy, Newton/Waltham, and North/South Shore hubs like Salem).
2. Upcoming official Pokémon GO live events (``marketableCampfireLiveEvents`` +
   ``meetupMapObjectsByLiveEventIdInLatLngBounds``) across the inner Boston/Cambridge/Malden/Revere
   metro box, catching non-Ambassador club meetups that map clustering can omit.
"""

from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

CAMPFIRE_GRAPHQL_URL = "https://niantic-social-api.nianticlabs.com/graphql"
CAMPFIRE_REALITY_CHANNEL_ID = "8947de81-e387-4e03-89c6-31ce2ca47c3c"
CAMPFIRE_MEETUP_URL = "https://campfire.scopely.com/discover/meetup/{id}"

# 4x4 Greater Boston grid covering Boston, Cambridge (Harvard/Central/MIT), Somerville,
# Brookline, Allston/Brighton, Malden, Medford, Revere, Chelsea, Quincy, Newton, Waltham, Salem.
CAMPFIRE_BOSTON_LATS = (42.20, 42.29, 42.37, 42.46, 42.55)
CAMPFIRE_BOSTON_LNGS = (-71.30, -71.19, -71.08, -70.97, -70.85)
CAMPFIRE_INNER_METRO_BOUNDS = {
    "sw": {"lat": 42.28, "lng": -71.22},
    "ne": {"lat": 42.45, "lng": -70.98},
}
CAMPFIRE_HORIZON_DAYS = 45

CAMPFIRE_MAP_QUERY = """
query DiscoveryMapObjects($input: RealityChannelMapObjectsInLatLngBoundsInput!) {
  realityChannelMapObjectsInLatLngBounds(input: $input) {
    id
    mapObjectType
    event {
      id
      name
      eventTime
      eventEndTime
      address
      details
      coverPhotoUrl
      createdByCommunityAmbassador
      club { id name game }
      members { totalCount }
      mapObjectLocation { latitude longitude }
    }
  }
}
"""

CAMPFIRE_LIVE_EVENTS_QUERY = """
query LiveEvents($input: MarketableCampfireLiveEventsInput!) {
  marketableCampfireLiveEvents(input: $input) {
    id
    eventName
    localStartTime
    localEndTime
  }
}
"""

CAMPFIRE_LIVE_MEETUPS_QUERY = """
query ByLiveEvent($input: MeetupMapObjectsByLiveEventIdInLatLngBoundsInput!) {
  meetupMapObjectsByLiveEventIdInLatLngBounds(input: $input) {
    mapObjects {
      id
      mapObjectType
      event {
        id
        name
        eventTime
        eventEndTime
        address
        details
        coverPhotoUrl
        createdByCommunityAmbassador
        club { id name game }
        members { totalCount }
        mapObjectLocation { latitude longitude }
      }
    }
  }
}
"""

_POGO_RE = re.compile(r"\b(?:pok[eé]mon|pogo)\b", re.I)
_RAW_COORDS_RE = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$")
_LEADING_NON_ALNUM_RE = re.compile(r"^[^A-Za-z0-9]+")
_TITLE_AT_PLACE_RE = re.compile(r"@\s*([A-Za-z0-9][A-Za-z0-9\s'&./-]{1,40})$")
_MA_TOWNS = (
    "Boston", "Cambridge", "Somerville", "Brookline", "Malden", "Medford", "Revere",
    "Chelsea", "Everett", "Winthrop", "Quincy", "Milton", "Dedham", "Newton", "Watertown",
    "Waltham", "Belmont", "Arlington", "Melrose", "Stoneham", "Wakefield", "Woburn",
    "Salem", "Lynn", "Peabody", "Beverly", "Swampscott", "Marblehead", "Hingham",
    "Braintree", "Weymouth", "Needham", "Wellesley", "Lexington", "Saugus",
)
_MA_TOWN_RE = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in _MA_TOWNS) + r")\b(?:\s*,?\s*(?:MA|Mass\.?|Massachusetts)\b)?",
    re.I,
)


def _in_boston_box(lat, lng):
    return (
        CAMPFIRE_BOSTON_LATS[0] <= lat <= CAMPFIRE_BOSTON_LATS[-1]
        and CAMPFIRE_BOSTON_LNGS[0] <= lng <= CAMPFIRE_BOSTON_LNGS[-1]
    )


def _clean_title(raw_name, game):
    name = " ".join((raw_name or "").split())
    if not name:
        return ""
    if (game or "").upper() == "PGO" and not _POGO_RE.search(name):
        return f"Pokémon GO: {name}"
    return name


def _clean_address(raw_addr):
    addr = " ".join((raw_addr or "").split())
    if not addr or _RAW_COORDS_RE.match(addr):
        return ""
    addr = re.sub(r",?\s*(?:United States|USA)$", "", addr, flags=re.I).strip(" ,")
    addr = _LEADING_NON_ALNUM_RE.sub("", addr).strip(" ,")
    return addr


def _neighborhood_for(lat, lng, addr, club_name=""):
    try:
        import neighborhood_pages as NP
        slugs = NP.areas_at(lat, lng)
        if slugs:
            info = NP.NEIGHBORHOODS.get(slugs[0]) or {}
            if info.get("short"):
                return info["short"]
    except Exception:
        pass
    for text in (
        ",".join(addr.split(",")[1:]) if addr and "," in addr else "",
        addr or "",
        club_name or "",
    ):
        if not text:
            continue
        m = _MA_TOWN_RE.search(text)
        if m:
            matched = m.group(1).lower()
            for town in _MA_TOWNS:
                if town.lower() == matched:
                    return town
    return ""


def _venue_and_address(raw_addr, club_name, neighborhood, title):
    addr = _clean_address(raw_addr)
    if addr:
        first = _LEADING_NON_ALNUM_RE.sub("", addr.split(",")[0].strip()).strip()
        if first and len(addr.split(",")) == 1 and not re.search(r"\d", first) and neighborhood:
            venue = first if neighborhood.lower() in first.lower() else f"{first} ({neighborhood})"
        else:
            venue = first or club_name
        return venue, addr

    m = _TITLE_AT_PLACE_RE.search(title or "")
    if m:
        place = m.group(1).strip(" -·")
        if place:
            if neighborhood and neighborhood.lower() not in place.lower():
                return f"{place} ({neighborhood})", None
            return place, None

    if club_name and neighborhood and neighborhood.lower() not in club_name.lower():
        return f"{club_name} ({neighborhood})", None
    return club_name or neighborhood or "Greater Boston Meetup", None


def parse_campfire_map_objects(map_objects, min_going=2, horizon_days=CAMPFIRE_HORIZON_DAYS, now=None):
    """Turn Campfire mapObjects into Greater Boston events with direct campfire.scopely.com links.

    Official Community Ambassador events (CA_EVENT) always stay; user-created events need
    ``min_going`` RSVPs. Double-posted identical meetups by the same club at the same time
    collapse to the listing with the higher RSVP count (preferring CA_EVENT).
    """
    ref_now = now or datetime.now(timezone.utc)
    min_dt = ref_now - timedelta(hours=6)
    max_dt = ref_now + timedelta(days=horizon_days) if horizon_days else None

    seen_ids = set()
    by_dedupe_key = {}

    for obj in map_objects or []:
        ev = (obj or {}).get("event") or {}
        eid = ev.get("id")
        if not eid or eid in seen_ids:
            continue
        seen_ids.add(eid)

        loc = ev.get("mapObjectLocation") or {}
        try:
            lat, lng = float(loc["latitude"]), float(loc["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        if not _in_boston_box(lat, lng):
            continue

        mtype = (obj.get("mapObjectType") or "").upper()
        is_ca = mtype == "CA_EVENT" or bool(ev.get("createdByCommunityAmbassador"))
        going = int(((ev.get("members") or {}).get("totalCount")) or 0)
        if not is_ca and going < min_going:
            continue

        raw_start = ev.get("eventTime")
        if not raw_start:
            continue
        try:
            start_dt = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue
        if start_dt < min_dt:
            continue
        if max_dt and start_dt > max_dt:
            continue

        club = ev.get("club") or {}
        club_name = " ".join((club.get("name") or "").split())
        game = (club.get("game") or "").upper()
        raw_title = " ".join((ev.get("name") or "").split())
        name = _clean_title(raw_title, game)
        if not name:
            continue

        cleaned_addr = _clean_address(ev.get("address"))
        neighborhood = _neighborhood_for(lat, lng, cleaned_addr, club_name)
        venue, address = _venue_and_address(ev.get("address"), club_name, neighborhood, raw_title)

        desc_parts = []
        if club_name:
            host_bit = f"Hosted by {club_name} on Niantic Campfire"
            if going:
                host_bit += f" ({going} going)"
            desc_parts.append(host_bit + ".")
        details = " ".join((ev.get("details") or "").split())
        if details:
            desc_parts.append(details)

        entry = {
            "name": name,
            "date": start_dt.isoformat(),
            "url": CAMPFIRE_MEETUP_URL.format(id=eid),
            "venue": venue,
            "price": "Free",
            "lat": lat,
            "lng": lng,
            "category": "gaming",
        }
        if address:
            entry["address"] = address
        if club_name:
            entry["host"] = club_name
        if neighborhood:
            entry["neighborhood"] = neighborhood

        raw_end = ev.get("eventEndTime")
        if raw_end:
            try:
                end_dt = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00")).astimezone(timezone.utc)
                if end_dt > start_dt:
                    entry["end"] = end_dt.isoformat()
            except ValueError:
                pass
        if desc_parts:
            entry["description"] = " ".join(desc_parts)[:600]
        if ev.get("coverPhotoUrl"):
            entry["image"] = ev["coverPhotoUrl"]

        dedupe_key = (club_name.lower(), name.lower(), start_dt.isoformat())
        rank = (1 if is_ca else 0, going, 1 if address else 0)
        prev = by_dedupe_key.get(dedupe_key)
        if prev is None or rank > prev[0]:
            by_dedupe_key[dedupe_key] = (rank, entry)

    events = [item[1] for item in by_dedupe_key.values()]
    events.sort(key=lambda e: (e["date"], e["name"]))
    return events


def _live_event_in_window(local_start_str, ref_now, horizon_days):
    if not local_start_str:
        return True
    try:
        dt = datetime.strptime(local_start_str.strip(), "%Y/%m/%d %H:%M:%S").replace(tzinfo=EASTERN).astimezone(timezone.utc)
    except ValueError:
        return True
    return (ref_now - timedelta(days=1)) <= dt <= (ref_now + timedelta(days=horizon_days))


def fetch_campfire_boston(
    post_json,
    channel_id=CAMPFIRE_REALITY_CHANNEL_ID,
    zoom_level=15,
    horizon_days=CAMPFIRE_HORIZON_DAYS,
    now=None,
):
    """Fetch upcoming Greater Boston Pokémon GO meetups from Campfire's public GraphQL API."""
    ref_now = now or datetime.now(timezone.utc)
    all_objs = []

    # Pass 1: 4x4 Greater Boston tile grid (catches all CA and standalone meetups across metro).
    for i in range(len(CAMPFIRE_BOSTON_LATS) - 1):
        for j in range(len(CAMPFIRE_BOSTON_LNGS) - 1):
            payload = {
                "query": CAMPFIRE_MAP_QUERY,
                "variables": {
                    "input": {
                        "bounds": {
                            "sw": {"lat": CAMPFIRE_BOSTON_LATS[i], "lng": CAMPFIRE_BOSTON_LNGS[j]},
                            "ne": {"lat": CAMPFIRE_BOSTON_LATS[i + 1], "lng": CAMPFIRE_BOSTON_LNGS[j + 1]},
                        },
                        "zoomLevel": zoom_level,
                        "sources": [],
                        "realityChannelId": channel_id,
                    }
                },
            }
            data = post_json(CAMPFIRE_GRAPHQL_URL, payload)
            objs = ((data or {}).get("data") or {}).get("realityChannelMapObjectsInLatLngBounds") or []
            all_objs.extend(objs)

    # Pass 2: Official upcoming PGO live events across the inner Boston/Cambridge/Malden/Revere box
    # (catches smaller non-Ambassador meetups that map clustering can hide).
    try:
        le_data = post_json(
            CAMPFIRE_GRAPHQL_URL,
            {"query": CAMPFIRE_LIVE_EVENTS_QUERY, "variables": {"input": {"game": "PGO"}}},
        )
        live_events = ((le_data or {}).get("data") or {}).get("marketableCampfireLiveEvents") or []
        for le in live_events:
            lid = (le or {}).get("id")
            if not lid or not _live_event_in_window(le.get("localStartTime"), ref_now, horizon_days):
                continue
            by_le = post_json(
                CAMPFIRE_GRAPHQL_URL,
                {
                    "query": CAMPFIRE_LIVE_MEETUPS_QUERY,
                    "variables": {
                        "input": {
                            "liveEventId": lid,
                            "bounds": CAMPFIRE_INNER_METRO_BOUNDS,
                            "zoomLevel": zoom_level,
                        }
                    },
                },
            )
            objs = (((by_le or {}).get("data") or {}).get("meetupMapObjectsByLiveEventIdInLatLngBounds") or {}).get("mapObjects") or []
            all_objs.extend(objs)
    except Exception:
        pass

    events = parse_campfire_map_objects(all_objs, horizon_days=horizon_days, now=ref_now)
    # Which groups Campfire showed us and how many of their meetups we list, for the run's log
    posted = {}
    for ev in {((o or {}).get("event") or {}).get("id"): (o or {}).get("event") or {} for o in all_objs}.values():
        posted.setdefault(((ev.get("club") or {}).get("name") or "no group").strip(), []).append(ev)
    listed = [e.get("host") or "no group" for e in events]
    print("Campfire groups (listed/posted): " + (", ".join(f"{club} {listed.count(' '.join(club.split()))}/{len(evs)}" for club, evs in sorted(posted.items())) or "none"))
    return events
