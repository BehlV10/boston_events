// Headless-Chrome end-to-end check of a combined neighborhoods address (neighborhood_v2.render_mix_page).
//   node tests/browser/combined_neighborhoods.mjs <chrome> <site root url> <cdp_port>
import { spawn } from "node:child_process";

const [,, chromePath, url, port] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/combined-hoods-${port}`, "--no-first-run",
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
// The list loads over the network, however slow the machine: wait until the page has nothing left to fetch, up to 15 seconds
await send("Page.addScriptToEvaluateOnNewDocument", { source: `window.__busy = 0; const real = window.fetch;
  window.fetch = (...a) => { window.__busy++; const done = () => setTimeout(() => window.__busy--, 50); const p = real(...a); p.then(done, done); return p; };` });
const settle = async () => {
  await sleep(300);
  for (let i = 0, idle = 0; i < 100 && idle < 2; i++) { idle = await run("document.readyState === 'complete' && window.__busy === 0") ? idle + 1 : 0; await sleep(150); }
};
const visit = async path => { await send("Page.navigate", { url: url + path }); await settle(); };
const state = () => run(`({
  path: location.pathname + location.search, name: document.querySelector('.hood-hero h1 .name').textContent,
  chips: [...document.querySelectorAll('#mix-picks .chip')].map(c => c.dataset.slug), note: document.getElementById('mix-note')?.textContent,
  titles: [...document.querySelectorAll('#hood-list .ev:not([hidden]) h3')].map(e => e.textContent).sort() })`);
const add = async name => { await run(`(() => { const q = document.getElementById('mix-q'); q.value = ${JSON.stringify(name)}; q.form.requestSubmit(); })()`); await settle(); return state(); };

const out = { pageErrors };
await visit("neighborhoods/davis+Jamaica-Plain+davis-square+nowhere/");
out.typed = await state();
out.added = await add("PORTER");
await run("document.querySelector('#mix-picks .chip').click()"); await settle();
out.removed = await state();
await visit("neighborhoods/mix/?with=jamaica-plain,southie");
out.withQuery = await state();
await visit("neighborhoods/davis-square/");
await run("document.querySelector('.chip.near').click()"); await settle();
out.nearby = await state();
done(out);
