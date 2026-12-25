// Adds one to an event's anonymous daily total when a visitor opens its details panel or follows a link to
// the organizer's site. Sends the event's name, which page it was on and the site the link goes to: no
// cookies, no IDs, nothing kept in the browser. See click-counter/ in the nyc_events repo and /privacy/.
// Each page load also adds one to the day's page-view total, with the kind of site the visitor came from
// (Reddit, Google, another page here...) and phone or desktop: the visit count that ad blockers can't hide.
(function () {
  var sent = {}, panelEvent = '';
  function slug(text) {
    return ((String(text || '').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2018\u2019]/g, '').match(/[a-z0-9]+/g)) || []).join('-').slice(0, 80).replace(/-+$/, '');
  }
  function here() {
    var parts = location.pathname.split('/').filter(function (p) { return p && !/\.html$/.test(p); });
    if (parts[0] === 'e') return 'event-page';
    if (/\+|%2b/i.test(parts[1])) return 'neighborhoods/mix';   // any neighborhoods together: /neighborhoods/davis+union/
    return parts.slice(0, 2).join('/').toLowerCase().replace(/[^a-z0-9\/-]/g, '') || 'home';
  }
  function count(kind, event, host) {
    var key = kind + event;
    if (!event || sent[key]) return;   // once per event and page view
    sent[key] = 1;
    try { navigator.sendBeacon('/api/tally', JSON.stringify({ k: kind, e: event, p: here(), h: host || '' })); } catch (_) {}
  }
  document.addEventListener('ev-open', function (e) {
    var d = e.detail || {};
    panelEvent = d.slug || slug(d.title);
    count('open', panelEvent);
  });
  // The event a link in a list is for: the row's or card's title, else the link's own words, else whatever the row
  // puts in bold, else the title of the card around the row (a film's showtimes). "Get tickets", "Tue, Dec 22" and
  // "7:15pm" say nothing about which event it was.
  var VAGUE = /^((get|buy|book|free|see|view|more|open|visit|official|reserve)-)?(tickets?|rsvp|details?|info|website|site|register|event-page|listing|link|here|sign-up|reserve)(-|$)|^(mon|tue|wed|thu|fri|sat|sun)[a-z]*-[a-z]{3,9}-\d|^\d+(-\d+)?(-?[ap]m)?$/;
  function listed(a) {
    var row = a.closest('li, article, tr'), card = a.closest('article'), text = slug(a.textContent);
    function first(box, what) { var el = box && box.querySelector(what); return el ? slug(el.textContent) : ''; }
    var TITLE = '[class*="title"], h2, h3, h4';
    return first(row, TITLE) || (VAGUE.test(text) ? '' : text) || first(row, 'b, strong') || first(card, TITLE) || text;
  }
  function follow(e) {
    if (e.type === 'auxclick' && e.button !== 1) return;   // a middle click opens the link, a right click doesn't
    if (/^\/(privacy|terms|support|newsletter)\//.test(location.pathname)) return;   // no events there
    var a = e.target.closest && e.target.closest('a[href^="http"]');
    if (!a || a.closest('header, footer, nav, .venue-link, .leaflet-control')) return;
    var host = a.hostname.replace(/^www\./, '').toLowerCase();
    if (host === location.hostname.replace(/^www\./, '')) return;
    if (/(^|\.)(openstreetmap\.org|leafletjs\.com)$/.test(host) || /^((maps|calendar)\.)?google\.com$|^maps\.app\.goo\.gl$|^maps\.apple\.com$/.test(host)) return;   // maps, directions, calendars
    var page = location.pathname.match(/^\/e\/([a-z0-9-]+)\/(?:index\.html)?$/), card = a.closest('[data-e]');
    count('link', a.closest('.ev-panel') ? panelEvent : page ? page[1] : card ? card.getAttribute('data-e') : listed(a), host);
  }
  // Capture phase: some lists stop the click from bubbling. A click the page turns into a panel isn't a visit
  // to the organizer, so look again once the page has handled it.
  function later(e) { setTimeout(function () { if (!e.defaultPrevented) follow(e); }, 0); }
  document.addEventListener('click', later, true);
  document.addEventListener('auxclick', later, true);
  // The page view: which kind of site sent the visitor, read from the referring site's name only.
  var SOURCES = [['reddit', /(^|\.)reddit\.com$|^com\.reddit\./], ['google', /(^|\.)google\.[a-z.]+$|^com\.google\./],
    ['bing', /(^|\.)bing\.com$/], ['duckduckgo', /(^|\.)duckduckgo\.com$/], ['chatgpt', /(^|\.)(chatgpt\.com|openai\.com)$/],
    ['perplexity', /(^|\.)perplexity\.ai$/], ['facebook', /(^|\.)(facebook\.com|fb\.com)$/], ['instagram', /(^|\.)instagram\.com$/],
    ['newsletter', /(^|\.)(hubspot|hubspotlinks|hs-sites|hubspotemail)\.(com|net)$/]];
  function source() {
    var from = '';
    try { from = new URL(document.referrer).hostname.replace(/^www\./, '').toLowerCase(); } catch (_) {}
    if (!from) return 'direct';
    if (from === location.hostname.replace(/^www\./, '').toLowerCase()) return 'internal';
    for (var i = 0; i < SOURCES.length; i++) if (SOURCES[i][1].test(from)) return SOURCES[i][0];
    return 'other';
  }
  try {
    navigator.sendBeacon('/api/tally', JSON.stringify({ k: 'view', e: source(), p: here(),
      d: /Mobi|Android|iPhone|iPod/i.test(navigator.userAgent || '') ? 'phone' : 'desktop' }));
  } catch (_) {}
})();
