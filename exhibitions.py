"""/exhibitions/: art exhibitions on view in Boston, Cambridge and Somerville (a copy of nyc_events' module:
keep the two in step; only the place names differ), read from each museum's
and gallery's own exhibitions page.

Venues live in exhibition_venues.json (hand-kept: name, kind, neighbourhood, address, hours, page). refresh()
reads every page at build time when the snapshot (exhibitions.json) is older than MAX_AGE_HOURS, and keeps a
venue's last good list when its page can't be read, so one broken site never empties its shows.

The page lists what is on view now and what opens soon, with filters (neighbourhood, museums or galleries,
closing soon, just opened, opening soon, open now, free) and the openings, artist talks and late nights
from the site's own event listings next to each show.
"""
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest
from urllib.parse import urljoin, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
VENUES_FILE = os.path.join(HERE, "exhibition_venues.json")
SNAPSHOT = os.path.join(HERE, "exhibitions.json")
SLUG = "exhibitions"
MAX_AGE_HOURS = 20
CLOSING_SOON_DAYS = 14
JUST_OPENED_DAYS = 21
OPENING_SOON_DAYS = 45
MAX_RUN_DAYS = 3 * 365          # longer than this is a permanent display, not a show

# ---------- dates ----------

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY = r"(?:[0-3]?\d)(?:st|nd|rd|th)?(?!\d)"
_YEAR = r"(?:(?:19|20)\d\d)"
_WEEKDAY = r"(?:(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|urday|sday)?\.?,?\s+)?"
# "October 4, 2026" / "Oct. 4" / "4 October 2026" / "10/4/2026" / "10.04.26"
_MDY = rf"{_WEEKDAY}(?P<m1>{_MON})\s+(?P<d1>{_DAY})(?:,?\s+(?P<y1>{_YEAR}))?"
_DMY = rf"{_WEEKDAY}(?P<d2>{_DAY})\s+(?P<m2>{_MON})(?:,?\s+(?P<y2>{_YEAR}))?"
_NUM = r"(?P<nm>[01]?\d)[./](?P<nd>[0-3]?\d)[./](?P<ny>20\d\d|\d\d)\b"
_ONE = rf"(?:{_MDY}|{_DMY}|{_NUM})"
_SEP = r"\s*(?:–|—|-|~|to|through|thru|until)\s*"


def _named(pattern, suffix):
    return re.sub(r"\(\?P<(\w+)>", lambda m: f"(?P<{m.group(1)}{suffix}>", pattern)


_DATE_A, _DATE_B = _named(_ONE, "a"), _named(_ONE, "b")
_RANGE_RE = re.compile(rf"(?<![\w/.]){_DATE_A}{_SEP}{_DATE_B}(?![\w/])", re.I)
# "October 4 – 31, 2026" and "4 – 31 October 2026"
_SHORT_MDY_RE = re.compile(rf"(?<!\w)(?P<m>{_MON})\s+(?P<d1>{_DAY}){_SEP}(?P<d2>{_DAY})(?:,?\s+(?P<y>{_YEAR}))?(?!\w)", re.I)
_SHORT_DMY_RE = re.compile(rf"(?<!\w)(?P<d1>{_DAY}){_SEP}(?P<d2>{_DAY})\s+(?P<m>{_MON})(?:,?\s+(?P<y>{_YEAR}))?(?!\w)", re.I)
_END_RE = re.compile(rf"\b(?:through|thru|until|till|closes|closing|ends|on view through|on view until)\s+(?:on\s+)?{_named(_ONE, 'a')}", re.I)
_START_RE = re.compile(rf"\b(?:opens|opening|opens on|from|starting|beginning|begins|on view from|on view since|since)\s+(?:on\s+)?{_named(_ONE, 'a')}", re.I)
_MONTHS_RE = re.compile(rf"(?<![\w/.])(?P<ma>{_MON})(?:\s+(?P<ya>{_YEAR}))?{_SEP}(?P<mb>{_MON})\s+(?P<yb>{_YEAR})(?!\w)", re.I)
_ONWARD_RE = re.compile(rf"(?<![\w/.]){_named(_ONE, 'a')}\s*(?:&|and)\s+onwards?\b", re.I)
_SEASON_END_RE = re.compile(rf"(?<![\w/.]){_named(_ONE, 'a')}{_SEP}(?P<season>spring|summer|fall|autumn|winter)\s+(?P<sy>{_YEAR})", re.I)
_ANY_RE =re.compile(rf"(?<![\w/.]){_named(_ONE, 'a')}(?![\w/])", re.I)


def _mk(mon, day, year):
    try:
        return date(int(year), _MONTHS.index(mon.lower()[:3]) + 1, int(re.sub(r"\D", "", day)))
    except (ValueError, TypeError):
        return None


def _one(m, s):
    """(month name or number, day, year or None) of one date matched with suffix s."""
    g = m.groupdict()
    if g.get(f"m1{s}"):
        return g[f"m1{s}"], g[f"d1{s}"], g.get(f"y1{s}")
    if g.get(f"m2{s}"):
        return g[f"m2{s}"], g[f"d2{s}"], g.get(f"y2{s}")
    if g.get(f"nm{s}"):
        y = g[f"ny{s}"]
        y = y if len(y) == 4 else "20" + y
        mon = int(g[f"nm{s}"])
        if not 1 <= mon <= 12:
            return None
        return _MONTHS[mon - 1], g[f"nd{s}"], y
    return None


def parse_run(text, today):
    """(start, end) of an exhibition from its card text: "Oct 4, 2026 – Jan 31, 2027", "12 November – 16
    January 2027", "October 4–31, 2026", "Through January 24", "Opens March 12, 2027". Either may be None."""
    text = re.sub(r"\s+", " ", (text or "").replace("\xa0", " ").replace("\u2009", " ").replace("\u202f", " "))
    text = text.replace("\u2013", "–").replace("\u2014", "—")
    text = re.sub(r"(?i)\s+(?:at\s+|@\s*)?\d{1,2}(?::\d\d)?\s*[ap]\.?m\b\.?(?=\s*(?:–|—|-|to\b|through\b)\s*(?:[a-z]{3,9}|\d))", "", text)
    m = _RANGE_RE.search(text)
    if m:
        a, b = _one(m, "a"), _one(m, "b")
        if a and b:
            ey = b[2] or a[2] or today.year
            end = _mk(b[0], b[1], ey)
            start = _mk(a[0], a[1], a[2] or (end.year if end else ey))
            if start and end and start > end:
                if not a[2]:
                    start = start.replace(year=start.year - 1)
                elif not b[2]:
                    end = end.replace(year=end.year + 1)
            if start and end and not (a[2] or b[2]) and end < today - timedelta(days=30):
                start, end = start.replace(year=start.year + 1), end.replace(year=end.year + 1)
            if start and end and start <= end:
                return start, end
    m = _SEASON_END_RE.search(text)
    if m:
        a = _one(m, "a")
        y = int(m.group("sy"))
        season = m.group("season").lower()
        end = {"spring": date(y, 5, 31), "summer": date(y, 8, 31), "fall": date(y, 11, 30), "autumn": date(y, 11, 30),
               "winter": date(y, 2, 28)}[season]
        start = a and _mk(a[0], a[1], a[2] or (end.year if end else today.year))
        if start and start <= end:
            return start, end
    for rx in (_SHORT_MDY_RE, _SHORT_DMY_RE):
        m = rx.search(text)
        if m:
            y = m.group("y") or today.year
            start, end = _mk(m.group("m"), m.group("d1"), y), _mk(m.group("m"), m.group("d2"), y)
            if start and end and start <= end:
                return start, end
    m = _MONTHS_RE.search(text)  # "August 2026 - February 2027": first day of one to the last day of the other
    if m:
        a, b = _mk(m.group("ma"), "1", m.group("ya") or m.group("yb")), _mk(m.group("mb"), "1", m.group("yb"))
        if a > b and not m.group("ya"):
            a = a.replace(year=a.year - 1)
        if a <= b:
            return a, (b + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    m = _ONWARD_RE.search(text)
    if m:
        a = _one(m, "a")
        return _mk(a[0], a[1], a[2] or today.year), None
    m = _END_RE.search(text)
    if m:
        a = _one(m, "a")
        end = a and _mk(a[0], a[1], a[2] or today.year)
        if end and not a[2] and end < today - timedelta(days=30):
            end = end.replace(year=end.year + 1)
        return None, end
    m = _START_RE.search(text)
    if m:
        a = _one(m, "a")
        start = a and _mk(a[0], a[1], a[2] or today.year)
        if start and not a[2] and start < today - timedelta(days=180):
            start = start.replace(year=start.year + 1)
        return start, None
    return None, None


# ---------- reading a page ----------

_DEFAULT_LINK = r"/(?:exhibitions?|exhibit|gallery-exhibitions|shows?|on-view|current-exhibitions?)/(?!page/|category/|tag/|past/?$|current/?$|upcoming/?$|archive/?$)[^?#]*[a-z0-9]"
_NOISE_RE = re.compile(r"^(?:(?:on view|now on view|current|upcoming|forthcoming|image|exhibitions?|now open|"
                       r"get tickets|buy tickets|learn more|read more|view exhibition|view|focus gallery|"
                       r"opening soon|closing soon|last chance|free|online|past)\b:?\s*[|·•]?\s*)+", re.I)
_BAD_TITLE_RE = re.compile(r"^(?:read more|learn more|view|more|details|see all|exhibitions?|current|upcoming|past|"
                           r"view exhibition|tickets|buy tickets|press release|installation views?|works|artists?|\d+|"
                           r"through|thru|until|ends|closes|opens|opening|now open|on view|new york|ground floor|main gallery|"
                           r"gallery exhibition|solo exhibition|group exhibition|organized by\b.*|.{0,2})$", re.I)


_DATEISH_TITLE_RE = re.compile(rf"^\W*(?:{_ONE}|{_MON}\s*\d|\d{{1,2}}\s+{_MON}|\d(?!\d*(?:st|nd|rd|th)?:?\s+[a-z]{{4,}}))", re.I)
_JUNK_TITLE_RE = re.compile(r"(?i)\b(?:gallery is (?:currently )?closed|closed for the|holiday hours|save the date|"
                            r"monthly family workshops?|art fair|booth\b|holiday closure|winter break|pop-up shop|will be closed|"
                            r"closed (?:from|for|through|on|december|january)|call for (?:art|entries|artists)|open studios?\b)")


# A card line that is only where the show is: "515 West 22nd Street", "New York: 21st Street", "MoMA PS1, New York, USA"
_PLACE_HEAD_RE = re.compile(r"(?i)^(?:\d+[\w-]*\s+(?:(?:west|east|w\.?|e\.?)\s+)?[\w ]{1,30}(?:street|st\.?|avenue|ave\.?|place|broadway|bowery)\b.*"
                            r"|(?:new york|nyc|london|paris|los angeles|hong kong|seoul)\b.{0,30}|.*,\s*(?:usa|uk|united states)\.?"
                            r"|gallery exhibition(?:\s+at\b.*)?|(?:solo|group) exhibition)$")


def _image(box, base):
    img = box.find("img")
    if img is not None:
        for attr in ("data-src", "data-lazy-src", "data-original", "data-img", "src"):
            src = (img.get(attr) or "").strip()
            if src and not src.startswith("data:"):
                return urljoin(base, src)
        srcset = img.get("data-srcset") or img.get("srcset") or ""
        if srcset.strip():
            return urljoin(base, srcset.split(",")[0].split()[0])
    for el in box.find_all(style=re.compile(r"background-image", re.I)):
        m = re.search(r"url\(['\"]?([^'\")]+)", el["style"])
        if m:
            return urljoin(base, m.group(1))
    source = box.find("source")
    if source is not None and (source.get("srcset") or source.get("data-srcset")):
        return urljoin(base, (source.get("srcset") or source.get("data-srcset")).split(",")[0].split()[0])
    return None


def _clean_title(t):
    t = re.sub(r"\s+", " ", (t or "").replace("\xa0", " ").replace("\ufeff", "").replace("\u200b", "")).strip()
    t = re.sub(r"(?i)^(?:new york|nyc)\s*[-–:,]\s*[\w ]{0,20}?(?::\s*|\s+-\s+|\s(?=[A-Z]))", "", t)
    t = _NOISE_RE.sub("", re.sub(r"(?i)^save the date\s*[:!–—-]\s*", "", t))
    # A card with no heading runs its title into the dates
    t = re.split(rf"\s+(?:(?:through|thru|until)(?=\s*(?:$|\d|{_MON}(?!\w)|spring|summer|fall|autumn|winter|early|late|mid|the end|{_WEEKDAY}{_MON}))|"
                 rf"(?:opens|opening|on view|ongoing)\b)|\s+{_ONE}", t, maxsplit=1, flags=re.I)[0]
    words = t.split()
    half = len(words) // 2
    if half and len(words) % 2 == 0 and words[:half] == words[half:]:  # image alt + title
        t = " ".join(words[:half])
    t = re.sub(r"(?i)[\s:,–—-]+(?:through|thru|until|on view|now open|opening reception)\s*$|\s+ends$", "", t)
    t = re.sub(r"(?i)\s+(?:gallery|solo|group)\s+exhibition(?:\s+at\s+.*)?$", "", t)
    return t.strip(" .:|–—-·•,")


def _title(a, box):
    heads = []
    for h in box.find_all(["h1", "h2", "h3", "h4", "h5"]):
        txt = _clean_title(h.get_text(" ", strip=True))
        if txt and not _BAD_TITLE_RE.match(txt) and not _PLACE_HEAD_RE.match(txt) and not _DATEISH_TITLE_RE.match(txt) \
                and txt not in heads:
            heads.append(txt)
    if not heads:
        for el in box.find_all(class_=re.compile(r"title|artist|name|heading", re.I)):
            txt = _clean_title(el.get_text(" ", strip=True))
            if txt and not _BAD_TITLE_RE.match(txt) and not _PLACE_HEAD_RE.match(txt) and not _DATEISH_TITLE_RE.match(txt) \
                    and txt not in heads \
                    and not any(txt in x for x in heads):
                heads.append(txt)
            if len(heads) == 2:
                break
    if heads:
        heads = [h for h in heads if len(h) <= 160][:2]
        if len(heads) == 2 and (heads[0] in heads[1] or heads[1] in heads[0]):
            heads = [max(heads, key=len)]
        if len(heads) == 2:
            return f"{heads[0]}: {heads[1]}"
        if heads:
            return heads[0]
    txt = _clean_title(a.get_text(" ", strip=True)) or _clean_title(box.get_text(" ", strip=True))
    return "" if _BAD_TITLE_RE.match(txt or "") else txt


def _host(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def extract(soup, page, link_re=None, today=None, offsite=False, undated=None):
    """Exhibition cards on a listing page: [{title, url, start, end, image}]. Each link climbs to the
    smallest box around it that has dates and holds no other exhibition's link. undated: a regex for how the
    page marks a show that is up without giving its dates ("Now on view"); such a show carries on_view."""
    today = today or date.today()
    for bad in soup(["script", "style", "nav", "footer", "noscript"]):
        bad.decompose()
    rx = re.compile(link_re or _DEFAULT_LINK, re.I)
    page_path = urlparse(page).path.rstrip("/")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "format=ical" in href:
            continue  # Squarespace's "add to calendar" twin of the same show
        link = urljoin(page, href).split("#")[0]
        path = urlparse(link).path
        if not rx.search(path) or path.rstrip("/") == page_path or link in seen:
            continue
        if not offsite and _host(link) != _host(page):
            continue  # a show at some other museum, linked from the gallery's list
        box, text = a, ""
        while box is not None and box.name not in ("body", "[document]"):
            links = {urljoin(page, x["href"].strip()).split("#")[0] for x in box.find_all("a", href=True)
                     if "format=ical" not in x["href"] and rx.search(urlparse(urljoin(page, x["href"].strip())).path)}
            if len(links | {link}) > 1:
                break
            candidate = box.get_text(" ", strip=True)
            start, end = parse_run(candidate, today)
            if start or end or (undated and re.search(undated, candidate, re.I)):
                text = candidate
                break
            box = box.parent
        if not text or len(text) > 900:
            continue
        start, end = parse_run(text, today)
        # Squarespace prints "Dec 5 to Jan 11" without years; its time tags carry them
        stamps = sorted({t["datetime"][:10] for t in box.select('time[class*="event"][datetime], [class*="event"] time[datetime]')
                         if re.match(r"20\d\d-\d\d-\d\d", t["datetime"])})
        if len(stamps) > 1:
            start, end = date.fromisoformat(stamps[0]), date.fromisoformat(stamps[-1])
        title = _title(a, box)
        if not title or len(title) < 3 or _DATEISH_TITLE_RE.match(title) or _JUNK_TITLE_RE.search(title):
            continue
        seen.add(link)
        out.append({"title": title[:200], "url": link, "start": start.isoformat() if start else None,
                    "end": end.isoformat() if end else None, "image": _image(box, page), "text": text[:400],
                    **({} if start or end else {"on_view": True})})
    return out


_TEXT_BAD_RE = re.compile(r"(?i)^(?:opening reception|reception|event details|details|dates?|here|more info|"
                          r"click here|click (?:on |the )?(?:image|photo|picture).*|learn more|rsvp|free|exhibitions?|now showing|current|upcoming|on view now|"
                          r"current exhibitions?|upcoming exhibitions?|launch pad gallery|main gallery|project space|"
                          r"gallery [a-z0-9]|front gallery|back gallery|hours.*|opening.*|artists? talks?.*|back|meet the artist.*|"
                          r"open .*day.*|.*\b(?:am|pm)\b.*|\(.*|curated by.*|"
                          r".*squarespace.*|(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s*)+.*|the gallery at .*|.* art space|"
                          r".*\bis (?:pleased|proud|delighted|honou?red) to (?:present|announce).*)$")


def extract_text(soup, page, today=None, limit=6, title_after=False, artist_line=False):
    """For a small gallery that prints its current show on the page with no link to a show page
    ("Todd Pavlisko | November 6 – December 19, 2026"): each short line holding a date range becomes a show,
    titled by the rest of the line or the nearest heading above it (below it for a venue marked
    "title_after", which prints the dates first), linked to a nearby page of the same site or else the
    page itself. Used by venues marked "mode": "text". "artist_line": the artist is on the line above the title."""
    from bs4 import Comment
    today = today or date.today()
    for bad in soup(["script", "style", "nav", "footer", "noscript", "header"]):
        bad.decompose()
    out, seen = [], set()
    nodes = [n for n in soup.find_all(string=True) if n.strip() and not isinstance(n, Comment)]
    # Dates split by tags ("On view <strong>December 4th</strong> through <strong>January 15th</strong>") are read as one line
    has = lambda t: _RANGE_RE.search(t) or _SHORT_MDY_RE.search(t) or _SHORT_DMY_RE.search(t)
    flat = lambda t: re.sub(r"\s+", " ", t.replace("\xa0", " ")).strip()
    pos = {id(n): k for k, n in enumerate(nodes)}
    joined = {}
    for el in soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "div"]):
        t = flat(el.get_text(" "))
        if len(t) > 160 or not has(t) or any(has(flat(n)) for n in el.find_all(string=True)) \
                or any(has(flat(c.get_text(" "))) for c in el.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "div"])):
            continue
        ks = [pos[id(n)] for n in el.find_all(string=True) if id(n) in pos]
        dk = [k for k in ks if _ANY_RE.search(flat(nodes[k]))]
        if dk:
            joined[dk[0]] = (t, dk[-1])
    for i, node in enumerate(nodes):
        line = flat(node)
        last = i
        if i in joined:
            line, last = joined[i]
        if len(line) > 160 or not (_RANGE_RE.search(line) or _SHORT_MDY_RE.search(line) or _SHORT_DMY_RE.search(line)):
            continue
        start, end = parse_run(line, today)
        if not (start and end):
            continue
        def ok(t):
            return (t and 3 <= len(t) <= 90 and re.search(r"[A-Za-z]{3}", t) and not _BAD_TITLE_RE.match(t)
                    and not _TEXT_BAD_RE.match(t) and not _DATEISH_TITLE_RE.match(t) and not _PLACE_HEAD_RE.match(t))
        title = _clean_title(re.sub(r"(?i)\b(?:on view|on exhibition|exhibition dates?|dates?)\s*:?", "", line))
        if not ok(title):
            title = ""
            near = nodes[last + 1:last + 6] if title_after else list(reversed(nodes[max(0, i - 4):i]))
            for other in near:  # the heading or line just above (or below) the dates
                if ok(_clean_title(other)):
                    title = _clean_title(other)
                    above = nodes.index(other) - 1
                    artist = _clean_title(nodes[above]) if artist_line and above >= 0 else ""
                    if ok(artist) and not re.search(r"(?i)exhibitions?$|^learn more|^read more|^skip to", artist):
                        title = f"{artist}: {title}"
                    break
        if not title or _JUNK_TITLE_RE.search(title + " " + line) or title.lower() in seen:
            continue
        link, el = page, node.parent
        for _ in range(4):
            a = el if el.name == "a" and el.get("href") else el.find("a", href=True)
            if a is not None:
                u = urljoin(page, a["href"]).split("#")[0]
                if _host(u) == _host(page) and not re.search(r"\.(?:jpe?g|png|gif|pdf)$|/artists?/", u, re.I):
                    link = u
                break
            if el.parent is None or el.parent.name in ("body", "[document]"):
                break
            el = el.parent
        seen.add(title.lower())
        out.append({"title": title, "url": link, "start": start.isoformat(), "end": end.isoformat(),
                    "image": None, "text": line[:400],
                    "near": " ".join(flat(n) for n in nodes[max(0, i - 2):last + 2])[:400]})
        if len(out) >= limit:
            break
    return out


