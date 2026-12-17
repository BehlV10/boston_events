"""Find new Greater Boston Eventbrite organizers and add them to eventbrite_organizers.json.

Ported from nyc_events/scripts/discover_eventbrite.py. The regular scrape reads a handful of
Eventbrite search pages and hand-picked organizer pages; most organizers never reach the top of a
search page, so this finds them, slowly, from a home connection (run it now and then, say monthly):
  1. Crawl Eventbrite search pages (Boston, Cambridge, Somerville, Brookline, Newton, Quincy x 18
     categories, plus the search pages the scrape already reads) one at a time, GAP seconds apart
     (default 20). On a 403/405/429 it pauses 10 minutes; a second refusal ends the crawl.
  2. Tally the organizer behind every in-person event within RADIUS_KM of Boston.
  3. Verify each new organizer once through Eventbrite's public organizer feed (one request, 3s
     apart): keep it when it has 2+ upcoming in-person events here, and at least LOCAL_SHARE of its
     in-person events are here (touring promoters list other cities' shows on the same page).
  Also (nyc_events #385): Do617, The Boston Calendar and venue calendars link plenty of Eventbrite events
     whose organizers never reach a search page. Each such upcoming event is looked up once
     (api/v3/events/<id>, API_GAP apart, at most GUIDE_PER_VENUE shows per venue a source lists, so a
     club with a page per night costs one lookup, not sixty) and its organizer joins the candidates,
     verified like the rest. --guides-only skips the search crawl; --no-guides skips this step.
  4. Append the keepers to eventbrite_organizers.json. Ones that look like vendors (tour operators,
     cruises, daily promos: vendor_signals) go to "pending" instead, which the scrape doesn't read;
     move each to "sources" or "excluded" after a look. Move anything unwanted to "excluded" with a
     reason so it is never re-added.
The scrape reads each listed organizer's page (eventbrite.com/o/{id}, scrapers.scrape_eventbrite_org).

Takes the shared "eventbrite" home lock (scripts/home_lock.py), so it never runs alongside NYC's
copy or another Eventbrite crawl from this Mac.

usage:
  python3 scripts/discover_eventbrite.py               # crawl + verify + write
  python3 scripts/discover_eventbrite.py --dry-run     # crawl + verify, print only
  python3 scripts/discover_eventbrite.py --rows rows.jsonl   # reuse rows from an earlier crawl
"""
import argparse
import collections
import json
import math
import os
import re
import sys
import time
from datetime import date, timedelta

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import scrapers  # noqa: E402

API_GAP = 3
VERIFY_DAYS = 35
RADIUS_KM = 25          # scrapers._near_boston's radius
LOCAL_SHARE = 0.6
PLACES = ["ma--boston", "ma--cambridge", "ma--somerville", "ma--brookline", "ma--newton", "ma--quincy"]
CATEGORY_PAGES = ["all-events", "music--events", "nightlife--events", "performing-arts--events",
                  "food-and-drink--events", "community--events", "sports-and-fitness--events",
                  "family-and-education--events", "hobbies--events", "arts--events", "health--events",
                  "film-and-media--events", "holiday--events", "dating--events", "classes--events",
                  "parties--events", "festivals--events", "charity-and-causes--events"]

# Boston's category names (the default_category values scrapers.py uses).
CAT_RULES = [
    ("comedy", r"comedy|standup|stand-up|improv"),
    ("clubbing", r"nightlife|club|\bdj\b|techno|house music|rave|reggaeton|afrobeats|party|social gathering"),
    ("dance", r"\bdance|salsa|bachata|swing|tango|ballroom"),
    ("music", r"music|concert|jazz|hiphop|livemusic|\bband\b"),
    ("film", r"film|screening|cinema"),
    ("food", r"food|drink|wine|beer|cocktail|tasting"),
    ("sports", r"sports|fitness|\brun\b|running|yoga|workout|pickleball"),
    ("outdoors", r"travel & outdoor|\btour\b|walk|hike|historic"),
    ("family", r"family|kids|children"),
    ("books", r"\bbook|reading|poetry|author"),
    ("art", r"fine art|visual arts|gallery|\bart\b"),
    ("theater", r"theatre|theater|performing|drag|burlesque|cabaret"),
    ("gaming", r"\bgame|trivia|chess"),
]

