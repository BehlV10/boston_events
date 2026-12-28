// Headless-Chrome check of the homepage in the hours around midnight, driven over the DevTools protocol.
//   node tests/browser/after_midnight.mjs <chrome> <page.html> <port> <clock, epoch ms> [picture.png] [width]
// The page's clock starts at <clock>. Prints JSON: the days on show, top to bottom, when the page opens, after
// "Show them" and after "Hide them", and the line about last night.
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
const [,, chromePath, file, port, clock, picture, width = "1280"] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/after-midnight-${port}`, "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  `--window-size=${width},900`, "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 60000);
let targets;
for (let i = 0; i < 80 && !targets; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); }
}
if (!targets) done({ error: "chrome did not start" }, 1);
const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const evaluate = async expression => {
  const { result: r } = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
const look = () => evaluate(`(() => {
  const seen = el => !!el && el.getClientRects().length > 0;
  const bar = document.getElementById('last-night-bar');
  return {
    days: Array.from(document.querySelectorAll('main > .day')).filter(seen).map(d => ({
      heading: d.querySelector('h2 .h2-date').textContent,
      events: Array.from(d.querySelectorAll('.cities .event')).filter(seen).map(e => e.querySelector('.what a').textContent).sort() })),
    line: seen(bar) ? bar.querySelector('.past-banner-text').textContent : null,
    button: seen(bar) ? bar.querySelector('button').textContent : null,
    barUnder: seen(bar) ? bar.closest('.day').querySelector('h2 .h2-date').textContent : null,
    empty: seen(document.getElementById('no-events-msg')),
  };
})()`);

await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: +width, height: 900, deviceScaleFactor: 1, mobile: +width < 700 });
await send("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
  const Real = Date, shift = ${clock} - Real.now();
  window.Date = class extends Real {
    constructor(...a) { if (a.length) super(...a); else super(Real.now() + shift); }
    static now() { return Real.now() + shift; }
  };
})()` });
await send("Page.navigate", { url: `file://${file}` });
await sleep(2500);
try {
  const out = { opens: await look() };
  if (picture) writeFileSync(picture, Buffer.from((await send("Page.captureScreenshot")).result.data, "base64"));
  if (out.opens.button) {
    await evaluate("document.getElementById('btn-last-night').click()");
    await sleep(900);
    out.shown = await look();
    out.shownTop = await evaluate("Math.round(document.querySelector('main > .day:not(.out-of-week)').getBoundingClientRect().top)");
    if (picture) writeFileSync(picture.replace(".png", "-open.png"), Buffer.from((await send("Page.captureScreenshot")).result.data, "base64"));
    await evaluate("document.getElementById('btn-last-night').click()");
    await sleep(300);
    out.hidden = await look();
  }
  done(out);
} catch (e) { done({ error: String(e) }, 1); }
