"""Looks, outlines and T lines for the neighborhood pages (ported from nycfunevents.com).

- Each neighborhood has its own accent color, one-line intro and one of four page styles (broadsheet, stage, waterfront, zine).
- Its outline (neighborhood_outlines.json, made by scripts/build_neighborhood_outlines.py) is drawn at the top of the page
  among the areas around it, with the week's events as dots. Each area around it is a link that adds that area.
- T lines come from mbta_stations.json.
- shapes.json carries the same outlines and colors for combined pages (/neighborhoods/a+b/ and /neighborhoods/mix/).
"""

import json
import math
import os
from collections import Counter
from functools import lru_cache
from html import escape

_ROOT = os.path.dirname(os.path.abspath(__file__))

# page style, (accent on light, accent on dark), intro
OVERRIDES = {
    "harvard-square": {"arch": "broadsheet", "accent": ("#A51C30", "#F87171"),
        "deck": "Brattle to JFK Street: folk at Club Passim, bands at the Sinclair, repertory film, stand-up, bookstores and the Harvard museums."},
    "central-square": {"arch": "zine", "accent": ("#C2410C", "#FB923C"),
        "deck": "Mass Ave after dark: the Middle East, Sonia and the Cantab, dance floors on Brookline Street and classes at the Dance Complex."},
    "kendall-square": {"arch": "waterfront", "accent": ("#0E7490", "#22D3EE"),
        "deck": "Main Street to Cambridge Crossing: MIT talks and concerts, startup meetups and outdoor nights by the T."},
    "inman-square": {"arch": "stage", "accent": ("#7E22CE", "#C084FC"),
        "deck": "Cambridge and Hampshire Streets: jazz and improvised music at Lilypad, sessions at the Druid and the cafés between."},
    "porter-square": {"arch": "broadsheet", "accent": ("#B45309", "#FBBF24"),
        "deck": "Mass Ave from Harvard toward Davis: Toad, Lizard Lounge and the cafés along the avenue."},
    "north-cambridge": {"arch": "zine", "accent": ("#0F766E", "#5EEAD4"),
        "deck": "Mass Ave past Porter toward Arlington, Alewife and Fresh Pond: neighborhood bars, the O'Neill library and Russell Field."},
    "east-cambridge": {"arch": "waterfront", "accent": ("#1D4ED8", "#60A5FA"),
        "deck": "Cambridge Street east of Inman, CambridgeSide and Lechmere."},
    "davis-square": {"arch": "stage", "accent": ("#BE123C", "#FB7185"),
        "deck": "Holland to Elm Street: the Somerville Theatre, Crystal Ballroom, the Burren, the Rockwell and the bars around the T."},
    "union-square": {"arch": "zine", "accent": ("#4D7C0F", "#A3E635"),
        "deck": "Bow Market to Boynton Yards: comedy, bands at the Jungle and Sally O'Brien's, and markets at Arts at the Armory."},
    "spring-winter-hill": {"arch": "broadsheet", "accent": ("#15803D", "#4ADE80"),
        "deck": "Highland Ave and Broadway between Davis and Union: the library, the Growing Center and Magoun Square."},
    "assembly-row": {"arch": "waterfront", "accent": ("#0F766E", "#2DD4BF"),
        "deck": "Assembly Row on the Mystic, Broadway in East Somerville and the breweries and makers around them."},
    "downtown": {"arch": "broadsheet", "accent": ("#1E40AF", "#93C5FD"),
        "deck": "Downtown Crossing to the harbor: Faneuil Hall, Quincy Market, Government Center and the Financial District."},
    "theater-district": {"arch": "stage", "accent": ("#B91C1C", "#F87171"),
        "deck": "Tremont and Washington Streets: the Wang, Shubert, Wilbur, Colonial and Paramount, with Chinatown next door."},
    "beacon-hill": {"arch": "broadsheet", "accent": ("#7C2D12", "#FDBA74"),
        "deck": "Boston Common and the Public Garden, Beacon Hill's side streets, and TD Garden in the West End."},
    "north-end": {"arch": "stage", "accent": ("#166534", "#86EFAC"),
        "deck": "Hanover and Salem Streets, the Old North Church and the harbor side."},
    "back-bay": {"arch": "broadsheet", "accent": ("#92400E", "#FCD34D"),
        "deck": "Copley Square, Newbury and Boylston Streets, the Prudential and the Esplanade."},
    "south-end": {"arch": "stage", "accent": ("#9D174D", "#F472B6"),
        "deck": "Tremont and Washington Streets: jazz at Wally's, stages at the BCA, and SoWa's galleries and markets."},
    "fenway": {"arch": "stage", "accent": ("#047857", "#34D399"),
        "deck": "Lansdowne Street and Kenmore, Symphony Hall, Berklee, the MFA and the Gardner."},
    "seaport": {"arch": "waterfront", "accent": ("#0369A1", "#38BDF8"),
        "deck": "Fort Point to the harbor: the ICA, Leader Bank Pavilion, galleries and the waterfront."},
    "south-boston": {"arch": "waterfront", "accent": ("#3F6212", "#BEF264"),
        "deck": "Broadway's bars, Castle Island and the L Street beaches."},
    "allston": {"arch": "zine", "accent": ("#6D28D9", "#A78BFA"),
        "deck": "Harvard, Brighton and Comm Aves: Brighton Music Hall, Paradise and the Allston bars."},
    "brighton": {"arch": "broadsheet", "accent": ("#A16207", "#FACC15"),
        "deck": "Brighton Center, Oak Square and Cleveland Circle."},
    "jamaica-plain": {"arch": "zine", "accent": ("#166534", "#4ADE80"),
        "deck": "Centre and South Streets: the Midway Café, Jamaica Pond and the Arnold Arboretum."},
    "roxbury": {"arch": "broadsheet", "accent": ("#B45309", "#FB923C"),
        "deck": "Nubian Square, Fort Hill and the north side of Franklin Park."},
    "dorchester": {"arch": "broadsheet", "accent": ("#1D4ED8", "#7DD3FC"),
        "deck": "Savin Hill and Fields Corner to Ashmont and Lower Mills, with the JFK Library on Columbia Point."},
    "roslindale": {"arch": "broadsheet", "accent": ("#0F766E", "#5EEAD4"),
        "deck": "Roslindale Village and the streets around Adams Park."},
    "charlestown": {"arch": "waterfront", "accent": ("#1E3A8A", "#93C5FD"),
        "deck": "City Square, the Navy Yard, the USS Constitution and Bunker Hill."},
    "east-boston": {"arch": "waterfront", "accent": ("#0E7490", "#67E8F9"),
        "deck": "Maverick and Central Squares, Piers Park and the harbor."},
    "brookline": {"arch": "stage", "accent": ("#86198F", "#E879F9"),
        "deck": "Coolidge Corner and its theater, Brookline Village and Washington Square."},
    "quincy": {"arch": "waterfront", "accent": ("#9A3412", "#FDBA74"),
        "deck": "Quincy Center, Wollaston and North Quincy on the Red Line, and the harbor at Marina Bay."},
}

