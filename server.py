#!/usr/bin/env python3
"""Boston Events — scrape a handful of venue sites and serve a simple list at localhost:3000."""

import json
import re
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request, send_from_directory


def _load_dotenv():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except FileNotFoundError:
        pass


_load_dotenv()

from scrapers import (  # noqa: E402
    VENUES,
    get_all_events,
    _do_scrape_all,
    fetch_boston_weather,
    fetch_luckyseat_boston,
)
from template import render_page, render_hub_page, HUBS, get_site_url  # noqa: E402
from export_og import generate_all_og_cards  # noqa: E402
import threading
import time


from flask import Flask, jsonify, request, send_from_directory


PORT = int(os.environ.get("PORT", 3000))

app = Flask(__name__)


UPVOTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "upvotes.json")


def _read_upvotes():
    if os.path.exists(UPVOTES_FILE):
        try:
            with open(UPVOTES_FILE, "r") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _write_upvotes(data):
    try:
        with open(UPVOTES_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Error saving upvotes: {e}")


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.get("/banner.jpg")
@app.get("/static/banner.jpg")
def banner_img():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "banner.jpg")


@app.get("/banner.webp")
@app.get("/banner_wide.webp")
@app.get("/banner_halloween.webp")
@app.get("/static/holidays/<path:name>")
def banner_art(name=None):
    root = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(os.path.join(root, "static", "holidays") if name else root, name or request.path.lstrip("/"))


@app.get("/og-image.jpg")
def og_image():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "og-image.jpg")


@app.get("/robots.txt")
def robots_txt():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "robots.txt")


@app.get("/favicon.ico")
@app.get("/favicon.svg")
@app.get("/apple-touch-icon.png")
@app.get("/logo-192.png")
@app.get("/logo-512.png")
@app.get("/site.webmanifest")
def site_icon():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), request.path.lstrip("/"))


@app.get("/schedule/")
def shared_schedule():
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schedule"), "index.html")


@app.get("/sitemap.xml")
def sitemap_xml():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "sitemap.xml")


@app.get("/deferred_days.html")
def deferred_days_html():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "deferred_days.html")


@app.get("/days/<path:name>")
def day_file(name):
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "days"), name)


@app.get("/<hub_slug>/later.html")
def hub_later(hub_slug):
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), hub_slug), "later.html")


@app.get("/<hub_slug>/shows.json")
def hub_shows_json(hub_slug):
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), hub_slug), "shows.json")


@app.get("/<hub_slug>")
@app.get("/<hub_slug>/")
def hub_page(hub_slug):
    if hub_slug in HUBS:
        venues = get_all_events(force="refresh" in request.args)
        return render_hub_page(hub_slug, _hub_events(venues), site_url=get_site_url())
    return "Not Found", 404


@app.get("/")
def index():
    return render_page(get_all_events(force="refresh" in request.args))


@app.get("/search_index.txt")
def search_index():
    """Word index the home page's search reads (ux_home.build_search_index)."""
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "search_index.txt")


@app.get("/api/events")
def api_events():
    return jsonify(get_all_events(force="refresh" in request.args))


@app.get("/api/upvotes")
def api_get_upvotes():
    return jsonify(_read_upvotes())


@app.post("/api/upvote")
def api_post_upvote():
    body = request.get_json(silent=True) or {}
    ev_id = body.get("id")
    action = body.get("action", "add")
    if not ev_id or not isinstance(ev_id, str):
        return jsonify({"error": "Missing or invalid event id"}), 400

    data = _read_upvotes()
    current = int(data.get(ev_id, 0))
    if action == "remove":
        new_votes = max(0, current - 1)
    else:
        new_votes = current + 1

    if new_votes == 0:
        data.pop(ev_id, None)
    else:
        data[ev_id] = new_votes

    _write_upvotes(data)
    return jsonify({"success": True, "id": ev_id, "votes": new_votes})


