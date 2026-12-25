#!/usr/bin/env python3
"""Work out the walking routes for visitor_guide_walks.py and save them in visitor_guide_walks.json.

Uses the public OpenStreetMap foot router. Run by hand after changing the stops: python3 scripts/route_visitor_walks.py
"""
import json
import math
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from visitor_guide_walks import WALKS  # noqa: E402

ROUTER = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/"


def route(points):
    path = ";".join(f"{lng},{lat}" for lat, lng in points)
    req = urllib.request.Request(f"{ROUTER}{path}?overview=full&geometries=geojson", headers={"User-Agent": "walk-routes/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if data.get("code") != "Ok":
        raise SystemExit(f"Router said {data.get('code')}")
    return data["routes"][0], [w["distance"] for w in data["waypoints"]]


def _flat(p):
    return p[1] * 82300, p[0] * 111200   # metres, near enough at Boston's latitude


def simplify(line, tolerance=4):
    """Fewer points for the same drawn line (Douglas-Peucker, metres)."""
    if len(line) < 3:
        return line
    (ax, ay), (bx, by) = _flat(line[0]), _flat(line[-1])
    n, far, at = math.hypot(bx - ax, by - ay), 0, 0
    for i, p in enumerate(line[1:-1], 1):
        x, y = _flat(p)
        d = abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / n if n > 1 else math.hypot(x - ax, y - ay)
        if d > far:
            far, at = d, i
    if far <= tolerance:
        return [line[0], line[-1]]
    return simplify(line[:at + 1], tolerance)[:-1] + simplify(line[at:], tolerance)


def measure(stops, via=None, start=None, end=None):
    """{"miles", "legs": miles to each stop from the one before, "line": [[lat, lng]]}"""
    points, stop_at = ([start] if start else []), []
    for i, s in enumerate(stops):
        points += (via or {}).get(i, [])
        stop_at.append(len(points))
        points.append(s[1:3])
    if end:
        points.append(end)
    r, off = route(points)
    for i, s in zip(stop_at, stops):
        if off[i] > 60:
            print(f"  {s[0]}: {off[i]:.0f} m from the nearest path")
    dist = [leg["distance"] / 1609.34 for leg in r["legs"]]
    legs = [round(sum(dist[a:b]), 2) for a, b in zip([0] + stop_at, stop_at)]
    for i, (a, b) in enumerate(zip(points, points[1:])):   # a stop on the wrong side of a building sends the route round the block
        (ax, ay), (bx, by) = _flat(a), _flat(b)
        straight = math.hypot(bx - ax, by - ay) / 1609.34
        if dist[i] > .08 and dist[i] > straight * 1.7:
            print(f"  detour? {a} to {b}: {dist[i]:.2f} miles, {straight:.2f} straight")
    line = simplify([[round(lat, 5), round(lng, 5)] for lng, lat in r["geometry"]["coordinates"]])
    return {"miles": round(sum(dist), 1), "legs": legs, "line": line}


def main():
    out = {}
    for w in WALKS:
        out[w["id"]] = measure(w["stops"], w.get("via"), w.get("from"), w.get("to"))
        print(w["id"], out[w["id"]]["miles"], "miles", out[w["id"]]["legs"], len(out[w["id"]]["line"]), "points")
        if w.get("more"):
            time.sleep(1)
            more = measure([w["stops"][-1]] + w["more"]["stops"])
            more["legs"] = more["legs"][1:]
            out[w["id"]]["more"] = more
            print("  more", more["miles"], more["legs"])
        time.sleep(1)
    with open(os.path.join(ROOT, "visitor_guide_walks.json"), "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in out.items()) + "\n}\n")


if __name__ == "__main__":
    main()
