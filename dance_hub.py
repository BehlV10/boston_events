"""/edm/: every dance party on the calendar, any sound, on one page. The Boston copy of nyc_events' dance_hub.py
(/dance-parties/ there): same list, map, month view and filters, so a change to one belongs in the other.

What a dancer needs that the shared guide layout (comedy_hub.py) doesn't show:
  - start and end times, grouped by the night a party belongs to (12:30 AM Saturday is Friday night)
  - late nights in a section of their own: doors at 11 PM or later, or open past the 2 AM closing time
  - genre, age limit, dress code, price and promoter
  - the whole month at a glance, and a map of whatever the filters leave

dance_parties.py decides what is on the page and reads the details; render_body() draws it for template.render_hub_page.
"""
import hashlib
import json
import re
from datetime import date, datetime, timedelta
from html import escape

import comedy_hub
import dance_parties
import event_panel
from scrapers import EASTERN

CARD_LIMIT = 2000
FIRST_NIGHTS, FIRST_MAX = 2, 160   # what the HTML itself carries; the rest is DATA_FILE
DATA_FILE, PANEL_FILE = comedy_hub.DATA_FILE, comedy_hub.PANEL_FILE   # the names server.py writes out
NIGHT_ENDS = 5             # a start before 5 AM belongs to the night before
LATE_SHOWN = 5             # late nights listed before a date is picked

# --- Genres --------------------------------------------------------------------------------------------------
# (key, label, pattern). A party can have several. Read from the genres the source gives (RA), then the title and text.
GENRES = (
    ("house", "House", r"\b(?:(?:deep|tech|afro|acid|soulful|organic|progressive|prog|disco|chicago|latin|funky|jackin'?|melodic|minimal|micro|piano|classic|bass|g)[- ]?house|house (?:music|set|dj|classics|party series|(?:&|and|,|/) (?:techno|disco|garage|tech))|(?:techno|disco|garage)(?:,? (?:&|and) |, |/)house|minimal / deep tech|deep tech|house)\b"),
    ("techno", "Techno", r"\b(?:techno|ebm|industrial|hardgroove|hard ?dance|hard techno|gabber|hardcore techno)\b"),
    ("disco", "Disco & funk", r"\b(?:disco|italo|boogie|funk|motown|soul (?:night|party|45s)|nu[- ]?disco|studio 54)\b"),
    ("bass", "Bass, D&B & garage", r"\b(?:drum ?(?:&|and|n|'n'?) ?bass|dnb|d&b|d'n'b|dubstep|riddim|breakbeats?|breaks|jungle|bass music|uk garage|ukg|2-step|speed garage|footwork|juke|bassline|halftime|trap edm|hybrid trap)\b"),
    ("edm", "EDM & trance", r"\b(?:edm|trance|big room|hardstyle|electro house|future rave|psytrance|psy|eurodance|happy hardcore|festival (?:house|trap)|mainstage)\b"),
    ("latin", "Reggaeton & Latin", r"\b(?:reggaet[oó]n\w*|perreo|dembow|neoperreo|latin\w*|cumbia\w*|guaracha|merengue|baile funk|funk carioca|brazilian|samba|colombian\w?|venezuela\w*|dominican\w*|bad bunny|rumbat[oó]n|vallenato|mexican\w?|corridos?)\b"),
    ("afro", "Afrobeats & amapiano", r"\b(?:afro ?(?:beats?|pop|fusion|swing|tech)|amapiano|gqom|kuduro|azonto|naija|3-step)\b"),
    ("caribbean", "Soca, dancehall & reggae", r"\b(?:soca|dancehall|reggae|kompa|konpa|zouk|bashment|caribbean|calypso|fete|jouvert|j'ouvert|dub)\b"),
    ("hiphop", "Hip-hop & R&B", r"\b(?:hip[- ]?hop|r ?(?:&|'?n'?) ?b|rnb|rap|trap|drill|new jack swing|jersey club|baltimore club|ghettotech)\b"),
    ("asian", "K-pop, Bollywood & city pop", r"\b(?:k-?pop|j-?pop|city pop|c-?pop|mandopop|anime rave|bollywood|bhangra|desi|punjabi|tamil|persian|arabic|habibi)\b"),
    ("pop", "Pop, 2000s & themes", r"\b(?:pop (?:night|party|hits|dance|punk party)|(?:19)?[789]0'?s|(?:20)?[01]0'?s|2010s|y2k|throwbacks?|top 40|millennial|taylor(?:'s| swift)?|gaga|beyonc[eé]|madonna|britney|charli|brat|one direction|1d|abba|glee|broadway rave|disney|decades?|club 90s|singalong rave)\b"),
    ("emo", "Emo, indie & rock", r"\b(?:emo|pop[- ]?punk|indie (?:sleaze|dance|night|disco)|new wave|post[- ]?punk|britpop|rock ?(?:&|n|and|'n') ?roll dance|shoegaze dj|metal night)\b"),
    ("goth", "Goth & darkwave", r"\b(?:goth\w*|dark ?wave|cold ?wave|synthicide|dark disco|minimal wave)\b"),
    ("social", "Salsa, swing & line dance", r"\b(?:salsa|bachata|kizomba|swing danc\w*|lindy|line danc\w*|two[- ]?step\w*|country (?:swing|dance|night)|honky[- ]?tonk|contra danc\w*|tango|milonga|ballroom|hustle)\b"),
)
_GENRES = [(k, lbl, re.compile(rx, re.I)) for k, lbl, rx in GENRES]
GENRE_KEYS = [k for k, _l, _r in GENRES]
_NOT_HOUSE = re.compile(r"(?i)\b(?:house of (?:yes|\w+)|(?:open|opera|play|mai|full|coffee|town|ware|court|brick|\w+'s) ?house|house (?:party|show|band|rules|lights)|haus)\b")
_NOT_GENRE = re.compile(r"(?i)\b(?:industrial (?:building|space|park)|jungle (?:bird|room)|rap(?:id|ture)|la (?:latina)|dub(?:lin| step)|pop[- ]?ups?)\b")


def genres_of(e):
    """Genre keys, the source's own genres first. [] when nothing says."""
    own = e.get("music_tags") or []
    own = " / ".join(own) if isinstance(own, (list, tuple)) else str(own)
    title = e.get("name") or ""
    text = f"{title} . {(e.get('description') or e.get('about') or '')[:500]}"
    text = _NOT_GENRE.sub(" ", _NOT_HOUSE.sub(" ", text))
    out = [k for k, _l, rx in _GENRES if own and rx.search(own)]
    head = _NOT_GENRE.sub(" ", _NOT_HOUSE.sub(" ", title))
    for src in (head, text):
        out += [k for k, _l, rx in _GENRES if k not in out and rx.search(src)]
    if "disco" in out and "techno" not in out and "latin" in out and not re.search(r"(?i)disco|boogie", own + head):
        out.remove("disco")   # "baile funk"
    return out[:4]