# Signs that an organizer sells a product (a tour, a cruise, a daily happy hour, a class schedule)
# rather than putting on events (from nyc_events' scrapers.vendor_signals): held for a look, not dropped.
_VENDOR_ORG_NAME_RE = re.compile(
    r"(?i)\btours?\b|guided\s*tours|\bcruises?\b|\bexperiences\b|pub crawls?|sightseeing|\battractions?\b")
_VENDOR_TITLE_RE = re.compile(
    r"(?i)\btours?\b|\bcruise\b|pub crawl|sightseeing|skyline|freedom trail|harbor|\bhappy hour\b|\(daily\)|"
    r"\bclass(?:es)?\b|\blessons?\b")
VENDOR_MIN_EVENTS = 15
VENDOR_TOP2_SHARE = 0.6
VENDOR_TITLE_SHARE = 0.5

_EB_ORG_ID = re.compile(r"eventbrite\.com/o/(?:[^/?#]*-)?(\d{6,14})(?:[/?#]|$)")


def vendor_signals(org_name, titles):
    """Reasons an organizer looks like a vendor rather than an event organizer ([] if none)."""
    reasons = []
    if _VENDOR_ORG_NAME_RE.search(org_name or ""):
        reasons.append("name says tours/cruises/experiences")
    titles = [t for t in titles or [] if t]
    if len(titles) >= VENDOR_MIN_EVENTS:
        norm = collections.Counter(re.sub(r"[^a-z ]", "", t.lower()).strip() for t in titles)
        top2 = sum(n for _t, n in norm.most_common(2)) / len(titles)
        vendorish = sum(1 for t in titles if _VENDOR_TITLE_RE.search(t)) / len(titles)
        if top2 >= VENDOR_TOP2_SHARE and vendorish >= VENDOR_TITLE_SHARE:
            reasons.append(f"same 1-2 listings repeated ({top2:.0%} of {len(titles)}), "
                           f"{vendorish:.0%} tours/cruises/classes/happy hours")
    return reasons


def category_for(tags):
    text = " ".join(tags).lower()
    best = None
    for cat, pat in CAT_RULES:
        n = len(re.findall(pat, text))
        if n and (best is None or n > best[1]):
            best = (cat, n)
    return best[0] if best else "community"


def near_boston(lat, lng):
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    c = scrapers._BOSTON_CENTER
    dy = (lat - c[0]) * 111.0
    dx = (lng - c[1]) * 111.0 * math.cos(math.radians(c[0]))
    return math.hypot(dx, dy) <= RADIUS_KM


def search_urls():
    urls = [v["url"] for v in scrapers._ALL_VENUES if re.search(r"eventbrite\.com/d/ma--", v.get("url") or "")]
    for place in PLACES:
        for cat in CATEGORY_PAGES:
            urls.append(f"https://www.eventbrite.com/d/{place}/{cat}/")
    return list(dict.fromkeys(urls))


def _server_data(html):
    m = re.search(r"window\.__SERVER_DATA__\s*=\s*", html)
    if not m:
        return {}
    try:
        return json.JSONDecoder().raw_decode(html[m.end():])[0]
    except ValueError:
        return {}


def page_results(server_data):
    """The events a search page lists. Keyword and format pages (/d/ma--boston/nightlife--events/)
    keep them in search_data; category pages (/d/ma--boston/music--events/) redirect to a browse page
    (/b/ma--boston/music/, 8 a page) that keeps them in event_data.category_search."""
    for path in (("search_data", "events"), ("event_data", "category_search", "events"),
                 ("event_data", "active_search", "events")):
        node = server_data
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        results = (node or {}).get("results") if isinstance(node, dict) else None
        if results:
            return results
    return []


