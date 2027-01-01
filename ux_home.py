"""Home page extras: search across every date, date and quick-filter buttons, time order,
one calendar menu, an event panel, map beside the list. Ported from nyc_events ux_home.py (#441).

template.py builds the page in one f-string; the CSS and JS here are plain strings it drops into the same
<style> and <script>, so they need no doubled braces. HOME_JS runs inside the page's script and uses its
variables (apply, daySections, starredEvents...). The hooks apply() calls are named ux*.

Search uses a word index (search_index.txt, see build_search_index): a sorted word list with, for each
word, the numbers of the events that contain it. Sorted words make prefix lookups a binary search, which
is what a trie would give, in far less memory. The index holds words and numbers only, no titles or
links; the page opens just the day files (days/<date>.html) that have matches."""
import event_panel
import follow_pages
import near_words
import re
import unicodedata
from datetime import timedelta
from html import escape

INDEX_NAME = "search_index.txt"
STOP_WORDS = near_words.STOP_WORDS
_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def words(text):
    """Lower-case words without accents or apostrophes: "Baby's" -> babys. HOME_JS uxWords matches this."""
    t = unicodedata.normalize("NFKD", str(text or "")).lower()
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"['’‘`]", "", t)
    t = re.sub(r"\bboardgam", "board gam", t)  # "Boardgames" and "board games" find each other
    return re.findall(r"[a-z0-9]+", t)


_MEETUP_GROUP_RE = re.compile(r"(?i)//(?:www\.)?meetup\.com/([\w-]+)/events/")


def meetup_group_name(e):
    """The Meetup group in an event's links, as words ("meetup.com/boardgames-boston/..." -> "boardgames boston"), so
    a search finds "Light Game Night" by its group when the title and source don't say what it is."""
    urls = [e.get("url")] + [a.get("url") for a in e.get("_alt_sources") or []]
    slugs = dict.fromkeys(m.group(1).lower() for m in (_MEETUP_GROUP_RE.search(u or "") for u in urls) if m)
    return " ".join(s.replace("-", " ") for s in slugs)


def _b36(n):
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = _B36[r] + out
        if not n:
            return out


def _postings(ids):
    out, last = [], -1
    for i in ids:
        out.append(_b36(i - last))
        last = i
    return ",".join(out)


def _one(w):
    """games -> game, so "board games" and "board game" are one phrase. HOME_JS uxOne matches this."""
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


MIN_PHRASE_TITLES = 3   # a pair of words in fewer titles than this isn't a phrase people search for


def _pairs(text):
    ws = words(text)
    return {f"={_one(a)} {_one(b)}" for a, b in zip(ws, ws[1:]) if len(a) > 1 and len(b) > 1 and not {a, b} & STOP_WORDS}


def phrase_rows(cards):
    """{"=board game": ([events with it in the title], [events with it only in the description])} for the two-word
    phrases that several titles use. "Not a book club" doesn't count as one."""
    titles, uses = [], {}
    for c in cards:
        name = (c.get("names") or [""])[0] or ""
        titles.append(_pairs(name))
        for p in titles[-1]:
            uses.setdefault(p, set()).add(name)
    known = {p for p, names in uses.items() if len(names) >= MIN_PHRASE_TITLES}
    main, more = {}, {}
    for n, c in enumerate(cards):
        for p in titles[n] & known:
            main.setdefault(p, []).append(n)
        for p in (_pairs(re.sub(r"(?i)\bnot an? \w+", " a ", c.get("more") or "")) & known) - titles[n]:
            more.setdefault(p, []).append(n)
    return {p: (main.get(p, []), more.get(p, [])) for p in known}   # with none in a description too: the page must know it's a phrase


def build_search_index(days):
    """days: [(iso date, [{"main": str, "more": str, "flags": [..], "names": [..]}, ...])], cards in page order.
    Line 1 lists the days as "date:count"; then one line per word: word, tab, events with it in the
    title, venue, area or category, tab, events with it only in the description. Two-word phrases ("=board game") have lines of the same kind. Last come the names people
    type as one word ("~sidequest 4": near_words.rows)."""
    main, more, n = {}, {}, 0
    for _iso, cards in days:
        for c in cards:
            strong = {w for w in words(c.get("main")) if w not in STOP_WORDS}
            strong |= {":" + f for f in c.get("flags") or []}
            for w in strong:
                main.setdefault(w, []).append(n)
            for w in {w for w in words(c.get("more")) if len(w) > 2 and w not in STOP_WORDS} - strong:
                more.setdefault(w, []).append(n)
            n += 1
    lines = [" ".join(f"{iso}:{len(cards)}" for iso, cards in days)]
    for p, (in_title, in_desc) in phrase_rows([c for _iso, cards in days for c in cards]).items():
        main[p], more[p] = in_title, in_desc
    for w in sorted(set(main) | set(more)):
        lines.append(f"{w}\t{_postings(main.get(w, []))}\t{_postings(more.get(w, []))}")
    lines += [f"{key}\t{_postings(ids)}\t" for key, ids in near_words.rows([c for _iso, cards in days for c in cards], words, set(main))]
    return "\n".join(lines)


_MONEY_RE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")


def lowest_price(price, free_kind=None):
    """The cheapest way in, in dollars (0 = free), or None when the listing gives no price."""
    if free_kind:
        return 0
    text = str(price or "")
    nums = [float(m.replace(",", "")) for m in _MONEY_RE.findall(text)]
    if not nums and re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", text):
        nums = [float(text)]
    return min(nums) if nums else None


def mark_repeat_shows(events, prefix):
    """Give the same show at the same place twice in a day one shared `_show_id`; the page then lists
    its next start once, with the other times beside it."""
    groups = {}
    for e in events:
        e.pop("_show_id", None)
        if e.get("_time") and not e.get("_time_unknown") and e.get("venue"):
            key = (" ".join(words(e.get("name"))), " ".join(words(e.get("venue"))))
            if key[0]:
                groups.setdefault(key, []).append(e)
    n = 0
    for evs in groups.values():
        if len({e["_time"] for e in evs}) > 1:
            n += 1
            for e in evs:
                e["_show_id"] = f"{prefix}{n}"


