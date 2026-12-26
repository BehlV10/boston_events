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


CSS = """
  .sc-top { padding:26px 0 4px; } .sc-top h1 { margin:0 0 8px; }
  .sc-top p { margin:0; color:var(--muted); max-width:62ch; line-height:1.55; } .sc-top p a { color:var(--accent); }
  .sc-find { width:min(440px,100%); min-height:44px; margin:18px 0 12px; font-size:16px; }
  .sc-row { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 8px; } .sc-row .chip { min-height:40px; }
  .sc-count { color:var(--muted); font-size:14px; margin:12px 0 0; }
  .sc-city h2 { font-size:20px; margin:28px 0 6px; } .sc-city h3 { font-size:15px; margin:20px 0 4px; color:var(--muted); font-weight:600; }
  .sc-list { list-style:none; margin:0; padding:0; }
  .sc-list li { display:flex; align-items:center; justify-content:space-between; gap:14px; padding:14px 0; border-top:1px solid var(--border); }
  .sc-list li:first-child { border-top:0; }
  .sc-list b { display:block; font-size:16px; line-height:1.3; } .sc-list b a { color:var(--fg); text-decoration:none; } .sc-list b a:hover { text-decoration:underline; }
  .sc-list small { display:block; color:var(--muted); font-size:14px; line-height:1.45; margin-top:2px; }
  .sc-list .fol, .sc-go { flex:none; }
  .sc-go { color:var(--accent); font-size:14px; font-weight:600; text-decoration:none; padding:10px 0; } .sc-go:hover { text-decoration:underline; }
  .sc-views { display:flex; gap:8px; margin:18px 0 0; } .sc-views .chip { min-height:44px; font-weight:600; }
  .sc-classes li { justify-content:flex-start; align-items:flex-start; } .sc-classes time { flex:none; width:76px; font-weight:600; font-size:15px; line-height:1.4; }
  .sc-classes small a { color:inherit; } #sc-more { min-height:44px; margin:14px 0; }
  @media (max-width:520px) { .sc-row { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; margin-right:-16px; padding-right:16px; } .sc-row .chip { flex:none; } }
"""

