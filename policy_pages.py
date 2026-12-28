"""/privacy/, /terms/ and /support/: the policy and help pages, plus the AI-assistant connector docs.

The ChatGPT and Claude app directories need a privacy policy, terms of use and a support page with a
contact address, and the support page doubles as the connector's documentation. The same file runs on
NYC Fun Events and Wicked Boston Events; only the settings block differs. Keep what the policy says
in step with what the sites actually do (see "What we collect") when adding a form or outside service.
"""
import os
from html import escape

# --- Settings (the only part that differs between the NYC and Boston copies) ---
SITE_NAME = "Wicked Boston Events"
LOGO_HTML = "<span>Wicked</span> Boston Events"
SITE_URL = "https://www.wickedbostonevents.com"
CONTACT_EMAIL = "hello@wickedbostonevents.com"   # Cloudflare Email Routing forwards it to the owner
AREA = "Boston, Cambridge, Somerville and nearby"
MCP_URL = "https://mcp.nycfunevents.com/mcp"
CITY_PARAM = "boston"
EXAMPLE_PROMPTS = (
    "What's happening in Cambridge on Saturday?",
    "Any free live music in Somerville tonight?",
    "Find family events near Jamaica Plain this weekend.",
)
FLYER_UPLOAD = True   # Boston's submission form can read a flyer image with Google's Gemini API
SCHEDULE_LINKS = True   # Boston makes a short link for a shared My Schedule and stores it (schedule-worker/)
SAVED_LISTS = True   # the places people follow and the events they star are saved under a private link (list-worker/, follow_pages.py)
SUBMISSION_LIMITS = False   # NYC's submission worker counts submissions per IP address for 48 hours
# --- End of settings ---

EFFECTIVE_DATE = "December 28, 2026"
PAGES = ("privacy", "terms", "support")

_CSS = """
  :root { --bg:#0f1115; --card:#171a21; --text:#e8eaf0; --muted:#a3a9b8; --accent:#5d9bff; --line:#2a2f3a; }
  @media (prefers-color-scheme: light) { :root:not([data-theme="dark"]) { --bg:#f5f6fa; --card:#fff; --text:#1d2129; --muted:#5b6270; --accent:#2563eb; --line:#dfe3ec; } }
  :root[data-theme="light"] { --bg:#f5f6fa; --card:#fff; --text:#1d2129; --muted:#5b6270; --accent:#2563eb; --line:#dfe3ec; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:16px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  header { display:flex; align-items:center; gap:16px; padding:14px 18px; border-bottom:1px solid var(--line); }
  .logo { color:var(--text); font-weight:800; font-size:1.15rem; text-decoration:none; }
  .logo span { color:var(--accent); }
  header nav a { color:var(--muted); text-decoration:none; margin-right:14px; font-size:.95rem; }
  header nav a[aria-current] { color:var(--text); font-weight:600; }
  main { max-width:760px; margin:0 auto; padding:20px 18px 48px; }
  h1 { font-size:2rem; line-height:1.2; margin:16px 0 4px; }
  h2 { font-size:1.2rem; margin:28px 0 6px; }
  .updated { color:var(--muted); font-size:.9rem; margin:0 0 18px; }
  a { color:var(--accent); }
  code { background:var(--card); border:1px solid var(--line); border-radius:6px; padding:1px 6px; font-size:.92em; word-break:break-all; }
  li { margin:4px 0; }
  footer { text-align:center; color:var(--muted); font-size:.88rem; padding:20px; border-top:1px solid var(--line); }
  footer a { color:var(--accent); text-decoration:none; }
"""


def _mail():
    return f'<a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>'


