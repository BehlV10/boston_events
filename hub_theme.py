"""Light and dark mode for the hub pages, guide pages, highlights and /newsletter/.

Ported from nyc_events (hub_theme.py there). The main calendar stores the visitor's theme in
localStorage['boston_events_theme'] ('light', 'classic' or a fun/holiday theme) and otherwise follows
the device. These pages read the same value and pick light or dark: 'light' is light, any other stored
theme is dark, nothing stored means the device's setting. The ☀️/🌙 button in the header flips it and
saves it, so the main calendar follows too.

The theme lands on <html data-theme="light|dark"> before the page paints. Each hub style (plain/list,
kids, camps, markets, college, EDM) carries overrides for the mode it wasn't designed in, all scoped
to [data-theme=...].
"""

import follow_pages
import line_icons

THEME_HEAD_JS = """<script>
(function () {
  var t = null;
  try { t = localStorage.getItem('boston_events_theme'); } catch (e) {}
  var light = t ? t === 'light' : !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.setAttribute('data-theme', light ? 'light' : 'dark');
})();
</script>"""

# Sections above the listings that say much the same every day (a carousel, the Broadway board, what's on all
# season) can be folded to their heading. The box is <... data-foldbox="key"> with a direct child .fold-head that
# holds fold_button(key). What a visitor picks is kept per key, so a carousel hidden on one guide is hidden on all.
# A box with .fold-peek styles its own short version instead of folding away (the Broadway board).
# Everything stays in the page and open without scripts.
FOLD_HEAD_JS = """<script>
(function () {
  var K = 'boston_events_folds', arrived = location.hash;   // some guides clear the hash while they load
  function saved() { try { return JSON.parse(localStorage.getItem(K)) || {}; } catch (e) { return {}; } }
  function set(box, shut) {
    var b = box.querySelector('.fold-btn');
    box.classList.toggle('folded', shut);
    if (b) { b.setAttribute('aria-expanded', shut ? 'false' : 'true'); b.firstChild.textContent = shut ? 'Show' : 'Hide'; }
  }
  // Runs right after the button is parsed, so a folded section never flashes open
  window.nycFold = function (script, shut) {
    var box = script.closest('[data-foldbox]'), was = saved()[box.getAttribute('data-foldbox')];
    set(box, was === undefined ? shut : !!was);
  };
  window.nycUnfold = function (box) { if (box && box.classList.contains('folded')) set(box, false); };   // for this visit only
  document.addEventListener('click', function (e) {
    var head = e.target.closest('.fold-head'), btn = e.target.closest('.fold-btn');
    if (!head || (!btn && e.target.closest('a, button'))) return;
    var box = head.closest('[data-foldbox]'), shut = !box.classList.contains('folded'), all = saved();
    set(box, shut);
    all[box.getAttribute('data-foldbox')] = shut ? 1 : 0;
    try { localStorage.setItem(K, JSON.stringify(all)); } catch (err) {}
  });
  function toHash(hash) {   // a link to something folded opens it
    var t = hash.length > 1 && document.getElementById(hash.slice(1)), box = t && t.closest('[data-foldbox]');
    if (box && box.classList.contains('folded')) { set(box, false); t.scrollIntoView(); }
  }
  document.addEventListener('DOMContentLoaded', function () { toHash(arrived); });
  window.addEventListener('hashchange', function () { toHash(location.hash); });
})();
</script>"""
THEME_HEAD_JS += FOLD_HEAD_JS


def fold_button(what, shut=False):
    """The Show/Hide button of a foldable section. what: names it for screen readers; shut: folded until a visitor opens it."""
    return (f'<button type="button" class="fold-btn" aria-expanded="true"><span>Hide</span><span class="fold-sr"> {what}</span></button>'
            f"<script>nycFold(document.currentScript, {'true' if shut else 'false'})</script>")


FOLD_CSS = """
  .fold-head { cursor:pointer; }
  /* Buttons in a tint of the text's own color: a solid shape you can see while scrolling, in any theme, with no bright pill */
  .fold-btn, body .td-all, body .ch-more-btn, body .th-more-btn, body .dp-more.ch-qk:not([hidden]), body .part summary {
    display:inline-flex; align-items:center; justify-content:center; box-sizing:border-box; border:1px solid color-mix(in srgb, currentColor 28%, transparent);
    background:color-mix(in srgb, currentColor 11%, transparent); color:inherit; cursor:pointer; filter:none; letter-spacing:0; text-transform:none;
    font:700 15px/1.3 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
  .fold-btn { position:relative; flex:none; min-height:36px; margin:0; padding:0 12px; border-radius:8px; font-size:13.5px; }
  .fold-btn::before { content:""; position:absolute; inset:-5px; }   /* a 44px tap area */
  body .td-all, body .ch-more-btn, body .th-more-btn, body .dp-more.ch-qk:not([hidden]), body .part summary {
    display:flex; width:100%; min-height:52px; margin:14px 0 0; padding:0 16px; border-radius:10px; }
  .fold-btn::after, body .td-all::after, body .ch-more-btn::after, body .th-more-btn::after, body .dp-more.ch-qk::after, body .part summary::after {
    content:""; flex:none; width:7px; height:7px; margin:-4px 0 0 10px; border:solid currentColor; border-width:0 2px 2px 0; transform:rotate(45deg); }
  .fold-btn[aria-expanded="true"]::after { margin-top:4px; transform:rotate(225deg); }
  .fold-head:hover .fold-btn, body .td-all:hover, body .ch-more-btn:hover, body .th-more-btn:hover, body .dp-more.ch-qk:hover, body .part summary:hover {
    background:color-mix(in srgb, currentColor 19%, transparent); border-color:color-mix(in srgb, currentColor 50%, transparent); }
  body .ch-more-btn[hidden], body .th-more-btn[hidden] { display:none; }
  .fold-sr { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
  .folded:not(.fold-narrow):not(.fold-peek) > :not(.fold-head) { display:none !important; }
  .folded:not(.fold-narrow) .fold-extra { display:none !important; }
  @media (min-width:821px) { .fold-narrow > .fold-head { cursor:auto; } .fold-narrow .fold-btn { display:none; } }
  @media (max-width:820px) { .folded.fold-narrow > :not(.fold-head) { display:none !important; } }
"""

