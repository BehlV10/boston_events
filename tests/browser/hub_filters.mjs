// Headless-Chrome end-to-end check of unified hub filters (comedy_hub.py: /edm/, /music/, etc.).
//   node tests/browser/hub_filters.mjs <chrome> <url> <cdp_port> <search_term>
// Verifies shows.json loads over HTTP (no 404), then exercises search, city, style, free, date,
// and reset controls and prints a JSON summary.
import { spawn } from "node:child_process";

const [,, chromePath, url, port, searchTerm] = process.argv;
const chrome = spawn(chromePath, [
  "--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/hub-filters-${port}`,
  "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: "ignore" });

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
const pending = new Map();
let showsStatus = null;
const pageErrors = [];

ws.onmessage = m => {
  const d = JSON.parse(m.data);
  if (d.method === "Network.responseReceived" && d.params?.response?.url?.includes("shows.json")) {
    showsStatus = d.params.response.status;
  } else if (d.method === "Runtime.exceptionThrown") {
    pageErrors.push(d.params?.exceptionDetails?.text || "runtime exception");
  }
  if (pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise(r => {
  const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params }));
});

await send("Page.enable");
await send("Network.enable");
await send("Runtime.enable");
await send("Page.navigate", { url });
await sleep(1500);

const expr = `(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const titles = () => Array.from(document.querySelectorAll('#ch-list .ch-card-title')).map(e => e.textContent.trim());
  const countText = () => (document.getElementById('ch-count') || {}).textContent || '';

  // Wait briefly for shows.json fetch & filter wiring
  await sleep(300);
  const initial = titles();
  const initialCount = countText();

  // 1. Search filter
  const search = document.getElementById('ch-search');
  search.value = ${JSON.stringify(searchTerm)};
  search.dispatchEvent(new Event('input', { bubbles: true }));
  await sleep(250);
  const afterSearch = titles();
  const searchCount = countText();

  // Reset
  document.getElementById('ch-reset').click();
  await sleep(250);
  const afterReset1 = titles();

  // 2. City checkbox filter (uncheck first checked city)
  const boroChk = Array.from(document.querySelectorAll('.ch-boro-chk')).find(c => c.checked);
  let afterBoro = null;
  if (boroChk) {
    boroChk.checked = false;
    boroChk.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(200);
    afterBoro = titles();
    document.getElementById('ch-reset').click();
    await sleep(200);
  }

  // 3. Style checkbox filter (uncheck first checked style)
  const styleChk = Array.from(document.querySelectorAll('.ch-style-chk')).find(c => c.checked);
  let afterStyle = null;
  if (styleChk) {
    styleChk.checked = false;
    styleChk.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(200);
    afterStyle = titles();
    document.getElementById('ch-reset').click();
    await sleep(200);
  }

  // 4. Free only checkbox
  const freeChk = document.getElementById('ch-free');
  freeChk.checked = true;
  freeChk.dispatchEvent(new Event('change', { bubbles: true }));
  await sleep(200);
  const afterFree = titles();
  document.getElementById('ch-reset').click();
  await sleep(200);

  // 5. Date select ("today")
  const dateSel = document.getElementById('ch-date');
  dateSel.value = 'today';
  dateSel.dispatchEvent(new Event('change', { bubbles: true }));
  await sleep(200);
  const afterToday = titles();
  document.getElementById('ch-reset').click();
  await sleep(200);
  const finalTitles = titles();

  return {
    initial, initialCount,
    afterSearch, searchCount, afterReset1,
    afterBoro, afterStyle, afterFree, afterToday, finalTitles,
  };
})()`;

const r = (await send("Runtime.evaluate", { awaitPromise: true, returnByValue: true, expression: expr })).result;
if (r.exceptionDetails) {
  done({ error: r.exceptionDetails.exception?.description || "eval error", showsStatus, pageErrors }, 1);
}
done({ ...r.result.value, showsStatus, pageErrors }, 0);
