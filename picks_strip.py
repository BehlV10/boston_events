"""Our picks for the day: up to three cards under the date on the home page, with the line on why to go.

The page builds them from the rows it is showing, so they follow the chosen date, area and filters, and a
show that has started drops out. Which three: the strongest by event_rank, one per venue and different kinds
of event first. Games and wrestling stay out (fans know about them; a skate night may come in), and
so do shows that run for weeks (template.is_featured_pick). When that leaves two picks, the day's strongest other
event that says what it is takes the third card (mark()). A venue this visitor's strip had the day before is used only when nothing else is
left; the browser remembers that (localStorage). A card shows the event's picture (carousel_images.py makes a small
copy), or an icon when there is none. "See all" opens /highlights/ on the same day. The same file is used in nyc_events and boston_events.
"""
import re
from html import escape

import line_icons
from pro_games import is_pro_game

FILL_PER_DAY = 8
FILL_MIN_RANK = 50      # event_rank: a one-off, or better
FILL_MIN_WORDS = 8      # a card has to say why
_BIG_RE = re.compile(r"(?i)\b(?:wwe|aew|ufc)\b")
_MATCH_RE = re.compile(r"(?i)\bvs?\.? |\bbowl:|\bwrestling\b|\bboxing\b")

# A standing weekly night: some are listed every week without a check, so a holiday may find the place closed
_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_WEEKLY_RE = re.compile(rf"(?i)\b(?:weekly|every (?:week|night|{_DAY})|{_DAY}(?:s|'s| nights?))\b")
# Ads for a club night rather than an event
_AD_RE = re.compile(r"(?i)\d+%|\bfmi\b|\bvip\b|bottle service|guest ?list|\bnightlife\b|\bdrinks? specials?\b")
_AD_SOURCE_RE = re.compile(r"(?i)\bposh\b")
# On these days plenty is closed, so a filler has to say it's on for the day
_HOLIDAYS = {(12, 24): r"christmas|x-?mas|holiday", (12, 25): r"christmas|x-?mas|holiday", (1, 1): r"new year", (7, 4): r"july 4|4th of july|fourth of july|independence"}


def _filler(e):
    """Can this event, not one of our picks, take a spare card? It has to say what it is, and be more than a
    weekly night or an ad."""
    about = e.get("description") or ""
    text = f'{e.get("name")} {about}'
    t = e.get("_time")
    if len(about.split()) < FILL_MIN_WORDS or not t or _WEEKLY_RE.search(text) or _AD_RE.search(text) \
            or _AD_SOURCE_RE.search(e.get("_source_venue") or ""):
        return False
    thanksgiving = t.month == 11 and t.weekday() == 3 and 22 <= t.day <= 28
    named = "thanksgiving" if thanksgiving else _HOLIDAYS.get((t.month, t.day))
    return not named or bool(re.search(named, text, re.I))


def is_game(e):
    """Something to watch two sides play: a pro or college game, wrestling, a fight."""
    title = e.get("name") or ""
    return is_pro_game(title) or bool(_BIG_RE.search(title)) or ((e.get("category") or "").lower() == "sports" and bool(_MATCH_RE.search(title)))


def mark(dated, is_pick, is_run):
    """Set e["_fill"] on each day's few strongest events that aren't our picks, for a day that's a card short."""
    import picks

    for _day, events in dated:
        left = FILL_PER_DAY
        for e in sorted(events, key=lambda e: -e.get("_rank", 0)):
            if not left or e.get("_rank", 0) < FILL_MIN_RANK:
                break
            if _filler(e) and not (is_pick(e) or is_run(e) or is_game(e)) \
                    and picks._eligible(e):
                e["_fill"] = True
                left -= 1


def picture(e):
    """The event's picture address, or "": its own, its page's, or the one the guides show for it."""
    import comedy_hub
    import market_images

    for url in (e.get("image"), e.get("page_image"), market_images.cached_image(e.get("url")), comedy_hub._hand_image(e.get("name"))):
        if isinstance(url, str) and url.startswith("http"):
            return re.sub(r"^http:", "https:", url)   # a plain http picture is blocked on our https page
    return ""


def attrs(e, featured):
    """The row's attributes that the strip reads."""
    if not featured and not e.get("_fill"):
        return ""
    pic = picture(e)
    return f' data-rank="{e.get("_rank", 0)}"' + (f' data-img="{escape(pic)}"' if pic else "") + ('' if featured else ' data-fill="1"') + (' data-game="1"' if is_game(e) else "")


