#!/usr/bin/env python3
"""Open the pages of events in the next two weeks and list the ones that disagree with us.

Runs once a day from ~/sites-ops/daily.sh, after the deploy; never changes a listing. It looks for:

  dead link     404/410 and the page says so, or a host that does not exist (tried twice)
  other day     the page gives a date, and never mentions ours
  called off    the page's event data or heading says cancelled or postponed
  closed        "closed", "no class", "blackout dates" ... followed by a date or range covering our day

Files, in ~/sites-ops/logs (or $SITES_OPS_LOGS):
  page-check.md           the open problems of every site, to read
  <site>-page-check.csv   one row per problem. Set Follow-up to "Fixed" or "Ignore" by hand; reruns keep it.
  <site>-page-check.json  counts, new problems, and the events on sites that refuse this script (the
                          weekly browser check picks from those).

A page that is gone on two different days, on a site whose front page works, is also written to
.cache/dead_links.json; the page build (scrapers.live_link) links the front page until it is back.

One request at a time per site, a pause between them, at most 25 a run; a site that refuses is left alone
for that run. Ticket sellers and platforms are skipped: their details come from their own data feeds.
This file is the same in nyc_events and boston_events: keep them in step.

Usage:
  python scripts/check_pages.py [--limit 50] [--dry-run]
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

LOGS = os.environ.get("SITES_OPS_LOGS") or os.path.expanduser("~/sites-ops/logs")
CACHE = os.path.join(ROOT, ".cache")
DAYS, PER_HOST, SECONDS, PAUSE, RECHECK_DAYS = 14, 25, 480, 0.8, 4
FIELDS = ["Problem", "Event", "Date", "Venue", "Source", "Link", "What the page says", "Status",
          "Follow-up", "First seen", "Last seen", "Notes"]
SKIP_HOST = re.compile(
    r"(?:^|\.)(?:eventbrite\.[a-z.]+|lu\.ma|luma\.com|meetup\.com|ticketmaster\.com|livenation\.com|seatgeek\.com|"
    r"axs\.com|dice\.fm|ra\.co|posh\.vip|partiful\.com|feverup\.com|allevents\.in|songkick\.com|bandsintown\.com|"
    r"etix\.com|bibliocommons\.com|bklynlibrary\.org|nypl\.org|sporcle\.com|facebook\.com|instagram\.com|"
    r"google\.com|donyc\.com|do617\.com|dothebay\.com|fandango\.com|opentable\.com|resy\.com)$", re.I)

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DASH = r"\s*(?:-|\u2013|\u2014|through|thru|to|until)\s*"
_WORD_DATE = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?"
                        rf"(?:{_DASH}(?:{_MON}\s+)?(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])(?!\s*[ap]\.?m)\b(?:,?\s+(20\d\d))?)?", re.I)
_NUM_DATE = re.compile(rf"(?<![\d/])(\d{{1,2}})/(\d{{1,2}})(?:/(\d{{4}}|\d\d))?(?![\d/])"
                       rf"(?:{_DASH}(\d{{1,2}})/(\d{{1,2}})(?:/(\d{{4}}|\d\d))?(?![\d/]))?")
_CLOSED = re.compile(
    r"\b(?:closed(?! (?:session|captions?|to traffic))|not open|blackout dates?|will not (?:meet|be held|take place)|"
    r"no (?:class(?:es)?|sessions?|tours?|meetings?|shows?|programs?|performances?|storytimes?|trivia))\b", re.I)
# "Registration is closed", "our box office will be closed": not the event
_NOT_THE_EVENT = re.compile(r"(?i)\b(?:registration|sales|rsvps?|offices?|ticketing|streets?|roads?|entries|submissions|lot|garage|cafe|shop)\b[^.!?]{0,45}$")
_WEEKDAY = r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*"
_DAY_THEN_CLOSED = re.compile(rf"(?:{_WEEKDAY}|\d|\bday|\beve)[,:]?\s*(?:-\s*)?$", re.I)   # "Friday 12/25: Closed", "Dec 30 Wed Closed"
_HOURS_NEXT = re.compile(r"^\s*[:,|]?\s*open\b|^\s*[:,|]?\s*(?:from\s+)?\d{1,2}(?::\d\d)?\s*(?:[ap]\.?m|-|\u2013|to\b)", re.I)
_LIST_GAP = re.compile(rf"^\s*(?:[,&]|and\b)[\s,&]*(?:and\s+)?(?:{_WEEKDAY},?\s*)?$", re.I)
_LEAD_IN = re.compile(rf"^[\s:*,\-\u2013]*(?:(?:on|from|for|this|the|week of|our|winter|holidays?|break|following|{_WEEKDAY}|between|starting|"
                      r"new|year'?s|christmas|thanksgiving|labor|memorial|day|eve|dates?|observed|\|)\b[\s:*,|\-\u2013]*)*$", re.I)
# "Earlier Event: January 2 Closed for a Private Event" is a link to another page
_OTHER_PAGE = re.compile(r"(?i)\b(?:earlier|later|previous|next) event:?[^.]*$")
_NOT_FOUND = re.compile(r"(?i)\b404\b|not found|no longer|does(?:n.t| not) exist|(?:could|can)(?:n.t| not) find|cannot find|can.t be found|isn.t available|page (?:is )?(?:missing|unavailable)")
# Shops and platforms: their front page says nothing about the event
_SELLER = re.compile(r"(?:^|\.)(?:salesforce-sites|venuepilot|ovationtix|ticketsauce|taogroup|speakeasygo|spkeasy|tixr|vbotickets|ticketleap|"
                     r"eventbrite|showclix|simpletix|tix|ticketweb|humanitix|zeffy|givebutter|apple|squareup|acuityscheduling|nyctrivialist)\.[a-z.]+$", re.I)
# Pages that print only the first day of a long run
_FIRST_DAY_ONLY = re.compile(r"(?:^|\.)nycforfree\.co$", re.I)
_CALLED_OFF = re.compile(r"\b(?:cancell?ed|postponed)\b", re.I)
_REPEATS = re.compile(r"(?i)\b(?:every (?:other )?(?:mon|tue|wed|thu|fri|sat|sun|week|day|month)|weekly|daily|\+ \d+ dates|more dates|"
                      r"repeats|recurring|ongoing|(?:mon|tues|wednes|thurs|fri|satur|sun)days\b|event series|all dates|other dates)")
_STOP = frozenset("the and with for from live show event events presents night day free 2026 2027 new york boston".split())


def _day(year, month, day, near):
    """A date; without a year, the one closest to `near`."""
    try:
        if year:
            return date(int(year) + (2000 if int(year) < 100 else 0), month, day)
        return min((date(y, month, day) for y in (near.year - 1, near.year, near.year + 1)), key=lambda d: abs(d - near))
    except ValueError:
        return None


def dates_in(text, near):
    """[(first day, last day, had a year)] for every date or range in the text."""
    out = []
    for m in _WORD_DATE.finditer(text):
        mon, d, y, mon2, d2, y2 = m.groups()
        a = _day(y or (y2 if d2 else None), MONTHS[mon.lower()], int(d), near)
        b = _day(y2 or (y if d2 else None), MONTHS[(mon2 or mon).lower()], int(d2), near) if d2 else a
        if a and b and a > b and y2 and not y:
            a = _day(int(y2) - 1, a.month, a.day, near)     # "November 27 - January 24, 2027"
        if a:
            out.append((a, b if b and a <= b <= a + timedelta(days=400) else a, bool(y or y2)))
    for m in _NUM_DATE.finditer(text):
        mo, d, y, mo2, d2, y2 = m.groups()
        a = _day(y, int(mo), int(d), near) if 1 <= int(mo) <= 12 else None
        b = _day(y2, int(mo2), int(d2), near) if d2 and 1 <= int(mo2) <= 12 else a
        if a:
            out.append((a, b if b and a <= b else a, bool(y)))
    return out


def closed_on(text, day):
    """The words that say it is shut on `day`, or None. The dates must follow "closed" directly (or, in a list of
    days, come right before it): "Closed Saturday, December 26: 10AM-10PM" gives Saturday's hours instead."""
    for m in _CLOSED.finditer(text):
        before, after = text[max(0, m.start() - 60):m.start()], text[m.end():m.end() + 170]
        if _NOT_THE_EVENT.search(before) or _OTHER_PAGE.search(before):
            continue
        spans, before_first = [], bool(_DAY_THEN_CLOSED.search(before))
        if before_first and m.group(0).lower().startswith("no "):
            # "December 21 No class December 28 Where": the date after it, unless that one has its own note
            x = re.match(r"\s*" + _WORD_DATE.pattern, after, re.I)
            before_first = not x or bool(re.match(r"\s*(?:closed|no )", after[x.end():], re.I))
        if before_first:
            last = [x for rx in (_WORD_DATE, _NUM_DATE) for x in rx.finditer(before[-32:])]
            if last:
                spans = dates_in(max(last, key=lambda x: x.end()).group(0), day)
        else:
            at, first = 0, True
            for x in sorted((x for rx in (_WORD_DATE, _NUM_DATE) for x in rx.finditer(after)), key=lambda x: x.start()):
                gap = after[at:x.start()]
                if not (_LEAD_IN if first else _LIST_GAP).match(gap) or _HOURS_NEXT.match(after[x.end():]):
                    break
                spans += dates_in(x.group(0), day)
                at, first = x.end(), False
        if any(a <= day <= b for a, b, _ in spans):
            return text[max(0, m.start() - 40):m.end() + 130].strip()
    return None


