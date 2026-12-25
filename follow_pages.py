"""Follow venues and neighborhoods without an account, and /my-venues/, what's coming up at them.

The list lives in the visitor's browser (localStorage 'boston_following'), next to My Schedule, and is saved online under a private link
(see "The saved copy" below). The page also asks for one events file per followed place, so the host's request logs show which were opened:
    {"v": 1, "p": {"v:lilypad": {"n": "Lilypad", "ll": "42.37370,-71.10080", "t": 1766400000}, "a:davis-square": {...}}}
Keys are "v:" + the venue page's slug or "a:" + the neighborhood page's slug. n is the name when it was followed.
Venues the visitor doesn't want are kept the same way under "h". They're left out of the followed neighborhoods on /my-venues/
and nowhere else. A place is followed or hidden, never both: the last button pressed wins.

What gets written:
    my-venues/index.html     the page (one static file; its script reads the list and fetches the places on it)
    my-venues/follow.js      the follow buttons, the "My venues" pill and the list itself, on every page
    my-venues/places.json    every venue and neighborhood with a page, for the search box, the suggestions and venues that moved
    my-venues/whats-on.json  the names of each venue's next listings, so a keyword ("vinyl") finds the places that do it
    venues/<slug>/next.json  that venue's next events, as neighborhood_pages.week.json rows
Neighborhoods use the week.json they already have.

A venue's address on the site comes from its name (venue_pages.venue_slug), so a new name is a new address. When a followed
venue has no next.json, the page looks it up in places.json, in this order (settle() in PAGE_JS):
    1. "moved", kept by hand in venue_moves.json: {"old-slug": "new-slug"}
    2. "quiet": a venue we still know that has nothing listed. It stays on the list and says so.
    3. a venue at the same spot (40 meters) whose name shares a real word: switched, and the page says so
    4. otherwise it stays on the list as quiet, with whatever else is at that address offered beside it

Suggestions (suggest() in PAGE_JS) come from those two files, in the browser: the interests and keywords the visitor picked, else what
the venues they follow are like, with places in or near what they follow first. The picks are kept in localStorage 'boston_interests'
({"i": ["comedy"], "w": ["vinyl"]}) and nowhere else.

The saved copy (list-worker/, SYNC in FOLLOW_JS): the first time someone follows, hides or stars something, the browser gets a list of its
own at /api/list, with two links. Places and starred events (My Schedule) are on the same list.
    /l/#my-<16 letters>      private: whoever has it can change the list. It's in the address bar on /my-venues/ and in the "My venues" links.
    /l/#see-<12 letters>     view only: the followed places, not the hidden ones or the starred events
Both are after the #, which browsers don't send, so they aren't in request logs. localStorage 'boston_list' holds {"k": key, "v": view id,
"b": the list as we last got it, "at": when}. What changed since "b" is sent, never the whole list, so two devices can't undo each other.
A cookie our server sets brings the list back when a browser clears localStorage (Safari does after a week without a visit). When the
service can't be reached everything still works from the browser, and the page offers an older kind of link that holds the place names
themselves (/my-venues/#add=v.lilypad,a.davis-square&hide=v.some-bar), which asks before adding them.
"""

import json
import os
import re
from collections import Counter
from datetime import timedelta
from html import escape

SLUG = "my-venues"
MAX_ROWS = 60        # of a venue's events in next.json, or all of the next FULL_DAYS if that's more; its own page has the rest
FULL_DAYS = 14
TITLES = 14          # listing names per venue in whats-on.json
# What the visitor can say they're into: key, label, the listing categories that count, and words in a listing's name that do too
INTERESTS = (
    ("comedy", "Comedy", {"comedy"}, r"stand-?up|comedy|improv"),
    ("live", "Live music", {"music", "classical"}, ""),
    ("jazz", "Jazz & blues", set(), r"jazz|blues|bebop"),
    ("dj", "DJs & dancing", {"clubbing", "party", "nightlife", "dance"}, r"djs?|dance party|techno|disco"),
    ("latin", "Latin nights", set(), r"salsa|bachata|cumbia|reggaeton|latin"),
    ("theater", "Theater", {"theater"}, ""),
    ("film", "Film", {"film"}, r"screening"),
    ("games", "Trivia & games", {"gaming"}, r"trivia|board games?|bingo|chess|dungeons"),
    ("art", "Art & museums", {"art"}, r"gallery|exhibition|museum"),
    ("books", "Books & talks", {"books", "talks"}, r"poetry|book club|author|lecture"),
    ("karaoke", "Karaoke & open mics", set(), r"karaoke|open mic"),
    ("lgbtq", "LGBTQ+", set(), r"drag|queer|lgbtq?\+?|lesbian|gay"),
    ("food", "Food & drink", {"food"}, r"tasting|wine|brunch"),
    ("crafts", "Crafts & classes", {"dance class"}, r"pottery|knit\w*|crafts?|paint\w*|workshop|sewing"),
    ("outdoors", "Outdoors & fitness", {"outdoors", "fitness"}, r"yoga|run club|hike|birding"),
    ("markets", "Markets", {"markets"}, r"flea|farmers.? market|market"),
)
_INTEREST_RES = {key: re.compile(rf"\b(?:{words})\b", re.I) for key, _l, _c, words in INTERESTS if words}
# Offered as chips on the page; the Neighborhoods menu has the rest
FIRST_HOODS = ("davis-square", "harvard-square", "central-square", "union-square", "inman-square", "kendall-square", "back-bay", "fenway", "south-end", "seaport",
               "north-end", "allston", "jamaica-plain", "brookline")
_HERE = os.path.dirname(os.path.abspath(__file__))


def button(kind, slug, name, ll="", long=False):
    """A follow button. follow.js fills in its state; without the script it stays hidden."""
    text = f"♡ Follow {name}" if long else "♡ Follow"
    return (f'<button type="button" class="fol" data-fol="{kind}:{escape(slug)}" data-name="{escape(name)}"'
            f'{f" data-ll={chr(34)}{escape(ll)}{chr(34)}" if ll else ""}{" data-long" if long else ""} aria-pressed="false" hidden>'
            f'{escape(text)}</button>')


def pin_text(v):
    return f'{float(v["lat"]):.5f},{float(v["lng"]):.5f}' if v.get("lat") and v.get("lng") else ""


# On every page: the button, the pill and the message at the bottom
CSS = """
  .fol { display:inline-flex; align-items:center; min-height:40px; padding:0 16px; border:1px solid var(--accent); border-radius:999px; background:none;
    color:var(--accent); font:inherit; font-size:14px; font-weight:700; cursor:pointer; white-space:nowrap; max-width:100%; overflow:hidden; text-overflow:ellipsis; }
  .fol[hidden] { display:none; }
  .fol:hover { background:color-mix(in srgb, var(--accent) 14%, transparent); }
  .fol[aria-pressed="true"] { background:color-mix(in srgb, var(--accent) 18%, transparent); color:var(--fg); }
  .fol:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .ev-panel .fol { margin:8px 0 0; }
  .fol-hide { min-height:40px; padding:0 12px; border:0; background:none; color:var(--muted); font:inherit; font-size:14px; font-weight:600; cursor:pointer; white-space:nowrap; }
  .fol-hide:hover { color:var(--fg); text-decoration:underline; text-underline-offset:3px; }
  .fol-hide:focus-visible { outline:2px solid var(--accent); outline-offset:2px; border-radius:8px; }
  .hood-hero > .fol { margin:14px 0 6px; }
  .my-venues-pill { position:fixed; left:16px; bottom:calc(16px + env(safe-area-inset-bottom, 0px)); z-index:900; background:var(--card); color:var(--fg);
    border:1px solid var(--accent); font-weight:700; font-size:14px; padding:11px 16px; border-radius:999px; text-decoration:none; box-shadow:0 6px 20px rgba(0,0,0,.35); }
  .my-venues-pill[hidden] { display:none; }
  .schedule-bar .my-venues-link { display:inline-flex; align-items:center; padding:0 10px; font-size:13px; font-weight:700; color:var(--fg); text-decoration:none; white-space:nowrap; }
  .fol-toast { position:fixed; left:50%; transform:translateX(-50%); bottom:calc(76px + env(safe-area-inset-bottom, 0px)); z-index:10050; width:max-content; max-width:calc(100vw - 32px);
    box-sizing:border-box; display:flex; align-items:center; gap:14px; padding:12px 16px; border-radius:12px; background:var(--fg); color:var(--bg); font-size:14px; line-height:1.4; box-shadow:0 8px 28px rgba(0,0,0,.4); }
  .fol-toast a, .fol-toast button { color:inherit; background:none; border:0; padding:8px 0; font:inherit; font-weight:700; text-decoration:underline; text-underline-offset:3px; cursor:pointer; white-space:nowrap; }
"""

