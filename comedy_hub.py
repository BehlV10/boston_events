"""Shared hub layout for Boston (/comedy/, /music/, /edm/, /markets-festivals/, /kids-family/, /theater/, /free/, /college/, /highlights/).

Started as the ComedyRadar-inspired comedy guide; Live Music and EDM share it now.

- Dark comedy-club brick-wall hero with a Featured Shows carousel for major theaters, touring
  headliners, and advance-booking shows (filtering out generic daily club showcases)
- Clean left sidebar filters (search, date, borough, style, club, time, free/available) +
  embedded interactive Leaflet club map
- Main feed grouped chronologically by Date -> Borough, with crisp cards and red ticket CTAs
"""
import difflib
import hashlib
import json
import os
import re
import unicodedata
import zlib
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import quote

from scrapers import EASTERN
import event_panel
import follow_pages
import genre_hubs
from venues_geo import resolve_event_geo
import hub_theme
import line_icons
import near_words

CARD_LIMIT = 1500
INITIAL_PAGE_SIZE = 35     # "Load More" step, and the smallest first page
FIRST_PAGE_MAX = 500       # the first page holds the whole first day (late shows too), up to this
ENDED_AFTER_HOURS = 2      # in the browser, today's shows that started this many hours ago drop off...
ENDED_KINDS = ("comedy", "music", "edm")   # ...on these pages only: markets, kids and free events run all day
DATA_FILE = "shows.json"   # written next to the page; the first page of shows is in the HTML itself
PANEL_FILE = "panel.js"   # the details panel (event_panel.py)
DESC_MAX = 160             # cards clamp descriptions to two lines, so longer text is never seen
NEAR_RADII = (("all", "Any distance"), ("0.5", "½ mi"), ("1", "1 mi"), ("2", "2 mi"), ("5", "5 mi"))

# Major theaters & marquee rooms where touring headliners book in advance
MAJOR_THEATERS = (
    "the wilbur", "wilbur", "boch center", "wang theatre", "shubert theatre",
    "chevalier theatre", "td garden", "mgm music hall", "house of blues",
    "orpheum", "emerson colonial", "cutler majestic", "symphony hall",
    "berklee performance", "city winery", "crystal ballroom", "somerville theatre",
    "sanders theatre", "laugh boston", "improv asylum", "the rockwell",
)
BOSTON_MUSIC_HEADLINE_ROOMS = (
    "td garden", "mgm music hall", "house of blues", "roadrunner", "agganis",
    "orpheum", "symphony hall", "boch center", "wang theatre", "leader bank pavilion",
)
BOSTON_MUSIC_BIG_ROOMS = (
    "td garden", "mgm music hall", "house of blues", "roadrunner", "agganis", "royale",
    "paradise rock club", "the sinclair", "sinclair", "brighton music hall",
    "orpheum", "symphony hall", "boch center", "wang theatre", "leader bank pavilion",
    "chevalier theatre", "berklee performance", "sanders theatre", "somerville theatre",
    "crystal ballroom", "big night live", "middle east", "city winery", "scullers", "regattabar",
)
BOSTON_EDM_CONCERT_ROOMS = (
    "roadrunner", "mgm music hall", "house of blues", "td garden", "agganis",
)
BOSTON_EDM_HEADLINE_ROOMS = (
    "roadrunner", "mgm music hall", "house of blues", "big night live",
    "royale", "the grand", "mémoire", "memoire",
)
BOSTON_EDM_BIG_ROOMS = (
    "big night live", "royale", "the grand", "mémoire", "memoire", "roadrunner",
    "mgm music hall", "house of blues", "manray", "phoenix landing", "middlesex",
    "middle east", "bijou", "scorpion bar", "sinclair",
)
# Promoter-spam, recurring club nights, and daytime nostalgia parties excluded from EDM Featured carousel
_EDM_FEAT_NOISE_RE = re.compile(
    r"\b(weekly|every (?:mon|tue|wed|thu|fri|sat|sun)\w*|open format|happy hour|"
    r"bottle service|ladies night|college night|industry night|guest ?list|"
    r"free+ entry|rsvp|over 30'?s|daytime clubbing|day party|card show|"
    r"(?:mon|tues?|wednes|thurs|fri|satur|sun)days|(?:mon|tues?|wednes|thurs|fri|satur|sun)day['’]s)\b",
    re.I,
)
_PROMO_EMOJI_RE = re.compile("[\u2600-\u27bf\u303d\U0001F300-\U0001FAFF]")
BOSTON_THEATER_HOUSES = (
    "citizens bank opera house", "boston opera house", "emerson colonial", "boch center",
    "wang theatre", "shubert theatre", "cutler majestic", "american repertory theater",
    "loeb drama", "huntington theatre", "calderwood pavilion", "lyric stage",
    "artsemerson", "central square theater", "boston ballet", "symphony hall",
    "jordan hall", "sanders theatre", "somerville theatre", "the wilbur",
)

# Generic recurring club showcases excluded from the Featured carousel
_GENERIC_SHOWCASE_RE = re.compile(
    r"\b(showcase|open mic|open-mic|every night|late night|early show|late show|"
    r"happy hour|new talent|pro-am|bring your|bucket pull|free comedy|comedy night|"
    r"stand-?up comedy at|comedy cellar|macdougal|village underground|fat black pussycat)\b",
    re.I,
)

_IMPROV_RE = re.compile(r"\b(improv|sketch|improv asylum|improvboston|union comedy|musical improv|crowd work)\b", re.I)
_OPENMIC_RE = re.compile(r"\b(open mic|open-mic|mic night|bucket pull|sign[- ]?up mic)\b", re.I)
_PRICE_NUM_RE = re.compile(r"\$\s*(\d+(?:\.\d{2})?)")

BOROUGH_ORDER = ("boston", "cambridge", "somerville", "brookline", "other")
BOROUGH_DISPLAY = {
    "boston": "Boston",
    "cambridge": "Cambridge",
    "somerville": "Somerville",
    "brookline": "Brookline",
    "other": "Greater Boston",
}

_COMEDY_STYLES = (("standup", "Stand-Up", "mic"), ("improv", "Improv & Sketch", "ticket"), ("openmic", "Open Mic", "mic"))
_MUSIC_STYLES = (("rock_indie", "Rock & Indie", "music"), ("jazz_blues", "Jazz & Blues", "music"), ("pop", "Pop", "mic"),
                 ("hiphop_rnb", "Hip-Hop & R&B", "music"), ("electronic", "Electronic & Club", "music"),
                 ("folk_trad", "Folk & Trad", "music"), ("latin_global", "Latin & Global", "music"),
                 ("classical", "Classical", "music"), ("other", "Other Live Music", "music"))


def _music_style(e):
    g = genre_hubs.genre(e)
    return g if g in {k for k, _l, _e in _MUSIC_STYLES} else "other"


def _edm_styles():
    import edm_hub
    return edm_hub.STYLES


def _edm_style(e):
    import edm_hub
    return edm_hub.style_of(e)


_MARKET_ICONS = {"farmers": "tree", "holiday": "spark", "craft": "palette", "night": "moon", "festival": "ticket"}


def _markets_styles():
    import template as _T
    out = []
    for k, lbl in [(k, lbl) for k, lbl, _rx in _T._MARKET_TYPES] + [_T._FESTIVAL_TYPE, _T._MARKET_OTHER]:
        out.append((k, lbl, _MARKET_ICONS.get(k, "bag")))
    return tuple(out)


def _markets_style(e):
    import template as _T
    return _T.market_type(e)


def _kids_styles():
    import template as _T
    return tuple((k, lbl, icon) for k, lbl, icon, _pat in _T._KID_KINDS) + (_T._KID_OTHER,)


def _kids_style(e):
    import template as _T
    return _T._kid_tags(e)[1]


_THEATER_STYLES = (
    ("broadway", "Broadway & Musicals", "ticket"),
    ("dance", "Dance & Ballet", "ticket"),
    ("opera", "Opera & Classical", "music"),
    ("cabaret", "Cabaret & Drag", "mic"),
    ("plays", "Plays & Off-Broadway", "ticket"),
    ("other", "Other Stage", "ticket"),
)
_TH_DANCE_RE = re.compile(r"\b(ballet|nutcracker|dance|choreograph|alvin ailey|nycb|abt|flamenco|tango)\b", re.I)
_TH_OPERA_RE = re.compile(r"\b(opera|metropolitan opera|symphony|philharmonic|oratorio|operetta|chamber)\b", re.I)
_TH_CABARET_RE = re.compile(r"\b(cabaret|drag|burlesque|variety|circus|magic|illusion|puppet)\b", re.I)
_TH_MUSICAL_RE = re.compile(r"\b(musical|broadway|rockettes|spectacular|wicked|hamilton|lion king|aladdin|chicago|moulin rouge|book of mormon|hadestown|mj\b|gatsby|outsiders|little shop)\b", re.I)


def _theater_style(e):
    blob = f'{e.get("name") or ""} {e.get("venue") or ""} {e.get("description") or ""}'
    cat = (e.get("category") or "").lower()
    if cat == "dance" or _TH_DANCE_RE.search(blob):
        return "dance"
    if _TH_OPERA_RE.search(blob):
        return "opera"
    if _TH_CABARET_RE.search(blob):
        return "cabaret"
    if _TH_MUSICAL_RE.search(blob):
        return "broadway"
    return "plays"


_FREE_STYLES = (
    ("music", "Live Music & DJs", "music"),
    ("comedy", "Comedy & Open Mics", "mic"),
    ("art", "Art, Museums & Film", "palette"),
    ("talks", "Talks, Books & Tech", "book"),
    ("markets", "Markets & Food", "bag"),
    ("family", "Kids & Family", "balloon"),
    ("outdoors", "Outdoors & Sports", "tree"),
    ("community", "Community & Games", "people"),
)


def _free_style(e):
    cat = (e.get("category") or "").lower()
    if cat in ("music", "classical", "clubbing", "dance"):
        return "music"
    if cat == "comedy":
        return "comedy"
    if cat in ("art", "film", "theater", "stage"):
        return "art"
    if cat in ("talks", "books", "tech"):
        return "talks"
    if cat in ("markets", "food"):
        return "markets"
    if cat == "family":
        return "family"
    if cat in ("outdoors", "sports", "fitness"):
        return "outdoors"
    return "community"


def _college_styles():
    from college import COLLEGE_KINDS
    return tuple((k, lbl, icon) for k, icon, lbl in COLLEGE_KINDS)


def _college_style(e):
    from college import college_kind
    return college_kind(e)


_HIGHLIGHTS_STYLES = (
    ("music", "Live Music & DJs", "music"),
    ("theater", "Theater & Dance", "ticket"),
    ("comedy", "Comedy", "mic"),
    ("film_art", "Film & Art", "film"),
    ("markets", "Markets & Food", "bag"),
    ("talks", "Talks & Books", "book"),
    ("community", "Community & Sports", "spark"),
)


def _highlights_style(e):
    cat = (e.get("category") or "").lower()
    if cat in ("music", "classical", "clubbing"):
        return "music"
    if cat in ("theater", "stage", "dance"):
        return "theater"
    if cat == "comedy":
        return "comedy"
    if cat in ("film", "art"):
        return "film_art"
    if cat in ("markets", "food"):
        return "markets"
    if cat in ("talks", "books", "tech"):
        return "talks"
    return "community"


# What differs between the pages that share this layout. Everything else (sidebar filters, map,
# Near me, first page in the HTML, the rest from DATA_FILE) is the same.
PROFILES = {
    "comedy": {
        "h1": "Comedy Shows", "noun": "comedy shows", "unit": "shows", "place": "club",
        "styles": _COMEDY_STYLES, "style_title": "Style",
        "eyebrow": "Headliners &amp; Big Theater Shows (Book Ahead)", "feat_label": "featured headliners",
        "big_rooms": None, "big_tag": "Theater", "feat_price": 35, "feat_skip_style": "openmic",
        # The listing is only the next ~60 shows (a few days); headliners tour months out.
        "feat_days": 120, "feat_prefer_image": True,
        "search_ph": "Comics, shows, clubs…", "venue_title": "Club / Venue", "map_title": "Club Map",
        "mob": "Filter Comedy Shows", "fallback_venue": "Boston Comedy Club", "more": "Load More Shows",
        "disclaimer": "*Lineups and showtimes are subject to change. Click through to confirm with the club.",
        "free_lbl": "Free shows only", "soldout_lbl": "Hide sold-out shows",
    },
    "music": {
        "h1": "Live Music &amp; Concerts", "noun": "concerts &amp; shows", "unit": "shows", "place": "venue",
        "styles": _MUSIC_STYLES, "style_title": "Genre",
        "eyebrow": "Big Concerts Soon &amp; Worth Booking Ahead", "feat_label": "big concerts",
        "big_rooms": None, "big_tag": "", "feat_price": None, "feat_skip_style": None,
        # A pick at a small room (Yellowcard at Off the Rails) ranks with the headline rooms, above a routine
        # big-club night. The next three weeks come first, then later concerts that may sell out (as in theater),
        # three a room at most so one symphony season doesn't take them all.
        "feat_pick_pts": 4, "feat_soon_days": 21, "feat_soon_max": 35, "feat_later_per_room": 3,
        "feat_prefer_image": True,
        "search_ph": "Artists, venues, genres…", "venue_title": "Venue", "map_title": "Venue Map",
        "mob": "Filter Concerts", "fallback_venue": "Boston Venue", "more": "Load More Shows",
        "disclaimer": "*Lineups and set times change. Click through to confirm with the venue.",
        "free_lbl": "Free shows only", "soldout_lbl": "Hide sold-out shows",
    },
    "edm": {
        "h1": "EDM, House &amp; Techno", "noun": "EDM nights", "unit": "nights", "place": "venue",
        "styles": None, "style_title": "Music Style",
        "eyebrow": "Upcoming Big Shows", "feat_label": "big shows",
        "big_rooms": None, "big_tag": "", "feat_price": None, "feat_skip_style": None,
        # Featured row looks 60 days out (the listing stops at its first `limit` nights, ~4 weeks), and a
        # show at a small club (Middlesex, Phoenix Landing...) needs a picture and a $25+ ticket to make it.
        "feat_days": 60, "feat_small_room_price": 25, "feat_skip_weekly": True, "feat_prefer_image": True,
        "search_ph": "DJs, parties, clubs…", "venue_title": "Club / Venue", "map_title": "Club Map",
        "mob": "Filter EDM Nights", "fallback_venue": "Boston Club", "more": "Load More",
        "disclaimer": "*Lineups and set times change. Click through to confirm with the venue.",
        "free_lbl": "Free / no cover only", "soldout_lbl": "Hide sold-out nights",
    },
    "markets": {
        "h1": "Markets, Fairs &amp; Festivals", "noun": "markets &amp; festivals", "unit": "events", "place": "market",
        "styles": None, "style_title": "Market Type",
        "eyebrow": "Featured Markets &amp; Fairs", "feat_label": "featured markets",
        "big_rooms": None, "big_tag": "Market", "feat_price": None, "feat_skip_style": None,
        "feat_prefer_image": True,
        "search_ph": "Markets, fleas, craft fairs…", "venue_title": "Location / Market", "map_title": "Market Map",
        "mob": "Filter Markets", "fallback_venue": "Boston Market", "more": "Load More Markets",
        "disclaimer": "*Hours and vendor lineups can change with weather. Click through to confirm.",
        "free_lbl": "Free entry only", "soldout_lbl": "Hide sold-out events",
    },
    "kids": {
        "h1": "Kids &amp; Family Events", "noun": "family events", "unit": "events", "place": "venue",
        "styles": None, "style_title": "Activity",
        "eyebrow": "Featured Family Events", "feat_label": "featured picks",
        "big_rooms": None, "big_tag": "Featured", "feat_price": None, "feat_skip_style": None,
        "feat_prefer_image": True,
        "search_ph": "Storytimes, museums, parks…", "venue_title": "Venue / Library", "map_title": "Family Map",
        "mob": "Filter Family Events", "fallback_venue": "Boston Family Venue", "more": "Load More Events",
        "disclaimer": "*Times and age ranges can change. Click through to confirm with the venue.",
        "free_lbl": "Free events only", "soldout_lbl": "Hide sold-out events",
    },
    "theater": {
        "h1": "Broadway, Off-Broadway &amp; Theater", "noun": "shows", "unit": "shows", "place": "theater",
        "styles": _THEATER_STYLES, "style_title": "Type",
        "eyebrow": "On Stage Now &amp; Worth Booking Ahead", "feat_label": "featured shows",
        "big_rooms": None, "big_tag": "Stage", "feat_price": None, "feat_skip_style": None,
        # Shows in the next three weeks get first claim on the row; the remaining cards (15 at least)
        # go to later shows people may want to book before they sell out.
        "feat_soon_days": 21, "feat_soon_max": 35,
        "feat_prefer_image": True,
        "search_ph": "Shows, musicals, theaters…", "venue_title": "Theater / Venue", "map_title": "Theater Map",
        "mob": "Filter Theater Shows", "fallback_venue": "Boston Theater", "more": "Load More Shows",
        "disclaimer": "*Showtimes and casting are subject to change. Click through to confirm with the box office.",
        "free_lbl": "Free shows only", "soldout_lbl": "Hide sold-out shows",
    },
    "free": {
        "h1": "Free Things to Do in Boston", "noun": "free events", "unit": "events", "place": "venue",
        "styles": _FREE_STYLES, "style_title": "Category",
        "eyebrow": "Featured Free Events", "feat_label": "featured picks",
        "big_rooms": None, "big_tag": "Free Pick", "feat_price": None, "feat_skip_style": None,
        "feat_prefer_image": True,
        "search_ph": "Museums, open mics, libraries, parks…", "venue_title": "Venue / Library", "map_title": "Free Events Map",
        "mob": "Filter Free Events", "fallback_venue": "Boston Venue", "more": "Load More Events",
        "disclaimer": "*Free admission and RSVP requirements can change. Click through to confirm with the organizer.",
        "free_lbl": "Free events only", "soldout_lbl": "Hide sold-out events",
        "hide_free_chk": True,
    },
    "college": {
        "h1": "College Games, Concerts &amp; Talks", "noun": "college events", "unit": "events", "place": "campus venue",
        "styles": None, "style_title": "Event Type",
        "eyebrow": "Featured Games, Concerts &amp; Talks", "feat_label": "featured events",
        "big_rooms": None, "big_tag": "Campus", "feat_price": None, "feat_skip_style": None,
        "feat_prefer_image": True,
        "search_ph": "Schools, hockey, recitals, talks…", "venue_title": "Campus / Venue", "map_title": "Campus Map",
        "mob": "Filter College Events", "fallback_venue": "Boston Campus", "more": "Load More Events",
        "disclaimer": "*Schedules and public admission rules can change. Click through to confirm with the school.",
        "free_lbl": "Free admission only", "soldout_lbl": "Hide sold-out events",
    },
    "highlights": {
        "h1": "Boston Event Highlights", "noun": "highlights", "unit": "picks", "place": "venue",
        "styles": _HIGHLIGHTS_STYLES, "style_title": "Category",
        "eyebrow": "Top Editor's Picks · Upcoming", "feat_label": "top picks",
        "big_rooms": None, "big_tag": "Highlight", "feat_price": None, "feat_skip_style": None,
        "feat_prefer_image": True,
        "search_ph": "Concerts, theater, comedy, markets…", "venue_title": "Venue", "map_title": "Highlights Map",
        "mob": "Filter Highlights", "fallback_venue": "Boston Venue", "more": "Load More Highlights",
        "disclaimer": "*Lineups, times, and ticket availability can change. Click through to confirm with the venue.",
        "free_lbl": "Free picks only", "soldout_lbl": "Hide sold-out events",
    },
}


