// Headless-Chrome check of the list saved online (SYNC in follow_pages.py) against the real list-worker/worker.js.
//   node tests/browser/saved_list.mjs <chrome> <folder of the built site> <http port> <cdp port> [screenshot folder]
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import worker from "../../list-worker/worker.js";

const [,, chromePath, folder, httpPort, port, shots] = process.argv;
const root = `http://127.0.0.1:${httpPort}/`, sleep = ms => new Promise(r => setTimeout(r, ms));
const db = new DatabaseSync(":memory:");
db.exec(readFileSync(new URL("../../list-worker/schema.sql", import.meta.url), "utf8"));
const env = { DB: { prepare: sql => ({ bind: (...a) => ({ first: async () => db.prepare(sql).get(...a) ?? null, run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...a).changes) } }) }) }) } };
const api = async (body, headers = {}) => worker.fetch(new Request("https://www.wickedbostonevents.com/api/list", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
  headers: { "User-Agent": "Mozilla/5.0", ...headers, Origin: "https://www.wickedbostonevents.com" } }), env);
let down = false, slow = 0, kept = false;   // kept: the browser still has a follow.js from before lists had names
const RULES = readFileSync(new URL("../../_redirects", import.meta.url), "utf8").split("\n").map(l => l.split(/\s+/)).filter(l => /^\/(l|my-venues|following)(\/|$)/.test(l[0]));
const TYPES = { html: "text/html", js: "text/javascript", json: "application/json" };
createServer(async (req, res) => {
  const path = req.url.split("?")[0];
  if (path === "/api/list") {
    if (down) { res.writeHead(502, { "Content-Type": "text/html" }); return res.end("<h1>Bad gateway</h1>"); }
    let body = ""; for await (const c of req) body += c;
    if (slow) await sleep(slow);
    const r = await api(body, req.headers.cookie ? { Cookie: req.headers.cookie } : {});
    res.writeHead(r.status, { "Content-Type": "application/json", "Set-Cookie": r.headers.getSetCookie() }); return res.end(await r.text());
  }
  for (const [from, to, code] of RULES) {
    const all = from.endsWith("*"), stem = from.replace("*", "");
    if (all ? path.startsWith(stem) : path === from) { res.writeHead(+code, { Location: to.replace(":splat", path.slice(stem.length)) }); return res.end(); }
  }
  const file = join(folder, path.endsWith("/") ? path + "index.html" : path);
  if (!existsSync(file)) { res.writeHead(path === "/" ? 200 : 404, { "Content-Type": "text/html" }); return res.end("<!doctype html><title>x</title>"); }
  res.writeHead(200, { "Content-Type": TYPES[file.split(".").pop()] || "application/octet-stream" });
  res.end(kept && file.endsWith("follow.js") ? readFileSync(file, "utf8") + "delete window.wbeFollow.list.name; delete window.wbeFollow.list.named; delete window.wbeFollow.list.rename;" : readFileSync(file));
}).listen(+httpPort, "127.0.0.1");

const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/saved-list-${port}`, "--no-first-run",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout", out }, 1), 110000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
const pending = new Map(), pageErrors = [], out = {};
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params.exceptionDetails.exception?.description || "error");
  if (d.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true });
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, userGesture: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", expression: expression.slice(0, 200), out, pageErrors }, 1);
  return r.result.value;
};
const until = async (expression, what) => { for (let i = 0; i < 80; i++) { if (await run(`!!(${expression})`)) return; await sleep(100); } done({ error: "never: " + (what || expression), out, pageErrors }, 1); };
const go = async path => { await send("Page.navigate", { url: "about:blank" }); await send("Page.navigate", { url: root + path }); await until("document.readyState === 'complete' && (window.wbeFollow || location.pathname === '/')"); };
const shot = async name => { if (shots) { await sleep(400); writeFileSync(`${shots}/${name}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png", clip: { x: 0, y: 0, width: await run("innerWidth"), height: Math.min(2600, await run("document.documentElement.scrollHeight")), scale: 1 }, captureBeyondViewport: true })).result.data, "base64")); } };
const wipe = async cookies => { await go("venues/the-burren/"); await run("localStorage.clear()"); if (cookies) await send("Network.clearBrowserCookies"); await send("Page.navigate", { url: "about:blank" }); };
const SAVED = "Object.keys((JSON.parse(localStorage.getItem('boston_following') || '{}').p) || {}).sort()", KEY = "((JSON.parse(localStorage.getItem('boston_list') || '{}')).k || '')";
const STARS = "(JSON.parse(localStorage.getItem('boston_starred_events') || '[]')).length";
const lists = () => db.prepare("SELECT COUNT(*) AS n FROM lists WHERE data LIKE '{%'").get().n;
const online = async key => { const r = await (await api({ do: "open", key })).json(); return Object.keys(r.list?.p || {}).sort(); };
const settled = async () => { await sleep(200); for (let i = 0; i < 60; i++) { if (await run("(() => { const L = wbeFollow.list; return L.saving() !== 'wait'; })()")) break; await sleep(100); } await sleep(1500); };