THEME_TOGGLE_HTML = ('<button type="button" class="hub-theme-toggle" id="hub-theme-toggle" '
                     'aria-label="Switch between light and dark mode" title="Light / dark mode">'
                     '<span class="sun">☀️</span><span class="moon">🌙</span></button>')

# Runs on every page that shares the header: slides the bar to the open guide, adds the skip link, and keeps
# My Schedule. A star is <button class="ev-star" data-star='[title, epoch, venue, link, day, id]'> (comedy_hub.star_html);
# it writes the same two localStorage entries as the stars on the main calendar (template.py, eventKey), so
# one schedule holds what was saved anywhere on the site.
SITE_JS = """<script>
(function () {
  var nav = document.querySelector('.hub-nav-links') || document.querySelector('.hub-nav'), cur = nav && nav.querySelector('a.active');
  // The highlighted links (My Feed and, in season, New Year's Eve) stay in view at the left: both on a wide bar, the last one on a phone
  (function () {
  var hi = nav ? [].slice.call(nav.querySelectorAll('a.nav-hi')) : [];
  function slide() {
    var wide = nav.clientWidth > 420, x = function (a) { return a.getBoundingClientRect().left - nav.getBoundingClientRect().left + nav.scrollLeft; }, first, pinned = 0;
    hi.forEach(function (a) { a.style.position = 'static'; });
    first = hi[0] ? x(hi[0]) : 0;
    var to = cur ? x(cur) : 0;
    hi.forEach(function (a) { a.style.position = ''; a.style.left = (wide ? pinned : 0) + 'px'; pinned = (wide ? pinned : 0) + a.offsetWidth + 10; });
    var at = to, room = nav.clientWidth - 28;
    to = cur && hi.indexOf(cur) < 0 ? at - pinned - Math.max(0, room - pinned - cur.offsetWidth) / 2 : 0;
    nav.style.paddingRight = '';
    if (to <= first) { nav.scrollLeft = wide || hi.length < 2 ? 0 : first; return; }
    // Stop where a whole link starts right after the highlighted ones, so none is cut mid-word; the nearest stop that keeps the open page's link in view
    var stop = at - pinned;
    [].forEach.call(nav.children, function (a) {
      var s = a.offsetWidth && hi.indexOf(a) < 0 ? x(a) - pinned : -1;
      if (s > 0 && s <= at - pinned && at + cur.offsetWidth - s <= room && Math.abs(s - to) < Math.abs(stop - to)) stop = s;
    });
    var short = stop + nav.clientWidth - nav.scrollWidth;
    if (short > 0) nav.style.paddingRight = 28 + Math.ceil(short) + 'px';
    nav.scrollLeft = stop;
  }
  if (nav) {
    // What slides under them is hidden by the bar's own color, which differs by guide and by light or dark
    var bar = nav.closest('header'), paint = function () { if (bar) nav.style.setProperty('--nav-bar', getComputedStyle(bar).backgroundColor); };
    paint(); slide();
    new MutationObserver(function () { paint(); setTimeout(paint, 400); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    var width = innerWidth;
    addEventListener('resize', function () { if (innerWidth !== width) { width = innerWidth; slide(); } });
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(slide);
  }
  })();
  var main = document.querySelector('main');
  if (main) {
    if (!main.id) main.id = 'main';
    main.tabIndex = -1;
    var skip = document.createElement('a');
    skip.className = 'skip-link'; skip.href = '#' + main.id; skip.textContent = 'Skip to the list';
    document.body.insertBefore(skip, document.body.firstChild);
  }

  var logo = document.querySelector('header .logo'), root = logo ? logo.getAttribute('href') : '/';
  var KEYS = 'boston_starred_events', ROWS = 'boston_schedule_events';
  var fol = document.createElement('script'); fol.src = root + 'feed/follow.js'; document.body.appendChild(fol);   // follow_pages.py
  function read(k, d) { try { var v = JSON.parse(localStorage.getItem(k)); return v || d; } catch (e) { return d; } }
  function info(b) {
    try { var a = JSON.parse(b.getAttribute('data-star')); return { key: a[5], row: a }; } catch (e) { return null; }
  }
  function paint(b, saved) {
    var i = info(b), on = !!i && saved.indexOf(i.key) !== -1;
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    var label = on ? 'Remove from My Schedule' : 'Save to My Schedule';
    b.setAttribute('aria-label', label); b.title = label;
    var t = b.querySelector('.ev-star-i') || b;
    t.textContent = on ? '\u2605' : '\u2606';
    var w = b.querySelector('.ev-star-t'); if (w) w.textContent = on ? 'Saved' : 'Save';
  }
  function all(root) { var s = read(KEYS, []); [].forEach.call(root.querySelectorAll('.ev-star'), function (b) { paint(b, s); }); }
  var pill = null;
  function bar() {
    var n = read(KEYS, []).length;
    if (!n) { if (pill) pill.hidden = true; return; }
    if (!pill) {
      pill = document.createElement('a'); pill.className = 'my-schedule-pill';
      pill.href = root + 'schedule/';
      document.body.appendChild(pill);
    }
    pill.hidden = false; pill.textContent = '\u2605 My Schedule (' + n + ')';
  }
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest && ev.target.closest('.ev-star');
    if (!b) return;
    ev.preventDefault();
    var i = info(b); if (!i) return;
    var saved = read(KEYS, []), rows = read(ROWS, {}), at = saved.indexOf(i.key), a = i.row;
    if (at === -1) {
      saved.push(i.key);
      var at0 = a[1] && /^(24|00):00/.test(new Date(a[1] * 1000).toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour12: false }));
      rows[i.key] = [a[0], a[1] || Math.floor(new Date(a[4] + 'T17:00:00Z').getTime() / 1000), a[2], a[3], a[1] && !at0 ? 0 : 1];
      // With something saved, keep My Schedule on the phone so it opens without a signal (sw.js)
      if ('serviceWorker' in navigator) navigator.serviceWorker.register(root + 'sw.js').catch(function () {});
    } else { saved.splice(at, 1); delete rows[i.key]; }
    try { localStorage.setItem(KEYS, JSON.stringify(saved)); localStorage.setItem(ROWS, JSON.stringify(rows)); } catch (e) {}
    all(document); bar(); document.dispatchEvent(new CustomEvent('stars-saved'));   // follow_pages.py saves them online
  });
  all(document); bar();
  if (window.MutationObserver) new MutationObserver(function (list) {   // lists drawn after the page
    var s = null;
    list.forEach(function (m) { [].forEach.call(m.addedNodes, function (n) {
      if (n.nodeType !== 1 || !n.querySelectorAll) return;
      [].forEach.call(n.querySelectorAll('.ev-star'), function (b) { paint(b, s || (s = read(KEYS, []))); });
    }); });
  }).observe(document.body, { childList: true, subtree: true });
  ['storage', 'stars-change'].forEach(function (n) { (n === 'storage' ? window : document).addEventListener(n, function () { all(document); bar(); }); });
})();
</script>"""

