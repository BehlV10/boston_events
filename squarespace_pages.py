"""Squarespace events pages, read the way a visitor sees them.

Squarespace's robots.txt closes the calendar's data addresses (?format=json, ?month=, /api/) and leaves the events page
itself open. page_items() reads that page and returns the same fields the JSON copy has (title, startDate, endDate,
fullUrl, assetUrl, originalSize, excerpt, body, location), so a source's own rules work on either. Three layouts:

  event list      <article class="eventlist-event eventlist-event--upcoming">, the usual one. All upcoming events.
  older template  <article class="eventlist-event"> with the times in one line ("1:25pm - 4:45pm").
  month calendar  drawn by a script, with a plain list of the same month in <noscript> for browsers without one. A few
                  templates leave that list out: their page names no events and page_items() finds none.

A list often shows an event's short excerpt in place of its full text, which is where the price tends to be. fetch_items()
then reads those events' own pages, once a week each and a second apart.

Times are the ones printed on the page, in the timezone the caller gives. The JSON counts from the site's own timezone
setting, which some venues have wrong.

The same file is used by the NYC and Boston sites: change both copies.
"""
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

_CLOCK = r"\d{1,2}(?::\d\d)?\s*[ap]\.?m\b|\d{1,2}:\d\d"
_CLOCK_RE = re.compile(r"(\d{1,2})(?::(\d\d))?\s*(?:([ap])\.?m\b)?", re.I)
_DAY = r"[A-Z][a-z]+ \d{1,2}, \d{4}"
_STAMP_RE = re.compile(rf"(?:({_DAY})\D{{0,4}}?)?({_CLOCK})", re.I)


def _text(node):
    return " ".join(node.get_text().split()) if node else ""


def _clock(text):
    """(hour, minute) of a printed time, or None."""
    m = _CLOCK_RE.search(text or "")
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    return (hour, minute) if hour < 24 and minute < 60 else None


def _day(text):
    for fmt, part in (("%Y-%m-%d", (text or "")[:10]), ("%B %d, %Y", text), ("%b %d, %Y", text)):
        try:
            return datetime.strptime(part or "", fmt).date()
        except ValueError:
            continue
    return None


def _span(line):
    """((day, clock), (day, clock)) from "Sunday, December 20, 2026, 10:00 AM – 4:00 PM"; None for what isn't there."""
    line = " ".join((line or "").split())
    stamps, day = [], None
    for m in _STAMP_RE.finditer(line):
        day = _day(m.group(1)) or day
        stamps.append((day, _clock(m.group(2))))
    if not stamps or not all(stamps[0]):
        return None, None
    return stamps[0], stamps[1] if len(stamps) > 1 else None


def _millis(stamp, tz):
    if not stamp or not all(stamp):
        return None
    day, clock = stamp
    return int(datetime(day.year, day.month, day.day, *clock, tzinfo=tz).astimezone(timezone.utc).timestamp() * 1000)


def _article_span(art):
    """The start and end an event list prints. The times come twice, in 12 and 24 hours: the first form is read."""
    days = [d for d in (_day(t.get("datetime")) for t in art.select("time.event-date[datetime]")) if d]
    if not days:
        return _span(f'{_text(art.select_one("time.eventlist-meta-date, .eventlist-meta-date"))}, '
                     f'{_text(art.select_one("time.event-time-12hr, time.event-time-localized"))}')
    first = art.select_one("time.event-time-localized-start, time.event-time-12hr-start")
    if first:  # one day, a start and an end
        last = art.select_one("time.event-time-localized-end, time.event-time-12hr-end")
        end = (days[0], _clock(_text(last))) if last else None
        return (days[0], _clock(_text(first))), end
    times = [_clock(_text(t)) for t in art.select("time.event-time-localized, time.event-time-12hr")]
    if not times:
        return None, None
    return (days[0], times[0]), (days[-1], times[1]) if len(times) > 1 else None


def _photo(img):
    if not img:
        return {}
    src = img.get("data-src") or img.get("data-image") or img.get("src") or ""
    return {"assetUrl": src, "originalSize": img.get("data-image-dimensions") or ""} if src.startswith("http") else {}


def _article_place(art):
    """The hall's name, and its street address from the Google Calendar link, which keeps the parts apart."""
    box = art.select_one(".eventlist-meta-address")
    if not box:
        return {}
    lines = [" ".join(s.split()) for s in box.stripped_strings]
    out = {}
    parts = []
    export = art.select_one("a.eventlist-meta-export-google[href]")
    if export:
        parts = [p.strip() for p in (parse_qs(urlparse(export["href"]).query).get("location") or [""])[0].split(",")]
    elif box.select_one("a[href*='maps.google']"):
        parts = [(parse_qs(urlparse(box.select_one("a[href*='maps.google']")["href"]).query).get("q") or [""])[0].strip()]
    parts = [re.sub(r"\s*(?:United States|USA)$", "", " ".join(p.split())).strip(" ,") for p in parts]
    parts = [p for p in parts if p]
    if parts:
        out = {"addressLine1": parts[0], "addressLine2": ", ".join(parts[1:])}
    if lines and lines[0] != "(map)" and lines[0] != out.get("addressLine1"):
        out["addressTitle"] = lines[0]
    return out


