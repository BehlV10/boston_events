---
trigger: always_on
---

# Always use pull requests (never push or merge straight to main)

Keep this file in step between `boston_events` and `nyc_events`.

- **Never push commits directly to `main`**, and never auto-merge a PR into it, in `nyc_events`, `boston_events` or `event_roundups` when making code, scraper, config or source changes.
- Create a descriptive branch off `origin/main`, commit and push that branch, and open a pull request (`gh pr create`) for the user to review and merge.
- The only exceptions are scripts that push their own data to `main`. Let them run as they are; don't push by hand in their place:
  - `generate_roundup.py` in `event_roundups`: a site's `highlights.json` (see `roundups.md`), and the posts it writes in its own repo.
  - `scripts/home_reader.py`, `scripts/snapshot_posh.py` and `scripts/launchd/when_online.py`: listings that have to be read from the Mac.
  - The GitHub Actions workflows.
