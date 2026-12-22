"""'Before you go' notes for the weekend and markets pages: rain in the forecast and weekend T work.

refresh() runs during the scrape (scrapers._do_scrape_all) and saves .cache/travel_notes.json:
- the daily rain chance for the next week (Open-Meteo, downtown Boston), and
- this weekend's planned subway and light-rail work from the MBTA v3 alerts API (shuttles,
  suspensions and station closures: the changes that send someone another way, not elevator notices).
Pages only read that file (box_html), so building a page never touches the network, and a page
built without the file simply has no box.
"""
import html
import json
import os
import re
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import requests

EASTERN = ZoneInfo("America/New_York")
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "travel_notes.json")
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MBTA_ALERTS_URL = "https://api-v3.mbta.com/alerts"
MBTA_PARAMS = {"filter[route_type]": "0,1", "filter[activity]": "BOARD,EXIT,RIDE"}
MBTA_LINK = "https://www.mbta.com/alerts"
RAIN_LIKELY = 60          # % chance of rain that earns a warning
MAJOR_EFFECTS = ("SUSPENSION", "SHUTTLE", "STATION_CLOSURE")
MAX_CHANGES = 10
# route id -> (badge label, line colour); unknown ids show as themselves in grey
ROUTES = {
    "Red": ("Red", "#da291c"), "Mattapan": ("Mattapan", "#da291c"), "Orange": ("Orange", "#ed8b00"),
    "Blue": ("Blue", "#003da5"), "Green-B": ("Green B", "#00843d"), "Green-C": ("Green C", "#00843d"),
    "Green-D": ("Green D", "#00843d"), "Green-E": ("Green E", "#00843d"),
}
# "Green Line C Branch: ..." / "Blue Line: ..." - the badge already says which line
_LINE_PREFIX = re.compile(r"^(?:Red|Orange|Blue|Green|Mattapan)(?: Line)?(?: [A-E] Branch)?(?: Line)?:\s*")


def weekend_window(today):
    """(start, end) of the coming (or current) weekend: Friday 9 PM to Monday 5 AM, Eastern."""
    wd = today.weekday()   # Mon 0 .. Sun 6: Mon-Fri look ahead to Friday, Sat/Sun back to it
    friday = today + timedelta(days=4 - wd) if wd <= 4 else today - timedelta(days=wd - 4)
    start = datetime.combine(friday, dtime(21, 0), tzinfo=EASTERN)
    end = datetime.combine(friday + timedelta(days=3), dtime(5, 0), tzinfo=EASTERN)
    return start, end


def weekend_dates(today):
    """Friday, Saturday and Sunday of the weekend weekend_window(today) covers."""
    friday = weekend_window(today)[0].date()
    return {friday + timedelta(days=i) for i in range(3)}


def fetch_rain(session=None, days=7):
    """{date iso: max % chance of rain} for the next `days` days."""
    s = session or requests
    r = s.get(FORECAST_URL, params={"latitude": 42.36, "longitude": -71.06, "timezone": "America/New_York",
                                    "daily": "precipitation_probability_max", "forecast_days": days}, timeout=15)
    r.raise_for_status()
    daily = r.json().get("daily") or {}
    return {d: p for d, p in zip(daily.get("time") or [], daily.get("precipitation_probability_max") or [])
            if p is not None}


def _route_order(rid):
    return (list(ROUTES).index(rid) if rid in ROUTES else 99, rid)


def _when(s):
    try:
        t = datetime.fromisoformat(s) if s else None
    except ValueError:
        return None
    return t if t is None or t.tzinfo else t.replace(tzinfo=EASTERN)