# --- Details ---------------------------------------------------------------------------------------------------
def night_of(start):
    """The date of the night out: before 5 AM is still the evening before."""
    return start.date() - timedelta(days=1) if start.hour < NIGHT_ENDS else start.date()


def clock(t):
    h = t.hour % 12 or 12
    return f"{h}{f':{t.minute:02d}' if t.minute else ''} {'AM' if t.hour < 12 else 'PM'}"


def _price(e, free):
    if free:
        return "Free"
    p = re.sub(r"\s+", " ", str(e.get("price") or "")).strip()
    p = re.sub(r"(\$\d+)\.00\b", r"\1", p)
    return p if len(p) <= 34 and re.search(r"\d|free|cover", p, re.I) else ""


def _venue_key(v):
    v = re.sub(r"\s*\((?:boston|cambridge|somerville|allston|everett|ma)\b[^)]*\)\s*$", "", (v or "").lower())
    v = re.sub(r"\b(?:the|boston|cambridge|ma|club|lounge|nightclub|rooftop)\b|[^a-z0-9]+", " ", comedy_hub._fold(v))
    return " ".join(v.split()) or (v or "").strip()


def _title_words(t):
    return set(re.findall(r"[a-z0-9]{3,}", comedy_hub._fold(t))) - {"the", "and", "with", "party", "night", "presents", "boston", "dance", "live", "memoire", "grand"}


def _placeholder(e):
    """A house listing we keep by hand ("Techno & House Sessions"), linked to a front page: a stand-in for the real night."""
    return bool(re.fullmatch(r"https?://[^/]+/?(?:(?:index\.\w+|events?|calendar|shows?|tickets|upcoming|whats-on)/?)?", (e.get("url") or ""))) and not e.get("end")


def one_per_party(events):
    """Drop a second copy of one party (same night and room, matching titles), and our own stand-in listing for a room
    whose real night is on the page."""
    by = {}
    for e in events:
        by.setdefault((night_of(e["_time"]), _venue_key(e.get("venue"))), []).append(e)
    drop = set()
    for group in by.values():
        if len(group) < 2:
            continue
        real = [e for e in group if not _placeholder(e)]
        if real:
            drop.update(id(e) for e in group if _placeholder(e))
        for i, a in enumerate(real):
            for b in real[i + 1:]:
                if id(a) in drop or id(b) in drop or abs(a["_time"] - b["_time"]) > timedelta(hours=2.5):
                    continue
                wa, wb = _title_words(a.get("name") or ""), _title_words(b.get("name") or "")
                if wa and wb and len(wa & wb) >= max(1, 0.75 * min(len(wa), len(wb))) and (len(wa & wb) > 1 or wa == wb):
                    keep, other = (a, b) if len([k for k in a if a[k]]) >= len([k for k in b if b[k]]) else (b, a)
                    for k in ("end", "price", "promoter", "music_tags", "age", "image", "description"):
                        if not keep.get(k) and other.get(k) and (k != "end" or keep["_time"] == other["_time"]):
                            keep[k] = other[k]
                    drop.add(id(other))
    return [e for e in events if id(e) not in drop]


# --- The page ------------------------------------------------------------------------------------------------
def rows_of(events, city_of, is_free_fn, limit=CARD_LIMIT):
    from template import _event_stable_id, _get_event_highlight, _load_highlights, is_lgbtq_event
    from venues_geo import resolve_event_geo
    highlights = _load_highlights()
    rows = []
    for e in events[:limit]:
        start = e.get("_time")
        if not isinstance(start, datetime):
            continue
        geo = resolve_event_geo(e) or {}
        venue = comedy_hub._clean_venue(e, "Venue to be announced")
        unknown = bool(e.get("_time_unknown") or (start.hour, start.minute) == (0, 0))
        end = None if unknown else dance_parties.end_of(e)
        free = bool(is_free_fn(e))
        borough = city_of(e)
        lat, lng = geo.get("lat"), geo.get("lng")
        hood = (geo.get("neighborhood") or "").strip()
        hl = _get_event_highlight(e, highlights)
        title = (e.get("title") or e.get("name") or "").strip()
        rows.append({
            "title": title, "url": (e.get("url") or "").strip(), "venue": venue,
            "vpage": f"../venues/{e['_venue_slug']}/" if e.get("_venue_slug") else "",
            "area": "" if hood.lower().startswith("citywide") else hood,
            "borough": borough if borough in comedy_hub.BOROUGH_ORDER else "other",
            "night": night_of(start) if not unknown else start.date(), "start": start, "end": end, "unknown": unknown,
            "late": dance_parties.is_late(e), "id": _event_stable_id(e)[3:],
            "genres": genres_of(e), "price": _price(e, free), "free": free,
            "soldout": bool(e.get("sold_out") or "sold out" in title.lower()),
            "age": dance_parties.age_of(e), "dress": dance_parties.dress_of(e), "rule": dance_parties.room_rule(venue),
            "queer": bool(is_lgbtq_event(e)), "promoter": dance_parties.promoter_of(e),
            "desc": comedy_hub._trim(e.get("description") or "", 200), "pick": bool(hl and not hl.get("auto")),
            "big": comedy_hub._is_major_theater(venue, comedy_hub.BOSTON_EDM_BIG_ROOMS), "image": bool(e.get("image")),
            "page": e.get("_page_slug") or "", "share_page": bool(e.get("_share_page")),
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })
    rows.sort(key=lambda r: (r["night"], r["unknown"], r["start"], r["title"].lower()))
    return rows


def payload_of(rows, today):
    venues, vidx, pages, out = [], {}, {}, []
    for r in rows:
        key = r["venue"].lower()
        if key not in vidx:
            vidx[key] = len(venues)
            venues.append({"n": r["venue"], "a": r["area"], "b": comedy_hub.BOROUGH_ORDER.index(r["borough"])})
        v = venues[vidx[key]]
        if "la" not in v and r["lat"] is not None:
            v["la"], v["lo"] = r["lat"], r["lng"]
        if r["vpage"]:
            v["p"] = r["vpage"]
        if r["rule"] is not None:
            v["r"] = r["rule"]
        s = {"t": r["title"], "u": r["url"], "v": vidx[key], "n": r["night"].isoformat(),
             "id": r["id"], "g": [GENRE_KEYS.index(g) for g in r["genres"]]}
        if not r["unknown"]:
            s["e"], s["tm"] = int(r["start"].timestamp()), clock(r["start"])
        if r["end"]:
            s["x"], s["te"] = int(r["end"].timestamp()), clock(r["end"])
        for k, val in (("p", r["price"]), ("d", r["desc"]), ("pr", r["promoter"]), ("dr", r["dress"])):
            if val:
                s[k] = val
        if r["age"] is not None:
            s["a"] = r["age"]
        if r["page"]:
            s["pg"] = pages.setdefault(r["page"], len(pages))
            if r["share_page"]:
                s["sp"] = 1
        w = 3 * r["pick"] + 2 * r["big"] + r["image"]
        if w:
            s["w"] = w
        for k, on in (("f", r["free"]), ("so", r["soldout"]), ("q", r["queer"]), ("k", r["pick"]), ("i", r["image"]), ("l", r["late"])):
            if on:
                s[k] = 1
        out.append(s)
    return {"today": today.isoformat(), "genres": [[k, lbl] for k, lbl, _r in GENRES],
            "boros": [re.sub(r"^\W+", "", comedy_hub.BOROUGH_DISPLAY[b]) for b in comedy_hub.BOROUGH_ORDER],
            "rules": [[r["rule"], r["url"]] for _rx, r in dance_parties.ROOMS], "venues": venues, "pages": list(pages), "shows": out}


