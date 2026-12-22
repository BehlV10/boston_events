#!/usr/bin/env python3
"""Write mbta_stations.json, the stations event pages measure walks to, from the MBTA's own API (api-v3.mbta.com).

Rows are [name, "Red,Orange,...", lat, lng]: subway and Mattapan stations, Silver Line stations (its curbside bus
stops are left out) and Commuter Rail stations, one row per station. Run it when a station opens, moves or closes:

    python3 scripts/update_mbta_stations.py
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mbta_stations.json")
API = "https://api-v3.mbta.com"
LINES = ["Red", "Mattapan", "Orange", "Green-B", "Green-C", "Green-D", "Green-E", "Blue"]
SILVER = "741,742,743,746,749,751"
ORDER = LINES + ["Silver", "Commuter Rail"]


def _get(path, **params):
    time.sleep(3.5)  # without a key the API answers 20 requests a minute
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/vnd.api+json"}), timeout=30) as r:
        return json.load(r)["data"]


def main():
    routes = [(line, line) for line in LINES] + [("Silver", SILVER)]
    routes += [("Commuter Rail", r["id"]) for r in _get("routes", **{"filter[type]": "2"})]
    stations = {}
    for line, route in routes:
        for s in _get("stops", **{"filter[route]": route}):
            if not s["id"].startswith("place-"):
                continue
            a = s["attributes"]
            row = stations.setdefault(s["id"], [a["name"], set(), round(a["latitude"], 5), round(a["longitude"], 5)])
            row[1].add(line)
    rows = sorted([n, ",".join(sorted(lines, key=ORDER.index)), lat, lng] for n, lines, lat, lng in stations.values())
    print({line: sum(line in s[1] for s in stations.values()) for line in ORDER})
    if len(rows) < 200:
        sys.exit(f"only {len(rows)} stations came back; keeping the old file")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    print(f"wrote {len(rows)} stations")


if __name__ == "__main__":
    main()
