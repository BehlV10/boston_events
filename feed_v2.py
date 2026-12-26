"""/feed/v2/: a new look for My Feed, next to the live page so the two can be compared. Not linked from anywhere, noindex, not in the sitemap.

It is one file. Everything it reads is the live page's (follow_pages.py): the same saved list, the same events files and the same script.
PAGE_JS runs here with its folder changed, and LOOK_JS put in just before it starts. LOOK_JS says some of its functions again
(draw, chips, panel, card, manage): in a script like this one the last function by a name is the one that's used. So a fix to
following, sharing or the map in follow_pages.py reaches both pages, and nothing here can change the live one.

To make it the page at /feed/: move LOOK_JS and CSS into follow_pages.py in place of the functions and styles they replace, and delete this file.
"""

import os
import re
from html import escape

import follow_pages as F

FOLDER = "v2"

CSS = """
  :root { --soft:rgba(255,255,255,.06); --line:rgba(255,255,255,.1); --water:#101c2c; --land:#1d2230; --on:#0c0e14; }
  [data-theme="light"] { --soft:rgba(15,23,42,.055); --line:rgba(15,23,42,.11); --water:#dce8f2; --land:#f8f8f5; --on:#fff; }
  [data-theme="light"] body { background:var(--card); }
  main { max-width:1120px; padding:30px 24px 72px; }
  #mv { --hood-accent:var(--accent); --hood-rule:var(--fg); }
  [hidden] { display:none !important; }
  :where(#mv) :is(button,input) { font:inherit; color:inherit; }
  #mv button, #mv a { -webkit-tap-highlight-color:transparent; }
  #mv :focus-visible { outline:2px solid var(--accent); outline-offset:2px; }

  /* The top: a name, what's in it, and the two things to do. No taller than it has to be */
  .fv-top { display:flex; align-items:flex-end; justify-content:space-between; gap:12px 24px; margin:0 0 22px; }
  .fv-top h1 { margin:0; font-size:34px; font-weight:750; line-height:1.1; letter-spacing:-.028em; overflow-wrap:anywhere; }
  .fv-top h1.named { font-size:30px; }
  .mv-kick { margin:0 0 4px; font-size:14px; color:var(--muted); }
  #mv-sub { margin:5px 0 0; font-size:15px; color:var(--muted); }
  .is-empty #mv-sub { max-width:46ch; font-size:17px; line-height:1.45; }
  .fv-do { display:flex; flex:none; gap:8px; }
  .mv-btn { display:inline-flex; align-items:center; justify-content:center; min-height:40px; padding:0 15px; border:0; border-radius:9px; background:var(--soft); font-size:14.5px; font-weight:600;
    text-decoration:none; cursor:pointer; white-space:nowrap; }
  .mv-btn:hover { background:color-mix(in srgb, var(--fg) 13%, transparent); }
  #mv .mv-btn.main { background:var(--accent); color:var(--on); } .mv-btn.main:hover { filter:brightness(1.08); }

  .fv-cols { display:grid; grid-template-columns:minmax(0,1fr) 312px; gap:0 56px; align-items:start; }

  /* When: the next two weeks. A day with nothing on it is faint */
  .fv-when { position:sticky; top:0; z-index:6; display:flex; gap:2px; margin:0 -8px; padding:6px 8px; background:var(--page); overflow-x:auto; scrollbar-width:none; border-bottom:1px solid var(--line); }
  #mv { --page:var(--bg); } [data-theme="light"] #mv { --page:var(--card); }
  .fv-when::-webkit-scrollbar { display:none; }
  .fv-when button { flex:none; display:grid; place-content:center; justify-items:center; min-width:43px; height:52px; padding:0 4px; border:0; border-radius:9px; background:none; cursor:pointer; }
  .fv-when button.w { padding:0 12px; font-size:14.5px; font-weight:600; }
  .fv-when small { font-size:12px; line-height:1.2; color:var(--muted); } .fv-when b { font-size:17px; line-height:1.25; font-weight:650; font-variant-numeric:tabular-nums; }
  .fv-when .none b, .fv-when .none small { color:var(--muted); opacity:.5; font-weight:450; }
  .fv-when button:hover { background:var(--soft); }
  #mv .fv-when [aria-pressed="true"] { background:var(--accent); color:var(--on); } .fv-when [aria-pressed="true"] :is(b,small) { color:inherit !important; opacity:1 !important; }
  .fv-when.more { -webkit-mask-image:linear-gradient(to right, #000 calc(100% - 56px), transparent); mask-image:linear-gradient(to right, #000 calc(100% - 56px), transparent); }
  .fv-when i { flex:none; width:1px; margin:12px 7px; background:var(--line); }

  .fv-line { display:flex; align-items:center; justify-content:space-between; gap:6px 16px; min-height:44px; margin:8px 0 0; font-size:14px; color:var(--muted); }
  .fv-line p { margin:0; } .fv-line div { display:flex; gap:2px; }
  .fv-line button { min-height:36px; padding:0 10px; border:0; border-radius:8px; background:none; color:var(--muted); font-size:14px; font-weight:550; cursor:pointer; white-space:nowrap; }
  .fv-line button:hover { color:var(--fg); } #mv .fv-line button[aria-pressed="true"] { background:var(--soft); color:var(--fg); }
  .fv-line button[aria-pressed="true"]::before { content:"\\2713\\00a0"; }

  /* One place at a time */
  .fv-place { margin:20px 0 0; padding:0 0 16px; border-bottom:1px solid var(--line); }
  .fv-place h2 { display:flex; align-items:center; gap:10px; margin:0; font-size:24px; font-weight:700; line-height:1.2; letter-spacing:-.02em; }
  .fv-place p { margin:4px 0 0; font-size:14.5px; color:var(--muted); } .fv-place p a { color:var(--accent); }
  .fv-links { display:flex; flex-wrap:wrap; gap:0 16px; margin:6px 0 0; }
  .fv-links :is(a,button), .fv-text { display:inline-flex; align-items:center; min-height:40px; padding:0; border:0; background:none; font-size:14.5px; font-weight:600; color:var(--accent); text-decoration:none; cursor:pointer; }
  .fv-links :is(a,button):hover, .fv-text:hover { text-decoration:underline; text-underline-offset:3px; }

  /* The list. Titles start on one line down the page; a picture, when there is one, goes on the right */
  .day { content-visibility:auto; contain-intrinsic-size:auto 2400px; }
  .day h2 { position:sticky; top:65px; z-index:4; display:flex; align-items:baseline; gap:9px; margin:0; padding:22px 0 9px; background:var(--page); font-size:21px; font-weight:700; line-height:1.2; letter-spacing:-.02em; }
  .day h2 span { font-size:15px; font-weight:450; letter-spacing:0; color:var(--muted); }
  .fv-part { margin:18px 0 2px 92px; font-size:13px; font-weight:600; color:var(--muted); }
  .evs { list-style:none; margin:0; padding:0; }
  .ev { position:relative; display:grid; grid-template-columns:76px minmax(0,1fr) auto 36px; grid-template-rows:auto 1fr; column-gap:16px; align-items:start; padding:13px 0; cursor:pointer; }
  .ev > .ev-b { grid-column:2; grid-row:1/3; } .ev > .ev-img { grid-column:3; grid-row:1/3; } .ev > .ev-star { grid-column:4; grid-row:1/3; }
  .ev + .ev::before { content:""; position:absolute; top:0; left:92px; right:0; border-top:1px solid var(--line); }
  .ev-t { padding-top:1px; font-size:14.5px; line-height:1.4; font-weight:600; font-variant-numeric:tabular-nums; white-space:nowrap; } .ev-t small { margin-left:3px; font-size:12px; font-weight:500; color:var(--muted); }
  .ev h3 { margin:0; font-size:16px; line-height:1.35; font-weight:600; letter-spacing:-.006em; overflow-wrap:anywhere; }
  .ev h3 a { color:inherit; text-decoration:none; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3; overflow:hidden; } .ev:hover h3 a { text-decoration:underline; text-decoration-thickness:1px; text-underline-offset:3px; }
  .fv-l { display:flex; flex-wrap:wrap; gap:0 12px; margin:2px 0 0; font-size:14px; line-height:1.45; color:var(--muted); } .ev-v { min-width:0; overflow-wrap:anywhere; }
  .ev-v a { color:inherit; text-decoration:none; } .ev-v a:hover { color:var(--fg); text-decoration:underline; text-underline-offset:3px; }
  .fv-src { display:inline-flex; align-items:baseline; gap:6px; color:var(--fg); } .fv-src .ev-v { color:var(--fg); } .fv-src .dot { position:relative; top:-.5px; } .own { color:var(--fg); }
  .dot { flex:none; width:8px; height:8px; border-radius:50%; background:var(--c, var(--fg)); } .dot.g { border-radius:2px; } .fv-chips [aria-pressed="true"] .dot:is(.v,.g) { background:currentColor; } .dot.m { background:none; box-shadow:inset 0 0 0 2.5px var(--c); }
  .ev .also { flex-basis:100%; font-size:13px; color:var(--muted); }
  .ev .tag { grid-column:1; grid-row:2; margin:2px 0 0; padding:0; border:0; border-radius:0; background:none; font-size:14px; line-height:1.35; color:var(--muted); font-variant-numeric:tabular-nums; overflow-wrap:anywhere; } .ev .tag.free { font-weight:650; color:var(--green); background:none; }
  [data-theme="light"] .ev .tag.free { color:#15803d; }
  .ev-img { display:block; width:92px; height:62px; border-radius:7px; overflow:hidden; background:var(--soft); } .ev-img img { display:block; width:100%; height:100%; object-fit:cover; }
  .ev-star { width:36px; height:40px; margin:-9px 0 0; border:0; background:none; font-size:20px; color:var(--muted); } .ev-star[aria-pressed="true"], .ev-star:hover { color:#f5b301 !important; }

  /* The best of a full day goes first, and bigger */
  .ev.lead { grid-template-columns:minmax(0,300px) minmax(0,1fr) 36px; grid-template-rows:auto; column-gap:20px; margin:0 0 10px; padding:4px 0 18px; border-bottom:1px solid var(--line); }
  .ev.lead > .ev-img { grid-column:1; grid-row:1; width:100%; height:auto; aspect-ratio:16/10; border-radius:10px; }
  .ev.lead > .ev-b { grid-row:1; } .ev.lead:not(:has(> .ev-img)) > .ev-b { grid-column:1/3; } .lead h3 { font-size:21px; line-height:1.24; font-weight:700; letter-spacing:-.02em; } .lead .fv-l { margin-top:6px; font-size:14.5px; }
  .fv-why { margin:0 0 5px; font-size:13.5px; font-weight:600; color:var(--accent); } .lead .ev-t { display:inline; padding:0; font-size:14.5px; color:var(--fg); } .lead .ev-t small { font-size:12.5px; }
  .lead .fv-cost { margin:6px 0 0; font-size:14.5px; } .lead .tag { margin:0; } .ev.lead > .ev-star { grid-column:3; }
  .lead + .fv-part { margin-top:12px; }

  /* Two other ways to see it. Cards: a picture each, for a list with only a few things on it */
  #fv-view { height:36px; margin:0 0 0 4px; padding:0 26px 0 10px; border:0; border-radius:8px; color:var(--fg); font:inherit; font-size:14px; font-weight:600; cursor:pointer; -webkit-appearance:none; appearance:none;
    background:var(--soft) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' fill='none' stroke='%238a92a3' stroke-width='1.8'%3E%3Cpath d='M1 1l4 4 4-4'/%3E%3C/svg%3E") no-repeat right 10px center; }
  #fv-view option { background:var(--card); color:var(--fg); }
  .as-cards .evs { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:26px 18px; margin:14px 0 0; }
  .as-cards .ev { display:block; padding:0; } .as-cards .ev + .ev::before { content:none; }
  .fv-pic { position:relative; aspect-ratio:1; border-radius:12px; overflow:hidden; background:color-mix(in srgb, var(--c) 19%, var(--page)); }
  .as-cards .ev-img { width:100%; height:100%; border-radius:0; background:none; } .fv-pic > b { display:none; }
  .bare .fv-pic > b { position:absolute; inset:0 0 40px; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:5; margin:15px 50px 0 14px; overflow:hidden; font-size:20px; line-height:1.18; font-weight:750; letter-spacing:-.022em; pointer-events:none; overflow-wrap:anywhere; height:max-content; max-height:calc(100% - 58px); }
  .fv-at { position:absolute; left:0; right:0; bottom:0; margin:0; padding:26px 12px 9px; background:linear-gradient(transparent, rgba(0,0,0,.78)); color:#fff; font-size:14px; font-weight:600; pointer-events:none; } .fv-at .ev-t { padding:0; font-size:14px; } .fv-at .ev-t small { color:inherit; }
  .bare .fv-at { background:none; color:var(--fg); } .as-cards .bare h3 { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }   /* it's on the tile */
  .as-cards .ev-b { margin:9px 0 0; } .as-cards h3 { font-size:15.5px; line-height:1.3; } .as-cards h3 a { -webkit-line-clamp:2; } .as-cards .fv-l { display:block; font-size:13.5px; } .as-cards .ev-v, .as-cards .fv-src { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .as-cards .fv-src .dot { display:inline-block; margin-right:6px; }
  .as-cards .fv-cost { display:flex; flex-wrap:wrap; align-items:baseline; gap:0 10px; margin:3px 0 0; } .as-cards .tag { margin:0; font-weight:600; color:var(--fg); } .as-cards .fv-cost .also { flex:none; margin:0; line-height:inherit; }
  .as-cards .ev-star { position:absolute; top:8px; right:8px; margin:0; border-radius:50%; background:rgba(12,14,20,.55); color:#fff; } .as-cards .ev-star[aria-pressed="true"] { color:#ffd54a; }
  /* Compact: a line each, for a list with a lot on it */
  .as-compact .day { contain-intrinsic-size:auto 1100px; } .as-compact .day h2 { padding-top:18px; } .as-compact .ev-img, .as-compact .also { display:none; }
  .as-compact .ev { grid-template-columns:68px minmax(0,1fr) auto 32px; grid-template-rows:auto; column-gap:12px; align-items:center; padding:5px 0; } .as-compact .ev + .ev::before { left:80px; }
  .as-compact .ev > .ev-b { grid-row:1; display:flex; align-items:baseline; gap:10px; min-width:0; } .as-compact h3 { flex:0 1 auto; min-width:0; font-size:15px; } .as-compact h3 a { display:block; white-space:nowrap; text-overflow:ellipsis; }
  .as-compact .fv-l { flex:1 1 30%; flex-wrap:nowrap; min-width:0; margin:0; font-size:13.5px; } .as-compact .ev-v { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .as-compact .fv-src { flex:none; align-self:center; font-size:0; gap:0; } .as-compact .fv-src .dot { top:0; }
  .as-compact .ev-t { padding:0; font-size:14px; } .as-compact .ev .tag { grid-column:3; grid-row:1; margin:0; max-width:92px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .as-compact .ev > .ev-star { grid-row:1; width:32px; height:32px; margin:0; font-size:18px; }

  .mv-more { margin:0; padding:6px 0 0 92px; } .mv-more button { min-height:40px; padding:0; border:0; background:none; color:var(--accent); font-size:14.5px; font-weight:600; cursor:pointer; }
  .mv-later { display:flex; margin:28px 0 0; } .mv-later .mv-btn { width:100%; min-height:48px; }
  .hood-empty { margin:0; padding:26px 0; font-size:16px; color:var(--muted); }
  .mv-muted, .mv-left { font-size:14px; color:var(--muted); } .mv-muted a, .mv-left a { color:var(--accent) !important; } .mv-left { margin:22px 0 0; }
  .mv-genre-note { margin:10px 0 0; } .mv-genre-note button { padding:6px 0; border:0; background:none; color:var(--accent); font-weight:600; cursor:pointer; }
  .fv-wait span { height:14px; border-radius:5px; background:var(--soft); } .fv-wait .ev-b span { display:block; width:62%; margin:3px 0 9px; } .fv-wait .ev-b span + span { width:38%; margin:0; } .fv-wait { cursor:default; }

  /* What you follow */
  .fv-side { position:sticky; top:16px; max-height:calc(100vh - 32px); overflow-y:auto; scrollbar-width:thin; scrollbar-color:var(--line) transparent; }
  #mv-map { position:relative; }
  #mv-map svg { display:block; width:100%; height:auto; aspect-ratio:340/216; border-radius:12px; background:var(--water); cursor:grab; touch-action:pan-y; user-select:none; -webkit-user-select:none; -webkit-touch-callout:none; --card:var(--land); }
  #mv-map.dragging svg, #mv-map.dragging svg * { cursor:grabbing; } #mv-map a:focus { outline:none; }
  .ctx { fill:var(--land); stroke:color-mix(in srgb, var(--fg) 17%, var(--land)); stroke-width:.7; stroke-linejoin:round; } [data-map-add] { cursor:pointer; }
  a.ctx:hover { fill:color-mix(in srgb, var(--accent) 24%, var(--land)); }
  #mv-map text { font-family:inherit; } .ctx-name { font-size:8px; font-weight:500; text-anchor:middle; fill:var(--muted); pointer-events:none; paint-order:stroke; stroke:var(--land); stroke-width:2.2px; stroke-linejoin:round; }
  #mv-map circle[data-only], #mv-map path[data-only] { cursor:pointer; }
  .mv-zoom { position:absolute; top:8px; left:8px; display:grid; border-radius:8px; background:var(--page); box-shadow:0 1px 4px rgba(0,0,0,.22); overflow:hidden; }
  .mv-zoom button { width:32px; height:32px; padding:0; border:0; background:none; font-size:18px; line-height:1; cursor:pointer; } .mv-zoom button:hover { background:var(--soft); } .mv-zoom button[aria-disabled="true"] { opacity:.35; cursor:default; }
  #mv-recenter { position:absolute; top:8px; right:8px; min-height:32px; padding:0 11px; border:0; border-radius:8px; background:var(--page); box-shadow:0 1px 4px rgba(0,0,0,.22); font-size:13px; font-weight:600; cursor:pointer; }
  .hood-map-cap { margin:7px 0 0; font-size:13px; color:var(--muted); } .hood-map-cap span + span { display:none; }
  .fv-side h2, .fv-h3 { margin:22px 0 4px; font-size:14px; font-weight:650; } .fv-side ul { list-style:none; margin:0; padding:0; }
  .fv-side li { position:relative; display:flex; align-items:center; border-radius:8px; }
  .fv-f > button:first-child { flex:1; min-width:0; display:flex; align-items:center; gap:10px; min-height:37px; margin-left:-8px; padding:4px 8px; border:0; border-radius:8px; background:none; font-size:15px; text-align:left; cursor:pointer; }
  .fv-f > button:first-child:hover { background:var(--soft); } .fv-f [aria-pressed="true"] { background:var(--soft) !important; font-weight:650 !important; }
  .fv-f b { flex:1; min-width:0; font-weight:inherit; line-height:1.3; } .fv-f em { display:block; font-size:12.5px; font-style:normal; font-weight:400; color:var(--muted); }
  .fv-f small { flex:none; font-size:13.5px; color:var(--muted); font-weight:400; font-variant-numeric:tabular-nums; } .fv-f.quiet b { color:var(--muted); }
  .fv-f .x { position:absolute; right:0; width:34px; height:33px; padding:0; border:0; border-radius:8px; background:color-mix(in srgb, var(--fg) 8%, var(--page)); font-size:17px; line-height:1; cursor:pointer; opacity:0; }
  .fv-f:hover .x, .fv-f .x:focus-visible, .fv-f:focus-within .x { opacity:1; } .fv-f .x:hover { background:#d13b40; color:#fff !important; }
  .fv-f.new { animation:fv-new 2.4s ease-out both; } @keyframes fv-new { from, 40% { background:color-mix(in srgb, var(--accent) 24%, transparent); } }
  #mv-hidden-box { margin:20px 0 0; font-size:14px; } #mv-hidden-box summary { color:var(--muted); cursor:pointer; } #mv-hidden li { justify-content:space-between; gap:10px; min-height:40px; } #mv-hidden a { color:inherit; } #mv-hidden .fol-hide { padding:0; font-size:14px; }
  .fv-set { margin:18px 0 0; }
  .fv-close, .fv-chips { display:none; }
  .ev-panel .ev-where a { color:var(--accent); }

  /* Adding: takes the list's place, with the map and what you follow still beside it */
  .mv-add { max-width:660px; } .mv-head { display:flex; align-items:center; justify-content:space-between; }
  .mv-h2 { margin:0; font-size:21px; font-weight:700; letter-spacing:-.02em; } .is-empty .mv-head { display:none; } .is-empty .fv-cols, .is-adding .fv-cols { grid-template-columns:minmax(0,1fr) 380px; }
  .mv-close { width:44px; height:44px; margin-right:-12px; border:0; background:none; color:var(--muted); font-size:22px; cursor:pointer; }
  .mv-find { width:100%; box-sizing:border-box; height:50px; margin:12px 0 0; padding:0 16px; border:1px solid transparent; border-radius:11px; background:var(--soft); font-size:17px; -webkit-appearance:none; appearance:none; }
  .is-empty .mv-find { margin-top:0; } .mv-find::placeholder { color:var(--muted); opacity:1; text-overflow:ellipsis; } #mv .mv-find:focus { outline:none; border-color:var(--accent); background:none; }
  .fv-h3 { margin:30px 0 8px; font-size:17px; font-weight:700; letter-spacing:-.012em; } .fv-h3 + .mv-muted { margin:-4px 0 10px; }
  .fv-pick { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:0 24px; }
  .fv-pick button { display:flex; align-items:center; justify-content:space-between; gap:8px; min-height:44px; padding:0; border:0; border-bottom:1px solid var(--line); background:none; font-size:15px; text-align:left; cursor:pointer; }
  .fv-pick button::after { content:"+"; flex:none; width:22px; text-align:center; font-size:19px; color:var(--muted); } .fv-pick button:hover::after { color:var(--accent); }
  .fv-pick button[aria-pressed="true"] { font-weight:650; } .fv-pick button[aria-pressed="true"]::after { content:"\\2713"; font-size:16px; color:var(--accent); }
  #mv .fv-pick .all { color:var(--accent); font-weight:600; } .fv-pick .all::after { content:"\\203a"; }
  .mv-picks { display:flex; flex-wrap:wrap; gap:7px; }
  #mv .mv-picks .chip { min-height:36px; padding:0 13px; border:0; border-radius:8px; background:var(--soft); font-size:14.5px; } .mv-picks .chip:hover { background:color-mix(in srgb, var(--fg) 13%, transparent); }
  #mv .mv-picks .chip[aria-pressed="true"] { background:var(--accent); color:var(--on); font-weight:600; } .chip span { font-size:12.5px; color:var(--muted); } .chip[aria-pressed="true"] span { color:inherit; }
  .mv-sug, .mv-places li { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:1px 20px; align-items:center; padding:13px 0; border-bottom:1px solid var(--line); } .mv-places { list-style:none; margin:4px 0 0; padding:0; }
  .mv-sug > div, .mv-places li > div { min-width:0; } .mv-sug h3, .mv-places b { margin:0; font-size:16px; font-weight:600; line-height:1.35; } .mv-sug h3 a, .mv-places b a { color:inherit; text-decoration:none; } .mv-sug h3 a:hover, .mv-places b a:hover { text-decoration:underline; text-underline-offset:3px; }
  .mv-sug p, .mv-places small { display:block; margin:1px 0 0; font-size:14px; line-height:1.45; color:var(--muted); } .mv-sug .on { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .mv-btns { display:flex; align-items:center; gap:4px 12px; } #mv .fol { min-height:38px; padding:0 14px; border:0; border-radius:9px; background:color-mix(in srgb, var(--accent) 15%, transparent); color:var(--accent); font-size:14.5px; font-weight:600; }
  #mv .fol:hover { background:color-mix(in srgb, var(--accent) 24%, transparent); } #mv .fol[aria-pressed="true"] { background:var(--soft); color:var(--fg); } #mv .fol-hide { padding:0; color:var(--muted); font-size:14px; }
  .mv-again { margin:16px 0 0; }
  .mv-only { margin:14px 0 0; } .mv-only h2 { margin:0 0 9px; font-size:14.5px; font-weight:600; } .mv-only form { display:flex; gap:8px; max-width:420px; margin:10px 0 0; } .mv-only p { margin:9px 0 0; } .mv-only p:empty { display:none; }
  .mv-only input { flex:1; min-width:0; height:40px; padding:0 12px; border:0; border-radius:9px; background:var(--soft); font-size:16px; }
  .fv-also { margin:44px 0 0; } .fv-also .mv-head { margin:0 0 2px; }
  .mv-card, .mv-note { margin:0 0 22px; padding:16px 18px; border-radius:12px; background:var(--soft); } .mv-card h2 { margin:0 0 6px; font-size:19px; letter-spacing:-.015em; } .mv-card p, .mv-note p { margin:0; } .mv-note p + p { margin-top:8px; }
  .mv-acts { display:flex; flex-wrap:wrap; gap:8px; margin:12px 0 0; }

  /* Saving and sharing, in its own window */
  .fv-dlg { width:min(560px, calc(100vw - 32px)); max-height:min(86vh, 860px); box-sizing:border-box; padding:22px 26px 14px; border:0; border-radius:16px; background:var(--card); color:var(--fg); box-shadow:0 24px 70px rgba(0,0,0,.45); }
  .fv-dlg::backdrop { background:rgba(5,7,12,.6); } .fv-dlg .mv-h2, .fv-dlg h2 { padding-right:40px; }
  .fv-dlg > .mv-close { position:sticky; top:0; float:right; margin:-8px -12px 0 0; }
  .mv-keep h3 { margin:22px 0 4px; font-size:16px; font-weight:650; } .mv-keep p { margin:0; line-height:1.5; } .mv-keep label { display:block; margin:12px 0 0; font-size:14px; font-weight:600; }
  .mv-link { width:100%; box-sizing:border-box; height:42px; margin:10px 0 0; padding:0 12px; border:0; border-radius:9px; background:var(--soft); font-size:15px; } .mv-link.mv-name { margin:6px 0; font-size:16px; }
  .mv-end { display:flex; flex-wrap:wrap; gap:0 18px; margin:18px 0 0 !important; border-top:1px solid var(--line); } .mv-end :is(button,a) { padding:12px 0; border:0; background:none; color:var(--muted); font-size:14px; text-decoration:none; cursor:pointer; } .mv-end :is(button,a):hover { color:var(--fg); }

  @media (max-width:999px) {
    main { padding:20px 16px 88px; }
    .fv-cols { grid-template-columns:minmax(0,1fr); }
    .fv-top { align-items:center; margin:0 0 12px; } .fv-top h1 { font-size:28px; } #mv-sub { display:none; margin-top:2px; } .is-empty #mv-sub { display:block; }
    .is-empty .fv-top { margin-bottom:18px; } .is-empty .fv-cols, .is-adding .fv-cols { grid-template-columns:minmax(0,1fr); }
    .is-adding #mv-open { position:fixed; left:16px; right:16px; bottom:calc(16px + env(safe-area-inset-bottom, 0px)); z-index:20; min-height:50px; font-size:16px; box-shadow:0 6px 22px rgba(0,0,0,.3); } .is-empty #mv-sub { font-size:16px; }
    .mv-btn { min-height:42px; padding:0 13px; }
    /* One row of what you follow; the list itself, with the map, opens over the page */
    .fv-chips { display:flex; gap:6px; margin:0 -16px; padding:0 16px 8px; overflow-x:auto; scrollbar-width:none; } .fv-chips::-webkit-scrollbar { display:none; }
    .fv-chips button { flex:none; display:inline-flex; align-items:center; gap:7px; min-height:40px; max-width:62vw; padding:0 13px; border:0; border-radius:20px; background:var(--soft); font-size:14.5px; font-weight:550; cursor:pointer; }
    .fv-chips b { min-width:0; font-weight:inherit; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } #mv .fv-chips [aria-pressed="true"] { background:var(--fg); color:var(--page); }
    #mv .fv-chips .edit { color:var(--accent); font-weight:600; }
    .fv-side { display:none; } .fv-open { overflow:hidden; }
    .fv-open .fv-side { display:block; position:fixed; inset:0; z-index:950; max-height:none; padding:12px 16px calc(40px + env(safe-area-inset-bottom, 0px)); background:var(--page); overscroll-behavior:contain; }
    .fv-close { display:flex; align-items:center; justify-content:space-between; min-height:44px; margin:0 0 10px; } .fv-close h2 { margin:0; font-size:21px; letter-spacing:-.02em; }
    .fv-f > button:first-child { min-height:46px; padding-right:52px; font-size:16px; } .fv-f .x { opacity:1; width:44px; height:44px; background:none; color:var(--muted); font-size:20px; }
    .mv-zoom button { width:40px; height:40px; } .mv-find { height:52px; } .fv-pick { grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 18px; } .fv-pick button { min-height:48px; } #mv .mv-picks .chip { min-height:42px; } .fv-line button { min-height:42px; }
    .fv-when { margin:0 -16px; padding:6px 12px; } .fv-when button { min-width:45px; }
    #fv-slot #mv-map { margin:0 0 6px; }
    body:has(#mv.is-adding) .my-schedule-pill { display:none; }   /* where the button is */
  }
  @media (max-width:640px) {
    .day h2 { padding:18px 0 7px; font-size:20px; }
    .ev { grid-template-columns:58px minmax(0,1fr) 36px; grid-template-rows:auto 1fr; column-gap:10px; padding:12px 0; } .ev + .ev::before { left:68px; } .fv-part { margin-left:68px; } .mv-more { padding-left:68px; }
    .ev-t { font-size:14px; } .ev-t small { margin-left:2px; font-size:11px; } .ev .tag { font-size:13px; }
    .ev > .ev-star { grid-column:3; } .ev:not(.lead) > .ev-img { grid-column:3; grid-row:2; width:58px; height:58px; margin:4px 0 0 -22px; } .ev:has(> .ev-img):not(.lead) .ev-b { padding-right:22px; }
    .ev.lead { grid-template-columns:minmax(0,1fr) 36px; column-gap:8px; padding-bottom:16px; } .ev.lead > .ev-img { grid-column:1/3; aspect-ratio:16/9; margin-bottom:12px; } .ev.lead > .ev-b, .ev.lead:not(:has(> .ev-img)) > .ev-b { grid-column:1; grid-row:2; } .ev.lead > .ev-star { grid-column:2; grid-row:2; }
    .fv-line p span { display:none; } #fv-view { height:42px; }
    .as-cards .evs { grid-template-columns:repeat(2,minmax(0,1fr)); gap:22px 12px; } .as-cards .ev:not(.lead) .ev-img { width:100%; height:100%; margin:0; } .as-cards .ev:has(> .ev-img):not(.lead) .ev-b { padding:0; } .bare .fv-pic > b { font-size:18px; } .fv-at, .fv-at .ev-t { font-size:13px; }
    .as-cards .ev-star { width:38px; height:38px; }
    .as-compact .ev { grid-template-columns:58px minmax(0,1fr) auto 32px; grid-template-rows:auto; column-gap:10px; padding:6px 0; } .as-compact .ev + .ev::before { left:68px; } .as-compact .ev > .ev-b { grid-row:1; display:block; padding:0 !important; } .as-compact .ev > .ev-star { grid-column:4; grid-row:1; } .as-compact .ev .tag { max-width:64px; }
    .mv-sug, .mv-places li { gap:1px 12px; } #mv-hits .mv-btns { flex-direction:column; align-items:flex-end; gap:0; }
    .fv-dlg { width:100vw; max-width:none; max-height:92dvh; margin:auto 0 0; border-radius:18px 18px 0 0; padding:18px 18px calc(18px + env(safe-area-inset-bottom, 0px)); }
  }
  @media (max-width:380px) { .fv-do .mv-btn { padding:0 11px; } }
"""