def _h(s):
    return escape(str(s if s is not None else ""), quote=True)


def _calendar_day(s):
    """The day the main calendar files it under: its My Schedule star must be the same one there."""
    return datetime.fromtimestamp(s["e"], EASTERN).date().isoformat() if s.get("e") else s["n"]


def _dress(text):
    return "No dress code" if text == "none" else f"Dress code: {text}"


def row_html(s, data, i):
    """One party. rowHtml() in JS draws the same thing: change both."""
    v = data["venues"][s["v"]]
    when = f'<b>{_h(s.get("tm") or "Time TBA")}</b>' + (f'<span>to {_h(s["te"])}</span>' if s.get("te") else "")
    title = f'<a href="{_h(s["u"])}" target="_blank" rel="noopener">{_h(s["t"])}</a>' if s["u"] else _h(s["t"])
    where = f'<button type="button" class="dp-venue" data-venue="{s["v"]}">{_h(v["n"])}</button>' + (f' · {_h(v["a"])}' if v["a"] else "")
    tags = "".join(f'<li>{_h(data["genres"][g][1])}</li>' for g in s["g"])
    if s.get("q"):
        tags += "<li>LGBTQ+</li>"
    if "a" in s:
        tags += f'<li>{"All ages" if s["a"] == 0 else str(s["a"]) + "+"}</li>'
    if s.get("l"):
        tags += '<li class="dp-late">Late night</li>'
    if s.get("dr"):
        tags += f'<li>{_h(_dress(s["dr"]))}</li>'
    price = '<span class="dp-price dp-out">Sold out</span>' if s.get("so") else (
        f'<span class="dp-price{" dp-free" if s.get("f") else ""}">{_h(s["p"])}</span>' if s.get("p") else "")
    by = f'<p class="dp-by">Presented by {_h(s["pr"])}</p>' if s.get("pr") else ""
    return (f'<article class="dp-row" data-i="{i}"><p class="dp-time">{when}</p><div class="dp-main"><h4>{title}</h4>'
            f'<p class="dp-where">{where}</p>{by}{f"<ul class=dp-tags>{tags}</ul>" if tags else ""}</div>'
            f'<div class="dp-side">{price}{comedy_hub.star_html(s["t"], s.get("e"), v["n"], s["u"], _calendar_day(s), "ev_" + s["id"])}</div></article>')


def _night_label(d):
    return f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"


def first_html(data):
    """The first nights, for readers and search engines without the script."""
    out, nights, n = [], [], 0
    for i, s in enumerate(data["shows"]):
        if s["n"] < data["today"]:
            continue
        if s["n"] not in nights:
            if len(nights) == FIRST_NIGHTS or n >= FIRST_MAX:
                break
            nights.append(s["n"])
            out.append(f'<h3 class="dp-night">{_h(_night_label(date.fromisoformat(s["n"])))}</h3>')
        if n < FIRST_MAX:
            out.append(row_html(s, data, i))
            n += 1
    return "".join(out) or '<p class="dp-empty">No dance parties listed right now. Check back after the next update.</p>', n


def faq_html():
    rules = "".join(f'<li><a href="{_h(r["url"])}" target="_blank" rel="noopener">{_h(r["name"])}</a>: {_h(r["rule"])}</li>' for _rx, r in dance_parties.ROOMS)
    return ('<section class="dp-notes"><h2>What to wear and who gets in</h2>'
            f'<p>These rooms publish their own door rules. The names link to them, and a night\'s own age or dress code comes first.</p><ul>{rules}</ul>'
            '<h2>How this list is made</h2><p>Listings come from the clubs\' own calendars, Resident Advisor, DICE, Posh, Eventbrite, Ticketmaster and '
            'other ticket sellers, with 19hz filling the gaps, and are read again every day. A party that starts after midnight is listed under the night before. '
            'No end time means the source didn\'t give one. Missing a party? Use the Add Event button on <a href="../">the main calendar</a>.</p></section>')


