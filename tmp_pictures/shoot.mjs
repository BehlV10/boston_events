import { spawn } from "node:child_process"; import fs from "node:fs";
const [,, base, out, ...jobs] = process.argv; const port = 9333;
const c = spawn(process.env.CHROME || "google-chrome", ["--headless=new","--no-sandbox",`--remote-debugging-port=${port}`,"--user-data-dir=/tmp/shoot","about:blank"],{stdio:"ignore"});
const sleep = ms => new Promise(r=>setTimeout(r,ms)); let t;
for (let i=0;i<80&&!t;i++){ try{ t=await(await fetch(`http://127.0.0.1:${port}/json`)).json() }catch{ await sleep(250) } }
const ws=new WebSocket(t.find(x=>x.type==="page").webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
let id=0; const p=new Map(); const errs=[]; ws.onmessage=m=>{const d=JSON.parse(m.data); if(d.method==="Runtime.exceptionThrown")errs.push(d.params.exceptionDetails.exception?.description||"err"); if(p.has(d.id)){p.get(d.id)(d.result);p.delete(d.id)}};
const send=(method,params={})=>new Promise(r=>{const i=++id;p.set(i,r);ws.send(JSON.stringify({id:i,method,params}))});
await send("Page.enable"); await send("Runtime.enable");
const js=async e=>(await send("Runtime.evaluate",{expression:e,awaitPromise:true,returnByValue:true})).result?.value;
for (const j of jobs){ const [name,path,w,h,scroll,click]=j.split("|");
  await send("Emulation.setDeviceMetricsOverride",{width:+w,height:+h,deviceScaleFactor:+w<500?2:1,mobile:+w<500});
  await send("Page.navigate",{url:base+path}); await sleep(4500);
  if(click) { await js(`document.querySelector(${JSON.stringify(click)}).click()`); await sleep(2500); }
  if(+scroll) { await js(`scrollTo(0,${scroll})`); await sleep(900); }
  const s=await send("Page.captureScreenshot",{format:"jpeg",quality:72}); fs.writeFileSync(`${out}/${name}.jpg`,Buffer.from(s.data,"base64"));
  console.log(name, await js("JSON.stringify([location.pathname+location.hash, document.documentElement.scrollWidth-innerWidth, document.querySelector('h1')?.textContent])"), errs.splice(0).join(" / ")); }
c.kill(); process.exit(0);