def extract_inertia(soup, page):
    """For a site built with Inertia (Perrotin): the page carries its shows as data, with dates and city."""
    el = soup.find(attrs={"data-page": True})
    props = (json.loads(el["data-page"]).get("props") or {}) if el else {}
    out = []
    for x in [*(props.get("currentExhibitions") or ()), *(props.get("upcomingExhibitions") or ())]:
        name, own = (re.sub(r"\b[^\W\d_]{3,}\b", lambda m: m[0].capitalize() if m[0].isupper() else m[0], re.sub(r"\s+", " ", x.get(k) or "").strip()) for k in ("title", "original_title"))
        if not (name and x.get("end_date") and x.get("slug") and x.get("id")):
            continue
        out.append({"title": name if own in ("", name) else f"{name}: {own}",
                    "url": urljoin(page, f"/en/exhibitions/{x['slug']}/{x['id']}"),
                    "start": (x.get("start_date") or "")[:10] or None, "end": x["end_date"][:10],
                    "image": x.get("cover_landscape") or x.get("image"),
                    "text": f"{x.get('venue') or ''}, {x.get('city') or ''}, {x.get('country') or ''}"})
    return out


def extract_folder(raw, page):
    """For a site built with folder.studio (Jeffrey Deitch), whose page is filled in from a data address
    (the venue's "data"): each show has its opening and closing day and its street address."""
    out = []
    for path, x in json.loads(raw).items():
        if not isinstance(x, dict) or x.get("template") != "exhibition" or not (x.get("title") and x.get("closingdate")):
            continue
        pics = [f["url"] for f in (x.get("files") or {}).values() if isinstance(f, dict) and f.get("type") == "image"]
        out.append({"title": x["title"].strip(), "url": urljoin(page, path), "start": x.get("openingdate") or None,
                    "end": x["closingdate"], "image": urljoin(page, pics[0]) if pics else None,
                    "text": x.get("location") or ""})
    return out


def _day_first(html):
    """5.11.2026 (5 November) as 11/5/2026, for a venue marked "day_first"."""
    html = re.sub(r"\b(\d{1,2})\.(\d{1,2})(?=\s*[-–]\s*\d{1,2}\.\d{1,2}\.(20\d\d)\b)", r"\2/\1/\3", html)
    return re.sub(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b", r"\2/\1/\3", html)


FOLLOW_MAX = 12


def extract_follow(soup, page, link_re, today, fetch):
    """For a venue whose list has links but no dates (marked "follow"): opens each show's own page, at most
    FOLLOW_MAX, and takes its heading and the first run it prints."""
    from bs4 import BeautifulSoup
    for bad in soup(["script", "style", "nav", "footer", "noscript"]):
        bad.decompose()
    rx = re.compile(link_re or _DEFAULT_LINK, re.I)
    links = []
    for a in soup.find_all("a", href=True):
        link = re.split(r"[?&]utm_|#", urljoin(page, a["href"].strip()))[0]
        path = urlparse(link).path
        if _host(link) == _host(page) and rx.search(path) and path.rstrip("/") != urlparse(page).path.rstrip("/") \
                and link not in links:
            links.append(link)
    out = []
    for link in links[:FOLLOW_MAX]:
        try:
            html = fetch(link)
        except Exception:  # noqa: BLE001 - one show page never blocks the rest
            continue
        show = BeautifulSoup(html, "html.parser")
        og = show.find("meta", attrs={"property": "og:title"})
        for bad in show(["script", "style", "nav", "footer", "noscript"]):
            bad.decompose()
        head = show.find("h1")
        title = _clean_title(head.get_text(" ", strip=True) if head else "")
        if not title or _BAD_TITLE_RE.match(title):
            title = _clean_title(re.split(r"\s+[|–—]\s+", (og.get("content") or "") if og else "")[0])
        text = (show.find("main") or show.find("article") or show).get_text(" ", strip=True)[:3000]
        start, end = parse_run(text, today)
        if title and end and not _JUNK_TITLE_RE.search(title):
            out.append({"title": title[:200], "url": link, "start": start.isoformat() if start else None,
                        "end": end.isoformat(), "image": image_from_html(html, link) or None, "text": title,
                        "near": text[:300]})
    return out


def keep(show, today):
    """On view now or opening within OPENING_SOON_DAYS; not closed, not a permanent display."""
    start = date.fromisoformat(show["start"]) if show.get("start") else None
    end = date.fromisoformat(show["end"]) if show.get("end") else None
    if end and end < today:
        return False
    if start and start > today + timedelta(days=OPENING_SOON_DAYS):
        return False
    if not end and not start:
        return bool(show.get("on_view"))  # no dates, but its gallery's page says it is up
    if start and end and (end - start).days > MAX_RUN_DAYS:
        return False
    if not end and start and start < today - timedelta(days=365):
        return False  # "on view since 2019": a permanent display
    # An archive page with dates but no years ("November 1 - December 20") reads as this year's show;
    # its link often still names the real year: /erika-somogyi-verdant-dream-2025
    text = show.get("text") or ""
    text_years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", text)}
    if text_years and (start or end) and not text_years & {d.year for d in (start, end) if d}:
        return False  # "January 4 – March 4, 1997": the years on the card are not this run's
    url_years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", urlparse(show.get("url") or "").path)}
    if url_years and not re.search(r"(?<!\d)(?:19|20)\d\d(?!\d)", text):
        years = {d.year for d in (start, end) if d}
        if years and max(url_years) < min(years):
            return False
    return True


# ---------- venues and opening hours ----------

_DAYS = ("mo", "tu", "we", "th", "fr", "sa", "su")
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TYPICAL_GALLERY_HOURS = "Tu-Sa 10:00-18:00"


def parse_hours(spec):
    """{weekday 0-6: [(open minute, close minute)]} from "Mo,Th,Su 10:00-17:00; Fr,Sa 10:00-21:00".
    A later rule replaces an earlier one for the same day."""
    out = {}
    for rule in (spec or "").split(";"):
        m = re.match(r"\s*([A-Za-z,\- ]+?)\s+(\d{1,2}):(\d\d)\s*-\s*(\d{1,2}):(\d\d)\s*$", rule)
        if not m:
            continue
        days = set()
        for part in m.group(1).replace(" ", "").lower().split(","):
            if "-" in part:
                a, b = part.split("-", 1)
                if a in _DAYS and b in _DAYS:
                    i, j = _DAYS.index(a), _DAYS.index(b)
                    days.update(range(i, j + 1) if i <= j else list(range(i, 7)) + list(range(0, j + 1)))
            elif part in _DAYS:
                days.add(_DAYS.index(part))
        span = (int(m.group(2)) * 60 + int(m.group(3)), int(m.group(4)) * 60 + int(m.group(5)))
        for d in days:
            out[d] = [span]
    return out


def _clock(minute):
    h, m = divmod(minute, 60)
    suffix = "am" if h < 12 or h == 24 else "pm"
    h = h % 12 or 12
    return f"{h}{suffix}" if not m else f"{h}:{m:02d}{suffix}"


def hours_text(spec):
    """"Mon, Tue, Thu, Sun 10am–5pm · Fri–Sat 10am–9pm" """
    by_span = {}
    for d, spans in sorted(parse_hours(spec).items()):
        by_span.setdefault(tuple(spans), []).append(d)
    parts = []
    for spans, days in by_span.items():
        runs, run = [], [days[0]]
        for d in days[1:]:
            if d == run[-1] + 1:
                run.append(d)
            else:
                runs.append(run)
                run = [d]
        runs.append(run)
        label = ", ".join(_DAY_NAMES[r[0]] if len(r) == 1 else f"{_DAY_NAMES[r[0]]}–{_DAY_NAMES[r[-1]]}" for r in runs)
        parts.append(f"{label} {'/'.join(f'{_clock(a)}–{_clock(b)}' for a, b in spans)}")
    return " · ".join(parts)


def load_venues(path=None):
    with open(path or VENUES_FILE, encoding="utf-8") as f:
        return json.load(f)


# ---------- where a card's show is ----------

_NYC_RE = re.compile(  # here: the Boston area (the name is shared with nyc_events' copy)
    r"Boston|Cambridge|Somerville|Brookline|Back Bay|South End|SoWa|Fenway|Beacon Hill|Seaport|Fort Point|"
    r"Jamaica Plain|Dorchester|Roxbury|Allston|Brighton|Charlestown|Medford|Waltham|Newbury St|Harrison Ave|"
    r"Massachusetts|\bMA\b|\bMass\.?\b", re.I)
_ELSEWHERE_RE = re.compile(
    r"\b(?:London|Paris|Los Angeles|Beverly Hills|Hong Kong|Seoul|Berlin|Brussels|Rome|Geneva|Basel|Gstaad|Athens|"
    r"Milan|Tokyo|Beijing|Shanghai|Taipei|Palm Beach|East Hampton|Southampton|Amagansett|Aspen|Miami|Chicago|"
    r"San Francisco|Mexico City|São Paulo|Sao Paulo|Rio de Janeiro|Z[uü]rich|Salzburg|Vienna|Monaco|D[uü]sseldorf|"
    r"Cologne|Munich|Stockholm|Copenhagen|Dubai|Singapore|Madrid|Lisbon|Venice|Bermondsey|Mason's Yard|Mayfair|"
    r"Marfa|Dia Beacon|Southport|Santa Monica|Abu Dhabi|Doha|Online|Viewing Room|Antwerp|Oslo|Kyoto|Bangkok|"
    r"Mumbai|Delhi|Toronto|Montreal|Houston|Dallas|Ghent|Hudson, NY|Greenwich, CT|Water Mill|Sag Harbor|Ridgefield|"
    r"Aldrich|Connecticut|New Jersey|Philadelphia|New York|NYC|Brooklyn|Chelsea, NY|Washington, D\.?C)\b"
    # an institutional show a gallery lists: "MoMA PS1, New York, USA", "Château La Coste, ..., France"
    r"|,\s*(?:USA|US|UK|France|Canada|Finland|Germany|Italy|Spain|Japan|China|Korea|Mexico|Brazil|Switzerland|Belgium|"
    r"Netherlands|Denmark|Sweden|Norway|Austria|Australia|India|Missouri|Ohio|California|Texas|Massachusetts)\b", re.I)
_ADDR_RE = re.compile(
    r"\b\d{1,5}(?:-\d+)?\s+(?:(?:West|East|W\.?|E\.?)\s+)?(?:\d+(?:st|nd|rd|th)|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Place|Pl\.?)(?=[\s,]|$)")


def in_town(show, venue):
    """False for a multi-city gallery's shows in London or Los Angeles: a card that names somewhere else
    and no New York place (never for a venue marked local). A venue with only_nyc keeps only cards that name New York; skip is a regex
    for cards to leave out (touring shows, shop pop-ups)."""
    text = show.get("text") or ""
    if venue.get("skip") and re.search(venue["skip"], text + " " + (show.get("title") or ""), re.I):
        return False
    if venue.get("only"):  # a gallery in several cities: how its cards write the space here ("New York, 22nd Street")
        return bool(re.search(venue["only"], text + " " + (show.get("url") or "")))
    if venue.get("only_nyc"):
        return bool(_NYC_RE.search(text))  # a gallery in several cities: the card must say New York
    if re.search(r",\s*(?:USA|US|UK|France|Canada)\b", text):
        return False  # a museum show elsewhere, listed by the gallery
    if _NYC_RE.search(text):
        return True
    if venue.get("local"):
        return True  # one building, no shows elsewhere: a city in the title is the subject, not the place
    if _ELSEWHERE_RE.search(text) or _ELSEWHERE_RE.search(show.get("title") or ""):
        return False
    return True


def card_address(show, venue):
    """A gallery with several spaces names the one on the card ("555 West 24th Street")."""
    m = _ADDR_RE.search(show.get("text") or "")
    if m and venue.get("address") and m.group(0).split()[0] != venue["address"].split()[0]:
        street = re.sub(r"\bSt\.?$", "Street", m.group(0)).strip()
        town = ", ".join(venue["address"].split(", ")[-2:])  # "Boston, MA 02118"
        return f"{street}, {town}"
    return venue.get("address")


# ---------- reading every venue ----------

def _fetch_html(url):
    import scrapers
    fetch_text = getattr(scrapers, "fetch_text", None)
    headers = {"User-Agent": scrapers.UA_CHROME, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
               "Accept-Language": "en-US,en;q=0.9"}
    if fetch_text:  # nyc_events: a hard wall-clock deadline per page
        return fetch_text(url, headers=headers, timeout=20, max_seconds=40)[1]
    resp = scrapers._SESSION.get(url, headers=headers, timeout=20)  # Boston: the polite session
    resp.raise_for_status()
    return resp.text


def scrape_venue(venue, today, fetch=_fetch_html):
    from bs4 import BeautifulSoup
    shows, found = [], []
    for i, page in enumerate([venue["page"], *venue.get("also", ())]):  # also: a separate "upcoming" page
        try:
            html = fetch(venue.get("data") or page)
            soup = BeautifulSoup(_day_first(html) if venue.get("day_first") else html, "html.parser")
        except Exception:  # noqa: BLE001 - only the main page decides whether the venue could be read
            if i == 0:
                raise
            continue
        if venue.get("follow"):
            got = extract_follow(soup, page, venue.get("link"), today, fetch)
        elif venue.get("mode") == "folder":
            got = extract_folder(html, page)
        elif venue.get("mode") == "inertia":
            got = extract_inertia(soup, page)
        elif venue.get("mode") == "text":
            got = extract_text(soup, page, today, limit=30 if venue.get("only") else 6,
                               title_after=venue.get("title_after", False), artist_line=venue.get("artist_line", False))
        else:
            got = extract(soup, page, venue.get("link"), today, offsite=venue.get("offsite", False),
                          undated=venue.get("undated"))
        for s in got:
            if s["title"].lower() not in {x["title"].lower() for x in found}:
                found.append(s)
    for s in found:
        near = s.pop("near", None)
        if near and venue.get("only"):
            s["text"] = near  # the city is on a line of its own beside the dates
        if _norm(s["title"]) == _norm(venue["name"]):
            continue  # text mode took the gallery's own name for a title
        if keep(s, today) and in_town(s, venue):
            s["title"] = _venue_suffix_off(s["title"], venue["name"])
            if venue.get("strip"):
                s["title"] = re.sub(venue["strip"], "", s["title"]).strip(" :,–—-") or s["title"]
            s["title"] = re.sub(r"\s+:\s+", ": ", s["title"])
            if venue.get("recase") and (s["title"].isupper() or s["title"].islower()):
                s["title"] = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)?", lambda m: m[0].capitalize(), s["title"])
            s["address"] = card_address(s, venue)
            shows.append(s)
    return shows