def render_body(events, city_of, is_free_fn, files_out=None, limit=CARD_LIMIT):
    """(hero, filters, body) for template.render_hub_page."""
    today = night_of(datetime.now(EASTERN))   # at 1 AM, tonight is still on
    rows = rows_of(one_per_party(events), city_of, is_free_fn, limit)
    data = payload_of(rows, today)
    parties = data["shows"]
    feat_html, _n = _featured(events)
    late = sum(1 for r in rows if r["late"])
    hero = ('<section class="ch-hero"><div class="ch-hero-inner"><div class="ch-hero-top"><h1>Boston Dance Parties &amp; DJ Nights</h1>'
            '<p class="ch-sub">Every club night, rave, day party and Latin or goth night we can find in and around Boston, on one list and one map.</p>'
            f'<div class="ch-stats"><span><strong>{len(parties):,}</strong> parties</span><span><strong>{len(data["venues"]):,}</strong> venues</span>'
            f'<span><strong>{late:,}</strong> late nights</span></div></div>{feat_html}</div></section>')
    counts = {}
    for s in parties:
        for g in s["g"]:
            counts[g] = counts.get(g, 0) + 1
    genre_opts = "".join(f'<button type="button" class="ch-qk" data-genre="{i}" aria-pressed="false">{_h(lbl)} <small>{counts[i]:,}</small></button>'
                         for i, (_k, lbl, _r) in enumerate(GENRES) if counts.get(i))
    boro_count = {}
    for r in rows:
        boro_count[r["borough"]] = boro_count.get(r["borough"], 0) + 1
    boros = "".join(f'<option value="{i}">{_h(data["boros"][i])} ({boro_count[b]:,})</option>'
                    for i, b in enumerate(comedy_hub.BOROUGH_ORDER) if boro_count.get(b))
    when = "".join(f'<button type="button" class="ch-qk" data-when="{k}" aria-pressed="{str(k == "all").lower()}">{lbl}</button>' for k, lbl in (
        ("all", "All dates"), ("today", "Tonight"), ("tomorrow", "Tomorrow"), ("weekend", "This weekend"), ("week", "Next 7 days")))
    flags = "".join(f'<button type="button" class="ch-qk" data-flag="{k}" aria-pressed="false">{lbl}</button>' for k, lbl in (
        ("free", "Free"), ("late", "Late night"), ("day", "Starts before 6 PM"),
        ("young", "Under 21 OK"), ("queer", "LGBTQ+")))
    filters = (
        '<div class="dp-bar" id="dp-bar"><div class="dp-views" role="group" aria-label="View">'
        '<button type="button" data-view="list" aria-pressed="true">List</button><button type="button" data-view="map" aria-pressed="false">Map</button>'
        '<button type="button" data-view="month" aria-pressed="false">Month</button></div>'
        f'<div class="dp-chips" role="group" aria-label="Date">{when}</div>'
        '<div class="dp-fields"><input type="search" id="dp-q" class="ch-input" placeholder="DJs, parties, venues…" aria-label="Search parties" autocomplete="off">'
        f'<select id="dp-boro" class="ch-select" aria-label="City"><option value="">All cities</option>{boros}</select></div>'
        f'<div class="dp-chips" role="group" aria-label="Genre">{genre_opts}</div>'
        f'<div class="dp-chips" role="group" aria-label="More filters">{flags}</div></div>')
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    panel_js = event_panel.script()
    sha = lambda t: hashlib.sha1(t.encode("utf-8")).hexdigest()[:10]  # noqa: E731
    if files_out is not None:
        files_out[DATA_FILE], files_out[PANEL_FILE] = data_json, panel_js
        src, tail = f' data-src="{DATA_FILE}?v={sha(data_json)}"', f'<script src="{PANEL_FILE}?v={sha(panel_js)}" defer></script>'
    else:
        inline = data_json.replace("</", "<\\/")
        src, tail = "", f'<script id="dp-data" type="application/json">{inline}</script><script>{panel_js}</script>'
    first, shown = first_html(data)
    body = (f'<div class="dp-layout" id="dp" data-view="list" data-today="{today.isoformat()}"{src}>'
            '<div class="dp-list-col">'
            f'<div class="dp-head"><p id="dp-count" role="status">{len(parties):,} parties</p><p class="dp-head-acts">'
            '<button type="button" class="dp-link" id="dp-reset" hidden>Clear filters</button>'
            '<button type="button" class="dp-link" id="dp-copy">Copy this list</button></p></div>'
            '<section id="dp-late" class="dp-morning" hidden></section>'
            f'<div id="dp-list">{first}</div>'
            f'<p class="dp-more"><button type="button" class="ch-more-btn" id="dp-more"{"" if shown < len(parties) else " hidden"}>Show more nights</button></p></div>'
            '<div class="dp-month-col"><div id="dp-month"></div></div>'
            '<aside class="dp-map-col"><div id="dp-map" aria-label="Map of dance parties"></div><p class="dp-map-note" id="dp-map-note"></p></aside></div>'
            f'{faq_html()}{tail}')
    return hero, filters, body


def _featured(events):
    """The "Upcoming Big Shows" row, by comedy_hub's edm rules."""
    from template import _get_event_highlight, _load_highlights
    prof = comedy_hub._profile("edm")
    prof["feat_fetch"], prof["img_by_title"] = comedy_hub.FETCH_FEATURED_IMAGES, {}
    for e in events:
        k, img = comedy_hub._feat_key(e.get("name")), e.get("image")
        if isinstance(img, str) and img.startswith("http") and len(k) >= 5:
            prof["img_by_title"].setdefault(k, img)
    hl, keys = _load_highlights(), {k for k, _l, _e in prof["styles"]}
    last = (datetime.now(EASTERN).date() + timedelta(days=prof["feat_days"])).isoformat()
    rows = [r for r in (comedy_hub._feat_row(e, prof, lambda x: _get_event_highlight(x, hl), keys) for e in events) if r and r["date"] <= last]
    cards, n = comedy_hub._build_featured_cards(rows, prof)
    if not n:
        return "", 0
    return (f'<div class="ch-carousel-head"><span class="ch-eyebrow">{prof["eyebrow"]}</span><div class="ch-arrows">'
            '<button type="button" class="ch-arrow" id="ch-prev" aria-label="Scroll left">‹</button>'
            '<button type="button" class="ch-arrow" id="ch-next" aria-label="Scroll right">›</button></div></div>'
            f'<div class="ch-carousel" id="ch-carousel">{cards}</div>'), n


