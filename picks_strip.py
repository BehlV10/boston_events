"""Our picks for the day: what the home page opens on. One lead pick with a large photo, up to five more, and the full
list behind "See all 368 events" (the owner asked for picks first, Dec 31, 2026: 368 rows at once was too much).

The page builds them from the rows it is showing, so they follow the chosen date, and a show that has started drops
out. Which ones: the strongest by event_rank, one per venue and different kinds of event first. The lead is the
strongest whose photo is large enough (carousel_images.py marks those); the rest are in time order. Games and wrestling stay out (fans know about them; a skate night
may come in), and so do shows that run for weeks (template.is_featured_pick). When that leaves two picks, the day's
strongest other event that says what it is takes the third place (mark()). A venue this visitor's strip had the day before is
used only when nothing else is left; the browser remembers that (localStorage). One card is kept for a venue no roundup
has picked from (event_rank.new_venue), when something there is good enough. carousel_images.py makes a small copy of each
photo. An event without one has no box in its place.

The list is only folded on a single day with nothing chosen: a search, a filter, an area, a sort or a saved list shows its
rows at once, and so does a day with fewer than two picks. Opened days stay open for the visit (sessionStorage). Without
JavaScript the list is simply there. The same file is used in nyc_events and boston_events.
"""
import re
from html import escape

import event_rank
from pro_games import is_pro_game

FILL_PER_DAY = 8
NEW_PER_DAY = 3         # of those, at venues we've never picked from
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
        left, new = FILL_PER_DAY, NEW_PER_DAY
        for e in sorted(events, key=lambda e: (-e.get("_rank", 0), not picture(e))):
            if not (left or new) or e.get("_rank", 0) < FILL_MIN_RANK:
                break
            first_time = event_rank.new_venue(e)
            if not (left or (new and first_time)):
                continue
            if _filler(e) and not (is_pick(e) or is_run(e) or is_game(e)) \
                    and picks._eligible(e):
                e["_fill"] = True
                left, new = max(left - 1, 0), max(new - first_time, 0)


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
    return f' data-rank="{e.get("_rank", 0)}"' + (f' data-img="{escape(pic)}"' if pic else "") + ('' if featured else ' data-fill="1"') + (' data-game="1"' if is_game(e) else "") + (' data-newvenue="1"' if event_rank.new_venue(e) else "")


