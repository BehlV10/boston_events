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
REDIRECT_SLUGS = ("weekend", "weekdays", "weekend-guide", "weekday-guide")


def roundup_guide_paths(reddit_dir=None):
    """Site paths for the sitemap (redirects are left out)."""
    return ["highlights/"]


def write_highlights_redirect(base_dir, site_url=None):
    """Write /highlights/index.html showing the main calendar autofiltered to all highlights at /highlights/."""
    site_url = (site_url or get_site_url()).rstrip("/")
    idx_path = os.path.join(base_dir, "index.html")
    d = os.path.join(base_dir, "highlights")
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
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
        with open(os.path.join(sd, "index.html"), "w", encoding="utf-8") as f:
            f.write(redir_html)

    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            html = f.read()
        inject = '<base href="../">\n<script>window.__DEFAULT_HIGHLIGHTS__=true;</script>\n'
        html = html.replace("<head>\n", f"<head>\n{inject}", 1)
        if '<base href="../">' not in html:
            html = html.replace("<head>", f"<head>\n{inject}", 1)
        html = re.sub(
            r'<link rel="canonical" href="[^"]*">',
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">',
            html,
            count=1,
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote highlights/index.html (in-place highlights calendar): {len(html):,} bytes")
        return out_path
    url = site_url + "/#picks=1&t=all"
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<title>Boston Event Highlights · Wicked Boston Events</title>'
        f'<link rel="canonical" href="{escape(url)}">'
        '<meta http-equiv="refresh" content="0; url=../#picks=1&amp;t=all">'
        '<script>location.replace("../#picks=1&t=all")</script>'
        '</head><body><a href="../#picks=1&amp;t=all">View all Boston highlights →</a></body></html>\n'
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote highlights/index.html: {len(html):,} bytes")
    return out_path


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None):
    return [write_highlights_redirect(base_dir, site_url)]


if __name__ == "__main__":
    write_roundup_guides(ROOT)
