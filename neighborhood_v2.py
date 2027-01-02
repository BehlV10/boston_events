"""How a neighborhood page looks: /neighborhoods/<slug>/ and /neighborhoods/mix/, which serves any of them together
(/neighborhoods/davis+union/). neighborhood_pages.py chooses the events, writes these pages and the files they read
(week.json, areas.json, shapes.json, standouts.json, panel.js, reddit.js). Colors, maps and T lines come from
neighborhood_themes.py.
"""

import json
from datetime import datetime
from html import escape

import comedy_hub
import event_panel
import follow_pages
import neighborhood_pages as N
import neighborhood_themes as T
import seo
import venue_pages
import near_words

_V2_CSS = """
  main { max-width:960px; }
  #hood {
    --hood-accent: var(--hood-accent-d, var(--accent));
    --hood-radius: 8px;
    --hood-rule: var(--fg);
  }
  [data-theme="light"] #hood {
    --hood-accent: var(--hood-accent-l, var(--accent));
  }
  #hood [hidden] { display:none !important; }

  .hood-hero { padding:18px 0 20px; border-bottom:1px solid var(--border); }
  #hood.is-combo .hood-hero { border-bottom:0; padding-bottom:16px; }
  .combo-rule { height:4px; width:100%; margin:0 0 10px; border-radius:1px; background:transparent; transition:background .2s ease; }

  .hood-hero-grid { display:grid; grid-template-columns:minmax(0,1.38fr) minmax(220px,.82fr); gap:24px; align-items:center; }
  .hood-hero-grid.no-map { grid-template-columns:minmax(0,1fr); }
  .hood-top { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin:0 0 12px; }
  .hood-crumb { font-size:14px; color:var(--muted); margin:0; }
  .hood-crumb a { color:var(--muted); text-decoration:none; } .hood-crumb a:hover { color:var(--fg); }
  .hood-kicker { display:flex; flex-wrap:wrap; align-items:center; gap:8px 10px; margin:0 0 10px;
    font-size:14px; color:var(--muted); }
  .tline-row { display:inline-flex; flex-wrap:wrap; gap:4px; align-items:center; }
  .tline { display:inline-flex; align-items:center; height:19px; padding:0 8px; border-radius:10px; font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;
    font-weight:700; font-size:13px; line-height:1; letter-spacing:0; text-transform:none; white-space:nowrap; }

  .hood-hero h1 { margin:0; font-family:inherit; font-size:16px; line-height:1.04; }
  .hood-hero h1 .pre, .hood-hero h1 .post { display:block; font-size:16px; font-weight:600; line-height:1.3; color:var(--muted); }
  .hood-hero h1 .pre { margin-bottom:6px; } .hood-hero h1 .post { margin-top:8px; }
  /* The one serif on the site: the neighborhood's own name */
  @font-face { font-family:"Fraunces"; font-weight:700; font-display:swap; src:url("/static/fonts/fraunces-700.woff2") format("woff2"); }
  .hood-hero h1 .name { display:block; font-family:"Fraunces","Iowan Old Style",Georgia,serif; font-weight:700;
    font-size:clamp(34px,4.6vw,50px); letter-spacing:-.02em; line-height:1.04; }
  .hood-deck { margin:12px 0 0; font-size:15px; color:var(--muted); max-width:54ch; line-height:1.5; }
  .hood-meta { color:var(--muted); font-size:13px; margin:12px 0 0; }
  .hood-meta a { color:var(--hood-accent); text-decoration:none; border-bottom:1px solid color-mix(in srgb, var(--hood-accent) 45%, transparent); }
  .hood-venues { margin:12px 0 0; font-size:13.5px; line-height:1.8; color:var(--muted); }
  .hood-venues a { color:var(--fg); text-decoration:none; border-bottom:1px solid var(--border); }
  .hood-venues a:hover { color:var(--hood-accent); border-color:var(--hood-accent); }

  .hood-map-card { background:var(--card); border:1px solid var(--border); border-radius:var(--hood-radius); padding:12px;
    display:flex; flex-direction:column; gap:6px; min-height:218px; }
  .hood-svg { width:100%; height:176px; display:block; }
  .hood-follow { display:flex; flex-wrap:wrap; gap:8px; margin:14px 0 0; }
  .hood-follow .fol { border-radius:var(--hood-radius); border-color:var(--hood-accent, var(--accent)); color:var(--fg); font-size:13px; }
  .hood-follow .fol:hover, .hood-follow .fol[aria-pressed="true"] { background:color-mix(in srgb, var(--hood-accent, var(--accent)) 18%, transparent); }
  #hood.is-combo .fol[data-fol] { display:none; }
  .hood-svg .ctx { fill:color-mix(in srgb, var(--fg) 5%, var(--card)); stroke:color-mix(in srgb, var(--fg) 24%, var(--card)); stroke-width:.8; stroke-linejoin:round; }
  .hood-svg [data-map-add] { cursor:pointer; }
  .hood-svg a.ctx:hover, .hood-svg a.ctx:focus-visible { fill:color-mix(in srgb, var(--hood-accent, var(--accent)) 26%, var(--card)); }
  .hood-svg .here, .hood-svg circle { pointer-events:none; }
  .hood-svg [data-map-area] { pointer-events:auto; }
  .ctx-name { font:600 7px sans-serif; text-anchor:middle; fill:var(--muted); pointer-events:none; paint-order:stroke; stroke:var(--card); stroke-width:2px; stroke-linejoin:round; }
  .hood-map-cap { display:flex; justify-content:space-between; gap:8px; font-size:13px; color:var(--muted); }

  .hood-near { padding:10px 0 12px; border-bottom:1px solid var(--border); }
  #hood .hood-near .lbl { margin-left:0; }
  .mix-add { display:contents; }
  .mix-add input { font:inherit; font-size:14px; box-sizing:border-box; height:34px; width:220px; padding:0 6px;
    border:0; border-bottom:1px solid var(--muted); border-radius:0; background:transparent; color:var(--fg); }
  .mix-add input:focus { border-bottom-color:var(--hood-accent); }
  .mix-row .chip span { white-space:nowrap; }
  .mix-note { margin:8px 0 0; font-size:14px; color:var(--muted); } .mix-note:empty { display:none; }

  /* Combined breakdown pulse bar */
  .pulse-wrap { margin:14px 0 4px; padding:12px 14px; background:var(--card); border:1px solid var(--border); border-radius:var(--hood-radius); }
  .pulse-top { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px; }
  .pulse-bar { display:flex; height:9px; border-radius:2px; overflow:hidden; gap:2px; margin-bottom:8px; }
  .pulse-seg { height:100%; cursor:pointer; transition:opacity .15s ease; }
  .pulse-seg:hover { opacity:.8; }
  .pulse-legend { display:flex; flex-wrap:wrap; gap:8px 16px; font-size:13px; }
  .pulse-key { background:none; border:0; padding:2px 0; font:inherit; color:var(--fg); cursor:pointer;
    display:inline-flex; align-items:center; gap:6px; border-bottom:2px solid transparent; }
  .pulse-key.active { border-bottom-color:var(--fg); font-weight:600; }
  .pulse-swatch { width:9px; height:9px; border-radius:2px; display:inline-block; }
  .split-toggle { display:inline-flex; border:1px solid var(--border); border-radius:var(--hood-radius); overflow:hidden; }
  .split-toggle button { border:0; background:transparent; color:var(--muted); padding:3px 9px; font:inherit; font-size:13px; cursor:pointer; }
  .split-toggle button.active { background:var(--fg); color:var(--bg); font-weight:600; }
  .split-cols { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:26px; margin-top:20px; }
  .split-col-head { display:flex; align-items:baseline; justify-content:space-between; padding-bottom:6px;
    border-bottom:3px solid var(--col-accent, var(--hood-accent)); margin-bottom:6px; }
  .split-col-head h2 { margin:0; font-family:var(--head); font-size:26px; }
  .split-cols .day h2 { font-size:22px; margin-top:20px; }
  .split-col-head span { font-size:13px; color:var(--muted); }

  /* Editorial filter bar */
  .hood-bar { display:none; } .hood-js .hood-bar { display:block; }
  .hood-bar { position:sticky; top:0; z-index:5; background:var(--bg); padding:10px 0 0; margin:0; border-bottom:1px solid var(--border); }
  .hood-find { padding-bottom:10px; }
  .hood-find input, .hood-find select { font:inherit; font-size:14px; box-sizing:border-box; height:34px; padding:0 8px;
    border:0; border-bottom:1px solid var(--border); border-radius:0; background:transparent; color:var(--fg); }
  .hood-find input:focus, .hood-find select:focus { border-bottom-color:var(--hood-accent); }
  .hood-find input { flex:1 1 0; min-width:0; } .hood-find select { flex:0 0 auto; cursor:pointer; }
  .hood-find .chip { flex:0 0 auto; min-height:34px; padding:0 12px; font-size:13px; }
  .hood-find [aria-pressed="true"], .hood-find select.on { background:var(--fg); color:var(--bg); border-color:var(--fg); }

  .hood-map { margin:14px 0 0; } .hood-map p { margin:6px 0 0; font-size:13px; color:var(--muted); }
  #hood-map { position:relative; z-index:0; height:380px; border:1px solid var(--border); border-radius:var(--hood-radius); overflow:hidden; background:var(--card); }
  html:not([data-theme="light"]) #hood-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  #hood-map .leaflet-popup-content-wrapper, #hood-map .leaflet-popup-tip { background:var(--card); color:var(--fg); }
  #hood-map .leaflet-popup-content { margin:12px 14px; font-size:13px; }
  .pin-list { list-style:none; margin:4px 0 0; padding:0; }
  .pin-list button { display:block; width:100%; padding:7px 0; border:0; background:none; color:var(--fg); font:inherit; line-height:1.35; text-align:left; cursor:pointer; }
  .pin-list button:hover { color:var(--hood-accent); } .pin-list span { color:var(--muted); }

  #hood .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  #hood .hood-chips { gap:6px 16px; align-items:baseline; }
  #hood .lbl { font-size:13px; color:var(--muted); margin:0 2px 0 4px; white-space:nowrap; }
  .chip { display:inline-flex; align-items:center; gap:6px; padding:5px 10px; border-radius:var(--hood-radius); font:inherit;
    font-size:13px; line-height:1.2; border:1px solid var(--border); background:transparent; color:var(--fg);
    cursor:pointer; text-decoration:none; white-space:nowrap; }
  .chip:hover { border-color:var(--hood-accent); color:var(--hood-accent); }
  .chip span { color:var(--muted); font-size:13px; }
  .chip.here { background:var(--fg); color:var(--bg); border-color:var(--fg); cursor:default; }
  .chip.near[aria-pressed="true"] { background:var(--chip-accent, var(--hood-accent));
    border-style:solid; border-color:var(--chip-accent, var(--hood-accent)); color:var(--chip-ink, #0c0e14); }
  [data-theme="light"] .chip.near[aria-pressed="true"] { color:var(--chip-ink, #fff); }
  .chip.near[aria-pressed="true"] span { color:inherit; }

  .hood-chips .chip.f[data-k="day"] { border:0; border-bottom:2px solid transparent; border-radius:0;
    padding:4px 0 10px; margin-bottom:-1px; color:var(--muted); font-weight:500; }
  .hood-chips .chip.f[data-k="day"]:hover { color:var(--fg); }
  .hood-chips .chip.f[data-k="day"][aria-pressed="true"] { color:var(--fg); border-bottom-color:var(--hood-accent); font-weight:600; background:none; }
  .hood-chips .chip.f:not([data-k="day"]) { border:0; border-radius:0; padding:4px 0 10px; color:var(--muted); font-size:13px; }
  .hood-chips .chip.f:not([data-k="day"]):hover { color:var(--fg); }
  .hood-chips .chip.f:not([data-k="day"])[aria-pressed="true"] { background:none; color:var(--hood-accent);
    font-weight:600; text-decoration:underline; text-underline-offset:4px; }

  .hood-search { margin-left:auto; }
  .hood-search input { font:inherit; font-size:13px; padding:4px 4px; border:0; border-bottom:1px solid var(--border);
    border-radius:0; width:195px; background:transparent; color:var(--fg); }
  .hood-search input:focus { border-bottom-color:var(--hood-accent); }
  .js-only { display:none !important; } .hood-js .js-only { display:flex !important; }
  .hood-count { font-size:14px; color:var(--muted); margin:12px 0 0; }
  .hood-clear { padding:4px 0; border:0; background:none; color:var(--hood-accent); font:inherit; cursor:pointer; text-decoration:underline; }
  .hood-count .hood-clear { margin-left:6px; }

  /* Standouts strip: crisp sans-serif titles (never wide display fonts) */
  .hood-standouts { margin:22px 0 6px; }
  .st-h { font-size:17px; font-weight:700; margin:0 0 10px; }
  .st-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; }
  .st-card { background:var(--card); border:1px solid var(--border);
    border-radius:var(--hood-radius); padding:13px 15px; display:flex; flex-direction:column; gap:6px; cursor:pointer; }
  .st-top { display:flex; justify-content:space-between; gap:8px; font-size:13px; color:var(--muted); }
  .st-badge { color:var(--hood-accent); font-weight:600; }
  .st-card h3 { margin:2px 0 2px; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
    font-size:16px; line-height:1.28; font-weight:600; letter-spacing:-.01em; }
  .st-card h3 a { color:var(--fg); text-decoration:none; } .st-card h3 a:hover { text-decoration:underline; }
  .st-foot { margin:auto 0 0; padding-top:8px; border-top:1px solid var(--border); font-size:12.5px; color:var(--muted); }
  .st-foot strong { color:var(--fg); font-weight:500; }
  .st-area { display:flex; align-items:center; gap:6px; margin-top:4px; font-size:13px; }
  .st-area i { width:8px; height:8px; flex:none; }

  /* Day schedule & rows */
  .day h2 { font-family:var(--head); font-size:32px; line-height:1.05; margin:32px 0 0; padding-bottom:7px;
    border-bottom:2px solid var(--hood-rule); display:flex; justify-content:space-between; align-items:baseline; gap:10px; }
  .day h2 span { font-size:14px; font-weight:400; color:var(--muted); }
  .evs { list-style:none; margin:0; padding:0; }
  .ev { position:relative; cursor:pointer; display:grid; grid-template-columns:64px 58px minmax(0,1fr) 40px; gap:14px;
    align-items:start; padding:13px 0; border-bottom:1px solid var(--border); }
  .ev[data-no-img] { grid-template-columns:64px minmax(0,1fr) 40px; }
  .ev.has-stripe { padding-left:13px; }
  .ev.has-stripe::before { content:""; position:absolute; left:0; top:11px; bottom:11px; width:3px;
    background:var(--row-accent, var(--hood-accent)); border-radius:1px; }
  .ev-t { font-size:15px; font-weight:600; font-variant-numeric:tabular-nums; padding-top:2px; }
  .ev-t small { display:block; font-size:13px; font-weight:400; color:var(--muted); }
  .ev-img { position:relative; width:58px; height:58px; border-radius:var(--hood-radius); overflow:hidden; display:flex;
    align-items:center; justify-content:center; background:var(--card); border:1px solid var(--border); color:var(--muted); }
  .ev-img svg { width:20px; height:20px; opacity:.55; }
  .ev-img img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .ev-ico { width:13px; height:13px; color:var(--muted); flex:none; opacity:.7; }
  .ev-b h3 { margin:0; font-size:15.5px; font-weight:600; line-height:1.3; }
  .ev-b h3 a { color:var(--fg); text-decoration:none; } .ev-b h3 a:hover { text-decoration:underline; }
  .ev-v { margin:3px 0 0; font-size:13.5px; color:var(--muted); }
  .ev-v a { color:var(--fg); text-decoration:none; border-bottom:1px solid var(--border); }
  .ev-x { margin:5px 0 0; font-size:14px; color:var(--muted); display:flex; flex-wrap:wrap; gap:6px 8px; align-items:center; }
  .tag { padding:1px 6px; border-radius:var(--hood-radius); background:transparent; border:1px solid var(--border); color:var(--fg); }
  .tag.free { border-color:transparent; background:color-mix(in srgb, var(--hood-accent) 14%, transparent); color:var(--hood-accent); font-weight:600; }
  .ev-x .also { font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; color:var(--muted); }
  .tag.area { border-color:color-mix(in srgb, var(--row-accent, var(--hood-accent)) 45%, transparent); color:var(--row-accent, var(--hood-accent)); }
  .tag.now { border-color:transparent; background:color-mix(in srgb, var(--hood-accent) 14%, transparent); color:var(--hood-accent); font-weight:600; }
  .hood-empty { margin:0; padding:20px 0; color:var(--muted); }
  .hood-about { margin:36px 0 0; color:var(--muted); font-size:14px; }
  .hood-about summary { cursor:pointer; color:var(--fg); }
  .hood-about p { max-width:680px; }
  .nearby { margin-top:36px; }
  .nearby h2 { font-family:var(--head); font-size:26px; margin:0 0 14px; }
  .nearby ul { list-style:none; padding:0; }
  .nearby li a { display:inline-block; }
  @media (max-width:760px) {
    .hood-hero-grid { grid-template-columns:minmax(0,1fr); gap:16px; }
    .hood-map-card { min-height:172px; }
    .hood-svg { height:186px; }
    .split-cols { grid-template-columns:minmax(0,1fr); }
    .nearby li a { padding:11px 14px; }
  }
  .nearby p { margin:14px 0 0; font-size:14px; } .nearby p a { color:var(--hood-accent); text-decoration:none; }
  .rd-open { margin:14px 0 0; }
  #hood-reddit { margin:12px 0 0; padding:16px; border:1px solid var(--border); border-radius:var(--hood-radius); background:var(--card); font-size:14px; }
  #hood-reddit h2 { margin:0 0 4px; font-size:17px; } #hood-reddit p { margin:0 0 12px; color:var(--muted); }
  #hood-reddit p:last-child { margin:10px 0 0; }
  #hood-reddit select, #hood-reddit .rd-f input, #hood-reddit textarea { font:inherit; font-size:16px; color:var(--fg); background:var(--bg);
    border:1px solid var(--border); border-radius:var(--hood-radius); padding:6px 8px; }
  #hood-reddit .rd-f { display:block; margin:0 0 10px; color:var(--muted); font-size:13px; }
  #hood-reddit .rd-f input, #hood-reddit textarea { display:block; box-sizing:border-box; width:100%; margin-top:4px; }
  #hood-reddit textarea { font:13px/1.45 ui-monospace,Menlo,Consolas,monospace; resize:vertical; }
  #hood-reddit .chip.here { cursor:pointer; } #hood-reddit .chip:disabled { opacity:.5; cursor:default; }
  .rd-row { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:0 0 10px; }
  #hood-reddit .rd-slide span { color:var(--fg); font-size:14px; } #hood-reddit .rd-slide b { margin-left:6px; }
  #hood-reddit .rd-slide input { padding:0; height:28px; border:0; background:none; accent-color:var(--hood-accent); cursor:pointer; }
  #hood-reddit .rd-chars { margin:-4px 0 12px; font-size:13px; font-variant-numeric:tabular-nums; }
  #hood-reddit .rd-chars.over { color:#e5484d; font-weight:600; }
  .rd-check { display:flex; gap:8px; align-items:center; margin:0 0 12px; }
  .rd-on .ev { grid-template-columns:24px 64px 58px minmax(0,1fr) 40px; }
  .rd-on .ev[data-no-img] { grid-template-columns:24px 64px minmax(0,1fr) 40px; }
  .ev-pick { width:20px; height:20px; margin:3px 0 0; accent-color:var(--hood-accent); }
  @media (max-width:640px) {
    /* The first event has to be near: a shorter top, and the standouts in one row to swipe */
    .hood-hero { padding:10px 0 14px; } .hood-top { flex-wrap:nowrap; margin:0 0 10px; } .hood-crumb { min-width:0; }
    .hood-hero h1 .pre { margin-bottom:3px; } .hood-hero h1 .post { margin-top:4px; }
    .hood-deck { margin-top:8px; font-size:14px; } .hood-meta, .hood-venues, .hood-follow { margin-top:8px; }
    .hood-hero-grid { gap:12px; } .hood-map-card { min-height:0; padding:8px; } .hood-svg { height:132px; }
    .hood-standouts { margin:14px 0 0; } .st-h { margin:0 0 8px; }
    .st-grid { display:flex; gap:10px; overflow-x:auto; scroll-snap-type:x proximity; scrollbar-width:none; }
    .st-grid::-webkit-scrollbar { display:none; }
    .st-card { flex:0 0 78%; box-sizing:border-box; padding:10px 12px; scroll-snap-align:start; }
    .st-foot { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .day h2 { margin-top:22px; }
    .rd-on .ev { grid-template-columns:22px 50px 48px minmax(0,1fr) 40px; }
    .rd-on .ev[data-no-img] { grid-template-columns:22px 50px minmax(0,1fr) 40px; }
    .ev { grid-template-columns:50px 48px minmax(0,1fr) 40px; gap:10px; }
    .ev[data-no-img] { grid-template-columns:50px minmax(0,1fr) 40px; }
    .ev-img { width:48px; height:48px; }
    .hood-search input { width:138px; }
    #hood .row { flex-wrap:nowrap; } #hood .mix-row { flex-wrap:wrap; }
    .mix-row .chip { min-height:42px; max-width:100%; white-space:normal; text-align:left; } .mix-add input { height:42px; font-size:16px; flex:1 1 180px; }
    .hood-js .hood-bar { display:contents; }
    .hood-find { position:sticky; top:0; z-index:5; background:var(--bg); padding:8px 0; margin:4px 0 0; }
    .hood-find input, .hood-find select { height:42px; font-size:16px; } .hood-find select { width:116px; padding:0 6px; }
    .hood-find .chip { min-height:42px; }
    .hood-chips { padding:2px 0 0; border-bottom:1px solid var(--border); }
    #hood-map { height:300px; } .pin-list button { padding:11px 0; }
    .ev-v, .ev-x { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .ev-x { flex-wrap:nowrap; } .ev-x .tag { flex:0 0 auto; } .ev-x .also { min-width:0; overflow:hidden; text-overflow:ellipsis; }
    #hood [data-fade] { overflow-x:auto; white-space:nowrap; scrollbar-width:none; }
    #hood [data-fade]::-webkit-scrollbar { display:none; }
    #hood [data-fade].more { -webkit-mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); mask-image:linear-gradient(to right, #000 calc(100% - 44px), transparent); }
  }
""" + event_panel.CSS + "  .ev-panel .ev-where a { color:var(--hood-accent, var(--accent)); }\n"


