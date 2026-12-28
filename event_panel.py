"""The event details panel: a tap on a listing opens it beside the list (a sheet on phones) with the ticket link
first, then save, calendar, share, the map and directions. The home page (ux_home.py) and the neighborhood pages
(neighborhood_pages.py) both use this copy.

JS is plain functions, so it can sit inside the home page's script or be served as its own file (script()).
eventPanel(host) wires the panel up; the page tells it how its cards look:
  card           selector of a card               root()          address of the site's front page
  link(li)       the card's title link            opens(li, el)   a click on el opens the panel, not the link
  ready(li)      false for a card without details  key(li)        finds the card again after a redraw
  sameDay(iso)   the cards showing on that day    at(li)          {epoch, lat, lng}, 0 when not known
  info(li)       {title, url, iso, when, epoch, endEpoch, lat, lng, venue, price, paid, cal, slug, sharePage, pic, about,
                 altHTML, whereHTML, noteHTML, hosts, cat}   hosts: [[slug, name]] of who's putting it on (hosts.py), if known
  dayWord(iso, epoch)   "Tonight"                 saved(li), save(li)   the card's own star
"""

import song_preview

CSS = r"""
  .ev-panel { position:fixed; inset:0 0 0 auto; width:min(460px, 100vw); height:100dvh; max-width:none; max-height:none; margin:0; padding:0; border:0; border-left:1px solid var(--border); background:var(--card); color:var(--fg); overflow-y:auto; overscroll-behavior:contain; font-size:15px; line-height:1.55; }
  .ev-panel, .ev-panel * { box-sizing:border-box; }
  .ev-panel::backdrop { background:rgba(5,7,12,.55); }
  .ev-panel[open] { animation:ev-in .18s ease-out; }
  @keyframes ev-in { from { transform:translateX(40px); opacity:0; } }
  @media (prefers-reduced-motion:reduce) { .ev-panel[open] { animation:none; } }
  .ev-top { position:sticky; top:0; height:0; z-index:2; }
  .ev-close { position:absolute; top:12px; right:12px; width:44px; height:44px; border-radius:50%; border:0; background:rgba(12,14,20,.72); color:#fff; font-size:17px; cursor:pointer; }
  .ev-pic { height:230px; background:var(--border); overflow:hidden; }
  .ev-top + .ev-body h2 { padding-right:52px; min-height:40px; }
  .ev-pic img { width:100%; height:100%; object-fit:cover; display:block; }
  .ev-body { padding:20px 20px 32px; }
  .ev-panel h2 { margin:0 0 6px; font-size:22px; line-height:1.25; outline:0; overflow-wrap:anywhere; }
  .ev-panel h3 { margin:22px 0 8px; font-size:14px; color:var(--muted); }
  .ev-panel p { margin:0 0 4px; }
  .ev-panel .ev-alt { color:var(--muted); font-size:14px; }
  .ev-panel .ev-alt a { color:inherit; }
  .ev-panel .venue-link, .ev-panel .ev-dir a { color:var(--accent); font-size:inherit; }
  .ev-panel .subarea-tag { font-size:inherit; color:var(--muted); }
  .ev-acts, .ev-cal { display:flex; flex-wrap:wrap; gap:8px; margin:16px 0 8px; }
  .ev-cal { margin:0 0 8px; }
  .ev-cal[hidden] { display:none; }
  .ev-acts button, .ev-cal button, .ev-go { display:inline-flex; align-items:center; justify-content:center; min-height:46px; padding:0 15px; border:1px solid var(--border); border-radius:10px; background:none; color:var(--fg); font:inherit; font-weight:600; cursor:pointer; text-decoration:none; }
  .ev-acts button, .ev-cal button { flex:1 1 auto; }
  .ev-acts button:hover, .ev-cal button:hover { border-color:var(--accent); }
  .ev-go { flex:1 0 100%; background:var(--accent); border-color:var(--accent); color:#0c0e14; }
  [data-theme="light"] .ev-go { color:#fff; }
  .ev-panel .ev-src { font-size:13px; color:var(--muted); margin-bottom:14px; }
  .ev-panel .ev-about { margin-top:12px; overflow-wrap:anywhere; }
  .ev-map { width:100%; height:180px; border-radius:10px; overflow:hidden; background:var(--bg); isolation:isolate; }
  .ev-pin { background:none; border:0; filter:drop-shadow(0 2px 3px rgba(0,0,0,.45)); }
  .ev-panel .ev-dir { margin-top:8px; }
  html:not([data-theme="light"]) .ev-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  .ev-near { list-style:none; margin:0; padding:0; }
  .ev-near li + li { border-top:1px solid var(--border); }
  .ev-near button { display:block; width:100%; min-height:44px; padding:10px 0; border:0; background:none; color:var(--fg); font:inherit; text-align:left; cursor:pointer; }
  .ev-near button:hover b { color:var(--accent); }
  .ev-near span { display:block; font-size:13px; color:var(--muted); }
  @media (max-width:860px) {
    .ev-panel { inset:auto 0 0; width:100%; height:auto; max-height:90dvh; border:0; border-radius:16px 16px 0 0; }
    .ev-pic { height:170px; }
    .ev-body { padding-bottom:calc(28px + env(safe-area-inset-bottom, 0px)); }
    @keyframes ev-in { from { transform:translateY(60px); opacity:0; } }
  }
"""