MAJOR_MARKETS = (
    "snowport", "sowa", "bow market", "boston public market", "harvard square",
    "greenway", "faneuil hall", "copley square", "central square", "union square",
    "davis square", "charles river", "seaport", "time out market", "boston women's market",
)
MAJOR_KIDS_VENUES = (
    "boston children's museum", "museum of science", "new england aquarium",
    "franklin park zoo", "harvard museum of natural history", "arnold arboretum",
    "museum of fine arts", "boston public library", "cambridge public library",
    "somerville public library", "puppet showplace", "discovering justice",
    "mass audubon", "drumlin farm", "stone zoo",
)
MAJOR_FREE_VENUES = (
    "museum of fine arts", "ica boston", "institute of contemporary art",
    "harvard art museums", "isabella stewart gardner", "boston public library",
    "cambridge public library", "somerville public library", "boston public market",
    "rose kennedy greenway", "charles river", "boston common", "faneuil hall",
    "bow market", "mit museum", "mit open space", "arnold arboretum",
    "harvard museum of natural history", "time out market", "hatch shell",
)
MAJOR_COLLEGE_VENUES = (
    "agganis arena", "conte forum", "alumni stadium", "matthews arena",
    "harvard stadium", "bright-landry", "jordan hall", "sanders theatre",
    "kresge auditorium", "berklee performance center", "tsai performance",
    "blackman auditorium", "granoff music", "longy school", "robsham",
    "walter brown arena", "case gym", "cabot center",
)


def _profile(kind):
    prof = dict(PROFILES[kind])
    prof["kind"] = kind
    if kind == "comedy":
        prof["style_of"], prof["big_rooms"], prof["feat_skip_re"] = _classify_style, MAJOR_THEATERS, _GENERIC_SHOWCASE_RE
    elif kind == "music":
        prof["style_of"], prof["big_rooms"], prof["headline_rooms"] = _music_style, BOSTON_MUSIC_BIG_ROOMS, BOSTON_MUSIC_HEADLINE_ROOMS
    elif kind == "edm":
        prof["styles"], prof["style_of"], prof["big_rooms"] = _edm_styles(), _edm_style, BOSTON_EDM_BIG_ROOMS
        prof["headline_rooms"], prof["concert_rooms"] = BOSTON_EDM_HEADLINE_ROOMS, BOSTON_EDM_CONCERT_ROOMS
        prof["feat_skip_re"] = _EDM_FEAT_NOISE_RE
    elif kind == "markets":
        prof["styles"], prof["style_of"], prof["big_rooms"] = _markets_styles(), _markets_style, MAJOR_MARKETS
    elif kind == "kids":
        prof["styles"], prof["style_of"], prof["big_rooms"] = _kids_styles(), _kids_style, MAJOR_KIDS_VENUES
    elif kind == "theater":
        prof["style_of"], prof["big_rooms"] = _theater_style, BOSTON_THEATER_HOUSES
    elif kind == "free":
        prof["style_of"], prof["big_rooms"] = _free_style, MAJOR_FREE_VENUES
    elif kind == "college":
        prof["styles"], prof["style_of"], prof["big_rooms"] = _college_styles(), _college_style, MAJOR_COLLEGE_VENUES
    elif kind == "highlights":
        prof["style_of"] = _highlights_style
        prof["big_rooms"] = BOSTON_MUSIC_HEADLINE_ROOMS + BOSTON_THEATER_HOUSES + MAJOR_THEATERS
    return prof


GUIDE_FIRST_MAX, GUIDE_STEP = 120, 60   # guide_hubs pages: a borough's first day can be 900 events


COMEDY_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Fredoka:wght@600;700&display=swap" rel="stylesheet">\n'
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>'
)

_BRICK_SVG = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='40' viewBox='0 0 80 40'%3E"
    "%3Crect width='80' height='40' fill='%23120b0c'/%3E"
    "%3Cpath d='M0 20h80M0 40h80M40 0v20M0 20v20M80 20v20' stroke='%23251618' stroke-width='2'/%3E"
    "%3C/svg%3E"
)

_PHONE_CSS = """
.ch-bar, .ch-map-col, .ch-by-time, .ch-spot { display:none; }
.ch-sheet { color:var(--c-fg); }
.ch-map-note { margin:6px 0 0; font-size:12px; line-height:1.45; color:var(--c-muted); }
.ch-map-note button { border:0; background:none; padding:4px 0; font:inherit; font-weight:600; color:var(--c-red); text-decoration:underline; text-underline-offset:2px; cursor:pointer; }
.ch-many { background:#1f2937; font-size:12.5px; }
.ch-picking #ch-map, .ch-picking #ch-map .leaflet-interactive { cursor:crosshair; }
.ch-picking .ch-map-wrap { outline:3px solid var(--c-red); outline-offset:2px; }
.ch-picking #ch-map .leaflet-marker-icon { pointer-events:none !important; opacity:.55; }
@media (max-width:900px) {
  /* A short header and picture row, so the list starts on the first screen */
  body:is(:has(.ch-page), .ch-dance-parties) .ch-hero { padding:14px 14px 12px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-hero h1 { font-size:23px; line-height:1.2; margin:0 0 4px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-stats { gap:2px 14px; font-size:13px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-stats strong { font-size:14px; }
  body:has(.ch-page) .ch-sub { display:none; }
  body:has(.ch-page) .ch-hero-top { margin-bottom:10px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-carousel-head { margin-bottom:8px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat { flex:0 0 272px; flex-direction:row; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-media { flex:0 0 96px; width:96px; aspect-ratio:auto; min-height:104px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-media img { position:absolute; inset:0; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-top { top:5px; left:5px; right:5px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-pick-pill { display:none; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-date-pill { padding:2px 6px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-body { min-width:0; padding:9px 11px; gap:3px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-title { min-height:0; font-size:14.5px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-times { padding-top:2px; }
  body:is(:has(.ch-page), .ch-dance-parties) .ch-feat-time + .ch-feat-time { display:none; }

  /* The search row scrolls off; the dates, Filters and what is picked stay. --ch-top (set by the script) is how tall that part is. */
  .ch-bar { position:sticky; top:-60px; z-index:30; display:grid; gap:8px; min-height:118px; box-sizing:border-box; padding:12px 14px 8px; background:var(--c-bg); align-content:start; }
  .ch-page:has([data-view="map"]) > .ch-bar { top:0; }
  .ch-bar-top, .ch-bar-dates { display:flex; gap:8px; min-width:0; }
  .ch-bar .ch-input { flex:1; min-width:0; min-height:46px; margin:0; background:var(--c-surface); }
  .ch-page .ch-input, .ch-page .ch-select { font-size:16px; }   /* under 16px, iPhones zoom the page in on a tap */
  .ch-views { order:1; flex:none; display:grid; grid-template-columns:1fr 1fr; margin-left:auto; border:1px solid var(--c-border); border-radius:10px; overflow:hidden; }
  .ch-views button { min-height:44px; padding:0 14px; border:0; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
  .ch-views button + button { border-left:1px solid var(--c-border); }
  .ch-views button[aria-pressed="true"] { background:var(--c-red); color:#fff; }
  .ch-feed-col > .ch-quick { display:none; }
  .ch-bar .ch-quick { flex:1; min-width:0; margin:0; padding:0 18px 0 0; -webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 22px),transparent); mask-image:linear-gradient(90deg,#000 calc(100% - 22px),transparent); }
  .ch-open-sheet { order:1; flex:none; min-height:44px; margin-left:auto; padding:0 14px; border:1px solid var(--c-border); border-radius:10px; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
  .ch-open-sheet.on { border-color:var(--c-red); color:var(--c-red); }
  .ch-active { display:flex; gap:6px; overflow-x:auto; scrollbar-width:none; }
  .ch-active[hidden] { display:none; }
  .ch-active button { flex:none; max-width:240px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-height:40px; padding:0 12px; border:1px solid var(--c-red); border-radius:8px; background:none; color:var(--c-fg); font:inherit; font-size:13.5px; font-weight:600; cursor:pointer; }

  .ch-layout { margin-top:0; }
  .ch-layout > .ch-sidebar { display:none; }
  .ch-sheet { width:100%; max-width:560px; max-height:88vh; max-height:88dvh; margin:auto auto 0; padding:0; border:0; border-radius:16px 16px 0 0; background:var(--c-bg); overflow:hidden; }
  .ch-sheet::backdrop { background:rgba(5,7,12,.55); }
  html:has(.ch-sheet[open]) { overflow:hidden; }
  .ch-sheet-in { display:flex; flex-direction:column; max-height:88vh; max-height:88dvh; }
  .ch-sheet-top { display:flex; align-items:center; justify-content:space-between; padding:8px 8px 4px 16px; }
  .ch-sheet-top h2 { margin:0; font-size:18px; }
  .ch-x { width:44px; height:44px; border:0; background:none; color:var(--c-fg); font-size:17px; cursor:pointer; }
  .ch-sheet-body { overflow-y:auto; overscroll-behavior:contain; padding:4px 16px 18px; }
  .ch-sheet .ch-sidebar { position:static; max-height:none; padding:0; border:0; border-radius:0; background:none; overflow:visible; }
  .ch-sheet .ch-fg-map, .ch-sheet .ch-reset, .ch-sheet .ch-fg-search { display:none; }
  .ch-sheet .ch-fg-title { font-size:15px; letter-spacing:0; text-transform:none; color:var(--c-fg); }
  .ch-sheet .ch-chk { min-height:44px; font-size:15px; }
  .ch-sheet .ch-chk input { width:20px; height:20px; }
  .ch-sheet-foot { display:flex; gap:8px; padding:10px 16px calc(10px + env(safe-area-inset-bottom, 0px)); border-top:1px solid var(--c-border); }
  .ch-sheet-foot button { min-height:48px; padding:0 18px; border:1px solid var(--c-border); border-radius:10px; background:none; color:var(--c-fg); font:inherit; font-weight:700; cursor:pointer; }
  .ch-sheet-foot .ch-show { flex:1; border-color:var(--c-red); background:var(--c-red); color:#fff; }

  /* The sort row over the list; the same buttons sit on the map in the map view */
  .ch-feed-head { flex-wrap:nowrap; align-items:center; min-height:44px; margin-bottom:0; }
  .ch-feed-count { flex:1 1 0; }
  .ch-feed-head .ch-near-wrap { gap:0; flex:none; }
  .ch-feed-head .ch-near { display:block; min-height:44px; padding:0 9px; border:0; border-radius:0; background:none; color:var(--c-muted); font-size:13.5px; }
  .ch-feed-head .ch-near::before { display:none; }
  .ch-feed-head .ch-near[aria-pressed="true"] { color:var(--c-red); font-weight:700; text-decoration:underline; text-decoration-thickness:2px; text-underline-offset:6px; }
  .ch-near-note { margin:0 0 6px; font-size:13.5px; }
  .ch-bar .ch-near-note { margin:0; color:var(--c-fg); font-weight:600; }
  .ch-day-hdr { position:sticky; top:calc(var(--ch-top, 60px) - 1px); z-index:5; padding-top:8px; background:var(--c-bg); }
  .ch-card .ch-venue-btn { pointer-events:none; }   /* a tap on a card opens it; "See all" at a venue is in the details */
  .ev-panel .ch-here-too { min-height:44px; padding:0; border:0; background:none; color:var(--c-red); font:inherit; font-size:14px; font-weight:600; text-decoration:underline; text-underline-offset:3px; cursor:pointer; }

  .ch-layout[data-view="map"] .ch-map-col { display:block; }
  .ch-layout[data-view="map"] .ch-feed-col { display:none; }
  .ch-map-col .ch-map-wrap { position:relative; border-radius:12px; height:calc(100vh - var(--ch-top, 120px) - 64px); height:calc(100dvh - var(--ch-top, 120px) - 64px); min-height:300px; }
  .ch-map-col #ch-map { isolation:isolate; }
  .ch-map-col .ch-map-note { font-size:12.5px; }
  .ch-map-wrap .ch-near-wrap { position:absolute; z-index:2; top:10px; right:10px; }
  .ch-map-wrap .ch-by-time { display:none; }
  .ch-map-wrap .ch-near { min-height:44px; padding:0 13px; background:var(--c-surface); box-shadow:0 2px 8px rgba(0,0,0,.35); }
  .ch-map-wrap .ch-near.on:not(.ch-wait)::after { content:"✕"; }
  .ch-spot:not([hidden]) { display:block; position:absolute; z-index:3; left:8px; right:8px; bottom:8px; max-height:58%; overflow-y:auto; overscroll-behavior:contain; border:1px solid var(--c-border); border-radius:14px; background:var(--c-surface); box-shadow:0 10px 30px rgba(0,0,0,.4); }
  .ch-spot .ch-x { position:sticky; float:right; top:0; background:var(--c-surface); border-radius:14px; }
  .ch-spot-in { padding:12px 14px; font-size:13.5px; color:var(--c-muted); }
  .ch-spot-in strong { font-size:16px; color:var(--c-fg); }
  .ch-spot-in button { display:block; width:100%; min-height:44px; padding:8px 0; border:0; border-top:1px solid var(--c-border); background:none; color:var(--c-fg); font:inherit; font-size:14.5px; font-weight:600; text-align:left; cursor:pointer; }
  .ch-spot-in strong + button, .ch-spot-in span + button { margin-top:8px; }
  .ch-spot-in small { display:block; font-size:13px; font-weight:500; color:var(--c-muted); }
  .ch-spot-in .ch-see { color:var(--c-red); }
}
"""

