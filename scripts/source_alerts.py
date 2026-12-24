"""Open a GitHub issue (which emails the repo owner) when a watched source fails, close it when it works.

Run by scrape.yml after the build writes events.json:

    python scripts/source_alerts.py events.json

Each watched source keeps one issue under its own label. What a source's row in events.json says:
  * an error, or a fallback_error (this run's fetch failed and the last good list was shown):
    failing. Opens the issue, or does nothing if it's already open (no daily comment spam).
  * fetched fresh with no error: working. Closes the issue if one is open.
  * served from cache without fetching (Resident Advisor is fetched once a week): no news, nothing done.

Needs GH_TOKEN with issues: write (and GH_REPO). Without a token it only prints what it would do.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import listing_checks  # noqa: E402

LISTINGS_LABEL = "listing-check"

_DANCE_HINT = ("The site doesn't answer GitHub's servers, so the build reads dance_snapshot.json, which the Mac refreshes daily with the "
               "Posh job (scripts/snapshot_dances.py). Run `python3 scripts/snapshot_dances.py` to see what fails: a connection "
               "problem, or a changed page (social_dances.py).")

# source name in events.json -> (issue label, what to check when it breaks)
WATCHED = {
    "Resident Advisor Boston": (
        "ra-scrape",
        "RA has no public API: we read the GraphQL endpoint its own pages use (scrapers.scrape_resident_advisor), "
        "once a week. A 403/429 means RA started blocking GitHub's servers; a GraphQL error means the query "
        "needs updating; no listings means the filters changed. Until it works the site keeps last week's RA "
        "list, and each daily build tries again. Don't work around a block."),
    "Posh Boston": (
        "posh-snapshot",
        "The site reads posh_snapshot.json, which the Mac refreshes (scripts/snapshot_posh.py, daily at 12:45). "
        "If it's stale the Mac job stopped: check /tmp/wickedbostonevents-posh-snapshot.err, then run "
        "`launchctl kickstart gui/$(id -u)/com.wickedbostonevents.posh-snapshot`."),
    "Country Dance Society (CDS Boston)": ("cds-boston", _DANCE_HINT),
    "NEFFA Thursday Contra": ("neffa-contra", _DANCE_HINT),
    "Boston Swing Central": ("boston-swing-central", _DANCE_HINT),
}


def status(row):
    """'failing', 'ok' or None (no fetch this run, so nothing learned)."""
    if row.get("error") or row.get("fallback_error"):
        return "failing"
    if row.get("cached"):
        return None
    return "ok"


def plan(venues, open_issues):
    """[(action, source, label, detail)] for each watched source; open_issues maps label -> number."""
    rows = {v.get("venue"): v for v in venues}
    actions = []
    for source, (label, hint) in WATCHED.items():
        row = rows.get(source)
        if row is None:
            continue
        st = status(row)
        if st == "failing" and label not in open_issues:
            err = row.get("error") or row.get("fallback_error")
            kept = len(row.get("events") or [])
            actions.append(("open", source, label,
                            f"**{source}** failed in today's build: `{err}`\n\n"
                            f"Showing on the site meanwhile: {kept} events from its last good fetch.\n\n{hint}"))
        elif st == "ok" and label in open_issues:
            actions.append(("close", source, label, f"{source} worked again in today's build."))
    return actions


def plan_listings(venues, open_issues):
    """One issue while any listing contradicts itself (listing_checks.py); closed once none does."""
    odd = listing_checks.problems(venues)
    if odd and LISTINGS_LABEL not in open_issues:
        rows = "".join(f"- **{p['source']}**: [{p['title']}]({p['url']}) ({str(p['date'] or '')[:10]}): {p['problem']}\n" for p in odd[:40])
        return [("open", "Listing check", LISTINGS_LABEL,
                 "These listings contradict themselves. The reader of their source may be misreading its page.\n\n" + rows)]
    if not odd and LISTINGS_LABEL in open_issues:
        return [("close", "Listing check", LISTINGS_LABEL, "No listing contradicts itself in today's build.")]
    return []


def _gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def main(argv=None, gh=_gh, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else "events.json"
    with open(path, encoding="utf-8") as fh:
        venues = json.load(fh).get("venues") or []
    live = bool(env.get("GH_TOKEN"))
    open_issues = {}
    if live:
        for label in [label for label, _ in WATCHED.values()] + [LISTINGS_LABEL]:
            found = json.loads(gh("issue", "list", "--label", label, "--state", "open", "--json", "number") or "[]")
            if found:
                open_issues[label] = found[0]["number"]
    run_url = ""
    if env.get("GITHUB_RUN_ID"):
        run_url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env.get('GITHUB_REPOSITORY')}/actions/runs/{env['GITHUB_RUN_ID']}"
    for action, source, label, detail in plan(venues, open_issues) + plan_listings(venues, open_issues):
        body = detail + (f"\n\nBuild: {run_url}" if run_url else "")
        print(f"{action}: {source} [{label}]")
        if not live:
            continue
        if action == "open":
            try:
                gh("label", "create", label, "--color", "d93f0b", "--description", f"{source}: something to fix")
            except subprocess.CalledProcessError:
                pass  # already exists
            gh("issue", "create", "--label", label, "--title",
               "Listings that contradict themselves" if label == LISTINGS_LABEL else f"{source} scraper is failing",
               "--body", body + "\n\nThis issue closes itself once it is fixed.")
        else:
            gh("issue", "close", str(open_issues[label]), "--comment", body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
