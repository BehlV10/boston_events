---
name: newsletter-email
description: Build the Wicked Boston Events weekday (Mon–Thu) or weekend (Fri–Sun) newsletter email from the site's events, with a weather row, and set it up as a HubSpot draft for the right subscriber list. Use when asked to make, draft or prepare the weekday or weekend email / newsletter.
argument-hint: weekday | weekend [YYYY-MM-DD start date]
---

# Weekday / weekend newsletter email (Boston)

Two emails go out each week, each to its own HubSpot subscription:

| Email | Days | Goes out | Subscription type | Segment (list) |
|---|---|---|---|---|
| weekday | Mon–Thu | Sunday evening | Boston Weekday Picks `4222755005` | Boston Weekday Picks subscribers `11` |
| weekend | Fri–Sun | Thursday afternoon | Boston Weekend Picks `4222755227` | Boston Weekend Picks subscribers `12` |

Both the light and dark sign-up forms on /newsletter/ feed those same subscriptions, so these two
lists are the whole audience. Sender: **Wicked Boston Events** `<admin@wickedbostonevents.com>`,
brand **Wicked Boston Events** (`brandId` 5002168).

The argument says which email (`weekday` or `weekend`); if it's missing, ask. An optional date picks
the first day (a Monday for weekday, a Friday for weekend); without one the script takes the next
upcoming Mon–Thu or Fri–Sun.

## 1. Build the email

Use the newest event data: say how old `events.json` is (`git log -1 --format=%cr -- events.json`) and,
if it's more than a day old, suggest pulling main first. Don't pull or switch branches yourself in the
shared checkout. Then run from the repo root (use `.venv/bin/python` if it exists, otherwise `python3`):

```bash
.venv/bin/python scripts/generate_weekday_reddit_roundup.py            # weekday
.venv/bin/python scripts/generate_weekday_reddit_roundup.py --weekend  # weekend
```

It writes the post to `reddit/<mode>-roundup-<first day>.md` and the email to
`email/<mode>-roundup-<first day>.html` (both folders are git-ignored), and prints the subject, preview
text, size, how many picks were kept, and the **HubSpot audience** line (subscription type and list, taken
from `AUDIENCES` in `scripts/reddit_to_email.py`, which a test pins to the table above). `scripts/reddit_to_email.py` does the email part:

- Picks, links, times, prices and the hand-written notes from `highlights.json` are copied word for
  word; nothing is written by a model. Picks without notes are the first to go if the email is too big.
- A weather row for each day comes from Open-Meteo (free, no key). If the fetch fails the row is left
  out, so check it's there.
- One centered header button, "See all weekend/weekday picks →", links to /highlights/.
- The HTML stays under 20KB so Gmail won't clip it after HubSpot adds its tracking.

The script also lists picks that have no note yet. Offer to write notes for the big ones in
`highlights.json` (one line, factual, from the event page) and rerun before going on.

## 2. Show it to the user

Open the HTML in the browser pane at about 640px wide, screenshot it, and report: subject, preview
text, picks kept (e.g. "43 of 92"), size, and the weather row. Wait for the user to OK it, or make the
changes they ask for and rerun.

## 3. Make the HubSpot draft

Every write below needs the user's OK first: show what will be created, then wait for yes.

1. Find the newest **sent** Boston email to copy (it already has the right template, brand, sender and
   unsubscribe footer): `search_crm_objects` on `MARKETING_EMAIL`, sorted by `hs_createdate` descending,
   and take the latest with "Boston" in `hs_name` and `hs_publish_status` = `PUBLISHED`.
   "Boston Weekend Guide (Nov 27-29, 2026)" (`610012190633`) works if nothing newer turns up.
2. `manage_marketing_email` `CLONE` it, named like `Boston Weekend Guide (Dec 4-6, 2026)` or
   `Boston Weekday Guide (Nov 30-Dec 3, 2026)`. If the result says `CREATION_PENDING`, poll with
   `POLL_EMAIL_CREATION` until you get the `marketingEmailObjectId`.
3. `UPDATE` the copy: `subject` and `previewText` from the script, plus the **subscription type and list
   from the script's "HubSpot audience" line** (`subscriptionTypeId` and `includeListIds: [<list>]`).
   Copies keep the original's audience, so set both every time, whichever email you copied from: a
   weekday email must never go to the weekend list or the reverse. If the line says UNKNOWN, ask the
   user which list it's for before going on.
4. `GET_CONTENT`, then `EDIT_CONTENT`, resending the whole layout unchanged except for the one rich text
   module (`EmailTextModule`, usually `module-0-0-0`), whose `html` becomes the new email file's contents.
   Keep every section, column and module id and all styles, including the footer module.
5. `GET_EMAIL_DETAILS` and check subject, preview and sender, and that `subscriptionTypeId` and
   `includeListIds` **exactly** match the audience line (no other list, nothing in `exclusionListIds`
   you didn't put there). If they don't, `UPDATE` again and recheck; never hand over an email whose
   audience is wrong. Then
   `PREVIEW_CONTENT` and check the text starts with the header, the weather row and the first day.

Also look at the other weekday/weekend emails that are still drafts or scheduled
(`search_crm_objects` on `MARKETING_EMAIL`, `hs_publish_status` not `PUBLISHED`) and `GET_EMAIL_DETAILS`
each one: tell the user about any whose audience doesn't match its name (a scheduled email has to be
cancelled in HubSpot before it can be fixed).

Sending, test sends and scheduling aren't possible through the connector. Give the user the email's
HubSpot link and suggest a test send to themselves, then scheduling it for the time in the table above. When scheduling, HubSpot's review panel shows
"Send to"; it should name the same list as the audience line.
Note any `readinessWarnings` HubSpot returns.
