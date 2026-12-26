"""The layout of /venues/ and /neighborhoods/: the guides' header and picture row (comedy_hub.py), then a card
per place with a picture, what's next there, search, filters, Near me and a map.

A place is a dict:
  {"slug", "name", "line" (what it is and where), "city" (template.CITY_LABELS key), "ll" ((lat, lng) or None), "events"
   (upcoming, start order), "count", "count_word" ("upcoming" | "this week"), "icon", "hue", "kinds" (space-
   separated filter keys), "group" (see PER_GROUP), "alt" (extra words the search box matches)}
venue_pages.py and neighborhood_pages.py build these; render() draws the page body.
"""
from datetime import datetime, timedelta
from html import escape

from scrapers import EASTERN
import near_words

SHOWN = 12          # cards per city before "Show all"
FEATURED = 14       # cards in the picture row
PER_GROUP = 3       # of one "group" in the picture row, so it isn't all comedy clubs or all Cambridge
PICTURE_DAYS = 14   # a card shows something on soon, not a picture from a show three months out
_BOROUGHS = ("boston", "cambridge", "somerville")   # the cities, in this order; any other after them

CSS = """
body.comedy-hub.dir-page { --c-red:#2563eb; --c-red-hover:#1d4ed8; --c-accent-rgb:59,130,246; }
body.comedy-hub.dir-page.ch-neighborhoods { --c-red:#0f766e; --c-red-hover:#115e59; --c-accent-rgb:20,184,166; }
.dir-page .ch-hero { background:radial-gradient(ellipse 70% 90% at 50% 0%, rgba(var(--c-accent-rgb),.32) 0%, rgba(var(--c-accent-rgb),.08) 50%, #0c0e14 100%); }
.dir-page [hidden] { display:none !important; }
.dir-page .ch-feat-media svg { width:40px; height:40px; color:hsl(var(--h) 75% 78%); opacity:.9; }
.dir-page .ch-feat-media { background:radial-gradient(circle at 30% 20%, hsl(var(--h) 60% 45% / .55), transparent 65%), #151822; }
.dir-page .ch-feat-media img { position:absolute; inset:0; z-index:1; }
.dir-page .ch-feat-top { z-index:2; }
.dp-wrap { max-width:1260px; margin:22px auto 0; padding:0 20px; }
.dp-bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 10px; }
.dp-bar .v-find { margin:0; flex:1 1 280px; width:auto; max-width:420px; min-height:44px; background:var(--c-surface); border-color:var(--c-border); color:var(--c-fg); }
.dp-chips { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 10px; }
.dp-note:empty { display:none; }
.dp-note { margin:4px 0 0; color:var(--c-muted); font-size:14px; }
.dp-map { height:420px; margin:12px 0 0; border:1px solid var(--c-border); border-radius:14px; overflow:hidden; background:var(--c-surface); z-index:0; }
.dp-sec h2 { display:flex; align-items:baseline; gap:10px; margin:26px 0 12px; font-size:20px; }
.dp-sec h2 span { font-size:13px; font-weight:500; color:var(--c-muted); }
.dp-grid { list-style:none; margin:0; padding:0; display:grid; gap:14px; grid-template-columns:repeat(auto-fill, minmax(220px, 1fr)); }
.dp-card { display:flex; flex-direction:column; height:100%; box-sizing:border-box; overflow:hidden; color:var(--c-fg); text-decoration:none;
  background:var(--c-surface); border:1px solid var(--c-border); border-radius:12px; transition:transform .15s ease, border-color .15s ease; }
.dp-card:hover { transform:translateY(-2px); border-color:var(--c-red); }
.dp-body { display:flex; flex-direction:column; gap:3px; padding:11px 13px 13px; }
.dp-body b, .dp-line { display:block; }
.dp-body b { font-size:15.5px; line-height:1.25; margin-bottom:2px; }
.dp-line { font-size:12.5px; color:var(--c-muted); }
.dp-next { margin-top:6px; font-size:13px; line-height:1.35; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.dp-next time { color:var(--c-amber-text); font-weight:700; }
.dp-more { margin:14px 0 0; }
.dp-wrap .hub-more-guides { --border:var(--c-border); }
@media (prefers-reduced-motion:reduce) { .dp-card, .dp-card:hover { transition:none; transform:none; } }
@media (max-width:760px) {
  .dp-wrap { padding:0 14px; margin-top:14px; }
  .dp-chips { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; margin-right:-14px; padding-right:14px; }
  .dp-chips .ch-qk { min-height:44px; }
  .dp-bar .v-find { flex:1 1 100%; max-width:none; font-size:16px; }
  .dp-bar .ch-qk { flex:1 1 0; min-height:44px; }
  .dp-map { height:320px; }
  /* A list of rows, picture on the left: twelve tall cards a city is a lot of scrolling */
  .dp-grid { grid-template-columns:minmax(0, 1fr); gap:10px; }
  .dp-card { flex-direction:row; align-items:stretch; }
  .dp-card .ch-feat-media { flex:0 0 104px; width:104px; aspect-ratio:auto; min-height:92px; }
  .dp-card .ch-feat-top { display:none; }
  .dp-card .dp-body { flex:1; min-width:0; }
}
"""

