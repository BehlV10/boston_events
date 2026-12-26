"""Workout-studio classes: Handle Bar, Barry's, B/SPOKE, btone, CycleBar and others, read from the schedule each studio publishes.

They are kept apart from the events on purpose. There are thousands a week, so they're off everywhere unless someone asks for them:
they live in studio_classes.json, never in events.json, and so never reach the calendar, the guides, the roundups, the newsletter, the
neighborhood pages or the API. What they get (studio_pages.py) is a page per studio under /venues/, the list at /classes/, and a place in
My Feed's search, where each location is followed on its own ("The Handle Bar – Harvard Square").

    python3 studio_classes.py            # read every studio, keeping the last good list of any that can't be read
    python3 studio_classes.py --only btone

The readers go through scrapers._SESSION like every other source: one request at a time per site, and a site that refuses isn't asked again.
Which studios there are is in studio_list.py, the only part that differs between the Boston and New York sites. Its DIRECTORY has the ones
with no schedule we can read, listed with their address and website only.

studio_classes.json: {"read": when, "studios": {slug: {"name", "brand", "kind", "address", "city", "lat", "lng", "url", "read",
"price": "$31" (one class, no pack or plan), "price_url": the page that says so, "price_read": when, "classes": [[start in UTC, minutes,
title, type, who, link or "", and its own price if it has one], ...]}}}. The price parts are only there when the studio publishes one.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from studio_list import (
    BRAND_PAGES, COREPOWER, DIRECTORY, JETSET, MARIANA, MOMENCE, MOVEMENT, PRICES, SHARED, SINGLES, SOLIDCORE, SOLIDCORE_SITE, SOULCYCLE, STATE, WALLA, XPONENTIAL, address_of, city_key, near,
    place_name)

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "studio_classes.json")
DAYS = 14          # how far ahead a schedule is read
KEEP_DAYS = 10     # a studio that hasn't been readable for this long is dropped
KEEP_PRICE_DAYS = 30   # and a price

# What a class is, first match wins. The names are event categories (neighborhood_pages._KINDS and follow_pages.INTERESTS know them).
TYPES = (
    ("cycling class", r"cycl(?:e|ing)|\bride\b|\bspin(?:ning)?\b|\brhythm ride|\bbike\b"),
    ("boxing class", r"box(?:ing)?\b|\bbags\b|\bmitts\b|kick-?boxing|\b\d+v\d+\b|martial"),
    ("dance class", r"salsa|bachata|rumba|timba|zumba|afro|\bdance|ballet|hip.?hop|bollyx|bollywood"),
    ("pilates class", r"pilates|reformer|sculpt|barre|\btoned?\b|tower"),
    ("yoga class", r"yoga|vinyasa|\bflow\b|hot ?26|bikram|\byin\b|ashtanga|meditat|breathwork|stretch|restor|iyengar|hatha"),
    ("strength class", r"strength|hiit|lift|run\b|tread|train|boot ?camp|circuit|conditioning|cardio|\babs\b|core|body|hyrox|\btrx\b|road\b|kettlebell|step\b|interval|pump"),
)
_TYPES = tuple((t, re.compile(p, re.I)) for t, p in TYPES)
OTHER = "fitness class"
# Bookable things that aren't a class anyone can join
_SKIP = re.compile(r"child ?care|private|\bduet\b|members only|open gym|\bsauna\b|\brevive\b|cold plunge|live ?stream|virtual|\bo ?n ?l ?i ?n ?e\b|\bzoom\b|on.?demand|closed|cancel+ed|"
                   r"\bhold\b|staff|appointment|teacher training", re.I)
_KEEP_CAPS = {"HB", "HIIT", "NYE", "TRX", "DJ", "UK", "EDM", "NYC", "II", "III", "LSD", "ABBA", "SZA", "BTS", "AM", "PM", "CEO", "MMA", "HYROX", "R&B", "US"}
_SMALL = {"and", "or", "the", "of", "to", "in", "on", "for", "vs", "with", "a", "at"}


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

    title = re.sub(r"(?i)^in-studio\s+|\s*[-–:]\s*in[- ](?:person|studio)(?: only)?\b|\s*\(\d+ ?min(?:ute)?s?\)", "", title or "")   # they all are, and the length is shown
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


def dollars(amount):
    """15.0 as "$15", 19.5 as "$19.50"; "" for one that can't be the price of a class."""
    n = float(amount or 0)
    return "" if not 5 <= n <= 100 else f"${n:.0f}" if n == int(n) else f"${n:.2f}"


