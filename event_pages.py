"""One page per event, for Google's event results: /e/<slug>/.

Google's event search experience only uses pages about a single event (a "leaf page" with its own
URL and Event markup); it ignores Event markup on list pages like the calendar and the hubs. These
pages exist mainly for search: the calendar's cards still link straight to each event's own listing,
so a click on the site never gains a step. Someone who finds an event on Google lands here, sees the
date, place and price, and goes on to the organizer's page with one button.

- One page per series: a show that repeats at the same venue is one page listing its upcoming dates,
  with one Event item per date. The URL comes from the name and venue only, so it stays the same from
  day to day and keeps what it has earned in search.
- Built from the same deduplicated events as the hubs (server._hub_events), so a page never says more
  than a card does, and each one tells the reader to check the organizer's page before going.
- Past dates drop off at the next build, and a series with no dates left in the window loses its page
  (and its sitemap entry), so Google stops showing it.
- Size: Cloudflare Pages takes up to 20,000 files per deploy; pages are made for the next WINDOW_DAYS
  days, nearest first, at most MAX_PAGES. Nothing on them changes by the hour, so a deploy only uploads
  pages that are new or whose dates moved.

Day pages (/e/ and /e/<date>/) list every event page by date, so crawlers reach each one by links as
well as through the sitemap. They are noindex: the calendar and the hubs are meant to rank for
"events today" searches.
"""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta
from html import escape
from urllib.parse import urlparse

import hub_theme
from newsletter import newsletter_signup_html
from scrapers import EASTERN

SLUG = "e"
SITE_NAME = "Wicked Boston Events"
WINDOW_DAYS = 60
MAX_PAGES = 8000
MAX_DATES = 12          # dates listed (and marked up) on one page
_SKIP_CATEGORIES = ("services", "dance class")
NEW_URLS_FILE = os.path.join(".cache", "indexnow_new_urls.txt")


def _title(e):
    return (e.get("title") or e.get("name") or "").strip()


def _venue(e):
    return (e.get("venue") or e.get("_source_venue") or "").strip()


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _slugify(text, limit):
    s = (text or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-")


def series_key(e):
    return (_norm(_title(e)), _norm(_venue(e)))


def event_slug(e):
    """Stable URL slug from the event's name and venue, with a short hash so two series never collide."""
    name, venue = series_key(e)
    digest = hashlib.sha1(f"{name}|{venue}".encode("utf-8")).hexdigest()[:6]
    parts = [_slugify(_title(e), 60) or "event"]
    vslug = _slugify(_venue(e), 30)
    if vslug and vslug not in parts[0]:
        parts.append(vslug)
    parts.append(digest)
    return "-".join(parts)


def _start(e):
    t = e.get("_time")
    if not isinstance(t, datetime):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=EASTERN)).astimezone(EASTERN)


def tag_pages(events, pages):
    """Mark each event with its page's slug, so the guides' details panel can fetch its picture and description."""
    slugs = {series_key(p["events"][0]): slug for slug, p in pages.items()}
    for e in events:
        slug = slugs.get(series_key(e))
        if slug:
            e["_page_slug"] = slug


def event_page_index(events, now=None, window_days=WINDOW_DAYS, max_pages=MAX_PAGES):
    """{slug: {"slug", "events": [...]}} for events in the next window_days, nearest series first.
    `events` is the hubs' deduplicated list. Skips movie showtimes, classes and services."""
    now = now or datetime.now(EASTERN)
    end = now + timedelta(days=window_days)
    rows = []
    for e in events:
        t = _start(e)
        if not t or t > end or t < now - timedelta(hours=2):
            continue
        if e.get("film_only") or (e.get("category") or "") in _SKIP_CATEGORIES:
            continue
        if not _title(e) or not (e.get("url") or e.get("link")):
            continue
        rows.append((t, e))
    rows.sort(key=lambda r: r[0])
    out, by_key = {}, {}
    for _t, e in rows:
        key = series_key(e)
        page = by_key.get(key)
        if page is None:
            if len(out) >= max_pages:
                continue
            slug = event_slug(e)
            page = by_key[key] = out[slug] = {"slug": slug, "events": []}
        if len(page["events"]) < MAX_DATES:
            page["events"].append(e)
    return out


def _timed(e):
    from template import date_only_listing

    t = _start(e)
    return not date_only_listing(e) and bool(t.hour or t.minute)


