"""/free-museum-days/: free and pay-what-you-wish museum hours, by date and by who gets in.
Shared with nyc_events, which runs it for the NYC and SF pages.

Rules live in free_museum_days.json (hand-maintained, each checked on the museum's own page).
The page expands them into dated entries for the rest of this month and all of next month, and
lists the "any day, if you qualify" deals (state residents, kids, students, library card, EBT,
military) underneath. Chips filter both by who the visitor is.
"""
import calendar
import json
import os
from datetime import date, timedelta
from html import escape

import hub_theme
import line_icons

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "free_museum_days.json")
SLUG = "free-museum-days"

# (key, chip label, badge label). Order is the chip order on the page.
BOSTON_AUDIENCES = (
    ("everyone", "Everyone", "Everyone"),
    ("ma", "Massachusetts residents", "MA residents"),
    ("cambridge", "Cambridge residents", "Cambridge residents"),
    ("bostonkids", "Boston K–12 students", "Boston students"),
    ("students", "College students & teachers", "Students & teachers"),
    ("kids", "Kids & teens", "Kids"),
    ("bofa", "Bank of America", "Bank of America cardholders"),
    ("ebt", "EBT / WIC / ConnectorCare", "EBT"),
    ("military", "Military", "Military"),
)
# Wording, chips, and which wider groups a chip also shows (a Cambridge resident lives in Massachusetts;
# a Boston student is a Massachusetts kid). Everyone's entries show under every chip.
# The same module runs the NYC and SF pages in nyc_events, where CITIES holds those cities instead.
CITIES = {
    "boston": {
        "file": DATA_FILE, "place": "Boston", "place_long": "Boston and Cambridge", "audiences": BOSTON_AUDIENCES,
        "includes": {"cambridge": ("cambridge", "ma"), "bostonkids": ("bostonkids", "kids", "ma")},
        "needs": "a Massachusetts address, a Boston school ID, a college ID, an EBT card or a Bank of America card",
        "more": 'See <a href="../free/">free events in Boston</a> and our <a href="../things-to-do/">visitor\'s guide</a>.',
    },
}
AUDIENCES = BOSTON_AUDIENCES
AUDIENCE_LABEL = {k: badge for k, _, badge in AUDIENCES}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ALWAYS_CLOSED = ("12-25",)           # default; a data file's "always_closed" replaces it, a museum's "open_on" overrides
INCLUDES = CITIES["boston"]["includes"]
STALE_DAYS = 90                      # scripts/check_free_museum_days.py flags rules older than this


def load(path=None, city="boston"):
    with open(path or CITIES[city]["file"], encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("_city", city)
    return data


def _cfg(data):
    return CITIES[data.get("_city", "boston")]


def _nth_weekday(year, month, nth, weekday):
    """The nth (1-based) given weekday of a month, or None when the month has fewer; nth -1 is the last."""
    if nth == -1:
        last = date(year, month, calendar.monthrange(year, month)[1])
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    d = first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))
    return d if d.month == month else None


def _months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def rule_dates(when, start, end):
    """Every date from start to end (inclusive) a 'when' rule falls on."""
    kind = when.get("type")
    out = []
    if kind == "weekly":
        days = {WEEKDAYS.index(d) for d in when["days"]}
        months = set(when.get("months") or range(1, 13))
        d = start
        while d <= end:
            if d.weekday() in days and d.month in months:
                out.append(d)
            d += timedelta(days=1)
    elif kind == "monthly":
        skip = set(when.get("except_months") or ())
        for y, m in _months(start, end):
            if m in skip:
                continue
            nths = when["nth"] if isinstance(when["nth"], list) else [when["nth"]]   # [1, 2]: first two
            out += [d for d in (_nth_weekday(y, m, n, WEEKDAYS.index(when["day"])) for n in nths) if d]
    elif kind == "dates":
        out = [date.fromisoformat(s) for s in when["dates"]]
    elif kind == "first_full_weekend":   # the first Saturday always has its Sunday in the same month
        for y, m in _months(start, end):
            sat = _nth_weekday(y, m, 1, 5)
            out += [sat, sat + timedelta(days=1)]
    return sorted(d for d in out if start <= d <= end)


