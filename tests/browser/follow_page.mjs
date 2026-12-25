// Headless-Chrome end-to-end check of following (follow_pages.py).
//   node tests/browser/follow_page.mjs <chrome> <site root url> <cdp_port> <venue slug> <second slug> <area slug> [screenshot folder] [more, for the pictures]
// Follows a venue and a neighborhood from their pages, reads /my-venues/, opens a listing's panel, moves the list with a link,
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
if (extra) { await go(`my-venues/#add=${extra}`); await run("document.getElementById('mv-import-yes').click()"); await sleep(900); }
await go("my-venues/");
out.mine = await run(`({ sub: document.getElementById('mv-sub').textContent, rows: document.querySelectorAll('#mv-list .ev').length,
  places: [...document.querySelectorAll('#mv-places b')].map(e => e.textContent), link: document.getElementById('mv-link').value.split('#')[1], overflow: ${overflow} })`);
await shot("desktop", 1500);
out.mypanel = await run(`(async () => { document.querySelector('#mv-list .ev h3 a').click(); await new Promise(r => setTimeout(r, 500));
  const d = document.querySelector('dialog.ev-panel[open]'), t = d && d.querySelector('.fol') ? d.querySelector('.fol').textContent : ''; if (d) d.close(); return t; })()`);

// The same list on a phone that has nothing saved yet
await run("localStorage.clear()");
await size(390, 844, true);
await go("my-venues/");
out.empty = await run(`({ shown: !document.getElementById('mv-empty').hidden, offers: document.querySelectorAll('#mv-sugs .fol').length, hoods: document.querySelectorAll('[data-hood]').length, areas: document.querySelectorAll('#mv-map [data-map-add]').length, overflow: ${overflow} })`);
await shot("phone-empty");
await go(`my-venues/#${out.mine.link}`);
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
await go(`my-venues/#${out.hideLink}`);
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
out.kept = await run(`({ picks: localStorage.getItem('boston_interests'), cards: [...document.querySelectorAll('#mv-sugs h3')].map(e => e.textContent), why: document.querySelector('#mv-sugs .why').textContent, overflow: ${overflow} })`);
await shot("phone-add", 2200);
await run("document.querySelector('[data-word]').click(); document.querySelector('[data-into=\"comedy\"]').click()"); await sleep(400);
out.noMatch = await run("document.getElementById('mv-sugs').textContent");
await run("document.querySelector('[data-into=\"comedy\"]').click(); document.getElementById('mv-shut').click()");
await run(`document.querySelector('[data-drop="v:${venue}"]').click()`); await sleep(300);
out.dropped = await run(`({ saved: ${list}, toast: document.querySelector('.fol-toast span').textContent })`);
await run("document.querySelector('.fol-toast button').click()"); await sleep(300);
out.putBack = await run(list);
await run(`document.querySelectorAll('.fol-toast').forEach(e => e.remove())`);
// The Neighborhoods menu, on any page
await go(`venues/${venue}/`);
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

// Followed under a name the site no longer uses
out.renamed = await run(`(async () => { const P = await (await fetch('${root}my-venues/places.json')).json(), v = P.v.find(x => x[0] === '${venue}');
  localStorage.setItem('boston_following', JSON.stringify({ v: 1, p: { 'v:an-old-name': { n: v[1] + ' Boston', ll: v[4], t: 5 }, 'v:closed-cafe': { n: 'Closed Cafe', ll: '40.1,-73.1', t: 6 } } })); return v[1]; })()`);
await go("my-venues/");
await sleep(500);
out.moved = await run(`({ saved: ${list}, note: document.getElementById('mv-note').textContent, quiet: [...document.querySelectorAll('#mv-places small')].map(e => e.textContent) })`);
await shot("phone-renamed");
done({ ...out, pageErrors });