JS = r"""<script>
(function(){
var $=function(i){return document.getElementById(i);}, q=$('sc-find'), items=[].slice.call(document.querySelectorAll('#sc-studios li')), type='', city='', part='', view='studios', limit=60;
var first=document.querySelector('[data-day]'), day=first?first.getAttribute('data-day'):'', days={}, NAMES={cycling:'Cycling',pilates:'Pilates, barre & sculpt',yoga:'Yoga',strength:'Strength & HIIT',boxing:'Boxing',dance:'Dance'};
function plain(s){return s.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f'\u2019]/g,'').replace(/[^a-z0-9]+/g,' ').trim();}
function both(s){var t=plain(s); return t+' '+t.replace(/ /g,'');}   // "handlebar" finds "Handle Bar"
items.forEach(function(li){li._t=both(li.getAttribute('data-find'));});
function has(t,words){return words.every(function(w){return t.indexOf(w)>=0;});}
function el(tag,text,cls){var e=document.createElement(tag); if(text) e.textContent=text; if(cls) e.className=cls; return e;}
function link(text,href,out){if(!/^(https?:|\.\.\/)/.test(href||'')) return document.createTextNode(text); var a=el('a',text); a.href=href; if(out){a.target='_blank'; a.rel='noopener';} return a;}
function clock(m){var h=Math.floor(m/60), n=m%60; return (h%12||12)+(n?':'+(n<10?'0':'')+n:'')+(h<12?' AM':' PM');}
function here(){var s=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date()), o={}; s.forEach(function(p){o[p.type]=p.value;}); return [o.year+'-'+o.month+'-'+o.day,o.hour*60+ +o.minute];}
function studios(words){
  var n=0;
  items.forEach(function(li){
    var ok=(!type||(' '+li.getAttribute('data-types')+' ').indexOf(' '+type+' ')>=0)&&(!city||li.getAttribute('data-city')===city)&&has(li._t,words);
    li.hidden=!ok; if(ok) n++;
  });
  document.querySelectorAll('#sc-studios .sc-list').forEach(function(u){var any=!!u.querySelector('li:not([hidden])'); u.hidden=!any; if(u.previousElementSibling.tagName==='H3') u.previousElementSibling.hidden=!any;});
  document.querySelectorAll('.sc-city').forEach(function(s){s.hidden=!s.querySelector('li:not([hidden])');});
  $('sc-count').textContent=n?n+' studio'+(n===1?'':'s'):'No studio matches that.';
}
function classes(words){
  var d=days[day], ul=$('sc-classes'), now=here();
  if(!d){
    $('sc-count').textContent='Loading\u2026'; ul.textContent=''; $('sc-more').hidden=true;
    var want=day;
    fetch(day+'.json').then(function(r){if(!r.ok) throw 0; return r.json();}).then(function(j){j.p.forEach(function(p){p._t=p[0]+' '+p[1];}); j.r.forEach(function(r){r._t=both(r[2]+' '+j.p[r[4]]._t+' '+NAMES[r[3]]+' '+r[5]);}); days[want]=j; draw();})
      .catch(function(){if(want===day&&view==='times') $('sc-count').textContent='The class times couldn\u2019t load. Try again in a moment.';});
    return;
  }
  var rows=d.r.filter(function(r){var p=d.p[r[4]]; return (day!==now[0]||r[0]>=now[1])&&(!type||r[3]===type)&&(!city||p[2]===city)&&(!part||(part==='early'?r[0]<600:part==='mid'?r[0]>=600&&r[0]<960:r[0]>=960))&&has(r._t,words);});
  ul.textContent='';
  rows.slice(0,limit).forEach(function(r){
    var p=d.p[r[4]], li=el('li'), t=el('time',clock(r[0])), box=el('div'), b=el('b'), s=el('small'); li.appendChild(t);
    b.appendChild(link(r[2],r[6]||p[4],true)); box.appendChild(b);
    s.appendChild(link(p[0],p[3])); if(p[1]) s.appendChild(document.createTextNode(' \u00b7 '+p[1])); box.appendChild(s);
    box.appendChild(el('small',[NAMES[r[3]],r[1]?r[1]+' min':'',r[5]?'with '+r[5]:'',r[7]||p[5]].filter(Boolean).join(' \u00b7 '))); li.appendChild(box); ul.appendChild(li);
  });
  $('sc-more').hidden=rows.length<=limit;
  $('sc-count').textContent=rows.length?rows.length.toLocaleString()+' class'+(rows.length===1?'':'es'):'No classes match that.';
}
function draw(){var words=plain(q.value).split(' ').filter(Boolean); if(view==='times') classes(words); else studios(words);}
function press(name,v){document.querySelectorAll('.chip[data-'+name+']').forEach(function(c){c.setAttribute('aria-pressed',c.getAttribute('data-'+name)===v);});}
function show(v){view=first?v:'studios'; press('view',view); var t=view==='times'; $('sc-when').hidden=$('sc-times').hidden=!t; $('sc-studios').hidden=t; q.placeholder=t?'Class, studio or neighborhood':'Studio, neighborhood or kind of class'; draw();}
document.addEventListener('click',function(ev){
  var b=ev.target.closest&&ev.target.closest('main .chip'); if(!b) return;
  if(b.id==='sc-more'){limit+=60; draw(); return;}
  limit=60;
  if(b.hasAttribute('data-view')){var v=b.getAttribute('data-view'); history.replaceState(null,'',v==='studios'?'#studios':location.pathname); show(v); return;}
  if(b.hasAttribute('data-type')){v=b.getAttribute('data-type'); type=type===v?'':v; press('type',type);}
  else if(b.hasAttribute('data-city')){v=b.getAttribute('data-city'); city=city===v?'':v; press('city',city);}
  else if(b.hasAttribute('data-part')){v=b.getAttribute('data-part'); part=part===v?'':v; press('part',part);}
  else if(b.hasAttribute('data-day')){day=b.getAttribute('data-day'); press('day',day);}
  else return;
  draw();
});
q.addEventListener('input',function(){limit=60; draw();});
window.addEventListener('hashchange',function(){show(location.hash==='#studios'?'studios':'times');});
show(location.hash==='#studios'?'studios':'times');
})();
</script>"""