def _articles(soup, tz):
    for art in soup.select("article.eventlist-event"):
        marks = art.get("class") or []
        if "eventlist-event--past" in marks:
            continue
        link = art.select_one("a.eventlist-title-link[href], .eventlist-title a[href], .entry-title a[href]")
        start, end = _article_span(art)
        excerpt, body = art.select_one(".eventlist-excerpt"), art.select_one(".eventlist-description")
        yield {
            "title": _text(link), "fullUrl": link["href"] if link else "",
            "startDate": _millis(start, tz), "endDate": _millis(end, tz),
            "excerpt": excerpt.decode_contents() if excerpt else "", "body": body.decode_contents() if body else "",
            "location": _article_place(art), "upcoming": "eventlist-event--upcoming" in marks, "short": body is None, "text": " ".join(art.get_text(" ").split()),
            **_photo(art.select_one("img.eventlist-thumbnail, .main-image img, a.eventlist-column-thumbnail img")),
        }


def _month_list(soup, tz):
    """The month calendar's <noscript> list: title, picture, one line with the date and times, the place, the text."""
    for entry in soup.select("noscript > ul > li"):
        link = entry.select_one("h1 a[href]")
        boxes = entry.find_all("div", recursive=False)
        at = next((i for i, b in enumerate(boxes) if _span(_text(b))[0]), None)
        if not link or at is None:
            continue
        start, end = _span(_text(boxes[at]))
        lines, rest = [], boxes[at + 1:]
        if rest and rest[0].find("ul", recursive=False):
            lines = [_text(li) for li in rest.pop(0).select("li")]
            lines = [x for x in lines if x and x not in ("United States", "USA")]
        place = {}
        if len(lines) > 2:
            place["addressTitle"] = lines.pop(0)
        elif lines and not re.search(r"\d", lines[0]):
            place["addressTitle"] = lines.pop(0)
        if lines:
            place.update(addressLine1=lines[0], addressLine2=", ".join(lines[1:]))
        words = [b for b in rest if not b.select_one("a[href^='?category='], a[href^='?tag=']")]
        yield {
            "title": _text(link), "fullUrl": link["href"], "startDate": _millis(start, tz), "endDate": _millis(end, tz),
            "excerpt": words[0].decode_contents() if words else "", "body": "", "location": place,
            "upcoming": False, "short": True, "text": " ".join(entry.get_text(" ").split()),
            **_photo(entry.select_one("img")),
        }


def page_items(page, tz, now=None):
    """The events on a Squarespace events page that are still to come or still going, in the page's order. An event
    without a title, a link or a printed start is left out. An end that isn't after its start is dropped. "short" marks
    an event whose full text the page doesn't print; "text" is everything it does print about it."""
    now = (now or datetime.now(timezone.utc)).timestamp() * 1000
    soup = BeautifulSoup(page, "html.parser")
    items = []
    for item in [*_articles(soup, tz), *_month_list(soup, tz)]:
        if not (item["title"] and item["fullUrl"] and item["startDate"]):
            continue
        if item["endDate"] and item["endDate"] <= item["startDate"]:
            item["endDate"] = None
        if not item["upcoming"] and max(item["startDate"] + 12 * 3600 * 1000, item["endDate"] or 0) < now:
            continue  # only the usual list says itself which events are over
        items.append(item)
    return items


EVENT_PAGE_DAYS = 7       # an event's own page is read again after this long
EVENT_PAGES_PER_RUN = 100  # per source
EVENT_PAGE_GAP = 1.0      # seconds between two pages of one site


def event_text(page):
    """What an event's own page says about it, escaped like the text of a page's HTML. The page's footer is left out:
    its categories ("FREE for members") are not about the event's price."""
    node = BeautifulSoup(page, "html.parser").select_one(".eventitem-column-content")
    for part in node.select("script, style, .eventitem-content-footer") if node else []:
        part.decompose()
    return html.escape(" ".join(node.get_text(" ").split()), quote=False)[:20000] if node else ""


def read_event_pages(links, get, cache_dir, read=event_text, stop=None):
    """{link: read(page)} from events' own pages. Remembered for a week in one file per site, so a scrape only asks for the
    pages it hasn't seen. The first page that fails ends the reading: those events keep their excerpt until next time."""
    links = list(dict.fromkeys(links))
    if not links:
        return {}
    host = re.sub(r"[^a-z0-9]+", "_", urlparse(links[0]).netloc.lower().removeprefix("www."))
    path, now = os.path.join(cache_dir, f"_squarespace_{host}.json"), time.time()
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    due = [u for u in links if now - (known.get(u) or {}).get("ts", 0) > EVENT_PAGE_DAYS * 86400]
    count = 0
    for link in due[:EVENT_PAGES_PER_RUN]:
        if stop and stop():
            break
        time.sleep(EVENT_PAGE_GAP)
        try:
            known[link] = {"ts": now, "text": read(get(link))}
        except Exception:
            break
        count += 1
    if count:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({u: v for u, v in known.items() if now - v["ts"] < 6 * EVENT_PAGE_DAYS * 86400}, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
    return {u: known[u]["text"] for u in links if u in known}


def fetch_items(url, get, tz, cache_dir=None, days=0, stop=None):
    """page_items() for a live page, with the full text of the events that start within `days` (0: just the page, for
    a reader that has no use for the text). get(url) returns a page's HTML and raises when the site doesn't answer."""
    now = datetime.now(timezone.utc)
    items = page_items(get(url), tz, now)
    last = (now + timedelta(days=days)).timestamp() * 1000
    for item in items:
        item["fullUrl"] = urljoin(url, item["fullUrl"])
    short = [i for i in items if days and i["short"] and i["startDate"] <= last]
    texts = read_event_pages([i["fullUrl"] for i in sorted(short, key=lambda i: i["startDate"])], get, cache_dir, stop=stop)
    for item in short:
        item["body"] = texts.get(item["fullUrl"], "")
    return items