def occurrences(data, start, end):
    """Dated entries, sorted by day then time of day: free nights, monthly free days, Museums on Us."""
    out = []
    always = set(data.get("always_closed", ALWAYS_CLOSED))
    for m in data["museums"]:
        closed = set(m.get("closed") or ())
        for a, b in m.get("closed_ranges") or ():   # e.g. a garden's annual maintenance weeks
            d = date.fromisoformat(a)
            while d <= date.fromisoformat(b):
                closed.add(d.isoformat())
                d += timedelta(days=1)
        open_on = set(m.get("open_on") or ())
        for p in m["programs"]:
            if p["when"]["type"] == "anytime":
                continue
            for d in rule_dates(p["when"], start, end):
                iso = d.isoformat()
                if iso in closed or (f"{d:%m-%d}" in always and iso not in open_on):
                    continue
                out.append({"date": d, "museum": m["name"], "area": m.get("area", ""),
                            "url": p.get("url") or m["url"], "name": p["name"], "kind": p["kind"],
                            "who": p["who"], "time": (p.get("times") or {}).get(d.isoformat(), p.get("time", "")),
                            "book": p.get("book", ""), "detail": p.get("detail", "")})
    for prog in data.get("programs", []):
        if not prog.get("when"):
            continue
        for d in rule_dates(prog["when"], start, end):
            out.append({"date": d, "museum": prog["name"], "area": "", "url": prog["url"],
                        "name": prog.get("entry_name", "Free with your card"), "kind": "free", "who": prog["who"],
                        "time": prog.get("entry_time", "All day"), "book": "",
                        "detail": prog.get("entry_detail", "Bank of America and Merrill cardholders, at participating museums.")})
    return sorted(out, key=lambda e: (e["date"], _start_minutes(e["time"]), e["museum"]))


def _start_minutes(text):
    """Sort key for '5:30–8:30 PM', '10 AM–6 PM', 'All day' (all-day first)."""
    import re
    m = re.match(r"(\d{1,2})(?::(\d\d))?\s*(AM|PM)?", text or "")
    if not m:
        return -1
    h, mins = int(m.group(1)), int(m.group(2) or 0)
    ampm = m.group(3) or (re.search(r"\b(AM|PM)\b", text) or [None, None])[1]
    if ampm == "PM" and h != 12:
        h += 12
    return h * 60 + mins


def window(today):
    """The rest of this month and all of next month."""
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    return today, date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])


def month_title(today):
    start, end = window(today)
    a = start.strftime("%B")
    return f"{a} {start.year} & {end.strftime('%B %Y')}" if start.year != end.year else f"{a} & {end.strftime('%B %Y')}"


def any_day(data, today=None):
    """{audience: [(name, url, text)]}: deals with no fixed date, for the 'any day' section.
    Citywide programs (Boston Family Days, Card to Culture) first, then museums by name."""
    groups = {k: [] for k, _, _ in _cfg(data)["audiences"]}
    for m in data["museums"]:
        for p in m["programs"]:
            months = p["when"].get("months")
            if p["when"]["type"] == "anytime" and not (today and months and today.month not in months):
                label = "Free" if p["kind"] == "free" else "Pay what you wish"
                for w in p["who"]:
                    groups[w].append((m["name"], p.get("url") or m["url"], f"{label}. {p.get('detail', '')}".strip()))
        for w, text in (m.get("free_for") or {}).items():
            # "$1 for up to four people" is a price, not a "free for" group
            groups[w].append((m["name"], m["url"], f"{text}." if text.startswith("$") else f"Free for {text}."))
    for items in groups.values():
        items.sort(key=lambda i: i[0].removeprefix("The "))
    for prog in reversed(data.get("programs", [])):
        for w in prog["who"]:
            groups[w].insert(0, (prog["name"], prog["url"], prog["detail"]))
    return {k: v for k, v in groups.items() if v}


