"""The pages of the workout studios in studio_classes.json: one each under /venues/, and /classes/, the list of them all.

Nothing here touches the events. index() turns a saved studio into the same kind of record venue_pages.py and follow_pages.py use for a
venue ("studio": True), so a studio's page, its follow button and its events file for My Feed are theirs. They leave studios out of the
venue list, of other venues' "nearby", and of My Feed's suggestions unless the visitor asked for that kind of class or follows one already.
"""
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote

import guide_look
import studio_classes
from studio_list import ALIASES, CITIES, PAGE, event_place, hood_of

SLUG = "classes"
TYPE_LABELS = (("dance class", "Dance"), ("cycling class", "Cycling"), ("pilates class", "Pilates, barre & sculpt"), ("yoga class", "Yoga"), ("strength class", "Strength & HIIT"),
               ("boxing class", "Boxing"))

def _where(s):
    """(neighborhood or town, town) of a studio: ("Chelsea-Hudson Yards", "New York"), ("Astoria", "Astoria")."""
    town = s["address"].rsplit(",", 1)[-1].strip()
    return hood_of(s["lat"], s["lng"]) or town, town


def index(studios, now=None):
    """{slug: venue record} with the classes that haven't ended, in start order. A studio with none left keeps its page."""
    from scrapers import EASTERN
    now = now or datetime.now(timezone.utc)
    out = {}
    for slug, s in studios.items():
        hood, town = _where(s)
        events = []
        for start, minutes, title, kind, who, link, *own in s["classes"]:
            t = datetime.fromisoformat(start.replace("Z", "+00:00"))
            end = t + timedelta(minutes=minutes or 60)
            if end <= now:
                continue
            events.append({"name": title, "date": t.isoformat(), "end": end.isoformat() if minutes else None, "_time": t.astimezone(EASTERN), "url": link or s["url"],
                           "venue": s["name"], "address": s["address"], "lat": s["lat"], "lng": s["lng"], "category": kind, "_venue_slug": slug,
                           "_also": f"with {who}" if who else None, "price": own[0] if own else None})
        events.sort(key=lambda e: e["_time"])
        out[slug] = {"slug": slug, "name": s["name"], "address": s["address"], "neighborhood": hood, "town": town, "city": s["city"], "lat": s["lat"], "lng": s["lng"],
                     "events": events, "auto": True, "studio": True, "brand": s["brand"], "alias": ALIASES.get(s["brand"], "") + f" {town.lower()}",
                     "price": s.get("price") or "", "price_url": s.get("price_url") or "", "info": {"kind": s["kind"], "website": s["url"], "about": _about(s, hood, town)}}
    return out


def types_of(classes):
    """The TYPE_LABELS a studio does, the ones it does most first. An odd one out (one cardio class at a Pilates studio) doesn't count."""
    n = Counter(classes)
    return [t for t, k in n.most_common() if k >= max(2, len(classes) * .04)]


def _about(s, hood, town):
    labels = dict(TYPE_LABELS)
    kinds = [labels[t].lower() for t in types_of([c[3] for c in s["classes"]])[:3] if t in labels]
    what = f" Classes are mostly {', '.join(kinds)}." if kinds else ""
    place = hood if hood == town else f"{hood}, {town}"
    return f"{s['name']} is a {s['kind'][0].lower() + s['kind'][1:]} in {place}.{what} Follow it to see its classes in My Feed. Book on the studio's own site."


# --- /classes/: the guides' layout (comedy_hub.py: header band, filter panel, date buttons, cards, map, phone bar and sheet) with its own script ---

# The picture on a card: a line icon and color per kind of class, as places have on /venues/
_ICONS = {
    "cycling": ("56,189,248", '<circle cx="6" cy="16" r="4"/><circle cx="18" cy="16" r="4"/><path d="M6 16l3.5-7.5h6L18 16M9.5 8.5l3 7.5 3-7.5M15.5 8.5 14.5 5H17M8 6h3"/>'),
    "pilates": ("244,114,182", '<path d="M3 16h18M5 16v4M19 16v4M6 16v-3.5h8V16M14 14h5.5M17 14V7.5"/><circle cx="17" cy="5.5" r="2"/>'),
    "yoga": ("167,139,250", '<circle cx="12" cy="4.5" r="2"/><path d="M12 8.5v6M5 14c3 0 5.5-1.5 7-5 1.5 3.5 4 5 7 5M4 19.5c4 .8 7-.7 8-4 1 3.3 4 4.8 8 4"/>'),
    "strength": ("251,146,60", '<path d="M7 7v10M4 9.5v5M17 7v10M20 9.5v5M7 12h10"/>'),
    "boxing": ("248,113,113", '<path d="M8 16.5 5.5 12V8a3 3 0 0 1 3-3H15a4 4 0 0 1 4 4v3l-2 4.5zM8 16.5V20h9v-3.5M5.5 10.5H11"/>'),
    "dance": ("34,211,238", '<circle cx="14" cy="4.5" r="2"/><path d="M4 9.5l5-1.5 4 1.5 5-2.5M13 9.5 11 14l4 2.5V21M11 14l-5 5"/>'),
}


def _mask(paths):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>'
    return "url('data:image/svg+xml," + quote(svg, safe=" /:=.,-()") + "')"