_V2_JS = r"""<script>
(function(){
var root=document.getElementById('hood'); if(!root) return;
document.documentElement.classList.add('hood-js');
var me=root.getAttribute('data-slug'), base=root.getAttribute('data-base');
var list=document.getElementById('hood-list'), countEl=document.getElementById('hood-count');
var serverHTML=list.innerHTML, on=[], day='week', cat='', free=false, words=[], hours='', cache={}, names={}, rd=null;
var find=document.getElementById('hood-find'), hourSel=document.getElementById('hood-hours'), clears=document.querySelectorAll('.hood-clear');
var mapBox=document.getElementById('hood-map'), mapBtn=document.getElementById('hood-map-btn'), mapNote=document.getElementById('hood-map-note'), map=null, pins=null, panel=null;
var heroMap=document.getElementById('hood-hero-map'), serverMapHTML=heroMap?heroMap.innerHTML:'', comboRule=document.getElementById('hood-combo-rule'), pulseEl=document.getElementById('hood-pulse'), standoutsEl=document.getElementById('hood-standouts');
var short={}, home=location.pathname, drawn=0, shapes=null, shapesReq=null, focusArea='', splitView=false, lastRows=[], lastSvgKey='', colors={}, labels={};
document.querySelectorAll('.chip.near').forEach(function(a){var s=a.getAttribute('data-slug'); names[s]=a.getAttribute('data-name'); short[s]=a.getAttribute('data-short');});
var mixData=document.getElementById('mix-areas'), mix=mixData?JSON.parse(mixData.textContent):null, edited=false;
if(mix) Object.keys(mix.areas).forEach(function(s){names[s]=mix.areas[s][0]; short[s]=mix.areas[s][1];});
function slugs(){return me?[me].concat(on):on.slice();}
function label(s){return s===me?'':names[s];}
function placeNames(){return slugs().map(function(s){return s===me?root.getAttribute('data-name'):names[s];});}
function joined(a){return a.length>1?a.slice(0,-1).join(', ')+' and '+a[a.length-1]:a[0]||'';}
__ROW_JS__
function isLight(){return document.documentElement.getAttribute('data-theme')==='light';}
function hoodHref(s){return '../'+s+'/';}
function areaColor(slug){
  if(colors[slug]) return colors[slug];
  if(shapes&&shapes.hoods&&shapes.hoods[slug]) return shapes.hoods[slug].a[isLight()?0:1];
  return getComputedStyle(root).getPropertyValue('--hood-accent').trim()||'#2D6A4F';
}
__MAP_JS__
function tell(want){
  var used=[], light=isLight(), byLabel={};
  function gap(c){return used.reduce(function(m,u){return Math.min(m,apart(c,u));},999);}
  colors={}; labels={};
  if(want.length<2) return;
  want.forEach(function(s){
    var c=areaColor(s);
    if(gap(c)<70) SPARE.forEach(function(p){var x=p[light?0:1]; if(gap(x)>gap(c)) c=x;});
    used.push(c); colors[s]=c;
    var l=areaShort(s); (byLabel[l]=byLabel[l]||[]).push(s);
  });
  // The same short name twice: say what follows it instead
  Object.keys(byLabel).forEach(function(l){ if(byLabel[l].length>1) byLabel[l].forEach(function(s){
    var name=s===me?root.getAttribute('data-name'):names[s]||l; if(name.indexOf(l+'-')===0) labels[s]=name.slice(l.length+1);});});
}
// Black or white, whichever reads better on a color
function inkOn(c){
  var p=rgb(c); if(!p) return '';
  p=p.map(function(v){v/=255; return v<=.03928?v/12.92:Math.pow((v+.055)/1.055,2.4);});
  return .2126*p[0]+.7152*p[1]+.0722*p[2]>.183?'#0c0e14':'#fff';
}
function areaShort(slug){
  if(labels[slug]) return labels[slug];
  if(shapes&&shapes.hoods&&shapes.hoods[slug]) return shapes.hoods[slug].s;
  return slug===me?(root.getAttribute('data-short')||root.getAttribute('data-name')):names[slug]||slug;
}
function loadShapes(){
  if(shapes) return Promise.resolve(shapes);
  if(!shapesReq) shapesReq=fetch('../shapes.json').then(function(r){return r.ok?r.json():null;}).then(function(d){shapes=d; return d;}).catch(function(){return null;});
  return shapesReq;
}
var stData=null, stReq=null, serverStandouts=standoutsEl?standoutsEl.innerHTML:'', stKey='';
function loadStandouts(){
  if(!stReq) stReq=fetch('../standouts.json').then(function(r){return r.ok?r.json():null;}).then(function(d){stData=d;}).catch(function(){stReq=null;});
  return stReq;
}
// Standouts across combined neighborhoods, from the listings showing now: the best of each area, then the best of the rest.
// One per venue, and different kinds of events while there are enough (_standouts_html() does this for one area).
function comboStandouts(want,shown){
  var good={}, picks=[], venues={}, cats={}, max=want.length>3?6:3;
  want.forEach(function(s){((stData&&stData.ids[s])||[]).forEach(function(id){good[id]=1;});});
  var rows=lastRows.filter(function(x){return shown[x[0].id];});
  var ranked=rows.filter(function(x){return good[x[0].id];}).sort(function(a,b){return (b[0].q||0)-(a[0].q||0)||(a[0].t<b[0].t?-1:a[0].t>b[0].t?1:0);});
  function take(x,anyKind){
    var v=(x[0].v||'').toLowerCase(), c=x[0].c;
    if(picks.length>=max||picks.indexOf(x)>=0||(v&&venues[v])||(!anyKind&&c&&cats[c])) return false;
    picks.push(x); venues[v]=1; cats[c]=1; return true;
  }
  if(!focusArea) want.forEach(function(s){
    var here=ranked.filter(function(x){return x[1].indexOf(s)>=0;});
    if(!picks.some(function(x){return x[1].indexOf(s)>=0;})&&!here.some(function(x){return take(x);})) here.some(function(x){return take(x,true);});});
  ranked.forEach(function(x){take(x);}); ranked.forEach(function(x){take(x,true);});
  if(rows.length<4||picks.length<2) picks=[];
  var key=isLight()+'|'+want.join('+')+'|'+picks.map(function(x){return x[0].id;}).join(',');
  standoutsEl.hidden=!picks.length; if(key===stKey) return; stKey=key;
  picks.sort(function(a,b){return (b[0].q||0)-(a[0].q||0);});
  standoutsEl.innerHTML='<h2 class="st-h">Standouts this week</h2><div class="st-grid">'+picks.map(function(x){
    var r=x[0], s=focusArea&&x[1].indexOf(focusArea)>=0?focusArea:x[1][0], when=new Date(r.d+'T12:00:00Z').toLocaleDateString('en-US',{weekday:'short',month:'short',day:'numeric',timeZone:'UTC'})+(r.w?' \u00b7 '+r.w+' '+r.m:'');
    return '<article class="st-card" data-ref="'+esc(r.id)+'" style="border-top-color:'+areaColor(s)+'"><div class="st-top"><span>'+esc(when)+'</span><span class="st-badge">'+esc(r.f?'Free':r.p||(stData.cats[r.c]||''))+'</span></div>'
      +'<h3><a href="'+esc(r.u||base)+'" target="_blank" rel="noopener">'+esc(r.n)+'</a></h3><p class="st-foot"><strong>'+esc([r.v,r.s].filter(Boolean).join(' \u00b7 '))+'</strong>'
      +(want.length>1?'<span class="st-area"><i style="background:'+areaColor(s)+'"></i>'+esc(x[1].map(areaShort).join(' + '))+'</span>':'')+'</p></article>';}).join('')+'</div>';
}
function load(slug){
  if(!cache[slug]) cache[slug]=fetch('../'+slug+'/week.json').then(function(r){return r.ok?r.json():[];}).catch(function(){return [];});
  return cache[slug];
}
function plain(s){return (String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g))||[];}
function matches(li){
  if(!words.length) return true;
  if(!li._t) li._t=' '+plain(li.querySelector('.ev-b').textContent+' '+li.getAttribute('data-cat')).join(' ');
  return words.every(function(w,i){return li._t.indexOf(' '+w)>=0||nearWord(li._t.trim(),w,i,words);});
}
function partOf(h){return h<6||h>=21?'late':h<12?'morning':h<17?'afternoon':'evening';}
function inHours(li){var h=li.getAttribute('data-hr'); return !hours||(h!==null&&partOf(+h)===hours);}
function areAdjacent(want){
  if(!shapes||!shapes.hoods||want.length<2) return true;
  var boxes=want.map(function(s){
    var h=shapes.hoods[s]; if(!h||!h.p) return null;
    var x0=999,y0=999,x1=-999,y1=-999;
    h.p.forEach(function(r){r.forEach(function(p){if(p[0]<x0)x0=p[0];if(p[0]>x1)x1=p[0];if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];});});
    return [x0,y0,x1,y1];
  }).filter(Boolean);
  if(boxes.length<2) return true;
  var reached=[boxes.shift()];   // walk out from the first: two far-apart pairs are not one piece
  for(var i=0;i<reached.length;i++) boxes=boxes.filter(function(b){
    var a=reached[i], touch=a[0]<=b[2]+0.012&&a[2]>=b[0]-0.012&&a[1]<=b[3]+0.012&&a[3]>=b[1]-0.012;
    if(touch) reached.push(b);
    return !touch;
  });
  return !boxes.length;
}
function centroid(polys){
  var sx=0,sy=0,n=0;
  polys.forEach(function(r){r.forEach(function(p){sx+=p[0];sy+=p[1];n++;});});
  return n?[sx/n,sy/n]:[-71.08,42.36];
}
function renderComboSVG(want){
  if(!heroMap||!shapes||!shapes.hoods) return;
  var active=want.filter(function(s){return shapes.hoods[s]&&shapes.hoods[s].p;});
  if(!active.length){if(serverMapHTML&&lastSvgKey!=='empty'){heroMap.innerHTML=serverMapHTML; lastSvgKey='empty';} return;}
  var seenPts={}, pinPts=[];
  list.querySelectorAll('.ev:not([hidden])').forEach(function(li){
    var ll=li.getAttribute('data-ll'); if(!ll) return;
    var parts=ll.split(',').map(Number), key=parts[0].toFixed(4)+','+parts[1].toFixed(4);
    if(seenPts[key]) return; seenPts[key]=1;
    pinPts.push([parts[1],parts[0],(li.getAttribute('data-area-slug')||active[0]).split(' ')[0],li.hasAttribute('data-border')]);
  });
  var svgKey=active.join('+')+'|'+focusArea+'|'+isLight()+'|'+pinPts.join(';');
  if(svgKey===lastSvgKey) return;
  lastSvgKey=svgKey;
  var W=300,H=176,adj=areAdjacent(active);
  var x0=999,y0=999,x1=-999,y1=-999;
  function exp(r){r.forEach(function(p){if(p[0]<x0)x0=p[0];if(p[0]>x1)x1=p[0];if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];});}
  active.forEach(function(s){shapes.hoods[s].p.forEach(exp);});
  var cosLat=Math.cos(((y0+y1)/2)*Math.PI/180), dx=Math.max((x1-x0)*cosLat,0.004), dy=Math.max(y1-y0,0.004);
  var zoom=active.length>1?.76:.62;   // the rest of the map shows what's around
  var sc=Math.min(W*zoom/dx,H*zoom/dy), ox=(W-dx*sc)/2, oy=(H-dy*sc)/2;
  function proj(p){return [(ox+(p[0]-x0)*cosLat*sc).toFixed(1),(H-oy-(p[1]-y0)*sc).toFixed(1)];}
  function unproj(x,y){return [x0+(x-ox)/(cosLat*sc),y0+(H-oy-y)/sc];}
  function pathOf(r){return 'M'+r.map(function(p){return proj(p).join(',');}).join('L')+'Z';}
  var svg='<svg class="hood-svg" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="Map of these neighborhoods and the ones around them">', near;
  // A name wider than its own area gives way to a nickname
  function nameOf(s){var h=shapes.hoods[s], xs=[], t=areaShort(s); h.p.forEach(function(r){r.forEach(function(p){xs.push(+proj(p)[0]);});}); return !labels[s]&&h.k&&t.length*5.2>Math.max.apply(null,xs)-Math.min.apply(null,xs)?h.k:t;}
  near=around(active,proj,unproj,W,H,active.length<2?[]:active.map(function(s){var c=proj(centroid(shapes.hoods[s].p)); return [+c[0],+c[1]-3,nameOf(s).length*2.6+2];}));
  svg+=near[0];
  active.forEach(function(s){shapes.hoods[s].p.forEach(function(r){svg+='<path class="here" d="'+pathOf(r)+'" fill="var(--card)"/>';});});
  if(!adj){
    var pts=active.map(function(s){return proj(centroid(shapes.hoods[s].p));});
    for(var i=0;i<pts.length-1;i++) svg+='<line x1="'+pts[i][0]+'" y1="'+pts[i][1]+'" x2="'+pts[i+1][0]+'" y2="'+pts[i+1][1]+'" stroke="currentColor" stroke-opacity=".42" stroke-width="1.4" stroke-dasharray="3 4"/>';
  }
  active.forEach(function(s){
    var col=areaColor(s), dim=focusArea&&focusArea!==s&&focusArea!=='border';
    shapes.hoods[s].p.forEach(function(r){
      svg+='<path d="'+pathOf(r)+'" fill="'+col+'" fill-opacity="'+(dim?'.06':'.18')+'" stroke="'+col+'" stroke-width="'+'2'+'" stroke-linejoin="round" '+(active.length>1?'style="cursor:pointer" data-map-area="'+esc(s)+'"><title>Remove '+esc(shapes.hoods[s].n)+'</title></path>':'class="here"/>');
    });
  });
  pinPts.forEach(function(p){
    var pt=proj([p[0],p[1]]), col=p[3]?'var(--fg)':areaColor(p[2]);
    svg+='<circle cx="'+pt[0]+'" cy="'+pt[1]+'" r="3" fill="'+col+'" stroke="var(--bg)" stroke-width="1"/>';
  });
  if(active.length>1){
    active.forEach(function(s){
      var pt=proj(centroid(shapes.hoods[s].p));
      svg+='<text x="'+pt[0]+'" y="'+pt[1]+'" text-anchor="middle" font-size="8.5" font-weight="600" fill="var(--fg)" style="pointer-events:none;text-shadow:0 1px 3px var(--bg),0 -1px 3px var(--bg)">'+esc(nameOf(s).toUpperCase())+'</text>';
    });
  }
  svg+=near[1]+'</svg><div class="hood-map-cap"><span>'+(active.length>1?'Pick to add or remove':'Pick an area to add it')+'</span><span>'+pinPts.length+' venue'+(pinPts.length===1?'':'s')+' mapped</span></div>';
  heroMap.innerHTML=svg;
  heroMap.querySelectorAll('[data-map-area]').forEach(function(p){
    p.addEventListener('click',function(){
      // Picked again, an area comes off, as on My Feed's map; the breakdown under the map is what shows one alone
      var s=p.getAttribute('data-map-area'), chip=document.querySelector('.chip.near[data-slug="'+s+'"]');
      if(chip) chip.click();
      else location.href='../'+(on.length>1?on.map(function(x){return short[x]||x;}).join('+'):on[0])+'/';   // the area this page is about
    });
  });
}
function renderPulse(want){
  if(!pulseEl) return;
  if(want.length<2){pulseEl.hidden=true; pulseEl.innerHTML=''; return;}
  var counts={}, only={}, borderN=0, total=lastRows.length;   // counts: all of an area's events; only: those in no other area here
  want.forEach(function(s){counts[s]=only[s]=0;});
  lastRows.forEach(function(x){x[1].forEach(function(s){counts[s]++;}); if(x[2]) borderN++; else only[x[1][0]]++;});
  var toggle=want.length===2?'<div class="split-toggle"><button type="button" data-split="0" class="'+(splitView?'':'active')+'">Unified</button><button type="button" data-split="1" class="'+(splitView?'active':'')+'">Side by side</button></div>':'';
  var segs=want.map(function(s){return '<div class="pulse-seg" data-focus="'+esc(s)+'" style="flex:'+Math.max(only[s],0.3)+';background:'+areaColor(s)+'" title="'+esc(areaShort(s))+': '+counts[s]+'"></div>';}).join('')
    +(borderN?'<div class="pulse-seg" data-focus="border" style="flex:'+borderN+';background:repeating-linear-gradient(45deg,var(--fg),var(--fg) 4px,transparent 4px,transparent 8px)" title="On the border: '+borderN+'"></div>':'');
  var keys='<button type="button" class="pulse-key'+(focusArea===''?' active':'')+'" data-focus="">All ('+total+')</button>'
    +want.map(function(s){return '<button type="button" class="pulse-key'+(focusArea===s?' active':'')+'" data-focus="'+esc(s)+'"><span class="pulse-swatch" style="background:'+areaColor(s)+'"></span>'+esc(areaShort(s))+' ('+counts[s]+')</button>';}).join('')
    +(borderN?'<button type="button" class="pulse-key'+(focusArea==='border'?' active':'')+'" data-focus="border"><span class="pulse-swatch" style="border:1.5px dashed var(--fg)"></span>On the border ('+borderN+')</button>':'');
  pulseEl.innerHTML='<div class="pulse-top"><span class="lbl" style="margin:0">Combined breakdown · click to isolate</span>'+toggle+'</div><div class="pulse-bar">'+segs+'</div><div class="pulse-legend">'+keys+'</div>';
  pulseEl.hidden=false;
  pulseEl.querySelectorAll('[data-focus]').forEach(function(b){
    b.addEventListener('click',function(){var v=b.getAttribute('data-focus'); focusArea=focusArea===v?'':v; renderPulse(want); apply();});
  });
  pulseEl.querySelectorAll('[data-split]').forEach(function(b){
    b.addEventListener('click',function(){var v=b.getAttribute('data-split'); splitView=v==='1'; renderList(want); renderPulse(want); apply(); pulseEl.querySelector('[data-split="'+v+'"]').focus({preventScroll:true});});
  });
}
// Rows under a heading for each day
function daysHTML(rows,draw1){
  var html='',cur=null,dt;
  rows.forEach(function(x){
    var r=x[0];
    if(r.d!==cur){
      if(cur) html+='</ul></section>';
      cur=r.d; dt=new Date(r.d+'T12:00:00Z');
      html+='<section class="day" data-day="'+r.d+'"><h2>'+dt.toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})
        +'<span>'+dt.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'})+'</span></h2><ul class="evs">';
    }
    html+=draw1(x);
  });
  return html+(cur?'</ul></section>':'');
}
function renderList(want){
  var isCombo=want.length>1;
  if(isCombo&&splitView&&want.length===2){
    // A shared event is in both columns, so what counts or copies the rows goes by data-id
    list.innerHTML='<div class="split-cols">'+want.map(function(s){
      var evs=lastRows.filter(function(x){return x[1].indexOf(s)>=0;});
      return '<div class="split-col"><div class="split-col-head" style="--col-accent:'+areaColor(s)+'"><h2>'+esc(areaShort(s))+'</h2><span></span></div>'
        +daysHTML(evs,function(x){return row(x[0],'',{slug:x[1].join(' '),border:x[2],accent:areaColor(s)});})+'</div>';
    }).join('')+'</div>';
    return;
  }
  list.innerHTML=daysHTML(lastRows,function(x){
    var s=x[1][0]; return row(x[0],label(s),{stripe:isCombo,slug:x[1].join(' '),border:x[2],accent:isCombo?areaColor(s):''});});
}
function updateComboChrome(want){
  var isCombo=want.length>1;
  tell(want);
  root.classList.toggle('is-combo',isCombo);
  if(comboRule) comboRule.style.background=isCombo?'linear-gradient(90deg,'+want.map(areaColor).join(',')+')':'transparent';
  document.querySelectorAll('.chip.near').forEach(function(a){
    var s=a.getAttribute('data-slug');
    if(a.getAttribute('aria-pressed')==='true') {a.style.setProperty('--chip-accent',areaColor(s)); a.style.setProperty('--chip-ink',inkOn(areaColor(s)));}
    else {a.style.removeProperty('--chip-accent'); a.style.removeProperty('--chip-ink');}
  });
}
function draw(){
  var mine=++drawn, want=slugs();
  if(!on.length){
    focusArea=''; splitView=false; lastRows=[]; lastSvgKey='';
    list.innerHTML=serverHTML;
    if(heroMap&&serverMapHTML) heroMap.innerHTML=serverMapHTML;
    if(standoutsEl){standoutsEl.innerHTML=serverStandouts; stKey='';}
    updateComboChrome(want);
    if(pulseEl){pulseEl.hidden=true; pulseEl.innerHTML='';}
    apply(); return;
  }
  if(want.length!==2) splitView=false;
  Promise.all([loadShapes(),Promise.all(want.map(load)),loadStandouts()]).then(function(res){
    if(mine!==drawn) return;
    var all=res[1], byId={}, rows=[];
    all.forEach(function(rs,i){rs.forEach(function(r){
      if(!byId[r.id]){byId[r.id]={r:r,s:[want[i]]}; rows.push(byId[r.id]);}
      else if(byId[r.id].s.indexOf(want[i])<0) byId[r.id].s.push(want[i]);
    });});
    rows.sort(function(a,b){return a.r.t<b.r.t?-1:a.r.t>b.r.t?1:(a.r.n<b.r.n?-1:1);});
    lastRows=rows.map(function(x){return [x.r,x.s,x.s.length>1];});   // [listing, its areas here, in more than one]
    // The area picked out in the breakdown may just have been removed
    if(focusArea&&(want.length<2||(focusArea==='border'?!lastRows.some(function(x){return x[2];}):want.indexOf(focusArea)<0))) focusArea='';
    updateComboChrome(want);
    renderList(want);
    renderPulse(want);
    apply();
  });
}
// "Follow all" for combined neighborhoods (follow_pages.py keeps the list and has the button for a single one)
var allBtn=document.getElementById('hood-follow-all');
function followAll(){
  var F=window.wbeFollow, want=slugs(); if(!allBtn) return;
  allBtn.hidden=!F||!(want.length>1||(mix&&want.length)); if(allBtn.hidden) return;
  var all=want.every(function(s){return F.has('a:'+s);}), what=want.length>1?(want.length===2?'both':'all '+want.length):names[want[0]];
  allBtn.setAttribute('aria-pressed',all?'true':'false'); allBtn.textContent=(all?'\u2665 Following ':'\u2661 Follow ')+what;
}
if(allBtn) allBtn.addEventListener('click',function(){
  var F=window.wbeFollow, want=slugs(), had=F.all(), now=Math.floor(Date.now()/1000), recs={}, all=want.every(function(s){return F.has('a:'+s);});
  want.forEach(function(s){var k='a:'+s; if(all) recs[k]=had[k]; else if(!had[k]) recs[k]={n:s===me?root.getAttribute('data-name'):names[s],t:now};});
  var said=joined(placeNames());
  if(all){Object.keys(recs).forEach(F.remove); F.toast('Stopped following '+said+'.','Undo',function(){F.put(recs);});}
  else {F.put(recs); F.toast('Following '+said+'.','See My Feed',F.home);}
});
// Taking a neighborhood off the page doesn't unfollow it: say so, and offer to
function stillFollowed(s){
  var F=window.wbeFollow, k='a:'+s; if(!F||!F.has(k)) return;
  F.toast('Removed from this page. You still follow '+names[s]+'.','Unfollow',function(){var rec=F.remove(k), back={}; back[k]=rec; F.toast('Stopped following '+names[s]+'.','Undo',function(){F.put(back);});});
}
document.addEventListener('follow-change',followAll); document.addEventListener('follow-ready',followAll);
__MARK_NOW_JS__// The day a row counts under: its own, or today for last night's party that's still on. '' once it's over.
function liveDay(li,d,t,now){var o=+li.getAttribute('data-over')||0; return o&&now>=o?'':d>=t?d:o?t:'';}
function apply(){
  var now=Date.now()/1000, t=today(), we=day==='weekend'?weekend():null, n=0, want=slugs(), counted={};
  list.querySelectorAll('.day').forEach(function(sec){
    var d=sec.getAttribute('data-day'), any=false;
    sec.querySelectorAll('.ev').forEach(function(li){
      var on=liveDay(li,d,t,now), dayOk=!!on&&(day==='week'||(day==='today'&&on===t)||(we&&we[on]));
      markNow(li,now,+li.getAttribute('data-over')||0,+li.getAttribute('data-end')||0);
      var areaOk=!focusArea||(focusArea==='border'?li.hasAttribute('data-border'):(li.getAttribute('data-area-slug')||'').split(' ').indexOf(focusArea)>=0);
      var ok=dayOk&&areaOk&&(!rd||rd.dayOk(on))&&(!cat||li.getAttribute('data-cat')===cat)&&(!free||li.hasAttribute('data-free'))&&inHours(li)&&matches(li);
      li.hidden=!ok; if(ok){any=true; var id=li.getAttribute('data-id'); if(!counted[id]){counted[id]=1; n++;}}
    });
    sec.hidden=!any;
  });
  list.querySelectorAll('.split-col').forEach(function(c){
    var k=c.querySelectorAll('.ev:not([hidden])').length; c.querySelector('.split-col-head span').textContent=k+' event'+(k===1?'':'s');});
  if(standoutsEl&&on.length) comboStandouts(want,counted);
  else if(standoutsEl){   // only what the list below shows: not a day that's over, nor what the filters leave out
    var cards=0; standoutsEl.querySelectorAll('.st-card').forEach(function(c){c.hidden=!counted[c.getAttribute('data-ref')]; if(!c.hidden) cards++;});
    standoutsEl.hidden=!cards;
  }
  var where=placeNames();
  var span={week:'in the next 7 days',weekend:'this weekend',today:'today'}[day];
  var narrowed=day!=='week'||cat||free||hours||words.length||focusArea, custom=on.length||narrowed;
  countEl.textContent=!custom?'':n?(n+' event'+(n===1?'':'s')+' '+span+' in '+(where.length>4?where.length+' neighborhoods':joined(where))):'';
  var empty=document.getElementById('hood-empty'); empty.hidden=!!n||!slugs().length;
  clears.forEach(function(b){b.hidden=!narrowed||(!n&&!empty.contains(b));});
  if(want.length>1||(mix&&want.length)) renderComboSVG(want);
  drawMap();
  address();
  followAll();
  if(rd) rd.sync();
}
// Left open, the page keeps up: redrawn only when a listing it shows has ended, so the map isn't moved for nothing
setInterval(function(){
  var now=Date.now()/1000, t=today(), ended=false;
  list.querySelectorAll('.day').forEach(function(sec){var d=sec.getAttribute('data-day');
    sec.querySelectorAll('.ev:not([hidden])').forEach(function(li){
      if(!liveDay(li,d,t,now)) ended=true;
      else markNow(li,now,+li.getAttribute('data-over')||0,+li.getAttribute('data-end')||0);});});
  if(ended) apply();
},5*60*1000);
function address(){
  var parts=(me?[me]:[]).concat(on.map(function(s){return short[s]||s;}));
  var more=document.getElementById('hood-more'); if(more) more.href='../mix/?with='+parts.join(',');
  if(!history.replaceState||(mix&&!edited)) return;
  history.replaceState(null,'',(parts.length>1?'../'+parts.join('+')+'/':me?home:'../mix/'+(parts.length?'?with='+parts[0]:''))+location.hash);
}
function results(){
  apply();
  var off=countEl.parentNode.getBoundingClientRect().top-find.parentNode.getBoundingClientRect().bottom; if(off<0) window.scrollBy(0,off);
}
find.addEventListener('input',function(){words=plain(find.value); results();});
hourSel.addEventListener('change',function(){hours=hourSel.value; hourSel.classList.toggle('on',!!hours); results();});
function press(k,v){document.querySelectorAll('.chip.f[data-k='+k+']').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')===v?'true':'false');});}
clears.forEach(function(b){b.addEventListener('click',function(){
  find.value=hourSel.value=hours=cat=focusArea=''; words=[]; free=false; day='week'; hourSel.classList.remove('on');
  press('day','week'); press('cat',''); press('free','');
  if(slugs().length>1) renderPulse(slugs());
  results(); find.focus({preventScroll:true});});});

if(standoutsEl) standoutsEl.addEventListener('click',function(e){
  var card=e.target.closest('.st-card'); if(!card||e.target.closest('a')) return;
  var li=list.querySelector('.ev[data-id="'+card.getAttribute('data-ref')+'"]');
  if(li&&panel){e.preventDefault(); panel.open(li);}
});

function drawMap(){
  if(!map||mapBox.parentNode.hidden) return;
  var places={}, pts=[], left=0, seen={};
  list.querySelectorAll('.day:not([hidden]) .ev:not([hidden])').forEach(function(li){
    var id=li.getAttribute('data-id'), ll=li.getAttribute('data-ll'); if(seen[id]) return; seen[id]=1; if(!ll){left++; return;}
    if(!places[ll]){places[ll]=[]; pts.push(ll.split(',').map(Number));} places[ll].push(li);});
  pins.clearLayers();
  var color=getComputedStyle(root).getPropertyValue('--hood-accent').trim()||getComputedStyle(root).getPropertyValue('--accent').trim();
  Object.keys(places).forEach(function(ll){
    var lis=places[ll];
    L.circleMarker(ll.split(',').map(Number),{radius:Math.min(13,6+Math.sqrt(lis.length)),weight:1.5,color:'#fff',fillColor:color,fillOpacity:.9})
      .bindPopup(function(){return popup(lis);},{maxWidth:250,minWidth:190,maxHeight:190}).addTo(pins);});
  mapNote.textContent=left?left+(left===1?' event has':' events have')+' no exact address, so '+(left===1?'it isn\'t':'they aren\'t')+' on the map. ':'';
  if(pts.length) map.fitBounds(pts,{padding:[28,28],maxZoom:16,animate:false});
}
function popup(lis){
  var box=document.createElement('div'), name=document.createElement('b'), ul=document.createElement('ul');
  name.textContent=info(lis[0]).venue; ul.className='pin-list'; box.appendChild(name); box.appendChild(ul);
  lis.forEach(function(li){
    var ev=info(li), item=document.createElement('li'), b=document.createElement('button'), when=document.createElement('span');
    b.type='button'; when.textContent=[dayWord(ev.iso,0),ev.when].filter(Boolean).join(', ')+' '; b.appendChild(when); b.appendChild(document.createTextNode(ev.title));
    b.addEventListener('click',function(){if(panel) panel.open(li); else window.open(ev.url,'_blank','noopener');});
    item.appendChild(b); ul.appendChild(item);});
  return box;
}
function openMap(){
  mapBox.parentNode.hidden=false; mapBtn.setAttribute('aria-pressed','true');
  if(!map){
    map=L.map(mapBox,{scrollWheelZoom:false}).setView([42.36,-71.08],13);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
    pins=L.layerGroup().addTo(map);
  }
  map.invalidateSize(); drawMap();
  var box=mapBox.getBoundingClientRect(), off=Math.min(box.top-find.parentNode.getBoundingClientRect().height-60,Math.max(0,box.bottom+12-innerHeight));
  if(off) window.scrollBy({top:off,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
}
mapBtn.addEventListener('click',function(){
  if(!mapBox.parentNode.hidden){mapBox.parentNode.hidden=true; mapBtn.setAttribute('aria-pressed','false'); return;}
  if(window.L){openMap(); return;}
  if(mapBtn.disabled) return; mapBtn.disabled=true;
  var css=document.createElement('link'), js=document.createElement('script');
  css.rel='stylesheet'; css.href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'; js.src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
  js.onload=function(){mapBtn.disabled=false; openMap();};
  js.onerror=function(){mapBtn.disabled=false; js.remove(); countEl.textContent='The map could not load. Try again in a moment.';};
  document.head.appendChild(css); document.head.appendChild(js);
});

var themeBtn=document.getElementById('hub-theme-toggle');
if(themeBtn) themeBtn.addEventListener('click',function(){
  setTimeout(function(){var w=slugs(); if(w.length>1){lastSvgKey=''; updateComboChrome(w); renderList(w); renderPulse(w); apply();}},0);
});

__INFO_JS__
if(window.eventPanel) panel=eventPanel({card:'#hood-list .ev', root:function(){return new URL(base,location.href);},
  link:function(li){return li.querySelector('h3 a');}, opens:function(li,el){return !!el.closest('h3 a, .ev-img');}, ready:function(){return true;},
  key:function(li){return li.getAttribute('data-id');}, sameDay:function(iso){return list.querySelectorAll('.day[data-day="'+iso+'"] .ev:not([hidden])');},
  at:function(li){var i=info(li); return {epoch:i.epoch,lat:i.lat,lng:i.lng};}, info:info, dayWord:dayWord,
  saved:function(li){return star(li).getAttribute('aria-pressed')==='true';}, save:function(li){star(li).click();}});

var fades=document.querySelectorAll('#hood [data-fade]');
function fade(el){el.classList.toggle('more',el.scrollWidth-el.clientWidth-el.scrollLeft>4);}
fades.forEach(function(el){el.addEventListener('scroll',function(){fade(el);},{passive:true}); fade(el);});
window.addEventListener('resize',function(){fades.forEach(fade);});

// "Make a Reddit post": shown only by a link to the page's #reddit (neighborhood_pages.py _REDDIT_PANEL_JS)
var rdBtn=document.getElementById('hood-rd-btn');
function reddit(){
  if(rd){rd.toggle(); return;}
  if(rdBtn.disabled) return; rdBtn.disabled=true;
  var s=document.createElement('script'); s.src=rdBtn.getAttribute('data-src');
  s.onerror=function(){rdBtn.disabled=false; s.remove();};
  s.onload=function(){rdBtn.disabled=false; rd=window.hoodReddit({root:root,list:list,esc:esc,today:today,apply:apply,
    names:placeNames,
    records:function(){var want=slugs(); return Promise.all(want.map(load)).then(function(all){var seen={},out=[];
      all.forEach(function(rs,i){rs.forEach(function(r){if(!seen[r.id]){seen[r.id]=1; out.push(Object.assign({},r,{_area:label(want[i])||r.ar||''}));}});}); return out;});}});
    rd.toggle();};
  document.head.appendChild(s);
}
if(rdBtn) rdBtn.addEventListener('click',reddit);

// An area picked on the map: the same as its chip, which is made if the page didn't come with one
var mixAdd=null;
if(heroMap) heroMap.addEventListener('click',function(ev){
  var a=ev.target.closest('[data-map-add]'); if(!a||ev.metaKey||ev.ctrlKey||ev.shiftKey) return;
  ev.preventDefault();
  var s=a.getAttribute('data-map-add'); if(slugs().indexOf(s)>=0) return;
  if(mix){mixAdd(s); return;}
  var chip=document.querySelector('.chip.near[data-slug="'+s+'"]');
  if(!chip){
    names[s]=a.getAttribute('data-name'); short[s]=a.getAttribute('data-short');
    chip=document.createElement('a'); chip.className='chip near'; chip.href='../'+s+'/'; chip.setAttribute('data-slug',s); chip.textContent='+ '+names[s];
    var more=document.getElementById('hood-more'); more.parentNode.insertBefore(chip,more); nearChip(chip);
  }
  chip.click();
});
document.querySelectorAll('.chip.near').forEach(nearChip);
function nearChip(a){
  a.setAttribute('role','button'); a.setAttribute('aria-pressed','false');
  a.addEventListener('click',function(ev){ev.preventDefault(); var s=a.getAttribute('data-slug'), i=on.indexOf(s);
    if(i<0) on.push(s); else on.splice(i,1); a.setAttribute('aria-pressed',i<0?'true':'false'); draw(); if(i>=0) stillFollowed(s);});
}
document.querySelectorAll('.chip.f').forEach(function(b){
  b.addEventListener('click',function(){
    var k=b.getAttribute('data-k'), v=b.getAttribute('data-v');
    if(k==='day'){day=v; press('day',v);}
    else if(k==='free'){free=!free; b.setAttribute('aria-pressed',free?'true':'false');}
    else {cat=cat===v?'':v; press('cat',cat);}
    results();
  });
});
var input=document.getElementById('hood-q'), areas=null;
if(input){
  input.addEventListener('focus',function(){ if(areas) return; areas={};
    fetch('../areas.json').then(function(r){return r.json();}).then(function(m){areas=m; var dl=document.getElementById('hood-dl');
      dl.innerHTML=Object.keys(m).sort().map(function(k){return '<option value="'+esc(k)+'">';}).join('');}).catch(function(){});});
  function go(){var v=input.value.trim().toLowerCase(); if(!areas) return;
    for(var k in areas){ if(k.toLowerCase()===v){ location.href='../'+areas[k]+'/'; return; } } }
  input.addEventListener('change',go); input.addEventListener('keydown',function(e){if(e.key==='Enter') go();});
}
var want=(new URLSearchParams(location.search).get('with')||'').split(',').filter(function(s){return names[s];});
if(me) want.forEach(function(s){on.push(s); var a=document.querySelector('.chip.near[data-slug="'+s+'"]'); if(a) a.setAttribute('aria-pressed','true');});
if(mix) startMix(); else if(on.length) draw(); else apply();

function startMix(){
  var picks=document.getElementById('mix-picks'), add=document.getElementById('mix-q'), note=document.getElementById('mix-note'), copy=document.getElementById('mix-copy');
  function key(v){return plain(v).join('-');}
  function take(v){
    var k=[key(v).replace(/^the-/,''),key(v)].filter(function(x){return mix.areas[x]||mix.alias[x];})[0], got=!k?[]:mix.areas[k]?[k]:mix.alias[k];
    got.forEach(function(s){if(on.indexOf(s)<0){on.push(s); if(got.length===1) short[s]=k;}}); return got.length;
  }
  function called(s){return names[s].split('-').filter(function(p){return key(p)===short[s];})[0]||names[s];}
  function show(){
    var all=on.map(called), title=all.length>3?all.slice(0,2).join(', ')+' and '+(all.length-2)+' more':joined(all);
    picks.innerHTML=on.map(function(s){return '<button type="button" class="chip near" aria-pressed="true" data-slug="'+s+'" aria-label="Remove '+esc(names[s])+'">'
      +esc(names[s])+' <span>'+mix.areas[s][2].toLocaleString('en-US')+' \u00d7</span></button>';}).join('');
    document.querySelector('.hood-hero h1 .name').textContent=title||'your neighborhoods';
    document.title='Things to do in '+(title||'your neighborhoods')+' this week \u00b7 '+root.getAttribute('data-site');
    copy.hidden=!on.length; document.getElementById('mix-start').hidden=!!on.length;
    if(on.length&&!list.children.length) countEl.textContent='Loading events\u2026';
    draw();
  }
  mixAdd=function(s){on.push(s); edited=true; note.textContent=''; show();};
  function pick(v){
    if(!v.trim()) return;
    var had=on.length;
    if(!take(v)){
      var k=key(v), near=k?Object.keys(mix.areas).filter(function(s){return key(names[s]).indexOf(k)>=0;}):[];
      if(near.length!==1){note.textContent=near.length?'Several neighborhoods match \u201c'+v.trim()+'\u201d. Pick one from the list.':'No neighborhood called \u201c'+v.trim()+'\u201d. Try a nearby one.'; return;}
      if(on.indexOf(near[0])<0) on.push(near[0]);
    }
    add.value=''; note.textContent=on.length===had?'That one is already here.':''; edited=true; show();
    add.focus({preventScroll:true});
  }
  document.getElementById('mix-dl').innerHTML=Object.keys(mix.areas).filter(function(s){return mix.areas[s][2];})
    .sort(function(a,b){return names[a]<names[b]?-1:1;}).map(function(s){return '<option value="'+esc(names[s])+'">';}).join('');
  add.form.addEventListener('submit',function(e){e.preventDefault(); pick(add.value);});
  add.addEventListener('input',function(e){if(e.inputType==='insertReplacementText'||!e.inputType){if(mix.areas[key(add.value)]) pick(add.value);}});
  picks.addEventListener('click',function(e){
    var b=e.target.closest('.chip'); if(!b) return;
    var s=b.getAttribute('data-slug'); on.splice(on.indexOf(s),1); edited=true; note.textContent=''; show(); stillFollowed(s); (picks.querySelector('.chip')||add).focus({preventScroll:true});});
  copy.addEventListener('click',function(){
    function said(t){copy.textContent=t; setTimeout(function(){copy.textContent='Copy link';},2500);}
    if(navigator.clipboard&&navigator.clipboard.writeText) navigator.clipboard.writeText(location.href.split('#')[0]).then(function(){said('Link copied');},function(){said('Copy it from the address bar');});
    else said('Copy it from the address bar');});
  var last=location.pathname.replace(/\/(index\.html)?$/,'').split('/').pop(), typed;
  try{last=decodeURIComponent(last);}catch(e){}
  typed=last.indexOf('+')>=0?last.split('+'):(new URLSearchParams(location.search).get('with')||'').split(',');
  var unknown=typed.filter(function(v){return v.trim()&&!take(v);});
  if(unknown.length) note.textContent='We don\u2019t know '+joined(unknown.map(function(v){return '\u201c'+v.trim()+'\u201d';}))+'. Add the nearest neighborhood instead.';
  show();
}
function unlisted(){ if(!rdBtn||location.hash!=='#reddit') return; rdBtn.parentNode.hidden=false; if(!rd||document.getElementById('hood-reddit').hidden) reddit(); }
unlisted(); window.addEventListener('hashchange',unlisted);
})();
</script>""".replace("<script>", "<script>\n" + near_words.JS, 1).replace("__ROW_JS__\n", N.ROW_JS).replace("__MAP_JS__\n", N.MAP_JS).replace("__INFO_JS__\n", N.INFO_JS).replace("__MARK_NOW_JS__", venue_pages.MARK_NOW_JS)