def export_json(path="events.json", force=False):
    """Run scrapers with per-venue TTL caching and write events.json bundle."""
    force = force or (os.environ.get("FORCE_SCRAPE", "").lower() in ("1", "true"))
    venues = _do_scrape_all(force=force)
    new_total = sum(len(v["events"]) for v in venues)
    try:  # which sources errored, refused us, or have nothing coming up (CI run summary + .cache/)
        from source_health import write_report
        from scrapers import HOST_GATE, OVERNIGHT_DROPPED
        write_report(venues, getattr(HOST_GATE, "refused", {}), overnight=OVERNIGHT_DROPPED)
    except Exception as ex:
        print(f"source health report failed: {ex}")

    # Guard against degraded cloud scrapes (preserving existing data if scrape yields < 50% events)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as existing_file:
                existing_payload = json.load(existing_file)
            existing_venues = existing_payload.get("venues") or []
            old_total = sum(len(v.get("events", [])) for v in existing_venues)
            if new_total < old_total * 0.50 and new_total < 3000:
                print(f"Preserving existing {path} ({old_total} events) — new scrape yielded only {new_total} events (likely rate-limited)")
                return
        except Exception:
            pass

    luckyseat_shows = fetch_luckyseat_boston()
    if not luckyseat_shows and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as existing_file:
                prev_ls = json.load(existing_file).get("luckyseat")
                if isinstance(prev_ls, list) and len(prev_ls) > 0:
                    luckyseat_shows = prev_ls
        except Exception:
            pass

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "venues": venues,
        "weather": fetch_boston_weather(),
        "luckyseat": luckyseat_shows or [],
        "upvotes": _read_upvotes(),
    }
    import scrapers
    if scrapers.RUN_UNFINISHED:
        payload["unfinished"] = scrapers.RUN_UNFINISHED  # daily.sh: do not count this file as fresh
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    print(f"wrote {path}: {new_total} events across {len(venues)} venues")


def _with_affiliate_links(page):
    """Ticket links through the affiliate programs switched on in affiliates.json (none: unchanged)."""
    try:
        from affiliate import rewrite_html
    except ImportError:
        return page
    return rewrite_html(page)