CSS = """
.sc-page [hidden] { display:none !important; }
.sc-page .ch-sub a { color:var(--c-accent); }
.sc-tabs { display:inline-grid; grid-template-columns:1fr 1fr; margin-top:16px; border:1px solid var(--c-border); border-radius:10px; overflow:hidden; }
.sc-tabs button { min-height:44px; padding:0 22px; border:0; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:15px; font-weight:700; cursor:pointer; }
.sc-tabs button + button { border-left:1px solid var(--c-border); }
.sc-tabs button[aria-pressed="true"] { background:var(--c-accent); color:var(--c-on); }
.sc-tabs button:focus-visible { outline:2px solid var(--c-fg); outline-offset:-4px; }
.sc-n { color:var(--c-muted); }
/* What kind of class it is, in the first column: a line icon in the kind's color */
.sc-ico { display:grid; place-items:center; width:40px; height:40px; justify-self:end; border-radius:8px; background:rgba(var(--sc-c),.16); color:var(--c-fg); }
.sc-ico::before { content:""; width:24px; height:24px; background:currentColor; -webkit-mask:var(--li) center/contain no-repeat; mask:var(--li) center/contain no-repeat; }
.sc-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(min(100%,420px),1fr)); gap:0 36px; }
.sc-grid .ch-card { border-top:1px solid var(--c-border); }
.sc-grid .ch-card-lead { grid-template-columns:40px minmax(0,1fr); }
.sc-page .ch-day-hdr small { margin-left:8px; font-size:20px; color:var(--c-muted); }
.sc-page .ch-card .fol, .sc-go { display:inline-flex; align-items:center; justify-content:center; box-sizing:border-box; min-height:36px; min-width:96px; padding:0 14px; border:1px solid var(--c-border);
  border-radius:8px; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:13px; font-weight:700; text-decoration:none; }
.sc-page .ch-card .fol:hover, .sc-go:hover { border-color:var(--c-accent); color:var(--c-accent); }
.sc-page .ch-card .fol[aria-pressed="true"] { border-color:var(--c-accent); background:rgba(var(--c-accent-rgb),.2); }
.sc-lead { margin:0 0 14px; font-size:13.5px; color:var(--c-muted); } .sc-lead a { color:var(--c-accent); }
@media (max-width:640px) { .sc-page .ch-card-meta .ch-venue-btn { display:block; width:fit-content; } .sc-page .ch-dot { display:none; } }   /* the studio on a line of its own, so no dot is left hanging */
.sc-page .ch-near.on, .sc-page .ch-card-title a:hover, .sc-page .ch-venue-btn:hover, .sc-page .ch-venue-page a:hover, .sc-page .ch-map-note button, .sc-page .ch-pop-links a, .sc-page .ch-reset:hover { color:var(--c-accent); }
.sc-page .ch-pin { display:flex; }
.sc-page .leaflet-popup-content a { color:#1d4ed8; }
.sc-wait { min-height:60vh; }
@media (min-width:901px) { .sc-lead { display:none; } }   /* the header says it; phones have no room for it there */
@media (max-width:900px) {
  .sc-tabs { display:grid; margin-top:12px; } .sc-tabs button { min-height:44px; }
  .sc-page .ch-open-sheet.on, .sc-page .ch-feed-head .ch-near[aria-pressed="true"], .sc-page .ch-spot-in .ch-see { color:var(--c-accent); }
  .sc-page .ch-active button, .sc-page .ch-open-sheet.on { border-color:var(--c-accent); }
  .sc-page .ch-card-top { grid-template-columns:minmax(0,1fr) auto; }
  .sc-page .ch-card-actions { display:block; }
  .sc-page .ch-cta { display:inline-flex; min-height:44px; }
  .sc-page .ch-card .fol, .sc-go { min-height:44px; min-width:0; }
  .ch-page:has([data-mode="studios"]) .ch-open-sheet { flex:1; }
  .sc-page .ch-spot-in a { display:block; min-height:44px; box-sizing:border-box; padding:8px 0; border-top:1px solid var(--c-border); color:var(--c-fg); font-size:14.5px; font-weight:600; text-decoration:none; }
  .sc-page .ch-spot-in strong + a, .sc-page .ch-spot-in span + a { margin-top:8px; }
}
""" + "".join(f".sc-{k} {{ --sc-c:{rgb}; --li:{_mask(paths)}; }}\n" for k, (rgb, paths) in _ICONS.items())