COMEDY_CSS = f"""
body.comedy-hub {{
  --c-red: #DC281D;
  --c-red-hover: #C91F1A;
  --c-amber: #F59E0B;
  --c-amber-text: #F59E0B;
  --c-bg: #0f1117;
  --c-surface: #171a24;
  --c-surface-2: #1f2433;
  --c-border: rgba(255,255,255,0.09);
  --c-fg: #f3f5fa;
  --c-muted: #98a2b3;
  background: var(--c-bg);
  color: var(--c-fg);
}}
[data-theme="light"] body.comedy-hub,
html[data-theme="light"] body.comedy-hub {{
  --c-bg: #f8fafc;
  --c-surface: #ffffff;
  --c-surface-2: #f1f5f9;
  --c-border: #e2e8f0;
  --c-fg: #111827;
  --c-muted: #5b6779;
  --c-amber-text: #b45309;
}}
body.comedy-hub main {{ max-width: none; padding: 0 0 56px; }}
body.comedy-hub .hub-grid {{ display: block; }}

/* Same layout, own accent per hub */
body.comedy-hub.ch-music {{ --c-red: #6d4aff; --c-red-hover: #5835ee; --c-accent-rgb: 109,74,255; }}
body.comedy-hub.ch-edm {{ --c-red: #c026d3; --c-red-hover: #a21caf; --c-accent-rgb: 192,38,211; }}
body.comedy-hub.ch-markets {{ --c-red: #c2410c; --c-red-hover: #9a3412; --c-accent-rgb: 194,65,12; }}
body.comedy-hub.ch-kids {{ --c-red: #0276b3; --c-red-hover: #0369a1; --c-accent-rgb: 2,132,199; }}
body.comedy-hub.ch-theater {{ --c-red: #be123c; --c-red-hover: #9f1239; --c-accent-rgb: 190,18,60; }}
body.comedy-hub.ch-free {{ --c-red: #059669; --c-red-hover: #047857; --c-accent-rgb: 5,150,105; }}
body.comedy-hub.ch-college {{ --c-red: #2563eb; --c-red-hover: #1d4ed8; --c-accent-rgb: 37,99,235; }}
body.comedy-hub.ch-highlights {{ --c-red: #b45309; --c-red-hover: #92400e; --c-accent-rgb: 217,119,6; }}
.ch-music .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(109,74,255,0.32) 0%, rgba(236,72,153,0.10) 45%, #0c0a16 100%);
}}
.ch-edm .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(192,38,211,0.30) 0%, rgba(6,182,212,0.12) 45%, #080a14 100%);
}}
.ch-markets .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(234,88,12,0.30) 0%, rgba(245,158,11,0.12) 45%, #120d0a 100%);
}}
.ch-kids .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(2,132,199,0.32) 0%, rgba(56,189,248,0.12) 45%, #0a101a 100%);
}}
.ch-theater .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(190,18,60,0.34) 0%, rgba(245,158,11,0.10) 45%, #14090d 100%);
}}
.ch-free .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(16,185,129,0.32) 0%, rgba(52,211,153,0.10) 45%, #071410 100%);
}}
.ch-college .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(37,99,235,0.34) 0%, rgba(185,28,28,0.12) 45%, #0a0f1c 100%);
}}
.ch-highlights .ch-hero {{
  background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(245,158,11,0.34) 0%, rgba(217,119,6,0.12) 45%, #141008 100%);
}}

/* Brick-Wall Hero */
.ch-hero {{
  background-color: #120b0c;
  background-image:
    radial-gradient(ellipse 65% 80% at 50% 0%, rgba(231,44,33,0.28) 0%, rgba(245,158,11,0.09) 42%, rgba(12,8,9,0.92) 100%),
    url("{_BRICK_SVG}");
  color: #fff;
  padding: 28px 20px 28px;
  border-bottom: 1px solid rgba(255,255,255,0.08);
}}
/* The glows are see-through and the header text is always white, so light mode needs the dark ground too */
.ch-hero {{ background-color: #0c0a10 !important; }}
.ch-hero-inner {{ max-width: 1260px; margin: 0 auto; }}
.ch-hero-top {{ text-align: center; margin-bottom: 20px; }}
.ch-hero h1 {{
  font-family: 'Fredoka', system-ui, -apple-system, sans-serif;
  font-size: clamp(26px, 4vw, 38px); font-weight: 700; margin: 0 0 6px; color: #fff;
}}
.ch-stats {{ display: flex; justify-content: center; flex-wrap: wrap; gap: 8px 20px; font-size: 14px; color: rgba(255,255,255,0.7); margin: 0; }}
.ch-stats strong {{ color: #fff; font-size: 18px; }}
.ch-sub {{ max-width: 660px; margin: 0 auto 10px; font-size: 14.5px; line-height: 1.5; color: rgba(255,255,255,0.78); }}
.ch-quick {{ display: flex; gap: 6px; overflow-x: auto; scrollbar-width: none; margin-bottom: 12px; padding-bottom: 2px; }}
.ch-quick::-webkit-scrollbar {{ display: none; }}
.ch-qk {{ flex: 0 0 auto; padding: 7px 14px; border-radius: 999px; border: 1px solid var(--c-border); background: var(--c-surface);
  color: var(--c-fg); font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; }}
.ch-qk:hover {{ border-color: var(--c-red); }}
.ch-qk[aria-pressed="true"] {{ background: var(--c-red); border-color: var(--c-red); color: #fff; }}
.ch-also {{ margin: 7px 0 0; font-size: 12.5px; color: var(--c-muted); font-weight: 600; }}
.ch-chk[hidden], .ch-fg[hidden] {{ display: none; }}
.ch-card-actions .ev-star {{ width: 34px; height: 34px; border-radius: 8px; border: 1px solid var(--c-border); background: var(--c-surface); font-size: 17px; }}
.ch-carousel-head {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }}
.ch-eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: rgba(255,255,255,0.75); }}
.ch-arrows {{ display: flex; gap: 6px; align-items: center; color: #fff; }}
.ch-carousel-head {{ gap: 10px; }} .ch-feat-box.folded .ch-carousel-head {{ margin-bottom: 0; }}
.ch-arrow {{
  width: 32px; height: 32px; border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.24); background: rgba(0,0,0,0.5);
  color: #fff; font-size: 18px; line-height: 1; cursor: pointer; display: grid; place-items: center;
}}
.ch-arrow:hover {{ background: var(--c-red); border-color: var(--c-red); }}
.ch-carousel {{
  display: flex; gap: 12px; overflow-x: auto; scroll-behavior: smooth;
  scroll-snap-type: x mandatory; scrollbar-width: none; padding-bottom: 4px;
}}
.ch-carousel::-webkit-scrollbar {{ display: none; }}
.ch-feat {{
  flex: 0 0 245px; scroll-snap-align: start;
  background: rgba(18,18,24,0.88); backdrop-filter: blur(8px);
  border: 1px solid rgba(255,255,255,0.13); border-radius: 12px; overflow: hidden;
  display: flex; flex-direction: column;
  transition: transform .15s ease, border-color .15s ease;
}}
.ch-feat:hover {{ transform: translateY(-2px); border-color: rgba(245,158,11,0.55); }}
.ch-feat-media {{
  position: relative; width: 100%; aspect-ratio: 16 / 10; text-decoration: none; color: inherit;
  background: radial-gradient(circle at 50% 25%, rgba(231,44,33,0.42), rgba(245,158,11,0.16) 45%, #16131a 100%);
  display: flex; align-items: center; justify-content: center; overflow: hidden;
}}
.ch-feat-media img {{ width: 100%; height: 100%; object-fit: cover; display: block; transition: transform .2s ease; }}
a.ch-feat-media:hover img {{ transform: scale(1.03); }}
.ch-feat-media:has(> .ch-feat-mic) {{ background: radial-gradient(circle at 30% 20%, rgba(var(--c-accent-rgb, 231,44,33),.55), transparent 60%), #151822; }}
.ch-feat-mic {{ font-size: 36px; opacity: .78; filter: drop-shadow(0 4px 12px rgba(0,0,0,0.6)); }}
.ch-feat-top {{
  position: absolute; top: 8px; left: 8px; right: 8px;
  display: flex; justify-content: space-between; align-items: center; gap: 6px;
}}
.ch-feat-body {{ padding: 12px 13px 13px; display: flex; flex-direction: column; gap: 5px; flex: 1; }}
.ch-date-pill {{
  font-size: 11px; font-weight: 700; background: rgba(0,0,0,0.65); color: #fff;
  border: 1px solid rgba(255,255,255,0.16); border-radius: 999px; padding: 2px 8px;
}}
.ch-pick-pill {{
  font-size: 10.5px; font-weight: 700; color: #F59E0B;
  background: rgba(245,158,11,0.15); border: 1px solid rgba(245,158,11,0.35);
  border-radius: 999px; padding: 2px 7px;
}}
.ch-feat-title {{
  font-weight: 700; font-size: 15px; line-height: 1.25; color: #fff;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 38px;
}}
.ch-feat-title a {{ color: inherit; text-decoration: none; }}
.ch-feat-title a:hover {{ color: #fbbf24; }}
.ch-feat-venue {{ font-size: 12.5px; color: rgba(255,255,255,0.7); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ch-feat-times {{ margin-top: auto; padding-top: 6px; display: flex; flex-direction: column; gap: 4px; }}
.ch-feat-time {{ font-size: 12.5px; font-weight: 700; color: #F59E0B; text-decoration: none; }}
.ch-feat-time:hover {{ color: #fbbf24; text-decoration: underline; }}

/* Compact Going On Sale Soon strip */
.ch-onsale-wrap {{ margin-top: 16px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,0.1); }}
.ch-onsale-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }}
.ch-onsale-sub {{ font-size: 12px; color: rgba(255,255,255,0.62); }}
.ch-onsale-strip {{
  display: flex; gap: 10px; overflow-x: auto; scroll-snap-type: x proximity;
  padding-bottom: 4px; scrollbar-width: none;
}}
.ch-onsale-strip::-webkit-scrollbar {{ display: none; }}
.ch-onsale-card {{
  flex: 0 0 250px; scroll-snap-align: start;
  background: rgba(255,255,255,0.055); border: 1px solid rgba(245,158,11,0.28);
  border-radius: 11px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px;
}}
.ch-onsale-card:hover {{ border-color: rgba(245,158,11,0.6); background: rgba(255,255,255,0.08); }}
.ch-onsale-badges {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.ch-onsale-when {{
  font-size: 11px; font-weight: 700; color: #111; background: #F59E0B;
  border-radius: 999px; padding: 1px 8px;
}}
.ch-onsale-pre {{
  font-size: 10.5px; font-weight: 700; color: #fde68a;
  background: rgba(245,158,11,0.18); border: 1px solid rgba(245,158,11,0.35);
  border-radius: 999px; padding: 1px 7px;
}}
.ch-onsale-title {{
  font-size: 13.5px; font-weight: 700; color: #fff;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}}
.ch-onsale-title a {{ color: inherit; text-decoration: none; }}
.ch-onsale-title a:hover {{ color: #fbbf24; }}
.ch-onsale-meta {{ font-size: 11.5px; color: rgba(255,255,255,0.68); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ch-onsale-actions {{ display: flex; align-items: center; gap: 10px; margin-top: 2px; font-size: 11.5px; font-weight: 700; }}
.ch-onsale-remind {{ color: #fbbf24; text-decoration: none; }}
.ch-onsale-remind:hover {{ text-decoration: underline; }}
.ch-onsale-link {{ color: rgba(255,255,255,0.8); text-decoration: none; margin-left: auto; }}
.ch-onsale-link:hover {{ color: #fff; text-decoration: underline; }}

/* Sidebar + Feed Layout */
.ch-layout {{
  max-width: 1260px; margin: 22px auto 0; padding: 0 20px;
  display: grid; grid-template-columns: 270px minmax(0, 1fr);
  gap: 24px; align-items: start;
}}
/* Boxes some guides put between the hero and the list: lined up with the list, not the window */
.comedy-hub main > .fm-teaser, .comedy-hub main > .td-board {{
  box-sizing: border-box; width: min(1220px, calc(100% - 40px)); margin: 22px auto 0;
}}
.ch-sidebar {{
  position: sticky; top: 16px;
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 14px;
  padding: 16px; display: flex; flex-direction: column; gap: 16px;
  max-height: calc(100vh - 32px); overflow-y: auto;
}}
.ch-fg {{ display: flex; flex-direction: column; gap: 7px; }}
.ch-fg-title {{
  font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--c-muted); margin: 0;
}}
.ch-input, .ch-select {{
  width: 100%; padding: 8px 10px; border-radius: 8px;
  border: 1px solid var(--c-border); background: var(--c-surface-2); color: var(--c-fg);
  font: inherit; font-size: 13.5px; outline: none;
}}
.ch-input:focus, .ch-select:focus {{ border-color: var(--c-red); }}
.ch-chk {{
  display: flex; align-items: center; gap: 8px; font-size: 13.5px; color: var(--c-fg); cursor: pointer;
}}
.ch-chk input {{ accent-color: var(--c-red); width: 15px; height: 15px; }}
.ch-reset {{
  width: 100%; padding: 7px 10px; border-radius: 8px;
  border: 1px solid var(--c-border); background: transparent; color: var(--c-muted);
  font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer;
}}
.ch-reset:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-map-wrap {{ border-radius: 10px; overflow: hidden; border: 1px solid var(--c-border); height: 220px; background: var(--c-surface-2); }}
#ch-map {{ width: 100%; height: 100%; }}
.ch-pin {{
  background: #E72C21; color: #fff; font-weight: 800; font-size: 11px;
  border: 2px solid #fff; border-radius: 50%; box-shadow: 0 2px 6px rgba(0,0,0,0.35);
  display: flex; align-items: center; justify-content: center;
}}

/* Grouped Feed */
.ch-feed-head {{
  display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px;
  margin-bottom: 10px;
}}
/* Shrinks before "Near me" would drop to a line of its own on phones */
.ch-feed-count {{ flex: 1 1 130px; min-width: 0; font-size: 13.5px; color: var(--c-muted); font-weight: 600; }}
.ch-day-hdr {{
  font-family: 'Fredoka', system-ui, sans-serif;
  font-size: 20px; font-weight: 700; margin: 24px 0 10px; padding-bottom: 6px;
  border-bottom: 2px solid var(--c-border); color: var(--c-fg);
}}
.ch-day-hdr:first-child {{ margin-top: 0; }}
.ch-boro-hdr {{
  font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--c-muted); margin: 14px 0 8px;
}}
.ch-cards {{ display: flex; flex-direction: column; gap: 10px; }}
.ch-card {{
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px;
  padding: 14px 16px; transition: border-color .14s ease;
}}
.ch-card:hover {{ border-color: rgba(231,44,33,0.45); }}
.ch-card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; }}
.ch-card-lead {{ display: flex; align-items: flex-start; gap: 12px; min-width: 0; flex: 1; }}
.ch-thumb {{ flex: 0 0 88px; width: 88px; height: 64px; border-radius: 8px; overflow: hidden; background: var(--c-surface-2); border: 1px solid var(--c-border); display: block; }}
.ch-thumb img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.ch-thumb-ph {{ display: flex; align-items: center; justify-content: center; text-decoration: none;
  background: radial-gradient(circle at 50% 18%, rgba(255,210,140,0.34), rgba(255,210,140,0) 62%), linear-gradient(160deg, rgba(var(--c-accent-rgb, 231,44,33),.42) 0%, rgba(var(--c-accent-rgb, 231,44,33),.14) 100%), #17141a;
  border-color: rgba(var(--c-accent-rgb, 231,44,33),0.28); }}
.ch-thumb-ph::after {{ content: ""; font-size: 24px; color: #fff; opacity: .8; }}
.ch-card-main {{ min-width: 0; flex: 1; }}
.ch-card-title {{ font-size: 16px; font-weight: 700; line-height: 1.25; margin: 0 0 4px; }}
.ch-card-title a {{ color: var(--c-fg); text-decoration: none; }}
.ch-card-title a:hover {{ color: var(--c-red); }}
.ch-card-meta {{ font-size: 13px; color: var(--c-muted); margin: 0; }}
.ch-card-time {{ font-weight: 700; color: var(--c-amber-text); }}
.ch-venue-btn {{
  background: none; border: 0; padding: 0; font: inherit; color: var(--c-fg); font-weight: 600; cursor: pointer; text-align: left;
}}
.ch-venue-btn:hover {{ color: var(--c-red); text-decoration: underline; }}
.ch-venue-page {{ color: var(--c-muted); font-size: 12.5px; text-decoration: underline; text-underline-offset: 2px; }}
.ch-venue-page:hover {{ color: var(--c-red); }}
.ch-card-actions {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
.ch-cta {{
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 148px; padding: 8px 13px; border-radius: 8px;
  background: var(--c-red); color: #fff !important; font-size: 13px; font-weight: 700;
  text-decoration: none !important; white-space: nowrap;
}}
.ch-cta:hover {{ background: var(--c-red-hover); }}
.ch-cta.soldout {{ background: var(--c-surface-2); color: var(--c-muted) !important; border: 1px solid var(--c-border); pointer-events: none; }}
.ch-share {{
  padding: 0 11px; height: 34px; font: inherit; font-size: 13px; font-weight: 600; border-radius: 8px; border: 1px solid var(--c-border);
  background: var(--c-surface); color: var(--c-muted); cursor: pointer; display: grid; place-items: center;
}}
.ch-share:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
.ch-tag {{
  font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
  background: var(--c-surface-2); color: var(--c-muted); border: 1px solid var(--c-border);
}}
.ch-tag.pick {{ background: rgba(245,158,11,0.14); color: var(--c-amber-text); border-color: rgba(245,158,11,0.35); }}
.ch-tag.free {{ background: rgba(16,185,129,0.14); color: #10b981; border-color: rgba(16,185,129,0.35); }}
.ch-tag.school {{ background: rgba(var(--c-accent-rgb, 37,99,235),0.16); color: var(--c-fg); border-color: rgba(var(--c-accent-rgb, 37,99,235),0.38); }}
.ch-desc {{
  margin: 7px 0 0; font-size: 13px; line-height: 1.45; color: var(--c-muted);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}}
.ch-more-wrap {{ text-align: center; margin-top: 20px; }}
.ch-empty {{
  background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px;
  padding: 28px 18px; text-align: center; color: var(--c-muted);
}}
.ch-disclaimer {{ text-align: center; font-size: 12px; color: var(--c-muted); font-style: italic; margin-top: 12px; }}

/* Near me: one quiet chip; the radius picker only appears once it's on */
.ch-near-wrap {{ display: flex; align-items: center; gap: 6px; }}
.ch-near {{
  padding: 5px 11px; border-radius: 999px; border: 1px solid var(--c-border);
  background: var(--c-surface); color: var(--c-fg); font: inherit; font-size: 12.5px; font-weight: 600;
  cursor: pointer; white-space: nowrap; max-width: 240px; display: inline-flex; align-items: center; gap: 6px;
}}
.ch-near-lbl {{ overflow: hidden; text-overflow: ellipsis; min-width: 0; }}
.ch-near:hover {{ border-color: var(--c-red); }}
.ch-near.on {{ background: rgba(var(--c-accent-rgb, 231,44,33),0.12); border-color: rgba(var(--c-accent-rgb, 231,44,33),0.5); color: var(--c-red); }}
.ch-radius {{ width: auto; padding: 4px 8px; font-size: 12.5px; border-radius: 999px; }}
.ch-near-note {{ font-size: 12.5px; color: var(--c-muted); margin: -4px 0 10px; }}
.ch-near-note:empty {{ display: none; }}
.ch-dist {{ font-weight: 700; color: var(--c-fg); }}
.ch-you {{ width: 14px; height: 14px; border-radius: 50%; background: #2563eb; border: 3px solid #fff; box-shadow: 0 0 0 2px rgba(37,99,235,0.35); }}
.ch-pop-links a {{ color: var(--c-red); font-weight: 700; }}

.ch-layout ~ .hub-more-guides, main > .hub-more-guides {{ max-width: 1260px; margin: 40px auto 0; padding: 24px 20px 0; }}

@media (max-width: 900px) {{
  .comedy-hub main > .fm-teaser, .comedy-hub main > .td-board {{ width: calc(100% - 28px); }}
  .ch-layout {{ grid-template-columns: minmax(0, 1fr); padding: 0 14px; margin-top: 12px; }}
  .ch-card-top {{ flex-direction: column; }}
  .ch-thumb {{ flex: 0 0 64px; width: 64px; height: 64px; }}
  .ch-card-actions {{ width: 100%; }}
  .ch-cta {{ flex: 1; min-height: 44px; box-sizing: border-box; }}
  .ch-qk {{ min-height: 44px; }}
  .ch-near, .ch-select, .ch-input, .ch-reset {{ min-height: 44px; }}
  .ch-card-actions .ch-share {{ height: 44px; }}
  .ch-card-actions .ev-star {{ width: 44px; height: 44px; }}
  .ch-chk {{ min-height: 40px; }}
  .ch-hero {{ padding: 20px 14px; }}
}}
""" + event_panel.CSS + """
  .ev-panel { --card:var(--c-surface); --border:var(--c-border); --fg:var(--c-fg); --muted:var(--c-muted); }
  .ev-panel .ev-where a { color:var(--accent); }
""" + _PHONE_CSS