FOLLOW_JS = r"""// follow_pages.py: the places this browser follows, kept in localStorage and saved under a private link.
(function () {
  if (window.wbeFollow) return;
  var KEY = 'boston_following', me = document.currentScript, HOME = me && me.src ? new URL('.', me.src).href : '/my-venues/';
  var memory = null;   // used when the browser refuses to save (some private windows)
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function saved() {
    if (memory) return memory;
    var d = null; try { d = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
    function part(k) { return d && d[k] && typeof d[k] === 'object' ? d[k] : {}; }
    return { p: part('p'), h: part('h') };
  }
  function read() { return saved().p; }
  function write(p, quiet, h) {
    h = h || saved().h;
    try { localStorage.setItem(KEY, JSON.stringify({ v: 1, p: p, h: h })); memory = null; } catch (e) { memory = { p: p, h: h }; }
    if (quiet) return !memory;
    paint(document); bar();
    document.dispatchEvent(new CustomEvent('follow-change'));
    return !memory;
  }
  var api = window.wbeFollow = {
    home: HOME,
    all: read,
    has: function (k) { return has(read(), k); },
    hidden: function () { return saved().h; },
    // Hide a venue, which also stops following it. Returns what to put back for Undo.
    hide: function (k, name, ll) { var d = saved(), was = { p: d.p[k], h: d.h[k] }; delete d.p[k]; d.h[k] = { n: String(name).slice(0, 120), t: Math.floor(Date.now() / 1000) }; if (ll) d.h[k].ll = ll; write(d.p, false, d.h); return was; },
    unhide: function (k, was) { var d = saved(), rec = d.h[k]; delete d.h[k]; if (was && was.p) d.p[k] = was.p; write(d.p, false, d.h); return rec; },
    putHidden: function (recs) { var d = saved(); Object.keys(recs).forEach(function (k) { if (!has(d.p, k)) d.h[k] = recs[k]; }); return write(d.p, false, d.h); },
    add: function (k, name, ll) { var d = saved(), p = d.p; delete d.h[k]; p[k] = { n: String(name).slice(0, 120), t: Math.floor(Date.now() / 1000) }; if (ll) p[k].ll = ll; return write(p, false, d.h); },
    remove: function (k) { var p = read(), r = p[k]; delete p[k]; write(p); return r; },
    put: function (recs) { var d = saved(); Object.keys(recs).forEach(function (k) { d.p[k] = recs[k]; delete d.h[k]; }); return write(d.p, false, d.h); },
    // The site's own name and pin for a place that was followed from a listing
    fix: function (k, name, ll) { var p = read(), r = p[k]; if (r && (r.n !== name || (ll && r.ll !== ll))) { r.n = name; if (ll) r.ll = ll; write(p, true); } },
    // A venue that has a new address on the site keeps its place in the list
    rename: function (from, to, name, ll) {
      var p = read(), out = {};
      Object.keys(p).forEach(function (k) { if (k !== from) { if (!out[k]) out[k] = p[k]; } else if (!p[to]) out[to] = { n: name, t: p[k].t, ll: ll || p[k].ll }; });
      return write(out);
    },
    toast: toast, list: {}
  };

  function paint(root) {
    var p = read();
    [].forEach.call(root.querySelectorAll('.fol[data-fol]'), function (b) {
      var on = Object.prototype.hasOwnProperty.call(p, b.getAttribute('data-fol')), name = b.getAttribute('data-name');
      var text = (on ? '\u2665 Following' : '\u2661 Follow') + (b.hasAttribute('data-long') ? ' ' + name : '');
      if (b.hasAttribute('data-remove')) text = on ? 'Remove' : '\u2661 Follow';   // on the list of what you follow
      b.hidden = false; b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.setAttribute('aria-label', (b.hasAttribute('data-remove') && on ? 'Remove ' : 'Follow ') + name);
      if (b.textContent !== text) b.textContent = text;
    });
  }

  var pill = null, inBar = null, onPage = location.href.indexOf(HOME) === 0;
  function bar() {
    var n = Object.keys(read()).length, sched = document.getElementById('schedule-bar'), shown = !!sched && sched.style.display !== 'none';
    if (onPage) return;
    if (sched && !inBar) {   // the home page's My Schedule bar sits in the middle of the bottom, so the link joins it there
      inBar = document.createElement('a'); inBar.className = 'my-venues-link'; inBar.href = api.home;
      sched.insertBefore(inBar, sched.lastElementChild);
      if (window.MutationObserver) new MutationObserver(bar).observe(sched, { attributes: true, attributeFilter: ['style'] });
    }
    if (inBar) inBar.href = api.home; if (pill) pill.href = api.home;
    if (inBar) { inBar.hidden = !n; inBar.style.display = n ? '' : 'none'; inBar.textContent = '\u2665 My venues (' + n + ')'; }
    if (!pill && n) { pill = document.createElement('a'); pill.className = 'my-venues-pill'; pill.href = api.home; document.body.appendChild(pill); }
    if (pill) { pill.hidden = !n || shown; pill.textContent = '\u2665 My venues (' + n + ')'; }
  }

  var note = null, timer = 0;
  function toast(text, action, run) {   // action: a link's words when run is an address, else a button's
    if (note) note.remove();
    note = document.createElement('div'); note.className = 'fol-toast'; note.setAttribute('role', 'status');
    var s = document.createElement('span'); s.textContent = text; note.appendChild(s);
    if (action) {
      var a = document.createElement(typeof run === 'string' ? 'a' : 'button');
      a.textContent = action;
      if (typeof run === 'string') a.href = run; else { a.type = 'button'; a.addEventListener('click', function () { note.remove(); run(); }); }
      note.appendChild(a);
    }
    var open = document.querySelector('dialog[open]');   // the details panel is on top of everything else on the page
    (open || document.body).appendChild(note);
    clearTimeout(timer); timer = setTimeout(function () { note.remove(); }, 6000);
  }

  document.addEventListener('click', function (ev) {
    var x = ev.target.closest && ev.target.closest('.fol-hide[data-hide]');
    if (x) {
      ev.preventDefault();
      var key = x.getAttribute('data-hide'), label = x.getAttribute('data-name'), box = x.closest('dialog[open]');
      if (box) box.close();   // the listing it was opened from is about to go
      if (has(api.hidden(), key)) { api.unhide(key); toast(label + ' is showing again.'); return; }
      var was = api.hide(key, label, x.getAttribute('data-ll') || '');
      toast('Hiding ' + label + (was.p ? ', and no longer following it.' : '.'), 'Undo', function () { api.unhide(key, was); });
      return;
    }
    var b = ev.target.closest && ev.target.closest('.fol[data-fol]');
    if (!b) return;
    ev.preventDefault();
    var k = b.getAttribute('data-fol'), name = b.getAttribute('data-name');
    if (api.has(k)) {
      var rec = api.remove(k);
      toast('Stopped following ' + name + '.', 'Undo', function () { var back = {}; back[k] = rec; api.put(back); });
    } else if (api.add(k, name, b.getAttribute('data-ll') || '')) {
      if (onPage) toast('Following ' + name + '.'); else toast('Following ' + name + '.', 'My venues', api.home);
    } else toast('Following ' + name + ' until you close this window. This browser isn\u2019t letting the site save anything.');
  });

  // Only on My venues: hiding changes nothing on the other pages, so they don't offer it
  function hideButton(k, name, ll) {
    var on = has(api.hidden(), k), b = document.createElement('button');
    b.type = 'button'; b.className = 'fol-hide'; b.setAttribute('data-hide', k); b.setAttribute('data-name', name); if (ll) b.setAttribute('data-ll', ll);
    b.textContent = on ? 'Show again' : 'Hide this place'; b.setAttribute('aria-label', (on ? 'Show ' : 'Hide ') + name + (on ? ' again' : ''));
    return b;
  }
  api.hideButton = hideButton;

  // The details panel (event_panel.py) names the venue with a link to its page: offer to follow it there too
  function inPanel(box) {
    var where = box.querySelector('.ev-where'), a = where && where.querySelector('a[href*="venues/"]');
    if (!a || box.querySelector('.fol')) return;
    var m = /(?:^|\/)venues\/([a-z0-9-]+)\/$/.exec(a.getAttribute('href')); if (!m) return;
    var b = document.createElement('button');
    b.type = 'button'; b.className = 'fol'; b.setAttribute('data-long', '');
    b.setAttribute('data-fol', 'v:' + m[1]); b.setAttribute('data-name', a.textContent.trim());
    where.insertAdjacentElement('afterend', b); paint(box);
    if (onPage) b.insertAdjacentElement('afterend', hideButton('v:' + m[1], b.getAttribute('data-name'), ''));
  }
  document.addEventListener('ev-open', function () { var box = document.querySelector('dialog.ev-panel[open]'); if (box) inPanel(box); });

  // --- The saved copy (list-worker/worker.js) ---
  var MINE = 'boston_list', STARS = 'boston_starred_events', ROWS = 'boston_schedule_events', PARTS = ['p', 'h', 's'], WAIT = 1200, FRESH = 600;
  var API = location.hostname === 'staging.wicked-boston-events.pages.dev' ? 'https://www.wickedbostonevents.com/api/list' : new URL('../api/list', HOME).href;
  var trouble = 0, soon = 0;   // trouble: the last answer that wasn't 200, 1 when there was none
  function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function none() { return { p: {}, h: {}, s: {} }; }
  function state() { var st = get(MINE, {}); if (!st.b) st.b = none(); return st; }
  function keep(st) { try { localStorage.setItem(MINE, JSON.stringify(st)); } catch (e) {} api.home = HOME + (st.k ? '#my-' + st.k : ''); bar(); }
  function mine() {   // what this browser has now
    var d = saved(), rows = get(ROWS, {}), s = {};
    get(STARS, []).forEach(function (k) { if (Array.isArray(rows[k])) s[k] = rows[k]; });
    return { p: d.p, h: d.h, s: s };
  }
  function count(d) { return PARTS.reduce(function (n, x) { return n + Object.keys(d[x]).length; }, 0); }
  function since(b, c) {   // what changed from b to c
    var set = none(), del = { p: [], h: [], s: [] }, n = 0;
    PARTS.forEach(function (x) {
      Object.keys(c[x]).forEach(function (k) { if (!has(b[x], k)) { set[x][k] = c[x][k]; n++; } });
      Object.keys(b[x]).forEach(function (k) { if (!has(c[x], k)) { del[x].push(k); n++; } });
    });
    return { set: set, del: del, n: n };
  }
  function base(st) {   // localStorage lost only some of what we keep: that's not the visitor removing it
    var b = { p: st.b.p || {}, h: st.b.h || {}, s: st.b.s || {} };
    try { if (localStorage.getItem(KEY) === null) { b.p = {}; b.h = {}; } if (localStorage.getItem(STARS) === null) b.s = {}; } catch (e) {}
    return b;
  }
  function put(m) {   // into this browser, telling the page what changed
    var was = mine(), same = function (x) { return JSON.stringify(was[x]) === JSON.stringify(m[x]); };
    if (!same('s')) {
      var rows = get(ROWS, {}), bare = get(STARS, []).filter(function (k) { return !Array.isArray(rows[k]); });   // starred long ago, without its details
      try { localStorage.setItem(STARS, JSON.stringify(bare.concat(Object.keys(m.s)))); localStorage.setItem(ROWS, JSON.stringify(m.s)); } catch (e) {}
      document.dispatchEvent(new CustomEvent('stars-change'));
    }
    if (!same('p') || !same('h')) write(m.p, false, m.h);
  }
  function adopt(k, v, theirs, b) {   // their list, with what changed here since b on top
    var d = since(b, mine()), m = JSON.parse(JSON.stringify(theirs)), st = state();
    PARTS.forEach(function (x) { d.del[x].forEach(function (key) { delete m[x][key]; }); Object.keys(d.set[x]).forEach(function (key) { m[x][key] = d.set[x][key]; }); });
    Object.keys(d.set.p).forEach(function (key) { delete m.h[key]; }); Object.keys(d.set.h).forEach(function (key) { delete m.p[key]; });
    keep({ k: k, v: v, b: theirs, at: Math.floor(Date.now() / 1000), told: st.told });
    put(m);
  }
  function ask(body) {   // -> {status, body}. status 1: no answer from the service (offline, or a copy of the site without it)
    return fetch(API, { method: 'POST', body: JSON.stringify(body), keepalive: JSON.stringify(body).length < 60000, credentials: 'same-origin' })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, body: j }; }); }).catch(function () { return { status: 1, body: {} }; });
  }
  function alone(run) { return navigator.locks ? navigator.locks.request(MINE, run) : Promise.resolve(run()); }   // one tab at a time
  function told() { document.dispatchEvent(new CustomEvent('list-saved')); }
  function sync() {
    clearTimeout(soon); soon = 0;
    if (memory) return Promise.resolve();
    return alone(function () {
      var st = state(), b = st.k ? base(st) : none(), now = mine(); if (st.off || (!st.k && !count(now))) return;
      var d = since(b, now);
      return ask(st.k ? { do: 'save', key: st.k, set: d.set, del: d.del } : { do: 'create', set: d.set }).then(function (r) {
        trouble = r.status === 200 ? 0 : r.status;
        if (r.status === 200) adopt(st.k || r.body.key, r.body.view, r.body.list, b);
        else if (r.status === 404 && st.k) { keep({ told: st.told }); later(); }   // a year unopened: start a new one from what's here
        else if (r.status === 410 && r.body.kept) keep({ off: 1 });
        else if (r.status === 410) { keep({}); put(none()); toast('This list was deleted.'); }
      });
    }).then(function () { told(); remind(); });
  }
  function later() { clearTimeout(soon); soon = setTimeout(sync, WAIT); }
  function changed() { var st = state(); if (!st.off && !memory && since(st.k ? base(st) : none(), mine()).n) later(); }
  function remind() {   // once, when there's something worth keeping
    var st = state(); if (!st.k || st.told || onPage || count(mine()) < 3) return;
    st.told = 1; keep(st);
    setTimeout(function () { toast('Your list has its own private link. Save it so you can\u2019t lose your list.', 'Get my link', api.home); }, note && note.isConnected ? 4500 : 0);
  }
  api.list = {
    saving: function () { var st = state(); return st.off ? 'off' : memory ? 'cant' : st.k ? 'on' : trouble ? 'trouble' : 'wait'; },
    behind: function () { return trouble; },
    key: function () { return state().k || ''; },
    link: function () { var st = state(); return st.k ? new URL('../l/#my-' + st.k, HOME).href : ''; },
    share: function () { var st = state(); return st.v ? new URL('../l/#see-' + st.v, HOME).href : ''; },
    stars: function () { return Object.keys(mine().s).length; },
    start: function () { keep({}); return sync(); },
    sync: sync,
    open: function (key) { return ask({ do: 'open', key: key }); },
    view: function (id) { return ask({ do: 'view', id: id }); },
    // Use a list from a link here. What this browser had is added to it.
    use: function (key, got) { return alone(function () { adopt(key, got.view, got.list, none()); }).then(sync); },
    // Off our server. keepHere: this browser and the list's other devices each keep their own copy.
    remove: function (keepHere) {
      clearTimeout(soon);
      return alone(function () {
        var st = state(); if (!st.k) return done({ status: 200 });
        return ask({ do: 'delete', key: st.k, keep: !!keepHere }).then(done);
      });
      function done(r) { if (r.status === 200) { keep(keepHere ? { off: 1 } : {}); if (!keepHere) put(none()); } told(); return r.status === 200; }
    }
  };
  document.addEventListener('follow-change', changed);
  document.addEventListener('stars-saved', changed);
  window.addEventListener('pagehide', function () {   // leaving before the wait is over. The next page sends it again if this doesn't arrive.
    var st = state(); if (!soon || !st.k || st.off) return;
    var d = since(base(st), mine()); if (d.n) ask({ do: 'save', key: st.k, set: d.set, del: d.del });
  });
  (function () {
    var st = state(), link = /^#(my|see)-/.test(location.hash) && onPage;
    if (st.k) api.home = HOME + '#my-' + st.k;
    if (st.off || memory) return;
    if (!st.k && /(?:^|; )boston_list_on=1/.test(document.cookie)) api.list.ready = alone(function () {
      return ask({ do: 'mine' }).then(function (r) { if (r.status === 200 && r.body.key && !state().k) { adopt(r.body.key, r.body.view, r.body.list, none()); changed(); } });
    }).then(told);
    else if (st.k ? onPage || since(base(st), mine()).n || Date.now() / 1000 - (st.at || 0) > FRESH : onPage && !link) api.list.ready = sync();
  })();

  // --- The Neighborhoods menu in the top bar (guide_hubs.py): every neighborhood, a box to find one, and the ones you follow ---
  var menu = document.getElementById('hood-menu'), filled = false;
  function item(ul, slug, name) {
    var li = document.createElement('li'), a = document.createElement('a');
    a.href = new URL('../neighborhoods/' + slug + '/', HOME).href; a.textContent = name; li.appendChild(a); ul.appendChild(li);
  }
  function plainly(s) { return String(s).normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019.]/g, ''); }
  function yours() {
    var list = menu.querySelector('.hood-menu-list'), was = list.querySelector('.yours'), p = read(), ks = Object.keys(p).filter(function (k) { return k.charAt(0) === 'a'; });
    if (was) was.remove(); if (!ks.length) return;
    var s = document.createElement('section'), h = document.createElement('h3'), ul = document.createElement('ul');
    s.className = 'yours'; h.textContent = 'You follow'; s.appendChild(h); s.appendChild(ul); list.insertBefore(s, list.firstChild);
    ks.forEach(function (k) { item(ul, k.slice(2), p[k].n); });
  }
  function fill() {
    filled = true;
    var list = menu.querySelector('.hood-menu-list'), box = document.createElement('input'), none = document.createElement('p');
    box.type = 'search'; box.placeholder = 'Find a neighborhood'; box.autocomplete = 'off'; box.setAttribute('aria-label', 'Find a neighborhood');
    none.className = 'hood-menu-none'; none.hidden = true; none.textContent = 'No neighborhood by that name has events this week.'; list.appendChild(none);
    menu.querySelector('.hood-menu-top').appendChild(box);
    function filter() {
      var q = plainly(box.value.trim()), any = false;
      [].forEach.call(list.querySelectorAll('section'), function (s) {
        var here = false; [].forEach.call(s.querySelectorAll('li'), function (li) { li.hidden = plainly(li.textContent).indexOf(q) < 0; here = here || !li.hidden; });
        s.hidden = !here; any = any || here;
      });
      none.hidden = any;
    }
    box.addEventListener('input', filter);
    box.addEventListener('keydown', function (e) { if (e.key === 'Enter' && box.value.trim()) { var a = list.querySelector('section:not([hidden]) li:not([hidden]) a'); if (a) a.click(); } });
    if (window.matchMedia && matchMedia('(hover:hover)').matches) box.focus({ preventScroll: true });
  }
  if (menu) menu.addEventListener('toggle', function (e) { if (e.newState !== 'open') return; yours(); if (filled === false) fill(); });

  paint(document); bar();
  document.dispatchEvent(new CustomEvent('follow-ready'));   // neighborhood_v2.py's "Follow all" waits for it
  window.addEventListener('storage', function (e) { if (!e.key || e.key === KEY) { paint(document); bar(); document.dispatchEvent(new CustomEvent('follow-change')); } });
})();
"""


