"""Tonight's and this weekend's picks: the few listings worth opening first, out of the hundreds a day.
The Boston copy of nyc_events/picks.py.

Used by /picks/ (a page of its own, which the Reddit roundups link to) and, when HOME_PICKS is on, by a
short block at the top of the homepage.

Choosing is event_rank's score (an editor's or roundup pick first, a venue past roundups keep choosing,
something that's on once over something that's on every week, a venue's own calendar over a listing
site), with a spread on top of it so the list doesn't read like one venue's calendar:
- one spot (one a day for the weekend) goes to a venue no roundup has picked from, when something there is good enough,
- one listing per venue, one per show (the same title at two places is one pick),
- at most MAX_PER_CATEGORY per category, so ten comedy shows can't fill tonight's list,
- nothing sold out, no classes, services, tours or cinema showtimes,
- tonight means today from 5 PM to 3 AM; the weekend means Friday to Sunday (the rest of it, once it's
  started), shared across its days.

The page is built twice a day, so the cards carry their start time (data-epoch) and a small script
hides the ones that started more than an hour ago.
"""
import os
from datetime import datetime, timedelta
from html import escape

import event_rank
from template import EASTERN

SLUG = "picks"
TONIGHT_LIMIT = 8
WEEKEND_LIMIT = 12
WEEKEND_PER_DAY = 5
MAX_PER_CATEGORY = 3
MIN_RANK = 45
TONIGHT_FROM_HOUR = 17
TONIGHT_UNTIL_HOUR = 3      # the next morning
SKIP_CATEGORIES = {"services", "dance class", "cruises", "tech", "experiences"}
HOME_PICKS = False          # the homepage block; /picks/ is built either way

_CAT_LABELS = {
    "music": "Music", "clubbing": "DJ & dance party", "party": "Party", "comedy": "Comedy", "theater": "Theater",
    "gaming": "Games", "sports": "Sports", "film": "Film", "art": "Art", "dance": "Dancing", "family": "Family",
    "outdoors": "Outdoors", "books": "Books", "food": "Food & drink", "markets": "Market", "talks": "Talk",
    "classical": "Classical", "community": "Community", "fitness": "Fitness", "nightlife": "Nightlife",
}


def weekend_dates(today):
    """Friday to Sunday of this week; from Friday on, what's left of it."""
    wd = today.weekday()
    fri = today + timedelta(days=(4 - wd) % 7) if wd <= 4 else today - timedelta(days=wd - 4)
    return [d for d in (fri, fri + timedelta(days=1), fri + timedelta(days=2)) if d >= today]


def _norm_title(e):
    return " ".join("".join(c if c.isalnum() else " " for c in (e.get("name") or "").lower()).split())


def _eligible(e):
    if not e.get("_time") or e.get("_time_unknown") or e.get("film_only"):
        return False
    if not (e.get("name") or "").strip() or not e.get("url"):
        return False
    if (e.get("category") or "").lower() in SKIP_CATEGORIES:
        return False
    return not (e.get("sold_out") or e.get("waitlist"))


def _dated(events):
    """[(day, events)] from a flat list (the build's merged hub events), or `events` if already dated."""
    if events and isinstance(events[0], tuple):
        return events
    days = {}
    for e in events or []:
        if e.get("_time"):
            days.setdefault(e["_time"].date(), []).append(e)
    return sorted(days.items())


def _ranked(dated):
    if any(e.get("_time") and "_rank" not in e for _d, evs in dated for e in evs):
        event_rank.tag(dated)


def _new_first(pool, per_day):
    """`pool` with its best event at a venue we've never picked from moved to the front (one a day with per_day), so it
    gets a spot. It has to say what it is, like a filler on the home page."""
    from picks_strip import FILL_MIN_RANK, _filler, is_game

    days, first = set(), []
    for e in pool:
        day = e["_time"].date() if per_day else None
        if day not in days and e.get("_rank", 0) >= FILL_MIN_RANK and event_rank.new_venue(e) and _filler(e) and not is_game(e):
            days.add(day)
            first.append(e)
    return first + [e for e in pool if not any(e is f for f in first)]