def _row(r, prefix="../../", area=None):
    url = escape(r["u"] or prefix)
    when = (f'{escape(r["w"])}<small>{escape(r["m"])}</small>' if r["w"] else "All<small>day</small>")
    has_img = bool(r.get("i"))
    img_html = (
        f'<a class="ev-img" href="{url}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
        f'<svg><use href="#i-{r["k"]}"/></svg>'
        f'<img src="{escape(r["i"])}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
        f'onerror="this.remove()"></a>'
        if has_img else ""
    )
    ico_html = (f'<svg class="ev-ico" aria-hidden="true"><use href="#i-{r["k"]}"/></svg>' if not has_img else "")
    venue = escape(r["v"])
    if r.get("vh") and venue:
        venue = f'<a href="{escape(prefix + r["vh"])}">{venue}</a>'
    where = " · ".join(x for x in (venue, escape(r["s"])) if x)
    tags = ('<span class="tag free">Free</span>' if r.get("f") else
            f'<span class="tag">{escape(r["p"])}</span>' if r.get("p") else "")
    if area:
        tags += f'<span class="tag area">{escape(area)}</span>'
    extra = ico_html + tags + (f'<span class="also">{escape(r["a"])}</span>' if r.get("a") else "")
    data = "".join(f' data-{name}="{escape(str(r[key]))}"' for key, name in N._ROW_DATA if key in r)
    no_img = "" if has_img else " data-no-img"
    return (f'<li class="ev"{no_img} data-id="{r["id"]}" data-day="{r["d"]}" data-cat="{escape(r["c"])}"'
            f'{" data-free" if r.get("f") else ""}{data}><time class="ev-t" datetime="{r["t"]}">{when}</time>'
            f'{img_html}<div class="ev-b"><h3><a href="{url}" target="_blank" rel="noopener">{escape(r["n"])}</a></h3>'
            + (f'<p class="ev-v">{where}</p>' if where else "")
            + (f'<p class="ev-x">{extra}</p>' if extra else "") + "</div>"
            + comedy_hub.star_html(r["n"], r.get("e"), r["v"], r["u"], r["d"], "ev_" + r["id"]) + "</li>")


