"""Each guide's own look: a color for what can be pressed, and a drawn pattern behind its title.

The rows, type and spacing are the same on every guide (comedy_hub.py), so a guide feels like its subject without
being harder to read. Everything here is drawn by us as small SVG tiles: nothing to download, sharp on any screen,
and each has a light and a dark version. tests/test_guide_look.py checks that words read on every part of a pattern.

LOOKS maps a guide's address to (pattern, color on light, color on dark). css(slug) is what its page adds.
"""

from urllib.parse import quote

import design_tokens

# Colors: the first on light pages (white words on it), the second on dark ones (near-black words on it).
LOOKS = {
    "comedy": ("bricks", "#b3261e", "#ff8f7d"),
    "music": ("levels", "#6d28d9", "#b195ff"),
    "theater": ("curtain", "#9f1239", "#ff8298"),
    "film": ("filmstrip", "#7c2d12", "#f2a766"),
    "highlights": ("stars", "#92400e", "#ffd866"),
    # music
    "rock": ("plaid", "#b93a0b", "#ff9a5c"),
    "folk": ("quilt", "#4d6b0f", "#b3d66b"),
    "jazz": ("piano", "#1e40af", "#8fb4ff"),
    "classical": ("staves", "#7a4a0c", "#e3bb74"),
    "metal": ("studs", "#3f3f46", "#d4d4d8"),
    "goth": ("arches", "#6b21a8", "#cf9dff"),
    "latin": ("papel", "#b4235a", "#ff93b8"),
    "dance-parties": ("mirrorball", "#a21caf", "#f08cff"),
    "edm": ("beams", "#0e6f8a", "#3fd6ee"),
    # going out
    "karaoke": ("bulbs", "#a3185f", "#ff94cb"),
    "trivia": ("questions", "#4338ca", "#a9b3ff"),
    "board-games": ("checkers", "#0f6e66", "#45d6c2"),
    "dance": ("parquet", "#b3421a", "#ffa27a"),
    "lgbtq": ("rainbow", "#86198f", "#eda6ff"),
    "food-drink": ("gingham", "#a3162f", "#ff8d9c"),
    # arts and ideas
    "art": ("frames", "#ad1a72", "#f795cd"),
    "book": ("spines", "#7c2d3a", "#eda9b3"),
    "talks": ("speech", "#0f5e7a", "#74d1ee"),
    "college": ("pennants", "#7d1f3c", "#f49bb0"),
    "tech": ("circuit", "#0b62a0", "#5cc3ff"),
    "free-museum-days": ("columns", "#5b3f9e", "#c0acff"),
    # out and about
    "fitness": ("lanes", "#0b6e55", "#43d9b0"),
    "classes": ("lanes", "#0b6e55", "#43d9b0"),
    "kids-family": ("ducklings", "#0b6693", "#6cc7f7"),
    "markets-festivals": ("awning", "#a13d0c", "#ffab73"),
    "crafts": ("stitches", "#8f5206", "#f6bd74"),
    # when and where
    "today": ("rays", "#a8500a", "#ffc24d"),
    "this-weekend": ("calendar", "#4338ca", "#a9b3ff"),
    "free": ("tickets", "#15703a", "#5fe08f"),
    "free-this-weekend": ("tickets", "#15703a", "#5fe08f"),
    "boston": ("zakim", "#1d4ed8", "#82aeff"),
    "cambridge": ("longfellow", "#a61b56", "#ff92b8"),
    "cambridge-events-tonight": ("longfellow", "#3b35b5", "#a9b3ff"),
    "somerville": ("tripledeckers", "#7626c4", "#cb9dff"),
    "live-music-somerville": ("tripledeckers", "#b4430b", "#ffa060"),
    "neighborhoods": ("subway", "#1d4ed8", "#82aeff"),
    "venues": ("bulbs", "#92400e", "#ffc766"),
}


def _hex(rgb):
    return "#" + "".join(f"{round(c):02x}" for c in rgb)


def mix(a, b, part):
    """b with `part` of a in it."""
    pa, pb = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    return _hex([x * part + y * (1 - part) for x, y in zip(pa, pb)])