ICONS = {"everyone": "ticket", "nyc": "museum", "nys": "pin", "sf": "wave", "bay": "pin", "boston": "museum", "ma": "pin",
         "cambridge": "museum", "bostonkids": "book", "students": "book", "kids": "people", "library": "book", "bofa": "spark",
         "ebt": "spark", "military": "spark"}


def _hue(name):
    """A stable colour per museum for its monogram."""
    return sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 360


def _monogram(name):
    words = [w for w in name.replace("&", " ").split() if w[0].isalnum() and w.lower() not in ("the", "of", "and", "for")]
    letters = "".join(w[0] for w in words[:2]).upper() if len(words) > 1 else name[:2].title()
    return f'<span class="fm-mono" style="--h:{_hue(name)}" aria-hidden="true">{escape(letters)}</span>'


def _badges(who, kind, labels=None):
    labels = labels or AUDIENCE_LABEL
    tag = '<span class="fm-kind fm-free">Free</span>' if kind == "free" else '<span class="fm-kind fm-pwyw">Pay what you wish</span>'
    return tag + "".join(f'<span class="fm-who fm-who-{w}">{escape(labels[w])}</span>' for w in who)


def _card(e, labels=None):
    lines = []
    if e["detail"]:
        lines.append(f'<p class="fm-line">{escape(e["detail"])}</p>')
    if e["book"]:
        lines.append(f'<p class="fm-line fm-book">{escape(e["book"])}</p>')
    # "Pay what you wish" as a name would repeat its own badge
    name = "" if e["name"].lower().startswith("pay ") else f'<span class="fm-prog">{escape(e["name"])}</span>'
    area = f'<span class="fm-area">{escape(e["area"])}</span>' if e["area"] else ""
    time = f'<span class="fm-time">{escape(e["time"])}</span>' if e["time"] else ""
    return (f'<li class="fm-card fm-k-{e["kind"]}" data-who="{" ".join(e["who"])}">{_monogram(e["museum"])}'
            f'<div class="fm-body"><div class="fm-head"><h4><a href="{escape(e["url"])}" target="_blank" rel="noopener">'
            f'{escape(e["museum"])}</a></h4>{time}</div>{area}'
            f'<div class="fm-tags">{name}{_badges(e["who"], e["kind"], labels)}</div>'
            f'{"".join(lines)}</div></li>')


def calendar_html(entries, today, labels=None):
    parts, month = [], None
    by_day = {}
    for e in entries:
        by_day.setdefault(e["date"], []).append(e)
    for d, items in by_day.items():
        if (d.year, d.month) != month:
            if month:
                parts.append("</div>")
            month = (d.year, d.month)
            parts.append(f'<div class="fm-month"><h2 class="fm-mhead" id="m-{d:%Y-%m}">{d:%B} <span>{d:%Y}</span></h2>')
        rel = "Today" if d == today else ("Tomorrow" if d == today + timedelta(days=1) else "")
        parts.append(f'<section class="fm-day{" fm-today" if d == today else ""}" id="d-{d.isoformat()}" '
                     f'data-label="{escape(rel or d.strftime("%a %b %-d"))}">'
                     f'<h3 class="fm-date"><span class="fm-dow">{"Today" if d == today else d.strftime("%a")}</span>'
                     f'<span class="fm-dnum">{d.day}</span><span class="fm-mon">{d:%b}</span></h3>'
                     f'<ul class="fm-list">{"".join(_card(e, labels) for e in items)}</ul></section>')
    if month:
        parts.append("</div>")
    return "".join(parts)


