"""The /tech/ hub for Boston: Clean editorial guide to Boston, Cambridge & Somerville tech, AI & startup events."""
import json
import re
from datetime import datetime
from html import escape

from venues_geo import resolve_event_geo
import near_words

CARD_LIMIT = 1000
INITIAL_PAGE_SIZE = 35

CHANNELS = [
    ("ai", "Artificial Intelligence", "laptop", re.compile(r"\b(ai|artificial intelligence|llm|gpt|agent|agents|machine learning|deep learning|genai|claude|openai|anthropic|rag|mcp|biotech ai)\b", re.I)),
    ("startups", "Startups & Founders", "laptop", re.compile(r"\b(startup|startups|founder|founders|entrepreneur|pitch|demo day|accelerator|yc|masschallenge|seed|series a|saas|b2b)\b", re.I)),
    ("biotech", "Biotech & HealthTech", "spark", re.compile(r"\b(biotech|healthtech|life science|pharma|medtech|genomics|clinical|bio)\b", re.I)),
    ("hackathons", "Hackathons & Demos", "music", re.compile(r"\b(hackathon|hack night|build night|demo night|vibecod|coding jam|buildathon)\b", re.I)),
    ("dev", "Dev & Engineering", "laptop", re.compile(r"\b(developer|developers|engineer|engineering|python|javascript|typescript|rust|golang|react|kubernetes|cloud|devops|data|security|cybersecurity|open source|software)\b", re.I)),
    ("networking", "Networking & Socials", "people", re.compile(r"\b(networking|happy hour|mixer|social|meetup|coffee|fireside|panel|dinner|drinks|community|coworking)\b", re.I)),
]

CITY_ORDER = ("boston", "cambridge", "somerville", "other")
CITY_DISPLAY = {
    "boston": "Boston",
    "cambridge": "Cambridge / MIT / Kendall",
    "somerville": "Somerville",
    "other": "Greater Boston",
}

TECH_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
    '<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">\n'
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>'
)