await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
await go("feed/"); await sleep(500);
out.nothingYet = lists();
await go("venues/the-burren/");
await run("document.querySelector('.fol[data-fol]').click()"); await until(KEY, "a list after the first follow");
const key = await run(KEY);
out.first = { key, lists: lists(), pill: await run("new URL(document.querySelector('.my-venues-pill').href).hash") };
await go("feed/"); await until("document.querySelectorAll('#fv-list li').length && location.hash");

out.reload = { key: await run(KEY), hash: await run("location.hash"), lists: lists(), places: await run("[...document.querySelectorAll('#fv-list [data-only] b')].map(e => e.firstChild.textContent)") };
await go("venues/the-burren/");
await run("document.querySelector('.ev-star').click()"); await settled();
out.starred = Object.keys((await (await api({ do: "open", key })).json()).list.s).length;
await go("neighborhoods/davis-square/");
await run("document.querySelector('.fol[data-fol]').click()"); await go("feed/"); await sleep(600);
out.quick = await online(key);
await shot("list-phone");

await wipe(true);   // another phone, with a place of its own followed there
await send("Page.navigate", { url: "about:blank" });
down = true; await go("venues/the-rockwell/"); await run("document.querySelector('.fol[data-fol]').click()"); await sleep(1600); down = false;
await run(`localStorage.removeItem('boston_list')`);
await go(`l/#my-${key}`); await until("!document.getElementById('mv-import').hidden");
out.asked = await run(`({ title: document.getElementById('mv-import-title').textContent, text: document.getElementById('mv-import-list').textContent, saved: ${SAVED}, cookie: document.cookie })`);
await shot("list-asked");
await run("document.getElementById('mv-import-yes').click()"); await until(`${KEY} === '${key}'`); await sleep(1500);
out.joined = { saved: await run(SAVED), online: await online(key), stars: await run(STARS) };

// The first device adds Roxbury while this one removes The Rockwell
await api({ do: "save", key, set: { p: { "a:roxbury": { n: "Roxbury", t: 5 } } } });
out.removeButton = await run(`(async () => { const b = document.querySelector('#fv-list [data-drop][aria-label*=Rockwell]'), t = b.getAttribute('aria-label'); b.click(); await new Promise(r => setTimeout(r, 100)); return [t, document.querySelector('.fol-toast span').textContent]; })()`);
await sleep(2000);
out.merged = await run(SAVED);
if (JSON.stringify(await online(key)) !== JSON.stringify(out.merged)) done({ error: "not the same online", out }, 1);
// Undo after the removal was saved online: the place is back where it was, and still there once that's saved too
const chips = "[...document.querySelectorAll('#fv-list [data-drop]')].map(e => e.dataset.drop)";
out.order = { before: await run(chips) };
await run("document.querySelector('#fv-list [data-drop]').click()"); await sleep(2000);
out.order.online = (await online(key)).length;
await run("document.querySelector('.fol-toast button').click()"); await sleep(2000);
out.order.after = await run(chips);
await go("feed/"); await sleep(1200);
out.order.reloaded = await run(chips);

