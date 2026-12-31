"""Our picks for the day: what the home page opens on. One lead pick with a large photo, up to five more, and the full
list behind "See all 368 events" (the owner asked for picks first, Dec 31, 2026: 368 rows at once was too much).

The page builds them from the rows it is showing, so they follow the chosen date, and a show that has started drops
out. Which ones: the strongest by event_rank, one per venue and different kinds of event first. The lead is the
strongest whose photo is large enough (carousel_images.py marks those); the rest are in time order. Games and wrestling stay out (fans know about them; a skate night
may come in), and so do shows that run for weeks (template.is_featured_pick). Days with fewer of our picks
are topped up from the rest of the day's best. A venue this visitor's strip had the day before is
used only when nothing else is left; the browser remembers that (localStorage). One card is kept for a venue no roundup
has picked from (event_rank.new_venue), when something there is good enough. carousel_images.py makes a small copy of each
photo. An event without one has no box in its place.

Under the cards come the rest of the day's best, up to 36 in all, in short rows by kind (best.py chooses them). With fewer
than three of our own picks the heading is "Best bets", since nobody chose those by hand.

The list is only folded on a single day with nothing chosen: a search, a filter, an area, a sort or a saved list shows its
rows at once, and so does a day with fewer than two picks or with no more events than the cards and rows would show. Opened days stay open for the visit (sessionStorage). Without
JavaScript the list is simply there. The same file is used in nyc_events and boston_events.
"""
import json
import re
from html import escape

import best
import event_rank
from pro_games import is_pro_game

BEST_PICS = 12          # of the day's best, how many bring a photo (for the cards of a day without our own picks)
BEST_PIC_DAYS = 14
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


def mark(dated, is_pick):
    """Set e["_best"] on each day's best events, best first (best.py)."""
    days = best.choose_days(dated, is_pick)
    for day, count in best.thin(days):
        print(f"::warning::Only {count} events were good enough for the picks on {day}")
    for n, (_day, events) in enumerate(days):
        for i, e in enumerate(events):
            e["_best"], e["_best_pic"] = i + 1, i < BEST_PICS and n < BEST_PIC_DAYS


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
    n = e.get("_best")
    if not featured and not n:
        return ""
    pic = picture(e) if featured or e.get("_best_pic") else ""
    return f' data-rank="{e.get("_rank", 0)}"' + (f' data-img="{escape(pic)}"' if pic else "") \
        + (f' data-best="{n}" data-kind="{best.ORDER.index(best.kind(e))}"' if n else "") \
        + (' data-game="1"' if is_game(e) else "") + (' data-newvenue="1"' if event_rank.new_venue(e) else "")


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
  /* The rest of the day's best, by kind */
  .op-more { margin:20px 0 0; columns:2; column-gap:32px; }
  .op-k { break-inside:avoid; margin:0 0 20px; }
  .op-k h4 { margin:0; padding:0 0 4px; border-bottom:2px solid var(--fg); font-family:var(--head); font-size:21px; line-height:1.15; color:var(--fg); }
  .op .op-k ul { display:block; }
  .op .op-k li, .op .op-k li:nth-child(2) { border-top:1px solid var(--border); } .op .op-k li:first-child { border-top:0; }
  .op .op-k li a, [data-theme] .op .op-k li a, .op .op-k li:nth-child(2) a { display:grid; grid-template-columns:68px minmax(0, 1fr) auto; gap:0 8px; align-items:baseline; min-height:44px; box-sizing:border-box; padding:8px 0; }
  .op-k .op-t { display:block; font-size:14px; color:var(--fg); white-space:nowrap; }
  .op-k .op-n { font-size:15.5px; } .op-k .op-v { grid-column:2; }
  .op-k .cost, .op-k .free { font-size:14px; color:var(--muted); white-space:nowrap; max-width:84px; overflow:hidden; text-overflow:ellipsis; } .op-k .free { color:var(--green); font-weight:600; }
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
    .op-more { columns:1; margin-top:12px; }
  }
