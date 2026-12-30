"""Is a listing online-only (Zoom, webinar, livestream)? The sites list things to go to, so those stay off.

online_only(event) reads what a source gave us: title, venue, address, description. online_only_page(html) reads
an event's own page. Both return the reason ("" when it's in person). A hybrid event has a room, so it stays.
The same file is in nyc_events and boston_events; keep them in step."""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

_TITLE_RE = re.compile(
    r"\bdrawing from a distance\b|\bonline\b|\bvirtual(?:ly)?\b(?!\s+(?:reality|pinball|golf|dj|biotech))|\bwebinar\b|"
    r"\blive\s*stream(?!\w*\s+q\s*&)|\b(?:on|via|over|by)\s+zoom\b|[(\[]\s*zoom\s*[)\]]|"
    r"\bzoom\s+(?:meeting|call|session|meetup|class(?:es)?|workshop|dance(?:\s+class(?:es)?)?)\b", re.I)
# Words that say there's a room as well: "In-Person & Online", "Boudreau/Virtual", "Scott's House & Zoom", "Meet-and-Greet"
_ROOM_RE = re.compile(r"\bin[- ]?person\b|\bhybrid\b|\birl\b|\bon[- ]?site\b|\bmeet[- ]and[- ]greet\b", re.I)
# "Virtual/Online Events" (NYC Parks) is two words for online, not a room and a stream
_ALSO_RE = re.compile(r"\b(?!(?:virtual|online|zoom|web)\b)\w[\w.'’)]*\s*(?:/|&|\+|\band\b|\bor\b|\balso\b)\s*(?:also\s+)?(?:via\s+|on\s+)?(?:online|virtual|zoom|live\s*stream)", re.I)
# "Online and International Contexts", "online dating stories": the subject of the event, not where it is
_SUBJECT_RE = re.compile(r"\bin online\b|\bonline (?:dating stor|safety|privacy|security|scams?|shopping|banking|selling|business|presence|and )", re.I)

_PLACE_RE = re.compile(r"\bonline\b|\bvirtual\b|\bzoom\b|\bwebinar\b|\bweb[- ]based\b|\blivestream\b", re.I)
_PLACE_BUSINESS_RE = re.compile(r"\bvirtual reality\b|\bzoom (?:room|tan|care)\b|\bonline (?:lounge|cafe|café|bar)\b", re.I)

_TEXT_RES = [re.compile(p, re.I) for p in (
    r"\bvirtual (?:event|session|program|class|workshop|meeting|talk|course|gathering|lecture)\b",
    r"\b(?:course|class(?:es)?|event|program|session|workshop|meeting|talk|lecture|series|group|club)s?\s+(?:is|are|will be|takes? place|meets?|(?:is |will be )?(?:held|hosted|offered|conducted))\s+(?:now\s+|entirely\s+|fully\s+)?(?:held\s+|offered\s+)?(?:virtual(?:ly)?|online|(?:on|via|over|through) zoom)\b",
    r"\blive (?:interactive )?online (?:class|discussion|workshop|session)\b|\bclasses held online\b|\bmeet virtually\b|\bmeeting via zoom\b|\blive on zoom\b|\bbook club on zoom\b|\bmeet\b[^.\n]{0,25}\bon zoom\b",
    r"(?<!register )(?<!tickets )(?<!sign up )\bonline (?:\w+ ){0,2}(?:event|book club|workshop|class|webinar|info(?:rmation)? session)\b",
    r"\bzoom link will be\b|\bsent (?:a|the) (?:zoom )?link\b[^.\n]{0,40}\b(?:zoom|virtual)|\b(?:receive|for) the zoom link\b|\blocation:\s*(?:zoom|online|virtual)\b",
    r"\bregister here:?\s*\(?https?://(?:\w+\.)?zoom\.us/",
    # Meetup hosts who put a street address on a video call
    r"\bspeed dating (?:on|via|over) zoom\b|\bzoom speed dating\b|\bformat:\s*(?:virtual|online|zoom)\b|\blocation:\s*from home\b",
    r"\bhow to join\b[^.\n]{0,40}\bon zoom\b|\b(?:conducted|held) (?:\w+ )?(?:via|by|through) remote participation\b",
)]
# Only on the event's own page, where a "Register here" link names what it opens
_PAGE_RES = [re.compile(p, re.I) for p in (
    r"\bregister(?: here)?:?\s*(?:meeting|webinar) registration\s*[-–—]\s*zoom\b", r"\bvirtual evening\b", r"\b(?:this|the) (?:virtual|zoom) (?:event|class|session|program|space)\b",
    r"\bjoin us for (?:a|an|our) (?:\w+ )?virtual\b|\bvirtual (?:open house|panel discussion)\b|\bvirtual trainings:|\bjoin (?:us|the \w+) virtually\b",
    r"\b(?:where|venue):?\s*(?:online|virtual)\b",
    r"\bparticipate (?:through|via|on) zoom\b",
    r"\blocation:?\s*(?:virtual|online)\b", r"\bonline \(zoom\)\s*\(map\)", r"\blive via zoom\b")]