HOME_CSS = r"""
  /* ---- ux_home.py ---- */
  .sr-only { position:absolute; width:1px; height:1px; margin:-1px; padding:0; overflow:hidden; clip:rect(0 0 0 0); white-space:nowrap; border:0; }
  .skip-link { position:fixed; left:8px; top:-60px; z-index:10000; background:var(--accent); color:#0c0e14; padding:10px 16px; border-radius:8px; font-weight:700; text-decoration:none; }
  .skip-link:focus { top:8px; }
  #main:focus { outline:none; }
  :focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .footer-legal a { color:var(--accent); }
  .home-search .search-input-wrap { width:100%; }
  .home-search #search-input { padding:12px 44px 12px 14px; font-size:16px; background:var(--card); border-radius:var(--radius-md); }
  #search-input::-webkit-search-cancel-button { display:none; }   /* the page has its own clear button beside it */
  .home-search .search-clear-btn { font-size:20px; min-width:40px; min-height:40px; right:2px; }
  .home-search .search-status { font-size:13px; }
  .home-bar { display:flex; flex-direction:column; gap:8px; min-width:0; }
  .home-bar > * { min-width:0; }
  .quick-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .quick-btn, .tag-btn { font:inherit; font-size:13px; font-weight:600; color:var(--fg); background:var(--card); border:1px solid var(--border); border-radius:999px; padding:6px 14px; cursor:pointer; white-space:nowrap; flex-shrink:0; }
  .quick-btn:hover, .tag-btn:hover { border-color:var(--accent); }
  .quick-btn[aria-pressed="true"] { background:var(--accent); border-color:var(--accent); color:#0c0e14; }
  .quick-btn.only-phone, span.only-phone, .sheet-view { display:none; }
  #mobile-filter-badge:empty { display:none; }
  .home-bar .location-chips-bar, .home-bar .subarea-chips-bar { display:none !important; }
  .home-bar.area-open .location-chips-bar, .home-bar.area-open .subarea-chips-bar.has-chips { display:flex !important; flex-wrap:wrap; white-space:normal; }
  main > .view-switch-bar { display:none !important; }
  .view-menu-wrap { display:none; }
  @media (min-width:861px) {
    /* Two rows: dates, then area, price, map and the View menu. The left column has the other filters. */
    .home-bar .week-nav { background:none; border:0; padding:0; }
    .home-bar .week-nav button, .home-bar .quick-row > button, .view-menu-wrap > button { font-size:13px; font-weight:600; min-height:36px; padding:0 14px; background:var(--card); }
    .home-bar .quick-row > button, .view-menu-wrap > button { padding:0 12px; }
    .home-bar .week-nav button.active, .home-bar .quick-row > button[aria-pressed="true"] { background:var(--accent); color:#0c0e14; }
    .quick-btn.only-phone#area-toggle { display:inline-flex; align-items:center; gap:6px; }
    #quick-picks, #quick-lgbtq { display:none; }
    .home-bar .map-toggle-btn, .home-bar .quick-row > .view-btn, .home-bar .quick-row > .simple-view-btn { display:inline-flex; align-items:center; color:var(--fg); border:1px solid var(--border); border-radius:999px; font-family:inherit; }
    .home-bar .map-toggle-btn.active, .home-bar .quick-row > .view-btn.active, .home-bar .quick-row > .simple-view-btn.active { background:var(--accent) !important; color:#0c0e14; border-color:var(--accent); }
    .view-menu-wrap { display:block; position:relative; margin-left:auto; }
    .view-menu { position:absolute; right:0; top:calc(100% + 6px); z-index:60; width:250px; padding:10px; background:var(--card); border:1px solid var(--border); border-radius:12px; box-shadow:0 12px 34px rgba(0,0,0,.4); }
    .view-menu[hidden] { display:none; }
    .view-menu .view-switch-bar { display:block; padding:0; border:0; background:none; }
    .view-menu .view-toggle, .view-menu .view-actions { display:flex; flex-direction:column; align-items:stretch; gap:2px; padding:0; margin:0; border:0; background:none !important; box-shadow:none; }
    .view-menu .view-actions { margin-top:8px; padding-top:8px; border-top:1px solid var(--border); }
    .view-menu .view-toggle, .view-menu .view-actions { border-radius:0 !important; }
    .view-menu button { display:flex; justify-content:flex-start; width:100%; min-height:38px; padding:0 12px; font:inherit; font-size:14px; font-weight:500; color:var(--fg); background:none; border:0; border-radius:8px; box-shadow:none; cursor:pointer; }
    .view-menu button:hover { background:var(--accent-glow); }
    .view-menu .view-btn.active, .view-menu button[aria-pressed="true"] { background:var(--accent-glow); color:var(--accent); font-weight:700; }
  }
  .tag-row { display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
  .tag-row[hidden] { display:none; }
  .tag-btn { font-size:12px; padding:4px 10px; background:transparent; border-color:var(--accent); }
  .tag-btn b { margin-left:5px; font-weight:700; }
  .tag-btn.clear { border-color:transparent; color:var(--accent); text-decoration:underline; }
  [data-theme="light"] .useful-featured .useful-cat-head, [data-theme="indie"] .useful-featured .useful-cat-head { color:var(--fg) !important; }
  .past-banner-text strong { color:var(--fg); }
  .day { scroll-margin-top:calc(var(--cl-top, 0px) + var(--cl-h, 0px) + 8px); }
  .has-shows .when-alt:not(.show-times) { display:none; }
  .venue-tag .when-alt { display:inline; font-size:inherit; }
  .venue-tag .when-alt::before { content:" · "; white-space:pre; }
  .show-times a { color:inherit; text-decoration:underline; text-underline-offset:2px; }
  .show-times a:hover { color:var(--accent); }
  .more-row { list-style:none; }
  .filters .filter-group label { min-height:26px; }
  @media (max-width:760px) {
    .past-events-banner { display:flex; flex-wrap:nowrap; flex-direction:row !important; align-items:center; gap:8px; padding:6px 10px !important; margin-bottom:8px; }
    .past-banner-info { flex:1; min-width:0; }
    .past-banner-badge:not(.badge-done) { display:none; }
    .past-banner-text { font-size:12.5px; line-height:1.35; }
    .past-banner-btn { padding:8px 12px; min-height:40px; }
    #search-kbd { display:none; }
  }
  .event.over { display:none !important; }
  .bucket-more { display:block; width:100%; min-height:50px; margin:10px 0 22px; padding:7px 14px; line-height:1.35; border:1.5px solid var(--accent); border-radius:12px; background:color-mix(in srgb, var(--accent) 18%, var(--card)); color:var(--fg); font:inherit; font-size:15px; font-weight:700; cursor:pointer; }
  .bucket-more::before { content:"▾ "; color:var(--accent); }
  .bucket-more small { display:block; font-size:12.5px; font-weight:500; opacity:.8; }
  .bucket-more:hover { background:var(--accent); color:#0c0e14; }
  .bucket-more:hover::before { color:inherit; }
  [data-theme="light"] .bucket-more:hover { color:#fff; }
  .bucket.collapsed > .bucket-more, .bucket-more[hidden] { display:none; }
  .venue-tag .price { margin-left:0; }
  .cal-btn { font-size:13px; line-height:1; }
  /* One color line per category, on the edge of the card */
  .city-section, .city-section:first-child { border:0; border-radius:0; background:none; padding:0; }
  .bucket { border-left:4px solid var(--accent); margin:0 0 0 -18px; padding:2px 0 2px 14px; }
  .h2-now, .h2-filter { display:none; }
  .day h2 { min-width:0; min-height:40px; box-sizing:border-box; }
  .day h2.stuck > :not(.h2-now):not(.h2-filter) { display:none; }
  .day h2.stuck .h2-now { display:flex; align-items:baseline; gap:8px; flex:1 1 auto; min-width:0; white-space:nowrap; font-size:15px; }
  .h2-now > * { overflow:hidden; text-overflow:ellipsis; flex:0 1 auto; min-width:0; }
  .h2-now .h2-day { flex:0 0 auto; }
  .h2-now .h2-area { font-weight:500; color:var(--muted); flex-shrink:3; }
  .h2-now .h2-cat:empty, .h2-now .h2-area:empty { display:none; }
  [data-theme="light"] .h2-now .h2-cat { filter:brightness(.55) saturate(1.4); }
  .event { cursor:pointer; }
  .ev-panel { position:fixed; inset:0 0 0 auto; width:min(460px, 100vw); height:100dvh; max-width:none; max-height:none; margin:0; padding:0; border:0; border-left:1px solid var(--border); background:var(--card); color:var(--fg); overflow-y:auto; overscroll-behavior:contain; font-size:15px; line-height:1.55; }
  .ev-panel::backdrop { background:rgba(5,7,12,.55); }
  .ev-panel[open] { animation:ev-in .18s ease-out; }
  @keyframes ev-in { from { transform:translateX(40px); opacity:0; } }
  @media (prefers-reduced-motion:reduce) { .ev-panel[open] { animation:none; } }
  .ev-top { position:sticky; top:0; height:0; z-index:2; }
  .ev-x { position:absolute; top:12px; right:12px; width:44px; height:44px; border-radius:50%; border:0; background:rgba(12,14,20,.72); color:#fff; font-size:17px; cursor:pointer; }
  .ev-pic { height:230px; background:var(--border); overflow:hidden; }
  .ev-top + .ev-body h2 { padding-right:52px; min-height:40px; }
  .ev-pic img { width:100%; height:100%; object-fit:cover; display:block; }
  .ev-body { padding:20px 20px 32px; }
  .ev-panel h2 { margin:0 0 6px; font-size:22px; line-height:1.25; outline:0; overflow-wrap:anywhere; }
  .ev-panel h3 { margin:22px 0 8px; font-size:14px; color:var(--muted); }
  .ev-panel p { margin:0 0 4px; }
  .ev-panel .ev-alt { color:var(--muted); font-size:14px; }
  .ev-panel .ev-alt a { color:inherit; }
  .ev-panel .venue-link, .ev-panel .ev-dir a { color:var(--accent); font-size:inherit; }
  .ev-panel .subarea-tag { font-size:inherit; color:var(--muted); }
  .ev-acts, .ev-cal { display:flex; flex-wrap:wrap; gap:8px; margin:16px 0 8px; }
  .ev-cal { margin:0 0 8px; }
  .ev-cal[hidden] { display:none; }
  .ev-acts button, .ev-cal button, .ev-go { display:inline-flex; align-items:center; justify-content:center; min-height:46px; padding:0 15px; border:1px solid var(--border); border-radius:10px; background:none; color:var(--fg); font:inherit; font-weight:600; cursor:pointer; text-decoration:none; }
  .ev-acts button, .ev-cal button { flex:1 1 auto; }
  .ev-acts button:hover, .ev-cal button:hover { border-color:var(--accent); }
  .ev-go { flex:1 0 100%; background:var(--accent); border-color:var(--accent); color:#0c0e14; }
  [data-theme="light"] .ev-go { color:#fff; }
  .ev-panel .ev-src { font-size:13px; color:var(--muted); margin-bottom:14px; }
  .ev-panel .ev-about { margin-top:12px; overflow-wrap:anywhere; }
  .ev-map { width:100%; height:180px; border-radius:10px; overflow:hidden; background:var(--bg); isolation:isolate; }
  .ev-pin { background:none; border:0; filter:drop-shadow(0 2px 3px rgba(0,0,0,.45)); }
  .ev-panel .ev-dir { margin-top:8px; }
  html:not([data-theme="light"]) .ev-map .leaflet-tile-pane { filter:invert(.92) hue-rotate(180deg); }
  .ev-near { list-style:none; margin:0; padding:0; }
  .ev-near li + li { border-top:1px solid var(--border); }
  .ev-near button { display:block; width:100%; min-height:44px; padding:10px 0; border:0; background:none; color:var(--fg); font:inherit; text-align:left; cursor:pointer; }
  .ev-near button:hover b { color:var(--accent); }
  .ev-near span { display:block; font-size:13px; color:var(--muted); }
  @media (max-width:860px) {
    .ev-panel { inset:auto 0 0; width:100%; height:auto; max-height:90dvh; border:0; border-radius:16px 16px 0 0; }
    .ev-pic { height:170px; }
    .ev-body { padding-bottom:calc(28px + env(safe-area-inset-bottom, 0px)); }
    @keyframes ev-in { from { transform:translateY(60px); opacity:0; } }
  }
  .cal-menu { position:absolute; z-index:9500; background:var(--card); border:1px solid var(--border); border-radius:10px; padding:4px; box-shadow:0 10px 30px rgba(0,0,0,.4); display:flex; flex-direction:column; min-width:190px; }
  .cal-menu[hidden] { display:none; }
  .cal-menu button { font:inherit; font-size:14px; text-align:left; color:var(--fg); background:none; border:0; border-radius:7px; padding:11px 12px; cursor:pointer; }
  .cal-menu button:hover, .cal-menu button:focus-visible { background:var(--accent-glow); }
  .time-quick { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }
  .search-head { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; margin-bottom:10px; }
  .search-head h2 { font-size:17px; margin:0; flex:1 1 220px; }
  .search-note { flex-basis:100%; margin:0; font-size:13px; color:var(--muted); }
  .search-day { background:var(--card); border:1px solid var(--border); border-radius:var(--radius-md); padding:12px 14px; margin-bottom:12px; }
  .search-day h3 { font-size:15px; margin:0 0 8px; }
  .search-day ul, .time-list { list-style:none; margin:0; padding:0; }
  body.searching main > .day, body.searching .ongoing,
  body.searching .week-nav.bottom, body.searching #no-events-msg { display:none !important; }
  @media (max-width: 860px) {
    .banner { min-height:0; padding:58px 14px 12px; }
    .banner-title { font-size:24px; margin:0; }
    .banner-top-tag, .banner .greeting { display:none; }
    .layout > .mobile-filter-bar { display:none; }
    .home-bar { background:var(--bg); margin:0 -6px; padding:6px; gap:6px; }
    .home-bar .week-nav { flex-wrap:nowrap; justify-content:flex-start; overflow-x:auto; scrollbar-width:none; border:0; background:none; padding:0; gap:6px; }
    .home-bar .week-nav::-webkit-scrollbar, .quick-row::-webkit-scrollbar { display:none; }
    .home-bar .week-nav button { font-size:13px; font-weight:600; padding:0 13px; min-height:40px; background:var(--card); }
    .home-bar .week-nav button.active { background:var(--accent); }
    .quick-row { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; gap:6px; }
    .quick-btn { min-height:40px; padding:0 13px; }
    .quick-btn.only-phone { display:inline-flex; align-items:center; gap:6px; }
    .home-bar.area-open .subarea-chips-bar.has-chips { max-height:34vh; overflow-y:auto; }
    .home-bar .loc-chip, .home-bar .sub-chip { min-height:40px; font-size:13px; padding:0 13px; }
    .home-bar .mini-cal, .home-bar .timeframe-popover { max-height:62vh; overflow-y:auto; }
    .home-bar .mini-cal-grid .d { padding:11px 0; font-size:13px; }
    .home-bar .mini-cal-head button { min-width:44px; min-height:40px; }
    .view-switch-bar { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
    .view-switch-bar::-webkit-scrollbar { display:none; }
    .view-toggle { flex:0 0 auto; }
    .view-btn, .map-toggle-btn, .simple-view-btn, .share-filter-btn { min-height:38px; flex:0 0 auto; white-space:nowrap; }
    .tag-btn { min-height:36px; }
    /* One row of dates, one with area, Filters and Simple view, one with Near Me, Drop Pin and Map; the rest is in the Filters sheet (uxPhoneLayout). */
    span.only-phone { display:inline; } span.only-wide { display:none; }
    .home-bar .week-nav { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); overflow:visible; }
    .home-bar .week-nav button { padding:0 4px; justify-content:center; text-align:center; min-height:44px; }
    .home-bar .week-nav .chip-active-genre { grid-column:1 / -1; }
    .home-bar .quick-row { display:grid; grid-template-columns:repeat(12, minmax(0, 1fr)); overflow:visible; }
    .home-bar .quick-row > * { grid-column:span 4; } .home-bar .quick-row > #area-toggle { grid-column:span 5; } .home-bar .quick-row > #mobile-filter-toggle { grid-column:span 3; padding:0 4px; }
    .home-bar .quick-row > * { min-height:44px; justify-content:center; border-radius:999px; }
    .home-bar .quick-row > :not(.only-phone):not(.map-toggle-btn):not(.view-btn):not(.simple-view-btn) { display:none; }
    .home-bar .map-toggle-btn, .home-bar .quick-row > .view-btn, .home-bar .quick-row > .simple-view-btn { display:inline-flex; align-items:center; font:inherit; font-size:13px; font-weight:600; color:var(--fg); background:var(--card); border:1px solid var(--border); padding:0 8px; }
    .home-bar .map-toggle-btn.active, .home-bar .quick-row > .view-btn.active, .home-bar .quick-row > .simple-view-btn.active { background:var(--accent); color:#0c0e14; border-color:var(--accent); }
    .home-bar #cal-toggle.phone-on { background:var(--accent); color:#0c0e14; }
    #area-label { overflow:hidden; text-overflow:ellipsis; }
    .sheet-view { display:block; }
    .sheet-view h3 { margin-bottom:10px; }
    .sheet-view .view-switch-bar { flex-direction:column; align-items:stretch; gap:10px; padding:0; border:0; background:none; overflow:visible; }
    .sheet-view .view-toggle { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); }
    .sheet-view .view-switch-bar { margin-bottom:18px; }
    .sheet-view .timeframe-popover { margin:0 0 10px; box-shadow:none; }
    .sheet-view .view-btn { padding:0 4px; min-height:44px; justify-content:center; }
    .sheet-view .view-actions, .sheet-view .sheet-row { display:flex; flex-wrap:wrap; gap:8px; margin:0; }
    .sheet-view .view-actions button, .sheet-view .sheet-row button { display:inline-flex; align-items:center; justify-content:center; flex:1 1 auto; white-space:nowrap; min-height:44px; font:inherit; font-size:14px; font-weight:600; color:var(--fg); background:var(--card); border:1px solid var(--border); border-radius:999px; padding:0 14px; }
    .sheet-view .sheet-row { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:6px; margin-bottom:10px; }
    .sheet-view .sheet-row button { padding:0 4px; font-size:13px; }
    .sheet-view .sheet-row .chip-icon { display:none; }
    .sheet-view .time-quick { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px; }
    .sheet-view .time-quick button { padding:0 2px; font-size:13px; }
    .sheet-view .sheet-row button.active, .sheet-view .sheet-row button[aria-pressed="true"], .sheet-view .view-actions button[aria-pressed="true"] { background:var(--accent); color:#0c0e14; border-color:var(--accent); }
    .day h2 { min-height:48px; padding:0; }
    .day h2.stuck .h2-now { font-size:14px; gap:7px; }
    .day h2.stuck .h2-filter { display:inline-flex; align-items:center; flex:0 0 auto; min-height:36px; padding:0 13px; border:1px solid var(--border); border-radius:999px; background:var(--bg); color:var(--fg); font:inherit; font-size:13px; font-weight:600; position:relative; }
    .h2-filter::after { content:""; position:absolute; inset:-5px 0; }
    .bucket-head, .city-head { min-height:44px; }
    .past-banner-btn { min-height:40px; }
    /* One continuous list: a hairline between events, the time on the left, everything else beside it */
    .bucket { margin:0 -8px; padding:0 6px 0 7px; }
    .bucket-head { border-left:0; padding-left:3px; }
    .event, .event:hover { display:grid; grid-template-columns:66px minmax(0, 1fr); gap:8px; padding:11px 4px; margin:0; background:none; border:0 !important; border-radius:0; transform:none; box-shadow:none; }
    .event + .event { border-top:1px solid var(--border) !important; }
    .event .what { padding-top:0; }
    .event .what > a { display:inline; }
    .event .what::before { content:""; float:right; width:44px; height:22px; }
    .event .when { display:block; color:var(--fg); font-size:13px; line-height:1.4; padding-top:1px; }
    .when .when-alt { display:block; }
    .what > a { font-size:15px; line-height:1.35; }
    .event .venue-tag { display:block; font-size:12.5px; line-height:1.75; }
    /* Two lines that never wrap: price, type and venue; then the area, other times and the calendar button. */
    .event .vt1, .event .vt2 { display:flex; align-items:center; gap:5px; min-width:0; white-space:nowrap; }
    .event .vt1 > *, .event .vt2 > * { flex:0 0 auto; font-size:12.5px; }
    .event .vt1 .cat-pill, .event .vt1 .price { font-size:12px; }
    .event .vt1 .venue-link, .event .vt2 .subarea-tag, .event .vt2 .when-alt, .event .vt2 .also-listed { flex:0 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
    .event .vt1 { overflow:hidden; }
    .event .vt1 .venue-link { flex-shrink:20; min-width:44px; }
    .event .vt1 .cat-pill { flex:0 1 auto; min-width:0; overflow:hidden; }
    .event .vt1 .price { max-width:45%; overflow:hidden; text-overflow:ellipsis; }
    .event .vt2 { min-height:26px; }
    .event .vt2 .subarea-tag { min-width:44px; }
    .event .vt2 .when-alt { flex-shrink:0; max-width:55%; }
    .event .vt2 .subarea-tag i { display:none; }
    .event .vt2 .venue-map-jump { margin:0; padding:0; }
    .what .star-btn { top:2px; right:-2px; padding:0; width:44px; height:44px; font-size:20px; text-align:center; }
    .venue-tag .cal-btn { position:relative; margin:0 0 0 4px; padding:0 4px; background:none; border:0; font-size:14px; }
    .venue-tag .cal-btn::after { content:""; position:absolute; inset:-14px -10px; }
    .venue-map-jump { position:relative; }
    .venue-map-jump::after { content:""; position:absolute; inset:-14px -10px; }
    aside.filters.mobile-open { padding-bottom:0; }
    aside.filters .chk { min-height:40px; font-size:14px; }
    aside.filters .free-toggle, aside.filters .lgbtq-toggle, aside.filters .transit-chip { min-height:40px; font-size:14px; }
    .mobile-filter-close { order:99; position:sticky; bottom:0; margin:12px -20px 0; padding:16px; border-radius:0; font-size:16px; padding-bottom:calc(16px + env(safe-area-inset-bottom, 0px)); }
  }
  @media (min-width: 1100px) {
    body.map-open .layout { grid-template-columns:240px minmax(0, 1fr); }
    body.map-open aside.useful { grid-column:1 / -1; }
    body.map-open main { display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 1fr); align-items:start; align-content:start; }
    body.map-open main > * { grid-column:1; }
    body.map-open main > .home-search, body.map-open main > .home-bar, body.map-open main > .view-switch-bar,
    body.map-open main > .tag-row { grid-column:1 / -1; }
    /* Beside the first day: right under the search box and buttons, or under the filter tags when there are any */
    body.map-open #map-view-wrapper { grid-column:2; grid-row:3 / span 400; position:sticky; top:10px; }
    body.map-open main > .tag-row:not([hidden]) ~ #map-view-wrapper { grid-row-start:4; }
    body.map-open #map-view-wrapper .leaflet-map { height:calc(100vh - 190px); }
  }
  /* Simple view: title, then venue, map pin and calendar button on one line */
  @media (max-width: 860px) {
    body.simple-view .event .venue-tag { display:flex; align-items:center; min-width:0; }
    body.simple-view .event .vt1 { flex:0 1 auto; gap:0; } body.simple-view .event .vt2 { flex:0 0 auto; gap:0; min-height:0; }
    body.simple-view .event .vt2 .venue-map-jump { position:relative; margin:0 6px 0 10px; font-size:13px; }
    body.simple-view .event .vt2 .venue-map-jump::after { content:""; position:absolute; inset:-14px -8px; }
    body.simple-view .event .vt2 .when-alt { margin-left:4px; max-width:none; }
  }
  .event.pin-hot { outline:2px solid var(--accent); outline-offset:-1px; border-radius:8px; }
  .venue-marker.pin-hot { background:var(--accent); color:#0c0e14; transform:scale(1.2); }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration:.01ms !important; animation-iteration-count:1 !important; transition-duration:.01ms !important; scroll-behavior:auto !important; }
  }
""" + event_panel.SWIPE_CSS + event_panel.PREVIEW_CSS + follow_pages.CSS



