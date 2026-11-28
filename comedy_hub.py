"""The /comedy/ hub for Boston: ComedyRadar-inspired live comedy guide for Greater Boston.

- Dark brick-wall hero with a Featured Shows carousel for major theaters, touring headliners,
  and advance-booking shows (excluding generic daily open mics/showcases)
- Clean left sidebar filters (search, date, city, style, club, time, free/available) +
  embedded interactive Leaflet club map
- Main feed grouped chronologically by Date -> City (Boston / Cambridge / Somerville / Brookline)
"""
import json
import re
from datetime import datetime
from html import escape

from venues_geo import resolve_event_geo

CARD_LIMIT = 1000
INITIAL_PAGE_SIZE = 35

MAJOR_THEATERS = (
    "the wilbur", "wilbur", "boch center", "wang theatre", "shubert theatre",
    "chevalier theatre", "td garden", "mgm music hall", "house of blues",
    "orpheum", "emerson colonial", "cutler majestic", "symphony hall",
    "berklee performance", "city winery", "crystal ballroom", "somerville theatre",
    "sanders theatre", "laugh boston", "improv asylum", "the rockwell",
)

_GENERIC_SHOWCASE_RE = re.compile(
    r"\b(open mic|open-mic|bucket pull|free comedy|new talent|pro-am|bring your|happy hour)\b",
    re.I,
)
_IMPROV_RE = re.compile(r"\b(improv|sketch|improv asylum|improvboston|union comedy|musical improv|crowd work)\b", re.I)
_OPENMIC_RE = re.compile(r"\b(open mic|open-mic|mic night|bucket pull|sign[- ]?up mic)\b", re.I)
_PRICE_NUM_RE = re.compile(r"\$\s*(\d+(?:\.\d{2})?)")

CITY_ORDER = ("boston", "cambridge", "somerville", "brookline", "other")
CITY_DISPLAY = {
    "boston": "🏙️ Boston",
    "cambridge": "🎓 Cambridge",
    "somerville": "🎨 Somerville",
    "brookline": "🌳 Brookline",
    "other": "📍 Greater Boston",
}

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

