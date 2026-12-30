"""Shared helpers for the pages ported from nycfunevents.com (venue_pages.py, neighborhood_pages.py,
directory_pages.py): page URLs and meta tags, schema.org events, the thin-page rule, the header bar and footer.

The NYC site keeps these in its seo.py; Boston's guides build their own in template.py, so this module holds
only what the ported pages need, written for Boston.
"""
import os
import re
from datetime import datetime, timedelta
from html import escape
from urllib.parse import quote, urlsplit, urlunsplit

import policy_pages
from scrapers import EASTERN

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE_NAME = "Wicked Boston Events"
GITHUB_PAGES_URL = "https://behlv10.github.io/boston_events"
_OG_IMAGE_VERSION = datetime.now(EASTERN).strftime("%Y%m%d%H")
DEFAULT_TITLE = "Things to Do in Boston This Week: Concerts, Comedy & Free Events · Wicked Boston Events"
DEFAULT_DESCRIPTION = ("Live music, comedy, theater, nightlife and free events across Boston, Cambridge & Somerville. "
                       "Updated several times a day.")


def get_site_url():
    """Canonical base URL with no trailing slash: CNAME file > SITE_URL env > GitHub Pages."""
    try:
        with open(os.path.join(ROOT, "CNAME"), encoding="utf-8") as f:
            domain = f.read().strip()
        if domain:
            domain = re.sub(r"^https?://", "", domain).strip("/")
            return f"https://{domain}"
    except OSError:
        pass
    return (os.environ.get("SITE_URL") or GITHUB_PAGES_URL).rstrip("/")


def page_url(path="", site_url=None):
    base = (site_url or get_site_url()).rstrip("/")
    path = path.lstrip("/")
    return f"{base}/{path}" if path else f"{base}/"


def build_seo_meta_tags(title=None, description=None, path="", image_path="og-image.jpg", site_url=None,
                        noindex=False, feed_path="feed.xml", feed_title=None):
    """<title>, description, canonical, OpenGraph and Twitter card tags. noindex keeps a page out of
    search (see is_thin) while still letting crawlers follow its links."""
    site_url = site_url or get_site_url()
    canonical = page_url(path, site_url)
    img = f"{page_url(image_path, site_url)}?v={_OG_IMAGE_VERSION}"
    t = escape(title or DEFAULT_TITLE)
    d = escape(description or DEFAULT_DESCRIPTION)
    robots = "noindex, follow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{escape(canonical)}">
