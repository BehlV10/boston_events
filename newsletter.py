"""Wicked Boston Events Weekly: the /newsletter/ sign-up page and the box that links to it.

The sign-up page embeds the HubSpot form. The box on other pages opens the same
form in place when its button is pressed, so HubSpot's script never loads for someone who
didn't ask for the form. If the script can't load (blocked or offline), the page shows a link to HubSpot's hosted copy of the
same form.

The form belongs to the "Wicked Boston Events" brand in HubSpot, with its own
subscription type, so Boston sign-ups are kept separate from the NYC list.
"""
import json
import os
from html import escape

import hub_theme

import line_icons

HUBSPOT_PORTAL_ID = "21877722"
HUBSPOT_FORM_ID = "88413e06-d83c-4dbb-b091-992a827d6304"       # light-styled (the original)
# Dark-styled clone for dark mode, with the same fields, Weekday/Weekend subscription checkboxes and automation.
# Keep the two identical apart from styling: edit the light one, then re-clone it and restyle it dark.
HUBSPOT_FORM_ID_DARK = "dd771508-d96e-4d7e-bdd9-b678566483d7"
HUBSPOT_REGION = "na1"
HOSTED_FORM_URL = "https://d0wyi.share.hsforms.com/2iEE-Btg8TbuwkZkqgn1jBA"
EMBED_SCRIPT_URL = f"https://js.hsforms.net/forms/embed/{HUBSPOT_PORTAL_ID}.js"

NEWSLETTER_NAME = "Wicked Boston Events Weekly"
SLUG = "newsletter"
TITLE = f"Get the {NEWSLETTER_NAME} email · Wicked Boston Events"
DESCRIPTION = ("A free weekly email with the best things to do in Boston, Cambridge & Somerville: concerts, "
               "comedy, markets, free events and more. One email a week, unsubscribe anytime.")

# --- Sign-up box (links to the page) ---

_BOX_CSS = """
.nl-signup { box-sizing:border-box; width:min(600px, calc(100% - 32px)); margin:0 auto 22px; padding:18px 20px; border-radius:18px; text-align:center;
             background:linear-gradient(135deg, rgba(93,155,255,.16), rgba(245,195,91,.12));
             border:1px solid rgba(93,155,255,.35); }
.nl-signup h2 { font-size:18px; margin:0 0 4px; color:var(--fg, #eef1f8); }
.nl-signup p { margin:0 0 12px; font-size:13px; color:var(--muted, #8e96a8); }
.nl-signup-btn { display:inline-block; padding:10px 20px; border-radius:999px; background:var(--accent, #5d9bff);
                 color:#0c0e14 !important; font-weight:700; font-size:14px; text-decoration:none !important;
                 transition:transform .15s ease; }
.nl-signup-btn:hover { transform:translateY(-1px) rotate(-1deg); }
.nl-signup-btn[hidden] { display:none; }
.nl-inline { text-align:left; min-height:180px; }
.nl-inline[hidden] { display:none; }
"""


_BOX_JS = """(function () {
  var box = document.currentScript.previousElementSibling, btn = box.querySelector('.nl-signup-btn'), slot = box.querySelector('.nl-inline');
  btn.addEventListener('click', function (ev) {
    if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    ev.preventDefault();
    var light = document.documentElement.getAttribute('data-theme') === 'light', page = btn.href;
    slot.hidden = false; btn.hidden = true;
    slot.innerHTML = '<div class="hs-form-frame" data-region="%s" data-portal-id="%s" data-form-id="' + (light ? '%s' : '%s') + '"></div>';
    var back = function () { if (!slot.querySelector('iframe')) location.href = page; };   // blocked: the page has a plain link
    var s = document.createElement('script');
    s.src = '%s'; s.onerror = back; document.head.appendChild(s);
    setTimeout(back, 8000);
  });
})();""" % (HUBSPOT_REGION, HUBSPOT_PORTAL_ID, HUBSPOT_FORM_ID, HUBSPOT_FORM_ID_DARK, EMBED_SCRIPT_URL)


def newsletter_signup_html(prefix=""):
    """Box linking to the sign-up page. `prefix` is the path back to the site root ("" or "../")."""
    return f"""<style>{_BOX_CSS}</style>
<section class="nl-signup" aria-labelledby="nl-signup-title">
  <h2 id="nl-signup-title">Never miss a wicked good weekend</h2>
  <p>The best of Boston in your inbox every week: shows, markets, free stuff and hidden gems.</p>
  <a class="nl-signup-btn" href="{prefix}{SLUG}/">Get the weekly email</a>
  <div class="nl-inline" hidden></div>
</section>
<script>{_BOX_JS}</script>"""


# --- Sign-up page (/newsletter/) ---

