# Design guide

How wickedbostonevents.com should look, read and behave, so every page feels like one site. The sister site nycfunevents.com follows the same guide with its own banner.

**Design read:** a local events calendar for people deciding what to do tonight, on a phone, in under a minute. It looks like a printed listings page: strong day headings, plain rows, one color for things you can press.

**Dial:** ENERGY 3 / RHYTHM 4 / MOTION 2 (each out of 10)

When this guide and a request disagree, the request wins, and this file changes with it. The anti-slop list this began from is a checklist, not the boss: where the owner picked something else, the pick stays (see the end of this file).

## The five rules

1. **The event comes first.** Time, name, place and price, in that order, in every list on every page.
2. **One accent on a page.** It means "you can press this": blue on the site, and a guide's own color on that guide. Gold means "our pick" or "saved", and green means "free". No other color carries meaning, except the neighborhood colors on maps.
3. **One heading face.** Barlow Condensed for page titles and day headings; the phone's own font for everything else. A neighborhood's own name is the one exception.
4. **Both themes, always.** A page is not finished until it reads well in light and dark.
5. **Plain words.** Say what the reader gets. No filler, no hype.

## Color

The values live in `design_tokens.py`. Use the names, never a new hex value.

| Name | Dark | Light | For |
|---|---|---|---|
| `--bg` | `#0c0e14` | `#f5f6fa` | Page |
| `--card` | `#151822` | `#ffffff` | Boxes, menus |
| `--card-hover` | `#1c202e` | `#f0f2f8` | A row under the pointer |
| `--fg` | `#eef1f8` | `#161a24` | Text |
| `--muted` | `#8e96a8` | `#5b6475` | Venue, notes, labels |
| `--accent` | `#5d9bff` | `#2563eb` | Links, chosen filters |
| `--on-accent` | `#0c0e14` | `#ffffff` | Text on the accent |
| `--border` | `rgba(255,255,255,0.08)` | `rgba(15,23,42,0.12)` | Lines |
| `--green` | `#4ade80` | `#15803d` | Free |
| `--gold` | `#ffd866` | `#92400e` | Our pick, saved star |

`tests/test_design.py` holds every text color to 4.5:1 or better on the page and on a card, in both themes.

- Each guide has its own color and pattern, listed in `guide_look.py`. See "A guide's own look".
- Text over a photo needs a fade behind it. Look at it in both themes, at phone width.
- Neighborhoods keep a color each, because the maps and combined lists use it to tell areas apart.
- The camps and holiday pages keep their paper background and drawn banner. They are the only pages with their own background.
- The holiday themes may dress up the main page for their day.

## Type

| Use | Face | Size |
|---|---|---|
| Page title | Barlow Condensed 700 | 34 to 48px, by screen width |
| Neighborhood's name, on its page | Fraunces 700, a serif | 34 to 50px, by screen width |
| Neighborhood's name, in My Feed's opening line and lists | Fraunces 700 | 15 to 17px, or 32px as a heading. In an event's row it's the plain font in the neighborhood's color |
| Day heading | Barlow Condensed 700 | 28 to 30px |
| Event name | system, 600 to 700 | 16 to 17px |
| Venue, note, price | system, 400 to 600 | 14 to 15px |
| Smallest text anywhere | system | 12px |

- Sentence case everywhere: "Going on sale soon", not "GOING ON SALE SOON". No wide letter spacing.
- Both font files are served from the site itself. Never load one from another site.

## Layout

- One column of rows for lists. A card is for something that stands alone, like a deal, not for every event.
- The main page opens on our picks: one with a large photo, up to five more with small ones, the rest of the day's best in short rows by kind (36 in all), then "See all 368 events". The heading says "Best bets" when fewer than three are our own picks. A filter or search shows the full list at once.
- This weekend, the next 7 days and short ranges open on one set of picks for all the days: the strongest, whatever their day, each with its day on it. Each day below is one line that opens. No swiping between days: it hides what's there.
- In a full list, a phone screen should show at least three events once the filters are past.
- Titles start at the left edge, where the list starts. The newsletter page is the one exception: it has one job, so it is one centered column, with the sign-up box right under a line on what arrives.
- Spacing steps: 4, 8, 12, 16, 24, 32px. Corners: 8px on controls, 12 to 16px on boxes, round only on pills.
- Lines and space separate things. Shadows are only for what floats above the page, like a menu or a sheet.

## A guide's own look

A guide should feel like its subject before you read a word. Comedy is a club's brick wall, Jazz is piano keys, Theater is a curtain, Kids is a row of ducklings, Boston is the Zakim Bridge, Cambridge is the Longfellow Bridge and Somerville is a street of triple-deckers.

- **What changes:** the color you press, and a drawn pattern behind the title.
- **What stays the same:** the rows, the type, the spacing and where everything is.
- **Both themes:** each pattern has a light and a dark version. A guide is never dark in light mode.
- **Reading comes first:** `tests/test_guide_look.py` holds the words to 4.5:1 on every shade of a pattern, and the color to 4.5:1 as text and behind a button's words.
- **Strong colors** go only on an edge along the top, like paper flags or a stall's awning, where no words sit.
- **A new guide** needs one line in `LOOKS`. Draw something people know from the subject, not a random shape.
- Camps and the holiday page have their own drawn banners. Exhibitions leads with real artwork.

## Parts