def _when(e):
    t = _start(e)
    if not _timed(e):
        return t.strftime("%a, %b %-d") + " · time TBA"
    return t.strftime("%a, %b %-d · %-I:%M %p").replace(":00 ", " ")


def _source_name(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _price_line(e):
    from template import _is_event_free

    if _is_event_free(e):
        return "Free"
    return str(e.get("price") or "").strip()[:60]


def _place(e):
    """(Place dict, locality or None, street or "") for an event."""
    from template import CITY_LABELS, _event_city, _ld_locality
    from venues_geo import resolve_event_geo

    geo = resolve_event_geo(e)
    city = _event_city(_venue(e), e.get("_source_venue"), e)
    locality = _ld_locality(CITY_LABELS.get(city, "Boston"), geo)
    address = {"@type": "PostalAddress", "addressRegion": "MA", "addressCountry": "US"}
    if locality:
        address["addressLocality"] = locality
    street = (geo or {}).get("address") or ""
    if street:
        address["streetAddress"] = street
    place = {"@type": "Place", "name": _venue(e) or "Boston area venue", "address": address}
    if geo:
        place["geo"] = {"@type": "GeoCoordinates", "latitude": geo["lat"], "longitude": geo["lng"]}
    return place, locality, street


def _ld_events(page, site_url, path):
    from template import _is_event_free, _ld_dates

    items = []
    for e in page["events"]:
        start, end = _ld_dates(e)
        if not start:
            continue
        place, _loc, _street = _place(e)
        src = e.get("url") or e.get("link")
        offer = {"@type": "Offer", "url": src, "availability": "https://schema.org/InStock", "priceCurrency": "USD"}
        if _is_event_free(e):
            offer["price"] = "0"
        else:
            m = re.search(r"\$\s?(\d+(?:\.\d{1,2})?)", str(e.get("price") or ""))
            if m:
                offer["price"] = m.group(1)
        item = {"@context": "https://schema.org", "@type": "Event", "name": _title(e), "startDate": start,
                "eventStatus": "https://schema.org/EventScheduled",
                "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                "location": place, "url": f"{site_url}/{path}", "offers": offer,
                "image": [e.get("img") or e.get("image") or f"{site_url}/og-image.jpg"],
                "organizer": {"@type": "Organization", "name": e.get("_source_venue") or _venue(e), "url": src}}
        if end:
            item["endDate"] = end
        desc = re.sub(r"\s+", " ", e.get("description") or "").strip()
        item["description"] = desc[:300] or f"{_title(e)} at {_venue(e)}."
        items.append(item)
    return items


_PAGE_CSS = """
  main { max-width:760px; }
  .crumbs { font-size:13px; color:var(--muted); margin:0 0 14px; }
  .crumbs a { color:var(--muted); }
  h1 { font-size:28px; line-height:1.2; margin:0 0 6px; }
  .where { color:var(--muted); margin:0 0 18px; }
  .ev-hero { width:100%; max-height:360px; object-fit:cover; border-radius:12px; margin:0 0 18px; display:block; }
  .facts { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin:0 0 18px; }
  .facts dt { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin-top:10px; }
  .facts dt:first-child { margin-top:0; }
  .facts dd { margin:2px 0 0; }
  .dates { list-style:none; margin:0; padding:0; }
  .dates li { padding:2px 0; }
  .go { display:inline-block; background:var(--accent); color:#fff; font-weight:700; text-decoration:none;
        padding:12px 20px; border-radius:10px; margin:4px 0 8px; }
  .go:hover { filter:brightness(1.08); }
  .check { font-size:14px; color:var(--muted); margin:0 0 22px; }
  .about { white-space:pre-line; margin:0 0 22px; }
  .more { font-size:14px; }
  .daylist { list-style:none; padding:0; margin:0; }
  .daylist li { padding:6px 0; border-top:1px solid var(--border); }
  .daylist li:first-child { border-top:0; }
  .daylist a { color:var(--fg); }
  .daylist small { color:var(--muted); }
  .ev-star { display:inline-flex; align-items:center; gap:8px; min-height:44px; padding:0 18px; margin-left:8px; border:1px solid var(--border);
    border-radius:999px; background:var(--card); font-weight:700; font-size:15px; vertical-align:middle; } .ev-star-i { font-size:18px; }
  footer { max-width:760px; margin:0 auto; padding:20px 16px; font-size:13px; color:var(--muted); }
  footer a { color:var(--muted); }
"""


def _shell(site_url, path, title, description, ld_blocks, main_html, depth, image=None, noindex=False):
    from highlights_page import PAGE_CSS
    from template import _main_hub_nav, build_seo_meta_tags

    meta = build_seo_meta_tags(site_url=site_url, title=title, description=description, path=path,
                               image_url=image or f"{site_url}/og-image.jpg?v=2")
    if noindex:
        meta = meta.replace('content="index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"',
                            'content="noindex, follow"')
    up = "../" * depth
    nav = hub_theme.with_toggle(_main_hub_nav(None)).replace('href="../', f'href="{up}')
    ld = "\n".join('<script type="application/ld+json">' + json.dumps(b, ensure_ascii=False).replace("</", "<\\/")
                   + "</script>" for b in ld_blocks)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ld}
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{hub_theme.TOGGLE_CSS}{_PAGE_CSS}
</style>
</head>
<body>
<header>
  <a class="logo" href="{up}"><span>Wicked</span> Boston Events</a>
{nav}
</header>
<main>
{main_html}
</main>
{newsletter_signup_html(up)}
<footer><a href="{up}">{SITE_NAME}</a> · gathered from 300+ local calendars · <a href="{up}{SLUG}/">Events by date</a></footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def _crumbs(site_url, *trail):
    items = [(SITE_NAME, "")] + list(trail)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": f"{site_url}/{p}"}
                                for i, (n, p) in enumerate(items)]}