def _privacy_main():
    flyer = ""
    if FLYER_UPLOAD:
        flyer = """
  <li><strong>Flyer uploads.</strong> If you upload a flyer to fill in the submission form, the image is sent to
  Google's Gemini API to read the event details, and the details come back to your browser for you to check. We
  don't keep the image. To limit abuse we count uploads per IP address for 48 hours, and keep a log with a scrambled
  (hashed) form of the IP address for 30 days.</li>"""
    schedule = """ The exception is sharing: if you make a share link for My Schedule, the events in it
  and the name you type are stored with our host so the link works for the people you send it to. We delete them
  a day after the last event.""" if SCHEDULE_LINKS else ""
    settings = f"""
  <li><strong>Settings on your device.</strong> Your theme, saved categories and venues, starred events
  (My Schedule) and any events you add are kept in your browser's local storage. They stay on your device and
  aren't sent to us. Clearing the site's data in your browser removes them.{schedule}</li>"""
    if SAVED_LISTS:
        settings = """
  <li><strong>Settings on your device.</strong> Your theme, category and venue filters, the interests you pick on your My Feed page
  and any events you add are kept in your browser's local storage and aren't sent to us. Clearing the site's data in your browser removes them.</li>
  <li><strong>Your saved list.</strong> When you follow a venue, neighborhood or group, hide a venue, or star an event, we save that
  list online so you don't lose it: what you follow or hid, the kinds of events you picked at a venue, each starred event's name, time, venue and link, and the list's name if you give it one. It isn't linked to
  your name, email address or IP address, and we don't use it for anything except showing it back to you. It has a private
  link, and anyone who has that link can see and change the list, so keep it to yourself. We store a scrambled form of the
  link's key, not the key. A second link is for sharing: it shows only what you follow and the list's name. To limit abuse we check
  your IP address for a moment and don't store it. To bring your list back if your browser forgets it, we set two cookies
  the first time you save something. They hold your list's key and a note that there is one, last up to 400 days,
  and are used for nothing else.
  On your <a href="../feed/">My Feed</a> page you can delete your list, or keep it in your browser only.</li>"""
        if SCHEDULE_LINKS:
            settings += """
  <li><strong>Shared schedules.</strong> If you make a share link for My Schedule, the events in it and the name you type are
  stored with our host so the link works for the people you send it to. We delete them a day after the last event.</li>"""
    cookies = ("No accounts, ads or tracking cookies.</strong> We don't build a profile of you or follow you\n  to other sites. The only cookies the calendar sets are for a list you save, described below."
               if SAVED_LISTS else "No accounts, ads or cookies on the calendar.</strong> We don't build a profile of you or follow you\n  to other sites.")
    limits = """ To stop spam we count submissions per IP address and delete the count
  after 48 hours.""" if SUBMISSION_LIMITS else ""
    return f"""
  <h1>Privacy Policy</h1>
  <p class="updated">Effective {EFFECTIVE_DATE}</p>
  <p>{SITE_NAME} is an independent, ad-free calendar of events in {AREA}. You can use the site without an account,
  and we try to collect as little as possible. This policy covers the website, the weekly email and the
  AI-assistant connector at <code>{MCP_URL}</code>.</p>

  <h2>What we collect</h2>
  <ul>
  <li><strong>{cookies}</li>
  <li><strong>Visit counts.</strong> We count visits in three ways, and none of them sets a cookie. Each page
  load adds one to a daily total of page views, with the kind of site you came from (such as Reddit or Google) and
  whether you're on a phone or a computer. Cloudflare Web Analytics, a small script our host adds to the pages, reports page views, the page or site you came from,
  country, browser, device type and how fast the page loaded. We also count visits from our host's standard server
  logs (pages requested and device type). Those logs include IP addresses, which we use only to count visitors once
  and don't copy or keep ourselves.</li>
  <li><strong>Click counts.</strong> When you open an event's details or follow a link to its organizer or ticket
  site, we add one to that day's total for the event, the page you were on and the site the link goes to. Only the
  totals are kept: no cookies, no IDs, no IP addresses and nothing that links one click to another. Your IP address
  is checked for a moment to block spam and isn't stored.</li>{settings}
  <li><strong>The weekly email.</strong> If you sign up on our newsletter page, your email address and the
  subscriptions you pick are stored by HubSpot, our email provider, and used only for that email. HubSpot records
  which emails you open and which links in them you click, so we can see what readers like. Every email has an
  unsubscribe link. HubSpot's form loads only on the sign-up page, or when you press the weekly email button on another page, and may set its own cookies there.</li>
  <li><strong>Event and venue submissions.</strong> If you submit an event or suggest a venue, the details you
  type (title, venue, address, date, time, price, link, description) are published on the site. We don't ask for
  your name or email address.{limits}{" Submissions go through a Cloudflare Worker and a GitHub Actions workflow that adds them to the calendar." if FLYER_UPLOAD else ""}</li>{flyer}
  <li><strong>Upvotes.</strong> Upvote counts are stored as totals per event, not tied to you.</li>
  <li><strong>The AI-assistant connector.</strong> When you use {SITE_NAME} from an assistant such as Claude or
  ChatGPT, the assistant sends us the search you asked for: dates, an area or neighborhood, a category, price
  limits, keywords, and, only if you ask for events near you, an approximate location. We use it to answer that
  request and don't store it or link it to you. We do keep a daily count of how many times each connector tool
  was used and for which city, with nothing else: no search words, locations, IP addresses or anything that
  identifies you or your assistant. The connector doesn't see your chats, your account or your files,
  and its answers contain only public event listings.</li>
  </ul>

  <h2>Services that handle data for us</h2>
  <ul>
  <li><strong>Cloudflare</strong> hosts the site and the connector. Like any web host it processes your IP address
  and browser details to deliver pages and block abuse. Its logs keep request details for up to about a month, and
  it runs the Web Analytics script described above. See <a href="https://www.cloudflare.com/privacypolicy/" rel="noopener">Cloudflare's privacy policy</a>.</li>
  <li><strong>Map tiles and the map library</strong> load from OpenStreetMap's tile servers and unpkg.com when you
  open the map, so those services see your IP address.</li>
  <li><strong>Event pictures</strong> often load straight from the venue's, organizer's or ticket site's servers, so
  those servers see your IP address.</li>
  <li><strong>Apple</strong> supplies the 30-second song previews in a music event's details. When you open one, your
  browser asks Apple for a song by the artist named in the event's title and loads the cover picture from Apple, and the song when
  you press play, so Apple sees that name and your IP address (see <a href="https://www.apple.com/legal/privacy/" rel="noopener">Apple's privacy policy</a>).</li>
  <li><strong>HubSpot</strong> stores newsletter sign-ups (see <a href="https://legal.hubspot.com/privacy-policy" rel="noopener">HubSpot's privacy policy</a>).</li>
  {"<li><strong>Google</strong> reads uploaded flyers through the Gemini API (see <a href=\"https://policies.google.com/privacy\" rel=\"noopener\">Google's privacy policy</a>).</li>" if FLYER_UPLOAD else ""}
  </ul>
  <p>We don't sell or rent personal information, and we don't share it with anyone except these providers, or when
  the law requires it.</p>

  <h2>How long we keep it</h2>
  <ul>
  <li>Newsletter addresses: until you unsubscribe or ask us to delete yours.</li>
  <li>Published submissions: while the event is listed; ask us and we'll remove one.</li>
  {"<li>Saved lists: until you delete yours, or a year after it was last opened. Starred events come off a day after they start.</li>" if SAVED_LISTS else ""}
  <li>Server logs: up to about a month, under Cloudflare's log retention. Our own visit and click counts are daily totals
  with nothing about you in them.</li>
  {"<li>Flyer abuse limits: 48 hours for upload counts and 30 days for the hashed log.</li>" if FLYER_UPLOAD else ""}
  </ul>

  <h2>Your choices</h2>
  <p>You can unsubscribe from the email at any time, clear the site's data in your browser, and ask us to see,
  correct or delete anything we hold about you by writing to {_mail()}. We'll reply within 30 days.</p>

  <h2>Children</h2>
  <p>The site is a general-audience events calendar and isn't directed at children under 13. We don't knowingly
  collect personal information from them; if you think a child has signed up for the email, write to us and we'll
  delete it.</p>

  <h2>Links to other sites</h2>
  <p>Event listings link to venues, organizers and ticket sites. Their privacy policies apply once you leave
  {SITE_NAME}.</p>

  <h2>Changes</h2>
  <p>If this policy changes we'll update it here and change the date at the top.</p>

  <h2>Contact</h2>
  <p>Questions about privacy: {_mail()}.</p>
"""


