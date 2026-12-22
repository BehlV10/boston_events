"""Hand-written facts about venues for their /venues/<slug>/ pages: venue_info.json.

Each entry is keyed by the venue page slug (venue_pages.venue_slug) and may hold:
  kind      what the place is, short ("Jazz club", "Board game café")
  about     one or two sentences we wrote ourselves; never copied from the venue's site
  website   the venue's own site (not a ticketing page)
  hours     opening hours in OpenStreetMap's opening_hours syntax ("Mo-Th 17:00-02:00; Fr-Sa 16:00-04:00")
  phone     as listed
  wheelchair  "yes" / "limited" / "no", from OpenStreetMap
  source    where hours/phone/wheelchair came from ("osm" = OpenStreetMap, © OpenStreetMap contributors, ODbL)
  checked   the date the entry was last looked over

Hours, phone and accessibility came from a Geofabrik OpenStreetMap extract matched by name and distance, each
match looked over by hand (wrong matches and odd hours dropped). Only the simple, common subset of the
opening_hours syntax is read here; an entry this can't read fully shows no hours rather than wrong ones.
A venue without an entry still gets a page: its description falls back to one built from its listings.
"""

import json
import os
import re

INFO_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venue_info.json")
DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_cache = {}


def load_info(path=INFO_FILE):
    if path not in _cache:
        try:
            with open(path, encoding="utf-8") as f:
                _cache[path] = json.load(f)
        except (OSError, ValueError):
            _cache[path] = {}
    return _cache[path]


def info_for(slug, path=INFO_FILE):
    return load_info(path).get(slug) or {}


_TIME = r"(\d{1,2}):(\d{2})"
_SPAN = re.compile(rf"^{_TIME}-{_TIME}$")
_DAY_SPEC = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?"


def _days(spec):
    """'Mo-Fr,Su' -> [0, 1, 2, 3, 4, 6], or None when it isn't a weekday list."""
    out = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, _, b = part.partition("-")
            if a not in DAYS or b not in DAYS:
                return None
            i, j = DAYS.index(a), DAYS.index(b)
            out.extend(DAYS.index(d) % 7 for d in (DAYS * 2)[i:i + ((j - i) % 7) + 1])
        elif part in DAYS:
            out.append(DAYS.index(part))
        else:
            return None
    return out


def parse_hours(text):
    """OpenStreetMap opening_hours -> [[(open_min, close_min), ...] for Mon..Sun], or None.

    Reads rules like "Mo-Th 17:00-02:00; Fr,Sa 16:00-04:00; Su off", "Mo-Su 10:00-18:00", "24/7" and
    "17:00-01:00" (every day). A close at or before the open, or past 24:00 ("26:00"), runs past midnight
    and is kept as minutes past the opening day's midnight. Later rules replace earlier ones for their days,
    as in OSM. Anything else (dates, holidays, "+", comments, sunset) makes the whole value unreadable."""
    if not text or not isinstance(text, str):
        return None
    text = text.strip()
    if text == "24/7":
        return [[(0, 1440)] for _ in range(7)]
    week = [None] * 7
    # Rules split on ";", and on ", " when the next part starts with a weekday ("Mo-Th 17:00-02:00, Fr 16:00-04:00").
    rules = [r.strip() for r in re.split(r";|(?<=\d),\s*(?=(?:Mo|Tu|We|Th|Fr|Sa|Su)\b)", text) if r.strip()]
    if not rules:
        return None
    for rule in rules:
        m = re.match(rf"^({_DAY_SPEC}(?:\s*,\s*{_DAY_SPEC})*)\s+(.+)$", rule)
        if m:
            days, times = _days(m.group(1).replace(" ", "")), m.group(2).strip()
        else:
            days, times = list(range(7)), rule
        if days is None:
            return None
        if times in ("off", "closed"):
            for d in days:
                week[d] = []
            continue
        spans = []
        for span in times.split(","):
            sm = _SPAN.match(span.strip())
            if not sm:
                return None
            h1, m1, h2, m2 = map(int, sm.groups())
            start, end = h1 * 60 + m1, h2 * 60 + m2
            if h1 > 24 or m1 > 59 or h2 > 30 or m2 > 59 or start >= 1440:
                return None
            if end <= start:
                end += 1440
            spans.append((start, end))
        for d in days:
            week[d] = spans
    return week


def _clock(mins):
    mins %= 1440
    h, m = divmod(mins, 60)
    if h == 0 and m == 0:
        return "midnight"
    if h == 12 and m == 0:
        return "noon"
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}{f':{m:02d}' if m else ''} {suffix}"


def _span_text(spans):
    if spans is None:
        return None
    if not spans:
        return "Closed"
    if spans == [(0, 1440)]:
        return "Open 24 hours"
    return ", ".join(f"{_clock(a)}–{_clock(b)}" for a, b in spans)


def hours_rows(week):
    """[(days label, hours text)] with runs of days that share hours joined: [("Mon–Thu", "5 PM–2 AM"), ...].
    Days with no rule at all are left out."""
    rows, i = [], 0
    while i < 7:
        text = _span_text(week[i])
        j = i
        while j + 1 < 7 and _span_text(week[j + 1]) == text:
            j += 1
        if text is not None:
            label = DAY_LABELS[i] if i == j else f"{DAY_LABELS[i]}–{DAY_LABELS[j]}"
            if i == 0 and j == 6:
                label = "Every day"
            rows.append((label, text))
        i = j + 1
    return rows


def schema_hours(week):
    """schema.org openingHours strings ("Mo-Th 17:00-02:00"); days with no rule left out."""
    out, i = [], 0
    while i < 7:
        spans = week[i]
        j = i
        while j + 1 < 7 and week[j + 1] == spans:
            j += 1
        if spans:
            days = DAYS[i] if i == j else f"{DAYS[i]}-{DAYS[j]}"
            for a, b in spans:
                out.append(f"{days} {a // 60 % 24:02d}:{a % 60:02d}-{b // 60 % 24:02d}:{b % 60:02d}")
        i = j + 1
    return out
