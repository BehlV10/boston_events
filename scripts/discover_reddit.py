#!/usr/bin/env python3
"""Find venues and organizers people link to on Reddit that the calendar doesn't scrape yet.

Reddit is used only to discover sources. Nothing from Reddit goes on the site: this keeps no
post text, titles or usernames, only the links in posts and comments, and writes a report for a
person to review. Each lead is then added the usual way, as the venue's or organizer's own
calendar (see discover_venues.py and eventbrite_organizers.json), so listings come from the
source and keep working after the Reddit post is gone.

  1. Read: new posts in a few local subreddits through Reddit's official Data API (OAuth,
     application-only), plus the comments of event threads ("this weekend", "weekly events"...).
     Low volume: one request a second, a few dozen per run.
  2. Extract: every outbound link. Ticket links are reduced to the organizer or venue behind
     them (Eventbrite organizer, DICE venue, Luma calendar, RA club); other links to their site.
  3. Skip what's covered: sites and organizers already scraped, pending or excluded, links to
     events already on the calendar, and social/link-shortener/ticketing hosts.
  4. Report: leads ranked by how many different posts mention them, with Reddit permalinks as
     evidence. --probe also tries the generic calendar readers on new sites and counts upcoming
     events.

Needs Reddit API access (an approved app under Reddit's Developer Terms). Set
REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET and REDDIT_USER_AGENT (e.g.
"script:nycfunevents-discovery:1.0 (by /u/yourname)"). Respect each subreddit's rules on bots.

usage:
  python3 scripts/discover_reddit.py                       # read the API, write the report
  python3 scripts/discover_reddit.py --probe 20            # ...and try readers on the top 20 sites
  python3 scripts/discover_reddit.py --from-json dump.json # read saved API responses instead (offline)
  python3 scripts/discover_reddit.py --notion              # also add/update rows in Notion "Reddit Leads"
  python3 scripts/discover_reddit.py --subreddits bostonsocialclub,boston   # read other subreddits this run

--notion needs NOTION_TOKEN (the Sites Ops integration); rows are matched on their Key, so
reruns update "Last seen", post counts and Reddit links, and never touch Status or Notes.

The report (.cache/reddit_discovery.md and .json) is rebuilt on every run and never committed,
so links from deleted posts don't linger.
"""
import argparse
import collections
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, "scripts"))  # after the repo, so scripts/ never shadows tests/

import discover_venues as dv  # noqa: E402

# --- Per-site settings (the Boston copy of this file differs only here) ---------------------
SITE_NAME = "Wicked Boston Events"   # the "Site" option in the Notion Reddit Leads database
SUBREDDITS = ("bostonsocialclub", "bostonevents")   # event-focused subreddits first
# ---------------------------------------------------------------------------------------------

EVENT_THREAD = re.compile(r"(?i)\b(?:this weekend|weekend plans|things to do|what'?s happening|"
                          r"events?\b|this week|tonight|recommendations?)")
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
REQUEST_GAP = 1.0          # seconds between API calls (Reddit allows 100 a minute)
POSTS_PER_SUB = 100
MAX_THREADS = 15           # event threads whose comments are read per run
MIN_POSTS = 1              # leads need this many different posts

_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|]+")
_PATHS = [  # (kind, host pattern, path pattern) -> the organizer or venue a ticket link points at
    ("eventbrite_organizer", re.compile(r"(?:^|\.)eventbrite\.[a-z.]+$"), re.compile(r"^/o/[^/]*?-?(\d{8,14})")),
    ("eventbrite_event", re.compile(r"(?:^|\.)eventbrite\.[a-z.]+$"), re.compile(r"^/e/[^/]*?-?(\d{8,14})")),
    ("dice_venue", re.compile(r"(?:^|\.)dice\.fm$"), re.compile(r"^/venue/([a-z0-9-]+)")),
    ("ra_club", re.compile(r"(?:^|\.)ra\.co$"), re.compile(r"^/clubs/(\d+)")),
    ("luma_calendar", re.compile(r"^(?:lu\.ma|luma\.com)$"), re.compile(r"^/(?!e/|event/|user/|discover|signin)([a-z0-9-]{3,})/?$")),
    ("partiful_host", re.compile(r"^partiful\.com$"), re.compile(r"^/u/([A-Za-z0-9_-]+)")),
]
_NOT_A_LEAD = {"reddit.com", "redd.it", "redditmedia.com", "redditstatic.com", "imgur.com",
               "giphy.com", "wikipedia.org", "nytimes.com", "gothamist.com", "timeout.com",
               "maps.apple.com", "goo.gl", "nyc.gov", "mta.info", "amazon.com", "yelp.com",
               "theinfatuation.com", "eater.com", "nycfunevents.com", "wickedbostonevents.com"}


