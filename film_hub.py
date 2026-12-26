"""The /film/ page: every movie showtime we know of around Boston, one day at a time.

Ported from nyc_events (film_hub.py there). Listings come in two shapes. Regular showtimes
(`film_only`: one film at one cinema on one day, with its start times either in `showtimes` or in
a "Showtimes on Nov 25: 3:15pm, 6:15pm" description) appear here only. Special screenings (Q&As,
35mm prints, festivals, movie parties, repertory one-offs) are ordinary calendar events and appear
here and on the main calendar. The page groups both by day, then film, then theater, so a movie
playing at five cinemas reads as one entry with five rows of times.

Above the day picker, a "Special screenings" carousel (like Comedy's headliners) shows the next two
weeks' one-off film events: premieres, Q&As, 35mm/70mm prints, festivals and movie parties.
"""

import re
from datetime import datetime, timedelta
from html import escape

from scrapers import EASTERN
import hub_theme
import near_words

CARD_LIMIT = 8000   # listings handed to the page (two weeks of showtimes, all cinemas)
MAX_DAYS = 14
FEATURED_MAX = 18
FEATURED_DAYS = 14

_CITY_ORDER = ("boston", "cambridge", "somerville", "brookline", "other")
_CITY_SHORT = {"boston": "Boston", "cambridge": "Cambridge", "somerville": "Somerville",
               "brookline": "Brookline", "other": "Greater Boston"}

# Theaters whose calendars we read for film. Specials elsewhere (libraries, bars, meetups) still show
# in the day lists, but only these (or anything tagged Q&A/35mm/premiere/...) go in the carousel.
CINEMAS = ("alamo drafthouse", "brattle", "coolidge", "somerville theatre", "capitol theatre", "harvard film archive",
           "amc ", "regal", "showcase", "landmark", "kendall square cinema", "apple cinemas", "west newton cinema",
           "dedham community", "museum of fine arts", "mfa", "ica boston", "institute of contemporary art", "cinema")

_SPECIAL_TAGS = (
    ("q&a", re.compile(r"(?i)\b(q\s?&\s?a|in person|conversation|talkback|discussion|introduced|intro by|filmmaker)\b"), "Q&A / guest"),
    ("35mm", re.compile(r"(?i)\b(35|70|16)\s?mm\b"), None),
    ("premiere", re.compile(r"(?i)\b(premiere|sneak|preview|advance screening|early access|fan event)\b"), "Premiere / preview"),
    ("festival", re.compile(r"(?i)\bfestival\b"), "Festival"),
    ("party", re.compile(r"(?i)\b(party|sing-?along|quote-?along|marathon|movie party|brunch)\b"), "Movie party"),
    ("imax", re.compile(r"(?i)\b(imax|dolby cinema|70mm)\b"), "IMAX / Dolby"),
)

_PREFIX_RE = re.compile(r"(?i)^(?:brattle|coolidge|hfa|film|movie|screening|movie night)\s*[:\-–]\s*")
_PAREN_RE = re.compile(r"\s*[\(\[][^)\]]*[\)\]]")
_TAIL_RE = re.compile(r"(?i)\s*(?:[+|–—-]\s*(?:q&a|live|intro|discussion|post-film|panel).*|\s+(?:in\s+)?(?:35|70|16)\s?mm.*|:\s*the imax experience)$")
_SHOWTIMES_RE = re.compile(r"(?i)showtimes on [^:]+:\s*(.+)$")
# "Also Sat, Nov 28 · Sun, Nov 29" / "Showtimes on Nov 27: ..." are schedule text, not a description.
_NOT_A_BLURB_RE = re.compile(r"(?i)^also\b|showtimes on ")
_CLOCK_RE = re.compile(r"(?i)(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m?\.?")