def export_html(path="index.html", force=False, source_json="events.json"):
    """Render and write a static self-contained HTML page."""
    venues = None
    weather = None
    luckyseat = None
    if not force and os.path.exists(source_json):
        try:
            with open(source_json, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if isinstance(payload, dict):
                venues = payload.get("venues")
                weather = payload.get("weather")
                luckyseat = payload.get("luckyseat")
            else:
                venues = payload
        except Exception:
            venues = None

    if not venues:
        venues = get_all_events(force=force)

    import free_claims
    free_claims.clean(venues)   # a build between crawls reuses the saved listings
    if not luckyseat:
        luckyseat = fetch_luckyseat_boston()

    html = _with_affiliate_links(render_page(venues, weather=weather, luckyseat_shows=luckyseat))
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {path}: {len(html):,} bytes")

    # Generate static directory hub pages (boston/, cambridge/, somerville/, music/, comedy/, free/)
    try:
        site_url = get_site_url()
        base_dir = os.path.dirname(os.path.abspath(path)) or "."
        flat_events = [e for v in (venues or []) for e in v.get("events", [])]
        hub_events = _hub_events(venues or [])
        place_events = _hub_events(venues or [], live=True)   # venue and neighborhood pages list an event until it ends
        import comedy_hub
        comedy_hub.FETCH_FEATURED_IMAGES = True   # featured cards without a picture look up their ticket page
        try:  # theater deals snapshot for /theater/ (keeps the last good copy when TodayTix can't be reached)
            import theater_deals
            theater_deals.refresh("boston")
        except Exception as e:  # noqa: BLE001
            print(f"Warning: theater deals refresh failed: {e}")
        try:  # 30-second song previews cached across scrapes (song_previews.json -> static/song_previews.json)
            import song_preview
            song_preview.refresh(place_events)
            song_preview.write_public(place_events, os.path.join(base_dir, song_preview.PUBLIC_PATH))
        except Exception as e:  # noqa: BLE001
            print(f"Warning: song preview refresh failed: {e}")
        event_index = None
        try:   # one index, so the guides' details panels only name pages that get written
            import event_pages
            event_index = event_pages.event_page_index(place_events)
            import venue_pages
            for rows in (hub_events, place_events):
                venue_pages.venue_index(rows)   # tags e["_venue_slug"], so event pages link their venue's page
            event_pages.tag_pages(hub_events, event_index)
            event_pages.tag_pages(flat_events, event_index)   # the API day files link each event's page (export_api)
        except Exception as e:  # noqa: BLE001 - the panel works without the event's page
            print(f"Warning: failed to index event pages: {e}")
        for hub_slug in HUBS:
            hub_dir = os.path.join(base_dir, hub_slug)
            os.makedirs(hub_dir, exist_ok=True)
            extra = {}
            hub_html = _with_affiliate_links(render_hub_page(hub_slug, hub_events, site_url=site_url, extra_files=extra))
            hub_path = os.path.join(hub_dir, "index.html")
            with open(hub_path, "w", encoding="utf-8") as f:
                f.write(hub_html)
            for name in ("later.html", "shows.json", "panel.js"):  # rewritten or removed every build
                extra_path = os.path.join(hub_dir, name)
                if name in extra:
                    content = _with_affiliate_links(extra[name]) if name.endswith(".html") else extra[name]
                    with open(extra_path, "w", encoding="utf-8") as f:
                        f.write(content)
                elif os.path.exists(extra_path):
                    os.remove(extra_path)
            print(f"wrote directory hub {hub_path}: {len(hub_html):,} bytes")

        # Hidden Reddit-roundup posting pages (noindex; disallowed in robots.txt)
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("generate_weekday_reddit_roundup", os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "scripts", "generate_weekday_reddit_roundup.py"))
            roundup = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(roundup)
            write_roundup_pages = roundup.write_roundup_pages
            write_roundup_pages(base_dir)
        except Exception as e:
            print(f"Warning: failed to write Reddit roundup pages: {e}")

        # /highlights/ is generated as a unified hub above; /event-highlights/ and old guide URLs redirect to it below.

        # Newsletter sign-up page (embeds the HubSpot form)
        try:
            from newsletter import write_newsletter_page
            write_newsletter_page(base_dir, site_url)
        except Exception as e:
            print(f"Warning: failed to write newsletter page: {e}")

        # Privacy, terms and help pages (also the connector docs for the AI app directories)
        try:
            from policy_pages import write_policy_pages
            import hub_theme
            from template import _main_hub_nav
            write_policy_pages(base_dir, site_url, nav_for=lambda page: hub_theme.with_toggle(_main_hub_nav(page)))
        except Exception as e:
            print(f"Warning: failed to write policy pages: {e}")

        # /free-museum-days/ from the hand-kept rules in free_museum_days.json
        try:
            import free_museum_days_page
            free_museum_days_page.write(base_dir, site_url)
        except Exception as e:
            print(f"Warning: failed to write free museum days page: {e}")

        # /new-years-eve/: picks, listings and late trains (new_years.py); out of the sitemap until venues post their plans
        new_years_paths = []
        try:
            import new_years_page
            if new_years_page.write(base_dir, site_url, sorted(_by_day(hub_events).items()), links=_with_affiliate_links):
                new_years_paths = ["new-years-eve/"]
        except Exception as e:
            print(f"Warning: failed to write the New Year's Eve page: {e}")

        # /exhibitions/: museum and gallery shows read from each venue's own page (exhibitions.py)
        try:
            import exhibitions_page
            from template import group_by_date
            ex_dated, _, _ = group_by_date(copy.deepcopy(venues or []))
            exhibitions_page.write(base_dir, site_url, ex_dated)
        except Exception as e:
            print(f"Warning: failed to write exhibitions page: {e}")

        # /highlights/ plus redirects from the old /weekend(-guide)/ and /weekday(s)(-guide)/ URLs
        try:
            from roundup_guide import write_roundup_guides
            write_roundup_guides(base_dir, site_url)
        except Exception as e:
            print(f"Warning: failed to write weekend/weekday guide pages: {e}")

        # "Things to do in Boston" guide and month pages, with what's on tonight and in each neighborhood
        try:
            from guide_pages import write_guide_pages
            dated = sorted(_by_day(hub_events).items())
            hoods = None
            try:
                import neighborhood_pages
                hoods = neighborhood_pages.neighborhood_index(dated)
            except Exception as e:  # noqa: BLE001 - the guide works without its neighborhood counts
                print(f"Warning: things-to-do without neighborhoods: {e}")
            write_guide_pages(base_dir, site_url, dated=dated, hoods=hoods)
        except Exception as e:
            print(f"Warning: failed to write things-to-do pages: {e}")

        # Small copies of the featured cards' pictures, once every guide is written
        try:
            import carousel_images
            carousel_images.localize(base_dir)
        except Exception as e:
            print(f"Warning: failed to make small carousel pictures: {e}")

        # A real 404 page: without one, Pages serves the home page for unknown paths and its relative
        # links stack (/markets-festivals-nyc/edm/comedy/...). Written after every page folder.
        try:
            import not_found
            not_found.write(base_dir, "Wicked Boston Events", [
                ("/music/", "Live music"), ("/comedy/", "Comedy"), ("/film/", "Film"), ("/theater/", "Theater"),
                ("/free/", "Free events"), ("/highlights/", "Highlights")])
        except Exception as e:
            print(f"Warning: failed to write 404.html: {e}")

        # One page per event for Google's event results (the cards still link to each source)
        event_paths = []
        try:
            import event_pages
            event_paths = event_pages.write_event_pages(base_dir, place_events, site_url, pages=event_index)
        except Exception as e:
            print(f"Warning: failed to write event pages: {e}")

        # /picks/: tonight's and the weekend's picks, linking the event pages (picks.py)
        picks_paths = []
        try:
            import picks
            picks.write_page(base_dir, hub_events, site_url)
            picks_paths = [f"{picks.SLUG}/"]
        except Exception as e:  # noqa: BLE001 - the picks page is extra; never block the rest
            print(f"Warning: failed to write the picks page: {e}")

        # A page per venue (/venues/) and per neighborhood (/neighborhoods/), as on the NYC site
        place_paths, groups, studios, studio_pages = [], {}, {}, None
        try:
            import venue_pages
            # (not "venues": that name holds the scraped sources, which the API ranking below reads)
            venue_index = venue_pages.venue_index(place_events)
            try:   # workout studios (studio_classes.py): their own pages, followed in My Feed, and nowhere else
                import studio_classes
                import studio_pages
                studios = studio_pages.index(studio_classes.load())
                # A studio we already have as a venue would write over its page
                studios = {slug: v for slug, v in studios.items() if slug not in venue_index}
            except Exception as e:  # noqa: BLE001
                studios = {}
                print(f"Warning: failed to read the workout studios: {e}")
            _written, venue_rows = venue_pages.write_venue_pages(base_dir, venue_index, site_url, keep=studios)
            place_paths += [row[0] for row in venue_rows]
            if studio_pages:   # with no schedules yet it still lists the studios we only link to
                place_paths += _write_studios(base_dir, studios, site_url, place_events)
            import auto_venues
            auto_venues.remember(venue_index, datetime.now(auto_venues.EASTERN).date().isoformat())
            import hosts
            groups = hosts.group_index(place_events, venue_index)   # before the neighborhood pages, whose rows name them
            groups = hosts.with_quiet(groups, venue_index, venues, datetime.now(auto_venues.EASTERN).date().isoformat())
            print(f"wrote venue pages: {len(venue_index)} venues, {len(venue_rows) - 1} in the sitemap")
        except Exception as e:  # noqa: BLE001 - venue pages are extra; never block the rest
            print(f"Warning: failed to write venue pages: {e}")
        try:
            import neighborhood_pages
            dated_places = sorted(_by_day(place_events).items())
            hoods = neighborhood_pages.neighborhood_index(dated_places)
            _written, hood_rows = neighborhood_pages.write_neighborhood_pages(
                base_dir, hoods, site_url, event_index, region=neighborhood_pages.region_events(dated_places))
            place_paths += [row[0] for row in hood_rows]
            import follow_pages  # /feed/ and the follow buttons' files, from the two sets of pages above
            follow_pages.write_follow_pages(base_dir, {**venue_index, **studios}, hoods, site_url, groups, follow_pages.genre_index(place_events))
            print(f"wrote neighborhood pages: {len(hoods)} neighborhoods, {len(hood_rows) - 1} in the sitemap")
        except Exception as e:  # noqa: BLE001 - neighborhood pages are extra; never block the rest
            print(f"Warning: failed to write neighborhood pages: {e}")

        write_sitemap(os.path.join(base_dir, "sitemap.xml"), site_url, extra_paths=list(event_paths) + place_paths + picks_paths + new_years_paths)

        # Generate dynamic OpenGraph cards for programmatic landing pages
        generate_all_og_cards(base_dir, flat_events, HUBS)

        # Export RSS 2.0 and iCalendar feeds for automated syndication
        try:
            from export_feeds import export_rss_feed, export_ics_calendar
            # Regular daily movie showtimes (film_only) live on /film/ only, not in the feeds.
            feed_events = [e for e in flat_events if not e.get("film_only")]
            export_rss_feed(feed_events, os.path.join(base_dir, "feed.xml"), site_url=site_url)
            export_ics_calendar(feed_events, os.path.join(base_dir, "events.ics"), site_url=site_url)
        except Exception as e:
            print(f"Warning: failed to export RSS / ICS feeds: {e}")

        # Machine-readable day files for the MCP connector and the Notion Worker (see export_api)
        try:
            from export_api import write_api
            from template import _event_city
            from venues_geo import resolve_event_geo
            api_events = [e for e in flat_events if not e.get("film_only")]
            try:
                api_events = _api_events(venues or [], event_index) or api_events
            except Exception as e:  # noqa: BLE001 - the files work without ranks, with copies
                print(f"Warning: failed to rank API events: {e}")
            written = write_api(base_dir, api_events, "boston", site_url,
                                area_fn=lambda e, geo: _event_city(e, None), geo_fn=resolve_event_geo)
            print(f"wrote API data files: {len(written)} files")
        except Exception as e:
            print(f"Warning: failed to write API data files: {e}")
    except Exception as e:
        print(f"Warning: failed to export directory hubs: {e}")