def script_tag(prefix):
    """No ?v= on it: it's on every page, and a new version would mean uploading all of them again."""
    return f'<script defer src="{prefix}{SLUG}/follow.js"></script>'


# --- the page -------------------------------------------------------------------------------------------------

PAGE_CSS = """
  /* On top of the neighborhood pages' own styles (neighborhood_v2.py) */
  #hood { --hood-accent-l:#2563eb; --hood-accent-d:#5d9bff; }
  .mv-hero h1 { font-family:var(--hood-display); font-weight:700; font-size:clamp(38px,6vw,60px); letter-spacing:-.025em; line-height:1; }
  .mv-hero .hood-deck { font-size:16px; }
  .mv-hero .hood-hero-grid { grid-template-columns:minmax(0,1fr) minmax(260px,1fr); }
  .mv-hero .hood-svg { height:auto; aspect-ratio:340/216; }
  .mv-hero circle[data-only], .mv-hero path[data-only] { cursor:pointer; pointer-events:auto; }
  .mv-acts { display:flex; flex-wrap:wrap; gap:10px; margin:16px 0 0; }
  .mv-btn, #mv .fol { display:inline-flex; align-items:center; min-height:40px; padding:0 16px; border:1px solid var(--border); border-radius:var(--hood-radius); background:none; color:var(--fg);
    font:inherit; font-size:14px; font-weight:600; cursor:pointer; text-decoration:none; }
  #mv .fol { border-color:var(--hood-accent); }
  .mv-btn:hover { border-color:var(--hood-accent); color:var(--hood-accent); }
  .mv-btn.main { background:var(--fg); border-color:var(--fg); color:var(--bg); }
  .mv-btn.main:hover { background:var(--hood-accent); border-color:var(--hood-accent); color:var(--bg); }

  /* What you follow: a name to look at just that place, a cross to stop following it */
  .mv-chips { display:flex; flex-wrap:wrap; gap:8px; padding:14px 0; }
  .mv-chips:empty { display:none; }
  .mv-place { display:inline-flex; align-items:stretch; max-width:100%; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); }
  .mv-place button { display:inline-flex; align-items:center; gap:8px; min-width:0; min-height:36px; padding:0 11px; border:0; background:none; color:var(--fg); font:inherit; font-size:13.5px; font-weight:600; cursor:pointer; }
  .mv-place i { flex:none; width:9px; height:9px; border-radius:2px; background:var(--c); } .mv-place .venue { border-radius:50%; }
  .mv-place b { min-width:0; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .mv-place small { color:var(--muted); font-family:var(--hood-mono); font-size:11.5px; font-weight:400; white-space:nowrap; }
  .mv-place .x { flex:none; justify-content:center; width:34px; padding:0; border-left:1px solid var(--border); color:var(--muted); font-size:17px; font-weight:400; }
  .mv-place .x:hover { background:color-mix(in srgb, #e5484d 16%, transparent); color:var(--fg); }
  .mv-place:has([aria-pressed="true"]) { border-color:var(--fg); box-shadow:inset 0 -2px 0 var(--c); }
  .mv-place.quiet b { color:var(--muted); font-weight:500; }
  .mv-place.more button { color:var(--muted); }
  .mv-when { border-bottom:1px solid var(--border); }

  .mv-h2 { font-family:var(--hood-display); font-weight:600; font-size:23px; line-height:1.2; margin:0; }
  .mv-h3 { font-size:15px; font-weight:600; margin:22px 0 10px; }
  .mv-muted, .mv-left { color:var(--muted); font-size:14px; } .mv-left { margin:14px 0 0; } .mv-left a { color:var(--hood-accent); }
  .mv-note, .mv-card { border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); padding:16px 18px; margin:18px 0 0; }
  .mv-note p, .mv-card p { margin:0; } .mv-note p + p, .mv-card p + p { margin-top:8px; }
  .mv-card h2 { font-size:19px; margin:0 0 6px; }

  .mv-add { margin:16px 0 26px; padding:20px 22px 24px; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); }
  .mv-head { display:flex; justify-content:space-between; align-items:center; gap:12px; }
  .mv-close { width:44px; height:44px; margin:-10px -14px -10px 0; border:0; background:none; color:var(--muted); font:inherit; font-size:22px; cursor:pointer; }
  .mv-find { width:100%; box-sizing:border-box; min-height:48px; margin:10px 0 0; padding:0 2px; border:0; border-bottom:1.5px solid var(--hood-rule); border-radius:0; background:none; color:var(--fg); font:inherit; font-size:17px; }
  .mv-find:focus { outline:none; border-bottom-color:var(--hood-accent); box-shadow:0 1px 0 var(--hood-accent); }
  .mv-picks { display:flex; flex-wrap:wrap; gap:8px; }
  .mv-picks .chip { min-height:36px; padding:0 12px; font-size:13.5px; }
  .mv-picks .chip[aria-pressed="true"] { background:var(--fg); border-color:var(--fg); color:var(--bg); }
  .mv-picks .chip[aria-pressed="true"] span { color:inherit; }
  .mv-sugs { display:grid; grid-template-columns:repeat(auto-fill,minmax(250px,1fr)); gap:12px; }
  .mv-sug { display:flex; flex-direction:column; gap:5px; padding:14px 15px; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--bg); }
  .mv-sug h3 { margin:0; font-size:16px; line-height:1.28; } .mv-sug h3 a { color:var(--fg); text-decoration:none; } .mv-sug h3 a:hover { text-decoration:underline; }
  .mv-sug p { margin:0; font-size:13.5px; line-height:1.45; color:var(--muted); }
  .mv-sug .why { color:var(--hood-accent); font-weight:600; font-size:13px; }
  .mv-sug .on { display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden; }
  .mv-sug .fol { align-self:flex-start; margin-top:auto; }
  .mv-sug .on + .fol, .mv-sug .why + .fol { margin-top:auto; }
  .mv-again { margin:14px 0 0; }

  .mv-more { margin:0; padding:10px 0; font-size:14px; }
  .mv-more button { color:var(--hood-accent); background:none; border:0; padding:10px 0; font:inherit; font-weight:600; cursor:pointer; }
  .mv-later { display:flex; justify-content:center; margin:26px 0 0; }
  .mv-sec { margin:46px 0 0; padding-top:14px; border-top:2px solid var(--hood-rule); }
  .mv-places { list-style:none; margin:8px 0 0; padding:0; }
  .mv-places li { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 14px; align-items:center; padding:11px 0; border-bottom:1px solid var(--border); }
  #mv-places { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); column-gap:32px; }
  #mv-places li { padding-left:14px; box-shadow:inset 3px 0 0 -0px var(--c, transparent); }
  .mv-places b { font-size:15px; font-weight:600; }
  .mv-places b a { color:var(--fg); text-decoration:none; } .mv-places b a:hover { text-decoration:underline; }
  .mv-places small { display:block; color:var(--muted); font-size:13.5px; margin-top:2px; } .mv-places small a { color:var(--hood-accent); }
  #mv .fol[data-remove][aria-pressed="true"] { padding:0 10px; border-color:transparent; background:none; color:var(--muted); font-weight:500; }
  #mv .fol[data-remove][aria-pressed="true"]:hover { color:var(--fg); text-decoration:underline; text-underline-offset:3px; }
  #mv-keepword { justify-self:start; }
  .mv-btns { display:flex; flex-wrap:wrap; justify-content:flex-end; gap:0 4px; }

  .mv-keep { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px 40px; }
  .mv-keep .mv-h2, .mv-keep .wide { grid-column:1/-1; } .mv-keep p { margin:0; } .mv-keep h3 { margin:0 0 6px; font-size:15px; font-weight:600; }
  .mv-link { display:block; width:100%; box-sizing:border-box; margin:12px 0 0; padding:10px 11px; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); color:var(--fg); font-family:var(--hood-mono); font-size:16px; }
  .mv-keep .mv-acts { margin-top:10px; }
  .mv-end { display:flex; flex-wrap:wrap; gap:0 18px; font-size:14px; }
  .mv-end button, .mv-end a { color:var(--muted); background:none; border:0; padding:10px 0; font:inherit; text-decoration:underline; text-underline-offset:3px; cursor:pointer; }
  .mv-end button:hover, .mv-end a:hover { color:var(--fg); }
  @media (max-width:760px) {
    .mv-hero .hood-hero-grid, #mv-places, .mv-keep { grid-template-columns:minmax(0,1fr); }
    .mv-add { padding:16px 16px 20px; }
    .mv-place button, .mv-picks .chip { min-height:44px; } .mv-place .x { width:42px; } .mv-btn, #mv .fol { min-height:44px; }
    #mv .mv-chips { flex-wrap:nowrap; margin:0 -16px; padding:12px 16px; overflow-x:auto; scrollbar-width:none; } .mv-chips::-webkit-scrollbar { display:none; } .mv-place { flex:0 0 auto; max-width:78vw; }
    #mv-sugs2 { display:flex; overflow-x:auto; scrollbar-width:none; margin:0 -16px; padding:0 16px; } #mv-sugs2 .mv-sug { flex:0 0 74%; box-sizing:border-box; }
  }
"""