# In a description these mean the Zoom is an extra, or another event of the same group's
_TEXT_ROOM_RE = re.compile(
    r"\bin[- ]?person\b|\bhybrid\b|\bin real life\b|\birl\b|\bboth\b[^.\n]{0,40}\bonline\b|\balso (?:via|on|available)\b|\bor (?:via |on |by )?zoom\b|"
    r"\bif you (?:will be|are|can't|cannot|would like|'d like|prefer)\b[^.\n]{0,40}\b(?:virtual|online|zoom)|"
    r"\b(?:does not|doesn't|not) (?:occur |take place |be )?online\b|\bback in person\b|\bvirtually and\b|\band virtual|\bother\b[^.\n]{0,30}\bonline\b|"
    r"\balso be (?:\w+ )?(?:live|broadcast|streamed|held|available)|\b(?:simultaneously|synchronously)\b|\bin[- ]store\b|"
    r"\bour (?:other |global )?[^.\n]{0,30}online events\b|\bvirtual events celebrating\b", re.I)


# Confirmed online by opening their pages in the 2026-12-21 audit; the listing itself doesn't say so
_KNOWN_ONLINE = {
    # 2026-12-30: "Where Online - Zoom", "virtual panel discussion", "virtual open house"
    "tfana.org/events/king-lear-discussion-group-with-tanya-pollard-2027-01-28-700-pm",
    "njpac.org/event/a-roof-over-every-head",
    "intrepidmuseum.org/inspiration-academy-new-year-kick",
    "acemakerspace.org/event/ace-makerspace-board-meeting-virtual-1-12-27",
    "acemakerspace.org/event/new-member-orientation-now-online-1-7-27",
    "bronxriver.org/event/friends-of-shoelace-park-meeting-9",
    "bronxriver.org/event/january-foodway-team-meeting-3",
    "bronxriver.org/event/nyc-food-forest-coalition-january-meeting",
    "cccadi.org/events/laletra2027",
    "green-wood.com/event/digging-deeper-public-history-at-green-wood-members-only",
    "harvardsquare.com/event/people-pleasing-with-hannah-bonham-young-at-lovestruck-books",
    "holostudios.nyc/event-details/holography-club-2026-12-25-15-00",
    "lincolnsquarebid.org/event/chair-yoga-qigong-tai-chi-easy-fusion-3/2026-12-23",
    "lincolnsquarebid.org/event/mindfulness-meditation-3",
    "lincolnsquarebid.org/event/morning-meditation-5",
    "lincolnsquarebid.org/event/the-art-of-writing-ethical-wills-or-wisdom-letters",
    "magictheatre.org/calendar/pollinated-cjagk",
    "meetup.com/frenchies/events/317706663",
    "miltonlibrary.libcal.com/event/17563417",
    "miltonlibrary.libcal.com/event/17563448",
    "somervillepubliclibrary.assabetinteractive.com/calendar/online-beginner-ell-class-207",
    "somervillepubliclibrary.assabetinteractive.com/calendar/online-intermediate-ell-conversation-group-364",
}

# The same for a series whose every date gets a new link. The center's calendar gives its street address,
# but the sign-up page (lu.ma/GASS14Slot1) says the appointments are on Zoom.
_KNOWN_ONLINE_SERIES = ("lgbtbrooklyn.org/event-details/gender-affirming-surgery-support-letters-counseling",)


# Where an event's own page turns to other events
_PAGE_REST_RE = re.compile(r"\b(?:more|related|upcoming|other|similar) (?:events|programs)\b|\byou may also like\b|\bevent navigation\b|\bprevious previous\b", re.I)


def _bare(url):
    return re.sub(r"^https?://(?:www\.)?", "", str(url or "").split("#")[0]).rstrip("/")


def online_only(event):
    """Why this listing is online-only, or "" when it isn't (or says there's a room too)."""
    name = str(event.get("name") or "")
    venue, address = str(event.get("venue") or ""), str(event.get("address") or "")
    text = str(event.get("description") or "")
    url = _bare(event.get("url"))
    if url in _KNOWN_ONLINE or url.startswith(_KNOWN_ONLINE_SERIES):
        return "page checked by hand"
    if _ROOM_RE.search(name):
        return ""
    if _TITLE_RE.search(name) and not _ALSO_RE.search(name) and not _SUBJECT_RE.search(name):
        return "title"
    for place in (venue, address):
        if _PLACE_RE.search(place) and not (_ROOM_RE.search(place) or _ALSO_RE.search(place) or _PLACE_BUSINESS_RE.search(place)):
            return "venue"
    if any(r.search(text) for r in _TEXT_RES) and not _TEXT_ROOM_RE.search(text):
        return "description"
    return ""