| Part | Where it is made | Notes |
|---|---|---|
| Event row on the main page | `clean_layout.py` (look), `template.py` (markup) | Star, time, name, venue, tags |
| Event row on a guide | `card_html()` in `comedy_hub.py` and its twin `cardHtml()` in `COMEDY_JS` | Change both together: the first rows are built ahead, the rest in the browser |
| Price on a guide row | `price_label()` in `comedy_hub.py` | On a computer it ends the venue's line: "Free" or "From $25". On a phone it is on the button. Left out when it isn't known |
| Ticket button on a guide row | `button_html()` in `comedy_hub.py`, `.ch-cta` | Solid "Get Tickets" on a computer. On a phone it is on the right with the price: "Tickets · $25+", where the plus says it is the lowest price. A free event's button is solid green and says "Free", and never says tickets. "Sold out" is plain words. No arrow |
| Venue on a guide row | `.ch-venue-btn` | On a computer it filters the list, and Venue info opens the page. On a phone the name opens the venue's page, on one line: a long one is cut with an ellipsis, so rows line up |
| Photo on a guide row | `.ch-thumb` | Small, on the right on a computer and under the time on a phone. No photo, no box, and the names still line up |
| Our pick | `.ch-tag.pick` | Gold words beside the name, no pill |
| Star | `star_html()` in `comedy_hub.py` | Right after the name, on its last line, in guides and on My Feed on a phone. On a computer My Feed has it at the end of a row |
| Filters | chips for quick choices, one sheet on a phone | A chosen filter is filled in, not only outlined |
| Venue names in filters | `source_label()` in `template.py` | Visitors never see our own notes, like "(own calendar)". Sources with nothing coming up are left out |
| Icons | `line_icons.py` | Line drawings in the text color. The sun and moon on the light and dark button are the only emoji on a button, and it has a name for screen readers |
| Top bar and themes | `hub_theme.py`, `light_theme.py` | |
| Sign-up box | `newsletter.py` | One box, one line on what arrives and how often |

## States

Every control needs all of these: normal, hover, keyboard focus (a 2px outline you can see), pressed or chosen, and disabled. Every list needs an empty state that says what to change. A picture that fails to load leaves the row or card as if there had been none: no drawn stand-in.

Controls are at least 44px tall on a phone. Nothing moves by itself, apart from a loading sign.

## Words

- Buttons say what happens: "Sign up", "Tickets", "See all 42 shows".
- No long dashes. Use a comma, a colon or a new sentence.
- No arrows after a link. Arrows are for direction: next week, previous day.
- Any number on a page comes from the data on the day it was built.
- Say "our pick", not "editor's pick": there is no editor.

## Choices already made by the owner

Don't change these as a tidy-up. Ask first.

- The banner is the owner's own skyline picture.
- Both main pages show our picks first, with photos, and the full list behind one button.
- Both main pages open on Today, with last night's late events behind one line.
- The new My Feed layout: star at the end of the row on a computer, after the event name on a phone.
- My Feed opens with a sentence about today, has one photo a day (the top pick's) and plain lines for the rest. Interests are underlined words, not pills, and Add places is the one solid button.
- Following a genre stays hidden from visitors for now.
- Fitness classes stay off the main page.
- The blue Following button beside Neighborhoods.
- Guide rows keep a photo and a clear Get Tickets button.
- The newsletter page is centered, with a lobster above the headline, standing still. The sign-up form opens with one too.
- The sun and moon emoji on the light and dark button.
- Each guide has its own look.
- A neighborhood's name is in a serif.
- No drawn stand-in for a missing photo.
- On a phone, a guide's ticket button is on the right with the price in it, the star is right after the name, and the photo stays.
- Guide rows have no description. It is in the event's details, and the search still reads it.

## Rules from the list we don't follow, on purpose

| The rule | What we do | Why |
|---|---|---|
| No emoji as icons (R-04) | Sun and moon on the theme button, the lobster on the newsletter page | The owner's picks: friendlier, and everyone knows them. Both are hidden from screen readers, and the button has a name |
| One accent across the site (R-01, R-29) | A color per guide | Guides that all look the same are forgettable. One accent on any one page still holds |
| One type family (R-06, R-20) | A serif for a neighborhood's name | It gives those pages a sense of place. Small text stays in the plain font |
| No decoration that isn't information (R-13) | A drawn pattern behind each guide's title | It says which guide this is at a glance. No glow, nothing moves, and it is tested for contrast |
| No colored side stripe | The stripe beside each category on the main page | Part of the layout the owner picked |

## Check it

```
python3 server.py export html index.html   # build the site
python3 scripts/design_check.py            # check the key pages against this guide
python3 -m unittest tests.test_design      # colors, fonts and text sizes
```

`design_check.py` reads the built pages and lists what breaks a rule. It can't see a page, so also look at it on a phone and a computer, in both themes, before it goes live.

## Where the ideas came from

Ideas only. No artwork, logos or wording was taken.

- **The Skint:** time first, bold name, then the place and the price stated plainly. The model for the rows.
- **[Baymard on list items](https://baymard.com/research-articles/list-item-design-ecommerce):** show the same facts in the same place for every item, and keep sellers' own wording out of the list.
- **[Baymard on filters](https://baymard.com/research-articles/how-to-design-applied-filters):** say which filters are on, by name, and let people take one off with one tap.
- **[A student critique of DICE](https://ixd.prattsi.org/2025/02/design-critique-dice/):** one bright color, kept for the action. Don't bury the venue.
- **[The New Yorker's About Town](https://www.designrush.com/best-designs/websites/the-new-yorker-about-town):** neutral page, one accent, one brand typeface.
- **[Harvard's guidance on grouping events](https://designsystem.harvardsites.harvard.edu/group-events-topic-or-audience-discoverability):** short groups with a link to the rest.
- **[Resident Advisor's redesign](https://ra.co/news/74129):** take decoration away until the listings are the design.

The rules were checked with the [anti-slop](https://github.com/miqdadbadjuber/anti-slop) audit list.
