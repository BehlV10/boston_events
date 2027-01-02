"""/new-years-eve/: what's on for New Year's Eve, sorted into a few kinds of night, with a short list of picks on top.

The same file in nyc_events and boston_events (CITIES below); each site puts its own header around body_html().
The address has no year, so it keeps its links from one year to the next; the title names the year.

- Picks are the hand picks in highlights.json for December 31, plus MUST_HAVES: the big public events, which an
  aggregator's copy may list under another name.
- Listings are Dec 31 events that name the night, and the evening's music, comedy, theater and games. Regular film
  showtimes, classes and services are left out, and so is anything sold out.
- Getting around (TIPS) is typed in by hand per year from official pages. A year without tips shows only links.
"""
import json
import re
from datetime import date, datetime, timedelta
from html import escape

SLUG = "new-years-eve"
MIN_LISTINGS = 12          # fewer: the page stays up but is kept out of search
SHOWN = 24                 # listings showing at first, and how many "Show more" adds
JAN1_SHOWN = 12
PICKS_MAX = 14
SEASON_STARTS = (12, 10)   # up, and linked from the home page, from here to January 1; then away_html

CITIES = {
    "nyc": {
        "place": "NYC", "where": "New York City", "areas": (
            ("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("queens", "Queens"), ("bronx", "The Bronx"), ("staten_island", "Staten Island")),
        "other": "",   # outside the five boroughs: left out
    },
    "boston": {
        "place": "Boston", "where": "Boston, Cambridge & Somerville", "areas": (
            ("boston", "Boston"), ("cambridge", "Cambridge"), ("somerville", "Somerville")),
        "other": "Elsewhere nearby",
    },
}

# year -> [(title pattern, venue pattern, why go)]. Shown first among the picks when a listing matches.
MUST_HAVES = {
    "nyc": {2026: [
        (r"new year.*(?:fireworks|celebration).*prospect park", r"grand army|prospect park",
         "Brooklyn's free fireworks at Grand Army Plaza: live music from 10 PM, fireworks at midnight."),
        (r"sandy spectacular", r"joe.?s pub", "Closing night of Sandra Bernhard's holiday run: comedy, stories and live music."),
    ]},
    "boston": {2026: [
        (r"first night boston", r"city hall|copley|^boston$",
         "Boston's free citywide New Year's Eve, now 50 years old: ice sculptures, live stages, a 6 PM procession, and fireworks at 7 PM and midnight."),
    ]},
}

# year -> (checked on, [(heading, text, link, link label)])
TIPS = {
    "nyc": {2026: (date(2026, 12, 26), [
        ("Subway", "Extra late-evening and overnight trains on the {1 2 3 4 5 6 7 C D G L N Q R} lines. The 42 St Shuttle {S} runs all night.",
         "https://www.mta.info/", "Live service at mta.info"),
        ("Trains out of the city", "The LIRR adds seven trains back to Long Island after midnight. Metro-North leaves about every 30 to 40 minutes until 3 AM, then hourly until about 5:30 AM.",
         "https://www.timeout.com/newyork/news/the-mta-is-rolling-out-transit-holiday-schedules-starting-today-with-extra-late-night-trains-for-nye-122426", "The MTA's holiday plan, via Time Out"),
        ("Times Square", "The ball drops at midnight. Check the organizers' page for this year's entry rules before you go.",
         "https://www.timessquarenyc.org/nye", "Times Square Alliance"),
        ("Free fireworks", "Prospect Park's are at Grand Army Plaza: music from 10 PM, fireworks at midnight. Free, and the park asks you to RSVP.",
         "https://www.prospectpark.org/new-years-eve-fireworks-in-prospect-park/", "Prospect Park Alliance"),
        ("New Year's Day", "Subways and buses run on a Sunday schedule.", "https://www.mta.info/", "mta.info"),
    ])},
    "boston": {2026: (date(2026, 12, 26), [
        ("Free T from 8 PM", "Subway, bus, ferry and The RIDE are free from 8 PM. So are Commuter Rail trains to or from North and South Station.",
         "https://www.mbta.com/holidays", "MBTA holiday schedule"),
        ("Last trains", "The {Red Orange Blue Green} lines run later than usual, with last trips between about 1:45 and 2:35 AM depending on the line. Most last Commuter Rail trains leave between 12:35 and 12:55 AM.",
         "https://www.mbta.com/holidays", "Times by line"),
        ("First Night", "The procession leaves Copley Square at 6 PM. Fireworks are over Boston Common at 7 PM and Boston Harbor at midnight.",
         "https://firstnightboston2027.sched.com/", "Full First Night schedule"),
        ("New Year's Day", "Subway and bus run a Sunday schedule with Friday's late-night hours, Commuter Rail a weekend schedule. No ferries.",
         "https://www.mbta.com/holidays", "MBTA holiday schedule"),
    ])},
}
LINKS = {
    "nyc": (("https://www.timessquarenyc.org/nye", "Times Square Alliance"), ("https://www.mta.info/", "MTA"), ("https://www.prospectpark.org/", "Prospect Park Alliance")),
    "boston": (("https://www.firstnightboston.org/", "First Night Boston"), ("https://www.mbta.com/holidays", "MBTA holiday schedule")),
}

SECTIONS = (
    ("public", "Fireworks & First Night", "Fireworks & public celebrations"),
    ("dance", "Dance parties", "Dance parties & club nights"),
    ("shows", "Music & shows", "Concerts, comedy & shows"),
    ("dinner", "Dinners & cruises", "Dinners & cruises"),
    ("kids", "With kids", "With kids"),
    ("quiet", "Quiet & sober", "Quiet & alcohol-free"),
    ("games", "Games & offbeat", "Games, skating & something different"),
    ("bars", "Bars & parties", "Bar, rooftop & house parties"),
)

# What names the night. "New Year's Day" alone is the next day's.
_NYE = re.compile(r"(?i)\bn\.?y\.?e\b|\bnye ?'?\d\d|new year(?:'?s)?\b(?!'?s? day)|\bnew years\b(?! day)|count ?down|ball drop|first night|noon year|happy (?:noon|new)")
_YEAR_AHEAD = re.compile(r"\b20\d\d\b")
_FIREWORKS = re.compile(r"(?i)\bfirst night\b|\bfireworks\b|ice sculpture|new year.{0,30}celebration in .{0,30}park\b|midnight run\b")
_PRIVATE = re.compile(r"(?i)cruise|yacht|aboard|dinner|paint|rooftop|open bar|\bparty\b|duchess|vip\b")
_KIDS = re.compile(r"(?i)\bkids?\b|\bfamil(?:y|ies)\b|\bchildren'?s?\b|noon (?:year|countdown)|toddler|storytime|\bteens?\b")
_QUIET = re.compile(r"(?i)alcohol[- ]free|\bsober\b|booze[- ]free|tea ?(?:house|gather|ceremony)|sound bath|meditat|\byoga\b|\bvigil\b|watch ?night|(?:midnight|holy|evening|eve) mass\b|worship|"
                    r"organ (?:concert|recital)|breathwork|cacao|silent (?:retreat|book)|\bzen\b(?=.*(?:center|temple))|contemplat|labyrinth")
_CRUISE = re.compile(r"(?i)\bcruise|\byacht\b|\bboat\b|\baboard\b|\bschooner\b")
_DINNER = re.compile(r"(?i)\bdinner|prix[- ]fixe|tasting menu|\bfeast\b|\bseating\b|omakase|\bsupper\b|\bbrunch\b|course (?:meal|menu)")
_DANCE = re.compile(r"(?i)\bdjs?\b|\bdance\b|\brave\b|techno|\bhouse music\b|disco|afrobeat|amapiano|dancehall|\bsoca\b|reggaeton|\blatin\b|salsa|bachata|hip[- ]?hop|bollywood")
_BOAT_PLACE = re.compile(r"(?i)\bpier\b|yacht|marina|\bboat\b|wharf|harbor|cruise")
_ADULT = re.compile(r"(?i)\b(?:bar|pub) crawl|\bcrawl\b|slot play|casino")
_MAKING = re.compile(r"(?i)candle|paint|pottery|workshop|\bcrafts?\b|-making|making (?:class|workshop)|vision board")
_SHOW_ROOM = re.compile(r"(?i)joe's pub|theat(?:er|re)|\bhall\b|comedy|playhouse|opera|cabaret")
_OFFBEAT = re.compile(r"(?i)skat(?:e|ing)|bowling|arcade|board ?game|trivia|karaoke|\bhike\b|\brun\b|speed dating|singles|puzzle|bingo|chess")
_BAR_PARTY = re.compile(r"(?i)\bat the gallery\b|time out market|game on!|\bkitchen & tap\b|\bparty\b")
_SKIP = re.compile(r"(?i)\bfree mbta\b|\bbars that\b|\bclosed\b|closing early|holiday hours|open(?:ing)? hours|gift card|\bparking\b|hotel package|room package|medical unit|vaccin|blood drive|office hours|"
                   r"\bbible study\b|\bAA meeting\b|soccer|lap swim|open gym|\bcoat check\b|add[- ]on|tax credit|open call|\bcamping\b")
_SKIP_CATS = {"services", "dance class", "deals", "tech", "markets"}
_SHOW_CATS = {"music", "classical", "comedy", "theater", "stage", "dance", "film", "jazz"}
_CLUB_CATS = {"clubbing", "nightlife"}
_PARTYISH = {"dance", "bars", "dinner"}


def _plain(s):
    return re.sub(r"\s+", " ", (s or "").replace("’", "'").replace("‘", "'").replace("ʼ", "'")).strip()


def eve_for(today):
    """The New Year's Eve this page is about: the one just past on January 1, then the next."""
    return date(today.year - 1, 12, 31) if (today.month, today.day) == (1, 1) else date(today.year, 12, 31)


def in_season(today):
    """When the menus and the home page link here."""
    return (today.month, today.day) >= SEASON_STARTS or (today.month, today.day) == (1, 1)


def away_html(site_url):
    """What the address holds out of season: a page that sends visitors on to the home page, kept out of search."""
    home = escape(site_url.rstrip("/") + "/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>New Year's Eve</title>
<meta name="robots" content="noindex, follow">
<meta http-equiv="refresh" content="0; url=../">
<link rel="canonical" href="{home}">
</head>
<body><p>Our New Year's Eve page is back in December. <a href="../">See what's on now</a>.</p></body>
</html>
"""


def names_the_night(e):
    return bool(_NYE.search(_plain(e.get("name"))))


def belongs(e, eve):
    """On the Dec 31 list: names the night, or an evening show or party on it. After midnight counts until 5 AM."""
    t = e.get("_time")
    name = _plain(e.get("name"))
    cat = (e.get("category") or "").lower()
    if not isinstance(t, datetime) or not name or _SKIP.search(name) or cat in _SKIP_CATS:
        return False
    named = names_the_night(e) or (t.hour >= 17 and str(eve.year + 1) in _YEAR_AHEAD.findall(name))
    if t.date() == eve + timedelta(days=1):
        return t.hour < 5 and (named or cat in _CLUB_CATS)
    if t.date() != eve or e.get("film_only"):
        return False
    return named or bool(_FIREWORKS.search(name)) or (t.hour >= 18 and cat in (_SHOW_CATS - {"film"} | _CLUB_CATS | {"party"}))


def section_of(e):
    name, cat = _plain(e.get("name")), (e.get("category") or "").lower()
    venue = _plain(e.get("venue"))
    if _FIREWORKS.search(name) and not _PRIVATE.search(f"{name} {venue}"):
        return "public"
    if _CRUISE.search(name) or (cat == "cruises" and _BOAT_PLACE.search(venue)):
        return "dinner"
    if _QUIET.search(name):
        return "quiet"
    if _ADULT.search(name):
        return "bars"
    kids_named = _KIDS.search(name) and not re.search(r"(?i)black tie|\b(?:18|21) ?\+", name)
    late = isinstance(e.get("_time"), datetime) and e["_time"].hour >= 19   # venues file grown-up evening parties as family
    if kids_named or (not late and (cat == "family" or re.search(r"(?i)children'?s museum", venue))):
        return "kids"
    if _MAKING.search(name):
        return "games"
    if cat in _CLUB_CATS:
        return "dance"
    if cat == "community" and _SHOW_ROOM.search(venue):
        return "shows"
    if cat in _SHOW_CATS and not re.search(r"(?i)\bdjs?\b|dance party|open bar", name):
        return "shows"
    if cat == "food" or _DINNER.search(name):
        return "dinner"
    if (cat in ("gaming", "sports", "outdoors", "fitness", "art", "books", "talks") and not _BAR_PARTY.search(f"{name} {venue}")) or _OFFBEAT.search(name):
        return "games"
    if _DANCE.search(name):
        return "dance"
    return "bars"


def low_price(e, is_free):
    """0 for free, the lowest dollar price, or None when the source gives none."""
    if is_free(e):
        return 0
    found = [float(x.replace(",", "")) for x in re.findall(r"\$\s*(\d[\d,]*(?:\.\d+)?)", str(e.get("price") or ""))]
    return min(found) if found else None


def price_text(e, low):
    if low is None:
        return ""
    if low == 0:
        return "Free"
    text = f"${low:,.0f}" if low == int(low) else f"${low:,.2f}"
    many = re.search(r"[+–-]|from", str(e.get("price") or ""), re.I)
    return text + ("+" if many else "")


def clock(t):
    if (t.hour, t.minute) == (0, 0):   # a listing with a date and no time; midnight itself is January 1's
        return "Midnight" if (t.month, t.day) == (1, 1) else "Time TBA"
    return t.strftime("%-I:%M %p").replace(":00", "")


def _venue_key(e):
    return re.sub(r"^the |[^a-z0-9]+", "", re.split(r"[(,]| - ", _plain(e.get("venue")).lower())[0])


def merge(events):
    """One row for a show with an early and a late set, and for one party two sellers list. Input is best first."""
    from near_copies import near_identical
    out, at = [], {}
    for e in events:
        words = set(re.findall(r"[a-z0-9]+", _plain(e.get("venue")).lower()))
        title = re.sub(r"[^a-z0-9]+", "", _plain(e.get("name")).lower())
        for kept in at.setdefault(_venue_key(e), []):
            same = title == re.sub(r"[^a-z0-9]+", "", _plain(kept["e"].get("name")).lower())
            gap = abs((e["_time"] - kept["e"]["_time"]).total_seconds()) / 3600
            if same or (_venue_key(e) and gap <= 1 and kept["section"] in _PARTYISH and near_identical(e["name"], kept["e"]["name"], words)):
                if same and e["_time"] not in kept["times"]:
                    kept["times"].append(e["_time"])
                break
        else:
            row = {"e": e, "times": [e["_time"]], "section": section_of(e)}
            at[_venue_key(e)].append(row)
            out.append(row)
    for row in out:
        row["times"].sort()
    return out


def _area_in_words(e, cfg):
    """The borough or city its own address ends with, which beats a map pin that landed elsewhere."""
    if cfg["place"] == "NYC" and "times square" in _plain(e.get("venue")).lower():
        return "manhattan"
    m = re.search(r"(?i)\b(" + "|".join(k.replace("_", " ") for k, _l in cfg["areas"]) + r"), (?:NY|MA)\b[^A-Za-z]*(?:USA|United States)?\W*$", _plain(e.get("address")))
    return m.group(1).lower().replace(" ", "_") if m else None


def must_have(e, city, eve):
    for i, (title, venue, note) in enumerate(MUST_HAVES.get(city, {}).get(eve.year, ())):
        if re.search(title, _plain(e.get("name")), re.I) and re.search(venue, _plain(e.get("venue")), re.I):
            return i, note
    return None


def build(dated, city, today, *, highlight_of, is_free, area_of, sold_out, star=lambda e: ""):
    """{"eve", "picks", "rows", "sections": {key: rows}, "jan1", "total", ...}; star(e) is the site's save button. dated: [(day, events)], as the site's own pages get them."""
    cfg = CITIES[city]
    eve = eve_for(today)
    areas = {k for k, _l in cfg["areas"]}
    near = [e for d, evs in dated if eve <= d <= eve + timedelta(days=1) for e in evs if isinstance(e.get("_time"), datetime)]

    if any("_rank" not in e for e in near):
        import event_rank
        event_rank.tag([(d, evs) for d, evs in dated if eve <= d <= eve + timedelta(days=1)])

    def keep(e):
        if sold_out(e):
            return False
        words, pinned = _area_in_words(e, cfg), area_of(e)
        area = words or pinned
        e["_nye_moved"] = bool(words and pinned and words != pinned)
        e["_nye_area"] = area if area in areas else "other"
        return bool(cfg["other"]) or area in areas

    def pick_of(e):
        """(order, note) for a hand pick: an entry for this one night, or for an event that names it."""
        must = must_have(e, city, eve)
        if must:
            return must
        hl = highlight_of({**e, "name": _plain(e.get("name")), "venue": _plain(e.get("venue"))}) or highlight_of(e)
        if not hl or hl.get("auto") or not hl.get("note"):
            return None
        one_night = hl.get("start_date") == hl.get("expires") == e["_time"].date().isoformat()
        return (50, hl["note"]) if one_night or names_the_night(e) else None

    def ranked(events):
        for e in events:
            e["_nye_pick"] = pick_of(e)
        return sorted(events, key=lambda e: (e["_nye_pick"] is None, (e["_nye_pick"] or (0,))[0], not names_the_night(e), -e.get("_rank", 0), e["_time"], e.get("name") or ""))

    rows = merge(ranked([e for e in near if (belongs(e, eve) or (e["_time"].date() == eve and pick_of(e))) and keep(e)]))
    seen, once = set(), []
    for r in rows:   # a must-have two calendars list at two addresses is one event
        order = (r["e"]["_nye_pick"] or (50,))[0]
        if order < 50 and order in seen:
            continue
        seen.add(order)
        once.append(r)
    rows = once
    picks = [r for r in rows if r["e"]["_nye_pick"]][:PICKS_MAX]
    picks.sort(key=lambda r: (r["e"]["_nye_pick"][0], r["times"][0]))
    sections = {k: [r for r in rows if r["section"] == k] for k, _s, _l in SECTIONS}
    day = [e for e in near if e["_time"].date() > eve and e["_time"].hour >= 5 and not e.get("film_only")
           and (e.get("category") or "").lower() not in _SKIP_CATS and not _SKIP.search(_plain(e.get("name")))]
    jan1 = [r for r in merge(ranked([e for e in day if pick_of(e) or re.search(r"(?i)new year'?s? ?day|polar (?:bear )?plunge|first day hike", _plain(e.get("name")))]
                                    if day else [])) if keep(r["e"])]
    jan1 = sorted(jan1[:JAN1_SHOWN], key=lambda r: r["times"][0])
    for r in rows + jan1:
        r["low"] = low_price(r["e"], is_free)
    return {"eve": eve, "city": city, "picks": picks, "rows": rows, "star": star, "sections": sections, "jan1": jan1, "total": len(rows), "after": today > eve}


# --- The page ------------------------------------------------------------------------------------------------
# Top to bottom: the city's own New Year's Eve art with a countdown, the picks as posters, then one list to browse by
# kind of night, hour, area and price (or on a map). A tap on a listing opens the site's details panel (event_panel.py).
KIND_COLOR = {"public": "#8a5a12", "dance": "#a3195b", "shows": "#b23a1e", "dinner": "#1f6b4f", "kids": "#1f5fae", "quiet": "#2c6470", "games": "#5b3fa8", "bars": "#94401a"}
LINE_COLOR = {"1": "#ee352e", "2": "#ee352e", "3": "#ee352e", "4": "#00933c", "5": "#00933c", "6": "#00933c", "7": "#b933ad", "C": "#0039a6", "D": "#ff6319",
              "G": "#6cbe45", "L": "#808183", "N": "#fccc0a", "Q": "#fccc0a", "R": "#fccc0a", "S": "#808183",
              "Red": "#da291c", "Orange": "#ed8b00", "Blue": "#003da5", "Green": "#00843d"}


def title(city, eve):
    return f"New Year's Eve {eve.year} in {CITIES[city]['place']}: Parties, Fireworks, Shows & Free Events"


def description(data):
    cfg = CITIES[data["city"]]
    return (f"What to do on New Year's Eve in {cfg['where']}: our picks, then {data['total']:,} parties, shows, dinners, kids' countdowns "
            "and free events by area, price and start time, plus late trains home.")


def thin(data):
    return data["total"] < MIN_LISTINGS and not data["after"]


def _href(e):
    url = (e.get("url") or "").strip()
    return url if re.match(r"https?://", url) else ""


def _name_html(e):
    url, name = _href(e), escape((e.get("name") or "").strip())
    return f'<a href="{escape(url)}" target="_blank" rel="noopener">{name}</a>' if url else name


def _place(e, labels):
    area = labels.get(e["_nye_area"], "") if e["_nye_area"] != "other" else ""
    venue = re.sub(r"(?i)\s*\((?:new york(?: city)?|brooklyn|manhattan|queens|bronx|staten island|boston|cambridge|somerville|nyc)(?:, (?:ny|ma))?\)$|\s*\(\d[^)]*\)?$", "", _plain(e.get("venue")))
    hood = _plain(e.get("neighborhood"))
    parts = [venue] + [p for p in (hood, area) if p and p.lower() not in venue.lower()]
    return " · ".join(dict.fromkeys(p for p in parts if p))


def _times(row):
    ts = list(dict.fromkeys(clock(t) for t in row["times"]))
    ts = [t for t in ts if t != "Time TBA"] or ts
    return ts[0] if len(ts) == 1 else f"{ts[0]} & {ts[1]}" if len(ts) == 2 else f"{ts[0]} + {len(ts) - 1} more"


def _picture(e):
    """The listing's picture at card size, or "": a site's stand-in logo is worse than our own poster."""
    url = (e.get("image") or e.get("page_image") or "").strip()
    if not re.match(r"https?://", url) or e.get("_nye_stock") or re.search(r"(?i)default|placeholder|no[-_]?image|logo|favicon|queue-cover|/api/og/|ImageServer|\.svg", url):
        return ""
    from exhibitions import card_image
    return card_image(url, 640)


def _media(row, small=False):
    """The picture, over a poster with the start time on it: what shows when there's no picture, or it doesn't load.
    small: carousel_images makes a small copy of it on the site (its class and shape are what that looks for)."""
    src, when = _picture(row["e"]), _times(row).split(" & ")[0].split(" + ")[0]
    m = re.match(r"([\d:]+) (AM|PM)$", when)
    poster = f'<b>{m.group(1)}</b><i>{m.group(2)}</i>' if m else f"<b>{'12' if when == 'Midnight' else 'NYE'}</b>" + ("<i>AM</i>" if when == "Midnight" else "")
    img = f'<img src="{escape(src)}" alt="" {"" if small else 'loading="lazy" '}decoding="async" referrerpolicy="no-referrer" onload="this.classList.add(\'in\')" onerror="this.remove()">' if src else ""
    hues = list(KIND_COLOR.values())
    kind = f'style="--k:{hues[sum(map(ord, _plain(row["e"].get("name")))) % len(hues)]}"'
    return f'<div class="{"ch-feat-media" if small else "ny-pic"}" {kind}>{img}<span class="ny-ph" aria-hidden="true">{poster}</span></div>'


def _attrs(row, eve):
    """What the page's script filters, sorts and maps by. Minutes count from midnight at the start of Dec 31."""
    e, start = row["e"], datetime(eve.year, eve.month, eve.day)
    mins = sorted({int((t.replace(tzinfo=None) - start).total_seconds() // 60) for t in row["times"] if clock(t) != "Time TBA"})
    first = next((t for t in row["times"] if clock(t) != "Time TBA"), None)
    out = {"k": row["section"], "a": e["_nye_area"], "p": "" if row["low"] is None else f"{row['low']:g}", "m": " ".join(map(str, mins)),
           "e": int(first.timestamp()) if first else "", "iso": row["times"][0].date().isoformat()}
    try:
        lat, lng = float(e.get("lat")), float(e.get("lng"))
        if lat and lng and not e.get("_nye_moved"):   # a pin its own address disagrees with is left off the map
            out["ll"] = f"{lat:.5f},{lng:.5f}"
    except (TypeError, ValueError):
        pass
    about = re.sub(r"<[^>]+>|\s+", " ", _plain(e.get("description"))).strip()
    if about:
        out["d"] = about if len(about) <= 180 else about[:180].rsplit(" ", 1)[0] + "…"
    return " ".join(f'data-{k}="{escape(str(v))}"' for k, v in out.items())


def _card_html(row, data, labels, hidden=False, badge=True):
    e, price = row["e"], price_text(row["e"], row["low"])
    tag = f'<span class="ny-price{" ny-free" if row["low"] == 0 else ""}">{escape(price)}</span>' if price else ""
    pick = '<span class="ny-pick">Our pick</span>' if badge and e["_nye_pick"] else ""
    return (f'<li class="ny-c" {_attrs(row, data["eve"])}{" hidden" if hidden else ""}>{_media(row)}{pick}{data["star"](e)}'
            f'<div class="ny-cb"><p class="ny-when"><span>{_times(row)}</span>{tag}</p><h3>{_name_html(e)}</h3><p class="ny-where">{escape(_place(e, labels))}</p></div></li>')


def _note(text):
    return re.sub(r"\*([^*]+)\*", r"<i>\1</i>", escape(text))


def _poster_html(row, data, labels, wide=False):
    e, price = row["e"], price_text(row["e"], row["low"])
    tag = f'<span class="ny-price{" ny-free" if row["low"] == 0 else ""}">{escape(price)}</span>' if price else ""
    return (f'<li class="ny-c ny-poster{" ny-wide" if wide else ""}" {_attrs(row, data["eve"])}><div class="ny-frame">{_media(row, small=True)}{data["star"](e)}'
            f'<div class="ny-over"><p class="ny-when"><span>{_times(row)}</span>{tag}</p><h3>{_name_html(e)}</h3><p class="ny-where">{escape(_place(e, labels))}</p></div></div>'
            f'<p class="ny-why">{_note(e["_nye_pick"][1])}</p></li>')


def _lines(text):
    """{1 2 3} in a tip is drawn as the lines' own signs."""
    def signs(m):
        return '<span class="ny-lines">' + "".join(
            f'<span class="ny-line{" ny-pill" if len(l) > 1 else ""}" style="background:{LINE_COLOR[l]};color:{"#111" if l in "NQR" else "#fff"}">{l}</span>' for l in m.group(1).split()) + "</span>"
    return re.sub(r"\{([^}]+)\}", signs, escape(text))


def tips_html(city, eve):
    got = TIPS.get(city, {}).get(eve.year)
    if not got:
        links = " · ".join(f'<a href="{escape(u)}" target="_blank" rel="noopener">{escape(l)}</a>' for u, l in LINKS[city])
        return f'<section class="ny-home" id="getting-around"><div class="ny-w"><h2>Getting home</h2><p class="ny-sub">Check these for this year\'s plans: {links}</p></div></section>'
    checked, tips = got
    items = "".join(f'<div><dt>{escape(h)}</dt><dd>{_lines(t)}</dd><dd class="ny-src"><a href="{escape(u)}" target="_blank" rel="noopener">{escape(l)}</a></dd></div>' for h, t, u, l in tips)
    return (f'<section class="ny-home" id="getting-around"><div class="ny-w"><h2>Getting home</h2><p class="ny-sub">Checked {checked.strftime("%B %-d, %Y")}. '
            f'Plans can change, so look again before you leave.</p><dl class="ny-board">{items}</dl></div></section>')


def _hero_html(city, heading, sub, kick="", extra=""):
    art = "../static/holidays/newyearseve"
    return (f'<section class="ny-hero"><picture><source media="(max-width:760px)" srcset="{art}_mobile.webp"><img src="{art}.webp" alt="" fetchpriority="high" onload="this.style.visibility=\'\'" onerror="this.style.visibility=\'hidden\'"></picture>'
            '<canvas id="ny-sky" aria-hidden="true"></canvas><button type="button" class="ny-pause" id="ny-pause" hidden>Pause fireworks</button>'
            f'<div class="ny-w ny-hero-in">{f'<p class="ny-kick">{escape(kick)}</p>' if kick else ""}<h1>{heading}</h1><div class="ny-hero-row"><div><p class="ny-lede">{sub}</p>{extra}</div></div></div></section>')


def _countdown_html(eve):
    from zoneinfo import ZoneInfo
    nxt = eve + timedelta(days=1)
    midnight = int(datetime(nxt.year, nxt.month, nxt.day, tzinfo=ZoneInfo("America/New_York")).timestamp())
    cells = "".join(f'<div><b data-u="{u}">--</b><span>{l}</span></div>' for u, l in (("d", "days"), ("h", "hours"), ("m", "min"), ("s", "sec")))
    return f'<div class="ny-clock" id="ny-clock" data-midnight="{midnight}" role="timer" aria-label="Time until midnight on New Year\'s Eve" hidden>{cells}</div>'


def _select(name, label, options):
    return (f'<label class="ny-sel"><span class="ny-vh">{escape(label)}</span><select data-f="{name}">'
            + "".join(f'<option value="{escape(v)}">{escape(l)}</option>' for v, l in options) + "</select></label>")


def _tiles_html(data):
    """One tile per kind of night, each with a picture from its own list that the picks don't already show."""
    used, out = {_picture(r["e"]) for r in data["picks"]}, []
    for k, short, long in SECTIONS:
        rows = data["sections"][k]
        if not rows:
            continue
        if k == "public" and data["city"] != "boston":
            short = "Fireworks"
        row = next((r for r in rows if _picture(r["e"]) and (k == "public" or _picture(r["e"]) not in used)), None) or next((r for r in rows if _picture(r["e"])), None)
        img = ""
        if row:
            used.add(_picture(row["e"]))
            img = f'<img src="{escape(_picture(row["e"]))}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">'
        out.append(f'<button type="button" class="ny-kind" id="{k}" data-k="{k}" data-long="{escape(_long(k, long, data["city"]))}" aria-pressed="false" style="--k:{KIND_COLOR[k]}">'
                   f'<div class="ch-feat-media">{img}</div><span class="ny-kn">{escape(short)}</span><span class="ny-kc">{len(rows):,}</span></button>')
    return "".join(out)


def _mixed(data):
    """The list's opening order: one of each kind in turn, best first, pictures ahead of none and the picks (shown above) last in their turn."""
    from itertools import chain, zip_longest
    kinds = [sorted(rows, key=lambda r: (bool(r["e"]["_nye_pick"]), not _picture(r["e"]))) for rows in data["sections"].values()]
    return [r for r in chain.from_iterable(zip_longest(*kinds)) if r]


def _long(k, long, city):
    return "Fireworks & public celebrations" if k == "public" and city != "boston" else long


def body_html(data, signup=""):
    """The page. `signup` is the site's weekly email box: it goes right after the listings."""
    city, eve = data["city"], data["eve"]
    cfg = CITIES[city]
    labels = {**dict(cfg["areas"]), "other": cfg["other"]}
    data = {"star": lambda e: "", **data}
    heading = f'<span>New&nbsp;Year\'s Eve</span> <small>{eve.strftime("%A, %B %-d, %Y")} in {escape(cfg["where"])}</small>'
    if thin(data):
        return (_hero_html(city, heading, f'Venues post their New Year\'s Eve plans from November. We\'ll list them here as they do.')
                + tips_html(city, eve) + signup)
    if data["after"]:   # January 1: the night is over, the day isn't
        return (_hero_html(city, f'<span>Happy New&nbsp;Year</span> <small>New Year\'s Day {eve.year + 1} in {escape(cfg["where"])}</small>',
                           "Here are a few good ways to start it.", (eve + timedelta(days=1)).strftime("%A, %B %-d"))
                + _jan1_html(data, labels, "What's on today") + tips_html(city, eve) + signup)
    counts = {}
    for r in data["rows"] + data["jan1"]:   # one picture on three or more listings is a series' logo, not this party
        u = r["e"].get("image") or r["e"].get("page_image")
        counts[u] = counts.get(u, 0) + 1
    for r in data["rows"]:
        r["e"]["_nye_stock"] = counts.get(r["e"].get("image") or r["e"].get("page_image"), 0) >= 3
    free = sum(1 for r in data["rows"] if r["low"] == 0)
    sub = f'<b>{data["total"]:,}</b> ways to see in {eve.year + 1}, from fireworks and big dance floors to early countdowns for kids. <b>{free:,}</b> are free.'
    if not any(r["section"] == "public" for r in data["rows"]):
        sub = f'<b>{data["total"]:,}</b> ways to see in {eve.year + 1}. <b>{free:,}</b> are free.'
    acts = '<p class="ny-acts"><a class="ny-btn" href="#browse">Find your night</a>' + ('<a class="ny-btn ny-btn2" href="#picks">See our picks</a>' if data["picks"] else "") + "</p>"
    out = ['<div class="ny-night">', _hero_html(city, heading, sub, extra=acts).replace('</div></div></div></section>', "</div>" + _countdown_html(eve) + "</div></div></section>")]
    if data["picks"]:
        out.append('<section class="ny-picks" id="picks"><div class="ny-w ny-hd"><div><h2>If we could only send you to a few</h2></div>'
                   '<div class="ny-arrows" hidden><button type="button" data-go="-1" aria-label="Previous picks">←</button><button type="button" data-go="1" aria-label="More picks">→</button></div></div>'
                   '<ul class="ny-rail" id="ny-rail" tabindex="0" aria-label="Our picks">' + "".join(_poster_html(r, data, labels, wide=i == 0) for i, r in enumerate(data["picks"])) + "</ul></section>")
    out.append("</div>")
    areas = [("", "Anywhere")] + list(cfg["areas"]) + ([("other", cfg["other"])] if cfg["other"] else [])
    out.append('<section class="ny-browse" id="browse"><div class="ny-w"><h2>What kind of night?</h2>'
               f'<div class="ny-kinds" role="group" aria-label="Kind of night">{_tiles_html(data)}</div>'
               '<div class="ny-hours" id="ny-hours" hidden><div class="ny-hours-hd"><h3>When do you want to start?</h3><p id="ny-hours-say">Tap an hour, or drag across a few</p>'
               '<button type="button" id="ny-hours-x" hidden>Any time</button></div><div class="ny-bars" id="ny-bars" role="group" aria-label="Start hour"></div></div></div>'
               '<div class="ny-tools" id="ny-tools" hidden><div class="ny-w"><input type="search" id="ny-q" placeholder="Search parties, venues, artists" aria-label="Search New Year\'s Eve listings" autocomplete="off">'
               + _select("a", "Area", areas) + _select("p", "Price", (("", "Any price"), ("0", "Free"), ("50", "Under $50"), ("100", "Under $100")))
               + _select("s", "Sort", (("", "Best first"), ("time", "Earliest first"), ("price", "Cheapest first")))
               + '<div class="ny-view" role="group" aria-label="View"><button type="button" data-view="list" aria-pressed="true">List</button><button type="button" data-view="map" aria-pressed="false">Map</button></div>'
               '<button type="button" class="ny-luck" id="ny-luck">Surprise me</button></div></div>'
               f'<div class="ny-w"><div class="ny-res"><h3 id="ny-head">Everything</h3><p id="ny-count" role="status">{data["total"]:,} listings</p><button type="button" id="ny-clear" hidden>Clear filters</button></div>'
               '<div class="ny-map" id="ny-map" hidden></div><ul class="ny-grid" id="ny-list">'
               + "".join(_card_html(r, data, labels, hidden=i >= SHOWN) for i, r in enumerate(_mixed(data)))
               + f'</ul><p class="ny-none" id="ny-none" hidden>Nothing matches all of that. Try another hour, area or price.</p>'
               + (f'<button type="button" class="ny-all" id="ny-all" hidden>Show more</button>' if data["total"] > SHOWN else "") + "</div></section>")
    out.append(signup)
    out.append(tips_html(city, eve))
    if data["jan1"]:
        out.append(_jan1_html(data, labels, "Then start the year right", (eve + timedelta(days=1)).strftime("New Year's Day, %A, %B %-d")))
    return "\n".join(out)


def _jan1_html(data, labels, heading, sub=""):
    if not data["jan1"]:
        return ""
    return (f'<section class="ny-jan" id="new-years-day"><div class="ny-w"><h2>{escape(heading)}</h2>' + (f'<p class="ny-sub">{escape(sub)}</p>' if sub else "")
            + '<ul class="ny-grid">' + "".join(_card_html(r, {"star": lambda e: "", **data}, labels, badge=False) for r in data["jan1"]) + "</ul></div></section>")


def json_ld(data, page_url):
    import seo

    items = []
    for r in data["picks"]:
        u = seo.schema_url(_href(r["e"]))
        if u:
            items.append({"@type": "ListItem", "position": len(items) + 1, "name": _plain(r["e"].get("name")), "url": u})
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title(data["city"], data["eve"]), "url": page_url,
          "mainEntity": {"@type": "ItemList", "numberOfItems": len(items), "itemListElement": items}}
    return '<script type="application/ld+json">' + json.dumps(ld).replace("</", "<\\/") + "</script>"


def fill_pictures(data):
    """Look up the pictures the picks are missing on their own event pages (real builds only; market_images keeps them)."""
    import market_images
    cards = [{"e": r["e"], "times": [("", _href(r["e"]))]} for r in data["picks"] if not _picture(r["e"])]
    market_images.fill_featured_images(cards)
    for c in cards:
        if c.get("image"):
            c["e"]["image"] = c["image"]


def script_tags():
    """The details panel, then the page's own script."""
    import event_panel
    return "<script>" + event_panel.script() + "</script>\n" + JS


CSS = """
  @font-face { font-family:"Barlow Condensed"; font-weight:700; font-display:swap; src:url("../static/fonts/barlow-condensed-700.woff2") format("woff2"); }
  .ny-main { max-width:none; padding:0; margin:0; --gold:#ffd166; --ink:#07080f; --big:"Barlow Condensed","Arial Narrow",Impact,sans-serif; }
  .ny-main [hidden] { display:none !important; }
  .ny-main h2, .ny-main h3, .ny-main p, .ny-main ul, .ny-main dl, .ny-main dd { margin:0; padding:0; }
  .ny-main ul { list-style:none; }
  .ny-main button, .ny-main select, .ny-main input { font:inherit; }
  .ny-main :focus-visible { outline:3px solid var(--gold); outline-offset:3px; }
  .ny-w { max-width:1280px; margin:0 auto; padding:0 24px; }
  .ny-vh { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
  .ny-main h2 { font:700 clamp(34px,4.6vw,56px)/.98 var(--big); letter-spacing:-.005em; text-wrap:balance; }
  .ny-sub { color:var(--muted); margin-top:8px !important; }

  /* the night: hero and picks stay dark in both themes */
  .ny-night, .ny-hero, .ny-home { background:var(--ink); color:#fff; }
  .ny-hero { position:relative; isolation:isolate; min-height:min(88vh,840px); display:flex; align-items:flex-end; overflow:hidden; text-align:left; border:0; margin:0; padding:0; }
  .ny-hero picture, .ny-hero canvas { position:absolute; inset:0; width:100%; height:100%; z-index:-2; }
  .ny-hero picture { height:calc(100% - 3px); overflow:hidden; }
  .ny-hero img { width:100%; height:100%; object-fit:cover; object-position:50% 0; display:block; animation:ny-in 9s cubic-bezier(.16,1,.3,1) both; transform-origin:50% 22%; }
  @keyframes ny-in { from { transform:scale(1.09); } }
  .ny-hero canvas { mix-blend-mode:screen; }
  .ny-hero::after { content:""; position:absolute; inset:0; z-index:-1; background:linear-gradient(180deg,rgba(7,8,15,.05) 0,rgba(7,8,15,.1) 30%,rgba(7,8,15,.72) 58%,rgba(7,8,15,.95) 80%,#07080f 97%); bottom:-1px; }
  .ny-hero-in { width:100%; padding-top:260px; padding-bottom:44px; }
  .ny-hero .ny-kick { color:var(--gold); font-weight:700; font-size:18px; margin:0 0 6px; }
  .ny-hero h1 { margin:0; font:700 clamp(68px,15.2vw,219px)/.8 var(--big); letter-spacing:-.022em; text-transform:uppercase; color:#fff; }
  .ny-hero h1 span { display:block; white-space:nowrap; }
  .ny-hero h1 small { display:block; font-size:.2em; line-height:1; letter-spacing:0; text-transform:none; margin-top:.5em; color:var(--gold); }
  .ny-hero-row { display:flex; justify-content:space-between; align-items:flex-end; gap:28px 48px; margin-top:22px; flex-wrap:wrap; }
  .ny-hero .ny-lede { font-size:19px; line-height:1.45; max-width:500px; color:#d9dbe6; margin:0; } .ny-lede b { color:#fff; }
  .ny-acts { display:flex; flex-wrap:wrap; gap:10px; margin-top:20px !important; }
  .ny-btn { display:inline-flex; align-items:center; min-height:50px; padding:0 24px; border-radius:8px; background:var(--gold); color:#16120a; font-weight:750; font-size:17px; text-decoration:none; transition:transform .15s,background .15s; }
  .ny-btn:hover { background:#ffe19a; } .ny-btn:active { transform:scale(.98); }
  .ny-btn2 { background:rgba(255,255,255,.13); color:#fff; } .ny-btn2:hover { background:rgba(255,255,255,.22); }
  .ny-clock { display:flex; gap:clamp(14px,2vw,28px); font-variant-numeric:tabular-nums; }
  .ny-clock div { min-width:1.7ch; } .ny-clock b { display:block; font:700 clamp(50px,6.4vw,92px)/.84 var(--big); color:#fff; min-width:2ch; }
  .ny-clock span { display:block; margin-top:8px; color:#a9adbf; font-size:14px; }
  .ny-clock div:last-child b { color:var(--gold); }
  .ny-clock p { font:700 clamp(40px,5vw,72px)/.9 var(--big); color:var(--gold); }
  .ny-pause { position:absolute; top:14px; right:16px; border:0; border-radius:8px; background:rgba(7,8,15,.6); color:#fff; font-size:13px !important; padding:8px 12px; cursor:pointer; }

  .ny-hd { display:flex; justify-content:space-between; align-items:flex-end; gap:20px; }
  .ny-picks { padding:44px 0 72px; }
  .ny-arrows { display:flex; gap:8px; } .ny-arrows button { width:48px; height:48px; border-radius:50%; border:1px solid rgba(255,255,255,.28); background:none; color:#fff; font-size:20px; cursor:pointer; }
  .ny-arrows button:hover { background:#fff; color:#07080f; } .ny-arrows button:disabled { opacity:.3; pointer-events:none; }
  .ny-rail { display:flex; gap:18px; overflow-x:auto; scroll-snap-type:x proximity; scrollbar-width:none; margin-top:26px !important; padding:4px max(24px,calc((100vw - 1280px)/2 + 24px)) 8px !important; scroll-padding-left:max(24px,calc((100vw - 1280px)/2 + 24px)); }
  .ny-rail::-webkit-scrollbar { display:none; }
  .ny-poster { flex:0 0 284px; scroll-snap-align:start; cursor:pointer; } .ny-wide { flex-basis:588px; }
  .ny-frame { position:relative; height:400px; border-radius:12px; overflow:hidden; background:#12131d; isolation:isolate; }
  .ny-main .ch-feat-media, .ny-pic { position:absolute; inset:0; width:100%; height:100%; background:var(--k,#1b1d2b); overflow:hidden; border-radius:0; margin:0; }
  .ny-main .ch-feat-media img, .ny-pic img { position:relative; z-index:1; width:100%; height:100%; object-fit:cover; display:block; transition:transform .6s cubic-bezier(.16,1,.3,1); }
  .ny-ph { position:absolute; inset:0; display:flex; align-items:flex-start; padding:20px 18px; color:#fff; font-family:var(--big); line-height:.8;
    background:radial-gradient(circle at 78% 112%,rgba(255,255,255,.22),transparent 58%),repeating-conic-gradient(from 0deg at 78% 112%,rgba(255,255,255,.085) 0 5deg,transparent 5deg 10deg); }
  .ny-ph b { font-size:112px; font-weight:700; letter-spacing:-.035em; } .ny-ph i { font-style:normal; font-size:28px; font-weight:700; margin:3px 0 0 5px; }
  .ny-frame::after { content:""; position:absolute; inset:0; z-index:1; background:linear-gradient(180deg,transparent 34%,rgba(7,8,15,.62) 58%,rgba(7,8,15,.96) 100%); pointer-events:none; }
  .ny-over { position:absolute; inset:auto 0 0; z-index:2; padding:18px; color:#fff; }
  .ny-over h3 { font-size:20px; line-height:1.2; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; overflow-wrap:anywhere; }
  .ny-wide .ny-over h3 { font:700 42px/.98 var(--big); }
  .ny-over a { color:#fff; text-decoration:none; } .ny-over .ny-where { color:#c6c9d6; }
  .ny-when { display:flex; align-items:center; justify-content:space-between; gap:10px; font-weight:700; }
  .ny-over .ny-when { color:var(--gold); margin-bottom:6px; }
  .ny-where { font-size:14px; color:var(--muted); margin-top:4px !important; overflow-wrap:anywhere; }
  .ny-why { color:#c6c9d6; font-size:15.5px; line-height:1.45; margin-top:14px !important; padding-right:10px; } .ny-wide .ny-why { max-width:480px; }
  .ny-poster:hover img, .ny-c:hover .ny-pic img, .ny-kind:hover img { transform:scale(1.05); }
  .ny-main .ev-star { position:absolute; top:10px; right:10px; z-index:3; width:44px; height:44px; border:0; border-radius:50%; background:rgba(7,8,15,.62); color:#fff; font-size:20px; }
  .ny-main .ev-star[aria-pressed="true"] { color:var(--gold); }

  .ny-browse { padding:64px 0 72px; } .ny-browse, .ny-jan { scroll-margin-top:0; }
  .ny-kinds { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-top:26px; }
  .ny-kind { position:relative; padding:0; border:0; border-radius:12px; overflow:hidden; cursor:pointer; color:#fff; text-align:left; background:var(--k); isolation:isolate; display:grid; grid-template:128px 58px / minmax(0,1fr) auto; align-items:center; }
  .ny-main .ny-kind .ch-feat-media { position:relative; inset:auto; grid-column:1 / -1; align-self:stretch; height:auto; background:color-mix(in srgb,var(--k) 72%,#000); }
  .ny-kind .ch-feat-media img { position:absolute; inset:0; filter:grayscale(1) contrast(1.1); mix-blend-mode:luminosity; opacity:.85; transition:filter .3s,opacity .3s,transform .6s cubic-bezier(.16,1,.3,1); }
  .ny-kind:hover img, .ny-kind[aria-pressed="true"] img { filter:none !important; mix-blend-mode:normal !important; opacity:1 !important; }
  .ny-kn { padding-left:16px; font:700 28px/.95 var(--big); } .ny-kc { padding:0 16px 0 8px; font-weight:650; font-size:16px; font-variant-numeric:tabular-nums; }
  .ny-kind::after { content:""; position:absolute; inset:0; z-index:3; border-radius:12px; border:0 solid var(--gold); transition:border-width .15s; pointer-events:none; } .ny-kind[aria-pressed="true"]::after { border-width:4px; }
  .ny-kinds.on .ny-kind[aria-pressed="false"] { opacity:.55; } .ny-kinds.on .ny-kind:hover { opacity:1; }

  .ny-hours { margin-top:40px; } .ny-hours-hd { display:flex; align-items:baseline; flex-wrap:wrap; gap:4px 14px; } .ny-hours h3, .ny-res h3 { font:700 30px/1 var(--big); }
  .ny-hours-hd p { color:var(--muted); font-size:15px; } .ny-hours-hd button, .ny-res button { border:0; background:none; color:var(--accent); font-weight:650; cursor:pointer; padding:6px 0; }
  .ny-bars { display:flex; align-items:stretch; height:150px; margin-top:12px; touch-action:pan-y; user-select:none; -webkit-user-select:none; border-bottom:1px solid var(--border); position:relative; }
  .ny-bars button { flex:1; min-width:0; padding:0; border:0; background:none; cursor:pointer; display:flex; flex-direction:column; justify-content:flex-end; align-items:center; position:relative; color:var(--muted); }
  .ny-bars i { width:calc(100% - 5px); max-width:46px; border-radius:4px 4px 0 0; background:color-mix(in srgb,var(--fg) 26%,transparent); transition:height .35s cubic-bezier(.16,1,.3,1),background .15s; }
  .ny-bars button:hover i { background:color-mix(in srgb,var(--fg) 48%,transparent); } .ny-bars button[aria-pressed="true"] i { background:#f0a81c; }
  .ny-bars em { font-style:normal; font-size:12.5px; height:22px; display:flex; align-items:end; font-variant-numeric:tabular-nums; } .ny-bars button[aria-pressed="true"] em { color:var(--fg); font-weight:700; }
  .ny-axis { display:flex; } .ny-axis span { flex:1; min-width:0; text-align:center; font-size:12.5px; color:var(--muted); padding-top:7px; white-space:nowrap; } .ny-axis .mid { color:var(--fg); font-weight:700; }

  .ny-tools { position:sticky; top:0; z-index:20; margin-top:34px; background:var(--bg); border-bottom:1px solid var(--border); padding:12px 0; }
  .ny-tools .ny-w { display:flex; gap:8px; align-items:center; }
  .ny-tools input, .ny-tools select, .ny-luck { height:46px; border:1px solid var(--border); border-radius:8px; background:var(--card); color:var(--fg); padding:0 14px; font-size:16px !important; }
  .ny-tools input { flex:1 1 220px; min-width:0; } .ny-tools select { padding-right:8px; cursor:pointer; font-weight:600; max-width:170px; }
  .ny-view { display:flex; border:1px solid var(--border); border-radius:8px; overflow:hidden; height:46px; background:var(--card); } .ny-view button { border:0; background:none; color:var(--fg); padding:0 16px; font-weight:600; cursor:pointer; }
  .ny-view button[aria-pressed="true"] { background:var(--fg); color:var(--bg); }
  .ny-luck { font-weight:700; cursor:pointer; background:var(--gold); border-color:var(--gold); color:#16120a; white-space:nowrap; } .ny-luck:hover { background:#ffe19a; }
  .ny-res { display:flex; align-items:baseline; flex-wrap:wrap; gap:4px 14px; margin:26px 0 16px; } .ny-res p { color:var(--muted); }
  .ny-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:26px 18px; }
  .ny-c:not(.ny-poster) { position:relative; cursor:pointer; min-width:0; } .ny-c .ny-pic { position:relative; inset:auto; height:auto; aspect-ratio:16/10; border-radius:10px; }
  .ny-main img.in ~ .ny-ph { display:none; }
  .ny-pic .ny-ph { align-items:flex-end; padding:14px 14px 16px; } .ny-pic .ny-ph b { font-size:88px; } .ny-pic .ny-ph i { font-size:24px; align-self:flex-end; margin:0 0 1px 5px; }
  .ny-cb { padding-top:11px; } .ny-cb h3 { font-size:17px; line-height:1.28; font-weight:700; margin-top:3px; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; overflow-wrap:anywhere; }
  .ny-cb h3 a { color:var(--fg); text-decoration:none; } .ny-c:hover .ny-cb h3 a, .ny-over a:hover { text-decoration:underline; text-underline-offset:3px; text-decoration-thickness:1px; }
  .ny-cb .ny-when { font-size:15px; } .ny-cb .ny-when > span:first-child { color:#b36b00; } html:not([data-theme="light"]) .ny-cb .ny-when > span:first-child { color:var(--gold); }
  .ny-price { font-weight:650; } .ny-free { color:#157a3b; } html:not([data-theme="light"]) .ny-free, .ny-night .ny-free { color:#5fe08d; }
  .ny-pick { position:absolute; left:10px; top:10px; z-index:3; background:var(--gold); color:#16120a; font-size:13px; font-weight:750; padding:4px 9px; border-radius:6px; }
  .ny-all { display:block; margin:36px auto 0; min-height:50px; padding:0 28px; border-radius:8px; border:1px solid var(--fg); background:none; color:var(--fg); font-weight:700; cursor:pointer; } .ny-all:hover { background:var(--fg); color:var(--bg); }
  .ny-none { padding:48px 0 !important; text-align:center; color:var(--muted); }
  .ny-map { height:min(70vh,640px); border-radius:12px; overflow:hidden; background:var(--card); isolation:isolate; margin-bottom:28px; } html:not([data-theme="light"]) .ny-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  .ny-map .leaflet-popup-content { font:14px/1.4 -apple-system,"Segoe UI",Roboto,sans-serif; max-height:220px; overflow:auto; } .ny-map .leaflet-popup-content button { display:block; width:100%; text-align:left; border:0; background:none; padding:7px 0; color:#111; cursor:pointer; font-weight:650; } .ny-map .leaflet-popup-content small { display:block; color:#555; font-weight:400; }

  .ny-main .nl-signup { width:min(1232px,calc(100% - 48px)); margin:0 auto 72px; padding:26px 30px; border:0; border-radius:14px; background:color-mix(in srgb,var(--gold) 20%,var(--card)); text-align:left; display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 28px; align-items:center; }
  [data-theme="dark"] .ny-main .nl-signup { background:#1c1e2d; } .ny-main .nl-signup :is(h2,p) { grid-column:1; } .ny-main .nl-signup h2 { font:700 30px/1.05 var(--big); margin:0; } .ny-main .nl-signup p { font-size:16px; margin:0; color:var(--fg); }
  .ny-main .nl-signup-btn { grid-column:2; grid-row:1 / 3; padding:14px 22px; border-radius:10px; background:var(--gold); color:#14121f !important; font-size:16px; } .ny-main .nl-signup-btn:hover { transform:none; filter:brightness(1.06); }
  .ny-main .nl-inline { grid-column:1 / -1; margin-top:12px; }
  .ny-main ~ footer { max-width:none; margin:0; text-align:center; }
  .ny-home { padding:68px 0 72px; } .ny-home .ny-sub { color:#a9adbf; }
  .ny-board { margin-top:30px !important; border-top:2px solid var(--gold); }
  .ny-board > div { display:grid; grid-template-columns:minmax(180px,280px) minmax(0,1fr) minmax(140px,230px); gap:6px 36px; padding:22px 0; border-bottom:1px solid rgba(255,255,255,.16); align-items:baseline; }
  .ny-board dt { font:700 31px/1 var(--big); color:var(--gold); } .ny-board dd { font-size:17px; line-height:1.55; color:#e7e9f1; max-width:62ch; } .ny-board .ny-src { font-size:15px; }
  .ny-home a { color:#fff; text-underline-offset:3px; }
  .ny-lines { display:inline-flex; flex-wrap:wrap; gap:5px; vertical-align:middle; margin:2px 3px; } .ny-line { width:26px; height:26px; border-radius:50%; display:inline-grid; place-items:center; font:700 15px/1 Helvetica,Arial,sans-serif; } .ny-pill { width:auto; border-radius:13px; padding:0 11px; font-size:13.5px; }
  .ny-jan { padding:68px 0 64px; } .ny-jan .ny-grid { margin-top:26px !important; }

  @media (max-width:1080px) { .ny-grid { grid-template-columns:repeat(3,minmax(0,1fr)); } .ny-tools .ny-w { flex-wrap:wrap; } .ny-tools input { flex-basis:100%; } .ny-luck { margin-left:auto; } }
  @media (max-width:760px) {
    .ny-w { padding:0 16px; } .ny-hero { min-height:min(88svh,760px); } .ny-hero-in { padding-top:210px; padding-bottom:28px; }
    .ny-hero img { object-position:50% 0; } .ny-hero h1 { font-size:22.4vw; } .ny-hero h1 span { white-space:normal; } .ny-hero h1 small { font-size:.3em; margin-top:.45em; } .ny-hero .ny-kick { font-size:16px; }
    .ny-hero::after { background:linear-gradient(180deg,rgba(7,8,15,.05) 0,rgba(7,8,15,.12) 24%,rgba(7,8,15,.8) 50%,#07080f 82%); }
    .ny-hero-row { flex-direction:column-reverse; align-items:stretch; gap:20px; margin-top:18px; } .ny-hero .ny-lede { font-size:17px; } .ny-clock { justify-content:space-between; } .ny-clock b { font-size:60px; } .ny-btn { flex:1; justify-content:center; padding:0 12px; }
    .ny-picks { padding:28px 0 52px; } .ny-rail { gap:12px; padding-inline:16px !important; scroll-padding-left:16px; margin-top:18px !important; } .ny-poster, .ny-wide { flex-basis:78vw; } .ny-frame { height:372px; } .ny-wide .ny-over h3 { font-size:34px; } .ny-arrows { display:none; }
    .ny-browse { padding:48px 0 52px; } .ny-kinds { grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; margin-top:18px; } .ny-kind { grid-template-rows:78px 46px; } .ny-kn { font-size:21px; padding-left:12px; } .ny-kc { font-size:14px; padding-right:11px; }
    .ny-bars { height:120px; } .ny-bars i { width:calc(100% - 3px); border-radius:3px 3px 0 0; } .ny-bars em { font-size:0; } .ny-bars button[aria-pressed="true"] em { font-size:11px; } .ny-axis span { font-size:11.5px; } .ny-axis span:nth-child(3n+2), .ny-axis span:nth-child(3n) { visibility:hidden; }
    .ny-tools { padding:8px 0; margin-top:26px; } .ny-tools .ny-w { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px; } .ny-tools input { grid-column:span 2; width:100%; height:44px; }
    .ny-view { order:0; height:44px; } .ny-view button { flex:1; padding:0; } .ny-sel { order:1; min-width:0; } .ny-tools select { width:100%; max-width:none; padding:0 4px 0 9px; font-size:14.5px !important; height:44px; } .ny-luck { display:none; }
    .ny-grid { grid-template-columns:minmax(0,1fr); gap:0; } .ny-c:not(.ny-poster) { display:grid; grid-template-columns:112px minmax(0,1fr); gap:14px; padding:14px 0; border-bottom:1px solid var(--border); } .ny-c .ny-pic { aspect-ratio:1; border-radius:8px; }
    .ny-pic .ny-ph { padding:8px 8px 9px; } .ny-pic .ny-ph b { font-size:44px; } .ny-pic .ny-ph i { font-size:15px; margin:0 0 0 3px; } .ny-cb { padding:0 38px 0 0; } .ny-cb .ny-when { justify-content:flex-start; } .ny-c:not(.ny-poster) .ev-star { top:8px; right:-8px; background:none; color:var(--muted); } .ny-pick { top:20px; left:6px; font-size:11px; padding:2px 6px; }
    .ny-main .nl-signup { width:calc(100% - 32px); margin-bottom:48px; padding:20px; grid-template-columns:minmax(0,1fr); gap:6px; } .ny-main .nl-signup h2 { font-size:26px; } .ny-main .nl-signup-btn { grid-column:1; grid-row:auto; margin-top:10px; text-align:center; }
    .ny-home { padding:48px 0; } .ny-board > div { grid-template-columns:minmax(0,1fr); padding:18px 0; } .ny-board dt { font-size:28px; } .ny-jan { padding:48px 0 40px; } .ny-jan .ny-grid { margin-top:12px !important; }
  }
  @media (prefers-reduced-motion:reduce) { .ny-main *, .ny-main *::after { animation:none !important; transition:none !important; } }
"""

JS = r"""<script>
(function () {
  var $ = function (id) { return document.getElementById(id); }, all = function (s, el) { return [].slice.call((el || document).querySelectorAll(s)); };
  var calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

  // --- the countdown ---
  var clock = $('ny-clock'), past = false;
  function tick() {
    var left = Math.max(0, +clock.dataset.midnight - Math.floor(Date.now() / 1000));
    if (!left) { past = true; clock.innerHTML = '<p>Happy New Year!</p>'; return; }
    var v = { d: Math.floor(left / 86400), h: Math.floor(left / 3600) % 24, m: Math.floor(left / 60) % 60, s: left % 60 };
    all('b', clock).forEach(function (b) { var t = v[b.dataset.u]; t = b.dataset.u === 'd' ? String(t) : ('0' + t).slice(-2); if (b.textContent !== t) b.textContent = t; });
    setTimeout(tick, 1000 - Date.now() % 1000 + 5);
  }
  if (clock) { clock.hidden = false; tick(); }

  // --- fireworks over the art: only while it's on screen, never for people who ask for less motion ---
  var sky = $('ny-sky'), pause = $('ny-pause');
  if (sky && sky.getContext && !calm) (function () {
    var c = sky.getContext('2d'), W, H, sparks = [], next = 0, on = false, stopped = false, last = 0, raf = 0;
    var INKS = ['255,214,120', '255,240,205', '255,112,150', '120,190,255', '190,150,255'];
    function size() { var r = Math.min(1.5, devicePixelRatio || 1); W = sky.clientWidth; H = sky.clientHeight; sky.width = W * r; sky.height = H * r; c.setTransform(r, 0, 0, r, 0, 0); }
    function burst(x, y, big) {
      var n = big ? 120 : 76, ink = INKS[Math.floor(Math.random() * INKS.length)], v = (big ? 190 : 130) + Math.random() * 50;
      for (var i = 0; i < n; i++) { var a = i / n * 6.283 + Math.random() * .08, s = v * (i % 3 ? 1 : .6) * (.86 + Math.random() * .2); sparks.push({ x: x, y: y, vx: Math.cos(a) * s, vy: Math.sin(a) * s, t: 0, life: 1.3 + Math.random() * .9, ink: ink }); }
    }
    function frame(now) {
      raf = 0; if (!on || stopped) return;
      var dt = Math.min(.05, (now - last) / 1000 || .016); last = now;
      c.globalCompositeOperation = 'destination-out'; c.fillStyle = 'rgba(0,0,0,' + (1 - Math.pow(.02, dt * 1.7)) + ')'; c.fillRect(0, 0, W, H); c.globalCompositeOperation = 'lighter';
      if (now > next) { burst(W * (.12 + Math.random() * .76), H * (.08 + Math.random() * .26), Math.random() < .3); next = now + (past ? 350 : 1100) + Math.random() * 900; }
      sparks = sparks.filter(function (p) {
        p.t += dt; if (p.t > p.life) return false;
        var d = Math.pow(.2, dt), ox = p.x, oy = p.y; p.vx *= d; p.vy = p.vy * d + 46 * dt; p.x += p.vx * dt; p.y += p.vy * dt;
        c.strokeStyle = 'rgba(' + p.ink + ',' + Math.max(0, 1 - p.t / p.life) + ')'; c.lineWidth = 1.7; c.beginPath(); c.moveTo(ox, oy); c.lineTo(p.x, p.y); c.stroke(); return true;
      });
      raf = requestAnimationFrame(frame);
    }
    function go() { if (on && !stopped && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); } }
    size(); addEventListener('resize', size);
    new IntersectionObserver(function (es) { on = es[0].isIntersecting; go(); }).observe(sky);
    pause.hidden = false;
    pause.onclick = function () { stopped = !stopped; pause.textContent = stopped ? 'Play fireworks' : 'Pause fireworks'; if (stopped) { sparks = []; c.clearRect(0, 0, W, H); } go(); };
  })();

  // --- the picks' arrows ---
  var rail = $('ny-rail'), arrows = document.querySelector('.ny-arrows');
  if (rail && arrows) {
    var ends = function () { arrows.hidden = rail.scrollWidth <= rail.clientWidth + 4; arrows.children[0].disabled = rail.scrollLeft < 8; arrows.children[1].disabled = rail.scrollLeft + rail.clientWidth > rail.scrollWidth - 8; };
    arrows.onclick = function (ev) { var b = ev.target.closest('button'); if (b) rail.scrollBy({ left: b.dataset.go * rail.clientWidth * .8, behavior: calm ? 'auto' : 'smooth' }); };
    rail.addEventListener('scroll', ends, { passive: true }); addEventListener('resize', ends); ends();
  }

  // --- the details panel ---
  var panel = window.eventPanel && eventPanel({
    card: '.ny-c', root: function () { return new URL('../', location.href); }, link: function (li) { return li.querySelector('h3 a'); },
    opens: function (li, el) { return !!el.closest('h3 a'); }, ready: function () { return true; }, key: function (li) { return li.querySelector('h3').textContent + li.dataset.e; },
    sameDay: function (iso) { return cards.filter(function (li) { return li.dataset.iso === iso; }); },
    at: function (li) { var ll = (li.dataset.ll || '0,0').split(','); return { epoch: +li.dataset.e || 0, lat: +ll[0], lng: +ll[1] }; },
    info: function (li) {
      var ll = (li.dataset.ll || '0,0').split(','), a = li.querySelector('h3 a'), w = li.querySelector('.ny-where').textContent, price = li.querySelector('.ny-price');
      return { title: li.querySelector('h3').textContent, url: a ? a.href : '', iso: li.dataset.iso, when: li.querySelector('.ny-when span').textContent, epoch: +li.dataset.e || 0, endEpoch: 0, lat: +ll[0], lng: +ll[1],
        venue: w.split(' · ')[0], price: price ? price.textContent : '', paid: +li.dataset.p > 0, cal: true, slug: '', pic: false, about: li.dataset.d || '', altHTML: '', noteHTML: '', whereHTML: w.replace(/[&<>]/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }) };
    },
    dayWord: function (iso, epoch) { return evDayWord(iso, epoch, new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' }), 'America/New_York'); },
    saved: function (li) { var s = li.querySelector('.ev-star'); return !!s && s.getAttribute('aria-pressed') === 'true'; }, save: function (li) { var s = li.querySelector('.ev-star'); if (s) s.click(); }
  });
  function open(li) {
    if (!panel) { var a = li.querySelector('h3 a'); if (a) window.open(a.href, '_blank', 'noopener'); return; }
    panel.open(li);
  }
  document.addEventListener('ev-open', function (ev) {   // the card's own picture on top of the panel
    var box = document.querySelector('.ev-panel'), li = all('.ny-c').filter(function (x) { return x.querySelector('h3').textContent === ev.detail.title; }).sort(function (a, b) { return !!b.querySelector('img') - !!a.querySelector('img'); })[0], img = li && li.querySelector('img');
    if (!box || !img || box.querySelector('.ev-pic')) return;
    var pic = document.createElement('div'), big = new Image(); pic.className = 'ev-pic'; big.alt = ''; big.referrerPolicy = 'no-referrer'; big.onerror = function () { pic.remove(); }; big.src = img.src; pic.appendChild(big);
    box.querySelector('.ev-body').before(pic);
  });

  // --- browsing ---
  var list = $('ny-list'); if (!list) return;
  var cards = all('.ny-c', list), STEP = __SHOWN__, f = { k: '', a: '', p: '', s: '', q: '', lo: null, hi: null }, shown = STEP, view = 'list', hits = cards;
  cards.forEach(function (li, i) { li._i = i; li._m = li.dataset.m ? li.dataset.m.split(' ').map(Number) : []; li._q = (li.querySelector('.ny-cb').textContent + ' ' + (li.dataset.d || '')).toLowerCase(); });
  var FIRST = 9, LAST = 28, bars = $('ny-bars'), kinds = document.querySelector('.ny-kinds');   // 9 AM to 4 AM
  function hourName(h) { h %= 24; return (h % 12 || 12) + (h < 12 ? ' AM' : ' PM'); }
  function hourOf(m) { return Math.min(LAST, Math.max(FIRST, Math.floor(m / 60))); }
  function fits(li, skip) {
    var d = li.dataset;
    if (skip !== 'k' && f.k && d.k !== f.k) return false;
    if (f.a && d.a !== f.a) return false;
    if (f.p && !(d.p !== '' && (f.p === '0' ? +d.p === 0 : +d.p < +f.p))) return false;
    if (f.q && !f.q.split(/\s+/).every(function (w) { return li._q.indexOf(w) >= 0; })) return false;
    return skip === 'h' || f.lo === null || li._m.some(function (m) { var h = hourOf(m); return h >= f.lo && h <= f.hi; });
  }
  bars.innerHTML = ''; var axis = document.createElement('div'); axis.className = 'ny-axis'; axis.setAttribute('aria-hidden', 'true');
  for (var h = FIRST; h <= LAST; h++) {
    var b = document.createElement('button'); b.type = 'button'; b.dataset.h = h; b.innerHTML = '<em></em><i></i>'; bars.appendChild(b);
    var s = document.createElement('span'); s.textContent = hourName(h).replace(' AM', 'a').replace(' PM', 'p'); if (h === 24) s.className = 'mid'; axis.appendChild(s);
  }
  bars.after(axis);
  function draw(keep) {
    if (!keep) shown = STEP;
    hits = cards.filter(function (li) { return fits(li); });
    if (f.s === 'time') hits.sort(function (a, b) { return (a._m[0] === undefined ? 1e5 : a._m[0]) - (b._m[0] === undefined ? 1e5 : b._m[0]) || a._i - b._i; });
    if (f.s === 'price') hits.sort(function (a, b) { return (a.dataset.p === '' ? 1e6 : +a.dataset.p) - (b.dataset.p === '' ? 1e6 : +b.dataset.p) || a._i - b._i; });
    cards.forEach(function (li) { li.hidden = true; });
    var bit = document.createDocumentFragment(); hits.forEach(function (li, i) { li.hidden = i >= shown; bit.appendChild(li); }); list.appendChild(bit);
    var n = hits.length, kind = f.k && $(f.k), more = $('ny-all');
    $('ny-head').textContent = kind ? kind.dataset.long : 'Everything';
    $('ny-count').textContent = n.toLocaleString() + (n === 1 ? ' listing' : ' listings') + (f.p ? ', leaving out any with no listed price' : '');
    $('ny-none').hidden = !!n; list.hidden = view === 'map';
    if (more) { more.hidden = view === 'map' || n <= shown; more.textContent = 'Show ' + Math.min(STEP, n - shown) + ' more'; }
    $('ny-clear').hidden = !(f.k || f.a || f.p || f.q || f.lo !== null);
    // the tiles and hours count what the other filters leave
    var per = {}, hours = {};
    cards.forEach(function (li) {
      if (fits(li, 'k')) per[li.dataset.k] = (per[li.dataset.k] || 0) + 1;
      if (fits(li, 'h')) { var seen = {}; li._m.forEach(function (m) { var x = hourOf(m); if (!seen[x]) { seen[x] = 1; hours[x] = (hours[x] || 0) + 1; } }); }
    });
    kinds.classList.toggle('on', !!f.k);
    all('.ny-kind').forEach(function (t) { t.setAttribute('aria-pressed', String(t.dataset.k === f.k)); t.querySelector('.ny-kc').textContent = (per[t.dataset.k] || 0).toLocaleString(); });
    var top = Math.max.apply(null, [1].concat(Object.keys(hours).map(function (x) { return hours[x]; })));
    all('button', bars).forEach(function (x) {
      var hr = +x.dataset.h, c = hours[hr] || 0, sel = f.lo !== null && hr >= f.lo && hr <= f.hi;
      x.setAttribute('aria-pressed', String(sel)); x.setAttribute('aria-label', hourName(hr) + ', ' + c + ' starting'); x.children[0].textContent = c || ''; x.children[1].style.height = c ? Math.max(4, Math.sqrt(c / top) * 84) + '%' : '2px';
    });
    $('ny-hours-say').textContent = f.lo === null ? 'Tap an hour, or drag across a few' : 'Starting ' + (f.hi > f.lo ? '' : 'around ') + hourName(f.lo) + (f.hi > f.lo ? ' to ' + hourName(f.hi) : '') + ''; $('ny-hours-x').hidden = f.lo === null;
    if (view === 'map') pins();
  }

  function pick(k, jump) {
    f.k = f.k === k ? '' : k; draw();
    history.replaceState(history.state, '', f.k ? '#' + f.k : location.pathname + location.search);
    if (jump && f.k) $('ny-hours').scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' });
  }
  kinds.addEventListener('click', function (ev) { var b = ev.target.closest('.ny-kind'); if (b) pick(b.dataset.k, false); });
  // hours: tap one, or drag across several
  var from = null;
  function at(x) { var r = bars.getBoundingClientRect(); return Math.max(FIRST, Math.min(LAST, FIRST + Math.floor((x - r.left) / r.width * (LAST - FIRST + 1)))); }
  bars.addEventListener('pointerdown', function (ev) { if (ev.button) return; from = { h: at(ev.clientX), was: f.lo === f.hi ? f.lo : null, moved: false }; try { bars.setPointerCapture(ev.pointerId); } catch (_) {} });
  bars.addEventListener('pointermove', function (ev) { if (!from) return; var x = at(ev.clientX); if (x === from.h && !from.moved) return; from.moved = true; var lo = Math.min(x, from.h), hi = Math.max(x, from.h); if (lo !== f.lo || hi !== f.hi) { f.lo = lo; f.hi = hi; draw(); } });
  bars.addEventListener('pointerup', function () { if (!from) return; if (!from.moved) { if (from.was === from.h) f.lo = f.hi = null; else f.lo = f.hi = from.h; draw(); } from = null; });
  bars.addEventListener('pointercancel', function () { from = null; });
  bars.addEventListener('keydown', function (ev) { if (ev.key !== 'Enter' && ev.key !== ' ') return; var b = ev.target.closest('button'); if (!b) return; ev.preventDefault(); var x = +b.dataset.h; if (f.lo === x && f.hi === x) f.lo = f.hi = null; else f.lo = f.hi = x; draw(); });
  $('ny-hours-x').onclick = function () { f.lo = f.hi = null; draw(); };
  all('select', $('ny-tools')).forEach(function (s) { s.value = ''; s.onchange = function () { f[s.dataset.f] = s.value; draw(); }; });
  var wait; $('ny-q').value = ''; $('ny-q').oninput = function () { clearTimeout(wait); var v = this.value; wait = setTimeout(function () { f.q = v.trim().toLowerCase(); draw(); }, 120); };
  $('ny-clear').onclick = function () { f = { k: '', a: '', p: '', s: f.s, q: '', lo: null, hi: null }; $('ny-q').value = ''; all('select', $('ny-tools')).forEach(function (s) { if (s.dataset.f !== 's') s.value = ''; }); history.replaceState(history.state, '', location.pathname + location.search); draw(); };
  if ($('ny-all')) $('ny-all').onclick = function () { var first = hits[shown]; shown += STEP; draw(true); var a = first && first.querySelector('a'); if (a) a.focus({ preventScroll: true }); };
  $('ny-luck').onclick = function () { if (hits.length) open(hits[Math.floor(Math.random() * hits.length)]); };

  // --- the map: one dot per place, bigger where more is on ---
  var map, layer, loading;
  function add(tag, set) { return new Promise(function (ok, no) { var el = Object.assign(document.createElement(tag), set); el.onload = ok; el.onerror = no; document.head.appendChild(el); }); }
  function pins() {
    if (!map) return;
    layer.clearLayers(); var by = {}, pts = [];
    hits.forEach(function (li) { if (li.dataset.ll) (by[li.dataset.ll] = by[li.dataset.ll] || []).push(li); });
    Object.keys(by).forEach(function (ll) {
      var p = ll.split(',').map(Number), here = by[ll]; pts.push(p);
      L.circleMarker(p, { radius: Math.min(16, 6 + here.length * 1.5), color: '#fff', weight: 2, fillColor: getComputedStyle($(here[0].dataset.k)).getPropertyValue('--k').trim(), fillOpacity: 1 }).addTo(layer).bindPopup(function () {
        var box = document.createElement('div');
        here.slice(0, 20).forEach(function (li) { var b = document.createElement('button'), s = document.createElement('small'); b.type = 'button'; b.textContent = li.querySelector('h3').textContent; s.textContent = li.querySelector('.ny-when span').textContent + ' · ' + li.querySelector('.ny-where').textContent; b.appendChild(s); b.onclick = function () { open(li); }; box.appendChild(b); });
        return box;
      });
    });
    if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 14 });
    var off = hits.length - hits.filter(function (li) { return li.dataset.ll; }).length;
    if (off) $('ny-count').textContent += ' (' + off + ' without a map pin)';
  }
  $('ny-tools').addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-view]'); if (!b) return;
    view = b.dataset.view; all('[data-view]').forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); }); $('ny-map').hidden = view !== 'map';
    if (view === 'map' && !loading) {
      var base = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';
      loading = Promise.all([add('link', { rel: 'stylesheet', href: base + '.css' }), add('script', { src: base + '.js' })]).then(function () {
        map = L.map('ny-map', { scrollWheelZoom: false, preferCanvas: true }).setView([0, 0], 11);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(map);
        layer = L.layerGroup().addTo(map); draw(true);
      }).catch(function () { loading = null; $('ny-map').hidden = true; view = 'list'; all('[data-view]').forEach(function (x) { x.setAttribute('aria-pressed', String(x.dataset.view === 'list')); }); draw(true); });
    }
    if (map) map.invalidateSize();
    draw(true); $('ny-tools').scrollIntoView({ block: 'start' });
  });

  $('ny-hours').hidden = $('ny-tools').hidden = false;
  function fromLink() { var k = location.hash.slice(1), t = k && $(k); if (!t || !t.classList.contains('ny-kind')) return false; f.k = ''; pick(k, true); return true; }
  addEventListener('hashchange', fromLink);
  if (!fromLink()) draw();
})();
</script>""".replace("__SHOWN__", str(SHOWN))