def write_sitemap(path, site_url=None, extra_paths=()):
    """sitemap.xml (an index) and one file per kind of page beside it, with the date each page last changed
    (sitemaps.py). extra_paths: event pages (e/...), and venue and neighborhood pages. The hidden roundup/
    pages are left out."""
    import sitemaps
    from guide_pages import guide_paths
    from policy_pages import PAGES as policy_paths
    from roundup_guide import roundup_guide_paths
    from template import HUBS
    base = (site_url or "https://www.wickedbostonevents.com").rstrip("/")
    guides = ["", "newsletter/", *roundup_guide_paths(), *guide_paths(), "free-museum-days/", "exhibitions/"]
    guides += [f"{p}/" for p in [*policy_paths, *HUBS]]
    return sitemaps.write_sitemaps(os.path.dirname(os.path.abspath(path)), base, {
        "guides": guides,
        "places": [p for p in extra_paths if not p.startswith("e/")],
        "events": [p for p in extra_paths if p.startswith("e/")],
    })


def _api_events(venues, event_index=None):
    """The API day files' events: the same de-duplicated listings the pages show, so an event that five
    calendars list comes up once in the event search too. Each has its "rank" (event_rank) and page."""
    import event_rank
    from template import group_by_date
    dated, _, _ = group_by_date(copy.deepcopy(venues))
    event_rank.tag(dated)
    events = [e for _, evs in dated for e in evs if not e.get("film_only")]
    if event_index is not None:
        import event_pages
        event_pages.tag_pages(events, event_index)
    return events


