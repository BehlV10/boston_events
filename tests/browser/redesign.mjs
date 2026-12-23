// Headless-Chrome check of /redesign/ (redesign.py): node tests/browser/redesign.mjs <chrome> <url> <cdp_port>
// Prints what a visitor would see in A and B, on a phone and a computer, as JSON.
import { spawn } from "node:child_process";
const [,, chromePath, url, port] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/redesign-${port}`, "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 60000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
const pending = new Map(), errors = [];
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result?.result?.value;
const until = async expression => { for (let i = 0; i < 60; i++) { if (await run(expression)) return true; await sleep(150); } return false; };
await send("Page.enable"); await send("Runtime.enable");
const open = async (query, ready) => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: url + query }); await until(`document.readyState === 'complete' && ${ready || "!!document.querySelector('.day:not(.empty) h2 .count')"}`); };
const nap = 'await new Promise(r => setTimeout(r, 400))';
const out = { errors };
const size = phone => send("Emulation.setDeviceMetricsOverride", { width: phone ? 390 : 1440, height: phone ? 844 : 900, deviceScaleFactor: 1, mobile: phone });
await size(true); await open("");
out.phoneThemes = await run("!!document.querySelector('#hub-more .theme-toggle-wrap') && !document.querySelector('.banner .theme-toggle-wrap')");
await size(false); await sleep(400);
out.wideThemes = await run("!!document.querySelector('.banner .theme-toggle-wrap') && !document.querySelector('#hub-more .theme-toggle-wrap')");
await open("?v=b");
out.hours = await run("document.querySelectorAll('.hour .event').length");
await run("document.getElementById('btn-view-list').click()");
out.category = await run("[location.search, location.hash, document.querySelectorAll('.hour').length]");
await send("Page.reload"); await sleep(300); await until("document.readyState === 'complete' && !!document.querySelector('.day:not(.empty) h2 .count')");
out.categoryAfterReload = await run("document.querySelectorAll('.hour').length");
await open("?v=b&fresh=1");
out.near = await run(`(async () => {
  navigator.geolocation.getCurrentPosition = ok => ok({ coords: { latitude: 42.3736, longitude: -71.1097, accuracy: 10 } });
  document.getElementById('cl-nearest').click(); ${nap};
  return [document.querySelectorAll('.near-me-stream .hour').length, document.querySelectorAll('.near-events-list .event').length];
})()`);
out.backToHours = await run(`(async () => { document.getElementById('btn-by-time').click(); ${nap}; return [document.querySelectorAll('.hour .event').length > 0, document.querySelectorAll('.near-events-list').length]; })()`);
await open("?a=1");
out.aByHour = await run(`(async () => { document.getElementById('btn-by-time').click(); ${nap}; return [document.querySelectorAll('.hour .event').length, document.querySelector('[data-menu="view"] .cl-label').textContent]; })()`);
out.nearKinds = await run(`(async () => {
  navigator.geolocation.getCurrentPosition = ok => ok({ coords: { latitude: 40.7295, longitude: -73.9965, accuracy: 10 } });
  document.getElementById('btn-near-me').click(); ${nap};
  return Array.from(document.querySelectorAll('.near-events-list .kind')).filter(k => k.offsetHeight && k.textContent.trim()).length;
})()`);
// Area buttons: any mix on and off, "All" clears the picks (area_pick.py)
await open("?area=1");
out.areas = await run(`(async () => {
  const chip = q => document.querySelector(q), lit = () => Array.from(document.querySelectorAll('.loc-chip.active'), c => c.dataset.city).join('+');
  const shown = () => Array.from(document.querySelectorAll('.event')).filter(e => e.offsetHeight).map(e => e.dataset.city).sort().join('+');
  const tap = async q => { chip(q).click(); ${nap}; };
  const [a, b] = chip('.loc-chip[data-city="manhattan"]') ? ['manhattan', 'brooklyn'] : ['cambridge', 'somerville'], got = {};
  const city = c => '.loc-chip[data-city="' + c + '"]', short = t => t.split(a).join('A').split(b).join('B');
  await tap(city(a)); got.one = [lit(), document.querySelectorAll('.sub-chip.active').length];
  await tap(city(b)); got.two = [lit(), new Set(shown().split('+')).size];
  const hood = Array.from(document.querySelectorAll('.event')).find(e => e.dataset.city === a).dataset.subarea;
  await tap('.sub-chip[data-subarea="' + hood + '"]');
  got.hood = [lit(), Array.from(document.querySelectorAll('.event')).filter(e => e.offsetHeight && e.dataset.city === a).every(e => e.dataset.subarea === hood), shown().includes(b),
    chip('.sub-chip[data-city="' + a + '"][data-subarea="all"]').classList.contains('active'), chip('.sub-chip[data-city="' + b + '"][data-subarea="all"]').classList.contains('active')];
  const hash = new URLSearchParams(location.hash.slice(1)); got.link = [hash.get('city').split(',').length, hash.get('sub') === hood];
  await tap('.sub-chip[data-city="' + a + '"][data-subarea="all"]'); got.hoodOff = [lit(), new URLSearchParams(location.hash.slice(1)).has('sub')];
  await tap(city('all')); got.all = [lit(), document.querySelectorAll('.sub-chip').length];
  await tap(city(a)); await tap(city(a)); got.lastOff = lit();
  for (const c of Array.from(document.querySelectorAll('.loc-chip'), x => x.dataset.city).filter(c => c !== 'all' && c !== 'other')) await tap(city(c));
  got.every = lit();
  return JSON.parse(short(JSON.stringify(got)));
})()`);
done(out);
