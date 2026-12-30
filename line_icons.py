"""Small line icons drawn in the text's own color: the set the day, venue and neighborhood pages use, usable from any page's CSS.

tag("music") is an icon to put beside text. A box with class li-music (or data-ph="music") hands the drawing to
its children as --li, which is how a card without a photo gets its picture (.fc-ph).
CSS is part of hub_theme.SITE_CSS."""

from urllib.parse import quote

ICONS = {
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "mic": '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v4M8 21h8"/>',
    "ticket": '<path d="M3 7a2 2 0 0 0 2-2h14a2 2 0 0 0 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 0-2 2H5a2 2 0 0 0-2-2v-3a2 2 0 0 0 0-4z"/><path d="M14 5v2M14 11v2M14 17v2"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    "palette": '<path d="M12 21a9 9 0 1 1 9-9c0 2-1.5 3-3.5 3H15a2 2 0 0 0-1.5 3.3A1.6 1.6 0 0 1 12 21z"/><circle cx="7.5" cy="10.5" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16.5" cy="10.5" r="1"/>',
    "book": '<path d="M4 19V5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2 2 2 0 0 0 2 2h14"/>',
    "people": '<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.5a5 5 0 0 1 5 5.5"/>',
    "dice": '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1"/><circle cx="15" cy="15" r="1"/><circle cx="15" cy="9" r="1"/><circle cx="9" cy="15" r="1"/>',
    "ball": '<circle cx="12" cy="12" r="9"/><path d="M3.5 9h17M3.5 15h17M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "tree": '<path d="M12 3l6 9h-3l4 6H5l4-6H6z"/><path d="M12 18v3"/>',
    "balloon": '<path d="M12 3a6 6 0 0 1 6 6c0 4-3 7-6 7s-6-3-6-7a6 6 0 0 1 6-6z"/><path d="M12 16l-1 2h2l-1-2v5"/>',
    "bag": '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    "wave": '<path d="M3 15c2 0 2-2 4.5-2s2.5 2 4.5 2 2-2 4.5-2 2.5 2 4.5 2M3 19c2 0 2-2 4.5-2s2.5 2 4.5 2 2-2 4.5-2 2.5 2 4.5 2M12 3v9M12 3l5 6h-5"/>',
    "calendar": '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    "pin": '<path d="M12 21s7-6.6 7-11.5a7 7 0 0 0-14 0C5 14.4 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    "glass": '<path d="M7 3h10l-.7 6a4.3 4.3 0 0 1-8.6 0zM12 13.5V21M8.5 21h7"/>',
    "laptop": '<rect x="5" y="5" width="14" height="10" rx="1.5"/><path d="M2.5 19h19"/>',
    "museum": '<path d="M3 9l9-5 9 5zM5 20h14M4 20h16M6.5 9v8M10.2 9v8M13.8 9v8M17.5 9v8"/>',
    "star": '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.500 9.7l5.9-.8z"/>',
}


def _url(key):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" stroke-width="1.8" '
           f'stroke-linecap="round" stroke-linejoin="round">{ICONS[key]}</svg>')
    return "url('data:image/svg+xml," + quote(svg.replace('"', "\x00"), safe=" /:=<>,.-()").replace("%00", '"').replace("<", "%3C").replace(">", "%3E") + "')"


def svg(key, size=18):
    """The drawing itself, for a page that doesn't carry CSS (the main calendar)."""
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[key]}</svg>')


def tag(key, cls=""):
    return f'<span class="li li-{key}{" " + cls if cls else ""}" aria-hidden="true"></span>'


# Places keep their pin: venue links, and the buttons that sort by distance
_ALSO = {"film": ",.fh-ph,.film-poster-ph"}   # posters that failed to load
_PINNED = (".hub-venue-link", ".ch-near", ".mk-near-btn", ".camp-near-btn", ".camp-where > a", ".ch-qk#dp-near")
CSS = ("\n  " + " ".join(f'.li-{k},[data-ph="{k}"]{_ALSO.get(k, "")}{{--li:{_url(k)}}}' for k in ICONS)
       + "\n  .li, .fc-ph::after { display:inline-block; flex:none; width:1.2em; height:1.2em; background:currentColor; vertical-align:-.22em;"
         " -webkit-mask:var(--li) center/contain no-repeat; mask:var(--li) center/contain no-repeat; }\n  "
       + ", ".join(f"{s}::before" for s in _PINNED)
       + f' {{ content:""; display:inline-block; flex:none; width:1.1em; height:1.1em; margin-right:.3em; vertical-align:-.18em; background:currentColor;'
         f' -webkit-mask:{_url("pin")} center/contain no-repeat; mask:{_url("pin")} center/contain no-repeat; }}\n')