JS = near_words.add_to(r"""<script>
(function(){
var q=document.getElementById('v-find'), root=document.getElementById('dp-list'); if(!q||!root) return;
var note=document.getElementById('dp-note'), word=note.getAttribute('data-word'), LIMIT=+root.getAttribute('data-shown');
var secs=[].slice.call(root.querySelectorAll('.dp-sec')), items=[].slice.call(root.querySelectorAll('li'));
var pick={city:'',kind:''}, near=null, map=null, dots=null;
var nearSec=document.createElement('section'); nearSec.className='dp-sec'; nearSec.hidden=true;
nearSec.innerHTML='<h2>Closest to you</h2><ul class="dp-grid"></ul>'; root.insertBefore(nearSec,root.firstChild);
function plain(s){return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f'’.]/g,'');}
items.forEach(function(li){
  li._home=li.parentNode; li._t=plain(li.querySelector('.dp-find').textContent+' '+(li.getAttribute('data-alt')||''));
  var c=li.getAttribute('data-ll'); li._ll=c?c.split(',').map(Number):null;
});
// The page is built twice a day: move on from what's over since, and say Today and Tomorrow for the day it is now
function day(ms){return new Date(ms).toLocaleDateString('en-CA',{timeZone:'America/New_York'});}
var today=day(Date.now()), tomorrow=new Date(Date.parse(today+'T12:00:00Z')+864e5).toISOString().slice(0,10);
document.querySelectorAll('.dp-n').forEach(function(n){
  var prev=n.previousElementSibling, first=!prev||!prev.classList.contains('dp-n');
  n._shown=!first&&prev._shown; var live=Date.parse(n.getAttribute('data-end'))>Date.now();
  n.hidden=n._shown||!live; if(live) n._shown=true;
  var t=n.querySelector('time'), d=t.getAttribute('datetime').slice(0,10);
  t.textContent=(d===today?'Today':d===tomorrow?'Tomorrow':new Date(d+'T12:00:00Z').toLocaleDateString('en-US',{timeZone:'UTC',weekday:'short',month:'short',day:'numeric'}))+t.getAttribute('data-t');
});
function apply(){
  var words=plain(q.value).split(/\s+/).filter(Boolean), on=!!(words.length||pick.city||pick.kind), n=0;
  items.forEach(function(li){
    li._ok=words.every(function(w,i){return li._t.indexOf(w)>=0||nearWord(li._w=li._w||flatWords(li._t),w,i,words);})&&(!pick.city||li.getAttribute('data-city')===pick.city)
      &&(!pick.kind||(' '+li.getAttribute('data-kind')+' ').indexOf(' '+pick.kind+' ')>=0)&&(!near||!!li._ll);
    if(li._ok) n++;});
  if(near){
    items.filter(function(li){return li._ll;}).sort(function(a,b){return a._mi-b._mi;}).forEach(function(li){nearSec.lastChild.appendChild(li);});
    var k=0; items.slice().sort(function(a,b){return (a._mi||0)-(b._mi||0);}).forEach(function(li){li.hidden=!li._ok||k>=48; if(!li.hidden) k++;});
  } else items.forEach(function(li){li._home.appendChild(li);});
  nearSec.hidden=!near;
  secs.forEach(function(s){
    if(near){s.hidden=true; return;}
    var k=0, more=s.querySelector('.dp-more');
    s.querySelectorAll('li').forEach(function(li){var over=!on&&!s._all&&k>=LIMIT; if(li._ok) k++; li.hidden=!li._ok||over;});
    s.hidden=!k; if(more) more.hidden=on||s._all||k<=LIMIT;});
  note.textContent=!on?'':n?(n.toLocaleString()+' '+word+(n===1?'':'s')):'No '+word+' matches. Try fewer letters'+(pick.city||pick.kind?' or turn off a button':'')+'.';
  draw();
}
q.addEventListener('input',apply);
document.querySelectorAll('.dp-chips .ch-qk').forEach(function(b){b.addEventListener('click',function(){
  var k=b.getAttribute('data-dk'), v=b.getAttribute('data-v'); pick[k]=pick[k]===v?'':v;
  document.querySelectorAll('.dp-chips .ch-qk[data-dk="'+k+'"]').forEach(function(x){x.setAttribute('aria-pressed',x.getAttribute('data-v')===pick[k]?'true':'false');});
  apply();});});
secs.forEach(function(s){var b=s.querySelector('.dp-more'); if(b) b.addEventListener('click',function(){s._all=true; var next=s.querySelectorAll('li')[LIMIT]; apply(); if(next) next.querySelector('a').focus({preventScroll:true});});});
var here=document.getElementById('dp-near');
here.addEventListener('click',function(){
  if(near){near=null; here.setAttribute('aria-pressed','false'); apply(); return;}
  if(!navigator.geolocation){note.textContent='This browser can\'t share a location.'; return;}
  note.textContent='Finding you…';
  navigator.geolocation.getCurrentPosition(function(p){   // worked out here; the location never leaves the page
    var la=p.coords.latitude, lo=p.coords.longitude, best=1e9;
    items.forEach(function(li){if(!li._ll) return; var y=(li._ll[0]-la)*69, x=(li._ll[1]-lo)*52.4; li._mi=Math.sqrt(x*x+y*y); best=Math.min(best,li._mi);});
    if(best>8){note.textContent='You look to be outside Boston, Cambridge and Somerville.'; return;}
    near=[la,lo]; here.setAttribute('aria-pressed','true'); apply();
  },function(){note.textContent='No location. Type a neighborhood in the box instead.';},{maximumAge:600000,timeout:10000});
});
var mapBtn=document.getElementById('dp-map-btn'), box=document.getElementById('dp-map');
function draw(){
  if(!map||box.hidden) return;
  dots.clearLayers(); var pts=[];
  items.forEach(function(li){
    if(!li._ok||!li._ll) return; pts.push(li._ll);
    var a=li.querySelector('a'), d=document.createElement('div'), l=document.createElement('a'), s=document.createElement('div');
    l.href=a.getAttribute('href'); l.textContent=li.querySelector('b').textContent; l.style.fontWeight='700'; s.textContent=li.querySelector('.dp-line').textContent;
    d.appendChild(l); d.appendChild(s);
    L.circleMarker(li._ll,{radius:7,weight:1.5,color:'#fff',fillColor:getComputedStyle(document.body).getPropertyValue('--c-red').trim(),fillOpacity:.9}).bindPopup(d).addTo(dots);});
  if(near) L.circleMarker(near,{radius:8,weight:3,color:'#fff',fillColor:'#dc2626',fillOpacity:1}).bindPopup('You').addTo(dots);
  if(near) map.setView(near,14); else if(pts.length) map.fitBounds(pts,{padding:[24,24],maxZoom:15});
}
mapBtn.addEventListener('click',function(){
  if(!window.L){note.textContent='The map could not load.'; return;}
  box.hidden=!box.hidden; mapBtn.setAttribute('aria-pressed',box.hidden?'false':'true');
  if(!box.hidden&&!map){
    map=L.map(box,{scrollWheelZoom:false}).setView([40.73,-73.95],11);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19}).addTo(map);
    dots=L.layerGroup().addTo(map);
  }
  draw();
});
var row=document.getElementById('dp-row');
document.querySelectorAll('.ch-arrow[data-dir]').forEach(function(b){b.addEventListener('click',function(){row.scrollBy({left:(+b.getAttribute('data-dir'))*Math.max(257,row.clientWidth-120),behavior:'smooth'});});});
apply();
})();
</script>""")