def crawl(urls, gap, out_path):
    """Yield one row per event listed on each search page; rows are also appended to out_path."""
    strikes = 0
    with open(out_path, "a", encoding="utf-8") as out:
        for i, url in enumerate(urls):
            try:
                r = requests.get(url, headers={"User-Agent": scrapers.UA_CHROME}, timeout=25)
            except requests.RequestException as e:
                print(f"[{i + 1}/{len(urls)}] error {e}", flush=True)
                time.sleep(gap)
                continue
            if r.status_code in (403, 405, 429):
                strikes += 1
                print(f"[{i + 1}/{len(urls)}] {r.status_code} (strike {strikes})", flush=True)
                if strikes >= 2:
                    print("Eventbrite refused twice; stopping the crawl here.", flush=True)
                    return
                time.sleep(600)
                continue
            strikes = 0
            results = page_results(_server_data(r.text))
            for e in results:
                pv = e.get("primary_venue") or {}
                addr = pv.get("address") or {}
                row = {"src": url, "eid": e.get("eventbrite_event_id") or e.get("id"), "name": e.get("name"),
                       "org": e.get("primary_organizer_id"), "venue": pv.get("name"),
                       "lat": addr.get("latitude"), "lng": addr.get("longitude"),
                       "online": e.get("is_online_event"),
                       "tags": [t.get("display_name") for t in (e.get("tags") or []) if isinstance(t, dict)]}
                out.write(json.dumps(row) + "\n")
                yield row
            print(f"[{i + 1}/{len(urls)}] {len(results)} events  {url}", flush=True)
            time.sleep(gap)


def tally(rows):
    orgs = collections.defaultdict(lambda: {"eids": set(), "tags": collections.Counter()})
    for r in rows:
        if r.get("online") or not near_boston(r.get("lat"), r.get("lng")) or not r.get("org"):
            continue
        orgs[str(r["org"])]["eids"].add(r["eid"])
        orgs[str(r["org"])]["tags"].update(r.get("tags") or [])
    return orgs


GUIDE_PER_VENUE = 3
GUIDE_LIMIT = 60
_EB_EVENT_ID_RE = re.compile(r"eventbrite\.[a-z.]+/e/(?:[^/?#]*-)?(\d{9,})")


def _title_key(title):
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())


def guide_shows(results, today=None):
    """[(when, event id, (source, venue), title key, category)] for upcoming Eventbrite events that other sources
    link to (guides, venue calendars), soonest first. Sources that are Eventbrite feeds themselves are skipped:
    their organizers are known."""
    today = today or date.today()
    out = []
    for r in results:
        source = str(r.get("venue") or "")
        if "eventbrite." in str(r.get("url") or "").lower() or "eventbrite" in source.lower():
            continue
        for e in r.get("events") or []:
            m = _EB_EVENT_ID_RE.search(e.get("url") or "")
            if not m or not e.get("date"):
                continue
            when = str(e["date"])
            if when[:10] < today.isoformat():
                continue
            out.append((when, m.group(1), (source, (e.get("venue") or "").lower()), _title_key(e.get("name")),
                        e.get("category") or ""))
    return sorted(out)


def event_organizer(event_id):
    """(organizer id, organizer name) of one Eventbrite event, or None if Eventbrite refused."""
    r = requests.get(f"https://www.eventbrite.com/api/v3/events/{event_id}/?expand=organizer",
                     headers={"User-Agent": scrapers.UA_CHROME, "Accept": "application/json"}, timeout=15)
    if r.status_code in (403, 405, 429):
        return None
    if r.status_code != 200:
        return "", ""
    ev = r.json()
    return str(ev.get("organizer_id") or ""), ((ev.get("organizer") or {}).get("name") or "").strip()


def lookup_guide_organizers(shows, have, lookup=event_organizer, limit=GUIDE_LIMIT, per_venue=GUIDE_PER_VENUE,
                            gap=API_GAP, sleep=time.sleep):
    """{organizer id: {"eids", "tags", "guide"}} for the organizers behind guide-linked events, one request per
    show, at most per_venue different shows per (source, venue). Stops at the first refusal."""
    orgs = collections.defaultdict(lambda: {"eids": set(), "tags": collections.Counter(), "guide": True})
    done, asked = collections.defaultdict(set), 0
    for _when, eid, place, title, category in shows:
        if title in done[place] or len(done[place]) >= per_venue:
            continue
        if asked >= limit:
            break
        if asked:
            sleep(gap)
        asked += 1
        try:
            found = lookup(eid)
        except (requests.RequestException, ValueError):
            continue
        if found is None:
            print("Eventbrite refused an event lookup; stopping the guide step.", flush=True)
            break
        done[place].add(title)
        oid = found[0]
        if oid and oid not in have:
            orgs[oid]["eids"].add(eid)
            if category:
                orgs[oid]["tags"][category] += 1
    print(f"Guide-linked Eventbrite events: {asked} looked up -> {len(orgs)} organizers not listed yet", flush=True)
    return orgs