def _structured_events(html):
    found = []

    def walk(x):
        if isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            kind = x.get("@type")
            if x.get("startDate") and "Event" in " ".join(kind if isinstance(kind, list) else [str(kind)]):
                found.append(x)
            for y in x.values():
                if isinstance(y, (dict, list)):
                    walk(y)
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
        try:
            walk(json.loads(block, strict=False))
        except ValueError:
            continue
    return found


def _iso_days(value, zone):
    """The days a startDate can mean here: UTC times are converted, and a 1 AM set counts for the night before."""
    raw = str(value or "").strip()
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            return {date.fromisoformat(raw[:10])}
        except ValueError:
            return set()
    local = when.astimezone(ZoneInfo(zone)) if when.tzinfo else when
    return {local.date(), (local - timedelta(hours=4)).date()} if len(raw) > 10 else {local.date()}


def _words(s):
    return {w for w in re.findall(r"[^\W_]{3,}", unescape(s or "").lower())} - _STOP


def same_event(name, heading):
    """The heading is this event's own (not a calendar or a home page)."""
    a, b = _words(name), _words(heading)
    return bool(a and b) and len(a & b) >= max(1, min(len(a), len(b)) * 0.6)


def _text(html):
    html = re.sub(r"(?is)<(script|style|noscript|template|svg)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def read_page(html, name, day, url="", zone="America/New_York", many=False):
    """(problem, what the page says) for an event we list on `day`, or None when nothing disagrees.
    many: we list this page on several days, so one date on it proves nothing."""
    text = _text(html)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    heads = [_text(h) for h in re.findall(r"(?is)<h1\b[^>]*>(.*?)</h1>", html)] + ([_text(title.group(1))] if title else [])
    heads = [h.strip() for h in heads if same_event(name, h)]
    data = [e for e in _structured_events(html) if same_event(name, str(e.get("name") or ""))]

    def covers(e):
        a, b = _iso_days(e.get("startDate"), zone), _iso_days(e.get("endDate"), zone)
        return bool(a) and (day in a or min(a) <= day <= max(b or a))
    ours = [e for e in data if covers(e)]

    for e in ours or (data if len(data) == 1 else []):
        status = str(e.get("eventStatus") or "")
        if re.search(r"Cancelled|Postponed", status):
            return "called off", f"event data says {status.rsplit('/', 1)[-1]}"
    if heads and not _CALLED_OFF.search(name):
        for h in heads:
            if _CALLED_OFF.search(h):
                return "called off", h[:160]

    shut = closed_on(text, day)
    if shut:
        return "closed", shut

    if (ours or not heads or many or len(data) > 2 or _REPEATS.search(text)
            or day.isoformat() in url or _FIRST_DAY_ONLY.search(urlparse(url).netloc)):
        return None
    seen = dates_in(text, day)
    if any(a - timedelta(days=1) <= day <= b + timedelta(days=1) for a, b, _ in seen):
        return None
    if data:
        return "other day", "event data says " + ", ".join(sorted({min(_iso_days(e["startDate"], zone)).isoformat() for e in data if _iso_days(e["startDate"], zone)}))
    start = text.find(heads[0])
    near = [(a, b) for a, b, year in dates_in(text[max(0, start - 200):start + 1500], day) if year]
    if near and min(a for a, _ in near) <= day <= max(b for _, b in near):
        return None     # first and last day of a run
    if 1 <= len(set(near)) <= 2:
        return "other day", "page says " + ", ".join(sorted({a.isoformat() for a, _ in near}))
    return None


# ---- picking pages ----------------------------------------------------------------------------

def _load(name):
    try:
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return json.load(f).get("venues") or []
    except (OSError, ValueError):
        return []


def events_to_check(today):
    """[{name, day, venue, source, url}], one per page and day, soonest first."""
    import scrapers
    from online_only import online_only
    wrong = getattr(scrapers, "is_wrong_listing", None) or getattr(scrapers, "_is_wrong_listing", lambda e: False)
    skip = getattr(scrapers, "is_placeholder_or_closed_event", lambda n: False)
    now, out, seen, days = datetime.now(timezone.utc), [], set(), defaultdict(set)
    for file, zone in (("events.json", "America/New_York"), ("sf_events.json", "America/Los_Angeles")):
        for v in _load(file):
            for e in v.get("events") or []:
                try:
                    when = datetime.fromisoformat(str(e.get("date")).replace("Z", "+00:00")).astimezone(ZoneInfo(zone))
                except ValueError:
                    continue
                day = (when - timedelta(hours=4)).date() if when.hour else when.date()  # a 1 AM set belongs to the night before
                raw, name = e.get("url") or "", str(e.get("name") or "")
                url = scrapers.sanitize_event_url(raw) or ""
                days[url].add(day)
                host = urlparse(url).netloc.lower()
                if not today <= day <= today + timedelta(days=DAYS) or not host or SKIP_HOST.search(host):
                    continue
                if when < now or (url, day) in seen or skip(name) or re.search(r"(?i)\bclosed\b", name) or wrong(e) or online_only(e):
                    continue
                seen.add((url, day))
                out.append({"name": name, "day": day, "zone": zone, "film": e.get("category") in ("film", "movies") or bool(e.get("film_only")), "venue": e.get("venue") or v["venue"],
                            "source": v["venue"], "url": url, "raw": raw})
    for e in out:
        e["many"] = e.pop("film") or len(days[e["url"]]) > 1
    return sorted(out, key=lambda e: (e["day"], e["url"]))


GONE = "page not found; the site's front page works"


def fetch(url, session, agent):
    """(state, html): state is ok, refused, dead, no site or unsure (timeouts, server errors: not conclusive)."""
    state = "unsure"
    for attempt in range(2):
        try:
            r = session.get(url, headers={"User-Agent": agent, "Accept-Language": "en-US,en;q=0.9"}, timeout=12)
        except Exception as ex:
            gone = re.search(r"NameResolution|getaddrinfo|nodename nor servname", str(ex))
            state = "no site" if gone else "refused" if "RemoteDisconnected" in str(ex) else "unsure"
        else:
            if r.status_code in (401, 403, 429, 202) or "<title>Just a moment" in r.text[:3000]:
                return "refused", ""
            if r.status_code == 200:
                return "ok", r.text
            # Some sites answer 404 to everything and then draw the page: believe it only when the page says so
            title = " ".join(re.findall(r"(?is)<title[^>]*>(.*?)</title>", r.text)[:1])
            gone = r.status_code == 410 or r.status_code == 404 and _NOT_FOUND.search(title + " " + _text(r.text))
            state = "dead" if gone else "unsure"
        if attempt == 0:
            time.sleep(2)
    return state, ""


def online():
    """This computer has a connection (else every host looks dead)."""
    import socket
    for host in ("www.google.com", "www.cloudflare.com"):
        try:
            socket.getaddrinfo(host, 443)
            return True
        except OSError:
            continue
    return False


def check(events, state, agent, limit=None, get=fetch):
    """Open the pages due; returns (problems, refused events, counts). `state` maps url -> last good read."""
    import requests
    pages = defaultdict(list)
    for e in events:
        pages[e["url"]].append(e)
    fresh = (date.today() - timedelta(days=RECHECK_DAYS)).isoformat()
    due = [u for u in pages if state.get(u, "") <= fresh][:limit]
    hosts = defaultdict(list)
    for u in due:
        hosts[re.sub(r"^www\.", "", urlparse(u).netloc.lower())].append(u)
    problems, refused, counts, began = [], [], defaultdict(int), time.time()

    def run(urls):
        session, no = requests.Session(), 0
        for i, u in enumerate(urls):
            if i >= PER_HOST or no >= 2 or time.time() - began > SECONDS:
                counts["refused" if no >= 2 else "left for next run"] += len(urls) - i
                if no >= 2:
                    refused.extend(e for x in urls[i:] for e in pages[x][:1])
                return
            if i:
                time.sleep(PAUSE)
            result, html = get(u, session, agent)
            counts[result] += 1
            if result == "refused":
                no = 2
                refused.append(pages[u][0])
            elif result in ("dead", "no site"):
                p = urlparse(u)
                front = result == "dead" and len(p.path) > 1 and not _SELLER.search(p.netloc) and get(f"{p.scheme}://{p.netloc}/", session, agent)[0] == "ok"
                problems.append((pages[u][0], "dead link", GONE if front else "the site does not load" if result == "no site"
                                 else "page not found"))
            elif result == "ok":
                bad = [(e, *r) for e in pages[u] for r in [read_page(html, e["name"], e["day"], u, e["zone"], e["many"])] if r]
                problems.extend(bad)
                if not bad:
                    state[u] = date.today().isoformat()

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(run, hosts.values()))
    counts["pages due"], counts["pages in all"] = len(due), len(pages)
    return problems, refused, dict(counts)