# --- 1. read ---------------------------------------------------------------------------------

class RedditAPI:
    """Application-only OAuth client for Reddit's Data API, one request per REQUEST_GAP."""

    def __init__(self, client_id, secret, user_agent, session=None):
        import requests
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = user_agent
        r = self.s.post(TOKEN_URL, auth=(client_id, secret), data={"grant_type": "client_credentials"}, timeout=30)
        r.raise_for_status()
        self.s.headers["Authorization"] = f"bearer {r.json()['access_token']}"
        self._last = 0.0

    def get(self, path, **params):
        wait = self._last + REQUEST_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        r = self.s.get(f"{API}{path}", params={"raw_json": 1, **params}, timeout=30)
        self._last = time.monotonic()
        if float(r.headers.get("x-ratelimit-remaining", 100) or 100) < 5:
            time.sleep(float(r.headers.get("x-ratelimit-reset", 60) or 60))
        r.raise_for_status()
        return r.json()


def read_reddit(api, subreddits=SUBREDDITS, posts=POSTS_PER_SUB, max_threads=MAX_THREADS):
    """Raw API responses: [{"sub", "listing"}] and [{"sub", "thread"}], the same shape --from-json reads."""
    listings, threads, errors = [], [], []
    for sub in subreddits:
        try:
            listing = api.get(f"/r/{sub}/new", limit=min(posts, 100))
        except Exception as ex:  # private, banned or renamed subreddits shouldn't stop the run
            print(f"r/{sub}: {type(ex).__name__}: {ex}", file=sys.stderr)
            errors.append(f"r/{sub}: {type(ex).__name__}")
            continue
        listings.append({"sub": sub, "listing": listing})
    for sub, post in pick_threads(listings, max_threads):
        try:
            threads.append({"sub": sub, "thread": api.get(f"/comments/{post['id']}", limit=500, depth=4)})
        except Exception as ex:
            print(f"thread {post['id']}: {type(ex).__name__}", file=sys.stderr)
    return {"listings": listings, "threads": threads, "errors": errors}


def _children(listing):
    return [c.get("data") or {} for c in ((listing or {}).get("data") or {}).get("children") or []]


def pick_threads(listings, max_threads=MAX_THREADS):
    """Event threads worth reading the comments of: an event-ish title and some comments."""
    picked = []
    for item in listings:
        for p in _children(item["listing"]):
            if EVENT_THREAD.search(p.get("title") or "") and (p.get("num_comments") or 0) >= 3:
                picked.append((item["sub"], p))
    picked.sort(key=lambda sp: -(sp[1].get("num_comments") or 0))
    return picked[:max_threads]


# --- 2. extract ------------------------------------------------------------------------------

def _comment_bodies(node):
    """Every comment body in a comments tree (Listing / t1 / replies)."""
    if isinstance(node, list):
        for n in node:
            yield from _comment_bodies(n)
        return
    if not isinstance(node, dict):
        return
    data = node.get("data") or {}
    if node.get("kind") == "t1" and data.get("body"):
        yield data["body"]
    if node.get("kind") == "Listing":
        for c in data.get("children") or []:
            yield from _comment_bodies(c)
    replies = data.get("replies")
    if isinstance(replies, dict):
        yield from _comment_bodies(replies)


def links(dump):
    """[(url, sub, post_id, permalink, created)] from posts and comments. No text is kept."""
    out = []
    for item in dump.get("listings") or []:
        for p in _children(item["listing"]):
            if p.get("removed_by_category") or p.get("author") == "[deleted]":
                continue
            meta = (item["sub"], p.get("id"), p.get("permalink"), p.get("created_utc"))
            urls = [p.get("url_overridden_by_dest") or ""] + _URL.findall(p.get("selftext") or "")
            out += [(u, *meta) for u in urls if u.startswith("http")]
    for item in dump.get("threads") or []:
        thread = item["thread"] if isinstance(item["thread"], list) else [item["thread"]]
        post = (_children(thread[0]) or [{}])[0] if thread else {}
        meta = (item["sub"], post.get("id"), post.get("permalink"), post.get("created_utc"))
        for body in _comment_bodies(thread[1:]):
            out += [(u, *meta) for u in _URL.findall(body)]
    return out


