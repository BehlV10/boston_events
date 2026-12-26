"""The pages of the workout studios in studio_classes.json: one each under /venues/, and /classes/, the list of them all.

Nothing here touches the events. index() turns a saved studio into the same kind of record venue_pages.py and follow_pages.py use for a
venue ("studio": True), so a studio's page, its follow button and its events file for My Feed are theirs. They leave studios out of the
venue list, of other venues' "nearby", and of My Feed's suggestions unless the visitor asked for that kind of class or follows one already.
"""
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote

import studio_classes

SLUG = "classes"
CITIES = (("boston", "Boston"), ("cambridge", "Cambridge"), ("somerville", "Somerville"), ("other", "Nearby towns"))
TYPE_LABELS = (("cycling class", "Cycling"), ("pilates class", "Pilates, barre & sculpt"), ("yoga class", "Yoga"), ("strength class", "Strength & HIIT"),
               ("boxing class", "Boxing"), ("dance class", "Dance"))
# How people type a brand when it isn't how the studio writes it
ALIASES = {"The Handle Bar": "handlebar hb", "CycleBar": "cycle bar", "B/SPOKE Studios": "bspoke", "btone FITNESS": "b tone", "EverybodyFights": "everybody fights ebf",
           "BREATHE Cambridge": "harvard square", "FitLAB Pilates": "fit lab inman square", "CorePower Yoga": "core power cpy",
           "[solidcore]": "solid core", "SoulCycle": "soul cycle", "YogaSix": "yoga six y6", "Barre & Soul": "barre and soul",
           "JETSET Pilates": "jet set", "BODYROK – South End": "body rok bodyrock", "Boston Yoga Union": "byu", "JP Centre Yoga": "jp center jamaica plain"}


def _where(s):
    """(neighborhood or town, town) of a studio."""
    import neighborhood_pages as NP
    town = s["address"].rsplit(",", 1)[-1].strip()
    hood = next((NP.area_info(a)["name"] for a in NP.areas_at(s["lat"], s["lng"]) if NP.area_info(a)), "")
    return hood or town, town


def index(studios, now=None):
    """{slug: venue record} with the classes that haven't ended, in start order. A studio with none left keeps its page."""
    from scrapers import EASTERN
    now = now or datetime.now(timezone.utc)
    out = {}
    for slug, s in studios.items():
        hood, town = _where(s)
        events = []
        for start, minutes, title, kind, who, link in s["classes"]:
            t = datetime.fromisoformat(start.replace("Z", "+00:00"))
            end = t + timedelta(minutes=minutes or 60)
            if end <= now:
                continue
            events.append({"name": title, "date": t.isoformat(), "end": end.isoformat() if minutes else None, "_time": t.astimezone(EASTERN), "url": link or s["url"],
                           "venue": s["name"], "address": s["address"], "lat": s["lat"], "lng": s["lng"], "category": kind, "_venue_slug": slug,
                           "_also": f"with {who}" if who else None})
        events.sort(key=lambda e: e["_time"])
        out[slug] = {"slug": slug, "name": s["name"], "address": s["address"], "neighborhood": hood, "town": town, "city": s["city"], "lat": s["lat"], "lng": s["lng"],
                     "events": events, "auto": True, "studio": True, "brand": s["brand"], "alias": ALIASES.get(s["brand"], "") + f" {town.lower()}",
                     "info": {"kind": s["kind"], "website": s["url"], "about": _about(s, hood, town)}}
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
  @media (max-width:520px) { .sc-row { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; margin-right:-16px; padding-right:16px; } .sc-row .chip { flex:none; } }
