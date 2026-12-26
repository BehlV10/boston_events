#!/usr/bin/env python3
"""Make neighborhood_outlines.json: the outlines the neighborhood pages' maps draw (neighborhood_themes.py).

From public data: the City of Boston's neighborhood boundaries (PDDL), Cambridge's neighborhood map (cambridgegis) and
the Census Bureau's town lines for Somerville, Brookline and Quincy (less its water). Our pages don't match those one to one (Harvard Square and
Davis Square aren't official neighborhoods), so in Cambridge and Somerville each spot goes to the square it is nearest to,
which is how neighborhood_pages.areas_at places events too. Needs shapely (pip install shapely); only run by hand, after
adding a neighborhood page or moving one's center.

    python3 scripts/build_neighborhood_outlines.py
"""
import json
import math
import os
import sys
import urllib.parse

import requests
import shapely
from shapely.geometry import MultiPoint, Point, box, mapping, shape
from shapely.ops import polygonize, unary_union, voronoi_diagram

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import neighborhood_pages as N  # noqa: E402

BOSTON = ("https://data.boston.gov/dataset/bf1a7b50-4c72-4637-b0fa-11d632e3aff1/resource/e5849875-a6f6-4c9c-9d8a-5048b0fbd03e"
          "/download/boston_neighborhood_boundaries.geojson")
CAMBRIDGE = ("https://raw.githubusercontent.com/cambridgegis/cambridgegis_data/main/Boundary/CDD_Neighborhoods/"
             "BOUNDARY_CDDNeighborhoods.geojson")
TOWN = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Places_CouSub_ConCity_SubMCD/MapServer/1/query?"
        "outFields=NAME&outSR=4326&f=geojson&where=")
WATER = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Hydro/MapServer/1/query?where=1%3D1&geometryType="
         "esriGeometryEnvelope&inSR=4326&outSR=4326&spatialRel=esriSpatialRelIntersects&outFields=NAME&f=geojson&geometry=")
QUINCY_BOX = "-71.0932,42.2041,-70.9376,42.3136"
LAT0, LNG0 = 42.35, -71.08
KX, KY = 111_320 * math.cos(math.radians(LAT0)), 110_574
SIMPLIFY_M = 45
# Page -> the city's own neighborhoods. Bay Village, Longwood and the Leather District are on their neighbors' pages.
OFFICIAL = {
    "allston": ["Allston"], "brighton": ["Brighton"], "fenway": ["Fenway", "Longwood"], "back-bay": ["Back Bay"],
    "beacon-hill": ["Beacon Hill", "West End"], "north-end": ["North End"], "south-end": ["South End", "Bay Village"],
    "seaport": ["South Boston Waterfront"], "south-boston": ["South Boston"], "jamaica-plain": ["Jamaica Plain"], "roxbury": ["Roxbury"],
    "dorchester": ["Dorchester"], "roslindale": ["Roslindale"], "charlestown": ["Charlestown"], "east-boston": ["East Boston"],
}
# Drawn on the maps so they aren't blank there, but without a page
NO_PAGE = ["Mission Hill", "Mattapan", "Hyde Park", "West Roxbury"]
CAMBRIDGE_NO_PAGE = ["Cambridge Highlands", "Strawberry Hill"]


def to_m(g):
    return shapely.transform(shapely.force_2d(g), lambda c: (c - (LNG0, LAT0)) * (KX, KY))


def to_deg(g):
    return shapely.transform(g, lambda c: c / (KX, KY) + (LNG0, LAT0))


def fetch(url):
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.json()


def features(url, key):
    out = {}
    for f in fetch(url)["features"]:
        out.setdefault(f["properties"][key], []).append(to_m(shape(f["geometry"]).buffer(0)))
    return {k: unary_union(v) for k, v in out.items()}