JS = r"""<script>
(function(){
var $=function(i){return document.getElementById(i);}, all=function(s,r){return [].slice.call((r||document).querySelectorAll(s));};
var layout=$('ch-layout'), bar=$('ch-bar'), sheet=$('ch-sheet'), quick=document.querySelector('.ch-quick'), q=$('ch-search'), part=$('ch-time'), venue=$('ch-venue'), radius=$('ch-radius'),
  nearBtn=$('ch-near'), dropBtn=$('ch-drop'), sortBtn=$('ch-by-time'), note=$('ch-near-note'), spotEl=$('ch-spot'), mapNote=$('ch-map-note'), countEl=$('ch-count'), box=$('sc-classes'), more=$('ch-more');
var STEP=40, limit=STEP, mode='studios', day='', days={}, rows=[], near=null, picking=false, pinFrom='', fitNear=false, changed=false, spots=[], map=null, layer=null, nearLayer=null, loading=false;
var NAMES={cycling:'Cycling',pilates:'Pilates, barre & sculpt',yoga:'Yoga',strength:'Strength & HIIT',boxing:'Boxing',dance:'Dance'}, mq=window.matchMedia('(max-width:900px)');
function phone(){return mq.matches;}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function plain(s){return s.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f'\u2019]/g,'').replace(/[^a-z0-9]+/g,' ').trim();}
function both(s){var t=plain(s); return t+' '+t.replace(/ /g,'');}   // "handlebar" finds "Handle Bar"
function web(u,own){return (own?/^(https?:|\.\.\/)/:/^https?:/).test(u||'')?u:'';}
function clock(m){var h=Math.floor(m/60), n=m%60; return (h%12||12)+(n?':'+(n<10?'0':'')+n:'')+(h<12?' AM':' PM');}
function here(){var s=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date()), o={}; s.forEach(function(p){o[p.type]=p.value;}); return [o.year+'-'+o.month+'-'+o.day,o.hour*60+ +o.minute];}
function longDay(d){return new Date(d+'T12:00:00Z').toLocaleDateString('en-US',{timeZone:'UTC',weekday:'long',month:'long',day:'numeric'});}
function some(n,one,many){return n.toLocaleString()+' '+(n===1?one:many);}

// Every studio, as the page has it
var cards=all('#sc-studios .ch-card').map(function(el){var ll=(el.getAttribute('data-ll')||'').split(',').map(Number), a=el.querySelector('.ch-card-title a');
  return {el:el,home:el.parentNode,t:both(el.getAttribute('data-find')),kinds:el.getAttribute('data-types').split(' '),city:el.getAttribute('data-city'),la:ll.length>1?ll[0]:null,lo:ll[1],
    name:el.querySelector('.ch-card-title').textContent,line:el.querySelector('.ch-card-meta').textContent,url:a?a.getAttribute('href'):''};});
var closest=document.createElement('section'); closest.hidden=true; closest.innerHTML='<h2 class="ch-day-hdr">Closest first</h2><div class="sc-grid"></div>'; $('sc-studios').appendChild(closest);

// The page is built twice a day: drop days that are over, and say Today and Tomorrow for the day it is now
var today=here()[0], tomorrow=new Date(Date.parse(today+'T12:00:00Z')+864e5).toISOString().slice(0,10);
all('[data-day]').forEach(function(b){var d=b.getAttribute('data-day'); if(d<today){b.remove(); return;} if(!day) day=d;
  b.textContent=d===today?'Today':d===tomorrow?'Tomorrow':new Date(d+'T12:00:00Z').toLocaleDateString('en-US',{timeZone:'UTC',weekday:'short',month:'short',day:'numeric'});});

// --- filters ---
function ticked(name){return all('.sc-'+name).filter(function(c){return c.checked;}).map(function(c){return c.value;});}
function words(){return plain(q.value).split(' ').filter(Boolean);}
function has(t,w){return w.every(function(x){return t.indexOf(x)>=0;});}
function miles(p){if(p.la==null) return null; var r=Math.PI/180, x=(p.lo-near.lng)*r*Math.cos((p.la+near.lat)/2*r), y=(p.la-near.lat)*r; return Math.hypot(x,y)*3959;}
function far(d){return d<.1?'<0.1 mi':(d<10?d.toFixed(1):Math.round(d))+' mi';}
function counts(name,list,of){   // how many of what's listed each box would show
  var n={}; list.forEach(function(x){[].concat(of(x)).forEach(function(k){n[k]=(n[k]||0)+1;});});
  all('.sc-'+name).forEach(function(c){c.parentNode.querySelector('.sc-n').textContent='('+(n[c.value]||0).toLocaleString()+')';});
}
function pass(list,o){   // everything but the kind and city boxes, then those, each counted without itself
  var kinds=ticked('kind'), cities=ticked('city'), r=near?parseFloat(radius.value):NaN;
  list=list.filter(function(x){return o.ok(x)&&(!r||(o.place(x)._mi!=null&&o.place(x)._mi<=r));});
  var inKind=function(x){return !kinds.length||[].concat(o.kind(x)).some(function(k){return kinds.indexOf(k)>=0;});}, inCity=function(x){return !cities.length||cities.indexOf(o.place(x).city)>=0;};
  counts('kind',list.filter(inCity),o.kind); counts('city',list.filter(inKind),function(x){return o.place(x).city;});
  return list.filter(function(x){return inKind(x)&&inCity(x);});
}

function drawStudios(){
  cards.forEach(function(c){c._mi=near?miles(c):null;});
  var w=words(), on=pass(cards,{ok:function(c){return has(c.t,w);},place:function(c){return c;},kind:function(c){return c.kinds;}});
  cards.forEach(function(c){c.el.hidden=on.indexOf(c)<0; if(c.el.parentNode!==c.home||near) c.home.appendChild(c.el); var d=c.el.querySelector('.ch-dist'); d.hidden=c._mi==null; d.textContent=c._mi==null?'':' \u00b7 '+far(c._mi);});
  if(near) cards.slice().sort(function(a,b){return (a._mi==null)-(b._mi==null)||(a._mi||0)-(b._mi||0);}).forEach(function(c){closest.lastChild.appendChild(c.el);});
  closest.hidden=!near||!on.length;
  all('#sc-studios .sc-grid').forEach(function(g){var any=!!g.querySelector('.ch-card:not([hidden])'); g.hidden=!any; var h=g.previousElementSibling; if(h&&h.tagName==='H3') h.hidden=!any;});
  all('.sc-area').forEach(function(s){s.hidden=!!near||!s.querySelector('.ch-card:not([hidden])');});
  countEl.textContent=on.length?some(on.length,'studio','studios'):'No studio matches that.';
  more.parentNode.hidden=true;
  var pins=on.filter(function(c){return c.la!=null;});
  spots=pins.map(function(c){return {p:c,list:[c]};});
  mapNote.textContent=pins.length<on.length?some(pins.length,'studio','studios')+' on the map. The others have no pin yet.':some(pins.length,'studio','studios')+' on the map.';
  return on.length;
}

function card(r){   // the price goes in the button, as on the other guides; one that says more ("$32 mat, $48 reformer") is a tag
  var p=r._p, u=web(r[6])||web(p.site), own=web(p.page,true), t=esc(r[2]), cost=r[7]||p.price||'', short=/^\$[\d.]+$/.test(cost);
  return '<article class="ch-card"><div class="ch-card-top"><div class="ch-card-lead"><p class="ch-card-time">'+clock(r[0])+'</p><div class="ch-card-main"><h3 class="ch-card-title">'+
    (u?'<a href="'+esc(u)+'" target="_blank" rel="noopener">'+t+'</a>':t)+'</h3><p class="ch-card-meta"><button type="button" class="ch-venue-btn" data-at="'+esc(p.name)+'">'+esc(p.name)+'</button>'+
    (p.hood||p._mi!=null?'<i class="ch-dot"> \u00b7 </i>'+[esc(p.hood||''),p._mi!=null?'<span class="ch-dist">'+far(p._mi)+'</span>':''].filter(Boolean).join(' \u00b7 '):'')+(own?'<span class="ch-venue-page"> \u00b7 <a href="'+esc(own)+'">Studio info</a></span>':'')+
    '</p><div class="ch-tags">'+[NAMES[r[3]],r[1]?r[1]+' min':'',r[5]?'with '+r[5]:'',short&&u?'':cost].filter(Boolean).map(function(x){return '<span class="ch-tag">'+esc(x)+'</span>';}).join('')+'</div></div></div>'+
    (u?'<div class="ch-card-actions"><a class="ch-cta" href="'+esc(u)+'" target="_blank" rel="noopener">'+(own?'Book':'Details')+(short?' \u00b7 '+cost:'')+'</a></div>':'')+'</div></article>';
}
function load(d){   // a day's classes are a file of their own, read when it's picked
  if(loading===d) return; loading=d;
  fetch(d+'.json').then(function(r){if(!r.ok) throw 0; return r.json();}).then(function(j){
    var ps=j.p.map(function(p){return {name:p[0],hood:p[1],city:p[2],page:p[3],site:p[4],price:p[5],la:p[6]==null?null:p[6],lo:p[7]};});
    j.r.forEach(function(r){r._p=ps[r[4]]; r._t=both(r[2]+' '+r._p.name+' '+r._p.hood+' '+NAMES[r[3]]+' '+r[5]);}); days[d]=j.r; if(loading===d) loading=false; if(day===d) draw();
  }).catch(function(){if(loading===d) loading=false; if(d===day&&mode==='times'){countEl.textContent=''; box.innerHTML='<div class="ch-empty">The class times couldn\u2019t load. Try again in a moment.</div>';}});
}
function drawTimes(){
  var list=days[day], now=here(), w=words(), t=part.value, at=venue.value;
  if(!list){countEl.textContent='Loading\u2026'; box.textContent=''; box.className='sc-wait'; more.parentNode.hidden=true; load(day); return 0;}
  list.forEach(function(r){r._p._mi=near?miles(r._p):null;});
  rows=pass(list,{ok:function(r){return (day!==now[0]||r[0]>=now[1])&&(t==='all'||(t==='early'?r[0]<600:t==='mid'?r[0]>=600&&r[0]<960:r[0]>=960))&&(at==='all'||r._p.name===at)&&has(r._t,w);},
    place:function(r){return r._p;},kind:function(r){return r[3];}});
  if(near) rows.sort(function(a,b){var x=a._p._mi, y=b._p._mi; return (x==null)-(y==null)||(x||0)-(y||0)||a[0]-b[0];});
  var html='<h2 class="ch-day-hdr">'+esc(longDay(day))+'</h2>', hour=-1;
  rows.slice(0,limit).forEach(function(r){var h=near?0:Math.floor(r[0]/60); if(h!==hour){html+=(hour<0?'':'</div>')+(near?'':'<h3 class="ch-boro-hdr">'+clock(h*60)+'</h3>')+'<div class="ch-cards">'; hour=h;} html+=card(r);});
  box.className=''; box.innerHTML=rows.length?html+'</div>':html+'<div class="ch-empty">'+(day===now[0]&&!list.some(function(r){return r[0]>=now[1];})?'No classes left today. Pick another day above.':'No classes match. Try another day or reset the filters.')+'</div>';
  countEl.textContent=phone()?some(rows.length,'class','classes'):rows.length>limit?'Showing '+limit+' of '+some(rows.length,'class','classes'):some(rows.length,'class','classes');
  more.parentNode.hidden=rows.length<=limit;
  var by=new Map(); rows.forEach(function(r){if(r._p.la!=null){if(!by.has(r._p)) by.set(r._p,[]); by.get(r._p).push(r);}});
  spots=[]; by.forEach(function(l,p){spots.push({p:p,list:l});}); spots.sort(function(a,b){return b.list.length-a.list.length;});
  mapNote.textContent=some(spots.length,'place','places')+' with classes '+(day===today?'today':day===tomorrow?'tomorrow':'on '+longDay(day))+'.';
  return rows.length;
}
function draw(){
  var n=mode==='times'?drawTimes():drawStudios(); drawMap(); drawBar(n);
}
function change(){changed=true; limit=STEP; draw();}

// --- the map (Leaflet is only fetched once a map is on screen) ---
var leaflet=null;
function getMap(){
  if(!leaflet){
    var add=function(tag,o){return new Promise(function(ok,no){var e=Object.assign(document.createElement(tag),o); e.onload=ok; e.onerror=no; document.head.appendChild(e);});}, at='https://unpkg.com/leaflet@1.9.4/dist/leaflet';
    leaflet=Promise.all([add('link',{rel:'stylesheet',href:at+'.css'}),add('script',{src:at+'.js'})]).then(function(){
      map=L.map('ch-map',{scrollWheelZoom:false}); L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors'}).addTo(map);
      layer=L.layerGroup().addTo(map); nearLayer=L.layerGroup().addTo(map); fit(); map.on('zoomend',pins);
      map.on('click',function(e){spotEl.hidden=true; if(picking) setNear({lat:e.latlng.lat,lng:e.latlng.lng,pin:true,label:'your pin'});});
    });
    leaflet.catch(function(){leaflet=null; mapNote.textContent='The map couldn\u2019t load. Reload the page to try again.';});
  }
  return leaflet;
}
function fit(){   // where most of them are: a studio far out doesn't zoom the city away
  var c=cards.filter(function(x){return x.la!=null;}), mid=function(k){var l=c.map(function(x){return x[k];}).sort(function(a,b){return a-b;}); return l[Math.floor(l.length/2)];};
  map.setView(c.length?[mid('la'),mid('lo')]:[+layout.getAttribute('data-lat'),+layout.getAttribute('data-lng')],12);
}
function drawMap(){
  if(!$('ch-map').offsetWidth) return;
  getMap().then(function(){
    map.invalidateSize(); nearLayer.clearLayers();
    if(near){
      var r=parseFloat(radius.value), c=L.circle([near.lat,near.lng],{radius:(r||1)*1609.34,color:'#2563eb',weight:1,fillOpacity:.06}); if(r) c.addTo(nearLayer);
      L.marker([near.lat,near.lng],{icon:L.divIcon({className:'ch-you',iconSize:[14,14]}),interactive:false,zIndexOffset:1000}).addTo(nearLayer);
      if(fitNear){map.fitBounds(L.latLng(near.lat,near.lng).toBounds((r||1)*3218.7),{padding:[10,10]}); fitNear=false;}
    }
    pins();
  },function(){});
}
function pins(){   // pins that would overlap are one, with their classes added up
  var z=map.getZoom(), groups=[]; layer.clearLayers(); spotEl.hidden=true;
  spots.forEach(function(s){var pt=map.project([s.p.la,s.p.lo],z), g=groups.filter(function(x){return x.pt.distanceTo(pt)<32;})[0]; if(g){g.s.push(s); g.n+=s.list.length;} else groups.push({pt:pt,s:[s],n:s.list.length});});
  groups.forEach(function(g){
    var one=g.s.length===1, p=g.s[0].p, size=one?(g.n>9?28:24):g.n>99?40:34;
    L.marker([p.la,p.lo],{title:one?p.name:g.s.length+(mode==='times'?' places':' studios'),icon:L.divIcon({className:'ch-pin'+(one?'':' ch-many'),html:mode==='studios'&&one?'':String(g.n),iconSize:mode==='studios'&&one?[16,16]:[size,size]})}).addTo(layer).on('click',function(){
      if(picking) return;
      if(!one){var b=L.latLngBounds(g.s.map(function(x){return [x.p.la,x.p.lo];})), to=Math.min(17,map.getBoundsZoom(b,false,L.point(30,30))); if(to>z) return map.setView(b.getCenter(),to);}
      if(phone()){spotEl.innerHTML='<button type="button" class="ch-x" data-unspot aria-label="Close">\u2715</button>'+g.s.map(spot).join(''); spotEl.hidden=false; spotEl.scrollTop=0;}
      else L.popup({maxHeight:180}).setLatLng([p.la,p.lo]).setContent(g.s.map(pop).join('<hr>')).openOn(map);
    });
  });
}
function pop(s){
  var p=s.p, own=web(mode==='times'?p.page:p.url,true);
  return '<strong>'+esc(p.name)+'</strong><br>'+esc(mode==='times'?(p.hood?p.hood+' \u00b7 ':'')+some(s.list.length,'class','classes'):p.line)+'<div class="ch-pop-links">'+
    (mode==='times'?'<a href="#" data-at="'+esc(p.name)+'">Classes here \u2192</a><br>':'')+(own?'<a href="'+esc(own)+'">Studio info \u2192</a><br>':'')+'<a href="#" data-from="'+p.la+','+p.lo+'" data-name="'+esc(p.name)+'">Closest to here first \u2192</a></div>';
}
function spot(s){
  var p=s.p, n=s.list.length, own=web(mode==='times'?p.page:p.url,true);
  return '<div class="ch-spot-in"><strong>'+esc(p.name)+'</strong><br><span>'+esc(mode==='times'?p.hood:p.line)+'</span>'+(mode!=='times'?'':s.list.slice(0,4).map(function(r){var u=web(r[6])||web(p.site), t=esc(r[2])+'<small>'+esc(clock(r[0])+(r[1]?' \u00b7 '+r[1]+' min':'')+(r[5]?' \u00b7 with '+r[5]:'')+(r[7]||p.price?' \u00b7 '+(r[7]||p.price):''))+'</small>';
    return u?'<a href="'+esc(u)+'" target="_blank" rel="noopener">'+t+'</a>':'<div>'+t+'</div>';}).join('')+(n>4?'<button type="button" class="ch-see" data-at="'+esc(p.name)+'">See all '+n+' here</button>':''))+(own?'<a href="'+esc(own)+'">Studio info</a>':'')+'</div>';
}

// --- Near me and a dropped pin: worked out in the browser, the location never leaves the page ---
function labels(){
  var pin=!!near&&!!near.pin, on=!!near&&!pin, off=phone()?'':'<span aria-hidden="true">\u2715</span>';
  sortBtn.textContent=mode==='times'?'Time':'A to Z'; sortBtn.setAttribute('aria-pressed',String(!near&&!picking));
  [[nearBtn,on],[dropBtn,pin||picking]].forEach(function(x){x[0].classList.toggle('on',x[1]); x[0].setAttribute('aria-pressed',String(x[1]));}); dropBtn.classList.toggle('ch-wait',picking);
  nearBtn.innerHTML=on?'<span class="ch-near-lbl">'+esc(near.you?'Near you':phone()?'Near here':'Near '+near.label)+'</span>'+off:'Near me';
  dropBtn.innerHTML=picking?'Cancel':pin?'Your pin'+off:'Drop a pin';
  radius.hidden=!near; $('ch-dist-home').hidden=!near||!phone();
}
function stopPick(){picking=false; document.body.classList.remove('ch-picking'); note.textContent=''; labels();}
function setNear(p){
  var back=phone()&&layout.getAttribute('data-view')==='map'&&p&&p.pin&&pinFrom!=='map'; near=p; fitNear=!!p&&!p.pin; if(!p) radius.value='all'; stopPick(); change(); if(back) setView('list'); else toList();
}
nearBtn.addEventListener('click',function(){
  if(near&&!near.pin){setNear(null); return;}
  if(!navigator.geolocation){note.textContent='Location isn\u2019t available here. Drop a pin instead.'; return;}
  nearBtn.textContent='Finding you\u2026'; note.textContent='';
  navigator.geolocation.getCurrentPosition(function(p){setNear({lat:p.coords.latitude,lng:p.coords.longitude,you:true});},function(){labels(); note.textContent='Couldn\u2019t get your location. Drop a pin instead.';},{timeout:10000,maximumAge:300000});
});
dropBtn.addEventListener('click',function(){
  if(picking){stopPick(); if(phone()&&pinFrom!=='map') setView('list'); return;}
  if(near&&near.pin){setNear(null); return;}
  pinFrom=layout.getAttribute('data-view'); if(phone()&&pinFrom!=='map') setView('map');
  getMap().then(function(){picking=true; document.body.classList.add('ch-picking'); map.closePopup(); spotEl.hidden=true; labels(); note.textContent='Tap the map where you want to start from.'; if(!phone()) $('ch-map').scrollIntoView({block:'nearest'});},function(){note.textContent='The map couldn\u2019t load.';});
});
sortBtn.addEventListener('click',function(){if(near) setNear(null);});

// --- phones: the bar, the sheet and the two views. Computers keep everything where the HTML has it ---
function put(el,home,first){if(el.parentNode!==home){if(first) home.insertBefore(el,home.firstChild); else home.appendChild(el);}}
function place(){
  var on=phone(), m=layout.getAttribute('data-view')==='map', feed=document.querySelector('.ch-feed-col'), wrap=document.querySelector('.ch-near-wrap');
  put(q,on?document.querySelector('.ch-bar-top'):$('ch-search-home'),on); put(quick,on?document.querySelector('.ch-bar-dates'):feed,true); put($('ch-sidebar'),on?$('ch-sheet-body'):layout,true);
  put($('ch-map-box'),on?$('ch-map-col'):$('ch-map-home')); put(wrap,on&&m?document.querySelector('.ch-map-wrap'):document.querySelector('.ch-feed-head')); put(radius,on?$('ch-dist-home'):wrap);
  if(on&&m) put(note,bar); else if(note.parentNode!==feed) feed.insertBefore(note,$('sc-times')); if(!on&&sheet.open) sheet.close();
}
function measure(){document.body.style.setProperty('--ch-top',bar.offsetHeight+(parseFloat(getComputedStyle(bar).top)||0)+'px');}
function toList(){if(!phone()) return; measure(); var gap=layout.getBoundingClientRect().top-(parseFloat(document.body.style.getPropertyValue('--ch-top'))||0); if(gap<0||layout.getAttribute('data-view')==='map') window.scrollBy({top:gap,behavior:'instant'});}
function setView(v){layout.setAttribute('data-view',v); if(picking&&v!=='map') stopPick(); press('chview',v); place(); labels(); measure(); drawMap(); toList();}
function press(name,v){all('[data-'+name+']').forEach(function(b){b.setAttribute('aria-pressed',String(b.getAttribute('data-'+name)===v));});}
function drawBar(n){
  var tags=ticked('kind').map(function(k){return ['kind',k,NAMES[k]];}).concat(all('.sc-city').filter(function(c){return c.checked;}).map(function(c){return ['city',c.value,c.parentNode.querySelector('span').textContent];}));
  if(mode==='times'&&part.value!=='all') tags.push(['part','',part.options[part.selectedIndex].text]);
  if(mode==='times'&&venue.value!=='all') tags.push(['venue','',venue.value]);
  if(near&&radius.value!=='all') tags.push(['radius','','Within '+radius.options[radius.selectedIndex].text]);
  $('ch-active').hidden=!tags.length; $('ch-active').innerHTML=tags.map(function(t){return '<button type="button" data-off="'+t[0]+'" data-v="'+esc(t[1])+'" aria-label="'+esc('Remove filter: '+t[2])+'">'+esc(t[2])+' <span aria-hidden="true">\u00d7</span></button>';}).join('');
  $('ch-open-sheet').textContent='Filters'+(tags.length?' ('+tags.length+')':''); $('ch-open-sheet').classList.toggle('on',tags.length>0);
  $('ch-show').textContent=n?'Show '+(mode==='times'?some(n,'class','classes'):some(n,'studio','studios')):loading?'Show':'Nothing matches';
  var on=quick.querySelector('[aria-pressed="true"]'); if(on&&phone()){var a=on.getBoundingClientRect(), b=quick.getBoundingClientRect(); if(a.left<b.left) quick.scrollLeft+=a.left-b.left; else if(a.right>b.right-24) quick.scrollLeft+=a.right-b.right+24;}
  measure();
}
function show(v){
  mode=day?v:'studios'; layout.setAttribute('data-mode',mode); press('show',mode); var t=mode==='times';
  $('sc-times').hidden=$('sc-when').hidden=$('sc-where').hidden=quick.hidden=!t; $('sc-studios').hidden=t; q.placeholder=t?'Class, studio, area\u2026':'Studio, area\u2026'; $('ch-map').setAttribute('aria-label',t?'Map of classes':'Map of studios');
  if(map) map.closePopup(); limit=STEP; labels(); draw();
}
function goTo(name){if(!all('option',venue).some(function(o){return o.value===name;})) venue.add(new Option(name,name)); venue.value=name; if(map) map.closePopup(); change(); if(phone()) setView('list');}

document.addEventListener('click',function(ev){
  var b=ev.target.closest&&ev.target.closest('[data-show],[data-day],[data-chview],[data-at],[data-from],[data-off],[data-unspot]'); if(!b) return;
  if(b.hasAttribute('data-day')){day=b.getAttribute('data-day'); press('day',day); change(); toList();}
  else if(b.hasAttribute('data-chview')) setView(b.getAttribute('data-chview'));
  else if(b.hasAttribute('data-at')){ev.preventDefault(); goTo(b.getAttribute('data-at'));}
  else if(b.hasAttribute('data-from')){ev.preventDefault(); var ll=b.getAttribute('data-from').split(','); map.closePopup(); setNear({lat:+ll[0],lng:+ll[1],label:b.getAttribute('data-name')});}
  else if(b.hasAttribute('data-unspot')) spotEl.hidden=true;
  else if(b.hasAttribute('data-off')){
    var k=b.getAttribute('data-off'); if(k==='part') part.value='all'; else if(k==='venue') venue.value='all'; else if(k==='radius') radius.value='all'; else all('.sc-'+k+'[value="'+b.getAttribute('data-v')+'"]')[0].checked=false; change(); toList();
  }
  else{var v=b.getAttribute('data-show'); history.replaceState(null,'',v==='studios'?'#studios':location.pathname); show(v);}
});
q.addEventListener('input',change);
[part,venue].concat(all('.sc-kind'),all('.sc-city')).forEach(function(x){x.addEventListener('change',change);});
radius.addEventListener('change',function(){fitNear=true; change();});
more.addEventListener('click',function(){limit+=STEP; draw();});
$('ch-reset').addEventListener('click',function(){q.value=''; part.value=venue.value=radius.value='all'; all('.ch-sidebar input[type=checkbox]').forEach(function(c){c.checked=false;}); change();});
$('ch-clear').addEventListener('click',function(){$('ch-reset').click();});
$('ch-open-sheet').addEventListener('click',function(){changed=false; sheet.showModal();});
sheet.addEventListener('click',function(ev){if(ev.target===sheet||ev.target.closest('[data-chshut]')) sheet.close();});
sheet.addEventListener('close',function(){if(changed) toList();});
mq.addEventListener('change',function(){place(); labels(); draw();}); window.addEventListener('resize',measure);
window.addEventListener('hashchange',function(){show(location.hash==='#studios'?'studios':'times');});
press('day',day); place(); show(location.hash==='#studios'?'studios':'times');
})();
</script>"""


