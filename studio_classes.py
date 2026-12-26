"""Workout-studio classes: Handle Bar, Barry's, B/SPOKE, btone, CycleBar and others, read from the schedule each studio publishes.

They are kept apart from the events on purpose. There are thousands a week, so they're off everywhere unless someone asks for them:
they live in studio_classes.json, never in events.json, and so never reach the calendar, the guides, the roundups, the newsletter, the
neighborhood pages or the API. What they get (studio_pages.py) is a page per studio under /venues/, the list at /classes/, and a place in
My Feed's search, where each location is followed on its own ("The Handle Bar – Harvard Square").

    python3 studio_classes.py            # read every studio, keeping the last good list of any that can't be read
    python3 studio_classes.py --only btone

The readers go through scrapers._SESSION like every other source: one request at a time per site, and a site that refuses isn't asked again.
Not read: SoWa Health + Wellness (its schedule needs a sign-in token), Bouldering Project (refuses automated requests) and Republic Fitness
(a bot check). They and the studios with no schedule we can find are in DIRECTORY, listed with their address and website only.

studio_classes.json: {"read": when, "studios": {slug: {"name", "brand", "kind", "address", "city", "lat", "lng", "url", "read",
"classes": [[start in UTC, minutes, title, type, who, link or ""], ...]}}}
"""
import argparse
import html
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "studio_classes.json")
DAYS = 14          # how far ahead a schedule is read
KEEP_DAYS = 10     # a studio that hasn't been readable for this long is dropped
NEAR_KM = 25       # as scrapers._near_boston
_CENTER = (42.3601, -71.0589)

# What a class is, first match wins. The names are event categories (neighborhood_pages._KINDS and follow_pages.INTERESTS know them).
TYPES = (
    ("cycling class", r"cycl(?:e|ing)|\bride\b|\bspin(?:ning)?\b|\brhythm ride|\bbike\b"),
    ("boxing class", r"box(?:ing)?\b|\bbags\b|\bmitts\b|kick-?boxing|\b\d+v\d+\b|martial"),
    ("dance class", r"salsa|bachata|rumba|timba|zumba|afro|\bdance|ballet|hip.?hop"),
    ("pilates class", r"pilates|reformer|sculpt|barre|\btoned?\b|tower"),
    ("yoga class", r"yoga|vinyasa|\bflow\b|hot ?26|bikram|\byin\b|ashtanga|meditat|breathwork|stretch|restor|iyengar|hatha"),
    ("strength class", r"strength|hiit|lift|run\b|tread|train|boot ?camp|circuit|conditioning|cardio|\babs\b|core|body|hyrox|\btrx\b|road\b|kettlebell|step\b|interval|pump"),
)
_TYPES = tuple((t, re.compile(p, re.I)) for t, p in TYPES)
OTHER = "fitness class"
# Bookable things that aren't a class anyone can join
_SKIP = re.compile(r"child ?care|private|\bduet\b|members only|open gym|\bsauna\b|\brevive\b|cold plunge|live ?stream|virtual|on.?demand|closed|cancel+ed|"
                   r"\bhold\b|staff|appointment|teacher training", re.I)
_KEEP_CAPS = {"HB", "HIIT", "NYE", "TRX", "DJ", "UK", "EDM", "NYC", "II", "III", "LSD", "ABBA", "SZA", "BTS", "AM", "PM", "CEO", "MMA", "HYROX", "R&B", "US"}
_SMALL = {"and", "or", "the", "of", "to", "in", "on", "for", "vs", "with", "a", "at"}

# Handle Bar's own booking page for each location; the other brands book on one page
_HB_BOOK = {"Charlestown": "charlestown", "Fenway": "fenway", "Harvard Square": "harvardsquare", "Kenmore Square": "kenmore-square", "North End": "north-end",
            "North Station": "northstation", "Dorchester Ave (Southie)": "southboston", "East Broadway (Southie)": "southboston", "South End": "southend"}

