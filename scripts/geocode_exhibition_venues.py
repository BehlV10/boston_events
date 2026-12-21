"""Add lat/lng to exhibition_venues.json for the /exhibitions/ map (shared with boston_events).

Run by hand after adding venues:  python scripts/geocode_exhibition_venues.py
Each venue with an address and no lat/lng is looked up with the US Census geocoder (free, no key);
a miss falls back to OpenStreetMap's Nominatim at one request a second. A result is kept only when it
lands within 40 km of the city centre. In nyc_events a venue with no neighbourhood gets one from the
NTA polygons (nyc_geo.neighborhood_at).
"""
import json
import math
import os
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PATH = os.path.join(ROOT, "exhibition_venues.json")
UA = {"User-Agent": "exhibitions-map-geocoder/1.0"}
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
CENTRES = {"nyc": (40.73, -73.99), "boston": (42.36, -71.06)}


def _km(a, b):
    dlat, dlng = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlng / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def census(address):
    r = requests.get(CENSUS, params={"address": address, "benchmark": "Public_AR_Current", "format": "json"},
                     headers=UA, timeout=20)
    r.raise_for_status()
    matches = r.json().get("result", {}).get("addressMatches") or []
    if not matches:
        return None
    c = matches[0]["coordinates"]
    return round(c["y"], 6), round(c["x"], 6)


def nominatim(address):
    time.sleep(1.1)
    r = requests.get(NOMINATIM, params={"q": address, "format": "json", "limit": 1, "countrycodes": "us"},
                     headers=UA, timeout=20)
    r.raise_for_status()
    hits = r.json()
    return (round(float(hits[0]["lat"]), 6), round(float(hits[0]["lon"]), 6)) if hits else None


def main():
    with open(PATH, encoding="utf-8") as f:
        data = json.load(f)
    city = "boston" if any("MA 0" in (v.get("address") or "") for v in data["venues"]) else "nyc"
    centre = CENTRES[city]
    try:
        import nyc_geo
        hood_at = nyc_geo.neighborhood_at if city == "nyc" else None
    except ImportError:
        hood_at = None
    added = missed = 0
    spots = []
    for v in data["venues"]:
        spots.append(v)
        spots.extend(v.get("places") or ())  # each site of a venue with several (SVA's galleries, Public Art Fund's parks)
    for v in spots:
        if v.get("lat") or not v.get("address"):
            continue
        got = None
        for look in (census, nominatim):
            try:
                got = look(v["address"])
            except (requests.RequestException, ValueError, KeyError) as e:
                print(f"  {look.__name__} failed for {v.get('name')}: {e}")
                got = None
            if got and _km(got, centre) <= 40:
                break
            got = None
        if not got:
            missed += 1
            print(f"miss: {v.get('name')} ({v['address']})")
            continue
        v["lat"], v["lng"] = got
        added += 1
        if hood_at and not v.get("hood"):
            hood = hood_at(*got)
            if hood:
                v["hood"] = hood if isinstance(hood, str) else hood[0]
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{added} venues geocoded, {missed} missed")


if __name__ == "__main__":
    main()