def _head(first_day):
    """The guides' font, without the map's script: this page fetches that when a map is on screen. And today's classes, asked for at once."""
    import comedy_hub
    fonts = "\n".join(line for line in comedy_hub.COMEDY_HEAD.split("\n") if "leaflet" not in line)
    return fonts + (f'\n<link rel="preload" href="{first_day}.json" as="fetch" crossorigin="anonymous">' if first_day else "")


def _key(t):
    return t.split(" ")[0]


def _icon(types):
    return f'<span class="sc-ico{f" sc-{types[0]}" if types else ""}" data-ph="ball" aria-hidden="true"></span>'


def _studio_card(title, meta, tags, action, find, types, city, ll=""):
    return (f'<article class="ch-card" data-find="{escape(find)}" data-types="{" ".join(types)}" data-city="{city}"{f" data-ll={chr(34)}{ll}{chr(34)}" if ll else ""}><div class="ch-card-top">'
            f'<div class="ch-card-lead">{_icon(types)}<div class="ch-card-main"><h3 class="ch-card-title">{title}</h3><p class="ch-card-meta">{escape(meta)}<span class="ch-dist" hidden></span></p></div></div>'
            f'<div class="ch-card-actions">{action}</div></div><div class="ch-tags">{"".join(f'<span class="ch-tag">{escape(x)}</span>' for x in tags if x)}</div></article>')


