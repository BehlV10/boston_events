// Headless-Chrome end-to-end check of /edm/ (dance_hub.py).
//   node tests/browser/dance_page.mjs <chrome> <url> <cdp_port>
// Loads shows.json over HTTP, then tries search, genre, free, late, month, venue and reset, at computer and phone width.
import { spawn } from "node:child_process";

const [,, chromePath, url, port] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/dance-page-${port}`, "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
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
await send("Page.navigate", { url });
await sleep(2000);

const wide = await run(`(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms)), $ = id => document.getElementById(id);
  const titles = () => [...document.querySelectorAll('#dp-list .dp-row h4')].map(e => e.textContent.trim());
  const click = async sel => { document.querySelector(sel).click(); await sleep(120); return titles(); };
  const genre = label => [...document.querySelectorAll('[data-genre]')].find(b => b.textContent.startsWith(label));
  const out = { initial: titles(), count: $('dp-count').textContent };
  out.lateBox = $('dp-late').hidden ? '' : $('dp-late').textContent;
  $('dp-q').value = 'phoenix'; $('dp-q').dispatchEvent(new Event('input')); await sleep(300);
  out.search = titles(); out.hash = location.hash;
  out.reset = await click('#dp-reset');
  genre('Techno').click(); await sleep(120); out.techno = titles();
  await click('#dp-reset');
  out.free = await click('[data-flag="free"]'); await click('#dp-reset');
  out.late = await click('[data-flag="late"]'); await click('#dp-reset');
  out.venue = await click('#dp-list .dp-venue'); await click('#dp-reset');
  await click('.dp-views [data-view="month"]');
  const days = [...document.querySelectorAll('.dp-cal button:not([disabled])')];
  out.monthDays = days.length; days[0].click(); await sleep(150);
  out.day = titles(); out.view = $('dp').dataset.view;
  await click('#dp-reset');
  document.querySelector('#dp-list .dp-row .dp-main').click(); await sleep(400);
  const panel = document.querySelector('dialog[open], .ev-panel:not([hidden]), [role="dialog"]:not([hidden])');
  out.panel = panel ? panel.textContent.replace(/\\s+/g, ' ').slice(0, 400) : '';
  out.overflow = document.documentElement.scrollWidth - innerWidth;
  return out;
})()`);

await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await send("Page.navigate", { url: url + "?phone=1#view=map" });
await sleep(2000);
const phone = await run(`(() => {
  const shown = sel => { const e = document.querySelector(sel); return !!(e && e.offsetWidth); };
  const wide = [...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.dp-chips, .ch-carousel, .leaflet-container')).slice(0, 5).map(e => e.className || e.tagName);
  return { map: shown('#dp-map'), list: shown('#dp-list'), overflow: document.documentElement.scrollWidth - innerWidth, wide, view: document.getElementById('dp').dataset.view, pins: document.querySelectorAll('.dp-pin').length, leaflet: typeof L !== 'undefined' };
})()`);
done({ wide, phone, pageErrors });