THEME_TOGGLE_JS = SITE_JS + """<script>
(function () {
  var b = document.getElementById('hub-theme-toggle');
  if (!b) return;
  b.addEventListener('click', function () {
    var next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', next);
    try {
      var d = new Date(), pad = function (n) { return (n < 10 ? '0' : '') + n; };
      localStorage.setItem('boston_events_theme', next === 'light' ? 'light' : 'classic');
      localStorage.setItem('boston_events_theme_manual', d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()));
    } catch (e) {}
    document.dispatchEvent(new CustomEvent('hub-theme-change', { detail: next }));
  });
})();
</script>"""


def with_toggle(nav_html):
    """Puts the toggle at the end of a header <nav> (top right on desktop)."""
    i = nav_html.rindex("</nav>")
    return nav_html[:i] + "    " + THEME_TOGGLE_HTML + "\n  " + nav_html[i:]


# Goes with SITE_JS, for every page that has the shared header
MORE_CSS = """
  /* My Feed and, in season, New Year's Eve stand out in the bar */
  html body header .hub-nav .hub-nav-links > a.nav-hi, html body .home-nav nav a.nav-hi { box-sizing:border-box; height:32px; margin:6px 6px 6px 0; padding:0 13px !important; display:inline-flex; align-items:center; opacity:1;
    border:1px solid #c21d63 !important; border-radius:999px; background:#c21d63 !important; color:#fff !important; font-weight:700; }
  html body header .hub-nav .hub-nav-links > a.nav-hi { position:sticky; left:0; z-index:1; transition:background-color .15s, border-color .15s; box-shadow:0 0 0 8px var(--nav-bar, transparent) !important; }
  html body header .hub-nav .hub-nav-links > a.nav-hi:hover, html body .home-nav nav a.nav-hi:hover { background:#a81554 !important; border-color:#a81554 !important; }
  html body header .hub-nav .hub-nav-links > a.nav-nye, html body .home-nav nav a.nav-nye, html body header .hub-nav .hub-nav-links > a.nav-nye:hover, html body .home-nav nav a.nav-nye:hover { background:#ffd866 !important; border-color:#ffd866 !important; color:#1d1a3a !important; }

  .hub-more-btn { flex:0 0 auto; border:1px solid var(--border); background:var(--card); color:var(--fg); font:inherit;
    font-weight:700; padding:5px 13px; border-radius:999px; cursor:pointer; white-space:nowrap; }
  .hub-more-btn:hover { border-color:var(--accent); }
  .hub-more-panel { display:none; box-sizing:border-box; inset:0; margin:auto; width:min(860px, calc(100vw - 24px)); max-height:min(86vh, 720px); overflow-y:auto; border:1px solid var(--border);
    border-radius:16px; padding:18px 22px 22px; background:var(--card); color:var(--fg); box-shadow:0 24px 70px rgba(0,0,0,.5); font-size:14.5px; }
  .hub-more-panel:popover-open { display:block; }
  .hub-more-panel::backdrop { background:rgba(0,0,0,.45); }
  .hub-more-head { display:flex; justify-content:space-between; align-items:center; margin:0 0 10px; font-size:17px; }
  .hub-more-head button { width:44px; height:44px; margin:-8px -12px -8px 0; border:0; background:none; color:inherit; font-size:17px; cursor:pointer; }
  .hub-more-grid { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:18px 24px; }
  .hub-more-panel h3 { font-size:12.5px; margin:0 0 4px; color:var(--muted); font-weight:700; }
  .hub-more-panel ul { list-style:none; margin:0; padding:0; }
  .hub-more-panel .hub-more-grid a { display:block; padding:6px 0; border:0; background:none; border-radius:0; color:var(--fg); font-weight:600; text-decoration:none; white-space:normal; font-size:14.5px; }
  .hub-more-panel .hub-more-grid a:hover, .hub-more-panel .hub-more-grid a[aria-current] { color:var(--accent); text-decoration:underline; box-shadow:none; background:none; }
  /* Neighborhoods sits beside More. On a phone, where that room is short, it's the last of the links that scroll. */
  html body .hub-nav .hub-nav-links > a.hood-menu-btn.in-strip { display:none !important; }
  .hood-menu { width:min(980px, calc(100vw - 24px)); }
  .hood-menu-top { display:flex; flex-wrap:wrap; align-items:center; gap:4px 20px; margin:0 0 6px; }
  .hub-more-panel .hood-menu-top a { padding:8px 0; border:0; background:none; border-radius:0; color:var(--accent); font-weight:600; font-size:14.5px; text-decoration:none; }
  .hub-more-panel .hood-menu-top a:hover { text-decoration:underline; }
  .hood-menu-top input { flex:1 1 220px; order:-1; min-height:42px; box-sizing:border-box; padding:0 2px; border:0; border-bottom:1px solid var(--border); border-radius:0; background:none; color:var(--fg); font:inherit; font-size:16px; }
  .hood-menu-top input:focus { outline:none; border-bottom-color:var(--accent); }
  .hood-menu section { padding:12px 0 10px; border-top:1px solid var(--border); }
  .hood-menu section[hidden], .hood-menu li[hidden] { display:none; }
  .hood-menu section ul { columns:4 190px; column-gap:24px; }
  .hood-menu li { break-inside:avoid; }
  .hub-more-panel.hood-menu section a { display:block; min-height:0; padding:5px 0; border:0; background:none; border-radius:0; box-shadow:none; color:var(--fg); font-weight:600; font-size:14.5px; line-height:1.35; white-space:normal; text-decoration:none; }
  .hub-more-panel.hood-menu section .more a { color:var(--muted); font-weight:500; }
  .hub-more-panel.hood-menu section a:hover { color:var(--accent); text-decoration:underline; }
  .hood-menu-none { margin:14px 0; color:var(--muted); }
  @media (max-width:760px) {
    html body .hub-nav .hub-nav-links > a.hood-menu-btn.in-strip { display:inline-flex !important; }
    html body .hub-nav > a.hood-menu-btn { display:none !important; }
    .hood-menu section ul { columns:2; column-gap:16px; }
    .hub-more-panel.hood-menu a { padding:10px 0 !important; }
    .hub-more-grid { grid-template-columns:repeat(2, minmax(0, 1fr)); }
    .hub-more-panel { padding:14px 16px 20px; }
    .hub-more-panel .hub-more-grid a { padding:10px 0; }
  }
"""

