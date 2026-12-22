#!/usr/bin/env python3
"""Ask TMDB for the film titles still without a poster and print what it would use, for a person to check.

Reads film_posters.json, changes nothing, and never prints the token. Exit 1 when TMDB refuses the token."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import film_posters as fp  # noqa: E402


def main(limit=400):
    if not fp.tmdb_token():
        print("TMDB_READ_TOKEN is not set")
        return 0
    token = fp.tmdb_token()
    kind = "a 32-character API key" if fp._tmdb_auth(token)[0] else \
        "a read access token" if token.count(".") == 2 and token.startswith("ey") else "neither a TMDB API key nor a read access token"
    print(f"The secret looks like {kind}")
    misses = [k for k, v in sorted(fp._load().items()) if not v.get("url")][:limit]
    found = 0
    for k in misses:
        title, _, year = k.partition("|")
        try:
            film = fp._tmdb_lookup(f"{title} ({year})" if year else title)
        except fp.RateLimited as e:
            print(e)
            return 1
        if film and film.get("poster_path"):
            found += 1
            print(f"{k}  ->  {film.get('title')} ({(film.get('release_date') or '')[:4]}), {film.get('vote_count')} votes")
        time.sleep(0.05)
    print(f"TMDB has a clear match for {found} of {len(misses)} titles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
