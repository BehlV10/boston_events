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
    name = "" if e["name"].lower().startswith("pay ") else f'<strong>{escape(e["name"])}</strong> '
    area = f' <span class="fm-area">· {escape(e["area"])}</span>' if e["area"] else ""
    return (f'<li class="fm-card" data-who="{" ".join(e["who"])}">'
            f'<div class="fm-time">{escape(e["time"])}</div>'
            f'<div class="fm-body"><h4><a href="{escape(e["url"])}" target="_blank" rel="noopener">{escape(e["museum"])}</a>{area}</h4>'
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
            parts.append(f'<div class="fm-month"><h2 id="m-{d:%Y-%m}">{d:%B %Y}</h2>')
        label = "Today" if d == today else ("Tomorrow" if d == today + timedelta(days=1) else d.strftime("%A"))
        parts.append(f'<section class="fm-day" id="d-{d.isoformat()}"><h3>{escape(label)} <span>{d:%b %-d}</span></h3>'
                     f'<ul class="fm-list">{"".join(_card(e, labels) for e in items)}</ul></section>')
    if month:
        parts.append("</div>")
    return "".join(parts)


def any_day_html(groups, audiences=AUDIENCES):
    out = []
    for key, chip, _ in audiences:
        items = groups.get(key)
        if not items:
            continue
        lis = "".join(f'<li><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a>'
                      f'<span class="fm-line">{escape(t)}</span></li>' for n, u, t in items)
        out.append(f'<section class="fm-any" data-who="{key}"><h3>{escape(chip)}</h3><ul class="fm-anylist">{lis}</ul></section>')
    return "".join(out)


def chips_html(audiences=AUDIENCES):
    chips = ['<button type="button" class="fm-chip active" data-who="">All</button>']
    chips += [f'<button type="button" class="fm-chip" data-who="{k}">{escape(label)}</button>' for k, label, _ in audiences]
    return f'<div class="fm-chips" role="group" aria-label="Free for">{"".join(chips)}</div>'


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
    return f"""<h1>Free Museum Days in {escape(cfg["place"])}</h1>
  <p class="fm-lede">Every {kinds} museum day in {escape(cfg["place_long"])} for {escape(month_title(today))}, and who each one is free for.
  Some are free for everyone; others need {escape(cfg["needs"])}.
  Pick who you are to see what you can get into.</p>
  {chips_html(cfg["audiences"])}
  <p class="fm-empty" hidden>Nothing dated for this group in these months. See <a href="#any-day">any-day deals</a> below.</p>
  <div class="fm-calendar">{calendar_html(entries, today, labels)}</div>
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
    return (f'<aside class="fm-teaser"><h2>Free museum days this week</h2><ul>{lis}</ul>'
            f'<a class="fm-teaser-all" href="../{SLUG}/">All free museum days, by who gets in free →</a></aside>')


CSS = """
  .fm-main { max-width: 860px; margin: 0 auto; padding: 16px 16px 40px; }
  .fm-main h1 { font-size: 2rem; margin: 12px 0 8px; }
  .fm-lede { color: var(--muted); font-size: 1.02rem; line-height: 1.55; }
  .fm-chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 16px 0 6px; position: sticky; top: 0; z-index: 5;
              background: var(--bg); padding: 8px 0; }
  .fm-chip { padding: 6px 13px; border-radius: 999px; border: 1px solid var(--border); background: transparent; color: var(--fg);
             font: inherit; font-size: 13.5px; cursor: pointer; }
  .fm-chip.active { border-color: var(--accent); color: var(--accent); font-weight: 700; }
  .fm-month h2 { font-size: 24px; margin: 28px 0 4px; }
  .fm-day { margin: 14px 0 0; scroll-margin-top: 70px; }
  .fm-day h3 { font-size: 16px; margin: 0 0 6px; }
  .fm-day h3 span { color: var(--muted); font-weight: 500; }
  .fm-list, .fm-anylist { list-style: none; margin: 0; padding: 0; background: var(--card); border: 1px solid var(--border);
                          border-radius: 12px; overflow: hidden; }
  .fm-card { display: flex; gap: 14px; padding: 11px 14px; border-top: 1px solid var(--border); }
  .fm-card:first-child, .fm-anylist li:first-child { border-top: 0; }
  .fm-time { flex: 0 0 112px; font-weight: 700; font-size: 14px; }
  .fm-body { min-width: 0; }
  .fm-body h4 { margin: 0; font-size: 15.5px; }
  .fm-body h4 a { color: var(--fg); text-decoration: underline; text-decoration-color: var(--border); text-underline-offset: 3px; }
  .fm-area { color: var(--muted); font-weight: 400; font-size: 13.5px; }
  .fm-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 4px; font-size: 14px; }
  .fm-kind, .fm-who { font-size: 12px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); white-space: nowrap; }
  .fm-free { background: var(--green, #2e7d32); color: #fff; border-color: transparent; font-weight: 700; }
  .fm-pwyw { background: var(--amber-bg, #fdecc8); color: var(--amber-fg, #7a4b00); border-color: transparent; font-weight: 700; }
  .fm-line { display: block; color: var(--muted); font-size: 14px; margin: 3px 0 0; }
  .fm-book::before { content: "Tickets: "; font-weight: 600; }
  .fm-anyday { margin-top: 40px; }
  .fm-anyday > h2 { font-size: 24px; margin: 0 0 4px; }
  .fm-any h3 { font-size: 17px; margin: 18px 0 6px; }
  .fm-anylist li { padding: 10px 14px; border-top: 1px solid var(--border); }
  .fm-anylist a { font-weight: 650; color: var(--fg); }
  .fm-checked { color: var(--muted); font-size: 13.5px; margin-top: 28px; }
  [hidden] { display: none !important; }
  @media (max-width: 560px) { .fm-card { flex-direction: column; gap: 2px; } .fm-time { flex-basis: auto; }
    .fm-chips { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; margin-left: -16px; margin-right: -16px; padding: 8px 16px; }
    .fm-chip { flex: 0 0 auto; } }
  .fm-teaser { margin: 18px 0 22px; padding: 14px 16px; border: 1px solid var(--border); border-radius: 14px; background: var(--card); }
  .fm-teaser h2 { margin: 0 0 8px; font-size: 18px; }
  .fm-teaser ul { list-style: none; margin: 0 0 8px; padding: 0; }
  .fm-teaser li { padding: 3px 0; font-size: 14.5px; }
  .fm-teaser li strong { display: inline-block; min-width: 46px; }
  .fm-teaser li span { color: var(--muted); }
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
    var shown = 0;
    document.querySelectorAll('.fm-card').forEach(function (el) {
      el.hidden = !fits(el.dataset.who, who);
    });
    document.querySelectorAll('.fm-day').forEach(function (d) {
      var any = d.querySelector('.fm-card:not([hidden])');
      d.hidden = !any; if (any) shown++;
    });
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
  function fromHash() { var m = location.hash.match(/who=([a-z]+)/); apply(m ? m[1] : ''); }
  window.addEventListener('hashchange', fromHash);
  if (/who=/.test(location.hash)) fromHash();
})();
</script>"""
JS = js("boston")
