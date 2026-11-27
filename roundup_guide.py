"""The curated weekend and weeknight guides:

    /weekend-guide/   this (or the coming) Friday to Sunday
    /weekday-guide/   this (or the coming) Monday to Thursday

Picks come from the Highlights ranking (highlights_page.build_highlight_days), the same one the
Reddit/email roundups use: every hand-written highlights.json pick with its note first, then the
strongest other listings. Each card carries the time, kind, price, a note on why it's worth going,
a map link for the venue and an add-to-calendar link. The pages rebuild on every site build, so they
never go stale (they used to be rendered from local Reddit .md drafts that CI never sees).
"""
import json
import os
import re
from datetime import datetime, timedelta
from html import escape
from urllib.parse import quote, urlencode

import hub_theme
from highlights_page import PAGE_CSS, build_highlight_days
from newsletter import newsletter_signup_html
from template import EASTERN, _main_hub_nav, build_seo_meta_tags, get_site_url

ROOT = os.path.dirname(os.path.abspath(__file__))

GUIDES = {
    "weekend-guide": {
        "eyebrow": "Weekend Guide",
        "per_day": 24,
        "other_slug": "weekday-guide",
        "other_label": "Weeknight guide",
        "theme": "weekend",
        "description": "Hand-picked things to do in Boston, Cambridge & Somerville this weekend: concerts, comedy, "
                       "markets, film, sports and free events, with times, prices, a map link and a note on why each is worth going to.",
    },
    "weekday-guide": {
        "eyebrow": "Weeknight Guide",
        "per_day": 16,
        "other_slug": "weekend-guide",
        "other_label": "Weekend guide",
        "theme": "weekday",
        "description": "Hand-picked things to do in Boston, Cambridge & Somerville Monday to Thursday: concerts, comedy, "
                       "film, jazz, talks and free events, with times, prices, a map link and a note on why each is worth going to.",
    },
}

CITY_KEYS = [("boston", "Boston", "🏙️"), ("cambridge", "Cambridge", "🎓"), ("somerville", "Somerville", "🎨")]

# kind -> (label, emoji, colour) for the tag and the photo placeholder
KINDS = {
    "music": ("Music", "🎸", "#7c3aed"), "comedy": ("Comedy", "🎤", "#e0483e"), "theater": ("Theater", "🎭", "#db2777"),
    "stage": ("Stage", "🎭", "#db2777"), "dance": ("Dance", "💃", "#ec4899"), "film": ("Film", "🎬", "#0284c7"),
    "art": ("Art", "🎨", "#d97706"), "markets": ("Market", "🛍️", "#b23a26"), "markets & festivals": ("Market", "🛍️", "#b23a26"),
    "family": ("Family", "🧸", "#f0628a"), "kids": ("Family", "🧸", "#f0628a"), "sports": ("Sports", "🏟️", "#16a34a"),
    "books": ("Books & talks", "📚", "#8b5cf6"), "talks": ("Talk", "🎙️", "#8b5cf6"), "learning": ("Talk", "🎙️", "#8b5cf6"),
    "community": ("Community", "🤝", "#0d9488"), "gaming": ("Games", "🎲", "#4f46e5"), "food": ("Food & drink", "🍽️", "#ea580c"),
    "clubbing": ("Nightlife", "🪩", "#0891b2"), "fitness": ("Active", "🏃", "#059669"), "tech": ("Tech", "💻", "#f07b2a"),
}
OTHER_KIND = ("Event", "✨", "#64748b")


def guide_days(slug, today):
    """The dates a guide covers: the weekend guide runs Fri-Sun (from today if it's already the weekend),
    the weeknight guide Mon-Thu (from today on a weeknight, else the coming week)."""
    wd = today.weekday()
    if slug == "weekend-guide":
        start = today if wd >= 4 else today + timedelta(days=4 - wd)
        end = start + timedelta(days=6 - start.weekday())
    else:
        start = today if wd <= 3 else today + timedelta(days=7 - wd)
        end = start + timedelta(days=3 - start.weekday())
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _span(days):
    a, b = days[0], days[-1]
    if a == b:
        return a.strftime("%a %b %-d")
    return f"{a.strftime('%b %-d')}–{b.strftime('%-d') if a.month == b.month else b.strftime('%b %-d')}"