def grid_html(entries, today):
    """Small month calendars with the free days marked; each marked day links to its entries below."""
    start, end = window(today)
    who_by_day = {}
    for e in entries:
        who_by_day.setdefault(e["date"], set()).update(e["who"])
    out = []
    for y, m in _months(start, end):
        cells = ['<span class="fm-g-dow">%s</span>' % w for w in ("S", "M", "T", "W", "T", "F", "S")]
        first = date(y, m, 1)
        cells += ['<span class="fm-g-pad"></span>'] * ((first.weekday() + 1) % 7)
        for n in range(1, calendar.monthrange(y, m)[1] + 1):
            d = date(y, m, n)
            cls = "fm-g" + (" fm-g-today" if d == today else "") + (" fm-g-past" if d < today else "")
            if d in who_by_day and d >= today:
                cells.append(f'<a class="{cls} fm-g-on" href="#d-{d.isoformat()}" data-who="{" ".join(sorted(who_by_day[d]))}" '
                             f'aria-label="{d:%B %-d}: free museum day">{n}</a>')
            else:
                cells.append(f'<span class="{cls}">{n}</span>')
        out.append(f'<div class="fm-gmonth"><h3>{first:%B %Y}</h3><div class="fm-grid">{"".join(cells)}</div></div>')
    return f'<div class="fm-grids">{"".join(out)}</div>'


def any_day_html(groups, audiences=AUDIENCES):
    out = []
    for key, chip, _ in audiences:
        items = groups.get(key)
        if not items:
            continue
        lis = "".join(f'<li><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a>'
                      f'<span class="fm-line">{escape(t)}</span></li>' for n, u, t in items)
        out.append(f'<section class="fm-any" data-who="{key}"><h3>'
                   f'{line_icons.tag(ICONS.get(key, "museum"), "fm-any-ico")}{escape(chip)} <span class="fm-count">{len(items)}</span></h3>'
                   f'<ul class="fm-anylist">{lis}</ul></section>')
    return f'<div class="fm-anygrid">{"".join(out)}</div>'


def chips_html(audiences=AUDIENCES):
    chips = ['<button type="button" class="fm-chip active" data-who="">Everything</button>']
    chips += [f'<button type="button" class="fm-chip" data-who="{k}">{escape(label)}</button>'
              for k, label, _ in audiences]
    return (f'<div class="fm-picker"><span class="fm-picker-label">Who\'s going?</span>'
            f'<div class="fm-chips" role="group" aria-label="Free for">{"".join(chips)}</div></div>')


def body_html(today, data=None, city="boston"):
    data = data or load(city=city)
    cfg = _cfg(data)
    labels = {k: badge for k, _, badge in cfg["audiences"]}
    has_pwyw = any(p["kind"] == "pwyw" for m in data["museums"] for p in m["programs"])
    kinds = "free and pay-what-you-wish" if has_pwyw else "free"
    start, end = window(today)
    entries = occurrences(data, start, end)
    checked = max(m["checked"] for m in data["museums"])
    checked_label = date.fromisoformat(checked).strftime("%B %-d, %Y")
    n_days = len({e["date"] for e in entries})
    n_places = len({e["museum"] for e in entries})
    nxt = entries[0] if entries else None
    next_html = (f'{escape("Today" if nxt["date"] == today else "Tomorrow" if nxt["date"] == today + timedelta(days=1) else nxt["date"].strftime("%a %b %-d"))}'
                 f' · {escape(nxt["museum"])}') if nxt else "—"
    return f"""<div class="fm-hero">
  <p class="fm-eyebrow">{escape(month_title(today))}</p>
  <h1>Free Museum Days in {escape(cfg["place"])}</h1>
  <p class="fm-lede">Every {kinds} museum day in {escape(cfg["place_long"])}, and who each one is free for.
  Some are open to everyone; others need {escape(cfg["needs"])}.</p>
  <div class="fm-stats">
    <div class="fm-stat"><b class="fm-n-days">{n_days}</b><span>days with free entry</span></div>
    <div class="fm-stat"><b class="fm-n-places">{n_places}</b><span>places</span></div>
    <div class="fm-stat fm-stat-next"><b class="fm-next">{next_html}</b><span>next up</span></div>
  </div>
  </div>
  {chips_html(cfg["audiences"])}
  <p class="fm-empty" hidden>Nothing dated for this group in these months. See <a href="#any-day">any-day deals</a> below.</p>
  <div class="fm-layout">
    <aside class="fm-side">{grid_html(entries, today)}
      <p class="fm-legend"><span class="fm-g fm-g-on">7</span> free museum day · tap to jump</p></aside>
    <div class="fm-calendar">{calendar_html(entries, today, labels)}</div>
  </div>
  <section id="any-day" class="fm-anyday">
    <h2>{"Free or pay-what-you-wish" if has_pwyw else "Free"} any day, if you qualify</h2>
    <p class="fm-lede">No date to wait for: these hold every day the museum is open.</p>
    {any_day_html(any_day(data, today), cfg["audiences"])}
  </section>
  <p class="fm-checked">Rules checked on each museum's own website on {escape(checked_label)}. Hours change on holidays and
  some free days need tickets booked ahead, so check the museum's page before you go. Looking for more?
  {cfg["more"]}</p>"""


