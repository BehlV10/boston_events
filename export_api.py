"""Machine-readable event data for apps and AI connectors: /api/v1/index.json plus one
/api/v1/days/YYYY-MM-DD.json per day for the next three weeks.

Each event is the short public listing only (title, time, venue, area, price, category, a blurb of
at most 240 characters, link back to the source), never full scraped descriptions or images. The MCP connector
(connector/) and the Notion Worker read these files, so the website, the connector and Notion
always show the same listings. The same module lives in nyc_events and boston_events; each
passes its own area/geo helpers.
"""
import hashlib
import html
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
SCHEMA_VERSION = 1
DAYS_AHEAD = 21
API_DIR = os.path.join("api", "v1")


def _start(e):
    t = e.get("_time")
    if isinstance(t, datetime):
        return t if t.tzinfo else t.replace(tzinfo=EASTERN)
    try:
        t = datetime.fromisoformat(str(e.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=EASTERN)


def _key(text):
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _is_free(e):
    """The price says free and the site agrees ("Free - $28.52" and a "Free" lunch special don't count)."""
    if not re.match(r"^\s*free\b", str(e.get("price") or ""), re.I):
        return False
    from template import _is_event_free
    return _is_event_free(e)


def _clean(text, limit):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit] or None


def _summary(text, limit=240):
    """A listing's blurb as one plain line: no HTML, Markdown marks or links, cut at a word."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    text = re.sub(r"\(?https?://\S+", " ", text)
    text = re.sub(r"\\+(?=\W|$)|\*{1,3}|#{2,}", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return text or None


def event_record(e, city, area_fn=None, geo_fn=None):
    """The public listing for one event, or None when it has no title/start/link."""
    start = _start(e)
    title = _clean(e.get("name") or e.get("title"), 200)
    url = e.get("url")
    if not start or not title or not url or e.get("film_only"):
        return None
    local = start.astimezone(EASTERN)
    venue = _clean(e.get("venue"), 120)
    geo = None
    if geo_fn:
        try:
            geo = geo_fn(e) or None
        except Exception:
            geo = None
    area = None
    if area_fn:
        try:
            area = area_fn(e, geo)
        except Exception:
            area = None
    rec = {
        "id": hashlib.sha1(f"{city}|{_key(title)}|{local.isoformat()}|{_key(venue)}".encode()).hexdigest()[:12],
        "title": title,
        "start": local.isoformat(),
        "time_known": not e.get("_time_unknown") and (bool(e.get("midnight_start")) or (local.hour, local.minute) != (0, 0)),
        "venue": venue,
        "address": _clean(e.get("address") or (geo or {}).get("address"), 160),
        "area": area if area and area not in ("other", "citywide") else None,
        "neighborhood": _clean((geo or {}).get("neighborhood") or e.get("neighborhood"), 60),
        "lat": round(float(geo["lat"]), 5) if geo and geo.get("lat") is not None else None,
        "lng": round(float(geo["lng"]), 5) if geo and geo.get("lng") is not None else None,
        "price": _clean(e.get("price"), 40),
        "free": _is_free(e),
        "category": _clean(e.get("category"), 40),
        "description": _summary(e.get("description")),
        "url": url,
        "source": _clean(e.get("_source_venue") or e.get("source"), 80),
    }
    end = e.get("end")
    if end:
        try:
            rec["end"] = datetime.fromisoformat(str(end).replace("Z", "+00:00")).astimezone(EASTERN).isoformat()
        except ValueError:
            pass
    if e.get("sold_out"):
        rec["sold_out"] = True
    if e.get("_page_slug"):
        rec["page_slug"] = e["_page_slug"]   # its /e/<slug>/ page (event_pages.tag_pages); the MCP connector links there first
    if e.get("_rank") is not None:
        rec["rank"] = e["_rank"]   # event_rank: how strong a pick it is, 0-100
    return {k: v for k, v in rec.items() if v is not None}


def build_api(events, city, site_url, area_fn=None, geo_fn=None, now=None, days=DAYS_AHEAD):
    """(index, {date: day_payload}) for the events in the next `days` days, one record per
    title+start+venue (the first wins), in start order."""
    now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    first, last = now.date(), now.date() + timedelta(days=days - 1)
    by_day, seen = {}, set()
    for e in events:
        rec = event_record(e, city, area_fn, geo_fn)
        if not rec:
            continue
        start = datetime.fromisoformat(rec["start"])
        if not (first <= start.date() <= last) or start < now - timedelta(hours=6):
            continue
        k = (_key(rec["title"]), rec["start"][:16], _key(rec.get("venue")))
        if k in seen:
            continue
        seen.add(k)
        by_day.setdefault(start.date().isoformat(), []).append(rec)
    site = (site_url or "").rstrip("/")
    days_out, cats, areas = {}, {}, {}
    for d in sorted(by_day):
        evs = sorted(by_day[d], key=lambda r: (r["start"], r["title"].lower()))
        days_out[d] = {"schema_version": SCHEMA_VERSION, "city": city, "date": d, "count": len(evs), "events": evs}
        for r in evs:
            if r.get("category"):
                cats[r["category"]] = cats.get(r["category"], 0) + 1
            if r.get("area"):
                areas[r["area"]] = areas.get(r["area"], 0) + 1
    index = {
        "schema_version": SCHEMA_VERSION,
        "city": city,
        "site": site,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "days": [{"date": d, "count": p["count"], "url": f"{site}/api/v1/days/{d}.json"} for d, p in days_out.items()],
        "categories": dict(sorted(cats.items(), key=lambda kv: -kv[1])),
        "areas": dict(sorted(areas.items(), key=lambda kv: -kv[1])),
        "terms": "Event listings link to each event's own page; check it for current details. "
                 "Please credit the site and link to the event when you show these listings.",
    }
    return index, days_out


def write_api(base_dir, events, city, site_url, area_fn=None, geo_fn=None, now=None):
    """Write api/v1/index.json and api/v1/days/*.json under base_dir (old day files removed).
    Returns the written paths."""
    index, days = build_api(events, city, site_url, area_fn, geo_fn, now=now)
    root = os.path.join(base_dir, API_DIR)
    day_dir = os.path.join(root, "days")
    if os.path.isdir(day_dir):
        shutil.rmtree(day_dir)
    os.makedirs(day_dir, exist_ok=True)
    out = []
    for d, payload in days.items():
        p = os.path.join(day_dir, f"{d}.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        out.append(p)
    p = os.path.join(root, "index.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    out.append(p)
    return out