def _write_studios(base_dir, studios, site_url, events):
    """/classes/ and the workout studios' pages; returns their paths for the sitemap. Its own try, so trouble here never costs the venue pages."""
    try:
        import studio_pages
        rows = studio_pages.write(base_dir, studios, site_url, sorted(_by_day(events).items()))
        print(f"wrote workout studios: {len(studios)}, {sum(len(v['events']) for v in studios.values()):,} classes")
        return [row[0] for row in rows]
    except Exception as e:  # noqa: BLE001
        print(f"Warning: failed to write the workout studios: {type(e).__name__}: {e}")
        return []


def _by_day(events):
    """{date: events} for the timed ones."""
    days = {}
    for ev in events:
        if ev.get("_time"):
            days.setdefault(ev["_time"].date(), []).append(ev)
    return days


def _hub_events(venues, live=False):
    """Hub pages use the same deduplicated, upcoming, date-sorted cards as the main page
    (one card per event, sources combined, with a parsed `_time`).
    live: keep every event until it is over (template.over_at), as venue and neighborhood pages do."""
    from template import group_by_date, over_at
    dated, _, _ = group_by_date(copy.deepcopy(venues))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    # Drop timed events that started over an hour ago (all-day ones sit at midnight; keep those).
    # A day's showtime row for /film/ (film_only) stays while any of its showings is still ahead.
    def _started(e):
        if e.get("film_only"):
            import film_hub
            return all(t < cutoff for t in film_hub._times(e))
        if live and e.get("_time"):
            return over_at(e) <= datetime.now(timezone.utc)
        return e.get("_time") and (e["_time"].hour, e["_time"].minute) != (0, 0) and e["_time"] < cutoff
    return [e for _, evs in dated for e in evs if not _started(e)]