<link rel="alternate" type="application/rss+xml" title="{escape(feed_title or f'{SITE_NAME} — upcoming events')}" href="{escape(page_url(feed_path, site_url))}">
<meta property="og:locale" content="en_US">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(img)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{escape(img)}">
<link rel="icon" href="{escape(page_url('favicon.ico', site_url))}" sizes="48x48">
<link rel="icon" href="{escape(page_url('favicon.svg', site_url))}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{escape(page_url('apple-touch-icon.png', site_url))}">
<link rel="manifest" href="{escape(page_url('site.webmanifest', site_url))}">"""


# --- schema.org ---

# Kept in step with nyc_events' seo.py. "$25", "$1,250" or "EUR 71.26" (scrapers._format_price_range), but not
# "$20 minimum" or "$5 off"
_AMOUNT_RE = re.compile(
    r"(?:\$|\b(?P<cur>EUR|GBP|CAD)\b)\s?(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?![\d,]*\d)"
    r"(?!\s*(?:(?:food|drink|bar|item|table|spend)\s+)?min(?:imum|\.|\b)|\s*(?:off|discount)\b)")
_NEXT_AMOUNT_RE = re.compile(r"\s*(?:-|–|—|/|,|to|or)\s*(?=\$)")
# What people are asked for, not what a ticket costs
_DONATION_RE = re.compile(r"donat|suggested|pay[- ]what|sliding scale", re.I)
# A free tier next to a paid one ("Free / $10"), or a cover that only starts later ("$15 after 10 pm"): the amount
# isn't the cheapest way in, and we can't say who gets in for nothing
_PART_FREE_RE = re.compile(r"^\s*(?:free|no cover)\s*(?:-|–|—|/|or|to)\s*\$|^\s*\$[\d.,]+\s+after\b", re.I)

_SOLD_OUT_PRICE_RE = re.compile(r"\bsold[- ]?out\b", re.I)
# "Yo La Tengo [SOLD OUT]", "SOLD OUT! Trisha Paytas", not "Almost sold out"
_SOLD_OUT_NAME_RE = re.compile(r"[\[(]\s*sold[- ]?out\W*[\])]|^\W*sold[- ]?out\b\s*[!:|–—-]|[|–—-]\s*sold[- ]?out\W*$", re.I)


def price_and_currency(price):
    """The cheapest ticket in a listing's price text as ("25", "USD"), or None when it names no ticket price.
    Of several amounts the first counts ("$75; $60 for members"), or the one right after it if lower."""
    text = str(price or "")
    m = None if _DONATION_RE.search(text) or _PART_FREE_RE.search(text) else _AMOUNT_RE.search(text)
    if not m:
        return None
    low = m.group("n").replace(",", "")
    sep = _NEXT_AMOUNT_RE.match(text, m.end())
    second = _AMOUNT_RE.match(text, sep.end()) if sep and not m.group("cur") else None
    if second:
        low = min(low, second.group("n").replace(",", ""), key=float)
    return low, m.group("cur") or "USD"


_BAD_PCT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")


def schema_url(url, fallback=None):
    """RFC 3986 ASCII http(s) URL for JSON-LD (`Event.url`, `Offer.url`, etc.), or `fallback`.
    Percent-encodes non-ASCII, space and unsafe characters without double-encoding valid %XX escapes,
    and punycode-encodes internationalized hostnames."""
    if not isinstance(url, str):
        return fallback
    raw = url.strip()
    if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return fallback
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return fallback
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return fallback
    try:
        host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return fallback
    if not _HOST_RE.match(host):
        return fallback
    netloc = f"{host}:{port}" if port else host
    path = quote(_BAD_PCT_RE.sub("%25", parts.path), safe="/:@!$&'()*+,;=-._~%")
    query = quote(_BAD_PCT_RE.sub("%25", parts.query), safe="=/?:@!$&'()*+,;=-._~%")
    fragment = quote(_BAD_PCT_RE.sub("%25", parts.fragment), safe="/?:@!$&'()*+,;=-._~%")
    return urlunsplit((scheme, netloc, path, query, fragment))


def event_offer(e, url):
    """schema.org Offer. price and priceCurrency always go together: "0" for a free event, the cheapest ticket
    when the listing gives a price, and neither when it doesn't."""
    from template import _is_event_free

    sold_out = (e.get("sold_out") or _SOLD_OUT_PRICE_RE.search(str(e.get("price") or ""))
                or any(_SOLD_OUT_NAME_RE.search(e.get(k) or "") for k in ("name", "title")))
    offer = {"@type": "Offer", "availability": f"https://schema.org/{'SoldOut' if sold_out else 'InStock'}"}
    clean = schema_url(url)
    if clean:
        offer["url"] = clean
    known = ("0", "USD") if _is_event_free(e) else price_and_currency(e.get("price"))
    if known:
        offer["price"], offer["priceCurrency"] = known
    return offer


def event_schema(e, site_url=None):
    """schema.org Event for one deduplicated event (needs _time from group_by_date)."""
    from template import CITY_LABELS, _event_city
    from venues_geo import resolve_event_geo

    t = e.get("_time")
    name = (e.get("name") or "").strip()
    if not t or not name:
        return None
    site_url = site_url or get_site_url()
    venue = e.get("venue") or e.get("_source_venue") or "Boston"
    geo = resolve_event_geo(e)
    city = _event_city(venue, e.get("_source_venue"), e)
    locality = CITY_LABELS.get(city, "Boston") if city not in ("other", "citywide") else "Boston"
    address = {"@type": "PostalAddress", "addressLocality": locality, "addressRegion": "MA", "addressCountry": "US"}
    street = (geo or {}).get("address") or e.get("address")
    if street:
        address["streetAddress"] = street
    place = {"@type": "Place", "name": venue, "address": address}
    if geo:
        place["geo"] = {"@type": "GeoCoordinates", "latitude": geo["lat"], "longitude": geo["lng"]}
    url = schema_url(e.get("url") or e.get("link"), page_url("", site_url))
    item = {
        "@type": "Event",
        "name": name,
        "startDate": t.date().isoformat() if e.get("_time_unknown") else t.replace(microsecond=0).isoformat(),
        "eventStatus": "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": place,
        "image": [page_url("og-image.jpg", site_url)],
        "url": url,
        "description": (e.get("description") or f"{name} at {venue}, {locality}.")[:300],
        "organizer": {"@type": "Organization", "name": e.get("_presenter") or venue, "url": url},
    }
    offer = event_offer(e, url)
    if "price" in offer:
        item["offers"] = offer
    return item


