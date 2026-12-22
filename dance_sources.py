"""Dance-party sources: 19hz's Massachusetts calendar and Scorpion Bar's own events page.

19hz.info lists club nights across Massachusetts with what dancers ask about: sound, age limit,
cover and promoter. Most of its rows are nights the venues, Resident Advisor or Ticketmaster
already gave us, so its listings rank below every other source (template._source_priority) and
template.fold_leads() keeps one only when nothing else has that room that night. The rest just
lend their sound, age, cover and promoter to the listing we have.

EDMtrain (its API terms bar combining its events with other sources) and Outnite (an app whose
terms ban automated collection) are deliberately not read.
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

LEADS_SOURCE = "19hz Massachusetts"

# Towns within the site's area (scrapers._near_boston's 25 km), as 19hz names them.
_NEAR = frozenset("""boston cambridge somerville allston brighton brookline malden medford everett chelsea revere
watertown newton arlington belmont waltham quincy milton dedham winthrop melrose lynn salem saugus woburn braintree
needham lexington fenway dorchester roxbury charlestown roslindale mattapan seaport""".split()
                  + ["jamaica plain", "south boston", "east boston", "hyde park", "west roxbury", "back bay"])
# Rows that aren't a night out: tribute bands and kids' concerts come through with no sound tags.
_NOT_A_PARTY = re.compile(r"(?i)\bfor kids\b|\btribute\b|\bopen jam\b|\bopen mic\b|\bkaraoke\b|\btrivia\b")
_AGE_RE = re.compile(r"(?i)^(?:all ages|(\d{2})\s*\+)$")
_TIME_RE = re.compile(r"(?i)\(\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*(?:-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*)?\)")
_SOCIAL = ("facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com")


# Rooms 19hz names by street address, or by another name than the site's
_ROOMS = {"100 stuart st": "bsmnt", "51 stuart st": "Bijou Nightclub", "bijou": "Bijou Nightclub", "memoire": "Mémoire Boston",
          "315 massachusetts ave": "Middlesex Lounge", "middlesex": "Middlesex Lounge", "chemist": "The Chemist",
          "manray": "ManRay", "play": "Play Boston", "zuzu": "ZuZu", "the corner at middle east": "Middle East - Corner/Bakery"}


def _hour(h, ampm):
    return int(h) % 12 + (12 if ampm.lower() == "pm" else 0)


def _direct_link(href):
    """The ticket page itself: affiliate redirects unwrapped, tracking parameters dropped."""
    href = (href or "").strip()
    if not re.match(r"https?://", href, re.I):
        return None
    p = urlparse(href)
    host = p.netloc.lower().removeprefix("www.")
    if re.search(r"(?:^|\.)(?:evyy|pxf|sjv|prf|anrdoezrs|dpbolvw)\.(?:net|io|hn)$", host):
        inner = (parse_qs(p.query).get("u") or [""])[0]
        inner = unquote(inner) if "%3A" in inner else inner
        return _direct_link(inner) if inner != href else None
    if host.endswith(("ticketmaster.com", "axs.com", "ticketweb.com", "eventbrite.com", "dice.fm", "tixr.com",
                      "posh.vip", "ra.co", "tickettailor.com", "tunehatch.com", "etix.com")):
        return f"{p.scheme}://{p.netloc}{p.path}"
    return href


def _best_link(main, others):
    links = [x for x in map(_direct_link, [main, *others]) if x]
    own = [x for x in links if not any(s in urlparse(x).netloc.lower() for s in _SOCIAL)]
    return (own or links or [None])[0]


def parse_price(text):
    """("$15–20", "21") from 19hz's "$15-20 | 21+". A free-before-ten cover keeps its price, so
    the night never lands on the Free page."""
    price, age = None, None
    for part in (x.strip() for x in re.split(r"[|\n]", text or "")):
        m = _AGE_RE.match(part)
        if m:
            age = f"{m.group(1)}+" if m.group(1) else "All ages"
        elif part and price is None:
            nums = [float(n.replace(",", "")) for n in re.findall(r"\$\s*(\d[\d,]*(?:\.\d+)?)", part)]
            nums += [float(n.replace(",", "")) for n in re.findall(r"\d\s*[-–]\s*\$?(\d[\d,]*(?:\.\d+)?)", part)]
            if nums:
                lo, hi = min(nums), max(nums)
                price = f"${lo:.0f}" if lo == hi else f"${lo:.0f}–{hi:.0f}"
                if re.search(r"(?i)\bfree\b", part):
                    price = f"Up to ${hi:.0f}"
                elif part.rstrip().endswith("+") and lo == hi:
                    price += "+"
            elif re.match(r"(?i)free\b", part):
                price = "Free"
    return price, age


def _table_rows(html):
    """Each row's cells. 19hz leaves its <td>s open, which html.parser nests one inside the next, so
    the markup is cut at every <tr> and <td> and each cell parsed on its own."""
    for row in re.split(r"(?i)<tr\b[^>]*>", html)[1:]:
        cells = re.split(r"(?i)<td\b[^>]*>", re.split(r"(?i)</(?:tr|tbody|table)>", row, maxsplit=1)[0])[1:]
        if cells:
            yield [BeautifulSoup(re.sub(r"(?i)</td>", "", c), "html.parser") for c in cells]


def parse_19hz(html, now=None):
    """Rows of a 19hz event listing: time | title @ venue (city) | tags | price|age | promoters | links | date."""
    from scrapers import EASTERN, is_placeholder_or_closed_event
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    for tds in _table_rows(html):
        if len(tds) < 6:
            continue
        day = re.search(r"(\d{4})/(\d{2})/(\d{2})", tds[-1].get_text(" ", strip=True))
        a = tds[1].find("a", href=True)
        if not day or not a:
            continue
        when, what = tds[0].get_text(" ", strip=True), re.sub(r"\s+", " ", tds[1].get_text(" ", strip=True))
        title, sep, place = what.rpartition(" @ ")
        m = re.match(r"^(.*)\(([^()]*)\)\s*$", place)
        if not (sep and m and title.strip()):
            continue
        venue, city = m.group(1).strip(" ,"), m.group(2).split(",")[0].strip()
        title = title.strip()
        if city.lower() not in _NEAR or _NOT_A_PARTY.search(title) or is_placeholder_or_closed_event(title):
            continue
        d = datetime(*map(int, day.groups()), tzinfo=EASTERN)
        t = _TIME_RE.search(when)
        end, iso = None, d.date().isoformat()  # a day with no time shows as "Time TBA"
        if t:
            start = d.replace(hour=_hour(t.group(1), t.group(3)), minute=int(t.group(2) or 0))
            if t.group(4):
                end = d.replace(hour=_hour(t.group(4), t.group(6)), minute=int(t.group(5) or 0))
                if end <= start:
                    end += timedelta(days=1)
                if start.hour < 12 and end - start > timedelta(hours=12):
                    continue  # "(9am-2am)" is a 9 PM party typed wrong; don't guess
                end = end.astimezone(timezone.utc).isoformat()
            if start.astimezone(timezone.utc) < now - timedelta(hours=6):
                continue
            iso = start.astimezone(timezone.utc).isoformat()
        elif "(" in when or d.date() < now.astimezone(EASTERN).date():
            continue  # a multi-day run "(Fri 11am-Sun 1pm)", or already over
        secret = re.match(r"(?i)^tba\b\s*[-:]*\s*(.*)$", venue)
        if secret:
            venue = secret.group(1).strip() or "Location TBA"
        venue = _ROOMS.get(venue.lower(), venue)
        if venue.lower() in _NEAR:
            continue  # "@ Boston (Boston)": no room to send anyone to
        tags = [x.strip() for x in tds[2].get_text(" ", strip=True).split(",") if x.strip()]
        price, age = parse_price(tds[3].get_text("|", strip=True))
        promoter = re.sub(r"\s+", " ", tds[4].get_text(" ", strip=True)) if len(tds) > 5 else ""
        url = _best_link(a["href"], [x["href"] for x in tds[5].find_all("a", href=True)] if len(tds) > 6 else [])
        key = (title.lower(), iso, venue.lower())
        if not url or key in seen:
            continue
        seen.add(key)
        club = age not in (None, "All ages") or bool(tags)
        row = {"name": title[:160], "date": iso, "end": end, "url": url, "venue": venue[:80], "price": price,
               "category": "clubbing" if club else "music"}
        row.update({k: v for k, v in (("music_tags", tags[:6]), ("age", age), ("promoter", promoter[:80])) if v})
        out.append(row)
    return out


def scrape_19hz(url, ua):
    from scrapers import _SESSION, UA_CHROME
    r = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=20)
    r.raise_for_status()
    r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
    rows = parse_19hz(r.text)
    if not rows:  # Massachusetts always has dozens: none means the page changed
        raise RuntimeError("19hz returned no Boston-area rows")
    return rows


_CLUB_DATE = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})\s+(\d{1,2}):(\d{2})\s*([AP]M)", re.I)


def parse_scorpion(html, base, now=None):
    """scorpionboston.com/events (Webflow): one list item per night, with its date and time, the
    DJ's name (also the picture's alt text) and a ticket link."""
    from scrapers import EASTERN
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    for item in BeautifulSoup(html, "html.parser").select('[role="listitem"], .w-dyn-item'):
        text = re.sub(r"\s+", " ", item.get_text(" ", strip=True))
        m = _CLUB_DATE.search(text)
        if not m:
            continue
        try:
            day = datetime.strptime(m.group(1).title(), "%B %d, %Y")
        except ValueError:
            continue
        start = day.replace(hour=_hour(m.group(2), m.group(4)), minute=int(m.group(3)), tzinfo=EASTERN)
        img = item.find("img", alt=True)
        name = (img["alt"].strip() if img else "") or next(
            (p.get_text(" ", strip=True) for p in item.find_all(["p", "h2", "h3"])
             if p.get_text(strip=True) and not _CLUB_DATE.search(p.get_text(" ", strip=True))), "")
        if not name or start.astimezone(timezone.utc) < now - timedelta(hours=6) or (name, start) in seen:
            continue
        seen.add((name, start))
        hrefs = [urljoin(base, a["href"]) for a in item.find_all("a", href=True)]
        tickets = [h for h in hrefs if not re.search(r"speakeasygo|spkeasy", h) and h.rstrip("/") != base.rstrip("/")]
        out.append({"name": name[:160], "date": start.astimezone(timezone.utc).isoformat(), "url": (tickets or [base])[0],
                    "venue": "Scorpion Bar Boston", "address": "58 Seaport Blvd, Boston, MA 02210", "price": None,
                    "age": "21+", "category": "clubbing"})
    return out


def scrape_scorpion(url, ua):
    from scrapers import _SESSION, UA_CHROME
    r = _SESSION.get(url, headers={"User-Agent": ua or UA_CHROME}, timeout=15)
    r.raise_for_status()
    return parse_scorpion(r.text, url)