def _day_sections(rows):
    out, cur, items = [], None, []

    def flush():
        if items:
            d = datetime.fromisoformat(cur)
            out.append(f'<section class="day" data-day="{cur}"><h2>{d.strftime("%A")}<span>{d.strftime("%B")} {d.day}</span>'
                       f'</h2><ul class="evs">{"".join(items)}</ul></section>')

    for r in rows:
        if r["d"] != cur:
            flush()
            cur, items = r["d"], []
        items.append(_row(r, area=r.get("ar")))
    flush()
    return "\n".join(out)


def _stands_out(r, eligible=None):
    import picks

    return (r.get("q") or 0) >= picks.MIN_RANK and r.get("c") not in picks.SKIP_CATEGORIES and (eligible is None or r["id"] in eligible)


def _eligible_ids(n):
    import picks

    if "_standout_ids" not in n:
        n["_standout_ids"] = {N._event_id(e) for e in N.page_events(n) if picks._eligible(e)}
    return n["_standout_ids"]


def standouts_payload(hoods):
    """standouts.json: which of each neighborhood's listings could be a standout, so a combined page can choose among them."""
    ids = {s: [r["id"] for r in N.page_rows(n) if _stands_out(r, _eligible_ids(n))] for s, n in hoods.items() if N.area_info(s)}
    cats = {r["c"] for n in hoods.values() for r in N.page_rows(n) if r.get("c")}
    return {"ids": {s: v for s, v in ids.items() if v}, "cats": {c: N._cat_label(c) for c in sorted(cats)}}