def choose(events, limit, per_day=None, max_per_category=MAX_PER_CATEGORY, min_rank=MIN_RANK):
    """The best `limit` of `events` by rank, one per venue and per show, a few per category (and per day)."""
    pool = sorted((e for e in events if e.get("_rank", 0) >= min_rank and _eligible(e)),
                  key=lambda e: (-e.get("_rank", 0), not e.get("image"), e["_time"]))
    venues, titles, cats, days, out = set(), set(), {}, {}, []
    for e in _new_first(pool, per_day):
        venue = event_rank.venue_key(e.get("venue") or e.get("_source_venue"))
        title = _norm_title(e)
        cat = (e.get("category") or "other").lower()
        day = e["_time"].date()
        if venue in venues or title in titles or cats.get(cat, 0) >= max_per_category:
            continue
        if per_day and days.get(day, 0) >= per_day:
            continue
        venues.add(venue)
        titles.add(title)
        cats[cat] = cats.get(cat, 0) + 1
        days[day] = days.get(day, 0) + 1
        out.append(e)
        if len(out) >= limit:
            break
    return sorted(out, key=lambda e: e["_time"])


def tonight_events(dated, now=None):
    """Every listing from TONIGHT_FROM_HOUR today (or an hour ago, later in the evening) to TONIGHT_UNTIL_HOUR."""
    now = now or datetime.now(EASTERN)
    dated = _dated(dated)
    _ranked(dated)
    start = now.replace(hour=TONIGHT_FROM_HOUR, minute=0, second=0, microsecond=0)
    end = (now + timedelta(days=1)).replace(hour=TONIGHT_UNTIL_HOUR, minute=0, second=0, microsecond=0)
    start = max(start, now - timedelta(hours=1))
    return [e for _d, evs in dated for e in evs if e.get("_time") and start <= e["_time"] < end]


def tonight(dated, now=None, limit=TONIGHT_LIMIT):
    return choose(tonight_events(dated, now), limit)


def weekend(dated, now=None, limit=WEEKEND_LIMIT):
    now = now or datetime.now(EASTERN)
    dated = _dated(dated)
    _ranked(dated)
    days = set(weekend_dates(now.date()))
    start = now - timedelta(hours=1)
    events = [e for d, evs in dated if d in days for e in evs if e.get("_time") and e["_time"] >= start]
    return choose(events, limit, per_day=WEEKEND_PER_DAY)


def _when(e, with_day):
    t = e["_time"]
    time = t.strftime("%-I:%M %p").replace(":00 ", " ")
    return f"{t.strftime('%a')} {time}" if with_day else time


def _price(e):
    import template

    if template._is_event_free(e):
        return "Free"
    p = (e.get("price") or "").strip()
    return p if p and len(p) <= 14 else ""


def _href(e, prefix, slug_of=None):
    slug = e.get("_page_slug") or (slug_of(e) if slug_of else None)
    if slug:
        return f"{prefix}e/{slug}/", False
    return e["url"], True


def cards_html(events, prefix="", with_day=False, slug_of=None):
    """<ol> of pick cards: picture (or the category's icon), time, title, venue, price, category."""
    from event_pages import _pic_html
    from venue_pages import display_venue

    items = []
    for e in events:
        href, external = _href(e, prefix, slug_of)
        target = ' target="_blank" rel="noopener"' if external else ""
        venue = display_venue(e.get("venue") or e.get("_source_venue") or "")
        bits = [b for b in (venue, _price(e), _CAT_LABELS.get((e.get("category") or "").lower(), "")) if b]
        epoch = int(e["_time"].timestamp())
        items.append(
            f'<li class="pk" data-epoch="{epoch}"><a class="pk-a" href="{escape(href)}"{target}>'
            f'{_pic_html(e)}<span class="pk-text"><span class="pk-when">{escape(_when(e, with_day))}</span>'
            f'<span class="pk-title">{escape(e["name"].strip())}</span>'
            f'<span class="pk-meta">{escape(" · ".join(bits))}</span></span></a></li>')
    return f'<ol class="pk-list">{"".join(items)}</ol>'