def nearest(land, slugs):
    """{slug: the part of land nearest to that page's center}."""
    at = {s: Point((N.NEIGHBORHOODS[s]["center"][1] - LNG0) * KX, (N.NEIGHBORHOODS[s]["center"][0] - LAT0) * KY) for s in slugs}
    cells = voronoi_diagram(MultiPoint(list(at.values())), envelope=land.envelope.buffer(5000)).geoms
    return {s: next(c for c in cells if c.contains(p)).intersection(land) for s, p in at.items()}


def main():
    boston, cambridge = features(BOSTON, "name"), features(CAMBRIDGE, "NAME")
    town = {t: features(TOWN + urllib.parse.quote(f"NAME LIKE '{t}%' AND STATE='25'"), "NAME") for t in ("Somerville", "Brookline", "Quincy")}
    out = {slug: unary_union([boston[b] for b in names]) for slug, names in OFFICIAL.items()}
    by_city = lambda c: [s for s, h in N.NEIGHBORHOODS.items() if h["borough"] == c]  # noqa: E731
    # The city's Downtown holds the Common (on our Beacon Hill page) and the Theater District (a page with Chinatown)
    down = unary_union([boston["Downtown"], boston["Leather District"]])
    common = to_m(box(-71.0755, 42.3522, -71.0628, 42.3585)).intersection(down)
    theaters = to_m(box(-71.0800, 42.3400, -71.0600, 42.3536)).intersection(down).difference(common)
    out["beacon-hill"] = unary_union([out["beacon-hill"], common])
    out["theater-district"] = unary_union([boston["Chinatown"], theaters])
    out["downtown"] = down.difference(common).difference(theaters)
    out.update(nearest(unary_union([g for n, g in cambridge.items() if n not in CAMBRIDGE_NO_PAGE]), by_city("cambridge")))
    out.update(nearest(unary_union(list(town["Somerville"].values())), by_city("somerville")))
    out["brookline"] = unary_union(list(town["Brookline"].values()))
    # The town line runs out into the harbor; the other outlines stop at the shore
    out["quincy"] = unary_union(list(town["Quincy"].values())).difference(unary_union(list(features(WATER + QUINCY_BOX, "NAME").values())))
    assert set(out) == set(N.NEIGHBORHOODS), set(out) ^ set(N.NEIGHBORHOODS)
    extra = {n: boston[n] for n in NO_PAGE} | {n: cambridge[n] for n in CAMBRIDGE_NO_PAGE}
    # Neighbors keep one shared line between them, which simplifying each on its own would pull apart. So cut the map into
    # pieces along every line, give each piece one owner, and join the pieces again.
    names, shapes = [*out, *extra], [*out.values(), *extra.values()]
    lines = shapely.union_all([g.boundary for g in shapes], grid_size=8)
    pieces = {n: [] for n in names}
    for piece in polygonize(lines):
        at = piece.representative_point()
        owner = next((n for n, g in zip(names, shapes) if g.contains(at)), None)
        if owner is None and piece.area < 60_000:   # a sliver between two cities' maps
            owner = max(names, key=lambda n: sum(q.boundary.intersection(piece.boundary).length for q in pieces[n]))
        if owner:
            pieces[owner].append(piece)
    simple = shapely.coverage_simplify([unary_union(pieces[n]) for n in names], SIMPLIFY_M)
    rings = {}
    for name, g in zip(names, simple):
        parts = [p for p in getattr(to_deg(g), "geoms", [to_deg(g)]) if p.geom_type == "Polygon"]
        big = max(p.area for p in parts)
        rings[name] = [[[round(x, 4), round(y, 4)] for x, y in mapping(p)["coordinates"][0]] for p in parts if p.area > big * .04]
    data = {"outlines": {n: rings[n] for n in out}, "no_page": {n: rings[n] for n in extra}}
    path = os.path.join(ROOT, "neighborhood_outlines.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")
    print(f"{path}: {len(out)} outlines, {sum(len(r) for rs in rings.values() for r in rs):,} points")


if __name__ == "__main__":
    main()