# Brands on Mariana Tek: site name, brand, what it is, the class type when a title doesn't say, booking page (a dict for one per location)
MARIANA = (
    ("thehandlebar", "The Handle Bar", "Cycling, sculpt & strength studio", "cycling class", _HB_BOOK),
    ("barrysbootcamp", "Barry's", "Run & lift studio", "strength class", "https://www.barrys.com/studios"),
    ("bspoke", "B/SPOKE Studios", "Cycling, strength & Pilates studio", "strength class", "https://bspokestudios.com/"),
    ("btone", "btone FITNESS", "Reformer Pilates studio", "pilates class", "https://www.btonefitness.com/"),
    ("everybodyfights", "EverybodyFights", "Boxing & strength gym", "boxing class", "https://everybodyfights.com/schedule/"),
)
# Xponential brands: members' site, brand, kind, class type
XPONENTIAL = (
    ("members.cyclebar.com", "cyclebar", "CycleBar", "Cycling studio", "cycling class"),
    ("members.rumbleboxinggym.com", "rumble", "Rumble Boxing", "Boxing studio", "boxing class"),
    ("members.yogasix.com", "yogasix", "YogaSix", "Yoga studio", "yoga class"),
    ("members.clubpilates.com", "clubpilates", "Club Pilates", "Reformer Pilates studio", "pilates class"),
    ("members.purebarre.com", "purebarre", "Pure Barre", "Barre studio", "pilates class"),
)
# CorePower Yoga: place, address, city, (lat, lng), its page under /yoga-studios/ma/boston/, its center in the booking system
COREPOWER = (
    ("Back Bay", "399 Boylston Street, Boston", "boston", (42.35178, -71.07211), "back-bay", "5a622854-e7c0-420d-8fc7-1735153da6a0"),
    ("Charlestown", "19 Austin Street, Charlestown", "boston", (42.37593, -71.06535), "charlestown", "d7f0e732-e91e-484f-9265-7ab508d2ffb4"),
    ("Comm Ave", "1119 Commonwealth Avenue, Boston", "boston", (42.35170, -71.12600), "comm-ave", "b1fe5efb-8a44-42f9-b350-d634a5bb0956"),
    ("Downtown Crossing", "18 Kingston Street, Boston", "boston", (42.35355, -71.05864), "downtown-crossing", "a9471ad0-69dc-4804-9b8a-8ff5988895a3"),
    ("Fenway", "1282 Boylston Street, Boston", "boston", (42.34463, -71.09686), "fenway", "a63ae6ea-de59-46e3-821e-178d11a48bb2"),
    ("Fresh Pond", "170R Alewife Brook Parkway, Cambridge", "cambridge", (42.39095, -71.13948), "fresh-pond", "6173a4f7-ddb1-424f-814b-d6d209d612fd"),
    ("South End (Ink Block)", "36 Traveler Street, Boston", "boston", (42.34453, -71.06310), "ink-block", "fcd386b9-e5b3-494c-9ac6-4fe4925005df"),
    ("Kendall Square", "205 Galileo Galilei Way, Cambridge", "cambridge", (42.36491, -71.08900), "kendall-square", "4dacb541-f23f-4be9-8fdf-e85ba9e72118"),
    ("Medford", "312 Mystic Avenue, Medford", "other", (42.40422, -71.09963), "medford", "565220de-52b3-4627-9a6e-e1f6e27f1784"),
    ("Newton", "305 Centre Street, Newton", "other", (42.35793, -71.18484), "newton", "5f8d8f54-b0ab-49a7-a823-f8b3f5054687"),
    ("Seaport", "20 Innovation Way, Boston", "boston", (42.35172, -71.04080), "seaport", "1b36665e-81a0-4ddb-83d3-fec43b5a0315"),
    ("South Boston", "241 Old Colony Avenue, South Boston", "boston", (42.33163, -71.05350), "southie", "21330932-3fbb-49df-a696-59d17d93dd1e"),
)
# [solidcore]: place, address, city, (lat, lng), its page under /studios/, its location number
SOLIDCORE = (
    ("Fenway", "94 Van Ness Street, Boston", "boston", (42.34484, -71.09971), "fenway", 3),
    ("North Station", "106 Beverly Street, Boston", "boston", (42.36535, -71.05985), "north-station", 2),
    ("Seaport", "399 Congress Street, Boston", "boston", (42.34903, -71.04474), "seaport", 5),
    ("South End", "345 Harrison Avenue, Boston", "boston", (42.34489, -71.06422), "south-end", 1),
    ("Chestnut Hill", "27 Boylston Street, Chestnut Hill", "other", (42.32309, -71.16776), "chestnut-hill", 7),
    ("Burlington", "101 Middlesex Turnpike, Burlington", "other", (42.48571, -71.22014), "burlington", 8),
)
# SoulCycle: place, address, city, (lat, lng), its page under /studios/, its schedule under /find-a-class/studio/
SOULCYCLE = (
    ("Back Bay", "500 Boylston Street, Boston", "boston", (42.35033, -71.07428), "ma-boston-backbay", 1035),
    ("Seaport", "101 Seaport Boulevard, Boston", "boston", (42.35148, -71.04544), "ma-boston-seaport", 1072),
    ("Chestnut Hill", "200 Boylston Street, Chestnut Hill", "other", (42.31975, -71.17690), "ma-chestnuthill", 1010),
)
# Studios whose site shows Walla's schedule: name, kind, class type, the widget's public id, booking page
WALLA = (("Barre & Soul", "Barre, yoga & Pilates studio", "pilates class", "d13f0c16-f3bd-4ccb-b74b-f877af968f9e", "https://www.barresoul.com/schedule"),)
# Single studios: name, kind, class type, address, city, (lat, lng), booking page, reader, what the reader needs
SINGLES = (
    ("BREATHE Cambridge", "Hot yoga & Pilates studio", "yoga class", "30 JFK St, Cambridge", "cambridge", (42.37273, -71.11966),
     "https://www.breathecambridge.com/class-schedule", "branded", "de241147666"),
    ("Rumba y Timbal Dance Company", "Latin dance studio", "dance class", "7 Temple St, Cambridge", "cambridge", (42.36670, -71.10416),
     "https://www.rumbaytimbal.com/rumba-schedule/", "branded", "b12447216d8"),
    ("Beacon Hill Yoga / REPS", "Yoga studio", "yoga class", "1 Grove St, Boston", "boston", (42.36094, -71.06901),
     "https://www.yogabeaconhill.com/schedule", "healcode", "9a103022b591"),
    ("BronCore Fitness", "Strength & conditioning gym", "strength class", "42 Court St, Boston", "boston", (42.35907, -71.05937),
     "https://broncorefitness.com/schedule", "healcode", "3b1262018c03"),
    ("FitLAB Pilates", "Pilates studio", "pilates class", "1305 Cambridge St, Cambridge", "cambridge", (42.37374, -71.09936),
     "https://www.fitlabpilates.com/schedule", "healcode", "f0126551a70f"),
    ("exhale Battery Wharf", "Barre & yoga studio", "pilates class", "2 Battery Wharf, Boston", "boston", (42.36689, -71.05118),
     "https://book.exhalespa.com/classes/boston", "exhale", ""),
)
DOWN_UNDER = "2c23487c5da"   # one schedule for all of Down Under's studios: its name for each -> ours, address, city, pin
DOWN_UNDER_PLACES = {
    "Harvard Square": ("Harvard Square", "22 John F. Kennedy St, Cambridge", "cambridge", (42.37291, -71.11953)),
    "Central Square": ("Central Square", "585 Massachusetts Ave, Cambridge", "cambridge", (42.36518, -71.10275)),
    "Porter Square": ("Porter Square", "2000 Massachusetts Ave, Cambridge", "cambridge", (42.39026, -71.12149)),
    "Boston - Back Bay": ("Back Bay", "1112 Boylston St, Boston", "boston", (42.34680, -71.08871)),
    "Boston - South End": ("South End", "505 Tremont St, Boston", "boston", (42.34510, -71.07041)),
    "Brookline": ("Brookline", "1054 Beacon St, Brookline", "other", (42.34593, -71.10900)),
    "Newton": ("Newton", "306 Walnut St, Newton", "other", (42.35043, -71.20660)),
    "Wellesley": ("Wellesley", "159 Linden St, Wellesley", "other", (42.29923, -71.29317)),
}