def _get(url, headers=None, **kw):
    from scrapers import _SESSION, UA_CHROME
    kw = {"headers": {"User-Agent": UA_CHROME, "Accept": "application/json, text/html;q=0.9", **(headers or {})}, "timeout": 25, **kw}
    try:
        r = _SESSION.get(url, **kw)
    except requests.Timeout:   # a slow moment: once more
        r = _SESSION.get(url, **kw)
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


# What else is sold one at a time: sauna, childcare, a trainee's class, a member's extra, a class at a slow hour
_NOT_DROP_IN = re.compile(r"(?i)private|duet|sauna|revive|normatec|child ?care|training|mock|new instructor|guest|donation|fundraiser|charity|overflow|top.?up|member|off-?peak|early|"
                          r"new client|first|intro|new year|\b\d+[ -]?min|games|live|zoom|virtual|at home|event")


def mariana_price(page):
    """What one class costs, from a location's "buy" page. "" when it doesn't sell single classes, or has them at two prices."""
    found = set()
    for x in (x for part in page["buy_page_sections"] for x in part["product_listings"]):
        about = {a["name"]: a["value"] for a in x.get("product_display_attributes") or []}
        if (x["product_type"] == "credits" and about.get("Credit Quantity") == "1" and about.get("Intro Offer") != "True" and about.get("User Segment") == "everyone"
                and re.search(r"(?i)\b(?:1|one|single|drop[ -]?in)\b", x["name"]) and not _NOT_DROP_IN.search(x["name"])):
            found.add(dollars(x["price"]))
    return found.pop() if len(found) == 1 else ""


def _pages(url):
    out = []
    while url and len(out) < 2000:
        page = _get(url).json()
        out += page["results"]
        url = page.get("next")
    return out


def read_mariana(tenant, brand, kind, default, book, today):
    base = f"https://{tenant}.marianatek.com/api/customer/v1/"
    out = {}
    for loc in _pages(base + "locations?page_size=100"):
        lat, lng = loc.get("latitude"), loc.get("longitude")
        if not (lat and lng and loc.get("listed", True)) or not near(lat, lng) or re.search(r"(?i)virtual|online|\blive!|at home|partnerships|barry's x$", loc["name"]):
            continue
        url = f"{base}classes?min_start_date={today}&max_start_date={today + timedelta(days=DAYS - 1)}&location={loc['id']}&page_size=100"
        rows = _pages(url)
        place = place_name(loc["name"])
        town = loc.get("city") or ""
        link = book if isinstance(book, str) else f"https://www.thehandlebarstudios.com/schedule/{book[loc['name']]}" if loc["name"] in book else "https://www.thehandlebarstudios.com/schedule"
        slug, s = studio(f"{brand} – {place}", brand, kind, address_of(loc.get("address_line_one") or "", town, lat, lng),
                         city_key(town, place, lat, lng), lat, lng, link, mariana_classes(rows, default))
        if s["classes"]:   # a location that's closed or not open yet has none
            try:
                s["price"] = mariana_price(_get(f"{base}locations/{loc['id']}/buy-page").json())
            except (requests.RequestException, RuntimeError, ValueError, KeyError, TypeError) as exc:   # its classes are still good
                print(f"  {s['name']}: no price ({type(exc).__name__})")
            out[slug] = s
    if not out:
        raise RuntimeError("no classes at any location")
    return out