# How much of the guide's color is in the ground, the second shade and the line
_DEPTH = {"light": (.13, .19, .27), "dark": (.13, .18, .26)}
_DEPTHS = {"comedy": {"light": (.26, .33, .12), "dark": (.21, .28, .07)},   # a real wall: the bricks are darker than the mortar
           "theater": {"light": (.13, .17, .21), "dark": (.14, .18, .23)}}   # soft folds: the lines run through small words
_TINTS = {"comedy": ("#b8552b", "#e58a5f")}   # brick, not the pink that a pale red makes


def shades(slug, theme):
    """(ground, second, line, words, quieter words) behind and on a guide's title, in "light" or "dark"."""
    light, dark = _TINTS.get(slug) or LOOKS[slug][1:]
    depth = _DEPTHS.get(slug, _DEPTH)[theme]
    color, base, fg = (light, "#ffffff", design_tokens.LIGHT["fg"]) if theme == "light" else (dark, design_tokens.DARK["bg"], design_tokens.DARK["fg"])
    ground, second, line = (mix(color, base, p) for p in depth)
    return ground, second, line, fg, mix(fg, ground, .84)


# --- the patterns: name -> (width, height, how it repeats, drawing). g, s and l are the ground, second and line colors.
# "all" fills the band. "top" runs along its upper edge, which gets that much more room, so no words sit on it.
# "low" stands on the lower edge, faint enough to read over. "tall" does too, and is big enough to show above the photos. ---

def _bricks(g, s, l):
    row = lambda y, xs, tones: "".join(  # noqa: E731
        f'<rect x="{x}" y="{y}" width="44" height="18" rx="1.5" fill="{t}"/>' for x, t in zip(xs, tones))
    return 144, 80, "all", (f'<rect width="144" height="80" fill="{l}"/>'
                            + row(1, (2, 50, 98), (g, s, g)) + row(21, (-22, 26, 74, 122), (s, g, g, s))
                            + row(41, (2, 50, 98), (g, g, s)) + row(61, (-22, 26, 74, 122), (g, s, g, g)))


def _levels(g, s, l):
    heights = (28, 52, 84, 60, 36, 70, 104, 78, 44, 24, 58, 92, 66, 40, 74, 48)
    return 224, 120, "low", "".join(
        f'<rect x="{i * 14 + 2}" y="{120 - h}" width="10" height="{h}" rx="2" fill="{s}"/>'
        f'<rect x="{i * 14 + 2}" y="{114 - h}" width="10" height="4" rx="2" fill="{l}"/>' for i, h in enumerate(heights))


def _curtain(g, s, l):
    folds = "".join(f'<rect x="{x}" y="0" width="{w}" height="10" fill="{c}"/>' for x, w, c in (
        (0, 14, g), (14, 8, s), (22, 5, l), (27, 9, s), (36, 18, g), (54, 6, s), (60, 4, l), (64, 8, s)))
    return 72, 10, "all", folds


def _filmstrip(g, s, l):
    return 40, 26, "top", f'<rect width="40" height="26" fill="{l}"/><rect x="11" y="7" width="18" height="12" rx="3" fill="{g}"/>'


def _stars(g, s, l):
    star = "M0-9 2.6-2.8 9.2-2.8 4 1.4 5.9 7.8 0 4 -5.9 7.8 -4 1.4 -9.2-2.8 -2.6-2.8z"
    return 120, 96, "all", "".join(f'<path d="{star}" transform="translate({x} {y}) scale({k})" fill="{c}"/>' for x, y, k, c in (
        (20, 20, 1, l), (78, 34, .6, s), (48, 66, .7, s), (104, 76, 1.1, l), (12, 82, .5, s)))


def _plaid(g, s, l):
    return 88, 88, "all", (f'<path d="M0 0h30v88H0zM0 0v30h88V0z" fill="{s}"/><path d="M0 0h30v30H0z" fill="{l}"/>'
                           f'<path d="M58 0v88M64 0v88M0 58h88M0 64h88" stroke="{l}" stroke-width="2"/>')


