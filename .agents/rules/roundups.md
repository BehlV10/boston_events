---
trigger: always_on
---

# Reddit roundups: keep /highlights/ in sync

The Wicked Boston Events Reddit roundups and their emails are made in `~/Documents/event_roundups/` (outside this repo),
not here. When asked to make, edit or post a roundup:

- **Make posts with the script, from any folder:**
  `python3 ~/Documents/event_roundups/generate_roundup.py --city boston --edition <weekday|weekend> [YYYY-MM-DD]`
  (date = the first day the post covers; `~/Documents/event_roundups/README.md` has the rest).
  Don't write a post by hand into a new file. File names stay `boston_<edition>_<YYYY-MM-DD>.md`, and posts
  keep the script's format: `## 📅 FRIDAY, DEC 4` day headings, `## 🎄 ALL WEEKEND` section,
  `* **[Title](url)** @ Venue · ...` pick lines, `## ❌ Canceled or sold out` last.
- **Every pick must reach wickedbostonevents.com/highlights/.** After writing a post the script copies its picks into
  this repo's `highlights.json` and pushes that to `main` itself. Check the "Syncing ... highlights.json"
  block in its output: it should end with "Pushed highlights.json to main" or "already has every pick".
  If it says "Highlights sync FAILED", re-run the sync, and tell the user if it fails again.
- **Check tickets and places before a post goes out:** run `python3 ~/Documents/event_roundups/check_links.py --fix <post file>`
  on the day it is posted, open what it lists in a browser, look up any address it doubts, and replace sold-out picks with
  checked events from the site. Sold-out and canceled picks go last, under `## ❌ Canceled or sold out`. The steps are in
  `~/Documents/event_roundups/AGENTS.md`.
- **After editing a post by hand** (a link, a swapped or added pick), re-sync before finishing:
  `python3 ~/Documents/event_roundups/generate_roundup.py --city boston --edition <edition> <YYYY-MM-DD> --sync-only`
- Tell the user which picks the sync lists as "not found" (they aren't in the site's calendar, so they
  can't be on /highlights/). Don't pass `--no-sync` unless asked, and don't hand-edit `highlights.json` or
  push it for a roundup: the sync does that (it uses its own temporary checkout, not this one).