def _clean(url):
    url = url.rstrip(".,;:!?*_~)]}>")
    if "google.com/url" in url or "l.facebook.com" in url or "out.reddit.com" in url:
        q = parse_qs(urlparse(url).query)
        url = (q.get("q") or q.get("u") or q.get("url") or [url])[0]
    return url


def lead_for(url):
    """(kind, key, label) for the venue/organizer a link points at, or None when it isn't one."""
    url = _clean(url)
    parsed = urlparse(url)
    host = dv._domain(url)
    if not host or "." not in host:
        return None
    platform = False
    for kind, host_rx, path_rx in _PATHS:
        if host_rx.search(host):
            platform = True
            m = path_rx.match(parsed.path or "/")
            if not m or (kind == "luma_calendar" and re.fullmatch(r"(?=.*\d)[a-z0-9]{8}", m.group(1))):
                continue  # lu.ma/x7k2abcd is one event, not a calendar
            return (kind, m.group(1).lower() if kind != "partiful_host" else m.group(1), url)
    if platform:
        return None
    base = dv._base_domain(host)
    if base in _NOT_A_LEAD or host in _NOT_A_LEAD or dv._skip_domain(host):
        return None
    return ("site", base, f"https://{host}/")


# --- 3. skip what's covered ------------------------------------------------------------------

def covered(root=ROOT, scrapers_mod=None):
    """{kind: set(keys)} already scraped, pending or excluded, plus event URLs on the calendar."""
    out = collections.defaultdict(set)
    if scrapers_mod is not None:
        for v in getattr(scrapers_mod, "_ALL_VENUES", []):
            for field in ("url", "website", "from_website"):
                d = dv._domain(v.get(field) or "")
                if d:
                    out["site"].add(dv._base_domain(d))
            text = json.dumps(v, default=str)
            for kind, host_rx, path_rx in _PATHS:
                for u in _URL.findall(text):
                    lead = lead_for(u)
                    if lead and lead[0] == kind:
                        out[kind].add(lead[1])
    for rows in dv.load_discovered(os.path.join(root, "discovered_sources.json")).values():
        for r in rows:
            d = dv._domain(r.get("from_website") or r.get("url") or "")
            if d:
                out["site"].add(dv._base_domain(d))
    try:
        with open(os.path.join(root, "eventbrite_organizers.json"), encoding="utf-8") as f:
            eb = json.load(f)
        for k in ("sources", "excluded", "pending"):
            out["eventbrite_organizer"] |= {str(r.get("id")) for r in eb.get(k) or [] if r.get("id")}
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(root, "events.json"), encoding="utf-8") as f:
            data = json.load(f)
        for v in data.get("venues") or []:
            for e in v.get("events") or []:
                if e.get("url"):
                    out["event_url"].add(_clean(e["url"]).split("?")[0].rstrip("/").lower())
    except (OSError, ValueError):
        pass
    return out


# --- 4. rank and report ----------------------------------------------------------------------

def rank(found_links, known, min_posts=MIN_POSTS):
    """Leads not yet covered, most-mentioned first: [{kind, key, url, posts, mentions, subs, permalinks}]."""
    leads = {}
    for url, sub, post_id, permalink, created in found_links:
        if _clean(url).split("?")[0].rstrip("/").lower() in known.get("event_url", ()):
            continue
        lead = lead_for(url)
        if not lead:
            continue
        kind, key, example = lead
        if key in known.get(kind, ()):
            continue
        L = leads.setdefault((kind, key), {"kind": kind, "key": key, "url": example, "posts": set(),
                                           "mentions": 0, "subs": collections.Counter(), "permalinks": []})
        L["mentions"] += 1
        L["subs"][sub] += 1
        if post_id and post_id not in L["posts"]:
            L["posts"].add(post_id)
            if permalink and len(L["permalinks"]) < 3:
                L["permalinks"].append(f"https://www.reddit.com{permalink}")
    out = []
    for L in leads.values():
        if len(L["posts"]) >= min_posts:
            out.append({**L, "posts": len(L["posts"]), "subs": [s for s, _ in L["subs"].most_common()]})
    out.sort(key=lambda L: (-L["posts"], -L["mentions"], L["kind"], L["key"]))
    return out