# Phones: swiping the sheet down from its top closes it. On its own because Boston's home page has its own panel code.
SWIPE_CSS = r"""
  @media (max-width:860px) {
    .ev-top::before { content:""; position:absolute; top:8px; left:50%; width:40px; height:5px; margin-left:-20px; border-radius:3px; background:rgba(150,156,170,.9); box-shadow:0 0 0 1px rgba(0,0,0,.18); }
  }
"""

SWIPE_JS = r"""
    // Swipe down to close, when the sheet is scrolled to its top. Otherwise the finger scrolls as usual.
    function evSwipeClose(box) {
      let y0 = 0, x0 = 0, t0 = 0, dy = 0, state = '';   // '': not ours, 'wait': finger down, 'drag': following it
      const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
      function settle(y, then) {
        state = '';
        box.style.transition = calm() ? 'none' : 'transform .18s ease-out';
        box.style.transform = y ? `translateY(${y}px)` : '';
        setTimeout(() => { box.style.transition = ''; if (then) then(); }, calm() ? 0 : 180);
      }
      box.addEventListener('touchstart', e => {
        if (state === 'drag') { settle(0); return; }   // a second finger
        const t = e.touches[0];
        state = e.touches.length === 1 && box.scrollTop <= 0 && matchMedia('(max-width:860px)').matches ? 'wait' : '';
        x0 = t.clientX; y0 = t.clientY; t0 = e.timeStamp; dy = 0;
      }, { passive: true });
      box.addEventListener('touchmove', e => {
        if (!state) return;
        const t = e.touches[0], down = t.clientY - y0;
        if (state === 'wait') {
          if (!down && t.clientX === x0) return;
          if (down <= Math.abs(t.clientX - x0) || !e.cancelable) { state = ''; return; }
          state = 'drag';
        }
        e.preventDefault();
        dy = Math.max(0, down);
        box.style.transform = `translateY(${dy}px)`;
      }, { passive: false });
      box.addEventListener('touchend', e => {
        if (state !== 'drag') { state = ''; return; }
        const quick = dy > 40 && dy / Math.max(1, e.timeStamp - t0) > .3;
        if (dy > 110 || quick) settle(box.offsetHeight, () => box.close()); else settle(0);
      });
      box.addEventListener('touchcancel', () => { if (state === 'drag') settle(0); state = ''; });
      box.addEventListener('close', () => { box.style.transform = box.style.transition = ''; });
    }

"""

PREVIEW_CSS = r"""
  .ev-preview { display:flex; flex-wrap:wrap; align-items:center; gap:10px; padding:10px 12px; margin:0 0 14px; border:1px solid var(--border); border-radius:12px; background:var(--bg); }
  .ev-preview[hidden] { display:none; }
  .ev-pv-btn { flex:0 0 44px; height:44px; padding:0; border:0; border-radius:50%; background:var(--accent); color:#0c0e14; font-size:14px; cursor:pointer; }
  [data-theme="light"] .ev-pv-btn { color:#fff; }
  .ev-pv-art { flex:0 0 44px; width:44px; height:44px; border-radius:6px; object-fit:cover; background:var(--border); }
  .ev-pv-meta { flex:1 1 0; min-width:0; }
  .ev-pv-meta b, .ev-pv-meta span { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:14px; line-height:1.4; }
  .ev-pv-meta span { font-size:13px; color:var(--muted); }
  .ev-pv-bar { height:3px; margin-top:6px; border-radius:2px; background:var(--border); overflow:hidden; }
  .ev-pv-bar i { display:block; height:100%; width:0; background:var(--accent); }
  .ev-panel .ev-pv-from { flex:1 0 100%; display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; margin:0; font-size:12px; color:var(--muted); }
  .ev-pv-from a { display:inline-flex; align-items:center; min-height:32px; color:var(--accent); font-size:13px; font-weight:600; }
  .ev-pv-from img { display:block; width:auto; height:32px; }
"""