def _upcoming(dated, days=None, start=None, include_tba=False, live=False, now=None):
    """Events from `start` on (two hours ago by default), in start order. With live=True, everything that isn't
    over yet instead, however long ago it started (template.over_at): what venue and neighborhood pages list."""
    from template import over_at

    now = now or datetime.now(EASTERN)
    start = start or now - timedelta(hours=2)
    end = now + timedelta(days=days) if days else None
    out, tba = [], []
    rows = dated if (dated and isinstance(dated[0], dict)) else [e for _day, evs in (dated or []) for e in evs]
    for e in rows:
        t = e.get("_time")
        on = t and (over_at(e) > now if live and not e.get("film_only") else t >= start)
        if on and (end is None or t <= end):
            out.append(e)
        elif include_tba and t is None:
            tba.append(e)
    out.sort(key=lambda e: e["_time"])
    return out + tba



_HUB_CSS = """
  :root { --bg:#0c0e14; --card:#151822; --card-hover:#1c202e; --fg:#eef1f8; --muted:#8e96a8; --accent:#5d9bff;
          --border:rgba(255,255,255,0.08); --green:#4ade80; --gold:#ffd866; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); line-height:1.5;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
  header { background:var(--card); border-bottom:1px solid var(--border); padding:14px 20px;
           display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px 16px; }
  .logo { font-weight:800; color:var(--fg); text-decoration:none; font-size:17px; white-space:nowrap; margin-right:auto; }
  .logo span { color:var(--accent); }
  .hub-nav { display:flex; align-items:center; gap:6px; flex-wrap:wrap; font-size:13.5px; margin:0; }
  .hub-nav a { color:var(--muted); text-decoration:none; padding:5px 12px; border-radius:999px; font-weight:600;
               white-space:nowrap; transition:all 0.15s ease; }
  .hub-nav a:hover, .hub-nav a.active { color:var(--accent); font-weight:700; }
  @media (min-width:761px) {
    /* One row on desktop: a long active hub label ("Crafts, Pottery, Knitting & Maker Workshops")
       used to push the theme toggle onto a second line of its own. */
    header { flex-wrap:nowrap; }
    .logo { flex-shrink:0; }
    .hub-nav { min-width:0; flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
    .hub-nav::-webkit-scrollbar { display:none; }
    .hub-nav a { flex-shrink:0; }
    header .hub-theme-toggle { flex-shrink:0; }
  }
  @media (max-width:760px) {
    header { padding:10px 14px; gap:8px 12px; }
    .logo { order:1; }
    header .hub-theme-toggle { order:2; margin-left:0; flex-shrink:0; }
    .hub-nav { order:3; flex:1 0 100%; max-width:100%; flex-wrap:nowrap; overflow-x:auto;
               -webkit-overflow-scrolling:touch; scrollbar-width:none; gap:6px; padding:2px 0; font-size:13px; }
    .hub-nav::-webkit-scrollbar { display:none; }
    .hub-nav a { flex-shrink:0; padding:5px 11px; border:1px solid var(--border); background:var(--bg); }
    .hub-nav a.active { border-color:var(--accent); }
  }
  main { max-width:980px; margin:0 auto; padding:28px 16px 56px; }
  .hero { text-align:center; padding-bottom:22px; margin-bottom:22px; border-bottom:1px solid var(--border); }
  .hero h1 { font-size:clamp(24px,5vw,32px); margin:0 0 8px; }
  .hero p { color:var(--muted); margin:0 auto 16px; max-width:640px; }
  .count { color:var(--muted); font-size:13px; margin-bottom:14px; }
  .cta { display:inline-block; background:var(--accent); color:#0c0e14; padding:10px 20px; border-radius:999px;
         font-weight:700; font-size:14px; text-decoration:none; }
  h2.day { font-size:13px; text-transform:uppercase; letter-spacing:.08em; color:var(--accent); margin:26px 0 10px; }
  .grid { display:flex; flex-direction:column; gap:8px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:10px 14px; min-width:0;
          display:grid; grid-template-columns:78px minmax(0,1fr); column-gap:12px; align-items:start; }
  .card > .meta { grid-row:1 / span 3; flex-direction:column; justify-content:flex-start; align-items:flex-start; gap:6px; padding-top:2px; }
  .card > :not(.meta) { grid-column:2; }
  .card > .meta .badge { white-space:normal; max-width:100%; overflow-wrap:break-word; line-height:1.3; padding:1px 6px; }
  @media (max-width:520px) { .card { grid-template-columns:64px minmax(0,1fr); column-gap:10px; } }
  .card:hover { background:var(--card-hover); }
  .meta { display:flex; justify-content:space-between; gap:8px; font-size:12px; color:var(--muted); }
  .badge { font-size:11px; padding:1px 8px; border-radius:999px; font-weight:600; white-space:nowrap; }
  .free { background:rgba(74,222,128,.16); color:var(--green); border:1.5px solid var(--green); }
  .price { background:rgba(255,255,255,.08); }
  .card h3 { font-size:15px; margin:0 0 3px; line-height:1.35; overflow-wrap:anywhere; }
  .card h3 a { color:var(--fg); text-decoration:none; }
  .card h3 a:hover { color:var(--accent); text-decoration:underline; }
  .venue { font-size:12.5px; color:var(--muted); overflow-wrap:anywhere; }
  .also { font-size:12px; color:var(--accent); margin-top:4px; }
  .card[hidden], h2.day[hidden] { display:none; }
  .hub-city-chips { display:flex; flex-wrap:wrap; gap:6px; justify-content:center; margin-bottom:16px; }
  .hub-city-chip { background:transparent; color:var(--fg); border:1px solid var(--border); border-radius:999px; padding:5px 14px;
                   font:inherit; font-size:13px; cursor:pointer; }
  .hub-city-chip:hover { border-color:var(--accent); }
  .hub-city-chip.active { background:var(--accent); border-color:var(--accent); color:#0c0e14; font-weight:700; }
  .hub-more-guides { margin-top:40px; padding-top:24px; border-top:1px solid var(--border); }
  .hub-more-guides h2 { font-size:18px; margin:0 0 14px; }
  .hub-more-guides-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:12px; }
  .hub-guide-card { display:flex; align-items:flex-start; gap:10px; padding:12px 14px; border-radius:12px;
                    border:1px solid var(--border); background:var(--card); color:var(--fg); text-decoration:none; transition:all 0.15s ease; }
  .hub-guide-card:hover { transform:translateY(-1px); border-color:var(--accent); }
  .hub-guide-card.active { border-color:var(--accent); }
  .hub-guide-card-icon { font-size:22px; line-height:1; }
  .hub-guide-card-info strong { display:block; font-size:14px; margin-bottom:2px; }
  .hub-guide-card-info p { margin:0; font-size:12px; color:var(--muted); line-height:1.35; }
  footer { border-top:1px solid var(--border); padding:22px 16px; text-align:center; font-size:12px; color:var(--muted); }
  footer .hub-subscribe { font-size:13px; margin:0 0 10px; }
  .card .venue a { color:inherit; text-decoration:underline; text-decoration-color:var(--border); text-underline-offset:2px; }
  footer a { color:var(--accent); text-decoration:none; display:inline-block; padding:5px 2px; }
"""


