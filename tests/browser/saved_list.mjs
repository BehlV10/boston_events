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
let down = false;
const TYPES = { html: "text/html", js: "text/javascript", json: "application/json" };
createServer(async (req, res) => {
  const path = req.url.split("?")[0];
  if (path === "/api/list") {
    if (down) { res.writeHead(502, { "Content-Type": "text/html" }); return res.end("<h1>Bad gateway</h1>"); }
    let body = ""; for await (const c of req) body += c;
    const r = await api(body, req.headers.cookie ? { Cookie: req.headers.cookie } : {});
    res.writeHead(r.status, { "Content-Type": "application/json", "Set-Cookie": r.headers.getSetCookie() }); return res.end(await r.text());
  }
  if (path === "/l/") { res.writeHead(302, { Location: "/my-venues/" }); return res.end(); }   // _redirects
  const file = join(folder, path.endsWith("/") ? path + "index.html" : path);
  if (!existsSync(file)) { res.writeHead(path === "/" ? 200 : 404, { "Content-Type": "text/html" }); return res.end("<!doctype html><title>x</title>"); }
  res.writeHead(200, { "Content-Type": TYPES[file.split(".").pop()] || "application/octet-stream" }); res.end(readFileSync(file));
}).listen(+httpPort, "127.0.0.1");

const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/saved-list-${port}`, "--no-first-run",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout", out }, 1), 110000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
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
await go("my-venues/"); await sleep(500);
out.nothingYet = lists();
await go("venues/the-burren/");
await run("document.querySelector('.fol[data-fol]').click()"); await until(KEY, "a list after the first follow");
const key = await run(KEY);
out.first = { key, lists: lists(), pill: await run("new URL(document.querySelector('.my-venues-pill').href).hash") };
await go("my-venues/"); await until("document.querySelectorAll('#mv-places li').length && location.hash");
out.reload = { key: await run(KEY), hash: await run("location.hash"), lists: lists(), places: await run("[...document.querySelectorAll('#mv-places b')].map(e => e.textContent)") };
await go("venues/the-burren/");
await run("document.querySelector('.ev-star').click()"); await settled();
out.starred = Object.keys((await (await api({ do: "open", key })).json()).list.s).length;
await go("neighborhoods/davis-square/");
await run("document.querySelector('.fol[data-fol]').click()"); await go("my-venues/"); await sleep(600);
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
out.removeButton = await run(`(async () => { const b = [...document.querySelectorAll('#mv-places li')].find(l => /Rockwell/.test(l.textContent)).querySelector('button'), t = b.textContent; b.click(); await new Promise(r => setTimeout(r, 100)); return [t, document.querySelector('.fol-toast span').textContent]; })()`);
await sleep(2000);
out.merged = await run(SAVED);
if (JSON.stringify(await online(key)) !== JSON.stringify(out.merged)) done({ error: "not the same online", out }, 1);

await wipe(false);   // the browser clears localStorage and keeps our cookie
await go("venues/the-burren/"); await until(KEY, "the list back from the cookie"); await sleep(300);
out.cleared = await run(`({ saved: ${SAVED}, stars: ${STARS}, key: ${KEY} })`);
await run("localStorage.removeItem('boston_starred_events')"); await go("my-venues/"); await sleep(1200);
out.starsLost = Object.keys((await (await api({ do: "open", key })).json()).list.s).length;
await send("Emulation.setDeviceMetricsOverride", { width: 1200, height: 900, deviceScaleFactor: 1, mobile: false });
await shot("list-desktop");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
out.overflow = await run("document.documentElement.scrollWidth - innerWidth");
const see = await run("wbeFollow.list.share().split('#')[1]");

await wipe(true);   // a friend
await go(`l/#${see}`); await until("document.querySelectorAll('#mv-places li').length"); await sleep(600);
out.shared = await run(`({ title: document.getElementById('mv-title').textContent, places: [...document.querySelectorAll('#mv-places b')].map(e => e.textContent), rows: document.querySelectorAll('#mv-list .ev').length, saved: ${SAVED}, foot: document.getElementById('mv-foot').hidden })`);
out.shared.lists = lists();
await shot("list-shared");
await run("document.getElementById('mv-shared-copy').click()"); await until(KEY); await sleep(300);
out.copied = { saved: await run(SAVED), own: (await run(KEY)) !== key, lists: lists() };
await api({ do: "delete", key: await run(KEY) });
await wipe(true);
await go("my-venues/#my-0000000000000000"); await until("document.querySelector('.fol-toast')");
out.badLink = await run("document.querySelector('.fol-toast span').textContent");

await wipe(true); down = true;
await go("venues/the-burren/"); await run("document.querySelector('.fol[data-fol]').click()"); await sleep(1800); await go("my-venues/"); await sleep(900);
out.down = await run(`({ saved: ${SAVED}, text: /only in this browser/.test(document.getElementById('mv-saved').textContent), old: /#add=v\\.the-burren$/.test(document.getElementById('mv-link').value) })`);
down = false; await go("my-venues/"); await until(KEY); await sleep(300);
const second = await run(KEY);
out.back = await online(second);
await run("document.getElementById('mv-here').click()"); await until("wbeFollow.list.saving() === 'off'"); await sleep(300);
out.hereOnly = { saved: await run(SAVED), online: (await api({ do: "open", key: second })).status, hash: await run("location.hash") };
await go("my-venues/"); await sleep(400); out.hereOnly.again = await run("wbeFollow.list.saving()");

await wipe(true);
await go(`my-venues/#my-${key}`); await until("!document.getElementById('mv-import').hidden"); await run("document.getElementById('mv-import-yes').click()"); await until(KEY); await sleep(1500);
const copy = await run("JSON.stringify(Object.assign({}, localStorage))");
await run("document.getElementById('mv-delete').click()"); await until(`!${KEY}`); await sleep(400);
out.deleted = { saved: await run(SAVED), stars: await run(STARS), online: (await api({ do: "open", key })).status, lists: lists(), cookie: await run("document.cookie") };
await run(`Object.entries(${copy}).forEach(([k, v]) => localStorage.setItem(k, v))`);   // the device that wasn't there when it was deleted
await go("my-venues/"); await until(`!${KEY}`); await sleep(300);
out.elsewhere = await run(`({ saved: ${SAVED}, key: ${KEY} })`);
done({ ...out, pageErrors });