def _standouts_html(rows, prefix="../../", eligible=None):
    """Top 2-3 ranked distinct-venue picks as an editorial feature strip above the full schedule, held to the
    same bar as /picks/. eligible: ids of the listings picks.py would consider (not sold out, a known time)."""
    empty = '<section class="hood-standouts" id="hood-standouts" aria-label="Standouts this week" hidden></section>'  # the script fills it
    if len(rows) < 4:
        return empty
    good = [r for r in rows if _stands_out(r, eligible)]
    ranked = sorted(good, key=lambda r: (-(r.get("q") or 0), r["t"]))
    picks, seen_v, seen_c = [], set(), set()
    for r in ranked:
        if len(picks) >= 3:
            break
        vkey = (r.get("v") or "").lower()
        if vkey and vkey in seen_v:
            continue
        if len(picks) >= 1 and r.get("c") and r["c"] in seen_c and len(ranked) > 6:
            continue
        picks.append(r)
        if vkey:
            seen_v.add(vkey)
        if r.get("c"):
            seen_c.add(r["c"])
    if len(picks) < 2:
        return empty
    cards = []
    for r in picks:
        d = datetime.fromisoformat(r["d"])
        when = f'{d.strftime("%a, %b")} {d.day}' + (f' · {r["w"]} {r["m"]}' if r["w"] else "")
        badge = "Free" if r.get("f") else (r.get("p") or N._cat_label(r.get("c") or ""))
        where = " · ".join(x for x in (r.get("v"), r.get("s")) if x)
        url = escape(r["u"] or prefix)
        cards.append(
            f'<article class="st-card" data-ref="{r["id"]}">'
            f'<div class="st-top"><span>{escape(when)}</span><span class="st-badge">{escape(badge)}</span></div>'
            f'<h3><a href="{url}" target="_blank" rel="noopener">{escape(r["n"])}</a></h3>'
            f'<p class="st-foot"><strong>{escape(where)}</strong></p></article>'
        )
    return (f'<section class="hood-standouts" id="hood-standouts" aria-label="Standouts this week">'
            f'<h2 class="st-h">Standouts this week</h2><div class="st-grid">{"".join(cards)}</div></section>')


