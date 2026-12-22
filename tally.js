// Adds one to an event's anonymous daily total when a visitor opens its details panel or follows a link to
// the organizer's site. Sends the event's name, which page it was on and the site the link goes to: no
// cookies, no IDs, nothing kept in the browser. See click-counter/ in the nyc_events repo and /privacy/.
(function () {
  var sent = {}, panelEvent = '';
  function slug(text) {
    return ((String(text || '').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2018\u2019]/g, '').match(/[a-z0-9]+/g)) || []).join('-').slice(0, 80).replace(/-+$/, '');
  }
  function here() {
    var parts = location.pathname.split('/').filter(function (p) { return p && !/\.html$/.test(p); });
    if (parts[0] === 'e') return 'event-page';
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
  function follow(e) {
    if (e.type === 'auxclick' && e.button !== 1) return;   // a middle click opens the link, a right click doesn't
    var a = e.target.closest && e.target.closest('a[href^="http"]');
    if (!a || a.closest('header, footer, nav, .venue-link, .leaflet-control')) return;
    var host = a.hostname.replace(/^www\./, '').toLowerCase();
    if (host === location.hostname.replace(/^www\./, '')) return;
    if (/(^|\.)(openstreetmap\.org|leafletjs\.com)$/.test(host) || /^((maps|calendar)\.)?google\.com$|^maps\.app\.goo\.gl$|^maps\.apple\.com$/.test(host)) return;   // maps, directions, calendars
    var text = slug(a.textContent), box = a.closest('li, article, tr');
    if (box && (!text || /^(get|buy|book|free|see|view|more|open|visit|official|reserve)?-?(ticket|rsvp|detail|info|website|site|register|event-page|listing|link|now|here|sign-up|reserve)/.test(text))) {
      text = slug((box.querySelector('h2, h3, h4, b, strong') || a).textContent);   // a "Get tickets" button: use the row's title
    }
    var page = location.pathname.match(/^\/e\/([a-z0-9-]+)\/(?:index\.html)?$/), card = a.closest('[data-e]');
    count('link', a.closest('.ev-panel') ? panelEvent : page ? page[1] : card ? card.getAttribute('data-e') : text, host);
  }
  // Capture phase: some lists stop the click from bubbling. A click the page turns into a panel isn't a visit
  // to the organizer, so look again once the page has handled it.
  function later(e) { setTimeout(function () { if (!e.defaultPrevented) follow(e); }, 0); }
  document.addEventListener('click', later, true);
  document.addEventListener('auxclick', later, true);
})();