def render_event_page(page, site_url):
    import comedy_hub
    from template import _event_stable_id
    prefix = "../../"
    path = f"{SLUG}/{page['slug']}/"
    events = page["events"]
    first = events[0]
    name = _title(first) or "Event"
    venue = _venue(first)
    _place_ld, locality, street = _place(first)
    url = first.get("url") or first.get("link")
    source = _source_name(url) or "the organizer's site"
    price = _price_line(first)
    date_items = "".join(f'<li><time datetime="{_start(e).isoformat()}">{escape(_when(e))}</time></li>' for e in events)
    shown_locality = locality if locality and locality.lower() not in street.lower() else ""
    where_bits = [escape(b) for b in (venue, street, shown_locality) if b]
    day = _start(first).date()
    desc_text = re.sub(r"\s+", " ", first.get("description") or "").strip()
    about = f'<p class="about">{escape(desc_text[:700])}{"…" if len(desc_text) > 700 else ""}</p>' if desc_text else ""
    img = first.get("img") or first.get("image")
    hero = (f'<img class="ev-hero" src="{escape(img)}" alt="" loading="lazy" decoding="async" '
            f'referrerpolicy="no-referrer" onerror="this.remove()">' if img else "")
    facts = [f'<dt>{"Dates" if len(events) > 1 else "When"}</dt><dd><ul class="dates">{date_items}</ul></dd>']
    if where_bits:
        facts.append(f"<dt>Where</dt><dd>{' · '.join(where_bits)}</dd>")
    if price:
        facts.append(f"<dt>Price</dt><dd>{escape(price)}</dd>")
    ep = 0 if first.get("_time_unknown") else int(first["_time"].timestamp())
    star = (comedy_hub.star_html(name, ep, venue, url or "", day.isoformat(), _event_stable_id(first))
            .replace(">☆</button>", '><span class="ev-star-i">☆</span><span class="ev-star-t">Save</span></button>'))
    main = f"""<p class="crumbs"><a href="{prefix}">All events</a> › <a href="{prefix}{SLUG}/{day.isoformat()}/">{escape(day.strftime('%A, %B %-d'))}</a></p>
<h1>{escape(name)}</h1>
<p class="where">{' · '.join(where_bits)}</p>
{hero}
<dl class="facts">{''.join(facts)}</dl>
<a class="go" href="{escape(url)}" target="_blank" rel="noopener">Tickets &amp; details on {escape(source)} →</a>
{star}
<p class="check">We list this event from {escape(source)}. Times, prices and tickets can change, so check there before you go.</p>
{about}
<p class="more">More: <a href="{prefix}today/">Today in Boston</a> · <a href="{prefix}this-weekend/">This weekend</a> · <a href="{prefix}free/">Free events</a></p>"""
    when_short = _when(first).replace(" · ", ", ")
    title = f"{name} at {venue} · {when_short}" if venue else f"{name} · {when_short}"
    description = (f"{name}{f' at {venue}' if venue else ''}{f', {locality}' if locality else ''}. "
                   f"{'Next: ' if len(events) > 1 else ''}{when_short}."
                   f"{f' {price}.' if price else ''} Tickets and details from {source}.")
    ld = _ld_events(page, site_url, path) + [
        _crumbs(site_url, (day.strftime("%A, %B %-d"), f"{SLUG}/{day.isoformat()}/"), (name, path))]
    return _shell(site_url, path, f"{title} · {SITE_NAME}", description[:300], ld, main, 2, image=img)