def _venue_suffix_off(title, venue):
    """"Mel Casas: Double Feature: Eric Firestone Gallery" -> "Mel Casas: Double Feature"."""
    core = re.sub(r"(?i)\s+(?:gallery|galleries|inc\.?)$", "", re.sub(r"[,.]", "", venue)).strip()
    t = re.sub(rf"(?i)[\s:,–—-]+{re.escape(core)}(?:\s+galler(?:y|ies))?(?:,?\s+new york)?\s*$", "", title)
    return t.strip(" :,–—-") or title


def _kept_copy(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), ".cache", "exhibitions.json")


def load_snapshot(path=SNAPSHOT):
    """The newer of the committed snapshot and the copy the last refresh left in .cache. The deploy checkout is reset
    to main before every build, so without that copy each venue's last good list, the pictures already looked up
    and how long a venue has been blank would all be forgotten daily."""
    found = []
    for p in (path, _kept_copy(path)):
        try:
            with open(p, encoding="utf-8") as f:
                found.append(json.load(f))
        except (OSError, ValueError):
            pass
    if not found:
        return {"fetched_at": None, "venues": {}}
    best = max(found, key=lambda s: s.get("fetched_at") or "")
    # a picture blanked by hand in the committed file stays blank
    best["images"] = {**(best.get("images") or {}), **{u: "" for u, src in (found[0].get("images") or {}).items() if not src}}
    return best


def refresh(path=SNAPSHOT, venues_path=None, max_age_hours=MAX_AGE_HOURS, now=None, fetch=_fetch_html, workers=8):
    """Read every venue page when the snapshot is older than max_age_hours. A page that can't be read,
    or reads empty while its last good list still has shows on view, keeps that list."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(_eastern()).date()
    snap = load_snapshot(path)
    venues = [v for v in load_venues(venues_path)["venues"] if not v.get("manual")]
    unread = {v["name"] for v in venues} - set(snap.get("venues") or {}) - set(snap.get("errors") or {})
    try:
        if not unread and now - datetime.fromisoformat(snap.get("fetched_at")) < timedelta(hours=max_age_hours):
            return snap
    except (TypeError, ValueError):
        pass

    def one(v):
        try:
            return v["name"], scrape_venue(v, today, fetch), None
        except Exception as e:  # noqa: BLE001 - one site never blocks the rest
            return v["name"], None, str(e)[:200]

    started = time.monotonic()
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(one, venues))
    old = snap.get("venues", {})
    fresh, errors = {}, {}
    for name, shows, err in results:
        prev = [s for s in (old.get(name) or {}).get("shows", []) if keep(s, today)]
        if not err:  # an undated show is up only while its page says so
            prev = [s for s in prev if not s.get("on_view")]
        if err or (not shows and prev):
            if err:
                errors[name] = err
            if prev:
                fresh[name] = {"shows": prev, "fetched_at": (old.get(name) or {}).get("fetched_at"), "stale": True}
            continue
        fresh[name] = {"shows": shows, "fetched_at": now.isoformat(timespec="seconds")}
    add_about(fresh, old, fetch, workers=workers)
    images = add_images(fresh, load_venues(venues_path), snap.get("images"), fetch, today, workers=workers)
    was = snap.get("blank_since") or {}
    blank = {v["name"]: was.get(v["name"]) or today.isoformat() for v in venues
             if v["name"] in errors or not fresh.get(v["name"], {}).get("shows") or fresh[v["name"]].get("stale")}
    snap = {"fetched_at": now.isoformat(timespec="seconds"), "venues": fresh, "images": images, "errors": errors,
            "blank_since": blank}
    os.makedirs(os.path.dirname(_kept_copy(path)), exist_ok=True)
    for p in (path, _kept_copy(path)):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=1, ensure_ascii=False)
            f.write("\n")
    print(f"exhibitions: {sum(len(v['shows']) for v in fresh.values())} shows from {len(fresh)} venues "
          f"({len(errors)} unreadable) in {time.monotonic() - started:.0f}s")
    return snap


BLANK_DAYS = 21         # galleries often go two weeks between shows
HAND_NOTICE_DAYS = 21


def watch_list(snapshot, venues_data, today):
    """What needs a person: [(venue, why, link)] for venues blank for three weeks, and for hand-kept museums (their
    sites refuse us or can't be read) whose listed shows all end within three weeks."""
    venues = {v["name"]: v for v in venues_data["venues"]}
    out = []
    for name, since in sorted((snapshot.get("blank_since") or {}).items()):
        v = venues.get(name)
        if not v or v.get("manual"):
            continue
        days = (today - date.fromisoformat(since)).days
        if days >= BLANK_DAYS:
            err = (snapshot.get("errors") or {}).get(name)
            out.append((name, f"no shows read for {days} days" + (f" ({err})" if err else ""), v["page"]))
    for name, v in venues.items():
        if v.get("manual"):
            ends = [s.get("end") or "9999" for s in venues_data.get("shows", []) if s["venue"] == name and keep(s, today)]
            if not ends:
                out.append((name, "kept by hand, and nothing listed now", v["page"]))
            elif max(ends) < (today + timedelta(days=HAND_NOTICE_DAYS)).isoformat():
                out.append((name, f"kept by hand, and its last show ends {max(ends)}", v["page"]))
    return out


ABOUT_MAX = 320
ABOUT_BUDGET = 250      # show pages read per refresh; the rest wait for the next one
_GENERIC_ABOUT_RE = re.compile(r"(?i)^(?:skip to|cookie|we use cookies|this (?:web)?site uses cookies|subscribe|sign up|menu|"
                               r"javascript|we will process|(?:museum |gallery )?hours|find out more about|"
                               r"[^.]{0,60}\bis (?:an?|the) (?:\w+ ){0,4}(?:art )?(?:gallery|museum|nonprofit)\b|"
                               r"[^.]{0,40}\b(?:gallery|museum) (?:is|was) (?:founded|established|committed|dedicated|the nexus))")


def about_from_html(html, site_description=""):
    """A show page's own short description: its og:description or meta description, else its first real paragraph."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    for attrs in ({"property": "og:description"}, {"name": "description"}, {"name": "twitter:description"}):
        tag = soup.find("meta", attrs=attrs)
        text = re.sub(r"\s+", " ", (tag.get("content") or "") if tag else "").strip()
        if len(text) >= 40 and text != site_description and not _GENERIC_ABOUT_RE.match(text):
            break
    else:
        text = ""
        for p in soup.find_all("p"):
            t = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            if len(t) >= 80 and not _GENERIC_ABOUT_RE.match(t):
                text = t
                break
    if len(text) > ABOUT_MAX:
        text = text[:ABOUT_MAX].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"
    return text


def add_about(fresh, old, fetch, workers=8, budget=ABOUT_BUDGET):
    """Give each show a short description from its own page, kept from the last snapshot when the link is the same,
    so each page is read once. Pages that are the venue's listing itself are skipped."""
    known = {s["url"]: s.get("about") for entry in (old or {}).values() for s in entry.get("shows", [])
             if s.get("about") is not None}
    todo = []
    for entry in fresh.values():
        for s in entry["shows"]:
            if "about" in s:
                continue
            if s.get("url") in known:
                s["about"] = known[s["url"]]
            else:
                todo.append(s)
    todo = [s for s in todo if s.get("url", "").startswith("http")][:budget]

    def one(s):
        try:
            return s, about_from_html(fetch(s["url"]))
        except Exception:  # noqa: BLE001 - a page that can't be read just has no description
            return s, ""

    with ThreadPoolExecutor(workers) as pool:
        for s, text in pool.map(one, todo):
            s["about"] = text


IMAGE_BUDGET = 200      # show pages read for a picture per refresh
_GENERIC_IMAGE_RE = re.compile(r"(?i)(?:logo|head[_-]?shot|meta[_-]?image|placeholder|default[_-]?(?:thumb|ima?ge?)|favicon|icon[s_.-]|sprite|wordmark|spacer|blank|"
                               r"[_-]text[_-]|share[_-]?(?:image|card)|social[_-]?(?:image|card|share)|\.svg\b|\.gif\b|^data:)")


def image_from_html(html, base):
    """The picture a show's own page leads with: its share image, else the first picture in the page's content."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for attrs in ({"property": "og:image"}, {"name": "og:image"}, {"name": "twitter:image"}):
        tag = soup.find("meta", attrs=attrs)
        found.append((tag.get("content") or "").strip() if tag else "")
    for img in (soup.find("main") or soup.find("article") or soup).find_all("img"):
        if img.find_parent(["header", "nav", "footer", "aside"]):
            continue
        src = next((v.strip() for v in (img.get(a) for a in ("data-src", "data-lazy-src", "data-original", "src"))
                    if v and not v.startswith("data:")), "")
        if re.match(r"\d", str(img.get("width") or "")) and int(re.match(r"\d+", str(img["width"])).group()) < 200:
            continue
        found.append(src)
    for src in found:
        if src and not _GENERIC_IMAGE_RE.search(src):
            return re.sub(r"^http://", "https://", urljoin(base, src))
    return ""


def _own_image(s):
    src = s.get("image") or ""
    return "" if _GENERIC_IMAGE_RE.search(src) else src


def card_image(url, width=800):
    """The same picture at card size, for the image hosts that take a width in the link (some originals are 5-16 MB)."""
    if "images.ctfassets.net" in url:
        return url if re.search(r"[?&]w=", url) else url + ("&" if "?" in url else "?") + f"w={width}&fm=webp&q=75"
    if re.search(r"squarespace\.com|squarespace-cdn\.com", url):
        url = re.sub(r"([?&]format=)\d+w", r"\g<1>750w", url)
        return url if "format=" in url else url + ("&" if "?" in url else "?") + "format=750w"
    url = re.sub(r"(/resize=width:)(\d{4,})", rf"\g<1>{width}", url)
    if re.search(r"imgix\.net|cms-images\.brooklynmuseum\.org|cdn\.sanity\.io", url):
        url = re.sub(r"([?&]w=)\d{4,}", rf"\g<1>{width}", url)
    return url


def add_images(fresh, venues_data, known, fetch, today, workers=8, budget=IMAGE_BUDGET):
    """{show url: picture} for shows whose listing card had none, read once from each show's own page ("" when it has
    none). A page that is the venue's whole list is skipped, and so is a picture two of a venue's shows share: that
    is the venue's own banner."""
    listing = {u for v in venues_data["venues"] for u in (v.get("page"), v.get("site")) if u}
    shows = [dict(s, venue=name) for name, entry in fresh.items() for s in entry["shows"]] + \
            [s for s in venues_data.get("shows", []) if keep(s, today)]
    pages = {}
    for s in shows:
        if not _own_image(s) and (s.get("url") or "").startswith("http"):
            pages.setdefault(s["url"], []).append(s["venue"])
    images = {u: known[u] for u in pages if u in (known or {})}
    todo = [u for u, names in pages.items() if u not in images and len(names) == 1 and u not in listing][:budget]

    def one(url):
        try:
            return url, image_from_html(fetch(url), url)
        except Exception:  # noqa: BLE001 - a page that can't be read just has no picture; ask again next time
            return url, None

    with ThreadPoolExecutor(workers) as pool:
        images.update((u, src) for u, src in pool.map(one, todo) if src is not None)
    shared = {}
    for u, src in images.items():
        shared.setdefault((pages[u][0], src), []).append(u)
    for urls in shared.values():
        if len(urls) > 1:
            images.update((u, "") for u in urls)
    return images


def _eastern():
    from zoneinfo import ZoneInfo
    return ZoneInfo("America/New_York")