def _picture(e):
    url = str(e.get("image") or "")
    return url if url.startswith("http") else ""


def pick(events, used=(), now=None):
    """(events to show, picture) for a card. It leads with the soonest event, or one starting within two hours of it
    that has a picture, so the two match. Failing that the picture is from a later event, two weeks out at most.
    No picture is used twice."""
    now = now or datetime.now(EASTERN)
    shown = next_up(events, now)
    if not shown:
        return [], ""
    for e in events:
        if shown[0]["_time"] <= e["_time"] <= shown[0]["_time"] + timedelta(hours=2) and _picture(e) and _picture(e) not in used:
            return next_up(events, now, lead=e), _picture(e)
    last = now + timedelta(days=PICTURE_DAYS)
    for e in events:
        if e["_time"] > last:
            break
        if _picture(e) and _picture(e) not in used:
            return shown, _picture(e)
    return shown, ""


def next_up(events, now=None, lead=None):
    """What's next, and what the page moves on to as the day goes by before the next build: the soonest event (or
    `lead`), the first one after it ends, and the first one on a later day."""
    from venue_pages import _end_of

    now = now or datetime.now(EASTERN)
    left = [e for e in events if _end_of(e) > now]
    if not left:
        return []
    out = [lead or left[0]]
    after = next((e for e in left if e["_time"] >= _end_of(out[0])), None)
    if after:
        out.append(after)
        later = next((e for e in left if e["_time"].date() > after["_time"].date()), None)
        if later and after["_time"].date() == out[0]["_time"].date():
            out.append(later)
    return out