PAGE_JS = r"""<script>
(function(){
var root=document.getElementById('mv'), F=window.wbeFollow; if(!root||!F) return;
var base='../', list=document.getElementById('mv-list'), DAYS=10, PER_VENUE=3, PER_AREA=5;
var shared=null;   // the places on somebody else's view-only list, while looking at one
function all(){return shared||F.all();}
var data={}, state={}, when='all', only='', free=false, days=DAYS, opened={}, places=null, notes=[], unfolded=false;
var shapes=null, colors={};
function hoodHref(s){return base+'neighborhoods/'+s+'/';}
__ROW_JS__
__MAP_JS__
__INFO_JS__
function $(id){return document.getElementById(id);}
function el(tag,cls,text){var n=document.createElement(tag); if(cls) n.className=cls; if(text) n.textContent=text; return n;}
function plural(n,w){return n.toLocaleString('en-US')+' '+w+(n===1?'':'s');}
function hrefOf(k){return base+(k.charAt(0)==='a'?'neighborhoods/':'venues/')+k.slice(2)+'/';}
function loadPlaces(){
  if(!places) places=fetch('places.json').then(function(r){if(!r.ok) throw 0; return r.json();}).catch(function(){places=null; return null;});
  return places;
}
// One place's events. state[k]: 'ok', 'quiet' (nothing listed) or 'failed' (couldn't be fetched)
function load(k){
  var area=k.charAt(0)==='a';
  return fetch(hrefOf(k)+(area?'week.json':'next.json')).then(function(r){
    if(r.status===404) return null; if(!r.ok) throw 0; return r.json();
  }).then(function(d){
    if(!d){state[k]='quiet'; data[k]={rows:[],n:0}; return area?null:k;}
    data[k]=area?{rows:d,n:d.length}:{rows:d.rows,n:d.n,name:d.name,ll:d.ll}; state[k]=data[k].rows.length?'ok':'quiet'; if(d.name&&!shared) F.fix(k,d.name,d.ll); return null;
  }).catch(function(){state[k]='failed'; data[k]={rows:[],n:0}; return null;});
}

// A followed venue with nothing at its address: moved to a new name, or just quiet? (the four steps in follow_pages.py)
var COMMON=/^(the|a|an|and|at|of|in|on|bar|pub|club|cafe|lounge|hall|house|room|theater|theatre|music|comedy|park|center|centre|new|city|boston|cambridge|somerville|brookline|square|sq|east|west|north|south|street|st|avenue|ave)$/;
function words(s){return (String(s).normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019]/g,'').match(/[a-z0-9]+/g)||[]).filter(function(w){return !COMMON.test(w);});}
function meters(a,b){a=String(a||'').split(',').map(Number); b=String(b||'').split(',').map(Number); if(!a[0]||!b[0]) return 1e9;
  var r=Math.PI/180, x=(b[1]-a[1])*r*Math.cos((a[0]+b[0])/2*r), y=(b[0]-a[0])*r; return Math.hypot(x,y)*6371000;}
function settle(k,rec,P){   // -> {to, name, ll} when it moved, {near:[...]} when it didn't
  var slug=k.slice(2), i, by={};
  P.v.forEach(function(v){by[v[0]]=v;});
  var to=P.moved[slug]; for(i=0;i<5&&P.moved[to];i++) to=P.moved[to];
  if(to) return by[to]?{to:to,name:by[to][1],ll:by[to][4]}:{near:[]};
  if(P.quiet.indexOf(slug)>=0) return {near:[]};
  var here=P.v.filter(function(v){return meters(v[4],rec.ll)<40;}), mine=words(rec.n);
  var same=here.filter(function(v){return words(v[1]).some(function(w){return mine.indexOf(w)>=0;});});
  if(same.length===1) return {to:same[0][0],name:same[0][1],ll:same[0][4]};
  return {near:here.slice(0,2)};
}
var near={}, busy=0;
function start(){
  var fresh=Object.keys(all()).filter(function(k){return !state[k]||state[k]==='failed';});
  if(!fresh.length){draw(); return Promise.resolve();}
  busy++; fresh.forEach(function(k){state[k]='loading';}); draw();
  return Promise.all(fresh.map(load)).then(function(lost){
    lost=lost.filter(Boolean); if(!lost.length) return;
    return loadPlaces().then(function(P){
      if(!P) return;
      var again=[];
      lost.forEach(function(k){
        var rec=all()[k]; if(!rec) return;
        var s=settle(k,rec,P); near[k]=s.near||[];
        if(s.to&&('v:'+s.to)!==k){
          var old=rec.n, had=!!all()['v:'+s.to]; delete data[k]; delete state[k]; if(!state['v:'+s.to]){state['v:'+s.to]='loading'; again.push(load('v:'+s.to));} if(shared){delete shared[k]; shared['v:'+s.to]={n:s.name,ll:s.ll}; return;} F.rename(k,'v:'+s.to,s.name,s.ll);
          notes.push(had?old+' is now part of '+s.name+', which you already follow.':old+' is now listed as '+s.name+'. You still follow it.');
        }
      });
      return Promise.all(again);
    });
  }).then(function(){busy--; draw();});
}

// Hidden venues. A renamed one is followed to its new address, like the ones on the list.
function hid(r){if(shared) return false; var m=/^venues\/([a-z0-9-]+)\/$/.exec(r.vh||''); return !!m&&Object.prototype.hasOwnProperty.call(F.hidden(),'v:'+m[1]);}
function settleHidden(){
  var H=F.hidden(); if(!Object.keys(H).length) return;
  loadPlaces().then(function(P){
    if(!P) return; var known={}; P.v.forEach(function(v){known['v:'+v[0]]=1;});
    Object.keys(H).forEach(function(k){
      if(known[k]) return; var s=settle(k,H[k],P); if(!s.to||F.has('v:'+s.to)) return;
      var one={}; one['v:'+s.to]={n:s.name,t:H[k].t,ll:s.ll}; F.unhide(k); F.putHidden(one);
    });
  });
}
function inWhen(d,t,we){return d>=t&&(when==='all'||(when==='today'&&d===t)||(when==='weekend'&&we[d])||(when==='week'&&d<addDays(t,7)));}
function addDays(d,n){var x=new Date(d+'T12:00:00Z'); x.setUTCDate(x.getUTCDate()+n); return iso(x);}
function over(r,now){return r.o?r.o<=now:r.x?r.x<now:r.e&&r.w?r.e+10800<now:false;}
// Last night's party that's still on counts as today's
function liveDay(r,t){return r.d<t&&r.o?t:r.d;}
// Rows by day, each once, under the first place that has it. Venues before neighborhoods, so a followed venue keeps its own events.
function collect(){
  var F0=all(), keys=Object.keys(F0).filter(function(k){return !only||k===only;}).sort(function(a,b){return (a.charAt(0)==='a')-(b.charAt(0)==='a');});
  var t=today(), we=weekend(), now=Date.now()/1000, seen={}, by={}, n=0, left=0;
  keys.forEach(function(k){(data[k]?data[k].rows:[]).forEach(function(r){
    if(seen[r.id]||over(r,now)||!inWhen(liveDay(r,t),t,we)||(free&&!r.f)) return;
    seen[r.id]=1; if(hid(r)){left++; return;}
    n++; var day=by[r.d]||(by[r.d]={}); (day[k]||(day[k]=[])).push(r);});});
  return {by:by,n:n,left:left,names:F0};
}
function draw(){
  var P=all(), keys=Object.keys(P), got=collect(), dates=Object.keys(got.by).sort(), html='';
  if(only&&!P[only]){only=''; return draw();}
  tint(keys);
  $('mv-empty').hidden=!!keys.length||!!importing; $('mv-adding').hidden=!$('mv-empty').hidden; $('mv-main').hidden=!keys.length; panel(keys); $('mv-foot').hidden=!!importing||!!shared; $('mv-shared').hidden=!shared;
  $('mv-title').textContent=shared?'A shared list':'My venues'; $('mv-places-title').textContent=shared?'Places on this list':'Places you follow';
  dates.slice(0,days).forEach(function(d){
    var dt=new Date(d+'T12:00:00Z'), rows=[], more=[];
    Object.keys(got.by[d]).forEach(function(k){
      var rs=got.by[d][k], area=k.charAt(0)==='a', cap=area?PER_AREA:PER_VENUE, id=d+k;
      if(!only&&!opened[id]&&rs.length>cap+1){
        var keep=area?rs.slice().sort(function(a,b){return (b.q||0)-(a.q||0);}).slice(0,cap):rs.slice(0,cap);
        more.push([id,rs.length-cap,P[k].n]); rs=keep;
      }
      rs.forEach(function(r){rows.push([r,area&&!only?P[k].n:'',{stripe:keys.length>1&&!only,accent:colorOf(k)}]);});
    });
    rows.sort(function(a,b){return a[0].t<b[0].t?-1:a[0].t>b[0].t?1:0;});
    html+='<section class="day" data-day="'+esc(d)+'"><h2>'+dt.toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})+'<span>'+dt.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'})+'</span></h2><ul class="evs">'
      +rows.map(function(x){return row(x[0],x[1],x[2]);}).join('')+'</ul>'
      +(more.length?'<p class="mv-more">'+more.map(function(m){return '<button type="button" data-open="'+esc(m[0])+'">'+m[1]+' more '+(m[0].charAt(10)==='a'?'in ':'at ')+esc(m[2])+'</button>';}).join(' · ')+'</p>':'')+'</section>';
  });
  list.innerHTML=html;
  $('mv-later').hidden=dates.length<=days;
  $('mv-left').hidden=!got.left; $('mv-left').textContent=plural(got.left,'event')+' at places you hid '+(got.left===1?'is':'are')+' left out.';
  hiddenList();
  var span={all:'coming up',today:'today',weekend:'this weekend',week:'in the next 7 days'}[when];
  var vs=keys.filter(function(k){return k.charAt(0)==='v';}).length, as=keys.length-vs;
  $('mv-sub').textContent=!keys.length?(importing?'':'Follow the neighborhoods and venues you care about, and this page becomes their calendar. There\u2019s no account to make.'):busy&&!got.n?'Loading what\u2019s coming up\u2026':!got.n?'':plural(got.n,free?'free event':'event')+' '+span+(only?' '+(only.charAt(0)==='a'?'in ':'at ')+P[only].n:' at '+[vs?plural(vs,'venue'):'',as?plural(as,'neighborhood'):''].filter(Boolean).join(' and ')+(shared?' on this list':' you follow'))+'.';
  $('mv-none').hidden=!!got.n||!keys.length||!!busy; list.setAttribute('aria-busy',busy?'true':'false');
  $('mv-none').textContent=free?'Nothing free is listed '+(when==='all'?'':span+' ')+'at '+(only?P[only].n:shared?'the places on this list':'the places you follow')+'.':when==='all'?'Nothing is listed at '+(only?P[only].n:shared?'the places on this list':'the places you follow')+' right now. New dates show up here as soon as they\u2019re announced.':'Nothing '+span+' at '+(only?P[only].n:shared?'the places on this list':'the places you follow')+'. Try a longer stretch.';
  chips(P,keys);
  document.querySelectorAll('[data-when]').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-when')===when);});
  $('mv-free').setAttribute('aria-pressed',free);
  drawMap(P,keys); suggest();
  manage(P,keys);
  var box=$('mv-note'); box.hidden=!notes.length; box.textContent=''; notes.forEach(function(t){box.appendChild(el('p','',t));});
  saving();
}
function isLight(){return document.documentElement.getAttribute('data-theme')==='light';}
// Each followed neighborhood has the color of its own page, unless one before it is too close to that. Venues are in the text color.
function tint(keys){
  var i=isLight()?0:1, used=[]; colors={};
  function gap(c){return used.reduce(function(m,u){return Math.min(m,apart(c,u));},999);}
  keys.forEach(function(k){
    var h=k.charAt(0)==='a'&&shapes&&shapes.hoods[k.slice(2)]; if(!h) return;
    var c=h.a[i]; if(gap(c)<70) SPARE.forEach(function(p){if(gap(p[i])>gap(c)) c=p[i];});
    used.push(c); colors[k]=c;
  });
}
function colorOf(k){return colors[k]||(k.charAt(0)==='a'?'var(--hood-accent)':'var(--fg)');}
function upcoming(k){var now=Date.now()/1000, t=today(); return (data[k]?data[k].rows:[]).filter(function(r){return !over(r,now)&&liveDay(r,t)>=t&&!hid(r);});}
function chips(P,keys){
  var box=$('mv-chips'), had=box.contains(document.activeElement)?document.activeElement:null, at=had?[].indexOf.call(box.querySelectorAll('button'),had):-1, CAP=14;
  function one(k){
    var n=state[k]==='ok'?data[k].n-data[k].rows.filter(hid).length:0;
    return '<span class="mv-place'+(state[k]==='quiet'?' quiet':'')+'" style="--c:'+colorOf(k)+'"><button type="button" data-only="'+esc(k)+'" aria-pressed="'+(k===only)+'"><i'+(k.charAt(0)==='v'?' class="venue"':'')+'></i><b>'+esc(P[k].n)+'</b>'
      +(n?'<small>'+n.toLocaleString('en-US')+'</small>':state[k]==='quiet'?'<small>none listed</small>':'')+'</button>'
      +(shared?'':'<button type="button" class="x" data-drop="'+esc(k)+'" aria-label="Stop following '+esc(P[k].n)+'" title="Stop following">\u00d7</button>')+'</span>';
  }
  var some=unfolded||keys.length<=CAP+2?keys:keys.slice(0,CAP); if(only&&some.indexOf(only)<0) some=some.concat(only);
  box.innerHTML=!keys.length?'':(keys.length>1?'<span class="mv-place" style="--c:var(--fg)"><button type="button" data-only="" aria-pressed="'+(!only)+'">Everything</button></span>':'')+some.map(one).join('')
    +(some.length<keys.length?'<span class="mv-place more"><button type="button" id="mv-unfold">'+(keys.length-some.length)+' more</button></span>':'');
  if(had){var bs=box.querySelectorAll('button'); (bs[Math.min(at,bs.length-1)]||$('mv-open')).focus({preventScroll:true});}
}

// The map: what you follow, on what's around it. An area you don't follow yet can be picked there.
var mapKey='';
function drawMap(P,keys){
  if(!shapes) return;
  var H=shapes.hoods, act=keys.filter(function(k){return k.charAt(0)==='a'&&H[k.slice(2)];}).map(function(k){return k.slice(2);}), dots=[];
  keys.forEach(function(k){var ll=k.charAt(0)==='v'&&String((data[k]&&data[k].ll)||P[k].ll||'').split(',').map(Number); if(ll&&ll[0]&&ll[1]) dots.push([ll[1],ll[0],k]);});
  var key=[isLight(),only,act.join('+'),dots.join(';'),!!shared].join('|'); if(key===mapKey) return; mapKey=key;
  var W=340, T=216, b=[999,999,-999,-999], city=!act.length&&!dots.length;
  function fit(p){b[0]=Math.min(b[0],p[0]); b[1]=Math.min(b[1],p[1]); b[2]=Math.max(b[2],p[0]); b[3]=Math.max(b[3],p[1]);}
  if(city) Object.keys(H).forEach(function(s){H[s].p.forEach(function(r){r.forEach(fit);});});
  act.forEach(function(s){H[s].p.forEach(function(r){r.forEach(fit);});}); dots.forEach(fit);
  var cos=Math.cos((b[1]+b[3])/2*Math.PI/180), w=Math.max((b[2]-b[0])*cos,.012), h=Math.max(b[3]-b[1],.008), z=city?.96:.74, sc=Math.min(W*z/w,T*z/h), mx=(b[0]+b[2])/2, my=(b[1]+b[3])/2;
  function proj(p){return [(W/2+(p[0]-mx)*cos*sc).toFixed(1),(T/2-(p[1]-my)*sc).toFixed(1)];}
  function unproj(x,y){return [mx+(x-W/2)/(cos*sc),my-(y-T/2)/sc];}
  if(city) sc*=1.25;   // closer in, where most of the events are
  function path(r){return 'M'+r.map(function(p){return proj(p).join(',');}).join('L')+'Z';}
  var names=[];
  act.forEach(function(s){   // its name where it fits: whole, or a nickname, or not at all when another name is there
    var q=areaBox(s), c=proj([(q[0]+q[2])/2,(q[1]+q[3])/2]), wide=(q[2]-q[0])*cos*sc;
    [H[s].s,H[s].k].some(function(t,i){var half=String(t||'').length*2.7+3; if(!t||(!i&&H[s].k&&half*2>wide*1.5)||names.some(function(n){return Math.abs(n[0]-c[0])<n[2]+half&&Math.abs(n[1]-c[1])<12;})) return false; names.push([+c[0],+c[1],half,t]); return true;});
  });
  var near=around(act,proj,unproj,W,T,names.map(function(n){return n.slice(0,3);}).concat(dots.map(function(d){var p=proj(d); return [+p[0],+p[1],5];}))), dim=function(k){return only&&only!==k;};
  $('mv-map').innerHTML='<svg class="hood-svg" viewBox="0 0 '+W+' '+T+'" role="img" aria-label="Map of '+(city?'the Boston area':'the places on this page')+'">'+near[0]
    +act.map(function(s){var k='a:'+s, c=colorOf(k); return H[s].p.map(function(r){return '<path data-only="'+esc(k)+'" d="'+path(r)+'" fill="color-mix(in srgb, '+c+' '+(dim(k)?8:26)+'%, var(--card))" stroke="'+c+'" stroke-width="1.8" stroke-linejoin="round"><title>'+esc(H[s].n)+'</title></path>';}).join('');}).join('')
    +(city?[].map.call(root.querySelectorAll('[data-hood]'),function(b){   // nothing followed yet: the areas offered below, in their own colors
      var s=b.getAttribute('data-hood'), h=H[s], c=h&&h.a[isLight()?0:1]; if(!h) return ''; 
      return '<g data-map-add="'+esc(s)+'" data-name="'+esc(h.n)+'"><title>'+esc(h.n)+'</title><path d="'+h.p.map(path).join('')+'" fill="color-mix(in srgb, '+c+' 34%, var(--card))" stroke="'+c+'" stroke-width="1.1" stroke-linejoin="round"/></g>';}).join(''):'')
    +near[1]+dots.map(function(d){var p=proj(d); return '<circle data-only="'+esc(d[2])+'" cx="'+p[0]+'" cy="'+p[1]+'" r="'+(only===d[2]?6:4.2)+'" fill="var(--fg)" fill-opacity="'+(dim(d[2])?.35:1)+'" stroke="var(--card)" stroke-width="1.4"><title>'+esc(P[d[2]].n)+'</title></circle>';}).join('')
    +names.map(function(n){return '<text x="'+n[0]+'" y="'+(n[1]+3)+'" text-anchor="middle" font-family="JetBrains Mono,monospace" font-size="8.5" font-weight="600" fill="var(--fg)" style="pointer-events:none;paint-order:stroke;stroke:var(--card);stroke-width:2.5px">'+esc(n[3].toUpperCase())+'</text>';}).join('')
    +'</svg><div class="hood-map-cap"><span>'+(shared?'On this list':city?'Pick your neighborhood':'Pick an area to follow it')+'</span><span>'+(city?'Boston area':[act.length?plural(act.length,'area'):'',dots.length?plural(dots.length,'venue'):''].filter(Boolean).join(' \u00b7 '))+'</span></div>';
}
fetch(base+'neighborhoods/shapes.json').then(function(r){if(!r.ok) throw 0; return r.json();}).then(function(d){shapes=d; draw();}).catch(function(){$('mv-map').hidden=true; root.querySelector('.hood-hero-grid').classList.add('no-map');});
new MutationObserver(function(){draw();}).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});

function manage(P,keys){
  var ul=$('mv-places'); ul.textContent='';
  keys.forEach(function(k){
    var li=el('li'), b=el('b'), a=el('a','',P[k].n), left=el('div'), s=el('small'), rows=upcoming(k); li.style.setProperty('--c',colorOf(k));
    if(state[k]==='quiet'&&k.charAt(0)==='v') b.textContent=P[k].n; else {a.href=hrefOf(k); b.appendChild(a);}
    if(state[k]==='loading') s.textContent='Loading\u2026';
    else if(state[k]==='failed') s.textContent='Couldn\u2019t load this one. Reload the page to try again.';
    else if(!rows.length) s.textContent='Nothing listed right now. It stays on your list, and new dates show up here.';
    else {var r=rows[0]; s.textContent='Next: '+r.n+', '+[dayWord(r.d,r.e),r.w?r.w.replace(':00','')+' '+r.m:''].filter(Boolean).join(' ')+' · '+(data[k].n-data[k].rows.filter(hid).length).toLocaleString('en-US')+(k.charAt(0)==='a'?' this week':' coming up');}
    (near[k]||[]).forEach(function(v){ s.appendChild(document.createTextNode(' Now at this address: ')); var n=el('a','',v[1]); n.href=base+'venues/'+v[0]+'/'; s.appendChild(n); });
    left.appendChild(b); left.appendChild(s); li.appendChild(left); li.appendChild(fol(k,P[k].n,P[k].ll,!shared)); ul.appendChild(li);
  });
}
function hiddenList(){
  var H=F.hidden(), keys=Object.keys(H), ul=$('mv-hidden'); $('mv-hidden-box').hidden=!keys.length||!!shared; ul.textContent='';
  keys.forEach(function(k){var li=el('li'), b=el('b'), a=el('a','',H[k].n); a.href=hrefOf(k); b.appendChild(a); li.appendChild(b); li.appendChild(F.hideButton(k,H[k].n)); ul.appendChild(li);});
}
function fol(k,name,ll,remove){var b=el('button','fol'); b.type='button'; b.setAttribute('data-fol',k); b.setAttribute('data-name',name); if(ll) b.setAttribute('data-ll',ll);
  if(remove) b.setAttribute('data-remove','');
  var on=F.has(k); b.setAttribute('aria-pressed',on); b.setAttribute('aria-label',(remove&&on?'Remove ':'Follow ')+name); b.textContent=on?(remove?'Remove':'\u2665 Following'):'\u2661 Follow'; return b;}

document.addEventListener('click',function(ev){
  var b=ev.target.closest&&ev.target.closest('button, [data-only], [data-map-add]'); if(!b||!root.contains(b)) return;
  if(b.hasAttribute('data-when')){when=b.getAttribute('data-when'); days=DAYS; draw();}
  else if(b.hasAttribute('data-only')){var o=b.getAttribute('data-only'); only=o===only?'':o; days=DAYS; draw();}
  else if(b.hasAttribute('data-map-add')){if(shared||ev.metaKey||ev.ctrlKey||ev.shiftKey) return; ev.preventDefault(); flip('a:'+b.getAttribute('data-map-add'),b.getAttribute('data-name'));}
  else if(b.hasAttribute('data-drop')){var k=b.getAttribute('data-drop'); if(F.has(k)) flip(k,F.all()[k].n);}
  else if(b.hasAttribute('data-hood')) flip('a:'+b.getAttribute('data-hood'),b.getAttribute('data-name'));
  else if(b.hasAttribute('data-into')) into('i',b.getAttribute('data-into'));
  else if(b.hasAttribute('data-word')){into('w',b.getAttribute('data-word')); if(b.id==='mv-keepword'){find.value=''; search();}}
  else if(b.id==='mv-open'||b.hasAttribute('data-open-add')){adding=b.id!=='mv-open'||!adding; draw(); if(adding){$('mv-add').scrollIntoView({block:'nearest'}); if(matchMedia('(hover:hover)').matches) find.focus({preventScroll:true});}}
  else if(b.id==='mv-shut'){adding=false; draw(); $('mv-open').focus();}
  else if(b.id==='mv-free'){free=!free; days=DAYS; draw();}
  else if(b.id==='mv-golink') $('mv-foot').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});   // not a # link: the list's key is there
  else if(b.id==='mv-unfold'){unfolded=true; draw();}
  else if(b.id==='mv-again'){skip+=SHOWN; suggest();}
  else if(b.hasAttribute('data-open')){opened[b.getAttribute('data-open')]=1; draw();}
  else if(b.id==='mv-later-btn'){days+=DAYS; draw();}
});
document.addEventListener('follow-change',function(){start(); search();});

// Follow or stop following, with a message that can undo it
function flip(k,name){
  if(F.has(k)){var rec=F.remove(k); F.toast('Stopped following '+name+'.','Undo',function(){var back={}; back[k]=rec; F.put(back);});}
  else {F.add(k,name,''); F.toast('Following '+name+'.');}
}

// --- Adding places: the panel, the visitor's interests and what they lead to ---
var adding=false, skip=0, SHOWN=6, whats=null, LABELS={}, PICKED='boston_interests', picked=(function(){
  var d=null; try{d=JSON.parse(localStorage.getItem(PICKED));}catch(e){}
  function part(k){return d&&Array.isArray(d[k])?d[k].filter(function(x){return typeof x==='string'&&x;}).slice(0,20):[];} return {i:part('i'),w:part('w')};})();
root.querySelectorAll('[data-into]').forEach(function(b){LABELS[b.getAttribute('data-into')]=b.textContent;});
picked.i=picked.i.filter(function(i){return LABELS[i];});
function into(part,x){
  var at=picked[part].indexOf(x); if(at<0) picked[part].push(x); else picked[part].splice(at,1);
  try{localStorage.setItem(PICKED,JSON.stringify(picked));}catch(e){} skip=0; draw();
}
function loadWhats(){
  if(!whats) whats=fetch('whats-on.json').then(function(r){if(!r.ok) throw 0; return r.json();}).catch(function(){whats=null; return {};});
  return whats;
}
function panel(keys){
  var open=!shared&&!importing&&(adding||!keys.length);
  $('mv-add').hidden=!open; $('mv-shut').hidden=!keys.length; $('mv-open').hidden=!!shared||!keys.length; $('mv-open').setAttribute('aria-expanded',open);
  $('mv-also').hidden=open||!keys.length||!!shared;
  root.querySelectorAll('[data-hood]').forEach(function(b){var on=F.has('a:'+b.getAttribute('data-hood')); b.setAttribute('aria-pressed',on); b.textContent=(on?'\u2665 ':'+ ')+b.getAttribute('data-name');});
  root.querySelectorAll('[data-into]').forEach(function(b){b.setAttribute('aria-pressed',picked.i.indexOf(b.getAttribute('data-into'))>=0);});
  var box=$('mv-words'); box.textContent='';
  picked.w.forEach(function(w){var b=el('button','chip','\u201c'+w+'\u201d '); b.type='button'; b.setAttribute('data-word',w); b.setAttribute('aria-pressed','true'); b.setAttribute('aria-label','Remove the keyword '+w); b.appendChild(el('span','','\u00d7')); box.appendChild(b);});
}
function starts(text,q){var t=' '+plain(text).join(' '); return q.every(function(w){return t.indexOf(' '+w)>=0;});}
function titled(titles,q){return (titles||[]).filter(function(t){return starts(t,q);});}
// Venues worth following, best first: [venue, why]
function rank(P,W){
  var mine=P.v.filter(function(v){return F.has('v:'+v[0]);}), like={}, H=F.hidden(), chose=picked.i.length+picked.w.length;
  mine.forEach(function(v){(v[5]||'').split(' ').filter(Boolean).forEach(function(t){like[t]=(like[t]||0)+1/mine.length;});});   // how much of what they follow does it
  var areas=Object.keys(F.all()).filter(function(k){return k.charAt(0)==='a'&&shapes&&shapes.hoods[k.slice(2)];}).map(function(k){return k.slice(2);});
  var out=P.v.filter(function(v){return v[3]>1&&!F.has('v:'+v[0])&&!H['v:'+v[0]];}).map(function(v){
    var tags=(v[5]||'').split(' ').filter(Boolean), why=[], hit=false, s=Math.log(1+v[3])/Math.LN10, p=String(v[4]||'').split(',').map(Number), where='';
    picked.w.forEach(function(w){var q=plain(w), t=titled(W[v[0]],q); if(t.length||starts(v[1]+' '+v[2],q)){s+=4; hit=true; why.push('\u201c'+w+'\u201d');}});
    picked.i.forEach(function(i){var at=tags.indexOf(i); if(at>=0){s+=3.4-Math.min(at,3)*.6; hit=true; why.push(LABELS[i]);}});
    if(chose&&!hit) return null;
    if(!chose){var best=tags.slice(0,2).filter(function(t){return like[t];}).sort(function(a,b){return like[b]-like[a];})[0]; if(best){s+=2.5*like[best]; why.push(LABELS[best]);}}
    if(p[0]&&p[1]){
      areas.some(function(a){if(!inArea(a,[p[1],p[0]])) return false; where='in '+shapes.hoods[a].s; return true;});
      if(where) s+=3; else {var by=mine.filter(function(m){return meters(m[4],v[4])<700;})[0]; if(by){s+=1.5; where='near '+by[1];}}
    }
    if(where) why.push(where);
    return [v,why.join(', '),s,tags[0]||''];
  }).filter(Boolean).sort(function(a,b){return b[2]-a[2];});
  // Without a pick, not six comedy clubs in a row: each more of one kind counts for a little less
  var got=[], kinds={}, pool=out.slice(0,60);
  while(pool.length){var top=0, val=-1e9; pool.forEach(function(x,i){var y=x[2]-(chose?0:(kinds[x[3]]||0)*.9); if(y>val){val=y; top=i;}}); var x=pool.splice(top,1)[0]; kinds[x[3]]=(kinds[x[3]]||0)+1; got.push(x);}
  return got;
}
function card(x,W){
  var v=x[0], a=el('article','mv-sug'), h=el('h3'), n=el('a','',v[1]), words=picked.w.map(plain), t=W[v[0]]||[];
  var on=t.filter(function(y){return words.some(function(q){return starts(y,q);});}); on=on.concat(t.filter(function(y){return on.indexOf(y)<0;})).slice(0,2);
  n.href=hrefOf('v:'+v[0]); h.appendChild(n); a.appendChild(h); a.appendChild(el('p','',v[2]));
  a.appendChild(el('p','why',x[1]?x[1].charAt(0).toUpperCase()+x[1].slice(1):plural(v[3],'event')+' coming up'));
  if(on.length) a.appendChild(el('p','on',on.join(' \u00b7 ')));
  a.appendChild(fol('v:'+v[0],v[1],v[4])); return a;
}
var turn=0;
function suggest(){
  if(shared||importing) return; var mineTurn=++turn;
  Promise.all([loadPlaces(),loadWhats()]).then(function(got){
    if(mineTurn!==turn) return; var P=got[0], W=got[1], box=$('mv-sugs'), few=$('mv-sugs2'); box.textContent=few.textContent='';
    if(!P){$('mv-again').hidden=true; box.appendChild(el('p','mv-muted','Suggestions couldn\u2019t load. Try again in a moment.')); $('mv-also').hidden=true; return;}
    var all=rank(P,W); if(skip>=all.length) skip=0;
    all.slice(skip,skip+SHOWN).forEach(function(x){box.appendChild(card(x,W));}); all.slice(0,3).forEach(function(x){few.appendChild(card(x,W));});
    $('mv-again').hidden=all.length<=SHOWN; if(!all.length){$('mv-also').hidden=true; box.appendChild(el('p','mv-muted','No other places match right now. Try another interest or keyword.'));}
  });
}

// Search every venue and neighborhood by name, then by what's on
var find=$('mv-find'), hits=$('mv-hits');
function plain(s){return String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g)||[];}
function search(){
  var q=plain(find.value), said=find.value.trim(); if(!q.length){hits.textContent=''; return;}
  Promise.all([loadPlaces(),loadWhats()]).then(function(got){
    if(find.value.trim()!==said) return;
    var P=got[0], W=got[1]; hits.textContent='';
    if(!P){hits.appendChild(el('li','mv-muted','The list of places couldn’t load. Try again in a moment.')); return;}
    var all=P.a.map(function(a){return ['a:'+a[0],a[1],'Neighborhood in '+a[2],a[3],''];}).concat(P.v.map(function(v){return ['v:'+v[0],v[1],v[2],v[3],v[4]];}));
    var ok=all.filter(function(x){return starts(x[1],q);}).sort(function(a,b){return b[3]-a[3];}).slice(0,6), named={}; ok.forEach(function(x){named[x[0]]=1;});
    var does=all.map(function(x){var t=named[x[0]]||x[0].charAt(0)==='a'?[]:titled(W[x[0].slice(2)],q), kind=!named[x[0]]&&x[0].charAt(0)==='v'&&starts(x[2],q); return t.length||kind?x.concat([t,t.length+(kind?2:0)]):null;})
      .filter(Boolean).sort(function(a,b){return b[6]-a[6]||b[3]-a[3];});
    if(!ok.length&&!does.length) hits.appendChild(el('li','mv-muted','No venue, neighborhood or listing matches that right now.'));
    ok.concat(does.slice(0,ok.length>3?3:6)).forEach(function(x){var li=el('li'), d=el('div'), b=el('b'), a=el('a','',x[1]); a.href=hrefOf(x[0]); b.appendChild(a); d.appendChild(b);
      d.appendChild(el('small','',[x[2],plural(x[3],'event')].filter(Boolean).join(' · ')+(x[5]&&x[5].length?'. Has “'+x[5][0]+'”':''))); li.appendChild(d);
      var bs=el('div','mv-btns'); if(x[0].charAt(0)==='v'&&!F.has(x[0])) bs.appendChild(F.hideButton(x[0],x[1],x[4])); bs.appendChild(fol(x[0],x[1],x[4])); li.appendChild(bs); hits.appendChild(li);});
    if(does.length&&picked.w.indexOf(said.toLowerCase())<0){var li=el('li'), k=el('button','mv-btn','Keep “'+said+'” as an interest'); k.type='button'; k.id='mv-keepword'; k.setAttribute('data-word',said.toLowerCase().slice(0,40)); li.appendChild(k); hits.appendChild(li);}
  });
}
find.addEventListener('focus',function(){loadPlaces(); loadWhats();}); find.addEventListener('input',search);

// Its links. saving() says where the list is kept: online under its links, or only here
function oldLink(){function keys(o){return Object.keys(o).map(function(k){return k.replace(':','.');}).join(',');}
  var h=keys(F.hidden()); return new URL('#add='+keys(F.all())+(h?'&hide='+h:''),location.href).href;}
var L=F.list;
function saving(){
  var how=L.saving(), on=how==='on', any=Object.keys(F.all()).length+Object.keys(F.hidden()).length+L.stars();
  $('mv-saved').textContent=on?'Your list is saved online under this private link. Bookmark it or send it to yourself: it opens your list on any phone or computer, and gets it back if this browser forgets it. Anyone who has it can change your list.'
    :how==='off'?'Your list is kept in this browser and nowhere else. If its data is cleared, the list is gone.'
    :how==='cant'?'This browser isn\u2019t letting the site save anything, so your list goes when you close the window. This link holds the places on it.'
    :how==='wait'?(any?'Saving your list\u2026':'Follow a place or star an event and your list gets a private link here, so you can\u2019t lose it.')
    :'Your list couldn\u2019t be saved online just now, so it\u2019s only in this browser. We\u2019ll try again. This link holds the places on it.';
  $('mv-behind').hidden=!(on&&L.behind()); $('mv-behind').textContent=L.behind()===413?'Your list is too long to save the latest changes online. They\u2019re still in this browser.':'Your latest changes are only in this browser so far. We\u2019ll save them when the connection is back.';
  $('mv-link').value=on?L.link():any?oldLink():''; $('mv-linkbox').hidden=!any||how==='wait';
  $('mv-sharebox').hidden=!on||!Object.keys(F.all()).length; $('mv-golink').hidden=!any||!!shared; $('mv-share').value=on?L.share():'';
  $('mv-online').hidden=how!=='off'; $('mv-here').hidden=!on; $('mv-delete').hidden=!any&&!on;
  var n=L.stars(); $('mv-stars').hidden=!n||!!shared; $('mv-stars-n').textContent='\u2605 '+plural(n,'starred event')+' on your list too.';
  if(on&&!shared&&!importing&&!location.hash) history.replaceState(null,'',location.pathname+location.search+'#my-'+L.key());
}
document.addEventListener('list-saved',saving); document.addEventListener('stars-change',saving);
root.addEventListener('click',function(ev){
  var b=ev.target.closest('[data-copy], [data-send]'); if(!b) return;
  var box=$(b.getAttribute('data-copy')||b.getAttribute('data-send'));
  if(b.hasAttribute('data-send')){navigator.share({title:box.id==='mv-share'?'Places I follow':'My venues',url:box.value}).catch(function(){}); return;}
  var done=function(){b.textContent='Copied'; setTimeout(function(){b.textContent='Copy link';},1600);};
  box.select(); if(navigator.clipboard) navigator.clipboard.writeText(box.value).then(done,function(){document.execCommand('copy'); done();}); else {document.execCommand('copy'); done();}
});
if(navigator.share) root.querySelectorAll('[data-send]').forEach(function(b){b.hidden=false;});
function bare(){if(/^#my-/.test(location.hash)) history.replaceState(null,'',location.pathname+location.search);}
$('mv-online').addEventListener('click',function(){L.start().then(draw);});
$('mv-here').addEventListener('click',function(){
  if(!confirm('Take your list off our server? This browser keeps it, but its links stop working. Other devices that use it keep their own copy.')) return;
  L.remove(true).then(function(ok){if(ok) bare(); draw(); F.toast(ok?'Your list is now only in this browser.':'That didn\u2019t work. Try again in a minute.');});});
$('mv-delete').addEventListener('click',function(){
  if(!confirm('Delete your list? The places you follow or hid and the events you starred are removed here and on every device that uses this list. This can\u2019t be undone.')) return;
  L.remove(false).then(function(ok){if(ok) bare(); draw(); F.toast(ok?'Your list is deleted.':'That didn\u2019t work. Try again in a minute.');});});

// #add=v.lilypad,a.davis-square: anyone can write one of these, so only plain page names are read, the names shown come from
// our own list, and nothing is added until the button is pressed.
var importing=null;
// #my-<key> is a private link and #see-<id> a view-only one. A private link is used only once the button is pressed.
function names(P){var name={}, ll={}; if(P){P.v.forEach(function(v){name['v:'+v[0]]=v[1]; ll['v:'+v[0]]=v[4];}); P.a.forEach(function(a){name['a:'+a[0]]=a[1];});}
  return {of:function(k){return name[k]||k.slice(2).replace(/-/g,' ').replace(/\b[a-z]/g,function(c){return c.toUpperCase();});}, ll:ll};}
function failed(status){return status===404||status===410?'That list no longer exists. It may have been deleted.':'That list couldn\u2019t be loaded. Try again in a minute.';}
function openMine(key){
  if(key===L.key()) return; importing=[key]; var turn=importing; draw();
  Promise.all([L.open(key),loadPlaces()]).then(function(got){
    if(importing!==turn) return; var r=got[0], N=names(got[1]);
    if(r.status!==200){finish(); draw(); start(); F.toast(failed(r.status)); return;}
    var l=r.body.list, ks=Object.keys(l.p), s=Object.keys(l.s).length, h=Object.keys(l.h).length, here=Object.keys(F.all()).length+Object.keys(F.hidden()).length+L.stars();
    $('mv-import-title').textContent='Use this saved list on this device?';
    $('mv-import-list').textContent=[ks.length?ks.slice(0,12).map(N.of).join(', ')+(ks.length>12?' and '+(ks.length-12)+' more':'')+'.':'',
      s?'Also '+plural(s,'starred event')+'.':'',h?plural(h,'hidden place')+'.':'',!ks.length&&!s&&!h?'It\u2019s empty right now.':'',
      here?'What you\u2019ve saved in this browser will be added to it.':'','Changes you make here show up everywhere the list is used.'].filter(Boolean).join(' ');
    $('mv-import-yes').textContent='Use it here'; $('mv-import').hidden=false;
    $('mv-import-yes').onclick=function(){finish(); L.use(key,r.body).then(function(){draw(); F.toast('This list is now on this device.');});};
    $('mv-import-no').onclick=function(){finish(); draw(); start();};
  });
}
function openShared(id){
  shared={}; busy++; draw();
  Promise.all([L.view(id),loadPlaces()]).then(function(got){
    busy--; var r=got[0], N=names(got[1]);
    if(r.status!==200||!Array.isArray(r.body.places)){shared=null; finish(); draw(); start(); F.toast(failed(r.status)); return;}
    r.body.places.forEach(function(k){if(/^[va]:[a-z0-9-]{1,90}$/.test(k)) shared[k]={n:N.of(k),ll:N.ll[k]};});
    var n=Object.keys(shared).length; $('mv-shared-text').textContent=n?'Someone shared the '+plural(n,'place')+' they follow. It stays up to date as they change it, and only they can change it.':'There\u2019s nothing on this list right now.';
    $('mv-shared-copy').hidden=!n; start();
  });
}
$('mv-shared-copy').addEventListener('click',function(){
  var now=Math.floor(Date.now()/1000), recs={}, n=0; Object.keys(shared).forEach(function(k){if(!F.has(k)){recs[k]={n:shared[k].n,t:now}; if(shared[k].ll) recs[k].ll=shared[k].ll; n++;}});
  if(n) F.put(recs); F.toast(n?'Following '+n+(n===1?' more place':' more places')+'.':'You already follow all of these.','My venues',F.home);});
$('mv-shared-mine').addEventListener('click',function(){shared=null; only=''; finish(); draw(); start();});
function readLink(){
  var own=/^#(my|see)-([0-9A-Za-z]{12,16})$/.exec(location.hash);
  if(own){shared=null; importing=null; $('mv-import').hidden=true; if(own[1]==='my') openMine(own[2]); else openShared(own[2]); return;}
  if(shared&&!location.hash) return;
  var m=/^#add=([^&]*)(?:&hide=([^&]*))?$/.exec(location.hash); importing=null; $('mv-import').hidden=true; if(!m) return;
  function parse(t,ok){var raw=''; try{raw=decodeURIComponent(t||'');}catch(e){} var ks=raw.split(',').filter(function(x){return ok.test(x);}).slice(0,200).map(function(x){return x.replace('.',':');}); return ks.filter(function(k,i){return ks.indexOf(k)===i;});}
  var keys=parse(m[1],/^[va]\.[a-z0-9-]{1,90}$/), hide=parse(m[2],/^v\.[a-z0-9-]{1,90}$/).filter(function(k){return keys.indexOf(k)<0;}); if(!keys.length&&!hide.length) return;
  importing=keys;
  loadPlaces().then(function(P){
    if(importing!==keys) return;
    var N=names(P), ll=N.ll, nameOf=N.of;
    var fresh=keys.filter(function(k){return !F.has(k);}), have=keys.length-fresh.length, H=F.hidden();
    var drop=hide.filter(function(k){return !H[k]&&!F.has(k);});   // a place followed here stays followed
    if(!fresh.length&&!drop.length){finish(); draw(); F.toast(keys.length?'You already follow '+(keys.length===1?'that place':'all '+keys.length+' of those places')+' here.':'Those places are already on your list.'); return;}
    $('mv-import-title').textContent=fresh.length?'Follow '+(fresh.length===1?'this place':'these '+fresh.length+' places')+' on this device?':'Hide '+(drop.length===1?'this place':'these '+drop.length+' places')+' on this device?';
    $('mv-import-list').textContent=[fresh.length?fresh.map(nameOf).join(', ')+'.':'',have?'You already follow '+have+' more on this link.':'',drop.length?(fresh.length?'It also hides ':'')+drop.map(nameOf).join(', ')+'.':''].filter(Boolean).join(' ');
    $('mv-import-yes').textContent=fresh.length?(fresh.length===1?'Follow it':'Follow them'):(drop.length===1?'Hide it':'Hide them'); $('mv-import').hidden=false; draw();
    $('mv-import-yes').onclick=function(){
      finish(); var now=Math.floor(Date.now()/1000);
      function recs(ks){var o={}; ks.forEach(function(k){o[k]={n:nameOf(k),t:now}; if(ll[k]) o[k].ll=ll[k];}); return o;}
      if(drop.length) F.putHidden(recs(drop)); if(fresh.length) F.put(recs(fresh));
      F.toast([fresh.length?'Following '+plural(fresh.length,'place'):'',drop.length?(fresh.length?'hiding ':'Hiding ')+drop.length:''].filter(Boolean).join(', ')+'.');
    };
    $('mv-import-no').onclick=function(){finish(); draw();};
  });
}
function finish(){importing=null; $('mv-import').hidden=true; history.replaceState(null,'',location.pathname+location.search);}
window.addEventListener('hashchange',readLink);

if(window.eventPanel) eventPanel({card:'#mv-list .ev', root:function(){return new URL(base,location.href);},
  link:function(li){return li.querySelector('h3 a');}, opens:function(li,x){return !!x.closest('h3 a, .ev-img');}, ready:function(){return true;},
  key:function(li){return li.getAttribute('data-id');}, sameDay:function(d){return list.querySelectorAll('.day[data-day="'+d+'"] .ev');},
  at:function(li){var i=info(li); return {epoch:i.epoch,lat:i.lat,lng:i.lng};}, info:info, dayWord:dayWord,
  saved:function(li){return star(li).getAttribute('aria-pressed')==='true';}, save:function(li){star(li).click();}});
readLink(); start(); settleHidden();
})();
</script>"""