PREVIEW_JS = (song_preview.JS + r"""
    async function evPreview(box, title, stillOpen, setAudio) {
      const slot = box.querySelector('.ev-preview'), song = slot && await evSong(title);
      if (!song || !stillOpen() || !box.open || !slot.isConnected) return;
      const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
      slot.innerHTML = `<button type="button" class="ev-pv-btn"></button>`
        + (song.art ? `<img class="ev-pv-art" src="${esc(song.art)}" alt="" referrerpolicy="no-referrer">` : '')
        + `<div class="ev-pv-meta"><b>${esc(song.track)}</b><span>${esc(song.artist)}</span><div class="ev-pv-bar" aria-hidden="true"><i></i></div></div>`
        + `<p class="ev-pv-from"><a href="${esc(song.link)}" target="_blank" rel="noopener">__APPLE__</a> <span>30-second preview provided courtesy of iTunes</span></p>`;
      const btn = slot.querySelector('.ev-pv-btn'), bar = slot.querySelector('.ev-pv-bar i');
      // The button follows the player, which a phone's own controls or a call can stop too
      const show = on => { btn.textContent = on ? '❚❚' : '▶\uFE0E'; btn.setAttribute('aria-label', `${on ? 'Pause' : 'Play'} 30-second preview of ${song.track} by ${song.artist}`); };
      show(false);
      slot.hidden = false;
      let mine = null;
      btn.addEventListener('click', () => {
        if (!mine) {
          const a = mine = new Audio(song.audio);
          setAudio(a);
          a.addEventListener('play', () => show(true));
          a.addEventListener('pause', () => show(false));
          a.addEventListener('timeupdate', () => { if (a.duration) bar.style.width = `${Math.min(100, a.currentTime / a.duration * 100)}%`; });
          a.addEventListener('ended', () => { show(false); bar.style.width = '0'; });
          a.addEventListener('error', () => { show(false); mine = null; });   // the next tap tries again
        }
        if (mine.paused) mine.play().catch(() => show(false)); else mine.pause();
      });
    }

""").replace("__APPLE__", song_preview.LINK)

CSS += SWIPE_CSS + PREVIEW_CSS