// The chips: two rows, A to Z, a new one lit up in its place, and a long row cut short
const before = await run("JSON.stringify(Object.assign({}, localStorage))"), row = t => `[...document.querySelectorAll('#fv-list [data-kind="${t}"] [data-only] b')].map(e => e.textContent)`;
const lit = "[...document.querySelectorAll('.fv-f.new b')].map(e => e.textContent)", put = p => run(`localStorage.clear(); localStorage.setItem('boston_list', '{"off":1}'); localStorage.setItem('boston_following', JSON.stringify({ v: 1, p: ${JSON.stringify(p)}, h: {} }))`);
await put({ "v:the-rockwell": { n: "The Rockwell", t: 1 }, "a:the-loop": { n: "The Loop", t: 1 }, "v:the-burren": { n: "the burren", t: 1 }, "a:roxbury": { n: "Roxbury", t: 1 }, "v:armory": { n: "The Armory", t: 1 }, "a:allston": { n: "Allston", t: 1 } });
await go("feed/"); await sleep(300);
out.rows = { Neighborhoods: await run(row("a")), Venues: await run(row("v")), list: await run("document.querySelectorAll('#fv-list li').length"), lit: await run(lit) };
await run("wbeFollow.add('a:back-bay', 'Back Bay', '')"); await sleep(100); out.rows.lit2 = await run(lit);
await put(Object.fromEntries([...Array(20)].map((_, i) => ["v:x" + i, { n: "X" + i, t: 1 }]).concat([["a:roxbury", { n: "Roxbury", t: 1 }]]))); await go("feed/"); await sleep(300);
out.rows.more = await run("(() => { const b = document.querySelector('[data-unfold]'), t = b.textContent; b.click(); return t; })()"); out.rows.all = await run("document.querySelectorAll('#fv-list [data-only]').length");
out.rows.phone = await run("document.documentElement.scrollWidth - innerWidth");
await run(`localStorage.clear(); Object.entries(${before}).forEach(([k, v]) => localStorage.setItem(k, v))`);

await wipe(false);   // the browser clears localStorage and keeps our cookie
await go("venues/the-burren/"); await until(KEY, "the list back from the cookie"); await sleep(300);
out.cleared = await run(`({ saved: ${SAVED}, stars: ${STARS}, key: ${KEY} })`);
await run("localStorage.removeItem('boston_starred_events')"); await go("feed/"); await sleep(1200);
out.starsLost = Object.keys((await (await api({ do: "open", key })).json()).list.s).length;
await send("Emulation.setDeviceMetricsOverride", { width: 1200, height: 900, deviceScaleFactor: 1, mobile: false });
await shot("list-desktop");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
out.overflow = await run("document.documentElement.scrollWidth - innerWidth");
const see = await run("wbeFollow.list.share().split('#')[1]");

// The list gets a name, typed like a person would: seen by a friend, gone again when it's emptied. The unnamed link says what it always did.
const n = out.name = {}, title = "({ h1: document.getElementById('mv-title').textContent, kick: document.getElementById('mv-kick').hidden ? '' : document.getElementById('mv-kick').textContent, tab: document.title, html: document.getElementById('mv-title').children.length })";
const said = "document.getElementById('mv-named').textContent", nameOf = async k => (await (await api({ do: "open", key: k })).json()).name;
const type = async t => { await run("(() => { const d = document.getElementById('fv-dlg'); if (!d.open) document.getElementById('mv-golink').click(); const i = document.getElementById('mv-name'); i.focus(); i.select(); })()"); if (t) await send("Input.insertText", { text: t }); else await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Backspace", windowsVirtualKeyCode: 8 }); };
const enter = () => send("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", windowsVirtualKeyCode: 13 });
const NAMED = "Sam\u2019s <img src=x onerror=alert(1)> picks";
n.before = { box: await run("document.getElementById('mv-name').value"), said: await run(said) };
await type("Free tickets at evil.com"); n.refused = await run(said); await enter(); await sleep(1500); n.refusedOnline = await nameOf(key);
await type(NAMED); await enter(); await until(`${said}.includes('Sam')`); n.said = await run(said); n.online = await nameOf(key); await sleep(1300);
n.places = await online(key);
await shot("name-phone"); n.overflow = await run("document.documentElement.scrollWidth - innerWidth");
await go("feed/"); await sleep(900); n.reloaded = await run("({ box: document.getElementById('mv-name').value, h1: document.getElementById('mv-title').textContent, tab: document.title })");
kept = true; await go("feed/"); await sleep(900);
n.oldScript = await run("({ box: document.getElementById('mv-naming').hidden, rows: document.querySelectorAll('#mv-list .ev').length > 0, link: !!document.getElementById('mv-share').value })"); kept = false;
await go("feed/"); await sleep(900);
await type("Half a na"); await send("Page.navigate", { url: "about:blank" }); await go("feed/"); await sleep(900); n.leaving = await nameOf(key);   // left before it was saved
await type(NAMED); await enter(); await sleep(600);

