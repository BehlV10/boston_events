// Headless-Chrome end-to-end check of following (follow_pages.py).
//   node tests/browser/follow_page.mjs <chrome> <site root url> <cdp_port> <venue slug> <second slug> <area slug> [screenshot folder] [more, for the pictures]
// Follows a venue and a neighborhood from their pages, reads /feed/, opens a listing's panel, moves the list with a link,
// and follows a venue that has since been renamed. With a folder, saves pictures of each step at phone and computer width.
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";

const [,, chromePath, root, port, venue, second, area, shots, extra] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/follow-page-${port}`, "--no-first-run",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 110000);

let targets;
for (let i = 0; i < 80 && !targets; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); }
}
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
const pending = new Map(), pageErrors = [];
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params?.exceptionDetails?.exception?.description || d.params?.exceptionDetails?.text || "error");
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, userGesture: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", expression: expression.slice(0, 200), pageErrors }, 1);
  return r.result.value;
};
const size = (width, height, mobile) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: shots ? 2 : 1, mobile });
const go = async path => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: root + path }); await sleep(1500); };
const shot = async (name, full = 0) => {
  if (!shots) return;
  await sleep(300);
  const clip = full ? { clip: { x: 0, y: 0, width: await run("innerWidth"), height: Math.min(full, await run("document.documentElement.scrollHeight")), scale: 1 }, captureBeyondViewport: true } : {};
  writeFileSync(`${shots}/${name}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png", ...clip })).result.data, "base64"));
};
const list = `Object.keys((JSON.parse(localStorage.getItem('boston_following') || '{}').p) || {})`;
const overflow = `document.documentElement.scrollWidth - innerWidth`;

await send("Page.enable");
await send("Runtime.enable");
await size(1440, 900, false);
const out = {};
await go(`venues/${venue}/`);
await shot("desktop-venue-before");
out.venue = await run(`(async () => { const b = document.querySelector('.fol[data-fol]'), was = b.textContent; b.click(); await new Promise(r => setTimeout(r, 200));
  return { was, now: b.textContent, pill: document.querySelector('.my-venues-pill').textContent, toast: document.querySelector('.fol-toast').textContent }; })()`);
await shot("desktop-venue");
await go(`neighborhoods/${area}/`);
out.panel = await run(`(async () => { document.querySelector('.fol[data-fol]').click();
  const li = [...document.querySelectorAll('#hood-list .ev')].find(x => x.querySelector('.ev-v a[href*="venues/${second}/"]'));
  li.querySelector('h3 a').click(); await new Promise(r => setTimeout(r, 700));
  const b = document.querySelector('dialog.ev-panel[open] .fol'), text = b && b.textContent; if (b) b.click(); return { text, now: b && b.textContent }; })()`);
await shot("desktop-panel");
out.saved = await run(list);
if (extra) { await go(`feed/#add=${extra}`); await run("document.getElementById('mv-import-yes').click()"); await sleep(900); }
await go("feed/");
out.mine = await run(`({ lede: document.getElementById('mv-lede').textContent, serif: [...document.querySelectorAll('#mv-lede .hn')].map(e => e.textContent), photos: Math.max(...[...document.querySelectorAll('#mv-list .day')].map(d => [...d.querySelectorAll('.ev-img')].filter(e => e.offsetParent).length)), sub: document.getElementById('fv-count').textContent + ' from ' + document.getElementById('mv-sub').textContent, rows: document.querySelectorAll('#mv-list .ev').length,
  places: [...document.querySelectorAll('#fv-list [data-only] b')].map(e => e.firstChild.textContent), link: document.getElementById('mv-link').value.split('#')[1], overflow: ${overflow} })`);
await shot("desktop", 1500);
out.mypanel = await run(`(async () => { document.querySelector('#mv-list .ev h3 a').click(); await new Promise(r => setTimeout(r, 500));
  const d = document.querySelector('dialog.ev-panel[open]'), t = d && d.querySelector('.fol') ? d.querySelector('.fol').textContent : ''; if (d) d.close(); return t; })()`);