def known_ids(data):
    """Organizers already listed, excluded or pending, or read by a hand-written source or a
    discovered_sources.json entry."""
    ids = {str(s["id"]) for key in ("sources", "excluded", "pending") for s in data.get(key, [])}
    for v in scrapers._ALL_VENUES:
        m = _EB_ORG_ID.search(v.get("url") or "")
        if m:
            ids.add(m.group(1))
    # Hand-written scrapers also fetch organizer pages inside their code (Duck Duck Goofs, Harvard
    # Book Store, the drag performers' list), not as a source url.
    with open(scrapers.__file__, encoding="utf-8") as f:
        ids.update(re.findall(r"eventbrite\.com/o/(?:[^/?#\"'\s]*-)?(\d{6,14})\b", f.read()))
    return ids


def verify(org_id):
    """(upcoming in-person events here, share of in-person events that are here, organizer name,
    their titles) from one feed request, or None if refused."""
    today = date.today()
    end = today + timedelta(days=VERIFY_DAYS + 1)
    url = (f"https://www.eventbrite.com/api/v3/organizers/{org_id}/events/?status=live&expand=venue,organizer"
           f"&start_date.range_start={today}T00:00:00&start_date.range_end={end}T00:00:00")
    r = requests.get(url, headers={"User-Agent": scrapers.UA_CHROME, "Accept": "application/json"}, timeout=15)
    if r.status_code in (403, 405, 429):
        return None
    if r.status_code != 200:
        return 0, 0.0, "", []
    events = r.json().get("events") or []
    in_person = [e for e in events if not e.get("online_event")]

    def here(e):
        v = e.get("venue") if isinstance(e.get("venue"), dict) else {}
        addr = v.get("address") or {}
        return near_boston(v.get("latitude") or addr.get("latitude"), v.get("longitude") or addr.get("longitude"))
    keep = [e for e in in_person if here(e)]
    share = len(keep) / len(in_person) if in_person else 0.0
    sample = (keep or events or [{}])[0]
    name = ((sample.get("organizer") or {}).get("name") or "").strip()
    titles = [(e.get("name") or {}).get("text") or "" for e in keep]
    return len(keep), share, name, titles


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rows", help="reuse rows (JSONL) from an earlier crawl instead of crawling")
    ap.add_argument("--gap", type=float, default=20, help="seconds between search pages (default 20)")
    ap.add_argument("--max-pages", type=int, default=0, help="crawl at most this many search pages")
    ap.add_argument("--min-seen", type=int, default=2, help="organizer must appear on 2+ listed events")
    ap.add_argument("--dry-run", action="store_true", help="print what would be added; don't write")
    ap.add_argument("--guides-only", action="store_true", help="skip the search crawl; only look up guide-linked events")
    ap.add_argument("--no-guides", action="store_true", help="skip looking up guide-linked events")
    ap.add_argument("--guide-limit", type=int, default=GUIDE_LIMIT, help=f"event lookups (default {GUIDE_LIMIT})")
    args = ap.parse_args()
    path = scrapers.EVENTBRITE_ORGANIZERS_FILE
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    with _site_lock("eventbrite"):  # one Eventbrite crawl from this Mac at a time (NYC and Boston)
        discover(args, data, path)