def render_page(hoods, site_url=None):
    import event_panel
    import neighborhood_pages as NP
    import neighborhood_v2
    import seo

    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"My Venues · {seo.SITE_NAME}", path=f"{SLUG}/", site_url=site_url, noindex=True,
        description="Everything coming up at the venues and neighborhoods you follow. No account needed.")
    hoods_row = "".join(f'<button type="button" class="chip" data-hood="{s}" data-name="{escape(NP.area_info(s)["name"])}" aria-pressed="false">+ {escape(NP.area_info(s)["name"])}</button>'
                        for s in FIRST_HOODS if s in hoods)
    into = "".join(f'<button type="button" class="chip" data-into="{key}" aria-pressed="false">{escape(label)}</button>' for key, label, _c, _w in INTERESTS)
    chips = "".join(f'<button type="button" class="chip f" data-k="day" data-when="{k}" aria-pressed="{str(k == "all").lower()}">{label}</button>'
                    for k, label in (("all", "All dates"), ("today", "Today"), ("weekend", "This weekend"), ("week", "Next 7 days")))
    main_html = f"""  <div id="hood" data-arch="broadsheet"><div id="mv">
  <div class="hood-hero mv-hero"><div class="hood-hero-grid"><div>
      <h1 id="mv-title">My venues</h1><p class="hood-deck" id="mv-sub" aria-live="polite"></p>
      <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-open" aria-expanded="false" aria-controls="mv-add" hidden>+ Add places</button><button type="button" class="mv-btn" id="mv-golink" hidden>Save or share my list</button></div>
    </div><div class="hood-map-card" id="mv-map"><div class="hood-svg"></div></div></div></div>
  <section class="mv-card" id="mv-import" hidden><h2 id="mv-import-title"></h2><p id="mv-import-list"></p>
    <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-import-yes">Follow them</button><button type="button" class="mv-btn" id="mv-import-no">Not now</button></div></section>
  <section class="mv-card" id="mv-shared" hidden><p id="mv-shared-text"></p>
    <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-shared-copy" hidden>Follow these too</button><button type="button" class="mv-btn" id="mv-shared-mine">Go to my venues</button></div></section>
  <div class="mv-note" id="mv-note" role="status" hidden></div>
  <div class="mv-chips" id="mv-chips" role="group" aria-label="Places you follow"></div>
  <section class="mv-add" id="mv-add" aria-labelledby="mv-add-title" hidden>
    <div class="mv-head"><h2 class="mv-h2" id="mv-add-title"><span id="mv-empty" hidden>Start your list</span><span id="mv-adding">Add places</span></h2><button type="button" class="mv-close" id="mv-shut" aria-label="Close">×</button></div>
    <input type="search" class="mv-find" id="mv-find" placeholder="Venue, neighborhood or keyword" aria-label="Find a venue or neighborhood by name or by what's on" autocomplete="off">
    <ul class="mv-places" id="mv-hits" aria-live="polite"></ul>
    <h3 class="mv-h3">Neighborhoods</h3>
    <div class="mv-picks">{hoods_row}<button type="button" class="chip" popovertarget="hood-menu">See all</button></div>
    <h3 class="mv-h3">What are you into?</h3>
    <div class="mv-picks">{into}<span id="mv-words" style="display:contents"></span></div>
    <h3 class="mv-h3">Suggested venues</h3>
    <div class="mv-sugs" id="mv-sugs"></div>
    <button type="button" class="mv-btn mv-again" id="mv-again" hidden>Show others</button>
  </section>
  <div id="mv-main" hidden>
    <div class="row hood-chips mv-when" role="group" aria-label="When">{chips}<button type="button" class="chip f" id="mv-free" aria-pressed="false">Free</button></div>
    <p class="hood-empty" id="mv-none" hidden></p>
    <div id="mv-list"></div>
    <p class="mv-left" id="mv-left" hidden></p>
    <div class="mv-later" id="mv-later" hidden><button type="button" class="mv-btn" id="mv-later-btn">Show later dates</button></div>
    <section class="mv-sec" id="mv-also" hidden><div class="mv-head"><h2 class="mv-h2">You might like</h2><button type="button" class="mv-btn" data-open-add>Choose interests</button></div>
      <div class="mv-sugs" id="mv-sugs2" style="margin-top:14px"></div></section>
    <section class="mv-sec"><h2 class="mv-h2" id="mv-places-title">Places you follow</h2><ul class="mv-places" id="mv-places"></ul></section>
  </div>
  <section class="mv-sec" id="mv-hidden-box" hidden><h2 class="mv-h2">Places you hid</h2><p class="mv-left">Left out of the neighborhoods on this page. The rest of the site still lists them.</p><ul class="mv-places" id="mv-hidden"></ul></section>
  <section class="mv-sec mv-keep" id="mv-foot"><h2 class="mv-h2">Save or share your list</h2>
    <p class="mv-muted wide" id="mv-stars" hidden><span id="mv-stars-n"></span> <a href="../schedule/" style="color:var(--hood-accent)">See My Schedule</a></p>
    <div><h3>Your private link</h3><p class="mv-muted" id="mv-saved"></p><p class="mv-muted" id="mv-behind" role="status" hidden></p>
      <div id="mv-linkbox" hidden><input class="mv-link" id="mv-link" readonly aria-label="Your list's private link">
      <div class="mv-acts"><button type="button" class="mv-btn main" data-copy="mv-link">Copy link</button><button type="button" class="mv-btn" data-send="mv-link" hidden>Send</button></div></div></div>
    <div id="mv-sharebox" hidden><h3>Share it with a friend</h3><p class="mv-muted">This link shows the places you follow and can't change them. The places you hid and your starred events aren't on it.</p>
      <input class="mv-link" id="mv-share" readonly aria-label="View-only link to your list">
      <div class="mv-acts"><button type="button" class="mv-btn" data-copy="mv-share">Copy link</button><button type="button" class="mv-btn" data-send="mv-share" hidden>Send</button></div></div>
    <p class="mv-end wide"><button type="button" id="mv-online" hidden>Save it online</button><button type="button" id="mv-here" hidden>Keep it in this browser only</button><button type="button" id="mv-delete" hidden>Delete my list</button> <a href="../privacy/">Privacy</a></p>
  </section>
  <noscript><p class="v-empty">Your list is kept in your browser, so this page needs JavaScript.</p></noscript>
  </div></div>
<script src="../neighborhoods/panel.js?v={NP._version(event_panel.script())}"></script>
<script src="follow.js"></script>
{PAGE_JS.replace("__ROW_JS__", NP.ROW_JS).replace("__MAP_JS__", NP.MAP_JS).replace("__INFO_JS__", NP.INFO_JS)}"""
    page = neighborhood_v2._shell(meta, [], main_html, "", "../", nav=SLUG)
    return page.replace("</style>", PAGE_CSS + "</style>", 1)