// Drag the map: it moves and nothing is picked, a click then follows an area and slides to it at the same zoom, and Re-center puts it back
const mouse = (type, x, y, buttons = 1) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
const at = `document.getElementById('mv-pan').getAttribute('transform')`;
const offCenter = slug => run(`(() => { const m = document.querySelector('#mv-map svg').getBoundingClientRect(), rs = [...document.querySelectorAll('#mv-map path[data-only="a:${slug}"]')].map(e => e.getBoundingClientRect());
  const l = Math.min(...rs.map(r => r.left)), r = Math.max(...rs.map(r => r.right)), t = Math.min(...rs.map(r => r.top)), b = Math.max(...rs.map(r => r.bottom));
  return Math.hypot((l + r) / 2 - m.left - m.width / 2, (t + b) / 2 - m.top - m.height / 2); })()`);
const mid = await run(`(() => { scrollTo(0, 0); const r = document.querySelector('#mv-map svg').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
out.drag = { before: await run(at) };
await mouse("mousePressed", ...mid);
for (let i = 1; i <= 10; i++) await mouse("mouseMoved", mid[0] + i * 15, mid[1] + i * 5);
await mouse("mouseReleased", mid[0] + 150, mid[1] + 50, 0); await sleep(200);
Object.assign(out.drag, await run(`({ after: ${at}, saved: ${list}, path: location.pathname, button: !document.getElementById('mv-recenter').hidden, names: document.querySelectorAll('#mv-names text').length })`));
await shot("desktop-dragged");
const spot = await run(`(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect();
  for (let x = r.left + 20; x < r.right - 20; x += 9) for (let y = r.top + 60; y < r.bottom - 20; y += 9) { const a = document.elementFromPoint(x, y)?.closest('[data-map-add]'); if (a) return [x, y, 'a:' + a.getAttribute('data-map-add')]; } })()`);
await mouse("mousePressed", spot[0], spot[1]); await mouse("mouseReleased", spot[0], spot[1], 0); await sleep(700);
Object.assign(out.drag, { spot: spot[2], picked: await run(list), off: await offCenter(spot[2].slice(2)) });
await shot("desktop-dragged-picked");
// It's in the middle now. A drag that starts on it moves the map and keeps it; a second click takes it off, with an Undo, and doesn't narrow the list to it
await mouse("mousePressed", ...mid); for (let i = 1; i <= 5; i++) await mouse("mouseMoved", mid[0] - i * 8, mid[1]); for (let i = 4; i >= 0; i--) await mouse("mouseMoved", mid[0] - i * 8, mid[1]);
await mouse("mouseReleased", ...mid, 0); await sleep(200);
out.drag.held = await run(list);
const inside = await run(`(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect();
  for (let x = r.left + 60; x < r.right - 20; x += 5) for (let y = r.top + 20; y < r.bottom - 20; y += 5) if (document.elementFromPoint(x, y)?.closest('[data-map-drop="${spot[2]}"]')) return [x, y]; })()`);
await mouse("mousePressed", ...inside); await mouse("mouseReleased", ...inside, 0); await sleep(400);
out.drag.again = await run(`({ saved: ${list}, toast: [...document.querySelectorAll('.fol-toast')].pop().textContent, narrowed: document.querySelectorAll('#fv-list [data-only^="a:"][aria-pressed="true"]').length })`);
await run("document.getElementById('mv-recenter').click()"); await sleep(200);
out.drag.recentered = await run(at);

// The same list on a phone that has nothing saved yet
await run("localStorage.clear()");
await size(390, 844, true);
await go("feed/");
out.empty = await run(`({ shown: document.getElementById('mv').classList.contains('is-empty'), offers: document.querySelectorAll('#mv-sugs .fol').length, hoods: document.querySelectorAll('[data-hood]').length, areas: document.querySelectorAll('#mv-map [data-map-add]').length, overflow: ${overflow} })`);
const finger = (type, x, y) => send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
await send("Emulation.setTouchEmulationEnabled", { enabled: true });
const swipe = async (dx, dy) => { const [x, y, y0] = await run(`(() => { const m = document.querySelector('#mv-map svg'); m.scrollIntoView({ block: 'center' }); const r = m.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, scrollY]; })()`);
  await finger("touchStart", x, y); for (let i = 1; i <= 10; i++) { await finger("touchMove", x + dx * i / 10, y + dy * i / 10); await sleep(16); } await finger("touchEnd"); await sleep(400); return run(`({ at: ${at}, y: scrollY - ${y0} })`); };
out.touch = { side: await swipe(100, 10), up: await swipe(0, -100), saved: await run(list) };
await run("document.getElementById('mv-recenter').click(); document.querySelector('#mv-map svg').scrollIntoView({ block: 'center' })");
await shot("phone-empty");
// With nothing followed it opens on downtown to Davis Square, with names and nothing colored in; a tap follows, and the map slides there at the same zoom
const tap = async (x, y) => { await finger("touchStart", x, y); await finger("touchEnd"); await sleep(500); };
const cap = `document.querySelector('#mv-map .hood-map-cap span').textContent`;
out.city = await run(`({ colored: document.querySelectorAll('#mv-pan path[fill]').length, cap: ${cap}, names: document.querySelectorAll('#mv-names text').length })`);
const place = (slug, from) => run(`(() => { const r = document.querySelector('#mv-map [data-map-add="${slug}"]').getBoundingClientRect(), m = ${from ? "document.querySelector('#mv-map svg').getBoundingClientRect()" : "{ left: 0, top: 0 }"};
  return [r.left - m.left + r.width / 2, r.top - m.top + r.height / 2, r.width]; })()`);
const next = await run(`document.querySelector('#mv-map [data-map-add]:not([data-map-add="${area}"])').getAttribute('data-map-add')`);
const target = await place(area), was = await place(next, true);
await tap(target[0], target[1]); await sleep(300);
const now = await place(next, true);
Object.assign(out.city, { followed: await run(list), size: target[2], grew: now[2] / was[2], off: await offCenter(area) });
await shot("phone-zoomed-picked");
// Zoom: the buttons, then two fingers, then a trackpad pinch. What's under the fingers stays there and nothing is picked
const press = async id => { await run(`(() => { const b = document.getElementById('${id}'); b.focus(); b.click(); })()`); await sleep(100); };
const width = async () => (await place(next))[2];
out.zoom = { start: await width() };
await press("mv-in"); out.zoom.in = await width(); out.zoom.focus = await run("document.activeElement.id");
await press("mv-out"); out.zoom.out = await width();
const c = await run(`(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
const two = (type, d) => send("Input.dispatchTouchEvent", { type, touchPoints: [{ x: c[0] - d, y: c[1], id: 0 }, { x: c[0] + d, y: c[1], id: 1 }] });
const under = `document.elementFromPoint(${c[0]}, ${c[1]}).closest('[data-map-add], [data-only], svg').querySelector('title').textContent`;
out.zoom.under = await run(under);
await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: c[0] - 40, y: c[1], id: 0 }] }); await two("touchStart", 40);
for (let d = 44; d <= 80; d += 4) { await two("touchMove", d); await sleep(16); }
await finger("touchEnd"); await sleep(300);
Object.assign(out.zoom, { pinched: await width(), still: await run(under), saved: await run(list), page: await run("visualViewport.scale") });
await shot("phone-pinched");
await send("Input.dispatchMouseEvent", { type: "mouseWheel", x: c[0], y: c[1], deltaX: 0, deltaY: 50, modifiers: 2 }); await sleep(300);
out.zoom.wheel = await width();
for (let i = 0; i < 12; i++) await press("mv-out");
out.zoom.farthest = await run(`({ off: document.getElementById('mv-out').getAttribute('aria-disabled'), cap: ${cap} })`);
await shot("phone-farthest");
const far = await place(next);   // from here a tap only goes closer
await tap(far[0], far[1]);
out.zoom.closer = await run(`({ saved: ${list}, cap: ${cap} })`);
await run("localStorage.clear()");
await go(`feed/#${out.mine.link}`);
out.asked = await run(`({ title: document.getElementById('mv-import-title').textContent, saved: ${list} })`);
await shot("phone-link");
out.added = await run(`(async () => { document.getElementById('mv-import-yes').click(); await new Promise(r => setTimeout(r, 900)); return { saved: ${list}, hash: location.hash, overflow: ${overflow} }; })()`);
await run(`document.querySelectorAll('.fol-toast').forEach(e => e.remove())`);
await shot("phone", 1700);