CSS = """
.pk-wrap { margin: 0 0 18px; }
.pk-head { display:flex; align-items:baseline; justify-content:space-between; gap:10px; margin:0 0 8px; }
.pk-head h2 { margin:0; font-size:18px; line-height:1.25; }
.pk-head a { font-size:13px; color:var(--accent); text-decoration:none; white-space:nowrap; }
.pk-list { list-style:none; margin:0; padding:0; display:grid; gap:8px; grid-template-columns:repeat(auto-fill, minmax(230px, 1fr)); }
.pk-a { display:flex; flex-direction:column; box-sizing:border-box; height:100%; overflow:hidden; border-radius:var(--radius-md, 10px);
        background:var(--card); border:1px solid var(--border); color:var(--fg); text-decoration:none; }
.pk-a:hover, .pk-a:focus-visible { border-color:var(--accent); background:var(--card-hover, var(--card)); }
.pk-text { display:flex; flex-direction:column; gap:3px; min-width:0; padding:12px 14px 14px; }
.pk-a .pic { position:relative; flex:none; width:auto; height:auto; border-radius:0; aspect-ratio:16/9; overflow:hidden; display:flex; align-items:center; justify-content:center;
       background:linear-gradient(135deg, hsl(var(--h) 55% 50% / .34), hsl(var(--h) 55% 50% / .1)); color:hsl(var(--h) 70% 72%); }
[data-theme="light"] .pk-a .pic { color:hsl(var(--h) 55% 34%); }
.pk-a .pic svg { width:40px; height:40px; }
.pk-a .pic img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
.pk-when { font-size:13px; font-weight:700; color:var(--accent); }
.pk-title { font-weight:600; font-size:15px; line-height:1.3; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.pk-meta { font-size:13px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.pk[hidden], .pk-wrap[hidden] { display:none; }
.pk-email { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; margin:10px 0 0;
            padding:10px 14px; border-radius:var(--radius-md, 10px); border:1px solid rgba(93,155,255,.35);
            background:linear-gradient(135deg, rgba(93,155,255,.14), rgba(255,216,102,.10)); font-size:14px; }
.pk-email a { font-weight:700; color:var(--accent); text-decoration:none; white-space:nowrap; }
@media (max-width: 600px) {
  .pk-list { grid-template-columns:none; grid-auto-flow:column; grid-auto-columns:78%; overflow-x:auto;
             scroll-snap-type:x mandatory; padding-bottom:4px; -webkit-overflow-scrolling:touch; }
  .pk { scroll-snap-align:start; }
}
"""

# Hides cards that started over an hour ago, and a section with none left.
JS = """<script>(function () {
  var cut = Date.now() / 1000 - 3600;
  document.querySelectorAll('.pk-wrap').forEach(function (w) {
    var left = 0;
    w.querySelectorAll('.pk[data-epoch]').forEach(function (li) {
      if (+li.getAttribute('data-epoch') < cut) li.hidden = true; else left++;
    });
    if (!left) w.hidden = true;
  });
})();</script>"""


def email_strip_html(prefix=""):
    return (f'<p class="pk-email"><span>Get the best of Boston in your inbox every week.</span>'
            f'<a href="{prefix}newsletter/">Sign up free</a></p>')


def section_html(title, events, prefix="", more_href=None, more_label="See all", with_day=False, sec_id=None, slug_of=None):
    if not events:
        return ""
    more = f'<a href="{escape(more_href)}">{escape(more_label)}</a>' if more_href else ""
    sid = f' id="{sec_id}"' if sec_id else ""
    return (f'<section class="pk-wrap"{sid} aria-label="{escape(title)}"><div class="pk-head"><h2>{escape(title)}</h2>{more}</div>'
            f'{cards_html(events, prefix, with_day, slug_of)}</section>')