COMEDY_CSS = f"""
body.comedy-hub {{
  --c-red: #E72C21;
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
  --c-muted: #64748b;
  --c-amber-text: #b45309;
}}
body.comedy-hub main {{ max-width: none; padding: 0 0 56px; }}
body.comedy-hub .hub-grid {{ display: block; }}
.ch-hero {{
  background-color: #120b0c;
  background-image:
    radial-gradient(ellipse 65% 80% at 50% 0%, rgba(231,44,33,0.28) 0%, rgba(245,158,11,0.09) 42%, rgba(12,8,9,0.92) 100%),
    url("{_BRICK_SVG}");
  color: #fff; padding: 28px 20px 28px; border-bottom: 1px solid rgba(255,255,255,0.08);
}}
.ch-hero-inner {{ max-width: 1260px; margin: 0 auto; }}
.ch-hero-top {{ text-align: center; margin-bottom: 20px; }}
.ch-hero h1 {{ font-family: 'Fredoka', system-ui, sans-serif; font-size: clamp(26px, 4vw, 38px); font-weight: 700; margin: 0 0 6px; color: #fff; }}
.ch-stats {{ display: flex; justify-content: center; flex-wrap: wrap; gap: 8px 20px; font-size: 14px; color: rgba(255,255,255,0.7); margin: 0; }}
.ch-stats strong {{ color: #fff; font-size: 18px; }}
.ch-carousel-head {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }}
.ch-eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: rgba(255,255,255,0.75); }}
.ch-arrows {{ display: flex; gap: 6px; }}
.ch-arrow {{
  width: 32px; height: 32px; border-radius: 50%; border: 1px solid rgba(255,255,255,0.24);
  background: rgba(0,0,0,0.5); color: #fff; font-size: 18px; line-height: 1; cursor: pointer; display: grid; place-items: center;
}}
.ch-arrow:hover {{ background: var(--c-red); border-color: var(--c-red); }}
.ch-carousel {{ display: flex; gap: 12px; overflow-x: auto; scroll-behavior: smooth; scroll-snap-type: x mandatory; scrollbar-width: none; padding-bottom: 4px; }}
.ch-carousel::-webkit-scrollbar {{ display: none; }}
.ch-feat {{
  flex: 0 0 245px; scroll-snap-align: start; background: rgba(18,18,24,0.88);
  border: 1px solid rgba(255,255,255,0.13); border-radius: 12px; overflow: hidden; display: flex; flex-direction: column;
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
.ch-feat-mic {{ font-size: 36px; opacity: .78; }}
.ch-feat-top {{ position: absolute; top: 8px; left: 8px; right: 8px; display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
.ch-date-pill {{ font-size: 11px; font-weight: 700; background: rgba(0,0,0,0.65); color: #fff; border: 1px solid rgba(255,255,255,0.16); border-radius: 999px; padding: 2px 8px; }}
.ch-pick-pill {{ font-size: 10.5px; font-weight: 700; color: #F59E0B; background: rgba(245,158,11,0.15); border: 1px solid rgba(245,158,11,0.35); border-radius: 999px; padding: 2px 7px; }}
.ch-feat-body {{ padding: 12px 13px 13px; display: flex; flex-direction: column; gap: 5px; flex: 1; }}
.ch-feat-title {{ font-weight: 700; font-size: 15px; line-height: 1.25; color: #fff; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 38px; }}
.ch-feat-title a {{ color: inherit; text-decoration: none; }}
.ch-feat-title a:hover {{ color: #fbbf24; }}
.ch-feat-venue {{ font-size: 12.5px; color: rgba(255,255,255,0.7); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ch-feat-times {{ margin-top: auto; padding-top: 6px; display: flex; flex-direction: column; gap: 4px; }}
.ch-feat-time {{ font-size: 12.5px; font-weight: 700; color: #F59E0B; text-decoration: none; }}
.ch-feat-time:hover {{ color: #fbbf24; text-decoration: underline; }}

.ch-mob-bar {{ display: none; padding: 12px 14px 0; max-width: 1260px; margin: 0 auto; }}
.ch-mob-btn {{ width: 100%; padding: 10px 14px; border-radius: 10px; border: 1px solid var(--c-border); background: var(--c-surface); color: var(--c-fg); font: inherit; font-size: 14px; font-weight: 700; cursor: pointer; display: flex; justify-content: space-between; align-items: center; }}
.ch-layout {{ max-width: 1260px; margin: 22px auto 0; padding: 0 20px; display: grid; grid-template-columns: 270px minmax(0, 1fr); gap: 24px; align-items: start; }}
.ch-sidebar {{
  position: sticky; top: 16px; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 14px;
  padding: 16px; display: flex; flex-direction: column; gap: 16px; max-height: calc(100vh - 32px); overflow-y: auto;
}}
.ch-fg {{ display: flex; flex-direction: column; gap: 7px; }}
.ch-fg-title {{ font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--c-muted); margin: 0; }}
.ch-input, .ch-select {{ width: 100%; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--c-border); background: var(--c-surface-2); color: var(--c-fg); font: inherit; font-size: 13.5px; outline: none; }}
.ch-input:focus, .ch-select:focus {{ border-color: var(--c-red); }}
.ch-chk {{ display: flex; align-items: center; gap: 8px; font-size: 13.5px; color: var(--c-fg); cursor: pointer; }}
.ch-chk input {{ accent-color: var(--c-red); width: 15px; height: 15px; }}
.ch-reset {{ width: 100%; padding: 7px 10px; border-radius: 8px; border: 1px solid var(--c-border); background: transparent; color: var(--c-muted); font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; }}
.ch-reset:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-map-wrap {{ border-radius: 10px; overflow: hidden; border: 1px solid var(--c-border); height: 220px; background: var(--c-surface-2); }}
#ch-map {{ width: 100%; height: 100%; }}
.ch-pin {{ background: #E72C21; color: #fff; font-weight: 800; font-size: 11px; border: 2px solid #fff; border-radius: 50%; box-shadow: 0 2px 6px rgba(0,0,0,0.35); display: flex; align-items: center; justify-content: center; }}

.ch-feed-head {{ margin-bottom: 10px; }}
.ch-feed-count {{ font-size: 13.5px; color: var(--c-muted); font-weight: 600; }}
.ch-day-hdr {{ font-family: 'Fredoka', system-ui, sans-serif; font-size: 20px; font-weight: 700; margin: 24px 0 10px; padding-bottom: 6px; border-bottom: 2px solid var(--c-border); color: var(--c-fg); }}
.ch-day-hdr:first-child {{ margin-top: 0; }}
.ch-boro-hdr {{ font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--c-muted); margin: 14px 0 8px; }}
.ch-cards {{ display: flex; flex-direction: column; gap: 10px; }}
.ch-card {{ background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px; padding: 14px 16px; transition: border-color .14s ease; }}
.ch-card:hover {{ border-color: rgba(231,44,33,0.45); }}
.ch-card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; }}
.ch-card-lead {{ display: flex; align-items: flex-start; gap: 12px; min-width: 0; flex: 1; }}
.ch-thumb {{ flex: 0 0 88px; width: 88px; height: 64px; border-radius: 8px; overflow: hidden; background: var(--c-surface-2); border: 1px solid var(--c-border); display: block; }}
.ch-thumb img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.ch-thumb-ph {{ display: flex; align-items: center; justify-content: center; text-decoration: none;
  background: radial-gradient(circle at 50% 18%, rgba(255,210,140,0.42), rgba(255,210,140,0) 62%), linear-gradient(160deg, #4a1f1b 0%, #24120f 100%);
  border-color: rgba(231,44,33,0.28); }}
.ch-thumb-ph::after {{ content: attr(data-ph); font-size: 26px; line-height: 1; filter: drop-shadow(0 3px 8px rgba(0,0,0,0.55)); }}
.ch-card-main {{ min-width: 0; flex: 1; }}
.ch-card-title {{ font-size: 16px; font-weight: 700; line-height: 1.25; margin: 0 0 4px; }}
.ch-card-title a {{ color: var(--c-fg); text-decoration: none; }}
.ch-card-title a:hover {{ color: var(--c-red); }}
.ch-card-meta {{ font-size: 13px; color: var(--c-muted); margin: 0; }}
.ch-card-time {{ font-weight: 700; color: var(--c-amber-text); }}
.ch-venue-btn {{ background: none; border: 0; padding: 0; font: inherit; color: var(--c-fg); font-weight: 600; cursor: pointer; }}
.ch-venue-btn:hover {{ color: var(--c-red); text-decoration: underline; }}
.ch-card-actions {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
.ch-cta {{ display: inline-flex; align-items: center; justify-content: center; min-width: 148px; padding: 8px 13px; border-radius: 8px; background: var(--c-red); color: #fff !important; font-size: 13px; font-weight: 700; text-decoration: none !important; white-space: nowrap; }}
.ch-cta:hover {{ background: var(--c-red-hover); }}
.ch-share {{ width: 34px; height: 34px; border-radius: 8px; border: 1px solid var(--c-border); background: var(--c-surface); color: var(--c-muted); cursor: pointer; display: grid; place-items: center; }}
.ch-share:hover {{ border-color: var(--c-red); color: var(--c-red); }}
.ch-tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
.ch-tag {{ font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--c-surface-2); color: var(--c-muted); border: 1px solid var(--c-border); }}
.ch-tag.pick {{ background: rgba(245,158,11,0.14); color: var(--c-amber-text); border-color: rgba(245,158,11,0.35); }}
.ch-tag.free {{ background: rgba(16,185,129,0.14); color: #10b981; border-color: rgba(16,185,129,0.35); }}
.ch-desc {{ margin: 7px 0 0; font-size: 13px; line-height: 1.45; color: var(--c-muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.ch-more-wrap {{ text-align: center; margin-top: 20px; }}
.ch-more-btn {{ padding: 10px 26px; border-radius: 999px; border: 0; background: var(--c-red); color: #fff; font: inherit; font-size: 14px; font-weight: 700; cursor: pointer; }}
.ch-more-btn:hover {{ background: var(--c-red-hover); }}
.ch-empty {{ background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 12px; padding: 28px 18px; text-align: center; color: var(--c-muted); }}

@media (max-width: 900px) {{
  .ch-mob-bar {{ display: block; }}
  .ch-layout {{ grid-template-columns: 1fr; padding: 0 14px; margin-top: 12px; }}
  .ch-sidebar {{ display: none; position: static; max-height: none; }}
  .ch-sidebar.open {{ display: flex; }}
  .ch-card-top {{ flex-direction: column; }}
  .ch-thumb {{ flex: 0 0 64px; width: 64px; height: 64px; }}
  .ch-card-actions {{ width: 100%; }}
  .ch-cta {{ flex: 1; }}
}}
"""