JS = SWIPE_JS + PREVIEW_JS + r"""
    // ---- event_panel.py ----
    // The hour in the city (0-23), wherever the visitor is
    function evHour(ms, tz) { return +new Date(ms).toLocaleString('en-US', { timeZone: tz, hour: 'numeric', hourCycle: 'h23' }); }
    function evDayWord(iso, epoch, today, tz) {
      if (!iso || iso === 'tba') return '';
      if (iso === today) return epoch && evHour(epoch * 1000, tz) >= 17 ? 'Tonight' : 'Today';
      const noon = new Date(iso + 'T12:00:00Z');
      if (noon - new Date(today + 'T12:00:00Z') === 864e5) return 'Tomorrow';
      return noon.toLocaleDateString('en-US', { timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric' });
    }
    function evMiles(a, b) {
      const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos((a.lat + b.lat) / 2 * r), y = (b.lat - a.lat) * r;
      return Math.hypot(x, y) * 3959;
    }
    function evCalUTC(d) { return d.toISOString().slice(0, 19).replace(/[-:]/g, '') + 'Z'; }
    function evFileName(text) {
      return ((String(text || '').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g, '').match(/[a-z0-9]+/g)) || []).join('-').slice(0, 60);
    }
    function evCalTimes(ev) {
      if (ev.epoch) return { start: evCalUTC(new Date(ev.epoch * 1000)), end: evCalUTC(new Date((ev.endEpoch || ev.epoch + 7200) * 1000)) };
      if (!ev.iso || ev.iso === 'tba') return null;
      const next = new Date(Date.parse(ev.iso + 'T12:00:00Z') + 864e5).toISOString().slice(0, 10);
      return { allDay: true, start: ev.iso.replace(/-/g, ''), end: next.replace(/-/g, '') };
    }
    function evIcsText(ev, t) {
      const text = s => String(s || '').replace(/\\/g, '\\\\').replace(/\r?\n/g, ' ').replace(/([,;])/g, '\\$1'), kind = t.allDay ? ';VALUE=DATE' : '';
      return ['BEGIN:VCALENDAR', 'VERSION:2.0', `PRODID:-//${location.hostname || 'events'}//EN`, 'BEGIN:VEVENT',
        `UID:${t.start}-${evFileName(ev.title)}@${location.hostname || 'events'}`, `DTSTAMP:${evCalUTC(new Date())}`,
        `DTSTART${kind}:${t.start}`, `DTEND${kind}:${t.end}`,
        `SUMMARY:${text(ev.title)}`, `LOCATION:${text(ev.venue)}`, `DESCRIPTION:${text(ev.url)}`, ...(ev.url ? [`URL:${String(ev.url).replace(/\s/g, '')}`] : []),
        'END:VEVENT', 'END:VCALENDAR', ''].join('\r\n');
    }
    // kind: 'google' opens Google Calendar, anything else downloads an .ics file
    function evAddToCal(kind, ev) {
      const t = evCalTimes(ev), enc = encodeURIComponent;
      if (!t) return;
      if (kind === 'google') {
        window.open(`https://calendar.google.com/calendar/render?action=TEMPLATE&text=${enc(ev.title)}&dates=${t.start}/${t.end}&details=${enc(ev.url)}&location=${enc(ev.venue)}`, '_blank', 'noopener');
        return;
      }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([evIcsText(ev, t)], { type: 'text/calendar;charset=utf-8' }));
      a.download = `${evFileName(ev.title) || 'event'}.ics`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    }

    // A small map with a pin that stays bright in dark mode (only the streets are darkened). Leaflet loads when a panel first needs it.
    let evLeaflet = null, evMapOn = null;
    function evLoadLeaflet() {
      if (window.L && L.map) return Promise.resolve();
      const base = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';
      const add = (tag, set) => new Promise((ok, no) => { const el = Object.assign(document.createElement(tag), set); el.onload = ok; el.onerror = no; document.head.appendChild(el); });
      if (!evLeaflet) evLeaflet = Promise.all([add('link', { rel: 'stylesheet', href: base + '.css' }), add('script', { src: base + '.js' })]);
      evLeaflet.catch(() => { evLeaflet = null; });
      return evLeaflet;
    }
    function evDropMap() { if (evMapOn) { evMapOn.remove(); evMapOn = null; } }
    async function evDrawMap(el, lat, lng) {
      evDropMap();
      if (!el) return;
      try { await evLoadLeaflet(); } catch (_) { el.remove(); return; }
      if (!el.isConnected) return;
      evDropMap();
      const touch = matchMedia('(pointer: coarse)').matches;   // a finger on the map scrolls the panel; two fingers zoom it
      evMapOn = L.map(el, { scrollWheelZoom: false, dragging: !touch }).setView([lat, lng], 15);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(evMapOn);
      L.marker([lat, lng], { keyboard: false, interactive: false, icon: L.divIcon({ className: 'ev-pin', iconSize: [34, 44], iconAnchor: [17, 43],
        html: '<svg viewBox="0 0 34 44" width="34" height="44" aria-hidden="true"><path d="M17 42C17 42 31 26 31 16A14 14 0 0 0 3 16C3 26 17 42 17 42Z" fill="#e5322d" stroke="#fff" stroke-width="2.5"/><circle cx="17" cy="16" r="5" fill="#fff"/></svg>' }) }).addTo(evMapOn);
    }

    // The ticket link comes first. Cmd/Ctrl-click and middle-click still go straight to the event's own site.
    function eventPanel(host) {
      const box = document.createElement('dialog');
      box.className = 'ev-panel';
      box.setAttribute('aria-labelledby', 'ev-panel-title');
      document.body.appendChild(box);
      const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
      const page = slug => new URL(`e/${slug}/`, host.root()).href;
      let card = null, key = '', near = [], pushed = false, audio = null;
      function stopAudio() {
        if (!audio) return;
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
        audio = null;
      }
      // The list can be redrawn while the panel is open, so find the card again by its key.
      const current = () => card && card.isConnected ? card : Array.from(document.querySelectorAll(host.card)).find(li => host.key(li) === key) || card;

      // Up to three others within a mile and a half that start within three hours of this one.
      function nearby(ev) {
        if (!ev.lat || !ev.epoch || !ev.iso || ev.iso === 'tba') return [];
        const seen = new Set([ev.title.toLowerCase()]), now = Date.now() / 1000, out = [];
        const close = Array.from(host.sameDay(ev.iso)).map(li => ({ li, at: host.at(li) }))
          .filter(x => x.at.lat && x.at.epoch && Math.abs(x.at.epoch - ev.epoch) <= 10800 && x.at.epoch > now - 1800)
          .map(x => ({ li: x.li, mi: evMiles(ev, x.at) })).filter(x => x.mi <= 1.5).sort((a, b) => a.mi - b.mi);
        for (const x of close) {
          const info = host.info(x.li), name = info.title.toLowerCase();
          if (seen.has(name)) continue;
          seen.add(name);
          out.push({ li: x.li, mi: x.mi, info });
          if (out.length === 3) break;
        }
        return out;
      }
      function open(li) {
        stopAudio();
        const ev = host.info(li), word = host.dayWord(ev.iso, ev.epoch);
        let site = '';
        try { site = new URL(ev.url).hostname.replace(/^www\./, ''); } catch (_) {}
        card = li; key = host.key(li); near = nearby(ev);
        box.innerHTML = `<div class="ev-top"><button type="button" class="ev-close" aria-label="Close">✕</button></div>
        ${ev.slug && ev.pic ? '<div class="ev-pic"></div>' : ''}
        <div class="ev-body">
          <h2 id="ev-panel-title" tabindex="-1">${esc(ev.title)}</h2>
          <p class="ev-when"><b>${esc([word, ev.when].filter(Boolean).join(', '))}</b>${ev.price ? ` · ${esc(ev.price)}` : ''}</p>
          ${ev.altHTML ? `<p class="ev-alt">${ev.altHTML.replace(/^\s*also\s/, 'Also ')}</p>` : ''}
          <p class="ev-where">${ev.whereHTML}</p>
          ${(ev.hosts || []).map(h => `<p class="ev-host" data-h="${esc(JSON.stringify(h))}">Hosted by ${esc(h[1])}</p>`).join('')}
          <div class="ev-acts">
            ${ev.url ? `<a class="ev-go" href="${esc(ev.url)}" target="_blank" rel="noopener">${ev.paid ? 'Get tickets' : 'Go to event page'} →</a>` : ''}
            <button type="button" data-act="save"></button>
            ${ev.cal ? '<button type="button" data-act="cal" aria-expanded="false">Calendar</button>' : ''}
            <button type="button" data-act="share">Share</button>
          </div>
          <div class="ev-cal" hidden><button type="button" data-cal="google">Google Calendar</button><button type="button" data-cal="ics">Apple or Outlook</button></div>
          ${site ? `<p class="ev-src">From ${esc(site)}. Check there before you go: times and prices can change.</p>` : ''}
          ${ev.cat === 'music' ? '<div class="ev-preview" hidden></div>' : ''}
          ${ev.noteHTML || ''}
          <p class="ev-about">${esc(ev.about)}</p>
          ${ev.lat ? `<h3>Where</h3><div class="ev-map" role="group" aria-label="Map with a pin at the venue"></div>
            <p class="ev-dir"><a href="https://www.google.com/maps/dir/?api=1&amp;destination=${encodeURIComponent(ev.venue ? ev.venue + ' ' : '')}${ev.lat.toFixed(5)}%2C${ev.lng.toFixed(5)}" target="_blank" rel="noopener">Directions →</a></p>` : ''}
          ${near.length ? `<h3>Also nearby ${word === 'Tonight' ? 'tonight' : 'around then'}</h3><ul class="ev-near">${near.map((x, i) => `<li><button type="button" data-near="${i}"><b>${esc(x.info.title)}</b><span>${esc([x.info.when, x.info.venue, x.mi < .05 ? 'same spot' : x.mi.toFixed(1) + ' mi'].filter(Boolean).join(' · '))}</span></button></li>`).join('')}</ul>` : ''}
        </div>`;
        box.querySelectorAll('.venue-map-jump').forEach(x => x.remove());
        paint();
        if (!box.open) {
          box.showModal();
          history.pushState(history.state, '');   // the phone's Back button closes the panel
          pushed = true;
        }
        box.scrollTop = 0;
        evDrawMap(box.querySelector('.ev-map'), ev.lat, ev.lng);
        box.querySelector('#ev-panel-title').focus({ preventScroll: true });
        document.dispatchEvent(new CustomEvent('ev-open', { detail: { slug: ev.slug, title: ev.title } }));   // counted by tally.js
        if (ev.slug) more(ev.slug, key);
        if (ev.cat === 'music') { const forKey = key; evPreview(box, ev.title, () => forKey === key, a => { audio = a; }); }
      }
      // The picture and the full description come from the event's own page, fetched only when it's opened.
      async function more(slug, forKey) {
        const pic = box.querySelector('.ev-pic');
        let doc = null;
        try {
          const r = await fetch(page(slug));
          if (r.ok) doc = new DOMParser().parseFromString(await r.text(), 'text/html');
        } catch (_) {}
        if (forKey !== key || !box.open) return;
        const hero = doc && doc.querySelector('.ev-hero'), about = doc && doc.querySelector('.about');
        if (pic && !hero) pic.remove();
        if (pic && hero) {
          const img = new Image();
          img.alt = ''; img.referrerPolicy = 'no-referrer';
          img.onerror = () => pic.remove();
          img.onload = () => { if (img.naturalWidth < 400) pic.remove(); };   // a thumbnail, blurry at this size
          img.src = hero.getAttribute('src');
          pic.appendChild(img);
        }
        const text = box.querySelector('.ev-about');
        if (about && about.textContent.length > text.textContent.length) text.textContent = about.textContent;
      }
      function paint() {
        const b = box.querySelector('[data-act="save"]'), on = host.saved(current());
        b.textContent = on ? '★ Saved' : '☆ Save';
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
      async function share(btn) {
        const ev = host.info(current()), own = ev.slug ? page(ev.slug) : '';
        // The organizer's own link, unless it isn't about this event (sharePage: a calendar, a search)
        const url = ev.url && !(own && ev.sharePage) ? ev.url : own || location.href;
        if (navigator.share && matchMedia('(pointer: coarse)').matches) {
          try { await navigator.share({ title: ev.title, url }); } catch (_) {}
          return;
        }
        try { await navigator.clipboard.writeText(url); } catch (_) {
          const t = document.createElement('textarea');
          t.value = url; box.appendChild(t); t.select(); document.execCommand('copy'); t.remove();
        }
        btn.textContent = 'Link copied';
        setTimeout(() => { btn.textContent = 'Share'; }, 1800);
      }
      evSwipeClose(box);
      box.addEventListener('click', e => {
        if (e.target === box || e.target.closest('.ev-close')) { box.close(); return; }
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.near) open(near[+b.dataset.near].li);
        else if (b.dataset.cal) evAddToCal(b.dataset.cal, host.info(current()));
        else if (b.dataset.act === 'share') share(b);
        else if (b.dataset.act === 'save') { host.save(current()); paint(); }
        else if (b.dataset.act === 'cal') {
          const row = box.querySelector('.ev-cal');
          row.hidden = !row.hidden;
          b.setAttribute('aria-expanded', row.hidden ? 'false' : 'true');
        }
      });
      box.addEventListener('close', () => {
        const li = current(), a = li && host.link(li);
        stopAudio(); key = ''; evDropMap(); box.replaceChildren();
        if (a) a.focus({ preventScroll: true });
        if (pushed) { pushed = false; history.back(); }
      });
      window.addEventListener('popstate', () => { if (pushed) { pushed = false; box.close(); } });
      document.addEventListener('click', e => {
        if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !e.target.closest) return;
        const li = e.target.closest(host.card);
        if (!li || box.contains(li) || !host.ready(li)) return;
        if (!host.opens(li, e.target) && (e.target.closest('a, button, input, label') || String(getSelection()))) return;
        e.preventDefault();
        open(li);
      });
      return { open };
    }

"""


def script():
    """The panel as a file of its own, for pages that load it with <script src>."""
    return "(function () {" + JS + "    window.eventPanel = eventPanel;\n    window.evDayWord = evDayWord;\n})();\n"