SITE_CSS = MORE_CSS + FOLD_CSS + line_icons.CSS + follow_pages.CSS + """
  .skip-link { position:absolute; left:-9999px; top:0; z-index:1000; background:var(--accent); color:#0c0e14; padding:12px 18px; border-radius:0 0 10px 0; font-weight:700; }
  [data-theme="light"] .skip-link { color:#ffffff; }
  .skip-link:focus { left:0; }
  main:focus { outline:none; }
  :focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .ev-star { cursor:pointer; color:var(--muted); line-height:1; padding:0; display:inline-grid; place-items:center; font-family:inherit; }
  .ev-star[aria-pressed="true"] { color:#f5b301; } @media (hover:hover) { .ev-star:hover { color:#f5b301; } }   /* a phone keeps :hover after a tap, so a star taken off still looked saved */
  [data-theme="light"] .ev-star[aria-pressed="true"] { color:#b77900; }
  .my-schedule-pill { position:fixed; right:16px; bottom:calc(16px + env(safe-area-inset-bottom, 0px)); z-index:900; background:#ffd866; color:#1a1400;
    font-weight:700; font-size:14px; padding:12px 18px; border-radius:999px; text-decoration:none; box-shadow:0 6px 20px rgba(0,0,0,.35); }
  .my-schedule-pill[hidden] { display:none; }
  .hub-guide-card-info > span { display:block; font-size:12.5px; color:var(--muted); line-height:1.35; }
  /* The links scroll beside the More button and fade out before it; the padding lets the last one clear the fade */
  .hub-nav-links { display:flex; align-items:center; gap:2px; flex:0 1 auto; min-width:0; overflow-x:auto; scrollbar-width:none; padding-right:28px;
    -webkit-mask-image:linear-gradient(to left, transparent, #000 28px); mask-image:linear-gradient(to left, transparent, #000 28px); }
  .hub-nav-links::-webkit-scrollbar { display:none; }
  .hub-nav-links > a { box-sizing:border-box; }
  @media (max-width:760px) { .hub-nav-links { gap:6px; } }
  .hub-more-guides h2 + .hub-hoods + h2 { margin-top:28px; }
  .hub-hoods { display:flex; flex-wrap:wrap; gap:8px; margin:0; }
  .hub-hoods a { padding:8px 14px; border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--fg); text-decoration:none; font-size:13.5px; font-weight:600; }
  .hub-hoods a:hover { border-color:var(--accent); }
  .hub-hoods a span { color:var(--muted); font-weight:500; }
  @media (max-width:760px) {
    body > header nav.hub-nav .hub-nav-links > a { min-height:40px !important; padding-left:14px !important; padding-right:14px !important; }
    .hub-more-btn { min-height:40px; }
    .hub-theme-toggle { width:44px !important; height:44px !important; }
    .hub-hoods a { min-height:44px; display:inline-flex; align-items:center; gap:5px; }
    footer a { padding:10px 4px !important; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration:.01ms !important; animation-iteration-count:1 !important; transition-duration:.01ms !important; scroll-behavior:auto !important; }
  }
"""