_LISTING_SOURCES = ("nyc / the skint", "the skint", "nyc / secret nyc", "secret nyc")


def _clean_venue(e, fallback="Boston Comedy Club"):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\(own calendar\)$", "", v)
    if v.lower() in _LISTING_SOURCES:  # a listings site, not a place
        v = ""
    return v or fallback


def _classify_style(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:160]}"
    if _OPENMIC_RE.search(blob):
        return "openmic"
    if _IMPROV_RE.search(blob):
        return "improv"
    return "standup"


def _price_num(price):
    # "Free - $251.81": the only number is the dearest tier (often a table), so it is no starting price
    if (price or "").strip().lower().startswith("free"):
        return None
    m = _PRICE_NUM_RE.search(price or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _cta_label(price, is_free, soldout):
    if soldout:
        return "Sold Out"
    if is_free:
        return "Free · Info →"
    num = _price_num(price)
    if num is not None:
        s = f"{num:.0f}" if num.is_integer() else f"{num:.2f}"
        return f"Tickets from ${s} →"
    return "Get Tickets →"


def _is_major_theater(venue, rooms=MAJOR_THEATERS):
    if not rooms:
        return False
    low = (venue or "").lower()
    return any(k in low for k in rooms)


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA", 19
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return (f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"), t.hour


_FEAT_KEY_RE = re.compile(r"\s*(?:[|:–—(]| - | w/ | with | feat\.? | ft\.? )")
# Featured cards missing a picture may look up the ticket page's og:image. Off by default (tests,
# previews); server.py's site build turns it on.
FETCH_FEATURED_IMAGES = False
_FEAT_MAX = 50
_FEAT_PER_ROOM = 10
_FEAT_PER_ACT = 2   # one act touring several rooms ("Antonio Brown Comedy Show - Jan 9") gets two cards at most
# Add-ons sold as their own listings, and non-shows that land in a hub's category
_FEAT_ADDON_RE = re.compile(r"(?i)\b(?:add-?on|(?:personali[sz]ed )?signed (?:tour )?poster|tour experience|"
                            r"merch(?:andise)? (?:bundle|package)|parking|vip (?:package|upgrade)|gift card|"
                            r"meet (?:&|and) greet (?:package|upgrade)|vip m&g|pre-?show dinner|seat upgrade|"
                            r"paint night|whiske?y tasting|wine tasting|cask curation|trivia)\b")


def _load_hand_images():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "featured_images.json"), encoding="utf-8") as f:
            return {k: v for k, v in json.load(f).items() if not k.startswith("_") and str(v).startswith("http")}
    except (OSError, ValueError):
        return {}


# Hand-entered pictures (featured_images.json) for shows whose ticket pages the build can't read
_HAND_IMAGES = _load_hand_images()


def _hand_image(title):
    t = " ".join((title or "").lower().split())
    return _HAND_IMAGES.get(t) or _HAND_IMAGES.get(_feat_key(title))


def _feat_key(title):
    """The act part of a title: "LCD Soundsystem | Live @ Brooklyn Steel" -> "lcd soundsystem"."""
    return _FEAT_KEY_RE.split((title or "").lower(), 1)[0].strip()[:40]


def _fold(text):
    """Lowercase without accents: "Mémoire" -> "memoire"."""
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))


def _room_key(venue, prof):
    """One name per room, so "Royale", "The Royale (Boston)" and "Royale - Boston" share a per-room cap
    and dedupe as one place. Falls back to the folded venue name for rooms on none of the lists."""
    v = _fold(venue).strip()
    rooms = tuple(prof.get("concert_rooms") or ()) + tuple(prof.get("headline_rooms") or ()) + tuple(prof.get("big_rooms") or ())
    for k in sorted({_fold(r) for r in rooms}, key=len, reverse=True):
        if k and k in v:
            return k
    return v


def _same_show(a, b):
    """Two title keys at the same room on the same night name one show: a typo ("Pateice"/"Patrice
    Roberts") or one title inside the other ("Costa" / "DJ Costa's XMAS Party")."""
    a, b = re.sub(r"^dj\s+", "", a), re.sub(r"^dj\s+", "", b)
    if a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and re.search(r"\b" + re.escape(short) + r"\b", long_) is not None


def _feat_row(e, prof, highlight_of, style_keys):
    """The few fields _build_featured_cards reads, for a show past the listing's cutoff (it is not listed)."""
    t = e.get("_time")
    if not isinstance(t, datetime):
        return None
    d = t.date()
    venue = _clean_venue(e, prof["fallback_venue"])
    price = (e.get("price") or "").strip()
    hl = highlight_of(e)
    time_lbl, hour = _fmt_time(t)
    style = prof["style_of"](e)
    img = e.get("image") if isinstance(e.get("image"), str) and e.get("image").startswith("http") else ""
    return {
        "title": (e.get("title") or e.get("name") or "").strip(), "url": (e.get("url") or "").strip(),
        "venue": venue, "image": img, "date": d.isoformat(), "date_short": d.strftime("%a, %b %-d"),
        "time_lbl": time_lbl, "hour": hour, "price_num": _price_num(price), "soldout": bool(e.get("sold_out") or "sold out" in (e.get("name") or e.get("title") or "").lower()),
        "style": style if style in style_keys else prof["styles"][-1][0], "pick": bool(hl and not hl.get("auto")),
        "major": _is_major_theater(venue, prof["big_rooms"]),
    }


def _build_featured_cards(rows, prof=None):
    """Big rooms, Editor's Picks and (comedy) higher-ticket advance-booking shows."""
    prof = prof or _profile("comedy")
    min_price = prof["feat_price"]
    icon = prof["styles"][0][2]
    candidates = []
    seen = {}
    if prof.get("feat_skip_weekly"):
        for r in rows:
            k = (_feat_key(r["title"]), _room_key(r["venue"], prof))
            seen[k] = seen.get(k, 0) + 1
    for r in rows:
        if seen and not r["pick"] and seen.get((_feat_key(r["title"]), _room_key(r["venue"], prof)), 0) >= 3:
            continue   # the same title 3+ times at one room is a weekly night ("ICON SATURDAY'S"), not a big show
        if r["soldout"] or (prof["feat_skip_style"] and r["style"] == prof["feat_skip_style"]):
            continue
        if prof.get("feat_skip_re") and prof["feat_skip_re"].search(r["title"]):
            continue
        if _FEAT_ADDON_RE.search(r["title"]):
            continue
        if prof.get("kind") == "edm" and len(_PROMO_EMOJI_RE.findall(r["title"])) >= 2:
            continue
        pnum = r["price_num"] or 0
        pricey = bool(min_price) and pnum >= min_price
        vlow = (r["venue"] or "").lower()
        concert_rooms = prof.get("concert_rooms") or ()
        headline_rooms = prof.get("headline_rooms") or ()
        is_concert = bool(concert_rooms) and any(k in vlow for k in concert_rooms)
        is_headline = bool(headline_rooms) and any(k in vlow for k in headline_rooms)
        small_bar = prof.get("feat_small_room_price")
        if small_bar and r["major"] and not (is_concert or is_headline or r["pick"]) \
                and not (r.get("image") and pnum >= small_bar):
            continue   # a small club's regular night: stays in the listing, not the big-shows row
        if r["major"] or r["pick"] or pricey:
            room_pts = 5 if is_concert else (4 if is_headline else (3 if r["major"] else 0))
            if not r.get("image") and (prof.get("img_by_title") or _HAND_IMAGES):
                r = dict(r, image=_hand_image(r["title"]) or (prof.get("img_by_title") or {}).get(_feat_key(r["title"]), ""))
            score = room_pts + (prof.get("feat_pick_pts", 2) if r["pick"] else 0) + (1 if pricey else 0) \
                + (1 if prof.get("feat_prefer_image") and r.get("image") else 0)
            candidates.append((score, r))
    fill = prof.get("feat_fill") or 0
    if fill:   # a guide with few big rooms still gets a row: shows with a picture, one per venue, soonest first
        window = prof.get("feat_window")
        last = (datetime.now(EASTERN).date() + timedelta(days=window)).isoformat() if window else "9999"
        candidates = [c for c in candidates if c[1]["date"] < last]
        counts, taken = {}, {id(c[1]) for c in candidates}
        for r in rows:
            counts[_feat_key(r["title"])] = counts.get(_feat_key(r["title"]), 0) + 1
        candidates += [(-1, r) for r in rows if r.get("image") and id(r) not in taken and not r["soldout"]
                       and r["date"] < last and counts[_feat_key(r["title"])] < 4
                       and not _FEAT_ADDON_RE.search(r["title"]) and not _EDM_FEAT_NOISE_RE.search(r["title"])]
    # Ties go to a title hash, not the alphabet: with a capped row, "A ..." titles used to win every tie.
    # Ties go to a title hash, not the alphabet, so a capped row isn't filled from the A's.
    candidates.sort(key=lambda x: (-x[0], x[1]["date"], x[1]["hour"], zlib.crc32(x[1]["title"].encode())))
    soon_end, soon_max = "", prof.get("feat_soon_max", _FEAT_MAX)
    if prof.get("feat_soon_days"):
        soon_end = (datetime.now(EASTERN).date() + timedelta(days=prof["feat_soon_days"])).isoformat()
        candidates.sort(key=lambda x: x[1]["date"] > soon_end)   # stable: best first within each half
    later_max = prof.get("feat_later_per_room", _FEAT_PER_ROOM)
    grouped, order, per_venue, per_act, passed_over, later_venue = {}, [], {}, {}, set(), {}
    for _score, r in candidates:
        # One card per act and room: "LCD Soundsystem | Live @ Brooklyn Steel" and "LCD Soundsystem w/ ..." match.
        vlow = _room_key(r["venue"], prof)
        key = (_feat_key(r["title"]), vlow)
        if key not in grouped:
            twin = next((k for k in order if k[1] == vlow and grouped[k]["date"] == r["date"] and _same_show(k[0], key[0])), None)
            if twin:
                key = twin
        if key not in grouped:
            if key in passed_over:   # a run that missed the sooner half shouldn't return as a later date
                continue
            if r["date"] <= soon_end and len(order) >= soon_max:
                passed_over.add(key)
                continue
            later = bool(soon_end) and r["date"] > soon_end
            if later and later_venue.get(vlow, 0) >= later_max:
                continue
            if fill and (len(order) >= 24 or (_score < 0 and (len(order) >= fill or per_venue.get(vlow)))):
                continue
            if len(order) >= _FEAT_MAX or per_venue.get(vlow, 0) >= _FEAT_PER_ROOM \
                    or per_act.get(key[0], 0) >= _FEAT_PER_ACT:
                continue
            per_venue[vlow] = per_venue.get(vlow, 0) + 1
            if later:
                later_venue[vlow] = later_venue.get(vlow, 0) + 1
            per_act[key[0]] = per_act.get(key[0], 0) + 1
            grouped[key] = {
                "date": r["date"],
                "hour": r["hour"],
                "date_lbl": r["date_short"],
                "title": r["title"],
                "venue": r["venue"],
                "image": r.get("image") or "",
                "tag": "Editor's Pick" if r["pick"] else (prof["big_tag"] if r["major"] else (f"${int(r['price_num'])}+" if r["price_num"] else "")),
                "times": [],
            }
            order.append(key)
        elif not grouped[key]["image"] and r.get("image"):
            grouped[key]["image"] = r["image"]
        slot = (f"{r['date_short']} · {r['time_lbl']}", r["url"])
        if slot not in grouped[key]["times"] and len(grouped[key]["times"]) < 2:
            grouped[key]["times"].append(slot)
    # Display the selected highlights chronologically so dates flow left-to-right.
    order.sort(key=lambda k: (grouped[k]["date"], grouped[k]["hour"], grouped[k]["title"]))
    if prof.get("kind") == "markets" or prof.get("feat_prefer_image"):
        try:   # og:image from the ticket page for cards still without one (cached in market_images.json)
            import market_images as _mi
            _mi.fill_featured_images([grouped[k] for k in order],
                                     fetch=prof.get("kind") == "markets" or bool(prof.get("feat_fetch")))
        except Exception:
            pass
    cards = []
    for k in order:
        c = grouped[k]
        first_url = next((u for _, u in c["times"] if u), "")
        badge = f'<span class="ch-pick-pill">{escape(c["tag"])}</span>' if c["tag"] else ""
        media_inner = (
            f'<img src="{escape(c["image"])}" alt="{escape(c["title"])}" loading="lazy" '
            f'onerror="this.replaceWith(Object.assign(document.createElement(\'span\'),{{className:\'ch-feat-mic li li-{icon}\'}}))">'
            if c["image"] else line_icons.tag(icon, "ch-feat-mic")
        )
        media_box = (
            f'<a class="ch-feat-media" href="{escape(first_url)}" target="_blank" rel="noopener">'
            f'{media_inner}<div class="ch-feat-top"><span class="ch-date-pill">{escape(c["date_lbl"])}</span>{badge}</div></a>'
            if first_url else
            f'<div class="ch-feat-media">{media_inner}'
            f'<div class="ch-feat-top"><span class="ch-date-pill">{escape(c["date_lbl"])}</span>{badge}</div></div>'
        )
        title_html = (
            f'<a href="{escape(first_url)}" target="_blank" rel="noopener">{escape(c["title"])}</a>'
            if first_url else escape(c["title"])
        )
        t_links = "".join(
            f'<a class="ch-feat-time" href="{escape(u)}" target="_blank" rel="noopener">{escape(tl)} →</a>'
            if u else f'<span class="ch-feat-time">{escape(tl)}</span>'
            for tl, u in c["times"]
        )
        cards.append(
            '<article class="ch-feat">'
            f'{media_box}'
            f'<div class="ch-feat-body"><div class="ch-feat-title">{title_html}</div>'
            f'<div class="ch-feat-venue">{escape(c["venue"])}</div>'
            f'<div class="ch-feat-times">{t_links}</div></div>'
            '</article>'
        )
    return "".join(cards), len(order)


def _gcal_onsale_url(title, venue, onsale_dt, ticket_url):
    """Google Calendar reminder 15 minutes before tickets go on sale."""
    start = (onsale_dt - timedelta(minutes=15)).astimezone(timezone.utc)
    end = onsale_dt.astimezone(timezone.utc)
    fmt = "%Y%m%dT%H%M%SZ"
    text = quote(f"Tickets on sale: {title}")
    loc = quote(venue or "")
    details = quote(f"Public tickets go on sale at {onsale_dt.astimezone(EASTERN).strftime('%a, %b %-d at %-I:%M %p %Z')}.\n\n{ticket_url}")
    return f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={text}&dates={start.strftime(fmt)}/{end.strftime(fmt)}&location={loc}&details={details}"