def _trim(picks, n):
    keep = sorted(picks, key=lambda p: not p["curated"])[:n]
    return sorted(keep, key=lambda p: (p["sort"], not p["curated"], p["title"]))


def _is_free(p):
    return bool(re.search(r"\bfree\b", p.get("price") or "", re.I))


def _maps_url(p):
    where = ", ".join(x for x in (p.get("venue"), p.get("address") or p.get("area") or p.get("locality")) if x)
    if not where:
        return ""
    if not re.search(r"\bMA\b|,\s*Massachusetts\b", where):
        where += ", MA"
    return "https://www.google.com/maps/search/?" + urlencode({"api": "1", "query": where}, quote_via=quote)


def _calendar_url(p, day):
    start = p.get("start")
    if isinstance(start, datetime) and p.get("time"):
        s = start.astimezone(EASTERN) if start.tzinfo else start
        dates = f"{s.strftime('%Y%m%dT%H%M%S')}/{(s + timedelta(hours=2)).strftime('%Y%m%dT%H%M%S')}"
    else:
        dates = f"{day.strftime('%Y%m%d')}/{(day + timedelta(days=1)).strftime('%Y%m%d')}"
    q = {"action": "TEMPLATE", "text": p["title"], "dates": dates, "ctz": "America/New_York"}
    loc = ", ".join(x for x in (p.get("venue"), p.get("address")) if x)
    if loc:
        q["location"] = loc
    if p.get("url"):
        q["details"] = p["url"]
    return "https://calendar.google.com/calendar/render?" + urlencode(q, quote_via=quote)


def _card(p, day):
    label, emoji, color = KINDS.get(p.get("category") or "", OTHER_KIND)
    title = escape(p["title"])
    url = escape(p["url"]) if p.get("url") else ""
    when = escape(p["time"]) if p.get("time") else "All day"
    ext = ' target="_blank" rel="noopener"'
    if p.get("image"):
        media_inner = (f'<img src="{escape(p["image"])}" alt="" loading="lazy" '
                       f'onerror="this.parentNode.classList.add(\'g-ph\');this.remove()">')
        media_cls = "g-media"
    else:
        media_inner, media_cls = "", "g-media g-ph"
    media_tag = "a" if url else "div"
    media_href = f' href="{url}"{ext} tabindex="-1" aria-hidden="true"' if url else ' aria-hidden="true"'
    media = (f'<{media_tag} class="{media_cls}" style="--k:{color}" data-ph="{emoji}"{media_href}>'
             f'{media_inner}<span class="g-when">{when}</span></{media_tag}>')

    pick = '<span class="g-pick" title="Hand-chosen, with a note on why it\'s worth going">✨ Editor\'s pick</span>' if p["curated"] else ""
    free = _is_free(p)
    kicker = f'<div class="g-kicker"><span class="g-kind" style="--k:{color}">{emoji} {escape(label)}</span>{pick}</div>'
    head = f'<a href="{url}"{ext}>{title}</a>' if url else title
    note = f'<p class="g-note">{escape(p["note"])}</p>' if p.get("note") else ""

    maps = _maps_url(p)
    place = " · ".join(escape(x) for x in (p.get("venue"), p.get("area")) if x)
    if place and maps:
        place_html = f'<a class="g-fact g-loc" href="{escape(maps)}"{ext} title="Open in Google Maps">📍 {place}</a>'
    elif place:
        place_html = f'<span class="g-fact g-loc">📍 {place}</span>'
    else:
        place_html = ""
    price = p.get("price") or ""
    price_html = (f'<span class="g-fact g-free">Free</span>' if free
                  else f'<span class="g-fact">🎟️ {escape(price)}</span>' if price else "")

    actions = []
    if url:
        actions.append(f'<a class="g-btn g-btn-main" href="{url}"{ext}>{"Details" if free else "Details &amp; tickets"} →</a>')
    if maps:
        actions.append(f'<a class="g-btn" href="{escape(maps)}"{ext}>Directions</a>')
    actions.append(f'<a class="g-btn" href="{escape(_calendar_url(p, day))}"{ext}>+ Calendar</a>')

    return (f'<article class="g-card" data-city="{escape(p["city"])}" data-curated="{int(p["curated"])}" data-free="{int(free)}">'
            f'{media}<div class="g-body">{kicker}<h4 class="g-title">{head}</h4>{note}'
            f'<div class="g-facts">{place_html}{price_html}</div>'
            f'<div class="g-actions">{"".join(actions)}</div></div></article>')


