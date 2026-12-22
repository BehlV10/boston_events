"""Log a scrape run and its failing sources to CSV files, so failures become follow-up to-dos.

Reads the per-source status file the scraper already writes (.cache/source_status.json, see
source_health.write_report) and, in the log folder (default ~/sites-ops/logs, or $SITES_OPS_LOGS):

1. appends one row to <site>-scrape-runs.csv (counts, where it ran, whether it deployed);
2. for each failing source, adds or updates its row in <site>-scrape-failures.csv:
   - new failure       -> new row, Follow-up "To do", Times failed 1
   - still failing     -> Times failed +1, Last seen, latest error
   - was "Fixed", fails again -> Follow-up back to "To do" (a regression)
3. marks rows whose source works again as Status "Recovered" (Follow-up is left for you).

Edit Follow-up ("To do" / "Fixed" / "Won't fix") and Notes in the failures CSV by hand (Numbers or
Excel); reruns keep them. These files replaced the Notion "Scrape Runs" / "Scrape Failures" databases.

A failing source is one that errored, returned nothing in the next two weeks ("empty"), or was
refused with no events at all. Eventbrite sources that were refused only for the extra price
lookups but still returned events are not failures.

This never fails the scrape: any problem is printed and the script exits 0, so the site still deploys.

Usage:
  python scripts/failure_log.py --site "Wicked Boston Events" --where "Local Mac" --deployed
  python scripts/failure_log.py --site "Wicked Boston Events" --dry-run   # print, don't write
"""
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

DEFAULT_DIR = os.environ.get("SITES_OPS_LOGS") or os.path.expanduser("~/sites-ops/logs")
RUN_FIELDS = ["Run", "Site", "Ran at", "Sources", "OK", "Empty", "Refused", "Errors", "Skipped", "Events",
              "Failing", "Deployed", "Where", "Notes"]
FAILURE_FIELDS = ["Source", "Site", "Status", "Follow-up", "Times failed", "First seen", "Last seen",
                  "Events found", "Next event", "Error detail", "Platform", "Policy note", "Link", "Notes"]

STATUS_LABEL = {"error": "Error", "refused": "Refused (403)", "empty": "Empty"}

# Platform -> policy note, matching the options in the Scrape Failures database.
POLICY = {
    "meetup.com": "Robots OK (group page); ToS bans scrapers",
    "eventbrite.com": "v3 API used without own key; ToS bans scraping",
    "ra.co": "Private GraphQL API; ToS bans automated access",
    "lu.ma": "Private API; ToS bans automated access",
    "api.lu.ma": "Private API; ToS bans automated access",
    "posh.vip": "Private API; ToS bans automated access",
    "feverup.com": "Robots OK; ToS bans scraping",
    "dice.fm": "Robots OK; ToS bans scraping",
    "partiful.com": "Robots OK; ToS bans scraping",
    "allevents.in": "Robots OK; ToS bans scraping",
    "songkick.com": "Robots OK; ToS bans scraping",
    "app.ticketmaster.com": "Official API (OK)",
    "api.seatgeek.com": "Official API (OK)",
}


def platform_of(url):
    host = urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def policy_of(url):
    host = platform_of(url)
    if host == "meetup.com" and "/find/" in (url or ""):
        return "Robots.txt disallows /find/; ToS bans scrapers"
    return POLICY.get(host, "Venue/own site (likely OK)")


def is_failure(row):
    status = row.get("status")
    if status in ("error", "empty"):
        return True
    return status == "refused" and not row.get("events")


def skipped_note(rows):
    """'1,019 sources skipped ... (meetup.com 640, eventbrite.com 379)', or "" when none were."""
    skipped = [r for r in rows if r.get("status") == "skipped"]
    if not skipped:
        return ""
    by_host = {}
    for r in skipped:
        host = platform_of(r.get("url")) or "unknown"
        by_host[host] = by_host.get(host, 0) + 1
    hosts = ", ".join(f"{h} {n:,}" for h, n in sorted(by_host.items(), key=lambda kv: -kv[1]))
    return (f"{len(skipped):,} sources skipped after their site failed several times in a row this run "
            f"(their last good events were kept): {hosts}.")


def _slug(site):
    return site.split()[0].lower()   # "NYC Fun Events" -> nyc, "Wicked Boston Events" -> wicked


def paths(site, log_dir=DEFAULT_DIR):
    base = os.path.join(log_dir, _slug(site))
    return base + "-scrape-runs.csv", base + "-scrape-failures.csv"


