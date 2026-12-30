"""The site's colors and type, in one place. DESIGN.md says what each is for.

Every page but the main calendar takes its palette and headings from here, through hub_theme.BASE_CSS. The main
calendar keeps its own copy in template.py next to its fun and holiday themes; tests/test_design.py fails if the two
drift apart or a pair gets hard to read.
"""

DARK = {
    "bg": "#0c0e14",          # the page
    "card": "#151822",        # a surface on the page: header, menus, panels
    "card-hover": "#1c202e",
    "fg": "#eef1f8",          # titles, times, prices
    "muted": "#8e96a8",       # everything second: venue, area, counts
    "accent": "#5d9bff",      # links, what is switched on, the one main button
    "on-accent": "#0c0e14",   # words on the accent
    "border": "rgba(255,255,255,0.08)",
    "green": "#4ade80",       # Free, and nothing else
    "gold": "#ffd866",        # our pick and a saved star, and nothing else
}
LIGHT = {
    "bg": "#f5f6fa",
    "card": "#ffffff",
    "card-hover": "#f0f2f8",
    "fg": "#161a24",
    "muted": "#5b6475",
    "accent": "#2563eb",
    "on-accent": "#ffffff",
    "border": "rgba(15,23,42,0.12)",
    "green": "#15803d",
    "gold": "#92400e",
}

# Words on a ground, and how much contrast they need (WCAG 2.2 AA: 4.5 for text, 3 for shapes and large type)
PAIRS = [("fg", "bg", 4.5), ("fg", "card", 4.5), ("fg", "card-hover", 4.5), ("muted", "bg", 4.5), ("muted", "card", 4.5),
         ("accent", "bg", 4.5), ("accent", "card", 4.5), ("on-accent", "accent", 4.5), ("green", "bg", 4.5),
         ("green", "card", 4.5), ("gold", "bg", 4.5), ("gold", "card", 4.5)]

BODY_FONT = '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif'
HEAD_FONT = '"Barlow Condensed","Arial Narrow","Roboto Condensed",sans-serif'

# From the site's root, so a page at any depth finds it
FONT_CSS = ('  @font-face { font-family:"Barlow Condensed"; font-weight:700; font-display:swap; '
            'src:url("/static/fonts/barlow-condensed-700.woff2") format("woff2"); }\n')


def _vars(tokens):
    return " ".join(f"--{k}:{v};" for k, v in tokens.items())


# One heading face on every page. Names of events in a list stay in the body face.
TYPE_CSS = FONT_CSS + f"""  :root {{ --head:{HEAD_FONT}; }}
  main h1 {{ font-family:var(--head); font-size:clamp(34px, 4.8vw, 48px); font-weight:700; line-height:1.02; letter-spacing:0; text-wrap:balance; }}
  main h2.day {{ margin:30px 0 10px; padding-bottom:7px; border-bottom:2px solid var(--fg); font-family:var(--head); font-size:30px; line-height:1.05; letter-spacing:0; text-transform:none; color:var(--fg); }}
"""
ROOT_CSS = f"  :root {{ {_vars(DARK)} }}\n"
LIGHT_CSS = f'  [data-theme="light"] {{ {_vars(LIGHT)} }}\n'
PALETTE_CSS = ROOT_CSS + LIGHT_CSS


def _luminance(color):
    channels = [int(color.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """How far apart two #rrggbb colors are, as WCAG counts it (1 to 21)."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
