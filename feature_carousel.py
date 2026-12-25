"""A "big shows" carousel for hub pages (EDM first): the next few weeks' standout one-off events,
one card per show, with the event's own image or a placeholder. Shared with nyc_events
(feature_carousel.py there); the film and comedy pages keep their own carousels.

A show stands out when it is at a large room (each hub passes its venue list), costs real money
($40+), or has a picture, and it is not a recurring club night (the same title three or more
times in the window). Each hub themes the cards through CSS variables on .fc-wrap.
"""
import re
from datetime import datetime, timedelta
from html import escape

import hub_theme

PER_VENUE_MAX = 3
_PRICE_RE = re.compile(r"\$\s*(\d+(?:\.\d{2})?)")
_KEY_RE = re.compile(r"[^a-z0-9]+")
_RECURRING_RE = re.compile(r"(?i)\b(weekly|every (?:mon|tue|wed|thu|fri|sat|sun)\w*|open format|happy hour|"
                           r"bottle service|ladies night|college night|industry night|guest ?list|free+ entry|rsvp)\b")
# Promoter-style listings ("〽️CERTIFIED(Fri) & RIVAS(Sat) ⛔️FREE ENTRY") rather than a named show
_PROMO_RE = re.compile("[\u2600-\u27bf\u303d\U0001F300-\U0001FAFF]")
# Add-ons sold as their own listings, not shows
_ADDON_RE = re.compile(r"(?i)\b(?:signed (?:tour )?poster|tour experience|merch(?:andise)? (?:bundle|package)|parking|vip (?:package|upgrade)|"
                       r"gift card|meet (?:&|and) greet (?:package|upgrade)|pre-?show dinner|seat upgrade)\b")
_AGE_RE = re.compile(r"\s*\(\s*(?:18|21)\s*\+\s*\)")


def _price(e):
    nums = [float(x) for x in _PRICE_RE.findall(str(e.get("price") or ""))]
    return max(nums) if nums else 0.0


def _key(title):
    return _KEY_RE.sub(" ", (title or "").lower()).strip()


def pick(events, start_of, is_big_venue, today, days=21, limit=14, runs=False, big_tag=""):
    """events -> up to `limit` dicts {title, venue, t, url, image, tag, more}, soonest first.

    is_big_venue(venue) may return a bool (True -> +3) or an int room tier (e.g. 4 for major
    halls/arenas, 3 for mid-size rooms, 0 otherwise). runs=True (theater) keeps a title that plays
    many nights as one card instead of treating it as a recurring club night; one that closes within
    the window is tagged with its last date. big_tag labels a big-room show; big_tag="" (default)
    leaves cards untagged."""
    horizon = today + timedelta(days=days)
    counts, rows = {}, []
    for e in events:
        t = start_of(e)
        if not isinstance(t, datetime) or not (today <= t.date() <= horizon):
            continue
        k = _key(e.get("name"))
        if not k:
            continue
        counts[k] = counts.get(k, 0) + 1
        rows.append((k, t, e))
    picked = {}
    for k, t, e in rows:
        title = " ".join(str(e.get("name") or "").split())
        if (counts[k] >= 3 and not runs) or _RECURRING_RE.search(title) or len(_PROMO_RE.findall(title)) >= 2 \
                or _ADDON_RE.search(title):
            continue
        venue = " ".join(str(e.get("venue") or "").split())
        title = _AGE_RE.sub("", title)
        if venue and title.lower().endswith(venue.lower()):   # "Dre Sinatra | The Grand Boston"
            title = re.sub(r"\s*[|@\-–]\s*$", "", title[:-len(venue)]).strip() or title
        image = e.get("image") if str(e.get("image") or "").startswith("http") else ""
        price = _price(e)
        raw_big = is_big_venue(venue)
        big_pts = (3 if raw_big else 0) if isinstance(raw_big, bool) else int(raw_big or 0)
        big = big_pts > 0
        score = big_pts + (1 if price >= 40 else 0) + (1 if image else 0)
        if not (big or (price >= 40 and image)):   # a big room, or a pricey show with a picture
            continue
        cur = picked.get(k)
        if cur is None:
            picked[k] = {"score": score, "title": title, "venue": venue, "t": t, "url": e.get("ticket_url") or e.get("url") or "",
                         "image": image, "tag": (big_tag if big else f"${int(price)}+") if big_tag else "", "more": 0, "last": t}
        else:
            cur["more"] += 1
            cur["image"] = cur["image"] or image
            cur["last"] = max(cur["last"], t)
            if t < cur["t"]:
                cur["t"], cur["url"] = t, e.get("ticket_url") or e.get("url") or cur["url"]
    if runs:
        # A run that closes inside the window gets "Thru Dec 11" and, like a one-night show, ranks
        # ahead of open-ended runs (Wicked plays every night; it shouldn't crowd out a closing show).
        close_by = horizon - timedelta(days=2)
        for c in picked.values():
            closing = c["more"] and c["last"].date() > c["t"].date() and c["last"].date() <= close_by
            if closing:
                c["tag"] = "Thru " + c["last"].strftime("%b %-d")
            if closing or not c["more"]:
                c["score"] += 1
    out, per_venue = [], {}
    for c in sorted(picked.values(), key=lambda x: (-x["score"], x["t"])):
        v = c["venue"].lower()
        if per_venue.get(v, 0) >= PER_VENUE_MAX:   # a weekly series at one club shouldn't fill the row
            continue
        per_venue[v] = per_venue.get(v, 0) + 1
        out.append(c)
        if len(out) >= limit:
            break
    return sorted(out, key=lambda x: x["t"])


