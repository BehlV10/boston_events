// Headless-Chrome run through My Feed on a phone and a computer (follow_pages.py), with the real list-worker/worker.js behind it.
//   node tests/browser/feed_page.mjs <chrome> <folder of the built site> <http port> <cdp port> <{names: of this city}> [screenshot folder]
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import worker from "../../list-worker/worker.js";

const [,, chromePath, folder, httpPort, port, settings, shots] = process.argv, S = JSON.parse(settings);
const root = `http://127.0.0.1:${httpPort}/`, sleep = ms => new Promise(r => setTimeout(r, ms));
const db = new DatabaseSync(":memory:");
db.exec(readFileSync(new URL("../../list-worker/schema.sql", import.meta.url), "utf8"));
const env = { DB: { prepare: sql => ({ bind: (...a) => ({ first: async () => db.prepare(sql).get(...a) ?? null, run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...a).changes) } }) }) }) } };
const api = (body, headers = {}) => worker.fetch(new Request(S.origin + "/api/list", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body), headers: { "User-Agent": "Mozilla/5.0", ...headers, Origin: S.origin } }), env);
const TYPES = { html: "text/html", js: "text/javascript", json: "application/json" }, missing = [];
createServer(async (req, res) => {
  const path = req.url.split("?")[0];
  if (path === "/api/list") {
    let body = ""; for await (const c of req) body += c;
    const r = await api(body, req.headers.cookie ? { Cookie: req.headers.cookie } : {});
    res.writeHead(r.status, { "Content-Type": "application/json", "Set-Cookie": r.headers.getSetCookie() }); return res.end(await r.text());
  }
  const file = join(folder, path.endsWith("/") ? path + "index.html" : path);
  if (!existsSync(file)) { if (path.startsWith("/feed/")) missing.push(path); res.writeHead(404); return res.end(); }
  res.writeHead(200, { "Content-Type": TYPES[file.split(".").pop()] || "application/octet-stream" }); res.end(readFileSync(file));
}).listen(+httpPort, "127.0.0.1");

const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR || "/tmp"}/feed-v2-${port}`,
  "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const done = (o, code = 0) => { console.log(JSON.stringify(o)); chrome.kill(); process.exit(code); };
const out = {}, pageErrors = [], pending = new Map();
setTimeout(() => done({ error: "timeout", out, pageErrors }, 1), 80000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params.exceptionDetails.exception?.description || "error");
  if (d.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true });
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, userGesture: true, expression })).result;
  if (!r) return undefined;   // the page is on its way to another address, so it can't be asked: until() tries again
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", expression: expression.slice(0, 200), out, pageErrors }, 1);
  return r.result.value;
};
const until = async (e, what) => { for (let i = 0; i < 60; i++) { if (await run(`!!(${e})`)) return; await sleep(100); } done({ error: "never: " + (what || e), out, pageErrors }, 1); };
const go = async path => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: root + path }); await until(`document.readyState === 'complete' && window.${S.api}`); await sleep(500); };
const size = (width, height, mobile) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
const shot = async name => { if (shots) { await sleep(300); writeFileSync(`${shots}/${name}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png" })).result.data, "base64")); } };
const wipe = async () => { await go("feed/"); await run("localStorage.clear()"); await send("Network.clearBrowserCookies"); };
const click = async (sel, wait = 250) => { await run(`document.querySelector(${JSON.stringify(sel)}).click()`); await sleep(wait); };
const SAVED = `Object.keys((JSON.parse(localStorage.getItem('${S.pre}_following') || '{}').p) || {}).sort()`, KEY = `((JSON.parse(localStorage.getItem('${S.pre}_list') || '{}')).k || '')`;
const over = "document.documentElement.scrollWidth - innerWidth", rows = "document.querySelectorAll('#mv-list .ev').length", names = "[...document.querySelectorAll('#mv-list .ev h3')].map(e => e.textContent)";
const listed = "[...document.querySelectorAll('#fv-list [data-only] b')].map(e => e.firstChild.textContent)", open = "!document.getElementById('mv-add').hidden";
const online = async key => Object.keys((await (await api({ do: "open", key })).json()).list?.p || {}).sort();