def _norm(text):
    t = (text or "").lower().replace("&", " and ")
    t = re.sub(r"^the\s+|\s+the\s+", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _place(show, venue):
    hay = " ".join([show.get("title") or "", show.get("text") or "", show.get("about") or "", show.get("url") or ""])
    for place in venue.get("places") or ():
        if re.search(place["match"], hay, re.I) or (show.get("address") and _street(show["address"]) == _street(place.get("address"))):
            return place
    return None


# ---------- categories ----------

CATEGORIES = (  # slug, label, words in the title or description (venue "tags" add to these)
    ("painting", "Painting", r"\bpaint(?:ing|ings|er|ers|ed|s)?\b|\boil on\b|\bcanvas(?:es)?\b|watercolou?r|\bgouache"),
    ("photo", "Photography", r"photograph|\bphotos?\b|\bcamera\b|daguerreotype|polaroid|\bgelatin silver"),
    ("sculpture", "Sculpture & installation", r"sculpt|\binstallations?\b(?!\s+views?)|\bbronze\b|\bsite-specific|\bassemblage"),
    ("drawing", "Drawing, prints & comics", r"\bdrawings?\b|\bdrawn\b|printmak|\bprints\b|etching|lithograph|woodcut|"
                                           r"works on paper|\bcomics?\b|\billustrat|\bzines?\b|\bcartoon|\bmanga\b"),
    ("media", "Video, sound & digital", r"\bvideos?\b|moving image|\bdigital\b|new media|\bsound\b|virtual reality|"
                                        r"\bimmersive\b|projection|animation|\bsoftware\b|\bgenerative\b|\bfilms?\b"),
    ("design", "Design, fashion & architecture", r"\bdesign(?:s|ed|er|ers)?\b|architect|\bfashion|\bposters?\b|typograph|"
                                                r"furniture|\bjewel|\bcouture|\bgarments?\b"),
    ("craft", "Textiles, ceramics & craft", r"textile|\bweav|\bquilt|\bfib(?:er|re)\b|embroider|ceramic|pottery|"
                                            r"\bclay\b|tapestr|basket|\bglass\b|\bcraft"),
    ("history", "History & culture", r"\bhistorical\b|\bthe history of\b|\bancient\b|antiquit|\bartifacts?\b|manuscript|"
                                     r"\b(?:1[0-9]|[1-9])(?:st|nd|rd|th)[- ]centur|\bcenturies\b|\barchives?\b|archival|"
                                     r"cartograph|\btreasures\b|\bdynasty|\bmedieval|\bheritage\b|\bcolonial\b"),
    ("outdoor", "Outdoor & public art", r"\boutdoor\b|\bpublic art\b|sculpture park|\bplaza\b"),
    ("group", "Group shows", r"\bgroup (?:show|exhibition)|\bgroup show|\bcollective\b|\bsurvey of\b|\bwinter group|"
                             r"\bsummer group|\bbiennial\b|\btriennial\b|\bannual\b|\bopen call\b|\bjuried\b"),
    ("student", "Student & MFA shows", r"\bB\.?F\.?A\b|\bM\.?F\.?A\b|\bthesis\b|\bstudents?\b|\balumni\b|\bgraduat"),
    ("local", "Local & emerging artists", r"\blocal artists?\b|\bemerging artists?\b|\bresiden(?:cy|ts)\b|"
                                          r"\bmembers'? (?:show|exhibition)|\bfirst solo\b|\bdebut solo\b"),
)
_CAT_RES = [(slug, re.compile(rx, re.I)) for slug, _, rx in CATEGORIES]
CATEGORY_LABELS = {slug: label for slug, label, _ in CATEGORIES}


def categorize(show, venue):
    """Category slugs for a show: its venue's "tags" plus any category its title or description names."""
    hay = " ".join([show.get("title") or "", show.get("text") or "", show.get("about") or ""])
    cats = [t for t in venue.get("tags") or () if t in CATEGORY_LABELS]
    cats += [slug for slug, rx in _CAT_RES if slug not in cats and rx.search(hay)]
    if "student" in cats and "local" not in cats:
        cats.append("local")
    order = [slug for slug, _, _ in CATEGORIES]
    return sorted(cats, key=order.index)


_NYC_ZIP_AREAS = (("100", "Manhattan"), ("101", "Manhattan"), ("102", "Manhattan"), ("103", "Staten Island"),
                  ("104", "The Bronx"), ("112", "Brooklyn"), ("110", "Queens"), ("111", "Queens"), ("113", "Queens"),
                  ("114", "Queens"), ("116", "Queens"))
_BOSTON_NEIGHBORHOODS = {"Allston", "Brighton", "Charlestown", "Dorchester", "East Boston", "Hyde Park", "Jamaica Plain",
                         "Mattapan", "Roslindale", "Roxbury", "South Boston", "West Roxbury"}  # postal names inside Boston
AREA_ORDER = ("Manhattan", "Brooklyn", "Queens", "The Bronx", "Staten Island", "Boston", "Cambridge", "Somerville")


def area_of(address):
    """The borough (NYC, from the ZIP) or the town (", Brookline, MA") an address is in; '' when unknown."""
    a = address or ""
    zips = re.findall(r"\b(\d{5})(?:-\d{4})?\b", a)
    if zips:
        for prefix, area in _NYC_ZIP_AREAS:
            if zips[-1].startswith(prefix):
                return area
    m = (re.search(r",\s*([A-Za-z][A-Za-z .'-]+?),\s*(?:NY|MA|NJ|CT|RI|NH)\b", a)
         or re.search(r",\s*(New York|Brooklyn|Bronx|Staten Island)\s*$", a))
    if not m:
        return ""
    town = m.group(1).strip()
    if town in _BOSTON_NEIGHBORHOODS:
        return "Boston"
    return {"New York": "Manhattan", "Bronx": "The Bronx"}.get(town, town)


def area_key(area):
    return (AREA_ORDER.index(area), "") if area in AREA_ORDER else (len(AREA_ORDER), area or "~")


def _street(address):
    """ "W 22nd St" from "526 West 22nd Street, New York, NY": the street without the number, for comparing."""
    t = (address or "").split(",")[0].lower()
    t = re.sub(r"^\s*[\d-]+[a-z]?\s+", "", t)
    t = re.sub(r"\bstreet\b", "st", t)
    t = re.sub(r"\bavenue\b", "ave", t)
    t = re.sub(r"\bwest\b", "w", t)
    t = re.sub(r"\beast\b", "e", t)
    return re.sub(r"[^a-z0-9 ]", "", t).strip()


def collect(snapshot, venues_data, today):
    """Every show to list: what the pages gave plus the hand-kept ones, each carrying its venue's facts.
    Sorted newest first; one entry per venue and title."""
    venues = {v["name"]: v for v in venues_data["venues"]}
    raw = []
    for name, entry in (snapshot.get("venues") or {}).items():
        raw.extend(dict(s, venue=name) for s in entry.get("shows", []))
    raw.extend(dict(s) for s in venues_data.get("shows", []))
    about_n = {}
    for s in raw:  # a description several of a venue's shows share is the venue's own blurb, not the show's
        if s.get("about"):
            about_n[(s["venue"], s["about"])] = about_n.get((s["venue"], s["about"]), 0) + 1
    out, seen = [], set()
    for s in raw:
        if s.get("about") and (about_n[(s["venue"], s["about"])] > 1 or _GENERIC_ABOUT_RE.match(s["about"])):
            s["about"] = ""
        v = venues.get(s["venue"])
        if not v or not keep(s, today):
            continue
        key = (_norm(s["venue"]), _norm(s["title"]))
        if key in seen:
            continue
        seen.add(key)
        s.setdefault("address", v.get("address"))
        s.update(kind=v.get("kind", "gallery"), hood=v.get("hood") or "", free=bool(v.get("free")),
                 walk=bool(v.get("walk")), paid=v.get("free") is False, venue_url=v.get("site") or v.get("page"), hours=v.get("hours") or "",
                 lat=v.get("lat"), lng=v.get("lng"))
        place = _place(s, v)
        if place:  # a venue with several sites (SVA's galleries, Public Art Fund's parks): the one this show names
            s.update(address=place.get("address") or s.get("address"), lat=place.get("lat"), lng=place.get("lng"),
                     hood=place.get("hood") or s["hood"], site=place.get("name") or "")
        elif _street(s.get("address")) != _street(v.get("address")):
            s.update(lat=None, lng=None)  # the card names another space of the venue: no pin beats a wrong one
        s["image"] = _own_image(s) or (snapshot.get("images") or {}).get(s.get("url")) or ""
        s["area"] = area_of(s.get("address"))
        s["cats"] = categorize(s, v)
        s.pop("text", None)
        out.append(s)
    out.sort(key=lambda s: (s.get("start") or "0000", s.get("end") or ""), reverse=True)
    return out


# ---------- openings and talks from the site's own listings ----------

_EVENTISH_RE = re.compile(r"(?i)\b(?:opening|reception|vernissage|artists?'?\s+talk|in conversation|conversation|"
                          r"curator|walkthrough|walk-through|gallery talk|tour|panel|book (?:launch|signing)|"
                          r"performance|screening|late|night|first saturday|first friday|lecture|talk)\b")
_STOP = {"the", "and", "of", "in", "at", "a", "an", "for", "on", "with", "to", "from", "by", "new", "york",
         "exhibition", "show", "gallery", "museum", "art", "works", "opening", "reception", "talk", "artist"}


def _words(text):
    return {w for w in _norm(text).split() if len(w) > 3 and w not in _STOP}


def attach_events(shows, dated, today, days=45):
    """Give each show the openings, talks and tours the site lists at its venue in the next `days`:
    matched by the show's title words, or for an opening/reception the show opening nearest that day."""
    by_venue = {}
    for s in shows:
        by_venue.setdefault(_norm(s["venue"]), []).append(s)
    keys = sorted(by_venue, key=len, reverse=True)
    horizon = today + timedelta(days=days)
    seen = set()
    for day, events in dated or ():
        if day < today or day > horizon:
            continue
        for e in events:
            ev_venue = _norm(e.get("venue"))
            if not ev_venue:
                continue
            key = next((k for k in keys if k == ev_venue or (len(k) > 6 and (k in ev_venue or ev_venue in k))), None)
            if not key or not _EVENTISH_RE.search(e.get("name") or ""):
                continue
            candidates = by_venue[key]
            name_words = _words(e.get("name"))
            best = max(candidates, key=lambda s: len(name_words & _words(s["title"])))
            if not name_words & _words(best["title"]):
                if not re.search(r"(?i)\b(?:opening|reception|vernissage)\b", e.get("name") or ""):
                    continue
                dated_starts = [s for s in candidates if s.get("start")]
                if not dated_starts:
                    continue
                best = min(dated_starts, key=lambda s: abs((date.fromisoformat(s["start"]) - day).days))
                if abs((date.fromisoformat(best["start"]) - day).days) > 7:
                    continue
            t = e.get("_time")
            when = t.strftime("%a, %b ") + str(t.day) + ("" if e.get("_time_unknown") else ", " + _clock(t.hour * 60 + t.minute)) \
                if t else day.strftime("%a, %b ") + str(day.day)
            sig = (best["url"], _norm(e.get("name")), day)
            if sig in seen:
                continue
            seen.add(sig)
            best.setdefault("events", []).append({"name": e.get("name"), "url": e.get("url"), "when": when,
                                                  "date": day.isoformat()})
    for s in shows:
        if s.get("events"):
            s["events"] = sorted(s["events"], key=lambda x: x["date"])[:3]
    return shows


# ---------- the page ----------

from html import escape  # noqa: E402
import near_words


def _fmt_day(d, year=True):
    return f"{d.strftime('%b')} {d.day}" + (f", {d.year}" if year else "")


def run_text(s):
    start = date.fromisoformat(s["start"]) if s.get("start") else None
    end = date.fromisoformat(s["end"]) if s.get("end") else None
    end_txt = s.get("end_label") or (end and _fmt_day(end))
    if start and end_txt:
        if end and start.year == end.year and not s.get("end_label"):
            return f"{_fmt_day(start, False)} – {end_txt}"
        return f"{_fmt_day(start)} – {end_txt}"
    if end_txt:
        return f"Through {end_txt}"
    return f"Opens {_fmt_day(start)}" if start else "On view now" if s.get("on_view") else ""


def status(s, today):
    """(key, badge text): opening soon, closing soon, just opened, or on view."""
    start = date.fromisoformat(s["start"]) if s.get("start") else None
    end = date.fromisoformat(s["end"]) if s.get("end") else None
    if start and start > today:
        days = (start - today).days
        return "soon", ("Opens tomorrow" if days == 1 else f"Opens {_fmt_day(start, False)}")
    if end and not s.get("end_label") and (end - today).days <= CLOSING_SOON_DAYS:
        days = (end - today).days
        return "closing", ("Last day today" if days == 0 else "Last day tomorrow" if days == 1 else f"Closes in {days} days")
    if start and (today - start).days <= JUST_OPENED_DAYS:
        return "new", "Just opened"
    return "on", ""


def _maps(address):
    from urllib.parse import quote
    return f"https://www.google.com/maps/search/?api=1&query={quote(address)}"


_BOILER_RE = re.compile(r"(?i)^(?:[^.]{2,60}?\b(?:is|are) (?:pleased|proud|delighted|thrilled|honou?red|excited|happy) to "
                        r"(?:present|announce|share)\s+)")


def blurb(s):
    """The show's description without the "Gallery X is pleased to present" every press release opens with."""
    text = re.sub(r"\s+([,.;:])", r"\1", s.get("about") or "")
    cut = _BOILER_RE.sub("", text)
    return cut[:1].upper() + cut[1:]


def _tile_hue(name):
    return sum(ord(ch) * (i + 1) for i, ch in enumerate(name)) % 6


def _short_dates(s, key):
    """What a visitor needs from the run: the last day of a show that is up, the first of one that isn't."""
    if key == "soon":
        return run_text(s)
    end = s.get("end_label") or (s.get("end") and _fmt_day(date.fromisoformat(s["end"])))
    return f"Through {end}" if end else run_text(s)


def card_html(s, today):
    key, badge = status(s, today)
    hours = s.get("hours") or (TYPICAL_GALLERY_HOURS if s["kind"] == "gallery" else "")
    hours_json = json.dumps({str(k): v for k, v in parse_hours(hours).items()}, separators=(",", ":")) if hours else ""
    typical = s["kind"] == "gallery" and not s.get("hours")
    cats = s.get("cats") or []
    search = " ".join([s["title"], s["venue"], s.get("site") or "", s.get("hood") or "", s.get("about") or ""]
                      + [CATEGORY_LABELS[c] for c in cats]).lower()
    shown_venue = s.get("site") or s["venue"]
    img = (f'<img loading="lazy" decoding="async" referrerpolicy="no-referrer" src="{escape(card_image(s["image"]))}" alt="" '
           f'onerror="this.parentNode.classList.add(\'ex-noimg\');this.remove()">') if s.get("image") else ""
    noimg = "" if img else " ex-noimg"
    events = ""
    if s.get("events"):
        items = "".join(f'<li><time>{escape(e["when"])}</time> <a href="{escape(e.get("url") or s["url"])}" target="_blank" '
                        f'rel="noopener">{escape(e["name"])}</a></li>' for e in s["events"])
        events = f'<ul class="ex-events" aria-label="Openings and talks">{items}</ul>'
    addr = s.get("address") or ""
    about = blurb(s)
    facts = []
    if run_text(s) != _short_dates(s, key):
        facts.append(("Dates", escape(run_text(s))))
    if hours:
        facts.append(("Hours", f'<span class="ex-hours" data-typical="{1 if typical else 0}">'
                               f'{escape(("Usually " if typical else "") + hours_text(hours))}</span>'))
    if addr:
        facts.append(("Address", f'<a href="{escape(_maps(addr))}" target="_blank" rel="noopener">'
                                 f'{escape(addr.split(", ")[0])}</a>'))
    if cats:
        facts.append(("Kind", escape(", ".join(CATEGORY_LABELS[c] for c in cats[:3]))))
    more = ""
    if about or facts:
        rows = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts)
        more = (f'<details class="ex-more"><summary>Details</summary>'
                + (f'<dl>{rows}</dl>' if rows else "") + "</details>")
    return f"""<article class="ex-card" data-kind="{s['kind']}" data-status="{key}" data-hood="{escape(s.get('hood') or '')}" \
data-free="{1 if s.get('free') else 0}" data-start="{s.get('start') or ''}" data-end="{s.get('end') or ''}" \
data-ev="{1 if s.get('events') else 0}" data-hours='{hours_json}' data-q="{escape(search)}" \
data-cats="{' '.join(cats)}" data-venue="{escape(shown_venue)}" data-area="{escape(s.get('area') or '')}"{f' data-lat="{s["lat"]}" data-lng="{s["lng"]}"' if s.get("lat") else ""}>
  <a class="ex-img{noimg}" href="{escape(s['url'])}" target="_blank" rel="noopener" data-name="{escape(shown_venue)}" data-hue="{_tile_hue(s['title'])}" tabindex="-1" aria-hidden="true">{img}{f'<span class="ex-badge ex-{key}">{escape(badge)}</span>' if badge else ''}</a>
  <div class="ex-body">
    <h3><a href="{escape(s['url'])}" target="_blank" rel="noopener">{escape(s['title'])}</a></h3>
    <div class="ex-venue"><a href="{escape(s.get('venue_url') or s['url'])}" target="_blank" rel="noopener">{escape(shown_venue)}</a>{f'<span class="ex-in">{escape(s["hood"])}</span>' if s.get('hood') else ''}<span class="ex-dist"></span></div>
    <div class="ex-line"><span class="ex-dates">{escape(_short_dates(s, key))}</span>{'<span class="ex-free">Free</span>' if s.get("free") else ''}</div>
    <div class="ex-open"></div>
    {events}
    {more}
  </div>{f'<p class="ex-about">{escape(about)}</p>' if about else ''}
</article>"""


# ---------- gallery walks ----------

WALK_MAX_STOPS = 9      # Google Maps walking directions take an origin, a destination and up to 7 stops between
WALK_MIN_STOPS = 3
WALK_KMH = 4.5
WALK_STOP_MINUTES = 15
_GRID = 1.25            # streets, not a straight line


def _km(a, b):
    import math
    dlat, dlng = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlng / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


WALK_LEGS_FILE = os.path.join(HERE, "exhibition_walk_legs.json")  # metres on foot, from scripts/check_exhibition_walks.py


def leg_key(a, b):
    return f"{a[0]:.5f},{a[1]:.5f}|{b[0]:.5f},{b[1]:.5f}"