def top_bar_html(prefix=""):
    """The menu above the banner: the same links as every other page, and the More menu. The site's name shows
    only once the big title has scrolled away. On a phone just the More button is left, in the banner's top right."""
    import guide_hubs
    links = guide_hubs.my_feed_link_html(prefix) + guide_hubs.new_years_link_html(prefix) + "".join(f'<a href="{prefix}{slug}/">{label}</a>' for slug, label in guide_hubs.main_links())
    return ('<header class="home-nav" id="home-nav"><a class="home-nav-name" href="#" tabindex="-1"><span>Wicked Boston</span> Events</a>'
            f'<nav aria-label="Guides">{links}</nav><button type="button" class="home-theme" id="home-theme" aria-label="Switch between dark and light"></button>{guide_hubs.neighborhoods_link_html(prefix)}{guide_hubs.more_menu_html(prefix)}</header>')


def wide_banner_css():
    """The everyday banner on a computer: banner_wide.jpg (scripts/make_wide_banner.py: banner.jpg carried on to
    both sides), with a fade behind the site's name on the left. Phones use banner.jpg itself, and each holiday
    keeps its own art."""
    from static_art import art_url

    def fade(rgb, angle, a0, a1, start, end):
        steps = [(i / 8, (i / 8) ** 2 * (3 - i / 4)) for i in range(9)]   # eased, so the fade shows no edge
        return f"linear-gradient({angle}, " + ", ".join(
            f"rgba({rgb}, {a0 + (a1 - a0) * e:.3f}) calc({start} + ({end} - ({start})) * {t:g})" for t, e in steps) + ")"
    rules = []
    for theme, rgb, left in (("classic", "12, 14, 20", .50), ("indie", "11, 13, 17", .62), ("anime", "24, 14, 52", .55), ("light", "245, 246, 250", .84)):
        light = theme == "light"
        rules.append(f'    html[data-theme="{theme}"] .banner {{ background: '
                     + fade(rgb, "90deg", left, 0, "50% - 430px" if light else "50% - 380px", "50% + 60px" if light else "50% + 140px") + ", "
                     + fade(rgb, "180deg", 0, .40 if light else .35, "82%" if light else "72%", "100%")
                     + f", url('{art_url('banner_wide.jpg')}') center / cover no-repeat border-box; }}")
    # On the light theme the name is dark, so a soft pale glow keeps it clear of the trees and rooftops behind it.
    rules.append('    html[data-theme="light"] .banner-title { position:relative; isolation:isolate; }')
    rules.append('    html[data-theme="light"] .banner-title::before { content:""; position:absolute; inset:-6px -24px -8px; z-index:-1; '
                 'border-radius:40px; background:rgba(238, 239, 245, .60); filter:blur(16px); }')
    # This theme's clear button would vanish on the bright side of the sky.
    rules.append('    html[data-theme="indie"] .banner .pill-submit-btn { background:rgba(18, 21, 28, .82); }')
    return "  @media (min-width:861px) {\n" + "\n".join(rules) + "\n  }\n"


def top_bar_css():
    import hub_theme
    return hub_theme.MORE_CSS + wide_banner_css() + """
  .home-nav { position:sticky; top:0; z-index:950; display:flex; align-items:center; gap:8px; height:52px; padding:0 20px; background:var(--card); border-bottom:1px solid var(--border); }
  .home-nav nav { flex:1; min-width:0; height:44px; overflow:hidden; display:flex; flex-wrap:wrap; }
  .home-nav nav a, .home-nav > .hood-menu-btn { display:inline-flex; align-items:center; height:44px; padding:0 11px; color:var(--fg); opacity:.82; font-size:14px; font-weight:600; text-decoration:none; white-space:nowrap; }
  .home-nav nav a:hover, .home-nav > .hood-menu-btn:hover { opacity:1; color:var(--accent); }
  .home-nav-name { display:none; font-size:18px; font-weight:800; color:var(--fg); text-decoration:none; white-space:nowrap; margin-right:10px; }
  .home-nav-name span { color:var(--accent); }
  .home-nav.past-title .home-nav-name { display:block; }
  .menu-tools, .home-theme { display:none; }
  @media (min-width:861px) {
    html { scroll-padding-top:60px; }
    /* The bar takes 52px, so the picture gives up more than that: events start higher on a laptop */
    .banner { min-height:200px; padding-top:20px; padding-bottom:18px; }
    .banner-top-tag { display:none; }
    .banner-title { font-size:38px; }
    .day h2 { top:52px; }
    body.map-open #map-view-wrapper { top:62px; }
  }
  @media (max-width:860px) {
    .home-nav { position:absolute; top:10px; right:12px; height:auto; padding:0; background:none; border:0; z-index:6; }
    .home-nav nav, .home-nav .home-nav-name, .home-nav > .hood-menu-btn { display:none !important; }
    .home-nav .hub-more-btn { min-height:44px; padding:0 18px; font-size:15px; color:#fff; background:rgba(12,14,20,.8); border-color:rgba(255,255,255,.28); box-shadow:none; }
    .home-theme { display:grid; place-items:center; width:44px; height:44px; border-radius:50%; border:1px solid rgba(255,255,255,.28); background:rgba(12,14,20,.8); font-size:18px; line-height:1; cursor:pointer; }
    .banner { padding-top:16px !important; }
    .banner .banner-top-tag { display:none; }
    .banner .banner-top-row { position:absolute; bottom:12px; right:12px; width:auto; display:block; }
    body:has(aside.filters.mobile-open) .schedule-bar { display:none !important; }
    .banner .pill-submit-btn { position:relative; min-height:34px; padding:0 14px; font-size:13px; }
    .banner .pill-submit-btn::after { content:""; position:absolute; inset:-5px 0; }
    .banner-meta-pill .weather-label, .banner-meta-pill .pill-venues, .banner .banner-tagline { display:none; }
    .banner-meta-pill { min-height:34px; }
    .banner-title { min-height:34px; line-height:34px; padding-right:150px; white-space:nowrap; font-size:min(19px, 4.8vw) !important; }   /* the whole name fits beside the two buttons */
    .menu-tools { display:flex; align-items:center; justify-content:space-between; gap:10px; margin:18px 0 0; padding-top:14px; border-top:1px solid var(--border); }
    .menu-tools .theme-pill-btn { min-width:44px; min-height:44px; }
  }
"""