// Hide a venue from a listing's panel: it goes from the followed neighborhood too, Undo brings it back, and a link carries it
const state = `({ saved: ${list}, hidden: Object.keys(JSON.parse(localStorage.getItem('boston_following')).h || {}), rows: document.querySelectorAll('#mv-list .ev').length,
  there: [...document.querySelectorAll('#mv-list .ev-v')].filter(e => e.querySelector('a[href*="venues/${second}/"]')).length, left: document.getElementById('mv-left').hidden ? '' : document.getElementById('mv-left').textContent,
  names: [...document.querySelectorAll('#mv-hidden b')].map(e => e.textContent), overflow: ${overflow} })`;
const hide = `(async () => { [...document.querySelectorAll('#mv-list .ev')].find(x => x.querySelector('.ev-v a[href*="venues/${second}/"]')).querySelector('h3 a').click(); await new Promise(r => setTimeout(r, 500));
  document.querySelector('dialog.ev-panel[open] .fol-hide').click(); await new Promise(r => setTimeout(r, 400)); return document.querySelector('.fol-toast span').textContent; })()`;
out.hideToast = await run(hide);
out.hid = await run(state);
await run("document.querySelector('.fol-toast button').click()"); await sleep(400);
out.undone = await run(state);
await run(hide);
await run("document.querySelectorAll('.fol-toast').forEach(e => e.remove())");
await shot("phone-hidden", 2600);
await run(`(() => { const f = document.getElementById('mv-find'); f.value = 'rockwell'; f.dispatchEvent(new Event('input')); })()`); await sleep(500);
out.hits = await run("[...document.querySelectorAll('#mv-hits button')].map(e => e.textContent)");
out.hideLink = await run("document.getElementById('mv-link').value.split('#')[1]");
await run("localStorage.clear()");
await go(`feed/#${out.hideLink}`);
out.hideAsked = await run("document.getElementById('mv-import-list').textContent");
await run("document.getElementById('mv-import-yes').click()"); await sleep(900);
out.hideMoved = await run(state);
await run("document.querySelector('#mv-hidden .fol-hide').click()"); await sleep(400);
out.shownAgain = await run(state);
await run(`document.querySelectorAll('.fol-toast').forEach(e => e.remove())`);
// Suggestions: a word finds the place that has it on, and kept as an interest it leads the suggestions. The cross on a chip stops following.
await run("document.getElementById('mv-open').click()");
await run(`(() => { const f = document.getElementById('mv-find'); f.value = 'trio'; f.dispatchEvent(new Event('input')); })()`); await sleep(500);
await run("document.querySelector('#mv-hidden .fol-hide')?.click()");
out.word = await run(`({ hits: [...document.querySelectorAll('#mv-hits b')].map(e => e.textContent), why: document.querySelector('#mv-hits small').textContent })`);
await run("document.getElementById('mv-keepword').click()"); await sleep(400);
out.kept = await run(`({ picks: localStorage.getItem('boston_interests'), cards: [...document.querySelectorAll('#mv-sugs h3')].map(e => e.textContent), why: document.querySelector('#mv-sugs').textContent, overflow: ${overflow} })`);
await shot("phone-add", 2200);
await run("document.querySelector('[data-word]').click(); document.querySelector('[data-into=\"comedy\"]').click()"); await sleep(400);
out.noMatch = await run("document.getElementById('mv-sugs').textContent");
await run("document.querySelector('[data-into=\"comedy\"]').click(); document.getElementById('mv-open').click()");
// Escape: clears a search, then closes the panel; the neighborhoods menu on top of it closes on its own
const esc = async () => { for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 }); await sleep(200); };
const addPanel = () => run(`[!document.getElementById('mv-add').hidden, document.getElementById('mv-find').value, document.activeElement.id, document.getElementById('hood-menu').matches(':popover-open')]`);
out.escape = {};
await run("document.getElementById('mv-find').value = ''; document.getElementById('mv-open').click()"); await esc();
out.escape.closed = await addPanel();
await run(`(() => { document.getElementById('mv-open').click(); const f = document.getElementById('mv-find'); f.focus(); f.value = 'trio'; f.dispatchEvent(new Event('input')); })()`); await sleep(300); await esc();
out.escape.cleared = await addPanel();
await run("document.getElementById('hood-menu').showPopover()"); await esc();
out.escape.menu = await addPanel();
await esc();
out.escape.after = await addPanel();
await run(`document.querySelector('[data-drop="v:${venue}"]').click()`); await sleep(300);
out.dropped = await run(`({ saved: ${list}, toast: document.querySelector('.fol-toast span').textContent })`);
await run("document.querySelector('.fol-toast button').click()"); await sleep(300);
out.putBack = await run(list);
await run(`document.querySelectorAll('.fol-toast').forEach(e => e.remove())`);
// The Neighborhoods menu, on any page
await go(`venues/${venue}/`);
const bar = "[...document.querySelectorAll('.hub-nav-links > a, .hub-nav > a, .hub-more-btn')].filter(e => e.offsetWidth).map(e => e.textContent.replace(/[\\s\\u00a0]*▾/, ''))", opened = "document.getElementById('hood-menu').matches(':popover-open')";
out.bar = { phone: await run(bar) };   // on a phone Neighborhoods is the last of the links that scroll
await run("document.querySelector('.hub-more-btn').click()"); await sleep(200); await shot("phone-more");
await run("document.querySelector('#hub-more [data-hood-menu]').click()"); await sleep(300); out.bar.fromMore = [await run(opened), await run("document.getElementById('hub-more').matches(':popover-open')")];
await run("document.getElementById('hood-menu').hidePopover()"); await size(1280, 900, false); await sleep(200); out.bar.desktop = await run(bar);
out.bar.alike = await run(`(() => { const look = e => { const c = getComputedStyle(e); return [c.color, c.fontSize, c.fontWeight, c.fontFamily, c.padding, c.backgroundColor, c.border, c.borderRadius].join('|'); };
  return new Set([...document.querySelectorAll('.hub-nav-links > a:not(.active, .nav-hi), .hub-nav > a:not(.active)')].filter(e => e.offsetWidth).map(look)).size; })()`);
