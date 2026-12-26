// Headless-Chrome check of /classes/ (studio_pages.py): tomorrow's classes, the filters, Near me, the studios and the phone's sheet.
//   node tests/browser/classes_page.mjs <chrome> <url> <cdp_port> <lat,lng>
import { spawn } from "node:child_process";

const [,, chromePath, url, port, at] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR || "/tmp"}/classes-page-${port}`,
  "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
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
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params?.exceptionDetails?.exception?.description || "error");
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async body => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, expression: `(async () => {
    const $ = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)], sleep = ms => new Promise(r => setTimeout(r, ms));
    const seen = s => all(s).filter(e => e.offsetParent), titles = () => seen('#sc-classes .ch-card-title').map(e => e.textContent), names = () => seen('#sc-studios .ch-card-title').map(e => e.textContent);
    const until = async f => { for (let i = 0; i < 60 && !f(); i++) await sleep(50); }, count = () => $('#ch-count').textContent;
    ${body} })()` })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", pageErrors }, 1);
  return r.result.value;
};
const open = async (width, height, hash = "") => {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 700 });
  await send("Page.navigate", { url: "about:blank" });
  await send("Page.navigate", { url: url + hash });
  for (let i = 0; i < 100; i++) {
    const r = await send("Runtime.evaluate", { returnByValue: true, expression: "document.readyState === 'complete' && !!document.getElementById('ch-count')" });
    if (r.result?.result?.value) break;
    await sleep(150);
  }
  await sleep(200);
};
await send("Page.enable");
await send("Runtime.enable");
const [latitude, longitude] = at.split(",").map(Number);
await send("Browser.grantPermissions", { origin: new URL(url).origin, permissions: ["geolocation"] });
await send("Emulation.setGeolocationOverride", { latitude, longitude, accuracy: 10 });

await open(1280, 900);
const wide = await run(`
  const o = { chips: seen('[data-day]').map(b => b.textContent).slice(0, 2) };
  $('[data-day]:nth-child(2)').click(); await until(() => titles().length);
  o.count = count(); o.shown = titles().length; o.hours = seen('#sc-classes .ch-boro-hdr').map(e => e.textContent); o.escaped = all('#sc-classes .ch-card b').length;
  $('#ch-more').click(); o.more = titles().length; o.moreLeft = !!$('#ch-more').offsetParent;
  $('.sc-kind[value=strength]').click(); o.strength = titles(); o.boxes = $('.sc-kind[value=cycling]').parentNode.textContent.trim();
  o.tags = seen('#sc-classes .ch-tag').map(e => e.textContent); o.book = $('#sc-classes .ch-cta').href;
  $('#ch-reset').click(); $('#ch-time').value = 'late'; $('#ch-time').dispatchEvent(new Event('change')); o.late = titles();
  $('#ch-reset').click(); $('#ch-search').value = 'zzz'; $('#ch-search').dispatchEvent(new Event('input')); o.none = titles().length; $('#ch-reset').click();
  $('#ch-near').click(); await until(() => $('#sc-classes .ch-dist')); o.near = $('#sc-classes .ch-dist').textContent; $('#ch-near').click(); o.nearOff = all('#sc-classes .ch-dist').length;
  $('[data-show=studios]').click(); o.hash = location.hash; o.studios = names(); o.countAll = count(); o.follow = all('#sc-studios .fol').length;
  $('#ch-search').value = o.studios[0].slice(0, 5); $('#ch-search').dispatchEvent(new Event('input')); o.found = names().length;
  o.overflow = document.documentElement.scrollWidth - innerWidth;
  return o;`);
await open(390, 844, "#studios");
const phone = await run(`
  const o = { studios: names().length > 0, times: titles().length };
  $('[data-show=times]').click(); $('[data-day]:nth-child(2)').click(); await until(() => titles().length);
  $('#ch-open-sheet').click(); o.open = $('#ch-sheet').open; $('#ch-sheet .sc-kind[value=strength]').click(); o.show = $('#ch-show').textContent; $('#ch-show').click();
  o.shut = !$('#ch-sheet').open; o.button = $('#ch-open-sheet').textContent; o.list = titles(); $('[data-off]').click(); o.off = $('#ch-open-sheet').textContent;
  $('[data-chview=map]').click(); o.map = !!$('#ch-map').offsetParent && !$('#sc-classes').offsetParent; $('[data-chview=list]').click();
  o.zoomSafe = parseFloat(getComputedStyle($('#ch-search')).fontSize) >= 16; o.overflow = document.documentElement.scrollWidth - innerWidth;
  return o;`);
done({ wide, phone, pageErrors });