def load_walk_legs(path=None):
    try:
        with open(path or WALK_LEGS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _leg_m(a, b, legs):
    """Metres on foot between two stops: the street router's figure when the check script saved one, else an estimate."""
    got = legs.get(leg_key(a, b))
    if got is None:
        got = legs.get(leg_key(b, a))
    return (got, True) if got is not None else (_km(a, b) * 1000 * _GRID, False)


WALK_LINK_KM = 0.6      # straight-line gap that still joins two galleries into one walk
WALK_LINK_SPARSE_KM = 0.9  # the same where galleries are thin on the ground
WALK_DENSE_AREAS = {"Manhattan", "Boston"}
WALK_MAX_KM = 4.5


def _path_km(path):
    return sum(_km(a["ll"], b["ll"]) for a, b in zip(path, path[1:]))


def _two_opt(path):
    """Shorten an open path by reversing stretches while that helps (the classic 2-opt pass)."""
    path, better = list(path), True
    while better:
        better = False
        for i in range(1, len(path) - 1):
            for j in range(i + 1, len(path)):
                a, b = path[i - 1]["ll"], path[i]["ll"]
                c = path[j]["ll"]
                d = path[j + 1]["ll"] if j + 1 < len(path) else None
                old = _km(a, b) + (_km(c, d) if d else 0)
                new = _km(a, c) + (_km(b, d) if d else 0)
                if new < old - 1e-9:
                    path[i:j + 1] = reversed(path[i:j + 1])
                    better = True
    return path


def _route(points):
    """A short walking order through points: nearest neighbour from every start, keep the shortest, then 2-opt."""
    best, best_len = list(points), float("inf")
    for first in range(len(points)):
        left, path = list(points), []
        cur = left.pop(first)
        path.append(cur)
        while left:
            cur = min(left, key=lambda p: _km(cur["ll"], p["ll"]))
            left.remove(cur)
            path.append(cur)
        length = _path_km(path)
        if length < best_len:
            best, best_len = path, length
    return _two_opt(best)


def _clusters(venues, link_km=WALK_LINK_KM):
    """Galleries close enough to walk between, whatever neighborhood name they carry (single linkage)."""
    parent = list(range(len(venues)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(venues)):
        for j in range(i + 1, len(venues)):
            if _km(venues[i]["ll"], venues[j]["ll"]) <= link_km:
                parent[root(i)] = root(j)
    groups = {}
    for i, v in enumerate(venues):
        groups.setdefault(root(i), []).append(v)
    return list(groups.values())


def _split(path, max_stops, min_stops):
    """Cut a long path into the fewest walks of min..max stops, cutting at the longest gaps between stops."""
    n = len(path)
    if n < min_stops:
        return []
    legs = [_km(a["ll"], b["ll"]) for a, b in zip(path, path[1:])]
    for parts in range(-(-n // max_stops), n // min_stops + 1):
        # best[j][i]: largest total of cut gaps covering the first i stops with j walks
        NEG = float("-inf")
        best = [[NEG] * (n + 1) for _ in range(parts + 1)]
        cut = [[0] * (n + 1) for _ in range(parts + 1)]
        best[0][0] = 0.0
        for j in range(1, parts + 1):
            for i in range(1, n + 1):
                for size in range(min_stops, max_stops + 1):
                    k = i - size
                    if k < 0 or best[j - 1][k] == NEG:
                        continue
                    # the longest gaps win; between equal gaps, walks of even length
                    val = best[j - 1][k] + (legs[k - 1] if k > 0 else 0) - abs(size - n / parts) * 1e-6
                    if val > best[j][i]:
                        best[j][i], cut[j][i] = val, k
        if best[parts][n] != NEG:
            out, i = [], n
            for j in range(parts, 0, -1):
                k = cut[j][i]
                out.append(path[k:i])
                i = k
            return out[::-1]
    return []


def _walk_name(stops):
    """ "Chelsea", or "NoHo & Greenwich Village" when a walk spans two neighborhoods. """
    from collections import Counter
    c = Counter(st["hood"] for st in stops if st["hood"]).most_common()
    if not c:
        return ""
    if len(c) > 1 and c[1][1] >= 2:
        return f"{c[0][0]} & {c[1][0]}"
    return c[0][0]


def _street_label(stops):
    """ "W 19th–24th St" when every stop is on a numbered West/East street, else "". """
    nums, side = [], set()
    for st in stops:
        m = re.search(r"\b([WE])(?:est|ast|\.)?\s+(\d+)(?:st|nd|rd|th)\s+St", st.get("address") or "")
        if m:
            side.add(m.group(1))
            nums.append(int(m.group(2)))
    if len(side) != 1 or len(nums) * 2 < len(stops):
        return ""
    lo, hi = min(nums), max(nums)
    sfx = lambda n: "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{side.pop()} {lo}{sfx(lo)}–{hi}{sfx(hi)} St" if lo != hi else f"{side.pop()} {lo}{sfx(lo)} St"


WALK_END_KM = 0.7


def _trim_ends(stops, legs, min_stops):
    """Drops a first or last stop that is a long walk from the rest of its group."""
    stops = list(stops)
    for end, near in ((0, 1), (-1, -2)):
        while len(stops) > min_stops and len(stops) > 2 \
                and _leg_m(stops[end]["ll"], stops[near]["ll"], legs)[0] > WALK_END_KM * 1000 \
                and stops[end]["area"] in WALK_DENSE_AREAS:
            stops.pop(end)
    return stops


def _main_streets(stops):
    """The two streets most of a walk's stops are on: "Walker St & White St"."""
    count = {}
    for st in stops:
        m = re.match(r"\d[\d-]*\s+([^,]+)", st["address"])
        if m:
            count[m.group(1).strip()] = count.get(m.group(1).strip(), 0) + 1
    top = sorted(count, key=lambda k: -count[k])[:2]
    return " & ".join(top)


def walks(shows, today, max_stops=WALK_MAX_STOPS, min_stops=WALK_MIN_STOPS, legs=None):
    """Self-guided gallery walks: galleries showing something now, grouped by walking distance (within a borough or
    town), each group in a short walking order and split at its longest gaps into walks of at most max_stops.
    [{hood, label, area, stops, km, minutes, shows, free}]"""
    by_venue = {}
    for s in shows:
        if not s.get("lat") or not (s["kind"] == "gallery" or s.get("walk")) or status(s, today)[0] == "soon":
            continue  # museums take an afternoon each: the walks are gallery hops, plus small spaces marked "walk"
        name = s.get("site") or s["venue"]
        v = by_venue.setdefault(name, {"venue": name, "hood": s.get("hood") or "", "kind": s["kind"],
                                       "area": s.get("area") or area_of(s.get("address")),
                                       "ll": (s["lat"], s["lng"]), "address": s.get("address") or "Boston, MA",
                                       "hours": s.get("hours") or "", "free": bool(s.get("free")), "paid": bool(s.get("paid")), "shows": []})
        v["shows"].append({"title": s["title"], "url": s["url"], "closing": status(s, today)[0] == "closing",
                           "image": s.get("image") or ""})
    legs = load_walk_legs() if legs is None else legs
    areas = {}
    for v in by_venue.values():
        areas.setdefault(v["area"], []).append(v)
    out = []
    for area, venues in areas.items():
        for group in _clusters(venues, WALK_LINK_KM if area in WALK_DENSE_AREAS else WALK_LINK_SPARSE_KM):
            pieces = _split(_route(group), max_stops, min_stops)
            for stops in pieces:
                stops = _trim_ends(stops, legs, min_stops)
                measured = [_leg_m(a["ll"], b["ll"], legs) for a, b in zip(stops, stops[1:])]
                km = sum(m for m, _ in measured) / 1000
                if km > WALK_MAX_KM:
                    continue  # a spread-out group is not a walk
                out.append({"hood": _walk_name(stops), "label": _street_label(stops), "area": area, "stops": stops,
                            "km": round(km, 1),
                            "minutes": int(round((km / WALK_KMH * 60 + WALK_STOP_MINUTES * len(stops)) / 15.0)) * 15,
                            "shows": sum(len(st["shows"]) for st in stops),
                            "free": all(st["free"] for st in stops),
                            "paid": any(st.get("paid") for st in stops),  # known to charge; most others just do not say
                            "on_foot": all(ok for _, ok in measured)})
    names = {}
    for w in out:
        names.setdefault((w["hood"], w["label"]), []).append(w)
    for (hood, label), same in names.items():
        if len(same) > 1:  # two walks with one name: tell them apart north to south
            same.sort(key=lambda w: -max(st["ll"][0] for st in w["stops"]))
            for i, w in enumerate(same):
                part = ("north", "south")[i] if len(same) == 2 else f"part {i + 1}"
                w["label"] = f"{label} · {part}" if label else part
            by_street = [_main_streets(w["stops"]) for w in same]
            if len(same) > 2 and all(by_street) and len(set(by_street)) == len(same):
                for w, streets in zip(same, by_street):
                    w["label"] = streets
    out.sort(key=lambda w: (area_key(w["area"]), -w["shows"], w["hood"], w["label"]))
    return out


def directions_url(stops):
    from urllib.parse import quote
    pts = [f'{st["ll"][0]},{st["ll"][1]}' for st in stops]
    url = (f"https://www.google.com/maps/dir/?api=1&travelmode=walking&origin={quote(pts[0])}"
           f"&destination={quote(pts[-1])}")
    if len(pts) > 2:
        url += "&waypoints=" + quote("|".join(pts[1:-1]))
    return url


def _miles(km):
    mi = km * 0.621371
    return f"{mi:.1f} mi" if mi >= 0.1 else "under 0.1 mi"


def _route_svg(stops, w=200, h=150, pad=22):
    """A small sketch of the walk's shape: its stops in place, joined in order."""
    lat0 = math.cos(math.radians(stops[0]["ll"][0]))
    pts = [(st["ll"][1] * lat0, -st["ll"][0]) for st in stops]
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    dx, dy = max(p[0] for p in pts) - x0, max(p[1] for p in pts) - y0
    k = min((w - 2 * pad) / (dx or 1e-9), (h - 2 * pad) / (dy or 1e-9))
    xy = [((w - dx * k) / 2 + (x - x0) * k, (h - dy * k) / 2 + (y - y0) * k) for x, y in pts]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5"/>' for x, y in xy[1:])
    x, y = xy[0]
    dots += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="10"/><text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle">1</text>')
    return f'<svg class="ex-route" viewBox="0 0 {w} {h}" aria-hidden="true"><polyline points="{line}"/>{dots}</svg>'


def walks_html(walk_list):
    if not walk_list:
        return ""
    groups = {}
    for n, w in enumerate(walk_list):
        stops_json = json.dumps([{"n": st["venue"], "ll": st["ll"]} for st in w["stops"]], separators=(",", ":"))
        items = []
        for i, st in enumerate(w["stops"], 1):
            titles = ", ".join(f'<a href="{escape(x["url"])}" target="_blank" rel="noopener">{escape(x["title"])}</a>'
                               + (' <b class="ex-walk-closing">closing soon</b>' if x["closing"] else "")
                               for x in st["shows"][:2])
            more = f' +{len(st["shows"]) - 2} more' if len(st["shows"]) > 2 else ""
            fee = ' <em class="ex-walk-fee">entry fee</em>' if st.get("paid") else ""
            items.append(f'<li><span class="ex-walk-n">{i}</span><div><strong>{escape(st["venue"])}{fee}</strong>'
                         f'<small>{escape(st["address"].split(", ")[0])}</small><span>{titles}{more}</span></div></li>')
        name = escape(w["hood"]) + (f' <span>{escape(w["label"])}</span>' if w["label"] else "")
        hours = f'{w["minutes"] // 60}h {w["minutes"] % 60:02d}m' if w["minutes"] >= 60 else f'{w["minutes"]} min'
        dist = _miles(w["km"]) + (" on foot" if w.get("on_foot") else "")
        free = ('<span class="ex-walk-free">All free</span>' if w.get("free")
                else '<span class="ex-walk-paid">Some stops charge entry</span>' if w.get("paid") else "")
        pics = [next((x["image"] for x in st["shows"] if x.get("image")), "") for st in w["stops"]]
        art = "".join(f'<img loading="lazy" decoding="async" referrerpolicy="no-referrer" src="{escape(card_image(u, 400))}" '
                      f'alt="" onerror="this.remove()">' for u in [u for u in pics if u][:4])
        groups.setdefault(w["area"], []).append(f"""<article class="ex-walk" data-walk="{n}" data-area="{escape(w["area"])}" data-free="{1 if w.get("free") else 0}" data-stops='{escape(stops_json)}'>
  <button type="button" class="ex-walk-top ex-walk-map" data-walk="{n}" aria-label="Show the {escape(w["hood"])} walk on the map">{_route_svg(w["stops"])}<span class="ex-walk-art">{art}</span></button>
  <div class="ex-walk-head"><h4>{name}</h4>{free}</div>
  <p class="ex-walk-meta">{len(w["stops"])} stops · {w["shows"]} shows · {dist} · about {hours}<span class="ex-walk-dist"></span></p>
  <div class="ex-walk-actions"><button type="button" class="ex-walk-map" data-walk="{n}">Show on map</button>
  <a href="{escape(directions_url(w["stops"]))}" target="_blank" rel="noopener">Walking directions ↗</a></div>
  <details><summary>The {len(w["stops"])} stops</summary><ol>{"".join(items)}</ol></details>
</article>""")
    many = len(groups) > 1
    blocks = "".join(f'<div class="ex-walk-group" data-area="{escape(a)}">'
                     + (f'<h3 class="ex-walk-area">{escape(a or "Elsewhere")}</h3>' if many else "")
                     + f'<div class="ex-walk-list">{"".join(cards)}</div></div>'
                     for a, cards in sorted(groups.items(), key=lambda kv: area_key(kv[0])))
    return f"""<section class="ex-walks" id="walks">
  <h2>Gallery walks</h2>
  <p class="ex-walks-lede">Galleries a short walk apart, in the shortest order we can find, with distances measured along
  the streets. Most galleries open Tuesday to Saturday. Use <b>Near me</b> to put the closest walk first.</p>
  {blocks}
  <p class="ex-walk-none" hidden>No gallery walks here yet: its galleries are too far apart to walk between.</p>
</section>"""


def json_ld(shows, site_url, limit=60):
    items = []
    for i, s in enumerate(shows[:limit], 1):
        ev = {"@type": "ExhibitionEvent", "name": s["title"], "url": s["url"],
              "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
              "location": {"@type": "Place", "name": s["venue"],
                           "address": s.get("address") or "New York, NY"}}
        if s.get("start"):
            ev["startDate"] = s["start"]
        if s.get("end"):
            ev["endDate"] = s["end"]
        if s.get("image"):
            ev["image"] = s["image"]
        if s.get("free"):
            ev["isAccessibleForFree"] = True
        items.append({"@type": "ListItem", "position": i, "item": ev})
    data = {"@context": "https://schema.org", "@type": "ItemList", "name": "Art exhibitions on view in Boston, Cambridge and Somerville",
            "url": f"{site_url.rstrip('/')}/{SLUG}/", "numberOfItems": len(shows), "itemListElement": items}
    return f'<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'


def counts(shows, today):
    c = {"on": 0, "closing": 0, "new": 0, "soon": 0, "museum": 0, "gallery": 0, "free": 0, "ev": 0}
    for s in shows:
        k, _ = status(s, today)
        c["ev"] += 1 if s.get("events") else 0
        if k == "soon":
            c["soon"] += 1
            continue
        c["on"] += 1
        if k != "on":
            c[k] += 1
        c[s["kind"]] = c.get(s["kind"], 0) + 1
        c["free"] += 1 if s.get("free") else 0
    return c


def hero_picks(shows, today, n=7):
    """Shows whose pictures open the page: one per venue, the places with the most on view first, alternating museums
    and galleries, and moving along by one each day."""
    size, best = {}, {}
    for s in shows:
        key = status(s, today)[0]
        if key == "soon":
            continue
        size[s["venue"]] = size.get(s["venue"], 0) + 1
        if s.get("image") and key != "closing":
            best.setdefault(s["venue"], s)
    lists = []
    for kind in ("museum", "gallery"):
        pool = sorted((s for s in best.values() if s["kind"] == kind), key=lambda s: (-size[s["venue"]], s["venue"]))[:12]
        turn = today.toordinal() % len(pool) if pool else 0
        lists.append(pool[turn:] + pool[:turn])
    out = [s for pair in zip_longest(*lists) for s in pair if s]
    return out[:n]


def _hero_art(picks):
    return "".join(
        f'<a href="{escape(s["url"])}" target="_blank" rel="noopener"><img decoding="async" referrerpolicy="no-referrer" '
        f'src="{escape(card_image(s["image"]))}" alt="" onerror="this.parentNode.remove()">'
        f'<span><b>{escape(s["title"])}</b>{escape(s.get("site") or s["venue"])}</span></a>' for s in picks)


def body_html(shows, today, place="Boston", more=""):
    c = counts(shows, today)
    on_now = [x for x in shows if status(x, today)[0] != "soon"]
    venues = {s["venue"] for s in on_now}
    area_hoods = {}
    for x in shows:
        if x.get("hood"):
            area_hoods.setdefault(x.get("area") or "", set()).add(x["hood"])
    hood_opts = "".join(
        f'<optgroup label="{escape(a or "Elsewhere")}" data-area="{escape(a)}">'
        + "".join(f'<option value="{escape(h)}">{escape(h)}</option>' for h in sorted(hs)) + "</optgroup>"
        for a, hs in sorted(area_hoods.items(), key=lambda kv: area_key(kv[0])))
    area_n = {}
    for x in on_now:
        area_n[x.get("area") or ""] = area_n.get(x.get("area") or "", 0) + 1
    cat_n = {slug: sum(1 for x in on_now if slug in (x.get("cats") or ())) for slug, _, _ in CATEGORIES}
    cards = "\n".join(card_html(s, today) for s in shows)

    def chip(group, value, label, n=None, active=False, cls="ex-chip"):
        count = f" <small>{n}</small>" if n is not None else ""
        return (f'<button type="button" class="{cls}{" active" if active else ""}" data-group="{group}" '
                f'data-value="{escape(value)}" aria-pressed="{"true" if active else "false"}">{escape(label)}{count}</button>')

    areas_on = [a for a in sorted(area_n, key=area_key) if a]
    area_chips = "".join(chip("area", a, a, area_n[a]) for a in areas_on) if len(areas_on) > 1 else ""
    cat_chips = "".join(chip("cat", slug, label, cat_n[slug]) for slug, label, _ in CATEGORIES if cat_n[slug])
    walk_list = walks(shows, today)
    walk_tab = ('<button type="button" class="ex-view" data-view="walks" aria-pressed="false">Walks</button>' if walk_list else "")
    free = f' {c["free"]} of them are free to visit.' if c["free"] else ""

    return f"""<section class="ex-hero">
  <div class="ex-hero-text">
    <h1>Art Exhibitions in {escape(place)}</h1>
    <p class="ex-lede"><b>{c['on']} shows</b> on view at {len(venues)} museums and galleries.{free}</p>
    <p class="ex-updated">Read from each venue's own website · updated {today.strftime('%B')} {today.day}</p>
  </div>
  <div class="ex-hero-art" aria-label="On view now">{_hero_art(hero_picks(shows, today))}</div>
</section>
<div class="ex-tabs">
  <div class="ex-when" role="group" aria-label="When">{chip("when", "on", "On view", c['on'], True, "ex-chip ex-tab")}{chip("when", "new", "Just opened", c['new'], cls="ex-chip ex-tab")}{chip("when", "soon", "Opening soon", c['soon'], cls="ex-chip ex-tab")}</div>
  <div class="ex-views" role="group" aria-label="View"><button type="button" class="ex-view active" data-view="grid" aria-pressed="true">Grid</button><button type="button" class="ex-view" data-view="list" aria-pressed="false">List</button><button type="button" class="ex-view" data-view="map" aria-pressed="false">Map</button>{walk_tab}</div>
</div>
<div class="ex-bar" role="region" aria-label="Filter exhibitions">
  <input type="search" class="ex-q" placeholder="Search shows, artists, venues" aria-label="Search exhibitions">
  <button type="button" class="ex-filters" aria-expanded="false" aria-controls="ex-panel">Filters<b hidden></b></button>
  <div class="ex-chips">
    {chip("open", "1", "Open now")}{chip("free", "1", "Free", c['free'])}
    <span class="ex-sep" aria-hidden="true"></span>{area_chips}
  </div>
  <div class="ex-panel" id="ex-panel" hidden>
    <fieldset><legend>Venue</legend>{chip("kind", "museum", "Museums", c['museum'])}{chip("kind", "gallery", "Galleries", c['gallery'])}{chip("ev", "1", "With openings & talks", c['ev'])}</fieldset>
    <fieldset><legend>Neighborhood</legend><select class="ex-hood" aria-label="Neighborhood"><option value="">All neighborhoods</option>{hood_opts}</select></fieldset>
    <fieldset class="ex-kinds"><legend>Kind of art</legend>{cat_chips}</fieldset>
    <div class="ex-panel-end"><button type="button" class="ex-reset">Clear all</button><button type="button" class="ex-done">Show results</button></div>
  </div>
</div>
<div class="ex-viewbar"><p class="ex-count" aria-live="polite"></p>
  <div class="ex-locate"><span class="ex-loc" aria-live="polite"></span><button type="button" class="ex-near">Near me</button><button type="button" class="ex-drop">Drop a pin</button><button type="button" class="ex-loc-clear" hidden>Clear</button></div>
  <label class="ex-sortby"><span>Sort</span> <select class="ex-sort" aria-label="Sort"><option value="new">Newest</option><option value="closing">Closing first</option><option value="near">Nearest</option><option value="hood">Neighborhood</option><option value="az">Venue A–Z</option></select></label></div>
<p class="ex-pick-hint" hidden>Tap the map where you are (or where you'll start) to sort everything by distance from there.</p>
<div class="ex-results">
<div class="ex-map" hidden><div class="ex-map-canvas" role="region" aria-label="Map of exhibitions"></div><div class="ex-legend"><span><i style="background:#6d28d9"></i>Museum</span><span><i style="background:#db2777"></i>Gallery</span></div></div>
<div class="ex-list"><div class="ex-grid">
{cards}
</div>
<p class="ex-empty" hidden>No shows match. <button type="button" class="ex-reset">Clear the filters</button></p>
<p class="ex-morerow" hidden><button type="button" class="ex-showmore"></button></p></div>
</div>
{walks_html(walk_list)}
<section class="ex-notes">
  <h2>About this list</h2>
  <p>Listings come from the museum's or gallery's own exhibitions page and link back to it; for a few small
  spaces the dates come from a local art guide. Gallery hours shown as
  "usually" are the common Tuesday–Saturday, 10am–6pm; many galleries close between shows and over the holidays, so
  check before a special trip. Museum entry prices vary; see <a href="../free-museum-days/">free museum days</a> for
  free and pay-what-you-wish times.</p>
  <p>Know a gallery or show we missed? <a href="../?suggest=art">Suggest it</a> and we'll look at adding it.</p>
  <p>{more}</p>
</section>"""


CSS = """
  :root { --ex: #f472b6; --ex-soft: rgba(244,114,182,.16); --ex-on: #1a0b14; --ex-open: #4ade80; }
  [data-theme="light"] { --ex: #be185d; --ex-soft: rgba(190,24,93,.09); --ex-on: #fff; --ex-open: #15803d; }
  .ex-main { max-width: 1240px; margin: 0 auto; padding: 0 24px 64px; }
  .ex-main button, .ex-main select, .ex-main input { font: inherit; }
  .ex-main button { cursor: pointer; }
  .ex-main :focus-visible { outline: 2px solid var(--ex); outline-offset: 2px; }
  .ex-main [hidden] { display: none !important; }

  /* opening: the headline beside today's art */
  .ex-hero { display: grid; grid-template-columns: minmax(280px, 5fr) 8fr; gap: 40px; align-items: center; padding: 32px 0 28px; }
  .ex-hero h1 { font-size: clamp(2.1rem, 4.4vw, 3.5rem); line-height: 1; letter-spacing: -.035em; font-weight: 800; margin: 0 0 16px; text-wrap: balance; }
  .ex-lede { margin: 0; font-size: 1.1rem; line-height: 1.5; color: var(--muted); max-width: 34ch; }
  .ex-lede b { color: var(--fg); }
  .ex-updated { margin: 14px 0 0; font-size: 12.5px; color: var(--muted); }
  .ex-hero-art { display: grid; grid-template-columns: 2fr 1fr 1fr; grid-template-rows: 160px 160px; gap: 8px; border-radius: 14px; overflow: hidden; }
  .ex-hero-art a { position: relative; overflow: hidden; background: var(--card); color: #fff; }
  .ex-hero-art a:first-child { grid-row: span 2; }
  .ex-hero-art a:nth-child(n+6) { display: none; }
  .ex-hero-art img { width: 100%; height: 100%; object-fit: cover; display: block; transform: scale(1.02); transition: transform .5s; }
  .ex-hero-art span { position: absolute; inset: auto 0 0; padding: 36px 12px 10px; font-size: 12px; line-height: 1.3;
                      background: linear-gradient(transparent, rgba(0,0,0,.78)); }
  .ex-hero-art b { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; font-size: 13px; }
  .ex-hero-art a:first-child span { font-size: 14px; padding: 60px 18px 16px; }
  .ex-hero-art a:first-child b { font-size: 19px; line-height: 1.2; margin-bottom: 2px; }

  /* when + view */
  .ex-tabs { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; border-bottom: 1px solid var(--border); }
  .ex-when { display: flex; gap: 26px; }
  .ex-tab { background: none; border: 0; border-bottom: 3px solid transparent; margin-bottom: -1px; padding: 10px 0 11px; color: var(--muted);
            font-size: 16px !important; font-weight: 600 !important; white-space: nowrap; }
  .ex-tab small { font-size: 12.5px; font-weight: 500; margin-left: 2px; }
  .ex-tab:hover { color: var(--fg); }
  .ex-tab.active { color: var(--fg); border-color: var(--ex); }
  .ex-views { display: inline-flex; gap: 2px; margin-bottom: 7px; padding: 3px; border-radius: 10px; background: color-mix(in srgb, var(--fg) 8%, transparent); }
  .ex-view { border: 0; background: none; color: var(--muted); font-size: 13.5px !important; font-weight: 600 !important; padding: 5px 13px; border-radius: 7px; }
  .ex-view:hover { color: var(--fg); }
  .ex-view.active { background: var(--fg); color: var(--bg); }

  /* one sticky line of filters */
  .ex-bar { position: sticky; top: 0; z-index: 8; background: var(--bg); padding: 12px 0; display: flex; gap: 12px; align-items: center; }
  .ex-q { flex: 0 1 270px; min-width: 0; height: 38px; padding: 0 14px; border-radius: 10px; border: 1px solid var(--border); background: var(--card); color: var(--fg); font-size: 14px !important; }
  .ex-q::placeholder { color: var(--muted); opacity: 1; }
  .ex-chips { flex: 1; min-width: 0; display: flex; gap: 6px; align-items: center; overflow-x: auto; scrollbar-width: none; padding: 3px; margin: -3px;
              -webkit-mask: linear-gradient(90deg, #000 calc(100% - 28px), transparent); mask: linear-gradient(90deg, #000 calc(100% - 28px), transparent); }
  .ex-chips::-webkit-scrollbar { display: none; } .ex-chips > * { flex: none; }
  .ex-chip:not(.ex-tab), .ex-filters, .ex-near, .ex-drop, .ex-loc-clear {
    height: 38px; padding: 0 13px; border-radius: 10px; border: 1px solid var(--border); background: var(--card); color: var(--fg);
    font-size: 13.5px !important; font-weight: 600 !important; white-space: nowrap; }
  .ex-chip:not(.ex-tab):hover, .ex-filters:hover, .ex-near:hover, .ex-drop:hover { border-color: color-mix(in srgb, var(--fg) 40%, transparent); }
  .ex-chip small { color: var(--muted); font-size: 12px; font-weight: 500; margin-left: 2px; }
  .ex-chip.active:not(.ex-tab) { background: var(--fg); color: var(--bg); border-color: var(--fg); }
  .ex-chip.active:not(.ex-tab) small { color: inherit; opacity: .7; }
  .ex-filters { order: 9; flex: none; }
  .ex-filters[aria-expanded="true"] { border-color: var(--fg); }
  .ex-filters b { display: inline-grid; place-items: center; min-width: 18px; height: 18px; margin-left: 7px; padding: 0 5px; border-radius: 9px; background: var(--ex); color: var(--ex-on); font-size: 11px; }
  .ex-sep { width: 1px; height: 20px; background: var(--border); margin: 0 4px; flex: none; }
  .ex-panel { position: absolute; top: calc(100% - 4px); right: 0; width: min(620px, 100%); max-height: calc(100vh - 90px); overflow-y: auto; background: var(--card);
              border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: 0 24px 60px -12px rgba(0,0,0,.45); }
  .ex-panel fieldset { border: 0; margin: 0 0 18px; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .ex-panel legend { padding: 0; margin-bottom: 8px; font-size: 13px; font-weight: 700; }
  .ex-panel .ex-chip { background: var(--bg); height: 34px; }
  .ex-panel select { width: 100%; }
  .ex-main select { height: 38px; padding: 0 10px; border-radius: 10px; border: 1px solid var(--border); color: var(--fg); font-size: 14px;
                    -webkit-appearance: none; appearance: none; padding-right: 30px; background: var(--card) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' fill='none' stroke='%23888' stroke-width='1.7'%3E%3Cpath d='M1 1l4 4 4-4'/%3E%3C/svg%3E") no-repeat right 11px center; }
  .ex-panel-end { display: flex; justify-content: space-between; align-items: center; }
  .ex-reset { background: none; border: 0; padding: 0; color: var(--fg); text-decoration: underline; text-underline-offset: 3px; }
  .ex-done, .ex-showmore { height: 40px; padding: 0 18px; border: 0; border-radius: 10px; background: var(--fg); color: var(--bg); font-weight: 700 !important; font-size: 14px !important; }

  .ex-viewbar { display: flex; align-items: center; gap: 14px; margin: 2px 0 16px; font-size: 13.5px; color: var(--muted); scroll-margin-top: 66px; }
  .ex-count { margin: 0 auto 0 0; } .ex-count b { color: var(--fg); }
  .ex-locate { display: flex; align-items: center; gap: 6px; }
  .ex-near, .ex-drop, .ex-loc-clear, .ex-viewbar select.ex-sort { height: 32px; font-size: 13px !important; }
  .ex-loc b { color: var(--fg); } .ex-locate.is-on .ex-near, .ex-locate.is-on .ex-drop { display: none; }
  .ex-sortby { white-space: nowrap; }
  .ex-pick-hint { margin: 0 0 12px; padding: 10px 14px; border-radius: 10px; font-size: 14px; background: var(--ex-soft); }

  /* the wall: picture, then its label */
  .ex-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 32px 20px; align-items: start; }
  .ex-card { min-width: 0; }
  .ex-img { display: block; aspect-ratio: 4 / 3; border-radius: 10px; background: color-mix(in srgb, var(--fg) 7%, var(--bg)); position: relative; overflow: hidden; }
  .ex-img img { width: 100%; height: 100%; object-fit: cover; display: block; transition: transform .5s; }
  @media (hover: hover) and (prefers-reduced-motion: no-preference) { .ex-card:hover .ex-img img, .ex-hero-art a:hover img { transform: scale(1.05); } }
  .ex-img.ex-noimg { --t: #3b3486; background: var(--t); }
  .ex-noimg[data-hue="1"] { --t: #9d2f4f; } .ex-noimg[data-hue="2"] { --t: #0f5e5b; } .ex-noimg[data-hue="3"] { --t: #8a4b14; }
  .ex-noimg[data-hue="4"] { --t: #274f8d; } .ex-noimg[data-hue="5"] { --t: #5d2f73; }
  .ex-img.ex-noimg::after { content: attr(data-name); position: absolute; inset: auto 14px 12px; color: #fff; font-size: 25px; font-weight: 800; line-height: 1.04;
                            letter-spacing: -.025em; text-wrap: balance; }
  .ex-badge { position: absolute; top: 10px; left: 10px; font-size: 12px; font-weight: 700; padding: 3px 9px; border-radius: 6px; background: #fff; color: #14161d; }
  .ex-badge.ex-closing { background: #b91c1c; color: #fff; }
  .ex-grid[data-when="new"] .ex-badge.ex-new, .ex-grid[data-sort="new"] .ex-badge.ex-new, .ex-grid[data-when="soon"] .ex-badge.ex-soon { display: none; }
  .ex-body { padding-top: 11px; font-size: 13.5px; line-height: 1.45; color: var(--muted); }
  .ex-body h3 { margin: 0 0 3px; font-size: 16.5px; line-height: 1.25; letter-spacing: -.01em; color: var(--fg);
                display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .ex-body a { color: inherit; text-decoration: none; } .ex-body a:hover { text-decoration: underline; text-underline-offset: 2px; }
  .ex-venue > a { color: var(--fg); font-weight: 500; }
  .ex-in::before, .ex-dist:not(:empty)::before, .ex-free::before { content: "·"; margin: 0 5px; color: var(--muted); font-weight: 400; }
  .ex-in, .ex-dist, .ex-free { white-space: nowrap; }
  .ex-dist { color: var(--ex); font-weight: 700; }
  .ex-free { color: var(--fg); font-weight: 600; }
  .ex-open:empty { display: none; }
  .ex-open.is-open { color: var(--ex-open); font-weight: 600; }
  .ex-events { list-style: none; margin: 8px 0 0; padding: 0 0 0 10px; border-left: 2px solid var(--ex); display: grid; gap: 3px; }
  .ex-events a { color: var(--fg); } .ex-events time { font-weight: 700; color: var(--ex); }
  .ex-more { margin-top: 4px; }
  .ex-more summary, .ex-walk summary { cursor: pointer; list-style: none; width: max-content; padding: 3px 0; color: var(--fg); font-weight: 600; font-size: 13px; }
  .ex-more summary::-webkit-details-marker, .ex-walk summary::-webkit-details-marker { display: none; }
  .ex-more summary::after, .ex-walk summary::after { content: ""; display: inline-block; width: 6px; height: 6px; margin: 0 0 3px 7px; border: solid currentColor; border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); }
  .ex-more[open] summary::after, .ex-walk [open] summary::after { transform: rotate(225deg); margin-bottom: -1px; }
  .ex-about { display: none; margin: 8px 0 0; font-size: 13.5px; line-height: 1.5; color: var(--muted); }
  .ex-card:has(.ex-more[open]) .ex-about { display: block; }
  .ex-more dl { margin: 0; display: grid; gap: 4px; } .ex-more dl > div { display: grid; grid-template-columns: 62px 1fr; gap: 8px; }
  .ex-more dt { color: var(--muted); } .ex-more dd { margin: 0; color: var(--fg); } .ex-more dd a { text-decoration: underline; text-underline-offset: 2px; }
  .ex-ghead { grid-column: 1 / -1; margin: 10px 0 -14px; font-size: 21px; letter-spacing: -.02em; }
  .ex-ghead:first-child { margin-top: 0; } .ex-ghead span { color: var(--muted); font-weight: 500; font-size: 13.5px; letter-spacing: 0; margin-left: 10px; }
  .ex-empty { text-align: center; color: var(--muted); padding: 48px 0; }
  .ex-morerow { text-align: center; margin: 36px 0 0; }

  /* list */
  .ex-rows { grid-template-columns: 1fr; gap: 0; }
  .ex-rows .ex-card { display: grid; grid-template-columns: 150px 1fr; gap: 18px; padding: 14px 0; border-bottom: 1px solid var(--border); }
  .ex-rows .ex-body { padding: 0; align-self: center; }
  .ex-rows .ex-img.ex-noimg::after { font-size: 15px; inset: auto 9px 8px; }
  .ex-rows .ex-badge { top: 6px; left: 6px; font-size: 11px; padding: 2px 6px; }
  .ex-rows .ex-ghead { margin: 26px 0 6px; }
  .ex-rows .ex-about { grid-column: 1 / -1; margin: 0; }
  @media (min-width: 900px) {
    body:not(.ex-mapview) .ex-rows .ex-card { grid-template-columns: 170px 1fr 1.1fr; gap: 22px; }
    body:not(.ex-mapview) .ex-rows .ex-about { display: -webkit-box; grid-column: auto; align-self: center; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
    body:not(.ex-mapview) .ex-rows .ex-card:has(.ex-more[open]) .ex-about { display: block; }
  }

  /* map beside its list */
  .ex-mapview .ex-results { display: grid; grid-template-columns: 370px 1fr; gap: 20px; align-items: start; }
  .ex-map { position: relative; }
  .ex-mapview .ex-map { order: 2; position: sticky; top: 66px; }
  .ex-map-canvas { height: calc(100vh - 84px); min-height: 380px; border-radius: 14px; overflow: hidden; background: var(--card); }
  .ex-mapview .ex-rows .ex-card { grid-template-columns: 92px 1fr; gap: 12px; padding: 12px 8px 12px 0; }
  .ex-mapview .ex-rows .ex-img { aspect-ratio: 1; } .ex-mapview .ex-rows .ex-body h3 { font-size: 15px; }
  .ex-mapview .ex-rows .ex-noimg::after { font-size: 12px; } .ex-mapview .ex-rows .ex-badge { display: none; }
  .ex-picking .ex-map-canvas canvas { cursor: crosshair; }
  .ex-pin { min-width: 16px; height: 16px; padding: 0 4px; border-radius: 999px; border: 2px solid #fff; cursor: pointer;
            font: 700 11px/1 system-ui, sans-serif !important; color: #fff; box-shadow: 0 1px 5px rgba(0,0,0,.45); }
  .ex-pin.is-gallery { background: #db2777; } .ex-pin.is-museum { background: #6d28d9; }
  .ex-pin:not(:empty) { height: 22px; min-width: 22px; }
  .ex-pin.is-stop { background: #db2777; height: 26px; min-width: 26px; font-size: 12px !important; }
  .ex-pin.is-origin { background: #2563eb; height: 18px; min-width: 18px; box-shadow: 0 0 0 6px rgba(37,99,235,.25); }
  .ex-pin.is-hot { background: var(--fg); color: var(--bg); z-index: 5; box-shadow: 0 0 0 5px var(--ex); }
  .ex-legend { position: absolute; left: 12px; top: 12px; display: flex; gap: 12px; padding: 6px 11px; border-radius: 8px; background: var(--card); font-size: 12px; font-weight: 600; pointer-events: none; }
  .ex-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; }
  .ex-pop .maplibregl-popup-content { background: var(--card); color: var(--fg); border-radius: 12px; padding: 0; font: 13px/1.4 system-ui, sans-serif; max-height: 320px; overflow-y: auto; }
  .ex-pop .ex-pop-img { width: 100%; height: 120px; object-fit: cover; display: block; } .ex-pop-in { padding: 11px 14px 13px; }
  .ex-pop strong { display: block; font-size: 14px; } .ex-pop em { display: block; font-style: normal; color: var(--muted); }
  .ex-pop ul { margin: 6px 0 0; padding: 0; list-style: none; } .ex-pop li { margin: 5px 0; }
  .ex-pop li a { color: var(--fg); font-weight: 600; } .ex-pop li small { display: block; color: var(--muted); }
  .ex-pop .maplibregl-popup-close-button { width: 26px; height: 26px; margin: 5px; border-radius: 50%; background: rgba(0,0,0,.55); color: #fff; font-size: 16px; }
  .ex-pop .maplibregl-popup-tip { border-top-color: var(--card); border-bottom-color: var(--card); }

  /* walks */
  .ex-walks { margin: 64px 0 0; scroll-margin-top: 70px; } .ex-walkview .ex-walks { margin-top: 8px; }
  .ex-walkview .ex-results, .ex-walkview .ex-bar, .ex-walkview .ex-count, .ex-walkview .ex-sortby,
  .ex-onwalk .ex-count, .ex-onwalk .ex-sortby, .ex-onwalk .ex-legend { display: none; }
  .ex-walkview .ex-viewbar { margin: 16px 0; } .ex-walkview .ex-tab.active { color: var(--muted); border-color: transparent; } .ex-onwalk .ex-locate { margin-right: auto; }
  .ex-loc:empty { display: none; } .ex-walkview .ex-locate { margin-right: auto; }
  .ex-walks h2 { margin: 0 0 6px; font-size: 28px; letter-spacing: -.025em; line-height: 1.15; }
  .ex-walks-lede { color: var(--muted); margin: 0 0 22px; max-width: 64ch; }
  .ex-walk-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 32px 20px; align-items: start; }
  .ex-walk-area { margin: 30px 0 14px; font-size: 19px; } .ex-walk-group:first-of-type .ex-walk-area { margin-top: 0; }
  .ex-walk-top { display: grid; grid-template-columns: 1fr 1fr; gap: 3px; width: 100%; height: 190px; padding: 0; border: 0; border-radius: 12px; overflow: hidden; background: none; }
  .ex-route { width: 100%; height: 100%; background: var(--ex-soft); }
  .ex-route polyline { fill: none; stroke: var(--ex); stroke-width: 2.5; stroke-linejoin: round; } .ex-route circle { fill: var(--ex); } .ex-route text { fill: var(--ex-on); font: 700 11px system-ui, sans-serif; }
  .ex-walk-art { display: grid; grid-template-columns: 1fr 1fr; grid-auto-rows: minmax(0, 1fr); gap: 3px; min-height: 0; background: var(--card); }
  .ex-walk-art img { width: 100%; height: 100%; min-height: 0; object-fit: cover; display: block; } .ex-walk-art img:last-child:nth-child(odd) { grid-column: 1 / -1; }
  .ex-walk-head { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; margin-top: 12px; }
  .ex-walk h4 { margin: 0; font-size: 18px; line-height: 1.25; letter-spacing: -.015em; } .ex-walk h4 span { color: var(--muted); font-weight: 500; font-size: 15px; margin-left: 3px; }
  .ex-walk-free, .ex-walk-paid { flex: none; font-size: 12.5px; font-weight: 700; } .ex-walk-free { color: var(--ex-open); } .ex-walk-paid { color: var(--gold); }
  .ex-walk-fee { font-style: normal; font-weight: 600; font-size: 11px; color: var(--gold); }
  .ex-walk-meta { margin: 3px 0 10px; font-size: 13.5px; color: var(--muted); } .ex-walk-dist { color: var(--ex); font-weight: 700; }
  .ex-walk-actions { display: flex; gap: 16px; align-items: center; margin-bottom: 6px; font-size: 13.5px; font-weight: 600; }
  .ex-walk-actions button, .ex-side-back { height: 34px; padding: 0 14px; border-radius: 9px; border: 1px solid var(--border); background: var(--card); color: var(--fg); font-size: 13.5px !important; font-weight: 600 !important; }
  .ex-walk-actions a { color: var(--fg); text-underline-offset: 3px; }
  .ex-walk ol, .ex-side ol { list-style: none; padding: 0; margin: 10px 0 0; }
  .ex-walk li, .ex-side li { position: relative; display: flex; gap: 12px; padding-bottom: 14px; font-size: 13.5px; line-height: 1.4; }
  .ex-walk li:not(:last-child)::before, .ex-side li:not(:last-child)::before { content: ""; position: absolute; left: 11px; top: 24px; bottom: 0; width: 2px; background: var(--ex-soft); }
  .ex-main li div > strong, .ex-main li div > small, .ex-main li div > span { display: block; } .ex-main li small { color: var(--muted); }
  .ex-walk li a, .ex-side li a { color: inherit; text-underline-offset: 2px; }
  .ex-walk-n { flex: none; width: 24px; height: 24px; border-radius: 50%; background: var(--ex); color: var(--ex-on); font-weight: 700; font-size: 12px; display: grid; place-items: center; }
  .ex-walk-closing { color: var(--gold); font-weight: 600; font-size: 11.5px; } .ex-walk-none { color: var(--muted); }
  .ex-side h3 { margin: 16px 0 2px; font-size: 21px; letter-spacing: -.02em; } .ex-side h3 span { color: var(--muted); font-weight: 500; font-size: 16px; } .ex-side ol { margin-top: 16px; }
  .ex-notes { margin-top: 64px; padding-top: 22px; border-top: 1px solid var(--border); color: var(--muted); font-size: 14px; } .ex-notes p { max-width: 72ch; } .ex-notes a { color: var(--fg); }
  .ex-notes h2 { font-size: 16px; color: var(--fg); margin: 0; }

  @media (max-width: 1080px) { .ex-hero { gap: 28px; } .ex-hero-art { grid-template-columns: 3fr 2fr; } .ex-hero-art a:nth-child(n+4) { display: none; } }
  @media (max-width: 760px) {
    .ex-main { padding: 0 16px 48px; }
    .ex-hero { grid-template-columns: 1fr; gap: 16px; padding: 20px 0 14px; }
    .ex-hero h1 { font-size: 2.05rem; margin-bottom: 8px; } .ex-lede { font-size: 1rem; max-width: none; } .ex-updated { display: none; }
    .ex-hero-art { display: flex; margin: 0 -16px; padding: 0 16px; border-radius: 0; overflow-x: auto; scroll-snap-type: x mandatory; scroll-padding: 16px; scrollbar-width: none; }
    .ex-hero-art a, .ex-hero-art a:first-child { flex: 0 0 62%; height: 168px; border-radius: 10px; scroll-snap-align: start; }
    .ex-hero-art a:nth-child(n+4) { display: block; }
    .ex-hero-art a:first-child span { font-size: 12px; padding: 36px 12px 10px; } .ex-hero-art a:first-child b { font-size: 13px; line-height: 1.3; }
    .ex-tabs { flex-direction: column-reverse; align-items: stretch; gap: 4px; border: 0; }
    .ex-views { margin: 0; } .ex-view { flex: 1; padding: 7px 0; }
    .ex-when { justify-content: space-between; gap: 12px; border-bottom: 1px solid var(--border); } .ex-tab { font-size: 15px !important; }
    /* the search box scrolls away; the chips stay */
    .ex-bar { flex-wrap: wrap; gap: 10px; top: -50px; padding: 12px 0 10px; }
    .ex-q { flex: 1 0 100%; font-size: 16px !important; }
    .ex-chips { flex: 1 1 0; margin-right: -16px; padding-right: 28px; }
    .ex-hero-art { display: none; }   /* title, one sentence, then the filters: the list below has the pictures */
    .ex-filters { order: 0; }
    .ex-panel { left: 0; width: 100%; max-height: 68vh; }
    .ex-viewbar { flex-wrap: wrap; gap: 8px 6px; font-size: 13px; } .ex-sortby span { display: none; } .ex-sortby select { max-width: 104px; }
    .ex-near, .ex-drop, .ex-loc-clear, .ex-viewbar select.ex-sort { height: 36px; } .ex-near, .ex-drop { padding: 0 10px; }
    .ex-grid:not(.ex-rows) .ex-noimg { aspect-ratio: 5 / 2; }
    .ex-grid:not(.ex-rows) { grid-template-columns: 1fr; gap: 28px; }
    .ex-body h3 { font-size: 17.5px; }
    .ex-rows .ex-card { grid-template-columns: 104px 1fr; gap: 14px; } .ex-rows .ex-img { aspect-ratio: 1; align-self: start; } .ex-rows .ex-body h3 { font-size: 15.5px; }
    .ex-rows .ex-badge { display: none; }
    .ex-mapview .ex-results { grid-template-columns: 1fr; } .ex-mapview .ex-map { order: 0; position: relative; top: 0; } .ex-map-canvas { height: 58vh; border-radius: 12px; }
    .ex-walk-list { grid-template-columns: 1fr; } .ex-walk-top { height: 170px; }
  }
"""

JS = near_words.add_to("""<script>
(function () {
  var cards = [].slice.call(document.querySelectorAll('.ex-card'));
  var grid = document.querySelector('.ex-grid');
  var q = document.querySelector('.ex-q'), hood = document.querySelector('.ex-hood'), sort = document.querySelector('.ex-sort');
  var STEP = 24, limit = STEP, moreRow = document.querySelector('.ex-morerow'), moreBtn = document.querySelector('.ex-showmore');
  var panel = document.querySelector('.ex-panel'), filtersBtn = document.querySelector('.ex-filters');
  var countEl = document.querySelector('.ex-count'), empty = document.querySelector('.ex-empty');
  var state = {when: 'on', kind: '', open: '', free: '', ev: '', area: '', cat: ''};
  var AREAS = %s;
  var origin = null, lastSort = 'new';
  var locBox = document.querySelector('.ex-locate'), locText = document.querySelector('.ex-loc'), locClear = document.querySelector('.ex-loc-clear');
  function km(a, b) {
    var r = Math.PI / 180, dl = (b[0] - a[0]) * r, dg = (b[1] - a[1]) * r;
    var h = Math.sin(dl / 2) * Math.sin(dl / 2) + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dg / 2) * Math.sin(dg / 2);
    return 12742 * Math.asin(Math.sqrt(h));
  }
  function miles(k) { var m = k * 0.621371; return m < 0.1 ? 'under 0.1 mi' : (m < 10 ? m.toFixed(1) : Math.round(m)) + ' mi'; }
  function nyNow() {
    var p = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', weekday: 'short', hour: 'numeric', minute: 'numeric', hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(new Date());
    var o = {}; p.forEach(function (x) { o[x.type] = x.value; });
    return {day: ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].indexOf(o.weekday), min: (+o.hour) * 60 + (+o.minute), iso: o.year + '-' + o.month + '-' + o.day};
  }
  var NAMES = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
  function clock(m) { var h = Math.floor(m / 60), mm = m % 60, s = h < 12 || h === 24 ? 'am' : 'pm'; h = h % 12 || 12; return h + (mm ? ':' + (mm < 10 ? '0' : '') + mm : '') + s; }
  function openState(card, now) {
    var raw = card.getAttribute('data-hours'); if (!raw) return null;
    var hrs; try { hrs = JSON.parse(raw); } catch (e) { return null; }
    var today = hrs[now.day] || [];
    for (var i = 0; i < today.length; i++) if (now.min >= today[i][0] && now.min < today[i][1]) return {open: true, text: 'Open until ' + clock(today[i][1])};
    for (var d = 0; d < 8; d++) {
      var wd = (now.day + d) % 7, spans = hrs[wd] || [];
      for (var j = 0; j < spans.length; j++) if (d > 0 || spans[j][0] > now.min)
        return {open: false, text: 'Closed · opens ' + (d === 0 ? 'today' : d === 1 ? 'tomorrow' : NAMES[wd]) + ' ' + clock(spans[j][0])};
    }
    return {open: false, text: 'Closed'};
  }
  var now = nyNow();
  cards.forEach(function (c) {
    var st = openState(c, now); c._open = st && st.open;
    var el = c.querySelector('.ex-open');
    if (st && el) {
      var typ = c.querySelector('.ex-hours[data-typical="1"]');
      el.textContent = !typ ? st.text : st.open ? st.text.replace('Open', 'Usually open') : st.text.replace('opens', 'usually opens');
      el.className = 'ex-open ' + (st.open ? 'is-open' : 'is-closed');
    }
    c._q = c.getAttribute('data-q'); c._status = c.getAttribute('data-status');
  });
  function match(c) {
    var s = c._status;
    if (state.when === 'on' && s === 'soon') return false;
    if (state.when && state.when !== 'on' && s !== state.when) return false;
    if (state.kind && c.getAttribute('data-kind') !== state.kind) return false;
    if (state.open && !c._open) return false;
    if (state.free && c.getAttribute('data-free') !== '1') return false;
    if (state.ev && c.getAttribute('data-ev') !== '1') return false;
    if (state.area && c.getAttribute('data-area') !== state.area) return false;
    if (hood.value && c.getAttribute('data-hood') !== hood.value) return false;
    if (state.cat && (' ' + c.getAttribute('data-cats') + ' ').indexOf(' ' + state.cat + ' ') < 0) return false;
    var t = q.value.trim().toLowerCase();
    if (t && t.split(/\\s+/).some(function (w, i, all) { return c._q.indexOf(w) < 0 && !nearWord(c._w = c._w || flatWords(c._q), w, i, all); })) return false;
    return true;
  }
  var hoodN = {};  /* shows per neighborhood, biggest group first */
  function key(c) {
    if (sort.value === 'closing') return (c.getAttribute('data-end') || '9999') + c._q;
    if (sort.value === 'az') return c.querySelector('.ex-venue a').textContent.toLowerCase() + ' ' + c._q;
    if (sort.value === 'near') return c._d == null ? 'z' : String(100000 + Math.round(c._d * 1000));
    if (sort.value === 'hood') { var ai = AREAS.indexOf(c.getAttribute('data-area')); return String(100 + (ai < 0 ? 99 : ai)) + '|' + (c.getAttribute('data-hood') ? 10000 - hoodN[c.getAttribute('data-area') + '|' + c.getAttribute('data-hood')] : 'z') + '|' +
      (c.getAttribute('data-hood') || '~') + '|' + c.querySelector('.ex-venue a').textContent.toLowerCase(); }
    if (state.when === 'soon') return c.getAttribute('data-start');
    return String(99999999 - +(c.getAttribute('data-start') || '0000-00-00').replace(/-/g, ''));
  }
  function apply(push, keep) {
    if (!keep) limit = STEP;
    grid.setAttribute('data-when', state.when); grid.setAttribute('data-sort', sort.value);
    var walkView = document.body.classList.contains('ex-walkview');
    var shown = cards.filter(match);
    cards.forEach(function (c) { c.hidden = true; });
    hoodN = {}; shown.forEach(function (c) { var g = c.getAttribute('data-area') + '|' + c.getAttribute('data-hood'); hoodN[g] = (hoodN[g] || 0) + 1; });
    shown.sort(function (a, b) { return key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0; });
    [].forEach.call(grid.querySelectorAll('.ex-ghead'), function (g) { g.remove(); });
    var lastGroup = null;
    shown.slice(0, limit).forEach(function (c) {
      c.hidden = false;
      if (sort.value === 'hood') {
        var a = c.getAttribute('data-area'), hd = c.getAttribute('data-hood') || 'Elsewhere', g = a + '|' + hd;
        if (g !== lastGroup) {
          var n = shown.filter(function (x) { return x.getAttribute('data-area') + '|' + (x.getAttribute('data-hood') || 'Elsewhere') === g; }).length;
          var head = document.createElement('h3'); head.className = 'ex-ghead';
          head.innerHTML = '';
          head.appendChild(document.createTextNode(hd));
          var sub = document.createElement('span'); sub.textContent = (a ? a + ' · ' : '') + n + (n === 1 ? ' show' : ' shows');
          head.appendChild(sub); grid.appendChild(head); lastGroup = g;
        }
      }
      grid.appendChild(c);
    });
    [].forEach.call(hood.querySelectorAll('optgroup'), function (og) { og.hidden = !!state.area && og.getAttribute('data-area') !== state.area; });
    var walkGroups = document.querySelectorAll('.ex-walk-group'), walkNone = document.querySelector('.ex-walk-none');
    [].forEach.call(walkGroups, function (g) { g.hidden = !walkView && !!state.area && g.getAttribute('data-area') !== state.area; });
    if (walkNone) walkNone.hidden = [].some.call(walkGroups, function (g) { return !g.hidden; });
    countEl.innerHTML = '<b>' + shown.length + '</b> ' + (shown.length === 1 ? 'show' : 'shows');
    moreRow.hidden = shown.length <= limit; moreBtn.textContent = 'Show ' + Math.min(STEP, shown.length - limit) + ' more of ' + shown.length;
    var n = (state.kind ? 1 : 0) + (state.ev ? 1 : 0) + (state.cat ? 1 : 0) + (hood.value ? 1 : 0), nb = filtersBtn.querySelector('b');
    nb.textContent = n; nb.hidden = !n;
    empty.hidden = shown.length > 0;
    document.dispatchEvent(new CustomEvent('ex:filtered', {detail: shown}));
    if (push !== false) {
      var p = new URLSearchParams();
      Object.keys(state).forEach(function (k) { if (state[k] && !(k === 'when' && state[k] === 'on')) p.set(k, state[k]); });
      if (document.body.classList.contains('ex-mapview')) p.set('view', 'map');
      else if (document.body.classList.contains('ex-walkview')) p.set('view', 'walks');
      else if (grid.classList.contains('ex-rows')) p.set('view', 'list');
      if (hood.value) p.set('hood', hood.value); if (q.value.trim()) p.set('q', q.value.trim()); if (sort.value !== 'new') p.set('sort', sort.value);
      history.replaceState(null, '', p.toString() ? '#' + p.toString() : location.pathname);
    }
  }
  function sync() {
    document.querySelectorAll('.ex-chip').forEach(function (b) {
      var on = state[b.dataset.group] === b.dataset.value; b.classList.toggle('active', on); b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  function openPanel(on) { panel.hidden = !on; filtersBtn.setAttribute('aria-expanded', on ? 'true' : 'false'); }
  filtersBtn.addEventListener('click', function () { openPanel(panel.hidden); });
  document.querySelector('.ex-done').addEventListener('click', function () { openPanel(false); document.querySelector('.ex-viewbar').scrollIntoView({behavior: 'smooth'}); });
  document.addEventListener('click', function (e) { if (!panel.hidden && !e.target.closest('.ex-bar')) openPanel(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) { openPanel(false); filtersBtn.focus(); } });
  moreBtn.addEventListener('click', function () {
    var from = limit; limit += STEP; apply(true, true);
    var next = [].filter.call(grid.children, function (c) { return c.classList.contains('ex-card') && !c.hidden; })[from];
    if (next) next.querySelector('h3 a').focus({preventScroll: true});
  });
  document.querySelectorAll('.ex-chip').forEach(function (b) {
    b.addEventListener('click', function () {
      var g = b.dataset.group, v = b.dataset.value;
      if (g === 'when' && document.body.classList.contains('ex-walkview')) { state.when = v; sync(); document.querySelector('.ex-view[data-view="grid"]').click(); return; }
      state[g] = state[g] === v ? (g === 'when' ? 'on' : '') : v;
      if (g === 'ev' && state.ev && state.when === 'on') state.when = '';
      if (g === 'area' && hood.value) {
        var og = hood.options[hood.selectedIndex].parentNode;
        if (state.area && og.getAttribute('data-area') !== state.area) hood.value = '';
      }
      sync(); apply();
    });
  });
  [q, hood].forEach(function (el) { el.addEventListener(el === q ? 'input' : 'change', function () { apply(); }); });
  sort.addEventListener('change', function () {
    if (sort.value === 'near' && !origin) { sort.value = lastSort; document.querySelector('.ex-near').click(); return; }
    lastSort = sort.value; apply();
  });
  document.querySelectorAll('.ex-reset').forEach(function (b) { b.addEventListener('click', function () {
    state = {when: 'on', kind: '', open: '', free: '', ev: '', area: '', cat: ''}; q.value = ''; hood.value = '';
    sort.value = lastSort = origin ? 'near' : 'new'; sync(); apply();
  }); });
  /* Near me / drop a pin: distance on every card, nearest first, closest walk first */
  function setOrigin(o) {
    origin = o;
    locBox.classList.toggle('is-on', !!o); locClear.hidden = !o;
    cards.forEach(function (c) {
      var d = c.querySelector('.ex-dist');
      c._d = o && c.dataset.lat ? km([o.lat, o.lng], [+c.dataset.lat, +c.dataset.lng]) : null;
      if (d) d.textContent = c._d == null ? '' : miles(c._d);
    });
    if (o) { sort.value = 'near'; locText.innerHTML = 'Near <b></b>'; locText.querySelector('b').textContent = o.label; }
    else { if (sort.value === 'near') sort.value = 'new'; lastSort = sort.value; locText.textContent = ''; }
    [].forEach.call(document.querySelectorAll('.ex-walk-group'), function (g) {
      var list = g.querySelector('.ex-walk-list'), ws = [].slice.call(list.children);
      ws.forEach(function (w) {
        var stops = JSON.parse(w.getAttribute('data-stops')), best = null;
        if (o) stops.forEach(function (st) { var k = km([o.lat, o.lng], st.ll); if (best == null || k < best) best = k; });
        w._d = best; w.querySelector('.ex-walk-dist').textContent = best == null ? '' : ' · starts ' + miles(best) + ' away';
      });
      ws.sort(function (a, b) { return o ? a._d - b._d : a.dataset.walk - b.dataset.walk; }).forEach(function (w) { list.appendChild(w); });
      g._d = o ? Math.min.apply(null, ws.map(function (w) { return w._d; })) : +ws[0].dataset.walk;
    });
    var box = document.querySelector('#walks');
    if (box) {
      [].slice.call(document.querySelectorAll('.ex-walk-group')).sort(function (a, b) { return a._d - b._d; })
        .forEach(function (g) { box.appendChild(g); });
    }
    document.dispatchEvent(new CustomEvent('ex:origin', {detail: o}));
    apply();
  }
  document.querySelector('.ex-near').addEventListener('click', function () {
    if (!navigator.geolocation) { locText.textContent = 'Location is not available in this browser. Try Drop a pin.'; return; }
    locText.textContent = 'Finding you…';
    navigator.geolocation.getCurrentPosition(function (p) { setOrigin({lat: p.coords.latitude, lng: p.coords.longitude, label: 'your location'}); },
      function () { locText.textContent = 'Could not get your location. Try Drop a pin.'; }, {enableHighAccuracy: true, timeout: 10000, maximumAge: 300000});
  });
  document.querySelector('.ex-drop').addEventListener('click', function () { document.dispatchEvent(new CustomEvent('ex:droppin')); });
  document.addEventListener('ex:view', function () { apply(); });
  document.addEventListener('ex:ask', function () { document.dispatchEvent(new CustomEvent('ex:filtered', {detail: cards.filter(match)})); });
  document.addEventListener('ex:pinned', function (e) { setOrigin({lat: e.detail.lat, lng: e.detail.lng, label: 'your pin'}); });
  locClear.addEventListener('click', function () { setOrigin(null); });
  var h = new URLSearchParams(location.hash.slice(1));
  Object.keys(state).forEach(function (k) { if (h.get(k)) state[k] = h.get(k); });
  if (h.get('hood')) hood.value = h.get('hood'); if (h.get('q')) q.value = h.get('q'); if (h.get('sort')) sort.value = h.get('sort');
  if (sort.value === 'near') sort.value = 'new';
  lastSort = sort.value; sync(); apply(false);
  var nav = document.querySelector('.hub-nav-links') || document.querySelector('.hub-nav'), cur = nav && nav.querySelector('.active');
  if (cur) nav.scrollLeft = cur.offsetLeft - nav.offsetLeft - (nav.clientWidth - cur.offsetWidth) / 2;
})();
</script>
<script>
(function () {
  /* Map view: one pin per venue among the filtered shows; walks draw a numbered route. MapLibre loads on first use. */
  var JS_URL = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js', CSS_URL = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css';
  var box = document.querySelector('.ex-map'), canvas = document.querySelector('.ex-map-canvas'), grid = document.querySelector('.ex-grid');
  if (!box) return;
  var map = null, loading = null, markers = [], route = null, walkOn = null, originMarker = null, originLL = null, picking = false;
  var hint = document.querySelector('.ex-pick-hint');
  var last = [], byVenue = {}, side = null, ready = false;
  var list = document.querySelector('.ex-list');
  function dark() { return document.documentElement.getAttribute('data-theme') !== 'light'; }
  function style() { return 'https://basemaps.cartocdn.com/gl/' + (dark() ? 'dark-matter' : 'positron') + '-gl-style/style.json'; }
  function esc(t) { var d = document.createElement('div'); d.textContent = t; return d.innerHTML; }
  function load() {
    if (loading) return loading;
    loading = new Promise(function (ok, fail) {
      var l = document.createElement('link'); l.rel = 'stylesheet'; l.href = CSS_URL; document.head.appendChild(l);
      var sc = document.createElement('script'); sc.src = JS_URL; sc.onload = ok; sc.onerror = fail; document.head.appendChild(sc);
    }).then(function () {
      var first = last.filter(function (c) { return c.dataset.lat; })[0];
      map = new maplibregl.Map({container: canvas, style: style(), attributionControl: {compact: true},
                                center: first ? [+first.dataset.lng, +first.dataset.lat] : [0, 0], zoom: 12});
      map.addControl(new maplibregl.NavigationControl({showCompass: false}), 'top-right');
      map.on('click', function (e) {
        if (!picking) return;
        picking = false; document.body.classList.remove('ex-picking'); if (hint) hint.hidden = true;
        document.dispatchEvent(new CustomEvent('ex:pinned', {detail: {lat: e.lngLat.lat, lng: e.lngLat.lng}}));
      });
      map.on('load', function () { ready = true; if (walkOn) drawRoute(); });
    });
    return loading;
  }
  function clear() {
    markers.forEach(function (m) { m.remove(); }); markers = []; byVenue = {};
    if (route && map.getLayer('ex-route')) { map.removeLayer('ex-route'); map.removeSource('ex-route'); } route = null;
  }
  function pin(ll, label, cls, html) {
    var el = document.createElement('button'); el.type = 'button'; el.className = 'ex-pin ' + cls; el.textContent = label;
    el.setAttribute('aria-label', html.replace(/<[^>]+>/g, ' ').slice(0, 80));
    var m = new maplibregl.Marker({element: el}).setLngLat(ll)
      .setPopup(new maplibregl.Popup({offset: 14, maxWidth: '270px', className: 'ex-pop'}).setHTML(html)).addTo(map);
    markers.push(m); return m;
  }
  function spread(lls) {  /* galleries in one building: fan their pins out in a small ring so each can be tapped */
    var seen = {};
    lls.forEach(function (x) { var k = x[0].toFixed(5) + ',' + x[1].toFixed(5); (seen[k] = seen[k] || []).push(x); });
    return lls.map(function (x) {
      var k = x[0].toFixed(5) + ',' + x[1].toFixed(5), grp = seen[k], i = grp.indexOf(x);
      if (grp.length < 2) return x;
      var a = 2 * Math.PI * i / grp.length, r = 0.0002;
      return [x[0] + r * Math.cos(a) / Math.cos(x[1] * Math.PI / 180), x[1] + r * Math.sin(a)];
    });
  }
  function fit(lls) {
    if (!lls.length) return;
    var b = new maplibregl.LngLatBounds(lls[0], lls[0]); lls.forEach(function (x) { b.extend(x); });
    map.fitBounds(b, {padding: 50, maxZoom: 17, duration: 0});
  }
  function drawVenues(cards) {
    clear(); walkOn = null; closeSide();
    var by = {}, order = [];
    cards.forEach(function (c) {
      if (!c.dataset.lat) return;
      var v = c.dataset.venue; if (!by[v]) { by[v] = {ll: [+c.dataset.lng, +c.dataset.lat], cards: []}; order.push(v); }
      by[v].cards.push(c);
    });
    var placed = spread(order.map(function (v) { return by[v].ll; }));
    order.forEach(function (v, vi) {
      var x = by[v], kind = x.cards[0].dataset.kind;
      var rows = x.cards.slice(0, 6).map(function (c) {
        var a = c.querySelector('h3 a'), w = c.querySelector('.ex-dates');
        return '<li><a href="' + a.getAttribute('href') + '" target="_blank" rel="noopener">' + esc(a.textContent) + '</a>' +
               (w ? '<small>' + esc(w.textContent) + '</small>' : '') + '</li>';
      }).join('') + (x.cards.length > 6 ? '<li><small>+' + (x.cards.length - 6) + ' more</small></li>' : '');
      var open = x.cards[0].querySelector('.ex-open'), im = x.cards.map(function (c) { return c.querySelector('.ex-img img'); }).filter(Boolean)[0];
      byVenue[v] = pin(placed[vi], x.cards.length > 1 ? String(x.cards.length) : '', kind === 'museum' ? 'is-museum' : 'is-gallery',
          (im ? '<img class="ex-pop-img" referrerpolicy="no-referrer" alt="" onerror="this.remove()" src="' + esc(im.getAttribute('src')).replace(/"/g, '&quot;') + '">' : '') + '<div class="ex-pop-in"><strong>' + esc(v) + '</strong>' + (open && open.textContent ? '<em>' + esc(open.textContent) + '</em>' : '') + '<ul>' + rows + '</ul></div>');
    });
    var lls = order.map(function (v) { return by[v].ll; });
    if (originLL && lls.length) {  /* around the spot: it and the dozen nearest venues */
      lls = lls.slice().sort(function (a, b) { return d2(a) - d2(b); }).slice(0, 12).concat([originLL]);
    }
    else if (lls.length > 30) {  /* open on where most of them are; the far ones are a zoom away */
      var q = function (i, p) { var v = lls.map(function (x) { return x[i]; }).sort(function (a, b) { return a - b; }); return v[Math.round(p * (v.length - 1))]; };
      lls = [[q(0, .05), q(1, .06)], [q(0, .93), q(1, .92)]];
    }
    fit(lls);
  }
  function d2(x) { var dx = (x[0] - originLL[0]) * Math.cos(originLL[1] * Math.PI / 180), dy = x[1] - originLL[1]; return dx * dx + dy * dy; }
  function closeSide() { if (side) { side.remove(); side = null; } list.hidden = false; document.body.classList.remove('ex-onwalk'); }
  function openSide(det) {
    closeSide(); list.hidden = true; document.body.classList.add('ex-onwalk');
    side = document.createElement('div'); side.className = 'ex-side';
    side.innerHTML = '<button type="button" class="ex-side-back">← Back to all shows</button><h3></h3>';
    side.querySelector('h3').innerHTML = det.querySelector('h4').innerHTML;
    side.appendChild(det.querySelector('.ex-walk-meta').cloneNode(true));
    var go = document.createElement('p'); go.className = 'ex-walk-actions'; go.appendChild(det.querySelector('.ex-walk-actions a').cloneNode(true)); side.appendChild(go);
    side.appendChild(det.querySelector('ol').cloneNode(true));
    side.querySelector('.ex-side-back').addEventListener('click', function () { drawVenues(last); });
    list.parentNode.appendChild(side);
  }
  var routeLLs = [];
  function drawRoute() {  /* pins show at once; the line waits for the map's own style */
    if (route) return;
    map.addSource('ex-route', {type: 'geojson', data: {type: 'Feature', geometry: {type: 'LineString', coordinates: routeLLs}}});
    map.addLayer({id: 'ex-route', type: 'line', source: 'ex-route', paint: {'line-color': '#db2777', 'line-width': 3, 'line-dasharray': [2, 1.5]}});
    route = true;
  }
  function drawWalk(det) {
    clear(); walkOn = det; openSide(det);
    var stops = JSON.parse(det.getAttribute('data-stops')), lls = spread(stops.map(function (s) { return [s.ll[1], s.ll[0]]; }));
    routeLLs = lls; if (ready) drawRoute();
    stops.forEach(function (s, i) { pin(lls[i], String(i + 1), 'is-stop', '<div class="ex-pop-in"><strong>' + (i + 1) + '. ' + esc(s.n) + '</strong></div>'); });
    fit(lls);
  }
  function drawOrigin() {
    if (!map) return;
    if (originMarker) { originMarker.remove(); originMarker = null; }
    if (!originLL) return;
    var el = document.createElement('div'); el.className = 'ex-pin is-origin'; el.setAttribute('aria-label', 'Your spot');
    originMarker = new maplibregl.Marker({element: el}).setLngLat(originLL).addTo(map);
  }
  document.addEventListener('ex:origin', function (e) {
    originLL = e.detail ? [e.detail.lng, e.detail.lat] : null; drawOrigin();
    if (map && !walkOn && document.body.classList.contains('ex-mapview')) drawVenues(last);
  });
  document.addEventListener('ex:droppin', function () {
    picking = true; document.body.classList.add('ex-picking'); if (hint) hint.hidden = false;
    show('map');
    document.querySelector('.ex-viewbar').scrollIntoView({behavior: 'smooth'});
  });
  function show(mode, det) {
    var on = mode === 'map', body = document.body.classList;
    body.toggle('ex-mapview', on); body.toggle('ex-walkview', mode === 'walks');
    box.hidden = !on; if (!on) { walkOn = null; closeSide(); }
    grid.classList.toggle('ex-rows', mode === 'list' || on);
    if (!on && picking) { picking = false; body.remove('ex-picking'); if (hint) hint.hidden = true; }
    document.querySelectorAll('.ex-view[data-view]').forEach(function (b) {
      var a = b.dataset.view === mode; b.classList.toggle('active', a); b.setAttribute('aria-pressed', a ? 'true' : 'false');
    });
    document.dispatchEvent(new CustomEvent('ex:view'));
    if (!on) return;
    load().then(function () { map.resize(); det ? drawWalk(det) : drawVenues(last); drawOrigin(); })
          .catch(function () { canvas.textContent = 'The map could not load. Check your connection and try again.'; });
  }
  /* a row and its pin point at each other */
  function hot(card, on) { var m = card && byVenue[card.dataset.venue]; if (m) m.getElement().classList.toggle('is-hot', on); }
  grid.addEventListener('mouseover', function (e) { hot(e.target.closest('.ex-card'), true); });
  grid.addEventListener('mouseout', function (e) { hot(e.target.closest('.ex-card'), false); });
  document.addEventListener('ex:filtered', function (e) {
    last = e.detail; if (map && document.body.classList.contains('ex-mapview') && !walkOn) drawVenues(last);
  });
  document.dispatchEvent(new CustomEvent('ex:ask'));
  document.querySelectorAll('.ex-view[data-view]').forEach(function (b) {
    b.addEventListener('click', function () { show(b.dataset.view); });
  });
  document.querySelectorAll('.ex-walk-map').forEach(function (b) {
    b.addEventListener('click', function () {
      var det = document.querySelector('.ex-walk[data-walk="' + b.dataset.walk + '"]');
      show('map', det); document.querySelector('.ex-viewbar').scrollIntoView({behavior: 'smooth'});
    });
  });
  new MutationObserver(function () { if (map) { map.setStyle(style()); map.once('styledata', function () {
    if (walkOn) drawWalk(walkOn); }); } }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
  var v0 = new URLSearchParams(location.hash.slice(1)).get('view');
  if (v0 === 'map' || v0 === 'list' || v0 === 'walks') show(v0);
  else if (location.hash === '#walks' && document.querySelector('.ex-walks')) show('walks');
})();
</script>""")

JS = JS.replace("var AREAS = %s;", "var AREAS = " + json.dumps(list(AREA_ORDER)) + ";")


def build(dated=None, today=None, snapshot=None, venues_data=None):
    """Shows ready to render, with the site's own openings and talks attached."""
    today = today or datetime.now(_eastern()).date()
    snapshot = snapshot if snapshot is not None else load_snapshot()
    venues_data = venues_data or load_venues()
    return attach_events(collect(snapshot, venues_data, today), dated, today)