def probe(lead, ua):
    """For a new site: the first generic reader that finds upcoming events there, else None."""
    engines = dv._engines()
    for key, url, extra in dv.candidates(lead["url"], ua):
        try:
            found = dv._upcoming(engines[key](url, ua, **dv._kwargs(key, {"name": lead["key"]}, extra)))
        except Exception:
            continue
        if found:
            outside = sum(1 for e in found if dv._address_outside_region(e.get("address")))
            return {"scraper": key, "url": url, "upcoming": len(found), "outside_area": outside}
    return None


_HOW = {
    "site": "check its own calendar (discover_venues engines, or a hand-written scraper)",
    "eventbrite_organizer": "add the id to eventbrite_organizers.json if it has 2+ upcoming local events",
    "eventbrite_event": "open the event, find its organizer, and treat that as an organizer lead",
    "dice_venue": "check the DICE venue page; add the venue if its own site has no calendar",
    "ra_club": "check the club's own site, then its RA page",
    "luma_calendar": "add to the followed Luma calendars",
    "partiful_host": "one-off parties are usually private; add only public recurring series",
}


def report(leads, n_links, n_posts, probed=None, errors=()):
    probed = probed or {}
    lines = [f"# Reddit source discovery ({datetime.now(timezone.utc):%Y-%m-%d})", "",
             f"{n_links} links from {n_posts} posts and threads; {len(leads)} uncovered leads.",
             "Reddit is evidence only: add each lead from its own calendar, never from the post.", ""]
    if errors:
        lines += ["Couldn't read: " + "; ".join(errors) + " (private, renamed or missing).", ""]
    by_kind = collections.defaultdict(list)
    for L in leads:
        by_kind[L["kind"]].append(L)
    for kind, rows in by_kind.items():
        lines += [f"## {kind.replace('_', ' ').title()} ({len(rows)})", "", f"Next step: {_HOW[kind]}.", "",
                  "| Lead | Posts | Subreddits | Calendar check | Seen in |", "| --- | --- | --- | --- | --- |"]
        for L in rows:
            p = probed.get((L["kind"], L["key"]))
            check = (f"{p['scraper']}: {p['upcoming']} upcoming" + (f", {p['outside_area']} outside the area"
                     if p.get("outside_area") else "")) if p else ("none found" if (L["kind"], L["key"]) in probed else "")
            seen = " ".join(f"[{i + 1}]({u})" for i, u in enumerate(L["permalinks"]))
            lines.append(f"| [{L['key']}]({L['url']}) | {L['posts']} | {', '.join('r/' + s for s in L['subs'])} "
                         f"| {check} | {seen} |")
        lines.append("")
    return "\n".join(lines)


# --- 5. Notion ------------------------------------------------------------------------------

NOTION_LEADS_DB = "42856156924f81559210ebe10f1f4acb"   # Sites Ops -> Reddit Leads
NOTION_MAX_NEW = 100                                    # new rows per run, most-mentioned first
_KIND_LABEL = {"site": "Website", "eventbrite_organizer": "Eventbrite organizer",
               "eventbrite_event": "Eventbrite event", "dice_venue": "DICE venue", "ra_club": "RA club",
               "luma_calendar": "Luma calendar", "partiful_host": "Partiful host"}


def _check_text(p, probed_here):
    if p:
        return f"{p['scraper']}: {p['upcoming']} upcoming" + (
            f", {p['outside_area']} outside the area" if p.get("outside_area") else "")
    return "no reader found events" if probed_here else ""


def notion_properties(L, today, probe_result=None, probed_here=False, new=True):
    """Notion property values for one lead (a new row also gets First seen and Status New)."""
    from notion_failure_log import _text
    props = {
        "Lead": {"title": _text(L["key"] if L["kind"] == "site" else f"{_KIND_LABEL[L['kind']]} {L['key']}")},
        "Key": {"rich_text": _text(f"{L['kind']}:{L['key']}")},
        "Site": {"select": {"name": SITE_NAME}},
        "Kind": {"select": {"name": _KIND_LABEL[L["kind"]]}},
        "Link": {"url": L["url"]},
        "Posts": {"number": L["posts"]},
        "Subreddits": {"multi_select": [{"name": f"r/{s}"} for s in L["subs"]][:10]},
        "Last seen": {"date": {"start": today}},
    }
    for i in range(3):
        props[f"Reddit post {i + 1}"] = {"url": L["permalinks"][i] if i < len(L["permalinks"]) else None}
    check = _check_text(probe_result, probed_here)
    if check:
        props["Calendar check"] = {"rich_text": _text(check)}
    if new:
        props["First seen"] = {"date": {"start": today}}
        props["Status"] = {"select": {"name": "New"}}
    return props