def _run_card(x):
    label, emoji, color = KINDS.get(x.get("category") or "", OTHER_KIND)
    url = escape(x["url"]) if x.get("url") else ""
    head = f'<a href="{url}" target="_blank" rel="noopener">{escape(x["title"])}</a>' if url else escape(x["title"])
    a, b = x["from"], x["to"]
    span = a.strftime("%a %b %-d") if a == b else f"{a.strftime('%b %-d')} – {b.strftime('%b %-d')}"
    maps = _maps_url(x)
    place = escape(x.get("venue") or "")
    place_html = (f'<a class="g-loc" href="{escape(maps)}" target="_blank" rel="noopener">📍 {place}</a>' if place and maps
                  else f'<span>📍 {place}</span>' if place else "")
    price = f'<span>🎟️ {escape(x["price"])}</span>' if x.get("price") else ""
    note = f'<p class="g-note">{escape(x["note"])}</p>' if x.get("note") else ""
    return (f'<li class="g-run" data-city="{escape(x["city"])}" data-curated="{int(x["curated"])}" data-free="{int(_is_free(x))}">'
            f'<span class="g-run-ico" style="--k:{color}">{emoji}</span><div><div class="g-title">{head}</div>'
            f'<div class="g-run-meta"><span>🗓️ {escape(span)}</span>{place_html}{price}</div>{note}</div></li>')