def _quilt(g, s, l):
    return 72, 72, "all", (f'<path d="M36 6 46 26 66 36 46 46 36 66 26 46 6 36 26 26z" fill="{s}"/><path d="M36 26 46 36 36 46 26 36z" fill="{l}"/>'
                           f'<path d="M0-8 8 0 0 8-8 0zM72-8 80 0 72 8 64 0zM0 64 8 72 0 80-8 72zM72 64 80 72 72 80 64 72z" fill="{l}"/>')


def _piano(g, s, l):
    whites = f'<path d="M0 0v30M20 0v30M40 0v30M60 0v30M80 0v30M100 0v30M120 0v30M0 29.5h140" stroke="{l}" stroke-width="1.5"/>'
    return 140, 30, "top", f'<rect width="140" height="30" fill="{g}"/>' + whites + "".join(
        f'<rect x="{x}" y="0" width="12" height="19" rx="1.5" fill="{{ink}}"/>' for x in (14, 34, 74, 94, 114))


def _staves(g, s, l):
    lines = "".join(f'<path d="M0 {y}h180" stroke="{l}" stroke-width="1.2"/>' for y in (20, 28, 36, 44, 52))
    notes = "".join(f'<ellipse cx="{x}" cy="{y}" rx="5" ry="3.8" transform="rotate(-18 {x} {y})" fill="{l}"/><path d="M{x + 4.6} {y - 1}v-26" stroke="{l}" stroke-width="1.6"/>'
                    for x, y in ((24, 44), (62, 36), (98, 48), (142, 40)))
    return 180, 76, "all", lines + notes


def _studs(g, s, l):
    return 44, 44, "all", "".join(f'<path d="M{x} {y - 11}l11 11h-22z" fill="{s}"/><path d="M{x} {y + 11}l11-11h-22z" fill="{l}"/>' for x, y in ((11, 11), (33, 33)))


def _arches(g, s, l):
    return 64, 88, "all", (f'<path d="M4 88V44Q4 16 32 4 60 16 60 44V88z" fill="{s}"/><path d="M4 88V44Q4 16 32 4 60 16 60 44V88M32 88V36M4 52Q18 40 32 52 46 40 60 52" fill="none" stroke="{l}" stroke-width="2"/>')


def _papel(g, s, l):
    flag = lambda x, c, d: (f'<path d="M{x} 3h44v25l-5.5 5-5.5-5-5.5 5-5.5-5-5.5 5-5.5-5-5.5 5-5.5-5z" fill="{c}"/>'  # noqa: E731
                            f'<path d="M{x + 22} 7l5 6-5 6-5-6z" fill="{d}"/><circle cx="{x + 9}" cy="13" r="3" fill="{d}"/><circle cx="{x + 35}" cy="13" r="3" fill="{d}"/>'
                            f'<path d="M{x + 7} 23h30" stroke="{d}" stroke-width="2.5" stroke-dasharray="4 4"/>')
    return 144, 36, "top", f'<path d="M0 3h144" stroke="{{ink}}" stroke-width="1.5"/>' + flag(2, "{a}", g) + flag(50, "{b}", g) + flag(98, "{c}", g)


def _mirrorball(g, s, l):
    tones = (g, s, g, l, s, g, g, s, l, g, s, g, s, g, g, s, l, g, g, l, s, g, g, s, g)
    return 110, 90, "all", "".join(f'<rect x="{i % 5 * 22 + 1}" y="{i // 5 * 18 + 1}" width="20" height="16" rx="1.5" fill="{t}"/>' for i, t in enumerate(tones))


def _beams(g, s, l):
    return 480, 300, "wide", (f'<path d="M120-10 0 300h70zM120-10 150 300h90zM360-10 200 300h60zM360-10 330 300h80zM360-10 470 300h90z" fill="{s}"/>'
                              f'<path d="M120-10 90 300h28zM360-10 290 300h22zM360-10 432 300h22z" fill="{l}"/>')


def _bulbs(g, s, l):
    return 36, 24, "top", f'<rect width="36" height="24" fill="{l}"/><circle cx="18" cy="12" r="6.5" fill="{{b}}"/><circle cx="16" cy="10" r="2" fill="#ffffff"/>'