def _days(pages):
    by_day = {}
    for p in pages.values():
        for e in p["events"]:
            by_day.setdefault(_start(e).date(), []).append((e, p["slug"]))
    return dict(sorted(by_day.items()))


def render_day_page(day, rows, site_url):
    rows = sorted(rows, key=lambda r: (_start(r[0]), _title(r[0]).lower()))
    items = "".join(f'<li><a href="../{slug}/">{escape(_title(e))}</a> '
                    f'<small>{escape(_when(e).split(" · ", 1)[-1])} · {escape(_venue(e))}</small></li>'
                    for e, slug in rows)
    label = day.strftime("%A, %B %-d")
    main = (f'<p class="crumbs"><a href="../../">All events</a> › <a href="../">Events by date</a></p>'
            f'<h1>Boston events on {escape(label)}</h1><ul class="daylist">{items}</ul>')
    return _shell(site_url, f"{SLUG}/{day.isoformat()}/", f"Boston events on {label} · {SITE_NAME}",
                  f"Every event on {label} in Boston, Cambridge and Somerville.", [], main, 2, noindex=True)


def render_day_directory(days, site_url):
    items = "".join(f'<li><a href="{d.isoformat()}/">{escape(d.strftime("%A, %B %-d"))}</a> '
                    f"<small>{len(rows)} events</small></li>" for d, rows in days.items())
    main = f'<p class="crumbs"><a href="../">All events</a></p><h1>Boston events by date</h1><ul class="daylist">{items}</ul>'
    return _shell(site_url, f"{SLUG}/", f"Boston events by date · {SITE_NAME}",
                  "Every upcoming event in Boston, Cambridge and Somerville, by date.", [], main, 1, noindex=True)


def page_paths(pages):
    return [f"{SLUG}/{slug}/" for slug in pages]


def _live_urls(site_url):
    """URLs in the sitemap that is live now (before this deploy), or None. Only in CI."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        import requests

        resp = requests.get(f"{site_url}/sitemap.xml", timeout=15)
        resp.raise_for_status()
        return set(re.findall(r"<loc>([^<]+)</loc>", resp.text))
    except Exception as exc:  # noqa: BLE001 - only decides which URLs IndexNow hears about first
        print(f"Warning: couldn't read the live sitemap for IndexNow: {exc}")
        return None


def write_event_pages(base_dir, events, site_url, now=None, pages=None):
    """Write /e/, its day pages and every event page. Returns the event page paths ("e/<slug>/") for the
    sitemap. Event folders from an earlier build that aren't in this one are removed. pages: event_page_index,
    if already made."""
    site_url = site_url.rstrip("/")
    pages = event_page_index(events, now=now) if pages is None else pages
    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    days = _days(pages)
    keep = set(pages) | {d.isoformat() for d in days}
    for name in os.listdir(root):
        if os.path.isdir(os.path.join(root, name)) and name not in keep:
            shutil.rmtree(os.path.join(root, name))

    def put(rel, html):
        d = os.path.join(root, rel)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)

    put("", render_day_directory(days, site_url))
    for day, rows in days.items():
        put(day.isoformat(), render_day_page(day, rows, site_url))
    for slug, page in pages.items():
        put(slug, render_event_page(page, site_url))
    paths = page_paths(pages)
    live = _live_urls(site_url)
    if live is not None:
        os.makedirs(os.path.dirname(NEW_URLS_FILE), exist_ok=True)
        with open(NEW_URLS_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(u for u in (f"{site_url}/{p}" for p in paths) if u not in live))
    print(f"Event pages: {len(pages)} pages over {len(days)} days")
    return paths
