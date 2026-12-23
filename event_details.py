"""What an event is, from its own page: a description, a picture and an end time for its /e/ page (event_pages.py).

Half the event pages had no description, because ticket sites' lists leave them out while the event's own page has one.
fill() reads those pages after each scrape: soonest events first, a share per site so none takes the budget, one
request at a time per site (scrapers.HOST_GATE), and answers are cached for three weeks.

The three live in their own fields (`about`, `page_image`, `ends_at`), apart from `description` and `image`, which are
printed on the cards and read when sorting events into categories. Text or a picture that a site puts on three or more
events is the site's own, not the event's, and is left out.
"""
import collections
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

PER_RUN = 500
PER_HOST = 90
SECONDS = 300          # the whole pass; the scrape job stops at 25 minutes and takes about 10
DAYS = 60              # event_pages.WINDOW_DAYS: later events have no page yet
TTL = 21 * 86400
MISS_TTL = 5 * 86400
ABOUT_MAX = 700


def about_text(raw):
    """What an event's own page says about it, as plain text for its /e/ page (`about`), else None. Separate from
    `description`, which is short, printed on the cards and read when sorting events into categories."""
    if not raw:
        return None
    # A page that cuts its text off mid-character leaves half of a fancy letter, which no file can be written with
    text = re.sub("[\ud800-\udfff]", "", str(raw)).replace("\\n", " ").replace("\\r", " ").replace('\\"', '"')
    text = re.sub(r"<(?:style|script)\b.*?</(?:style|script)>", " ", text, flags=re.S | re.I)
    text = html.unescape(html.unescape(re.sub(r"<[^>]+>", " ", text)))
    text = re.sub(r"<[^>]+>|\*{2,}|_{2,}|`", " ", text)
    text = re.sub(r"\[([^\]]+)\]\((?:https?:|mailto:)[^)]*\)", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s*Accessibility Notice: We strive.*$", "", text)  # on every Boston Public Library event
    if len(text) < 25:
        return None
    if len(text) > ABOUT_MAX:
        text = text[:ABOUT_MAX].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return text


def plausible_end(start, end):
    """ISO end time (UTC) when it makes sense for one sitting (30 minutes to 14 hours), else None."""
    try:
        a, b = (x if isinstance(x, datetime) else datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in (start, end))
        ok = timedelta(minutes=30) <= b - a <= timedelta(hours=14)
    except (TypeError, ValueError):
        return None
    return b.astimezone(timezone.utc).isoformat() if ok else None


# Refuse scripts, or resell someone else's event
_SKIP_HOSTS = ("ticketmaster.com", "ticketweb.com", "seatgeek.com", "ra.co", "google.com", "instagram.com", "facebook.com",
               "allevents.in", "songkick.com", "do617.com", "thebostoncalendar.com", "meetup.com", "opentable.com", "sporcle.com")
_DETAIL_BOILERPLATE_RE = re.compile(
    r"^(?:posh - )?(?:get|buy) tickets\b|^eventbrite - |tickets on sale now|don.t miss .{3,120} at |^\W*(?:mon|tues|wednes|thurs|fri|satur|sun)day, \w+ \d|"
    r"\| \w+day, \w+ \d+, \d+:\d\d [ap]m \||^.{3,80} at .{3,80} on \w+day, \w+ \d+, \d{4}\W*$|most comprehensive source|official (?:web)?site\b|"
    r"^plan your (?:visit|trip)|^visit (?:the|us)\b.{0,60}\.", re.I)
_POSH_ABOUT_RE = re.compile(r'"shortDescription":(?:null|"(?:[^"\\]|\\.)*"),"description":"((?:[^"\\]|\\.)*)"')


def _on(host, names):
    return any(host == n or host.endswith("." + n) for n in names)


def _events_in(soup):
    """schema.org Event items on a page, subtypes (MusicEvent, ComedyEvent) included."""
    for block in soup.find_all("script", type="application/ld+json"):
        try:
            stack = [json.loads((block.get_text() or "").strip(), strict=False)]
        except ValueError:
            continue
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                types = node.get("@type") if isinstance(node.get("@type"), list) else [node.get("@type")]
                if any(isinstance(t, str) and t.endswith("Event") for t in types) and node.get("startDate"):
                    yield node
                else:
                    stack.extend(v for v in node.values() if isinstance(v, (dict, list)))


def _about_this(name, title):
    """True when a page's title shares a telling word with the event's name. A page without event data that doesn't is
    about something else: the venue's visit page, its happy hour."""
    words = lambda t: {w for w in re.findall(r"[a-z0-9]{4,}", (t or "").lower())} - {"with", "event", "events", "boston", "tickets", "the"}
    return not words(name) or bool(words(name) & words(title))


def details_from_page(page, url, day, name=""):
    """{about, page_image, ends_at} for the event on `day` from its own page; {} when it says nothing useful."""
    from bs4 import BeautifulSoup
    from scrapers import EASTERN, _extract_image_url, _host_of, _local_iso_to_utc

    page, out = page or "", {}
    soup = BeautifulSoup(page, "html.parser")
    evs = list(_events_in(soup))
    texts, images = [], []
    for ev in evs:
        start = _local_iso_to_utc(ev.get("startDate"))
        today = bool(start) and start.astimezone(EASTERN).date() == day
        if len(evs) > 1 and not today:
            continue  # a calendar of several events: only this day's
        texts.append(ev.get("description"))
        images.append(ev.get("image"))
        if today and "T" in str(ev.get("endDate")):
            out.setdefault("ends_at", plausible_end(start, _local_iso_to_utc(ev.get("endDate"))))
    if _on(_host_of(url), ("posh.vip",)):
        out.pop("ends_at", None)  # Posh hides the end time from guests; its data still has a default one
        m = _POSH_ABOUT_RE.search(page.replace('\\"', '"'))
        texts.insert(0, m and m.group(1))
    title = soup.find("meta", attrs={"property": "og:title"})
    title = f"{title.get('content') if title else ''} {soup.title.get_text() if soup.title else ''}"
    if len(evs) == 1 or (not evs and _about_this(name, title)):
        for key in ("og:description", "description"):
            tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
            texts.append(tag and tag.get("content"))
        tag = soup.find("meta", attrs={"property": "og:image"})
        images.append(tag and tag.get("content"))
    about = [t for t in (about_text(x) for x in texts if isinstance(x, str)) if t and not _DETAIL_BOILERPLATE_RE.search(t)]
    if about:
        out["about"] = max(about, key=len)
    for x in images:
        img = _extract_image_url(re.sub(r"^https?:(?=https?://)", "", x) if isinstance(x, str) else x)
        if img and not re.search(r"favicon|logo|placeholder|default[-_]", img, re.I):
            out["page_image"] = img
            break
    return {k: v for k, v in out.items() if v}


def fill(results, limit=None, path=None, fetch=None, seconds=SECONDS):
    """Give events whose source had no description, picture or end time the ones on their own pages. Returns how many
    listings gained something."""
    from scrapers import CACHE_DIR, EASTERN, UA_CHROME, _SESSION, _host_of, _local_iso_to_utc

    limit = PER_RUN if limit is None else limit
    path = path or os.path.join(CACHE_DIR, "_event_details.json")
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    now, today, started = time.time(), datetime.now(EASTERN).date(), time.monotonic()
    last = today + timedelta(days=DAYS)
    todo, link_names = [], collections.defaultdict(set)
    for r in results:
        listing = (r.get("url") or "").rstrip("/")
        for e in r.get("events") or []:
            url = (e.get("url") or "").split("#")[0]
            when = _local_iso_to_utc(e.get("date"))
            day = when.astimezone(EASTERN).date() if when else None
            if not day or not today <= day <= last or e.get("film_only"):
                e.pop("about", None)  # no page to show it on: keep events.json small
                continue
            link_names[url].add((e.get("name") or "").strip().lower())
            if (e.get("about") or e.get("description")) and (e.get("page_image") or e.get("image")):
                continue
            if not url.startswith("http") or url.rstrip("/") == listing or not urlparse(url).path.strip("/") \
                    or _on(_host_of(url), _SKIP_HOSTS) or re.search(r"eventbrite\.com/(?:o|cc)/", url):  # an organizer's page
                continue
            todo.append((day, url, e))
    todo = [x for x in todo if len(link_names[x[1]]) == 1]  # a link several events share is a calendar, not a page
    # Events with no text at all first, then the ones that only lack a picture
    todo.sort(key=lambda x: (bool(x[2].get("about") or x[2].get("description")), x[0]))
    by_host = collections.defaultdict(dict)
    picked = 0
    for day, url, e in todo:
        hit = cache.get(url)
        fresh = hit and now - hit.get("ts", 0) <= (TTL if hit.get("d") else MISS_TTL)
        group = by_host[_host_of(url)]
        if fresh or url in group or picked >= limit or len(group) >= PER_HOST:
            continue
        group[url] = day, e.get("name") or ""
        picked += 1

    def _page(url):
        resp = _SESSION.get(url, headers={"User-Agent": UA_CHROME}, timeout=15)
        resp.raise_for_status()
        return resp.content.decode(resp.encoding if "charset" in (resp.headers.get("content-type") or "") else "utf-8", "replace")

    def _read(group):
        out, misses = [], 0
        for url, (day, name) in group.items():
            if time.monotonic() - started > seconds or misses >= 3:
                break
            try:
                out.append((url, day, details_from_page((fetch or _page)(url), url, day, name)))
                misses = 0
            except Exception:  # gone, refused or down: asked again next run, and a site that keeps failing is left alone
                misses += 1
        return out

    fetched = 0
    with ThreadPoolExecutor(max_workers=12) as ex:
        for answers in ex.map(_read, by_host.values()):
            for url, day, d in answers:
                cache[url] = {"ts": now, "day": day.isoformat(), "d": d}
                fetched += 1
    names = collections.defaultdict(set)
    for _day, url, e in todo:
        for k in ("about", "page_image"):
            v = ((cache.get(url) or {}).get("d") or {}).get(k)
            if v:
                names[_host_of(url), v].add((e.get("name") or "").strip().lower())
    filled = 0
    for day, url, e in todo:
        hit = cache.get(url) or {}
        d, before = hit.get("d") or {}, len(e)
        for k, have in (("about", "description"), ("page_image", "image")):
            if d.get(k) and not e.get(k) and not e.get(have) and len(names[_host_of(url), d[k]]) < 3:
                e[k] = d[k]
        if d.get("ends_at") and hit.get("day") == day.isoformat() and "T" in str(e.get("date")) and not e.get("end") \
                and not e.get("ends_at") and plausible_end(_local_iso_to_utc(e["date"]), d["ends_at"]):
            e["ends_at"] = d["ends_at"]
        filled += len(e) > before
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 2 * TTL}, f)
    except OSError:
        pass
    print(f"Event details: {len(todo)} listings missing some, {fetched} pages read in {time.monotonic() - started:.0f}s, {filled} filled")
    return filled