"""

# Goes after clean_layout.JS_POST, in the same script.
JS = r"""
    // ---- picks_strip.py ----
    {
      const OP_MAX = 6, OP_MIN = 2, OP_OURS = 3, OP_DAY = 36, KINDS = __KINDS__, box = document.createElement('section');
      const picksOnly = () => typeof picksOnlyChk !== 'undefined' ? !!(picksOnlyChk && picksOnlyChk.checked) : featuredOnly;
      const oneArea = () => {   // one area chosen here: the highlights open on it too
        const on = typeof cityBoxes !== 'undefined' ? Array.from(cityBoxes).filter(b => b.checked) : [];
        return on.length === 1 ? '&city=' + on[0].value : '';
      };
      const text = (li, s) => { const x = li.querySelector(s); return x ? x.textContent.trim() : ''; };
      let cards = [], more = [], was = '', seen = {};   // {date: venues its strip has shown}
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
        const worth = li => li.dataset.feature ? 1000 + (+li.dataset.rank || 0) : 500 - (+li.dataset.best || 500);   // ours by rank, then the rest of the day's best
        const byRank = list => list.slice().sort((a, b) => worth(b) - worth(a) || a.dataset.epoch - b.dataset.epoch);
        const take = (list, max) => [[true, true], [false, true], [false, false]].forEach(([newKind, newVenue]) => byRank(list).forEach(li => {
          const v = venueOf(li), k = li.dataset.bucket;
          if (out.length >= max || venues.has(v) || (newKind && kinds.has(k)) || (newVenue && before.includes(v))) return;
          venues.add(v); kinds.add(k); out.push(li);
        }));
        take(rows, OP_MAX);
        take(spare, OP_MAX);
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
      const fold = (day, short) => {
        document.querySelectorAll('.day.op-fold').forEach(d => { if (d !== day) d.classList.remove('op-fold'); });
        if (!day) return;
        const shown = Array.from(document.querySelectorAll('main > .day[data-date]:not(.empty)')).filter(d => d.offsetParent);
        const on = !short && shown.length === 1 && plain() && !opened.includes(day.dataset.date), b = box.querySelector('.op-all');
        day.classList.toggle('op-fold', on);
        b.hidden = !on;
        b.textContent = `See all ${(+text(day, 'h2 .count')).toLocaleString()} events`;
      };
      const draw = () => {
        const day = picksOnly() || starredOnly || nearMeActive || document.body.classList.contains('searching') ? null
          : Array.from(document.querySelectorAll('main > .day[data-date]:not(.empty)')).find(d => d.offsetParent && /^\d/.test(d.dataset.date));
        const now = Date.now() / 1000, rows = day ? Array.from(day.querySelectorAll('.cities .event[data-highlight]:not(.hidden)')) : [];
        const open = li => !li.dataset.game && !li.classList.contains('soldout') && +li.dataset.epoch > now;
        const before = day ? seen[dayBefore(day.dataset.date)] || [] : [], ours = rows.filter(li => li.dataset.feature && open(li));
        const best = day ? Array.from(day.querySelectorAll('.cities .event[data-best]:not(.hidden)')).filter(li => !li.classList.contains('soldout') && +li.dataset.epoch > now).sort((a, b) => a.dataset.best - b.dataset.best) : [];
        cards = choose(ours, best.filter(li => !li.dataset.game).slice(0, 14), before);
        const picked = cards.filter(li => ours.includes(li)).length >= OP_OURS;   // fewer: no roundup has covered this day yet
        const same = li => uxTitle(li).toLowerCase(), have = new Set(cards.map(same)), rooms = new Set(cards.map(venueOf));
        more = best.filter(li => !have.has(same(li)) && !rooms.has(venueOf(li)) && have.add(same(li))).slice(0, OP_DAY - cards.length);
        const all = day ? day.querySelectorAll('.cities .event:not(.hidden)').length : 0, short = all <= cards.length + more.length;
        if (short) more = [];   // a day this small is its own short list: nothing to fold away
        if (cards.length < OP_MIN) { box.remove(); was = ''; fold(null); return; }
        const iso = day.dataset.date, diff = Math.round((parseISO(iso) - parseISO(todayISO)) / 86400000);
        const when = diff === 0 ? 'today' : diff === 1 ? 'tomorrow' : 'for ' + DAYS_FULL[parseISO(iso).getDay()];
        const starts = li => {   // "8:00 PM", without the end
          const [from, to] = uxWhen(li).split(' · ')[0].split(/\s*[–-]\s*/);
          return to && !/[ap]m/i.test(from) ? `${from} ${(to.match(/[ap]m/i) || [''])[0]}` : from;
        };
        const rest = () => !more.length ? '' : `<div class="op-more">${KINDS.map((name, k) => {
          const list = more.filter(li => +li.dataset.kind === k).sort((a, b) => a.dataset.epoch - b.dataset.epoch);
          return !list.length ? '' : `<section class="op-k"><h4>${name}</h4><ul>${list.map(li => {
            const a = li.querySelector('.what > a'), cost = text(li, '.cost');
            return `<li><a href="${escapeHTML(a ? a.href : '#')}" data-i="${cards.length + more.indexOf(li)}"><span class="op-t">${escapeHTML(starts(li))}</span><span class="op-n">${escapeHTML(uxTitle(li))}</span><span class="${/^free/i.test(cost) ? 'free' : 'cost'}">${escapeHTML(cost)}</span><span class="op-v">${escapeHTML([text(li, '.venue-link'), text(li, '.subarea-tag')].filter(Boolean).join(', '))}</span></a></li>`;
          }).join('')}</ul></section>`;
        }).join('')}</div>`;
        const html = `<div class="op-h"><h3 id="op-title">${picked ? 'Our picks' : 'Best bets'} ${when}</h3>${rows.length > cards.length ? `<a href="highlights/#day=${iso}${oneArea()}">See all highlights</a>` : ''}</div>
          <ul style="--rows:${Math.max(cards.length - 1, 1)}">${cards.map((li, i) => {
            const why = li.querySelector('.curator-note'), label = why && why.querySelector('.note-label'), a = li.querySelector('.what > a');
            const note = i ? '' : why ? why.textContent.slice(label ? label.textContent.length : 0).trim() : text(li, '.desc'), area = text(li, '.subarea-tag'), cost = text(li, '.cost');
            return `<li${i ? '' : ' class="lead"'}><a href="${escapeHTML(a ? a.href : '#')}" data-i="${i}"><span class="op-b"><span class="op-t"><span>${escapeHTML(uxWhen(li).split(' · ')[0])}</span>${cost ? `<span class="${/^free/i.test(cost) ? 'free' : 'cost'}">${escapeHTML(cost)}</span>` : ''}</span>
              <span class="op-n">${escapeHTML(uxTitle(li))}</span><span class="op-v">${escapeHTML([text(li, '.venue-link'), area].filter(Boolean).join(', '))}</span>${note ? `<span class="op-w">${escapeHTML(note)}</span>` : ''}</span>${li.dataset.img ? `<span class="op-pic"><img src="${escapeHTML(li.dataset.img)}" alt="" decoding="async" referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></span>` : ''}</a></li>`;
          }).join('')}</ul>${rest()}<button type="button" class="op-all"></button>`;
        const h2 = day.querySelector('h2');
        if (html !== was) { box.innerHTML = html; was = html; }   // redrawn only when it changes, so a swipe or focus isn't lost
        if (h2.nextElementSibling !== box) h2.after(box);
        fold(day, short);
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
          const link = [...cards, ...more][a.dataset.i].querySelector('.what > a');
          if (link) link.click();
        }
      });
      const syncWas = uxSync;
      uxSync = function (total) { syncWas(total); draw(); };
    }
""".replace("__KINDS__", json.dumps(best.ORDER))