await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable");
await size(390, 844, true);
// A first visit on a phone: the panel, with the map in it. It stays while places are picked, until the feed is asked for
await go("feed/"); await shot("phone-first");
out.first = await run(`({ open: ${open}, map: !!document.querySelector('#fv-slot #mv-map svg'), areas: document.querySelectorAll('#mv-map [data-map-add]').length, offers: document.querySelectorAll('#mv-sugs .fol').length, sub: document.getElementById('mv-sub').textContent, over: ${over}, genres: document.getElementById('mv-genres').hidden })`);
await click(`[data-hood="${S.area}"]`);
out.one = await run(`({ saved: ${SAVED}, open: ${open}, on: document.querySelector('[data-hood="${S.area}"]').getAttribute('aria-pressed'), button: document.getElementById('mv-open').textContent })`);
await run("(() => { const f = document.getElementById('mv-find'); f.value = 'trio'; f.dispatchEvent(new Event('input')); })()"); await until("document.querySelector('#mv-hits .fol')");
await click("#mv-hits .fol"); await run(`${S.api}.add('v:${S.venue}', 'First', '')`); await until(KEY); await sleep(1600);
await click("#mv-open", 500); await shot("phone-feed");
const key = await run(KEY);
out.feed = await run(`({ open: ${open}, saved: ${SAVED}, rows: ${rows}, chips: [...document.querySelectorAll('#fv-chips [data-only]')].length, count: document.getElementById('fv-count').textContent, over: ${over}, hash: location.hash === '#my-' + ${KEY}, path: location.pathname })`);
out.online = JSON.stringify(await online(key)) === JSON.stringify(out.feed.saved);
// The day picker: a day with something on it, a day without, and back
out.days = await run(`(async () => { const w = () => new Promise(r => setTimeout(r, 80)), d = () => [...document.querySelectorAll('#fv-when [data-when^="2"]')], all = ${rows};
  const full = d().findIndex((b, i) => i && !b.classList.contains('none')), none = d().findIndex(b => b.classList.contains('none')), day = d()[full].dataset.when; d()[full].click(); await w();
  const got = { n: d().length, day: ${rows}, only: [...document.querySelectorAll('#mv-list .day')].map(e => e.dataset.day).join() === day, on: d()[full].getAttribute('aria-pressed') };
  if (none >= 0) { d()[none].click(); await w(); got.none = !document.getElementById('mv-none').hidden && !${rows}; }
  document.querySelector('[data-when=all]').click(); await w(); got.back = ${rows} === all; return got; })()`);
// The three ways to see it: what's picked stays after a reload, and a card opens its panel like a row does
const look = async v => { await run(`(() => { const s = document.getElementById('fv-view'); s.value = '${v}'; s.dispatchEvent(new Event('change')); })()`); await sleep(200); await shot("phone-" + v);
  return run(`({ rows: ${rows}, days: document.querySelectorAll('#mv-list .day').length, tops: new Set([...document.querySelectorAll('#mv-list .ev')].map(e => Math.round(e.getBoundingClientRect().top))).size, over: ${over}, stars: document.querySelectorAll('#mv-list .ev-star').length })`); };