TECH_CSS = """
body.tech-hub {
  --t-accent: #FF5A00; --t-accent-hover: #E04E00;
  --t-bg: #0d0f15; --t-surface: #151822; --t-surface-2: #1c202e;
  --t-border: rgba(255,255,255,0.09); --t-fg: #f3f5fa; --t-muted: #98a2b3;
  background: var(--t-bg); color: var(--t-fg);
}
[data-theme="light"] body.tech-hub, html[data-theme="light"] body.tech-hub {
  --t-bg: #f8fafc; --t-surface: #ffffff; --t-surface-2: #f1f5f9;
  --t-border: #e5e7eb; --t-fg: #111827; --t-muted: #6b7280;
}
body.tech-hub main { max-width: none; padding: 0 0 56px; }
body.tech-hub .hub-grid { display: block; }
.th-hero {
  background: linear-gradient(125deg, rgba(10,14,26,0.92) 0%, rgba(16,20,34,0.84) 55%, rgba(255,90,0,0.22) 100%), #0b0e17;
  color: #fff; padding: 34px 20px 32px; border-bottom: 1px solid rgba(255,255,255,0.08);
}
.th-hero-inner { max-width: 1240px; margin: 0 auto; }
.th-kicker { font-size: 11px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: var(--t-accent); margin: 0 0 8px; }
.th-hero h1 { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: clamp(26px, 4.2vw, 40px); font-weight: 700; line-height: 1.1; margin: 0 0 8px; color: #fff; }
.th-sub { color: rgba(255,255,255,0.78); font-size: 14.5px; margin: 0; max-width: 640px; line-height: 1.5; }
.th-mob-bar { display: none; padding: 12px 14px 0; max-width: 1240px; margin: 0 auto; }
.th-mob-btn { width: 100%; padding: 10px 14px; border-radius: 10px; border: 1px solid var(--t-border); background: var(--t-surface); color: var(--t-fg); font: inherit; font-size: 14px; font-weight: 700; cursor: pointer; display: flex; justify-content: space-between; align-items: center; }
.th-layout { max-width: 1240px; margin: 22px auto 0; padding: 0 20px; display: grid; grid-template-columns: 270px minmax(0, 1fr); gap: 24px; align-items: start; }
.th-sidebar { position: sticky; top: 16px; background: var(--t-surface); border: 1px solid var(--t-border); border-radius: 14px; padding: 16px; display: flex; flex-direction: column; gap: 16px; max-height: calc(100vh - 32px); overflow-y: auto; }
.th-fg { display: flex; flex-direction: column; gap: 7px; }
.th-fg-title { font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--t-muted); margin: 0; }
.th-input, .th-select { width: 100%; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--t-border); background: var(--t-surface-2); color: var(--t-fg); font: inherit; font-size: 13.5px; outline: none; }
.th-chk { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--t-fg); cursor: pointer; }
.th-chk input { accent-color: var(--t-accent); width: 15px; height: 15px; }
.th-chk-cnt { margin-left: auto; font-size: 11.5px; color: var(--t-muted); }
.th-reset { width: 100%; padding: 7px 10px; border-radius: 8px; border: 1px solid var(--t-border); background: transparent; color: var(--t-muted); font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; }
.th-reset:hover { border-color: var(--t-accent); color: var(--t-accent); }
.th-map-wrap { border-radius: 10px; overflow: hidden; border: 1px solid var(--t-border); height: 220px; background: var(--t-surface-2); }
#th-map { width: 100%; height: 100%; }
.th-pin { background: #FF5A00; color: #fff; font-weight: 800; font-size: 11px; border: 2px solid #fff; border-radius: 50%; box-shadow: 0 2px 6px rgba(0,0,0,0.35); display: flex; align-items: center; justify-content: center; }
.th-feed-bar { font-size: 13.5px; color: var(--t-muted); font-weight: 600; margin-bottom: 10px; }
.th-day-hdr { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 18px; font-weight: 700; margin: 24px 0 10px; padding-bottom: 6px; border-bottom: 2px solid var(--t-border); color: var(--t-fg); }
.th-day-hdr:first-child { margin-top: 0; }
.th-boro-hdr { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--t-muted); margin: 14px 0 8px; }
.th-cards { display: flex; flex-direction: column; gap: 10px; }
.th-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; background: var(--t-surface); border: 1px solid var(--t-border); border-radius: 12px; padding: 14px 16px; text-decoration: none; color: inherit; transition: border-color .14s ease; }
.th-row:hover { border-color: var(--t-accent); }
.th-row-main { min-width: 0; flex: 1; }
.th-tags { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 6px; }
.th-tag { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 4px; background: rgba(99,102,241,0.14); color: #818cf8; }
[data-theme="light"] .th-tag { background: #eef2ff; color: #4338ca; }
.th-tag.t-ai { background: rgba(139,92,246,0.16); color: #a78bfa; }
.th-tag.t-startups { background: rgba(255,90,0,0.15); color: #fb923c; }
.th-tag.t-free { background: rgba(16,185,129,0.15); color: #34d399; }
.th-row-title { font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 16px; font-weight: 700; line-height: 1.25; margin: 0 0 4px; color: var(--t-fg); }
.th-row:hover .th-row-title { color: var(--t-accent); }
.th-row-meta { font-size: 13px; color: var(--t-muted); margin: 0; }
.th-row-desc { margin: 6px 0 0; font-size: 13px; color: var(--t-muted); line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.th-arrow { font-size: 18px; color: var(--t-muted); padding-top: 6px; flex-shrink: 0; }
.th-more-wrap { text-align: center; margin-top: 20px; }
.th-more-btn { padding: 10px 24px; border-radius: 999px; border: 0; background: var(--t-accent); color: #0c0e14; font: inherit; font-size: 13.5px; font-weight: 700; cursor: pointer; }
.th-empty { background: var(--t-surface); border: 1px solid var(--t-border); border-radius: 12px; padding: 28px 18px; text-align: center; color: var(--t-muted); }
@media (max-width: 900px) {
  .th-mob-bar { display: block; }
  .th-layout { grid-template-columns: 1fr; padding: 0 14px; margin-top: 12px; }
  .th-sidebar { display: none; position: static; max-height: none; }
  .th-sidebar.open { display: flex; }
}
"""


def _city_key(city_name):
    c = (city_name or "").lower()
    if "cambridge" in c or "kendall" in c or "mit" in c:
        return "cambridge"
    if "somerville" in c:
        return "somerville"
    if "boston" in c or any(k in c for k in ("seaport", "back bay", "fenway", "allston", "downtown")):
        return "boston"
    return "other"


