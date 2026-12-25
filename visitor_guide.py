"""The visitor's guide on /things-to-do/: ready-made days out, walking routes, a photo grid and map of the sights, neighborhoods,
museums, shows, cheap tickets, food, getting around, seasons, day trips and questions.

The words are in visitor_guide_data.py, and the walks in visitor_guide_walks.py (routes: visitor_guide_walks.json). This module draws them and mixes in what the site knows today:
- tonight's and the weekend's picks (picks.py), and what's on this evening near the end of each day out,
- how many events each neighborhood has this week, and its next few (neighborhood_pages.neighborhood_index),
- how many shows each museum has on view (exhibitions.py) and when it's next free (free_museum_days.py).
Any of those can be missing: live_data() gives an empty entry, and the page is the plain guide without it.

Photos are Wikimedia Commons files under free licences (visitor_guide_photos.json), credited at the end of the page.
Card pictures use the featured cards' markup, so carousel_images.localize makes small copies on this site; the hero
picture is loaded from Commons.

Without script everything is on the page. With it: one day out at a time, the filters and map, and My plan (hearts,
kept in this browser; #plan=mfa,bpl in the address is a plan someone shared).
"""
import json
import math
import os
from datetime import datetime, timedelta
from html import escape

import line_icons
from visitor_guide_data import (AIRPORTS, DEALS_MUSEUMS, DEALS_SHOWS, FAQ, FOOD, FOOD_TIPS, HOODS, LAST_REVIEWED, MUSEUMS,
                                PLACES, PLANS, SEASONS, SHOWS, TAGS, TRANSIT, TRANSIT_TIPS, TRIPS)
from visitor_guide_walks import WALKS

PHOTOS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visitor_guide_photos.json")
ROUTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visitor_guide_walks.json")
HERO = "hero"
NEARBY_MILES = 0.8        # this evening's events near the last stop of a day out
WALK_MAX_MIN = 25         # a longer leg says to take the T

SECTIONS = (("this-week", "On now"), ("first-visit", "Plan a day"), ("walks", "Walks"), ("sights", "Sights & map"), ("neighborhoods", "Neighborhoods"),
            ("museums", "Museums"), ("shows", "Shows & sports"), ("deals", "Save money"), ("food", "Food"), ("getting-around", "Getting around"),
            ("seasons", "Seasons"), ("day-trips", "Day trips"), ("tips", "Questions"))


def load_photos(path=PHOTOS_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)["photos"]
    except (OSError, ValueError, KeyError):
        return {}


PHOTOS = load_photos()