CSS = r"""
  /* ---- picks_strip.py ---- */
  .op { padding:12px 0 16px; border-bottom:1px solid var(--border); }
  .op-h { display:flex; align-items:baseline; justify-content:space-between; gap:12px; margin:0 0 9px; }
  .op-h h3 { margin:0; font-family:var(--head); font-size:23px; line-height:1.1; color:var(--fg); }
  .op-h a, [data-theme] .op-h a { padding:6px 0; color:var(--accent); font-size:14px; font-weight:600; text-decoration:none; white-space:nowrap; }
  .op-h a:hover { text-decoration:underline; }
  .op ul { list-style:none; margin:0; padding:0; display:grid; grid-template-columns:repeat(auto-fit, minmax(0, 1fr)); grid-auto-flow:column; grid-auto-columns:minmax(0, 1fr); gap:10px; }
  .op li { min-width:0; display:flex; }
  .op li a, [data-theme] .op li a { flex:1; min-width:0; display:flex; flex-direction:column; gap:7px; padding:12px; border:1px solid rgba(255, 196, 0, .38); border-radius:10px; background:rgba(255, 196, 0, .08); color:var(--fg); text-decoration:none; }
  .op li a:hover { background:rgba(255, 196, 0, .14); }
  .op-top { display:flex; gap:12px; min-width:0; }
  .op-top > span:last-child { flex:1; min-width:0; display:flex; flex-direction:column; gap:3px; }
  .op-pic { flex:none; display:flex; align-items:center; justify-content:center; width:84px; height:84px; overflow:hidden; border-radius:8px; background:linear-gradient(160deg, rgba(217, 119, 6, .5), rgba(217, 119, 6, .16)), #17141a; }
  .op-pic img { width:100%; height:100%; object-fit:cover; object-position:50% 12%; display:block; }
  .op-pic:not(:has(img))::after { content:""; width:34px; height:34px; background:#fff; opacity:.8; -webkit-mask:__ICON__ center/contain no-repeat; mask:__ICON__ center/contain no-repeat; }
  .op-t { display:flex; justify-content:space-between; gap:8px; font-size:13px; font-weight:700; color:#f5c542; }
  [data-theme="light"] .op-t { color:#92400e; }
  .op-n { font-size:15.5px; font-weight:600; line-height:1.3; }
  .op-v { font-size:13.5px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .op-w { font-size:13.5px; line-height:1.4; }
  .op-n, .op-w { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden; }
  .op-w { -webkit-line-clamp:3; }
  @media (max-width: 900px) {
    .op { padding:8px 0 12px; }
    .op ul { display:flex; overflow-x:auto; scroll-snap-type:x proximity; scrollbar-width:none; }
    .op ul::-webkit-scrollbar { display:none; }
    .op li { flex:0 0 80%; scroll-snap-align:start; }
    .op-h a { min-height:40px; box-sizing:border-box; display:flex; align-items:center; }
    .op-w { -webkit-line-clamp:2; }
  }
""".replace("__ICON__", line_icons._url("ticket"))