_FOLLOW_ALL = '<button type="button" class="fol" id="hood-follow-all" aria-pressed="false" hidden></button>'


def _shell(meta, ld_blocks, main_html, footer_lead, prefix, nav="neighborhoods"):
    html = venue_pages._shell(meta, ld_blocks, main_html, footer_lead, prefix, nav=nav)
    return html.replace("</style>", _V2_CSS + "</style>", 1)


def render_page(n, hoods, site_url=None):
    site_url = site_url or seo.get_site_url()
    slug = n["slug"]
    h = N.area_info(slug)
    path = f"neighborhoods/{slug}/"
    borough = N._borough_label(slug)
    if borough == h["name"]:
        borough = "MA"   # "Quincy, MA", not "Quincy, Quincy"
    shown = N.page_events(n)
    total = N.event_count(n)
    sample = "; ".join(dict.fromkeys(e.get("name") or "" for e in shown[:5]))[:150]
    desc = (f"Things to do in {h['short']}, {borough} this week: {total:,} event{'s' if total != 1 else ''}"
            f"{f', including {sample}' if sample else ''}. Updated several times a day.")
    meta = seo.build_seo_meta_tags(
        title=f"Things to Do in {h['place']} This Week · {h['name']}, {borough} Events",
        description=desc, path=path, site_url=site_url, noindex=N.is_thin_neighborhood(n),
        feed_path=f"{path}feed.xml", feed_title=f"{h['name']} · {seo.SITE_NAME}")
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), (h["name"], path))
    rows = N.page_rows(n)
    near = N.neighbors_of(slug, hoods)
    near_html = "".join(
        f'<a class="chip near" href="../{s}/" data-slug="{s}" data-name="{escape(N.area_info(s)["name"])}" data-short="{N.area_token(s)}">'
        f'+ {escape(N.area_info(s)["name"])} <span>{N.event_count(hoods[s]):,}</span></a>' for s in near)
    near_row = (f'<div class="row hood-near" data-fade>{"<span class=lbl>Add nearby</span>" if near_html else ""}{near_html}'
                f'<a class="chip" id="hood-more" href="../mix/?with={slug}">Add any neighborhood</a></div>')
    theme = T.theme_for(slug, h, rows)
    lines = T.t_lines_html(theme["lines"])
    kicker_html = f'<div class="hood-kicker">{lines}</div>' if lines else ""
    deck_html = f'<p class="hood-deck">{escape(theme["deck"])}</p>' if theme["deck"] else ""
    hero_map_html = T.hero_svg(slug, rows, hoods)
    more = (f" The busiest days show the first {N.PER_DAY}; the calendar has them all." if total > len(shown) else "")
    count = (f"{total:,} event{'s' if total != 1 else ''} in the next {N.NEIGHBORHOOD_DAYS} days." if shown else
             "Nothing listed here in the next week yet. The calendar updates several times a day.")
    about = (f'<details class="hood-about"><summary>What counts as {escape(h["name"])}</summary>'
             f'<p>{escape(h["about"])} Places within a block or two of the edge are listed on both neighborhoods\' pages.</p></details>'
             if h.get("about") else "")
    style_vars = f'--hood-accent-l:{theme["accent"]};--hood-accent-d:{theme["accent_dark"]}'
    pv = N._version(event_panel.script())
    main_html = f"""  {N._SPRITE}
  <div id="hood" data-slug="{slug}" data-name="{escape(h['name'])}" data-short="{escape(theme['short'])}" data-place="{escape(h['place'])}" data-base="../../"
    data-site="{escape(seo.SITE_NAME)}" data-url="{escape(seo.page_url(path, site_url))}" style="{style_vars}">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / {escape(borough)}</p>
      <label class="hood-search js-only"><input id="hood-q" list="hood-dl" placeholder="Find a neighborhood" aria-label="Go to another neighborhood"><datalist id="hood-dl"></datalist></label></div>
    <div class="hood-hero-grid{'' if hero_map_html else ' no-map'}">
      <div class="hood-hero-copy">
        {kicker_html}
        <h1><span class="pre">Things to do in</span><span class="name">{escape(h['name'])}</span><span class="post">this week</span></h1>
        {deck_html}
        <p class="hood-meta">{count}{more} <a href="{escape(N._calendar_href(slug))}">Full calendar</a></p>
        {N._venue_strip(n)}
        <p class="hood-follow">{follow_pages.button("a", slug, h["name"], long=True)}{_FOLLOW_ALL}</p>
      </div>
      {hero_map_html}
    </div>
  </div>
  <div class="combo-rule" id="hood-combo-rule"></div>
  {near_row}
  <div class="pulse-wrap" id="hood-pulse" hidden></div>
{N._bar_html(rows)}  {_standouts_html(rows, eligible=_eligible_ids(n))}
  <div class="rd-open js-only" hidden>{N._reddit_button() if shown else ""}</div>
  <section id="hood-reddit" aria-label="Make a Reddit post" hidden></section>
  <div id="hood-list">{_day_sections(rows)}</div>
  {about}
  {N._others_html(slug, hoods)}
  </div>
<script src="../panel.js?v={pv}"></script>
{_V2_JS}"""
    lead = f'<p class="hub-subscribe">{seo.subscribe_links_html(path, site_url, h["name"])}</p>'
    return _shell(meta, [N._events_ld(h["name"], borough, shown, path, site_url), crumbs], main_html, lead, "../../")