await wipe(true);   // a friend
await go(`l/#${see}`); await until("document.querySelectorAll('#fv-list li').length"); await sleep(600);
out.shared = await run(`({ title: document.getElementById('mv-title').textContent, places: [...document.querySelectorAll('#fv-list [data-only] b')].map(e => e.firstChild.textContent), rows: document.querySelectorAll('#mv-list .ev').length, saved: ${SAVED}, foot: document.getElementById('mv-foot').hidden })`);
out.shared.lists = lists();
n.friend = await run(title); n.card = await run("document.getElementById('mv-shared-text').textContent");
await shot("named-shared-phone"); n.friendOverflow = await run("document.documentElement.scrollWidth - innerWidth");
// An area that isn't on it: a drag does nothing more, a click says where to add it, and the button goes there
const mouse = (type, x, y, buttons = 1) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 }), v = out.viewOnly = {};
const gray = () => run(`(() => { const r = document.querySelector('#mv-map svg'); r.scrollIntoView({ block: 'center' }); const q = r.getBoundingClientRect();
  for (let y = q.top + 30; y < q.bottom - 30; y += 5) for (let x = q.left + 40; x < q.right - 60; x += 5) if (document.elementFromPoint(x, y)?.closest('[data-map-add]')) return [x, y]; })()`);
const note = "document.querySelector('.fol-toast')?.textContent || ''", where = "location.pathname + location.hash";
await run("document.getElementById('fv-edit').click()"); await sleep(300); let g = await gray(); await mouse("mousePressed", ...g); for (let i = 1; i <= 6; i++) await mouse("mouseMoved", g[0] + i * 6, g[1]); await mouse("mouseReleased", g[0] + 36, g[1], 0); await sleep(300); v.dragged = await run(note);
for (let i = 0; i < 4 && !await run(note); i++) { g = await gray(); await mouse("mousePressed", ...g); await mouse("mouseReleased", ...g, 0); await sleep(700); }   // from far out the first clicks zoom in
v.clicked = [await run(note), await run(where) === `/feed/#${see}`, await run(SAVED)];
await shot("view-only"); await run("document.querySelector('.fol-toast button').click()"); await sleep(300); v.after = [await run(where), await run("document.getElementById('mv-title').textContent"), await run("document.getElementById('mv-shared').hidden"), await run("scrollY")];
await go(`l/#${see}`); await until("document.querySelectorAll('#fv-list li').length");
await run("document.getElementById('mv-shared-mine').click()"); n.home = await run(title);
// The same link on a slow connection: every title the page has had, from the first one
slow = 900; const watch = (await send("Page.addScriptToEvaluateOnNewDocument", { source: `window.titles = []; new MutationObserver(() => { const h = document.getElementById('mv-title'); if (!h || document.readyState === 'loading' && !h.nextElementSibling?.nextElementSibling) return;
  if (titles[titles.length - 1] !== h.textContent) titles.push(h.textContent); }).observe(document, { childList: true, subtree: true, characterData: true });
  window.seen = []; (function look() { const mv = document.getElementById('mv'); if (mv) { const v = getComputedStyle(mv).visibility; if (seen[seen.length - 1] !== v) seen.push(v); } requestAnimationFrame(look); })();` })).result.identifier;