def _when(e, today):
    """<time>: the script rewrites the day, so "Tomorrow" doesn't outlive midnight."""
    t = e["_time"]
    d = t.date()
    day = "Today" if d == today else "Tomorrow" if d == today + timedelta(days=1) else f"{t.strftime('%a, %b')} {t.day}"
    clock = "" if e.get("_time_unknown") or not (t.hour or t.minute) else t.strftime(", %-I:%M %p").replace(":00", "")
    return f'<time datetime="{t.isoformat()}" data-t="{clock}">{day}{clock}</time>'


def _nexts(shown, today, tag, cls, inner):
    """One element per event from pick(), the first showing. inner(time html, name) is what goes in it."""
    from venue_pages import _end_of

    return "".join(f'<{tag} class="{cls} dp-n" data-end="{_end_of(e).isoformat()}"{" hidden" if i else ""}>'
                   f'{inner(_when(e, today), escape(e.get("name") or "Event"))}</{tag}>' for i, e in enumerate(shown))


def _media(p, image):
    # "ch-feat-media" + <img> first is what carousel_images.localize looks for, to serve a small copy
    img = (f'<img src="{escape(image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">'
           if image else "")
    return (f'<div class="ch-feat-media" style="--h:{p["hue"]}">{img}<svg aria-hidden="true"><use href="#i-{p["icon"]}"/></svg>'
            f'<div class="ch-feat-top"><span class="ch-date-pill">{p["count"]:,} {p["count_word"]}</span></div></div>')


def _card(p, used, today):
    shown, image = pick(p["events"], used)
    if image:
        used.add(image)
    nxt = _nexts(shown, today, "span", "dp-next", lambda when, name: f"{when} {name}")
    ll = f' data-ll="{p["ll"][0]:.4f},{p["ll"][1]:.4f}"' if p.get("ll") else ""
    return (f'<li data-city="{p["city"]}" data-kind="{p.get("kinds", "")}" data-alt="{escape(p.get("alt", ""))}"{ll}>'
            f'<a class="dp-card" href="{p["slug"]}/">{_media(p, image)}<span class="dp-body"><span class="dp-find"><b>{escape(p["name"])}</b> '
            f'<span class="dp-line">{escape(p["line"])}</span></span>{nxt}</span></a></li>')