# Runs inside PAGE_JS, after everything in it
LOOK_JS = r"""
// --- The new look (feed_v2.py). These take the place of the functions by the same names above ---
// How the list looks: chosen here, kept in this browser
var VIEW='feed_view', view='list'; try{view=localStorage.getItem(VIEW)||'list';}catch(e){} if(['list','cards','compact'].indexOf(view)<0) view='list';
$('fv-view').addEventListener('change',function(){view=this.value; days=DAYS; try{localStorage.setItem(VIEW,view);}catch(e){} draw();});
var dlg=$('fv-dlg'), wide=matchMedia('(min-width:1000px)'), KIND={a:'Neighborhood',v:'Venue',g:'Group',m:'Genre'};
function weekday(d,how){return new Date(d+'T12:00:00Z').toLocaleDateString('en-US',how||{weekday:'long',timeZone:'UTC'});}
function near1(d,t){return d<t?'Last night, still on':d===t?'Today':d===addDays(t,1)?'Tomorrow':weekday(d);}
function isDay(w){return /^\d{4}-/.test(w);}
function inWhen(d,t,we){return d>=t&&(when==='all'||(when==='today'&&d===t)||(when==='weekend'&&we[d])||(when==='week'&&d<addDays(t,7))||d===when);}
function dot(k){return '<i class="dot '+k.charAt(0)+'" style="--c:'+colorOf(k)+'"></i>';}
function focusBack(box,was){if(!was) return; var b=[].filter.call(box.querySelectorAll('button'),function(x){return ['data-only','data-drop','data-when'].some(function(a){return was.hasAttribute(a)&&x.getAttribute(a)===was.getAttribute(a);});})[0]||$('mv-open'); if(b) b.focus({preventScroll:true});}

// A listing. The classes and data-* are the ones info() and the details panel read
function item(r,k,big,tile){   // tile: {on: "Tomorrow", more: how many other dates}, for the Cards view
  var url=esc(r.u||base), v=esc(r.v); if(r.vh&&v) v='<a href="'+esc(base+r.vh)+'">'+v+'</a>';
  var data=[['hr','hr'],['ll','ll'],['x','end'],['o','over'],['pg','e'],['pi','pic'],['sp','sp'],['gr','h'],['ni','night']].map(function(a){return a[0] in r?' data-'+a[1]+'="'+esc(r[a[0]])+'"':'';}).join('');
  var P=all(), kind=k.charAt(0), many=!only&&Object.keys(P).length>1, own=many&&kind==='v';   // a followed venue is named already
  var time='<time class="ev-t" datetime="'+r.t+'">'+(r.w?esc(r.w)+'<small>'+esc(r.m)+'</small>':'All<small>day</small>')+'</time>';
  var pic=r.i?'<a class="ev-img" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><img src="'+esc(r.i)+'" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></a>':'';
  var cost=r.f?'<span class="tag free">Free</span>':r.p?'<span class="tag">'+esc(r.p)+'</span>':'';
  var line='<p class="fv-l">'+('<span class="ev-v'+(own?' own':'')+'">'+[v,esc(r.s)].filter(Boolean).join(' \u00b7 ')+'</span>'+(many&&!own?'<span class="fv-src">'+dot(k)+esc(P[k].n)+'</span>':''))+(r.a?'<span class="also">'+esc(r.a)+'</span>':'')+'</p>';
  var title='<h3><a href="'+url+'" target="_blank" rel="noopener">'+esc(r.n)+'</a></h3>';
  if(tile){   // with no picture, the name is the picture
    var at='<p class="fv-at">'+esc(tile.on)+', '+time+'</p>';
    pic=r.i?pic.replace('onerror="this.parentNode.remove()"','onerror="this.closest(\'.ev\').classList.add(\'bare\'); this.remove()"'):'<a class="ev-img" href="'+url+'" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"></a>';
    pic='<div class="fv-pic" style="--c:'+tileOf(k,r.v)+'">'+pic+'<b aria-hidden="true">'+esc(r.n)+'</b>'+at+'</div>';
    line=line.replace(/<span class="also">.*?<\/span>/,'')+(cost||tile.more?'<p class="fv-cost">'+cost+(tile.more?'<span class="also">+ '+plural(tile.more,'more date')+'</span>':'')+'</p>':'');
  }
  var star='<button type="button" class="ev-star" data-star="'+esc(JSON.stringify([r.n,r.e||0,r.v||'',r.u||'',r.d]))+'" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">\u2606</button>';
  return '<li class="ev'+(big?' lead':tile&&!r.i?' bare':'')+'" data-id="'+r.id+'" data-day="'+r.d+'" data-cat="'+esc(r.c)+'"'+(r.f?' data-free':'')+data+'>'
    +(tile?pic+'<div class="ev-b">'+title+line+'</div>':big?pic+'<div class="ev-b"><p class="fv-why">Top pick \u00b7 '+time+'</p>'+title+line+(cost?'<p class="fv-cost">'+cost+'</p>':'')+'</div>':time+'<div class="ev-b">'+title+line+'</div>'+cost+pic)+star+'</li>';
}
// A card with no picture gets its area's color, or one of its own for each venue
function tileOf(k,v){if('am'.indexOf(k.charAt(0))>=0) return colorOf(k); var h=7, x=String(v||k); for(var i=0;i<x.length;i++) h=(h*31+x.charCodeAt(i))%9973; var c=SPARE.filter(function(p){return p[0]!=='#4B5563';}); return c[h%c.length][isLight()?0:1];}   // not the gray one
// The best listing of a full day, by the same rank as "Top picks", when it has a picture. The same show or room doesn't lead twice
function leadOf(rows,used){
  if(rows.length<8) return null; var best=null;
  rows.forEach(function(x){var r=x[0]; if(r.i&&r.q>=LEAD_RANK&&!used[r.n]&&!used[r.v]&&(!best||r.q>best[0].q)) best=x;});
  if(best) used[best[0].n]=used[best[0].v]=1; return best;
}
var LEAD_RANK=45;
function partOf(r){var h=r.hr; return h===undefined||!r.w?'Any time':h<5?'After midnight':h<12?'Morning':h<17?'Afternoon':h<21?'Evening':'Late';}

function draw(){
  var P=all(), keys=az(P), t=today(), we=weekend(), had=when, used={}, html='';
  if(only&&!P[only]) only='';
  if(isDay(when)&&when<t) had=when='all';
  when='all'; var every=collect(); when=had;
  var got=when==='all'?every:collect(), dates=Object.keys(got.by).sort();
  tint(keys); long=false;
  var empty=!keys.length&&!importing&&!coming&&!shared;
  // Someone starting a list picks a few places in a row, so the panel stays until they ask for the feed. A whole list arriving at once isn't that
  if(empty) adding=true; else if(shared||importing||(known&&!Object.keys(known).length&&keys.length>1)) adding=false;
  var open=!shared&&!importing&&(adding||!keys.length);
  root.classList.toggle('is-empty',empty); root.classList.toggle('is-adding',open&&!empty);
  $('mv-main').hidden=!keys.length||open; panel(keys); $('mv-foot').hidden=!!importing||!!shared; $('mv-shared').hidden=!shared||!!coming; $('fv-set').hidden=!!shared||(!keys.length&&!Object.keys(F.hidden()).length&&!L.stars()&&L.saving()!=='on');
  $('fv-side').hidden=!keys.length&&!empty; $('fv-chips').hidden=!keys.length||open;
  var called=shared?sharedName:''; $('mv-title').textContent=called||(coming?'\u00a0':shared?'A shared list':'My Feed'); $('mv-title').className=called?'named':''; $('mv-kick').hidden=!called;
  document.title=called?called+', a shared list'+TITLE.replace(/^My Feed/,''):TITLE;
  // One day's rows in order, and what "Top picks" left out of it
  function dayOf(d){
    var rows=[], more=[];
    Object.keys(got.by[d]).forEach(function(k){
      var rs=got.by[d][k], area=k.charAt(0)==='a'||isGenre(k), cap=area?PER_AREA:PER_VENUE, id=d+k;
      if(!only&&rs.length>cap+1) long=true;
      if(top&&!only&&!opened[id]&&rs.length>cap+1){
        var keep=area?rs.slice().sort(function(a,b){return (b.q||0)-(a.q||0);}).slice(0,cap):rs.slice(0,cap);
        more.push([id,rs.length-cap,P[k].n]); rs=keep;
      }
      rs.forEach(function(r){rows.push([r,k]);});
    });
    rows.sort(function(a,b){return !a[0].w-!b[0].w||(a[0].t<b[0].t?-1:a[0].t>b[0].t?1:0);});   // no set time: last
    return {rows:rows,more:more};
  }
  var later=dates.length>days;
  list.className='as-'+view;
  if(view==='cards'){   // one run of pictures, each with its day on it. A show on several dates is one card
    var cards=[], at={};
    dates.forEach(function(d){dayOf(d).rows.forEach(function(x){var id=x[0].n+'|'+x[0].v; if(at[id]) at[id].more++; else cards.push(at[id]={r:x[0],k:x[1],d:d,more:0});});});
    later=cards.length>days*6;
    html='<ul class="evs">'+cards.slice(0,days*6).map(function(c){return item(c.r,c.k,false,{on:c.d<=addDays(t,1)?near1(c.d,t):weekday(c.d,{weekday:'short',month:'short',day:'numeric',timeZone:'UTC'}),more:c.more});}).join('')+'</ul>';
  } else dates.slice(0,days).forEach(function(d){
    var got1=dayOf(d), rows=got1.rows, more=got1.more, part='', slim=view==='compact';
    var first=!slim&&d>=t&&leadOf(rows,used), parts=!slim&&rows.length>11;
    html+='<section class="day" data-day="'+esc(d)+'"><h2>'+near1(d,t)+'<span>'+(d===t||d===addDays(t,1)?weekday(d,{weekday:'long',month:'long',day:'numeric',timeZone:'UTC'}):weekday(d,{month:'long',day:'numeric',timeZone:'UTC'}))+'</span></h2><ul class="evs">'+(first?item(first[0],first[1],true):'');
    rows.forEach(function(x){
      if(x===first) return; var p=parts&&partOf(x[0]); if(p&&p!==part){part=p; html+='</ul><p class="fv-part">'+p+'</p><ul class="evs">';}
      html+=item(x[0],x[1]);
    });
    html+='</ul>'+(more.length?'<p class="mv-more">'+more.map(function(m){return '<button type="button" data-open="'+esc(m[0])+'">'+m[1]+' more '+({a:'in ',v:'at ',g:'from ',m:'in '}[m[0].charAt(10)])+esc(m[2])+'</button>';}).join(' &nbsp; ')+'</p>':'')+'</section>';
  });
  if(busy&&!got.n){list.className='as-list'; html='<ul class="evs" aria-hidden="true">'; for(var i=0;i<6;i++) html+='<li class="ev fv-wait"><span></span><div class="ev-b"><span></span><span></span></div></li>'; html+='</ul>';}
  list.innerHTML=html;
  $('mv-later').hidden=!later; $('mv-later-btn').textContent=view==='cards'?'Show more':'Show later dates'; $('fv-view').value=view;
  $('mv-left').hidden=!got.left; $('mv-left').textContent=plural(got.left,'event')+' at places you hid '+(got.left===1?'is':'are')+' left out.';
  hiddenList(); $('fv-hid-n').textContent=plural(Object.keys(F.hidden()).length,'place')+' you hid';
  var span=isDay(when)?(when===t?'today':when===addDays(t,1)?'tomorrow':'on '+weekday(when)):{all:'coming up',today:'today',weekend:'this weekend',week:'in the next 7 days'}[when];
  function many(x,w){var n=keys.filter(function(k){return k.charAt(0)===x;}).length; return n?plural(n,w):'';}
  var kinds=[many('a','neighborhood'),many('m','genre'),many('v','venue'),many('g','group')].filter(Boolean), those=only?({a:'in ',v:'at ',g:'from ',m:'in '}[only.charAt(0)])+P[only].n:shared?'on this list':'from what you follow';
  $('mv-sub').textContent=!keys.length?(coming?'Loading the list\u2026':importing||shared?'':'Follow neighborhoods, '+(GENRES_ON?'music genres, ':'')+'venues and groups, and see only what\u2019s on there. No account needed.'):(kinds.length>1?kinds.slice(0,-1).join(', ')+' and ':'')+kinds.slice(-1);
  $('fv-count').innerHTML=busy&&!got.n?'Loading what\u2019s coming up\u2026':got.n?plural(got.n,free?'free event':'event')+(when==='all'?'<span> '+span+'</span>':' '+span):'';
  $('mv-none').hidden=!!got.n||!keys.length||!!busy; list.setAttribute('aria-busy',busy?'true':'false');
  $('mv-none').textContent=free?'Nothing free is listed '+(when==='all'?'':span+' ')+those+'.':when==='all'?'Nothing is listed '+those+' right now. New dates show up here as soon as they\u2019re announced.':'Nothing '+span+' '+those+'.';
  strip(every.by,t,we); chips(P,keys); subset(P);
  $('mv-free').setAttribute('aria-pressed',free); $('mv-top').setAttribute('aria-pressed',top); $('mv-top').hidden=!top&&!long;
  putMap(open); drawMap(P,keys); suggest();
  var box=$('mv-note'); box.hidden=!notes.length; box.textContent=''; notes.forEach(function(x){box.appendChild(el('p','',x));});
  saving();
}

// The next two weeks, and how much is on each day
function strip(by,t,we){
  var box=$('fv-when'), at=box.scrollLeft, had=box.contains(document.activeElement)?document.activeElement:null, n={};
  Object.keys(by).forEach(function(d){var x=d<t?t:d; Object.keys(by[d]).forEach(function(k){n[x]=(n[x]||0)+by[d][k].length;});});
  var html=[['all','Any day'],['weekend','Weekend'],['week','7 days']].map(function(w){return '<button type="button" class="w" data-when="'+w[0]+'" aria-pressed="'+(when===w[0])+'">'+w[1]+'</button>';}).join('')+'<i></i>';
  for(var i=0;i<14;i++){var d=addDays(t,i), c=n[d]||0;
    html+='<button type="button" data-when="'+d+'" aria-pressed="'+(when===d||(when==='today'&&!i))+'"'+(c?'':' class="none"')+' aria-label="'+weekday(d,{weekday:'long',month:'long',day:'numeric',timeZone:'UTC'})+', '+plural(c,'event')+'" title="'+plural(c,'event')+'"><small>'+(i?weekday(d,{weekday:'short',timeZone:'UTC'}):'Today')+'</small><b>'+(+d.slice(8))+'</b></button>';}
  box.innerHTML=html; box.scrollLeft=at; var on=box.querySelector('[aria-pressed="true"]');
  if(on){var x=on.offsetLeft-box.offsetLeft; if(x<at) box.scrollLeft=x-12; else if(x+on.offsetWidth>at+box.clientWidth-56) box.scrollLeft=x+on.offsetWidth-box.clientWidth+60;}
  if(had) focusBack(box,had); edge();
}
function edge(){var b=$('fv-when'); b.classList.toggle('more',b.scrollLeft+b.clientWidth<b.scrollWidth-4);}
$('fv-when').addEventListener('scroll',edge,{passive:true}); window.addEventListener('resize',edge);

// What you follow: a list beside the page, one row of names on a phone, and a heading when it's only one of them
var shown='';
function chips(P,keys){
  var CAP=14, now=Date.now(), more=known&&keys.filter(function(k){return !known[k];}), side=$('fv-list'), had=document.activeElement, inSide=side.contains(had), inRow=$('fv-chips').contains(had), at=$('fv-chips').scrollLeft;
  if(more&&more.length===1&&keys.length>1) added[more[0]]=now;
  known={}; keys.forEach(function(k){known[k]=1;});
  function one(k){
    var some=onlyText(k), age=now-(added[k]||0), lit=age<NEW, s=state[k], n=s==='ok'?countOf(k):0;
    return '<li class="fv-f'+(s==='ok'&&n?'':' quiet')+(lit?' new':'')+'"'+(lit?' style="animation-delay:-'+age+'ms"':'')+'><button type="button" data-only="'+esc(k)+'" aria-pressed="'+(k===only)+'">'+dot(k)+'<b>'+esc(P[k].n)+(some?'<em>Only '+esc(some)+'</em>':'')+(s==='failed'?'<em>Couldn\u2019t load. Reload to try again.</em>':'')+'</b><small>'+(s==='ok'&&n?n.toLocaleString('en-US'):s==='loading'||s==='failed'||!s?'':'None now')+'</small></button>'
      +(shared?'':'<button type="button" class="x" data-drop="'+esc(k)+'" aria-label="Stop following '+esc(P[k].n)+'" title="Stop following">\u00d7</button>')+'</li>';
  }
  function kind(x,label){
    var mine=keys.filter(function(k){return k.charAt(0)===x;}); if(!mine.length) return '';
    var some=unfolded[x]||mine.length<=CAP+2?mine:mine.filter(function(k,i){return i<CAP||k===only||added[k];}), rest=mine.length-some.length;
    return '<h2>'+label+'</h2><ul>'+some.map(one).join('')+'</ul>'+(rest?'<button type="button" class="fv-text" data-unfold="'+x+'">'+rest+' more</button>':'');
  }
  side.innerHTML=kind('a','Neighborhoods')+kind('m','Genres')+kind('v','Venues')+kind('g','Groups');
  $('fv-chips').innerHTML='<button type="button" class="edit" id="fv-edit">'+(shared?'Map':'Map & list')+'</button>'+(keys.length>1?'<button type="button" data-only="" aria-pressed="'+!only+'">Everything</button>':'')+keys.map(function(k){return '<button type="button" data-only="'+esc(k)+'" aria-pressed="'+(k===only)+'">'+dot(k)+'<b>'+esc(P[k].n)+'</b></button>';}).join('');
  $('fv-chips').scrollLeft=at; var on=$('fv-chips').querySelector('[aria-pressed="true"]'); if(only!==shown&&on) $('fv-chips').scrollLeft=on.offsetLeft-$('fv-chips').offsetLeft-60; shown=only; if(inSide) focusBack(side,had); else if(inRow) focusBack($('fv-chips'),had);
  $('fv-side-title').textContent=shared?'On this list':'What you follow';
  genreNote(P,keys); oneOf(P);
}
function oneOf(P){
  var box=$('fv-place'), k=only; box.hidden=!k; if(!k) return;
  var to=state[k]==='quiet'&&k.charAt(0)==='v'?'':hrefOf(k), rows=upcoming(k), r=rows[0], html='<h2>'+dot(k)+esc(P[k].n)+'</h2><p>'+(state[k]==='failed'?'This one couldn\u2019t load. Reload the page to try again.':r?countOf(k).toLocaleString('en-US')+(k.charAt(0)==='a'?' this week':' coming up')+'. Next: '+esc(r.n)+', '+esc([dayWord(r.d,r.e),r.w?r.w.replace(':00','')+' '+r.m:''].filter(Boolean).join(' ')):state[k]==='loading'?'Loading\u2026':'Nothing listed right now. It stays on your list, and new dates show up here.')+'</p>';
  if(near[k]&&near[k].length) html+='<p>Now at this address: '+near[k].map(function(v){return '<a href="'+esc(base+'venues/'+v[0]+'/')+'">'+esc(v[1])+'</a>';}).join(', ')+'</p>';
  html+='<div class="fv-links"><button type="button" data-only="">\u2190 Everything</button>'+(to?'<a href="'+esc(to)+'"'+(isGroup(k)?' target="_blank" rel="noopener"':'')+'>'+(isGroup(k)?'Group\u2019s page':(k.charAt(0)==='a'?'Area page':KIND[k.charAt(0)]+' page'))+'</a>':'')+(shared?'':'<button type="button" data-drop="'+esc(k)+'">Stop following</button>')+'</div>';
  box.innerHTML=html;
}
function manage(){}

function panel(keys){
  var open=!shared&&!importing&&(adding||!keys.length);
  $('mv-add').hidden=!open; $('mv-shut').hidden=true; $('mv-open').hidden=!!shared||!keys.length; $('mv-open').setAttribute('aria-expanded',open); $('mv-open').textContent=open?'See my feed':'Add places';
  $('mv-also').hidden=open||!keys.length||!!shared;
  [['data-genre','m:'],['data-hood','a:']].forEach(function(x){root.querySelectorAll('['+x[0]+']').forEach(function(b){b.setAttribute('aria-pressed',F.has(x[1]+b.getAttribute(x[0])));});});
  root.querySelectorAll('[data-into]').forEach(function(b){b.setAttribute('aria-pressed',picked.i.indexOf(b.getAttribute('data-into'))>=0);});
  var box=$('mv-words'); box.textContent='';
  picked.w.forEach(function(w){var b=el('button','chip','\u201c'+w+'\u201d '); b.type='button'; b.setAttribute('data-word',w); b.setAttribute('aria-pressed','true'); b.setAttribute('aria-label','Remove the keyword '+w); b.appendChild(el('span','','\u00d7')); box.appendChild(b);});
}
function card(x,W){
  var v=x[0], a=el('article','mv-sug'), d=el('div'), h=el('h3'), n=el('a','',v[1]), words=picked.w.map(plain), t=W[v[0]]||[];
  var on=t.filter(function(y){return words.some(function(q){return starts(y,q);});}); on=on.concat(t.filter(function(y){return on.indexOf(y)<0;})).slice(0,2);
  n.href=hrefOf('v:'+v[0]); h.appendChild(n); d.appendChild(h); d.appendChild(el('p','',v[2]+' \u00b7 '+plural(v[3],'event')));
  if(on.length) d.appendChild(el('p','on',on.join(' \u00b7 ')));
  a.appendChild(d); a.appendChild(fol('v:'+v[0],v[1],v[4])); return a;
}

// The map is beside the page. On a phone it's with the list, and in the middle of the panel while adding
function putMap(open){var to=$(open&&!wide.matches?'fv-slot':'fv-home'); if($('mv-map').parentNode!==to) to.appendChild($('mv-map'));}
if(wide.addEventListener) wide.addEventListener('change',function(){sheet(false); draw();});
function sheet(on){document.documentElement.classList.toggle('fv-open',on&&!wide.matches); if(on) $('fv-done').focus({preventScroll:true}); else if($('fv-side').contains(document.activeElement)) document.activeElement.blur();}
root.addEventListener('click',function(ev){
  var b=ev.target.closest('button, [data-only]'); if(!b) return;
  if(b.id==='fv-edit') sheet(true); else if(b.id==='fv-done') sheet(false);
  else if(b.id==='mv-golink'||b.id==='fv-set'){sheet(false); dlg.showModal();}
  else if(b.id==='fv-dlg-x') dlg.close();
  else if(b.closest('.fv-f')&&b.hasAttribute('data-only')&&!wide.matches){sheet(false); scrollTo(0,0);}
  else if(b.id==='mv-open'||b.hasAttribute('data-open-add')) setTimeout(function(){scrollTo(0,0);},0);   // after the live page's own scroll to the panel
});
dlg.addEventListener('click',function(ev){if(ev.target===dlg) dlg.close();});
document.addEventListener('keydown',function(ev){
  if(ev.key!=='Escape'||ev.isComposing||document.querySelector('dialog[open], [popover]:popover-open')) return;
  if(document.documentElement.classList.contains('fv-open')) sheet(false);
},true);
"""