# --- the files ------------------------------------------------------------------------------------------------

def load_moves(path=os.path.join(_HERE, "venue_moves.json")):
    """{old slug: new slug} for venues whose name changed, kept by hand. Bad or missing file: no moves."""
    try:
        with open(path, encoding="utf-8") as f:
            return {str(a): str(b) for a, b in json.load(f).items() if a != b}
    except (OSError, ValueError, AttributeError):
        return {}


def known_slugs():
    """The page slug of every venue with a hand-checked pin, listed today or not."""
    import venue_pages
    import venues_geo as G

    pins = list(G.VENUE_COORDINATES.values()) + [p for _n, p in G.VENUE_RULES]
    return {venue_pages.venue_slug(p[4]) for p in pins} - {""}


def interests_of(v):
    """The INTERESTS a venue is about, strongest first: what it is (a jazz club), or a fair share of its listings."""
    import venue_pages

    n, total = Counter(), len(v["events"])
    kind = venue_pages.venue_kind(v)
    for e in v["events"]:
        cat, name = (e.get("category") or "").lower(), e.get("name") or ""
        for key, _label, cats, _words in INTERESTS:
            if cat in cats or (key in _INTEREST_RES and _INTEREST_RES[key].search(name)):
                n[key] += 1
    for key, regex in _INTEREST_RES.items():
        if regex.search(kind):
            n[key] = total + 1
    return [k for k, c in n.most_common() if c >= total * .2 or (c >= 6 and c >= total * .1)]