def render_mix_page(hoods, site_url=None):
    """Out of search: every combination would be a page of the same listings."""
    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"Your Boston Neighborhoods: Things to Do This Week · {seo.SITE_NAME}",
        description="This week's events in the Boston, Cambridge and Somerville neighborhoods you pick, in one list with its own link to share.",
        path="neighborhoods/mix/", site_url=site_url, noindex=True)
    every = {**N.NEIGHBORHOODS, **N.city_areas()}
    areas = {s: [every[s]["name"], N.area_token(s), N.event_count(hoods[s]) if s in hoods else 0] for s in every}
    data = json.dumps({"areas": areas, "alias": N.area_aliases()}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    rows = list({r["id"]: r for n in hoods.values() if N.area_info(n["slug"]) for r in N.page_rows(n)}.values())
    pv = N._version(event_panel.script())
    main_html = f"""  {N._SPRITE}
  <div id="hood" data-slug="" data-name="" data-base="../../" data-site="{escape(seo.SITE_NAME)}">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / Combined</p></div>
    <div class="hood-hero-grid">
      <div class="hood-hero-copy">
        <h1><span class="pre">Things to do in</span><span class="name">your neighborhoods</span><span class="post">this week</span></h1>
        <p class="hood-follow">{_FOLLOW_ALL}</p>
      </div>
      {T.city_svg(hoods)}
    </div>
  </div>
  <div class="combo-rule" id="hood-combo-rule"></div>
  <noscript><p>This page needs JavaScript. <a href="../">Every neighborhood</a> also has a page of its own.</p></noscript>
  <div class="row hood-near mix-row js-only"><span id="mix-picks" style="display:contents"></span>
    <form class="mix-add"><input id="mix-q" list="mix-dl" placeholder="Add a neighborhood" aria-label="Add a neighborhood" autocomplete="off"><datalist id="mix-dl"></datalist>
      <button class="chip">Add</button></form>
    <button type="button" class="chip" id="mix-copy" hidden>Copy link</button></div>
  <p class="mix-note" id="mix-note" role="status"></p>
  <div class="pulse-wrap" id="hood-pulse" hidden></div>
  <p class="hood-empty" id="mix-start" hidden>Add a few neighborhoods to see their week in one list. The page's address keeps your choice, so you can bookmark or share it.</p>
{N._bar_html(rows)}  {_standouts_html(())}
  <div class="rd-open js-only" hidden>{N._reddit_button()}</div>
  <section id="hood-reddit" aria-label="Make a Reddit post" hidden></section>
  <div id="hood-list"></div>
  </div>
<script type="application/json" id="mix-areas">{data}</script>
<script src="../panel.js?v={pv}"></script>
{_V2_JS}"""
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), ("Combined", "neighborhoods/mix/"))
    return _shell(meta, [crumbs], main_html, "", "../../")