def site_footer_links(prefix="../"):
    """The link set every ported page's footer ends with."""
    return (f'<a href="{prefix}">{SITE_NAME}</a> · independent, ad-free calendar of Boston, Cambridge &amp; Somerville events ·\n'
            f'  <a href="{prefix}things-to-do/">Things to Do in Boston</a> · '
            f'<a href="{prefix}free-museum-days/">Free Museum Days</a> · '
            f'<a href="{prefix}exhibitions/">Art Exhibitions</a> · '
            f'<a href="{prefix}venues/">Venues</a> · <a href="{prefix}neighborhoods/">Neighborhoods</a> · '
            f'<a href="{prefix}newsletter/">Newsletter</a> · '
            f'<a href="{prefix}feed.xml">All events RSS</a> · <a href="{prefix}events.ics">All events (iCal)</a> · '
            f'{policy_pages.footer_links_html(prefix)}')


_NAV_CURRENT_LABELS = {"venues": "Venues", "classes": "Classes"}


def _hub_nav(active_slug, prefix="../"):
    """The guides' header links (template._MAIN_NAV) with this page's prefix, plus the More menu."""
    import follow_pages
    import guide_hubs
    import template

    links = []
    seen = set()
    seen.update(("neighborhoods", follow_pages.SLUG))
    for href, label, slug in template._MAIN_NAV:
        seen.add(slug)
        cls = ' class="active" aria-current="page"' if slug and slug == active_slug else ""
        links.append(f'<a href="{prefix}{href[3:]}"{cls}>{label}</a>')
    links.insert(1, guide_hubs.my_feed_link_html(prefix, active_slug == follow_pages.SLUG))
    new_years = guide_hubs.new_years_link_html(prefix, active_slug == "new-years-eve")
    if new_years:
        links.insert(2, new_years)
    if active_slug and active_slug not in seen:
        label = _NAV_CURRENT_LABELS.get(active_slug) or template._current_nav_label(active_slug)
        if label:
            links.append(f'<a href="{prefix}{active_slug}/" class="active" aria-current="page">{escape(label)}</a>')
    in_hoods = active_slug == "neighborhoods"
    links.append(guide_hubs.neighborhoods_link_html(prefix, in_hoods, "strip"))
    return ('<div class="hub-nav-links">' + "\n    ".join(links) + "</div>" + guide_hubs.neighborhoods_link_html(prefix, in_hoods)
            + guide_hubs.more_menu_html(prefix, active_slug))