# Goes after clean_layout.JS_POST, in the same script.
JS = r"""
    // ---- picks_strip.py ----
    {
      const OP_MAX = 3, OP_MIN = 2, box = document.createElement('section');
      const picksOnly = () => typeof picksOnlyChk !== 'undefined' ? !!(picksOnlyChk && picksOnlyChk.checked) : featuredOnly;
      const oneArea = () => {   // one area chosen here: the highlights open on it too
        const on = typeof cityBoxes !== 'undefined' ? Array.from(cityBoxes).filter(b => b.checked) : [];
        return on.length === 1 ? '&city=' + on[0].value : '';
      };
      const text = (li, s) => { const x = li.querySelector(s); return x ? x.textContent.trim() : ''; };
      let cards = [], was = '', seen = {};   // {date: venues its strip has shown}
      try { seen = JSON.parse(localStorage.getItem('picks_strip_venues')) || {}; } catch (_) {}
      const venueOf = li => text(li, '.venue-link') || li.dataset.venue;
      const dayBefore = iso => { const d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() - 1); return d.toISOString().slice(0, 10); };
      const remember = iso => {
        const all = new Set([...(seen[iso] || []), ...cards.map(venueOf)]);
        if (all.size === (seen[iso] || []).length) return;
        seen[iso] = Array.from(all);
        Object.keys(seen).forEach(d => { if (d < dayBefore(todayISO)) delete seen[d]; });
        try { localStorage.setItem('picks_strip_venues', JSON.stringify(seen)); } catch (_) {}
      };
      box.className = 'op';
      const choose = (rows, spare, before) => {
        const out = [], venues = new Set(), kinds = new Set();
        const byRank = list => list.slice().sort((a, b) => (+b.dataset.rank || 0) - (+a.dataset.rank || 0) || a.dataset.epoch - b.dataset.epoch);
        const take = list => [[true, true], [false, true], [false, false]].forEach(([newKind, newVenue]) => byRank(list).forEach(li => {
          const v = venueOf(li), k = li.dataset.bucket;
          if (out.length >= OP_MAX || venues.has(v) || (newKind && kinds.has(k)) || (newVenue && before.includes(v))) return;
          venues.add(v); kinds.add(k); out.push(li);
        }));
        take(rows);
        if (out.length >= OP_MIN) take(spare);   // most of the strip is always our own picks
        return out.sort((a, b) => a.dataset.epoch - b.dataset.epoch);
      };
      const draw = () => {
        const day = picksOnly() || starredOnly || nearMeActive || document.body.classList.contains('searching') ? null
          : Array.from(document.querySelectorAll('main > .day[data-date]:not(.empty)')).find(d => d.offsetParent && /^\d/.test(d.dataset.date));
        const now = Date.now() / 1000, rows = day ? Array.from(day.querySelectorAll('.cities .event[data-highlight]:not(.hidden)')) : [];
        const open = li => !li.dataset.game && !li.classList.contains('soldout') && +li.dataset.epoch > now;
        const spare = day ? Array.from(day.querySelectorAll('.cities .event[data-fill]:not(.hidden)')).filter(open) : [];
        cards = choose(rows.filter(li => li.dataset.feature && open(li)), spare, day ? seen[dayBefore(day.dataset.date)] || [] : []);
        if (cards.length < OP_MIN) { box.remove(); was = ''; return; }
        const iso = day.dataset.date, diff = Math.round((parseISO(iso) - parseISO(todayISO)) / 86400000);
        const when = diff === 0 ? 'today' : diff === 1 ? 'tomorrow' : 'for ' + DAYS_FULL[parseISO(iso).getDay()];
        const html = `<div class="op-h"><h3 id="op-title">Our picks ${when}</h3>${rows.length > cards.length ? `<a href="highlights/#day=${iso}${oneArea()}">See all highlights →</a>` : ''}</div>
          <ul>${cards.map((li, i) => {
            const why = li.querySelector('.curator-note'), label = why && why.querySelector('.note-label'), a = li.querySelector('.what > a');
            const note = why ? why.textContent.slice(label ? label.textContent.length : 0).trim() : text(li, '.desc'), area = text(li, '.subarea-tag');
            return `<li><a href="${escapeHTML(a ? a.href : '#')}" data-i="${i}"><span class="op-top"><span class="op-pic">${li.dataset.img ? `<img src="${escapeHTML(li.dataset.img)}" alt="" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">` : ''}</span><span><span class="op-t"><span>${escapeHTML(uxWhen(li).split(' · ')[0])}</span><span>${escapeHTML(text(li, '.cost'))}</span></span>
              <span class="op-n">${escapeHTML(uxTitle(li))}</span><span class="op-v">${escapeHTML([text(li, '.venue-link'), area].filter(Boolean).join(', '))}</span></span></span>${note ? `<span class="op-w">${escapeHTML(note)}</span>` : ''}</a></li>`;
          }).join('')}</ul>`;
        const h2 = day.querySelector('h2');
        if (html !== was) { box.innerHTML = html; was = html; }   // redrawn only when it changes, so a swipe or focus isn't lost
        if (h2.nextElementSibling !== box) h2.after(box);
        remember(iso);
      };
      box.setAttribute('aria-labelledby', 'op-title');
      box.addEventListener('click', e => {
        const a = e.target.closest('a[data-i]');
        if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey) {   // a card opens the same details panel as its row
          e.preventDefault(); e.stopPropagation();
          const link = cards[a.dataset.i].querySelector('.what > a');
          if (link) link.click();
        }
      });
      const syncWas = uxSync;
      uxSync = function (total) { syncWas(total); draw(); };
    }
"""