# The toggle button itself (every page).
TOGGLE_CSS = SITE_CSS + """
  .hub-theme-toggle { margin-left:4px; width:34px; height:34px; border-radius:999px; border:1px solid var(--border);
    background:var(--card); cursor:pointer; font-size:16px; line-height:1; display:inline-flex; align-items:center;
    justify-content:center; padding:0; flex:none; vertical-align:middle; }
  .hub-theme-toggle:hover { border-color:var(--accent); }
  .hub-theme-toggle .sun { display:none; }
  [data-theme="dark"] .hub-theme-toggle .sun { display:inline; }
  [data-theme="dark"] .hub-theme-toggle .moon { display:none; }
  /* Newsletter box button: dark text is unreadable on the light palette's deeper blue */
  [data-theme="light"] .nl-signup-btn { color:#ffffff !important; }
""" + """
  /* One header on every page, so clicking between pages keeps everything in line: same height, logo,
     font and link set, links starting right after the logo (a right-aligned bar shifted whenever a page
     added or hid a link) and the light/dark toggle pinned right. Every link has the same pill box; the
     current page is filled in that page's accent. Kids, Camps, College and EDM used to draw their own bars
     in their own fonts and sizes; their link styles are reset here. */
  body > header { display:flex !important; align-items:center !important; justify-content:flex-start !important;
    gap:10px 16px !important; padding:12px 20px !important; min-height:64px; box-sizing:border-box;
    font-family:-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
  body > header .logo { display:inline-flex !important; align-items:baseline; gap:6px !important; white-space:nowrap;
    flex-shrink:0; font-size:16px !important; font-weight:800 !important; font-family:inherit !important;
    letter-spacing:0 !important; text-decoration:none; }
  body > header .hub-nav { display:flex; flex:1 1 auto; flex-wrap:wrap; align-items:center; justify-content:flex-start !important;
    gap:2px 0 !important; margin:0 !important; padding:0 !important; font-size:13.5px !important; }
  body > header :is(.hub-nav, .hub-nav-links) > a {
    display:inline-flex !important; align-items:center; padding:6px 9px !important; border-radius:999px !important;
    line-height:1.25 !important; min-height:0 !important; font-family:inherit !important; font-size:13.5px !important;
    font-weight:550 !important; letter-spacing:.005em !important; text-transform:none !important; white-space:nowrap;
    color:var(--muted) !important; background:transparent !important; border:0 !important; box-shadow:none !important;
    text-decoration:none !important; transform:none !important; transition:background-color .15s ease, color .15s ease; }
  body > header :is(.hub-nav, .hub-nav-links) > a:hover {
    color:var(--fg) !important; background:color-mix(in srgb, var(--nav-accent, var(--accent)) 12%, transparent) !important; }
  body > header :is(.hub-nav, .hub-nav-links) > a.active {
    color:var(--nav-on-accent, #fff) !important; background:var(--nav-accent, var(--accent)) !important; }
  body > header .hub-nav .hub-theme-toggle { margin-left:auto !important; }
  .comedy-hub { --nav-accent:#d9281e; }
  [data-theme="dark"] .markets-hub { --nav-on-accent:#1a0f0b; }
""" + """
  /* Phones: the logo and toggle share the top row and the nav is one sideways-scrolling row of chips
     under them. Without this the logo was squeezed into three lines and the nav wrapped 3-6 rows deep. */
  @media (max-width: 760px) {
    body > header { position:relative !important; flex-wrap:wrap !important; justify-content:flex-start !important;
      align-items:center !important; gap:8px 12px !important; padding:10px 14px !important; }
    body > header .logo { white-space:nowrap; flex-shrink:0; min-height:34px; line-height:34px; padding-right:48px; }
    body > header .hub-nav { flex:1 0 100% !important; max-width:100%; flex-wrap:nowrap !important;
      overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width:none; gap:6px !important;
      padding:2px 0 !important; margin:0 !important; font-size:13px; justify-content:flex-start !important; }
    body > header .hub-nav::-webkit-scrollbar { display:none; }
    body > header :is(.hub-nav, .hub-nav-links) > a { flex-shrink:0; white-space:nowrap; padding:6px 11px !important;
      border:1px solid var(--border) !important; border-radius:999px; line-height:1.3 !important; font-size:13px !important; }
    body > header :is(.hub-nav, .hub-nav-links) > a.active { border-color:var(--nav-accent, var(--accent)) !important; }
    body > header .hub-nav .hub-theme-toggle { position:absolute; top:10px; right:14px; margin:0 !important; }
  }  /* Tablets and up: one header row. The nav is centred on the logo and toggle, the logo never wraps, and
     when the links don't fit they scroll sideways with the toggle pinned at the right end instead of
     wrapping onto a second row. The nav fills the row so the toggle always sits at the far right. */
  @media (min-width: 761px) {
    body > header { align-items:center !important; flex-wrap:nowrap !important; }
    body > header .logo { white-space:nowrap; flex-shrink:0; }
    body > header .hub-nav { align-items:center !important; flex-wrap:nowrap !important; flex:1 1 auto !important; min-width:0;
      overflow-x:auto; scrollbar-width:none; }
    body > header .hub-nav::-webkit-scrollbar { display:none; }
    body > header :is(.hub-nav, .hub-nav-links) > a { white-space:nowrap; flex-shrink:0; }
    body > header .hub-nav .hub-theme-toggle { position:sticky; right:0; flex-shrink:0; }
    body > header > .hub-theme-toggle { flex-shrink:0; }
  }
"""

# Hub page shell in light mode (the dark palette is the default in the hub page's :root).
BASE_CSS = TOGGLE_CSS + """
  [data-theme="dark"] { color-scheme: dark; }
  [data-theme="light"] { color-scheme: light; --bg:#f5f6fa; --card:#ffffff; --card-hover:#f0f2f8; --fg:#161a24;
    --muted:#5b6475; --accent:#2563eb; --border:rgba(15,23,42,0.12); --green:#15803d; }
  [data-theme="light"] .badge-price { background:rgba(15,23,42,.06); }
  [data-theme="light"] .cta-btn, [data-theme="light"] .hub-city-chip.active { color:#ffffff; }
"""

STYLE_CSS = {}

# Plain list hubs: designed dark. Light = the shared light palette plus readable town pills.
STYLE_CSS["list"] = """
  [data-theme="light"] .list-hub .hub-c-cambridge { color:#b91c1c; }
  [data-theme="light"] .list-hub .hub-c-somerville { color:#15803d; }
  [data-theme="light"] .list-hub .hub-c-boston { color:#1d4ed8; }
  [data-theme="light"] .list-hub .hub-c-other { color:#7e22ce; }
  [data-theme="light"] .list-hub .hub-city-head .count { background:rgba(15,23,42,.06); }
"""