# Studios with no schedule we read: name, what it is, address, city, website ("" when we haven't found one that works)
DIRECTORY = (
    ("SoWa Health + Wellness", "Health club", "560 Harrison Ave, Boston", "boston", "https://sowahealthandwellness.com/group-fitness"),
    ("Boston Body Pilates – Waterfront", "Pilates studio", "34 Commercial Wharf, Boston", "boston", "https://bostonbody.com/"),
    ("Boston Body Pilates – Newbury Street", "Pilates studio", "17 Arlington St, Boston", "boston", "https://bostonbody.com/"),
    ("North End Pilates", "Pilates studio", "278 North St, Boston", "boston", "https://www.northendpilates.com/"),
    ("Pilates Back Bay", "Pilates studio", "376 Boylston St, Boston", "boston", ""),
    ("DivaDance Boston", "Dance studio", "107 South St, Boston", "boston", ""),
    ("Orangetheory Fitness – Back Bay", "Interval training studio", "10 Saint James Ave, Boston", "boston", "https://www.orangetheory.com/en-us"),
    ("Healthworks – Back Bay", "Women's gym", "441 Stuart Street, Boston", "boston", "https://healthworksfitness.com/back-bay-schedule/"),
    ("Healthworks – Porter Square", "Women's gym", "35 White Street, Cambridge", "cambridge", "https://healthworksfitness.com/cambridge-schedule/"),
    ("Healthworks – Coolidge Corner", "Women's gym", "325 Harvard Street, Brookline", "other", "https://healthworksfitness.com/coolidge-corner-schedule/"),
    ("Orangetheory Fitness – Assembly Row", "Interval training studio", "383 Revolution Drive, Somerville", "somerville", "https://www.orangetheory.com/en-us"),
    ("F45 Training – Financial District", "Interval training studio", "99 Summer St, Boston", "boston", "https://f45training.com/"),
    ("F45 Training – North End", "Interval training studio", "99 Blackstone St, Boston", "boston", "https://f45training.com/"),
    ("Beantown Bootcamp", "Boot camp", "90 Canal St, Boston", "boston", "https://www.beantownbootcamp.com/schedule/"),
    ("Redemption Strength & Conditioning", "Strength gym", "107 Atlantic Ave, Boston", "boston", "https://redemptionstrength.com/"),
    ("VIM Fitness", "Gym", "579 Massachusetts Ave, Cambridge", "cambridge", "https://vimfitness.com/class-schedule/"),
    ("VIM Fitness", "Gym", "350 Massachusetts Ave, Cambridge", "cambridge", "https://vimfitness.com/class-schedule/"),
    ("Cambridge Athletic Club", "Health club", "600 Technology Square, Cambridge", "cambridge", ""),
    ("Retro Fitness Cambridge", "Gym", "822 Somerville Ave, Cambridge", "cambridge", ""),
    ("Orangetheory Fitness – Kendall Square", "Interval training studio", "270 Third St, Cambridge", "cambridge",
     "https://www.orangetheory.com/en-us/locations/cambridge-massachusetts-0780"),
    ("Dirty Water Fitness", "Strength gym", "247 Cambridge St, Cambridge", "cambridge", ""),
    ("Bouldering Project – Somerville", "Climbing gym with yoga", "12A Tyler St, Somerville", "somerville", "https://boulderingproject.com/class-calendar/"),
    ("Republic Fitness – Davis Square", "Gym", "393 Highland Ave, Somerville", "somerville", "https://republicbos.com/davis-square/classes/"),
    ("Ever Fitness", "Gym", "14 McGrath Hwy, Somerville", "somerville", "https://everfitness.com/"),
    ("New York Sports Club – Davis Square", "Health club", "1 Davis Square, Somerville", "somerville", "https://www.newyorksportsclubs.com/classes/"),
    ("EMBODI", "Pilates, strength & dance studio", "11 Bow St, Somerville", "somerville", ""),
    ("F45 Training – East Somerville", "Interval training studio", "443 McGrath Hwy, Somerville", "somerville", "https://f45training.com/studio/eastsomerville/"),
    ("Commonwealth CrossFit", "CrossFit gym", "630 Somerville Ave, Somerville", "somerville", "https://commonwealthcrossfit.com/more-info/"),
    ("Rx Strength Training", "Strength gym", "50 Tufts St, Somerville", "somerville", "https://www.rxstrengthtraining.com/"),
    ("The Training Room", "Strength gym", "691A Somerville Ave, Somerville", "somerville", "https://www.thetrainingroomboston.com/"),
    ("Bru Barbell", "Strength gym", "35 Prospect St, Somerville", "somerville", "https://brubarbell.com/"),
)