def load_routes(path=ROUTES_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


ROUTES = load_routes()


# ---------- what's on, from the rest of the site ----------

def live_data(dated=None, hoods=None, now=None):
    """{"now", "tonight", "weekend", "near", "hoods", "on_view", "free"}, each filled on its own."""
    import picks
    from scrapers import EASTERN

    now = now or datetime.now(EASTERN)
    live = {"now": now, "tonight": [], "weekend": [], "near": {}, "hoods": {}, "on_view": {}, "free": {}}

    def step(name, fn):
        try:
            live[name] = fn()
        except Exception as e:  # noqa: BLE001 - one missing block must not cost the page
            print(f"Warning: visitor's guide without {name}: {e}")

    if dated:
        step("tonight", lambda: picks.tonight(dated, now))
        step("weekend", lambda: picks.weekend(dated, now, limit=8))
        step("near", lambda: _near_plans(dated, now))
    if hoods:
        step("hoods", lambda: _hood_weeks(hoods, now))
    step("on_view", lambda: _on_view(now.date()))
    step("free", lambda: _next_free(now))
    return live


def _near_plans(dated, now):
    """{plan id: this evening's best two events within NEARBY_MILES of its last stop}."""
    import event_pages
    import picks

    pool = picks.tonight_events(dated, now)
    pinned = [(e, pin) for e in pool for pin in [event_pages._pin(e)] if pin]
    out = {}
    for plan in PLANS:
        end = PLACES[plan["stops"][-1][1]][1:3]
        free_only = plan["id"] == "free"
        near = [e for e, pin in pinned if event_pages._miles(end, pin) <= NEARBY_MILES
                and (not free_only or picks._price(e) == "Free")]
        out[plan["id"]] = picks.choose(near, 2, max_per_category=1, min_rank=0)
    return out


def _hood_weeks(hoods, now):
    """{hood title: (events this week, the next three)}; an event on two of its pages counts once."""
    import neighborhood_pages
    import picks

    out = {}
    for title, _photo, _line, slugs, *_rest in HOODS:
        events = list({id(e): e for s in slugs if s in hoods for e in hoods[s]["events"]}.values())
        if events:
            soon = [e for e in events if e["_time"].date() < now.date() + timedelta(days=7)]   # so "Tue" is this Tuesday
            out[title] = (neighborhood_pages.event_count({"events": events}), picks.choose(soon, 3, max_per_category=1, min_rank=0))
    return out


def _on_view(today):
    import exhibitions

    out = {}
    for s in exhibitions.collect(exhibitions.load_snapshot(), exhibitions.load_venues(), today):
        if exhibitions.status(s, today)[0] != "soon":
            out[s["venue"]] = out.get(s["venue"], 0) + 1
    return out


def _over(e, now):
    """True for an entry whose hours today ("4–5:30 PM") have passed."""
    import free_museum_days as fmd

    end = (e["time"] or "").split("–")
    return e["date"] == now.date() and len(end) == 2 and fmd._start_minutes(end[1].strip()) <= now.hour * 60 + now.minute


def _next_free(now, days=14):
    """{museum: its next free or pay-what-you-wish entry in the next two weeks}; one for everyone beats one for residents."""
    import free_museum_days as fmd

    data, today = fmd.load(), now.date()
    out = {}
    for e in fmd.occurrences(data, today, today + timedelta(days=days)):
        if _over(e, now):
            continue
        old = out.get(e["museum"])
        if not old or ("everyone" in e["who"] and "everyone" not in old["who"]):
            out[e["museum"]] = e
    return out


# ---------- pieces ----------

def _a(name, url, cls=""):
    c = f' class="{cls}"' if cls else ""
    if not url:
        return f"<span{c}>{escape(name)}</span>" if cls else escape(name)
    ext = "" if url.startswith(("..", "#")) else ' target="_blank" rel="noopener"'
    return f'<a{c} href="{escape(url)}"{ext}>{escape(name)}</a>'


def _pic(key, alt="", icon="pin"):
    """A card's picture: the div and img are written the way carousel_images looks for them."""
    p = PHOTOS.get(key)
    return _pic_src(p["src"] if p else "", alt, icon)


def _pic_src(src, alt="", icon="pin"):
    if not src or not src.startswith("http"):
        return f'<div class="ch-feat-media" aria-hidden="true">{line_icons.tag(icon)}</div>'
    return (f'<div class="ch-feat-media"><img src="{escape(src)}" alt="{escape(alt)}" loading="lazy" decoding="async" '
            f'onerror="this.remove()">{line_icons.tag(icon)}</div>')


def _table(table, cls=""):
    heads, rows = table
    th = "".join(f'<th scope="col">{escape(h)}</th>' for h in heads)
    # Cells are written in visitor_guide_data.py (trusted), so they may carry a link.
    trs = "".join("<tr>" + "".join(f'<td data-h="{escape(h)}">{c}</td>' for h, c in zip(heads, row)) + "</tr>" for row in rows)
    return f'<table class="vg-table {cls}"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>'


def _tips(tips):
    return '<ul class="vg-tips">' + "".join(f"<li>{escape(t)}</li>" for t in tips) + "</ul>"


def _section(sid, title, intro, body):
    lead = f'<p class="vg-intro">{intro}</p>' if intro else ""
    return f'<section class="vg-section" id="{sid}"><h2>{escape(title)}</h2>{lead}{body}</section>'


def toc_html():
    lis = "".join(f'<li><a href="#{i}">{escape(t)}</a></li>' for i, t in SECTIONS)
    return f'<nav class="vg-toc" aria-label="In this guide"><ol>{lis}</ol></nav>'


def _event_link(e, prefix="../"):
    import picks

    href, external = picks._href(e, prefix)
    return escape(href), ' target="_blank" rel="noopener"' if external else ""


def _event_line(e, with_day=False):
    """A one-line event inside another card."""
    import picks
    from venue_pages import display_venue

    href, ext = _event_link(e)
    venue = display_venue(e.get("venue") or e.get("_source_venue") or "")
    return (f'<li data-epoch="{int(e["_time"].timestamp())}"><a href="{href}"{ext}><b>{escape(picks._when(e, with_day))}</b> '
            f'{escape(e["name"].strip())}</a><span>{escape(venue)}</span></li>')


# ---------- sections ----------

def hero_html(live):
    p = PHOTOS.get(HERO)
    img = ""
    if p:
        big = p["src"].replace("/500px-", "/1920px-")
        mid = p["src"].replace("/500px-", "/1280px-")
        img = (f'<img src="{escape(mid)}" srcset="{escape(mid)} 1280w, {escape(big)} 1920w" sizes="100vw" fetchpriority="high" '
               'alt="The Boston skyline across the Charles River" onerror="this.remove()">')
    return f"""<div class="vg-hero">{img}<div class="vg-hero-in">
  <h1>Things to Do</h1>
  <p>Boston, Cambridge and Somerville for visitors: days out you can follow, the sights on one map, and what's on while you're here.</p>
  <p class="vg-hero-go"><a class="vg-btn" href="#first-visit">Plan a day</a><a class="vg-btn vg-btn-2" href="#this-week">See what's on tonight</a></p>
</div></div>"""


_ICONS = {"music": "music", "stage": "ticket", "arts": "palette", "games": "dice", "outdoors": "tree", "food": "glass", "markets": "bag", "kids": "balloon"}


def event_kind(e):
    import guide_hubs

    return guide_hubs._kind_of(e)


def _event_cards(events, with_day):
    import picks
    from venue_pages import display_venue

    out = []
    for e in events:
        href, ext = _event_link(e)
        bits = [b for b in (display_venue(e.get("venue") or e.get("_source_venue") or ""), picks._price(e)) if b]
        out.append(f'<li data-epoch="{int(e["_time"].timestamp())}"><a class="vg-ev" href="{href}"{ext}>'
                   f'{_pic_src(e.get("image") or "", "", _ICONS.get(event_kind(e), "ticket"))}<span class="vg-ev-in"><span class="vg-when">{escape(picks._when(e, with_day))}</span>'
                   f'<strong>{escape(e["name"].strip())}</strong><span class="vg-line">{escape(" · ".join(bits))}</span></span></a></li>')
    return "".join(out)


def this_week_html(live):
    links = (("../today/", "Everything today"), ("../this-weekend/", "This weekend"), ("../free/", "Free events"),
             ("../highlights/", "Highlights"), ("../theater/", "Theater"), ("../", "Full calendar"))
    rows = ""
    for events, title, day in ((live["tonight"], "Tonight", False), (live["weekend"], "This weekend", True)):
        if events:
            rows += (f'<div class="vg-evs"><h3>{title}</h3><ul class="vg-row" tabindex="0" aria-label="{title}">{_event_cards(events, day)}</ul></div>')
    more = '<p class="vg-chips">' + "".join(f'<a class="vg-chip" href="{u}">{escape(t)}</a>' for u, t in links) + "</p>"
    return _section("this-week", "This week's events", "A few picks from the calendar, which is updated every day.", rows + more)


def _leg(a, b):
    """The line between two stops: minutes on foot, or T directions."""
    import event_pages

    mins = event_pages._walk_min(event_pages._miles(a[1:3], b[1:3]))
    if mins <= WALK_MAX_MIN:
        return f'<span class="vg-leg">About {max(5, round(mins / 5) * 5)} min on foot</span>'
    url = (f"https://www.google.com/maps/dir/?api=1&origin={a[1]},{a[2]}&destination={b[1]},{b[2]}&travelmode=transit")
    return f'<span class="vg-leg"><a href="{escape(url)}" target="_blank" rel="noopener">T directions</a></span>'


def _walk_link(plan):
    if not plan.get("walk"):
        return ""
    w = next(w for w in WALKS if w["id"] == plan["walk"])
    return f'<p class="vg-plan-walk">Just want the walk? <a href="#walk-{w["id"]}">{escape(w["title"])}, stop by stop</a></p>'


def plans_html(live):
    tabs, panels = [], []
    for i, plan in enumerate(PLANS):
        tabs.append(f'<a class="vg-tab" href="#plan-{plan["id"]}" data-plan="{plan["id"]}">{_pic(plan["photo"])}'
                    f'<span><small>{escape(plan["for"])}</small><strong>{escape(plan["title"])}</strong></span></a>')
        stops, prev = [], None
        for when, pid, text in plan["stops"]:
            p = PLACES[pid]
            leg = _leg(prev, p) if prev else ""
            stops.append(f'<li>{leg}<div class="vg-stop">{_pic(p[4], p[0])}<div><span class="vg-when">{escape(when)}</span>'
                         f'<h4>{_a(p[0], p[5])}</h4><p>{escape(text)}</p></div></div></li>')
            prev = p
        near = live["near"].get(plan["id"])
        evening = (f'<div class="vg-near"><h4>On tonight near the last stop</h4><ul>{"".join(_event_line(e) for e in near)}</ul></div>') if near else ""
        panels.append(f'<article class="vg-plan" id="plan-{plan["id"]}"><h3>{escape(plan["title"])}</h3><p class="vg-intro">{escape(plan["intro"])}</p>'
                      f'<ol class="vg-stops">{"".join(stops)}</ol>{evening}{_walk_link(plan)}'
                      f'<p class="vg-plan-go"><button type="button" class="vg-btn" data-show="{plan["id"]}" hidden>See this day on the map</button></p></article>')
    return _section("first-visit", "Plan a day",
                    "Pick one and follow it. Boston is small: walk within an area, and take the T between.",
                    f'<div class="vg-tabs">{"".join(tabs)}</div>{"".join(panels)}')


def _maps_links(stops):
    """Google Maps walking directions: it takes nine stops between the ends, so a longer walk is in parts."""
    parts, i = [], 0
    while i < len(stops) - 1:
        parts.append(stops[i:i + 11])
        i += 10
    out = []
    for n, part in enumerate(parts, 1):
        at = [f"{s[1]},{s[2]}" for s in part]
        url = f"https://www.google.com/maps/dir/?api=1&travelmode=walking&origin={at[0]}&destination={at[-1]}"
        if at[1:-1]:
            url += "&waypoints=" + "%7C".join(at[1:-1])
        label = "Open in Google Maps" + (f", part {n}" if len(parts) > 1 else "")
        out.append(f'<a class="vg-chip" href="{escape(url)}" target="_blank" rel="noopener">{label}</a>')
    return "".join(out)


def _walk_stops(stops, legs, first=1):
    lis = []
    for n, (name, _lat, _lng, photo, url, line) in enumerate(stops, first):
        miles = legs[n - first] if n - first < len(legs) else 0
        leg = f'<span class="vg-leg">{max(1, round(miles * 20))} min walk</span>' if miles and n > 1 else ""
        lis.append(f'<li data-n="{n}">{leg}<div class="vg-wstop"><span class="vg-num" aria-hidden="true">{n}</span>{_pic(photo, name)}'
                   f'<div><h4>{_a(name, url)}</h4><p>{escape(line)}</p></div></div></li>')
    return "".join(lis)


def walks_html():
    tabs, panels = [], []
    for w in WALKS:
        route, more = ROUTES.get(w["id"], {}), w.get("more")
        miles = w.get("miles") or route.get("miles")
        length = f"{miles:g} miles" if miles else ""
        tabs.append(f'<a class="vg-tab" href="#walk-{w["id"]}" data-walk="{w["id"]}">{_pic(w["photo"])}'
                    f'<span><small>{escape(length or w["for"])}</small><strong>{escape(w["title"])}</strong></span></a>')
        facts = [("Distance", length), ("Time", w["time"]), ("Start", w["start"]), ("End", w["end"])]
        facts = "".join(f"<div><dt>{k}</dt><dd>{escape(v)}</dd></div>" for k, v in facts if v)
        extra = ""
        if more:
            m = route.get("more", {})
            far = f' <span class="vg-badge">+{m["miles"]:g} miles</span>' if m.get("miles") else ""
            extra = (f'<div class="vg-wmore"><h4>Optional: {escape(more["title"][0].lower() + more["title"][1:])}{far}</h4><p>{escape(more["intro"])} Ends at {escape(more["end"])}.</p>'
                     f'<ol class="vg-wstops">{_walk_stops(more["stops"], m.get("legs", []), len(w["stops"]) + 1)}</ol></div>')
        official = f'<a class="vg-chip" href="{escape(w["url"])}" target="_blank" rel="noopener">Official site</a>' if w["url"] else ""
        panels.append(f'<article class="vg-plan vg-walk" id="walk-{w["id"]}"><h3>{escape(w["title"])}</h3><p class="vg-intro">{escape(w["intro"])}</p>'
                      f'<dl class="vg-facts">{facts}</dl><p class="vg-chips">{_maps_links(w["stops"])}{official}</p>'
                      f'<div class="vg-wgrid"><div><ol class="vg-wstops">{_walk_stops(w["stops"], route.get("legs", []))}</ol>{extra}</div></div></article>')
    data = {w["id"]: {"stops": [[s[0], s[1], s[2]] for s in w["stops"] + w.get("more", {}).get("stops", [])],
                      "line": ROUTES.get(w["id"], {}).get("line", []), "more": ROUTES.get(w["id"], {}).get("more", {}).get("line", [])} for w in WALKS}
    return _section("walks", "Walks", "Routes to follow on foot, with what you'll pass. Walking times are between stops.",
                    f'<div class="vg-tabs vg-wtabs">{"".join(tabs)}</div>{"".join(panels)}'
                    '<div class="vg-wmap" id="vg-wmap" role="region" aria-label="Map of the walk" hidden></div>'
                    f'<script type="application/json" id="vg-walks">{json.dumps(data, ensure_ascii=False).replace("</", "<\\/")}</script>')


def _place_card(pid):
    name, _lat, _lng, area, photo, url, allow, tags, line = PLACES[pid]
    import event_pages

    near = event_pages.stations_near(PLACES[pid][1:3], limit=1)
    sub = f'<span class="vg-sub">{escape(near[0][0])} ({escape(", ".join(near[0][1]))})</span>' if near else ""
    free = '<span class="vg-free">Free</span>' if "free" in tags.split() else ""
    return (f'<li class="vg-place" id="p-{pid}" data-id="{pid}" data-tags="{tags}">{_pic(photo, name)}'
            f'<button type="button" class="vg-heart" aria-pressed="false" aria-label="Save {escape(name)} to my plan" hidden>♡</button>'
            f'<div class="vg-place-in"><h3>{_a(name, url)}</h3><p class="vg-line">{escape(area)} · {escape(allow)}</p>'
            f'<p>{escape(line)}</p><p class="vg-place-foot">{free}{sub}</p></div></li>')


def sights_html():
    chips = "".join(f'<button type="button" class="vg-chip" data-tag="{t}">{escape(label)}</button>' for t, label in TAGS)
    data = {"places": {k: [p[0], p[1], p[2]] for k, p in PLACES.items()},
            "plans": {p["id"]: [p["title"], [s[1] for s in p["stops"]]] for p in PLANS}}
    return _section(
        "sights", "Sights & map", "Tap the hearts to build your own plan, then open it as a route in Google Maps.",
        f"""<div class="vg-bar" id="vg-bar" hidden><button type="button" class="vg-chip" data-tag="all">All {len(PLACES)}</button>{chips}
  <button type="button" class="vg-chip vg-mine" data-tag="mine">♥ My plan <span id="vg-n">0</span></button>
  <button type="button" class="vg-chip vg-map-btn" id="vg-map-btn" aria-pressed="false">Map</button></div>
<div class="vg-route" id="vg-route" hidden><strong id="vg-route-t"></strong><span id="vg-route-a"></span></div>
<div class="vg-explore"><ul class="vg-places" id="vg-places">{"".join(_place_card(k) for k in PLACES)}</ul>
<p id="vg-more" hidden><button type="button" class="vg-chip"></button></p>
<div class="vg-map-wrap" id="vg-map-wrap" hidden><div id="vg-map" role="region" aria-label="Map of the sights"></div></div></div>
<p class="vg-empty" id="vg-empty" hidden>Nothing saved yet. Tap the heart on any sight to add it here.</p>
<script type="application/json" id="vg-data">{json.dumps(data, ensure_ascii=False).replace("</", "<\\/")}</script>""")


def _hood_list(title, items):
    lis = "".join(f'<li><strong>{_a(n, u)}</strong> <span>{escape(line)}</span></li>' for n, u, line in items)
    return f"<div><h4>{title}</h4><ul class=\"vg-dots\">{lis}</ul></div>"


def hoods_html(live):
    cards = []
    for title, photo, line, slugs, see, eat, tip in HOODS:
        n, nxt = live["hoods"].get(title, (0, []))
        badge = f'<span class="vg-badge">{n:,} events this week</span>' if n else ""
        week = ""
        if n:
            import neighborhood_pages

            pages = "".join(f'<a class="vg-chip" href="../neighborhoods/{s}/">{escape(neighborhood_pages.area_info(s)["short"])}</a>'
                            for s in slugs if neighborhood_pages.area_info(s))
            week = (f'<div><h4>On this week</h4><ul class="vg-near-list">{"".join(_event_line(e, True) for e in nxt)}</ul>'
                    f'<p class="vg-chips">{pages}</p></div>')
        note = f'<p class="vg-note">{escape(tip)}</p>' if tip else ""
        cards.append(f'<details class="vg-hood" name="vg-hood"><summary>{_pic(photo)}<span class="vg-hood-t"><strong>{escape(title)}</strong>'
                     f'<span>{escape(line)}</span>{badge}</span></summary><div class="vg-hood-in">{_hood_list("See", see)}{_hood_list("Eat", eat)}{week}{note}</div></details>')
    return _section("neighborhoods", "Neighborhoods",
                    'Open one for what to see, where to eat and what\'s on there. <a href="../neighborhoods/">Every neighborhood\'s week</a> has its own page.',
                    f'<div class="vg-hoods">{"".join(cards)}</div>')


def _free_text(e, today):
    import free_museum_days as fmd

    d = e["date"]
    day = "today" if d == today else d.strftime("%a") if (d - today).days < 7 else f"{d.strftime('%b')} {d.day}"
    kind = "Free" if e["kind"] == "free" else "Pay what you wish"
    who = "" if "everyone" in e["who"] else " · " + (fmd.AUDIENCE_LABEL.get(e["who"][0]) or "some visitors")
    return f'{kind} {day}{", " + e["time"] if e["time"] else ""}{who}'


def museums_html(live):
    today, rows = live["now"].date(), []
    for name, photo, url, line, free_name, show_name in MUSEUMS:
        tags = []
        e = live["free"].get(free_name)
        if e:
            tags.append(f'<a class="vg-tag vg-tag-free" href="../free-museum-days/">{escape(_free_text(e, today))}</a>')
        n = live["on_view"].get(show_name)
        if n:
            tags.append(f'<a class="vg-tag" href="../exhibitions/">{n} show{"s" if n != 1 else ""} on view</a>')
        rows.append(f'<li class="vg-mus">{_pic(photo, name)}<div><h3>{_a(name, url)}</h3><p>{escape(line)}</p><p class="vg-tags">{"".join(tags)}</p></div></li>')
    return _section("museums", "Museums",
                    'Free times come from our list of <a href="../free-museum-days/">free museum days</a>; every show is on <a href="../exhibitions/">Exhibitions</a>.',
                    f'<ul class="vg-muses">{"".join(rows)}</ul>')


def shows_html():
    cards = "".join(f'<li><a class="vg-show" href="{u}">{_pic(photo, "", "music")}<span><strong>{escape(n)}</strong><span class="vg-line">{escape(line)}</span></span></a></li>'
                    for n, photo, u, line in SHOWS)
    return _section("shows", "Shows, music, comedy & sports", "Each one opens our listings, with tonight's times and tickets.", f'<ul class="vg-shows">{cards}</ul>')


def seasons_html(today):
    now = next(i for i, s in enumerate(SEASONS) if today.month in s[1])
    cards = []
    for k in range(4):   # this season first
        name, _months, photo, line, items = SEASONS[(now + k) % 4]
        badge = '<span class="vg-badge">Now</span>' if k == 0 else ""
        cards.append(f'<li class="vg-season">{_pic(photo)}<div><h3>{name} {badge}</h3><p>{escape(line)}</p>'
                     f'<ul class="vg-dots">{"".join(f"<li>{_a(n, u)}</li>" for n, u in items)}</ul></div></li>')
    return _section("seasons", "Through the year", "", f'<ul class="vg-seasons">{"".join(cards)}</ul>')


def credits_html():
    used = [HERO] + [p["photo"] for p in PLANS] + [p[4] for p in PLACES.values()] + [h[1] for h in HOODS] + [m[1] for m in MUSEUMS]
    used += [w["photo"] for w in WALKS] + [s[3] for w in WALKS for s in w["stops"] + w.get("more", {}).get("stops", [])]
    used += [s[1] for s in SHOWS] + [s[2] for s in SEASONS] + [t[1] for t in TRIPS]
    lis = []
    for key in dict.fromkeys(used):
        p = PHOTOS.get(key)
        if p:
            lic = f'<a href="{escape(p["license_url"])}" rel="license noopener" target="_blank">{escape(p["license"])}</a>' if p["license_url"] else escape(p["license"])
            title = os.path.splitext(p["page"].split("File:")[1])[0]
            from urllib.parse import unquote
            lis.append(f'<li><a href="{escape(p["page"])}" target="_blank" rel="noopener">{escape(unquote(title).replace("_", " "))}</a>, {escape(p["by"])}, {lic}</li>')
    return f'<details class="vg-credits"><summary>Photo credits</summary><p>From Wikimedia Commons, cropped to fit.</p><ul>{"".join(lis)}</ul></details>'


def sights_ld(site_url):
    """The sights as a schema.org list of attractions."""
    items = [{"@type": "ListItem", "position": i, "item": dict(
        {"@type": "TouristAttraction", "name": p[0], "description": p[8], "geo": {"@type": "GeoCoordinates", "latitude": p[1], "longitude": p[2]}},
        **({"sameAs": p[5]} if p[5] else {}), **({"isAccessibleForFree": True} if "free" in p[7].split() else {}))}
        for i, p in enumerate(PLACES.values(), 1)]
    data = {"@type": "ItemList", "name": "Things to do in Boston", "url": f"{site_url.rstrip('/')}/things-to-do/",
            "itemListElement": items}
    return data


def body_html(live, extra=""):
    """extra: more HTML placed after the common questions (guide_pages.py: month pages and other listings)."""
    today = live["now"].date()
    food = ('<ul class="vg-foods">' + "".join(f'<li><span aria-hidden="true">{i}</span><div><h3>{escape(n)}</h3><p>{escape(line)}</p></div></li>' for i, n, line in FOOD)
            + "</ul>" + _tips(FOOD_TIPS))
    transit = "".join(f"<li><h3>{_a(n, u)}</h3><p>{escape(line)}</p></li>" for n, u, line in TRANSIT)
    trips = "".join(f'<li>{_pic(photo, n)}<div><h3>{escape(n)}</h3><p class="vg-line">{escape(how)}</p><p>{escape(line)}</p></div></li>' for n, photo, how, line in TRIPS)
    faq = "".join(f"<details><summary>{escape(q)}</summary><p>{escape(a)}</p></details>" for q, a in FAQ)
    return "".join((
        hero_html(live), toc_html(), '<div class="vg-main">', this_week_html(live), plans_html(live), walks_html(), sights_html(),
        hoods_html(live), museums_html(live), shows_html(),
        _section("deals", "Save money on tickets", "Prices and rules change, so check each link before you count on it.",
                 f'<h3>Shows</h3>{_table(DEALS_SHOWS)}<h3>Museums</h3>{_table(DEALS_MUSEUMS)}'
                 '<p class="vg-chips"><a class="vg-chip" href="../theater/">Theater deals</a><a class="vg-chip" href="../free-museum-days/">Free museum days</a>'
                 '<a class="vg-chip" href="../free/">Free events</a></p>'),
        _section("food", "Food & drink", 'What the city is known for. For tastings, classes and dinners, see <a href="../food-drink/">food events</a>.', food),
        _section("getting-around", "Getting around", "The T gets you almost everywhere, and you never need a car.",
                 f'<ul class="vg-three">{transit}</ul><h3>From the airport</h3>{_table(AIRPORTS)}{_tips(TRANSIT_TIPS)}'),
        seasons_html(today),
        _section("day-trips", "Day trips", "All possible without a car.", f'<ul class="vg-trips">{trips}</ul>'),
        _section("tips", "Common questions", "", f'<div class="vg-faq">{faq}</div>'), extra,
        f'<p class="vg-reviewed">Guide last checked {LAST_REVIEWED}. Prices, hours and programs change, so check each link before you go.</p>',
        credits_html(), "</div>"))


CSS = """
  :root { --green:#4ade80; }
  [data-theme="light"] { --green:#15803d; }
  .vg-page { max-width:none; padding:0 0 40px; }
  .vg-main { max-width:1120px; margin:0 auto; padding:0 20px; }
  .vg-page ul, .vg-page ol { list-style:none; margin:0; padding:0; }
  .vg-page h3, .vg-page h4, .vg-page p { margin:0; }
  .vg-page a { color:var(--accent); }
  .vg-page [hidden] { display:none !important; }
  .vg-page .ch-feat-media { position:relative; overflow:hidden; display:grid; place-items:center; font-size:34px; background:linear-gradient(135deg, #24304a, #3b4f78); }
  .vg-page .ch-feat-media img { z-index:1; position:absolute; inset:0; width:100%; height:100%; object-fit:cover; display:block; }
  .vg-hero { position:relative; min-height:min(56vh, 480px); display:flex; align-items:flex-end; background:#16233c; overflow:hidden; }
  .vg-hero img { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }
  .vg-hero::after { content:""; position:absolute; inset:0; background:linear-gradient(to top, rgba(6,10,20,.86), rgba(6,10,20,.35) 55%, rgba(6,10,20,0)); }
  .vg-hero-in { position:relative; z-index:1; width:100%; max-width:1120px; margin:0 auto; padding:120px 20px 34px; color:#fff; }
  .vg-hero h1 { margin:0 0 8px; font-size:clamp(38px, 7vw, 64px); line-height:1.02; letter-spacing:-.02em; }
  .vg-hero p { max-width:560px; font-size:clamp(16px, 2.2vw, 19px); }
  .vg-hero .vg-hero-go { display:flex; flex-wrap:wrap; gap:10px; margin-top:18px; }
  .vg-page .vg-btn { display:inline-flex; align-items:center; min-height:46px; padding:0 20px; border:0; border-radius:10px; background:var(--accent); color:#0c0e14; font:inherit; font-size:16px; font-weight:700; text-decoration:none; cursor:pointer; }
  [data-theme="light"] .vg-page .vg-btn { color:#fff; }
  .vg-page .vg-hero .vg-btn-2 { background:#fff; color:#161a24; }
  .vg-toc { position:sticky; top:0; z-index:500; background:var(--bg); border-bottom:1px solid var(--border); }
  .vg-toc ol { display:flex; gap:2px; max-width:1120px; margin:0 auto; padding:0 12px; overflow-x:auto; scrollbar-width:none; }
  .vg-toc ol::-webkit-scrollbar { display:none; }
  .vg-toc a { display:flex; align-items:center; min-height:48px; padding:0 9px; white-space:nowrap; font-size:14px; font-weight:600; color:var(--muted); text-decoration:none; border-bottom:3px solid transparent; border-top:3px solid transparent; }
  .vg-toc a:hover { color:var(--fg); }
  .vg-toc a[aria-current] { color:var(--fg); border-bottom-color:var(--accent); }
  .vg-section { padding-top:52px; scroll-margin-top:20px; }
  .vg-section > h2 { font-size:clamp(25px, 4vw, 32px); line-height:1.15; letter-spacing:-.01em; margin:0 0 6px; }
  .vg-section > h3, .vg-decks h3 { font-size:18px; margin:26px 0 10px; }
  .vg-page .vg-intro { color:var(--muted); margin:0 0 18px; max-width:680px; }
  .vg-line { color:var(--muted); font-size:14px; }
  .vg-when { font-size:13.5px; font-weight:700; color:var(--accent); }
  .vg-chips { display:flex; flex-wrap:wrap; gap:8px; }
  .vg-page .vg-chip { display:inline-flex; align-items:center; gap:6px; min-height:40px; padding:0 14px; border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--fg); font:inherit; font-size:14px; font-weight:600; text-decoration:none; white-space:nowrap; cursor:pointer; }
  .vg-page .vg-chip:hover { border-color:var(--accent); }
  .vg-page .vg-chip[aria-pressed="true"] { background:var(--fg); color:var(--bg); border-color:var(--fg); }
  .vg-badge { display:inline-block; padding:2px 9px; border-radius:999px; background:var(--accent); color:#0c0e14; font-size:12.5px; font-weight:700; }
  [data-theme="light"] .vg-badge { color:#fff; }

  .vg-evs + .vg-evs { margin-top:20px; }
  .vg-evs h3 { font-size:18px; margin-bottom:10px; }
  .vg-page .vg-row { display:grid; grid-auto-flow:column; grid-auto-columns:minmax(230px, 1fr); gap:12px; overflow-x:auto; scroll-snap-type:x proximity; padding-bottom:8px; }
  .vg-row li { scroll-snap-align:start; min-width:0; }
  .vg-page .vg-ev { display:flex; flex-direction:column; height:100%; border:1px solid var(--border); border-radius:12px; overflow:hidden; background:var(--card); color:var(--fg); text-decoration:none; }
  .vg-ev:hover, .vg-show:hover { border-color:var(--accent) !important; }
  .vg-ev .ch-feat-media { height:130px; }
  .vg-ev-in { display:flex; flex-direction:column; gap:2px; padding:10px 12px 12px; }
  .vg-ev strong { font-size:15.5px; line-height:1.3; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .vg-ev .vg-line { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .vg-evs + .vg-chips { margin-top:14px; }

  .vg-tabs { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:10px; }
  .vg-page .vg-tab { position:relative; display:block; height:150px; border-radius:12px; overflow:hidden; color:#fff; text-decoration:none; }
  .vg-tab .ch-feat-media { position:absolute; inset:0; }
  .vg-tab > span { z-index:2; position:absolute; inset:auto 0 0; padding:40px 11px 10px; background:linear-gradient(to top, rgba(6,10,20,.9), rgba(6,10,20,0)); }
  .vg-tab small { display:block; font-size:12.5px; opacity:.9; }
  .vg-tab strong { display:block; font-size:15px; line-height:1.2; }
  .vg-tab[aria-selected="true"] { outline:3px solid var(--accent); outline-offset:2px; }
  .vg-plan { margin-top:22px; padding:22px; border:1px solid var(--border); border-radius:16px; background:var(--card); scroll-margin-top:70px; }
  .vg-plan > h3 { font-size:22px; }
  .vg-page .vg-stops { display:grid; grid-template-columns:repeat(auto-fill, minmax(300px, 1fr)); gap:18px 24px; }
  .vg-stops > li { display:flex; flex-direction:column; justify-content:flex-end; gap:8px; }
  .vg-leg { font-size:13.5px; color:var(--muted); }
  .vg-stop { display:grid; grid-template-columns:112px minmax(0, 1fr); gap:12px; flex:1; }
  .vg-stop .ch-feat-media { height:100px; border-radius:10px; }
  .vg-stop h4 { font-size:16.5px; line-height:1.25; }
  .vg-stop p { font-size:14.5px; margin-top:3px; }
  .vg-page h3 > a, .vg-page h4 > a { color:var(--fg); text-decoration:underline; text-decoration-color:var(--border); text-underline-offset:3px; }
  .vg-page h3 > a:hover, .vg-page h4 > a:hover { color:var(--accent); text-decoration-color:currentColor; }
  .vg-near { margin-top:20px; padding-top:16px; border-top:1px solid var(--border); }
  .vg-near h4 { font-size:15px; margin-bottom:6px; }
  .vg-near li, .vg-near-list li { padding:4px 0; font-size:14.5px; line-height:1.4; }
  .vg-near li a, .vg-near-list li a { color:var(--fg); text-decoration:none; }
  .vg-near li a:hover, .vg-near-list li a:hover { text-decoration:underline; }
  .vg-near b, .vg-near-list b { color:var(--accent); }
  .vg-near li span, .vg-near-list li span { display:block; color:var(--muted); font-size:13.5px; }
  .vg-plan-go:has(button:not([hidden])) { margin-top:18px; }

  .vg-page .vg-plan-walk { margin-top:16px; }
  .vg-wtabs { grid-template-columns:repeat(6, minmax(0, 1fr)); }
  .vg-walk .vg-chips { margin-bottom:20px; }
  .vg-facts { display:flex; flex-wrap:wrap; gap:10px 32px; margin:0 0 16px; }
  .vg-facts dt { font-size:13px; color:var(--muted); }
  .vg-facts dd { margin:0; font-weight:700; font-size:15px; }
  .vg-wgrid { display:grid; grid-template-columns:minmax(0, 1fr); gap:18px 26px; }
  .vg-wmap { position:relative; height:320px; border-radius:14px; overflow:hidden; border:1px solid var(--border); background:var(--card); isolation:isolate; }
  .vg-wgrid .vg-wmap { order:-1; }
  .vg-wstops > li { position:relative; }
  .vg-wstops > li:not(:last-child)::before { content:""; position:absolute; left:14px; top:30px; bottom:-30px; width:2px; background:var(--border); }
  .vg-wstops .vg-leg { display:block; padding:0 0 10px 42px; }
  .vg-wstop { position:relative; display:grid; grid-template-columns:30px 84px minmax(0, 1fr); gap:12px; padding-bottom:12px; }
  .vg-num { display:grid; place-items:center; width:30px; height:30px; border-radius:50%; background:#2563eb; color:#fff; font-size:14px; font-weight:700; }
  .vg-wstop .ch-feat-media { height:68px; border-radius:10px; font-size:24px; }
  .vg-wstop h4 { font-size:16.5px; line-height:1.25; }
  .vg-wstop p { font-size:14.5px; margin-top:3px; }
  .vg-wstops > li.on .vg-num { background:#d6204e; }
  .vg-wmore { margin-top:14px; padding-top:18px; border-top:1px solid var(--border); }
  .vg-wmore > h4 { font-size:18px; }
  .vg-wmore > p { margin:4px 0 16px; color:var(--muted); }
  @media (min-width:900px) {
    .vg-wgrid:has(.vg-wmap) { grid-template-columns:minmax(0, 1fr) minmax(0, 46%); }
    .vg-wgrid .vg-wmap { order:0; position:sticky; top:64px; height:calc(100vh - 84px); max-height:620px; }
  }

  .vg-bar { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }
  .vg-mine span { min-width:1em; text-align:center; }
  .vg-route { display:flex; flex-wrap:wrap; align-items:center; gap:8px 14px; margin-bottom:14px; padding:12px 16px; border:1px solid var(--accent); border-radius:12px; background:var(--card); }
  .vg-route span { display:flex; flex-wrap:wrap; gap:8px; }
  .vg-explore { display:grid; grid-template-columns:minmax(0, 1fr); gap:18px; }
  .vg-page .vg-places { display:grid; grid-template-columns:repeat(auto-fill, minmax(250px, 1fr)); gap:14px; align-content:start; }
  .vg-place { position:relative; display:flex; flex-direction:column; border:1px solid var(--border); border-radius:12px; overflow:hidden; background:var(--card); scroll-margin-top:70px; }
  .vg-place.on { border-color:var(--accent); box-shadow:0 0 0 2px var(--accent); }
  .vg-place > .ch-feat-media { height:150px; }
  .vg-place-in { display:flex; flex-direction:column; gap:4px; flex:1; padding:12px 14px 14px; font-size:14.5px; }
  .vg-place h3 { font-size:16.5px; line-height:1.25; }
  .vg-place-foot { display:flex; flex-wrap:wrap; gap:4px 10px; margin-top:auto !important; padding-top:6px; font-size:13px; color:var(--muted); }
  .vg-free { color:var(--green); font-weight:700; }
  .vg-heart { z-index:2; position:absolute; top:8px; right:8px; width:44px; height:44px; border:0; border-radius:50%; background:rgba(8,12,22,.62); color:#fff; font-size:22px; line-height:1; cursor:pointer; }
  .vg-heart[aria-pressed="true"] { background:#fff; color:#d6204e; }
  .vg-map-wrap { position:relative; isolation:isolate; height:420px; border-radius:14px; overflow:hidden; border:1px solid var(--border); }
  #vg-map { width:100%; height:100%; background:var(--card); }
  html:not([data-theme="light"]) #vg-map .leaflet-tile-pane, html:not([data-theme="light"]) #vg-wmap .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  .vg-page .vg-pin { display:grid; place-items:center; width:30px !important; height:30px !important; margin:-15px 0 0 -15px !important; border-radius:50%; background:#2563eb; border:2.5px solid #fff; box-shadow:0 2px 6px rgba(0,0,0,.4); color:#fff; font:700 13px/1 system-ui, sans-serif; }
  .vg-page .vg-pin.mine { background:#d6204e; }
  #vg-more { text-align:center; }
  .vg-empty { padding:26px; text-align:center; color:var(--muted); border:1px dashed var(--border); border-radius:12px; }
  @media (min-width:900px) {
    .vg-map-btn { display:none !important; }
    .vg-explore.has-map { grid-template-columns:minmax(0, 1fr) minmax(0, 42%); }
    .vg-explore.has-map .vg-places { grid-template-columns:repeat(2, minmax(0, 1fr)); }
    .vg-map-wrap { position:sticky; top:64px; height:calc(100vh - 84px); max-height:760px; }
  }

  .vg-hoods { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); grid-auto-flow:dense; gap:12px; }
  .vg-hood { border-radius:14px; overflow:hidden; background:var(--card); border:1px solid var(--border); }
  .vg-hood summary { position:relative; display:block; height:190px; cursor:pointer; list-style:none; }
  .vg-hood summary::-webkit-details-marker { display:none; }
  .vg-hood summary .ch-feat-media { position:absolute; inset:0; }
  .vg-hood-t { z-index:2; position:absolute; inset:auto 0 0; padding:56px 14px 12px; color:#fff; background:linear-gradient(to top, rgba(6,10,20,.92), rgba(6,10,20,0)); font-size:13.5px; line-height:1.35; }
  .vg-hood-t strong { display:block; font-size:18px; line-height:1.2; margin-bottom:2px; }
  .vg-hood-t > span:not(.vg-badge) { display:block; }
  .vg-hood-t .vg-badge { margin-top:7px; background:#fff; color:#161a24; }
  .vg-hood summary::after { content:"+"; z-index:3; position:absolute; top:10px; right:10px; width:32px; height:32px; display:grid; place-items:center; border-radius:50%; background:rgba(8,12,22,.62); color:#fff; font-size:20px; }
  .vg-hood[open] { grid-column:1 / -1; }
  .vg-hood[open] summary::after { content:"\\2212"; }
  @media (min-width:641px) {
    .vg-hood[open] summary { display:flex; align-items:center; gap:20px; height:150px; border-bottom:1px solid var(--border); }
    .vg-hood[open] summary .ch-feat-media { position:relative; inset:auto; flex:0 0 250px; height:100%; }
    .vg-hood[open] .vg-hood-t { position:static; padding:0 56px 0 0; background:none; color:var(--fg); font-size:15px; }
    .vg-hood[open] .vg-hood-t strong { font-size:22px; }
    .vg-hood[open] .vg-badge { background:var(--fg); color:var(--bg); }
  }
  .vg-hood-in { display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:20px 28px; padding:20px; font-size:15px; }
  .vg-hood-in h4 { font-size:15px; margin-bottom:6px; }
  .vg-hood-in .vg-chips { margin-top:10px; }
  .vg-note { grid-column:1 / -1; padding-top:14px !important; border-top:1px solid var(--border); }
  .vg-dots li { padding:4px 0; line-height:1.45; }
  .vg-dots li span { color:var(--muted); }
  .vg-dots strong a { color:var(--fg); }

  .vg-page .vg-muses { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:14px 28px; }
  .vg-mus, .vg-trips li { display:grid; grid-template-columns:132px minmax(0, 1fr); gap:14px; }
  .vg-mus .ch-feat-media, .vg-trips .ch-feat-media { height:96px; border-radius:10px; }
  .vg-mus h3, .vg-trips h3 { font-size:16.5px; line-height:1.25; }
  .vg-mus p, .vg-trips p { font-size:14.5px; }
  .vg-page .vg-tags { display:flex; flex-wrap:wrap; gap:4px 12px; margin-top:4px; }
  .vg-page .vg-tag { font-size:13.5px; font-weight:600; }
  .vg-page .vg-tag-free { color:var(--green); }
  .vg-page .vg-shows { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:14px; }
  .vg-page .vg-show { display:block; height:100%; border:1px solid var(--border); border-radius:12px; overflow:hidden; background:var(--card); color:var(--fg); text-decoration:none; }
  .vg-show .ch-feat-media { height:130px; }
  .vg-show > span { display:block; padding:11px 13px 14px; }
  .vg-show strong { display:block; font-size:17px; }

  .vg-table { width:100%; border-collapse:collapse; font-size:15px; background:var(--card); border:1px solid var(--border); border-radius:12px; border-spacing:0; }
  .vg-table th { text-align:left; font-size:13.5px; color:var(--muted); padding:10px 14px; }
  .vg-table td { padding:11px 14px; border-top:1px solid var(--border); vertical-align:top; }
  .vg-table td:first-child { font-weight:700; }
  .vg-decks { padding-top:14px; }
  .vg-table + .vg-chips { margin-top:14px; }
  .vg-page .vg-foods { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:20px 28px; }
  .vg-foods li { display:flex; gap:12px; }
  .vg-foods li > span { font-size:30px; line-height:1.1; }
  .vg-foods h3, .vg-three h3 { font-size:16.5px; }
  .vg-foods p, .vg-three p { font-size:14.5px; }
  .vg-page .vg-three { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:20px 28px; }
  .vg-page .vg-tips { list-style:disc; margin:20px 0 0; padding-left:20px; }
  .vg-tips li { margin:6px 0; }
  .vg-page .vg-seasons { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:14px; }
  .vg-section > h2 + .vg-seasons, .vg-section > h2 + .vg-faq { margin-top:16px; }
  .vg-season { border:1px solid var(--border); border-radius:12px; overflow:hidden; background:var(--card); font-size:14.5px; }
  .vg-season .ch-feat-media { height:130px; }
  .vg-season > div:last-child { padding:12px 14px 14px; }
  .vg-season h3 { font-size:18px; margin-bottom:3px; }
  .vg-season .vg-dots { margin-top:8px; }
  .vg-page .vg-trips { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:18px 28px; }
  .vg-faq details { border-top:1px solid var(--border); }
  .vg-faq details:last-child { border-bottom:1px solid var(--border); }
  .vg-faq summary { padding:14px 0; font-size:17px; font-weight:700; cursor:pointer; }
  .vg-faq p { padding:0 0 16px; max-width:720px; }
  .vg-page .vg-reviewed { color:var(--muted); font-size:14px; margin:34px 0 8px; }
  .vg-credits { color:var(--muted); font-size:13px; }
  .vg-credits summary { padding:8px 0; cursor:pointer; }
  .vg-credits li { padding:3px 0; overflow-wrap:anywhere; }

  @media (max-width:1000px) {
    .vg-page .vg-hoods, .vg-page .vg-shows, .vg-page .vg-seasons { grid-template-columns:repeat(2, minmax(0, 1fr)); }
    .vg-page .vg-tabs { grid-template-columns:none; grid-auto-flow:column; grid-auto-columns:150px; overflow-x:auto; margin:0 -20px; padding:5px 20px 8px; scrollbar-width:none; }
  }
  @media (max-width:640px) {
    .vg-main { padding:0 16px; }
    .vg-hero { min-height:400px; }
    .vg-hero-in { padding:110px 16px 26px; }
    .vg-section { padding-top:42px; }
    .vg-page .vg-row { grid-auto-columns:72%; margin:0 -16px; padding:0 16px 8px; scroll-padding:0 16px; }
    .vg-page .vg-tabs { margin:0 -16px; padding:5px 16px 8px; }
    .vg-plan { padding:16px; }
    .vg-page .vg-stops, .vg-page .vg-muses, .vg-page .vg-foods, .vg-page .vg-three, .vg-page .vg-trips { grid-template-columns:minmax(0, 1fr); }
    .vg-page .vg-bar { flex-wrap:nowrap; overflow-x:auto; margin:0 -16px 14px; padding:0 16px; scrollbar-width:none; }
    .vg-page .vg-chip { min-height:44px; }
    .vg-map-btn { order:-1; }
    .vg-page .vg-places { grid-template-columns:minmax(0, 1fr); }
    .vg-place { display:grid; grid-template-columns:112px minmax(0, 1fr); }
    .vg-place > .ch-feat-media { height:100%; min-height:130px; }
    .vg-heart { left:6px; right:auto; top:6px; }
    .vg-map-wrap { height:min(62vh, 460px); }
    .vg-hoods { gap:10px; }
    .vg-hood summary { height:170px; }
    .vg-hood-t { padding:40px 11px 10px; }
    .vg-hood-t strong { font-size:16px; }
    .vg-hood:not([open]) .vg-hood-t > span:not(.vg-badge) { display:none; }
    .vg-hood-in { padding:16px; }
    .vg-show .ch-feat-media { height:100px; }
    .vg-page .vg-seasons { grid-template-columns:minmax(0, 1fr); }
    .vg-table thead { display:none; }
    .vg-table, .vg-table tbody, .vg-table tr, .vg-table td { display:block; }
    .vg-table tr { padding:12px 14px; border-top:1px solid var(--border); }
    .vg-table tr:first-child { border-top:0; }
    .vg-table td { padding:1px 0; border:0; }
    .vg-table td:nth-child(n+3) { color:var(--muted); font-size:14.5px; }
  }
"""


JS = r"""<script>
(function () {
  var $ = function (s, r) { return (r || document).querySelector(s); }, all = function (s, r) { return [].slice.call((r || document).querySelectorAll(s)); };
  var data = JSON.parse($('#vg-data').textContent), P = data.places, PLANS = data.plans, KEY = 'boston_guide_plan';

  // Listings that started over an hour ago (the page is built twice a day), and a list with none left
  var cut = Date.now() / 1000 - 3600;
  all('.vg-page li[data-epoch]').forEach(function (li) { if (+li.dataset.epoch < cut) li.remove(); });
  all('.vg-evs, .vg-near').forEach(function (b) { if (!$('li', b)) b.remove(); });

  // Contents bar: marks the section on screen
  var toc = $('.vg-toc ol'), links = all('.vg-toc a'), secs = links.map(function (a) { return $(a.getAttribute('href')); }), cur = null, tick = 0;
  function spy() {
    tick = 0;
    var i = -1;
    secs.forEach(function (s, k) { if (s.getBoundingClientRect().top < 140) i = k; });
    if (i === cur) return;
    cur = i;
    links.forEach(function (a, k) { if (k === i) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current'); });
    if (i >= 0) toc.scrollLeft += links[i].getBoundingClientRect().left - toc.getBoundingClientRect().left - (toc.clientWidth - links[i].offsetWidth) / 2;
  }
  addEventListener('scroll', function () { if (!tick) tick = requestAnimationFrame(spy); }, { passive: true });
  spy();

  // Days out and walks: one at a time. kind is "plan" or "walk"; panels are #plan-<id>, #walk-<id>
  function tabset(kind, then) {
    var tabs = all('.vg-tab[data-' + kind + ']');
    tabs[0].parentNode.setAttribute('role', 'tablist');
    function pick(id, focus) {
      tabs.forEach(function (t) {
        var on = t.dataset[kind] === id;
        t.setAttribute('aria-selected', on); t.tabIndex = on ? 0 : -1;
        if (on && focus) t.focus();
        $('#' + kind + '-' + t.dataset[kind]).hidden = !on;
      });
      if (then) then(id);
    }
    tabs.forEach(function (t, i) {
      var id = t.dataset[kind], panel = $('#' + kind + '-' + id);
      t.setAttribute('role', 'tab'); t.setAttribute('aria-controls', panel.id); panel.setAttribute('role', 'tabpanel');
      t.addEventListener('click', function (e) { e.preventDefault(); pick(id); });
      t.addEventListener('keydown', function (e) {
        var d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (e.key === ' ') { e.preventDefault(); pick(id); }
        if (d) { e.preventDefault(); pick(tabs[(i + d + tabs.length) % tabs.length].dataset[kind], true); }
      });
    });
    function linked() {
      var m = new RegExp('^#' + kind + '-([\\w-]+)$').exec(location.hash);
      return m && tabs.some(function (t) { return t.dataset[kind] === m[1]; }) ? m[1] : null;
    }
    pick(linked() || tabs[0].dataset[kind]);
    function follow() { var id = linked(); if (id) { pick(id); $('#' + kind + '-' + id).scrollIntoView(); } }
    addEventListener('hashchange', follow);
    all('.vg-main a[href^="#' + kind + '-"]:not(.vg-tab)').forEach(function (a) {   // a second click on the same link changes no hash
      a.addEventListener('click', function () { if (a.getAttribute('href') === location.hash) follow(); });
    });
  }
  tabset('plan');

  // Sights: view is a tag, 'all', 'mine', 'shared' or 'plan:<id>'
  function known(ids) { return ids.filter(function (k, i) { return Object.prototype.hasOwnProperty.call(P, k) && ids.indexOf(k) === i; }); }
  function read() { try { var v = JSON.parse(localStorage.getItem(KEY)); return Array.isArray(v) ? known(v) : []; } catch (e) { return []; } }
  function write() { try { localStorage.setItem(KEY, JSON.stringify(mine)); } catch (e) {} }
  var mine = read(), shared = known((/^#plan=([\w,]+)$/.exec(location.hash) || ['', ''])[1].split(','));
  var view = shared.length ? 'shared' : 'top', long = false, cards = {}, wrap = $('#vg-map-wrap'), explore = $('.vg-explore'), wide = matchMedia('(min-width:900px)'), narrow = matchMedia('(max-width:640px)');
  all('.vg-place').forEach(function (li) { cards[li.dataset.id] = li; });

  function far(a, b) { var x = (P[a][2] - P[b][2]) * .74, y = P[a][1] - P[b][1]; return x * x + y * y; }
  function ordered(ids) {   // from the southernmost, always on to the nearest one left
    var left = ids.slice().sort(function (a, b) { return P[a][1] - P[b][1]; }), out = left.splice(0, 1);
    while (left.length) {
      left.sort(function (a, b) { return far(a, out[out.length - 1]) - far(b, out[out.length - 1]); });
      out.push(left.shift());
    }
    return out;
  }
  function shown() {
    if (view === 'mine') return ordered(mine);
    if (view === 'shared') return shared;
    if (view.indexOf('plan:') === 0) return PLANS[view.slice(5)][1];
    return Object.keys(P).filter(function (k) { return view === 'all' || cards[k].dataset.tags.split(' ').indexOf(view) !== -1; });
  }
  function isRoute() { return view === 'mine' || view === 'shared' || view.indexOf('plan:') === 0; }
  function mapsUrl(ids) {
    var at = function (k) { return P[k][1] + ',' + P[k][2]; }, u = 'https://www.google.com/maps/dir/?api=1&destination=' + at(ids[ids.length - 1]);
    if (ids.length > 1) u += '&origin=' + at(ids[0]);
    if (ids.length > 2) u += '&waypoints=' + ids.slice(1, -1).map(at).join('%7C');
    return u;
  }
  function chip(tag, text, on) {
    var el = document.createElement(tag); el.className = 'vg-chip'; el.textContent = text;
    if (tag === 'a') { el.href = on; el.target = '_blank'; el.rel = 'noopener'; } else { el.type = 'button'; el.onclick = on; }
    return el;
  }
  function routeBar(ids) {
    var bar = $('#vg-route'), acts = $('#vg-route-a');
    bar.hidden = !isRoute() || !ids.length;
    if (bar.hidden) return;
    var plan = view.indexOf('plan:') === 0 && PLANS[view.slice(5)][0];
    $('#vg-route-t').textContent = (plan || (view === 'shared' ? 'A plan shared with you' : 'My plan')) + ', ' + ids.length + (ids.length === 1 ? ' stop' : ' stops');
    acts.textContent = '';
    if (ids.length <= 11) acts.appendChild(chip('a', 'Open in Google Maps', mapsUrl(ids)));   // Google takes nine stops between the ends
    if (view !== 'mine') acts.appendChild(chip('button', '♥ Save all', function () { mine = known(mine.concat(ids)); write(); set('mine'); }));
    if (view === 'mine') {
      acts.appendChild(chip('button', 'Copy link', function () {
        var b = this, url = location.href.split('#')[0] + '#plan=' + ids.join(',');
        (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).then(function () { b.textContent = 'Link copied'; }, function () { prompt('Copy this link', url); });
      }));
      acts.appendChild(chip('button', 'Clear', function () { mine = []; write(); draw(); }));
    } else acts.appendChild(chip('button', 'Close', function () { set('top'); }));
  }
  function hearts() {
    Object.keys(cards).forEach(function (k) {
      var b = $('.vg-heart', cards[k]), on = mine.indexOf(k) !== -1;
      b.hidden = false; b.setAttribute('aria-pressed', on); b.textContent = on ? '♥' : '♡';
    });
    $('#vg-n').textContent = mine.length;
  }
  function draw() {
    var ids = shown(), box = $('#vg-places'), cut6 = narrow.matches && !long && !isRoute() && ids.length > 7;   // phones: six, then a button
    all('.vg-bar [data-tag]').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.tag === view); });
    Object.keys(cards).forEach(function (k) { var at = ids.indexOf(k); cards[k].hidden = at === -1 || (cut6 && at > 5); cards[k].classList.remove('on'); });
    (isRoute() ? ids : Object.keys(P)).forEach(function (k) { box.appendChild(cards[k]); });
    $('#vg-more').hidden = !cut6; $('#vg-more button').textContent = 'Show all ' + ids.length;
    $('#vg-empty').hidden = ids.length > 0;
    hearts(); routeBar(ids); pins(ids, true);
  }
  function set(v) { view = v; long = false; draw(); }
  $('#vg-more button').onclick = function () { long = true; draw(); };

  // Map: Leaflet loads when the section is near (wide screens) or the Map button is pressed
  var map = null, layer = null, loading = null;
  function add(tag, props) { return new Promise(function (ok, no) { var el = Object.assign(document.createElement(tag), props); el.onload = ok; el.onerror = no; document.head.appendChild(el); }); }
  var lib = null;
  function leaflet() {   // once, for both maps
    var base = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';
    if (!lib) lib = Promise.all([add('link', { rel: 'stylesheet', href: base + '.css' }), add('script', { src: base + '.js' })]).catch(function (e) { lib = null; throw e; });
    return lib;
  }
  function tiles(m) {
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(m);
  }
  function openMap() {
    var btn = $('#vg-map-btn');
    wrap.hidden = false; explore.classList.add('has-map'); btn.setAttribute('aria-pressed', 'true');
    if (!wide.matches) explore.insertBefore(wrap, $('#vg-places'));
    if (map) { map.invalidateSize(); pins(shown(), true); return; }
    if (loading) return;
    loading = leaflet().then(function () {
      map = L.map('vg-map', { scrollWheelZoom: false }).setView([42.358, -71.07], 13);
      tiles(map);
      layer = L.layerGroup().addTo(map);
      pins(shown(), true);
    }).catch(function () { loading = null; closeMap(); });
  }
  function closeMap() { wrap.hidden = true; explore.classList.remove('has-map'); $('#vg-map-btn').setAttribute('aria-pressed', 'false'); }
  function pins(ids, fit) {
    if (!map || wrap.hidden) return;
    layer.clearLayers();
    if (!ids.length) return;
    var route = isRoute();
    if (route && ids.length > 1) L.polyline(ids.map(function (k) { return [P[k][1], P[k][2]]; }), { color: '#2563eb', weight: 3, dashArray: '6 7', interactive: false }).addTo(layer);
    var go = function (k) { if (cards[k].hidden) { long = true; draw(); } cards[k].scrollIntoView({ block: 'center', behavior: 'smooth' }); };
    ids.forEach(function (k, i) {
      var m = L.marker([P[k][1], P[k][2]], { title: P[k][0], alt: P[k][0], icon: L.divIcon({ className: 'vg-pin' + (mine.indexOf(k) !== -1 ? ' mine' : ''), html: route ? String(i + 1) : '' }) }).addTo(layer);
      var a = document.createElement('a'); a.href = '#p-' + k; a.textContent = P[k][0];
      a.onclick = function (e) { e.preventDefault(); go(k); };
      m.bindPopup(a).on('click', function () {
        Object.keys(cards).forEach(function (c) { cards[c].classList.toggle('on', c === k); });
        if (wide.matches) go(k);
      });
    });
    if (fit) map.fitBounds(ids.map(function (k) { return [P[k][1], P[k][2]]; }), { padding: [36, 36], maxZoom: 15 });
  }
  $('#vg-map-btn').onclick = function () { if (wrap.hidden) openMap(); else closeMap(); };
  if ('IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; }) && wide.matches) { io.disconnect(); openMap(); } }, { rootMargin: '500px' });
    io.observe($('#sights'));
  }

  // Walks: one map, moved into the walk on show
  var WALKS = JSON.parse($('#vg-walks').textContent), wbox = $('#vg-wmap'), wmap = null, wlayer = null, walk = null, near = false;
  function drawWalk() {
    if (!near || !walk) return;
    var panel = $('#walk-' + walk);
    $('.vg-wgrid', panel).appendChild(wbox); wbox.hidden = false;
    leaflet().then(function () {
      if (!wmap) {
        wmap = L.map(wbox, { scrollWheelZoom: false, dragging: !L.Browser.mobile });   // on phones one finger scrolls the page, two zoom the map
        tiles(wmap); wlayer = L.layerGroup().addTo(wmap);
      }
      var w = WALKS[walk], li = all('.vg-wstops > li', $('#walk-' + walk));
      wmap.invalidateSize(); wlayer.clearLayers();
      li.forEach(function (el) { el.classList.remove('on'); });
      var road = L.polyline(w.line.length ? w.line : w.stops.map(function (s) { return [s[1], s[2]]; }), { color: '#2563eb', weight: 5, opacity: .85, interactive: false }).addTo(wlayer);
      if (w.more.length) L.polyline(w.more, { color: '#2563eb', weight: 4, dashArray: '2 9', interactive: false }).addTo(wlayer);
      w.stops.forEach(function (s, i) {
        var pop = document.createElement('strong'); pop.textContent = (i + 1) + '. ' + s[0];
        L.marker([s[1], s[2]], { title: s[0], alt: s[0], icon: L.divIcon({ className: 'vg-pin', html: String(i + 1) }) }).addTo(wlayer).bindPopup(pop).on('click', function () {
          li.forEach(function (el, k) { el.classList.toggle('on', k === i); });
          if (wide.matches) li[i].scrollIntoView({ block: 'center', behavior: 'smooth' });
        });
      });
      wmap.fitBounds(w.more.length ? road.getBounds().extend(w.more) : road.getBounds(), { padding: [30, 30] });
    }).catch(function () { wbox.hidden = true; });
  }
  tabset('walk', function (id) { walk = id; drawWalk(); });
  if ('IntersectionObserver' in window) {
    var wio = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { wio.disconnect(); near = true; drawWalk(); } }, { rootMargin: '400px' });
    wio.observe($('#walks'));
  }

  $('#vg-bar').hidden = false;
  $('#vg-bar').addEventListener('click', function (e) { var b = e.target.closest('[data-tag]'); if (b) set(b.dataset.tag); });
  $('#vg-places').addEventListener('click', function (e) {
    var b = e.target.closest('.vg-heart'); if (!b) return;
    var k = b.closest('.vg-place').dataset.id, at = mine.indexOf(k);
    if (at === -1) mine.push(k); else mine.splice(at, 1);
    write();
    if (view === 'mine') draw(); else { hearts(); pins(shown(), false); }
  });
  all('[data-show]').forEach(function (b) {
    b.hidden = false;
    b.onclick = function () { set('plan:' + b.dataset.show); openMap(); $('#sights').scrollIntoView({ behavior: 'smooth' }); };
  });
  addEventListener('storage', function (e) { if (e.key === KEY) { mine = read(); draw(); } });
  draw();
  if (view === 'shared') $('#sights').scrollIntoView();
})();
</script>"""