# Kids & Family: designed light (cream paper, sky blue). Dark = a night-sky version with the same pastels.
STYLE_CSS["kids"] = """
  [data-theme="dark"] body.kids-hub {
    --bg:#16151f; --card:#1f1d2b; --card-hover:#252334; --fg:#ece8f6; --muted:#a9a3bd; --accent:#6cb8f0;
    --border:#34304a; --green:#5fd08e; --sky:#1d3550; --sky-deep:#3d6f99;
    background:#16151f radial-gradient(#2a2740 1.2px, transparent 1.4px) 0 0 / 22px 22px;
  }
  [data-theme="dark"] .kids-hub header { background:#1b1a27e6; border-bottom-color:#34304a; }
  [data-theme="dark"] .kids-hub .kids-nav a:hover { background:#252334; border-color:#34304a; }
  [data-theme="dark"] .kids-hub .kids-nav a.active { background:#1d3550; border-color:#3d6f99; color:#cfe7fb; box-shadow:0 3px 0 #12263b; }
  [data-theme="dark"] .kids-hub .hero { background:#1f1d2b; box-shadow:0 6px 0 #0f0e16, 0 14px 30px rgba(0,0,0,.35); }
  [data-theme="dark"] .kids-hero-art { filter:brightness(.82) saturate(.95); }
  [data-theme="dark"] .kids-hub .hero h1, [data-theme="dark"] .kids-sidebar-title,
  [data-theme="dark"] .kids-hub .hub-day, [data-theme="dark"] .kid-city-head { color:#9fd0f7; }
  [data-theme="dark"] .kids-hub .hero h1 small { color:#e0b884; }
  [data-theme="dark"] .kids-stat { color:#cfe7fb; }
  [data-theme="dark"] .kids-hub .cta-btn { box-shadow:0 4px 0 #174a72; }
  [data-theme="dark"] .kids-sidebar { background:#1f1d2b; border-color:#34304a; box-shadow:0 4px 14px rgba(0,0,0,.25); }
  [data-theme="dark"] .kids-filter-header { border-bottom-color:#34304a; }
  [data-theme="dark"] .kid-reset-btn:hover { background:#3a2030; }
  [data-theme="dark"] .kid-filter-label { color:#a9a3bd; }
  [data-theme="dark"] .kid-select { background-color:#252334; border-color:#3a3652; }
  [data-theme="dark"] .kid-select:hover { background-color:#2b2940; }
  [data-theme="dark"] .kids-hub .hub-day::before {
    background:radial-gradient(circle at 30% 60%, #c9d6e6 8px, transparent 9px), radial-gradient(circle at 62% 45%, #c9d6e6 9px, transparent 10px),
               radial-gradient(circle at 82% 66%, #c9d6e6 7px, transparent 8px), var(--sky); }
  [data-theme="dark"] .kids-hub .hub-day::after { border-bottom-color:#3a3652; }
  [data-theme="dark"] .kid-c-cambridge { background:#0c2a40; color:#9fd8fb; border-color:#1d4a6a; }
  [data-theme="dark"] .kid-c-somerville { background:#3a2d10; color:#f2cf8a; border-color:#5a4520; }
  [data-theme="dark"] .kid-c-boston { background:#173a24; color:#b9ecc9; border-color:#2f6a44; }
  [data-theme="dark"] .kid-c-other { background:#2c2240; color:#d8c3fb; border-color:#4a3a6a; }
  [data-theme="dark"] .kid-city-head .count { background:#252334; color:#a9a3bd; }
  [data-theme="dark"] .kids-hub .hub-card.kid-card { background:#1f1d2b; border-color:#2e2b42; box-shadow:none; }
  [data-theme="dark"] .kids-hub .hub-card.kid-card:hover { background:#252334; border-color:#3d6f99; box-shadow:0 4px 12px rgba(0,0,0,.3); }
  [data-theme="dark"] .kids-hub .hub-title a { color:#ece8f6; }
  [data-theme="dark"] .kids-hub .hub-title a:hover { color:#9fd0f7; }
  [data-theme="dark"] .kids-hub .hub-meta { color:#a9a3bd; }
  [data-theme="dark"] .kids-hub .hub-date { color:#6cb8f0; }
  [data-theme="dark"] .kid-age { background:#3a2d14; color:#f2cf8a; border-color:#5a4520; }
  [data-theme="dark"] .kids-hub .badge-free { background:#173a24; color:#b9ecc9; }
  [data-theme="dark"] .kids-hub .badge-price { background:#2b2940; color:#cdc6e2; }
  [data-theme="dark"] .kids-hub footer { border-top-color:#34304a; }
"""

# College: designed dark (navy, campus blue). It uses the shared palette, so light mode only needs the
# hard-coded white text and white-tinted surfaces.
STYLE_CSS["college"] = """
  [data-theme="light"] .col-hero-art { box-shadow:0 10px 30px rgba(15,23,42,.12); border-color:rgba(15,23,42,.08); }
  [data-theme="light"] .col-hero-copy h1, [data-theme="light"] .col-sidebar-title,
  [data-theme="light"] .college-hub .hub-day, [data-theme="light"] .college-hub .hub-title a { color:#10131c; }
  [data-theme="light"] .col-hero-copy p { color:#3b4456; }
  [data-theme="light"] .college-hub .col-stat { color:#1e293b; background:rgba(15,23,42,.05); border-color:rgba(15,23,42,.08); }
  [data-theme="light"] .col-sidebar { background:#ffffff; box-shadow:0 4px 18px rgba(15,23,42,.06); }
  [data-theme="light"] .col-filter-label, [data-theme="light"] .college-hub .hub-meta,
  [data-theme="light"] .college-hub .col-location-tag { color:#5b6475; }
  [data-theme="light"] .col-city-head { color:#1e293b; }
  [data-theme="light"] .col-c-cambridge { color:#0369a1; }
  [data-theme="light"] .col-c-somerville { color:#b45309; }
  [data-theme="light"] .col-c-boston { color:#15803d; }
  [data-theme="light"] .col-c-other { color:#7e22ce; }
  [data-theme="light"] .col-city-head .count, [data-theme="light"] .college-hub .badge-kind,
  [data-theme="light"] .college-hub .badge-price, [data-theme="light"] .college-hub .col-transit-tag { background:rgba(15,23,42,.06); color:#3b4456; }
  [data-theme="light"] .college-hub .col-select { background-color:#f6f8fc; color:#10131c; border-color:rgba(15,23,42,.14); }
  [data-theme="light"] .college-hub .col-select:hover { background-color:#eef2fa; }
  [data-theme="light"] .college-hub .col-select option { background:#ffffff; color:#10131c; }
  [data-theme="light"] .college-hub .col-chip { border-color:rgba(15,23,42,.12); background:#ffffff; color:#3b4456; }
  [data-theme="light"] .college-hub .col-chip:hover { background:#eef2fa; color:#10131c; border-color:rgba(15,23,42,.2); }
  [data-theme="light"] .college-hub .col-card { background:#ffffff; border-color:rgba(15,23,42,.08); }
  [data-theme="light"] .college-hub .col-card:hover { background:#ffffff; box-shadow:0 4px 14px rgba(15,23,42,.08); }
  [data-theme="light"] .college-hub .badge-free { background:rgba(202,138,4,.12); color:#a16207; border-color:rgba(202,138,4,.3); }
  [data-theme="light"] .college-hub .col-nav a:hover { color:#1d4ed8; }
"""