def _key(t):
    return t.split(" ")[0]


def _studio_row(v, now):
    import follow_pages
    types = types_of([e["category"] for e in v["events"]])
    labels = dict(TYPE_LABELS)
    week = sum(1 for e in v["events"] if e["_time"] < now + timedelta(days=7))
    line = " · ".join(dict.fromkeys(x for x in (v["neighborhood"], v["address"].rsplit(",", 1)[0]) if x))
    what = ", ".join(labels[t] for t in types if t in labels)
    first = v["events"][0]["_time"] if v["events"] else None
    count = (f"{week} class{'es' if week != 1 else ''} in the next 7 days" if week else f"next class {first:%b} {first.day}" if first else "no classes listed right now")
    find = f'{v["name"]} {v["alias"]} {v["neighborhood"]} {v["address"]} {v["info"]["kind"]} {what}'
    return (f'<li data-find="{escape(find)}" data-types="{" ".join(_key(t) for t in types)}" data-city="{v["city"]}"><div><b><a href="../venues/{v["slug"]}/">{escape(v["name"])}</a></b>'
            f'<small>{escape(line)}</small><small>{escape(" · ".join(x for x in (what, count, v["price"] and f"drop-in {v['price']}") if x))}</small></div>'
            f'{follow_pages.button("v", v["slug"], v["name"], follow_pages.pin_text(v))}</li>')


def _other_row(name, kind, address, city, url):
    link = url or "https://www.google.com/maps/search/?api=1&query=" + quote(f"{name}, {address}")
    types = [_key(t) for t in dict.fromkeys(studio_classes.class_type(part, default="") for part in re.split(r"[,&]| and ", kind)) if t]
    return (f'<li data-find="{escape(f"{name} {address} {kind}")}" data-types="{" ".join(types)}" data-city="{city}"><div><b>{escape(name)}</b><small>{escape(f"{kind} · {address}")}</small></div>'
            f'<a class="sc-go" href="{escape(link)}" target="_blank" rel="noopener">{"Website" if url else "Map"}</a></li>')


DAYS_SHOWN = 7


def times(studios, dated, now=None):
    """{date: {"p": places, "r": classes}} for the next DAYS_SHOWN days, one file each under classes/. A place is [name, neighborhood, city, its page or "",
    where to book, one class's price or ""]; a class is [minutes after midnight, length, title, kind, place's number, who, link or "", and its own price if it
    has one], in start order.
    The studios' classes, and the dance and fitness classes that are on the calendar anyway."""
    from scrapers import EASTERN

    today = (now or datetime.now(timezone.utc)).astimezone(EASTERN).date()
    days = {str(today + timedelta(days=i)): {"p": [], "r": []} for i in range(DAYS_SHOWN)}
    spots = {d: {} for d in days}
    known = {_key(t) for t, _label in TYPE_LABELS}

    def add(day, place, t, minutes, title, kind, who, link, price=""):
        out = days[day]
        n = spots[day].setdefault(place, len(out["p"]))
        if n == len(out["p"]):
            out["p"].append(list(place))
        out["r"].append([t.hour * 60 + t.minute, minutes, title, kind, n, who, link] + ([price] if price else []))

    for slug, v in studios.items():
        place = (v["name"], v["neighborhood"], v["city"], f"../venues/{slug}/", v["info"]["website"], v["price"])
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
                name = (e.get("venue") or "").split(" (")[0].strip()
                add(str(t.date()), (name, hood, city, "", "", ""), t, 0, e.get("name") or "", kind, "", e.get("url") or "")
    for out in days.values():
        out["r"].sort(key=lambda r: (r[0], r[2], r[4]))
    return days