CSS = r"""
  /* ---- picks_strip.py ---- */
  .op { padding:12px 0 16px; }
  .op-h { display:flex; align-items:baseline; justify-content:space-between; gap:12px; margin:0 0 12px; }
  .op-h h3 { margin:0; font-family:var(--head); font-size:23px; line-height:1.1; color:var(--fg); }
  .op-h a, [data-theme] .op-h a { padding:6px 0; color:var(--accent); font-size:14px; font-weight:600; text-decoration:none; white-space:nowrap; }
  .op-h a:hover { text-decoration:underline; }
  .op ul { list-style:none; margin:0; padding:0; display:grid; grid-template-columns:minmax(0, 1.1fr) minmax(0, 1fr); column-gap:24px; align-items:start; }
  .op li { grid-column:2; min-width:0; border-top:1px solid var(--border); }
  .op li:nth-child(2) { border-top:0; }
  .op li.lead { grid-column:1; grid-row:1 / span var(--rows); border-top:0; }
  .op li a, [data-theme] .op li a { display:flex; gap:12px; padding:12px 0; color:var(--fg); text-decoration:none; }
  .op li:nth-child(2) a { padding-top:0; }
  .op li.lead a { flex-direction:column; padding:0; }
  .op li a:hover .op-n { text-decoration:underline; text-underline-offset:3px; }
  .op li a:focus-visible, .op-all:focus-visible { outline:2px solid var(--accent); outline-offset:3px; border-radius:8px; }
  .op-b { order:1; flex:1; min-width:0; display:flex; flex-direction:column; gap:3px; }
  .op-pic { order:2; flex:none; width:104px; height:78px; overflow:hidden; border-radius:8px; background:var(--card-hover); }
  .op-pic img { width:100%; height:100%; object-fit:cover; object-position:50% 25%; display:block; }
  .lead .op-pic { order:0; width:100%; height:auto; aspect-ratio:13 / 8; border-radius:12px; }
  .op-t { display:flex; gap:10px; font-size:14px; font-weight:700; color:var(--gold); }
  .op-t .free { color:var(--green); }
  .op-t .cost { color:var(--muted); font-weight:600; }
  .op-n { font-size:16px; font-weight:600; line-height:1.3; }
  .lead .op-n { font-size:20px; font-weight:700; line-height:1.25; }
  .op-v { font-size:14px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .op-w { font-size:15px; line-height:1.45; }
  .op-n, .op-w { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden; }
  .op-w { -webkit-line-clamp:3; }
  .op-all { display:block; width:100%; min-height:48px; margin-top:16px; padding:10px 16px; border:1px solid var(--border); border-radius:8px; background:var(--card-hover); color:var(--fg); font:inherit; font-size:16px; font-weight:600; cursor:pointer; }
  .op-all:hover { border-color:var(--accent); }
  .op-all[hidden] { display:none; }
  .day.op-fold > :not(h2):not(.op) { display:none !important; }
  .day:not(.op-fold) > .op { border-bottom:1px solid var(--border); }
  @media (max-width: 900px) {
    .op { padding:8px 0 12px; }
    .op ul { display:block; }
    .op li.lead a { padding-bottom:12px; }
    .op li:nth-child(2) { border-top:1px solid var(--border); }
    .op li:nth-child(2) a { padding-top:12px; }
    .op-h a { min-height:44px; box-sizing:border-box; display:flex; align-items:center; }
    .op-w { -webkit-line-clamp:2; }
  }
"""

