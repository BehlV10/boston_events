#!/usr/bin/env python3
"""Count how many published Boston roundup posts picked something at each venue -> roundup_venues.json,
which event_rank.py reads: a place the posts keep choosing is a better bet than one they never have.

    python3 scripts/roundup_venues.py ../event_roundups            # every Boston post
    python3 scripts/roundup_venues.py ../event_roundups --before 2026-12-14   # to test against later posts

Rerun now and then (the counts only drift slowly). Daily, weekly, Cambridge and Somerville posts count alike."""
import argparse
import glob
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
from event_rank import venue_key  # noqa: E402

_PICK = re.compile(r"^\s*[*-] \*\*\[.+?\]\(\S+?\)\*\* @ (.+?)(?: · | — |$)", re.M)


def count(posts):
    out = {}
    for path in posts:
        with open(path, encoding="utf-8") as f:
            for v in {venue_key(v) for v in _PICK.findall(f.read())}:
                if v:
                    out[v] = out.get(v, 0) + 1
    return out


def boston_posts(roundups, before="9999"):
    """The Boston posts in an event_roundups checkout (dated boston_*.md files, not the prompts)."""
    return [f for f in sorted(glob.glob(os.path.join(roundups, "boston_*.md")))
            if (m := re.search(r"\d{4}-\d{2}-\d{2}", os.path.basename(f))) and m[0] < before]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("roundups")
    p.add_argument("--before", default="9999")
    p.add_argument("--out", default=os.path.join(BASE_DIR, "roundup_venues.json"))
    a = p.parse_args()
    files = boston_posts(a.roundups, a.before)
    counts = count(files)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(counts.items())), f, ensure_ascii=False, indent=0)
    print(f"{len(files)} posts, {len(counts)} venues; top: "
          + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:12]))