def render(studios, site_url=None, now=None, days=None):
    """/classes/: every studio by city or borough, with a follow button each, then the ones whose classes we can't list."""
    import seo
    import venue_pages as V

    now = now or datetime.now(timezone.utc)
    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"{PAGE['title']} · {seo.SITE_NAME}", path=f"{SLUG}/", site_url=site_url, description=PAGE["description"].format(n=len(studios)))
    shown = Counter(t for v in studios.values() for t in types_of([e["category"] for e in v["events"]]))
    types = "".join(f'<button type="button" class="chip" data-type="{_key(t)}" aria-pressed="false">{escape(label)}</button>' for t, label in TYPE_LABELS if shown[t])
    towns = "".join(f'<button type="button" class="chip" data-city="{c}" aria-pressed="false">{label}</button>' for c, label in CITIES if any(v["city"] == c for v in studios.values()) or any(d[3] == c for d in studio_classes.DIRECTORY))
    day_chips = "".join(f'<button type="button" class="chip" data-day="{d}" aria-pressed="{"true" if i == 0 else "false"}">{"Today" if i == 0 else "Tomorrow" if i == 1 else f"{x:%a}, {x:%b} {x.day}"}</button>'
                        for i, d in enumerate(days or ()) for x in (datetime.fromisoformat(d),))
    sections = []
    for c, label in CITIES:
        mine = sorted((v for v in studios.values() if v["city"] == c), key=lambda v: re.sub(r"^the\s+", "", v["name"].lower()))
        others = sorted(d for d in studio_classes.DIRECTORY if d[3] == c)
        html = f'<ul class="sc-list">{"".join(_studio_row(v, now) for v in mine)}</ul>' if mine else ""
        if others:
            html += f'<h3>Class times on their own sites</h3><ul class="sc-list">{"".join(_other_row(*d) for d in others)}</ul>'
        if html:
            sections.append(f'<section class="sc-city"><h2>{label}</h2>{html}</section>')
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": PAGE["list"], "url": seo.page_url(f"{SLUG}/", site_url),
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": seo.page_url(f"venues/{v['slug']}/", site_url), "name": v["name"]}
                              for i, v in enumerate(sorted(studios.values(), key=lambda v: v["name"]))]}
    main_html = f"""  <style>{CSS}</style>
  <div class="sc-top"><h1>Classes</h1>
    <p>Browse {PAGE["what"]} by day, or follow the studios you go to, one location at a time, and their classes show up in <a href="../feed/">My Feed</a>.
    They stay off the main calendar.</p></div>
  <div class="sc-views" role="group" aria-label="Show"><button type="button" class="chip" data-view="times" aria-pressed="false">Class times</button><button type="button" class="chip" data-view="studios" aria-pressed="true">Studios</button></div>
  <input type="search" class="v-find sc-find" id="sc-find" placeholder="Studio, neighborhood or kind of class" aria-label="Find a studio" autocomplete="off">
  <div class="sc-row" role="group" aria-label="Kind of class">{types}</div>
  <div class="sc-row" role="group" aria-label="{PAGE["place"]}">{towns}</div>
  <div id="sc-when" hidden><div class="sc-row" role="group" aria-label="Day">{day_chips}</div>
  <div class="sc-row" role="group" aria-label="Time of day"><button type="button" class="chip" data-part="early" aria-pressed="false">Before 10 AM</button><button type="button" class="chip" data-part="mid" aria-pressed="false">10 AM to 4 PM</button><button type="button" class="chip" data-part="late" aria-pressed="false">After 4 PM</button></div></div>
  <p class="sc-count" id="sc-count" role="status">{len(studios) + len(studio_classes.DIRECTORY)} studios</p>
  <div id="sc-times" hidden><ul class="sc-list sc-classes" id="sc-classes"></ul><button type="button" class="chip" id="sc-more" hidden>Show more</button></div>
  <div id="sc-studios">{"".join(sections)}</div>
  {JS}"""
    return V._shell(meta, [ld, V._crumbs(site_url, ("Classes", f"{SLUG}/"))], main_html, "", "../", nav=SLUG)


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