await go(`l/#${see}`); n.slow = await run(`({ said: document.getElementById('mv-sub').textContent, start: document.getElementById('mv').classList.contains('is-empty'), card: !document.getElementById('mv-shared').hidden })`);
await until("document.querySelectorAll('#fv-list li').length"); await sleep(300); n.slow.titles = await run("titles"); n.slow.seen = await run("seen"); slow = 0;
// Asked for from the head, and only once each
await until("!document.getElementById('mv').classList.contains('is-wait')"); n.asked = await run(`(() => { const all = performance.getEntriesByType('resource').map(e => [e.name.slice(location.origin.length), e.startTime]), names = all.map(x => x[0]).filter(x => /api\\/list|\\.json$/.test(x));
  const at = x => all.find(y => y[0].startsWith(x))?.[1]; return { twice: names.filter((x, i) => names.indexOf(x) !== i), rows: names.filter(x => /(next|week)\\.json$/.test(x)).length, left: Object.keys(wbeEarly.files), early: at('/api/list') <= at('/feed/follow.js') + 50 }; })()`);
await send("Page.removeScriptToEvaluateOnNewDocument", { identifier: watch });
await api({ do: "save", key, name: "" }); await wipe(true); await go(`l/#${see}`); await until("document.querySelectorAll('#fv-list li').length"); await sleep(600); n.unnamed = await run(title);
await shot("list-shared");
await run("document.getElementById('mv-shared-copy').click()"); await until(KEY); await sleep(300);
out.copied = { saved: await run(SAVED), own: (await run(KEY)) !== key, lists: lists() };
await api({ do: "delete", key: await run(KEY) });
await wipe(true);
await go("feed/#my-0000000000000000"); await until("document.querySelector('.fol-toast')");
out.badLink = await run("document.querySelector('.fol-toast span').textContent");

await wipe(true); down = true;
await go("venues/the-burren/"); await run("document.querySelector('.fol[data-fol]').click()"); await sleep(1800); await go("feed/"); await sleep(900);
out.down = await run(`({ saved: ${SAVED}, text: /only in this browser/.test(document.getElementById('mv-saved').textContent), old: /#add=v\\.the-burren$/.test(document.getElementById('mv-link').value) })`);
down = false; await go("feed/"); await until(KEY); await sleep(300);
const second = await run(KEY);
out.back = await online(second);
await run("document.getElementById('mv-here').click()"); await until("wbeFollow.list.saving() === 'off'"); await sleep(300);
out.hereOnly = { saved: await run(SAVED), online: (await api({ do: "open", key: second })).status, hash: await run("location.hash") };
await go("feed/"); await sleep(400); out.hereOnly.again = await run("wbeFollow.list.saving()");

await wipe(true);
await go(`feed/#my-${key}`); await until("!document.getElementById('mv-import').hidden"); await run("document.getElementById('mv-import-yes').click()"); await until(KEY); await sleep(1500);
const copy = await run("JSON.stringify(Object.assign({}, localStorage))");
await run("document.getElementById('mv-delete').click()"); await until(`!${KEY}`); await sleep(400);
out.deleted = { saved: await run(SAVED), stars: await run(STARS), online: (await api({ do: "open", key })).status, lists: lists(), cookie: await run("document.cookie") };
await run(`Object.entries(${copy}).forEach(([k, v]) => localStorage.setItem(k, v))`);   // the device that wasn't there when it was deleted
await go("feed/"); await until(`!${KEY}`); await sleep(300);
out.elsewhere = await run(`({ saved: ${SAVED}, key: ${KEY} })`);