def _studio_row(v, now):
    import follow_pages
    types = types_of([e["category"] for e in v["events"]])
    labels = dict(TYPE_LABELS)
    week = sum(1 for e in v["events"] if e["_time"] < now + timedelta(days=7))
    kinds = [labels[t] for t in types if t in labels]
    first = v["events"][0]["_time"] if v["events"] else None
    count = (f"{week} class{'es' if week != 1 else ''} this week" if week else f"Next class {first:%b} {first.day}" if first else "No classes listed right now")
    find = f'{v["name"]} {v["alias"]} {v["neighborhood"]} {v["address"]} {v["info"]["kind"]} {" ".join(kinds)}'
    meta = " · ".join(dict.fromkeys(x for x in (v["neighborhood"], v["address"].rsplit(",", 1)[0]) if x))
    pin = follow_pages.pin_text(v)
    return _studio_card(f'<a href="../venues/{v["slug"]}/">{escape(v["name"])}</a>', meta, [*kinds, count, v["price"] and f"Drop-in {v['price']}"], follow_pages.button("v", v["slug"], v["name"], pin), find,
                        [_key(t) for t in types if t in labels], v["city"], pin)


def _other_row(name, kind, address, city, url):
    link = url or "https://www.google.com/maps/search/?api=1&query=" + quote(f"{name}, {address}")
    types = [_key(t) for t in dict.fromkeys(studio_classes.class_type(part, default="") for part in re.split(r"[,&]| and ", kind)) if t]
    return _studio_card(f'<a href="{escape(link)}" target="_blank" rel="noopener">{escape(name)}</a>', address, [kind],
                        f'<a class="sc-go" href="{escape(link)}" target="_blank" rel="noopener">{"Website" if url else "Map"}</a>', f"{name} {address} {kind}", types, city)