def _build_onsale_strip(rows, prof, now_utc=None):
    """Compact horizontal strip of major shows going on sale within the next 60 days."""
    if prof.get("kind") not in ("comedy", "music", "edm"):
        return ""
    now_u = now_utc or datetime.now(timezone.utc)
    horizon = now_u + timedelta(days=60)
    picked = []
    for r in rows:
        raw = r.get("onsale") or ""
        if not raw:
            continue
        if not (r.get("major") or (r.get("presale_count") or 0) >= 2):
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            continue
        if not (now_u < dt <= horizon):
            continue
        picked.append((dt, -(r.get("presale_count") or 0), r))
    if not picked:
        return ""
    picked.sort(key=lambda x: (x[0], x[1], x[2]["title"]))
    seen, items = set(), []
    for dt, _neg_pre, r in picked:
        key = (_FEAT_KEY_RE.split(r["title"].lower(), 1)[0].strip()[:40], r["venue"].lower())
        if key in seen:
            continue
        seen.add(key)
        items.append((dt, r))
        if len(items) >= 24:
            break
    cards = []
    for dt, r in items:
        loc_dt = dt.astimezone(EASTERN)
        when_lbl = f"On sale {loc_dt.strftime('%a, %b %-d · %-I%p' if loc_dt.minute == 0 else '%a, %b %-d · %-I:%M%p').replace('AM', ' AM').replace('PM', ' PM')}"
        pre_badge = ""
        pre_raw = r.get("presale") or ""
        if pre_raw:
            try:
                pre_dt = datetime.fromisoformat(pre_raw.replace("Z", "+00:00"))
                if pre_dt <= now_u:
                    pre_badge = '<span class="ch-onsale-pre">Presale live</span>'
                elif pre_dt < dt:
                    p_loc = pre_dt.astimezone(EASTERN)
                    pre_badge = f'<span class="ch-onsale-pre">Presale {escape(p_loc.strftime("%a %-I%p").replace("AM", " AM").replace("PM", " PM"))}</span>'
            except Exception:
                pass
        url = r.get("url") or ""
        title_html = (f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(r["title"])}</a>'
                      if url else escape(r["title"]))
        remind_url = _gcal_onsale_url(r["title"], r["venue"], dt, url)
        tix_link = (f'<a class="ch-onsale-link" href="{escape(url)}" target="_blank" rel="noopener">Tickets →</a>'
                    if url else "")
        cards.append(
            '<article class="ch-onsale-card">'
            f'<div class="ch-onsale-badges"><span class="ch-onsale-when">{escape(when_lbl)}</span>{pre_badge}</div>'
            f'<div class="ch-onsale-title">{title_html}</div>'
            f'<div class="ch-onsale-meta">{escape(r["venue"])} · Show {escape(r["date_short"])}</div>'
            f'<div class="ch-onsale-actions">'
            f'<a class="ch-onsale-remind" href="{escape(remind_url)}" target="_blank" rel="noopener">+ Remind me</a>'
            f'{tix_link}</div>'
            '</article>'
        )
    return (
        '<div class="ch-onsale-wrap">'
        '<div class="ch-onsale-head">'
        f'<span class="ch-eyebrow">Going On Sale Soon ({len(cards)})</span>'
        '<span class="ch-onsale-sub">High-demand drops · set a reminder before tickets open</span>'
        '</div>'
        f'<div class="ch-onsale-strip">{"".join(cards)}</div>'
        '</div>'
    )


