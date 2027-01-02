// Headless-Chrome check of the breakdown, Side by side and standouts on /neighborhoods/ (tests/test_neighborhood_views.py).
//   node tests/browser/neighborhood_views.mjs <chrome> <site root url> <cdp_port>
import { spawn } from "node:child_process";

const [,, chromePath, url, port] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/hood-views-${port}`, "--no-first-run",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 45000);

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
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", pageErrors }, 1);
  return r.result.value;
};
await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
// Wait for things to appear instead of a set time: a busy machine is slow
const until = async test => { for (let i = 0; i < 150; i++) { if (await run(`!!(${test})`)) return; await sleep(100); } done({ error: "never happened: " + test, pageErrors }, 1); };
const visit = async (path, ready) => {
  await run("window.leaving = true"); await send("Page.navigate", { url: url + path });
  await until(`!window.leaving && document.readyState === "complete" && document.querySelector(${JSON.stringify(ready || (path.includes("+") ? ".pulse-key" : "#hood-list .ev"))})`);
};

const click = async sel => {
  await until(`document.querySelector(${JSON.stringify(sel)})`);
  await run(`document.querySelector(${JSON.stringify(sel)}).dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }))`); await sleep(250);
};
const state = () => run(`({
  titles: [...document.querySelectorAll('#hood-list .ev:not([hidden]) h3')].map(e => e.textContent),
  columns: [...document.querySelectorAll('.split-col')].map(c => ({ head: c.querySelector('.split-col-head').textContent, days: c.querySelectorAll('.day:not([hidden]) > h2').length,
    titles: [...c.querySelectorAll('.ev:not([hidden]) h3')].map(e => e.textContent) })),
  count: document.getElementById('hood-count').textContent, empty: !document.getElementById('hood-empty').hidden,
  keys: [...document.querySelectorAll('.pulse-key')].map(k => k.textContent), split: document.querySelector('.split-toggle .active')?.textContent,
  swatches: [...document.querySelectorAll('.pulse-key[data-focus]:not([data-focus=""]):not([data-focus=border]) .pulse-swatch')].map(e => e.style.background),
  map: document.getElementById('hood-hero-map').hidden ? '' : document.querySelector('.hood-map-cap').textContent,
  standouts: document.getElementById('hood-standouts')?.hidden ? [] : [...document.querySelectorAll('.st-card:not([hidden]) h3')].map(e => e.textContent) })`);
// Text on every selected chip against its background
const contrast = () => run(`(() => {
  const lum = c => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  return Math.min(...[...document.querySelectorAll('.chip.near[aria-pressed="true"]')].map(e => { const s = getComputedStyle(e), a = lum(s.color), b = lum(s.backgroundColor); return (Math.max(a, b) + .05) / (Math.min(a, b) + .05); })); })()`);

const out = { pageErrors };
await visit("neighborhoods/davis-square+jamaica-plain+porter/");
await click('.pulse-key[data-focus="porter-square"]'); out.focusShared = await state();
await click('.pulse-key[data-focus="jamaica-plain"]'); out.focused = await state();
await click('#mix-picks .chip[data-slug="jamaica-plain"]'); out.removedFocused = await state();
await click('[data-split="1"]'); out.split = await state();
await click('#mix-picks .chip'); await click('#mix-picks .chip'); out.none = await state();

await visit("neighborhoods/jamaica-plain+porter/");
const pin = () => run("document.querySelector('#hood-hero-map circle')?.getAttribute('cx')");
await click('.pulse-key[data-focus="jamaica-plain"]'); await click('.pulse-key[data-focus="jamaica-plain"]');
const search = async q => { await run(`(() => { const f = document.getElementById('hood-find'); f.value = ${JSON.stringify(q)}; f.dispatchEvent(new Event('input')); })()`); await sleep(200); return pin(); };
out.pins = [await search("screening"), await search("bowery")];

await visit("neighborhoods/harvard-square+central-square+allston+jamaica-plain+fenway/");
out.dark = await contrast();
await click('#hub-theme-toggle'); out.light = await contrast();
await visit("neighborhoods/davis-square+theater-district/"); out.sameLine = await state();

await visit("neighborhoods/davis-square/"); out.standouts = await state();
await click('.chip.f[data-k="cat"]'); out.standoutsFiltered = await state();
await visit("neighborhoods/davis-square/?with=porter-square#reddit", ".split-toggle");
await until("document.querySelector('.ev-pick')");
const post = async () => { await run("(() => { const s = document.getElementById('rd-count'); s.value = s.max; s.dispatchEvent(new Event('input')); })()"); return run("document.getElementById('rd-body').value"); };
out.redditUnified = await post();
await click('[data-split="1"]'); await until("document.querySelector('.split-col .ev-pick')");
out.redditSplit = await post();
out.shared = await run(`(() => { const x = [...document.querySelectorAll('.ev')].filter(e => e.querySelector('h3').textContent === "Webster Show 0").map(e => e.querySelector('.ev-pick'));
  x[0].click(); return x.map(e => e.checked); })()`);
await visit("neighborhoods/", ".dp-card");
await run("(() => { const f = document.getElementById('v-find'); f.value = 'jamaica'; f.dispatchEvent(new Event('input')); })()"); await sleep(300);
out.directory = await run("[...document.querySelectorAll('.dp-card')].filter(e => e.offsetParent).map(e => e.getAttribute('href'))");
await visit("neighborhoods/davis-square+porter/#reddit", ".split-toggle");
await until("document.querySelector('.ev-pick')");
out.redditMix = { title: await run("document.getElementById('rd-title').value"), body: await post() };
await visit("neighborhoods/greater-boston/#reddit");
await until("document.querySelector('.ev-pick')");
out.redditRegion = { title: await run("document.getElementById('rd-title').value"), body: await post() };
// What's around on the map: a click adds it, with a chip of its own if the page has none
const around = `(() => { const m = document.getElementById('hood-hero-map'); return { adds: [...m.querySelectorAll('[data-map-add]')].map(e => e.getAttribute('data-map-add')), names: [...m.querySelectorAll('.ctx-name')].map(e => e.textContent),
  on: [...document.querySelectorAll('.chip.near[aria-pressed="true"]')].map(e => e.getAttribute('data-slug')), at: location.pathname }; })()`;
const tap = s => run(`document.querySelector('[data-map-add="${s}"]').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))`);
await visit("neighborhoods/davis-square/", "[data-map-add]");
out.mapBefore = await run(around);
await run(`document.querySelectorAll('.chip.near[data-slug="porter-square"]').forEach(e => e.remove())`);
await tap("porter-square"); await until("document.querySelector('[data-map-area]')");
out.mapAdded = await run(around);
await click('.chip.near[data-slug="porter-square"]'); await sleep(300);
out.mapRemoved = await run(around);
await visit("neighborhoods/mix/?with=davis-square", "[data-map-add]");
await tap("porter-square"); await until("document.querySelector('[data-map-area]')");
out.mapMix = await run(around);
// A second click takes an area off again: on a mix, beside the page's own area, and that area itself
await click('[data-map-area="porter-square"]'); await sleep(300);
out.mapMixOff = await run(around);
await visit("neighborhoods/davis-square/", "[data-map-add]");
await tap("porter-square"); await until("document.querySelector('[data-map-area]')");
out.mapHint = await run("document.querySelector('.hood-map-cap').textContent");
await click('[data-map-area="porter-square"]'); await sleep(300);
out.mapOff = await run(around);
await tap("porter-square"); await until("document.querySelector('[data-map-area]')");
await run("window.leaving = true"); await click('[data-map-area="davis-square"]');
await until("!window.leaving && document.readyState === 'complete' && location.pathname.endsWith('/porter-square/')");
// Following from the preview: one neighborhood, then both at once
const fol = `(() => { const shown = [...document.querySelectorAll('.hood-follow .fol')].filter(e => e.offsetParent).map(e => e.textContent);
  return { shown, saved: Object.keys((JSON.parse(localStorage.getItem('boston_following') || '{}').p) || {}).sort() }; })()`;
await visit("neighborhoods/davis-square/", ".hood-follow .fol[data-fol]:not([hidden])");
await click(".hood-follow .fol[data-fol]"); await sleep(200);
out.folOne = await run(fol);
await visit("neighborhoods/mix/?with=davis-square,porter-square", "#hood-follow-all:not([hidden])");
out.folBefore = await run(fol);
await click("#hood-follow-all"); await sleep(200);
out.folBoth = await run(fol);
await click("#hood-follow-all"); await sleep(200);
out.folNone = await run(fol);
await click(".fol-toast button"); await sleep(200);
out.folUndo = await run(fol);
// Taking a followed one off the page says it's still followed
await click('#mix-picks .chip[data-slug="porter-square"]'); await sleep(200);
out.folOff = { said: await run("document.querySelector('.fol-toast span').textContent"), saved: (await run(fol)).saved };
await click(".fol-toast button"); await sleep(200);
out.folOffThen = (await run(fol)).saved;
// Standouts for combined neighborhoods: some from each, following the filters, and the page's own again once it is alone
const cards = `(() => { const s = document.getElementById('hood-standouts'); return s.hidden ? [] : [...s.querySelectorAll('.st-card:not([hidden])')].map(e => [e.querySelector('h3').textContent, e.querySelector('.st-area')?.textContent || '']); })()`;
await visit("neighborhoods/davis-square/?with=porter-square", ".st-area");
out.comboCards = await run(cards);
await click('.chip.f[data-k="day"][data-v="today"]'); await sleep(200);
out.comboCardsToday = await run(cards);
await click('.chip.near[data-slug="porter-square"]'); await click('.chip.f[data-k="day"][data-v="week"]'); await sleep(300);
out.aloneCards = await run(cards);
await visit("neighborhoods/mix/?with=davis-square,porter-square", ".st-area");
out.mixCards = await run(cards);
// On a phone nothing in the page is cut off at the right, and the first event isn't far down
await send("Emulation.setDeviceMetricsOverride", { width: 375, height: 812, deviceScaleFactor: 1, mobile: true });
out.phone = {};
for (const path of ["neighborhoods/davis-square/", "neighborhoods/davis-square+porter/", "neighborhoods/mix/"]) {
  await visit(path, path.endsWith("mix/") ? "#mix-start:not([hidden])" : "#hood-list .ev");
  out.phone[path] = await run(`(() => { const inRow = e => e.closest('[data-fade], .st-grid, svg') !== null;
    return { cut: [...document.querySelectorAll('#hood *')].filter(e => e.offsetParent && !inRow(e.parentElement) && e.getBoundingClientRect().right > innerWidth + 1).map(e => e.className || e.tagName).slice(0, 5),
      first: Math.round((document.querySelector('#hood-list .ev:not([hidden])')?.getBoundingClientRect().top || 0) + scrollY) }; })()`);
}
done(out);
