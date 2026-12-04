// Headless-Chrome check of the homepage map, driven over the DevTools protocol.
//   node tests/browser/map_view.mjs <chrome> <page.html> <port> <gl|leaflet>
// "gl" opens the MapLibre map; "leaflet" forces the fallback with ?mapengine=leaflet;
// "blocked" makes the MapLibre script fail to load, so the page has to fall back to Leaflet by itself.
// Prints JSON describing what the map showed after each step: open, filter, names toggle,
// venue click (popup links), drop a pin, Near Me, hide the map.
import { spawn } from "node:child_process";
const [,, chromePath, file, port, mode] = process.argv;
const chrome = spawn(chromePath, ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`,
  `--user-data-dir=${process.env.TMPDIR || "/tmp"}/map-view-${port}`, "--no-first-run",
  "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--window-size=1280,1000", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (out, code = 0) => { console.log(JSON.stringify(out)); chrome.kill(); process.exit(code); };
setTimeout(() => done({ error: "timeout" }, 1), 80000);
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
  const d = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (d.error) throw new Error(`${d.error.message}: ${expression.slice(0, 80)}`);
  const r = d.result;
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
const click = async (x, y) => {
  for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) {
    await send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
  }
};
const waitFor = async (expr, ms = 20000) => {
  for (let t = 0; t < ms; t += 200) { if (await evaluate(expr)) return true; await sleep(200); }
  return false;
};

await send("Page.enable");
if (mode === "blocked") {
  await send("Network.enable");
  await send("Network.setBlockedURLs", { urls: ["*maplibre-gl*"] });
}
await send("Emulation.setGeolocationOverride", { latitude: 42.3736, longitude: -71.1190, accuracy: 10 });
await send("Browser.grantPermissions", { permissions: ["geolocation"] }).catch(() => {});
await send("Page.navigate", { url: `file://${file}${mode === "leaflet" ? "?mapengine=leaflet" : ""}` });
await sleep(2500);

const out = { mode };
try {
  // ---- open the map ----
  await evaluate("document.getElementById('btn-view-map').click()");
  const ready = mode !== "gl"
    ? "!!(leafletMap && document.querySelectorAll('.custom-venue-icon').length)"
    : "!!((glMap && glMap.isStyleLoaded() && glMap.getSource('venues') && glMap.loaded()) || leafletMap)";
  out.opened = await waitFor(ready);
  if (out.opened && mode === "gl") await waitFor("!!(leafletMap ? document.querySelectorAll('.custom-venue-icon').length : glMap)");
  out.engine = await evaluate("mapEngine");
  const venueCount = out.engine === "leaflet"
    ? "document.querySelectorAll('.custom-venue-icon').length"
    : "glMap ? glMap.getSource('venues').serialize().data.features.length : -1";
  out.venuesOnMap = await evaluate(venueCount);
  out.badge = await evaluate("+document.getElementById('map-venue-count').textContent");
  out.colors = await evaluate("mapVenues.map(v => v.color)");

  // ---- a category filter takes its venues off the map, and back ----
  const chk = await evaluate(`(() => {
    const names = new Set(mapVenues.flatMap(v => v.events.map(e => e.title)));
    const li = Array.from(document.querySelectorAll('.event')).find(e => names.has((e.querySelector('.what a') || {}).textContent));
    const c = li && Array.from(document.querySelectorAll('.cat-chk')).find(c => c.checked && c.value === li.dataset.bucket);
    if (!c) return null;
    c.checked = false; c.dispatchEvent(new Event('change', { bubbles: true }));
    return c.value;
  })()`);
  await sleep(500);
  out.filterCategory = chk;
  out.venuesWithFilterOff = await evaluate(venueCount);
  await evaluate(`(() => { const c = Array.from(document.querySelectorAll('.cat-chk')).find(c => c.value === ${JSON.stringify(chk)});
    c.checked = true; c.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  await sleep(500);
  out.venuesFilterRestored = await evaluate(venueCount);

  // ---- names toggle ----
  if (out.engine === "gl") {
    out.labelsBefore = await evaluate("glMap.getLayoutProperty('venue-labels', 'visibility')");
    out.toggleTextBefore = await evaluate("document.getElementById('map-label-toggle-btn').textContent");
    await evaluate("document.getElementById('map-label-toggle-btn').click()");
    out.labelsAfterToggle = await evaluate("glMap.getLayoutProperty('venue-labels', 'visibility')");
    await evaluate("document.getElementById('map-label-toggle-btn').click()");
  }

  // ---- clicking a venue opens a popup whose event names link to the events ----
  await evaluate("document.getElementById('leaflet-map').scrollIntoView({ block: 'center' }), 0");
  await sleep(300);
  const target = await evaluate("mapVenues.findIndex(v => /Laugh Boston/.test(v.name))");
  if (out.engine === "gl") {
    await evaluate(`glMap.jumpTo({ center: [mapVenues[${target}].lng, mapVenues[${target}].lat], zoom: 15 }), 0`);
    await waitFor("glMap.loaded() && glMap.queryRenderedFeatures({ layers: ['venue-dots'] }).length > 0", 15000);
    const pt = await evaluate(`(() => { const r = document.getElementById('leaflet-map').getBoundingClientRect();
      const p = glMap.project([mapVenues[${target}].lng, mapVenues[${target}].lat]); return { x: r.left + p.x, y: r.top + p.y }; })()`);
    await click(pt.x, pt.y);
  } else {
    const pt = await evaluate(`(() => { leafletMap.setView([mapVenues[${target}].lat, mapVenues[${target}].lng], 16, { animate: false });
      const r = document.getElementById('leaflet-map').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    await sleep(400);
    await click(pt.x + 4, pt.y + 4);
  }
  await sleep(600);
  out.popupLinks = await evaluate(`Array.from(document.querySelectorAll('${out.engine === "gl" ? ".gl-venue-popup" : ".leaflet-popup"} a.popup-title'))
    .map(a => ({ text: a.textContent, href: a.getAttribute('href'), target: a.target }))`);
  out.panelVenue = await evaluate("document.getElementById('map-selected-venue').style.display !== 'none' ? document.getElementById('panel-venue-name').textContent : null");
  // A click on an event name opens it (in a new tab): no map handler swallows it.
  out.linkClickOpens = await evaluate(`(() => {
    const a = document.querySelector('${out.engine === "gl" ? ".gl-venue-popup" : ".leaflet-popup"} a.popup-title');
    if (!a) return null;
    let defaultPrevented = null;
    a.addEventListener('click', ev => { defaultPrevented = ev.defaultPrevented; ev.preventDefault(); }, { once: true });
    a.click();
    return defaultPrevented === false;
  })()`);

  // ---- drop a pin by tapping the map ----
  await evaluate("document.getElementById('btn-drop-pin').click()");
  await sleep(300);
  out.placingHint = await evaluate("!document.getElementById('pin-hint').hidden");
  const mid = await evaluate(`(() => { const r = document.getElementById('leaflet-map').getBoundingClientRect();
    return { x: r.left + r.width * 0.3, y: r.top + r.height * 0.7 }; })()`);
  await click(mid.x, mid.y);
  await sleep(700);
  out.pin = await evaluate("pinCoords");
  out.pinMarkerShown = await evaluate("!!document.querySelector('#leaflet-map .drop-pin-marker')");
  out.nearActiveAfterPin = await evaluate("nearMeActive");
  out.bannerAfterPin = await evaluate("((document.querySelector('.near-stream-banner') || {}).innerText || '').replace(/\\s+/g, ' ')");
  out.popupAfterPinTap = await evaluate(`document.querySelectorAll('${out.engine === "gl" ? ".gl-venue-popup" : ".leaflet-popup"}').length`);

  // ---- Near Me (geolocation emulated at Harvard Square) replaces the pin ----
  await evaluate("document.getElementById('btn-near-me').click()");
  await waitFor("nearMeActive && !pinCoords && !!userCoords", 8000);
  out.nearMe = await evaluate("({ active: nearMeActive, pin: pinCoords, me: userCoords })");
  out.pinMarkerAfterNearMe = await evaluate("!!document.querySelector('#leaflet-map .drop-pin-marker')");
  out.bannerNearMe = await evaluate("((document.querySelector('.near-stream-banner') || {}).innerText || '').replace(/\\s+/g, ' ')");

  // ---- recenter, then hide the map ----
  await evaluate("document.getElementById('map-recenter-btn').click()");
  await sleep(1200);
  out.centerAfterRecenter = await evaluate(out.engine === "gl"
    ? "(c => [c.lat, c.lng])(glMap.getCenter())" : "(c => [c.lat, c.lng])(leafletMap.getCenter())");
  await evaluate("toggleMap(false), 0");
  out.hiddenAfterToggle = await evaluate("document.getElementById('map-view-wrapper').style.display === 'none'");
} catch (e) {
  done({ ...out, error: String(e) }, 1);
}
done(out);
