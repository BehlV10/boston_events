#!/usr/bin/env python3
"""Add a user-submitted community event to community_events.json and update the static site."""

import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

# Base directories
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMUNITY_FILE = os.path.join(BASE_DIR, "community_events.json")

VALID_CATEGORIES = {
    "music", "comedy", "dance", "theater", "stage", "art", "books",
    "food", "fitness", "community", "gaming", "clubbing", "film", "other",
}


def sanitize_string(s: str, max_len: int = 150) -> str:
    if not s:
        return ""
    # Strip HTML tags
    cleaned = re.sub(r"<[^>]*>", "", str(s)).strip()
    return cleaned[:max_len]


def validate_and_normalize(raw: dict) -> dict:
    name = sanitize_string(raw.get("name") or raw.get("title"), 150)
    if not name or len(name) < 2:
        raise ValueError("Event name must be at least 2 characters")

    venue = sanitize_string(raw.get("venue"), 150)
    if not venue or len(venue) < 2:
        raise ValueError("Venue name must be at least 2 characters")

    date_str = (raw.get("date") or "").strip()
    if not date_str:
        raise ValueError("Event date is required")

    # Validate date format (supports YYYY-MM-DD or ISO 8601)
    try:
        # If pure date (YYYY-MM-DD), parse it
        if len(date_str) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
            dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            date_iso = dt.isoformat()
        else:
            # Try ISO 8601; a time with no offset is Boston local time (the form sends it that way,
            # so daylight saving is handled here instead of a hard-coded -04:00 in the browser)
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=EASTERN)
            date_iso = dt.isoformat()
    except Exception as e:
        raise ValueError(f"Invalid date format '{date_str}': {e}")

    # Check if date is not too far in the past (allow within last 2 days for timezone leeway)
    now = datetime.now(timezone.utc)
    if dt < now - timedelta(days=2):
        raise ValueError(f"Event date cannot be in the past: {date_str}")

    url = (raw.get("url") or "").strip()
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid URL: {url}")

    category = (raw.get("category") or "").strip().lower()
    if category not in VALID_CATEGORIES:
        category = "other"

    price = sanitize_string(raw.get("price"), 50)
    if not price:
        price = "Free" if raw.get("is_free") else None

    city = (raw.get("city") or "").strip().lower()
    if city not in ("boston", "cambridge", "somerville", "other"):
        city = None

    address = sanitize_string(raw.get("address"), 150)
    description = sanitize_string(raw.get("description"), 500)

    # The venue's or organizer's own site (e.g. read off a flyer); probed later for a scraper.
    website = (raw.get("website") or "").strip()[:500]
    if website:
        parsed = urlparse(website)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            website = ""

    return {
        "name": name,
        "venue": venue,
        "date": date_iso,
        "url": url,
        "category": category,
        "price": price,
        "city": city,
        "address": address,
        "description": description,
        **({"website": website} if website else {}),
        "_is_community": True,
        "_source_venue": "Community Submission",
        "submitted_at": now.isoformat(),
    }


def add_event(raw_event: dict, rebuild_site: bool = True) -> dict:
    event = validate_and_normalize(raw_event)

    events = []
    if os.path.exists(COMMUNITY_FILE):
        try:
            with open(COMMUNITY_FILE) as f:
                events = json.load(f)
            if not isinstance(events, list):
                events = []
        except Exception:
            events = []

    # Filter out events older than 3 days
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    clean_events = []
    for e in events:
        try:
            e_dt = datetime.fromisoformat((e.get("date") or "").replace("Z", "+00:00"))
            if e_dt >= cutoff:
                clean_events.append(e)
        except Exception:
            clean_events.append(e)

    # Check for duplicate
    ev_key = (event["name"].lower(), event["venue"].lower(), event["date"][:10])
    replaced = False
    for i, e in enumerate(clean_events):
        k = ((e.get("name") or "").lower(), (e.get("venue") or "").lower(), (e.get("date") or "")[:10])
        if k == ev_key:
            clean_events[i] = event
            replaced = True
            break

    if not replaced:
        clean_events.append(event)

    # Sort by date
    clean_events.sort(key=lambda e: e.get("date") or "")

    # Save to community_events.json
    with open(COMMUNITY_FILE, "w") as f:
        json.dump(clean_events, f, indent=2)

    print(f"Saved event '{event['name']}' at '{event['venue']}' to {COMMUNITY_FILE}")

    if rebuild_site:
        rebuild()

    return event


