// Headless-Chrome run of the song preview in the details panel (event_panel.py, song_preview.py),
// with made-up answers from Apple.
//   node tests/browser/song_preview.mjs <chrome> <folder with index.html and panel.js> <http port> <cdp port> [screenshot folder]
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [,, chromePath, folder, httpPort, port, shots] = process.argv;
const root = `http://127.0.0.1:${httpPort}/`, sleep = ms => new Promise(r => setTimeout(r, ms));
createServer(async (req, res) => {
  const file = join(folder, req.url === "/" ? "index.html" : req.url.split("?")[0]);
  if (!existsSync(file)) { res.writeHead(404); return res.end(); }
  const ct = file.endsWith(".js") ? "text/javascript" : file.endsWith(".json") ? "application/json" : "text/html";
  res.writeHead(200, { "Content-Type": ct }); res.end(readFileSync(file));
}).listen(+httpPort, "127.0.0.1");

const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", "--hide-scrollbars", `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR || "/tmp"}/song-${port}`,
  "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
const out = { widths: {} }, pageErrors = [], pending = new Map();
const done = (o, code = 0) => { console.log(JSON.stringify(o)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout", out, pageErrors }, 1), 50000);
let targets;
for (let i = 0; i < 80 && !targets; i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0;
ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Runtime.exceptionThrown") pageErrors.push(d.params.exceptionDetails.exception?.description || "error");
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const run = async expression => {
  const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, userGesture: true, expression })).result;
  if (r.exceptionDetails) done({ error: r.exceptionDetails.exception?.description || "eval error", expression, out, pageErrors }, 1);
  return r.result.value;
};
const open = async n => { await run(`document.querySelectorAll('.card a')[${n}].click()`); await sleep(400); };
const shut = async () => { await run("document.querySelector('.ev-close').click()"); await sleep(200); };
const hidden = () => run("(e => e ? e.hidden : 'none')(document.querySelector('.ev-preview'))");
const button = () => run("(b => b.textContent.replace('\\uFE0E', '') + ' ' + b.getAttribute('aria-label').split(' ')[0])(document.querySelector('.ev-pv-btn'))");

await send("Page.enable"); await send("Runtime.enable");
// The pictures and songs can't load here, so a player that only says whether it's playing, and is never given the song's address:
// Chrome would say a moment later that it can't be loaded, and the button would go back to Play before the test had read it
await send("Page.addScriptToEvaluateOnNewDocument", { source: `window.playing = 0; window.down = false; window.asked = []; const real = window.fetch;
  window.fetch = async (u, o) => {
    if (!String(u).startsWith('https://itunes.apple.com/search?')) return real(u, o);
    const name = new URL(u).searchParams.get('term');
    asked.push(name);
    if (down) throw new TypeError('Load failed');   // what an iPhone gets
    return new Response(JSON.stringify({ results: [{ artistName: name + ' Tribute' }, { artistName: name.toUpperCase(), trackName: 'A Rather Long Song Title That Goes On <b>and On</b> (Remastered 2009)', previewUrl: 'https://audio-ssl.itunes.apple.com/a.m4a',
      artworkUrl100: 'https://is1-ssl.mzstatic.com/a.jpg', trackViewUrl: 'https://music.apple.com/us/album/1' }] }));
  }; window.Audio = function () { return document.createElement('audio'); };
  const P = HTMLMediaElement.prototype;
  Object.defineProperty(P, 'paused', { get() { return !this.on; } });
  P.play = async function () { if (!this.on) { this.on = 1; playing++; this.dispatchEvent(new Event('play')); } window.player = this; };
  P.pause = function () { if (this.on) { this.on = 0; playing--; this.dispatchEvent(new Event('pause')); } };` });
for (const width of [320, 360, 390, 1280]) {
  await send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 2, mobile: width < 800 });
  await send("Page.navigate", { url: root }); await sleep(600);
  await open(0);
  out.widths[width] = await run(`(() => { const s = document.querySelector('.ev-preview'), box = s.getBoundingClientRect(), panel = document.querySelector('.ev-panel');
    const inside = q => { const r = s.querySelector(q).getBoundingClientRect(); return r.width > 0 && r.left >= box.left && r.right <= box.right + .5 && r.top >= box.top && r.bottom <= box.bottom + .5; };
    return { shown: !s.hidden, link: inside('.ev-pv-from a'), credit: inside('.ev-pv-from span'), button: inside('.ev-pv-btn'), name: s.querySelector('.ev-pv-meta span').clientWidth >= 100, over: panel.scrollWidth - panel.clientWidth, markup: !!s.querySelector('b b') }; })()`);
  if (shots) writeFileSync(`${shots}/song-${width}.png`, Buffer.from((await send("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  await shut();
}
await open(0);
out.button = [await button()];
await run("document.querySelector('.ev-pv-btn').click()"); out.button.push(await button());
await run("player.pause()"); out.button.push(await button());   // from the phone's own controls
await run("document.querySelector('.ev-pv-btn').click()"); out.playing = [await run("playing")];
await shut(); out.playing.push(await run("playing"));
await open(1); out.other = await hidden(); await shut();   // not a music event
await open(2); out.tribute = await hidden(); await shut();
await run("down = true");
await open(4); out.iphoneCached = await hidden(); await shut();   // pre-resolved in static/song_previews.json works even when iTunes fails
await open(3); out.failed = await hidden(); await shut();
await run("down = false"); await open(3); out.again = await hidden();
out.asked = await run("asked");
done({ ...out, pageErrors });