def _card(c, today):
    d = c["t"].date()
    day = "Today" if d == today else "Tomorrow" if d == today + timedelta(days=1) else c["t"].strftime("%a, %b %-d")
    when = f"{day} · {c['t'].strftime('%-I:%M%p').lower().replace(':00', '')}"
    url = escape(c["url"])
    img = (f'<img src="{escape(c["image"])}" alt="" loading="lazy" '
           f'onerror="this.parentNode.classList.add(\'fc-ph\');this.remove()">') if c["image"] else ""
    cls = "fc-media" + ("" if c["image"] else " fc-ph")
    open_tag = (f'<a class="{cls}" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
                if url else f'<div class="{cls}" aria-hidden="true">')
    media = (open_tag + img + f'<span class="fc-date">{escape(c["t"].strftime("%a %b %-d"))}</span>'
             + (f'<span class="fc-tag">{escape(c["tag"])}</span>' if c["tag"] else "") + ("</a>" if url else "</div>"))
    title = f'<a href="{url}" target="_blank" rel="noopener">{escape(c["title"])}</a>' if url else escape(c["title"])
    more = f' <span class="fc-more">+{c["more"]} more</span>' if c["more"] else ""
    return (f'<article class="fc-card">{media}<div class="fc-body"><h3 class="fc-title">{title}</h3>'
            f'<div class="fc-venue">{escape(c["venue"])}</div><div class="fc-when">{escape(when)}{more}</div></div></article>')


def render(cards, eyebrow, today, variant="", icon=""):
    """The carousel block (empty string when there is nothing to feature). variant="list" themes it
    with the plain hub pages' own colors (light and dark); icon is the no-picture placeholder."""
    if not cards:
        return ""
    cls = "fc-wrap" + (f" fc-{variant}" if variant else "")
    return (f'<div class="{cls}" data-foldbox="featured"><div class="fc-head fold-head"><span class="fc-eyebrow">{escape(eyebrow)}</span>'
            '<div class="fc-arrows"><button type="button" class="fc-arrow fold-extra" data-dir="-1" aria-label="Scroll left">‹</button>'
            '<button type="button" class="fc-arrow fold-extra" data-dir="1" aria-label="Scroll right">›</button>'
            f'{hub_theme.fold_button("featured events")}</div></div>'
            f'<div class="fc-track li-{icon or "music"}">{"".join(_card(c, today) for c in cards)}</div></div>' + FC_JS)