_PAGE_CSS = """
  main { text-align:center; max-width:720px; }
  .nl-stamp { font-size:56px; line-height:1; display:inline-block; animation:nl-bob 3s ease-in-out infinite; }
  @keyframes nl-bob { 0%,100% { transform:translateY(0) rotate(-4deg); } 50% { transform:translateY(-6px) rotate(4deg); } }
  @media (prefers-reduced-motion: reduce) { .nl-stamp { animation:none; } }
  main h1 { margin:12px 0 10px; }
  main h1 .hl { background:linear-gradient(90deg, var(--accent), var(--gold)); -webkit-background-clip:text;
                background-clip:text; color:transparent; }
  .nl-lede { color:var(--muted); font-size:17px; max-width:560px; margin:0 auto 26px; }
  .nl-perks { display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:10px; margin:0 0 28px;
              padding:0; list-style:none; }
  .nl-perks li { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:14px 12px;
                 font-size:14px; transition:transform .15s ease, border-color .15s ease; }
  .nl-perks li:hover { transform:translateY(-2px) rotate(-1deg); border-color:var(--accent); }
  .nl-perks .ic { display:block; font-size:24px; margin:0 auto 6px; }
  .nl-card { background:var(--card); color:var(--fg); border-radius:20px; padding:22px 20px 10px; text-align:left;
             box-shadow:0 18px 50px rgba(0,0,0,.35); border:3px solid var(--accent); }
  .nl-card h2 { margin:0 0 4px; font-size:20px; text-align:center; }
  .nl-fallback { text-align:center; font-size:14px; padding:10px 0 14px; }
  .nl-fallback a { color:var(--accent); font-weight:700; }
  [data-theme="light"] .nl-card { box-shadow:0 18px 50px rgba(15,23,42,.12); }
  .nl-fine { color:var(--muted); font-size:12px; margin-top:16px; }
  footer { text-align:center; }
"""


def render_newsletter_page(site_url=None):
    # Imported here: template.py imports newsletter_signup_html from this module
    from highlights_page import PAGE_CSS
    from template import _main_hub_nav, build_seo_meta_tags, get_site_url

    site_url = (site_url or get_site_url()).rstrip("/")
    meta = build_seo_meta_tags(site_url, TITLE, DESCRIPTION, f"{SLUG}/")
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": TITLE, "description": DESCRIPTION,
          "url": f"{site_url}/{SLUG}/",
          "isPartOf": {"@type": "WebSite", "name": "Wicked Boston Events", "url": f"{site_url}/"}}
    ld_json = json.dumps(ld).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
<script type="application/ld+json">{ld_json}</script>
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{_PAGE_CSS}{hub_theme.TOGGLE_CSS}</style>
</head>
<body>
<header>
  <a class="logo" href="../"><span>Wicked</span> Boston Events</a>
{hub_theme.with_toggle(_main_hub_nav(SLUG))}
</header>
<main>
  <div class="nl-stamp" aria-hidden="true">🦞</div>
  <h1>Your week in Boston, <span class="hl">sorted.</span></h1>
  <p class="nl-lede">One fun email a week with the best things to do in Boston, Cambridge &amp; Somerville:
  picked from 300+ local calendars so you don't have to dig.</p>
  <ul class="nl-perks">
    <li>{line_icons.tag("music", "ic")}Concerts &amp; DJ nights</li>
    <li>{line_icons.tag("mic", "ic")}Comedy shows</li>
    <li>{line_icons.tag("bag", "ic")}Markets &amp; festivals</li>
    <li>{line_icons.tag("ticket", "ic")}Free stuff to do</li>
  </ul>
  <div class="nl-card">
    <h2>Join the list</h2>
    <div class="hs-form-frame" data-region="{HUBSPOT_REGION}" data-form-id="{HUBSPOT_FORM_ID}"
         data-portal-id="{HUBSPOT_PORTAL_ID}"></div>
    <script>
      // HubSpot styles each form in HubSpot itself, so dark mode embeds the dark-styled copy.
      if (document.documentElement.getAttribute('data-theme') !== 'light')
        document.querySelector('.hs-form-frame').setAttribute('data-form-id', '{HUBSPOT_FORM_ID_DARK}');
      // The form is drawn once; after a light/dark switch, reload to draw the matching one.
      document.addEventListener('hub-theme-change', function () {{ location.reload(); }});
    </script>
    <p class="nl-fallback" id="nl-fallback" hidden>The form didn't load.
      <a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here instead →</a></p>
    <noscript><p class="nl-fallback"><a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here →</a></p></noscript>
  </div>
  <p class="nl-fine">We only use your email to send {escape(NEWSLETTER_NAME)}. No spam, no selling your info.</p>
</main>
<footer><a href="../">Wicked Boston Events</a> · Instagram: @wickedbostonevents</footer>
<script src="{EMBED_SCRIPT_URL}" defer onerror="document.getElementById('nl-fallback').hidden=false"></script>
<script>
  // If the HubSpot form hasn't rendered after 8s (e.g. a blocker ate it), show the fallback link.
  setTimeout(function () {{
    var f = document.querySelector('.hs-form-frame');
    if (f && !f.querySelector('iframe')) document.getElementById('nl-fallback').hidden = false;
  }}, 8000);
</script>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def write_newsletter_page(base_dir, site_url=None):
    html = render_newsletter_page(site_url)
    d = os.path.join(base_dir, SLUG)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {SLUG}/index.html: {len(html):,} bytes")
    return html