def _questions(g, s, l):
    q = "M-9-8a9 9 0 1 1 13 8c-3 1.6-4 3-4 6"
    return 120, 100, "all", "".join(f'<g transform="translate({x} {y}) rotate({r}) scale({k})"><path d="{q}" fill="none" stroke="{c}" stroke-width="5" stroke-linecap="round"/><circle cx="0" cy="15" r="3.2" fill="{c}"/></g>'
                                    for x, y, r, k, c in ((26, 28, -10, 1, l), (84, 24, 12, .7, s), (60, 74, 6, .8, s), (104, 80, -8, 1, l), (12, 84, 14, .6, s)))


def _checkers(g, s, l):
    return 72, 72, "all", f'<path d="M0 0h36v36H0zM36 36h36v36H36z" fill="{s}"/><circle cx="54" cy="18" r="11" fill="{l}"/><circle cx="18" cy="54" r="11" fill="{s}"/><circle cx="18" cy="54" r="11" fill="none" stroke="{l}" stroke-width="2"/>'


def _parquet(g, s, l):
    out = []
    for x, y, turned in ((0, 0, 0), (40, 0, 1), (0, 40, 1), (40, 40, 0)):
        for i, c in enumerate((g, s, g, s)):
            out.append(f'<rect x="{x + (0 if turned else i * 10) + .5}" y="{y + (i * 10 if turned else 0) + .5}" width="{39 if turned else 9}" height="{9 if turned else 39}" fill="{c}"/>')
    return 80, 80, "all", f'<rect width="80" height="80" fill="{l}"/>' + "".join(out)


def _rainbow(g, s, l):
    colors = ("#e40303", "#ff8c00", "#ffd21f", "#008a35", "#2453d6", "#7b2a8c")
    return 40, 24, "top", "".join(f'<rect y="{i * 4}" width="40" height="4.2" fill="{c}"/>' for i, c in enumerate(colors))


def _gingham(g, s, l):
    return 40, 40, "all", f'<path d="M0 0h20v40H0zM0 0v20h40V0z" fill="{s}"/><path d="M0 0h20v20H0z" fill="{l}"/>'


def _frames(g, s, l):
    frame = lambda x, y, w, h, c: f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{s}" stroke="{c}" stroke-width="5"/>'  # noqa: E731
    return 210, 130, "all", frame(14, 12, 52, 66, l) + frame(90, 24, 78, 48, l) + frame(36, 96, 60, 24, l) + frame(124, 92, 34, 28, l) + frame(184, 60, 14, 50, l)


def _spines(g, s, l):
    books = ((0, 18, 92, s), (19, 12, 78, l), (32, 22, 100, s), (55, 10, 84, l), (66, 16, 70, s), (83, 20, 96, l), (104, 12, 88, s), (117, 24, 76, s), (142, 11, 98, l), (154, 18, 82, s))
    return 176, 110, "low", "".join(f'<rect x="{x}" y="{110 - h}" width="{w}" height="{h}" rx="1.5" fill="{c}"/><path d="M{x} {110 - h + 10}h{w}M{x} {110 - h + 15}h{w}" stroke="{g}" stroke-width="1.5"/>' for x, w, h, c in books)


def _speech(g, s, l):
    b = "M0 0h52a8 8 0 0 1 8 8v18a8 8 0 0 1-8 8H24L12 46V34H0a8 8 0 0 1-8-8V8a8 8 0 0 1 8-8z"
    return 190, 130, "all", "".join(f'<path d="{b}" transform="translate({x} {y}) scale({k})" fill="{c}"/>' for x, y, k, c in ((20, 12, 1, s), (116, 30, .8, l), (56, 78, .7, l), (134, 84, .85, s)))


def _pennants(g, s, l):
    """Felt pennants, as on a dorm room wall."""
    one = lambda x, y, t, c, d: (f'<g transform="translate({x} {y}) rotate({t})"><path d="M0 0 66 15 0 30z" fill="{c}"/>'  # noqa: E731
                                 f'<path d="M0 0h6v30H0z" fill="{d}"/><path d="M14 15h26" stroke="{d}" stroke-width="3"/></g>')
    return 190, 120, "all", one(14, 14, -8, s, l) + one(108, 24, 7, l, s) + one(50, 74, 5, l, s) + one(128, 80, -9, s, l)


