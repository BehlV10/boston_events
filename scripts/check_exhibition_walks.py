"""Check the /exhibitions/ gallery walks against real streets (shared with boston_events).

Run by hand:  python scripts/check_exhibition_walks.py [--no-geocode] [--write]
For every walk it asks the OpenStreetMap foot router (routing.openstreetmap.de, one request per walk) for the
walking distance of each leg, and with geocoding on it looks each stop's address up again with the US Census
geocoder to make sure the pin is on the building. It prints every walk and flags:
  - a leg longer than 900 m on foot, or more than 2.5x the straight line (a river, a highway, a dead end),
  - a pin more than 150 m from where its address geocodes,
  - a walk whose real length is more than 30% off the length the page shows.
With --write it saves each leg's walking distance to exhibition_walk_legs.json, which the page uses for the
km and minutes it shows (run it after adding galleries; walks without saved legs show an estimate).
Exit code 1 when anything is flagged.
"""
import os
import sys
import time
from datetime import date

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import exhibitions as X  # noqa: E402

UA = {"User-Agent": "exhibitions-walk-check/1.0"}
FOOT = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/"
CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
LEG_MAX_M = 900
DETOUR_MAX = 2.5
PIN_MAX_M = 150


def foot_legs(stops):
    coords = ";".join(f'{st["ll"][1]},{st["ll"][0]}' for st in stops)
    r = requests.get(FOOT + coords, params={"overview": "false", "steps": "false"}, headers=UA, timeout=30)
    r.raise_for_status()
    data = r.json()
    if data.get("code") != "Ok":
        raise RuntimeError(data.get("message") or data.get("code"))
    return [leg["distance"] for leg in data["routes"][0]["legs"]]


def geocode(address):
    r = requests.get(CENSUS, params={"address": address, "benchmark": "Public_AR_Current", "format": "json"},
                     headers=UA, timeout=20)
    r.raise_for_status()
    m = r.json().get("result", {}).get("addressMatches") or []
    return (m[0]["coordinates"]["y"], m[0]["coordinates"]["x"]) if m else None


def main(argv):
    today = date.today()
    shows = X.build(today=today)
    flags = []
    saved = X.load_walk_legs()
    for w in X.walks(shows, today, legs=saved):
        name = f'{w["area"]} · {w["hood"]}' + (f' · {w["label"]}' if w["label"] else "")
        print(f'\n== {name}: {len(w["stops"])} stops, page says {w["km"]} km')
        try:
            legs = foot_legs(w["stops"])
        except (requests.RequestException, RuntimeError) as e:
            print(f"   router failed: {e}")
            legs = None
        time.sleep(1)
        real = 0.0
        for i, st in enumerate(w["stops"]):
            line = f'   {i + 1}. {st["venue"]} — {st["address"].split(",")[0]}'
            if i and legs:
                straight = X._km(w["stops"][i - 1]["ll"], st["ll"]) * 1000
                m = legs[i - 1]
                real += m
                line = f'   {i + 1}. [{m:5.0f} m on foot] {st["venue"]} — {st["address"].split(",")[0]}'
                if m > LEG_MAX_M:
                    flags.append(f'{name}: {m:.0f} m leg to {st["venue"]}')
                if straight > 50 and m / straight > DETOUR_MAX and m > 400:  # going round a Chelsea block is normal
                    flags.append(f'{name}: leg to {st["venue"]} is {m / straight:.1f}x the straight line')
            if "--no-geocode" not in argv and st["address"]:
                try:
                    got = geocode(st["address"])
                except requests.RequestException:
                    got = None
                if got:
                    off = X._km(got, st["ll"]) * 1000
                    line += f"  (pin {off:.0f} m from address)"
                    if off > PIN_MAX_M:
                        flags.append(f'{name}: {st["venue"]} pin is {off:.0f} m from {st["address"]}')
                else:
                    line += "  (address did not geocode)"
            print(line)
        if legs:
            for a, b, m in zip(w["stops"], w["stops"][1:], legs):
                saved[X.leg_key(a["ll"], b["ll"])] = round(m)
            print(f"   on foot: {real / 1000:.2f} km")
            if abs(real / 1000 - w["km"]) / max(real / 1000, 0.1) > 0.3:
                flags.append(f'{name}: page says {w["km"]} km, streets say {real / 1000:.2f} km'
                             + ("" if w["on_foot"] else " (no saved legs: run with --write)"))
    if "--write" in argv:
        import json
        with open(X.WALK_LEGS_FILE, "w") as f:
            json.dump(dict(sorted(saved.items())), f, indent=0)
            f.write("\n")
        print(f"\nSaved {len(saved)} legs to {os.path.basename(X.WALK_LEGS_FILE)}")
    print("\nFlags:" if flags else "\nNo problems found.")
    for f in flags:
        print("  -", f)
    return 1 if flags else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
