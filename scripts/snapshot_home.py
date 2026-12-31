#!/usr/bin/env python3
"""Copy the calendars that refuse GitHub's servers (scrapers.HOME_READ_NAMES) into home_snapshot.json, from a home connection.

The scrape reads the committed copy while it is under a week old (scrapers.home_copy). nyc_events'
scripts/home_job.py runs this every day on the Mac, with the site's Python:

    ~/sites-ops/.venv/bin/python scripts/snapshot_home.py            # read them all, write home_snapshot.json
    ~/sites-ops/.venv/bin/python scripts/snapshot_home.py --due      # only the copies 3 days old or missing
    ~/sites-ops/.venv/bin/python scripts/snapshot_home.py --commit   # ...and push it to main [skip ci]

How it reads (pace, turns, robots.txt, refusals) is in home_reader.py.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import home_lock  # noqa: E402
import home_reader  # noqa: E402
import scrapers  # noqa: E402


def all_sources():
    by_name = {v["name"]: v for v in scrapers.VENUES}
    return {name: (by_name[name]["url"], lambda url, ua, v=by_name[name]: v["scraper"](url, v["ua"], **(v.get("kwargs") or {})))
            for name in scrapers.HOME_READ_NAMES if name in by_name}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--due", action="store_true", help="only the copies that are 3 days old or missing")
    ap.add_argument("--commit", action="store_true", help="commit and push the copy to main")
    args = ap.parse_args()
    return home_reader.run(scrapers.HOME_SNAPSHOT_FILE, all_sources(), scrapers, home_lock.site_lock,
                           keep_days=60, due_only=args.due, commit=args.commit)


if __name__ == "__main__":
    sys.exit(main())