// Groups, and only some of what's on at a venue
await wipe(true);
const chipNames = "[...document.querySelectorAll('#fv-list [data-only] b')].map(e => e.textContent)", listed = "[...document.querySelectorAll('#mv-list .ev h3')].map(e => e.textContent)", lily = "document.querySelector('button[data-only=\"v:the-lilypad\"]')";
const w = out.wider = {};
await go("neighborhoods/inman-square/"); await run("(() => { const a = [...document.querySelectorAll('.ev h3 a')].find(x => x.textContent === 'Board Game Night'); a.click(); })()"); await until("document.querySelector('.ev-panel .ev-host .fol')");
w.panel = await run("({ text: document.querySelector('.ev-host').textContent })"); await run("document.querySelector('.ev-host .fol').click()"); w.panel.now = await run("document.querySelector('.ev-host .fol').textContent");
await run("wbeFollow.add('v:the-lilypad', 'The Lilypad', ''); wbeFollow.add('a:inman-square', 'Inman', '')");
await go("feed/"); await run("document.getElementById('mv-open').click(); (() => { const i = document.getElementById('mv-find'); i.value = 'mewton'; i.dispatchEvent(new Event('input')); })()"); await until("document.querySelector('#mv-hits .fol')");
w.found = await run("[...document.querySelectorAll('#mv-hits b')].map(e => e.textContent)"); await run("document.querySelector('#mv-hits .fol').click(); document.getElementById('mv-open').click()"); await sleep(700);
// A group with nothing coming up: found by its name or what it is, and it stays on the list
const look = q => run(`(() => { const i = document.getElementById('mv-find'); i.value = '${q}'; i.dispatchEvent(new Event('input')); })()`).then(() => sleep(300));
await run("document.getElementById('mv-open').click()"); await look("old town pokemon"); w.quiet = { found: await run("[...document.querySelectorAll('#mv-hits li')].map(e => e.querySelector('b').textContent + ' | ' + e.querySelector('small').textContent)") };
await look("old town"); await shot("quiet-phone"); await run("document.querySelector('#mv-hits .fol').click()"); await until("document.querySelector('.fv-f.quiet')"); await sleep(300);
w.quiet.chip = await run("document.querySelector('.fv-f.quiet button').textContent"); await run("document.querySelector('.fv-f.quiet button').click()"); w.quiet.says = await run("document.querySelector('#fv-place p').textContent"); w.quiet.overflow = await run("document.documentElement.scrollWidth - innerWidth");
await run("wbeFollow.remove('g:old-town-pogo'); document.getElementById('mv-open').click()"); await sleep(300);
w.rows = Object.fromEntries(await Promise.all(["a", "v", "g"].map(async t => [t, await run(row(t))]))); w.all = await run(listed);
await run(`${lily}.click()`); w.kinds = await run("[...document.querySelectorAll('#mv-only-kinds .chip')].map(e => e.textContent)");
await run("document.querySelector('[data-kind-of=comedy]').click()"); await sleep(200); w.chip = await run(`document.querySelector('#fv-list [data-only="v:the-lilypad"] em').textContent`); await run(`${lily}.click()`); w.comedy = await run(listed);
await run(`${lily}.click(); document.querySelector('[data-kind-of=comedy]').click(); document.getElementById('mv-only-word').value = 'Quiz'; document.querySelector('#mv-only-form button').click()`); await sleep(200); w.word = await run(listed); await shot("only-phone");
w.overflow = await run("document.documentElement.scrollWidth - innerWidth");
await sleep(1800); const kept2 = await run(KEY), theirs = (await (await api({ do: "open", key: kept2 })).json()).list.p;
w.online = { o: theirs["v:the-lilypad"].o, groups: Object.keys(theirs).filter(k => k[0] === "g").sort() };
const see2 = await run("wbeFollow.list.share().split('#')[1]");
await wipe(false); await go("feed/"); await until(KEY); await sleep(900); w.reloaded = (await run(chipNames))[1];
await run(`${lily}.click(); document.querySelector('[data-kind-of=""]').click()`); await sleep(1800); w.everything = (await (await api({ do: "open", key: kept2 })).json()).list.p["v:the-lilypad"].o ?? null;
await run("wbeFollow.only('v:the-lilypad', ['=quiz'])"); await sleep(1800);
await wipe(true); await go(`l/#${see2}`); await until("document.querySelectorAll('#fv-list li').length"); await sleep(600); w.friend = { chips: await run(chipNames) };
await run("document.getElementById('mv-shared-copy').click()"); await sleep(300); w.friend.copied = await run("wbeFollow.all()['v:the-lilypad'].o");