def whats_on(venues):
    """{venue slug: the names of its next listings, each once}"""
    out = {}
    for slug, v in sorted(venues.items()):
        names = {}
        for e in v["events"]:
            name = " ".join((e.get("name") or "").split())
            if name and len(names) < TITLES:
                names.setdefault(name.lower(), name if len(name) <= 70 else name[:69].rstrip() + "…")
        out[slug] = list(names.values())
    return out


def places(venues, hoods):
    import neighborhood_pages as NP
    import venue_pages

    vs = [[v["slug"], v["name"], " · ".join(x for x in (venue_pages.venue_kind(v), v["neighborhood"]) if x), len(v["events"]), pin_text(v), " ".join(interests_of(v))]
          for v in sorted(venues.values(), key=lambda v: v["slug"])]
    areas = [[s, NP.area_info(s)["name"], NP._borough_label(s), NP.event_count(hoods[s])]
             for s in sorted(hoods) if NP.area_info(s) and NP._listed(s, hoods)]
    return {"v": vs, "a": areas, "quiet": sorted(known_slugs() - set(venues)), "moved": load_moves()}


def next_events(v):
    """A venue's next.json: its next events (MAX_ROWS, FULL_DAYS) as week.json rows."""
    import neighborhood_pages as NP

    events = v["events"]
    if len(events) > MAX_ROWS:
        soon = events[0]["_time"] + timedelta(days=FULL_DAYS)
        events = events[:max(MAX_ROWS, sum(1 for e in events if e["_time"] < soon))]
    for e in events:  # the neighborhood pages tag only this week's events with their event page
        if not e.get("_event_page") and e.get("_page_slug"):
            e["_event_page"] = (e["_page_slug"], bool(e.get("image") or e.get("page_image")))
    return {"name": v["name"], "ll": pin_text(v), "n": len(v["events"]), "rows": [NP._event_json(e) for e in events]}


def write_follow_pages(base_dir, venues, hoods, site_url=None):
    """After the venue and neighborhood pages, so event pages and ranks are known. Returns the files written."""
    def dump(path, data):
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        written.append(path)

    written, d = [], os.path.join(base_dir, SLUG)
    os.makedirs(d, exist_ok=True)
    dump(os.path.join(d, "index.html"), render_page(hoods, site_url))
    dump(os.path.join(d, "follow.js"), FOLLOW_JS)
    dump(os.path.join(d, "places.json"), places(venues, hoods))
    dump(os.path.join(d, "whats-on.json"), whats_on(venues))
    for slug, v in venues.items():
        folder = os.path.join(base_dir, "venues", slug)
        if os.path.isdir(folder):
            dump(os.path.join(folder, "next.json"), next_events(v))
    return written
