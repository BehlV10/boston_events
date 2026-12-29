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


    // ---- song_preview.py ----
    // Nights where the names in the title aren't who's playing (tributes, themed parties), and things that aren't a show
    const EV_NOT_THEM = new RegExp("\\b(?:" + [
      "karaoke", "open\\s+(?:mic|jam)", "house\\s+band", "cover\\s+band", "trivia", "bingo", "brunch", "jam\\s+session", "sing[-\\s]?along", "dance\\s+party",
      "listening\\s+(?:party|session)", "dj\\s+(?:night|set)", "silent\\s+disco", "battle\\s+of\\s+the\\s+bands", "(?:vinyl|emo|goth|theme|disco|\\d0s)\\s+(?:night|party)", "disco\\s+ball",
      "tributes?", "salutes?", "celebrat\\w+", "honou?ring", "remembering", "homage", "(?:music|songs|sounds?|life|lives|times|spirit|best|night|evening|festival)\\s+of", "performs?", "plays",
      "singing", "experience", "candlelight", "vs", "versus", "inspired\\s+by", "in\\s+the\\s+style", "sings",
      "class(?:es)?", "workshops?", "lessons?", "essentials", "fundamentals", "intro(?:duction)?\\s+to", "after\\s+effects", "photoshop", "ableton", "seminar", "lecture", "camp", "cruise",
      "exhibitions?", "murder\\s+mystery", "paint", "add[-\\s]?on", "not\\s+an?\\s+(?:event|concert)\\s+ticket",
    ].join("|") + ")\\b", "i");
    // A title or part of one made only of these isn't a name ("Live Jazz", "New Year's Eve 2026")
    const EV_PLAIN = new Set(("a an and the of in on at for to with by from this every all our your free live music jazz blues folk soul funk rock pop r b rnb hip hop house techno disco latin salsa swing bachata reggae " +
      "reggaeton classical indie metal punk country bluegrass gospel opera dance dancing fusion acoustic electronic night nights late early day days evening afternoon morning matinee weekly monthly annual " +
      "monday mondays tuesday tuesdays wednesday wednesdays thursday thursdays friday fridays saturday saturdays sunday sundays weekend january february march april may june july august september october " +
      "november december winter spring summer fall autumn holiday holidays christmas xmas hanukkah halloween thanksgiving valentines new year years nye eve happy hour hours open jam session sessions party parties " +
      "show shows showcase concert concerts recital series festival fest event events performance club lounge bar cafe piano guitar violin organ big band bands orchestra ensemble trio quartet quintet sextet duo solo " +
      "group choir chorus singer singers songwriter songwriters dj djs special guest guests friends more tba tbd tickets ticket boston cambridge somerville brookline allston brighton dorchester fenway roxbury " +
      "charlestown city love peace wave darkwave industrial magic dinner lunch drinks food art arts culture fun community family kids first last second third one two three full set sets set1 set2 late show early").split(" "));

    const evTrim = s => s.replace(/^[\s,.:;|/•*~+&"“”–—-]+|[\s,:;|/•*~+&"“”–—-]+$/g, "").replace(/\s+/g, " ");

    function evNameKey(s) {
      return String(s || "").normalize("NFKD").toLowerCase().replace(/[\u0300-\u036f'’‘`´]/g, "").replace(/[&+]/g, " and ").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    }
    const evBare = s => evNameKey(s).replace(/^the /, "");
    const evSameAct = (a, b) => !!evBare(a) && evBare(a) === evBare(b);

    const evWords = s => s.split(/\s+/).length;
    const EV_SPLIT = /\s*[,/|•+&]\s*|\s+(?:and|x|b2b)\s+/i, EV_THEIR = /\s+(?:&|\+|and)\s+(?=(?:the|his|her|their|friends)\b)/i;
    const evIsPlain = s => evNameKey(s).split(" ").every(w => EV_PLAIN.has(w) || /^\d+(?:st|nd|rd|th|pm|am|s)?$/.test(w));
    // What follows a name without being part of it
    const evTail = s => evTrim(evTrim(s).replace(/\s+(?:(?:north american|world|us|usa|farewell|reunion|album|record|ep|single|the)\s+)*(?:tour|release(?:\s+(?:show|party|concert))?|tickets?|live|in concert|residency|(?:night|day|set|vol\.?)\s*\d+.*)$/i, ""));

    // Who might be playing, most likely first. Nothing when the title doesn't say.
    function evActs(title) {
      title = String(title || "").slice(0, 300);
      if (EV_NOT_THEM.test(title)) return [];
      let s = evTrim(title.replace(/[([{][^)\]}]*[)\]}]/g, " "));
      s = s.replace(/^(?:(?:free|sold\s*out|postponed|rescheduled|new date|just added)\s*[:!–—-]+\s*)+/i, "");   // "FREE: ...", but Free Range and Free Nationals keep their names
      s = evTrim(s.replace(/^[^:]{1,60}?\b(?:presents\b\s*:?|present\s*:)\s*/i, ""));
      const out = [], seen = new Set();
      const add = (name, short) => {
        name = evTail(name).replace(/^(?:(?:very\s+)?special\s+guests?|headliner|featuring)\s+/i, "");
        const n = evBare(name);
        // One word cut out of a longer title is too often just a word: "Peace, Love & Lights" isn't the band Peace
        if (n.length < 2 || seen.has(n) || evIsPlain(name) || (short && evWords(name) < 2)) return;
        seen.add(n); out.push(name);
      };
      // "Earth, Wind & Fire" and "Panic! at the Disco" are tried whole, a long line-up only name by name
      const lineup = part => evWords(part) > 6 && EV_SPLIT.test(part);
      // "Mojo & the Mayhem" has Mojo in it, not a band called the Mayhem
      const each = part => { if (EV_SPLIT.test(part)) part.replace(EV_THEIR, "\n").split(EV_SPLIT).forEach(p => add(p.split("\n")[0], true)); };
      const m = /\s*:\s+|:$|\s+[-–—@|•]+\s+|\s+(?:w\/|at\s|with\s|feat(?:uring)?\b\.?|ft\b\.?|starring\s)\s*/i.exec(s);
      const left = m ? s.slice(0, m.index) : s, right = m ? s.slice(m.index + m[0].length) : "";
      if ((!m || (/at|with/i.test(m[0]) && evWords(s) < 6)) && !lineup(s)) add(s);
      if (m && !lineup(left)) add(left, !/\b(?:tour|album|release|residency|live|night\s+\d|solo)\b/i.test(right));
      const solo = left.replace(/\s+(?:duo|trio|quartet|quintet|sextet|septet|octet|nonet|group|band)$/i, "");
      if (solo !== left) add(solo, true);
      each(left);
      if (m && /:|w\/|with|feat|ft|starring/i.test(m[0]) && !/\b(?:party|rave|hits|bash|ball|covers?|unplugged)\b/i.test(left)) {
        const guests = right.split(/\s+[-–—@|]\s+|\s+at\s+|:\s+/)[0];
        if (!lineup(guests)) add(guests, true);
        each(guests);
      }
      return out.slice(0, 3);
    }
    function evAppleUrl(u, hosts) {
      try { const x = new URL(u); return x.protocol === 'https:' && hosts.some(h => x.hostname === h || x.hostname.endsWith('.' + h)) ? x.href : ''; } catch (_) { return ''; }
    }
    function evPickSong(results, name) {
      for (const r of results || []) {
        if (!evSameAct(r.artistName, name)) continue;
        const audio = evAppleUrl(r.previewUrl, ['apple.com']), link = evAppleUrl(r.trackViewUrl, ['apple.com']);
        if (audio && link) return { artist: r.artistName, track: r.trackName || '', audio, art: evAppleUrl(r.artworkUrl100, ['mzstatic.com', 'apple.com']), link };
      }
      return null;
    }
    function evSavedSong(s) {
      if (!s || typeof s !== 'object') return null;
      const audio = evAppleUrl(s.audio, ['apple.com']), link = evAppleUrl(s.link, ['apple.com']);
      return audio && link ? { artist: String(s.artist || ''), track: String(s.track || ''), audio, art: evAppleUrl(s.art, ['mzstatic.com', 'apple.com']), link } : null;
    }
    // Pre-resolved previews from the build (same-origin, so iPhones don't need to call itunes.apple.com/search).
    let evSaved = null;
    function evLoadSaved() {
      if (evSaved) return evSaved;
      if (typeof location === 'undefined') return Promise.resolve({});
      evSaved = fetch('/static/song_previews.json').then(r => r.ok ? r.json() : {}).catch(() => ({}));
      return evSaved;
    }
    // Only an answer is kept: after a failed try it asks again next time.
    const evSongs = new Map();
    async function evSong(title) {
      const acts = evActs(title);
      if (!acts.length) return null;
      const saved = await evLoadSaved();
      for (const name of acts) {
        const hit = evSavedSong(saved && saved[evBare(name)]);
        if (hit) return hit;
      }
      for (const name of acts) {
        const k = evBare(name);
        if (!evSongs.has(k)) {
          try {
            const r = await fetch('https://itunes.apple.com/search?' + new URLSearchParams({ term: name, media: 'music', entity: 'song', attribute: 'artistTerm', limit: '25', country: 'US' }), { referrerPolicy: 'no-referrer' });
            if (!r.ok) return null;
            evSongs.set(k, evPickSong((await r.json()).results, name));
          } catch (_) { return null; }
        }
        if (evSongs.get(k)) return evSongs.get(k);
      }
      return null;
    }


    async function evPreview(box, title, stillOpen, setAudio) {
      const slot = box.querySelector('.ev-preview'), song = slot && await evSong(title);
      if (!song || !stillOpen() || !box.open || !slot.isConnected) return;
      const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
      slot.innerHTML = `<button type="button" class="ev-pv-btn"></button>`
        + (song.art ? `<img class="ev-pv-art" src="${esc(song.art)}" alt="" referrerpolicy="no-referrer">` : '')
        + `<div class="ev-pv-meta"><b>${esc(song.track)}</b><span>${esc(song.artist)}</span><div class="ev-pv-bar" aria-hidden="true"><i></i></div></div>`
        + `<p class="ev-pv-from"><a href="${esc(song.link)}" target="_blank" rel="noopener"><img src="/static/apple-music-badge.png" width="96" height="32" alt="Listen on Apple Music"></a> <span>30-second preview provided courtesy of iTunes</span></p>`;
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

    window.eventPanel = eventPanel;
    window.evDayWord = evDayWord;
})();