def render_body(events, city_of=None, is_free_fn=None, query="", title="", subtitle="", city_labels=None,
                files_out=None, kind="comedy", big_rooms=None, limit=CARD_LIMIT):
    """Return (hero_html, filters_html, body_html) for template.render_hub_page(). kind picks a PROFILES entry;
    big_rooms overrides its venue list for the carousel. With files_out (a dict), the show data goes there
    as DATA_FILE for the caller to write next to the page."""
    from template import CITY_LABELS, _event_city, _event_stable_id, _get_event_highlight, _is_event_free, _load_highlights
    city_of = city_of or (lambda e: _event_city(e.get("venue"), e.get("_source_venue"), e))
    is_free_fn = is_free_fn or _is_event_free
    city_labels = city_labels or CITY_LABELS
    sold_out_state = lambda e: bool(e.get("sold_out") or "sold out" in (e.get("name") or e.get("title") or "").lower())

    prof = _profile(kind)
    if big_rooms:
        prof["big_rooms"] = big_rooms
    styles = prof["styles"]
    style_keys = {k for k, _l, _e in styles}

    highlights = _load_highlights()
    today = datetime.now(EASTERN).date()
    rows = []
    venue_groups = {}
    borough_counts = {}
    school_counts = {}
    detect_school = school_label = COLLEGE_SCHOOLS = None
    if kind == "college":
        from college import COLLEGE_SCHOOLS, detect_school, school_label
    for e in events[:limit]:
        t = e.get("_time")
        if not t:
            continue
        d = t.date()
        venue = _clean_venue(e, prof["fallback_venue"])
        geo = resolve_event_geo(e) or {}
        borough = city_of(e) or "boston"
        b_label = city_labels.get(borough, borough.replace("_", " ").title())
        time_lbl, hour = _fmt_time(t)
        is_free = bool(is_free_fn(e))
        soldout = bool(sold_out_state(e))
        hl = _get_event_highlight(e, highlights)
        style = prof["style_of"](e)
        style = style if style in style_keys else styles[-1][0]
        desc = (hl.get("note") if hl and hl.get("note") else (e.get("description") or "")).strip()
        if e.get("_also") and desc.startswith(e["_also"]):   # the other dates get their own line
            desc = desc[len(e["_also"]):].strip()
        desc = re.sub(r"\s+", " ", desc)[:220]
        price = (e.get("price") or "").strip()
        lat, lng = geo.get("lat"), geo.get("lng")
        raw_area = (geo.get("neighborhood") or b_label).strip()
        clean_area = "" if raw_area.lower().startswith("citywide") else raw_area
        img_url = e.get("image") if isinstance(e.get("image"), str) and e.get("image").startswith("http") else ""
        school_key = detect_school(e) if detect_school else None
        school_lbl = school_label(school_key) if school_key else ""
        if school_key:
            school_counts[school_key] = school_counts.get(school_key, 0) + 1
        rows.append({
            "title": (e.get("title") or e.get("name") or "").strip(),
            "url": (e.get("url") or "").strip(),
            "venue": venue,
            "vpage": f"../venues/{e['_venue_slug']}/" if e.get("_venue_slug") else "",
            "page": e.get("_page_slug") or "", "share_page": bool(e.get("_share_page")),
            "area": clean_area,
            "image": img_url,
            "borough": borough,
            "date": d.isoformat(),
            "date_hdr": d.strftime("%A, %B %-d"),
            "date_short": d.strftime("%a, %b %-d"),
            "time_lbl": time_lbl,
            "hour": hour,
            "price": price,
            "price_num": _price_num(price),
            "free": is_free,
            "soldout": soldout,
            "cta": _cta_label(price, is_free, soldout),
            "style": style,
            "school": school_key or "",
            "school_lbl": school_lbl,
            "pick": bool(hl and not hl.get("auto")),
            "major": _is_major_theater(venue, prof["big_rooms"]),
            "desc": desc,
            "also": e.get("_also") or "",
            "id": _event_stable_id(e)[3:],   # the calendar's own id for it, so a star saved here shows there too
            # as in the calendar's data-epoch
            "epoch": 0 if e.get("_time_unknown") or time_lbl == "TBA" else int(t.timestamp()),
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
            "onsale": e.get("onsale") or "",
            "presale": e.get("presale") or "",
            "presale_count": e.get("presale_count") or 0,
        })
        venue_groups.setdefault(b_label, {})[venue] = venue_groups.get(b_label, {}).get(venue, 0) + 1
        borough_counts[borough] = borough_counts.get(borough, 0) + 1

    if len(events) <= limit:   # shows without a time go after the day's timed ones
        rows.sort(key=lambda r: (r["date"], r["time_lbl"] == "TBA"))
    unique_venues = sum(len(v) for v in venue_groups.values())
    prof["feat_fetch"] = FETCH_FEATURED_IMAGES
    img_by_title = {}
    for e in events:
        img = e.get("image")
        if isinstance(img, str) and img.startswith("http"):
            k = _feat_key(e.get("title") or e.get("name"))
            if len(k) >= 5:   # not "y2k" or "costa" alone: too likely to be a different show
                img_by_title.setdefault(k, img)
    if prof.get("feat_prefer_image"):
        prof["img_by_title"] = img_by_title
    feat_rows = rows
    if prof.get("feat_days") and len(events) > limit:
        # The listing stops at `limit` nights; the featured row keeps looking for big shows further out.
        last = today + timedelta(days=prof["feat_days"])
        feat_rows = rows + [fr for fr in (_feat_row(e, prof, lambda x: _get_event_highlight(x, highlights), style_keys)
                                                       for e in events[limit:])
                            if fr and fr["date"] <= last.isoformat()]
    feat_html, feat_count = _build_featured_cards(feat_rows, prof)
    # Propagate cached og:images (including ones just fetched for featured cards), hand-entered
    # images, and same-act images into the listing cards without extra network requests.
    try:
        import market_images as _mi
        _cached_img = _mi.cached_image
    except Exception:
        _cached_img = lambda _u: ""
    for r in rows:
        if not r["image"]:
            r["image"] = _cached_img(r["url"]) or _hand_image(r["title"]) or img_by_title.get(_feat_key(r["title"]), "")
    style_counts = {}
    for r in rows:
        style_counts[r["style"]] = style_counts.get(r["style"], 0) + 1

    carousel_block = ""
    if feat_count < prof.get("feat_min", 1):   # one or two cards look like a mistake; they're in the list anyway
        feat_html, feat_count = "", 0
    if feat_html:
        carousel_block = (
            '<div class="ch-feat-box" data-foldbox="featured"><div class="ch-carousel-head fold-head">'
            f'<span class="ch-eyebrow">{prof["eyebrow"]}</span>'
            '<div class="ch-arrows">'
            '<button type="button" class="ch-arrow fold-extra" id="ch-prev" aria-label="Scroll left">‹</button>'
            '<button type="button" class="ch-arrow fold-extra" id="ch-next" aria-label="Scroll right">›</button>'
            f'{hub_theme.fold_button("featured events")}</div></div>'
            f'<div class="ch-carousel" id="ch-carousel">{feat_html}</div></div>'
        )

    feat_stat = f'<span><strong>{feat_count}</strong> {prof["feat_label"]}</span>' if feat_count else ""
    onsale_rows = list(rows)
    for e in events[limit:]:
        if not e.get("onsale"):
            continue
        t = e.get("_time")
        d = t.astimezone(EASTERN).date() if isinstance(t, datetime) else None
        if not d:
            continue
        v = _clean_venue(e, prof["fallback_venue"])
        onsale_rows.append({
            "title": (e.get("title") or e.get("name") or "").strip(),
            "url": (e.get("url") or "").strip(),
            "venue": v,
            "date_short": d.strftime("%a, %b %-d"),
            "major": _is_major_theater(v, prof["big_rooms"]),
            "onsale": e.get("onsale") or "",
            "presale": e.get("presale") or "",
            "presale_count": e.get("presale_count") or 0,
        })
    onsale_block = _build_onsale_strip(onsale_rows, prof)
    hero = (
        '<section class="ch-hero"><div class="ch-hero-inner">'
        '<div class="ch-hero-top">'
        f'<h1>{prof["h1"]}</h1>'
        + (f'<p class="ch-sub">{escape(prof["sub"])}</p>' if prof.get("sub") else "") +
        f'<div class="ch-stats"><span><strong>{len(rows):,}</strong> {prof["unit"]}</span><span><strong>{unique_venues}</strong> venues</span>'
        f'{feat_stat}</div>'
        f'{follow_pages.genre_button(kind)}'
        '</div>'
        f'{carousel_block}'
        f'{onsale_block}'
        '</div></section>'
    )

    optgroups = []
    for b_label in sorted(venue_groups):
        opts = "".join(
            f'<option value="{escape(v)}">{escape(v)} ({cnt})</option>'
            for v, cnt in sorted(venue_groups[b_label].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        optgroups.append(f'<optgroup label="{escape(b_label)}">{opts}</optgroup>')

    boro_chks = "".join(
        f'<label class="ch-chk"><input type="checkbox" class="ch-boro-chk" value="{b}" checked>'
        f'<span>{escape(BOROUGH_DISPLAY.get(b, b.title()))} ({borough_counts[b]})</span></label>'
        for b in BOROUGH_ORDER if b in borough_counts
    )

    style_chks = "".join(
        f'<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="{k}" checked>'
        f'<span>{escape(lbl)}{f" ({style_counts[k]:,})" if kind != "comedy" else ""}</span></label>'
        for k, lbl, _e in styles if style_counts.get(k)
    )
    school_group = ""
    if school_counts and COLLEGE_SCHOOLS:
        school_opts = "".join(
            f'<option value="{k}">{escape(COLLEGE_SCHOOLS[k][1])} ({school_counts[k]})</option>'
            for k in COLLEGE_SCHOOLS if school_counts.get(k)
        )
        school_group = (
            '<div class="ch-fg"><p class="ch-fg-title">School</p>'
            f'<select id="ch-school" class="ch-select"><option value="all">All Schools ({len(school_counts)})</option>{school_opts}</select></div>'
        )
    time_rule, days = prof.get("time"), sorted({r["date"] for r in rows})
    day_name = lambda iso: date.fromisoformat(iso).strftime("%A")  # noqa: E731
    if time_rule == "weekend":
        date_opts = [("all", "All weekend")] + [(d, day_name(d)) for d in days]
    elif time_rule == "today":
        date_opts = [("all", "Today")]
    else:
        date_opts = [("all", "All Upcoming Dates"), ("today", "Today"), ("tomorrow", "Tomorrow"),
                     ("weekend", "This Weekend"), ("week", "Next 7 Days")]
    if time_rule == "today":
        quick = [("time", "all", "All day"), ("time", "matinee", "Before 5 PM"), ("time", "early", "5 to 8 PM"), ("time", "late", "8 PM and later")]
    else:
        quick = [("when", v, {"all": "All dates" if not time_rule else lbl, "week": "Next 7 days", "weekend": "This weekend"}.get(v, lbl))
                 for v, lbl in date_opts if not (v == "week" and prof.get("one_area"))]
    quick_html = "".join(f'<button type="button" class="ch-qk" data-{k}="{v}" aria-pressed="{str(v == "all").lower()}">{escape(lbl)}</button>'
                         for k, v, lbl in quick)
    if not prof.get("one_price") and not prof.get("hide_free_chk"):
        quick_html += '<button type="button" class="ch-qk" data-free aria-pressed="false">Free</button>'
    sidebar = (
        f'<aside class="ch-sidebar" id="ch-sidebar" aria-label="Filter {prof["noun"]}">'
        '<div class="ch-fg ch-fg-search" id="ch-search-home"><p class="ch-fg-title">Search</p>'
        f'<input type="search" id="ch-search" class="ch-input" placeholder="{prof["search_ph"]}" autocomplete="off"></div>'
        '<div class="ch-fg"><p class="ch-fg-title">When</p>'
        f'<select id="ch-date" class="ch-select" aria-label="Date"{" hidden" if len(date_opts) == 1 else ""}>'
        + "".join(f'<option value="{v}">{escape(lbl)}</option>' for v, lbl in date_opts) + '</select>'
        '<select id="ch-time" class="ch-select" aria-label="Start time">'
        '<option value="all">Any Start Time</option>'
        '<option value="matinee">Matinee (before 5 PM)</option>'
        '<option value="early">Early (5–8 PM)</option>'
        '<option value="late">Late (8 PM+)</option>'
        '</select></div>'
        '<div class="ch-fg" id="ch-dist-home" hidden><p class="ch-fg-title">Distance</p></div>'   # phones, once Near me or a pin is on
        f'{school_group}'
        f'<div class="ch-fg"{" hidden" if prof.get("one_area") else ""}><p class="ch-fg-title">City</p>{boro_chks}</div>'
        f'<div class="ch-fg"><p class="ch-fg-title">{prof["venue_title"]}</p>'
        f'<select id="ch-venue" class="ch-select" aria-label="Venue"><option value="all">All Venues ({unique_venues})</option>{"".join(optgroups)}</select></div>'
        f'<div class="ch-fg"><p class="ch-fg-title">{prof["style_title"]}</p>{style_chks}</div>'
        '<div class="ch-fg"><p class="ch-fg-title">Options</p>'
        f'<label class="ch-chk"{" hidden" if prof.get("one_price") or prof.get("hide_free_chk") else ""}><input type="checkbox" id="ch-free"><span>{prof["free_lbl"]}</span></label>'
        f'<label class="ch-chk"><input type="checkbox" id="ch-avail" checked><span>{prof["soldout_lbl"]}</span></label>'
        '</div>'
        '<button type="button" class="ch-reset" id="ch-reset">↺ Reset filters</button>'
        f'<div class="ch-fg ch-fg-map" id="ch-map-home"><p class="ch-fg-title">{prof["map_title"]}</p>'
        f'<div class="ch-map-box" id="ch-map-box"><div class="ch-map-wrap"><div id="ch-map" aria-label="{prof["map_title"]}"></div>'
        '<div class="ch-spot" id="ch-spot" role="region" aria-label="At this spot" hidden></div></div>'
        '<p class="ch-map-note" id="ch-map-note"></p></div></div>'
        '</aside>'
    )

    payload = compact_payload(rows, today, styles)
    if prof.get("one_area"):
        payload["one"] = 1   # one city: no city headings
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    step, cap = (GUIDE_STEP, GUIDE_FIRST_MAX) if prof.get("guide") else (INITIAL_PAGE_SIZE, FIRST_PAGE_MAX)
    first_html, first_count, total_default = initial_list_html(payload, step=step, cap=cap)
    noun = prof["noun"]
    panel_js = event_panel.script()
    if files_out is not None:
        files_out[DATA_FILE] = data_json
        files_out[PANEL_FILE] = panel_js
        version = hashlib.sha1(data_json.encode("utf-8")).hexdigest()[:10]
        data_attr, data_tag = f' data-src="{DATA_FILE}?v={version}"', ''
        data_tag = f'<script src="{PANEL_FILE}?v={hashlib.sha1(panel_js.encode("utf-8")).hexdigest()[:10]}" defer></script>'
    else:  # no file to write next to the page (tests, previews): keep the data inline
        data_attr = ""
        inline = data_json.replace("</", "<\\/")
        data_tag = f'<script id="ch-data" type="application/json">{inline}</script><script>{panel_js}</script>'
    ended_attr = f' data-ended="{ENDED_AFTER_HOURS}"' if kind in ENDED_KINDS else ""
    count_text = (f"Showing {first_count} of {total_default:,} upcoming {noun}" if total_default
                  else f"0 matching {noun}")
    radius_opts = "".join(f'<option value="{v}">{lbl}</option>' for v, lbl in NEAR_RADII)

    # Phones: a bar of its own. The script moves the search box and the quick dates into it, and the sidebar into the sheet.
    bar = (
        '<div class="ch-bar" id="ch-bar"><div class="ch-bar-top"><div class="ch-views" role="group" aria-label="View">'
        '<button type="button" data-chview="list" aria-pressed="true">List</button>'
        '<button type="button" data-chview="map" aria-pressed="false">Map</button></div></div>'
        '<div class="ch-bar-dates"><button type="button" class="ch-open-sheet" id="ch-open-sheet" aria-haspopup="dialog">Filters</button></div>'
        '<div class="ch-active" id="ch-active" role="group" aria-label="Filters in use" hidden></div></div>'
    )
    sheet = (
        '<dialog class="ch-sheet" id="ch-sheet" aria-labelledby="ch-sheet-h"><div class="ch-sheet-in">'
        f'<div class="ch-sheet-top"><h2 id="ch-sheet-h">{prof["mob"]}</h2><button type="button" class="ch-x" data-chshut aria-label="Close">✕</button></div>'
        '<div class="ch-sheet-body" id="ch-sheet-body"></div>'
        '<div class="ch-sheet-foot"><button type="button" id="ch-clear">Clear</button>'
        '<button type="button" class="ch-show" id="ch-show" data-chshut>Show</button></div></div></dialog>'
    )

    # The bar is in ch-page with the list, so on phones it stays at the top for as long as the list lasts
    body = (
        f'<div class="ch-page">{bar}<div class="ch-layout" id="ch-layout" data-view="list">'
        f'{sidebar}'
        '<div class="ch-feed-col">'
        f'<div class="ch-quick" role="group" aria-label="Quick filters">{quick_html}</div>'
        f'<div class="ch-feed-head"><span class="ch-feed-count" id="ch-count" role="status">{count_text}</span>'
        '<div class="ch-near-wrap" role="group" aria-label="Sort each day by">'
        '<button type="button" class="ch-near ch-by-time" id="ch-by-time" aria-pressed="true">Time</button>'
        '<button type="button" class="ch-near" id="ch-near" aria-pressed="false">Near me</button>'
        '<button type="button" class="ch-near" id="ch-drop" aria-pressed="false">Drop a pin</button>'
        f'<select id="ch-radius" class="ch-select ch-radius" aria-label="Distance" hidden>{radius_opts}</select>'
        '</div></div>'
        '<p class="ch-near-note" id="ch-near-note" role="status"></p>'
        f'<div id="ch-list" data-today="{today.isoformat()}" data-noun="{noun}" data-place="{prof["place"]}" data-page="{step}" data-first-max="{cap}"{data_attr}{ended_attr}>{first_html}</div>'
        f'<div class="ch-more-wrap" id="ch-more-wrap"{"" if total_default > first_count else " hidden"}>'
        f'<button type="button" class="ch-more-btn" id="ch-more">{prof["more"]}</button>'
        '</div>'
        f'<p class="ch-disclaimer">{prof["disclaimer"]}</p>'
        '</div>'
        '<div class="ch-map-col" id="ch-map-col"></div>'
        f'</div>{sheet}</div>'
        f'{data_tag}'
    )
    return hero, "", body


def _trim(text, limit=DESC_MAX):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-–— ")
    return (cut or text[:limit]) + "…"


def compact_payload(rows, today, styles=_COMEDY_STYLES):
    """The page's data, small: each venue once (name, area, venue page, pin) and short keys per show.
    Only what the cards, filters and map use; flags are present only when true."""
    venues, vidx = [], {}
    shows, pages = [], {}   # pages: each event page's slug once
    style_idx = {k: i for i, (k, _l, _e) in enumerate(styles)}
    for r in rows:
        name = r["venue"]
        if name not in vidx:
            vidx[name] = len(venues)
            venues.append({"n": name, "a": r["area"], "p": r["vpage"], "la": r["lat"], "lo": r["lng"]})
        v = venues[vidx[name]]
        if v["la"] is None and r["lat"] is not None:
            v["la"], v["lo"] = r["lat"], r["lng"]
        s = {"t": r["title"], "u": r["url"], "v": vidx[name], "d": r["date"], "tm": r["time_lbl"], "h": r["hour"],
             "b": BOROUGH_ORDER.index(r["borough"]) if r["borough"] in BOROUGH_ORDER else len(BOROUGH_ORDER) - 1,
             "s": style_idx.get(r["style"], len(styles) - 1), "c": r["cta"]}
        if r["area"] != v["a"]:
            s["a"] = r["area"]
        if r["image"]:
            s["i"] = r["image"]
        desc = _trim(r["desc"])
        if desc:
            s["x"] = desc
        if r.get("school"):
            s["sc"] = r["school"]
        if r.get("school_lbl"):
            s["sl"] = r["school_lbl"]
        if r.get("id"):
            s["id"] = r["id"]
        if r.get("page"):
            s["g"] = pages.setdefault(r["page"], len(pages))
            if r.get("share_page"):
                s["sp"] = 1   # Share sends our page: the link isn't about this one event
        if r.get("epoch"):
            s["e"] = r["epoch"]
        if r.get("also"):
            s["al"] = r["also"]
        for key, flag in (("f", "free"), ("so", "soldout"), ("pk", "pick")):
            if r[flag]:
                s[key] = 1
        shows.append(s)
    for v in venues:
        if v["la"] is None:
            del v["la"], v["lo"]
        if not v["p"]:
            del v["p"]
    return {"today": today.isoformat(), "boroOrder": list(BOROUGH_ORDER), "boroDisplay": BOROUGH_DISPLAY,
            "styles": [[k, lbl, emo] for k, lbl, emo in styles], "venues": venues, "shows": shows, "pages": list(pages)}


def _h(s):
    return escape(str(s or ""), quote=True)


def star_html(title, epoch, venue, url, day, key):
    """The My Schedule star (hub_theme's page script does the saving). epoch 0: a date without a time."""
    data = json.dumps([title, epoch or 0, venue or "", url or "", day, key], ensure_ascii=False, separators=(",", ":"))
    return (f'<button type="button" class="ev-star" data-star="{_h(data)}" aria-pressed="false" '
            f'aria-label="Save to My Schedule" title="Save to My Schedule">☆</button>')


def card_html(s, v, styles=_COMEDY_STYLES, n=0):
    """One show card (n: its place in the payload's shows). Mirrors cardHtml() in COMEDY_JS: the first page is built here, the rest in the browser."""
    _k, style_label, ph = styles[s.get("s", 0)]
    url, title = s.get("u") or "", s.get("t") or ""
    tags = ""
    if s.get("pk"):
        tags += '<span class="ch-tag pick">Editor\'s Pick</span>'
    if s.get("sl"):
        tags += f'<span class="ch-tag school">{_h(s["sl"])}</span>'
    if s.get("f"):
        tags += '<span class="ch-tag free">Free</span>'
    tags += f'<span class="ch-tag">{_h(style_label)}</span>'
    cta = ('<span class="ch-cta soldout">Sold Out</span>' if s.get("so")
           else f'<a class="ch-cta" href="{_h(url or "#")}" target="_blank" rel="noopener">{_h(s.get("c"))}</a>')
    title_html = f'<a href="{_h(url)}" target="_blank" rel="noopener">{_h(title)}</a>' if url else _h(title)
    ph_err = ' onerror="this.parentNode.classList.add(\'ch-thumb-ph\');this.remove()"'
    img = s.get("i")
    if img:
        inner = f'<img src="{_h(img)}" alt="" loading="lazy"{ph_err}>'
        thumb = (f'<a class="ch-thumb" data-ph="{ph}" href="{_h(url)}" target="_blank" rel="noopener">{inner}</a>' if url
                 else f'<span class="ch-thumb" data-ph="{ph}">{inner}</span>')
    else:
        thumb = (f'<a class="ch-thumb ch-thumb-ph" data-ph="{ph}" href="{_h(url)}" target="_blank" rel="noopener" '
                 'aria-hidden="true" tabindex="-1"></a>' if url
                 else f'<span class="ch-thumb ch-thumb-ph" data-ph="{ph}" aria-hidden="true"></span>')
    area = s.get("a", v.get("a") or "")
    meta = (f'<span class="ch-card-time">{_h(s.get("tm"))}</span> · '
            f'<button type="button" class="ch-venue-btn" data-filter-venue="{_h(v["n"])}">{_h(v["n"])}</button>'
            + (f" · {_h(area)}" if area else "")
            + (f' · <a class="ch-venue-page" href="{_h(v["p"])}">Venue info</a>' if v.get("p") else ""))
    desc = f'<p class="ch-desc">{_h(s["x"])}</p>' if s.get("x") else ""
    if s.get("al"):
        desc = f'<p class="ch-also">{_h(s["al"])}</p>' + desc
    return (f'<article class="ch-card" data-i="{n}"><div class="ch-card-top">'
            '<div class="ch-card-lead">' + thumb
            + f'<div class="ch-card-main"><h3 class="ch-card-title">{title_html}</h3><p class="ch-card-meta">{meta}</p>'
            + '</div></div><div class="ch-card-actions">' + cta + star_html(title, s.get("e"), v["n"], url, s["d"], "ev_" + s.get("id", ""))
            + f'<button type="button" class="ch-share" title="Share show" aria-label="Share show" data-url="{_h(url)}" '
            + f'data-title="{_h(title)}">Share</button></div></div><div class="ch-tags">{tags}</div>{desc}</article>')


def first_page_size(shows, step=INITIAL_PAGE_SIZE, cap=FIRST_PAGE_MAX):
    """How many date-sorted shows the first page holds: all of the first day, at least `step`, at most `cap`.
    Mirrors firstPage() in COMEDY_JS. A fixed count cut the day off at early evening, before the late shows."""
    if not shows:
        return 0
    first_day = sum(1 for s in shows if s["d"] == shows[0]["d"])
    return min(max(step, first_day), cap)


def initial_list_html(payload, limit=None, step=INITIAL_PAGE_SIZE, cap=FIRST_PAGE_MAX):
    """(html, shown, total) for the default view (upcoming, not sold out), grouped like render() in COMEDY_JS."""
    today = payload["today"]
    default = [s for s in payload["shows"] if s["d"] >= today and not s.get("so")]
    page = default[:first_page_size(default, step, cap) if limit is None else limit]
    if not page:
        return ('<div class="ch-empty">Nothing matches these filters. Try resetting filters or widening the date.</div>',
                0, 0)
    order = payload["boroOrder"]
    place = {id(s): i for i, s in enumerate(payload["shows"])}
    out, by_date = [], {}
    for s in page:
        by_date.setdefault(s["d"], {}).setdefault(s["b"], []).append(s)
    for d, boros in by_date.items():
        out.append(f'<h2 class="ch-day-hdr">{_h(date.fromisoformat(d).strftime("%A, %B %-d"))}</h2>')
        for b in range(len(order)):
            items = boros.get(b)
            if not items:
                continue
            if not payload.get("one"):
                out.append(f'<h3 class="ch-boro-hdr">{_h(payload["boroDisplay"].get(order[b], order[b]))}</h3>')
            out.append('<div class="ch-cards">' + "".join(card_html(s, payload["venues"][s["v"]], payload["styles"], place[id(s)])
                                                          for s in items) + "</div>")
    return "".join(out), len(page), len(default)


# Plain string (not an f-string): braces are JavaScript's own. __PAGE__ is filled in below.
COMEDY_JS = near_words.add_to("""<script>
(function () {
  var listEl = document.getElementById('ch-list');
  if (!listEl) return;
  var PAGE = +listEl.getAttribute('data-page') || __PAGE__, FIRST_MAX = +listEl.getAttribute('data-first-max') || __FIRST_MAX__;
  var ENDED_AFTER = parseInt(listEl.getAttribute('data-ended') || '0', 10);  // 0: started shows stay listed
  var shownLimit = 0;            // 0 = the first page: all of the first day shown (firstPage)
  var ONE = 0;                   // one city on the page: no city headings
  var SHOWS = null, PAGES = [], VENUES = [], BORO_ORDER = [], BORO_DISPLAY = {};
  var STYLES = [];               // [key, label, icon] per style index
  var NOUN = listEl.getAttribute('data-noun') || 'shows';
  var PLACE = listEl.getAttribute('data-place') || 'venue';
  var pending = false;          // a filter changed before the data arrived
  var near = null;              // { lat, lng, label } while "Near me" / "near here" is on; never stored or sent
  var distByVenue = null;

  var buildToday = listEl.getAttribute('data-today');
  var today;
  try { today = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date()); }
  catch (e) { today = buildToday; }
  function addDays(iso, n) {
    var d = new Date(iso + 'T12:00:00Z');
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }
  // Today's shows that started ENDED_AFTER+ hours ago are over: they drop off instead of filling the top.
  var nowHour = -1;
  try {
    nowHour = parseInt(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: 'numeric', hourCycle: 'h23' })
      .format(new Date()), 10) % 24;
  } catch (e) {}
  function ended(s) { return ENDED_AFTER > 0 && s.d === today && s.tm !== 'TBA' && s.h <= nowHour - ENDED_AFTER; }
  function firstPage(list) {
    if (!list.length) return 0;
    var n = 0, d0 = list[0].d;
    for (var i = 0; i < list.length && list[i].d === d0; i++) n++;
    return Math.min(Math.max(PAGE, n), FIRST_MAX);
  }
  var tomorrow = addDays(today, 1);
  var next7 = addDays(today, 7);
  var wd = new Date(today + 'T12:00:00Z').getUTCDay();
  var fri = addDays(today, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd));
  var sun = addDays(fri, 2);
  var hdrCache = {};
  function dayHdr(iso) {
    if (!hdrCache[iso]) hdrCache[iso] = new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US',
      { weekday: 'long', month: 'long', day: 'numeric', timeZone: 'UTC' });
    return hdrCache[iso];
  }

  var searchIn = document.getElementById('ch-search');
  var dateSel = document.getElementById('ch-date');
  var timeSel = document.getElementById('ch-time');
  var schoolSel = document.getElementById('ch-school');
  var venueSel = document.getElementById('ch-venue');
  var freeChk = document.getElementById('ch-free');
  var availChk = document.getElementById('ch-avail');
  var boroChks = [].slice.call(document.querySelectorAll('.ch-boro-chk'));
  var styleChks = [].slice.call(document.querySelectorAll('.ch-style-chk'));
  var countEl = document.getElementById('ch-count');
  var moreWrap = document.getElementById('ch-more-wrap');
  var nearBtn = document.getElementById('ch-near');
  var radiusSel = document.getElementById('ch-radius');
  var nearNote = document.getElementById('ch-near-note');

  var dropBtn = document.getElementById('ch-drop'), timeBtn = document.getElementById('ch-by-time');
  var bar = document.getElementById('ch-bar'), sheet = document.getElementById('ch-sheet'), layout = document.getElementById('ch-layout');
  var spotEl = document.getElementById('ch-spot'), mapNote = document.getElementById('ch-map-note');
  var mq = window.matchMedia('(max-width:900px)');
  function phone() { return mq.matches; }
  function byId(id) { return document.getElementById(id); }

  // Phones: search and dates in the bar, the sidebar in a sheet, the map a view of its own. Computers: everything where the HTML has it.
  function place() {
    var on = phone(), mapView = layout.getAttribute('data-view') === 'map', feed = document.querySelector('.ch-feed-col'), q = document.querySelector('.ch-quick');
    function put(el, home, first) { if (el.parentNode !== home) { if (first) home.insertBefore(el, home.firstChild); else home.appendChild(el); } }
    put(searchIn, on ? document.querySelector('.ch-bar-top') : byId('ch-search-home'), on);
    put(q, on ? document.querySelector('.ch-bar-dates') : feed, true);
    put(byId('ch-sidebar'), on ? byId('ch-sheet-body') : layout, true);
    put(byId('ch-map-box'), on ? byId('ch-map-col') : byId('ch-map-home'));
    put(document.querySelector('.ch-near-wrap'), on && mapView ? document.querySelector('.ch-map-wrap') : document.querySelector('.ch-feed-head'));
    put(radiusSel, on ? byId('ch-dist-home') : document.querySelector('.ch-near-wrap'));
    if (on && mapView) put(nearNote, bar); else if (nearNote.parentNode !== feed) feed.insertBefore(nearNote, listEl);
    if (!on && sheet.open) sheet.close();
  }
  function measure() {   // how much of the bar stays on screen: all of it over the map, else all but the search row
    document.body.style.setProperty('--ch-top', bar.offsetHeight + (parseFloat(getComputedStyle(bar).top) || 0) + 'px');
  }
  function toList() {   // after a change made far down the list, back to where it starts
    if (!phone()) return;
    measure();
    var gap = layout.getBoundingClientRect().top - (parseFloat(document.body.style.getPropertyValue('--ch-top')) || 0);
    if (gap < 0 || layout.getAttribute('data-view') === 'map') window.scrollBy({ top: gap, behavior: 'instant' });
  }
  function setView(v) {
    layout.setAttribute('data-view', v);
    if (picking && v !== 'map' && phone()) stopPicking();
    [].forEach.call(bar.querySelectorAll('[data-chview]'), function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-chview') === v)); });
    place(); nearLabels(); measure();
    if (map) map.invalidateSize();
    if (SHOWS && lastFiltered) updateMap(lastFiltered);
    toList();
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  // Featured carousel scroll arrows (advance by one full visible page of cards)
  var car = document.getElementById('ch-carousel');
  var prev = document.getElementById('ch-prev'), next = document.getElementById('ch-next');
  if (car && prev && next) {
    function pageStep() {
      var cards = car.querySelectorAll('.ch-feat');
      if (cards.length < 2) return car.clientWidth || 520;
      var step = cards[1].offsetLeft - cards[0].offsetLeft;
      if (step <= 0) return car.clientWidth || 520;
      var perPage = Math.max(1, Math.floor((car.clientWidth + 16) / step));
      return perPage * step;
    }
    prev.addEventListener('click', function () { car.scrollBy({ left: -pageStep(), behavior: 'smooth' }); });
    next.addEventListener('click', function () { car.scrollBy({ left: pageStep(), behavior: 'smooth' }); });
  }

  // Leaflet club map
  var map = null, layer = null, nearLayer = null, fitNear = false, spots = [], lastFiltered = null, lastDay = '';
  function initMap() {
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('ch-map');
    if (!el || !el.offsetWidth) return;   // phones: not until the map view opens
    map = L.map(el, { scrollWheelZoom: false }).setView([42.3601, -71.0589], 12);
    // OpenStreetMap tiles, like the main calendar's map (CARTO basemaps now need an API key).
    var tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
      maxZoom: 19
    });
    tiles.on('tileerror', function (err) {
      if (err.tile && err.tile.src && err.tile.src.indexOf('tile.openstreetmap.org') !== -1) {
        err.tile.src = err.tile.src.replace('tile.openstreetmap.org', 'tile.openstreetmap.de');
      }
    });
    tiles.addTo(map);
    layer = L.layerGroup().addTo(map);
    nearLayer = L.layerGroup().addTo(map);
    map.on('zoomend', drawPins);
    map.on('click', function (ev) {
      spotEl.hidden = true;
      if (picking) setNear({ lat: ev.latlng.lat, lng: ev.latlng.lng, pin: true, label: 'your pin' });
    });
  }

  // The days the list has reached, one pin per venue; pins that would overlap are one, with their shows added up.
  function updateMap(filtered) {
    lastFiltered = filtered;
    if (!map) initMap();
    if (!layer || !map.getContainer().offsetWidth) return;
    var by = {}, days = [], more = false;
    filtered.forEach(function (s) {
      if (lastDay && s.d > lastDay) { more = true; return; }
      if (days.indexOf(s.d) < 0) days.push(s.d);
      if (VENUES[s.v] && VENUES[s.v].la != null) (by[s.v] = by[s.v] || []).push(s);
    });
    days.sort();
    spots = Object.keys(by).map(function (k) { return { k: k, v: VENUES[k], list: by[k] }; }).sort(function (a, b) { return b.list.length - a.list.length; });
    nearLayer.clearLayers();
    if (near) {
      var r = parseFloat(radiusSel.value);   // NaN: any distance
      var circle = L.circle([near.lat, near.lng], { radius: (r || 1) * 1609.34, color: '#2563eb', weight: 1, fillOpacity: 0.06 });
      if (r) circle.addTo(nearLayer);
      L.marker([near.lat, near.lng], { icon: L.divIcon({ className: 'ch-you', iconSize: [14, 14] }), interactive: false, zIndexOffset: 1000 }).addTo(nearLayer);
      if (fitNear) { map.fitBounds(L.latLng(near.lat, near.lng).toBounds((r || 1) * 3218.7), { padding: [10, 10] }); fitNear = false; }
    }
    drawPins();
    function day(iso) { return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' }); }
    mapNote.innerHTML = days.length ? esc(day(days[0]) + (days.length > 1 ? ' to ' + day(days[days.length - 1]) : '') + ': ' + spots.length + (spots.length === 1 ? ' venue' : ' venues') + ' on the map.') +
      (more ? ' <button type="button" data-chmore>Add more days</button>' : '') : '';
  }
  function drawPins() {
    var groups = [], z = map.getZoom();
    layer.clearLayers(); spotEl.hidden = true;
    spots.forEach(function (sp) {   // busiest first, so the big rooms gather the small ones around them
      var pt = map.project([sp.v.la, sp.v.lo], z), g = groups.filter(function (x) { return x.pt.distanceTo(pt) < 32; })[0];
      if (g) { g.spots.push(sp); g.n += sp.list.length; } else groups.push({ pt: pt, spots: [sp], n: sp.list.length });
    });
    groups.forEach(function (g) {
      var one = g.spots.length === 1, v = g.spots[0].v, size = one ? (g.n > 9 ? 28 : 24) : g.n > 99 ? 40 : 34;
      var m = L.marker([v.la, v.lo], { title: one ? v.n : g.spots.length + ' venues', icon: L.divIcon({ className: 'ch-pin' + (one ? '' : ' ch-many'), html: String(g.n), iconSize: [size, size] }) }).addTo(layer);
      m.on('click', function () {
        if (picking) return;
        if (!one) {
          var box = L.latLngBounds(g.spots.map(function (x) { return [x.v.la, x.v.lo]; })), to = Math.min(17, map.getBoundsZoom(box, false, L.point(30, 30)));
          if (to > z) return map.setView(box.getCenter(), to);   // else they share a building: list them
        }
        if (phone()) {
          spotEl.innerHTML = '<button type="button" class="ch-x" data-unspot aria-label="Close">✕</button>' + g.spots.map(spotHtml).join('');
          spotEl.hidden = false; spotEl.scrollTop = 0;
        } else L.popup({ maxHeight: 150 }).setLatLng([v.la, v.lo]).setContent(g.spots.map(popHtml).join('<hr>')).openOn(map);
      });
    });
  }
  function popHtml(sp) {
    var n = sp.list.length;
    return '<strong>' + esc(sp.v.n) + '</strong><br>' + esc(sp.v.a) + ' · ' + n + (n === 1 ? ' show' : ' shows') +
      '<div class="ch-pop-links"><a href="#" data-filter-venue="' + esc(sp.v.n) + '">Shows at this ' + PLACE + ' →</a><br>' +
      '<a href="#" data-near-venue="' + sp.k + '">Closest to here first →</a></div>';
  }
  function spotHtml(sp) {
    var n = sp.list.length;
    return '<div class="ch-spot-in"><strong>' + esc(sp.v.n) + '</strong>' + (sp.v.a ? '<br><span>' + esc(sp.v.a) + '</span>' : '') + sp.list.slice(0, 5).map(function (s) {
      return '<button type="button" data-open-show="' + s._n + '">' + esc(s.t) + '<small>' + esc(dayHdr(s.d) + ' · ' + s.tm + (s.so ? ' · Sold out' : s.f ? ' · Free' : '')) + '</small></button>';
    }).join('') + (n > 5 ? '<button type="button" class="ch-see" data-filter-venue="' + esc(sp.v.n) + '">See all ' + n + ' here</button>' : '') + '</div>';
  }

  // Near me: distances are worked out here in the browser; the location never leaves the page.
  function miles(aLat, aLng, bLat, bLng) {
    var R = 3958.8, toR = Math.PI / 180;
    var dLat = (bLat - aLat) * toR, dLng = (bLng - aLng) * toR;
    var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(aLat * toR) * Math.cos(bLat * toR) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 2 * R * Math.asin(Math.sqrt(h));
  }
  // They change the order: each day closest first. The distance menu can also leave out what is far away.
  var picking = false, pinFrom = '';
  function nearLabels() {
    var pin = !!near && !!near.pin, on = !!near && !pin;
    timeBtn.setAttribute('aria-pressed', String(!near && !picking));
    [[nearBtn, on], [dropBtn, pin || picking]].forEach(function (x) { x[0].classList.toggle('on', x[1]); x[0].setAttribute('aria-pressed', String(x[1])); });
    dropBtn.classList.toggle('ch-wait', picking);
    var off = phone() ? '' : '<span aria-hidden="true">✕</span>';
    if (on) nearBtn.innerHTML = '<span class="ch-near-lbl">' + esc(near.you ? (phone() ? 'Near me' : 'Near you') : phone() ? 'Near here' : 'Near ' + near.label) + '</span>' + off;
    else nearBtn.textContent = 'Near me';
    dropBtn.innerHTML = picking ? 'Cancel' : pin ? 'Your pin' + off : 'Drop a pin';
    radiusSel.hidden = !near; byId('ch-dist-home').hidden = !near || !phone();
  }
  function stopPicking() { picking = false; document.body.classList.remove('ch-picking'); nearNote.textContent = ''; nearLabels(); }
  function setNear(pt) {
    var back = phone() && layout.getAttribute('data-view') === 'map' && pt && pt.pin && pinFrom !== 'map';   // the map was only opened to pick
    near = pt; fitNear = !!pt && !pt.pin;
    distByVenue = pt ? VENUES.map(function (v) { return v.la == null ? null : miles(pt.lat, pt.lng, v.la, v.lo); }) : null;
    if (!pt) radiusSel.value = 'all';
    stopPicking();
    onChange();
    if (back) setView('list'); else toList();
  }
  nearBtn.addEventListener('click', function () {
    if (near && !near.pin) { setNear(null); return; }
    if (!navigator.geolocation) { nearNote.textContent = 'Location isn\\'t available here. Drop a pin instead.'; return; }
    nearBtn.textContent = phone() ? 'Finding…' : 'Finding you…'; nearNote.textContent = '';
    navigator.geolocation.getCurrentPosition(function (pos) {
      setNear({ lat: pos.coords.latitude, lng: pos.coords.longitude, you: true });
    }, function () {
      nearLabels();
      nearNote.textContent = 'Couldn\\'t get your location. Drop a pin instead.';
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
  });
  dropBtn.addEventListener('click', function () {
    if (picking) { stopPicking(); if (phone() && pinFrom !== 'map') setView('list'); return; }
    if (near && near.pin) { setNear(null); return; }
    pinFrom = layout.getAttribute('data-view');
    if (phone() && pinFrom !== 'map') setView('map');
    if (!map) { nearNote.textContent = 'The map did not load. Reload the page to drop a pin.'; return; }
    picking = true; document.body.classList.add('ch-picking'); map.closePopup(); spotEl.hidden = true; nearLabels();
    nearNote.textContent = 'Tap the map where you want to start from.';
    if (phone()) toList(); else byId('ch-map').scrollIntoView({ block: 'nearest' });
  });
  timeBtn.addEventListener('click', function () { if (near) setNear(null); });
  radiusSel.addEventListener('change', function () { fitNear = true; onChange(); });

  // --- the phone's bar and sheet ---
  function shownCount() { return (lastFiltered || []).length; }
  function drawBar() {
    var tags = [], off = function (l) { return l.filter(function (c) { return !c.checked; }).length; }, sel = function (x) { return x.options[x.selectedIndex].text; };
    var areas = off(boroChks), kinds = off(styleChks);
    if (schoolSel && schoolSel.value !== 'all') tags.push(['school', sel(schoolSel)]);
    if (venueSel.value !== 'all') tags.push(['venue', venueSel.value]);
    if (timeSel.value !== 'all' && !document.querySelector('.ch-qk[data-time]')) tags.push(['time', sel(timeSel)]);
    if (areas) tags.push(['areas', boroChks.length - areas === 1 ? sel1(boroChks) : (boroChks.length - areas) + ' of ' + boroChks.length + ' areas']);
    if (kinds) tags.push(['kinds', styleChks.length - kinds === 1 ? sel1(styleChks) : (styleChks.length - kinds) + ' of ' + styleChks.length + ' types']);
    if (freeChk.checked && !document.querySelector('.ch-qk[data-free]')) tags.push(['free', 'Free']);
    if (!availChk.checked) tags.push(['avail', 'Sold out too']);
    if (near && radiusSel.value !== 'all') tags.push(['radius', 'Within ' + sel(radiusSel)]);
    byId('ch-active').hidden = !tags.length;
    byId('ch-active').innerHTML = tags.map(function (t) { return '<button type="button" data-chtag="' + t[0] + '" aria-label="' + esc('Remove filter: ' + t[1]) + '">' + esc(t[1]) + ' <span aria-hidden="true">×</span></button>'; }).join('');
    byId('ch-open-sheet').textContent = 'Filters' + (tags.length ? ' (' + tags.length + ')' : '');
    byId('ch-open-sheet').classList.toggle('on', tags.length > 0);
    var n = shownCount();
    byId('ch-show').textContent = n ? 'Show ' + n.toLocaleString() + (n === 1 ? ' result' : ' ' + NOUN) : 'Nothing matches';
    var strip = document.querySelector('.ch-quick'), day = strip.querySelector('[aria-pressed="true"]');
    if (day && phone()) {   // the date in use stays in sight
      var a = day.getBoundingClientRect(), b = strip.getBoundingClientRect();
      if (a.left < b.left) strip.scrollLeft += a.left - b.left; else if (a.right > b.right - 24) strip.scrollLeft += a.right - b.right + 24;
    }
    measure();
  }
  function sel1(l) { return l.filter(function (c) { return c.checked; })[0].parentNode.textContent.replace(/\\s*\\([\\d,]+\\)\\s*$/, '').trim(); }
  function takeOff(k) {
    if (k === 'school') schoolSel.value = 'all';
    if (k === 'venue') venueSel.value = 'all';
    else if (k === 'time') timeSel.value = 'all';
    else if (k === 'areas') boroChks.forEach(function (c) { c.checked = true; });
    else if (k === 'kinds') styleChks.forEach(function (c) { c.checked = true; });
    else if (k === 'free') freeChk.checked = false;
    else if (k === 'avail') availChk.checked = true;
    else if (k === 'radius') radiusSel.value = 'all';
    onChange(); toList();
  }
  function moreShows() { shownLimit += PAGE; render(); }
  function toVenue(name) {
    venueSel.value = name;
    if (phone() && dateSel.querySelector('option[value="all"]')) { dateSel.value = 'all'; timeSel.value = 'all'; }
    if (map) map.closePopup();
    onChange();
    if (phone()) setView('list');
  }
  var changed = false;
  byId('ch-open-sheet').addEventListener('click', function () { if (!sheet.open) { changed = false; sheet.showModal(); } });
  sheet.addEventListener('click', function (ev) { if (ev.target === sheet || ev.target.closest('[data-chshut]')) sheet.close(); });
  sheet.addEventListener('close', function () { if (changed) toList(); });
  byId('ch-clear').addEventListener('click', function () { byId('ch-reset').click(); });
  mq.addEventListener('change', function () { place(); nearLabels(); measure(); if (map) map.invalidateSize(); render(); });
  window.addEventListener('resize', measure);

  document.addEventListener('click', function (ev) {
    var fv = ev.target.closest('[data-filter-venue]');
    if (fv) {
      ev.preventDefault();
      var panel = fv.closest('.ev-panel'), name = fv.getAttribute('data-filter-venue');
      if (panel) {   // closing the details goes back one step first
        window.addEventListener('popstate', function () { setTimeout(function () { toVenue(name); }, 60); }, { once: true });   // after the browser has put the scroll back
        panel.close();
      } else toVenue(name);
    }
    var tap = ev.target.closest('[data-chview],[data-chtag],[data-chmore],[data-unspot],[data-open-show]');
    if (tap) {
      if (tap.hasAttribute('data-chview')) setView(tap.getAttribute('data-chview'));
      else if (tap.hasAttribute('data-chtag')) takeOff(tap.getAttribute('data-chtag'));
      else if (tap.hasAttribute('data-chmore')) moreShows();
      else if (tap.hasAttribute('data-unspot')) spotEl.hidden = true;
      else if (details) details.open(cardFor(SHOWS[+tap.getAttribute('data-open-show')]));
    }
    var nv = ev.target.closest('[data-near-venue]');
    if (nv) {
      ev.preventDefault();
      var v = VENUES[+nv.getAttribute('data-near-venue')];
      if (map) map.closePopup();
      if (v) setNear({ lat: v.la, lng: v.lo, label: v.n });
    }
    var sh = ev.target.closest('.ch-share');
    if (sh) {
      var u = sh.getAttribute('data-url') || location.href;
      var t = sh.getAttribute('data-title') || document.title;
      if (navigator.share) navigator.share({ title: t, url: u }).catch(function () {});
      else if (navigator.clipboard) {
        navigator.clipboard.writeText(u);
        sh.textContent = 'Copied';
        setTimeout(function () { sh.textContent = 'Share'; }, 1200);
      }
    }
  });

  // Mirrors card_html() in comedy_hub.py, which builds the first page into the HTML.
  function cardHtml(s) {
    var v = VENUES[s.v] || { n: '' };
    var st = STYLES[s.s || 0] || ['', '', 'music'];
    var styleLabel = esc(st[1]);
    var tags = '';
    if (s.pk) tags += '<span class="ch-tag pick">Editor\\'s Pick</span>';
    if (s.sl) tags += '<span class="ch-tag school">' + esc(s.sl) + '</span>';
    if (s.f) tags += '<span class="ch-tag free">Free</span>';
    tags += '<span class="ch-tag">' + styleLabel + '</span>';
    var cta = s.so
      ? '<span class="ch-cta soldout">Sold Out</span>'
      : '<a class="ch-cta" href="' + esc(s.u || '#') + '" target="_blank" rel="noopener">' + esc(s.c) + '</a>';
    var titleHtml = s.u
      ? '<a href="' + esc(s.u) + '" target="_blank" rel="noopener">' + esc(s.t) + '</a>'
      : esc(s.t);
    var ph = st[2];
    var phErr = ' onerror="this.parentNode.classList.add(\\'ch-thumb-ph\\');this.remove()"';
    var thumbHtml = s.i ? (s.u
      ? '<a class="ch-thumb" data-ph="' + ph + '" href="' + esc(s.u) + '" target="_blank" rel="noopener"><img src="' + esc(s.i) + '" alt="" loading="lazy"' + phErr + '></a>'
      : '<span class="ch-thumb" data-ph="' + ph + '"><img src="' + esc(s.i) + '" alt="" loading="lazy"' + phErr + '></span>')
      : (s.u
        ? '<a class="ch-thumb ch-thumb-ph" data-ph="' + ph + '" href="' + esc(s.u) + '" target="_blank" rel="noopener" aria-hidden="true" tabindex="-1"></a>'
        : '<span class="ch-thumb ch-thumb-ph" data-ph="' + ph + '" aria-hidden="true"></span>');
    var area = s.a != null ? s.a : (v.a || '');
    var dist = distByVenue && distByVenue[s.v] != null ? ' · <span class="ch-dist">' + fmtMi(distByVenue[s.v]) + '</span>' : '';
    return (
      '<article class="ch-card" data-i="' + s._n + '"><div class="ch-card-top"><div class="ch-card-lead">' + thumbHtml +
      '<div class="ch-card-main"><h3 class="ch-card-title">' + titleHtml + '</h3><p class="ch-card-meta">' +
      '<span class="ch-card-time">' + esc(s.tm) + '</span> · ' +
      '<button type="button" class="ch-venue-btn" data-filter-venue="' + esc(v.n) + '">' + esc(v.n) + '</button>' +
      (area ? ' · ' + esc(area) : '') + dist +
      (v.p ? ' · <a class="ch-venue-page" href="' + esc(v.p) + '">Venue info</a>' : '') + '</p>' +
      '</div></div><div class="ch-card-actions">' + cta + starHtml(s, v) +
      '<button type="button" class="ch-share" title="Share show" aria-label="Share show" data-url="' + esc(s.u) + '" data-title="' + esc(s.t) + '">Share</button>' +
      '</div></div><div class="ch-tags">' + tags + '</div>' +
      (s.al ? '<p class="ch-also">' + esc(s.al) + '</p>' : '') +
      (s.x ? '<p class="ch-desc">' + esc(s.x) + '</p>' : '') + '</article>'
    );
  }
  function starHtml(s, v) {
    var data = JSON.stringify([s.t || '', s.e || 0, v.n || '', s.u || '', s.d, 'ev_' + (s.id || '')]);
    return '<button type="button" class="ev-star" data-star="' + esc(data) + '" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button>';
  }
  function fmtMi(d) { return d < 0.1 ? '<0.1 mi' : (d < 10 ? d.toFixed(1) : Math.round(d)) + ' mi'; }

  var quick = [].slice.call(document.querySelectorAll('.ch-qk'));
  function syncQuick() {
    quick.forEach(function (b) {
      var on = b.hasAttribute('data-free') ? freeChk.checked
        : b.hasAttribute('data-when') ? dateSel.value === b.getAttribute('data-when') : timeSel.value === b.getAttribute('data-time');
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  quick.forEach(function (b) {
    b.addEventListener('click', function () {
      if (b.hasAttribute('data-free')) freeChk.checked = !freeChk.checked;
      else if (b.hasAttribute('data-when')) dateSel.value = b.getAttribute('data-when');
      else timeSel.value = b.getAttribute('data-time');
      onChange(); toList();
    });
  });

  function render() {
    syncQuick();
    if (!SHOWS) { pending = true; return; }
    var q = (searchIn.value || '').trim().toLowerCase(), qw = flatWords(q);
    var df = dateSel.value, tf = timeSel.value, vf = venueSel.value;
    var sf = schoolSel ? schoolSel.value : 'all';
    var freeOnly = freeChk.checked, availOnly = availChk.checked;
    var activeBoros = new Set(boroChks.filter(function (c) { return c.checked; }).map(function (c) { return c.value; }));
    var activeStyles = new Set(styleChks.filter(function (c) { return c.checked; }).map(function (c) { return c.value; }));
    var radius = near ? parseFloat(radiusSel.value) : NaN;   // NaN: any distance

    var filtered = SHOWS.filter(function (s) {
      var v = VENUES[s.v] || {};
      if (s.d < today || ended(s)) return false;
      if (availOnly && s.so) return false;
      if (freeOnly && !s.f) return false;
      if (!activeBoros.has(BORO_ORDER[s.b])) return false;
      if (!activeStyles.has((STYLES[s.s || 0] || [])[0])) return false;
      if (sf !== 'all' && s.sc !== sf) return false;
      if (vf !== 'all' && v.n !== vf) return false;
      if (df.length === 10 && s.d !== df) return false;   // one day of the weekend
      if (df === 'today' && s.d !== today) return false;
      if (df === 'tomorrow' && s.d !== tomorrow) return false;
      if (df === 'weekend' && (s.d < fri || s.d > sun)) return false;
      if (df === 'week' && s.d > next7) return false;
      if (tf === 'matinee' && s.h >= 17) return false;
      if (tf === 'early' && (s.h < 17 || s.h >= 20)) return false;
      if (tf === 'late' && s.h < 20) return false;
      if (radius && !(distByVenue[s.v] != null && distByVenue[s.v] <= radius)) return false;
      if (q && (s.t + ' ' + v.n + ' ' + (s.sl || '') + ' ' + (s.a || v.a || '') + ' ' + (s.x || '')).toLowerCase().indexOf(q) === -1 && !(qw && sameWords(s._w = s._w || flatWords([s.t, v.n, s.sl, s.a || v.a, s.x].join(' ')), qw))) return false;
      return true;
    });

    if (near) filtered.sort(function (a, b) {   // each day closest first; places without a pin last
      if (a.d !== b.d) return a.d < b.d ? -1 : 1;
      var x = distByVenue[a.v], y = distByVenue[b.v];
      return (x == null) - (y == null) || (x || 0) - (y || 0) || a._n - b._n;
    });
    if (!shownLimit) shownLimit = firstPage(filtered);
    var slice = filtered.slice(0, shownLimit);
    lastDay = slice.length ? slice[slice.length - 1].d : '';
    var where = radius ? ' within ' + radiusSel.options[radiusSel.selectedIndex].text + (near.you ? ' of you' : ' of ' + near.label) : '';
    countEl.textContent = filtered.length && phone() ? filtered.length.toLocaleString() + ' ' + NOUN : filtered.length
      ? 'Showing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' upcoming ' + NOUN + where
      : '0 matching ' + NOUN + where;

    if (!slice.length) {
      listEl.innerHTML = '<div class="ch-empty">' + (radius
        ? 'Nothing this close with these filters. Try a wider distance.'
        : 'Nothing matches these filters. Try resetting filters or widening the date.') + '</div>';
    } else {
      // Group by Date -> Borough
      var byDate = {}, dateOrder = [];
      slice.forEach(function (s) {
        if (!byDate[s.d]) { byDate[s.d] = {}; dateOrder.push(s.d); }
        (byDate[s.d][s.b] = byDate[s.d][s.b] || []).push(s);
      });
      var out = [];
      dateOrder.forEach(function (d) {
        out.push('<h2 class="ch-day-hdr">' + esc(dayHdr(d)) + '</h2>');
        if (near) {   // by distance: borough headings would break the order
          out.push('<div class="ch-cards">' + slice.filter(function (s) { return s.d === d; }).map(cardHtml).join('') + '</div>');
          return;
        }
        BORO_ORDER.forEach(function (b, bi) {
          var items = byDate[d][bi];
          if (!items || !items.length) return;
          if (!ONE) out.push('<h3 class="ch-boro-hdr">' + esc(BORO_DISPLAY[b] || b) + '</h3>');
          out.push('<div class="ch-cards">' + items.map(cardHtml).join('') + '</div>');
        });
      });
      listEl.innerHTML = out.join('');
    }
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
    drawBar();
  }

  function onChange() { changed = true; shownLimit = 0; render(); }
  searchIn.addEventListener('input', onChange);
  dateSel.addEventListener('change', onChange);
  timeSel.addEventListener('change', onChange);
  if (schoolSel) schoolSel.addEventListener('change', onChange);
  venueSel.addEventListener('change', onChange);
  freeChk.addEventListener('change', onChange);
  availChk.addEventListener('change', onChange);
  boroChks.forEach(function (c) { c.addEventListener('change', onChange); });
  styleChks.forEach(function (c) { c.addEventListener('change', onChange); });
  document.getElementById('ch-reset').addEventListener('click', function () {
    searchIn.value = ''; dateSel.value = 'all'; timeSel.value = 'all'; venueSel.value = 'all';
    if (schoolSel) schoolSel.value = 'all';
    freeChk.checked = false; availChk.checked = true;
    boroChks.forEach(function (c) { c.checked = true; });
    styleChks.forEach(function (c) { c.checked = true; });
    radiusSel.value = 'all';   // the order stays: it hides nothing
    onChange();
  });
  document.getElementById('ch-more').addEventListener('click', moreShows);

  // Support deep links like /college/#school=bc from the main calendar's school badges
  if (schoolSel && location.hash) {
    var hm = location.hash.match(/(?:^#|&)school=([a-z0-9_-]+)/i);
    if (hm && [].some.call(schoolSel.options, function (o) { return o.value === hm[1]; })) {
      schoolSel.value = hm[1];
    }
  }

  // The first page is already in the HTML; the full list arrives after.
  function isDefault() {
    return !searchIn.value && dateSel.value === 'all' && timeSel.value === 'all' && venueSel.value === 'all' &&
      (!schoolSel || schoolSel.value === 'all') &&
      !freeChk.checked && availChk.checked && boroChks.every(function (c) { return c.checked; }) &&
      styleChks.every(function (c) { return c.checked; });
  }
  function ready(payload) {
    SHOWS = payload.shows || []; VENUES = payload.venues || []; STYLES = payload.styles || [];
    PAGES = payload.pages || []; SHOWS.forEach(function (s, i) { s._n = i; });
    ONE = payload.one || 0; BORO_ORDER = payload.boroOrder || []; BORO_DISPLAY = payload.boroDisplay || {};
    // Re-draw when browsers restored form state on Back, or the built page holds shows that are over by now.
    if (pending || today !== buildToday || !isDefault() || SHOWS.some(ended)) render();
    else {
      var shown = SHOWS.filter(function (s) { return s.d >= today && !s.so; });
      shownLimit = firstPage(shown);  // so "Load More" continues from the built first page
      var first = shown.slice(0, shownLimit);
      lastDay = first.length ? first[first.length - 1].d : '';
      updateMap(shown);
      if (phone()) countEl.textContent = shown.length.toLocaleString() + ' ' + NOUN;
      drawBar();
    }
  }
  // A card opens the same details panel as the home page (event_panel.py). Its ticket button still goes straight to the seller.
  function showOf(li) { return SHOWS && SHOWS[+li.getAttribute('data-i')]; }
  function cardLink(li) { return li.querySelector('.ch-card-title a'); }
  function cardStar(li) { return li.querySelector('.ev-star') || cardFor(showOf(li)).querySelector('.ev-star'); }
  var details = null, hold = document.createElement('div');
  hold.hidden = true;
  function cardFor(s) {   // a show that isn't in the drawn list still needs a card for the details
    var li = listEl.querySelector('.ch-card[data-i="' + s._n + '"]');
    if (!li) { hold.innerHTML = cardHtml(s); layout.appendChild(hold); li = hold.firstChild; }
    return li;
  }
  function panelAt(li) { var s = showOf(li) || {}, v = VENUES[s.v] || {}; return { epoch: s.e || 0, lat: v.la || 0, lng: v.lo || 0 }; }
  function panelInfo(li) {
    var s = showOf(li), v = VENUES[s.v] || { n: '' }, at = panelAt(li), a = cardLink(li), area = s.a != null ? s.a : (v.a || '');
    var price = s.f ? 'Free' : ((s.c || '').match(/\\$[\\d.,]+/) || [''])[0];
    var here = phone() ? SHOWS.filter(function (x) { return x.v === s.v && x.d >= today && !x.so && !ended(x); }).length : 0;
    return { title: s.t, epoch: at.epoch, iso: s.d, when: s.tm, venue: v.n, url: a ? a.href : '', lat: at.lat, lng: at.lng,
      price: s.so ? 'Sold out' : price && !s.f ? 'from ' + price : price, paid: !s.f && !s.so, cal: true,
      slug: s.g != null ? PAGES[s.g] : '', sharePage: !!s.sp, pic: !!s.i, about: s.x || '', altHTML: esc(s.al || ''), noteHTML: '',
      whereHTML: (v.p ? '<a class="venue-link" href="' + esc(v.p) + '">' + esc(v.n) + '</a>' : esc(v.n)) + (area ? ' · ' + esc(area) : '') +
        (here > 1 ? '<br><button type="button" class="ch-here-too" data-filter-venue="' + esc(v.n) + '">See all ' + here + ' here</button>' : '') };
  }
  document.addEventListener('DOMContentLoaded', function () {
    if (!window.eventPanel) return;
    details = eventPanel({ card: '#ch-list .ch-card', root: function () { return new URL('../', location.href); }, link: cardLink,
      opens: function (li, el) { return !!el.closest('.ch-card-title a, .ch-thumb'); }, ready: function (li) { return !!showOf(li); },
      key: function (li) { return li.getAttribute('data-i'); },
      sameDay: function (iso) { return [].filter.call(listEl.querySelectorAll('.ch-card'), function (li) { var s = showOf(li); return s && s.d === iso && !s.so; }); },
      at: panelAt, info: panelInfo, dayWord: function (iso, epoch) { return evDayWord(iso, epoch, today, 'America/New_York'); },
      saved: function (li) { return cardStar(li).getAttribute('aria-pressed') === 'true'; }, save: function (li) { cardStar(li).click(); } });
  });
  var fromHash = location.hash.match(/city=(\\w+)/);   // /free/#city=brooklyn
  if (fromHash && boroChks.some(function (c) { return c.value === fromHash[1]; })) {
    boroChks.forEach(function (c) { c.checked = c.value === fromHash[1]; });
    pending = true;
  }
  var dayHash = (location.hash.match(/day=(\\d{4}-\\d\\d-\\d\\d)/) || [])[1];   // /highlights/#day=2026-12-26, from the home page's picks
  if (dayHash && dayHash >= today && dateSel.querySelector('option[value="today"]')) {
    if (dayHash === today || dayHash === tomorrow) dateSel.value = dayHash === today ? 'today' : 'tomorrow';
    else { dateSel.add(new Option(dayHdr(dayHash), dayHash)); dateSel.value = dayHash; }
    pending = true;
  }
  place(); measure();
  var inline = document.getElementById('ch-data');
  if (inline) ready(JSON.parse(inline.textContent));
  else fetch(listEl.getAttribute('data-src'))
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(ready)
    .catch(function () { countEl.textContent += ' · reload to filter'; });
})();
</script>""").replace("__PAGE__", str(INITIAL_PAGE_SIZE)).replace("__FIRST_MAX__", str(FIRST_PAGE_MAX))