def _terms_main():
    return f"""
  <h1>Terms of Use</h1>
  <p class="updated">Effective {EFFECTIVE_DATE}</p>
  <p>By using {SITE_NAME} (the website, the weekly email, the feeds and the AI-assistant connector) you agree to
  these terms.</p>

  <h2>What the site is</h2>
  <p>{SITE_NAME} is a free, independent calendar of events in {AREA}. Listings are gathered from the public
  calendars of venues, organizers and community sources, and from events people submit. We don't sell tickets,
  aren't affiliated with the venues we list, and don't get paid to list events.</p>

  <h2>Check before you go</h2>
  <p>Dates, times, prices and availability come from other people's calendars and can change or be wrong. Always
  confirm with the venue or ticket seller before you go or buy. The service is provided "as is", without warranties
  of any kind, and we aren't responsible for events, venues or third-party sites we link to.</p>

  <h2>Submissions</h2>
  <p>If you submit an event or venue, you confirm the details are accurate and that you're allowed to share them,
  and you let us publish, edit and remove them. Don't submit spam, ads, private events or anything illegal or
  harmful. We may decline or remove any submission.</p>

  <h2>Using our listings, feeds and connector</h2>
  <p>You're welcome to browse the site, subscribe to the RSS and iCal feeds, and ask an AI assistant about events
  (through our connector or by having it read a page for you), as long as you link back to the event or to
  {SITE_NAME}.</p>
  <p>Without our written permission you may not scrape, crawl or bulk-download the site, or copy its listings
  into another events site, app, newsletter, database or dataset, whether for sale or for free. That includes
  automated tools that read the listings from our pages. The selection, arrangement and editing of the listings
  is our work; our pages contain marked entries that let us recognize copies, and we will ask hosts and app
  stores to take copied listings down. Search engines may index the site as usual. If you'd like to use the
  data, write to {_mail()}.</p>
  <p>Event descriptions and images belong to their owners. Some film posters come from
  <a href="https://www.themoviedb.org/" rel="noopener">TMDB</a>: this product uses the TMDB API but is not endorsed or certified by TMDB.
  Apple and Apple Music are trademarks of Apple Inc., registered in the U.S. and other countries.</p>

  <h2>Liability</h2>
  <p>To the extent the law allows, {SITE_NAME} and its operator aren't liable for any loss or damage arising from
  your use of the service or reliance on a listing.</p>

  <h2>Changes</h2>
  <p>We may change these terms or the service at any time. If the terms change we'll update this page and the date
  at the top.</p>

  <h2>Contact</h2>
  <p>{_mail()}</p>
"""