def read_csv(path):
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def write_csv(path, fields, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


EXHIBITION = "Exhibitions: "


def exhibition_rows(today=None):
    """Venues of the exhibitions page that need a look (blank for weeks, or a hand-kept museum running out of shows)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import exhibitions as ex
    today = today or datetime.now(timezone.utc).date()
    return [{"source": EXHIBITION + name, "status": "empty", "error": why, "url": url}
            for name, why, url in ex.watch_list(ex.load_snapshot(), ex.load_venues(), today)]


def run(status_path, site, where, deployed, log_dir=DEFAULT_DIR, dry_run=False, now=None, extra=None):
    with open(status_path, encoding="utf-8") as f:
        report = json.load(f)
    rows = report.get("sources") or []
    now = now or datetime.now(timezone.utc)
    ran_at = report.get("generated_at") or now.isoformat()
    today = ran_at[:10]
    counts = {k: sum(1 for r in rows if r.get("status") == k) for k in ("ok", "empty", "refused", "error", "skipped")}
    failing = {r["source"]: r for r in rows if r.get("source") and is_failure(r)}
    failing.update({r["source"]: r for r in extra or ()})
    summary = (f"{site}: {len(rows)} sources, {counts['ok']} ok, {counts['empty']} empty, "
               f"{counts['refused']} refused, {counts['error']} errors, {counts['skipped']} skipped; {len(failing)} failing")
    print(summary)
    if dry_run:
        for name, r in sorted(failing.items()):
            print(f"  {STATUS_LABEL[r['status']]:14} {name}  {r.get('error') or ''}"[:160])
        return {"failing": len(failing), "created": 0, "updated": 0, "recovered": 0}

    runs_path, failures_path = paths(site, log_dir)
    stamp = datetime.fromisoformat(ran_at.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    run_title = f"{site.split()[0]} — {stamp}"
    runs = read_csv(runs_path)
    # A deploy-only run (no fresh scrape) still finds the last scrape's status file: log each scrape once.
    if any(r.get("Run") == run_title for r in runs):
        print(f"Failure log: {run_title} is already logged; nothing to add")
        return {"failing": len(failing), "created": 0, "updated": 0, "recovered": 0, "already_logged": True}
    runs.append({"Run": run_title, "Site": site, "Ran at": ran_at, "Sources": len(rows), "OK": counts["ok"],
                 "Empty": counts["empty"], "Refused": counts["refused"], "Errors": counts["error"],
                 "Skipped": counts["skipped"], "Events": sum(r.get("events") or 0 for r in rows),
                 "Failing": len(failing), "Deployed": "yes" if deployed else "no", "Where": where,
                 "Notes": skipped_note(rows)})

    table = read_csv(failures_path)
    existing = {}
    for row in table:
        existing.setdefault(row.get("Source"), row)

    created = updated = recovered = 0
    for name, r in failing.items():
        row = existing.get(name)
        fresh = {"Status": STATUS_LABEL[r["status"]], "Events found": r.get("events") or 0,
                 "Error detail": (r.get("error") or "")[:1900], "Last seen": today}
        if r.get("next_event"):
            fresh["Next event"] = r["next_event"]
        if row:
            row.update(fresh)
            try:
                row["Times failed"] = int(row.get("Times failed") or 0) + 1
            except ValueError:
                row["Times failed"] = 1
            if row.get("Follow-up") == "Fixed":
                row["Follow-up"] = "To do"
            updated += 1
        else:
            row = dict(fresh, **{"Source": name, "Site": site, "Platform": platform_of(r.get("url")),
                                 "Policy note": policy_of(r.get("url")), "First seen": today, "Times failed": 1,
                                 "Follow-up": "To do", "Link": r.get("url") or "", "Notes": ""})
            table.append(row)
            existing[name] = row
            created += 1

    working = {r["source"] for r in rows if r.get("source") and not is_failure(r)}
    if extra is not None:
        working |= {name for name in existing if (name or "").startswith(EXHIBITION) and name not in failing}
    for name, row in existing.items():
        if name in working and row.get("Status") != "Recovered":
            row["Status"] = "Recovered"
            note = f"Working again on {today}."
            row["Notes"] = f"{row['Notes']} {note}".strip() if row.get("Notes") else note
            recovered += 1

    write_csv(runs_path, RUN_FIELDS, runs)
    write_csv(failures_path, FAILURE_FIELDS, table)
    print(f"Failure log: run logged; {created} new failures, {updated} still failing, {recovered} recovered"
          f" -> {failures_path}")
    return {"failing": len(failing), "created": created, "updated": updated, "recovered": recovered}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", required=True, help='e.g. "NYC Fun Events" or "Wicked Boston Events"')
    ap.add_argument("--status", default=os.path.join(".cache", "source_status.json"))
    ap.add_argument("--where", default="Local Mac", choices=["GitHub Actions", "Claude cloud session", "Local Mac"])
    ap.add_argument("--deployed", action="store_true", help="the site was deployed after this scrape")
    ap.add_argument("--dir", default=DEFAULT_DIR, help="folder for the CSV files")
    ap.add_argument("--dry-run", action="store_true", help="print the failures; write nothing")
    a = ap.parse_args(argv)
    if not os.path.exists(a.status):
        print(f"{a.status} not found; skipping failure log.")
        return 0
    try:
        extra = exhibition_rows()
    except Exception as e:
        extra = None
        print(f"Exhibition venues not checked: {e}")
    try:
        run(a.status, a.site, a.where, a.deployed, log_dir=a.dir, dry_run=a.dry_run, extra=extra)
    except Exception as e:  # never block the deploy
        print(f"Failure log skipped: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