# ---- keeping the list ---------------------------------------------------------------------------

def merge(rows, problems, checked, today):
    """Old CSV rows plus today's problems. Returns (rows, new ones). Past events drop off; a page that was
    read again without the problem becomes "Cleared"."""
    now, recent = today.isoformat(), (today - timedelta(days=3)).isoformat()
    # A dead link keeps its row as the events on it come and go; other problems belong to one date.
    key = lambda r: (r["Link"], "" if r["Problem"] == "dead link" else r["Date"], r["Problem"])
    kept = {key(r): r for r in rows if r.get("Date", "") >= now or (r["Problem"] == "dead link" and r["Last seen"] >= recent)}
    new, hit = [], set()
    for e, problem, says in problems:
        row = {"Problem": problem, "Event": e["name"][:120], "Date": e["day"].isoformat(), "Venue": e["venue"],
               "Source": e["source"], "Link": e["url"], "What the page says": says}
        hit.add(key(row))
        old = kept.get(key(row))
        if not old:
            kept[key(row)] = {**row, "Status": "Open", "Follow-up": "To do", "First seen": now, "Last seen": now, "Notes": ""}
            new.append(kept[key(row)])
            continue
        if old["Follow-up"] == "Fixed" and old["Last seen"] < now:
            old["Follow-up"] = "To do"          # still wrong after the fix
        old.update({"Event": row["Event"], "Date": row["Date"], "What the page says": says, "Status": "Open", "Last seen": now})
    for k, r in kept.items():
        if k not in hit and k[0] in checked:
            r["Status"] = "Cleared"
    return sorted(kept.values(), key=lambda r: (r["Status"] != "Open", r["Date"], r["Event"])), new