def _series_key(e):
    name = re.sub(r"\b20\d\d\b|[^a-z0-9 ]+", " ", (e.get("name") or "").lower())
    # First word of the venue: listings of one series spell it "Grand Bazaar" / "Grand Bazaar NYC"
    venue = re.sub(r"^the |[^a-z0-9 ]+", " ", (e.get("venue") or e.get("_source_venue") or "").lower())
    return " ".join(name.split()), (venue.split() or [""])[0]


def _collapse_series(events, show_dates=3, split_weekends=False):
    """One card per repeating series (a weekly greenmarket, a month-long holiday market) at its next
    date, its later dates in the card: "Also Sat, Nov 28 · Sun, Nov 29 and 11 more dates." Events
    must be date-sorted. split_weekends keeps a run of two or three days as a card on each of its days."""
    groups = {}
    for e in events:
        key, span = _series_key(e), e.get("_multiday_span")
        if split_weekends and span and (span[1] - span[0]).days <= 2:
            key = (key, e["_time"].date())
        groups.setdefault(key, []).append(e)
    out = []
    for first, *rest in groups.values():
        days = []
        for r in rest:
            label = r["_time"].strftime("%a, %b %-d")
            if label not in days and r["_time"].date() != first["_time"].date():
                days.append(label)
        if days:
            more = f" and {len(days) - show_dates} more date{'s' if len(days) - show_dates != 1 else ''}" if len(days) > show_dates else ""
            first = {**first, "_also": f"Also {' · '.join(days[:show_dates])}{more}."}
        out.append(first)
    return out



THIN_MIN_EVENTS = 3
THIN_MIN_VENUES = 2


def _place_key(e):
    return " ".join((e.get("venue") or e.get("_source_venue") or e.get("name") or "").lower().split())


def is_thin(events, min_events=THIN_MIN_EVENTS, min_venues=THIN_MIN_VENUES):
    """True when a page has fewer than min_events listings or they come from fewer than min_venues places."""
    return len(events) < min_events or len({_place_key(e) for e in events}) < min_venues


def subscribe_links_html(path, site_url, label="this page"):
    """Footer links to a page's own RSS and iCal feeds (path is the page's folder, e.g. "comedy/").
    webcal:// makes Apple Calendar and Outlook subscribe rather than import once; Google Calendar
    takes the same address through its add-by-URL link."""
    ics = page_url(f"{path}events.ics", site_url)
    webcal = "webcal://" + ics.split("://", 1)[-1]
    google = "https://calendar.google.com/calendar/render?cid=" + quote(webcal, safe="")
    return (f'Follow {escape(label)}: <a href="{escape(webcal)}">Subscribe in your calendar</a> · '
            f'<a href="{escape(google)}" target="_blank" rel="noopener">Google Calendar</a> · '
            f'<a href="feed.xml">RSS</a>')