GUIDE_CSS = """
  main { max-width: 1080px; }
  .g-hero { position: relative; overflow: hidden; border-radius: 22px; padding: 30px 28px 26px; margin: 0 0 18px;
    color: #fff; background: var(--hero-bg); box-shadow: 0 14px 40px rgba(15, 23, 42, .22); }
  .g-hero::after { content: ""; position: absolute; inset: auto -60px -90px auto; width: 320px; height: 320px; border-radius: 50%;
    background: radial-gradient(circle, rgba(255,255,255,.18), rgba(255,255,255,0) 70%); pointer-events: none; }
  .g-hero.weekend { --hero-bg: linear-gradient(130deg, #1e1b4b 0%, #4338ca 48%, #db2777 100%); }
  .g-hero.weekday { --hero-bg: linear-gradient(130deg, #0f172a 0%, #0f766e 55%, #0891b2 100%); }
  .g-eyebrow { display: inline-block; font-size: 12px; font-weight: 800; letter-spacing: .1em; text-transform: uppercase;
    background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.28); border-radius: 999px; padding: 4px 11px; margin: 0 0 12px; }
  .g-hero h1 { color: #fff; margin: 0 0 8px; font-size: clamp(28px, 5vw, 42px); }
  .g-hero h1 small { display: block; font-size: .5em; font-weight: 600; opacity: .85; margin-top: 4px; letter-spacing: 0; }
  .g-lede { margin: 0 0 16px; max-width: 680px; font-size: 15.5px; color: rgba(255,255,255,.88); }
  .g-stats { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 16px; padding: 0; list-style: none; }
  .g-stats li { background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.22); border-radius: 12px; padding: 7px 12px;
    font-size: 13px; line-height: 1.2; }
  .g-stats b { display: block; font-size: 19px; }
  .g-links { display: flex; flex-wrap: wrap; gap: 8px; position: relative; z-index: 1; }
  .g-links a { border-radius: 999px; padding: 8px 15px; font-size: 13.5px; font-weight: 700; text-decoration: none;
    background: rgba(255,255,255,.14); color: #fff; border: 1px solid rgba(255,255,255,.3); }
  .g-links a.primary { background: #fff; color: #1e1b4b; border-color: #fff; }
  .g-links a:hover { background: rgba(255,255,255,.26); }
  .g-links a.primary:hover { background: #eef2ff; }

  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; }
  .controls .chips { margin-top: 0; }
  .g-jump { display: flex; gap: 6px; flex-wrap: wrap; }
  .g-jump a { font-size: 12.5px; font-weight: 700; text-decoration: none; color: var(--fg); background: var(--card-2);
    border: 1px solid var(--border); border-radius: 8px; padding: 5px 10px; }
  .g-jump a:hover { border-color: var(--accent); color: var(--accent); }
  .controls .status { margin: 0 0 0 auto; }

  .g-day { margin-top: 30px; scroll-margin-top: 90px; }
  .g-day-h { display: flex; align-items: baseline; gap: 10px; margin: 0 0 4px; padding-bottom: 8px; border-bottom: 2px solid var(--border); }
  .g-day-h h2 { margin: 0; font-size: 24px; letter-spacing: -.01em; }
  .g-day-h h2 span { color: var(--accent); }
  .g-day-h .day-count { margin-left: auto; }
  .g-city h3 { font-size: 12px; font-weight: 800; letter-spacing: .09em; text-transform: uppercase; color: var(--muted); margin: 18px 0 10px; }
  .g-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 470px), 1fr)); gap: 12px; }

  .g-card { display: grid; grid-template-columns: 112px 1fr; gap: 0; background: var(--card); border: 1px solid var(--border);
    border-radius: 16px; overflow: hidden; transition: border-color .15s ease, box-shadow .15s ease, transform .15s ease; }
  .g-card:hover { border-color: color-mix(in srgb, var(--accent) 45%, var(--border)); box-shadow: 0 8px 22px rgba(15,23,42,.12); transform: translateY(-1px); }
  .g-card[data-curated="1"] { border-color: color-mix(in srgb, var(--gold) 45%, var(--border)); }
  .g-media { position: relative; display: block; text-decoration: none; min-height: 100%; background: var(--card-2); }
  .g-media img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  .g-ph { display: flex; align-items: center; justify-content: center;
    background: radial-gradient(circle at 30% 20%, rgba(255,255,255,.35), rgba(255,255,255,0) 55%),
                linear-gradient(150deg, color-mix(in srgb, var(--k) 78%, #fff) 0%, var(--k) 55%, color-mix(in srgb, var(--k) 70%, #000) 100%); }
  .g-ph::before { content: attr(data-ph); font-size: 38px; line-height: 1; filter: drop-shadow(0 4px 10px rgba(0,0,0,.3)); margin-bottom: 18px; }
  .g-when { position: absolute; left: 8px; right: 8px; bottom: 8px; text-align: center; font-size: 12px; font-weight: 800;
    color: #0f172a; background: rgba(255,255,255,.92); border-radius: 999px; padding: 3px 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .g-body { padding: 13px 15px 13px; min-width: 0; display: flex; flex-direction: column; }
  .g-kicker { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 5px; }
  .g-kind { font-size: 11px; font-weight: 800; letter-spacing: .02em; color: var(--k); background: color-mix(in srgb, var(--k) 13%, transparent);
    border-radius: 999px; padding: 2px 8px; }
  [data-theme="dark"] .g-kind { color: color-mix(in srgb, var(--k) 55%, #fff); }
  .g-pick { font-size: 11px; font-weight: 800; color: var(--gold); background: var(--gold-bg); border-radius: 999px; padding: 2px 8px; }
  .g-title { margin: 0 0 4px; font-size: 16.5px; line-height: 1.3; font-weight: 750; overflow-wrap: anywhere; }
  .g-title a { color: var(--fg); text-decoration: none; }
  .g-title a:hover { color: var(--accent); text-decoration: underline; }
  .g-note { margin: 0 0 8px; font-size: 14px; line-height: 1.5; color: var(--fg); opacity: .86; }
  .g-facts { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 13px; color: var(--muted); margin: auto 0 10px; padding-top: 2px; }
  .g-fact { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  a.g-loc { color: var(--muted); text-decoration: underline dotted; text-underline-offset: 3px; }
  a.g-loc:hover { color: var(--accent); }
  .g-free { color: #059669; font-weight: 800; }
  [data-theme="dark"] .g-free { color: #4ade80; }
  .g-actions { display: flex; flex-wrap: wrap; gap: 6px; }
  .g-btn { font-size: 12.5px; font-weight: 700; text-decoration: none; color: var(--fg); background: var(--card-2);
    border: 1px solid var(--border); border-radius: 9px; padding: 6px 10px; }
  .g-btn:hover { border-color: var(--accent); color: var(--accent); }
  .g-btn-main { background: var(--accent); border-color: var(--accent); color: #fff; }
  .g-btn-main:hover { color: #fff; filter: brightness(1.08); }

  .g-runs { margin-top: 8px; }
  .g-runs h2 { font-size: 20px; margin: 18px 0 10px; }
  .g-run-list { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 470px), 1fr)); gap: 10px; }
  .g-run { display: flex; gap: 12px; background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 12px 14px; }
  .g-run-ico { flex: none; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; font-size: 20px;
    background: color-mix(in srgb, var(--k) 16%, transparent); }
  .g-run-meta { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 13px; color: var(--muted); margin: 2px 0 4px; }
  .g-run .g-note { margin: 0; font-size: 13.5px; }
  .g-empty { margin-top: 26px; color: var(--muted); background: var(--card); border: 1px dashed var(--border); border-radius: 14px; padding: 22px; text-align: center; }

  @media (max-width: 560px) {
    .g-hero { padding: 22px 18px 20px; border-radius: 18px; }
    .g-card { grid-template-columns: 82px 1fr; }
    .g-ph::before { font-size: 30px; }
    .g-when { left: 5px; right: 5px; bottom: 6px; font-size: 11px; padding: 2px 4px; }
    .g-body { padding: 11px 12px; }
    .g-title { font-size: 15.5px; }
    .g-note { font-size: 13.5px; }
    .controls .chips, .g-jump { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; max-width: 100%; }
    .controls .chips::-webkit-scrollbar, .g-jump::-webkit-scrollbar { display: none; }
    .controls .chip, .g-jump a { flex: none; }
    .controls .status { margin-left: 0; }
  }
"""