# --- small helpers ---------------------------------------------------------------------------------------------

def class_type(title, native="", default=OTHER):
    """The TYPES name for a class, from the studio's own name for the kind of class, then from its title: "Hip Hop Thursday" is an HB Cycle ride."""
    for text in (native, title):
        for t, rx in _TYPES:
            if rx.search(text or ""):
                return t
    return default


def _word(m):
    w = m.group(0)
    if w in _KEEP_CAPS:
        return w
    return w.lower() if w.lower() in _SMALL and m.start() else w[0] + w[1:].lower()


def tidy(title, native=""):
    """A class's name for a listing. Shouting is toned down ("SCULPT (INFRARED HEAT)"), and a themed one says what it is:
    "NOAH KAHAN VS JOHN SUMMIT" of type "HB CYCLE" is "Noah Kahan vs John Summit (HB Cycle)"."""
    def calm(s):
        s = re.sub(r"\s+", " ", html.unescape(s or "")).strip(" -–—")
        letters = re.sub(r"[^A-Za-z]", "", s)
        return re.sub(r"[A-Za-z][A-Za-z&'’]*", _word, s) if len(letters) > 2 and letters.isupper() else s

    name, kind = calm(title), calm(native).split(":")[0]
    if kind and class_type(name, default="") != class_type(kind, default="") and kind.lower() not in name.lower():
        name = f"{name} ({kind})"
    return name[:120]


def who(name):
    """An instructor as studios print them: first name and initial."""
    parts = re.sub(r"\s+", " ", (name or "")).strip().split(" ")
    if not parts[0] or re.match(r"(?i)n/?a$|tba|staff|instructor", parts[0]):
        return ""
    first = parts[0].title() if parts[0].isupper() and len(parts[0]) > 2 else parts[0]
    return f"{first} {parts[-1][0].upper()}" if len(parts) > 1 and parts[-1][:1].isalpha() else first