// A genre: found by name before the places, all over the city, saved online and shown to a friend. Only a browser that opened ?genres=on sees any of it
const ge = out.genre = {}; await wipe(true); await go("feed/#add=m.jazz"); await sleep(400); await look("jazz"); await until("document.querySelector('#mv-hits .fol')");
ge.off = await run("({ found: [...document.querySelectorAll('#mv-hits small')].filter(e => /Genre/.test(e.textContent)).length, row: document.getElementById('mv-genres').hidden, words: /genre/i.test(document.getElementById('mv').innerText), rows: [...document.querySelectorAll('#mv-list .ev')], chips: [...document.querySelectorAll('#fv-list [data-only]')] })");
await go("feed/?genres=on"); await sleep(400); await look("jazz"); await until("document.querySelector('#mv-hits .fol')");
ge.found = await run("(() => { const li = document.querySelector('#mv-hits li'); return [li.querySelector('b').textContent, li.querySelector('small').textContent, document.querySelectorAll('#mv-keepword').length]; })()");
ge.interests = await run("Object.fromEntries(['jazz', 'latin', 'comedy'].map(k => [k, document.querySelector('[data-into=' + k + ']').hidden]))");
await run("document.querySelector('#mv-hits .fol').click()"); await until("document.querySelectorAll('#mv-list .ev').length"); await until(KEY); await settled();
ge.row = await run(row("m")); ge.rows = await run(listed); ge.sub = await run("document.getElementById('fv-count').textContent + ' from ' + document.getElementById('mv-sub').textContent"); ge.online = await online(await run(KEY)); ge.overflow = await run("document.documentElement.scrollWidth - innerWidth");
ge.note = await run("document.getElementById('mv-genre-note').textContent"); await shot("genre-phone");
await run("wbeFollow.hide('v:the-beehive', 'The Beehive', '')"); await go("feed/"); await until("document.querySelectorAll('#mv-list .ev').length"); await sleep(300); ge.both = await run(listed); await run("wbeFollow.unhide('v:the-beehive')");
await run("document.querySelector('#mv-genre-note button').click()"); await sleep(200); ge.all = await run(listed); ge.allRow = await run(row("m"));
await run("wbeFollow.add('v:the-lilypad', 'The Lilypad', '')"); await settled(); ge.onlineAll = (await (await api({ do: "open", key: await run(KEY) })).json()).list.p["m:jazz"].o; const see3 = await run("wbeFollow.list.share().split('#')[1]");
await go("feed/?genres=off"); await until("document.querySelectorAll('#fv-list [data-only]').length"); await sleep(300); ge.unseen = { chips: await run(chipNames), saved: await run(SAVED) }; await settled();
await wipe(true); await go(`feed/#${see3}`); await until("document.querySelectorAll('#mv-list .ev').length"); await sleep(400); ge.friendOff = await run(chipNames);
await wipe(true); await go(`feed/?genres=on#${see3}`); await until("document.querySelectorAll('#fv-list [data-kind=m] [data-only]').length"); await sleep(400);
await run("document.querySelector('[data-only=\"m:jazz\"]').click()"); await sleep(200); ge.friend = [await run(row("m")), await run("document.querySelectorAll('#mv-list .ev').length")];
await run("document.getElementById('mv-shared-copy').click()"); await sleep(300); ge.copied = await run(SAVED);

// The page's earlier addresses: links people saved or posted, and pages open since before the moves
const at = "location.pathname + location.hash", olds = out.old = {};
for (const was of ["my-venues", "following"]) {
  const m = olds[was] = {}; await wipe(true);
  await go(`${was}/#${see2}`); await until("document.querySelectorAll('#fv-list li').length"); m.shared = [await run(at), see2];
  await wipe(true); await go(`${was}/#add=v.the-burren`); await until("!document.getElementById('mv-import').hidden"); m.named = await run(at);
  await run("wbeFollow.add('v:some-place', 'Some Place')"); await go(`${was}/#my-${kept2}`); await until("!document.getElementById('mv-import').hidden"); m.mine = [await run(at), kept2]; m.list = await run(SAVED);
  await go("venues/the-burren/"); m.script = await run(`new Promise(done => { delete window.wbeFollow; const s = document.createElement('script'); s.src = '/${was}/follow.js'; s.onload = async () => {
    const F = window.wbeFollow, r = await fetch(new URL('places.json', F.home).href); done({ home: new URL(F.home).pathname, places: (await r.json()).v.length > 0 }); }; document.body.appendChild(s); })`);
  // a list started and named from the old address
  await wipe(true); await go("venues/the-burren/"); await run("document.querySelector('.fol[data-fol]').click()"); await settled(); await go(`${was}/`); await sleep(900);
  await type("Weekend plans"); await enter(); await until(`${said}.includes('Weekend')`); await sleep(1300); const named = await run(KEY);
  await go(`${was}/`); await sleep(900); m.name = [await run("location.pathname"), await run("document.getElementById('mv-name').value"), await nameOf(named)];
}
done({ ...out, pageErrors });