def read_xponential(host, brand_id, brand, kind, default, today):
    out = {}
    for loc in _get(f"https://{host}/api/brands/{brand_id}/locations").json()["locations"]:
        if loc.get("state") != STATE or loc.get("open_status") != "open" or not loc.get("lat") or not near(loc["lat"], loc["lng"]):
            continue
        rows = _get(f"https://{host}/api/v2/locations/{loc['id']}/schedule_entries").json()["schedule_entries"]
        classes = [row(_utc(x["starts_at"]), _minutes(x["starts_at"], x["ends_at"]), x["title"], "", default, (x.get("instructor") or {}).get("name") or "",
                       x.get("booking_url")) for x in rows if x.get("location_type", "physical") == "physical"]
        street = re.sub(rf",\s*{re.escape(loc['city'])}$", "", loc["address"].strip())
        place = place_name(loc["name"])
        slug, s = studio(f"{brand} – {place}", brand, kind, address_of(street, loc["city"], loc["lat"], loc["lng"]), city_key(loc["city"], place, loc["lat"], loc["lng"]), loc["lat"], loc["lng"],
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


def read_shared(brand, kind, default, widget, book, places, today):
    """A brand with one Mindbody schedule for all its studios. `places` has what the schedule calls each: our name, address, city, pin."""
    by = {}
    for x in parse_branded(_get(BRANDED % widget).text):
        by.setdefault((x.get("location") or {}).get("name") or "", []).append(x)
    out = {}
    for label, rows in by.items():
        spot = places.get(label)
        if spot:
            slug, s = studio(f"{brand} – {spot[0]}", brand, kind, spot[1], spot[2], *spot[3], book, branded_rows(rows, default))
            out[slug] = s
        elif label and label not in places:   # None: known, and too far away
            print(f"  {brand}: no address for {label!r}, left out")
    if not out:
        raise RuntimeError(f"none of {brand}'s studios are in its schedule")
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


def tribe_rows(events, default):
    """The Dance Complex's calendar (WordPress's The Events Calendar). Its children's classes and online ones are left out."""
    out = []
    for x in events:
        cats = {c["slug"] for c in x.get("categories") or []}
        if x.get("all_day") or (cats and "classes-for-adults" not in cats and "classes" not in cats):
            continue
        r = row(_utc(x["utc_start_date"].replace(" ", "T") + "Z"), _minutes(x["start_date"].replace(" ", "T"), x["end_date"].replace(" ", "T")), html.unescape(x["title"]), "", default, "", x.get("url"))
        # "Cost: $20 Single Class | $95 for 5-Class Card", "Cost: Drop-In Class – $25 | ..."
        cost = re.search(r"(?i)cost:\s*(?:\$([\d.]+)\s*(?:for\s+)?(?:a\s+)?(?:single|drop-?in)|(?:single|drop-?in)(?: class)?\s*[-–:]\s*\$([\d.]+))",
                         re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(x.get("description") or ""))))
        price = dollars((cost.group(1) or cost.group(2)).rstrip(".")) if cost else ""
        out.append([*r, price] if r and price else r)
    return out