def teaser_html(today, days=7, limit=6, data=None, city="boston"):
    """A small box for /free/ and /kids-family/: free-for-everyone museum entries in the next week."""
    try:
        data = data or load(city=city)
    except (OSError, ValueError):
        return ""
    entries = [e for e in occurrences(data, today, today + timedelta(days=days - 1)) if "everyone" in e["who"]]
    if not entries:
        return ""
    lis = "".join(f'<li><strong>{"Today" if e["date"] == today else e["date"].strftime("%a")}</strong> '
                  f'<a href="{escape(e["url"])}" target="_blank" rel="noopener">{escape(e["museum"])}</a> '
                  f'<span>{escape(e["name"])}{", " + escape(e["time"]) if e["time"] else ""}</span></li>'
                  for e in entries[:limit])
    return (f'<aside class="fm-teaser" data-foldbox="museums"><div class="fm-teaser-head fold-head"><h2>Free museum days this week</h2>'
            f'{hub_theme.fold_button("free museum days", shut=True)}</div><ul>{lis}</ul>'
            f'<a class="fm-teaser-all" href="../{SLUG}/">All free museum days, by who gets in free →</a></aside>')


CSS = """
  .fm-main { max-width: 1080px; margin: 0 auto; padding: 16px 16px 48px; }
  .fm-hero { margin: 10px 0 6px; padding: 26px 26px 22px; border-radius: 22px; color: #fff; position: relative; overflow: hidden;
             background: radial-gradient(120% 140% at 100% 0%, #f7b267 0%, rgba(247,178,103,0) 55%),
                         radial-gradient(90% 120% at 0% 100%, #4cc9a5 0%, rgba(76,201,165,0) 60%),
                         linear-gradient(135deg, #2b2d6e 0%, #6a3fa0 100%); }
  .fm-hero::after { content: ""; position: absolute; right: -40px; top: -40px; width: 220px; height: 220px; border-radius: 50%;
                    border: 28px solid rgba(255,255,255,.08); pointer-events: none; }
  .fm-eyebrow { margin: 0 0 6px; font-size: 12.5px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; opacity: .9; }
  .fm-hero h1 { font-size: clamp(1.7rem, 4.4vw, 2.6rem); line-height: 1.1; margin: 0 0 10px; color: #fff; letter-spacing: -.01em; }
  .fm-hero .fm-lede { color: rgba(255,255,255,.9); max-width: 640px; margin: 0; }
  .fm-lede { color: var(--muted); font-size: 1.02rem; line-height: 1.55; }
  .fm-stats { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
  .fm-stat { background: rgba(255,255,255,.14); backdrop-filter: blur(4px); border: 1px solid rgba(255,255,255,.22);
             border-radius: 14px; padding: 9px 14px; min-width: 96px; }
  .fm-stat b { display: block; font-size: 22px; line-height: 1.1; }
  .fm-stat-next b { font-size: 15px; padding-top: 4px; }
  .fm-stat span { font-size: 12px; opacity: .85; }
  .fm-picker { position: sticky; top: 0; z-index: 6; background: var(--bg); padding: 10px 0 8px; margin: 6px 0 0;
               display: flex; align-items: flex-start; gap: 10px; }
  .fm-picker-label { padding-top: 8px; font-weight: 800; font-size: 13px; white-space: nowrap; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; }
  .fm-chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .fm-chip { display: inline-flex; align-items: center; gap: 6px; padding: 7px 13px 7px 10px; border-radius: 999px;
             border: 1px solid var(--border); background: var(--card); color: var(--fg); font: inherit; font-size: 13.5px;
             cursor: pointer; transition: transform .12s, background .12s, border-color .12s; }
  .fm-chip:hover { transform: translateY(-1px); border-color: var(--accent); }
  .fm-chip.active { background: var(--fg); color: var(--bg); border-color: var(--fg); font-weight: 700; }
  .fm-layout { display: grid; grid-template-columns: 262px minmax(0, 1fr); gap: 28px; align-items: start; margin-top: 14px; }
  .fm-side { position: sticky; top: 64px; }
  .fm-grids { display: grid; gap: 14px; }
  .fm-gmonth { background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 12px 12px 10px; }
  .fm-gmonth h3 { margin: 0 0 8px; font-size: 14px; }
  .fm-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; text-align: center; font-size: 12.5px; }
  .fm-g-dow { color: var(--muted); font-size: 10.5px; font-weight: 700; padding-bottom: 2px; }
  .fm-g { display: grid; place-items: center; aspect-ratio: 1; border-radius: 9px; color: var(--muted); text-decoration: none; }
  .fm-g-past { opacity: .4; }
  .fm-g-on { background: #1c8047; color: #fff; font-weight: 800; transition: transform .12s, opacity .12s; }
  a.fm-g-on:hover { transform: scale(1.12); }
  .fm-g-today { box-shadow: inset 0 0 0 2px var(--accent); color: var(--fg); font-weight: 800; }
  .fm-g-on.fm-g-off { background: transparent; color: var(--muted); font-weight: 400; pointer-events: none; }
  .fm-legend { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); margin: 10px 2px 0; }
  .fm-legend .fm-g { width: 22px; }
  .fm-mhead { font-size: 28px; margin: 6px 0 6px; letter-spacing: -.01em; }
  .fm-mhead span { color: var(--muted); font-weight: 500; }
  .fm-month + .fm-month .fm-mhead { margin-top: 30px; }
  .fm-day { display: grid; grid-template-columns: 74px minmax(0, 1fr); gap: 14px; padding: 12px 0; scroll-margin-top: 72px;
            border-top: 1px dashed var(--border); }
  .fm-month .fm-day:first-of-type { border-top: 0; }
  .fm-day:target .fm-list { box-shadow: 0 0 0 3px var(--accent); }
  .fm-date { margin: 0; display: flex; flex-direction: column; align-items: center; padding: 8px 4px; border-radius: 14px;
             background: var(--card); border: 1px solid var(--border); position: sticky; top: 70px; text-align: center; align-self: start; }
  .fm-dow { font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .fm-dnum { font-size: 28px; font-weight: 800; line-height: 1.05; }
  .fm-mon { font-size: 12px; color: var(--muted); }
  .fm-today .fm-date { background: var(--fg); border-color: var(--fg); }
  .fm-today .fm-date span { color: var(--bg); }
  .fm-list, .fm-anylist { list-style: none; margin: 0; padding: 0; }
  .fm-list { display: grid; gap: 8px; border-radius: 16px; transition: box-shadow .2s; }
  .fm-card { display: flex; gap: 12px; padding: 12px 14px; background: var(--card); border: 1px solid var(--border);
             border-left: 4px solid var(--green, #2e7d32); border-radius: 14px; }
  .fm-k-pwyw { border-left-color: #e0a030; }
  .fm-mono { flex: 0 0 38px; height: 38px; border-radius: 12px; display: grid; place-items: center; font-weight: 800; font-size: 13.5px;
             color: hsl(var(--h) 55% 28%); background: hsl(var(--h) 70% 88%); letter-spacing: .02em; }
  .fm-body { min-width: 0; flex: 1; }
  .fm-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .fm-body h4 { margin: 0; font-size: 16px; line-height: 1.3; }
  .fm-body h4 a { color: var(--fg); text-decoration: none; }
  .fm-body h4 a:hover { text-decoration: underline; }
  .fm-time { flex: 0 0 auto; font-size: 12.5px; font-weight: 700; padding: 2px 9px; border-radius: 999px; background: var(--bg);
             border: 1px solid var(--border); white-space: nowrap; }
  .fm-area { display: block; color: var(--muted); font-size: 13px; margin-top: 1px; }
  .fm-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 7px; font-size: 14px; }
  .fm-prog { font-weight: 700; margin-right: 2px; }
  .fm-kind, .fm-who { font-size: 12px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); white-space: nowrap; }
  .fm-free { background: #1c8047; color: #fff; border-color: transparent; font-weight: 700; }
  .fm-pwyw { background: var(--amber-bg, #fdecc8); color: var(--amber-fg, #7a4b00); border-color: transparent; font-weight: 700; }
  .fm-line { display: block; color: var(--muted); font-size: 14px; line-height: 1.45; margin: 5px 0 0; }
  .fm-anyday { margin-top: 44px; }
  .fm-anyday > h2 { font-size: 28px; margin: 0 0 2px; letter-spacing: -.01em; }
  .fm-anygrid { columns: 2 340px; column-gap: 16px; margin-top: 14px; }
  .fm-any { break-inside: avoid; margin: 0 0 16px; background: var(--card); border: 1px solid var(--border); border-radius: 16px;
            padding: 6px 0 4px; }
  .fm-any h3 { display: flex; align-items: center; gap: 8px; font-size: 16px; margin: 6px 14px 4px; }
  .fm-any-ico { font-size: 18px; }
  .fm-count { margin-left: auto; font-size: 12px; color: var(--muted); font-weight: 600; background: var(--bg);
              border: 1px solid var(--border); border-radius: 999px; padding: 1px 8px; }
  .fm-anylist li { padding: 9px 14px; border-top: 1px solid var(--border); }
  .fm-anylist li:first-child { border-top: 0; }
  .fm-anylist a { font-weight: 700; color: var(--fg); text-decoration: none; }
  .fm-anylist a:hover { text-decoration: underline; }
  .fm-checked { color: var(--muted); font-size: 13.5px; margin-top: 28px; }
  [hidden] { display: none !important; }
  @media (max-width: 820px) {
    .fm-layout { grid-template-columns: minmax(0, 1fr); gap: 6px; }
    .fm-side { position: static; }
    .fm-grids { grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); }
    .fm-legend { display: none; }
  }
  @media (max-width: 560px) {
    .fm-hero { padding: 18px 16px 16px; border-radius: 18px; }
    .fm-hero .fm-lede { font-size: .95rem; line-height: 1.45; }
    .fm-stats { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 14px; }
    .fm-stat-next { grid-column: 1 / -1; }
    .fm-stat { padding: 6px 10px; min-width: 0; }
    .fm-stat b { font-size: 17px; }
    .fm-stat-next b { font-size: 14px; padding-top: 2px; }
    .fm-stat span { font-size: 11px; }
    .fm-picker { margin-left: -16px; margin-right: -16px; padding: 8px 16px; }
    .fm-picker-label { display: none; }
    .fm-chips { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
    .fm-chips::-webkit-scrollbar { display: none; }
    .fm-chip { flex: 0 0 auto; }
    .fm-grids { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; gap: 10px; margin: 0 -16px; padding: 0 16px; }
    .fm-gmonth { flex: 0 0 82%; scroll-snap-align: start; }
    .fm-day { grid-template-columns: 54px minmax(0, 1fr); gap: 10px; }
    .fm-dnum { font-size: 22px; }
    .fm-card { padding: 11px 12px; gap: 10px; }
    .fm-mono { flex-basis: 32px; height: 32px; font-size: 12px; border-radius: 10px; }
    .fm-head { flex-direction: column; gap: 4px; align-items: flex-start; }
  }
  .fm-teaser { margin: 18px 0 22px; padding: 14px 16px; border: 1px solid var(--border); border-radius: 14px; background: var(--card); }
  .fm-teaser-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 10px; }
  .fm-teaser.folded .fm-teaser-head { margin: 0; }
  .fm-teaser h2 { margin: 0; font-size: 18px; }
  .fm-teaser ul { list-style: none; margin: 0 0 12px; padding: 0; display: grid; gap: 8px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 270px), 1fr)); }
  .fm-teaser li { padding: 10px 12px; font-size: 14.5px; line-height: 1.4; border: 1px solid var(--border); border-radius: 10px; background: var(--bg); }
  .fm-teaser a { color: var(--accent); }
  .fm-teaser li a { color: var(--fg); font-weight: 700; text-decoration: none; }
  .fm-teaser li a:hover { color: var(--accent); text-decoration: underline; }
  .fm-teaser li strong { margin-right: 6px; color: var(--green); font-size: 13px; }
  .fm-teaser li span { display: block; color: var(--muted); font-size: 13.5px; }
  .fm-teaser-all { font-weight: 700; }
"""