def home_html(dated, now=None, prefix="", slug_of=None):
    """The homepage block: tonight's picks, the weekend's (from Thursday on, or when tonight has none),
    and the email strip. Empty unless HOME_PICKS."""
    if not HOME_PICKS:
        return ""
    now = now or datetime.now(EASTERN)
    t = tonight(dated, now, limit=6)
    out = [section_html("Tonight's picks", t, prefix, f"{prefix}{SLUG}/", "All picks", slug_of=slug_of)]
    if now.weekday() >= 3 or not t:
        w = weekend(dated, now, limit=6)
        out.append(section_html("This weekend's picks", w, prefix, f"{prefix}{SLUG}/#weekend", "More", with_day=True, slug_of=slug_of))
    body = "".join(out)
    if not body:
        return ""
    return f"<style>{CSS}</style>{body}{email_strip_html(prefix)}{JS}"


def _weekend_label(days):
    if not days:
        return ""
    a, b = days[0], days[-1]
    if a == b:
        return f"{a.strftime('%a, %b')} {a.day}"
    return f"{a.strftime('%b')} {a.day}–{(b.strftime('%b') + ' ') if b.month != a.month else ''}{b.day}"


def render_page(dated, site_url=None, now=None):
    """/picks/: tonight and the coming weekend, with the email sign-up."""
    import event_pages
    from template import get_site_url

    now = now or datetime.now(EASTERN)
    site_url = (site_url or get_site_url()).rstrip("/")
    prefix = "../"
    t, w = tonight(dated, now), weekend(dated, now)
    label = _weekend_label(weekend_dates(now.date()))
    title = "Tonight's picks and the best things to do in Boston this weekend"
    desc = (f"The {len(t) + len(w)} Boston, Cambridge and Somerville events we'd open first: tonight's best shows, "
            f"parties and free things, and this weekend's picks ({label}). Updated every day.")
    tonight_title = f"Tonight, {now.strftime('%A %b')} {now.day}"
    sections = [
        section_html(tonight_title, t, prefix, f"{prefix}today/", "Everything tonight"),
        section_html(f"This weekend, {label}", w, prefix, f"{prefix}this-weekend/", "Everything this weekend",
                     with_day=True, sec_id="weekend"),
    ]
    body = "".join(sections) or '<p class="pk-empty">No picks right now. <a href="../">See every event</a></p>'
    main_html = f"""<style>{CSS}
.pk-intro {{ color:var(--muted); margin:0 0 16px; max-width:640px; }}
main {{ max-width:1100px; }}
.pk-page .pk-email {{ margin:0 0 28px; padding:12px 16px; }}
.pk-page .pk-wrap {{ margin:0 0 34px; }}
.pk-page .pk-head {{ margin:0 0 12px; }} .pk-page .pk-head h2 {{ font-size:21px; }}
.pk-page .pk-list {{ gap:14px; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); }}
@media (max-width:600px) {{
  .pk-page .pk-list {{ gap:10px; grid-template-columns:minmax(0, 1fr); grid-auto-flow:row; grid-auto-columns:auto; overflow:visible; }}
  .pk-page .pk-a {{ flex-direction:row; align-items:stretch; min-height:96px; }}
  .pk-page .pk-a .pic {{ width:112px; aspect-ratio:auto; }} .pk-page .pk-text {{ justify-content:center; padding:10px 12px; }}
  .pk-page .pk-head {{ flex-wrap:wrap; }}
}}
.pk-page h1 {{ font-size:clamp(24px, 5vw, 34px); line-height:1.2; margin:8px 0 6px; }}
</style>
<div class="pk-page">
<h1>Tonight's picks &amp; this weekend</h1>
<p class="pk-intro">The listings we'd open first, out of the thousands on the calendar: one per venue, a mix of
music, comedy, parties and free things. Check the organizer's page before you go.</p>
{email_strip_html(prefix)}
{body}
</div>
{JS}"""
    return event_pages._shell(site_url, f"{SLUG}/", f"{title} · {event_pages.SITE_NAME}", desc, [], main_html, 1)


def write_page(base_dir, dated, site_url=None, now=None):
    """Write /picks/index.html. Returns its path."""
    d = os.path.join(base_dir, SLUG)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_page(dated, site_url, now))
    return path