HEAD = comedy_hub.COMEDY_HEAD
CSS = comedy_hub.COMEDY_CSS + """
body.ch-edm { --c-red:#a21caf; --c-red-hover:#86198f; --c-accent-rgb:192,38,211; --dp-link:#e879f9; }
[data-theme="light"] body.ch-edm { --dp-link:#a21caf; }
.ch-edm .ch-hero { background:radial-gradient(ellipse 70% 90% at 50% 0%, rgba(192,38,211,.30) 0%, rgba(6,182,212,.12) 45%, #080a14 100%); }
.dp-bar, .dp-layout, .dp-notes { max-width:1320px; margin:0 auto; padding:0 20px; }
.dp-bar { padding-top:18px; display:grid; gap:10px; }
.dp-views { display:grid; grid-template-columns:repeat(3,1fr); border:1px solid var(--c-border); border-radius:10px; overflow:hidden; max-width:420px; }
.dp-views button { min-height:44px; border:0; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
.dp-views button + button { border-left:1px solid var(--c-border); }
.dp-views button[aria-pressed="true"] { background:var(--c-red); color:#fff; }
.dp-chips { display:flex; gap:6px; overflow-x:auto; scrollbar-width:none; padding-bottom:2px; }
.dp-chips::-webkit-scrollbar { display:none; }
.dp-chips small { font-size:11.5px; font-weight:500; color:var(--c-muted); }
.dp-chips [aria-pressed="true"] small { color:inherit; }
.dp-fields { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,220px); gap:8px; max-width:640px; }
.dp-fields .ch-input, .dp-fields .ch-select { min-height:42px; background:var(--c-surface); }
.dp-layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(320px,40%); gap:24px; margin-top:16px; align-items:start; }
.dp-map-col { position:sticky; top:12px; }
#dp-map { height:calc(100vh - 70px); min-height:380px; border-radius:12px; border:1px solid var(--c-border); background:var(--c-surface-2); isolation:isolate; }
html:not([data-theme="light"]) #dp-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg) brightness(.95); }
.dp-map-note { margin:6px 0 0; font-size:12.5px; color:var(--c-muted); }
.dp-month-col { display:none; }
.dp-layout[data-view="month"] .dp-month-col { display:block; }
.dp-layout[data-view="month"] .dp-list-col { display:none; }
.dp-head { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
.dp-head p { margin:0; font-size:14px; font-weight:600; color:var(--c-muted); }
.dp-link { border:0; background:none; padding:8px 0 8px 14px; font:inherit; font-size:13.5px; font-weight:600; color:var(--dp-link); cursor:pointer; text-decoration:underline; text-underline-offset:3px; }
.dp-night { font-family:'Fredoka',system-ui,sans-serif; font-size:20px; font-weight:700; margin:26px 0 0; padding-bottom:8px; border-bottom:2px solid var(--c-border); color:var(--c-fg); }
.dp-night small { white-space:nowrap; font:500 13.5px/1 system-ui,sans-serif; color:var(--c-muted); }
#dp-list > .dp-night:first-child { margin-top:14px; }
.dp-row { display:grid; grid-template-columns:78px minmax(0,1fr) auto; gap:4px 14px; padding:13px 0; border-bottom:1px solid var(--c-border); cursor:pointer; }
.dp-row:hover h4 a { color:var(--dp-link); }
.dp-time { margin:1px 0 0; font-size:14px; line-height:1.35; font-variant-numeric:tabular-nums; }
.dp-time b { display:block; color:var(--c-fg); }
.dp-time span { color:var(--c-muted); font-size:13px; }
.dp-row h4 { margin:0; font-size:16px; font-weight:700; line-height:1.3; overflow-wrap:anywhere; }
.dp-row h4 a { color:var(--c-fg); text-decoration:none; }
.dp-where, .dp-by { margin:2px 0 0; font-size:13.5px; line-height:1.45; color:var(--c-muted); }
.dp-venue { border:0; background:none; padding:0; font:inherit; font-weight:600; color:var(--c-fg); cursor:pointer; text-align:left; }
.dp-venue:hover { color:var(--dp-link); text-decoration:underline; }
.dp-tags { list-style:none; display:flex; flex-wrap:wrap; gap:3px 10px; margin:5px 0 0; padding:0; font-size:12.5px; color:var(--c-muted); }
.dp-tags li:not(:last-child)::after { content:"·"; margin-left:10px; }
.dp-tags .dp-late { color:var(--c-amber-text); font-weight:600; }
.dp-tags a { color:var(--dp-link); font-weight:600; text-underline-offset:2px; }
.dp-side { display:flex; flex-direction:column; align-items:flex-end; gap:4px; max-width:130px; text-align:right; }
.dp-price { font-size:13.5px; font-weight:700; color:var(--c-fg); }
.dp-price.dp-free { color:#10b981; }
[data-theme="light"] .dp-price.dp-free { color:#047857; }
.dp-price.dp-out { color:var(--c-muted); }
.dp-side .ev-star { width:36px; height:36px; font-size:18px; border:0; background:none; }
.dp-morning { margin:14px 0 4px; padding:14px 16px 6px; border:1px solid rgba(245,158,11,.38); border-radius:12px; background:rgba(245,158,11,.07); }
.dp-morning h2 { margin:0; font-size:17px; color:var(--c-fg); }
.dp-morning > p { margin:2px 0 6px; font-size:13.5px; color:var(--c-muted); }
.dp-morning ul { list-style:none; margin:0; padding:0; }
.dp-morning li { display:grid; grid-template-columns:104px minmax(0,1fr); gap:10px; padding:7px 0; font-size:14px; border-top:1px solid var(--c-border); }
.dp-morning li:first-child { border-top:0; }
.dp-morning li button { border:0; background:none; padding:0; font:inherit; font-weight:600; color:var(--c-fg); text-align:left; cursor:pointer; overflow-wrap:anywhere; }
.dp-morning li button:hover { color:var(--dp-link); }
.dp-morning li span { display:block; color:var(--c-muted); font-size:13px; }
.dp-morning li b { font-variant-numeric:tabular-nums; }
.dp-more { text-align:center; margin:20px 0 0; }
.dp-empty { padding:26px 0; color:var(--c-muted); }
.dp-cal-h { margin:0 0 10px; font-family:'Fredoka',system-ui,sans-serif; font-size:20px; }
.dp-cal { display:grid; grid-template-columns:repeat(7,minmax(0,1fr)); gap:6px; }
.dp-cal > span { font-size:12px; font-weight:700; color:var(--c-muted); padding:0 2px; }
.dp-cal button { min-height:104px; display:flex; flex-direction:column; gap:3px; align-items:stretch; text-align:left; padding:8px; border:1px solid var(--c-border); border-radius:10px;
  background:color-mix(in srgb, var(--c-red) calc(var(--h) * 1%), var(--c-surface)); color:var(--c-fg); font:inherit; cursor:pointer; overflow:hidden; }
.dp-cal button:hover, .dp-cal button:focus-visible { border-color:var(--dp-link); }
.dp-cal button[disabled] { opacity:.38; cursor:default; }
.dp-cal b { font-size:14px; }
.dp-cal i { font-style:normal; font-size:12px; font-weight:600; }
.dp-cal em { font-style:normal; font-size:11.5px; line-height:1.3; color:var(--c-muted); display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.dp-pin { background:#a21caf; color:#fff; font-weight:800; font-size:11.5px; border:2px solid #fff; border-radius:50%; box-shadow:0 2px 6px rgba(0,0,0,.4); display:flex; align-items:center; justify-content:center; }
.dp-pop { max-height:240px; overflow-y:auto; font-size:13px; }
.dp-pop strong { font-size:14px; }
.dp-pop ul { list-style:none; margin:6px 0; padding:0; }
.dp-pop li { padding:5px 0; border-top:1px solid #e2e8f0; }
.dp-pop button { border:0; background:none; padding:0; font:inherit; font-weight:600; color:#86198f; cursor:pointer; text-align:left; }
.dp-notes { margin-top:44px; color:var(--c-muted); font-size:14.5px; line-height:1.6; }
.dp-notes h2 { font-size:18px; color:var(--c-fg); margin:24px 0 6px; }
.dp-notes ul { padding-left:20px; }
.dp-notes a { color:var(--dp-link); }
.dp-notes > * { max-width:760px; }
.dp-notes ~ .hub-more-guides { max-width:1320px; margin:40px auto 0; padding:24px 20px 0; }
@media (max-width:900px) {
  .dp-bar, .dp-layout, .dp-notes { padding-left:14px; padding-right:14px; }
  .dp-views { max-width:none; }
  .dp-layout { grid-template-columns:minmax(0,1fr); }
  .dp-map-col { display:none; position:static; }
  .dp-layout[data-view="map"] .dp-map-col { display:block; }
  .dp-layout[data-view="map"] .dp-list-col { display:none; }
  #dp-map { height:72vh; }
  .dp-row { grid-template-columns:64px minmax(0,1fr) auto; column-gap:10px; }
  .dp-side { max-width:88px; }
  .dp-side .ev-star { width:44px; height:44px; margin-right:-8px; }
  .dp-cal { gap:4px; }
  .dp-cal button { min-height:58px; padding:6px; align-items:center; text-align:center; }
  .dp-cal em, .dp-cal i span { display:none; }
}
@media (min-width:901px) { .dp-views [data-view="map"] { display:none; } .dp-views { grid-template-columns:repeat(2,1fr); max-width:280px; } }
"""