FILTER_JS = """<script>
(function () {
  var city = 'all', picksOnly = false, freeOnly = false;
  var status = document.getElementById('status'), empty = document.getElementById('empty');
  function ok(el) {
    var c = el.dataset.city;
    return (city === 'all' || c === city) && (!picksOnly || el.dataset.curated === '1') && (!freeOnly || el.dataset.free === '1');
  }
  function apply() {
    var shown = 0;
    document.querySelectorAll('.g-day').forEach(function (day) {
      var n = 0;
      day.querySelectorAll('.g-card').forEach(function (c) { var v = ok(c); c.hidden = !v; if (v) n++; });
      day.querySelectorAll('.g-city').forEach(function (g) { g.hidden = !g.querySelector('.g-card:not([hidden])'); });
      var dc = day.querySelector('.day-count'); if (dc) dc.textContent = n + ' pick' + (n === 1 ? '' : 's');
      day.hidden = n === 0; shown += n;
    });
    var runs = document.querySelector('.g-runs');
    if (runs) {
      var r = 0; runs.querySelectorAll('.g-run').forEach(function (x) { var v = ok(x); x.hidden = !v; if (v) r++; });
      runs.hidden = r === 0;
    }
    document.querySelectorAll('.g-jump a').forEach(function (a) {
      var d = document.getElementById(a.getAttribute('href').slice(1)); a.hidden = !d || d.hidden;
    });
    empty.hidden = shown > 0;
    status.textContent = shown + ' pick' + (shown === 1 ? '' : 's');
  }
  document.getElementById('city-chips').addEventListener('click', function (ev) {
    var b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.city) {
      city = b.dataset.city;
      document.querySelectorAll('#city-chips button[data-city]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
    } else if (b.dataset.toggle) {
      var on = b.getAttribute('aria-pressed') !== 'true';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      if (b.dataset.toggle === 'picks') picksOnly = on; else freeOnly = on;
    }
    apply();
  });
})();
</script>"""


def _title(slug, days):
    span = _span(days)
    if slug == "weekend-guide":
        return f"Things to Do in Boston This Weekend ({span})", "Boston, Cambridge & Somerville this weekend"
    return f"Things to Do in Boston on Weeknights ({span})", "Boston, Cambridge & Somerville, Monday to Thursday"