def _topics_for(e):
    blob = f"{e.get('name') or ''} {e.get('venue') or ''} {(e.get('description') or '')[:260]}"
    out = [key for key, _lbl, _ic, rx in CHANNELS if rx.search(blob)]
    return out or ["networking"]


def _fmt_time(t):
    if not t or (t.hour == 0 and t.minute == 0):
        return "TBA"
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return f"{h}:{t.minute:02d} {ampm}" if t.minute else f"{h}:00 {ampm}"


def render_body(events):
    from template import EASTERN, _event_city, _is_event_free

    today = datetime.now(EASTERN).date()
    rows, chan_counts, city_counts, venues = [], {k: 0 for k, *_ in CHANNELS}, {}, set()
    for e in events[:CARD_LIMIT]:
        t = e.get("_time")
        if not t:
            continue
        d = t.date()
        venue = (e.get("venue") or e.get("_source_venue") or "Boston").strip()
        venues.add(venue)
        geo = resolve_event_geo(e) or {}
        c_key = _city_key(_event_city(e.get("venue"), e.get("_source_venue"), e))
        is_free = bool(_is_event_free(e))
        topics = _topics_for(e)
        for tk in topics:
            chan_counts[tk] = chan_counts.get(tk, 0) + 1
        city_counts[c_key] = city_counts.get(c_key, 0) + 1
        desc = re.sub(r"\s+", " ", (e.get("description") or "").strip())[:220]
        price = "Free" if is_free else (e.get("price") or "").strip()
        lat, lng = geo.get("lat"), geo.get("lng")
        rows.append({
            "title": (e.get("name") or "").strip(), "url": (e.get("url") or "").strip(),
            "venue": venue, "area": (geo.get("neighborhood") or "").strip(),
            "city": c_key, "date": d.isoformat(), "day_hdr": d.strftime("%A, %B %-d"),
            "time_lbl": _fmt_time(t), "price": price, "free": is_free,
            "topics": topics, "desc": desc,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })

    hero = (
        '<section class="th-hero"><div class="th-hero-inner">'
        '<p class="th-kicker">BOSTON · CAMBRIDGE · KENDALL SQ</p>'
        '<h1>Boston Tech, AI &amp; Startup Events</h1>'
        f'<p class="th-sub">{len(rows):,} upcoming AI meetups, biotech talks, hackathons, founder socials and demos across {len(venues)} Greater Boston venues.</p>'
        '</div></section>'
    )
    city_chks = "".join(
        f'<label class="th-chk"><input type="checkbox" class="th-boro-chk" value="{c}" checked>'
        f'<span>{escape(CITY_DISPLAY[c])}</span><span class="th-chk-cnt">{city_counts[c]}</span></label>'
        for c in CITY_ORDER if c in city_counts
    )
    topic_chks = "".join(
        f'<label class="th-chk"><input type="checkbox" class="th-topic-chk" value="{k}" checked>'
        f'<span>{escape(lbl)}</span><span class="th-chk-cnt">{chan_counts.get(k, 0)}</span></label>'
        for k, lbl, _ic, _ in CHANNELS
    )
    sidebar = (
        '<aside class="th-sidebar" id="th-sidebar" aria-label="Filter tech events">'
        '<div class="th-fg"><p class="th-fg-title">Search</p><input type="search" id="th-search" class="th-input" placeholder="AI, biotech, startups, MIT…" autocomplete="off"></div>'
        '<div class="th-fg"><p class="th-fg-title">When</p><select id="th-date" class="th-select"><option value="all">All Upcoming Dates</option><option value="today">Today</option><option value="tomorrow">Tomorrow</option><option value="weekend">This Weekend</option><option value="week">Next 7 Days</option></select></div>'
        f'<div class="th-fg"><p class="th-fg-title">City</p>{city_chks}</div>'
        f'<div class="th-fg"><p class="th-fg-title">Topics</p>{topic_chks}</div>'
        '<div class="th-fg"><p class="th-fg-title">Options</p><label class="th-chk"><input type="checkbox" id="th-free"><span>Free events only</span></label></div>'
        '<button type="button" class="th-reset" id="th-reset">↺ Reset filters</button>'
        '<div class="th-fg"><p class="th-fg-title">Event Map</p><div class="th-map-wrap"><div id="th-map" aria-label="Boston tech events map"></div></div></div>'
        '</aside>'
    )
    filters = '<div class="th-mob-bar"><button type="button" class="th-mob-btn" id="th-mob-toggle"><span>Filter Tech Events</span><span>Tap to open</span></button></div>'
    topic_labels = {k: lbl.split(" &")[0] for k, lbl, *_ in CHANNELS}
    data_json = json.dumps({"today": today.isoformat(), "labels": topic_labels, "cityOrder": list(CITY_ORDER), "cityDisplay": CITY_DISPLAY, "events": rows}, ensure_ascii=False).replace("</", "<\\/")
    body = (
        f'<div class="th-layout">{sidebar}'
        '<div class="th-feed"><div class="th-feed-bar"><span id="th-count"></span></div>'
        '<div id="th-list"></div><div class="th-more-wrap" id="th-more-wrap" hidden>'
        '<button type="button" class="th-more-btn" id="th-more">Load More Events</button></div></div></div>'
        f'<script id="th-data" type="application/json">{data_json}</script>'
    )
    return hero, filters, body


