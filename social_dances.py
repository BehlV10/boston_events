"""Contra, English country and swing dance organizers around Boston.

cds_boston      Country Dance Society, Boston Centre: English country dances (The Events Calendar's API).
neffa           New England Folk Festival Association: the Thursday contras in Concord.
swing_central   Boston Swing Central: Friday swing dances at Epic Ballroom, one dated post each on its home page.

A page that no longer reads the way it did raises, so the last good list is kept and the crawl says why. What a dance costs
and whether it is off is read by dance_text.py.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from dance_text import door_price, is_off, start_clock

EASTERN = ZoneInfo("America/New_York")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _iso(day, clock):
    return datetime(day.year, day.month, day.day, *clock, tzinfo=EASTERN).astimezone(timezone.utc).isoformat()


def _lines(node):
    """The node's text, one string to each line a reader sees."""
    lines = [""]
    for child in node.descendants:
        if getattr(child, "name", None) in ("br", "p", "li", "div", "h1", "h2", "h3", "h4"):
            lines.append("")
        elif isinstance(child, str) and type(child).__name__ == "NavigableString":
            lines[-1] += child.replace("\n", " ")
    return [x for x in (" ".join(line.split()) for line in lines) if x]


# --- CDS Boston ------------------------------------------------------------------------------------

def cds_price(text):
    """'$15–$20 (sliding scale $5–$25)' from "Admission: $15 for members, $20 for non-members, sliding scale $5-$25"."""
    m = re.search(r"Admission\s*:\s*([^.]{0,120}?\$\s?\d+[^.]{0,80})", text or "", re.I)
    said = m.group(1) if m else ""
    scale = re.search(r"sliding scale\W{0,3}\$\s?(\d+)\s*[-–]\s*\$?(\d+)", said, re.I)
    paid = [int(x) for x in re.findall(r"\$\s?(\d+)", re.split(r"sliding scale", said, flags=re.I)[0])]
    if not paid:
        return None
    price = f"${min(paid)}" if min(paid) == max(paid) else f"${min(paid)}–${max(paid)}"
    return price + (f" (sliding scale ${scale.group(1)}–${scale.group(2)})" if scale else "")


def finish_cds(event, item):
    """The parts of an API row the shared reader doesn't keep: street address, admission, what the evening is."""
    place = item.get("venue") if isinstance(item.get("venue"), dict) else {}
    street = ", ".join(str(place[k]).strip() for k in ("address", "city") if place.get(k))
    if street:
        event["address"] = f"{street}, MA"
    about = " ".join(BeautifulSoup(item.get("description") or "", "html.parser").get_text(" ").split())
    event["price"] = event.get("price") or cds_price(about)
    if about:
        event["description"] = about[:250]
    event["category"] = "dance"
    if not re.search(r"\b(?:dance|english)\b(?!\))", event["name"], re.I):
        event["name"] = f"{event['name']} (English country dance)"


# --- NEFFA -----------------------------------------------------------------------------------------

NEFFA_HALLS = {"concord scout house": "74 Walden St, Concord, MA 01742"}


def neffa_price(page):
    """'$10–$15 sliding scale' from the Thursday contras page."""
    m = re.search(r"Admission\s*:\s*\$(\d+)\s*[-–]\s*\$?(\d+)( sliding scale)?", " ".join(BeautifulSoup(page or "", "html.parser").get_text(" ").split()), re.I)
    return f"${m.group(1)}–${m.group(2)}{m.group(3) or ''}" if m else None


def parse_neffa(page, url, price=None, now=None):
    """One-evening dances from NEFFA's event list, at a hall near Boston. Its festival and the Ralph Page weekend run for
    days in Marlborough and New Hampshire, and the list gives them no hours."""
    now = now or datetime.now(EASTERN)
    cards = BeautifulSoup(page, "html.parser").select(".em-event")
    if not cards:
        raise ValueError("NEFFA: no events on its list, the page's layout may have changed")
    text = lambda card, css: " ".join(card.select_one(css).get_text(" ", strip=True).split()) if card.select_one(css) else ""
    events = []
    for card in cards:
        link, venue = card.select_one("h2 a[href]"), text(card, ".em-event-location")
        when, clock = text(card, ".em-event-date"), start_clock(text(card, ".em-event-time"))
        m = re.fullmatch(r"([A-Z][a-z]+ \d{1,2}, \d{4})", when)
        address = NEFFA_HALLS.get(venue.lower())
        if not link or not m or not address or not clock or clock == (0, 0):
            continue
        name, about = " ".join(link.get_text(" ", strip=True).split()), text(card, ".em-item-desc")
        day = datetime.strptime(m.group(1), "%B %d, %Y")
        if day.date() < now.date() or is_off(name, [about] if about else []):
            continue
        events.append({"name": name, "date": _iso(day, clock), "url": urljoin(url, link["href"]), "venue": venue, "address": address,
                       "price": price, "category": "dance", **({"description": about[:250]} if about else {})})
    return events


# --- Boston Swing Central --------------------------------------------------------------------------