def online_only_page(page_html, soup=None):
    """The same for an event's own page: its structured data, its "Online" tag, then what it says."""
    from bs4 import BeautifulSoup
    page_html = page_html or ""
    if "MixedEventAttendanceMode" in page_html:
        return ""
    if "OnlineEventAttendanceMode" in page_html and "OfflineEventAttendanceMode" not in page_html:
        return "structured data"
    soup = soup or BeautifulSoup(page_html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "aside", "form"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", (soup.find("main") or soup.find("article") or soup.body or soup).get_text(" ", strip=True))
    rest = _PAGE_REST_RE.search(text, 200)
    text = text[:rest.start()] if rest else text
    if len(text) > 12000 or _TEXT_ROOM_RE.search(text):  # a listing page, or it says there's a room
        return ""
    return "page text" if any(r.search(text) for r in _TEXT_RES + _PAGE_RES) else ""


# Pages worth opening: talks, classes and meetings on small calendars. A ticket seller, a show at a room and the
# feeds whose readers already ask for in-person events only (Eventbrite, Meetup, Luma) are left out.
_PAGE_TITLE_RE = re.compile(
    r"class|workshop|talk|lecture|book|read|writ|poet|author|conversation|discuss|seminar|session|course|lesson|learn|draw|sketch|"
    r"meditat|mindful|yoga|qigong|tai chi|club|circle|support|training|panel|symposium|language|english|french|spanish|craft|"
    r"genealog|career|meeting|commission|committee|hearing|group|counsel|check-in|screening|webinar|swap|affinity|academy|doctor|expert|enjoying|history|resume|orientation|forum|study|prayer|storytime|program", re.I)
_PAGE_SKIP_RE = re.compile(
    r"eventbrite\.|meetup\.com|lu\.ma|luma\.com|bibliocommons|bklynlibrary|ticketmaster|seatgeek|ticketweb|dice\.fm|songkick|axs\.com|"
    r"etix|seetickets|eventim|venuepilot|veezi|drafthouse|allevents|google\.|instagram|facebook|resy\.com|feverup|"
    r"comedy|improv|jazz|trivia|sporcle|danceus|ifpapinball|bostoncalendar", re.I)
PAGES_PER_RUN, PAGES_PER_HOST, PAGE_TTL, PAGE_SECONDS = 300, 15, 21 * 86400, 240
# An event can move online at the last minute (weather), so one in the next two days is read again
SOON_DAYS, SOON_TTL = 2, 12 * 3600
RULES = 2  # raise it when the page rules change: answers from older rules are asked again


def drop_online_only(results, fetch=None, cache_path=None, limit=PAGES_PER_RUN, seconds=PAGE_SECONDS):
    """Take online-only events out of every source's list. fetch(url) -> html also opens the pages of the soonest
    talks and classes on small calendars, because many say "Zoom" only there; answers are kept in cache_path.
    A site that refuses isn't asked again in the run. Returns how many listings went."""
    dropped = 0

    def sweep(why_of):
        nonlocal dropped
        for r in results:
            keep = []
            for e in r.get("events") or []:
                why = why_of(e)
                if why:
                    dropped += 1
                    print(f"Online-only ({why}), dropped from {r.get('venue')}: {e.get('name')} ({str(e.get('date'))[:10]})")
                else:
                    keep.append(e)
            if len(keep) != len(r.get("events") or []):
                r["events"] = keep

    sweep(online_only)
    if fetch is None:
        return dropped
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, TypeError, ValueError):
        cache = {}
    now, started, pages = time.time(), time.monotonic(), {}
    for r in results:
        listing = str(r.get("url") or r.get("venue_url") or "").rstrip("/")
        names = {}
        for e in r.get("events") or []:
            names.setdefault(e.get("url"), set()).add(e.get("name"))
        for e in r.get("events") or []:
            url, name = str(e.get("url") or ""), str(e.get("name") or "")
            if (url.startswith("http") and url.rstrip("/") != listing and len(names[e.get("url")]) == 1
                    and _PAGE_TITLE_RE.search(name) and not _ROOM_RE.search(name)
                    and not _PAGE_SKIP_RE.search(urlparse(url).netloc)):
                pages[url] = min(pages.get(url, "9999"), str(e.get("date")))
    by_host, picked = {}, 0
    soon = time.strftime("%Y-%m-%d", time.gmtime(now + SOON_DAYS * 86400))
    for url in sorted(pages, key=pages.get):
        if picked >= limit:
            break
        group = by_host.setdefault(urlparse(url).netloc, [])
        ttl = SOON_TTL if pages[url][:10] <= soon else PAGE_TTL
        known = cache.get(url) or {}
        if (known.get("rules") != RULES or now - known.get("ts", 0) > ttl) and len(group) < PAGES_PER_HOST:
            group.append(url)
            picked += 1

    def read(urls):
        for url in urls:
            if time.monotonic() - started > seconds:
                return
            try:
                cache[url] = {"ts": now, "rules": RULES, "why": online_only_page(fetch(url))}
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (404, 410):
                    continue
                return  # refused or down: leave the site alone until the next run

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(read, [g for g in by_host.values() if g]))
    sweep(lambda e: (cache.get(e.get("url")) or {}).get("why") if e.get("url") in pages else "")
    try:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in cache.items() if now - v.get("ts", 0) < 2 * PAGE_TTL}, f)
    except OSError:
        pass
    print(f"Online check: {picked} event pages to read, {dropped} listings dropped")
    return dropped