def _circuit(g, s, l):
    return 140, 100, "all", (f'<path d="M0 20h40l14 14h34M88 34l14-14h38M20 100V72l16-16h30M66 56l20 20v24M110 100V70l-12-12M0 60h12M126 60h14" fill="none" stroke="{l}" stroke-width="2"/>'
                             + "".join(f'<circle cx="{x}" cy="{y}" r="4.5" fill="{g}" stroke="{l}" stroke-width="2"/>' for x, y in ((88, 34), (66, 56), (98, 58), (12, 60), (126, 60))))


def _columns(g, s, l):
    return 84, 120, "low", (f'<path d="M12 22h60v7H12zM16 29h52v5H16zM16 112h52v8H16z" fill="{l}"/><path d="M20 34h44v78H20z" fill="{s}"/>'
                            f'<path d="M28 36v74M35 36v74M42 36v74M49 36v74M56 36v74" stroke="{l}" stroke-width="2"/><path d="M0 12h84v8H0z" fill="{s}"/>')


def _lanes(g, s, l):
    return 120, 72, "all", (f'<path d="M0 0h120v24H0z" fill="{s}"/><path d="M0 24h120v24H0z" fill="{g}"/><path d="M0 48h120v24H0z" fill="{s}"/>'
                            f'<path d="M0 1h120M0 25h120M0 49h120" stroke="{l}" stroke-width="2"/>')


def _stitches(g, s, l):
    x = lambda cx, cy, c: f'<path d="M{cx - 6} {cy - 6}l12 12M{cx + 6} {cy - 6}l-12 12" stroke="{c}" stroke-width="3" stroke-linecap="round"/>'  # noqa: E731
    return 80, 80, "all", x(20, 20, l) + x(40, 40, l) + x(60, 20, l) + x(20, 60, l) + x(60, 60, l) + x(40, 8, s) + x(40, 72, s) + x(4, 40, s) + x(76, 40, s)


def _ducklings(g, s, l):
    """A duck and her ducklings in a row on the pond, as in the Public Garden."""
    duck = lambda x, y, k, c: (f'<g transform="translate({x} {y}) scale({k})" fill="{c}"><path d="M0 14Q4 22 14 20 18 16 18 8H30Q50 8 58-2 60 28 32 28 6 28 0 14z"/>'  # noqa: E731
                               f'<circle cx="17" cy="0" r="10"/><path d="M9-3-3 1 9 5z"/><circle cx="14" cy="-2" r="1.6" fill="{g}"/></g>')
    ripples = lambda y: f'<path d="M0 {y}q15-7 30 0t30 0 30 0 30 0 30 0 30 0 30 0 30 0" fill="none" stroke="{s}" stroke-width="3"/>'  # noqa: E731
    family = lambda x, y: duck(x, y, .8, l) + "".join(duck(x + 58 + i * 36, y + 10, .45, s if i % 2 else l) for i in range(3))  # noqa: E731
    return 240, 130, "all", ripples(48) + ripples(113) + family(56, 18) + family(-20, 83) + family(220, 83)


def _awning(g, s, l):
    """A market stall's striped awning."""
    return 64, 30, "top", (f'<path d="M0 0h32v20a16 10 0 0 1-32 0z" fill="{{a}}"/><path d="M32 0h32v20a16 10 0 0 1-32 0z" fill="{{b}}"/>'
                           f'<path d="M0 .75h64" stroke="{l}" stroke-width="1.5"/>')


def _rays(g, s, l):
    from math import cos, pi, sin
    wedges = []
    for i in range(12):
        a, b = pi * i / 12 + pi / 48, pi * i / 12 + pi / 24 + pi / 48
        wedges.append(f'<path d="M400 0 {400 + 900 * cos(a):.0f} {900 * sin(a):.0f} {400 + 900 * cos(b):.0f} {900 * sin(b):.0f}z" fill="{s}"/>')
    return 800, 420, "corner", "".join(wedges) + f'<circle cx="400" cy="0" r="70" fill="{l}"/>'


