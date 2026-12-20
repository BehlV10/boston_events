---
name: add-source
description: Add a website, venue calendar, Meetup group or Eventbrite organizer as a source for wickedbostonevents.com, and open a pull request. Use when asked to add, follow or scrape a site or group, or to "add it as a source". Uses no Gemini quota.
argument-hint: <website or group URL> [venue name] [category]
---

# Add a source (Boston)

The goal is the smallest change that makes the site read the source on every run, as a pull request
the owner merges. Try the cheap routes in this order and stop at the first that works.

## 1. Already a source?

Search for the domain or slug in `scrapers.py`, `discovered_sources.json`, `meetup_groups.json`,
`eventbrite_organizers.json` and `partiful_sources.json`. If it's there, say so and stop.

## 2. A list file, no code

| The link is | Add a row to | Row |
|---|---|---|
| `meetup.com/<slug>` | `meetup_groups.json` → `groups` | `{"slug": "<slug>", "category": "<category>"}` |
| `eventbrite.com/o/<name>-<id>` | `eventbrite_organizers.json` | follow the shape of the rows already there |

Categories in use: `art`, `books`, `community`, `dance`, `film`, `food`, `gaming`, `music`, `outdoors`,
`sports`, `tech`. Pick the closest one.

## 3. A generic scraper finds its events

```bash
python scripts/probe_source.py --payload '{"website": "<url>", "venue": "<name>", "category": "<category>"}' --out /tmp/probe.json
```

If it prints `found=true`, check the sample events in `/tmp/probe.json` (real, upcoming, in the Boston
area), then add it:

```bash
python scripts/probe_source.py --apply /tmp/probe.json   # adds a row to discovered_sources.json
```

If it prints `found=false`, read `tried` in `/tmp/probe.json`. A Squarespace, Wix, WordPress (The
Events Calendar), Bandzoogle or Withfriends site may only need the right URL or `kwargs` in a
`discovered_sources.json` row (see the comment above `GENERIC_SCRAPERS` in `scrapers.py`). Try that
before writing code.

## 4. A custom reader (last resort)

Write a small `scrape_<venue>(url, ua)` in `scrapers.py` next to a similar one: prefer the site's JSON
feed or JSON-LD over HTML, return the usual event dicts (`name`, ISO `date` with offset, `url`,
`venue`, `price`, `address` when known), and add one row to `_ALL_VENUES`. Add a test in
`tests/test_scrapers.py` with a small saved copy of the page in `tests/fixtures/`.

## 5. Test and open the pull request

```bash
python -m unittest tests.test_scrapers tests.test_meetup_groups -v   # plus any test you added
```

Then commit on a `source/<slug>` branch and open a pull request titled "Add <name> as a source", with
the URL, what it found (how many upcoming events, the next three) and which route you used. Don't merge
it: the owner merges, and the next daily run reads the new source.

Don't add a site whose events aren't public and in person in Greater Boston, a ticket reseller, or a
page behind a sign-in.