# Summer Camps: designed light (sage paper, forest green). Dark = deep forest.
STYLE_CSS["camps"] = """
  [data-theme="dark"] .camps-hub {
    --bg:#0f1611; --card:#16201a; --card-hover:#1b2720; --fg:#e4efe6; --muted:#9db3a3; --accent:#5fd08e;
    --border:#2a3a2f; --amber-bg:#3a2d10; --amber-fg:#f2cf8a;
  }
  [data-theme="dark"] .camps-hub header { background:#121a14 !important; }
  [data-theme="dark"] .camps-hub .logo { color:#bfe8cb !important; }
  [data-theme="dark"] .camps-hub .logo span { color:#fb923c !important; }
  [data-theme="dark"] .camps-hub .camps-nav a:hover { background:rgba(95,208,142,.10); }
  [data-theme="dark"] .camps-hub .camps-nav a.active,
  [data-theme="dark"] .camp-save[aria-pressed="true"],
  [data-theme="dark"] .camp-view-btn.active { color:#0c1a10; }
  [data-theme="dark"] .camps-hub .hero,
  [data-theme="dark"] .camps-sidebar,
  [data-theme="dark"] .camp-panel,
  [data-theme="dark"] .camps-hub #hub-none,
  [data-theme="dark"] .camp-card,
  [data-theme="dark"] .camp-map-wrap { background:#16201a; box-shadow:none; }
  [data-theme="dark"] .camps-hero-art { filter:brightness(.8); }
  [data-theme="dark"] .camps-hub .hero h1,
  [data-theme="dark"] .camps-sidebar-title,
  [data-theme="dark"] .camp-panel h2,
  [data-theme="dark"] .camp-date-when,
  [data-theme="dark"] .camp-loc-header { color:#9fe0b4; }
  [data-theme="dark"] .camps-hub .hero h1 small { color:#86b896; }
  [data-theme="dark"] .camp-reset-btn { color:#fb923c; }
  [data-theme="dark"] .camp-near-btn { background:#173a24; border-color:#2f7a4a; color:#c8f0d5; }
  [data-theme="dark"] .camp-near-btn:hover { background:#5fd08e; border-color:#5fd08e; color:#0c1a10; }
  [data-theme="dark"] .camp-near-info { color:#5fd08e; }
  [data-theme="dark"] .camp-date-list li,
  [data-theme="dark"] .camp-panel details,
  [data-theme="dark"] .camp-foot { border-top-color:#2a3a2f; }
  [data-theme="dark"] .camp-select, [data-theme="dark"] .camp-age-select { background-color:#1b2720; }
  [data-theme="dark"] .camp-select:hover, [data-theme="dark"] .camp-age-select:hover { background-color:#213028; border-color:#5fd08e; }
  [data-theme="dark"] .camp-card:hover { border-color:#3f6a4c; box-shadow:0 3px 10px rgba(0,0,0,.3); }
  [data-theme="dark"] .camp-where a { color:#c8e6d0; border-bottom-color:#4f6d58; }
  [data-theme="dark"] .camp-save { background:#1b2720; border-color:#35503d; }
  [data-theme="dark"] .camp-season.y2027 { background:#173a24; color:#b9ecc9; }
  [data-theme="dark"] .camp-badge-day { background:#3a2d10; color:#f2cf8a; border-color:#5a4520; }
  [data-theme="dark"] .camp-badge-overnight { background:#2a2145; color:#d4c8ff; border-color:#43367a; }
  [data-theme="dark"] .camp-dist-badge { background:#173a24; color:#b9ecc9; border-color:#2f7a4a; }
  [data-theme="dark"] .camp-loc-header { border-bottom-color:#2a3a2f; }
  [data-theme="dark"] .camp-loc-header .count { color:#c8e6d0; background:#22332a; }
  [data-theme="dark"] .camp-saved-bar { background:#173a24; }
  [data-theme="dark"] .camp-view-toggle { background:#1b2720; }
  [data-theme="dark"] .camp-map-toolbar { background:#121a14; }
  [data-theme="dark"] .camp-card:hover { background:#1b2720; }
  [data-theme="dark"] .camp-near-btn.active { background:#5fd08e; border-color:#5fd08e; color:#0c1a10; }
"""

