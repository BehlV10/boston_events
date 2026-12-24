#!/usr/bin/env python3
"""Save the contra, English country and swing calendars that don't answer GitHub's servers to dance_snapshot.json.

    python3 scripts/snapshot_dances.py            # update the file
    python3 scripts/snapshot_dances.py --commit   # ...and commit + push it to main with [skip ci]

Run daily on the Mac by the Posh job (snapshot_posh.py starts it). Four page reads a day. A source that fails keeps its last list and says why; the build raises once a list is a week old
(social_dances.scrape_saved_dances). The file is written when a list changed or is HEARTBEAT_DAYS old.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import social_dances  # noqa: E402

HEARTBEAT_DAYS = 3


def update(old, now, ua, fetchers=None):
    """(new snapshot, whether it is worth writing)."""
    new, write = {}, False
    for name, fetch in (fetchers or social_dances.FETCHERS).items():
        last = old.get(name) or {}
        try:
            events = fetch(ua)
        except Exception as exc:
            print(f"{name}: failed, keeping the last list ({exc})", file=sys.stderr)
            new[name] = {**last, "error": str(exc)[:200]}
            write = write or not last.get("error")
            continue
        stale = not last.get("fetched_at") or now - datetime.fromisoformat(last["fetched_at"]) >= timedelta(days=HEARTBEAT_DAYS)
        new[name] = {"fetched_at": now.isoformat(timespec="seconds"), "events": events}
        write = write or stale or bool(last.get("error")) or events != last.get("events")
        print(f"{name}: {len(events)} dances")
    return new, write


def main():
    commit = "--commit" in sys.argv
    from scrapers import UA_CHROME
    new, write = update(social_dances.load_snapshot(), datetime.now(timezone.utc), UA_CHROME)
    if not write:
        print("no changes")
        return 0
    with open(social_dances.SNAPSHOT, "w", encoding="utf-8") as fh:
        json.dump(new, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    if commit:
        from snapshot_posh import commit_and_push
        commit_and_push("Update dance calendars", "dance_snapshot.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