# Goes after clean_layout.JS_POST, in the same script.
JS = r"""
    // ---- picks_strip.py ----
    {
      const OP_MAX = 6, OP_MIN = 2, OP_FILL = 3, box = document.createElement('section');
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
        const take = (list, max) => [[true, true], [false, true], [false, false]].forEach(([newKind, newVenue]) => byRank(list).forEach(li => {
          const v = venueOf(li), k = li.dataset.bucket;
          if (out.length >= max || venues.has(v) || (newKind && kinds.has(k)) || (newVenue && before.includes(v))) return;
          venues.add(v); kinds.add(k); out.push(li);
        }));
        take(rows, OP_MAX);
        if (out.length >= OP_MIN) take(spare, OP_FILL);   // most of the strip is always our own picks
        const lead = byRank(out).find(li => li.dataset.wide) || byRank(out).find(li => li.dataset.img);
        // One card is for a venue we've never picked from: added when there's room, or in place of the weakest one
        if (out.length >= OP_MIN && !out.some(li => li.dataset.newvenue)) {
          const fits = li => li.dataset.newvenue && !venues.has(venueOf(li)) && !before.includes(venueOf(li));
          const li = byRank(rows).find(fits) || byRank(spare).find(fits);
          if (li && out.length >= OP_MAX) out.splice(out.indexOf(byRank(out).filter(x => x !== lead).pop()), 1);
          if (li) out.push(li);
        }
        return out.sort((a, b) => (b === lead) - (a === lead) || a.dataset.epoch - b.dataset.epoch);
      };
      // The full list, folded under the picks until it's asked for
      let opened = [];
      try { opened = JSON.parse(sessionStorage.getItem('picks_strip_open')) || []; } catch (_) {}
      const plain = () => !uxByTime && timeFrom === null && timeTo === null && !uxUnder20 && !(freeOnlyChk && freeOnlyChk.checked)
        && uxAreaLabel() === 'All areas' && !uxEl('active-tags').children.length;
      const fold = day => {
        document.querySelectorAll('.day.op-fold').forEach(d => { if (d !== day) d.classList.remove('op-fold'); });
        if (!day) return;
        const shown = Array.from(document.querySelectorAll('main > .day[data-date]:not(.empty)')).filter(d => d.offsetParent);
        const on = shown.length === 1 && plain() && !opened.includes(day.dataset.date), b = box.querySelector('.op-all');
        day.classList.toggle('op-fold', on);
        b.hidden = !on;
        b.textContent = `See all ${(+text(day, 'h2 .count')).toLocaleString()} events`;
      };
      const draw = () => {
        const day = picksOnly() || starredOnly || nearMeActive || document.body.classList.contains('searching') ? null
          : Array.from(document.querySelectorAll('main > .day[data-date]:not(.empty)')).find(d => d.offsetParent && /^\d/.test(d.dataset.date));
        const now = Date.now() / 1000, rows = day ? Array.from(day.querySelectorAll('.cities .event[data-highlight]:not(.hidden)')) : [];
        const open = li => !li.dataset.game && !li.classList.contains('soldout') && +li.dataset.epoch > now;
        const spare = day ? Array.from(day.querySelectorAll('.cities .event[data-fill]:not(.hidden)')).filter(open) : [];
        cards = choose(rows.filter(li => li.dataset.feature && open(li)), spare, day ? seen[dayBefore(day.dataset.date)] || [] : []);
        if (cards.length < OP_MIN) { box.remove(); was = ''; fold(null); return; }
        const iso = day.dataset.date, diff = Math.round((parseISO(iso) - parseISO(todayISO)) / 86400000);
        const when = diff === 0 ? 'today' : diff === 1 ? 'tomorrow' : 'for ' + DAYS_FULL[parseISO(iso).getDay()];
        const html = `<div class="op-h"><h3 id="op-title">Our picks ${when}</h3>${rows.length > cards.length ? `<a href="highlights/#day=${iso}${oneArea()}">See all highlights</a>` : ''}</div>
          <ul style="--rows:${Math.max(cards.length - 1, 1)}">${cards.map((li, i) => {
            const why = li.querySelector('.curator-note'), label = why && why.querySelector('.note-label'), a = li.querySelector('.what > a');
            const note = i ? '' : why ? why.textContent.slice(label ? label.textContent.length : 0).trim() : text(li, '.desc'), area = text(li, '.subarea-tag'), cost = text(li, '.cost');
            return `<li${i ? '' : ' class="lead"'}><a href="${escapeHTML(a ? a.href : '#')}" data-i="${i}"><span class="op-b"><span class="op-t"><span>${escapeHTML(uxWhen(li).split(' · ')[0])}</span>${cost ? `<span class="${/^free/i.test(cost) ? 'free' : 'cost'}">${escapeHTML(cost)}</span>` : ''}</span>
              <span class="op-n">${escapeHTML(uxTitle(li))}</span><span class="op-v">${escapeHTML([text(li, '.venue-link'), area].filter(Boolean).join(', '))}</span>${note ? `<span class="op-w">${escapeHTML(note)}</span>` : ''}</span>${li.dataset.img ? `<span class="op-pic"><img src="${escapeHTML(li.dataset.img)}" alt="" decoding="async" referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></span>` : ''}</a></li>`;
          }).join('')}</ul><button type="button" class="op-all"></button>`;
        const h2 = day.querySelector('h2');
        if (html !== was) { box.innerHTML = html; was = html; }   // redrawn only when it changes, so a swipe or focus isn't lost
        if (h2.nextElementSibling !== box) h2.after(box);
        fold(day);
        remember(iso);
      };
      box.setAttribute('aria-labelledby', 'op-title');
      box.addEventListener('click', e => {
        if (e.target.closest('.op-all')) {
          const day = box.closest('.day'), first = day.querySelector('.cities .city-section:not(.hidden) .city-pill');
          opened.push(day.dataset.date);
          try { sessionStorage.setItem('picks_strip_open', JSON.stringify(opened)); } catch (_) {}
          fold(day);
          if (first) first.focus({ preventScroll: true });   // the button is gone: go on from the list it opened
          return;
        }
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