def _city_key(city_name):
    c = (city_name or "").lower()
    if "cambridge" in c:
        return "cambridge"
    if "somerville" in c:
        return "somerville"
    if "brookline" in c:
        return "brookline"
    if "boston" in c or any(k in c for k in ("allston", "brighton", "jamaica", "dorchester", "roslindale", "seaport", "fenway", "south end", "north end", "back bay")):
        return "boston"
    return "other"


def _classify_style(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:160]}"
    if _OPENMIC_RE.search(blob):
        return "openmic"
    if _IMPROV_RE.search(blob):
        return "improv"
    return "standup"


def _price_num(price):
    m = _PRICE_NUM_RE.search(price or "")
    try:
        return float(m.group(1)) if m else None
    except ValueError:
        return None


def _cta_label(price, is_free):
    if is_free:
        return "Free · Info →"
    num = _price_num(price)
    if num is not None:
        s = f"{num:.0f}" if num.is_integer() else f"{num:.2f}"
        return f"Tickets from ${s} →"
    return "Get Tickets →"


def _is_major_theater(venue):
    low = (venue or "").lower()
    return any(k in low for k in MAJOR_THEATERS)


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA", 19
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return (f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"), t.hour


def _build_featured(rows):
    cands = []
    for r in rows:
        if r["style"] == "openmic" or _GENERIC_SHOWCASE_RE.search(r["title"]):
            continue
        pnum = r["price_num"] or 0
        if r["major"] or r["pick"] or pnum >= 35:
            score = (3 if r["major"] else 0) + (2 if r["pick"] else 0) + (1 if pnum >= 35 else 0)
            cands.append((score, r))
    cands.sort(key=lambda x: (-x[0], x[1]["date"], x[1]["hour"], x[1]["title"]))
    grouped, order = {}, []
    for _sc, r in cands:
        key = (r["title"].lower(), r["venue"].lower())
        if key not in grouped:
            if len(order) >= 12:
                continue
            grouped[key] = {
                "date_lbl": r["date_short"], "title": r["title"], "venue": r["venue"],
                "image": r.get("image") or "",
                "tag": "✨ Pick" if r["pick"] else ("Theater" if r["major"] else (f"${int(r['price_num'])}+" if r["price_num"] else "")),
                "times": [],
            }
            order.append(key)
        elif not grouped[key]["image"] and r.get("image"):
            grouped[key]["image"] = r["image"]
        slot = (f"{r['date_short']} · {r['time_lbl']}", r["url"])
        if slot not in grouped[key]["times"] and len(grouped[key]["times"]) < 2:
            grouped[key]["times"].append(slot)
    cards = []
    for k in order:
        c = grouped[k]
        first_url = next((u for _, u in c["times"] if u), "")
        badge = f'<span class="ch-pick-pill">{escape(c["tag"])}</span>' if c["tag"] else ""
        media_inner = (
            f'<img src="{escape(c["image"])}" alt="{escape(c["title"])}" loading="lazy" '
            f'onerror="this.replaceWith(Object.assign(document.createElement(\'span\'),{{className:\'ch-feat-mic\',textContent:\'🎤\'}}))">'
            if c["image"] else '<span class="ch-feat-mic" aria-hidden="true">🎤</span>'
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
            f'<a class="ch-feat-time" href="{escape(u)}" target="_blank" rel="noopener">{escape(tl)} →</a>' if u else f'<span class="ch-feat-time">{escape(tl)}</span>'
            for tl, u in c["times"]
        )
        cards.append(
            f'<article class="ch-feat">{media_box}'
            f'<div class="ch-feat-body"><div class="ch-feat-title">{title_html}</div>'
            f'<div class="ch-feat-venue">{escape(c["venue"])}</div>'
            f'<div class="ch-feat-times">{t_links}</div></div></article>'
        )
    return "".join(cards), len(order)


def render_body(events):
    from template import EASTERN, _event_city, _get_event_highlight, _is_event_free, _load_highlights

    highlights = _load_highlights()
    today = datetime.now(EASTERN).date()
    rows, venue_groups, city_counts = [], {}, {}
    for e in events[:CARD_LIMIT]:
        t = e.get("_time")
        if not t:
            continue
        d = t.date()
        venue = (e.get("venue") or e.get("_source_venue") or "Boston Comedy").strip()
        geo = resolve_event_geo(e) or {}
        c_key = _city_key(_event_city(e.get("venue"), e.get("_source_venue"), e))
        c_lbl = CITY_DISPLAY[c_key].split(" ", 1)[1]
        time_lbl, hour = _fmt_time(t)
        is_free = bool(_is_event_free(e))
        hl = _get_event_highlight(e, highlights)
        desc = (hl.get("note") if hl and hl.get("note") else (e.get("description") or "")).strip()
        desc = re.sub(r"\s+", " ", desc)[:220]
        price = (e.get("price") or "").strip()
        lat, lng = geo.get("lat"), geo.get("lng")
        img_url = e.get("image") if isinstance(e.get("image"), str) and e.get("image").startswith("http") else ""
        rows.append({
            "title": (e.get("name") or "").strip(), "url": (e.get("url") or "").strip(),
            "venue": venue, "area": (geo.get("neighborhood") or c_lbl).strip(),
            "city": c_key, "date": d.isoformat(), "date_hdr": d.strftime("%A, %B %-d"),
            "date_short": d.strftime("%a, %b %-d"), "time_lbl": time_lbl, "hour": hour,
            "price": price, "price_num": _price_num(price), "free": is_free,
            "cta": _cta_label(price, is_free), "style": _classify_style(e),
            "pick": bool(hl), "major": _is_major_theater(venue), "desc": desc, "image": img_url,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })
        venue_groups.setdefault(c_lbl, {})[venue] = venue_groups.get(c_lbl, {}).get(venue, 0) + 1
        city_counts[c_key] = city_counts.get(c_key, 0) + 1

    unique_venues = sum(len(v) for v in venue_groups.values())
    feat_html, feat_count = _build_featured(rows)
    carousel = (
        '<div class="ch-carousel-head"><span class="ch-eyebrow">Headliners &amp; Big Theater Shows (Book Ahead)</span>'
        '<div class="ch-arrows"><button type="button" class="ch-arrow" id="ch-prev" aria-label="Scroll left">‹</button>'
        '<button type="button" class="ch-arrow" id="ch-next" aria-label="Scroll right">›</button></div></div>'
        f'<div class="ch-carousel" id="ch-carousel">{feat_html}</div>'
    ) if feat_html else ""

    hero = (
        '<section class="ch-hero"><div class="ch-hero-inner"><div class="ch-hero-top">'
        '<h1>Comedy Shows</h1>'
        f'<div class="ch-stats"><span><strong>{len(rows):,}</strong> shows</span><span><strong>{unique_venues}</strong> venues</span>'
        f'{f"<span><strong>{feat_count}</strong> featured headliners</span>" if feat_count else ""}</div>'
        f'</div>{carousel}</div></section>'
    )
    optgroups = [
        f'<optgroup label="{escape(cl)}">' + "".join(
            f'<option value="{escape(v)}">{escape(v)} ({cnt})</option>'
            for v, cnt in sorted(venue_groups[cl].items(), key=lambda kv: (-kv[1], kv[0]))
        ) + '</optgroup>'
        for cl in sorted(venue_groups)
    ]
    city_chks = "".join(
        f'<label class="ch-chk"><input type="checkbox" class="ch-boro-chk" value="{c}" checked>'
        f'<span>{escape(CITY_DISPLAY[c])} ({city_counts[c]})</span></label>'
        for c in CITY_ORDER if c in city_counts
    )
    sidebar = (
        '<aside class="ch-sidebar" id="ch-sidebar" aria-label="Filter comedy shows">'
        '<div class="ch-fg"><p class="ch-fg-title">Search</p><input type="search" id="ch-search" class="ch-input" placeholder="Comics, shows, clubs…" autocomplete="off"></div>'
        '<div class="ch-fg"><p class="ch-fg-title">When</p>'
        '<select id="ch-date" class="ch-select"><option value="all">All Upcoming Dates</option><option value="today">Today</option><option value="tomorrow">Tomorrow</option><option value="weekend">This Weekend</option><option value="week">Next 7 Days</option></select>'
        '<select id="ch-time" class="ch-select"><option value="all">Any Start Time</option><option value="matinee">Matinee (before 5 PM)</option><option value="early">Early (5–8 PM)</option><option value="late">Late (8 PM+)</option></select></div>'
        f'<div class="ch-fg"><p class="ch-fg-title">City</p>{city_chks}</div>'
        f'<div class="ch-fg"><p class="ch-fg-title">Club / Venue</p><select id="ch-venue" class="ch-select"><option value="all">All Venues ({unique_venues})</option>{"".join(optgroups)}</select></div>'
        '<div class="ch-fg"><p class="ch-fg-title">Style</p>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="standup" checked><span>Stand-Up</span></label>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="improv" checked><span>Improv &amp; Sketch</span></label>'
        '<label class="ch-chk"><input type="checkbox" class="ch-style-chk" value="openmic" checked><span>Open Mic</span></label></div>'
        '<div class="ch-fg"><p class="ch-fg-title">Options</p><label class="ch-chk"><input type="checkbox" id="ch-free"><span>Free shows only</span></label></div>'
        '<button type="button" class="ch-reset" id="ch-reset">↺ Reset filters</button>'
        '<div class="ch-fg"><p class="ch-fg-title">Club Map</p><div class="ch-map-wrap"><div id="ch-map" aria-label="Boston comedy clubs map"></div></div></div>'
        '</aside>'
    )
    filters = '<div class="ch-mob-bar"><button type="button" class="ch-mob-btn" id="ch-mob-toggle"><span>⚙️ Filter Comedy Shows</span><span>Tap to open</span></button></div>'
    data_json = json.dumps({"today": today.isoformat(), "cityOrder": list(CITY_ORDER), "cityDisplay": CITY_DISPLAY, "shows": rows}, ensure_ascii=False).replace("</", "<\\/")
    body = (
        f'<div class="ch-layout">{sidebar}'
        '<div class="ch-feed-col"><div class="ch-feed-head"><span class="ch-feed-count" id="ch-count"></span></div>'
        '<div id="ch-list"></div><div class="ch-more-wrap" id="ch-more-wrap" hidden>'
        '<button type="button" class="ch-more-btn" id="ch-more">Load More Shows</button></div>'
        f'</div></div><script id="ch-data" type="application/json">{data_json}</script>'
    )
    return hero, filters, body


COMEDY_JS = f"""<script>
(function () {{
  var rawEl = document.getElementById('ch-data'); if (!rawEl) return;
  var payload = JSON.parse(rawEl.textContent);
  var SHOWS = payload.shows || [], CITY_ORDER = payload.cityOrder || [], CITY_DISPLAY = payload.cityDisplay || {{}};
  var PAGE = {INITIAL_PAGE_SIZE}, shownLimit = PAGE;
  var today; try {{ today = new Intl.DateTimeFormat('en-CA', {{ timeZone: 'America/New_York' }}).format(new Date()); }} catch (e) {{ today = payload.today; }}
  function addDays(iso, n) {{ var d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }}
  var tomorrow = addDays(today, 1), next7 = addDays(today, 7);
  var wd = new Date(today + 'T12:00:00Z').getUTCDay();
  var fri = addDays(today, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd)), sun = addDays(fri, 2);

  var searchIn = document.getElementById('ch-search'), dateSel = document.getElementById('ch-date');
  var timeSel = document.getElementById('ch-time'), venueSel = document.getElementById('ch-venue');
  var freeChk = document.getElementById('ch-free');
  var boroChks = [].slice.call(document.querySelectorAll('.ch-boro-chk'));
  var styleChks = [].slice.call(document.querySelectorAll('.ch-style-chk'));
  var listEl = document.getElementById('ch-list'), countEl = document.getElementById('ch-count'), moreWrap = document.getElementById('ch-more-wrap');

  function esc(s) {{ return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }}
  var car = document.getElementById('ch-carousel'), prev = document.getElementById('ch-prev'), next = document.getElementById('ch-next');
  if (car && prev && next) {{
    prev.addEventListener('click', function () {{ car.scrollBy({{ left: -520, behavior: 'smooth' }}); }});
    next.addEventListener('click', function () {{ car.scrollBy({{ left: 520, behavior: 'smooth' }}); }});
  }}
  var mobBtn = document.getElementById('ch-mob-toggle'), sidebar = document.getElementById('ch-sidebar');
  if (mobBtn && sidebar) mobBtn.addEventListener('click', function () {{ sidebar.classList.toggle('open'); setTimeout(function () {{ if (map) map.invalidateSize(); }}, 120); }});

  var map = null, layer = null;
  function initMap() {{
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('ch-map'); if (!el) return;
    map = L.map(el, {{ scrollWheelZoom: false }}).setView([42.3601, -71.0589], 12);
    L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19 }}).addTo(map);
    layer = L.layerGroup().addTo(map);
  }}
  function updateMap(filtered) {{
    if (!map) initMap(); if (!layer) return;
    layer.clearLayers();
    var byV = {{}};
    filtered.forEach(function (s) {{
      if (s.lat == null || s.lng == null) return;
      if (!byV[s.venue]) byV[s.venue] = {{ venue: s.venue, area: s.area, lat: s.lat, lng: s.lng, count: 0 }};
      byV[s.venue].count++;
    }});
    Object.keys(byV).forEach(function (k) {{
      var v = byV[k], sz = v.count >= 10 ? 28 : 22;
      L.marker([v.lat, v.lng], {{ icon: L.divIcon({{ className: 'ch-pin', html: String(v.count), iconSize: [sz, sz], iconAnchor: [sz/2, sz/2] }}) }})
        .bindPopup('<strong>' + esc(v.venue) + '</strong><br>' + esc(v.area) + ' · ' + v.count + ' shows<br><a href="#" data-filter-venue="' + esc(v.venue) + '" style="color:#E72C21;font-weight:700;">Filter club →</a>')
        .addTo(layer);
    }});
  }}
  document.addEventListener('click', function (ev) {{
    var fv = ev.target.closest('[data-filter-venue]');
    if (fv) {{ ev.preventDefault(); venueSel.value = fv.getAttribute('data-filter-venue'); shownLimit = PAGE; render(); }}
    var sh = ev.target.closest('.ch-share');
    if (sh) {{
      var u = sh.getAttribute('data-url') || location.href, t = sh.getAttribute('data-title') || document.title;
      if (navigator.share) navigator.share({{ title: t, url: u }}).catch(function () {{}});
      else if (navigator.clipboard) {{ navigator.clipboard.writeText(u); sh.textContent = '✓'; setTimeout(function () {{ sh.textContent = '⤴'; }}, 1200); }}
    }}
  }});
  function cardHtml(s) {{
    var st = s.style === 'improv' ? 'Improv' : (s.style === 'openmic' ? 'Open Mic' : 'Stand-Up');
    var tags = (s.pick ? '<span class="ch-tag pick">✨ Editor\\'s Pick</span>' : '') + (s.free ? '<span class="ch-tag free">Free</span>' : '') + '<span class="ch-tag">' + st + '</span>';
    var ph = s.style === 'improv' ? '🎭' : (s.style === 'openmic' ? '🎙️' : '🎤');
    var phErr = ' onerror="this.parentNode.classList.add(\\'ch-thumb-ph\\');this.remove()"';
    var thumb = s.image ? (s.url
      ? '<a class="ch-thumb" data-ph="' + ph + '" href="' + esc(s.url) + '" target="_blank" rel="noopener"><img src="' + esc(s.image) + '" alt="" loading="lazy"' + phErr + '></a>'
      : '<span class="ch-thumb" data-ph="' + ph + '"><img src="' + esc(s.image) + '" alt="" loading="lazy"' + phErr + '></span>')
      : (s.url
        ? '<a class="ch-thumb ch-thumb-ph" data-ph="' + ph + '" href="' + esc(s.url) + '" target="_blank" rel="noopener" aria-hidden="true" tabindex="-1"></a>'
        : '<span class="ch-thumb ch-thumb-ph" data-ph="' + ph + '" aria-hidden="true"></span>');
    return (
      '<article class="ch-card"><div class="ch-card-top"><div class="ch-card-lead">' + thumb + '<div class="ch-card-main">' +
      '<h3 class="ch-card-title">' + (s.url ? '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.title) + '</a>' : esc(s.title)) + '</h3>' +
      '<p class="ch-card-meta"><span class="ch-card-time">' + esc(s.time_lbl) + '</span> · <button type="button" class="ch-venue-btn" data-filter-venue="' + esc(s.venue) + '">' + esc(s.venue) + '</button>' + (s.area ? ' · ' + esc(s.area) : '') + '</p>' +
      '</div></div><div class="ch-card-actions"><a class="ch-cta" href="' + esc(s.url || '#') + '" target="_blank" rel="noopener">' + esc(s.cta) + '</a>' +
      '<button type="button" class="ch-share" title="Share" aria-label="Share" data-url="' + esc(s.url) + '" data-title="' + esc(s.title) + '">⤴</button></div></div>' +
      '<div class="ch-tags">' + tags + '</div>' + (s.desc ? '<p class="ch-desc">' + esc(s.desc) + '</p>' : '') + '</article>'
    );
  }}
  function render() {{
    var q = (searchIn.value || '').trim().toLowerCase(), df = dateSel.value, tf = timeSel.value, vf = venueSel.value, freeOnly = freeChk.checked;
    var activeCities = new Set(boroChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));
    var activeStyles = new Set(styleChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));
    var filtered = SHOWS.filter(function (s) {{
      if (s.date < today) return false;
      if (freeOnly && !s.free) return false;
      if (!activeCities.has(s.city) || !activeStyles.has(s.style)) return false;
      if (vf !== 'all' && s.venue !== vf) return false;
      if (df === 'today' && s.date !== today) return false;
      if (df === 'tomorrow' && s.date !== tomorrow) return false;
      if (df === 'weekend' && (s.date < fri || s.date > sun)) return false;
      if (df === 'week' && s.date > next7) return false;
      if (tf === 'matinee' && s.hour >= 17) return false;
      if (tf === 'early' && (s.hour < 17 || s.hour >= 20)) return false;
      if (tf === 'late' && s.hour < 20) return false;
      if (q && (s.title + ' ' + s.venue + ' ' + s.area + ' ' + s.desc).toLowerCase().indexOf(q) === -1) return false;
      return true;
    }});
    var slice = filtered.slice(0, shownLimit);
    countEl.textContent = filtered.length ? 'Showing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' upcoming comedy shows' : '0 matching shows';
    if (!slice.length) {{ listEl.innerHTML = '<div class="ch-empty">No comedy shows match these filters.</div>'; }}
    else {{
      var byDate = {{}}, dateOrder = [];
      slice.forEach(function (s) {{
        if (!byDate[s.date]) {{ byDate[s.date] = {{ hdr: s.date_hdr, cities: {{}} }}; dateOrder.push(s.date); }}
        if (!byDate[s.date].cities[s.city]) byDate[s.date].cities[s.city] = [];
        byDate[s.date].cities[s.city].push(s);
      }});
      var out = [];
      dateOrder.forEach(function (d) {{
        var day = byDate[d];
        out.push('<h2 class="ch-day-hdr">' + esc(day.hdr) + '</h2>');
        CITY_ORDER.forEach(function (c) {{
          var items = day.cities[c]; if (!items || !items.length) return;
          out.push('<h3 class="ch-boro-hdr">' + esc(CITY_DISPLAY[c] || c) + '</h3><div class="ch-cards">' + items.map(cardHtml).join('') + '</div>');
        }});
      }});
      listEl.innerHTML = out.join('');
    }}
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
  }}
  function onChange() {{ shownLimit = PAGE; render(); }}
  [searchIn, dateSel, timeSel, venueSel, freeChk].forEach(function (el) {{ el.addEventListener(el === searchIn ? 'input' : 'change', onChange); }});
  boroChks.concat(styleChks).forEach(function (c) {{ c.addEventListener('change', onChange); }});
  document.getElementById('ch-reset').addEventListener('click', function () {{
    searchIn.value = ''; dateSel.value = 'all'; timeSel.value = 'all'; venueSel.value = 'all'; freeChk.checked = false;
    boroChks.concat(styleChks).forEach(function (c) {{ c.checked = true; }}); shownLimit = PAGE; render();
  }});
  document.getElementById('ch-more').addEventListener('click', function () {{ shownLimit += PAGE; render(); }});
  render();
}})();
</script>"""