def render_region_page(n, hoods, site_url=None):
    """Unlisted Greater Boston (Boston, Cambridge, Somerville, Brookline and beyond) 7-day page for #reddit."""
    site_url = site_url or seo.get_site_url()
    path = "neighborhoods/greater-boston/"
    rows = N.page_rows(n, per_day=None, include_place=True)
    total = len(rows)
    meta = seo.build_seo_meta_tags(
        title=f"Things to Do in Greater Boston This Week · {seo.SITE_NAME}",
        description="This week's events across Boston, Cambridge, Somerville, Brookline and the Greater Boston area.",
        path=path, site_url=site_url, noindex=True)
    crumbs = venue_pages._crumbs(site_url, ("Neighborhoods", "neighborhoods/"), ("Greater Boston", path))
    count = (f"{total:,} event{'s' if total != 1 else ''} across Boston, Cambridge, Somerville and nearby in the next {N.NEIGHBORHOOD_DAYS} days."
             if rows else "Nothing listed in the next week yet. The calendar updates several times a day.")
    pv = N._version(event_panel.script())
    main_html = f"""  {N._SPRITE}
  <div id="hood" data-slug="greater-boston" data-name="Greater Boston" data-short="Greater Boston" data-place="Greater Boston" data-base="../../"
    data-site="{escape(seo.SITE_NAME)}" data-url="{escape(seo.page_url('', site_url))}">
  <div class="hood-hero">
    <div class="hood-top"><p class="hood-crumb"><a href="../">Neighborhoods</a> / Greater Boston</p>
      <label class="hood-search js-only"><input id="hood-q" list="hood-dl" placeholder="Find a neighborhood" aria-label="Go to another neighborhood"><datalist id="hood-dl"></datalist></label></div>
    <div class="hood-hero-grid no-map">
      <div class="hood-hero-copy">
        <h1><span class="pre">Things to do in</span><span class="name">Greater Boston</span><span class="post">this week</span></h1>
        <p class="hood-deck">Boston, Cambridge, Somerville, Brookline and nearby towns in one list.</p>
        <p class="hood-meta">{count} <a href="../../">Full calendar</a></p>
      </div>
    </div>
  </div>
  <div class="combo-rule" id="hood-combo-rule"></div>
{N._bar_html(rows)}  {_standouts_html(rows, eligible=_eligible_ids(n))}
  <div class="rd-open js-only" hidden>{N._reddit_button() if rows else ""}</div>
  <section id="hood-reddit" aria-label="Make a Reddit post" hidden></section>
  <div id="hood-list">{_day_sections(rows)}</div>
  </div>
<script src="../panel.js?v={pv}"></script>
{_V2_JS}"""
    return _shell(meta, [crumbs], main_html, "", "../../")