EPIC = ("Epic Ballroom", "26 New St, Cambridge, MA 02138")


def _swing_link(post, home):
    """The post's ticket form, else the home page it is on: the posts' own links ("/?p=2232") answer 404."""
    form = post.find("a", href=re.compile(r"^https?://[^/]*(?:wufoo|eventbrite|ticket|square)[^/]*/", re.I))
    return form["href"] if form else home


def parse_swing_central(page, url, now=None):
    """The dated posts on Boston Swing Central's home page. "NO SOCIAL 12/25" is not a dance. The New Year's Eve post is
    used again each year: when its text gives an older year, its price is that year's and is left out."""
    now = now or datetime.now(EASTERN)
    events, dated = [], 0
    for post in BeautifulSoup(page, "html.parser").select("div.entry"):
        stamp, title, body = post.select_one(".date"), post.select_one(".etitle a[href]"), post.select_one(".ebody")
        m = re.search(r"([A-Z][a-z]{2})\w*\W+(\d{1,2})\W+(\d{4})", stamp.get_text(" ", strip=True)) if stamp else None
        if not m or not title or m.group(1).lower() not in _MONTHS:
            continue
        dated += 1
        day = datetime(int(m.group(3)), _MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)))
        name, lines = " ".join(title.get_text(" ", strip=True).split()), _lines(body) if body else []
        text = " \n ".join(lines)
        if day.date() < now.date() or is_off(re.sub(r"^\W+", "", name), lines[:3]):
            continue
        if not re.search(r"epic ballroom|26 new st", f"{name} {text}", re.I):
            continue   # a festival or workshop elsewhere, with its own page
        clock = start_clock(text)
        old = any(int(y) < day.year - 1 for y in re.findall(r"\b(?:%s)[a-z]*\.? \d{1,2},? (20\d\d)\b" % "|".join(_MONTHS), text, re.I))
        name = re.sub(r"\s+[–-]\s+(?:%s)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?$" % "|".join(_MONTHS), "", name, flags=re.I)
        if not re.search(r"\b(?:swing|lindy)\b", name, re.I):
            name += " (Swing Dance)"
        events.append({"name": name, "date": _iso(day, clock or (20, 0)), "url": _swing_link(post, url), "venue": EPIC[0], "address": EPIC[1],
                       "price": None if old else door_price(lines), "category": "dance"})
    if not dated:
        raise ValueError("Boston Swing Central: no dated posts on its home page, the layout may have changed")
    return events


# --- Reading the sites (from the Mac) and the saved copy (in the build) ------------------------------

def _page(url, ua):
    from scrapers import _SESSION
    resp = _SESSION.get(url, headers={"User-Agent": ua}, timeout=20)
    resp.raise_for_status()
    return resp.text


def fetch_cds_boston(ua):
    from scrapers import scrape_tribe_rest_paged
    events = scrape_tribe_rest_paged("https://www.cds-boston.org/wp-json/tribe/events/v1/events", ua, default_category="dance",
                                     days=60, max_pages=3, on_item=finish_cds)
    if not events:   # the shared reader answers [] when the site fails; CDS dances every Wednesday
        raise ValueError("CDS Boston: no dances in the next 60 days")
    return events


def fetch_neffa(ua):
    url = "https://www.neffa.org/events/"
    last = datetime.now(timezone.utc) + timedelta(days=90)
    price = neffa_price(_page(urljoin(url, "/thursday-contras/"), ua))
    return [e for e in parse_neffa(_page(url, ua), url, price) if datetime.fromisoformat(e["date"]) <= last]


def fetch_swing_central(ua):
    url = "https://www.bostonswingcentral.org/"
    return parse_swing_central(_page(url, ua), url)


# These sites don't answer GitHub's servers (every connection timed out, 2026-12-24) but load normally from a home
# connection. scripts/snapshot_dances.py reads them on the Mac each day and saves dance_snapshot.json for the build.
SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dance_snapshot.json")
MAX_AGE_DAYS = 8
FETCHERS = {"cds": fetch_cds_boston, "neffa": fetch_neffa, "swing_central": fetch_swing_central}


def load_snapshot(path=None):
    try:
        with open(path or SNAPSHOT, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def scrape_saved_dances(url, ua, source=None, path=None, now=None):
    """One organizer's dances from the saved copy. A copy not renewed for MAX_AGE_DAYS raises, which opens an issue."""
    saved = load_snapshot(path).get(source) or {}
    now = now or datetime.now(timezone.utc)
    if not saved.get("fetched_at"):
        raise RuntimeError(f"dance_snapshot.json has no {source}")
    age = now - datetime.fromisoformat(saved["fetched_at"])
    if age > timedelta(days=MAX_AGE_DAYS):
        raise RuntimeError(f"dance_snapshot.json: {source} was last read {age.days} days ago ({saved.get('error') or 'the Mac job stopped'})")
    return [dict(e) for e in saved.get("events") or [] if datetime.fromisoformat(e["date"]) >= now - timedelta(hours=6)]