out.views = { cards: await look("cards") }; await go("feed/"); out.views.kept = await run("document.getElementById('mv-list').className + ' ' + document.getElementById('fv-view').value");
await click("#mv-list .ev-img", 500); out.views.panel = await run("(() => { const d = document.querySelector('dialog.ev-panel[open]'), t = d.querySelector('h2').textContent; d.close(); return t; })()");
out.views.compact = await look("compact"); out.views.list = await look("list");
// The details panel opens from a listing, with who it's by and a star
await click("#mv-list .ev h3 a", 500); out.panel = await run("(() => { const d = document.querySelector('dialog.ev-panel[open]'), t = { title: d.querySelector('h2').textContent, fol: d.querySelector('.fol').textContent }; d.close(); return t; })()");
// A star, tapped with a thumb a little off its middle: saved, still filled in after a tap elsewhere, in every view and after a reload. And taken off again
const finger = async (x, y) => { await send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] }); await send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }); await sleep(250); };
const starred = `(JSON.parse(localStorage.getItem('${S.pre}_starred_events')) || []).length`, stars = "[...document.querySelectorAll('#mv-list .ev-star[aria-pressed=true]')].map(b => b.textContent + ' ' + b.closest('.ev').querySelector('h3').textContent)";
await send("Emulation.setTouchEmulationEnabled", { enabled: true }); out.star = {};
for (const [i, v] of ["list", "cards", "compact"].entries()) {
  await look(v); const [x, y] = await run(`(() => { const b = document.querySelectorAll('#mv-list .ev-star')[${i}]; b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect(); return [r.left + 5, r.bottom - 5]; })()`);
  await finger(x, y); const opened = await run("!!document.querySelector('dialog[open]')"); await finger(4, y); await run("document.querySelector('dialog[open]')?.close()"); out.star[v] = [await run(starred), (await run(stars)).length, opened];
}
await look("list"); await go("feed/"); out.star.kept = await run(stars);
out.star.under = await run("[...document.querySelectorAll('#mv-list .ev-star')].filter(b => { const w = b.parentNode.querySelector('.fv-w').getBoundingClientRect(), r = b.getBoundingClientRect(); return Math.abs((r.top + r.bottom) / 2 - (w.top + w.bottom) / 2) > 12; }).length");
await run("[...document.querySelectorAll('#mv-list .ev-star[aria-pressed=true]')].forEach(b => b.click())"); out.star.off = [await run(starred), (await run(stars)).length]; await send("Emulation.setTouchEmulationEnabled", { enabled: false });
// The list over the page, with the map; one place by itself; and only some of what it has
await click("#fv-edit"); await shot("phone-list"); out.sheet = await run(`({ map: !!document.querySelector('#fv-home #mv-map svg') && document.getElementById('mv-map').getBoundingClientRect().width > 300, names: ${listed}, over: ${over} })`);
await click(`#fv-list [data-only="v:${S.second}"]`); await shot("phone-place");
out.place = await run(`({ shut: !document.documentElement.classList.contains('fv-open'), head: document.querySelector('#fv-place h2').textContent, rows: ${names}, over: ${over} })`);
await click("#fv-place [data-drop]"); out.dropped = await run(`({ saved: ${SAVED}, all: document.getElementById('fv-place').hidden, toast: document.querySelector('.fol-toast span').textContent })`);
await click(".fol-toast button"); out.undone = await run(`${SAVED}.length`);
await run(`${S.api}.add('v:${S.some}', 'Some', '')`); await sleep(500); await click(`#fv-chips [data-only="v:${S.some}"]`); await click("[data-kind-of=comedy]"); await shot("phone-some");
out.some = await run(`({ rows: ${names}, says: document.querySelector('#fv-list [data-only="v:${S.some}"] em').textContent })`); await click('#fv-place [data-only=""]');
await run(`${S.api}.hide('v:${S.second}', 'Second', '')`); await sleep(1600); await go("feed/");
out.hidden = await run(`({ saved: ${SAVED}, there: [...document.querySelectorAll('#mv-list .ev-v a')].filter(a => a.href.includes('/${S.second}/')).length, says: document.getElementById('fv-hid-n').textContent, back: document.querySelectorAll('#mv-hidden .fol-hide').length })`);
await run("document.querySelector('#mv-hidden .fol-hide').click()"); await sleep(1600);
// Saving and sharing: the links, a name, and what a friend sees on this page
await click("#mv-golink"); await run("(() => { const i = document.getElementById('mv-name'); i.value = 'Weekend plans'; i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); })()"); await sleep(1800); await shot("phone-share");
out.share = await run(`({ open: document.getElementById('fv-dlg').open, link: document.getElementById('mv-link').value === location.origin + '/l/#my-' + ${KEY}, see: /\\/feed\\/#see-\\w{12}$/.test(document.getElementById('mv-share').value), rss: (document.getElementById('mv-rss') || {}).value || '', named: (${S.api}.list.name()) })`);
const see = await run("document.getElementById('mv-share').value.split('#')[1]"), mine = await run(SAVED);
await click("#fv-dlg-x"); out.share.shut = !(await run("document.getElementById('fv-dlg').open"));
await wipe(); await go(`feed/#${see}`); await until(rows); await shot("phone-friend");
out.friend = await run(`({ h1: document.getElementById('mv-title').textContent, names: ${listed}.length, drops: document.querySelectorAll('[data-drop]').length, saved: ${SAVED}, add: document.getElementById('mv-open').hidden, share: document.getElementById('mv-golink').hidden })`);
await click("#mv-shared-copy", 1800); out.copied = JSON.stringify(await run(SAVED)) === JSON.stringify(mine);
await wipe(); await go(`feed/#my-${key}`); await until("!document.getElementById('mv-import').hidden"); await click("#mv-import-yes", 1500);
out.moved = await run(`({ same: ${KEY} === '${key}', saved: ${SAVED}.length, open: ${open} })`);
// On a computer: the map and the list beside the page. A drag moves the map, a click on an area follows it, a second takes it off
await size(1440, 900, false); await go("feed/"); await shot("desk-feed");
const mouse = (type, x, y, buttons = 1) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
const at = "document.getElementById('mv-pan').getAttribute('transform')";
await run("document.getElementById('mv-in').click(); document.getElementById('mv-in').click()"); await sleep(200);
const mid = await run("(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()"), was = await run(at), had = await run(SAVED);
await mouse("mousePressed", ...mid); for (let i = 1; i <= 8; i++) await mouse("mouseMoved", mid[0] + i * 6, mid[1] + i * 3); await mouse("mouseReleased", mid[0] + 48, mid[1] + 24, 0); await sleep(250);
out.map = { moved: (await run(at)) !== was, kept: JSON.stringify(await run(SAVED)) === JSON.stringify(had) };
const spot = await run(`(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect(); for (let x = r.left + 60; x < r.right - 20; x += 7) for (let y = r.top + 40; y < r.bottom - 20; y += 7) { const a = document.elementFromPoint(x, y)?.closest('[data-map-add]'); if (a) return [x, y, 'a:' + a.getAttribute('data-map-add')]; } })()`);
await mouse("mousePressed", spot[0], spot[1]); await mouse("mouseReleased", spot[0], spot[1], 0); await sleep(900);
out.map.picked = (await run(SAVED)).includes(spot[2]); await shot("desk-picked");
const on = await run(`(() => { const r = document.querySelector('#mv-map svg').getBoundingClientRect(); for (let x = r.left + 45; x < r.right - 10; x += 4) for (let y = r.top + 10; y < r.bottom - 10; y += 4) if (document.elementFromPoint(x, y)?.closest('[data-map-drop="${spot[2]}"]')) return [x, y]; })()`);
await mouse("mousePressed", ...on); await mouse("mouseReleased", ...on, 0); await sleep(400); out.map.off = !(await run(SAVED)).includes(spot[2]);
await click("#mv-open"); out.beside = await run(`({ open: ${open}, map: !!document.querySelector('#fv-home #mv-map svg'), over: ${over} })`); await click("#mv-open");
// The address it was tried out at comes here, with what's after it
await go(`feed/v2/?x=1#${see}`); await sleep(600); out.old = await run(`location.pathname + location.search === '/feed/?x=1' && location.hash === '#${see}' && document.getElementById('mv-title').textContent`);
// Genres only show to a browser that asked for them
await go("feed/?genres=on"); await click("#mv-open"); out.genres = { row: !(await run("document.getElementById('mv-genres').hidden")) }; await click("#mv-genres [data-genre=jazz]", 900);
out.genres.saved = (await run(SAVED)).includes("m:jazz"); out.genres.listed = (await run("document.getElementById('fv-list').textContent")).includes("Genres"); await go("feed/?genres=off"); out.genres.off = !(await run("document.getElementById('fv-list').textContent")).includes("Genres");
await click("#mv-golink"); await click("#mv-delete", 1500); out.deleted = await run(`({ saved: ${SAVED}, key: ${KEY} })`);
done({ ...out, missing, pageErrors });