def _calendar(g, s, l):
    days = "".join(f'<rect x="{i % 7 * 26 + 3}" y="{i // 7 * 26 + 3}" width="20" height="20" rx="3" fill="{l if i % 7 > 3 else s}"/>' for i in range(21))
    return 182, 78, "all", days


def _tickets(g, s, l):
    t = "M0 0h46v7a5 5 0 0 0 0 10v7H0v-7a5 5 0 0 0 0-10z"
    one = lambda x, y, r, c, d: f'<g transform="translate({x} {y}) rotate({r})"><path d="{t}" fill="{c}"/><path d="M33 3v18" stroke="{g}" stroke-width="2" stroke-dasharray="3 3"/></g>'  # noqa: E731
    return 170, 110, "all", one(16, 18, -10, l, g) + one(98, 14, 8, s, g) + one(52, 66, 6, s, g) + one(118, 74, -12, l, g)


def _zakim(g, s, l):
    """The Zakim Bridge: two pointed towers, each with a fan of cables down to the road."""
    def tower(x):
        cables = "".join(f'M{x} {18 + i * 5}L{x - 66 + i * 11} 98M{x} {18 + i * 5}L{x + 66 - i * 11} 98' for i in range(6))
        return (f'<path d="{cables}" fill="none" stroke="{s}" stroke-width="1.6"/>'
                f'<path d="M{x} 2l4 12v32l12 52v22h-7V98l-9-40-9 40v22h-7V98l12-52V14z" fill="{l}"/>')
    return 288, 120, "tall", tower(72) + tower(216) + f'<path d="M0 96h288v7H0z" fill="{l}"/>'


def _longfellow(g, s, l):
    """The Longfellow Bridge: low arches over the Charles, with its salt and pepper shaker towers."""
    shaker = lambda x: (f'<path d="M{x} 118V52h20v66z" fill="{l}"/><path d="M{x - 3} 46h26v6h-26z" fill="{l}"/>'  # noqa: E731
                        f'<path d="M{x + 1} 46q0-16 9-22 9 6 9 22z" fill="{l}"/><path d="M{x + 9} 15h2v10h-2z" fill="{l}"/>'
                        f'<path d="M{x + 7} 60h6v12h-6z" fill="{g}"/>')
    return 220, 120, "tall", (f'<path d="M0 78h220v42h-6q0-28-44-28t-44 28h-32q0-28-44-28T6 120H0z" fill="{s}"/><path d="M0 74h220v5H0z" fill="{l}"/>'
                             + shaker(100))


def _tripledeckers(g, s, l):
    """A street of triple-deckers: flat roofs, and a porch on each of three floors."""
    def house(x, c, d):
        floors = "".join(f'<path d="M{x + 5} {y}h22v3H{x + 5}zM{x + 6} {y - 15}h2v15h-2zM{x + 24} {y - 15}h2v15h-2z" fill="{d}"/>'
                         f'<path d="M{x + 35} {y - 15}h9v13h-9z" fill="{g}"/>' for y in (48, 74, 100))
        return f'<path d="M{x - 2} 22h54v5h-54z" fill="{d}"/><path d="M{x} 27h50v93H{x}z" fill="{c}"/>' + floors
    return 124, 120, "tall", house(5, s, l) + house(67, s, l)


def _subway(g, s, l):
    stops = "".join(f'<circle cx="{x}" cy="{y}" r="5" fill="{g}" stroke="{l}" stroke-width="2.5"/>' for x, y in ((26, 96), (126, 36), (206, 24), (178, 104)))
    return 240, 130, "all", (f'<path d="M0 96h52l54-60h42l54 60h38" fill="none" stroke="{s}" stroke-width="7"/><path d="M206 0v44l-28 30v56" fill="none" stroke="{l}" stroke-width="7"/><path d="M178 0v18l-24 24H66L30 78v52" fill="none" stroke="{l}" stroke-width="3"/>' + stops)


PATTERNS = {name[1:]: fn for name, fn in list(globals().items()) if name.startswith("_") and name[1:] in {p for p, _l, _d in LOOKS.values()}}