TECH_JS = near_words.add_to(f"""<script>
(function () {{
  var raw = document.getElementById('th-data'); if (!raw) return;
  var payload = JSON.parse(raw.textContent);
  var EVENTS = payload.events || [], LABELS = payload.labels || {{}}, CITY_ORDER = payload.cityOrder || [], CITY_DISPLAY = payload.cityDisplay || {{}};
  var PAGE = {INITIAL_PAGE_SIZE}, limit = PAGE;
  var today; try {{ today = new Intl.DateTimeFormat('en-CA', {{ timeZone: 'America/New_York' }}).format(new Date()); }} catch (e) {{ today = payload.today; }}
  function addDays(iso, n) {{ var d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }}
  var tomorrow = addDays(today, 1), next7 = addDays(today, 7);
  var wd = new Date(today + 'T12:00:00Z').getUTCDay();
  var fri = addDays(today, wd === 0 ? -2 : (wd === 6 ? -1 : 5 - wd)), sun = addDays(fri, 2);

  var searchIn = document.getElementById('th-search'), dateSel = document.getElementById('th-date'), freeChk = document.getElementById('th-free');
  var boroChks = [].slice.call(document.querySelectorAll('.th-boro-chk')), topicChks = [].slice.call(document.querySelectorAll('.th-topic-chk'));
  var listEl = document.getElementById('th-list'), countEl = document.getElementById('th-count'), moreWrap = document.getElementById('th-more-wrap');
  function esc(s) {{ return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }}
  var mobBtn = document.getElementById('th-mob-toggle'), sidebar = document.getElementById('th-sidebar');
  if (mobBtn && sidebar) mobBtn.addEventListener('click', function () {{ sidebar.classList.toggle('open'); setTimeout(function () {{ if (map) map.invalidateSize(); }}, 120); }});

  var map = null, layer = null;
  function initMap() {{
    if (map || typeof L === 'undefined') return;
    var el = document.getElementById('th-map'); if (!el) return;
    map = L.map(el, {{ scrollWheelZoom: false }}).setView([42.362, -71.084], 12);
    L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19 }}).addTo(map);
    layer = L.layerGroup().addTo(map);
  }}
  function updateMap(filtered) {{
    if (!map) initMap(); if (!layer) return;
    layer.clearLayers();
    var byV = {{}};
    filtered.forEach(function (e) {{
      if (e.lat == null || e.lng == null) return;
      if (!byV[e.venue]) byV[e.venue] = {{ venue: e.venue, area: e.area, lat: e.lat, lng: e.lng, count: 0 }};
      byV[e.venue].count++;
    }});
    Object.keys(byV).forEach(function (k) {{
      var v = byV[k], sz = v.count >= 10 ? 28 : 22;
      L.marker([v.lat, v.lng], {{ icon: L.divIcon({{ className: 'th-pin', html: String(v.count), iconSize: [sz, sz], iconAnchor: [sz/2, sz/2] }}) }})
        .bindPopup('<strong>' + esc(v.venue) + '</strong><br>' + esc(v.area) + ' · ' + v.count + ' events').addTo(layer);
    }});
  }}
  function render() {{
    var q = (searchIn.value || '').trim().toLowerCase(), qw = flatWords(q), df = dateSel.value, freeOnly = freeChk.checked;
    var activeCities = new Set(boroChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));
    var activeTopics = new Set(topicChks.filter(function (c) {{ return c.checked; }}).map(function (c) {{ return c.value; }}));
    var allTopics = activeTopics.size === topicChks.length;
    var filtered = EVENTS.filter(function (e) {{
      if (e.date < today) return false;
      if (freeOnly && !e.free) return false;
      if (!activeCities.has(e.city)) return false;
      if (!allTopics && !e.topics.some(function (tk) {{ return activeTopics.has(tk); }})) return false;
      if (df === 'today' && e.date !== today) return false;
      if (df === 'tomorrow' && e.date !== tomorrow) return false;
      if (df === 'weekend' && (e.date < fri || e.date > sun)) return false;
      if (df === 'week' && e.date > next7) return false;
      if (q && (e.title + ' ' + e.venue + ' ' + e.area + ' ' + e.desc).toLowerCase().indexOf(q) === -1 && !(qw && sameWords(e._w = e._w || flatWords([e.title, e.venue, e.area, e.desc].join(' ')), qw))) return false;
      return true;
    }});
    var slice = filtered.slice(0, limit);
    countEl.textContent = filtered.length ? 'Showing ' + slice.length + ' of ' + filtered.length.toLocaleString() + ' upcoming tech events' : '0 matching events';
    if (!slice.length) {{ listEl.innerHTML = '<div class="th-empty">No tech events match these filters.</div>'; }}
    else {{
      var byDate = {{}}, dateOrder = [];
      slice.forEach(function (e) {{
        if (!byDate[e.date]) {{ byDate[e.date] = {{ hdr: e.day_hdr, cities: {{}} }}; dateOrder.push(e.date); }}
        if (!byDate[e.date].cities[e.city]) byDate[e.date].cities[e.city] = [];
        byDate[e.date].cities[e.city].push(e);
      }});
      var out = [];
      dateOrder.forEach(function (d) {{
        var day = byDate[d];
        out.push('<h2 class="th-day-hdr">' + esc(day.hdr) + '</h2>');
        CITY_ORDER.forEach(function (c) {{
          var items = day.cities[c]; if (!items || !items.length) return;
          out.push('<h3 class="th-boro-hdr">' + esc(CITY_DISPLAY[c] || c) + '</h3><div class="th-cards">' + items.map(function (e) {{
            var tags = e.topics.slice(0, 2).map(function (tk) {{ return '<span class="th-tag t-' + tk + '">' + esc(LABELS[tk] || tk) + '</span>'; }}).join('') + (e.free ? '<span class="th-tag t-free">Free</span>' : '');
            var meta = [e.time_lbl, e.venue, e.area, (!e.free && e.price ? e.price : '')].filter(Boolean).join(' · ');
            return '<a class="th-row" href="' + esc(e.url || '#') + '" target="_blank" rel="noopener"><div class="th-row-main"><div class="th-tags">' + tags + '</div><h4 class="th-row-title">' + esc(e.title) + '</h4><p class="th-row-meta">' + esc(meta) + '</p>' + (e.desc ? '<p class="th-row-desc">' + esc(e.desc) + '</p>' : '') + '</div><span class="th-arrow" aria-hidden="true">→</span></a>';
          }}).join('') + '</div>');
        }});
      }});
      listEl.innerHTML = out.join('');
    }}
    moreWrap.hidden = slice.length >= filtered.length;
    updateMap(filtered);
  }}
  function onChange() {{ limit = PAGE; render(); }}
  [searchIn, dateSel, freeChk].forEach(function (el) {{ el.addEventListener(el === searchIn ? 'input' : 'change', onChange); }});
  boroChks.concat(topicChks).forEach(function (c) {{ c.addEventListener('change', onChange); }});
  document.getElementById('th-reset').addEventListener('click', function () {{
    searchIn.value = ''; dateSel.value = 'all'; freeChk.checked = false;
    boroChks.concat(topicChks).forEach(function (c) {{ c.checked = true; }}); limit = PAGE; render();
  }});
  document.getElementById('th-more').addEventListener('click', function () {{ limit += PAGE; render(); }});
  render();
}})();
</script>""")