def _utc(text, local=False):
    """An ISO time as UTC text. local: the studio's clock, whatever the text says ("...Z" on exhale's page is Boston time)."""
    from scrapers import EASTERN
    dt = datetime.fromisoformat(re.sub(r"\.\d+", "", text).replace("Z", "+00:00"))
    if local or dt.tzinfo is None:
        dt = dt.replace(tzinfo=EASTERN)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def near(lat, lng):
    dy = (float(lat) - _CENTER[0]) * 111.0
    dx = (float(lng) - _CENTER[1]) * 111.0 * math.cos(math.radians(_CENTER[0]))
    return math.hypot(dx, dy) <= NEAR_KM


def row(start, minutes, title, native="", default=OTHER, instructor="", link=""):
    """One class, or None when it isn't one anyone can join."""
    if _SKIP.search(f"{title} {native}") or not (title or "").strip():
        return None
    return [start, int(minutes or 0), tidy(title, native), class_type(title, native, default), who(instructor), link or ""]


def studio(name, brand, kind, address, city, lat, lng, url, classes):
    from venue_pages import venue_slug
    seen, out = set(), []
    for c in sorted((c for c in classes if c), key=lambda c: (c[0], c[2])):
        if tuple(c[:3]) not in seen:
            seen.add(tuple(c[:3]))
            out.append(c)
    return venue_slug(name), {"name": name, "brand": brand, "kind": kind, "address": address, "city": city, "lat": round(float(lat), 5),
                              "lng": round(float(lng), 5), "url": url, "classes": out}


def city_key(city, address=""):
    c = f"{city} {address}".lower()
    return next((k for k in ("somerville", "cambridge") if k in (city or "").lower()), "boston" if re.search(
        r"\bboston\b|charlestown|dorchester|brighton|allston|jamaica plain|roxbury|east boston|south boston", c) else "other")


def _get(url, headers=None, **kw):
    from scrapers import _SESSION, UA_CHROME
    r = _SESSION.get(url, headers={"User-Agent": UA_CHROME, "Accept": "application/json, text/html;q=0.9", **(headers or {})}, timeout=25, **kw)
    r.raise_for_status()
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    return r


# --- the readers: each returns {slug: studio}, and raises when a page isn't what it was ------------------------------

def mariana_classes(rows, default):
    out = []
    for x in rows:
        if x.get("is_cancelled") or (x.get("class_type") or {}).get("is_live_stream"):
            continue
        t = x.get("class_type") or {}
        staff = (x.get("instructors") or [{}])[0].get("name") or ""
        out.append(row(_utc(x["start_datetime"]), t.get("duration"), x.get("name") or "", t.get("name") or "", default, staff))
    return out


def read_mariana(tenant, brand, kind, default, book, today):
    base = f"https://{tenant}.marianatek.com/api/customer/v1/"
    out = {}
    for loc in _get(base + "locations?page_size=200").json()["results"]:
        lat, lng = loc.get("latitude"), loc.get("longitude")
        if not (lat and lng and loc.get("listed", True)) or not near(lat, lng) or re.search(r"(?i)virtual|online", loc["name"]):
            continue
        url = f"{base}classes?min_start_date={today}&max_start_date={today + timedelta(days=DAYS - 1)}&location={loc['id']}&page_size=500"
        rows = []
        while url and len(rows) < 2000:
            page = _get(url).json()
            rows += page["results"]
            url = page.get("next")
        place = re.sub(r"^(.*) \(Southie\)$", r"South Boston (\1)", loc["name"])
        town = loc.get("city") or ""
        link = book if isinstance(book, str) else f"https://www.thehandlebarstudios.com/schedule/{book[loc['name']]}" if loc["name"] in book else "https://www.thehandlebarstudios.com/schedule"
        slug, s = studio(f"{brand} – {place}", brand, kind, ", ".join(x for x in (loc.get("address_line_one"), town) if x),
                         city_key(town, place), lat, lng, link, mariana_classes(rows, default))
        if s["classes"]:   # a location that's closed or not open yet has none
            out[slug] = s
    if not out:
        raise RuntimeError("no classes at any location")
    return out


def read_xponential(host, brand_id, brand, kind, default, today):
    out = {}
    for loc in _get(f"https://{host}/api/brands/{brand_id}/locations").json()["locations"]:
        if loc.get("state") != "MA" or loc.get("open_status") != "open" or not loc.get("lat") or not near(loc["lat"], loc["lng"]):
            continue
        rows = _get(f"https://{host}/api/v2/locations/{loc['id']}/schedule_entries").json()["schedule_entries"]
        classes = [row(_utc(x["starts_at"]), _minutes(x["starts_at"], x["ends_at"]), x["title"], "", default, (x.get("instructor") or {}).get("name") or "",
                       x.get("booking_url")) for x in rows if x.get("location_type", "physical") == "physical"]
        street = re.sub(rf",\s*{re.escape(loc['city'])}$", "", loc["address"].strip())
        slug, s = studio(f"{brand} – {loc['name']}", brand, kind, f"{street}, {loc['city']}", city_key(loc["city"]), loc["lat"], loc["lng"],
                         (loc.get("site_url") or "").split("?")[0].replace("http://", "https://"), classes)
        out[slug] = s
    if not any(s["classes"] for s in out.values()):
        raise RuntimeError("no classes at any location")
    return out