JS = r"""<script>
(function () {
  var root = document.getElementById('dp');
  if (!root) return;
  var $ = function (id) { return document.getElementById(id); }, all = function (q, r) { return [].slice.call((r || document).querySelectorAll(q)); };
  var TZ = 'America/New_York', listEl = $('dp-list'), D = null, P = [], V = [], shown = [], nightsOut = 2, LATE_SHOWN = __LATE__;
  var st = { when: 'all', q: '', boro: '', genres: [], flags: {}, venue: null };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };

  // --- days: a night runs to 5 AM, so at 2 AM on Saturday "tonight" is still Friday ---
  function isoAt(ms) { return new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date(ms)); }
  function addDays(iso, n) { var d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
  function fmtDay(iso, o) { o.timeZone = 'UTC'; return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', o); }
  var now = Date.now(), tonight = isoAt(now - 5 * 3600e3), wd = new Date(tonight + 'T12:00:00Z').getUTCDay();
  var fri = addDays(tonight, wd === 0 ? -2 : wd === 6 ? -1 : 5 - wd), sun = addDays(fri, 2);
  function over(s) { return s.x ? s.x * 1000 < now : s.e ? (s.e + 6 * 3600) * 1000 < now : s.n < tonight; }
  function longDay(iso) { return fmtDay(iso, { weekday: 'long', month: 'long', day: 'numeric' }); }

  // --- filters ---
  function inWhen(n) {
    if (st.when.length === 10) return n === st.when;
    return st.when === 'today' ? n === tonight : st.when === 'tomorrow' ? n === addDays(tonight, 1)
      : st.when === 'weekend' ? n >= fri && n <= sun : st.when === 'week' ? n <= addDays(tonight, 6) : true;
  }
  function startHour(s) { return +new Date(s.e * 1000).toLocaleString('en-US', { timeZone: TZ, hour: 'numeric', hourCycle: 'h23' }); }
  function match(s, skipWhen) {
    var v = V[s.v], f = st.flags;
    if (over(s) || (!skipWhen && !inWhen(s.n))) return false;
    if (st.boro !== '' && v.b !== +st.boro) return false;
    if (st.venue != null && s.v !== st.venue) return false;
    if (st.genres.length && !s.g.some(function (g) { return st.genres.indexOf(g) >= 0; })) return false;
    if (f.free && !s.f) return false;
    if (f.late && !s.l) return false;
    if (f.young && !(s.a != null && s.a < 21)) return false;
    if (f.queer && !s.q) return false;
    if (f.day && !(s.e && startHour(s) >= 5 && startHour(s) < 18)) return false;
    if (st.q && (s.t + ' ' + v.n + ' ' + v.a + ' ' + (s.pr || '') + ' ' + (s.d || '') + ' ' + s.g.map(function (g) { return D.genres[g][1]; }).join(' ')).toLowerCase().indexOf(st.q) < 0) return false;
    return true;
  }

  // Draws what row_html() in dance_hub.py draws: change both.
  function star(s, v) {
    return '<button type="button" class="ev-star" data-star="' + esc(JSON.stringify([s.t, s.e || 0, v.n, s.u, s.e ? isoAt(s.e * 1000) : s.n, 'ev_' + s.id])) + '" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button>';
  }
  function dress(s) { return s.dr === 'none' ? 'No dress code' : 'Dress code: ' + s.dr; }
  function rowHtml(s) {
    var v = V[s.v], tags = s.g.map(function (g) { return '<li>' + esc(D.genres[g][1]) + '</li>'; }).join('');
    if (s.q) tags += '<li>LGBTQ+</li>';
    if (s.a != null) tags += '<li>' + (s.a === 0 ? 'All ages' : s.a + '+') + '</li>';
    if (s.l) tags += '<li class="dp-late">Late night</li>';
    if (s.dr) tags += '<li>' + esc(dress(s)) + '</li>';
    return '<article class="dp-row" data-i="' + s._i + '"><p class="dp-time"><b>' + esc(s.tm || 'Time TBA') + '</b>' + (s.te ? '<span>to ' + esc(s.te) + '</span>' : '') + '</p><div class="dp-main"><h4>' +
      (s.u ? '<a href="' + esc(s.u) + '" target="_blank" rel="noopener">' + esc(s.t) + '</a>' : esc(s.t)) + '</h4><p class="dp-where"><button type="button" class="dp-venue" data-venue="' + s.v + '">' + esc(v.n) + '</button>' +
      (v.a ? ' · ' + esc(v.a) : '') + '</p>' + (s.pr ? '<p class="dp-by">Presented by ' + esc(s.pr) + '</p>' : '') + (tags ? '<ul class="dp-tags">' + tags + '</ul>' : '') + '</div><div class="dp-side">' +
      (s.so ? '<span class="dp-price dp-out">Sold out</span>' : s.p ? '<span class="dp-price' + (s.f ? ' dp-free' : '') + '">' + esc(s.p) + '</span>' : '') + star(s, v) + '</div></article>';
  }

  // --- list ---
  function drawList() {
    var byNight = {}, nights = [];
    shown.forEach(function (s) { if (!byNight[s.n]) { byNight[s.n] = []; nights.push(s.n); } byNight[s.n].push(s); });
    var out = nights.slice(0, nightsOut).map(function (n) {
      return '<h3 class="dp-night">' + esc((n === tonight ? 'Tonight, ' : '') + longDay(n)) + ' <small>' + byNight[n].length + (byNight[n].length === 1 ? ' party' : ' parties') + '</small></h3>' + byNight[n].map(rowHtml).join('');
    });
    listEl.innerHTML = out.join('') || '<p class="dp-empty">No parties match. Try another date or clear a filter.</p>';
    $('dp-more').hidden = nights.length <= nightsOut;
  }
  // Doors at 11 PM or later, or open past the 2 AM closing time: easy to miss in a long list
  function drawLate() {
    var box = $('dp-late'), list = shown.filter(function (s) { return s.l; });
    box.hidden = !list.length || !!st.flags.late;
    if (box.hidden) return;
    box.innerHTML = '<h2>Late night and after-hours</h2><p>Doors at 11 PM or later, or open past the 2 AM closing time.</p><ul>' + list.slice(0, LATE_SHOWN).map(function (s) {
      return '<li><b>' + esc(fmtDay(s.n, { weekday: 'short', month: 'short', day: 'numeric' })) + '</b><div><button type="button" data-open="' + s._i + '">' + esc(s.t) + '</button><span>' +
        esc(V[s.v].n + ' · ' + s.tm + (s.te ? ' to ' + s.te : '')) + '</span></div></li>';
    }).join('') + '</ul>' + (list.length > LATE_SHOWN ? '<button type="button" class="dp-link" data-flag="late">See all ' + list.length + '</button>' : '');
  }

  // --- month ---
  function drawMonth() {
    var by = {}, max = 1, last = tonight;
    P.forEach(function (s) { if (match(s, true)) { (by[s.n] = by[s.n] || []).push(s); } if (s.n > last) last = s.n; });
    if (last > addDays(tonight, 41)) last = addDays(tonight, 41);
    Object.keys(by).forEach(function (k) { max = Math.max(max, by[k].length); });
    var d = addDays(tonight, -((new Date(tonight + 'T12:00:00Z').getUTCDay() + 6) % 7)), out = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(function (x) { return '<span>' + x + '</span>'; });
    for (var first = true; d <= last || new Date(d + 'T12:00:00Z').getUTCDay() !== 1; d = addDays(d, 1)) {
      var list = (by[d] || []).slice().sort(function (a, b) { return (b.w || 0) - (a.w || 0); }), dom = +d.slice(8);
      out.push('<button type="button" data-day="' + d + '" style="--h:' + Math.round(Math.sqrt(list.length / max) * 34) + '"' + (list.length ? '' : ' disabled') + ' aria-label="' + esc(longDay(d) + ', ' + list.length + ' parties') + '"><b>' +
        (first || dom === 1 ? fmtDay(d, { month: 'short', day: 'numeric' }) : dom) + '</b><i>' + (list.length || '') + '<span> ' + (list.length === 1 ? 'party' : list.length ? 'parties' : '') + '</span></i>' +
        list.slice(0, 2).map(function (s) { return '<em>' + esc(s.t) + '</em>'; }).join('') + '</button>');
      first = false;
    }
    $('dp-month').innerHTML = '<h2 class="dp-cal-h">The next six weeks</h2><div class="dp-cal">' + out.join('') + '</div>';
  }

  // --- map: the parties the filters leave, one pin per venue ---
  var map = null, layer = null;
  function drawMap() {
    var el = $('dp-map');
    if (typeof L === 'undefined' || !el.offsetWidth) return;
    if (!map) {
      map = L.map(el, { scrollWheelZoom: false }).setView([42.3601, -71.0789], 12);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(map);
      layer = L.layerGroup().addTo(map);
    }
    layer.clearLayers();
    var by = {}, off = 0, spots = 0;
    shown.forEach(function (s) { if (V[s.v].la == null) off++; else (by[s.v] = by[s.v] || []).push(s); });
    Object.keys(by).forEach(function (k) {
      var v = V[k], list = by[k], n = list.length, z = n > 9 ? 30 : 24;
      spots++;
      L.marker([v.la, v.lo], { title: v.n, icon: L.divIcon({ className: 'dp-pin', html: String(n), iconSize: [z, z] }) }).bindPopup(function () {
        return '<div class="dp-pop"><strong>' + esc(v.n) + '</strong>' + (v.a ? '<br>' + esc(v.a) : '') + '<ul>' + list.slice(0, 6).map(function (s) {
          return '<li><button type="button" data-open="' + s._i + '">' + esc(s.t) + '</button><br>' + esc(fmtDay(s.n, { weekday: 'short', month: 'short', day: 'numeric' }) + (s.tm ? ', ' + s.tm : '') + (s.te ? ' to ' + s.te : '')) + '</li>';
        }).join('') + '</ul>' + (n > 6 ? '<button type="button" data-venue="' + k + '">See all ' + n + ' here</button>' : '') + '</div>';
      }, { maxWidth: 270 }).addTo(layer);
    });
    $('dp-map-note').textContent = spots + (spots === 1 ? ' venue' : ' venues') + ' on the map.' + (off ? ' ' + off + (off === 1 ? ' party has' : ' parties have') + ' no address yet.' : '');
  }

  // --- everything together; the address keeps the filters, so a filtered page can be shared ---
  function draw(keepNights) {
    if (!D) return;
    if (!keepNights) nightsOut = st.when === 'all' ? 2 : 7;
    shown = P.filter(function (s) { return match(s); });
    var any = st.when !== 'all' || st.q || st.boro !== '' || st.genres.length || st.venue != null || Object.keys(st.flags).some(function (k) { return st.flags[k]; });
    $('dp-count').textContent = shown.length.toLocaleString() + (shown.length === 1 ? ' party' : ' parties') + (st.venue != null ? ' at ' + V[st.venue].n : '') + (st.when.length === 10 ? ' on ' + longDay(st.when) : '');
    $('dp-reset').hidden = !any;
    all('[data-when]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.when === st.when)); });
    all('[data-genre]').forEach(function (b) { b.setAttribute('aria-pressed', String(st.genres.indexOf(+b.dataset.genre) >= 0)); });
    all('[data-flag]').forEach(function (b) { b.setAttribute('aria-pressed', String(!!st.flags[b.dataset.flag])); });
    drawList(); drawLate(); drawMap();
    if (root.dataset.view === 'month') drawMonth();
    var h = [];
    if (st.when !== 'all') h.push('when=' + st.when);
    if (st.boro !== '') h.push('boro=' + D.boros[+st.boro].toLowerCase().replace(/\W+/g, '-'));
    if (st.genres.length) h.push('genre=' + st.genres.map(function (g) { return D.genres[g][0]; }).join(','));
    Object.keys(st.flags).forEach(function (k) { if (st.flags[k]) h.push(k + '=1'); });
    if (st.q) h.push('q=' + encodeURIComponent(st.q));
    if (root.dataset.view !== 'list') h.push('view=' + root.dataset.view);
    try { history.replaceState(history.state, '', h.length ? '#' + h.join('&') : location.pathname + location.search); } catch (e) {}
  }
  function setView(v) {
    root.dataset.view = v;
    all('[data-view]').forEach(function (b) { if (b !== root) b.setAttribute('aria-pressed', String(b.dataset.view === v)); });
    if (D) draw(true);
    if (map) map.invalidateSize();
  }
  function readHash() {
    location.hash.slice(1).split('&').forEach(function (kv) {
      var k = kv.split('=')[0], v = decodeURIComponent(kv.split('=')[1] || '');
      if (k === 'when' && /^(today|tomorrow|weekend|week|\d{4}-\d\d-\d\d)$/.test(v)) st.when = v;
      else if (k === 'genre') st.genres = v.split(',').map(function (x) { return D.genres.findIndex(function (g) { return g[0] === x; }); }).filter(function (i) { return i >= 0; });
      else if (k === 'boro') { var i = D.boros.findIndex(function (b) { return b.toLowerCase().replace(/\W+/g, '-') === v; }); if (i >= 0) { st.boro = String(i); $('dp-boro').value = st.boro; } }
      else if (k === 'q') { st.q = v.toLowerCase(); $('dp-q').value = v; }
      else if (k === 'view' && /^(map|month)$/.test(v)) root.dataset.view = v;
      else if (/^(free|late|day|young|queer)$/.test(k) && v === '1') st.flags[k] = true;
    });
  }
  function reset() { st = { when: 'all', q: '', boro: '', genres: [], flags: {}, venue: null }; $('dp-q').value = ''; $('dp-boro').value = ''; draw(); }
  function toVenue(i) { st.venue = i; if (map) map.closePopup(); setView('list'); draw(); $('dp-bar').scrollIntoView({ block: 'start' }); }

  // The list as text, for a post or a group chat: one line a party, times, price, age, genre, link
  function asText() {
    var out = [], n = '';
    shown.slice(0, 400).forEach(function (s) {
      var v = V[s.v], bits = [(s.tm || 'time TBA') + (s.te ? ' to ' + s.te : ''), s.g.map(function (g) { return D.genres[g][1]; }).join(', '), s.so ? 'Sold out' : s.p, s.a != null ? (s.a ? s.a + '+' : 'All ages') : '', s.pr ? 'Presented by ' + s.pr : '', s.dr ? dress(s) : ''];
      if (s.n !== n) { n = s.n; out.push('', '## ' + longDay(n), ''); }
      out.push('* [' + s.t.replace(/[\[\]]/g, '') + '](' + s.u + ') at ' + v.n + ' (' + D.boros[v.b] + ')' + ' · ' + bits.filter(Boolean).join(' · '));
    });
    return out.join('\n').trim() + '\n\nFrom ' + location.origin + location.pathname + '\n';
  }

  // --- clicks ---
  document.addEventListener('click', function (ev) {
    var t = ev.target.closest('[data-when],[data-genre],[data-flag],[data-day],[data-venue],[data-open],.dp-views button,#dp-reset,#dp-more,#dp-copy');
    if (!t || !D || t === root) return;
    if (t.id === 'dp-reset') return reset();
    if (t.id === 'dp-more') { nightsOut += 3; return drawList(); }
    if (t.id === 'dp-copy') {
      var done = function () { t.textContent = 'Copied'; setTimeout(function () { t.textContent = 'Copy this list'; }, 1600); };
      if (navigator.clipboard) navigator.clipboard.writeText(asText()).then(done, function () {});
      return;
    }
    if (t.parentNode.className === 'dp-views') return setView(t.dataset.view);
    if (t.dataset.open != null) { var s = P[+t.dataset.open]; return panel && panel.open(cardFor(s)); }
    if (t.dataset.venue != null) { ev.preventDefault(); return toVenue(+t.dataset.venue); }
    if (t.dataset.day) { st.when = t.dataset.day; setView('list'); draw(); return $('dp-count').scrollIntoView({ block: 'center' }); }
    if (t.dataset.when) { st.when = st.when === t.dataset.when ? 'all' : t.dataset.when; st.venue = null; }
    else if (t.dataset.genre != null) { var g = +t.dataset.genre, at = st.genres.indexOf(g); if (at < 0) st.genres.push(g); else st.genres.splice(at, 1); }
    else if (t.dataset.flag) st.flags[t.dataset.flag] = !st.flags[t.dataset.flag];
    draw();
  });
  var typing = 0;
  $('dp-q').addEventListener('input', function () { clearTimeout(typing); var v = this.value; typing = setTimeout(function () { st.q = v.trim().toLowerCase(); draw(); }, 160); });
  $('dp-boro').addEventListener('change', function () { st.boro = this.value; draw(); });
  var car = $('ch-carousel');
  if (car) [['ch-prev', -1], ['ch-next', 1]].forEach(function (x) { $(x[0]).addEventListener('click', function () { car.scrollBy({ left: x[1] * car.clientWidth * .9, behavior: 'smooth' }); }); });

  // --- the details panel the other pages use (event_panel.py) ---
  var panel = null, hold = document.createElement('div');
  hold.hidden = true;
  function partyOf(li) { return P[+li.getAttribute('data-i')]; }
  function link(li) { return li.querySelector('h4 a'); }
  function cardFor(s) {   // a party that isn't in the drawn list still needs a card for the panel
    var li = listEl.querySelector('.dp-row[data-i="' + s._i + '"]');
    if (!li) { hold.innerHTML = rowHtml(s); root.appendChild(hold); li = hold.firstChild; }
    return li;
  }
  function info(li) {
    var s = partyOf(li), v = V[s.v], r = v.r != null ? D.rules[v.r] : null, facts = s.g.map(function (g) { return D.genres[g][1]; });
    if (s.a != null) facts.push(s.a === 0 ? 'All ages' : s.a + '+');
    if (s.pr) facts.push('Presented by ' + s.pr);
    if (s.dr) facts.push(dress(s));
    return { title: s.t, epoch: s.e || 0, endEpoch: s.x || 0, iso: s.n, when: (s.tm || 'time TBA') + (s.te ? ' to ' + s.te : ''), venue: v.n, url: s.u, lat: v.la || 0, lng: v.lo || 0,
      price: s.so ? 'Sold out' : s.p || '', paid: !s.f && !s.so, cal: true, slug: s.pg != null ? D.pages[s.pg] : '', sharePage: !!s.sp, pic: !!s.i, about: s.d || '', altHTML: esc(facts.join(' · ')),
      noteHTML: r ? '<p class="ev-alt">' + esc(r[0]) + ' <a href="' + esc(r[1]) + '" target="_blank" rel="noopener">The venue\'s own page</a></p>' : '',
      whereHTML: (v.p ? '<a class="venue-link" href="' + esc(v.p) + '">' + esc(v.n) + '</a>' : esc(v.n)) + (v.a ? ' · ' + esc(v.a) : '') };
  }
  document.addEventListener('DOMContentLoaded', function () {
    if (!window.eventPanel) return;
    var starOf = function (li) { return li.querySelector('.ev-star'); };
    panel = eventPanel({ card: '.dp-row', root: function () { return new URL('../', location.href); }, link: link,
      opens: function (li, el) { return !!el.closest('h4 a'); }, ready: function (li) { return !!(D && partyOf(li)); }, key: function (li) { return li.getAttribute('data-i'); },
      sameDay: function (iso) { return all('.dp-row', listEl).filter(function (li) { var s = partyOf(li); return s && s.n === iso && !s.so; }); },
      at: function (li) { var s = partyOf(li), v = V[s.v]; return { epoch: s.e || 0, lat: v.la || 0, lng: v.lo || 0 }; }, info: info,
      dayWord: function (iso, epoch) { return evDayWord(iso, epoch, tonight, TZ); },
      saved: function (li) { return starOf(li).getAttribute('aria-pressed') === 'true'; }, save: function (li) { starOf(li).click(); } });
  });

  function ready(d) {
    D = d; P = d.shows; V = d.venues;
    P.forEach(function (s, i) { s._i = i; });
    readHash();
    setView(root.dataset.view);
    draw();
  }
  var inline = $('dp-data');
  if (inline) ready(JSON.parse(inline.textContent));
  else fetch(root.dataset.src).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(ready)
    .catch(function () { $('dp-count').textContent += '. Reload to filter.'; });
})();
</script>""".replace("__LATE__", str(LATE_SHOWN))