FC_CSS = """
.fc-wrap { --fc-bg:#15121c; --fc-card:#1d1828; --fc-text:#f4f1ff; --fc-muted:#b3abc9; --fc-accent:#c9ff3d; --fc-accent-text:#14101d;
  margin: 18px 0 4px; text-align: left; }
.fc-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:10px; }
.fc-eyebrow { font-size:.78rem; font-weight:800; letter-spacing:.08em; text-transform:uppercase; color:var(--fc-accent); }
.fc-arrows { display:flex; gap:6px; }
.fc-arrow { width:32px; height:32px; border-radius:50%; border:1px solid rgba(255,255,255,.22); background:rgba(255,255,255,.06);
  color:var(--fc-text); font-size:1.2rem; line-height:1; cursor:pointer; }
.fc-arrow:hover { background:rgba(255,255,255,.14); }
.fc-track { display:flex; gap:12px; overflow-x:auto; scroll-behavior:smooth; scroll-snap-type:x mandatory; scrollbar-width:none; padding-bottom:4px; }
.fc-track::-webkit-scrollbar { display:none; }
.fc-card { flex:0 0 220px; scroll-snap-align:start; background:var(--fc-card); border-radius:12px; overflow:hidden;
  border:1px solid rgba(255,255,255,.08); display:flex; flex-direction:column; }
.fc-media { position:relative; display:block; aspect-ratio:16/10; overflow:hidden; background:var(--fc-bg); text-decoration:none; }
.fc-media img { width:100%; height:100%; object-fit:cover; display:block; }
.fc-ph { background:radial-gradient(circle at 30% 30%, rgba(201,255,61,.28), transparent 55%),
  radial-gradient(circle at 75% 70%, rgba(255,61,201,.30), transparent 55%), var(--fc-bg); }
.fc-ph::after { content:""; position:absolute; inset:0; margin:auto; font-size:30px; opacity:.75; }
.fc-date, .fc-tag { position:absolute; top:8px; font-size:.7rem; font-weight:800; padding:3px 8px; border-radius:999px; z-index:1; }
.fc-date { left:8px; background:rgba(0,0,0,.72); color:#fff; }
.fc-tag { right:8px; background:var(--fc-accent); color:var(--fc-accent-text); }
.fc-body { padding:10px 12px 12px; }
.fc-title { font-size:.95rem; line-height:1.25; margin:0 0 4px; color:var(--fc-text); display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.fc-title a { color:inherit; text-decoration:none; }
.fc-title a:hover { text-decoration:underline; }
.fc-venue { font-size:.8rem; color:var(--fc-muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.fc-when { font-size:.8rem; color:var(--fc-text); margin-top:4px; font-weight:600; }
.fc-more { color:var(--fc-muted); font-weight:500; }
@media (max-width:760px) { .fc-card { flex-basis:72%; } .fc-arrow { display:none; } }
/* Plain list hubs (theater, music): follow the page's own light/dark colors */
.fc-wrap.fc-list { --fc-bg:var(--bg); --fc-card:var(--card); --fc-text:var(--fg); --fc-muted:var(--muted);
  --fc-accent:var(--accent); --fc-accent-text:#fff; margin:22px auto 0; max-width:1100px; }
html:not([data-theme="light"]) .fc-wrap.fc-list { --fc-accent-text:#0c0e14; }
.fc-arrows { align-items:center; color:var(--fc-text); } .fc-wrap.folded .fc-head { margin-bottom:0; }
.fc-list .fc-card { border-color:var(--border); }
.fc-list .fc-arrow { border-color:var(--border); background:var(--card); color:var(--fg); }
.fc-list .fc-ph { background:linear-gradient(135deg, color-mix(in srgb, var(--accent) 22%, var(--card)), var(--card)); }
"""

FC_JS = """<script>(function(){var w=document.currentScript.previousElementSibling;if(!w)return;
var t=w.querySelector('.fc-track');w.querySelectorAll('.fc-arrow').forEach(function(b){b.addEventListener('click',function(){
t.scrollBy({left:(+b.dataset.dir)*Math.max(240,t.clientWidth*0.8),behavior:'smooth'});});});})();</script>"""
