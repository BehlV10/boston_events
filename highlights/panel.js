(function () {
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
      let card = null, key = '', near = [], pushed = false;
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
        key = ''; evDropMap(); box.replaceChildren();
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

    window.eventPanel = eventPanel;
    window.evDayWord = evDayWord;
})();