HOME_JS = event_panel.SWIPE_JS + event_panel.PREVIEW_JS + r"""
    // ---- ux_home.py ----
    const uxEl = id => document.getElementById(id);
    const uxCalm = () => window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    const uxScrollTo = (el, block) => el && el.scrollIntoView({ behavior: uxCalm() ? 'auto' : 'smooth', block: block || 'start' });
    const UX_STOP = new Set(['a', 'an', 'and', 'at', 'for', 'in', 'of', 'on', 'the', 'to', 'with']);
    const UX_SHORT = { jp: 'jamaica plain', southie: 'south boston', eastie: 'east boston', dot: 'dorchester', rozzie: 'roslindale', camberville: 'cambridge', mfa: 'museum of fine arts', ica: 'institute of contemporary art' };

    function uxWords(text) {
      return (String(text || '').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g, '')
        .replace(/['\u2019\u2018`]/g, '').replace(/\bboardgam/g, 'board gam').match(/[a-z0-9]+/g)) || [];
    }
    function uxQueryWords(text) {
      const all = uxWords(text);
      const real = all.filter(w => !UX_STOP.has(w));
      return real.length ? real : all;
    }
    // Local names people type for a place, tried next to the words themselves
    const uxLongName = words => words.flatMap(w => UX_SHORT[w] ? UX_SHORT[w].split(' ').filter(x => !UX_STOP.has(x)) : [w]);
""" + near_words.JS + r"""    // Every word must start some word of the card, in any order.
    function uxCardMatches(li, m, query) {
      if (!m.text) m.text = ' ' + uxWords(li.textContent + ' ' + (CITY_LABELS_MAP[li.dataset.city] || '')).join(' ');
      return query.every((w, i) => m.text.includes(' ' + w) || nearWord(m.text.slice(1), w, i, query));
    }

    // ---- Search every date ----
    let uxIndex = null, uxIndexLoad = null, uxRun = 0, uxShowDays = 0, uxLoose = false, uxLastQuery = '';
    const uxCards = new Map();   // date -> cards of that day, in page order

    function uxSearchAll() {
      return !!uxIndexUrl && !uxViewOnly && !starredOnly && uxQueryWords(searchInput.value).length > 0;
    }
    function uxLoadIndex() {
      if (!uxIndexLoad) uxIndexLoad = fetch(uxIndexUrl).then(r => { if (!r.ok) throw new Error('index'); return r.text(); }).then(text => {
        const lines = text.split('\n');
        let start = 0;
        const days = lines[0].split(' ').filter(Boolean).map(x => {
          const i = x.lastIndexOf(':'), n = parseInt(x.slice(i + 1), 10), d = { date: x.slice(0, i), start, n };
          start += n;
          return d;
        });
        const rows = lines.slice(1).map(l => l.split('\t'));
        uxIndex = { days, total: start, words: rows.map(r => r[0]), rows };
        return uxIndex;
      }).catch(err => { uxIndexLoad = null; throw err; });
      return uxIndexLoad;
    }
    function uxMark(list, value, into) {
      if (!list) return;
      let id = -1;
      list.split(',').forEach(d => { id += parseInt(d, 36); if (into[id] < value) into[id] = value; });
    }
    function uxFind(word, prefix) {
      const { words, rows, total } = uxIndex;
      let lo = 0, hi = words.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (words[mid] < word) lo = mid + 1; else hi = mid; }
      const hit = new Uint8Array(total);
      let any = false;
      for (let i = lo; i < words.length && words[i].startsWith(word); i++) {
        if (!prefix && words[i] !== word && words[i] !== word + 's') continue;
        any = true;
        uxMark(rows[i][1], 2, hit);
        uxMark(rows[i][2], 1, hit);
      }
      return any ? hit : null;
    }
    // Events where the word is written as two or three ("sidequest" for Side Quest), or null. least: the letters it must
    // have of the last one, unless that's all of it (near_words.py has the rule)
    function uxSplit(word, least) {
      const { words, rows, total } = uxIndex, hit = new Uint8Array(total), done = new Set();
      if (word.length < 5) return null;
      let lo = 0, hi = words.length, any = false;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (words[mid] < '~' + word) lo = mid + 1; else hi = mid; }
      for (let i = lo; i < words.length && words[i].startsWith('~' + word); i++) {
        const [run, ends] = words[i].slice(1).split(' '), all = ends.split(',').map(Number).concat(run.length);
        const cuts = all.filter(c => c < word.length), past = word.length - cuts[cuts.length - 1];
        const whole = all.includes(word.length) || (all.includes(word.length + 1) && run[word.length] === 's');
        if (!cuts.length || (past < least && !(whole && past > 1))) continue;
        if (rows[i][1]) { any = true; uxMark(rows[i][1], 2, hit); continue; }
        const parts = cuts.concat(word.length).map((c, n) => word.slice(n ? cuts[n - 1] : 0, c));
        if (done.has(cuts.join())) continue;
        done.add(cuts.join());
        const sets = parts.map((p, n) => (UX_STOP.has(p) ? 0 : uxFind(p, n === parts.length - 1 && !whole))).filter(s => s !== 0);
        if (sets.every(Boolean)) for (let id = 0; id < total; id++) if (sets.every(s => s[id] === 2)) { any = true; hit[id] = 2; }
      }
      return any ? hit : null;
    }
    // The last resort for a word nothing has: the two words in it that most events have between them
    function uxTwoWords(word) {
      let best = null, most = 0;
      for (let k = 2; word.length > 4 && k <= word.length - 2; k++) {
        const a = uxFind(word.slice(0, k), false), b = a && uxFind(word.slice(k), false);
        if (!b) continue;
        const set = a.map((v, i) => (v === 2 && b[i] === 2 ? 2 : 0)), n = set.reduce((s, v) => s + (v ? 1 : 0), 0);
        if (n > most) { most = n; best = { words: word.slice(0, k) + ' ' + word.slice(k), set }; }
      }
      return best;
    }
    const uxBoth = (a, b) => (a && b ? a.map((v, i) => Math.max(v, b[i])) : a || b);
    // Edits needed to turn a into b (a swap of neighbours counts once), or max + 1 when too far.
    function uxDistance(a, b, max) {
      if (Math.abs(a.length - b.length) > max) return max + 1;
      let before = null, prev = Array.from({ length: b.length + 1 }, (_, i) => i);
      for (let i = 1; i <= a.length; i++) {
        const row = [i];
        let best = i;
        for (let j = 1; j <= b.length; j++) {
          let v = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
          if (before && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, before[j - 2] + 1);
          row.push(v);
          if (v < best) best = v;
        }
        if (best > max) return max + 1;
        before = prev; prev = row;
      }
      return prev[b.length];
    }
    function uxNearestWord(word) {
      const max = word.length < 4 ? 0 : word.length < 7 ? 1 : 2;
      if (!max) return null;
      let best = null, score = Infinity;
      uxIndex.words.forEach((w, i) => {
        if (w[0] === ':' || w[0] === '~' || w[0] === '=' || w.length < 3) return;
        const d = uxDistance(word, w, max);
        if (d > max) return;
        const s = d * 1e6 + (w[0] === word[0] ? 0 : 5e5) - Math.min(uxIndex.rows[i][1].length, 4e5);
        if (s < score) { score = s; best = w; }
      });
      return best;
    }
    // The area, category and style filters, as a test on the index. key: '' when none is on.
    const uxSlug = t => uxWords(t).join('-');
    function uxNarrow() {
      const on = boxes => Array.from(boxes).filter(b => b.checked).map(b => b.value);
      const cities = on(cityBoxes), cats = on(catBoxes), genres = on(genreBoxes), arts = on(artsBoxes);
      const byCity = cities.length && cities.length < cityBoxes.length;
      const byHood = uxHoods().length > 0, byCat = isCatFilteredFn(), byLine = activeTransit !== 'all';
      const byGenre = genres.length < genreBoxes.length, byArt = arts.length < artsBoxes.length;
      const anyOf = keys => {
        const hit = new Uint8Array(uxIndex.total);
        keys.forEach(k => { const h = uxFind(k, false); if (h) h.forEach((v, i) => { if (v) hit[i] = 2; }); });
        return hit;
      };
      const within = (bucket, keys) => {   // only narrows its own category
        const all = anyOf([':b-' + uxSlug(bucket)]), some = anyOf(keys);
        return all.map((v, i) => (v && !some[i] ? 0 : 2));
      };
      const kinds = !byCat ? (byGenre || byArt ? 'the styles you picked' : '') : cats.length <= 2 ? cats.join(' + ') : `${cats.length} categories`;
      return {
        key: [byCity ? cities : '', byHood ? activeSubarea : '', byCat ? cats : '', byGenre ? genres : '', byArt ? arts : '', byLine ? activeTransit : ''].join('|').replace(/^\|+$/, ''),
        where: byCity || byHood || byLine ? uxEl('area-label').textContent : '', kinds,
        sets() {
          const out = [];
          if (byCity) out.push(anyOf(cities.map(c => ':c-' + c)));
          if (byHood) { const at = new Set(uxHoods().map(h => uxHoodCity[h])); out.push(anyOf([...uxHoods().map(h => ':s-' + h), ...cities.filter(c => !at.has(c)).map(c => ':c-' + c)])); }
          if (byLine) out.push(anyOf([':t-' + activeTransit]));
          if (byCat) out.push(anyOf(cats.map(c => ':b-' + uxSlug(c))));
          if (byGenre) out.push(within(MUSIC_BUCKET, genres.map(g => ':g-' + g)));
          if (byArt) out.push(within(ARTS_BUCKET, uxIndex.words.filter(w => w.startsWith(':k-') && arts.includes(artKey(w.slice(3))))));
          return out;
        },
      };
    }
    const uxOne = w => (w.length > 3 && /[^s]s$/.test(w) ? w.slice(0, -1) : w);
    // Events with the two words side by side, or null when it isn't a phrase the index knows (ux_home.py phrase_rows)
    function uxPhrase(a, b) {
      const { words, rows, total } = uxIndex, key = '=' + uxOne(a) + ' ' + uxOne(b);
      let lo = 0, hi = words.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (words[mid] < key) lo = mid + 1; else hi = mid; }
      if (words[lo] !== key) return null;
      const hit = new Uint8Array(total);
      uxMark(rows[lo][1], 2, hit);
      uxMark(rows[lo][2], 1, hit);
      return hit;
    }
    // strong: every word is in the title, venue, area or category, or the description has it as typed: the whole word
    // ("drag", not "dragon"), and a known phrase side by side ("book club", not "book your club table"). weak: the rest.
    // "free" in a description is often a free drink or free before 11, and the Free filter knows better.
    function uxLookup(query, narrow) {
      const used = [], fixed = [];
      const found = query.map((w, i) => uxBoth(uxFind(w, i === query.length - 1) || uxFind(w, true), uxSplit(w, 4)));
      // Typed apart, listed as one word: "pop up" for Popup, "house of yes" for HouseOfYes
      const joint = (ws, from, to, last) => {
        const run = ws.join(''), end = ws[ws.length - 1].length;
        if (ws.length < 2 || run.length < 5 || ws[0].length < 2 || end < 2) return;
        const set = uxFind(run, last && end > 3);
        if (set) for (let i = from; i <= to; i++) found[i] = uxBoth(found[i], set);
      };
      query.slice(1).forEach((w, i) => joint([query[i], w], i, i + 1, i + 2 === query.length));
      joint(uxWords(searchInput.value).filter((w, i) => i || !UX_STOP.has(w)), 0, query.length - 1, true);
      query.slice(1).forEach((w, i) => {   // "board games" finds "Board Game Night"
        const set = uxPhrase(query[i], w);
        if (set) { found[i] = uxBoth(found[i], set); found[i + 1] = uxBoth(found[i + 1], set); }
      });
      const sets = query.map((w, i) => {
        let set = found[i] || uxSplit(w, 2) || (w.length > 6 && w.startsWith('the') && (uxSplit(w.slice(3), 4) || uxFind(w.slice(3), false)));
        if (!set) {
          const near = uxNearestWord(w);
          if (near) { fixed.push([w, near]); set = uxFind(near, false); w = near; }
        }
        if (!set) {
          const two = uxTwoWords(w);
          if (two) { fixed.push([w, two.words]); set = two.set; w = two.words; }
        }
        used.push(w);
        return set;
      });
      const flags = [];
      if (freeOnlyChk && freeOnlyChk.checked) flags.push(':free');
      if (lgbtqOnlyChk && lgbtqOnlyChk.checked) flags.push(':lgbtq');
      if (featuredOnly) flags.push(':pick');
      if (uxUnder20) flags.push(':under20');
      flags.forEach(f => sets.push(uxFind(f, false)));
      sets.push(...narrow.sets());
      const strong = [], weak = [], whole = used.map(w => uxFind(w, false)), pairs = used.slice(1).map((w, i) => uxPhrase(used[i], w));
      const asTyped = id => {
        let alone = 0;
        return used.every((w, i) => {
          if (sets[i][id] === 2) return true;
          const beside = [pairs[i - 1], pairs[i]].filter(Boolean);
          if (beside.length) return beside.some(p => p[id]);
          return w !== 'free' && !!whole[i] && !!whole[i][id] && ++alone < 2;
        });
      };
      if (sets.every(Boolean)) {
        for (let id = 0; id < uxIndex.total; id++) {
          let min = 2;
          for (const s of sets) if (s[id] < min) { min = s[id]; if (!min) break; }
          if (min === 2 || (min === 1 && asTyped(id))) strong.push(id); else if (min === 1) weak.push(id);
        }
      }
      return { used, fixed, strong, weak };
    }
    // The day's cards in the order the index counted them (a card added from the submit form has no data-id).
    async function uxDayCards(date) {
      if (uxCards.has(date)) return uxCards.get(date);
      const pick = date === 'onview' ? '.on-view' : date === 'tba' ? '[data-date="tba"]:not(.on-view)' : `[data-date="${date}"]`;
      let day = document.querySelector(`main > .day${pick}`);
      if (!day) {
        const holder = document.createElement('template');
        holder.innerHTML = await dayText(date);
        day = holder.content.querySelector('.day');
      }
      const cards = day ? Array.from(day.querySelectorAll('.cities .event[data-id]')) : [];
      uxCards.set(date, cards);
      return cards;
    }
    function uxCopyCard(li) {
      const c = li.cloneNode(true);
      c.classList.remove('hidden', 'over', 'past-time', 'pin-hot');
      c.querySelectorAll('.show-times').forEach(x => x.remove());
      return c;
    }
    function uxIsOver(li, date) {
      const now = Date.now() / 1000, e = +li.dataset.epoch || 0, end = +li.dataset.endEpoch || 0;
      if (date !== 'tba' && date < todayISO) return !(end > now);
      return !!e && (end ? end <= now : e < now - 10800);
    }
    function uxDayTitle(date) {
      if (date === 'tba') return 'Date to be announced';
      if (date === 'onview') return 'On view now';
      const d = parseISO(date), diff = Math.round((d - parseISO(todayISO)) / 86400000);
      return (diff === 0 ? 'Today · ' : diff === 1 ? 'Tomorrow · ' : '') + `${DAYS_FULL[d.getDay()]}, ${fmtShort(d)}`;
    }
    const uxOpenDays = new Set();
    async function uxRenderSearch() {
      const run = ++uxRun, box = uxEl('search-results'), raw = searchInput.value.trim(), narrow = uxNarrow();
      if (raw + narrow.key !== uxLastQuery) { uxLastQuery = raw + narrow.key; uxShowDays = 0; uxLoose = false; uxOpenDays.clear(); }
      box.hidden = false;
      if (!uxIndex) {
        box.innerHTML = '<p class="search-note" role="status">Searching every date…</p>';
        try { await uxLoadIndex(); } catch (_) {
          if (run !== uxRun) return;
          uxViewOnly = true;   // no index: fall back to filtering what's on the page
          apply();
          return;
        }
        if (run !== uxRun) return;
      }
      let query = uxQueryWords(raw), res = uxLookup(query, narrow);
      const long = uxLongName(query);
      if (long.join() !== query.join()) {   // "jp" finds Jamaica Plain, unless the short name itself finds more
        const other = uxLookup(long, narrow);
        if (other.strong.length > (res.fixed.length ? 0 : res.strong.length)) res = other;
      }
      const loose = uxLoose || !res.strong.length;
      const ids = loose ? res.strong.concat(res.weak).sort((a, b) => a - b) : res.strong;
      const byDay = [];
      let k = 0;
      uxIndex.days.forEach(d => {
        const mine = [];
        while (k < ids.length && ids[k] < d.start + d.n) mine.push(ids[k++] - d.start);
        if (mine.length && (d.date === 'tba' || d.date === 'onview' || d.date >= todayISO)) byDay.push({ date: d.date, mine });
      });
      // Today's list drops shows that are already over, so its count is settled before we print it.
      if (byDay.length && byDay[0].date === todayISO) {
        const cards = await uxDayCards(todayISO);
        if (run !== uxRun) return;
        byDay[0].mine = byDay[0].mine.filter(i => cards[i] && !uxIsOver(cards[i], todayISO));
        if (!byDay[0].mine.length) byDay.shift();
      }
      const total = byDay.reduce((n, d) => n + d.mine.length, 0);
      if (!uxShowDays) { let n = 0; while (uxShowDays < byDay.length && n < 30) n += byDay[uxShowDays++].mine.length; }
      const shown = byDay.slice(0, uxShowDays);
      const cardsByDay = await Promise.all(shown.map(d => uxDayCards(d.date)));
      if (run !== uxRun) return;
      const label = res.used.length && res.fixed.length ? res.used.join(' ') : raw;
      const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? '' : 's'}`;
      const frag = document.createDocumentFragment();
      const head = document.createElement('div');
      head.className = 'search-head';
      head.innerHTML = `<h2>${total ? `${plural(total, 'event')} for “${escapeHTML(label)}”` : `Nothing coming up for “${escapeHTML(label)}”`}</h2>
        <button type="button" class="quick-btn" id="search-scope" aria-pressed="false">Only this view</button>`;
      const note = document.createElement('p');
      note.className = 'search-note';
      const extra = !loose && res.weak.length;
      note.innerHTML = (res.fixed.length ? `No matches for “${escapeHTML(res.fixed.map(f => f[0]).join(' '))}”, so this shows “${escapeHTML(res.fixed.map(f => f[1]).join(' '))}”. ` : '')
        + (narrow.key ? `Every date${narrow.where ? ` in ${escapeHTML(narrow.where)}` : ''}${narrow.kinds ? `, only ${escapeHTML(narrow.kinds)}` : ''}${total ? `, on ${plural(byDay.length, 'date')}` : ''}. <button type="button" class="tag-btn clear" id="search-everywhere">Search all areas and categories</button> `
          : total ? `Every date, area and category, on ${plural(byDay.length, 'date')}. ` : 'Try fewer words, or a venue or neighborhood name. ')
        + (timeFrom !== null || timeTo !== null || [venueBoxes, recurBoxes].some(l => Array.from(l).some(b => !b.checked)) ? 'Venue, hours and repeat filters only work with “Only this view”. ' : '')
        + (extra ? `<button type="button" class="tag-btn clear" id="search-loose">Show ${plural(res.weak.length, 'looser match').replace(/hs$/, 'hes')}</button>` : '');
      head.appendChild(note);
      frag.appendChild(head);
      shown.forEach((d, i) => {
        const sec = document.createElement('section');
        sec.className = 'search-day';
        sec.dataset.date = d.date === 'onview' ? 'tba' : d.date;
        const h = document.createElement('h3');
        h.textContent = uxDayTitle(d.date);
        const ul = document.createElement('ul');
        d.mine.map(n => cardsByDay[i][n]).filter(Boolean).map(uxCopyCard)
          .sort((a, b) => (+a.dataset.epoch || 9e12) - (+b.dataset.epoch || 9e12)).forEach(c => ul.appendChild(c));
        sec.append(h, ul);
        const cards = Array.from(ul.children), DAY_MAX = 25;
        if (cards.length > DAY_MAX + 3 && !uxOpenDays.has(d.date)) {
          const rest = cards.slice(DAY_MAX), btn = document.createElement('button');
          rest.forEach(c => { c.hidden = true; c.classList.add('over'); });
          btn.type = 'button'; btn.className = 'bucket-more';
          btn.textContent = `Show ${rest.length} more on ${uxDayTitle(d.date)}`;
          btn.addEventListener('click', () => { uxOpenDays.add(d.date); rest.forEach(c => { c.hidden = false; c.classList.remove('over'); }); btn.remove(); });
          sec.appendChild(btn);
        }
        markStars(sec);
        frag.appendChild(sec);
      });
      if (shown.length < byDay.length) {
        const rest = byDay.slice(shown.length).reduce((n, d) => n + d.mine.length, 0);
        const more = document.createElement('button');
        more.type = 'button'; more.id = 'search-more'; more.className = 'bucket-more';
        more.textContent = `Show ${rest.toLocaleString()} more, from ${uxDayTitle(byDay[shown.length].date)}`;
        more.addEventListener('click', () => {
          let n = 0;
          while (uxShowDays < byDay.length && n < 40) n += byDay[uxShowDays++].mine.length;
          uxRenderSearch();
        });
        frag.appendChild(more);
      }
      box.replaceChildren(frag);
      uxEl('search-scope').addEventListener('click', () => { uxViewOnly = true; apply(); searchInput.focus(); });
      const wideBtn = uxEl('search-everywhere');
      if (wideBtn) wideBtn.addEventListener('click', () => {
        cityBoxes.forEach(b => { b.checked = true; }); activeSubarea = 'all'; activeTransit = 'all'; uxSaveArea();
        uxResetCats(); apply(); searchInput.focus();
      });
      const looseBtn = uxEl('search-loose');
      if (looseBtn) looseBtn.addEventListener('click', () => { uxLoose = true; uxShowDays = 0; uxRenderSearch(); });
      uxEl('search-live').textContent = total ? `${plural(total, 'event')} found` : 'No events found';
      if (mapOpen && (leafletMap || glMap)) updateMapMarkers();
    }
    let uxTyping = 0;
    function uxSearchMode() {
      const on = uxSearchAll();
      document.body.classList.toggle('searching', on);
      const box = uxEl('search-results');
      if (!on) { uxRun++; box.hidden = true; box.replaceChildren(); return false; }
      clearTimeout(uxTyping);
      uxTyping = setTimeout(uxRenderSearch, uxIndex ? 120 : 0);
      return true;
    }
    searchInput.addEventListener('focus', () => { if (uxIndexUrl) uxLoadIndex().catch(() => {}); }, { once: true });

    // ---- One list in time order ----
    function uxTimeStream(day, stream, citiesDiv) {
      citiesDiv.style.display = 'none';
      stream.style.display = 'block';
      const cards = Array.from(citiesDiv.querySelectorAll('.event:not(.hidden)')).filter(ev => !ev.closest('.empty'));
      cards.sort((a, b) => (+a.dataset.epoch || 9e12) - (+b.dataset.epoch || 9e12));
      const list = document.createElement('ul');
      list.className = 'time-list';
      const limit = day._timeLimit || 40, now = Date.now() / 1000;
      // What already started folds into one button on top, so the list opens on what's next.
      const lead = uxLead(cards), late = cards.filter(li => uxStarted(li) && !lead.has(li));
      const hiddenLive = day._liveOpen ? 0 : late.length;
      if (hiddenLive) { const cut = new Set(late); cards.splice(0, cards.length, ...cards.filter(li => !cut.has(li))); }
      const moreLive = () => {
        const row = document.createElement('li');
        row.className = 'more-row';
        row.innerHTML = '<button type="button" class="bucket-more"></button>';
        row.firstChild.textContent = `Show ${hiddenLive} that already started`;
        row.firstChild.addEventListener('click', () => { day._liveOpen = true; uxTimeStream(day, stream, citiesDiv); });
        list.appendChild(row);
      };
      if (hiddenLive) moreLive();
      cards.slice(0, limit).forEach(li => {
        const c = li.cloneNode(true);
        c.classList.remove('over');
        list.appendChild(c);
      });
      stream.replaceChildren(list);
      if (cards.length > limit) {
        const more = document.createElement('button');
        more.type = 'button'; more.className = 'bucket-more';
        more.textContent = `Show ${Math.min(60, cards.length - limit)} more of ${cards.length - limit}`;
        more.addEventListener('click', () => { day._timeLimit = limit + 60; uxTimeStream(day, stream, citiesDiv); });
        stream.appendChild(more);
      }
    }
    function uxSetOrder(time) {
      uxByTime = time;
      if (nearMeActive) setNearMe(false); else apply();
      stateToHash();
    }

    // ---- First ten per category ----
    const UX_LIMIT = 10;
    // Started over half an hour ago: too late to make it, so it doesn't use up one of the first ten.
    // (Not when the visitor asked to see earlier events.)
    const uxStarted = li => { const e = +li.dataset.epoch || 0; return !showPastToday && e > 0 && e < Date.now() / 1000 - 1800; };
    // The first ten still to come, in time order; the latest started ones fill in when fewer are left.
    function uxLead(list) {
      const next = list.filter(li => !uxStarted(li)), started = list.filter(uxStarted);
      const fill = Math.max(0, UX_LIMIT - next.length);
      return new Set([...(fill ? started.slice(-fill) : []), ...next.slice(0, UX_LIMIT)]);
    }
    // After midnight the day opens on today. Last night's events that may still be going (stillLiveFromYesterday
    // in apply()) wait behind one line under today's heading. They show without a tap only when today has
    // nothing to show, so nothing is out of reach. Returns how many it put away.
    function uxFoldLastNight(yesterdayISO, loading) {
      const find = iso => daySections.find(d => d.dataset.date === iso);
      const on = d => !!d && !d.classList.contains('out-of-week') && !d.classList.contains('empty');
      const night = find(yesterdayISO), today = find(todayISO);
      const count = on(night) ? parseInt(night.querySelector('h2 .count').textContent, 10) || 0 : 0;
      const canFold = count > 0 && !starredOnly && (timeFilter === 'today' || timeFilter === 'all' || showAll) && (on(today) || loading);
      const fold = canFold && !uxLastNightOpen;
      if (fold) night.classList.add('out-of-week');
      let bar = uxEl('last-night-bar');
      if (canFold && today) {
        if (!bar) {
          bar = document.createElement('div');
          bar.id = 'last-night-bar';
          bar.className = 'past-events-banner';
          bar.innerHTML = '<div class="past-banner-info"><span class="past-banner-text"></span></div>'
            + '<div class="past-banner-actions"><button type="button" class="past-banner-btn" id="btn-last-night"></button></div>';
          bar.querySelector('button').addEventListener('click', () => {
            uxLastNightOpen = !uxLastNightOpen;
            apply();
            uxScrollTo(find(uxLastNightOpen ? fmtISO(addDays(parseISO(todayISO), -1)) : todayISO));
          });
        }
        if (bar.parentElement !== today) today.querySelector('h2').insertAdjacentElement('afterend', bar);
        bar.querySelector('.past-banner-text').innerHTML = `<strong>${count}</strong> event${count === 1 ? '' : 's'} from last night may still be going`;
        const btn = bar.querySelector('button');
        btn.textContent = uxLastNightOpen ? 'Hide them' : 'Show them';
        btn.setAttribute('aria-expanded', uxLastNightOpen ? 'true' : 'false');
        bar.style.display = 'flex';
      } else if (bar) bar.style.display = 'none';
      return fold ? count : 0;
    }

    function uxLimitBucket(bucket, shown) {
      const full = bucket._open || starredOnly || shown.length <= UX_LIMIT + 2;
      const lead = full ? null : uxLead(shown);
      shown.forEach(li => {
        const over = !full && !lead.has(li);
        if (li.classList.contains('over') !== over) li.classList.toggle('over', over);
      });
      let btn = bucket._more;
      if (full) { if (btn) btn.hidden = true; return; }
      if (!btn) {
        btn = bucket._more = document.createElement('button');
        btn.type = 'button';
        btn.className = 'bucket-more';
        btn.addEventListener('click', () => {
          // Opens for good (no "show fewer"). Earlier events appear above, so hold the last visible card still:
          // Safari doesn't do that by itself.
          const list = bucket._shown, last = list.filter(li => !li.classList.contains('over')).pop();
          const next = list[list.indexOf(last) + 1], top = last ? last.getBoundingClientRect().top : 0;
          bucket._open = true;
          uxLimitBucket(bucket, list);
          if (last) window.scrollBy({ top: last.getBoundingClientRect().top - top, behavior: 'instant' });
          const link = (next || last || bucket).querySelector('.what > a');
          if (link) link.focus({ preventScroll: true });
        });
        bucket.appendChild(btn);
      }
      bucket._shown = shown;
      btn.hidden = false;
      const name = bucket.querySelector('.bucket-name').textContent;
      const late = shown.filter(li => uxStarted(li) && !lead.has(li)).length;
      btn.textContent = `Show ${shown.length - UX_LIMIT} more in ${name}`;
      if (late) { const n = document.createElement('small'); n.textContent = `${late} already started`; btn.append(' ', n); }
    }
    // Same show, same place, same day: the next start is the card, the others sit beside its time.
    // The other showtimes of the same show tonight, each linking to its own tickets.
    function uxShowTimes(li, others) {
      const when = li.querySelector('.venue-tag');
      let el = when.querySelector('.show-times');
      const alt = when.querySelector('.when-alt:not(.show-times)');
      if (!others.length) { if (el) el.remove(); li.classList.remove('has-shows'); return; }
      const times = others.map(o => {
        const a = o.li.querySelector('.what a'), oAlt = o.li.querySelector('.when-alt:not(.show-times)');
        return { t: o.t, mins: o.mins, url: a ? a.href : '', more: oAlt ? oAlt.textContent.replace(/^\s*also\s*/i, '') : '' };
      }).sort((a, b) => a.mins - b.mins);
      if (!el) { el = document.createElement('span'); el.className = 'when-alt show-times'; (when.querySelector('.vt2') || when).insertBefore(el, when.querySelector('.cal-btn')); }
      const seen = new Set(), parts = [];
      const add = (t, url) => {
        const key = t.replace(':00', '').trim();
        if (!key || seen.has(key)) return;
        seen.add(key);
        const c = key.match(/(\d+)(?::(\d+))?\s*([ap])/i);
        parts.push([c ? (c[1] % 12 + (/p/i.test(c[3]) ? 12 : 0)) * 60 + (+c[2] || 0) : 9999, url ? `<a href="${escapeHTML(url)}" target="_blank" rel="noopener">${escapeHTML(key)}</a>` : escapeHTML(key)]);
      };
      times.forEach(o => { add(o.t, o.url); o.more.split(',').forEach(x => add(x, o.url)); });
      const own = li.querySelector('.what a');
      if (alt) alt.textContent.replace(/^\s*also\s*/i, '').split(',').forEach(x => add(x, own ? own.href : ''));
      el.innerHTML = 'also ' + parts.sort((a, b) => a[0] - b[0]).map(p => p[1]).join(', ');
      li.classList.add('has-shows');
    }

    // ---- Filter tags ----
    function uxResetCats() {
      activeGenre = 'all';
      catBoxes.forEach(b => { b.checked = isDefaultCat(b); });
      genreBoxes.forEach(b => { b.checked = true; });
      artsBoxes.forEach(b => { b.checked = true; });
      syncSubgenreUI(); saveCatsState();
    }
    function uxTags() {
      const tags = [];
      // A filter the buttons on top already show as on gets no tag of its own.
      const wide = !window.matchMedia('(max-width: 860px)').matches;
      const add = (label, off) => tags.push([label, off]);
      const some = (boxes, all, word) => {
        const on = Array.from(boxes).filter(b => b.checked);
        return on.length && on.length <= 2 ? on.map(b => all(b)).join(' + ') : `${boxes.length - on.length} ${word} hidden`;
      };
      const q = searchInput.value.trim();
      if (q) add(`“${q}”`, () => { searchInput.value = ''; });
      if (!wide && freeOnlyChk && freeOnlyChk.checked) add('Free', () => { freeOnlyChk.checked = false; });
      if (!wide && uxUnder20) add('Under $20', () => { uxUnder20 = false; });
      if (featuredOnly) add('Highlights', () => { featuredOnly = false; });
      if (popularOnly) add('Popular', () => { popularOnly = false; });
      if (lgbtqOnlyChk && lgbtqOnlyChk.checked) add('LGBTQ+', () => { lgbtqOnlyChk.checked = false; });
      if (activeTransit !== 'all') add(uxLine(), () => { activeTransit = 'all'; });
      if (!wide && (timeFrom !== null || timeTo !== null)) add(timeRangeLabel() || 'Time of day', () => { setTimeRange(null, null, true); });
      if (isCatFilteredFn()) add(some(catBoxes, b => b.value, 'categories'), uxResetCats);
      else {
        const label = b => (b.closest('label').textContent || b.value).replace(/\s*\d[\d,]*\s*$/, '').trim();
        if (Array.from(genreBoxes).some(b => !b.checked)) add(some(genreBoxes, label, 'music styles'), () => { activeGenre = 'all'; genreBoxes.forEach(g => { g.checked = true; }); });
        if (Array.from(artsBoxes).some(b => !b.checked)) add(some(artsBoxes, label, 'arts types'), () => artsBoxes.forEach(a => { a.checked = true; }));
      }
      const venuesOn = Array.from(venueBoxes).filter(b => b.checked);
      if (venuesOn.length < venueBoxes.length) {
        add(venuesOn.length === 1 ? venuesOn[0].value : `${venuesOn.length.toLocaleString()} venues`, () => {
          venueBoxes.forEach(b => { b.checked = true; });
          saveVenuesState();
        });
      }
      if (Array.from(recurBoxes).some(b => !b.checked)) add('Recurrence', () => recurBoxes.forEach(b => { b.checked = true; }));
      const row = uxEl('active-tags');
      row.hidden = !tags.length;
      row.replaceChildren(...tags.map(([label, off]) => {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'tag-btn';
        b.innerHTML = `${escapeHTML(label)}<b aria-hidden="true">×</b>`;
        b.setAttribute('aria-label', `Remove filter: ${label}`);
        b.addEventListener('click', () => { off(); apply(); });
        return b;
      }));
      if (tags.length > 1) {
        const all = document.createElement('button');
        all.type = 'button'; all.className = 'tag-btn clear'; all.textContent = 'Clear all';
        all.addEventListener('click', resetAllFilters);
        row.appendChild(all);
      }
      return tags.length;
    }

    // ---- Area remembered between visits ----
    const UX_AREA_KEY = 'boston_saved_area';
    function uxSaveArea() {
      const cities = Array.from(cityBoxes).filter(b => b.checked).map(b => b.value);
      try {
        if ((!cities.length || cities.length === cityBoxes.length) && activeSubarea === 'all') localStorage.removeItem(UX_AREA_KEY);
        else localStorage.setItem(UX_AREA_KEY, JSON.stringify({ cities, sub: activeSubarea }));
      } catch (_) {}
    }
    function uxRestoreArea() {
      try {
        const saved = JSON.parse(localStorage.getItem(UX_AREA_KEY) || 'null');
        const known = saved && Array.isArray(saved.cities) ? saved.cities.filter(c => c in CITY_LABELS_MAP) : [];
        if (!known.length) return;
        cityBoxes.forEach(b => { b.checked = known.includes(b.value); });
        activeSubarea = typeof saved.sub === 'string' ? saved.sub : 'all';
        uxFixHoods(true);
      } catch (_) {}
    }
    document.addEventListener('click', e => {
      if (e.target.closest && e.target.closest('#location-chips .loc-chip, #subarea-chips-bar .sub-chip, #city-all, #city-none')) setTimeout(uxSaveArea, 0);
    });
    cityBoxes.forEach(b => b.addEventListener('change', uxSaveArea));

    // ---- Called at the end of every apply() ----
    function uxSync(total) {
      const searching = document.body.classList.contains('searching');
      const n = uxTags();
      if (mobileBadge) { mobileBadge.textContent = n ? n : ''; mobileBadge.style.color = ''; }
      document.querySelectorAll('[data-when]').forEach(b => {
        const on = !searching && !starredOnly && b.dataset.when === timeFilter && (timeFilter !== 'week' || fmtISO(anchor) === todayISO);
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      const today = document.querySelector('[data-when="today"]');
      if (today) today.textContent = uxHour(Date.now()) >= 17 ? 'Tonight' : 'Today';
      [['quick-free', freeOnlyChk && freeOnlyChk.checked], ['quick-picks', featuredOnly],
       ['quick-lgbtq', lgbtqOnlyChk && lgbtqOnlyChk.checked], ['quick-under20', uxUnder20]].forEach(([id, on]) => uxEl(id).setAttribute('aria-pressed', on ? 'true' : 'false'));
      uxEl('area-label').textContent = uxAreaLabel();
      transitChips.forEach(chip => uxLight(chip, chip.dataset.transit === activeTransit));
      subareaBar.classList.toggle('has-chips', !!subareaBar.innerHTML && !!renderedSubareaCity);
      uxEl('btn-view-list').classList.toggle('active', !nearMeActive && !uxByTime);
      uxEl('btn-by-time').classList.toggle('active', !nearMeActive && uxByTime);
      if (mobileClose) mobileClose.textContent = searching ? 'Show results' : `Show ${total.toLocaleString()} event${total === 1 ? '' : 's'}`;
    }

    document.querySelectorAll('[data-when]').forEach(b => b.addEventListener('click', () => {
      rangeStart = rangeEnd = null;
      starredOnly = false;
      timeFilter = b.dataset.when;
      showAll = false;
      anchor = parseISO(todayISO);
      if (timeFilter === 'tomorrow') anchor = addDays(anchor, 1);
      calMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      // A date button is a request to look at that date, so a search in progress makes way
      if (document.body.classList.contains('searching')) searchInput.value = '';
      apply();
    }));
    const uxFlip = (id, box) => uxEl(id).addEventListener('click', () => { box.checked = !box.checked; apply(); });
    uxFlip('quick-free', freeOnlyChk);
    uxEl('quick-picks').addEventListener('click', () => { featuredOnly = !featuredOnly; apply(); });
    uxFlip('quick-lgbtq', lgbtqOnlyChk);
    uxEl('quick-under20').addEventListener('click', () => { uxUnder20 = !uxUnder20; apply(); });
    uxEl('btn-by-time').addEventListener('click', () => uxSetOrder(true));
    uxEl('btn-view-list').addEventListener('click', () => { if (uxByTime) uxSetOrder(false); });
    uxEl('area-toggle').addEventListener('click', e => {
      const open = uxEl('home-bar').classList.toggle('area-open');
      e.currentTarget.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    // Hours only filter; the order of the list is its own choice.
    document.querySelectorAll('[data-window]').forEach(b => b.addEventListener('click', () => setTimeRange(...b.dataset.window.split('-'))));

    // ---- Phone layout: what doesn't fit in two rows of buttons moves into the Filters sheet, and the banner's
    // theme and Add Event buttons into the More menu. A wide window gets everything back where it was.
    const uxMoved = [];
    const uxPhone = window.matchMedia('(max-width: 860px)');
    const uxSheet = document.createElement('div');
    uxSheet.className = 'filter-group sheet-view';
    uxSheet.innerHTML = '<h3>Sort the list</h3><h3>Only show</h3><div class="sheet-row"></div>';
    const uxSheetSort = document.createElement('div');
    const uxTools = document.createElement('div');
    uxTools.className = 'menu-tools';
    // On a computer the ways to sort and show the list are in one View menu, named after the one in use
    let uxLayout = null;
    const uxView = document.createElement('div');
    uxView.className = 'view-menu-wrap';
    uxView.innerHTML = '<button type="button" class="quick-btn" id="view-menu-btn" aria-expanded="false" aria-controls="view-menu"></button><div class="view-menu" id="view-menu" hidden></div>';
    const [uxViewBtn, uxViewMenu] = uxView.children;
    const uxViewOpen = on => { uxViewMenu.hidden = !on; uxViewBtn.setAttribute('aria-expanded', on ? 'true' : 'false'); };
    const uxViewName = () => {
      const on = document.querySelector('.view-toggle .view-btn.active');
      uxViewBtn.textContent = `View: ${nearMeActive ? 'nearest' : (on ? on.textContent.trim() : 'By category').replace('By ', '')} ▾`;
    };
    new MutationObserver(uxViewName).observe(document.querySelector('.view-toggle'), { subtree: true, attributes: true, attributeFilter: ['class'], childList: true, characterData: true });
    uxViewName();
    uxViewBtn.addEventListener('click', () => uxViewOpen(uxViewMenu.hidden));
    uxViewMenu.addEventListener('click', e => { const b = e.target.closest('button'); if (b && b.id !== 'btn-share-filter') uxViewOpen(false); });
    document.addEventListener('click', e => { if (!uxView.contains(e.target)) uxViewOpen(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !uxViewMenu.hidden) { uxViewOpen(false); uxViewBtn.focus(); } });
    function uxPhoneLayout() {
      const home = uxEl('home-nav'), move = (el, to) => {
        if (!el) return;
        const mark = document.createComment('');
        el.before(mark); to.append(el); uxMoved.push([el, mark]);
      };
      const phone = uxPhone.matches;
      if (uxMoved.length && uxLayout !== phone) {
        uxMoved.splice(0).reverse().forEach(([el, mark]) => mark.replaceWith(el));
        uxSheet.remove(); uxTools.remove(); uxView.remove();
      }
      if (uxMoved.length) return;
      uxLayout = phone;
      const quick = document.querySelector('.home-bar .quick-row');
      // Simple view, distance and the map, on the page itself
      ['btn-simple-view', 'btn-near-me', 'btn-drop-pin', 'btn-view-map'].forEach(id => move(uxEl(id), quick));
      if (!phone) {
        quick.append(uxView);
        move(document.querySelector('main > .view-switch-bar'), uxViewMenu);
      } else {
        sidebarFilters.querySelector('.filter-group').before(uxSheet);
        const row = uxSheet.querySelector('.sheet-row');
        move(document.querySelector('.home-bar [data-when="week"]'), row);
        move(uxEl('timeframe-toggle-btn'), row);
        move(uxEl('quick-under20'), row);
        move(customTimeRangeDiv, uxSheet);
        uxSheet.querySelector('h3').after(uxSheetSort);
        move(document.querySelector('main > .view-switch-bar'), uxSheetSort);
        if (home) {
          uxEl('hub-more').append(uxTools);
          move(document.querySelector('.banner .theme-toggle-wrap'), uxTools);
        }
      }
    }
    uxPhoneLayout();
    uxPhone.addEventListener('change', uxPhoneLayout);
    // The sheet stays open while you choose; its "Show N events" button closes it.
    // Dark or light in one tap; the other looks are in the More menu
    if (uxEl('home-theme')) {
      const sw = uxEl('home-theme'), root = document.documentElement;
      const face = () => { sw.textContent = root.getAttribute('data-theme') === 'light' ? '🌙' : '☀️'; };
      sw.addEventListener('click', () => setTheme(root.getAttribute('data-theme') === 'light' ? 'classic' : 'light', true));
      new MutationObserver(face).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
      face();
    }
    if (uxEl('home-nav')) {
      const name = document.querySelector('.home-nav-name');
      new IntersectionObserver(([x]) => {
        const past = !x.isIntersecting && x.boundingClientRect.top < 60;
        uxEl('home-nav').classList.toggle('past-title', past);
        name.tabIndex = past ? 0 : -1;
      }, { rootMargin: '-52px 0px 0px 0px' }).observe(document.querySelector('.banner-title'));
      name.addEventListener('click', e => { e.preventDefault(); window.scrollTo({ top: 0, behavior: uxCalm() ? 'auto' : 'smooth' }); });
    }

    // The phone's day headings and time marks stick below the bar, whatever its height is.
    // While a day scrolls by, its heading says which area and category you're in, with the filters one tap away.
    let uxHead = null, uxHeadWait = false;
    function uxHeadNow() {
      uxHeadWait = false;
      const top = uxPhone.matches || !uxEl('home-nav') ? 0 : 52;
      const day = document.body.classList.contains('searching') ? null
        : daySections.find(d => { const r = d.getBoundingClientRect(); return r.height && r.top < top - 20 && r.bottom > top + 90; });
      const h2 = day ? day.querySelector('h2') : null;
      if (uxHead && uxHead !== h2) { uxHead.classList.remove('stuck'); uxHead = null; }
      if (!h2) return;
      let now = h2._now;
      if (!now || !now.isConnected) {
        now = h2._now = document.createElement('span');
        now.className = 'h2-now';
        now.innerHTML = '<b class="h2-day"></b><span class="h2-area"></span><span class="h2-cat"></span>';
        const f = document.createElement('button');
        f.type = 'button'; f.className = 'h2-filter'; f.textContent = 'Filters';
        f.addEventListener('click', () => mobileToggle.click());
        h2.append(now, f);
      }
      const line = top + h2.offsetHeight + 24;
      let bucket = null;
      if (!uxByTime && !nearMeActive) day.querySelectorAll('.city-section:not(.empty) .bucket:not(.empty)').forEach(b => {
        const r = b.getBoundingClientRect();
        if (r.height && r.top <= line) bucket = b;
      });
      const pill = bucket && bucket.closest('.city-section').querySelector('.city-pill');
      const area = pill && !(uxHoods().length === 1 && uxCities().length === 1) ? pill.textContent.trim() : uxEl('area-label').textContent;
      const set = (el, t) => { if (el.textContent !== t) el.textContent = t; };
      set(now.children[0], uxDayWord(day.dataset.date, 0));
      set(now.children[1], area);
      set(now.children[2], bucket ? bucket.querySelector('.bucket-name').textContent : '');
      now.children[2].style.color = bucket ? bucket.style.getPropertyValue('--accent') : '';
      h2.classList.add('stuck');
      uxHead = h2;
    }
    addEventListener('scroll', () => { if (!uxHeadWait) { uxHeadWait = true; requestAnimationFrame(uxHeadNow); } }, { passive: true });
    window.addEventListener('resize', uxHeadNow);

    document.querySelector('.skip-link').addEventListener('click', e => {
      e.preventDefault();   // the address after # holds the filters, so don't replace it
      const main = uxEl('main');
      main.focus({ preventScroll: true });
      main.scrollIntoView();
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && sidebarFilters.classList.contains('mobile-open')) { mobileClose.click(); mobileToggle.focus(); }
    });

    // ---- Calendar menu ----
    const uxMenu = uxEl('cal-menu');
    let uxMenuFor = null;
    function uxCloseMenu(refocus) {
      if (uxMenu.hidden) return;
      uxMenu.hidden = true;
      if (uxMenuFor) { uxMenuFor.setAttribute('aria-expanded', 'false'); if (refocus) uxMenuFor.focus(); }
      uxMenuFor = null;
    }
    function uxCalTimes(li) {
      const day = (li.closest('[data-date]') || {}).dataset || {};
      const e = +li.dataset.epoch || 0;
      if (e) return { start: new Date(e * 1000), end: new Date((+li.dataset.endEpoch || e + 7200) * 1000) };
      if (!day.date || day.date === 'tba') return null;
      return { allDay: day.date.replace(/-/g, ''), next: fmtISO(addDays(parseISO(day.date), 1)).replace(/-/g, '') };
    }
    function uxIcsText(events) {
      const nl = '\r\n', esc = s => String(s || '').replace(/\\/g, '\\\\').replace(/\r?\n/g, ' ').replace(/([,;])/g, '\\$1');
      const stamp = toCalUTC(new Date());
      return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Wicked Boston Events//EN', ...events.flatMap(ev => [
        'BEGIN:VEVENT', `UID:${ev.start ? toCalUTC(ev.start) : ev.allDay}-${uxWords(ev.title).join('-').slice(0, 60)}@${location.hostname || 'events'}`, `DTSTAMP:${stamp}`,
        ...(ev.start ? [`DTSTART:${toCalUTC(ev.start)}`, `DTEND:${toCalUTC(ev.end)}`] : [`DTSTART;VALUE=DATE:${ev.allDay}`, `DTEND;VALUE=DATE:${ev.next}`]),
        `SUMMARY:${esc(ev.title)}`, `LOCATION:${esc(ev.venue)}`, `DESCRIPTION:${esc(ev.url)}`, ...(ev.url ? [`URL:${String(ev.url).replace(/\s/g, '')}`] : []), 'END:VEVENT']),
        'END:VCALENDAR', ''].join(nl);
    }
    function uxSaveIcs(events, name) {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([uxIcsText(events)], { type: 'text/calendar;charset=utf-8' }));
      a.download = `${uxWords(name).join('-').slice(0, 60) || 'event'}.ics`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    }
    document.addEventListener('click', e => {
      const btn = e.target.closest && e.target.closest('.cal-btn');
      if (!btn) { if (!e.target.closest || !e.target.closest('#cal-menu')) uxCloseMenu(false); return; }
      e.preventDefault();
      if (uxMenuFor === btn) { uxCloseMenu(true); return; }
      uxCloseMenu(false);
      uxMenuFor = btn;
      btn.setAttribute('aria-expanded', 'true');
      uxMenu.hidden = false;
      const r = btn.getBoundingClientRect(), w = uxMenu.offsetWidth, h = uxMenu.offsetHeight;
      uxMenu.style.left = `${Math.max(8, Math.min(r.right - w, document.documentElement.clientWidth - w - 8)) + scrollX}px`;
      uxMenu.style.top = `${(r.bottom + h + 8 > innerHeight ? r.top - h - 4 : r.bottom + 4) + scrollY}px`;
      uxMenu.querySelector('button').focus({ preventScroll: true });
    });
    document.addEventListener('keydown', e => {
      if (uxMenu.hidden) return;
      const items = Array.from(uxMenu.querySelectorAll('button')), i = items.indexOf(document.activeElement);
      if (e.key === 'Escape') uxCloseMenu(true);
      else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    });
    uxMenu.addEventListener('click', e => {
      const kind = (e.target.closest('button') || { dataset: {} }).dataset.cal, li = uxMenuFor && uxMenuFor.closest('.event');
      if (!kind || !li) return;
      uxCloseMenu(true);
      uxAddToCal(kind, li);
    });
    function uxAddToCal(kind, li) {
      const m = extractEventMetaFromLi(li), t = uxCalTimes(li);
      if (!t) return;
      const enc = encodeURIComponent;
      if (kind === 'google') {
        const dates = t.start ? `${toCalUTC(t.start)}/${toCalUTC(t.end)}` : `${t.allDay}/${t.next}`;
        window.open(`https://calendar.google.com/calendar/render?action=TEMPLATE&text=${enc(m.title)}&dates=${dates}&details=${enc(m.url)}&location=${enc(m.venue)}`, '_blank', 'noopener');
      } else {
        uxSaveIcs([{ ...m, ...t }], m.title);
      }
    }

    // ---- Event panel: a card opens its details beside the list (a sheet on phones). The ticket link comes first.
    // Cmd/Ctrl-click and middle-click still go straight to the event's own site.
    const uxPanel = document.createElement('dialog');
    uxPanel.className = 'ev-panel';
    uxPanel.setAttribute('aria-labelledby', 'ev-panel-title');
    document.body.appendChild(uxPanel);
    let uxPanelLi = null, uxPanelKey = '', uxPushed = false, uxAudio = null;
    function uxStopAudio() {
      if (!uxAudio) return;
      uxAudio.pause();
      uxAudio.removeAttribute('src');
      uxAudio.load();
      uxAudio = null;
    }
    // The list can be redrawn while the panel is open, so find the card again by its key.
    const uxPanelCard = () => uxPanelLi && uxPanelLi.isConnected ? uxPanelLi
      : Array.from(document.querySelectorAll('.event')).find(li => eventKey(li) === uxPanelKey) || uxPanelLi;
    const uxMiles = (a, b) => {
      const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos((+a.lat + +b.lat) / 2 * r), y = (b.lat - a.lat) * r;
      return Math.hypot(x, y) * 3959;
    };
    const uxTitle = li => { const a = li.querySelector('.what > a'); return a ? a.textContent.trim() : Array.from(li.querySelector('.what').childNodes).filter(n => n.nodeType === 3).map(n => n.nodeValue).join(' ').trim(); };
    const uxWhen = li => Array.from(li.querySelector('.when').childNodes).filter(n => !(n.classList && n.classList.contains('when-alt'))).map(n => n.textContent).join('').trim();
    // The hour in the city (0-23), wherever the visitor is
    function uxHour(ms) { return +new Date(ms).toLocaleString('en-US', { timeZone: UX_TZ, hour: 'numeric', hourCycle: 'h23' }); }
    function uxDayWord(iso, epoch) {
      if (!iso || iso === 'tba') return '';
      if (iso === todayISO) return epoch && uxHour(epoch * 1000) >= 17 ? 'Tonight' : 'Today';
      if (iso === fmtISO(addDays(parseISO(todayISO), 1))) return 'Tomorrow';
      return parseISO(iso).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
    }
    // Up to three others within a mile and a half that start within three hours of this one.
    function uxNearby(li, iso) {
      if (!li.dataset.lat || !iso || iso === 'tba') return [];
      const e = +li.dataset.epoch || 0, seen = new Set([uxTitle(li).toLowerCase()]), now = Date.now() / 1000;
      if (!e) return [];
      return Array.from(document.querySelectorAll(`.day[data-date="${iso}"] .cities .event[data-lat]:not(.hidden)`))
        .map(o => ({ o, t: +o.dataset.epoch || 0, mi: uxMiles(li.dataset, o.dataset) }))
        .filter(x => x.t && Math.abs(x.t - e) <= 10800 && x.t > now - 1800 && x.mi <= 1.5)
        .sort((a, b) => a.mi - b.mi)
        .filter(x => { const k = uxTitle(x.o).toLowerCase(); return !seen.has(k) && seen.add(k); }).slice(0, 3);
    }
    // A small map with a pin that stays bright in dark mode (only the streets are darkened). Leaflet loads when a panel first needs it.
    let evLeaflet = null, evMapOn = null;
    function evLoadLeaflet() {
      if (window.L && L.map) return Promise.resolve();
      const base = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';
      const add = (tag, set) => new Promise((ok, no) => { const el = Object.assign(document.createElement(tag), set); el.onload = ok; el.onerror = no; document.head.appendChild(el); });
      if (!evLeaflet) evLeaflet = Promise.all([add('link', { rel: 'stylesheet', href: base + '.css' }), add('script', { src: base + '.js' })]);
      evLeaflet.catch(() => { evLeaflet = null; });
      return evLeaflet;
    }
    function evDropMap() { if (evMapOn) { evMapOn.remove(); evMapOn = null; } }
    async function evDrawMap(el, lat, lng) {
      evDropMap();
      if (!el) return;
      try { await evLoadLeaflet(); } catch (_) { el.remove(); return; }
      if (!el.isConnected) return;
      evDropMap();
      const touch = matchMedia('(pointer: coarse)').matches;   // a finger on the map scrolls the panel; two fingers zoom it
      evMapOn = L.map(el, { scrollWheelZoom: false, dragging: !touch }).setView([lat, lng], 15);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(evMapOn);
      L.marker([lat, lng], { keyboard: false, interactive: false, icon: L.divIcon({ className: 'ev-pin', iconSize: [34, 44], iconAnchor: [17, 43],
        html: '<svg viewBox="0 0 34 44" width="34" height="44" aria-hidden="true"><path d="M17 42C17 42 31 26 31 16A14 14 0 0 0 3 16C3 26 17 42 17 42Z" fill="#e5322d" stroke="#fff" stroke-width="2.5"/><circle cx="17" cy="16" r="5" fill="#fff"/></svg>' }) }).addTo(evMapOn);
    }

    function uxOpenPanel(li) {
      uxStopAudio();
      const day = li.closest('[data-date]'), iso = day ? day.dataset.date : '', e = +li.dataset.epoch || 0;
      const a = li.querySelector('.what > a'), url = a ? a.href : '', title = uxTitle(li), esc = escapeHTML;
      const price = li.querySelector('.venue-tag .price'), venue = li.querySelector('.venue-link'), hood = li.querySelector('.subarea-tag');
      const alt = li.querySelector('.when-alt.show-times') || li.querySelector('.when-alt');
      const note = li.querySelector('.curator-note'), desc = li.querySelector('.desc'), slug = li.dataset.e;
      const word = uxDayWord(iso, e), near = uxNearby(li, iso), geo = li.dataset;
      let host = '';
      try { host = new URL(url).hostname.replace(/^www\./, ''); } catch (_) {}
      const paid = price && li.dataset.free !== 'true';
      const lat = +geo.lat, lng = +geo.lng;
      uxPanelLi = li; uxPanelKey = eventKey(li);
      uxPanel.innerHTML = `<div class="ev-top"><button type="button" class="ev-x" aria-label="Close">✕</button></div>
        ${slug && geo.pic ? '<div class="ev-pic"></div>' : ''}
        <div class="ev-body">
          <h2 id="ev-panel-title" tabindex="-1">${esc(title)}</h2>
          <p class="ev-when"><b>${esc([word, uxWhen(li)].filter(Boolean).join(', '))}</b>${price ? ` · ${esc(price.textContent.trim())}` : ''}</p>
          ${alt ? `<p class="ev-alt">${alt.innerHTML.replace(/^\s*also\s/, 'Also ')}</p>` : ''}
          <p class="ev-where">${venue ? venue.outerHTML : ''}${hood ? ` ${hood.outerHTML}` : ''}</p>
          ${JSON.parse(geo.h || '[]').map(h => `<p class="ev-host" data-h="${esc(JSON.stringify(h))}">Hosted by ${esc(h[1])}</p>`).join('')}
          <div class="ev-acts">
            ${url ? `<a class="ev-go" href="${esc(url)}" target="_blank" rel="noopener">${paid ? 'Get tickets' : 'Go to event page'}</a>` : ''}
            <button type="button" data-act="save"></button>
            ${li.querySelector('.cal-btn') ? '<button type="button" data-act="cal" aria-expanded="false">Calendar</button>' : ''}
            <button type="button" data-act="share">Share</button>
          </div>
          <div class="ev-cal" hidden><button type="button" data-cal="google">Google Calendar</button><button type="button" data-cal="ics">Apple or Outlook</button></div>
          ${host ? `<p class="ev-src">From ${esc(host)}. Check there before you go: times and prices can change.</p>` : ''}
          ${geo.cat === 'music' ? '<div class="ev-preview" hidden></div>' : ''}
          ${note ? note.outerHTML : ''}
          <p class="ev-about">${desc ? esc(desc.textContent) : ''}</p>
          ${geo.lat ? `<h3>Where</h3><div class="ev-map" role="group" aria-label="Map with a pin at the venue"></div>
            <p class="ev-dir"><a href="https://www.google.com/maps/dir/?api=1&amp;destination=${encodeURIComponent(venue ? venue.textContent.trim() + ' ' : '')}${lat.toFixed(5)}%2C${lng.toFixed(5)}" target="_blank" rel="noopener">Directions</a></p>` : ''}
          ${near.length ? `<h3>Also nearby ${word === 'Tonight' ? 'tonight' : 'around then'}</h3><ul class="ev-near">${near.map((x, i) => `<li><button type="button" data-near="${i}"><b>${esc(uxTitle(x.o))}</b><span>${esc([uxWhen(x.o), (x.o.querySelector('.venue-link') || {}).textContent, x.mi < .05 ? 'same spot' : x.mi.toFixed(1) + ' mi'].filter(Boolean).join(' · '))}</span></button></li>`).join('')}</ul>` : ''}
        </div>`;
      uxPanel._near = near.map(x => x.o);
      uxPanel.querySelectorAll('.venue-map-jump').forEach(x => x.remove());
      uxPanelSaved();
      if (!uxPanel.open) {
        uxPanel.showModal();
        history.pushState(history.state, '');   // the phone's Back button closes the panel
        uxPushed = true;
      }
      uxPanel.scrollTop = 0;
      evDrawMap(uxPanel.querySelector('.ev-map'), lat, lng);
      document.dispatchEvent(new CustomEvent('ev-open', { detail: { slug, title } }));   // follow_pages.py adds its buttons, tally.js counts it
      uxPanel.querySelector('#ev-panel-title').focus({ preventScroll: true });
      if (slug) uxPanelMore(slug, uxPanelKey);
      if (geo.cat === 'music') { const forKey = uxPanelKey; evPreview(uxPanel, title, () => forKey === uxPanelKey, a => { uxAudio = a; }); }
    }
    // The picture, the street and the full description come from the event's own page, fetched only when it's opened.
    async function uxPanelMore(slug, key) {
      const pic = uxPanel.querySelector('.ev-pic');
      let doc = null;
      try {
        const r = await fetch(new URL(`e/${slug}/`, document.baseURI));
        if (r.ok) doc = new DOMParser().parseFromString(await r.text(), 'text/html');
      } catch (_) {}
      if (key !== uxPanelKey || !uxPanel.open) return;
      const hero = doc && doc.querySelector('.ev-hero'), about = doc && doc.querySelector('.about');
      if (pic && !hero) pic.remove();
      if (pic && hero) {
        const img = new Image();
        img.alt = ''; img.referrerPolicy = 'no-referrer';
        img.onerror = () => pic.remove();
        img.onload = () => { if (img.naturalWidth < 400) pic.remove(); };   // a thumbnail, blurry at this size
        img.src = hero.getAttribute('src');
        pic.appendChild(img);
      }
      const box = uxPanel.querySelector('.ev-about');
      if (about && about.textContent.length > box.textContent.length) box.textContent = about.textContent;
    }
    function uxPanelSaved() {
      const b = uxPanel.querySelector('[data-act="save"]'), on = starredEvents.has(uxPanelKey);
      b.textContent = on ? '★ Saved' : '☆ Save';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    async function uxPanelShare(btn) {
      const li = uxPanelCard(), a = li.querySelector('.what > a');
      // The organizer's own link, unless it isn't about this event (data-sp: a calendar, a search)
      const url = a && !(li.dataset.e && li.dataset.sp) ? a.href : li.dataset.e ? new URL(`e/${li.dataset.e}/`, document.baseURI).href : location.href;
      if (navigator.share && matchMedia('(pointer: coarse)').matches) {
        try { await navigator.share({ title: uxTitle(li), url }); } catch (_) {}
        return;
      }
      try { await navigator.clipboard.writeText(url); } catch (_) {
        const t = document.createElement('textarea');
        t.value = url; uxPanel.appendChild(t); t.select(); document.execCommand('copy'); t.remove();
      }
      btn.textContent = 'Link copied';
      setTimeout(() => { btn.textContent = 'Share'; }, 1800);
    }
    evSwipeClose(uxPanel);
    uxPanel.addEventListener('click', e => {
      if (e.target === uxPanel || e.target.closest('.ev-x')) { uxPanel.close(); return; }
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.near) uxOpenPanel(uxPanel._near[+b.dataset.near]);
      else if (b.dataset.cal) uxAddToCal(b.dataset.cal, uxPanelCard());
      else if (b.dataset.act === 'share') uxPanelShare(b);
      else if (b.dataset.act === 'save') { uxPanelCard().querySelector('.star-btn').click(); uxPanelSaved(); }
      else if (b.dataset.act === 'cal') {
        const row = uxPanel.querySelector('.ev-cal');
        row.hidden = !row.hidden;
        b.setAttribute('aria-expanded', row.hidden ? 'false' : 'true');
      }
    });
    uxPanel.addEventListener('close', () => {
      const li = uxPanelCard(), a = li && li.querySelector('.what > a');
      uxStopAudio(); uxPanelKey = ''; evDropMap(); uxPanel.replaceChildren();
      if (a) a.focus({ preventScroll: true });
      if (uxPushed) { uxPushed = false; history.back(); }
    });
    window.addEventListener('popstate', () => { if (uxPushed) { uxPushed = false; uxPanel.close(); } });
    document.addEventListener('click', e => {
      if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !e.target.closest) return;
      const li = e.target.closest('.event'), a = li && li.querySelector('.what > a');
      if (!li || !li.querySelector('.when') || uxPanel.contains(li)) return;
      if (!(a && a.contains(e.target)) && (e.target.closest('a, button, input, label') || String(getSelection()))) return;
      e.preventDefault();
      uxOpenPanel(li);
    });

    // ---- Map beside the list: hovering one marks the other ----
    const uxPinKey = li => `${(+li.dataset.lat).toFixed(4)},${(+li.dataset.lng).toFixed(4)}`;
    function uxHotPin(key) {
      if (glMap && glMap.getLayer && glMap.getLayer('venue-hot')) {
        glMap.setFilter('venue-hot', ['==', ['get', 'i'], key ? mapVenues.findIndex(v => `${v.lat.toFixed(4)},${v.lng.toFixed(4)}` === key) : -1]);
      } else {
        document.querySelectorAll('.venue-marker').forEach(p => p.classList.toggle('pin-hot', !!key && p.dataset.key === key));
      }
    }
    function uxHotCards(key, scroll) {
      document.querySelectorAll('.event.pin-hot').forEach(li => li.classList.remove('pin-hot'));
      if (!key) return;
      const hits = Array.from(document.querySelectorAll('main .event[data-lat]:not(.hidden)')).filter(li => li.offsetParent && uxPinKey(li) === key);
      hits.forEach(li => li.classList.add('pin-hot'));
      if (scroll && hits[0] && innerWidth >= 1100) uxScrollTo(hits[0], 'center');
    }
    document.addEventListener('mouseover', e => {
      if (!mapOpen || !e.target.closest) return;
      const li = e.target.closest('main .event[data-lat]');
      const key = li ? uxPinKey(li) : null;
      if (key === uxHotPin.last) return;
      uxHotPin.last = key;
      uxHotPin(key);
    });
"""


def price_attr(price, free_kind):
    low = lowest_price(price, free_kind)
    return "" if low is None else f' data-price="{low:g}"'


def weekend_dates(day):
    """Friday to Sunday of the week `day` falls in; Saturday and Sunday keep the weekend in progress."""
    fri = day + timedelta(days=(4 - day.weekday())) if day.weekday() <= 4 else day - timedelta(days=day.weekday() - 4)
    return [fri + timedelta(days=i) for i in range(3)]
