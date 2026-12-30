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
               "comedy, markets, free events and more. Pick weekdays, weekends or both, and unsubscribe anytime.")

# --- Sign-up box (links to the page) ---

_BOX_CSS = """
.nl-signup { box-sizing:border-box; width:min(600px, calc(100% - 32px)); margin:0 auto 22px; padding:18px 20px; border-radius:12px; text-align:center;
             background:var(--card, #151822); border:1px solid var(--border, rgba(255,255,255,.08)); }
.nl-signup h2 { font-size:18px; margin:0 0 4px; color:var(--fg, #eef1f8); }
.nl-signup p { margin:0 0 12px; font-size:15px; color:var(--muted, #8e96a8); }
.nl-signup-btn { display:inline-block; padding:11px 20px; border-radius:10px; background:var(--accent, #5d9bff);
                 color:#0c0e14 !important; font-weight:700; font-size:15px; text-decoration:none !important; }
.nl-signup-btn:hover { text-decoration:underline !important; text-underline-offset:3px; }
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
  /* One job, so one centered column: what arrives, then the box. The small print waits under it. */
  footer { text-align:center; }
  .nl-page { max-width:640px; margin:0 auto; padding-top:10px; text-align:center; }
  .nl-stamp { font-size:56px; line-height:1; margin:0 0 8px; }
  main .nl-page h1 { font-size:clamp(40px,6vw,60px); line-height:1; margin:0 0 12px; text-wrap:balance; }
  .nl-lede { font-size:18px; line-height:1.45; margin:0 auto 18px; text-wrap:balance; }
  .nl-card { background:var(--card); color:var(--fg); border:1px solid var(--border); border-radius:12px; padding:0 0 6px; margin:0 0 20px; overflow:hidden; }
  .nl-in { font-size:16px; margin:0 0 10px; }
  .nl-fallback { font-size:15px; padding:6px 0 14px; margin:0; }
  .nl-fallback a { color:var(--accent); font-weight:700; }
  .nl-fine { color:var(--muted); font-size:14px; margin:0 0 10px; }
  .nl-fine a { color:var(--accent); font-weight:600; }
  @media (max-width:640px) { .nl-page { padding-top:0; } .nl-lede { font-size:17px; } }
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
  <div class="nl-page">
  <div class="nl-stamp" aria-hidden="true">🦞</div>
  <h1>Your week in Boston, sorted</h1>
  <p class="nl-lede">The best things to do in Boston, Cambridge &amp; Somerville every week, picked from 300+ local
  calendars so you don't have to dig. Choose weekdays, weekends or both.</p>
  <section class="nl-card" aria-label="Sign up for the weekly email">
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
      <a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here instead</a></p>
    <noscript><p class="nl-fallback"><a href="{HOSTED_FORM_URL}" rel="noopener">Sign up here</a></p></noscript>
  </section>
  <p class="nl-in">Concerts and DJ nights, comedy, markets and festivals, and plenty that's free.</p>
  <p class="nl-fine">We only use your email to send {escape(NEWSLETTER_NAME)}. No spam, no selling your info.</p>
  </div>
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