def dead_links(rows, raw_of):
    """{link as the feed gives it: the site's front page}, for pages gone on two different days."""
    out = {}
    for r in rows:
        if r["Problem"] == "dead link" and r["Status"] == "Open" and r["What the page says"] == GONE \
                and r["First seen"] < r["Last seen"] and r["Follow-up"] != "Ignore":
            p = urlparse(r["Link"])
            for u in {r["Link"], raw_of.get(r["Link"], r["Link"])}:
                out[u] = f"{p.scheme}://{p.netloc}/"
    return out


def report(rows_by_site, today):
    """The open problems as a short list to read: one line per page (per site for dead links), newest first."""
    out = [f"# Pages to check, {today:%A %B} {today.day}", ""]
    for site, rows in rows_by_site.items():
        groups = defaultdict(list)
        for r in rows:
            if r["Status"] == "Open" and r["Follow-up"] == "To do":
                host = re.sub(r"^www\.", "", urlparse(r["Link"]).netloc.lower())
                groups[(host if r["Problem"] == "dead link" else r["Link"], r["Problem"])].append(r)
        out += [f"## {site} ({len(groups)})", ""] + ([] if groups else ["Nothing open.", ""])
        for (_, problem), rs in sorted(groups.items(), key=lambda g: (-max(date.fromisoformat(r["First seen"]) for r in g[1]).toordinal(), g[1][0]["Date"])):
            r, when = rs[0], ", ".join(f"{date.fromisoformat(d):%a %b} {int(d[-2:])}" for d in sorted({x["Date"] for x in rs}))
            new = "**New.** " if any(x["First seen"] == today.isoformat() for x in rs) else ""
            more = len({x["Link"] for x in rs}) - 1
            more = f" and {more} more on this site" if more else ""
            swapped = " We link the front page for now." if dead_links(rs, {}) else ""
            out.append(f"- {new}{problem.capitalize()}: [{r['Event']}]({r['Link']}){more}, {when}, {r['Venue']}. "
                       f"The page: {r['What the page says']}.{swapped}")
        out.append("")
    return "\n".join(out)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true", help="print, write nothing")
    ap.add_argument("--once-a-day", action="store_true", help="exit if today's check already ran")
    args = ap.parse_args()
    import scrapers
    site = "nyc" if os.path.exists(os.path.join(ROOT, "sf_scrapers.py")) else "boston"
    today = datetime.now(ZoneInfo("America/New_York")).date()
    csv_path, json_path = (os.path.join(LOGS, f"{site}-page-check.{x}") for x in ("csv", "json"))
    state_path = os.path.join(CACHE, "_page_check.json")
    if args.once_a_day and _json(json_path).get("day") == today.isoformat():
        print("page check: already ran today")
        return
    if not online():
        print("page check: no connection")
        return
    events, state = events_to_check(today), _json(state_path)
    problems, refused, counts = check(events, state, scrapers.UA_CHROME, args.limit)
    rows = []
    if os.path.exists(csv_path):
        with open(csv_path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    rows, new = merge(rows, problems, {u for u, d in state.items() if d == today.isoformat()}, today)
    print(f"page check ({site}): {counts}; {len(problems)} problems, {len(new)} new")
    for r in new:
        print(f"  {r['Problem']}: {r['Date']} {r['Event'][:60]} | {r['What the page says'][:170]} | {r['Link']}")
    if args.dry_run:
        return
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, FIELDS, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    _write(csv_path, buf.getvalue())
    live = {e["url"] for e in events}
    _write(state_path, json.dumps({u: d for u, d in state.items() if u in live}))
    dead = dead_links(rows, {e["url"]: e["raw"] for e in events})
    _write(os.path.join(CACHE, "dead_links.json"), json.dumps(dead, indent=1))
    names = {"nyc": "NYC and San Francisco", "boston": "Boston"}
    both = {}
    for k, name in names.items():
        try:
            with open(os.path.join(LOGS, f"{k}-page-check.csv"), encoding="utf-8", newline="") as f:
                both[name] = [r for r in csv.DictReader(f) if r["Date"] >= today.isoformat()]
        except OSError:
            continue
    _write(os.path.join(LOGS, "page-check.md"), report(both, today))
    _write(json_path, json.dumps({
        "day": today.isoformat(), "ran_at": datetime.now(timezone.utc).isoformat(), "counts": counts, "new": new,
        "open": sum(r["Status"] == "Open" and r["Follow-up"] == "To do" for r in rows),
        "refused": [{"event": e["name"], "date": e["day"].isoformat(), "venue": e["venue"], "link": e["url"]} for e in refused],
    }, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