def _swap(text, *pairs):
    """Each of these has to be there: when follow_pages.py changes one, this says so instead of quietly leaving it out."""
    for old, new in pairs:
        if old not in text:
            raise ValueError(f"feed_v2: not in follow_pages.py any more: {old[:80]}")
        text = text.replace(old, new)
    return text


def script(page):
    """The live page's own script, from its finished HTML, with the new look in it."""
    js = page[page.index('<script src="follow.js?v='):]   # everything after this one, whatever goes with it
    js = js[js.index("</script>") + len("</script>"):]
    js = js[:js.index("</script>", js.index("readLink(); start(); settleHidden();")) + len("</script>")].strip()
    js = _swap(js, ("var base='../'", "var base='../../'"), ("fetch('places.json')", "fetch('../places.json')"), ("fetch('whats-on.json')", "fetch('../whats-on.json')"),
               ("'genres/'+k.slice(2)", "'../genres/'+k.slice(2)"), ("'See My Feed',F.home", "'See My Feed',location.pathname"),
               ("'.day[data-day=\"'+d+'\"] .ev'", "'.ev[data-day=\"'+d+'\"]'"),   # Cards has no days around it
               ("esc(n[3].toUpperCase())", "esc(n[3])"), ("esc(text.toUpperCase())", "esc(text)"),   # the map's names as they're written
               ("\nreadLink(); start(); settleHidden();", LOOK_JS + "\nreadLink(); start(); settleHidden();"))
    # A venue's and a group's events, and the RSS feed's address: each city has its own way, or none
    for old, new in (("shelf[f]=fetch(f)", "shelf[f]=fetch('../'+f)"), ("fetch('groups/'", "fetch('../groups/'"), ("new URL('../api/list/'", "new URL('../../api/list/'")):
        js = js.replace(old, new)
    return js