DAYS_SHOWN = 7


def times(studios, dated, now=None):
    """{date: {"p": places, "r": classes}} for the next DAYS_SHOWN days, one file each under classes/. A place is [name, neighborhood, city, its page or "",
    where to book, one class's price or "", latitude, longitude (None when we have no pin)]; a class is [minutes after midnight, length, title, kind,
    place's number, who, link or "", and its own price if it has one], in start order. The studios' classes, and the dance and fitness classes that are on the calendar anyway."""
    from scrapers import EASTERN
    from venues_geo import resolve_event_geo

    today = (now or datetime.now(timezone.utc)).astimezone(EASTERN).date()
    days = {str(today + timedelta(days=i)): {"p": [], "r": []} for i in range(DAYS_SHOWN)}
    spots = {d: {} for d in days}
    known = {_key(t) for t, _label in TYPE_LABELS}

    def add(day, place, t, minutes, title, kind, who, link, price=""):
        out = days[day]
        n = spots[day].setdefault(place[:6], len(out["p"]))   # one place however its events' pins differ
        if n == len(out["p"]):
            out["p"].append(list(place))
        out["r"].append([t.hour * 60 + t.minute, minutes, title, kind, n, who, link] + ([price] if price else []))

    for slug, v in studios.items():
        place = (v["name"], v["neighborhood"], v["city"], f"../venues/{slug}/", v["info"]["website"], v["price"], v["lat"], v["lng"])
        for e in v["events"]:
            day, kind = str(e["_time"].date()), _key(e["category"])
            if day in days and kind in known:
                end = datetime.fromisoformat(e["end"]) if e["end"] else None
                add(day, place, e["_time"], int((end - e["_time"]).total_seconds() // 60) if end else 0, e["name"], kind, (e["_also"] or "").removeprefix("with "), "" if e["url"] == v["info"]["website"] else e["url"], e.get("price") or "")
    for _day, events in dated or ():
        for e in events:
            cat, t = (e.get("category") or "").lower(), e.get("_time")
            if cat not in ("dance class", "fitness") or not t or str(t.date()) not in days or e.get("all_day") or (t.hour, t.minute) == (0, 0):   # midnight: no time given
                continue
            kind = "dance" if cat == "dance class" else _key(studio_classes.class_type(e.get("name"), default=""))
            city, hood = event_place(e)
            if kind in known and city:
                name, geo = (e.get("venue") or "").split(" (")[0].strip(), resolve_event_geo(e) or {}
                pin = (round(float(geo["lat"]), 5), round(float(geo["lng"]), 5)) if geo.get("lat") and geo.get("lng") else (None, None)
                add(str(t.date()), (name, hood, city, "", "", "", *pin), t, 0, e.get("name") or "", kind, "", e.get("url") or "")
    for out in days.values():
        out["r"].sort(key=lambda r: (r[0], r[2], r[4]))
    return days


def render(studios, site_url=None, now=None, days=None):
    """/classes/ in the guides' layout: the class times by day, and every studio by city or borough with a follow button each, then the ones whose classes we can't list."""
    import comedy_hub
    import guide_hubs
    import seo
    import venue_pages as V

    now = now or datetime.now(timezone.utc)
    site_url = site_url or seo.get_site_url()
    total = len(studios) + len(studio_classes.DIRECTORY)   # what the page lists, so its description says the same
    meta = seo.build_seo_meta_tags(
        title=f"{PAGE['title']} · {seo.SITE_NAME}", path=f"{SLUG}/", site_url=site_url, description=PAGE["description"].format(n=total))
    shown = Counter(t for v in studios.values() for t in types_of([e["category"] for e in v["events"]]))

    def boxes(name, pairs):
        return "".join(f'<label class="ch-chk"><input type="checkbox" class="sc-{name}" value="{k}"><span>{escape(label)}</span> <span class="sc-n"></span></label>' for k, label in pairs)
    kinds = boxes("kind", [(_key(t), label) for t, label in TYPE_LABELS if shown[t]])
    towns = boxes("city", [(c, label) for c, label in CITIES if any(v["city"] == c for v in studios.values()) or any(d[3] == c for d in studio_classes.DIRECTORY)])
    day_chips = "".join(f'<button type="button" class="ch-qk" data-day="{d}" aria-pressed="{"true" if i == 0 else "false"}">{"Today" if i == 0 else "Tomorrow" if i == 1 else f"{x:%a}, {x:%b} {x.day}"}</button>'
                        for i, d in enumerate(days or ()) for x in (datetime.fromisoformat(d),))
    by_name = lambda v: re.sub(r"^\W*(?:the\s+)?", "", v["name"].lower())  # noqa: E731 - "[solidcore]" is under S
    sections, menu = [], []
    for c, label in CITIES:
        mine = sorted((v for v in studios.values() if v["city"] == c), key=by_name)
        others = sorted(d for d in studio_classes.DIRECTORY if d[3] == c)
        html = f'<div class="sc-grid">{"".join(_studio_row(v, now) for v in mine)}</div>' if mine else ""
        if others:
            html += f'<h3 class="ch-boro-hdr">Class times on their own sites</h3><div class="sc-grid">{"".join(_other_row(*d) for d in others)}</div>'
        if html:
            n = len(mine) + len(others)
            sections.append(f'<section class="sc-area"><h2 class="ch-day-hdr">{label} <small>{n} studio{"" if n == 1 else "s"}</small></h2>{html}</section>')
        timed = [v for v in mine if v["events"]]
        if timed:
            menu.append(f'<optgroup label="{label}">{"".join(f'<option value="{escape(v["name"])}">{escape(v["name"])}</option>' for v in timed)}</optgroup>')
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": PAGE["list"], "url": seo.page_url(f"{SLUG}/", site_url),
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": seo.page_url(f"venues/{v['slug']}/", site_url), "name": v["name"]}
                              for i, v in enumerate(sorted(studios.values(), key=lambda v: v["name"]))]}
    week = sum(len(d["r"]) for d in (days or {}).values())
    radii = "".join(f'<option value="{v}">{label}</option>' for v, label in comedy_hub.NEAR_RADII)
    main_html = f"""<section class="ch-hero"><div class="ch-hero-inner"><div class="ch-hero-top"><h1>Fitness &amp; Dance Classes</h1>
  <p class="ch-sub">{escape(PAGE["what"][0].upper() + PAGE["what"][1:])}, by day and time. Follow a studio and its classes show up in <a href="../feed/">My Feed</a>, not on the main calendar.</p>
  <div class="ch-stats">{f"<span><strong>{week:,}</strong> classes this week</span>" if week else ""}<span><strong>{total}</strong> studios</span></div>
  <div class="sc-tabs" role="group" aria-label="Show"><button type="button" data-show="times" aria-pressed="false">Class times</button><button type="button" data-show="studios" aria-pressed="true">Studios</button></div>
</div></div></section>
<div class="ch-page">
<div class="ch-bar" id="ch-bar"><div class="ch-bar-top"><div class="ch-views" role="group" aria-label="View"><button type="button" data-chview="list" aria-pressed="true">List</button><button type="button" data-chview="map" aria-pressed="false">Map</button></div></div>
  <div class="ch-bar-dates"><button type="button" class="ch-open-sheet" id="ch-open-sheet" aria-haspopup="dialog">Filters</button></div>
  <div class="ch-active" id="ch-active" role="group" aria-label="Filters in use" hidden></div></div>
<div class="ch-layout" id="ch-layout" data-view="list" data-mode="studios">
  <aside class="ch-sidebar" id="ch-sidebar" aria-label="Filter classes and studios">
    <div class="ch-fg ch-fg-search" id="ch-search-home"><p class="ch-fg-title">Search</p><input type="search" id="ch-search" class="ch-input" placeholder="Studio, area…" aria-label="Search classes and studios" autocomplete="off"></div>
    <div class="ch-fg" id="sc-when" hidden><p class="ch-fg-title">When</p><select id="ch-time" class="ch-select" aria-label="Start time"><option value="all">Any start time</option><option value="early">Before 10 AM</option><option value="mid">10 AM to 4 PM</option><option value="late">After 4 PM</option></select></div>
    <div class="ch-fg" id="ch-dist-home" hidden><p class="ch-fg-title">Distance</p></div>
    <div class="ch-fg" role="group" aria-label="Kind of class"><p class="ch-fg-title">Kind of class</p>{kinds}</div>
    <div class="ch-fg" role="group" aria-label="{PAGE["place"]}"><p class="ch-fg-title">{PAGE["place"]}</p>{towns}</div>
    <div class="ch-fg" id="sc-where" hidden><p class="ch-fg-title">Studio</p><select id="ch-venue" class="ch-select" aria-label="Studio"><option value="all">All studios</option>{"".join(menu)}</select></div>
    <button type="button" class="ch-reset" id="ch-reset">↺ Reset filters</button>
    <div class="ch-fg ch-fg-map" id="ch-map-home"><p class="ch-fg-title">Map</p><div class="ch-map-box" id="ch-map-box"><div class="ch-map-wrap"><div id="ch-map" aria-label="Map of studios"></div><div class="ch-spot" id="ch-spot" role="region" aria-label="At this spot" hidden></div></div><p class="ch-map-note" id="ch-map-note"></p></div></div>
  </aside>
  <div class="ch-feed-col">
    <div class="ch-quick" role="group" aria-label="Day" hidden>{day_chips}</div>
    <div class="ch-feed-head"><span class="ch-feed-count" id="ch-count" role="status">{total} studios</span><div class="ch-near-wrap" role="group" aria-label="Sort by"><button type="button" class="ch-near ch-by-time" id="ch-by-time" aria-pressed="true">A to Z</button><button type="button" class="ch-near" id="ch-near" aria-pressed="false">Near me</button><button type="button" class="ch-near" id="ch-drop" aria-pressed="false">Drop a pin</button><select id="ch-radius" class="ch-select ch-radius" aria-label="Distance" hidden>{radii}</select></div></div>
    <p class="ch-near-note" id="ch-near-note" role="status"></p>
    <div id="sc-times" hidden><div id="sc-classes"></div><div class="ch-more-wrap" hidden><button type="button" class="ch-more-btn" id="ch-more">Show more classes</button></div></div>
    <div id="sc-studios">{"<script>document.currentScript.parentNode.hidden=location.hash!=='#studios'</script>" if days else ""}<p class="sc-lead">Follow the studios you go to, one location at a time, and their classes show up in <a href="../feed/">My Feed</a>. They stay off the main calendar.</p>{"".join(sections)}</div>
  </div>
  <div class="ch-map-col" id="ch-map-col"></div>
</div>
<dialog class="ch-sheet" id="ch-sheet" aria-labelledby="ch-sheet-h"><div class="ch-sheet-in"><div class="ch-sheet-top"><h2 id="ch-sheet-h">Filters</h2><button type="button" class="ch-x" data-chshut aria-label="Close">✕</button></div>
  <div class="ch-sheet-body" id="ch-sheet-body"></div><div class="ch-sheet-foot"><button type="button" id="ch-clear">Clear</button><button type="button" class="ch-show" id="ch-show" data-chshut>Show</button></div></div></dialog>
</div>
{guide_hubs.related_html(SLUG)}
{JS}"""
    look = (_head(next(iter(days or ()), "")), comedy_hub.COMEDY_CSS + CSS + guide_look.css("classes"), "comedy-hub ch-fitness sc-page look")
    return V._shell(meta, [ld, V._crumbs(site_url, ("Classes", f"{SLUG}/"))], main_html, "", "../", nav=SLUG, look=look)


def write(base_dir, studios, site_url=None, dated=None):
    """/classes/, its class times by day, and each studio's page. Returns the sitemap rows. After write_venue_pages, which clears out old folders."""
    import venue_pages as V

    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    days = times(studios, dated)
    for old in os.listdir(root):   # last build's days
        if re.fullmatch(r"\d{4}-\d\d-\d\d\.json", old):
            os.remove(os.path.join(root, old))
    for day, data in days.items():
        with open(os.path.join(root, f"{day}.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(base_dir, SLUG, "index.html"), "w", encoding="utf-8") as f:
        f.write(render(studios, site_url, days=days))
    rows = [(f"{SLUG}/", "daily", "0.7")]
    for slug, v in studios.items():
        d = os.path.join(base_dir, "venues", slug)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(V.render_venue_page(v, studios, site_url))
        if not V.is_thin_venue(v):
            rows.append((f"venues/{slug}/", "daily", "0.5"))
    return rows