# Markets: designed light (kraft paper, brick red). Dark = market-at-night.
STYLE_CSS["markets"] = """
  [data-theme="dark"] .markets-hub {
    --bg:#17120f; --card:#211a16; --card-hover:#28201b; --fg:#f1e7de; --muted:#b5a596; --accent:#f07a5f; --border:#3a2e26;
  }
  [data-theme="dark"] .markets-hub header { background:#1a1411 !important; }
  [data-theme="dark"] .markets-hub .logo { color:#f1e7de !important; }
  [data-theme="dark"] .markets-hub .hub-nav a.active,
  [data-theme="dark"] .mk-view-btn.active { color:#1a0f0b; }
  [data-theme="dark"] .markets-hub .hero { background:#211a16; box-shadow:0 10px 30px rgba(0,0,0,.4); }
  [data-theme="dark"] .mk-hero-art { filter:brightness(.8); }
  [data-theme="dark"] .markets-hub .hero h1 { color:#ffb49f; }
  [data-theme="dark"] .markets-hub .hero h1 small { color:#e0a878; }
  [data-theme="dark"] .mk-stat, [data-theme="dark"] .mk-kind { background:#3a2418; color:#ffcfae; border-color:#5a3a26; }
  [data-theme="dark"] .mk-select, [data-theme="dark"] .mk-near-btn { background-color:#28201b; box-shadow:none; }
  [data-theme="dark"] .mk-view-toggle { background:#2b221c; }
  [data-theme="dark"] .mk-near-info, [data-theme="dark"] .mk-span { color:#7fd3a3; }
  [data-theme="dark"] .mk-map-wrap { background:#211a16; box-shadow:none; }
  [data-theme="dark"] .mk-map-toolbar { background:#1a1411; }
  [data-theme="dark"] .markets-hub .hub-day { color:#f1e7de; border-bottom-color:#3a2e26; }
  [data-theme="dark"] .mk-count { background:#2b221c; }
  [data-theme="dark"] .markets-hub .mk-card { background:#211a16; box-shadow:none; }
  [data-theme="dark"] .markets-hub .mk-card:hover { border-color:#5a4636; box-shadow:0 3px 10px rgba(0,0,0,.35); }
  [data-theme="dark"] .mk-hours { color:#ff9a80; }
  [data-theme="dark"] .markets-hub .mk-card .hub-title a { color:#f1e7de; }
  [data-theme="dark"] .mk-k-farmers, [data-theme="dark"] .mk-dist-badge { background:#1b3326; color:#a6e3bf; border-color:#2f5a40; }
  [data-theme="dark"] .mk-k-holiday { background:#3d1c16; color:#ffb4a3; }
  [data-theme="dark"] .mk-k-flea { background:#2c2240; color:#d4c3f2; }
  [data-theme="dark"] .mk-k-craft { background:#3a2d10; color:#f2cf8a; }
  [data-theme="dark"] .mk-k-festival { background:#182b40; color:#a9cdf0; }
  [data-theme="dark"] .markets-hub .badge-free { background:#173a24; color:#b9ecc9; border-color:#3f9b62; }
  [data-theme="dark"] .markets-hub .badge-price { background:#2b221c; color:#d6c6b8; border-color:#4a3b30; }
  [data-theme="dark"] .markets-hub .hub-venue-link { color:#e0cfc1; border-bottom-color:#6a5646; }
  @media (max-width: 680px) { [data-theme="dark"] .mk-time-col { border-bottom-color:#3a2e26; } }
"""

# DJ & EDM: designed dark (neon club). Light = daylight rave: white surfaces, the neon deepened so it
# reads on white. The hero art stays a dark stage.
STYLE_CSS["edm"] = """
  [data-theme="light"] .edm-hub {
    --bg:#f4f6fb; --card:#ffffff; --card-hover:#f2f5fb; --fg:#0f1424; --muted:#556079;
    --cyan:#0891b2; --pink:#db2777; --purple:#7c3aed; --lime:#059669; --yellow:#a16207;
    --border:rgba(8,145,178,0.22);
  }
  [data-theme="light"] .edm-hub header { background:rgba(255,255,255,.92) !important; }
  [data-theme="light"] .edm-hub .logo { color:#0f1424 !important; }
  [data-theme="light"] .edm-hub .logo span { text-shadow:none; }
  [data-theme="light"] .edm-hub .edm-nav a.active { color:#fff; box-shadow:0 2px 10px rgba(8,145,178,.35); }
  [data-theme="light"] .edm-hub .hero { background:#ffffff; box-shadow:0 10px 30px rgba(15,20,36,.10); }
  [data-theme="light"] .edm-hub .hero h1 { background:linear-gradient(135deg, #0f1424 30%, var(--cyan) 75%, var(--pink) 100%);
    -webkit-background-clip:text; background-clip:text; }
  [data-theme="light"] .edm-hub .hero h1 small { text-shadow:none; }
  [data-theme="light"] .edm-stat { background:rgba(8,145,178,.08); color:#0e5a70; box-shadow:none; }
  [data-theme="light"] .edm-hub .cta-btn { color:#fff; box-shadow:0 4px 14px rgba(8,145,178,.35); }
  [data-theme="light"] .edm-sidebar { background:#ffffff; box-shadow:0 4px 16px rgba(15,20,36,.06); }
  [data-theme="light"] .edm-sidebar-title, [data-theme="light"] .edm-hub .hub-day,
  [data-theme="light"] .edm-card-title a { color:#0f1424; }
  [data-theme="light"] .edm-reset-btn:hover { text-shadow:none; }
  [data-theme="light"] .edm-select { background-color:#f6f8fc; color:#0f1424;
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' fill='none' stroke='%230891b2' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M1 1l4 4 4-4'/%3E%3C/svg%3E"); }
  [data-theme="light"] .edm-select:hover, [data-theme="light"] .edm-select:focus { box-shadow:0 0 0 3px rgba(8,145,178,.15); }
  [data-theme="light"] .edm-city-head { color:#0f1424; }
  [data-theme="light"] .edm-c-cambridge, [data-theme="light"] .edm-c-boston { text-shadow:none; }
  [data-theme="light"] .edm-city-head .count { background:rgba(15,20,36,.06); }
  [data-theme="light"] .hub-card.edm-card { border-bottom-color:rgba(15,20,36,.08); }
  [data-theme="light"] .hub-card.edm-card:hover { background:rgba(8,145,178,.05); }
  [data-theme="light"] .edm-card-neigh { background:rgba(15,20,36,.06); }
  [data-theme="light"] .edm-card-venue { color:#556079; }
  [data-theme="light"] .edm-venue-link { color:#334060; }
  [data-theme="light"] .edm-card-footer { border-top-color:rgba(15,20,36,.08); }
  [data-theme="light"] .edm-ticket-link { background:rgba(8,145,178,.08); color:#0e5a70; }
  [data-theme="light"] .edm-ticket-link:hover { color:#fff; }
  [data-theme="light"] .edm-hub .badge-free { background:rgba(5,150,105,.10); color:#047857; border-color:#059669; }
  [data-theme="light"] .edm-hub .badge-price { background:rgba(15,20,36,.06); }
"""