def bollyx_rows(page, venue, today):
    """BollyX's class finder: the classes coming up near a city, of which we keep one place's."""
    from bs4 import BeautifulSoup
    out, soup = [], BeautifulSoup(page, "html.parser")
    if not soup.select_one(".js-autocomplete, .cr-class, .cr-filter, form"):
        raise RuntimeError("BollyX's class finder isn't what it was")
    for x in soup.select(".cr-class"):
        where, when = x.select_one(".cr-class__location"), [li.get_text(" ", strip=True) for li in x.select(".-dateTime li")]
        if not where or where.get_text(strip=True) != venue or len(when) < 3:
            continue
        day = datetime.strptime(when[1].replace(".", ""), "%b %d, %Y").date()
        a, b = (datetime.strptime(f"{day} {t.strip()}", "%Y-%m-%d %I:%M %p") for t in when[2].split(" to "))
        if today <= day <= today + timedelta(days=DAYS):
            who_ = x.select_one('a[href*="/instructor/"]')
            link = x.select_one("a.btn--details")
            out.append(row(_utc(a.isoformat()), (b - a).seconds // 60, "BollyX", "", "dance class", who_.get_text(strip=True) if who_ else "", link["href"] if link else ""))
    return out


def read_single(name, kind, default, address, city, ll, url, reader, key, today):
    if reader == "bollyx":
        classes = bollyx_rows(_get(f"https://bollyx.com/class-results?place_id={key[0]}").text, key[1], today)
        slug, s = studio(name, name, kind, address, city, *ll, url, classes)   # once a week, and off for weeks at a time: none is fine
        return {slug: s}
    if reader == "tribe":
        classes, page = [], f"{key}/wp-json/tribe/events/v1/events?per_page=50&start_date={today}&end_date={today + timedelta(days=DAYS - 1)}"
        while page and len(classes) < 1000:
            got = _get(page).json()
            classes += tribe_rows(got["events"], default)
            page = got.get("next_rest_url")
    elif reader == "branded":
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


def momence_rows(sessions, place, default):
    # A class also taught online is listed twice; the one online has no room. "Vinyasa Flow - Back Bay" is at Back Bay already
    return [row(_utc(x["startsAt"]), x.get("durationMinutes"), re.sub(rf"\s*[-–|]\s*{re.escape(place.split(' ')[0])}.*$", "", x["sessionName"]).strip(), "", default, x.get("teacher") or "", x.get("link"))
            for x in sessions if x.get("location") and not x.get("isCancelled")]


def read_momence(brand, kind, default, host, book, places, today):
    out = {}
    for place, address, city, ll, numbers in places:   # a studio with two rooms has a number for each
        rows, last = [], str(today + timedelta(days=DAYS))
        for n in range(10):
            got = _get(f"https://readonly-api.momence.com/host-plugins/host/{host}/host-schedule/sessions?sessionTypes[]=fitness&fromDate={today}T05:00:00.000Z"
                       f"&pageSize=100&page={n}" + "".join(f"&locationIds[]={x}" for x in numbers)).json()["payload"]
            rows += [x for x in got if x["startsAt"][:10] < last]
            if len(got) < 100 or got[-1]["startsAt"][:10] >= last:
                break
        slug, s = studio(f"{brand} – {place}", brand, kind, address, city, *ll, book, momence_rows(rows, place, default))
        usual = Counter(dollars(x.get("fixedTicketPrice")) for x in rows if x.get("location")).most_common(1)
        s["price"] = usual[0][0] if usual else ""
        out[slug] = s
    return _some(out)


def movement_rows(occurrences, first, last):
    """A climbing gym's yoga and fitness classes. Its climbing lessons, youth teams and events aren't workout classes."""
    return [row(_utc(f"{x['date']}T{x['time']}:00", local=True), x.get("durationMinutes"), x["name"], "", {"yoga": "yoga class", "fitness": "strength class"}[x["discipline"]],
                x.get("instructor") or "", x.get("signUpLink"))
            for x in occurrences if x["discipline"] in ("yoga", "fitness") and not x.get("canceled") and str(first) <= x["date"] <= str(last)]


def read_movement(today):
    out, last = {}, today + timedelta(days=DAYS - 1)
    for place, address, city, ll, page in MOVEMENT:
        months = sorted({f"{d:%Y-%m}" for d in (today, last)})
        rows = [x for m in months for x in _get(f"https://movementgyms.com/api/calendar/{page}?m={m}&w=8").json()["occurrences"] if x["date"][:7] == m]
        slug, s = studio(f"Movement – {place}", "Movement", "Climbing gym with yoga & fitness", address, city, *ll, f"https://movementgyms.com/{page}/calendar/", movement_rows(rows, today, last))
        out[slug] = s
    return _some(out)


def jetset_rows(page, sunday):
    """A week of JETSET's schedule, Sunday first: a column a day, each headed "12/27"."""
    from bs4 import BeautifulSoup
    rows = []
    for i, day in enumerate(BeautifulSoup(page, "html.parser").select(".schedule-day")):
        date = sunday + timedelta(days=i)
        if day.select_one(".schedule-day-header-date").get_text(strip=True) != date.strftime("%m/%d"):
            raise RuntimeError("JETSET's week doesn't start where it should")
        for x in day.select("li.class"):
            when = re.match(r"(\d+:\d\d ?[ap]m)", x.select_one(".class-time").get_text(" ", strip=True), re.I)
            length = re.search(r"(\d+) min", x.select_one(".class-time").get_text(" ", strip=True))
            name = x.select_one(".class-name").find(string=True, recursive=False)
            teacher = x.select_one(".class-teacher")
            start = datetime.strptime(f"{date} {when.group(1).replace(' ', '').upper()}", "%Y-%m-%d %I:%M%p")
            rows.append(row(_utc(start.isoformat()), length.group(1) if length else 50, str(name or ""), "", "pilates class", teacher.get_text(strip=True) if teacher else ""))
    return _all_of("pilates class", rows)


def read_jetset(today):
    out, first = {}, today - timedelta(days=(today.weekday() + 1) % 7)
    for place, address, city, ll, page in JETSET:
        rows = []
        for week in range(0, DAYS + 7, 7):
            sunday = first + timedelta(days=week)
            if sunday < today + timedelta(days=DAYS):
                rows += jetset_rows(_get(f"https://jetsetpilates.com/{page}/{sunday}/schedule").text, sunday)
        rows = [r for r in rows if r and str(today) <= r[0][:10] <= str(today + timedelta(days=DAYS))]
        slug, s = studio(f"JETSET Pilates – {place}", "JETSET Pilates", "Reformer Pilates studio", address, city, *ll, f"https://jetsetpilates.com/{page}/schedule", rows)
        out[slug] = s
    return _some(out)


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
        slug, s = studio(f"CorePower Yoga – {place}", "CorePower Yoga", "Yoga studio", address, city, *ll, BRAND_PAGES["corepower"] + page, corepower_rows(rows))
        out[slug] = s
    return _some(out)


def solidcore_rows(classes):
    return _all_of("pilates class", [row(_utc(x["startTimeUtc"]), _minutes(x["startTime"], x["endTime"]), re.sub(r"^Studio \d+ \| ", "", x["className"]), "", "pilates class",
                                         (x.get("staff") or {}).get("displayName") or "") for x in classes if x.get("active", True) and not x.get("isCanceled")])


def read_solidcore(today):
    out = {}
    for place, address, city, ll, page, number in SOLIDCORE:   # location numbers start again at each site: 2 is Chelsea on New York's
        rows = _get(f"https://prod-ecs.api.bluespringhq.com/class?siteId={SOLIDCORE_SITE}&startDateTime={today}&endDateTime={today + timedelta(days=DAYS - 1)}&locationIds={number}&version=2").json()["classes"]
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
    out += [(m[0], lambda today, a=m: read_momence(*a, today)) for m in MOMENCE]
    out += [("JETSET Pilates", read_jetset)] if JETSET else []
    out += [(s[0], lambda today, a=s: read_single(*a, today)) for s in SINGLES]
    out += [(m[0], lambda today, a=m: read_shared(*a, today)) for m in SHARED]
    out += [("Movement", read_movement)] if MOVEMENT else []
    return out


def page_price(text, pattern, shown="$%s"):
    """The price a page's text gives, as we show it, or "". `pattern` has a group for each "%s" in `shown`; several patterns are tried in turn."""
    for p in (pattern,) if isinstance(pattern, str) else pattern:
        m = re.search(p, text)
        if m:
            return shown % m.groups() if all(dollars(g) for g in m.groups()) else ""
    return ""


def add_prices(studios, old, stamp):
    """Puts one class's price on the studios just read: what its reader found, or what its pricing page says (studio_list.PRICES, by studio or
    brand). One that can't be read today keeps the last we had for KEEP_PRICE_DAYS. Returns what went wrong."""
    from bs4 import BeautifulSoup
    texts, problems = {}, []
    oldest = str(datetime.fromisoformat(stamp).date() - timedelta(days=KEEP_PRICE_DAYS))
    for slug, s in studios.items():
        source = PRICES.get(s["name"]) or PRICES.get(s.get("brand"))
        if source and not s.get("price"):
            url = source[0].format(page=s["url"].removesuffix("/schedule"))
            if url not in texts:
                try:
                    soup = BeautifulSoup(_get(url).text, "html.parser")
                    for x in soup(["script", "style"]):
                        x.extract()
                    texts[url] = re.sub(r"\s+", " ", soup.get_text(" "))
                except Exception as exc:  # noqa: BLE001 - a price is an extra: its classes are still good
                    texts[url] = ""
                    problems.append(f"{s['name']}: price: {type(exc).__name__}: {str(exc)[:120]}")
            s["price"], s["price_url"] = page_price(texts[url], *source[1:]), url
            if texts[url] and not s["price"]:
                problems.append(f"{s['name']}: no price on {url}")
        if s.get("price"):
            s["price_read"] = stamp
            continue
        for k in ("price", "price_url"):
            s.pop(k, None)
        was = old.get(slug) or {}
        if was.get("price") and was.get("price_read", "") >= oldest:
            s.update({k: was[k] for k in ("price", "price_url", "price_read") if k in was})
    return problems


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
    problems += add_prices(new, old, stamp)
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
    print(f"{sum(1 for s in studios.values() if s.get('price') or any(len(c) > 6 for c in s['classes']))} with a price")
    for p in problems:
        print(f"::warning::studio classes: {p}")
    return 0 if studios else 1


if __name__ == "__main__":
    sys.exit(main())