// The bar starts at its first link wherever the open page's own link is; swiped, the last highlighted link stays in view
out.bar.inView = {};
for (const [name, w, m] of [["phone", 390, true], ["desktop", 1100, false]]) {
  await size(w, 844, m); await go(`venues/${venue}/`); await sleep(300);
  out.bar.inView[name] = await run(`(() => { const bar = document.querySelector('.hub-nav-links'), start = bar.scrollLeft; bar.scrollLeft = 300;
    const n = bar.getBoundingClientRect(), all = [...bar.querySelectorAll('.nav-hi')], a = all[all.length - 1], r = a.getBoundingClientRect();
    return start === 0 && bar.scrollLeft > 0 && r.left >= n.left - 1 && r.right <= n.right && document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === a; })()`);
}
await size(1280, 900, false); await sleep(200);
const hood = await run("(() => { const b = document.querySelector('.hub-nav > .hood-menu-btn').getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()");
const hoodTap = async () => { await mouse("mousePressed", ...hood); await mouse("mouseReleased", ...hood, 0); await sleep(250); return run(opened); };
out.bar.taps = [await hoodTap(), await hoodTap(), await hoodTap()]; await run("document.getElementById('hood-menu').hidePopover()"); await size(390, 844, true); await sleep(200);
await run("document.querySelector('.hood-menu-btn').click()"); await sleep(500);
const menu = `[...document.querySelectorAll('#hood-menu section:not([hidden]) li:not([hidden]) a')].map(e => e.textContent)`;
out.menu = await run(`({ open: document.getElementById('hood-menu').matches(':popover-open'), yours: [...document.querySelectorAll('#hood-menu .yours a')].map(e => e.textContent), all: ${menu}.length, overflow: ${overflow} })`);
await run(`(() => { const f = document.querySelector('#hood-menu input'); f.value = 'charles'; f.dispatchEvent(new Event('input')); })()`);
out.found = await run(menu);
await go(`venues/${venue}/`);
await shot("phone-venue");
await go(`neighborhoods/${area}/`);
await shot("phone-area");
await go("");
out.home = await run(`(async () => { const li = [...document.querySelectorAll('.event[data-lat]')].find(x => x.offsetWidth && x.querySelector('a.venue-link[href^="venues/"]')); if (!li) return null;
  li.querySelector('.star-btn').click(); li.querySelector('.when').click(); await new Promise(r => setTimeout(r, 800));
  const d = document.querySelector('dialog.ev-panel[open]'); return { fol: d && d.querySelector('.fol') ? d.querySelector('.fol').textContent : '' }; })()`);