# The T's own line colors: (name on the pill, background, text), in the order shown
T_LINES = {
    "Red": ("Red", "#DA291C", "#fff"), "Orange": ("Orange", "#ED8B00", "#111"), "Green": ("Green", "#00843D", "#fff"),
    "Blue": ("Blue", "#003DA5", "#fff"), "Mattapan": ("Mattapan", "#DA291C", "#fff"), "Silver": ("Silver", "#7C878E", "#111"),
    "Commuter Rail": ("Commuter Rail", "#80276C", "#fff"),
}
STATION_NEAR_M = 170

PAPER_TINTS = {
    "broadsheet": ("#FAF7F2", "#121412"),
    "stage": ("#FBF9F6", "#111010"),
    "waterfront": ("#F7F9F8", "#101415"),
    "zine": ("#F6F7F3", "#0D0E0C"),
}

FONTS_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700'
    '&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">\n'
)



def _simplify(ring):
    return [[round(p[0], 4), round(p[1], 4)] for p in ring]


@lru_cache(maxsize=1)
def outlines():
    """{slug: rings of [lng, lat]}: every page's outline, then areas with no page of their own (Mission Hill), by name."""
    with open(os.path.join(_ROOT, "neighborhood_outlines.json"), encoding="utf-8") as f:
        raw = json.load(f)
    return {k: [_simplify(r) for r in rings] for part in ("outlines", "no_page") for k, rings in raw[part].items()}


