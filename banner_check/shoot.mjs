import { spawn } from "node:child_process"; import fs from "node:fs";
fs.mkdirSync("shots", { recursive: true });
const srv = spawn("python3", ["-m", "http.server", "8123"], { stdio: "ignore" });
const chrome = spawn("google-chrome", ["--headless=new", "--no-sandbox", "--hide-scrollbars", "--remote-debugging-port=9333", "--user-data-dir=/tmp/cdp", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let tabs; for (let i = 0; i < 60 && !tabs; i++) { await sleep(500); tabs = await fetch("http://127.0.0.1:9333/json").then(r => r.json()).catch(() => null); }
const ws = new WebSocket(tabs.find(t => t.type === "page").webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const wait = {}, got = []; ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) wait[m.id](m.result); else if (m.method === "Network.responseReceived" && /banner|holidays/.test(m.params.response.url)) got.push(m.params.response.status + " " + m.params.response.url.split("8123/")[1]); };
const send = (method, params = {}) => new Promise(r => { wait[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
await send("Page.enable"); await send("Network.enable");
for (const [size, width, height, scale] of [["phone", 390, 844, 2], ["desktop", 1440, 900, 1]]) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: scale, mobile: size === "phone" });
  for (const kind of ["before", "after"]) {
    await send("Page.navigate", { url: `http://127.0.0.1:8123/chk_${kind}.html` }); await sleep(6000);
    for (const theme of ["light", "classic", "indie", "anime", "christmas", "newyearseve", "newyear", "halloween"]) {
      await send("Runtime.evaluate", { expression: `document.documentElement.setAttribute('data-theme','${theme}'); scrollTo(0,0); if(!window.__s){window.__s=document.head.appendChild(document.createElement('style'));__s.textContent='*,*::before,*::after{animation:none!important;transition:none!important}'}` });
      await sleep(900);
      const { data } = await send("Page.captureScreenshot", { format: "png" });
      fs.writeFileSync(`shots/${kind}-${theme}-${size}.png`, Buffer.from(data, "base64"));
    }
  }
}
console.log("loaded", JSON.stringify([...new Set(got)]));
chrome.kill(); srv.kill(); process.exit(0);