def js(city="boston"):
    """The chip filter script, with this city's 'a wider group too' rules."""
    return _JS_TEMPLATE % json.dumps({k: list(v) for k, v in CITIES[city]["includes"].items()})


_JS_TEMPLATE = """<script>
(function () {
  var chips = document.querySelectorAll('.fm-chip');
  var INCLUDES = %s;
  function fits(list, who) {
    if (!who) return true;
    var want = (INCLUDES[who] || [who]).concat(['everyone']);
    return list.split(' ').some(function (w) { return want.indexOf(w) >= 0; });
  }
  function apply(who) {
    chips.forEach(function (c) {
      c.classList.toggle('active', c.dataset.who === who);
      if (c.dataset.who === who && c.parentNode.scrollWidth > c.parentNode.clientWidth)
        c.parentNode.scrollLeft = c.offsetLeft - (c.parentNode.clientWidth - c.offsetWidth) / 2;
    });
    var shown = 0, first = null, places = {};
    document.querySelectorAll('.fm-card').forEach(function (el) {
      el.hidden = !fits(el.dataset.who, who);
      if (!el.hidden) places[el.querySelector('h4').textContent] = 1;
    });
    document.querySelectorAll('.fm-day').forEach(function (d) {
      var any = d.querySelector('.fm-card:not([hidden])');
      d.hidden = !any; if (any) { shown++; first = first || [d, any]; }
    });
    document.querySelectorAll('a.fm-g-on').forEach(function (g) { g.classList.toggle('fm-g-off', !fits(g.dataset.who, who)); });
    var set = function (sel, v) { var el = document.querySelector(sel); if (el) el.textContent = v; };
    set('.fm-n-days', shown);
    set('.fm-n-places', Object.keys(places).length);
    set('.fm-next', first ? first[0].dataset.label + ' · ' + first[1].querySelector('h4').textContent : '—');
    document.querySelectorAll('.fm-month').forEach(function (m) { m.hidden = !m.querySelector('.fm-day:not([hidden])'); });
    document.querySelectorAll('.fm-any').forEach(function (s) { s.hidden = !fits(s.dataset.who, who); });
    document.querySelector('.fm-empty').hidden = shown > 0;
  }
  chips.forEach(function (c) {
    c.addEventListener('click', function () {
      apply(c.dataset.who);
      history.replaceState(null, '', c.dataset.who ? '#who=' + c.dataset.who : location.pathname + location.search);
    });
  });
  function fromHash() {   // a day link (#d-2026-12-17) keeps the current filter
    if (/^#d-/.test(location.hash)) return;
    var m = location.hash.match(/who=([a-z]+)/); apply(m ? m[1] : '');
  }
  window.addEventListener('hashchange', fromHash);
  if (/who=/.test(location.hash)) fromHash();
})();
</script>"""
JS = js("boston")