def render_guide_page(slug, site_url=None, today=None, days_data=None, runs=None):
    """The guide page HTML. days_data/runs default to the Highlights ranking for the guide's dates."""
    cfg = GUIDES[slug]
    site_url = (site_url or get_site_url()).rstrip("/")
    today = today or datetime.now(EASTERN).date()
    dates = guide_days(slug, today)
    if days_data is None:
        days_data, runs = build_highlight_days(today, days=dates)
    runs = [x for x in (runs or []) if x["to"] >= dates[0] and x["from"] <= dates[-1]]

    title, sub = _title(slug, dates)
    meta = build_seo_meta_tags(
        site_url=site_url, title=f"{title} · Wicked Boston Events", description=cfg["description"], path=f"{slug}/",
        image_url=f"{site_url}/og-boston-weekend.jpg?v=2" if slug == "weekend-guide" else f"{site_url}/og-image.jpg?v=2")

    all_picks, sections, jumps = [], [], []
    for day in days_data:
        picks = _trim(day["picks"], cfg["per_day"])
        if not picks:
            continue
        d = day["date"]
        all_picks += picks
        groups = []
        for key, label, emoji in CITY_KEYS:
            cards = [_card(p, d) for p in picks if p["city"] == key]
            if cards:
                groups.append(f'<div class="g-city" data-city="{key}"><h3>{emoji} {label}</h3>'
                              f'<div class="g-grid">{"".join(cards)}</div></div>')
        did = d.strftime("%A").lower()
        jumps.append(f'<a href="#{did}">{d.strftime("%a %b %-d")}</a>')
        sections.append(f'<section class="g-day" id="{did}"><div class="g-day-h"><h2>{d.strftime("%A")} '
                        f'<span>{d.strftime("%B %-d")}</span></h2><span class="day-count">{len(picks)} picks</span></div>'
                        f'{"".join(groups)}</section>')

    n = len(all_picks)
    n_pick = sum(p["curated"] for p in all_picks)
    n_free = sum(_is_free(p) for p in all_picks)
    n_places = len({p["venue"] for p in all_picks if p.get("venue")})
    stats = "".join(f"<li><b>{v}</b>{escape(k)}</li>" for v, k in (
        (n, "picks"), (n_pick, "editor's picks"), (n_free, "free"), (n_places, "venues")) if v)
    lede = (f"The best of {'the weekend' if slug == 'weekend-guide' else 'the weeknights'}, "
            f"{escape(_span(dates))}, picked from 300+ local calendars and updated every few hours. "
            "<strong>✨ Editor's picks</strong> are hand-chosen with a note on why. Tap 📍 for a map.")
    runs_html = ""
    if runs:
        runs_html = (f'<section class="g-runs"><h2>🗓️ Running all {"weekend" if slug == "weekend-guide" else "week"}</h2>'
                     f'<ul class="g-run-list">{"".join(_run_card(x) for x in runs)}</ul></section>')
    body = "".join(sections) or '<p class="g-empty">Nothing announced yet. Check back soon.</p>'

    city_chips = ('<button class="chip" data-city="all" aria-pressed="true">All cities</button>'
                  + "".join(f'<button class="chip" data-city="{k}" aria-pressed="false">{l}</button>' for k, l, _ in CITY_KEYS)
                  + '<span class="chip-sep"></span>'
                  + '<button class="chip" data-toggle="picks" aria-pressed="false">✨ Editor\'s picks</button>'
                  + '<button class="chip" data-toggle="free" aria-pressed="false">Free</button>')

    items = [{"@type": "ListItem", "position": i + 1, "name": p["title"], "url": p["url"]}
             for i, p in enumerate([p for p in all_picks if p.get("url")][:30])]
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "description": cfg["description"],
          "url": f"{site_url}/{slug}/", "isPartOf": {"@type": "WebSite", "name": "Wicked Boston Events", "url": f"{site_url}/"},
          "mainEntity": {"@type": "ItemList", "numberOfItems": len(items), "itemListElement": items}}
    ld_json = json.dumps(ld).replace("</", "<\\/")
    nav = hub_theme.with_toggle(_main_hub_nav(slug))
    built = datetime.now(EASTERN).strftime("%b %-d, %-I:%M %p")
    h1_main = "This Weekend in Boston" if slug == "weekend-guide" else "Weeknights in Boston"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