def _support_main():
    prompts = "".join(f"<li>{escape(p)}</li>" for p in EXAMPLE_PROMPTS)
    return f"""
  <h1>Help &amp; Contact</h1>
  <p class="updated">Write to {_mail()} with any question, correction or request. We usually reply within a few
  days.</p>

  <h2>Fix or remove a listing</h2>
  <p>Spotted a wrong time, a canceled event, or your own event listed in a way you don't want? Email us the event's
  link and what's wrong, and we'll fix or remove it. Most listings come from venues' own calendars, so a fix there
  also reaches us on the next update.</p>

  <h2>Add an event</h2>
  <p>Use <strong>Add an event</strong> on the <a href="../">calendar</a>, or email us the details.</p>

  <h2>The weekly email</h2>
  <p>Sign up on the <a href="../newsletter/">newsletter page</a>. Every email has an unsubscribe link.</p>

  <h2 id="assistant">Use {SITE_NAME} in Claude or ChatGPT</h2>
  <p>Our connector lets AI assistants search the same listings you see here. It's free, read-only and needs no
  sign-in.</p>
  <p><strong>Server URL:</strong> <code>{MCP_URL}</code> (MCP, Streamable HTTP)</p>
  <ul>
  <li><strong>Claude:</strong> Settings → Connectors → Add custom connector, then paste the URL.</li>
  <li><strong>ChatGPT:</strong> add it from the ChatGPT app directory once it's listed, or add the URL as a
  custom app under Settings → Apps.</li>
  <li><strong>Other MCP clients</strong> (Cursor, VS Code and others): add the URL as a remote MCP server.</li>
  </ul>
  <p>Try asking:</p>
  <ul>{prompts}</ul>
  <p>What it can do, all read-only:</p>
  <ul>
  <li><strong>Search events</strong> by date (today, tonight, this weekend, a date), area, neighborhood, category,
  free or a maximum price, start time and keywords.</li>
  <li><strong>Events near a place</strong>: nearest first, from a neighborhood or venue name or a location.</li>
  <li><strong>Get event</strong>: one full listing.</li>
  <li><strong>List categories</strong> and <strong>list areas</strong> with event counts for the next three weeks.</li>
  </ul>
  <p>Each answer includes the link to the event's own page. Listings cover the next two weeks and refresh at least
  twice a day. The same server covers both <a href="https://nycfunevents.com">NYC Fun Events</a> (city
  <code>nyc</code>) and <a href="https://www.wickedbostonevents.com">Wicked Boston Events</a> (city
  <code>boston</code>). See the <a href="../privacy/">privacy policy</a> for what the connector receives.</p>
"""