"""

JS = r"""<script>
(function(){
var q=document.getElementById('sc-find'), items=[].slice.call(document.querySelectorAll('.sc-list li')), type='', city='';
function plain(s){return s.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f'\u2019]/g,'').replace(/[^a-z0-9]+/g,' ').trim();}
items.forEach(function(li){var t=plain(li.getAttribute('data-find')); li._t=t+' '+t.replace(/ /g,'');});   // "handlebar" finds "Handle Bar"
function draw(){
  var words=plain(q.value).split(' ').filter(Boolean), n=0;
  items.forEach(function(li){
    var ok=(!type||(' '+li.getAttribute('data-types')+' ').indexOf(' '+type+' ')>=0)&&(!city||li.getAttribute('data-city')===city)&&words.every(function(w){return li._t.indexOf(w)>=0;});
    li.hidden=!ok; if(ok) n++;
  });
  document.querySelectorAll('.sc-list').forEach(function(u){var any=!!u.querySelector('li:not([hidden])'); u.hidden=!any; if(u.previousElementSibling.tagName==='H3') u.previousElementSibling.hidden=!any;});
  document.querySelectorAll('.sc-city').forEach(function(s){s.hidden=!s.querySelector('li:not([hidden])');});
  document.getElementById('sc-count').textContent=n?n+' studio'+(n===1?'':'s'):'No studio matches that.';
}
document.addEventListener('click',function(ev){
  var b=ev.target.closest&&ev.target.closest('.sc-row .chip'); if(!b) return;
  var isType=b.hasAttribute('data-type'), v=b.getAttribute(isType?'data-type':'data-city');
  if(isType) type=type===v?'':v; else city=city===v?'':v;
  document.querySelectorAll('.sc-row .chip').forEach(function(c){c.setAttribute('aria-pressed',c.hasAttribute('data-type')?c.getAttribute('data-type')===type:c.getAttribute('data-city')===city);});
  draw();
});
q.addEventListener('input',draw); draw();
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
            f'<small>{escape(line)}</small><small>{escape(" · ".join(x for x in (what, count) if x))}</small></div>'
            f'{follow_pages.button("v", v["slug"], v["name"], follow_pages.pin_text(v))}</li>')


def _other_row(name, kind, address, city, url):
    link = url or "https://www.google.com/maps/search/?api=1&query=" + quote(f"{name}, {address}")
    types = [_key(t) for t in dict.fromkeys(studio_classes.class_type(part, default="") for part in re.split(r"[,&]| and ", kind)) if t]
    return (f'<li data-find="{escape(f"{name} {address} {kind}")}" data-types="{" ".join(types)}" data-city="{city}"><div><b>{escape(name)}</b><small>{escape(f"{kind} · {address}")}</small></div>'
            f'<a class="sc-go" href="{escape(link)}" target="_blank" rel="noopener">{"Website" if url else "Map"}</a></li>')


def render(studios, site_url=None, now=None):
    """/classes/: every studio by city, with a follow button each, then the ones whose classes we can't list."""
    import seo
    import venue_pages as V

    now = now or datetime.now(timezone.utc)
    site_url = site_url or seo.get_site_url()
    meta = seo.build_seo_meta_tags(
        title=f"Boston Workout Classes: Cycling, Pilates, Yoga & Strength Studios · {seo.SITE_NAME}", path=f"{SLUG}/", site_url=site_url,
        description=f"Class schedules for {len(studios)} workout studios in Boston, Cambridge and Somerville, including Handle Bar, Barry's, CycleBar and btone. "
                    "Follow the locations you go to and their classes show up in your feed.")
    shown = Counter(t for v in studios.values() for t in types_of([e["category"] for e in v["events"]]))
    types = "".join(f'<button type="button" class="chip" data-type="{_key(t)}" aria-pressed="false">{escape(label)}</button>' for t, label in TYPE_LABELS if shown[t])
    towns = "".join(f'<button type="button" class="chip" data-city="{c}" aria-pressed="false">{label}</button>' for c, label in CITIES)
    sections = []
    for c, label in CITIES:
        mine = sorted((v for v in studios.values() if v["city"] == c), key=lambda v: re.sub(r"^the\s+", "", v["name"].lower()))
        others = sorted(d for d in studio_classes.DIRECTORY if d[3] == c)
        html = f'<ul class="sc-list">{"".join(_studio_row(v, now) for v in mine)}</ul>' if mine else ""
        if others:
            html += f'<h3>Class times on their own sites</h3><ul class="sc-list">{"".join(_other_row(*d) for d in others)}</ul>'
        if html:
            sections.append(f'<section class="sc-city"><h2>{label}</h2>{html}</section>')
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "Boston workout studios", "url": seo.page_url(f"{SLUG}/", site_url),
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": seo.page_url(f"venues/{v['slug']}/", site_url), "name": v["name"]}
                              for i, v in enumerate(sorted(studios.values(), key=lambda v: v["name"]))]}
    main_html = f"""  <style>{CSS}</style>
  <div class="sc-top"><h1>Workout classes</h1>
    <p>Classes stay off the calendar unless you want them. Follow the studios you go to, one location at a time, and their classes show up in <a href="../feed/">My Feed</a>.
    To see only some of a studio's classes, pick it in My Feed and choose the kinds you want.</p></div>
  <input type="search" class="v-find sc-find" id="sc-find" placeholder="Studio, neighborhood or kind of class" aria-label="Find a studio" autocomplete="off">
  <div class="sc-row" role="group" aria-label="Kind of class">{types}</div>
  <div class="sc-row" role="group" aria-label="City">{towns}</div>
  <p class="sc-count" id="sc-count" role="status">{len(studios) + len(studio_classes.DIRECTORY)} studios</p>
  {"".join(sections)}
  {JS}"""
    return V._shell(meta, [ld, V._crumbs(site_url, ("Workout classes", f"{SLUG}/"))], main_html, "", "../", nav=SLUG)


def write(base_dir, studios, site_url=None):
    """/classes/ and each studio's page. Returns the sitemap rows. After write_venue_pages, which clears out old folders."""
    import venue_pages as V

    os.makedirs(os.path.join(base_dir, SLUG), exist_ok=True)
    with open(os.path.join(base_dir, SLUG, "index.html"), "w", encoding="utf-8") as f:
        f.write(render(studios, site_url))
    rows = [(f"{SLUG}/", "daily", "0.7")]
    for slug, v in studios.items():
        d = os.path.join(base_dir, "venues", slug)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(V.render_venue_page(v, studios, site_url))
        if not V.is_thin_venue(v):
            rows.append((f"venues/{slug}/", "daily", "0.5"))
    return rows