def run_diagnostics(filter_name=None):
    """Test all venue scrapers (or a specific venue) and report health status."""
    targets = VENUES
    if filter_name:
        targets = [v for v in VENUES if filter_name.lower() in v["name"].lower()]
        if not targets:
            print(f"No venues matched '{filter_name}'. Available: {', '.join(v['name'] for v in VENUES)}")
            return

    print(f"\n{'Venue':<44} {'Status':<9} {'Events':<8} {'Time':<8} Notes")
    print("=" * 85)
    total_events = 0
    ok_count = 0
    err_count = 0
    empty_count = 0
    t_start = time.time()

    for v in targets:
        t0 = time.time()
        try:
            evs = v["scraper"](v["url"], v["ua"], **v.get("kwargs", {}))
            dur = time.time() - t0
            count = len(evs)
            total_events += count
            if count > 0:
                ok_count += 1
                status = "OK"
                note = ""
            else:
                empty_count += 1
                status = "EMPTY"
                note = "No upcoming events parsed"
        except Exception as e:
            dur = time.time() - t0
            err_count += 1
            count = 0
            status = "ERROR"
            note = str(e)[:30]

        print(f"{v['name'][:42]:<44} {status:<9} {count:<8} {dur:.2f}s   {note}")

    total_time = time.time() - t_start
    print("=" * 85)
    print(f"Summary: {ok_count} OK | {empty_count} EMPTY | {err_count} ERROR | {total_events} Events | {total_time:.1f}s Total\n")


def _start_background_refresher():
    def _loop():
        while True:
            time.sleep(30 * 60)
            try:
                get_all_events(force=False)
            except Exception:
                pass

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("test", "check"):
        filter_arg = sys.argv[2] if len(sys.argv) > 2 else None
        run_diagnostics(filter_arg)
    elif len(sys.argv) > 1 and sys.argv[1] == "export":
        force_flag = ("--force" in sys.argv) or (os.environ.get("FORCE_SCRAPE", "").lower() in ("1", "true"))
        args = [a for a in sys.argv[2:] if a != "--force"]
        out = args[0] if args else "events.json"
        if out.endswith(".html") or (args and args[0] == "html"):
            target = args[1] if len(args) > 1 else "events.html"
            export_html(target, force=force_flag)
        else:
            export_json(out, force=force_flag)
    else:
        _start_background_refresher()
        host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
        print(f"Boston Events → http://{host}:{PORT}")
        app.run(host=host, port=PORT, debug=False)