def to_notion(leads, token, database_id=NOTION_LEADS_DB, probed=None, session=None, today=None,
              max_new=NOTION_MAX_NEW):
    """Add new leads and refresh ones already in the database. Returns (added, updated)."""
    from notion_failure_log import Notion
    probed = probed or {}
    today = today or datetime.now(timezone.utc).date().isoformat()
    n = Notion(token, session=session)
    existing = {}
    for page in n.query_all(database_id, {"property": "Site", "select": {"equals": SITE_NAME}}):
        key = "".join(t.get("plain_text", "") for t in page["properties"].get("Key", {}).get("rich_text", []))
        if key:
            existing[key] = page["id"]
    added = updated = 0
    for L in leads:
        ident = (L["kind"], L["key"])
        page_id = existing.get(f"{L['kind']}:{L['key']}")
        props = notion_properties(L, today, probed.get(ident), ident in probed, new=page_id is None)
        if page_id:
            n.call("PATCH", f"/pages/{page_id}", {"properties": props})
            updated += 1
        elif added < max_new:
            n.call("POST", "/pages", {"parent": {"database_id": database_id}, "properties": props})
            added += 1
    return added, updated


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-json", help="read saved API responses ({listings, threads}) instead of the API")
    ap.add_argument("--save-json", help="also save the API responses here (for --from-json later)")
    ap.add_argument("--probe", type=int, default=0, metavar="N", help="try calendar readers on the top N new sites")
    ap.add_argument("--min-posts", type=int, default=MIN_POSTS)
    ap.add_argument("--subreddits", help="comma-separated subreddits to read instead of SUBREDDITS")
    ap.add_argument("--notion", action="store_true", help="add/update rows in the Notion Reddit Leads database")
    ap.add_argument("--report", default=os.path.join(ROOT, ".cache", "reddit_discovery.md"))
    ap.add_argument("--json-out", default=os.path.join(ROOT, ".cache", "reddit_discovery.json"))
    args = ap.parse_args(argv)

    if args.from_json:
        with open(args.from_json, encoding="utf-8") as f:
            dump = json.load(f)
    else:
        env = {k: os.environ.get(k) for k in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USER_AGENT")}
        missing = [k for k, v in env.items() if not v]
        if missing:
            print(f"Missing {', '.join(missing)}: this needs an approved Reddit API app (see the docstring), "
                  "or --from-json with saved responses.", file=sys.stderr)
            return 2
        subs = tuple(x.strip().removeprefix("r/") for x in args.subreddits.split(",") if x.strip()) \
            if args.subreddits else SUBREDDITS
        dump = read_reddit(RedditAPI(env["REDDIT_CLIENT_ID"], env["REDDIT_CLIENT_SECRET"], env["REDDIT_USER_AGENT"]),
                           subreddits=subs)
        if args.save_json:
            with open(args.save_json, "w", encoding="utf-8") as f:
                json.dump(dump, f)

    import scrapers
    found = links(dump)
    leads = rank(found, covered(scrapers_mod=scrapers), args.min_posts)
    probed = {}
    for L in [L for L in leads if L["kind"] == "site"][:args.probe]:
        probed[(L["kind"], L["key"])] = probe(L, scrapers.UA_CHROME)
    n_posts = len({(s, p) for _, s, p, _, _ in found})
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(report(leads, len(found), n_posts, probed, dump.get("errors") or ()))
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump([{**L, "probe": probed.get((L["kind"], L["key"]))} for L in leads], f, indent=1)
    print(f"{len(leads)} leads from {len(found)} links in {n_posts} posts -> {args.report}")
    if dump.get("errors"):
        print("Couldn't read: " + "; ".join(dump["errors"]))
    if args.notion:
        token = os.environ.get("NOTION_TOKEN")
        if not token:
            print("--notion needs NOTION_TOKEN", file=sys.stderr)
            return 2
        added, updated = to_notion(leads, token, os.environ.get("NOTION_REDDIT_LEADS_DB") or NOTION_LEADS_DB,
                                   probed)
        print(f"Notion Reddit Leads: {added} added, {updated} updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