def film_key(name):
    """'Brattle: VERTIGO (35mm)' and 'Vertigo' -> same key."""
    t = _PREFIX_RE.sub("", (name or "").strip())
    t = _PAREN_RE.sub("", t)
    t = _TAIL_RE.sub("", t)
    t = re.sub(r"(?i)^the\s+", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def display_title(name):
    t = _PREFIX_RE.sub("", (name or "").strip()).strip()
    if t.isupper() and len(t) > 3:
        t = re.sub(r"\b([A-Z])([A-Z']*)\b", lambda m: m.group(1) + m.group(2).lower(), t)
    return t


def theater_name(e):
    v = (e.get("venue") or e.get("_source_venue") or "").strip()
    v = re.sub(r"\s*\((?=[^)]*\d)[^)]*\)\s*$", "", v)
    v = re.sub(r"(?i)\s*\((?:own calendar|events)\)$", "", v)
    return v or "Boston cinema"


def _is_cinema(theater):
    low = theater.lower()
    return any(k in low for k in CINEMAS)


def special_tags(e):
    blob = f"{e.get('name') or ''} {e.get('film_note') or ''}"
    tags = []
    for _key, rx, label in _SPECIAL_TAGS:
        m = rx.search(blob)
        if m:
            tag = label or m.group(0).replace(" ", "").lower()
            if tag not in tags:
                tags.append(tag)
    return tags


def _start(e):
    t = e.get("_time")
    if isinstance(t, datetime):
        return t.astimezone(EASTERN) if t.tzinfo else t.replace(tzinfo=EASTERN)
    try:
        return datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(EASTERN)
    except (TypeError, ValueError):
        return None


def _times(e):
    """Every start time of a listing: the `showtimes` list, else the 'Showtimes on ...' line, else its date."""
    out = []
    for raw in e.get("showtimes") or []:
        try:
            out.append(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(EASTERN))
        except (TypeError, ValueError):
            continue
    if out:
        return sorted(out)
    start = _start(e)
    if not start:
        return []
    m = _SHOWTIMES_RE.search(str(e.get("description") or ""))
    if m:
        for c in _CLOCK_RE.finditer(m.group(1)):
            h, mi, ap = int(c.group(1)), int(c.group(2) or 0), c.group(3).lower()
            if ap == "p" and h != 12:
                h += 12
            elif ap == "a" and h == 12:
                h = 0
            out.append(start.replace(hour=h, minute=mi, second=0, microsecond=0))
    return sorted(set(out)) or [start]


def _when(t):
    return t.strftime("%-I:%M%p").lower().replace(":00", "")


def _city(e, city_of):
    c = city_of(e) if city_of else "other"
    return c if c in _CITY_SHORT else "other"


def group_showings(events, city_of=None):
    """{day: {film_key: {"title", "special", "tags", "desc", "image", "theaters": {theater: {...}}}}}."""
    days = {}
    # One picture per film, from whichever cinema has one (Alamo's poster also fronts the AMC rows)
    images = {}
    for e in events:
        if str(e.get("image") or "").startswith("http"):
            images.setdefault(film_key(e.get("name")), e["image"])
    for e in events:
        times = _times(e)
        k = film_key(e.get("name"))
        if not times or not k:
            continue
        theater = theater_name(e)
        city = _city(e, city_of)
        tags = special_tags(e)
        special = bool(tags) or not e.get("film_only")
        for t in times:
            day = days.setdefault(t.date(), {})
            film = day.setdefault(k, {"title": display_title(e.get("name")), "special": False, "tags": [],
                                      "theaters": {}, "desc": "", "image": ""})
            if len(display_title(e.get("name"))) < len(film["title"]):
                film["title"] = display_title(e.get("name"))  # the plainest spelling reads best
            film["special"] = film["special"] or special
            film["tags"] += [x for x in tags if x not in film["tags"]]
            desc = re.sub(r"\s+", " ", str(e.get("description") or "")).strip()
            if not film["desc"] and desc and not _NOT_A_BLURB_RE.search(desc):
                film["desc"] = desc[:220]
            if not film["image"]:
                film["image"] = e["image"] if str(e.get("image") or "").startswith("http") else images.get(k, "")
            row = film["theaters"].setdefault(theater, {"city": city, "times": {}, "special": False, "url": e.get("url")})
            row["special"] = row["special"] or special
            row["times"].setdefault(t.strftime("%H:%M"), (t, e.get("ticket_url") or e.get("url")))
    return days


def featured_screenings(events, today=None, limit=FEATURED_MAX):
    """The next two weeks' special screenings at cinemas (or tagged anywhere), one card per film."""
    today = today or datetime.now(EASTERN).date()
    horizon = today + timedelta(days=FEATURED_DAYS)
    picked = {}
    for e in events:
        if e.get("film_only"):
            continue
        t = _start(e)
        k = film_key(e.get("name"))
        if not t or not k or not (today <= t.date() <= horizon):
            continue
        theater = theater_name(e)
        tags = special_tags(e)
        if not tags and not _is_cinema(theater):
            continue
        score = (0 if tags else 1, t)
        cur = picked.get(k)
        if cur is None or score < cur["score"]:
            picked[k] = {"score": score, "title": display_title(e.get("name")), "theater": theater, "t": t,
                         "url": e.get("ticket_url") or e.get("url") or "", "tags": tags,
                         "image": e.get("image") if str(e.get("image") or "").startswith("http") else "",
                         "more": 0}
        else:
            cur["more"] += 1
    out = sorted(picked.values(), key=lambda x: x["score"])[:limit]
    return sorted(out, key=lambda x: x["t"])


def _feat_card(f, today):
    d = f["t"].date()
    day = "Today" if d == today else "Tomorrow" if d == today + timedelta(days=1) else f["t"].strftime("%a, %b %-d")
    when = f"{day} · {_when(f['t'])}"
    tag = f'<span class="fh-tag">{escape(f["tags"][0])}</span>' if f["tags"] else ""
    url = escape(f["url"]) if f["url"] else ""
    img = (f'<img src="{escape(f["image"])}" alt="" loading="lazy" '
           f'onerror="this.parentNode.classList.add(\'fh-ph\');this.remove()">') if f["image"] else ""
    media_cls = "fh-media" + ("" if f["image"] else " fh-ph")
    media = (f'<a class="{media_cls}" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
             if url else f'<div class="{media_cls}" aria-hidden="true">') + img + \
            f'<span class="fh-date">{escape(f["t"].strftime("%a %b %-d"))}</span>{tag}' + ("</a>" if url else "</div>")
    title = f'<a href="{url}" target="_blank" rel="noopener">{escape(f["title"])}</a>' if url else escape(f["title"])
    more = f' <span class="fh-more">+{f["more"]} more</span>' if f["more"] else ""
    return (f'<article class="fh-card">{media}<div class="fh-body"><h3 class="fh-title">{title}</h3>'
            f'<div class="fh-venue">{escape(f["theater"])}</div><div class="fh-when">{escape(when)}{more}</div></div></article>')


def _day_label(d, today):
    delta = (d - today).days
    if delta == 0:
        return "Today", d.strftime("%a %-d")
    if delta == 1:
        return "Tomorrow", d.strftime("%a %-d")
    return d.strftime("%a"), d.strftime("%b %-d")


def render_body(events, city_of=None, query="", title="Movies & Film in Boston", subtitle="", today=None):
    today = today or datetime.now(EASTERN).date()
    events = [dict(e) for e in events[:CARD_LIMIT]]
    import film_posters
    film_posters.fill(events)   # Wikipedia and TMDB posters for listings without a picture (cached lookups only)
    days = group_showings(events, city_of)
    day_keys = sorted(d for d in days if d >= today)[:MAX_DAYS]
    films_all, theaters_all, n_times, cities = set(), set(), 0, set()
    theater_cities = {}
    sections, tabs = [], []
    for i, d in enumerate(day_keys):
        films = days[d]
        # Most showings first (special screenings already lead the page in the carousel)
        order = sorted(films.items(), key=lambda kv: (-sum(len(r["times"]) for r in kv[1]["theaters"].values()),
                                                      -len(kv[1]["theaters"]), kv[1]["title"].lower()))
        blocks = []
        for k, f in order:
            films_all.add(k)
            rows = []
            for th, r in sorted(f["theaters"].items(), key=lambda kv: (_CITY_ORDER.index(kv[1]["city"]), kv[0].lower())):
                theaters_all.add(th)
                theater_cities.setdefault(th, r["city"])
                cities.add(r["city"])
                n_times += len(r["times"])
                times = "".join(
                    f'<a class="film-time" data-t="{t.isoformat()}" href="{escape(url or "#")}" target="_blank" rel="noopener">{_when(t)}</a>'
                    for _hm, (t, url) in sorted(r["times"].items()))
                rows.append(
                    f'<li class="film-row" data-city="{r["city"]}" data-theater="{escape(th)}" data-kind="{"special" if r["special"] else "regular"}">'
                    f'<span class="film-theater">{escape(th)}<span class="film-boro"> · {escape(_CITY_SHORT[r["city"]])}</span></span>'
                    f'<span class="film-times">{times}</span></li>')
            tags = "".join(f'<span class="film-tag">{escape(x)}</span>' for x in f["tags"][:3])
            n_th = len(f["theaters"])
            count = f'<span class="film-count">{n_th} theaters</span>' if n_th > 1 else ""
            q = escape(f"{f['title']} {' '.join(f['theaters'])}".lower())
            desc = f'<p class="film-desc">{escape(f["desc"])}</p>' if f["desc"] else ""
            first_url = next(iter(f["theaters"].values()))["url"]
            poster = (f'<span class="film-poster"><img src="{escape(f["image"])}" alt="" loading="lazy" '
                      f'onerror="this.parentNode.classList.add(\'film-poster-ph\');this.remove()"></span>'
                      if f["image"] else '<span class="film-poster film-poster-ph" aria-hidden="true"></span>')
            blocks.append(
                f'<article class="film-card{" film-special" if f["special"] else ""}" data-q="{q}">{poster}<div class="film-main">'
                f'<div class="film-head"><h3><a href="{escape(first_url or "#")}" target="_blank" rel="noopener">{escape(f["title"])}</a></h3>{tags}{count}</div>'
                f'{desc}<ul class="film-rows">{"".join(rows)}</ul></div></article>')
        big, small = _day_label(d, today)
        tabs.append(f'<button type="button" class="film-day-tab{" active" if i == 0 else ""}" data-day="{d.isoformat()}">'
                    f'<strong>{big}</strong><span>{small}</span></button>')
        sections.append(f'<section class="film-day{" active" if i == 0 else ""}" data-day="{d.isoformat()}">'
                        f'<h2 class="film-day-title">{d.strftime("%A, %B")} {d.day}</h2>'
                        f'<div class="film-grid">{"".join(blocks)}</div>'
                        f'<p class="film-empty" hidden>Nothing matches these filters on this day.</p></section>')

    feats = featured_screenings(events, today)
    carousel = ""
    if feats:
        carousel = f"""<div class="fh-feat-box" data-foldbox="featured"><div class="fh-carousel-head fold-head"><span class="fh-eyebrow">Special screenings · next two weeks</span>
      <div class="fh-arrows"><button type="button" class="fh-arrow fold-extra" data-dir="-1" aria-label="Scroll left">‹</button><button type="button" class="fh-arrow fold-extra" data-dir="1" aria-label="Scroll right">›</button>{hub_theme.fold_button("special screenings")}</div></div>
    <div class="fh-carousel" id="fh-carousel">{"".join(_feat_card(f, today) for f in feats)}</div></div>"""
    hero = f"""<div class="film-hero"><div class="film-hero-inner">
    <div class="film-hero-top">
      <h1>{escape(title)}</h1>
      {f'<p class="film-sub">{escape(subtitle)}</p>' if subtitle else ""}
      <div class="film-stats"><span><strong>{len(films_all):,}</strong> films</span><span><strong>{len(theaters_all):,}</strong> theaters</span><span><strong>{n_times:,}</strong> showtimes</span><span><strong>{len(feats)}</strong> special screenings</span></div>
    </div>
    {carousel}
  </div></div>"""

    chips = "".join(f'<button type="button" class="film-chip" data-city="{c}">{_CITY_SHORT[c]}</button>'
                    for c in _CITY_ORDER if c in cities)
    by_city = {}
    for th, c in theater_cities.items():
        by_city.setdefault(c, []).append(th)
    th_groups = []
    for c in _CITY_ORDER:
        if c not in by_city:
            continue
        items = "".join(
            f'<label class="film-th-opt"><input type="checkbox" class="film-th-chk" value="{escape(th)}" checked><span>{escape(th)}</span></label>'
            for th in sorted(by_city[c], key=str.lower))
        th_groups.append(f'<div class="film-th-grp"><div class="film-th-boro">{escape(_CITY_SHORT[c])}</div>{items}</div>')
    theater_picker = (
        '<div class="film-th-wrap">'
        f'<button type="button" class="film-th-btn" id="film-th-btn" aria-expanded="false">Theaters <span id="film-th-badge">All ({len(theaters_all)})</span> ▾</button>'
        '<div class="film-th-panel" id="film-th-panel" hidden><div class="film-th-actions">'
        '<button type="button" class="film-th-act" id="film-th-all">Select all</button>'
        '<button type="button" class="film-th-act" id="film-th-none">Clear</button>'
        '<button type="button" class="film-th-act" id="film-th-done">Done</button></div>'
        f'<div class="film-th-list">{"".join(th_groups)}</div></div></div>'
    ) if theaters_all else ""
    filters = f"""<div class="film-wrap"><div class="film-filters">
    <div class="film-days" role="tablist" aria-label="Pick a day">{"".join(tabs)}</div>
    <div class="film-controls">
      <input type="search" class="film-search" placeholder="Search a movie or theater…" aria-label="Search movies or theaters">
      {theater_picker}
      <div class="film-chip-row" role="group" aria-label="Kind of screening">
        <button type="button" class="film-kind active" data-kind="all">All showtimes</button>
        <button type="button" class="film-kind" data-kind="special">Special screenings</button>
      </div>
      <div class="film-chip-row" role="group" aria-label="Filter by city">
        <button type="button" class="film-chip active" data-city="all">All cities</button>{chips}
      </div>
    </div>
  </div>"""
    body = "\n".join(sections) or "<p>No showtimes right now. The full calendar has everything.</p>"
    body += ('<p class="film-note">Times come from each theater\'s own calendar and refresh every few hours; tap a time for '
             'tickets. Special screenings (Q&amp;As, 35mm, premieres, festivals) are also on the main calendar.</p>' + (film_posters.CREDIT_HTML if film_posters.uses_tmdb(hero + body) else "") + '</div>')
    return hero, filters, body


FILM_CSS = """
  body.film-hub { --film-gold:#f5c26b; --film-gold-ink:#1a1206; --film-line:#262b3a; --film-tag-bg:#3a2c12; }
  [data-theme="light"] body.film-hub, html[data-theme="light"] body.film-hub {
    --film-gold:#8a5a0a; --film-gold-ink:#fff; --film-line:#e2e6ef; --film-tag-bg:#fdf1d8; }
  body.film-hub main { max-width:none; padding:0 0 56px; }
  body.film-hub .hub-grid { display:block; }
  .film-hero { color:#fff; padding:26px 20px 24px; border-bottom:1px solid rgba(255,255,255,.08);
    background: radial-gradient(ellipse 70% 90% at 50% 0%, rgba(245,194,107,.22) 0%, rgba(229,72,77,.10) 40%, rgba(10,10,14,.96) 100%),
                repeating-linear-gradient(90deg, #0d0d12 0 22px, #111118 22px 24px); }
  .film-hero-inner, .film-wrap { max-width:1180px; margin:0 auto; }
  .film-wrap { padding:0 20px; }
  .film-hero-top { text-align:center; margin-bottom:18px; }
  .film-hero-badge { display:inline-block; font-size:12px; letter-spacing:.14em; color:#f5c26b; font-weight:800; margin-bottom:6px; }
  .film-hero h1 { color:#fff; font-size:clamp(26px,4vw,38px); margin:0 0 6px; letter-spacing:-.01em; }
  .film-sub { margin:0 auto 10px; max-width:720px; color:rgba(255,255,255,.75); font-size:14.5px; }
  .film-stats { display:flex; justify-content:center; gap:8px 20px; flex-wrap:wrap; color:rgba(255,255,255,.7); font-size:14px; }
  .film-stats strong { color:#fff; font-size:18px; }
  .fh-carousel-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:10px; }
  .fh-eyebrow { font-size:11px; font-weight:800; letter-spacing:.1em; text-transform:uppercase; color:rgba(255,255,255,.78); }
  .fh-arrows { display:flex; gap:6px; }
  .fh-arrow { width:32px; height:32px; border-radius:50%; border:1px solid rgba(255,255,255,.24); background:rgba(0,0,0,.5); color:#fff;
    font-size:18px; line-height:1; cursor:pointer; display:grid; place-items:center; }
  .fh-arrow:hover { background:#f5c26b; border-color:#f5c26b; color:#1a1206; }
  .fh-carousel { display:flex; gap:12px; overflow-x:auto; scroll-behavior:smooth; scroll-snap-type:x mandatory; scrollbar-width:none; padding-bottom:4px; }
  .fh-carousel::-webkit-scrollbar { display:none; }
  .fh-card { flex:0 0 230px; scroll-snap-align:start; background:rgba(18,18,24,.9); border:1px solid rgba(255,255,255,.13); border-radius:12px;
    overflow:hidden; display:flex; flex-direction:column; transition:transform .15s ease, border-color .15s ease; }
  .fh-card:hover { transform:translateY(-2px); border-color:rgba(245,194,107,.6); }
  .fh-media { position:relative; display:block; aspect-ratio:16/10; overflow:hidden; text-decoration:none; background:#16131a; }
  .fh-media img { width:100%; height:100%; object-fit:cover; display:block; }
  .fh-ph { display:flex; align-items:center; justify-content:center;
    background: radial-gradient(circle at 50% 30%, rgba(245,194,107,.45), rgba(229,72,77,.18) 45%, #15121a 100%); }
  .fh-ph::before { content:""; width:38px; height:38px; background:#fff; opacity:.75; -webkit-mask:var(--li) center/contain no-repeat; mask:var(--li) center/contain no-repeat; }
  .fh-date { position:absolute; top:8px; left:8px; font-size:11px; font-weight:700; background:rgba(0,0,0,.68); color:#fff;
    border:1px solid rgba(255,255,255,.16); border-radius:999px; padding:2px 8px; }
  .fh-tag { position:absolute; top:8px; right:8px; font-size:10.5px; font-weight:800; color:#f5c26b; background:rgba(26,18,6,.82);
    border:1px solid rgba(245,194,107,.45); border-radius:999px; padding:2px 7px; }
  .fh-body { padding:11px 13px 13px; display:flex; flex-direction:column; gap:4px; flex:1; }
  .fh-title { margin:0; font-size:15px; line-height:1.25; font-weight:750; color:#fff; display:-webkit-box; -webkit-line-clamp:2;
    -webkit-box-orient:vertical; overflow:hidden; min-height:37px; }
  .fh-title a { color:inherit; text-decoration:none; } .fh-title a:hover { color:#f5c26b; }
  .fh-venue { font-size:12.5px; color:rgba(255,255,255,.7); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .fh-when { margin-top:auto; padding-top:4px; font-size:12.5px; font-weight:700; color:#f5c26b; }
  .fh-more { color:rgba(255,255,255,.55); font-weight:600; }

  .film-filters { position:sticky; top:0; z-index:5; background:var(--bg); padding:12px 0 10px; border-bottom:1px solid var(--film-line); margin-bottom:14px; }
  .film-days { display:flex; gap:6px; overflow-x:auto; padding-bottom:6px; scrollbar-width:thin; }
  .film-day-tab { flex:0 0 auto; display:flex; flex-direction:column; align-items:center; min-width:64px; padding:6px 10px; border-radius:10px;
    border:1px solid var(--film-line); background:var(--card); color:var(--muted); cursor:pointer; font:inherit; }
  .film-day-tab strong { color:var(--fg); font-size:14px; } .film-day-tab span { font-size:12px; }
  .film-day-tab.active { border-color:var(--film-gold); background:color-mix(in srgb, var(--film-gold) 14%, var(--card)); }
  .film-day-tab.active strong { color:var(--film-gold); }
  .film-controls { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin-top:6px; }
  .film-search { flex:1 1 220px; min-width:180px; padding:8px 12px; border-radius:999px; border:1px solid var(--film-line); background:var(--card); color:var(--fg); font:inherit; }
  .film-chip-row { display:flex; flex-wrap:wrap; gap:6px; }
  .film-chip, .film-kind { padding:5px 12px; border-radius:999px; border:1px solid var(--film-line); background:var(--card); color:var(--muted); cursor:pointer; font:inherit; font-size:13px; }
  .film-chip.active, .film-kind.active { background:var(--film-gold); border-color:var(--film-gold); color:var(--film-gold-ink); font-weight:600; }
  .film-th-wrap { position:relative; }
  .film-th-btn { padding:6px 13px; border-radius:999px; border:1px solid var(--film-line); background:var(--card); color:var(--fg); cursor:pointer; font:inherit; font-size:13px; font-weight:600; }
  .film-th-btn.filtered { border-color:var(--film-gold); color:var(--film-gold); }
  .film-th-panel { position:absolute; left:0; top:calc(100% + 6px); z-index:30; width:min(340px, 88vw); max-height:380px; display:flex; flex-direction:column;
    background:var(--card); border:1px solid var(--film-line); border-radius:12px; box-shadow:0 14px 36px rgba(0,0,0,.35); overflow:hidden; }
  .film-th-actions { display:flex; gap:6px; padding:8px 10px; border-bottom:1px solid var(--film-line); }
  .film-th-act { padding:4px 10px; border-radius:6px; border:1px solid var(--film-line); background:transparent; color:var(--fg); font:inherit; font-size:12px; cursor:pointer; }
  .film-th-act:last-child { margin-left:auto; background:var(--film-gold); border-color:var(--film-gold); color:var(--film-gold-ink); font-weight:700; }
  .film-th-list { overflow-y:auto; padding:8px 10px 10px; display:flex; flex-direction:column; gap:10px; }
  .film-th-boro { font-size:11px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); margin-bottom:4px; }
  .film-th-opt { display:flex; align-items:center; gap:8px; padding:4px 2px; font-size:13px; color:var(--fg); cursor:pointer; }
  .film-th-opt input { accent-color:var(--film-gold); }
  .film-day { display:none; } .film-day.active { display:block; }
  .film-day-title { font-size:18px; margin:6px 0 12px; color:var(--muted); font-weight:600; }
  .film-grid { display:grid; grid-template-columns:1fr; gap:10px; align-items:start; }
  .film-card { display:flex; gap:12px; background:var(--card); border:1px solid var(--film-line); border-radius:14px; padding:13px 15px; }
  .film-card.film-special { box-shadow: inset 3px 0 0 var(--film-gold); border-color:color-mix(in srgb, var(--film-gold) 40%, var(--film-line)); }
  .film-poster { flex:none; width:64px; height:96px; border-radius:8px; overflow:hidden; background:var(--film-tag-bg); }
  .film-poster img { width:100%; height:100%; object-fit:cover; display:block; }
  .film-poster-ph { display:flex; align-items:center; justify-content:center; }
  .film-poster-ph::after { content:""; width:24px; height:24px; background:currentColor; opacity:.55; -webkit-mask:var(--li) center/contain no-repeat; mask:var(--li) center/contain no-repeat; }
  .film-main { min-width:0; flex:1; }
  .film-head { display:flex; flex-wrap:wrap; align-items:baseline; gap:6px 8px; }
  .film-head h3 { margin:0; font-size:16px; line-height:1.3; flex:1 1 100%; }
  .film-head h3 a { color:var(--fg); text-decoration:none; } .film-head h3 a:hover { color:var(--film-gold); }
  .film-tag { font-size:11px; padding:2px 7px; border-radius:6px; background:var(--film-tag-bg); color:var(--film-gold); font-weight:700; }
  .film-count { font-size:11px; color:var(--muted); }
  .film-desc { margin:6px 0 0; font-size:13px; color:var(--muted); line-height:1.4; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .film-rows { list-style:none; margin:9px 0 0; padding:0; display:flex; flex-direction:column; gap:8px; }
  .film-row { display:flex; flex-direction:column; gap:4px; }
  .film-theater { font-size:13px; font-weight:650; color:var(--fg); } .film-boro { color:var(--muted); font-weight:400; }
  .film-times { display:flex; flex-wrap:wrap; gap:5px; }
  .film-time { font-size:12.5px; padding:3px 9px; border-radius:7px; border:1px solid var(--film-line); color:var(--fg); text-decoration:none; font-variant-numeric:tabular-nums; }
  .film-time:hover { border-color:var(--film-gold); color:var(--film-gold); }
  .film-time.past { opacity:.35; }
  @media (min-width:761px) {
    .film-row { display:grid; grid-template-columns:minmax(200px, 260px) 1fr; align-items:start; gap:6px 14px; }
    .film-theater { padding-top:3px; }
  }
  .film-credit img { vertical-align:-1px; margin-right:4px; }
  .film-empty, .film-note { color:var(--muted); font-size:13px; } .film-note { margin-top:20px; }
  [hidden] { display:none !important; }
  @media (max-width:600px) { .film-hero { padding:20px 14px; } .film-wrap { padding:0 14px; } .fh-card { flex-basis:200px; }
    .film-filters { position:static; } }
"""

FILM_JS = near_words.add_to("""<script>
(function () {
  var car = document.getElementById('fh-carousel');
  document.querySelectorAll('.fh-arrow').forEach(function (b) {
    b.addEventListener('click', function () { if (car) car.scrollBy({ left: (+b.dataset.dir) * car.clientWidth * 0.85, behavior: 'smooth' }); });
  });
  var state = { day: null, city: 'all', kind: 'all', q: '', theaters: null };
  var STORE_KEY = 'boston_film_theaters_v1';
  var tabs = document.querySelectorAll('.film-day-tab');
  var days = document.querySelectorAll('.film-day');
  var thBtn = document.getElementById('film-th-btn');
  var thPanel = document.getElementById('film-th-panel');
  var thBadge = document.getElementById('film-th-badge');
  var thChks = [].slice.call(document.querySelectorAll('.film-th-chk'));
  function syncTheaters(save) {
    if (!thChks.length) return;
    var checked = thChks.filter(function (c) { return c.checked; }).map(function (c) { return c.value; });
    var allOn = checked.length === thChks.length;
    state.theaters = allOn ? null : new Set(checked);
    if (thBadge) thBadge.textContent = allOn ? ('All (' + thChks.length + ')') : (checked.length + ' of ' + thChks.length);
    if (thBtn) thBtn.classList.toggle('filtered', !allOn);
    if (save) { try { if (allOn) localStorage.removeItem(STORE_KEY); else localStorage.setItem(STORE_KEY, JSON.stringify(checked)); } catch (e) {} }
  }
  try {
    var saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
    if (Array.isArray(saved) && thChks.length) {
      var set = new Set(saved);
      thChks.forEach(function (c) { c.checked = set.has(c.value); });
      syncTheaters(false);
    }
  } catch (e) {}
  function apply() {
    days.forEach(function (sec) {
      var on = sec.getAttribute('data-day') === state.day;
      sec.classList.toggle('active', on);
      if (!on) return;
      var shown = 0;
      sec.querySelectorAll('.film-card').forEach(function (card) {
        var rows = 0;
        card.querySelectorAll('.film-row').forEach(function (r) {
          var ok = (state.city === 'all' || r.getAttribute('data-city') === state.city) &&
                   (state.kind === 'all' || r.getAttribute('data-kind') === state.kind) &&
                   (!state.theaters || state.theaters.has(r.getAttribute('data-theater')));
          r.hidden = !ok; if (ok) rows++;
        });
        var ok = rows > 0 && (!state.q || card.getAttribute('data-q').indexOf(state.q) !== -1 || sameWords(card._w = card._w || flatWords(card.getAttribute('data-q')), flatWords(state.q)));
        card.hidden = !ok; if (ok) shown++;
      });
      var empty = sec.querySelector('.film-empty'); if (empty) empty.hidden = shown > 0;
    });
    tabs.forEach(function (t) { t.classList.toggle('active', t.getAttribute('data-day') === state.day); });
  }
  if (thBtn && thPanel) {
    thBtn.addEventListener('click', function () { var open = thPanel.hidden; thPanel.hidden = !open; thBtn.setAttribute('aria-expanded', String(open)); });
    document.addEventListener('click', function (ev) {
      if (!thPanel.hidden && !ev.target.closest('.film-th-wrap')) { thPanel.hidden = true; thBtn.setAttribute('aria-expanded', 'false'); }
    });
    thChks.forEach(function (c) { c.addEventListener('change', function () { syncTheaters(true); apply(); }); });
    var bAll = document.getElementById('film-th-all'), bNone = document.getElementById('film-th-none'), bDone = document.getElementById('film-th-done');
    if (bAll) bAll.addEventListener('click', function () { thChks.forEach(function (c) { c.checked = true; }); syncTheaters(true); apply(); });
    if (bNone) bNone.addEventListener('click', function () { thChks.forEach(function (c) { c.checked = false; }); syncTheaters(true); apply(); });
    if (bDone) bDone.addEventListener('click', function () { thPanel.hidden = true; thBtn.setAttribute('aria-expanded', 'false'); });
  }
  function group(sel, key, attr) {
    document.querySelectorAll(sel).forEach(function (b) {
      b.addEventListener('click', function () {
        document.querySelectorAll(sel).forEach(function (x) { x.classList.remove('active'); });
        b.classList.add('active'); state[key] = b.getAttribute(attr); apply();
      });
    });
  }
  tabs.forEach(function (t) { t.addEventListener('click', function () { state.day = t.getAttribute('data-day'); apply(); }); });
  group('.film-chip', 'city', 'data-city');
  group('.film-kind', 'kind', 'data-kind');
  var search = document.querySelector('.film-search');
  if (search) search.addEventListener('input', function () { state.q = search.value.trim().toLowerCase(); apply(); });
  // Open on today's date in the visitor's clock, and dim times already past.
  var now = new Date(), pad = function (n) { return (n < 10 ? '0' : '') + n; };
  var today = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
  var first = document.querySelector('.film-day-tab[data-day="' + today + '"]') || tabs[0];
  state.day = first ? first.getAttribute('data-day') : null;
  document.querySelectorAll('.film-time[data-t]').forEach(function (a) { if (new Date(a.dataset.t) < now) a.classList.add('past'); });
  apply();
})();
</script>""")
