"""/highlights/ and the old guide URLs that now point to it.

    /highlights/        the main calendar opened on all highlights (editor's picks and top listings)
    /weekend/, /weekdays/, /weekend-guide/, /weekday-guide/   redirect to /highlights/

The weekend and weeknight guides were a date slice of the same picks as Highlights, so they were
folded into it. Their URLs stay alive as redirects: the weekly email and old Reddit posts link them.
"""
import os
import re
from html import escape

from template import get_site_url

ROOT = os.path.dirname(os.path.abspath(__file__))
REDIRECT_SLUGS = ("event-highlights", "weekend", "weekdays", "weekend-guide", "weekday-guide")


def roundup_guide_paths(reddit_dir=None):
    """Site paths for the sitemap (redirects are left out; /highlights/ is now in template.HUBS)."""
    return []


def write_highlights_redirect(base_dir, site_url=None):
    """Write redirects from old highlight/guide URLs (/event-highlights/, /weekend/, etc.) to /highlights/."""
    site_url = (site_url or get_site_url()).rstrip("/")
    written = []
    for slug in REDIRECT_SLUGS:
        sd = os.path.join(base_dir, slug)
        os.makedirs(sd, exist_ok=True)
        redir_html = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<title>Boston Event Highlights · Wicked Boston Events</title>'
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">'
            '<meta http-equiv="refresh" content="0; url=../highlights/">'
            '<script>location.replace("../highlights/")</script>'
            '</head><body><a href="../highlights/">View all Boston highlights &rarr;</a></body></html>\n'
        )
        p = os.path.join(sd, "index.html")
        with open(p, "w", encoding="utf-8") as f:
            f.write(redir_html)
        written.append(p)
    return written


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None):
    return write_highlights_redirect(base_dir, site_url)


if __name__ == "__main__":
    write_roundup_guides(ROOT)