if (out.home) {
  await shot("phone-panel");
  out.bar = await run(`(async () => { document.querySelector('dialog.ev-panel[open]')?.close(); await new Promise(r => setTimeout(r, 300)); const b = document.getElementById('schedule-bar').getBoundingClientRect();
    return { text: document.getElementById('schedule-bar').textContent.replace(/\\s+/g, ' ').trim(), left: b.left, right: innerWidth - b.right, pill: !!document.querySelector('.my-venues-pill:not([hidden])') }; })()`);
  await shot("phone-home");
}

// A day with a lot on: all of it is listed, and "Top picks only" shortens it, also after a reload
const patch = (await send("Page.addScriptToEvaluateOnNewDocument", { source: `(() => { const f = window.fetch; window.fetch = async (...a) => { const r = await f(...a); if (!String(a[0]).includes('venues/${venue}/next.json')) return r;
  const d = await r.json(), x = d.rows[0]; d.rows = [0, 1, 2, 3, 4, 5, 6].map(i => ({ ...x, id: x.id + i, n: 'Busy ' + i, u: (x.u || '') + '#' + i, p: x.p && x.p + '?' + i, i: i % 2 ? 'https://pictures.example/' + i + '.jpg' : '' })); return new Response(JSON.stringify(d)); }; })()` })).result.identifier;