def render_page(hoods, site_url=None):
    import event_panel
    import guide_hubs
    import neighborhood_pages as NP
    import seo
    import venue_pages

    live = F.render_page(hoods, site_url)
    foot = re.search(r'<section class="mv-sec mv-keep" id="mv-foot">.*?</section>', live, re.S).group(0).replace('"../', '"../../')   # its links and settings, as they are
    meta = seo.build_seo_meta_tags(title=f"{F.NAME} · {seo.SITE_NAME}", path=f"{F.SLUG}/{FOLDER}/", site_url=site_url or seo.get_site_url(), noindex=True,
                                   description="A new look for My Feed, being tried out.")

    def pick(attr, pairs):
        return "".join(f'<button type="button" data-{attr}="{s}" data-name="{escape(n)}" aria-pressed="false">{escape(n)}</button>' for s, n in pairs)

    areas = pick("hood", [(s, NP.area_info(s)["name"]) for s in F.FIRST_HOODS if s in hoods])
    genres = pick("genre", [(s, guide_hubs.LABELS[s]) for s in F.GENRES])
    into = "".join(f'<button type="button" class="chip" data-into="{key}" aria-pressed="false">{escape(label)}</button>' for key, label, _c, _w in F.INTERESTS)
    main = f"""  <div id="mv">
  <div class="fv-top"><div><p class="mv-kick" id="mv-kick" hidden>A shared list</p><h1 id="mv-title" dir="auto">My Feed</h1><script>if(/^#see-/.test(location.hash))document.getElementById('mv-title').textContent='\u00a0';</script><p id="mv-sub"></p></div>
    <div class="fv-do"><button type="button" class="mv-btn" id="mv-golink" hidden>Share</button><button type="button" class="mv-btn main" id="mv-open" aria-expanded="false" aria-controls="mv-add" hidden>Add places</button></div></div>
  <section class="mv-card" id="mv-import" hidden><h2 id="mv-import-title"></h2><p id="mv-import-list"></p>
    <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-import-yes">Follow them</button><button type="button" class="mv-btn" id="mv-import-no">Not now</button></div></section>
  <section class="mv-card" id="mv-shared" hidden><p id="mv-shared-text"></p>
    <div class="mv-acts"><button type="button" class="mv-btn main" id="mv-shared-copy" hidden>Follow these too</button><button type="button" class="mv-btn" id="mv-shared-mine">Go to My Feed</button></div></section>
  <div class="mv-note" id="mv-note" role="status" hidden></div>
  <div class="fv-chips" id="fv-chips" role="group" aria-label="What you follow" hidden></div>
  <div class="fv-cols hood-hero-grid"><div>
  <section class="mv-add" id="mv-add" aria-labelledby="mv-add-title" hidden>
    <div class="mv-head"><h2 class="mv-h2" id="mv-add-title">Add places</h2><button type="button" class="mv-close" id="mv-shut" aria-label="Close">×</button></div>
    <input type="search" class="mv-find" id="mv-find" placeholder="Venue, area, group or keyword" aria-label="Find a venue, neighborhood or group by name or by what's on" autocomplete="off">
    <ul class="mv-places" id="mv-hits" aria-live="polite"></ul>
    <h3 class="fv-h3">Neighborhoods</h3><div id="fv-slot"></div>
    <div class="fv-pick">{areas}<button type="button" class="all" popovertarget="hood-menu">All neighborhoods</button></div>
    <div id="mv-genres" hidden><h3 class="fv-h3">Music genres</h3><p class="mv-muted">Adds the top pick of each day, from all over the city.</p><div class="fv-pick">{genres}</div></div>
    <h3 class="fv-h3">Venues you might like</h3><p class="mv-muted" id="mv-into-said">Pick what you’re into and these change to match.</p>
    <div class="mv-picks">{into}<span id="mv-words" style="display:contents"></span></div>
    <div class="mv-sugs" id="mv-sugs" style="margin-top:10px"></div>
    <button type="button" class="mv-btn mv-again" id="mv-again" hidden>Show others</button>
    <p class="mv-left">Workout classes are off unless you follow a studio. <a href="../../classes/#studios">See all the studios</a></p>
  </section>
  <div id="mv-main" hidden>
    <div class="fv-when" id="fv-when" role="group" aria-label="When"></div>
    <div class="fv-place" id="fv-place" hidden></div>
    <section class="mv-only" id="mv-only" aria-labelledby="mv-only-title" hidden><h2 id="mv-only-title"></h2>
      <div class="mv-picks" id="mv-only-kinds"></div>
      <form id="mv-only-form"><input type="text" id="mv-only-word" maxlength="40" placeholder="Or a word in the name, like board game" aria-label="Only events with this in their name" autocomplete="off"><button type="submit" class="mv-btn">Add</button></form>
      <p class="mv-muted" id="mv-only-said" role="status"></p></section>
    <p class="mv-muted mv-genre-note" id="mv-genre-note" hidden></p>
    <div class="fv-line"><p id="fv-count" aria-live="polite"></p><div><button type="button" id="mv-free" aria-pressed="false">Free</button><button type="button" id="mv-top" aria-pressed="false" hidden>Top picks</button><select id="fv-view" aria-label="View"><option value="list">List</option><option value="cards">Cards</option><option value="compact">Compact</option></select></div></div>
    <p class="hood-empty" id="mv-none" hidden></p>
    <div id="mv-list"></div>
    <p class="mv-left" id="mv-left" hidden></p>
    <div class="mv-later" id="mv-later" hidden><button type="button" class="mv-btn" id="mv-later-btn">Show later dates</button></div>
    <section class="fv-also" id="mv-also" hidden><div class="mv-head"><h2 class="mv-h2">You might like</h2><button type="button" class="fv-text" data-open-add>More</button></div><div class="mv-sugs" id="mv-sugs2"></div></section>
  </div></div>
  <aside class="fv-side" id="fv-side" aria-label="What you follow">
    <div class="fv-close"><h2 id="fv-side-title">What you follow</h2><button type="button" class="mv-btn main" id="fv-done">Done</button></div>
    <div id="fv-home"><div id="mv-map"><div class="hood-svg"></div></div></div>
    <div id="fv-list"></div>
    <details id="mv-hidden-box" hidden><summary id="fv-hid-n"></summary><p class="mv-muted" id="mv-hid-said">Left out of the neighborhoods on this page. The rest of the site still lists them.</p><ul id="mv-hidden"></ul></details>
    <button type="button" class="fv-text fv-set" id="fv-set">Save or share your list</button>
  </aside></div>
  <dialog class="fv-dlg" id="fv-dlg" aria-label="Save or share your list"><button type="button" class="mv-close" id="fv-dlg-x" aria-label="Close">×</button>{foot}</dialog>
  <noscript><p>Your list is kept in your browser, so this page needs JavaScript.</p></noscript>
  </div>
<script src="../../neighborhoods/panel.js?v={NP._version(event_panel.script())}"></script>
<script src="../follow.js?v={NP._version(F.FOLLOW_JS)}"></script>
{script(live)}"""
    page = venue_pages._shell(meta, [], main, "", "../../", nav=F.SLUG)
    page = page.replace(venue_pages._VENUE_CSS, "", 1)
    return page.replace("</style>", event_panel.CSS + CSS + "</style>", 1)


def write(base_dir, hoods, site_url=None):
    """feed/v2/index.html, after follow_pages.write_follow_pages. Returns the files written."""
    path = os.path.join(base_dir, F.SLUG, FOLDER, "index.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_page(hoods, site_url))
    return [path]