_TITLES = {
    "privacy": ("Privacy Policy", "How {site} handles your information: no accounts or ads, and only anonymous counts."),
    "terms": ("Terms of Use", "The terms for using {site}, its feeds and its AI-assistant connector."),
    "support": ("Help & Contact", "Contact {site}, fix a listing, and use the events connector in Claude or ChatGPT."),
}


# The shared header (hub_theme.TOGGLE_CSS) reads the hub pages' colour names.
def _shared_header_css():
    import hub_theme
    return (":root { --fg:var(--text); --border:var(--line); }"
            "body > header .hub-nav > a { margin-right:0; }" + hub_theme.TOGGLE_CSS)


_SHARED_HEADER_CSS = ""


def render_policy_page(page, site_url=None, nav_html=None):
    """nav_html: the site's shared header bar (template._main_hub_nav with the theme toggle); without it
    the page shows its own Privacy · Terms · Help links."""
    site_url = (site_url or SITE_URL).rstrip("/")
    title, desc = _TITLES[page]
    desc = desc.format(site=SITE_NAME)
    global _SHARED_HEADER_CSS
    if nav_html and not _SHARED_HEADER_CSS:
        _SHARED_HEADER_CSS = _shared_header_css()
    main = {"privacy": _privacy_main, "terms": _terms_main, "support": _support_main}[page]()
    nav = " ".join(
        f'<a href="../{p}/"{" aria-current=\"page\"" if p == page else ""}>{escape(_TITLES[p][0])}</a>' for p in PAGES)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · {escape(SITE_NAME)}</title>
<meta name="description" content="{escape(desc)}">
<link rel="canonical" href="{site_url}/{page}/">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<script>try{{var t=localStorage.getItem('{CITY_PARAM}_events_theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}</script>
<style>{_CSS}{_SHARED_HEADER_CSS + __import__("hub_theme").SITE_CSS if nav_html else ""}</style>
{__import__("hub_theme").THEME_HEAD_JS if nav_html else ""}
</head>
<body>
<header>
  <a class="logo" href="../">{LOGO_HTML}</a>
  {nav_html or f"<nav>{nav}</nav>"}
</header>
<main>{main}</main>
<footer><a href="../">{escape(SITE_NAME)}</a> · <a href="../privacy/">Privacy</a> · <a href="../terms/">Terms</a> · <a href="../support/">Help &amp; contact</a> · {_mail()}</footer>
{__import__("hub_theme").THEME_TOGGLE_JS if nav_html else ""}
</body>
</html>
"""


def footer_links_html(prefix=""):
    """The small Privacy · Terms · Help line for page footers."""
    return (f'<a href="{prefix}privacy/">Privacy</a> · <a href="{prefix}terms/">Terms</a> · '
            f'<a href="{prefix}support/">Help &amp; contact</a>')


def write_policy_pages(base_dir, site_url=None, nav_for=None):
    """nav_for(page) -> the shared header bar's HTML, so these pages match every other subpage."""
    written = []
    for page in PAGES:
        d = os.path.join(base_dir, page)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_policy_page(page, site_url, nav_for(page) if nav_for else None))
        written.append(path)
    return written