await run(`localStorage.clear(); localStorage.setItem('boston_following', JSON.stringify({ v: 1, p: { 'v:${venue}': { n: 'Busy place', t: 5 } } }))`);
const busy = `({ rows: document.querySelectorAll('#mv-list .ev').length, more: [...document.querySelectorAll('.mv-more button')].map(e => e.textContent), on: document.getElementById('mv-top').getAttribute('aria-pressed'), offered: !document.getElementById('mv-top').hidden && document.getElementById('mv-top').getBoundingClientRect().right <= innerWidth, overflow: ${overflow} })`;
await go("feed/"); out.top = { all: await run(busy) }; await shot("phone-everything");
await run("document.getElementById('mv-top').click()"); await sleep(200); out.top.short = await run(busy);
await go("feed/"); out.top.reload = await run(busy); await shot("phone-top-picks");
await run("document.getElementById('mv-top').click()"); await sleep(200); out.top.back = await run(busy);
// The names start on one line, with or without a picture. The day's best has its own shape, so it isn't counted
const lefts = `new Set([...document.querySelectorAll('#mv-list .ev:not(.lead) h3')].map(e => Math.round(e.getBoundingClientRect().left))).size`;
out.lined = { phone: await run(lefts) }; await size(1280, 900, false); await sleep(200); out.lined.desktop = await run(lefts); await shot("desktop-lined-up"); await size(390, 844, true);
await send("Page.removeScriptToEvaluateOnNewDocument", { identifier: patch });

// Followed under a name the site no longer uses
out.renamed = await run(`(async () => { const P = await (await fetch('${root}feed/places.json')).json(), v = P.v.find(x => x[0] === '${venue}');
  localStorage.setItem('boston_following', JSON.stringify({ v: 1, p: { 'v:an-old-name': { n: v[1] + ' Boston', ll: v[4], t: 5 }, 'v:closed-cafe': { n: 'Closed Cafe', ll: '40.1,-73.1', t: 6 } } })); return v[1]; })()`);
await go("feed/");
await sleep(500);
out.moved = await run(`({ saved: ${list}, note: document.getElementById('mv-note').textContent, quiet: [...document.querySelectorAll('#fv-list .quiet')].map(e => e.querySelector('b').textContent + ', ' + e.querySelector('small').textContent) })`);
await shot("phone-renamed");
done({ ...out, pageErrors });