def _minutes(a, b):
    f = datetime.fromisoformat
    return round((f(re.sub(r"\.\d+", "", b).replace("Z", "+00:00")) - f(re.sub(r"\.\d+", "", a).replace("Z", "+00:00"))).total_seconds() / 60)


def flight(page):
    """The data a Next.js page carries for its script, with its "$41" references kept: (text, {id: value})."""
    text = "".join(json.loads(f'"{x}"') for x in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', page))
    refs = {}
    for m in re.finditer(r"(?:^|\n)([0-9a-f]+):([\[{].*)", text):
        try:
            refs[m.group(1)] = json.loads(m.group(2))
        except ValueError:
            pass
    return text, refs


def parse_branded(page):
    """A Mindbody "branded web" schedule: its classes, each with its location looked up. A week of them."""
    text, refs = flight(page)
    at = text.find('"initialClasses":')
    if at < 0:
        raise RuntimeError("no classes in the Mindbody page")
    rows = json.JSONDecoder().raw_decode(text, at + len('"initialClasses":'))[0]["classes"]

    def look(v):
        if isinstance(v, str) and v.startswith("$"):
            if v[1:] in refs:
                return refs[v[1:]]
            m = re.fullmatch(r"\$[0-9a-f]+(?::props:.*)?:initialClasses:classes:(\d+):location", v)   # "the same as class 0's"
            return look(rows[int(m.group(1))]["location"]) if m else None
        return v

    return [{**x, "location": look(x.get("location"))} for x in rows if not x.get("cancelled")]


def branded_rows(rows, default):
    def lead(x):   # a list of people, or of references to them we don't follow
        first = next(iter(x["staff"]), None) if isinstance(x.get("staff"), list) else None
        return (first.get("displayLabel") or "") if isinstance(first, dict) else ""
    return [row(_utc(x["startDateTime"]), x.get("duration"), x["name"], "", default, lead(x)) for x in rows]


BRANDED = "https://brandedweb-next.mindbodyonline.com/components/widgets/schedules/view/%s/schedule"


def read_down_under(places, today):
    by = {}
    for x in parse_branded(_get(BRANDED % DOWN_UNDER).text):
        by.setdefault((x.get("location") or {}).get("name") or "", []).append(x)
    out = {}
    for label, rows in by.items():
        spot = places.get(label)
        if spot:
            slug, s = studio(f"Down Under School of Yoga – {spot[0]}", "Down Under School of Yoga", "Yoga studio", spot[1], spot[2], *spot[3],
                             "https://downunderyoga.com/full-schedule", branded_rows(rows, "yoga class"))
            out[slug] = s
        elif label:
            print(f"  Down Under: no address for {label!r}, left out")
    if not out:
        raise RuntimeError("none of Down Under's studios are in its schedule")
    return out


def parse_healcode(markup, default):
    """Mindbody's older schedule widget: a block of HTML per class."""
    from bs4 import BeautifulSoup
    out = []
    for s in BeautifulSoup(markup, "html.parser").select(".bw-session"):
        a, b = s.select_one("time.hc_starttime"), s.select_one("time.hc_endtime")
        name = s.select_one(".bw-session__name")
        # Every class has a hidden "Cancelled" label; "is-cancelled" on or around the block says it's meant
        if not (a and name) or s.find_parent(class_="is-cancelled") or "is-cancelled" in (s.get("class") or []):
            continue
        native = name.select_one(".bw-session__type")
        kind = native.extract().get_text(" ", strip=True).strip(" -") if native else ""
        staff = s.select_one(".bw-session__staff")
        title = re.sub(r"(?i)^studio-\w+:\s*", "", name.get_text(" ", strip=True))
        r = row(_utc(a["datetime"]), _minutes(a["datetime"], b["datetime"]) if b else 0, title, "", class_type(kind, default=default), staff.get_text(" ", strip=True) if staff else "")
        out.append(r)
    return out


def read_single(name, kind, default, address, city, ll, url, reader, key, today):
    if reader == "branded":
        classes = branded_rows(parse_branded(_get(BRANDED % key).text), default)
    elif reader == "healcode":
        classes = []
        for week in range(0, DAYS, 7):
            data = _get(f"https://widgets.mindbodyonline.com/widgets/schedules/{key}/load_markup", params={"options[start_date]": str(today + timedelta(days=week))}).json()
            classes += parse_healcode(data["class_sessions"], default)
    else:
        m = re.search(r"window\.__CLS__\s*=\s*", page := _get(url).text)
        if not m:
            raise RuntimeError("no classes in exhale's page")
        week = json.JSONDecoder().raw_decode(page, m.end())[0]["week"]["classes"]
        classes = [row(_utc(x["start"], local=True), x.get("minutes"), x["name"], "", default, x.get("instructor") or "") for x in week]
    if not any(classes):   # they all have some every week: none means the page changed
        raise RuntimeError("no classes in the schedule")
    slug, s = studio(name, name, kind, address, city, *ll, url, classes)
    return {slug: s}


# --- reading them all -------------------------------------------------------------------------------------------

def _all_of(kind, rows):
    """The rows as one kind of class: a brand that does one thing gives its classes names that sound like others."""
    return [r and [*r[:3], kind, *r[4:]] for r in rows]


def _some(out):
    if not any(s["classes"] for s in out.values()):
        raise RuntimeError("no classes at any location")
    return out


def corepower_rows(sessions):
    # "C2 - CorePower Yoga 2": the first part is their own short name for it
    return [row(_utc(x["start_time_utc"] + "Z"), _minutes(x["start_time"], x["end_time"]), re.sub(r"^[A-Z0-9]{1,5} - ", "", x["name"]), "", "yoga class")
            for x in sessions if not x.get("is_virtual_class")]


def read_corepower(today):
    out = {}
    for place, address, city, ll, page, center in COREPOWER:
        rows = []
        for n in range(1, 8):
            page_ = _get(f"https://api2.corepoweryoga.com/zenoti/classes/sessions?center_id={center}&start_date={today}&end_date={today + timedelta(days=DAYS - 1)}T23:59:00"
                       f"&size=100&page={n}&show_in_catalog=1").json()
            got = page_["sessions"] if (page_.get("error") or {}).get("code") != 404 else []   # 404: this studio has none
            rows += got
            if len(got) < 100:
                break
        # One with no classes stays: South Boston was about to open in December 2026
        slug, s = studio(f"CorePower Yoga – {place}", "CorePower Yoga", "Yoga studio", address, city, *ll, f"https://www.corepoweryoga.com/yoga-studios/ma/boston/{page}", corepower_rows(rows))
        out[slug] = s
    return _some(out)


def solidcore_rows(classes):
    return _all_of("pilates class", [row(_utc(x["startTimeUtc"]), _minutes(x["startTime"], x["endTime"]), re.sub(r"^Studio \d+ \| ", "", x["className"]), "", "pilates class",
                                         (x.get("staff") or {}).get("displayName") or "") for x in classes if x.get("active", True) and not x.get("isCanceled")])


def read_solidcore(today):
    out = {}
    for place, address, city, ll, page, number in SOLIDCORE:
        rows = _get(f"https://prod-ecs.api.bluespringhq.com/class?siteId=458110&startDateTime={today}&endDateTime={today + timedelta(days=DAYS - 1)}&locationIds={number}&version=2").json()["classes"]
        slug, s = studio(f"[solidcore] – {place}", "[solidcore]", "Reformer strength studio", address, city, *ll, f"https://solidcore.co/studios/{page}", solidcore_rows(rows))
        out[slug] = s
    return _some(out)


def soulcycle_rows(page, today):
    from bs4 import BeautifulSoup
    rows = []
    for x in BeautifulSoup(page, "html.parser").select(".session[data-class-id]"):
        mark = x.select_one("[data-class-time]")
        if not mark or mark["data-class-time"][:10] < str(today):
            continue
        name = mark.get("data-class-type") or "SoulCycle"
        length = re.search(r"\b(\d{2}) ?min|\bsoul ?(\d{2})\b", name, re.I)
        rows.append(row(_utc(mark["data-class-time"].replace(" ", "T")), int(next(filter(None, length.groups()))) if length else 45, name, "", "cycling class", mark.get("data-instructor-nickname") or ""))
    return _all_of("cycling class", rows)


def read_soulcycle(today):
    out = {}
    for place, address, city, ll, page, number in SOULCYCLE:
        rows = soulcycle_rows(_get(f"https://www.soul-cycle.com/find-a-class/studio/{number}/").text, today)
        slug, s = studio(f"SoulCycle – {place}", "SoulCycle", "Cycling studio", address, city, *ll, f"https://www.soul-cycle.com/studios/{page}/", rows)
        out[slug] = s
    return _some(out)


def walla_rows(records, default):
    return [row(_utc(x["start_time"]), x.get("duration_mins"), x.get("display_name") or x["name"], "", default,
                f'{re.sub(r"[(].*", "", (x.get("staff") or {}).get("first_name") or "").strip()} {(x.get("staff") or {}).get("last_name") or ""}'.strip())
            for x in records if x.get("active", True) and x.get("is_public", True) and x.get("available_in_person", True)]


def read_walla(brand, kind, default, widget, book, today):
    def get(what):
        rows = []
        for n in range(1, 12):
            page = _get(f"https://api.hellowalla.com/api/dingo/v1/{what}&per_page=100&page={n}", headers={"Integration-Id": widget, "HTTP-JWT-AUD": "widget"}).json()
            rows += page["records"]
            if n >= page["total_pages"]:
                break
        return rows
    classes = get(f"class_instances?sort=class_instances.start_time:asc&active=both&start_time=between%7C{today}T05:00:00.000Z%7C{today + timedelta(days=DAYS)}T04:59:59.999Z")
    out = {}
    for loc in get("locations?sort=name:asc"):
        a = loc["address"]
        if not a.get("latitude") or not near(a["latitude"], a["longitude"]):
            continue
        place = loc["name"].replace(brand, "").strip()
        slug, s = studio(f"{brand} – {place}", brand, kind, f"{a['address_1']}, {a['city_town']}", city_key(a["city_town"]), a["latitude"], a["longitude"], book,
                         walla_rows([c for c in classes if c["course"]["location"]["id"] == loc["id"]], default))
        out[slug] = s
    return _some(out)


def sources():
    """[(name, reader)]: a reader takes today's date and returns {slug: studio}."""
    out = [(brand, lambda today, a=(tenant, brand, kind, default, book): read_mariana(*a, today)) for tenant, brand, kind, default, book in MARIANA]
    out += [(brand, lambda today, a=(host, bid, brand, kind, default): read_xponential(*a, today)) for host, bid, brand, kind, default in XPONENTIAL]
    out += [("CorePower Yoga", read_corepower), ("[solidcore]", read_solidcore), ("SoulCycle", read_soulcycle)]
    out += [(w[0], lambda today, a=w: read_walla(*a, today)) for w in WALLA]
    out += [(s[0], lambda today, a=s: read_single(*a, today)) for s in SINGLES]
    return [*out, ("Down Under School of Yoga", lambda today: read_down_under(DOWN_UNDER_PLACES, today))]


def load(path=DATA):
    """The saved studios, {slug: studio}. A missing or broken file: none.

    The file lives on the `data` branch beside events.json (this repo is public). A checkout without its own copy, like the Mac's deploy
    folder, reads the branch as last fetched."""
    try:
        if path == DATA and not os.path.exists(path):
            text = subprocess.run(["git", "show", "origin/data:studio_classes.json"], cwd=os.path.dirname(DATA), capture_output=True, text=True, timeout=20).stdout
        else:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        return json.loads(text)["studios"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return {}


def update(old, now, readers=None):
    """({slug: studio}, [what went wrong]). A brand that can't be read, and a location missing from its brand's list, keep what
    we had for KEEP_DAYS: a schedule is published weeks ahead, so it's still right."""
    from scrapers import EASTERN
    readers = sources() if readers is None else readers
    today, stamp = now.astimezone(EASTERN).date(), now.strftime("%Y-%m-%d")

    def one(job):
        try:
            return job[0], job[1](today), None
        except Exception as exc:  # noqa: BLE001 - one studio's trouble never stops the others
            return job[0], {}, f"{job[0]}: {type(exc).__name__}: {str(exc)[:160]}"

    new, problems = {}, []
    with ThreadPoolExecutor(8) as pool:
        for _name, found, problem in pool.map(one, readers):
            new.update({slug: {**s, "read": stamp} for slug, s in found.items()})
            if problem:
                problems.append(problem)
    oldest = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for slug, s in old.items():
        if slug not in new and s.get("read", "") >= oldest:
            new[slug] = s
    return dict(sorted(new.items())), problems


def save(studios, now, path=DATA):
    lines = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}" for k, v in studios.items())
    with open(path, "w", encoding="utf-8") as f:   # a line per studio, so a day's changes are easy to read
        f.write(f'{{"read":{json.dumps(now.isoformat(timespec="minutes"))},"studios":{{\n{lines}\n}}}}\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read the studios' class schedules into studio_classes.json")
    ap.add_argument("--only", help="read just the sources whose name matches this pattern, and keep the rest as saved")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    readers = [r for r in sources() if not args.only or re.search(args.only, r[0], re.I)]
    studios, problems = update(load(), now, readers)
    if studios:
        save(studios, now)
    brands = Counter()
    for s in studios.values():
        brands[s["brand"]] += len(s["classes"])
    print(f"{len(studios)} studios, {sum(brands.values()):,} classes: " + ", ".join(f"{b} {n}" for b, n in brands.most_common()))
    for p in problems:
        print(f"::warning::studio classes: {p}")
    return 0 if studios else 1


if __name__ == "__main__":
    sys.exit(main())