<script type="application/ld+json">{ld_json}</script>
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{GUIDE_CSS}{hub_theme.TOGGLE_CSS}</style>
</head>
<body>
<header>
  <a class="logo" href="../"><span>Wicked</span> Boston Events</a>
{nav}
</header>
<main>
  <section class="g-hero {cfg["theme"]}">
    <p class="g-eyebrow">{escape(cfg["eyebrow"])} · {escape(_span(dates))}</p>
    <h1>{escape(h1_main)}<small>{escape(sub)}</small></h1>
    <p class="g-lede">{lede}</p>
    <ul class="g-stats">{stats}</ul>
    <div class="g-links">
      <a class="primary" href="../{cfg["other_slug"]}/">{escape(cfg["other_label"])} →</a>
      <a href="../highlights/">Highlights ✨</a>
      <a href="../">Full calendar</a>
    </div>
  </section>
  <div class="controls" role="region" aria-label="Filter the guide">
    <div class="chips" id="city-chips">{city_chips}</div>
    <nav class="g-jump" aria-label="Jump to a day">{"".join(jumps)}</nav>
    <div class="status" id="status" aria-live="polite">{n} picks</div>
  </div>
  {runs_html}
  {body}
  <p class="g-empty" id="empty" hidden>No picks match these filters.</p>
</main>
{newsletter_signup_html("../")}
<footer>Updated {escape(built)} from 300+ local calendars. Times and prices can change, so check the venue before you go. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
{FILTER_JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def roundup_guide_paths(reddit_dir=None):
    return ["highlights/"] + [f"{slug}/" for slug in GUIDES]


def write_highlights_redirect(base_dir, site_url=None):
    """Write /highlights/index.html showing the main calendar autofiltered to all highlights at /highlights/."""
    site_url = (site_url or get_site_url()).rstrip("/")
    idx_path = os.path.join(base_dir, "index.html")
    d = os.path.join(base_dir, "highlights")
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
    for slug in ("weekend", "weekdays"):
        sd = os.path.join(base_dir, slug)
        os.makedirs(sd, exist_ok=True)
        redir_html = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<title>Boston Event Highlights · Wicked Boston Events</title>'
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">'
            '<meta http-equiv="refresh" content="0; url=../highlights/">'
            '<script>location.replace("../highlights/")</script>'
            '</head><body><a href="../highlights/">View all Boston highlights &rarr;</a></body></html>\n'
        )
        with open(os.path.join(sd, "index.html"), "w", encoding="utf-8") as f:
            f.write(redir_html)

    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            html = f.read()
        inject = '<base href="../">\n<script>window.__DEFAULT_HIGHLIGHTS__=true;</script>\n'
        html = html.replace("<head>\n", f"<head>\n{inject}", 1)
        if '<base href="../">' not in html:
            html = html.replace("<head>", f"<head>\n{inject}", 1)
        html = re.sub(
            r'<link rel="canonical" href="[^"]*">',
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">',
            html,
            count=1,
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote highlights/index.html (in-place highlights calendar): {len(html):,} bytes")
        return out_path
    url = site_url + "/#picks=1&t=all"
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<title>Boston Event Highlights · Wicked Boston Events</title>'
        f'<link rel="canonical" href="{escape(url)}">'
        '<meta http-equiv="refresh" content="0; url=../#picks=1&amp;t=all">'
        '<script>location.replace("../#picks=1&t=all")</script>'
        '</head><body><a href="../#picks=1&amp;t=all">View all Boston highlights →</a></body></html>\n'
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote highlights/index.html: {len(html):,} bytes")
    return out_path


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None, today=None):
    """Writes /highlights/ plus the weekend and weeknight guides (reddit_dir is no longer used)."""
    written = [write_highlights_redirect(base_dir, site_url)]
    today = today or datetime.now(EASTERN).date()
    for slug in GUIDES:
        html = render_guide_page(slug, site_url, today=today)
        out_dir = os.path.join(base_dir, slug)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "index.html")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote {slug}/index.html: {len(html):,} bytes")
        written.append(out_path)
    return written


if __name__ == "__main__":
    write_roundup_guides(ROOT)