def refresh_events_json():
    """Put community_events.json's events into events.json's "Community Submissions" group.

    The deploy that follows a merged submission reuses events.json instead of scraping again, so
    without this an approved event would wait for the next full scrape. Returns the venue list, or
    None when there is no events.json."""
    sys.path.insert(0, BASE_DIR)
    events_json_path = os.path.join(BASE_DIR, "events.json")
    if not os.path.exists(events_json_path):
        print(f"Warning: {events_json_path} not found, skipping")
        return None

    with open(events_json_path) as f:
        data = json.load(f)

    venues = data.get("venues") or []

    from scrapers import _load_community_events
    comm_venue = _load_community_events()

    filtered_venues = [v for v in venues if v.get("venue") != "Community Submissions"]
    if comm_venue:
        filtered_venues.extend(comm_venue)

    data["venues"] = filtered_venues
    with open(events_json_path, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    n = sum(len(v.get("events") or []) for v in comm_venue or [])
    print(f"events.json: {n} community events")
    return filtered_venues


def rebuild():
    """Trigger site re-render with the newly added event."""
    filtered_venues = refresh_events_json()
    if filtered_venues is None:
        return
    from template import render_page

    # Render HTML
    html = render_page(filtered_venues)
    with open(os.path.join(BASE_DIR, "index.html"), "w") as f:
        f.write(html)
    with open(os.path.join(BASE_DIR, "events.html"), "w") as f:
        f.write(html)

    print(f"Re-rendered index.html & events.html ({len(html):,} bytes)")


def prepare_review(raw_event: dict, out_dir: str) -> dict:
    """Add a submission to community_events.json without publishing it, and write what the review
    pull request needs to out_dir: branch.txt, title.txt and body.md. Nothing goes live until that
    pull request is merged (Dec 2026: submissions are checked by hand before they're shown)."""
    event = add_event(raw_event, rebuild_site=False)
    os.makedirs(out_dir, exist_ok=True)
    day = event["date"][:10]
    try:
        when = datetime.fromisoformat(event["date"]).astimezone(EASTERN)
        when_txt = when.strftime("%a %b %-d, %Y") + ("" if len(event["date"]) <= 10 else when.strftime(", %-I:%M %p"))
    except ValueError:
        when_txt = day
    slug = re.sub(r"[^a-z0-9]+", "-", event["name"].lower()).strip("-")[:40] or "event"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    title = f"Event submission: {event['name'][:80]} ({day})"

    def cell(v):
        return str(v or "").replace("|", "/").replace("\n", " ") or "(none)"

    rows = [("Event", event["name"]), ("When", when_txt), ("Venue", event["venue"]),
            ("Address", event.get("address")), ("City", event.get("city")), ("Category", event["category"]),
            ("Price", event.get("price")), ("Link", event.get("url")), ("Website", event.get("website")),
            ("Description", event.get("description"))]
    body = "\n".join([
        "Someone submitted this event through the site's Add Event form. It isn't on the site yet.",
        "",
        "| | |", "|---|---|",
        *[f"| {k} | {cell(v)} |" for k, v in rows],
        "",
        "**To approve:** check the details and the link, edit `community_events.json` in this pull request if anything "
        "needs fixing, then merge. The site republishes with the event a few minutes later, and it stays listed "
        "until its date has passed.",
        "",
        "**To reject:** close this pull request. Nothing is published.",
    ])
    with open(os.path.join(out_dir, "event.json"), "w") as f:
        json.dump(event, f, indent=2)
    for name, text in (("branch.txt", f"event-submission/{stamp}-{slug}"), ("title.txt", title), ("body.md", body)):
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(text + "\n")
    return event


if __name__ == "__main__":
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--rebuild":
            rebuild()
            sys.exit(0)
        if arg == "--refresh-json":
            refresh_events_json()
            sys.exit(0)
        if arg == "--for-review":
            # --for-review OUT_DIR PAYLOAD: save the event for a review pull request, publish nothing
            prepare_review(json.loads(sys.argv[3]), sys.argv[2])
            sys.exit(0)
        try:
            payload = json.loads(arg)
        except Exception:
            # Maybe path to json file
            if os.path.exists(arg):
                with open(arg) as f:
                    payload = json.load(f)
            else:
                print(f"Error: expected JSON string or file path, got: {arg}")
                sys.exit(1)
    else:
        # Read from stdin
        payload = json.load(sys.stdin)

    add_event(payload)