def _site_lock(site):
    """The shared one-run-per-site lock (scripts/home_lock.py), so two home crawls of one site never overlap."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from home_lock import site_lock
    return site_lock(site)


def discover(args, data, path):
    """Crawl (or reuse --rows), verify new candidates through their feeds, and save the keepers."""
    if args.rows:
        rows = [json.loads(line) for line in open(args.rows, encoding="utf-8") if line.strip()]
    elif getattr(args, "guides_only", False):
        rows = []
    else:
        urls = search_urls()
        if args.max_pages:
            urls = urls[:args.max_pages]
        rows_path = os.path.join(ROOT, ".cache", f"eventbrite_discovery_{date.today()}.jsonl")
        os.makedirs(os.path.dirname(rows_path), exist_ok=True)
        print(f"Crawling {len(urls)} search pages, {args.gap:.0f}s apart (~{len(urls) * (args.gap + 3) / 60:.0f} min). "
              f"Rows: {rows_path}", flush=True)
        rows = list(crawl(urls, args.gap, rows_path))

    orgs = tally(rows)
    have = known_ids(data)
    if not getattr(args, "no_guides", True):  # main() sets it; older callers (tests) skip the guide step
        try:
            with open(os.path.join(ROOT, "events.json"), encoding="utf-8") as f:
                results = json.load(f).get("venues") or []
        except (OSError, ValueError):
            results = []
        for oid, o in lookup_guide_organizers(guide_shows(results), have,
                                              limit=getattr(args, "guide_limit", GUIDE_LIMIT)).items():
            orgs.setdefault(oid, {"eids": set(), "tags": collections.Counter()})
            orgs[oid]["eids"] |= o["eids"]
            orgs[oid]["tags"].update(o["tags"])
            orgs[oid]["guide"] = True
    # A guide-linked organizer needs only one sighting: a guide lists a venue's show, not all of them.
    cands = sorted(((oid, len(o["eids"]), o["tags"]) for oid, o in orgs.items()
                    if (len(o["eids"]) >= args.min_seen or o.get("guide")) and oid not in have), key=lambda c: -c[1])
    print(f"{len(rows)} listed events -> {len(orgs)} Greater Boston organizers; {len(cands)} new candidates to verify",
          flush=True)

    added, pending = [], []
    net_errors = 0
    try:
        for oid, _seen, tags in cands:
            try:
                res = verify(oid)
            except (requests.RequestException, ValueError) as e:
                net_errors += 1
                print(f"  ! organizer {oid}: {type(e).__name__}; skipped", flush=True)
                if net_errors >= 3:
                    print("Three network errors in a row; stopping verification (rerun later to continue).")
                    break
                time.sleep(API_GAP * 5)
                continue
            net_errors = 0
            if res is None:
                print("Eventbrite refused the feed request; stopping verification.")
                break
            upcoming, share, name, titles = res
            if upcoming >= 2 and name and share >= LOCAL_SHARE:
                entry = {"id": oid, "name": name, "category": category_for(list(tags.elements())),
                         "added": date.today().isoformat(), "upcoming_when_added": upcoming}
                if orgs.get(oid, {}).get("guide"):
                    entry["found_via"] = "an Eventbrite link in a guide or venue listing"
                reasons = vendor_signals(name, titles)
                if reasons:
                    entry["reasons"] = reasons
                    entry["sample_titles"] = list(dict.fromkeys(titles))[:5]
                    pending.append(entry)
                    print(f"  ? {oid:>14}  {upcoming:3} upcoming  held: {name} ({'; '.join(reasons)})", flush=True)
                else:
                    added.append(entry)
                    print(f"  + {oid:>14}  {upcoming:3} upcoming  {entry['category']:9} {name}", flush=True)
            elif upcoming >= 2 and name:
                print(f"  - {oid:>14}  {name}: only {share:.0%} of its events are here", flush=True)
            time.sleep(API_GAP)
    except KeyboardInterrupt:
        print("Interrupted; saving what was verified so far.")
    finally:
        save(data, added, pending, path, args.dry_run)


def save(data, added, pending, path, dry_run):
    """Write verified finds even when verification stops early (rerunning skips them)."""
    taken = {s["name"] for s in data["sources"]} | {v["name"] for v in scrapers._ALL_VENUES}
    for entry in added:
        if entry["name"] in taken:
            entry["name"] += " (Eventbrite)"
        taken.add(entry["name"])
    if dry_run:
        print(f"dry run: {len(added)} would be added, {len(pending)} held for review")
        return
    data["sources"].extend(added)
    data.setdefault("pending", []).extend(pending)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"Added {len(added)} to {os.path.relpath(path, ROOT)}. Review the names and categories, move anything "
          f"unwanted to \"excluded\" with a reason, then commit.")
    if pending:
        print(f"Held {len(pending)} that look like vendors in \"pending\" (not scraped). Move each to \"sources\" "
              f"(drop its reasons/sample_titles) or to \"excluded\" with a reason.")


if __name__ == "__main__":
    main()