def subway_changes(feed, start, end):
    """Shuttles, suspensions and station closures active at any point in [start, end).

    [{"routes": ["Blue"], "names": ["Blue"], "text": header, "type": effect}], at most MAX_CHANGES."""
    out, seen = [], set()
    for alert in feed.get("data") or []:
        a = alert.get("attributes") or {}
        kind = a.get("effect") or ""
        if kind not in MAJOR_EFFECTS:
            continue
        active = False
        for p in a.get("active_period") or []:
            lo, hi = _when(p.get("start")), _when(p.get("end"))
            if (lo is None or lo < end) and (hi is None or hi > start):
                active = True
                break
        if not active:
            continue
        text = re.sub(r"\s+", " ", a.get("header") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        routes = []
        for ie in a.get("informed_entity") or []:
            rid = ie.get("route")
            if rid and rid not in routes:
                routes.append(rid)
        routes.sort(key=_route_order)
        out.append({"routes": routes, "names": [ROUTES.get(r, (r,))[0] for r in routes], "text": text, "type": kind})
    # line-wide shuttles and suspensions before single-station closures, then Red, Orange, Blue, Green
    out.sort(key=lambda c: (c["type"] == "STATION_CLOSURE", [_route_order(r) for r in c["routes"][:1]], c["text"]))
    return out[:MAX_CHANGES]


def refresh(path=CACHE_PATH, session=None, now=None):
    """Fetch both and save them. Each half is kept from the last save when its fetch fails."""
    now = now or datetime.now(EASTERN)
    old = load(path) or {}
    notes = {"saved_at": now.isoformat()}
    try:
        notes["rain"] = fetch_rain(session)
    except Exception as e:
        print(f"travel notes: forecast unavailable ({e})")
        notes["rain"] = old.get("rain") or {}
    start, end = weekend_window(now.date())
    try:
        s = session or requests
        r = s.get(MBTA_ALERTS_URL, params=MBTA_PARAMS, headers={"Accept": "application/vnd.api+json"}, timeout=30)
        r.raise_for_status()
        notes["subway"] = {"weekend_of": start.date().isoformat(), "changes": subway_changes(r.json(), start, end)}
    except Exception as e:
        print(f"travel notes: MBTA alerts unavailable ({e})")
        notes["subway"] = old.get("subway") or {}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(notes, f, indent=1)
    return notes


def load(path=CACHE_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _day_label(d, today):
    return "Today" if d == today else ("Tomorrow" if d == today + timedelta(days=1) else d.strftime("%A"))


CSS = """
.before-you-go { border:1px solid var(--border, #d0d7de); border-radius:12px; padding:12px 16px; margin:12px auto 18px;
  max-width:760px; text-align:left; background:var(--card, transparent); color:var(--fg, inherit);
  font-size:.95rem; line-height:1.5; }
.before-you-go summary { cursor:pointer; min-height:28px; line-height:28px; }
.before-you-go[open] summary { margin-bottom:6px; }
.before-you-go p { margin:6px 0 0; font-size:.95rem; color:inherit; }
.before-you-go ul { margin:4px 0 0; padding-left:18px; }
.before-you-go .byg-route { display:inline-block; text-align:center; font-weight:700; color:#fff;
  border-radius:999px; padding:0 .5em; margin-right:4px; font-size:.8em; white-space:nowrap; }
.before-you-go .byg-more { color:var(--muted, #57606a); font-size:.9rem; }
.before-you-go .byg-more a { color:var(--accent, inherit); }
"""


def _badge(route_id, name):
    color = ROUTES.get(route_id, (None, "#5f6b7a"))[1]
    return f'<span class="byg-route" style="background:{color}">{html.escape(name)}</span>'


def box_html(notes, days, subway=False, today=None, now=None):
    """The 'Before you go' box for a page covering `days` (dates), or "" when there's nothing to say.

    Lists days in `days` with a likely chance of rain, and (subway=True) the weekend's planned T work
    when the saved notes are for this weekend."""
    if not notes:
        return ""
    now = now or datetime.now(EASTERN)
    today = today or now.date()
    first = today + timedelta(days=1) if (now.date() == today and now.hour >= 18) else today  # evening: today is done
    rain = notes.get("rain") or {}
    wet = [(d, rain[d.isoformat()]) for d in sorted(days)
           if d >= first and (rain.get(d.isoformat()) or 0) >= RAIN_LIKELY]
    items = [f"☔ {_day_label(d, today)}: {p}% chance of rain, so check outdoor events before heading out."
             for d, p in wet]
    changes = []
    if subway:
        sub = notes.get("subway") or {}
        start, _ = weekend_window(today)
        if sub.get("weekend_of") == start.date().isoformat():
            changes = (sub.get("changes") or [])[:MAX_CHANGES]
    if not items and not changes:
        return ""
    short = []
    if wet:
        names = [_day_label(d, today) for d, _ in wet]
        short.append("☔ Rain likely " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]))
    if changes:
        short.append(f"🚇 {len(changes)} T change{'s' if len(changes) != 1 else ''}")
    parts = ['<details class="before-you-go"><summary><strong>Before you go</strong> ' + html.escape(" · ".join(short)) + "</summary>"]
    if items:
        parts.append("<ul>" + "".join(f"<li>{html.escape(t)}</li>" for t in items) + "</ul>")
    if changes:
        parts.append("<p><strong>🚇 T changes this weekend</strong></p><ul>")
        for c in changes:
            routes = c.get("routes") or []
            names = c.get("names") or routes
            badges = "".join(_badge(r, n) for r, n in list(zip(routes, names))[:4])
            text = _LINE_PREFIX.sub("", c["text"]) if badges else c["text"]
            parts.append(f"<li>{badges}{html.escape(text)}</li>")
        parts.append(f'</ul><p class="byg-more">Times and details: <a href="{MBTA_LINK}" rel="noopener">MBTA service alerts</a>.</p>')
    parts.append("</details>")
    return "".join(parts)