# A few edges need more than one color: paper flags, a stall's awning, lit bulbs. No words ever sit on these.
_EXTRA = {
    "papel": {"light": ("#d6336c", "#0f8b8d", "#e8890c"), "dark": ("#ff7aa8", "#3fd0c9", "#ffb54d")},
    "awning": {"light": ("#c2410c", "#fff7ed", "#c2410c"), "dark": ("#e07a3f", "#f3e3d3", "#e07a3f")},
    "bulbs": {"light": ("#d99a06", "#f2b632", "#d99a06"), "dark": ("#ffd866", "#ffd866", "#ffd866")},
}


def drawing(slug, theme):
    """(width, height, how it repeats, the SVG) of a guide's pattern in one theme."""
    pattern = LOOKS[slug][0]
    ground, second, line, words, _quiet = shades(slug, theme)
    w, h, how, body = PATTERNS[pattern](ground, second, line)
    a, b, c = _EXTRA.get(pattern, {}).get(theme, (line, line, line))
    for name, color in (("ink", words), ("a", a), ("b", b), ("c", c)):
        body = body.replace("{" + name + "}", color)
    stretch = ' preserveAspectRatio="none"' if how == "wide" else ""
    return w, h, how, f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"{stretch}>{body}</svg>'


_PLACE = {"all": "0 0 / {w}px {h}px repeat", "top": "50% 0 / {w}px {h}px repeat-x", "low": "0 100% / {w}px {h}px repeat-x",
          "tall": "100% 100% / auto 210px repeat-x",
          "wide": "50% 0 / 100% 100% no-repeat", "corner": "100% 0 / {w}px {h}px no-repeat"}


def css(slug, hero=".ch-hero", names=("c-accent", "c-on", "c-muted")):
    """The CSS a guide's page adds after the shared one. hero: its title band; names: what that page calls the
    pressed color, the words on it, and quieter words. "" for a page with no look of its own."""
    if slug not in LOOKS:
        return ""
    _pattern, light, dark = LOOKS[slug]
    accent, on, muted = names
    out = []
    for theme, color, words_on in (("dark", dark, design_tokens.DARK["on-accent"]), ("light", light, design_tokens.LIGHT["on-accent"])):
        at = '[data-theme="light"] ' if theme == "light" else ""
        w, h, how, svg = drawing(slug, theme)
        ground, _second, _line, _words, quiet = shades(slug, theme)
        rgb = ",".join(str(int(color[i:i + 2], 16)) for i in (1, 3, 5))
        picture = "url('data:image/svg+xml," + quote(svg, safe=" /:=<>,.-()\"").replace("<", "%3C").replace(">", "%3E") + "')"
        out.append(f'{at}body.look {{ --{accent}:{color}; --{on}:{words_on}; --c-accent-rgb:{rgb}; }}\n'
                   f'{at}body.look :is(main, .ev-panel, dialog) {{ --accent:{color}; --on-accent:{words_on}; }}\n'
                   f'{at}body.look {hero} {{ --{muted}:{quiet}; background:{picture} {_PLACE[how].format(w=w, h=h)} {ground}; }}\n')
        if how == "top" and theme == "dark":
            out.append(f"body.look {hero} {{ padding-top:{h + 18}px; }}\n")
    if how == "top":   # a slimmer edge on a phone, so the list still starts on the first screen
        small = f"{w * .7:g}px {h * .7:g}px"
        out.append(f"@media (max-width:900px) {{ html[data-theme] body.look {hero} {{ padding-top:{h * .7 + 12:.0f}px; background-size:{small}; }} }}\n")
    # Links on the pattern are in the text's own color: the guide's color is for the page under it
    links = ".ch-feat-time, .ch-onsale-remind, .ch-onsale-link, .dp-scenes a, .ch-sub a, .fol"
    return (f"body.look .ch-pin {{ background:{light}; }}\nbody.look {hero} :is({links}) {{ color:var(--fg); }}\n"
            f"body.look {hero} :is(.ch-sub a, .dp-scenes a, .ch-feat-time) {{ text-decoration-color:color-mix(in srgb, var(--fg) 45%, transparent); }}\n" + "".join(out))