def _featured(places, today):
    """The picture row: the busiest places over the next week that have a picture, a few of each group."""
    now = datetime.now(EASTERN)
    week = now + timedelta(days=7)
    ranked = sorted(places, key=lambda p: -sum(1 for e in p["events"] if e["_time"] <= week))
    used, groups, out = set(), {}, []
    for p in ranked:
        shown, image = pick(p["events"], used, now)
        if not image or groups.get(p["group"], 0) >= PER_GROUP:
            continue
        used.add(image)
        groups[p["group"]] = groups.get(p["group"], 0) + 1
        out.append(f'<article class="ch-feat"><a href="{p["slug"]}/" tabindex="-1" aria-hidden="true">{_media(p, image)}</a>'
                   f'<div class="ch-feat-body"><div class="ch-feat-title"><a href="{p["slug"]}/">{escape(p["name"])}</a></div>'
                   f'<div class="ch-feat-venue">{escape(p["line"])}</div>'
                   + _nexts(shown, today, "div", "ch-feat-times",
                            lambda when, name: f'<span class="ch-feat-time">{when}</span><span class="ch-feat-venue">{name}</span>')
                   + '</div></article>')
        if len(out) >= FEATURED:
            break
    return "".join(out) if len(out) >= 4 else ""


def render(slug, title, sub, places, stats, word, eyebrow, find, kinds=(), extra=""):
    """The page inside <main>. stats: [(number, label)]; kinds: [(key, label)] for the filter buttons; extra: HTML after them."""
    import guide_hubs
    from template import CITY_LABELS

    today = datetime.now(EASTERN).date()
    row = _featured(places, today)
    if row:
        row = (f'<div class="ch-carousel-head"><span class="ch-eyebrow">{escape(eyebrow)}</span><div class="ch-arrows">'
               '<button type="button" class="ch-arrow" data-dir="-1" aria-label="Scroll left">‹</button>'
               '<button type="button" class="ch-arrow" data-dir="1" aria-label="Scroll right">›</button></div></div>'
               f'<div class="ch-carousel" id="dp-row">{row}</div>')
    used, sections, cities = set(), [], []
    for city in dict.fromkeys(_BOROUGHS + tuple(p["city"] for p in places)):
        ps = sorted((p for p in places if p["city"] == city), key=lambda p: (-p["count"], p["name"]))
        if not ps:
            continue
        label = "Nearby towns" if city == "other" else CITY_LABELS.get(city) or city.replace("_", " ").title()
        cities.append((city, label))
        more = (f'<button type="button" class="ch-qk dp-more" hidden>Show all {len(ps):,} in {escape(label)}</button>' if len(ps) > SHOWN else "")
        sections.append(f'<section class="dp-sec"><h2>{escape(label)} <span>{len(ps):,} {word}{"" if len(ps) == 1 else "s"}, busiest first</span></h2>'
                        f'<ul class="dp-grid">{"".join(_card(p, used, today) for p in ps)}</ul>{more}</section>')

    def chips(key, pairs, label):
        return (f'<div class="dp-chips" role="group" aria-label="{label}">' + "".join(
            f'<button type="button" class="ch-qk" data-dk="{key}" data-v="{k}" aria-pressed="false">{escape(lbl)}</button>' for k, lbl in pairs) + "</div>"
                if len(pairs) > 1 else "")

    numbers = "".join(f"<span><strong>{n:,}</strong> {escape(lbl)}</span>" for n, lbl in stats)
    return f"""<section class="ch-hero"><div class="ch-hero-inner">
  <div class="ch-hero-top"><h1>{escape(title)}</h1><p class="ch-sub">{escape(sub)}</p><div class="ch-stats">{numbers}</div></div>
  {row}
</div></section>
<div class="dp-wrap">
  <div class="dp-bar">
    <input class="v-find" id="v-find" type="search" placeholder="{escape(find)}" aria-label="Find a {word}">
    <button type="button" class="ch-qk" id="dp-near" aria-pressed="false">Near me</button>
    <button type="button" class="ch-qk" id="dp-map-btn" aria-pressed="false">Map</button>
    {extra}
  </div>
  {chips("city", cities, "City")}
  {chips("kind", kinds, "Kind of place")}
  <p class="dp-note" id="dp-note" data-word="{word}" role="status"></p>
  <div class="dp-map" id="dp-map" hidden></div>
  <div id="dp-list" data-shown="{SHOWN}">{"".join(sections)}</div>
  {guide_hubs.related_html(slug)}
</div>
{JS}"""