def polys_for(slug):
    return outlines().get(slug, [])


def _in_ring(x, y, ring):
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i], ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _dist_to_ring_m(x, y, ring):
    kx, ky, best = 111_000 * math.cos(math.radians(y)), 111_000, float("inf")
    pts = [((px - x) * kx, (py - y) * ky) for px, py in ring]
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


@lru_cache(maxsize=1)
def _stations():
    try:
        with open(os.path.join(_ROOT, "mbta_stations.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


@lru_cache(maxsize=64)
def t_lines(slug):
    """((line, branches), ...) with a station in or within STATION_NEAR_M of this neighborhood. The commuter rail only
    where there's no other line."""
    polys, found = polys_for(slug), {}
    if not polys:
        return ()
    for _name, lines, lat, lng in _stations():
        if any(_in_ring(lng, lat, r) or _dist_to_ring_m(lng, lat, r) <= STATION_NEAR_M for r in polys):
            for line in lines.split(","):
                line, _, branch = line.strip().partition("-")
                if line in T_LINES:
                    found.setdefault(line, set()).update(branch and {branch} or ())
    if len(found) > 1:
        found.pop("Commuter Rail", None)
    return tuple((line, "".join(sorted(found[line]))) for line in T_LINES if line in found)


def t_lines_html(lines):
    if not lines:
        return ""
    names = [T_LINES[line][0] + (f' {" ".join(b)}' if b else "") for line, b in lines]
    spans = "".join(f'<span class="tline" style="background:{T_LINES[line][1]};color:{T_LINES[line][2]}">{escape(n)}</span>'
                    for (line, _b), n in zip(lines, names))
    return f'<span class="tline-row" role="img" aria-label="On the T: {escape(", ".join(names))}">{spans}</span>'


def coords_label(slug):
    polys = polys_for(slug)
    if not polys:
        return ""
    pts = [p for r in polys for p in r]
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return f"{cy:.3f}°N · {abs(cx):.3f}°W"


def short_label(slug, name):
    import neighborhood_pages as N

    info = N.NEIGHBORHOODS.get(slug)
    return info["short"].removeprefix("the ") if info else name


# What people call an area, for a map with no room for the full name
NICKNAMES = {
    "harvard-square": "Harvard", "central-square": "Central", "inman-square": "Inman", "porter-square": "Porter", "davis-square": "Davis",
    "union-square": "Union", "east-cambridge": "E Cambridge", "north-cambridge": "N Cambridge", "assembly-row": "Assembly", "theater-district": "Theaters",
    "south-boston": "Southie", "jamaica-plain": "JP", "east-boston": "Eastie", "dorchester": "Dot", "roslindale": "Rozzie",
}


def nickname(slug, name):
    return NICKNAMES.get(slug, "")


def theme_for(slug, info, rows=()):
    """One neighborhood's look: arch, accent, accent_dark, paper_light, paper_dark, lines, deck, coords, short."""
    ov = OVERRIDES[slug]
    paper_l, paper_d = PAPER_TINTS[ov["arch"]]
    return {"arch": ov["arch"], "accent": ov["accent"][0], "accent_dark": ov["accent"][1], "paper_light": paper_l,
            "paper_dark": paper_d, "lines": t_lines(slug), "deck": ov["deck"], "coords": coords_label(slug),
            "short": short_label(slug, info["name"])}


ZOOM = 0.62  # how much of the map one neighborhood fills; the rest shows what's around it


@lru_cache(maxsize=1)
def _boxes():
    """{slug: (min lng, min lat, max lng, max lat)} for every outline."""
    out = {}
    for s, polys in outlines().items():
        pts = [p for r in polys for p in r]
        out[s] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    return out


def _clickable(slug, hoods):
    import neighborhood_pages as N

    return slug in hoods and bool(N.area_info(slug))


def surroundings_svg(slug, hoods, proj, unproj, width, height):
    """(outlines, names) of what's around a neighborhood, each a link to its page. The page's script turns a click into
    adding that neighborhood, and draws the same thing for combined ones (around() in neighborhood_v2.py: keep in step)."""
    import neighborhood_pages as N

    x0, y0 = unproj(0, height)
    x1, y1 = unproj(width, 0)
    boxes = _boxes()
    seen = [s for s, b in boxes.items() if s != slug and b[0] < x1 and b[2] > x0 and b[1] < y1 and b[3] > y0]

    def hit(s, x, y):
        b = boxes[s]
        return b[0] <= x <= b[2] and b[1] <= y <= b[3] and any(_in_ring(x, y, r) for r in polys_for(s))

    shapes = []
    for s in reversed(seen):
        d = "".join(f'M{"L".join(",".join(proj(*p)) for p in ring)}Z' for ring in polys_for(s))
        if _clickable(s, hoods):
            name = escape(N.area_info(s)["name"])
            shapes.append(f'<a href="../{s}/" class="ctx" tabindex="-1" data-map-add="{s}" data-name="{name}" data-short="{N.area_token(s)}">'
                          f'<title>{name}</title><path d="{d}"/></a>')
        else:
            shapes.append(f'<path class="ctx" d="{d}"/>')

    # A name goes where most of its area shows, clear of the other names and of the neighborhood itself. The full name if
    # it stays inside its area (or runs over water), else a nickname such as JP or Eastie
    def owner(px, py):
        at = unproj(px, py)
        return slug if slug and hit(slug, *at) else next((s for s in seen if hit(s, *at)), None)

    cells = {}
    for px in range(6, width, 12):
        for py in range(6, height, 12):
            s = owner(px, py)
            if s and s != slug:
                cells.setdefault(s, []).append((px, py))
    used, taken, names = set(), [], []
    for s, spots in sorted(cells.items(), key=lambda kv: -len(kv[1])):
        if len(spots) < 5 or len(names) == 14 or not _clickable(s, hoods):
            continue
        full = N.area_info(s)["name"]
        text, nick = short_label(s, full), nickname(s, full)
        mx, my = (sum(p[i] for p in spots) / len(spots) for i in (0, 1))
        spots.sort(key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2)

        def place(label, inside):
            half = len(label) * 2.15 + 2
            for px, py in spots:
                if (px - half < 2 or px + half > width - 2 or py < 10 or py > height - 6
                        or any(abs(px - tx) < half + th and abs(py - ty) < 11 for tx, ty, th in taken)):
                    continue
                under = [owner(px + k * half, py) for k in (-1, -.6, -.3, 0, .3, .6, 1)]
                if slug not in under and not (inside and any(o not in (s, None) for o in under)):
                    return px, py, half
            return None

        for label, inside in ((text, True), (nick or text, False)):
            if label in used or (label == text and len(spots) < 9):
                continue
            at = place(label, inside)
            if at:
                used.add(label)
                taken.append(at)
                names.append(f'<text class="ctx-name" x="{at[0]}" y="{at[1] + 2}">{escape(label.upper())}</text>')
                break
    return "".join(shapes), "".join(names)


def hero_svg(slug, rows, hoods=None, width=300, height=176):
    """Inline SVG outline of this neighborhood among the ones around it, with this week's geocoded event pins on top."""
    polys = polys_for(slug)
    if not polys:
        return ""
    xs = [p[0] for r in polys for p in r]
    ys = [p[1] for r in polys for p in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cos_lat = math.cos(math.radians((y0 + y1) / 2))
    dx = max((x1 - x0) * cos_lat, 0.004)
    dy = max(y1 - y0, 0.004)
    scale = min(width * ZOOM / dx, height * ZOOM / dy)
    ox = (width - dx * scale) / 2
    oy = (height - dy * scale) / 2

    def proj(lng, lat):
        px = ox + (lng - x0) * cos_lat * scale
        py = height - oy - (lat - y0) * scale
        return f"{px:.1f}", f"{py:.1f}"

    def unproj(px, py):
        return x0 + (px - ox) / (cos_lat * scale), y0 + (height - oy - py) / scale

    around, names = surroundings_svg(slug, hoods or {}, proj, unproj, width, height)
    paths = "".join(
        f'<path class="here" d="M{"L".join(",".join(proj(p[0], p[1])) for p in ring)}Z" fill="var(--card)"/>'
        f'<path class="here" d="M{"L".join(",".join(proj(p[0], p[1])) for p in ring)}Z" '
        f'fill="var(--hood-accent)" fill-opacity=".16" stroke="var(--hood-accent)" stroke-width="2" stroke-linejoin="round"/>'
        for ring in polys
    )

    seen_pts, circles = set(), []
    for r in rows:
        ll = r.get("ll")
        if not ll:
            continue
        try:
            lat, lng = (float(v) for v in ll.split(","))
        except ValueError:
            continue
        key = (round(lat, 4), round(lng, 4))
        if key in seen_pts:
            continue
        seen_pts.add(key)
        px, py = proj(lng, lat)
        rad = "3.8" if (r.get("q") or 0) >= 5 else "2.8"
        title = escape(f"{r.get('n', '')} @ {r.get('v', '')}")
        circles.append(
            f'<circle cx="{px}" cy="{py}" r="{rad}" fill="var(--hood-accent)" stroke="var(--bg)" stroke-width="1.1">'
            f"<title>{title}</title></circle>"
        )

    pin_note = f"{len(seen_pts)} venue{'s' if len(seen_pts) != 1 else ''} mapped" if seen_pts else "Neighborhood outline"
    return (
        f'<div class="hood-map-card" id="hood-hero-map">'
        f'<svg class="hood-svg" viewBox="0 0 {width} {height}" role="img" aria-label="Map of the neighborhood and the ones around it">'
        f"{around}{paths}{''.join(circles)}{names}</svg>"
        f'<div class="hood-map-cap"><span id="hood-map-cap-l">Pick an area to add it</span>'
        f'<span id="hood-map-cap-r">{pin_note}</span></div></div>'
    )


def city_svg(hoods, width=300, height=176, zoom=1.45):
    """Every neighborhood, each a link that adds it: the map on /neighborhoods/mix/ before anything is picked."""
    boxes = _boxes().values()
    x0, y0, x1, y1 = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
    cos_lat = math.cos(math.radians((y0 + y1) / 2))
    dx, dy = (x1 - x0) * cos_lat, y1 - y0
    scale = height / dy * zoom   # closer in, where most of the events are: the south end runs off the bottom
    ox, oy = (width - dx * scale) / 2, height - dy * scale - 6

    def proj(lng, lat):
        return f"{ox + (lng - x0) * cos_lat * scale:.1f}", f"{height - oy - (lat - y0) * scale:.1f}"

    def unproj(px, py):
        return x0 + (px - ox) / (cos_lat * scale), y0 + (height - oy - py) / scale

    around, names = surroundings_svg("", hoods, proj, unproj, width, height)
    return (f'<div class="hood-map-card" id="hood-hero-map">'
            f'<svg class="hood-svg" viewBox="0 0 {width} {height}" role="img" aria-label="Map of the neighborhoods">{around}{names}</svg>'
            f'<div class="hood-map-cap"><span>Pick an area to add it</span><span>{len(hoods)} neighborhoods</span></div></div>')


def shapes_payload(hoods):
    """/neighborhoods/shapes.json: outlines, colors and names for the maps of combined neighborhoods."""
    import neighborhood_pages as N

    out = {}
    for slug, polys in outlines().items():
        info = N.area_info(slug)
        if not info:   # drawn on the maps, but has no page
            out[slug] = {"p": polys, "a": ["#4B5563", "#CBD5E1"], "s": slug, "n": slug, "k": ""}
            continue
        t = theme_for(slug, info)
        out[slug] = {"p": polys, "a": [t["accent"], t["accent_dark"]], "s": t["short"], "n": info["name"],
                     "k": nickname(slug, info["name"]), **({"t": N.area_token(slug)} if _clickable(slug, hoods) else {})}
    return {"hoods": out}
