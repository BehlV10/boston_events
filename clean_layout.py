"""The home page list: one line per event (layout A, chosen December 2026).

    ledger   one line per event, grouped by area and category, or under big hour headings (Sort: by hour)
    hours    the same page opened by hour (data-layout="hours")

CLEAN_LAYOUT=off builds the cards from before.
Same file as nyc_events with small differences.

Three parts:
  row()      a card is time, title, venue and area, price, and the star. Everything else the old
             card printed is still in the card (.row-more, hidden) and shows in the details panel.
  bar_html() one sticky bar. JS_PRE/JS_POST move the page's own controls into its menus rather than copy them, so
             their ids, handlers, saved choices and shareable addresses keep working.
  CSS        built on the theme tokens (--fg, --card, --accent...), so every theme works.
"""
import os
import re
from html import escape, unescape

MODES = ("ledger", "hours")


def mode():
    m = os.environ.get("CLEAN_LAYOUT", "").strip().lower() or "ledger"
    return m if m in MODES else ""


_PLACE_TAIL_RE = re.compile(r"\s*[,(]\s*(?:Boston|Cambridge|Somerville)(?:,?\s*MA)?\s*\)?$", re.I)
_RANGE_RE = re.compile(r"\d\s*(?:-|–|—|to)\s*\$?\d")
_MONEY_RE = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)")


def short_price(text, free_kind):
    """What fits a narrow column: "Free", "Free*" (there's a catch), "$12", "$17.85+" for a range. Never rounded;
    the listing's own wording is in the panel."""
    if free_kind:
        return "Free*" if free_kind == "catch" else "Free"
    nums = [m.replace(",", "") for m in _MONEY_RE.findall(unescape(text or ""))]
    if not nums:
        return ""
    low = min(nums, key=float)
    return f"${low[:-3] if low.endswith('.00') else low}{'+' if len({float(n) for n in nums}) > 1 or _RANGE_RE.search(text) else ''}"


def short_venue(name):
    return _PLACE_TAIL_RE.sub("", name or "") or name


_START_RE = re.compile(r"(\d{1,2})(:\d{2})?(?: ([AP]M))?(?:(–\d{1,2}(?::\d{2})? ([AP]M)))?$")


def when_html(when):
    """"8:00–10:30 PM · thru Tue Dec 29" -> 8:00 PM in the column, the rest kept for the panel."""
    head, _, tail = when.partition(" · ")
    m = _START_RE.match(head)
    if m and (m[3] or m[5]):
        head = f"{m[1]}{m[2] or ':00'}<i> {m[3] or m[5]}</i>"
        tail = (m[4] or "") + (f" · {tail}" if tail else "")
    else:
        head, tail = escape(head), f" · {tail}" if tail else ""
    return head + (f'<span class="when-tail">{escape(tail)}</span>' if tail else "")


def row(*, li_open, when, title_link, venue_html, area, price_html, price_text, free_kind, kind, kind_html, pick, badges, also_listed, body, cal_html):
    price = short_price(price_text, free_kind)
    cost = f'<span class="cost-n{" free" if free_kind else ""}">{escape(price)}</span>' if price else ""
    pick_html = f'<span class="pick" title="{escape(pick)}">Our pick</span>' if pick else ""
    more = "".join(x for x in (price_html, kind_html, badges, also_listed, cal_html) if x)
    return (f'{li_open}<div class="when{'' if when[:1].isdigit() else ' word'}">{when_html(when)}</div>'
            f'<div class="what">{title_link}{pick_html}</div>'
            f'<div class="venue-tag"><span class="kind">{escape(kind)}<i> · </i></span>{venue_html}<span class="subarea-tag">{escape(area)}</span>'
            f'<span class="vt2"></span></div>'
            f'<div class="cost">{cost}</div>'
            f'<button type="button" class="star-btn" title="Add to My Schedule" aria-label="Add to My Schedule">☆</button>'
            f'{body}<div class="row-more" hidden>{more}</div></li>')


def picks_first(events, is_pick, slot):
    """`events` in the order they came, except that our picks open their hour: slot(e) names the stretch of the
    list an event may move within, so nothing ever leaves its hour."""
    order = {}
    return sorted(events, key=lambda e: (order.setdefault(slot(e), len(order)), not is_pick(e)))


def note_text(note):
    """A pick's note as HTML: the posts' *italic* titles become real italics."""
    return re.sub(r"\*([^*\s](?:[^*]*[^*\s])?)\*", r"<em>\1</em>", escape(note))


def bar_html():
    def menu(key, label, extra=""):
        return (f'<button type="button" class="cl-btn" data-menu="{key}" aria-expanded="false" aria-controls="cl-{key}"{extra}>'
                f'<span class="cl-label">{label}</span><span class="cl-n"></span><i aria-hidden="true">▾</i></button>')
    return f'''
  <div class="cl-bar" id="cl-bar">
    <div class="cl-in">
      <div class="cl-find"></div>
      <div class="cl-ctl" role="group" aria-label="Filters">
        <button type="button" class="cl-btn cl-mag" id="cl-mag" aria-label="Search"><svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 13l4.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>
        {menu("date", "Today")}
        {menu("area", "All areas")}
        {menu("type", "All types", ' data-wide')}
        <span class="cl-quick" data-wide></span>
        {menu("more", "More", ' data-wide')}
        {menu("all", "Filters", ' data-phone')}
        <span class="cl-gap" data-wide></span>
        <span class="cl-near"></span>
        <span class="cl-map"></span>
        {menu("view", "Sort", ' data-wide')}
      </div>
      <div class="cl-chips"></div>
    </div>
    <div class="cl-menus" id="cl-menus" hidden>
      <div class="cl-head"><b id="cl-title">Filters</b><button type="button" id="cl-x" aria-label="Close">✕</button></div>
      <div class="cl-body">
        <section class="cl-menu" id="cl-date"><div class="cl-days"></div><div class="cl-two"><div class="cl-cal"></div><div class="cl-time"><h3>Time of day</h3></div></div></section>
        <section class="cl-menu" id="cl-area"></section>
        <section class="cl-menu" id="cl-price"><h3>Price</h3><div class="cl-price"></div></section>
        <section class="cl-menu" id="cl-type"></section>
        <section class="cl-menu" id="cl-more"></section>
        <section class="cl-menu" id="cl-view"><h3 data-phone>Sort and view</h3></section>
      </div>
      <div class="cl-foot"><button type="button" id="cl-reset">Reset all</button><button type="button" id="cl-done">Show events</button></div>
    </div>
  </div>'''


CSS = r"""
  /* ---- clean_layout.py ---- */
  @font-face { font-family:"Barlow Condensed"; font-weight:700; font-display:swap; src:url("static/fonts/barlow-condensed-700.woff2") format("woff2"); }
  :root { --head:"Barlow Condensed","Arial Narrow","Roboto Condensed",sans-serif; --cl-top:52px; --page-w:clamp(1320px, calc(100vw - 120px), 1500px); }
  .layout { grid-template-columns:minmax(0, 1fr) 240px; max-width:var(--page-w); padding-top:16px; }
  .banner-inner { max-width:calc(var(--page-w) - 48px); }   /* the site name starts where the list does */
  aside.filters, .home-bar, main > .view-switch-bar, main > .tag-row { display:none !important; }

  /* The bar */
  .cl-bar { position:sticky; top:var(--cl-top); z-index:900; background:var(--bg); border-bottom:1px solid var(--border); }
  .cl-in { max-width:var(--page-w); margin:0 auto; padding:9px 24px; display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
  .cl-find { flex:1 1 180px; min-width:0; }
  .cl-find #search-input { padding:9px 40px 9px 13px; font-size:15px; min-height:40px; }
  .cl-find .search-status { position:absolute; }
  .cl-ctl { flex:0 1 auto; display:flex; align-items:center; gap:6px; min-width:0; }
  .cl-gap { flex:1; }
  .cl-quick, .cl-map, .cl-price, .cl-days, .cl-near { display:flex; gap:6px; }
  .cl-bar .cl-btn, .cl-bar .quick-btn, .cl-bar .map-toggle-btn, .cl-days button, .cl-bar .cl-near .view-btn {
    display:inline-flex; align-items:center; justify-content:center; gap:6px; min-height:40px; padding:0 13px; font:inherit; font-size:14px; font-weight:600; line-height:1;
    color:var(--fg); background:var(--card); border:1px solid var(--border); border-radius:10px; box-shadow:none; cursor:pointer; white-space:nowrap; }
  .cl-bar .cl-btn:hover, .cl-bar .quick-btn:hover, .cl-bar .map-toggle-btn:hover, .cl-days button:hover, .cl-bar .cl-near .view-btn:hover { border-color:var(--accent); color:var(--fg); }
  .cl-btn i { font-style:normal; font-size:11px; color:var(--muted); }
  .cl-btn .cl-label { overflow:hidden; text-overflow:ellipsis; max-width:170px; line-height:1.3; }
  @media (max-width:1399px) { .cl-btn .cl-label { max-width:120px; } }
  .cl-btn .cl-n:empty { display:none; }
  .cl-btn .cl-n { min-width:18px; padding:2px 5px; border-radius:9px; background:var(--accent); color:var(--bg); font-size:12px; text-align:center; font-variant-numeric:tabular-nums; }
  .cl-bar .cl-btn.on { border-color:var(--accent); color:var(--accent); }
  .cl-bar .cl-btn[aria-expanded="true"] { background:var(--card-hover); border-color:var(--accent); }
  .cl-bar .quick-btn[aria-pressed="true"], .cl-bar .map-toggle-btn.active, .cl-days button.active, .cl-bar .cl-near .view-btn.active { background:var(--accent) !important; border-color:var(--accent); color:var(--bg); }
  .cl-mag, [data-phone] { display:none !important; }
  .cl-chips { flex-basis:100%; min-width:0; }
  .cl-chips:has(#active-tags[hidden]) { display:none; }
  .cl-chips .tag-row { gap:6px; }
  .cl-chips .tag-btn { min-height:30px; border-radius:8px; background:var(--accent-glow); border-color:transparent; font-size:13px; }
  .cl-chips .tag-btn.clear { background:none; }

  /* Its menus: under their button on a computer, one sheet on a phone */
  .cl-menus { position:absolute; top:calc(100% + 6px); left:24px; width:min(420px, calc(100vw - 32px)); max-height:min(620px, var(--cl-room, 70vh)); display:flex; flex-direction:column; background:var(--card); border:1px solid var(--border-hover); border-radius:14px; box-shadow:0 18px 50px rgba(0,0,0,.45); overflow:hidden; }
  .cl-menus[hidden] { display:none; }
  .cl-menus[data-open="date"] { width:min(620px, calc(100vw - 32px)); }
  .cl-menus[data-open="view"] { width:270px; }
  .cl-body { overflow-y:auto; scrollbar-width:thin; scrollbar-color:var(--border-hover) transparent; overscroll-behavior:contain; padding:14px; }
  .cl-head { display:none; }
  .cl-menu { display:none; }
  .cl-menus[data-open="date"] #cl-date, .cl-menus[data-open="area"] #cl-area, .cl-menus[data-open="type"] #cl-type, .cl-menus[data-open="more"] #cl-more, .cl-menus[data-open="view"] #cl-view,
  .cl-menus[data-open="all"] :is(#cl-price, #cl-type, #cl-more, #cl-view) { display:block; }
  .cl-menu h3, .cl-menu .filter-group h3 { margin:0 0 8px; font-size:14px; font-weight:700; letter-spacing:0; text-transform:none; color:var(--fg); display:flex; align-items:center; gap:8px; }
  .cl-menu .filter-group { background:none; border:0; border-radius:0; padding:0; margin:0 0 16px; }
  .cl-menu .filter-group h3 button { font-size:12px; min-height:28px; padding:0 10px; }
  .cl-menu .chk, .cl-menu .free-toggle, .cl-menu .lgbtq-toggle, .cl-menu .soldout-skip-toggle { font-size:14px; min-height:32px; margin:0; font-weight:500; color:var(--fg); }
  .cl-menu .chk input, .cl-menu label input[type="checkbox"] { width:16px; height:16px; }
  .cl-menu .filter-group.venues .chk-grid { max-height:230px; border:1px solid var(--border); border-radius:10px; padding:6px; }
  .cl-menu .reset-filters-bar, .cl-menu label[for="free-only-chk"], .home-bar #quick-lgbtq { display:none !important; }
  #cl-venue-find { width:100%; min-height:40px; margin-bottom:8px; padding:0 12px; font:inherit; font-size:16px; color:var(--fg); background:var(--bg); border:1px solid var(--border); border-radius:10px; }
  .cl-days { flex-wrap:wrap; margin-bottom:14px; }
  .cl-days .chip-time-custom { display:none !important; }
  .cl-two { display:grid; grid-template-columns:minmax(0, 1.1fr) minmax(0, 1fr); gap:20px; }
  .cl-cal .mini-cal, .cl-time .timeframe-popover { display:block !important; width:auto; max-height:none; margin:0; padding:0; border:0; background:none; box-shadow:none; position:static; }
  .cl-cal .mini-cal-grid .d { padding:8px 0; font-size:13px; font-variant-numeric:tabular-nums; }
  .cl-time .time-quick { display:grid; grid-template-columns:1fr 1fr; }
  .cl-menu .location-chips-bar, .cl-menu .subarea-chips-bar.has-chips { display:flex !important; flex-wrap:wrap; white-space:normal; padding:0; margin-bottom:14px; border:0; background:none; }
  .cl-menu .subarea-chips-bar:not(.has-chips) { display:none !important; }
  .cl-menu .loc-chip, .cl-menu .sub-chip { min-height:36px; font-size:13.5px; border-radius:9px; }
  .cl-menu .sub-break { display:block; flex-basis:100%; height:0; margin-top:6px; border-top:1px solid var(--border); }
  .cl-menu .view-switch-bar { display:block; padding:0; border:0; background:none; }
  .cl-menu .view-toggle, .cl-menu .view-actions { display:flex; flex-direction:column; align-items:stretch; gap:2px; padding:0; margin:0; border:0; border-radius:0; background:none !important; box-shadow:none; }
  .cl-menu .view-actions { margin-top:8px; padding-top:8px; border-top:1px solid var(--border); }
  .cl-menu .view-toggle .view-btn, .cl-menu .view-actions button { display:flex; justify-content:flex-start; align-items:center; width:100%; min-height:40px; padding:0 12px; font:inherit; font-size:14px; font-weight:500; color:var(--fg); background:none; border:0; border-radius:8px; box-shadow:none; cursor:pointer; }
  .cl-menu .view-toggle .view-btn:hover, .cl-menu .view-actions button:hover { background:var(--accent-glow); }
  .cl-menu .view-toggle .view-btn.active, .cl-menu .view-actions button[aria-pressed="true"] { background:var(--accent-glow); color:var(--accent); font-weight:700; }
  .cl-foot { display:flex; gap:8px; padding:10px 14px; border-top:1px solid var(--border); }
  .cl-menus:is([data-open="date"], [data-open="view"], [data-open="area"]) .cl-foot { display:none; }
  .cl-foot button { min-height:42px; padding:0 16px; border-radius:10px; font:inherit; font-size:14px; font-weight:700; cursor:pointer; border:1px solid var(--border); background:none; color:var(--fg); }
  .cl-foot #cl-done { flex:1; background:var(--accent); border-color:var(--accent); color:var(--bg); font-variant-numeric:tabular-nums; }

  /* Headings */
  .day { padding:0 20px 14px; }
  .day h2 { top:calc(var(--cl-top) + var(--cl-h, 59px)); min-height:0 !important; margin:0; padding:12px 0 8px; gap:10px; align-items:baseline; border-bottom:2px solid var(--fg); font-family:var(--head); font-size:32px; line-height:1.05; letter-spacing:.002em; }
  .day h2 .count, .city-head .count, .bucket-head .count { background:none !important; border:0; padding:0; margin:0; color:var(--muted); font-variant-numeric:tabular-nums; }
  .day h2 .count { font-size:20px; font-weight:700; }
  .h2-date .d2 { color:var(--muted); }
  .day h2.stuck { padding:6px 0 5px; border-bottom-width:1px; }
  .day h2.stuck .h2-now { font-size:21px; }
  .h2-filter { display:none !important; }
  .cities { gap:0; margin:0; }
  .city-section, .city-section:first-child { padding:0; }
  .city-head { margin:0; padding:18px 0 2px; border:0; justify-content:flex-start; gap:10px; font-family:var(--head); font-size:25px; line-height:1.1; }
  .city-head .count { font-size:18px; font-weight:700; }
  .city-head::after { margin-left:auto; }
  .city-pill { padding:0; border:0; background:none; font-size:inherit; letter-spacing:0; text-transform:none; color:var(--fg) !important; gap:9px; }
  .city-pill .city-dot { width:11px; height:11px; box-shadow:none; }
  .buckets { gap:0; }
  .bucket { margin:0 0 0 -20px; padding:0 0 0 16px; border-left:4px solid var(--accent); }
  .bucket + .bucket { margin-top:14px; }
  .bucket-head { min-height:32px; margin:0; font-size:14px; font-weight:700; letter-spacing:0; text-transform:none; }
  .bucket-head .count { font-size:13px; font-weight:500; }

  /* Rows: time, title, venue and area, price or badge, star */
  .event, .event:hover { display:grid; grid-template-columns:68px minmax(0, 1fr) minmax(0, 310px) 74px 34px; column-gap:14px; align-items:baseline; padding:8px 0; margin:0; border:0 !important; border-top:1px solid var(--border) !important; border-radius:0; background:none; box-shadow:none; font-size:15px; line-height:1.35; }
  .event:hover { background:var(--card-hover) !important; }
  .event .when { padding:0; text-align:right; color:var(--fg); font-size:15px; font-weight:600; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .event .when.word { white-space:normal; font-size:13px; line-height:1.25; }
  .event .when i { font-style:normal; font-size:12px; font-weight:500; color:var(--muted); }
  .event .when-tail, .event .when .when-alt { display:none; }
  .event .what { display:block; padding:0; overflow:hidden; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; }
  .event .what::before { content:none; }
  .event .what > a, [data-theme] .event .what > a { color:var(--fg); font-size:15.5px; font-weight:600; }
  .event:hover .what > a { color:var(--accent); text-decoration:none; }
  .event .pick { margin-left:8px; color:#f5c542; font-size:12.5px; font-weight:700; white-space:nowrap; }
  [data-theme="light"] .event .pick { color:#92400e; }
  /* Our picks: a pale gold row that says why. A show that runs for weeks (no data-feature) keeps only the words. */
  .event[data-feature], .event[data-feature]:hover { background:rgba(255, 196, 0, .08) !important; }
  .event[data-feature]:hover { background:rgba(255, 196, 0, .14) !important; }
  .event[data-feature] .pick { padding:1px 8px; border:1px solid rgba(255, 196, 0, .45); border-radius:99px; font-size:12px; }
  main .event[data-feature] > .curator-note { display:block !important; grid-column:2 / 4; margin:-2px 0 0; padding:0; border:0; background:none; color:var(--muted); font-size:13.5px; font-style:normal; line-height:1.4; }
  main .event[data-feature] > .curator-note .note-label { display:none; }
  .event .venue-tag, body.simple-view .event .venue-tag { display:block; margin:0; font-size:14px; line-height:1.35; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .event .venue-link { color:var(--fg); font-size:inherit; border:0; opacity:.86; }
  .event .venue-link:hover { opacity:1; text-decoration:underline; }
  .event .subarea-tag, [data-theme] .event .subarea-tag { font-size:inherit; font-weight:400; color:var(--muted); }
  .event .venue-link + .subarea-tag:not(:empty)::before { content:", "; }
  .event .kind { display:none; }
  .event .vt2 { display:none; }
  .event .vt2:has(.dist-badge) { display:inline; }
  .event .vt2 > :not(.dist-badge) { display:none; }
  .event .cost { text-align:right; font-size:15px; font-weight:600; font-variant-numeric:tabular-nums; white-space:nowrap; color:var(--fg); }
  .event .cost .free { color:var(--green); }
  .event .cost .avail { margin:0; padding:0; border:0; background:none; font-size:13px; }
  .event .star-btn { position:static; justify-self:end; align-self:center; width:34px; height:28px; margin:-4px 0; padding:0; font-size:18px; line-height:1; text-align:center; color:var(--muted); }
  .event .star-btn.starred { color:#f5c542; }
  [data-theme="light"] .event .star-btn.starred { color:#b45309; }
  .event .desc, main .event .curator-note { display:none !important; }
  body.cl-desc .event .desc { display:-webkit-box !important; grid-column:2 / 4; margin:2px 0 0; font-size:13.5px; }
  .row-more { display:none !important; }
  .bucket-more { min-height:46px; margin:8px 0 6px; border-width:1px; border-radius:10px; font-size:14.5px; }
  .bucket-more:hover { color:var(--bg); }
  .event.past-time .when::after { content:none; }
  .past-events-banner { margin:8px 0 !important; padding:6px 0 !important; border:0 !important; background:none !important; }
  .near-events-list, .time-list { list-style:none; margin:0; padding:0; }
  /* Sorted by distance: the type leads, and how far takes the neighborhood's place and never gets cut off */
  .near-events-list .event .venue-tag { display:flex; flex-wrap:nowrap; align-items:baseline; gap:8px; }
  .near-events-list .event .venue-tag > a { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .near-events-list .event .subarea-tag { display:none; }
  .near-events-list .event .kind { margin-right:-4px; }
  .near-events-list .dist-word, .near-events-list .dist-badge .chip-icon { display:none; }
  .near-events-list .event .vt2 { flex:none; }
  .search-day { padding:4px 20px 12px; }
  .search-day h3, .search-head h2, .ongoing h2 { font-family:var(--head); font-size:25px; line-height:1.1; }
  .search-day h3 { padding:10px 0 6px; margin:0; }
  .ongoing ul { padding:4px 18px !important; }
  .ongoing .event:first-child { border-top:0 !important; }
  .ongoing .hint a { color:var(--accent); }

  /* Hour by hour */
  .hour { display:grid; grid-template-columns:84px minmax(0, 1fr); gap:0 18px; border-top:1px solid var(--border-hover); }
  .hour:first-of-type { border-top:0; }
  .hour-n { position:sticky; top:calc(var(--cl-top) + var(--cl-h, 59px) + 52px); align-self:start; margin:0; padding:10px 0 12px; font-family:var(--head); font-size:46px; line-height:.95; color:var(--fg); font-variant-numeric:tabular-nums; }
  .hour-n small { margin-left:3px; font-size:20px; color:var(--muted); }
  .hour-n span { display:block; margin-top:4px; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; font-size:12.5px; font-weight:500; color:var(--muted); line-height:1.2; }
  .hour-n.word { font-size:27px; }
  .hour ul { list-style:none; margin:0; padding:4px 0 10px; }
  .hour .event:first-child { border-top:0 !important; }
  .hour .event { grid-template-columns:68px minmax(0, 1fr) minmax(0, 340px) 74px 34px; }
  :is(.hour, .near-events-list) .event .kind { display:inline; flex:none; font-weight:600; color:var(--row-c, var(--muted)); }
  .event .kind i { font-style:normal; font-weight:400; color:var(--muted); }
  [data-theme="light"] :is(.hour, .near-events-list) .event .kind { color:color-mix(in srgb, var(--row-c, #555) 55%, #000); }
  .hour .bucket-more { width:auto; min-height:36px; margin:0 0 14px; padding:0 14px; }

  /* The details panel's extra lines */
  .ev-body .cl-facts { display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin:0 0 10px; }
  .ev-where .venue-link + .subarea-tag::before { content:"· "; }
  .ev-body .cl-facts > * { margin:0; }
  .ev-body .cl-onmap { min-height:36px; padding:0 12px; border:1px solid var(--border); border-radius:9px; background:none; color:var(--accent); font:inherit; font-size:14px; font-weight:600; cursor:pointer; }

  /* Big screens: the extra width goes to names and venues */
  @media (min-width:1500px) {
    .event, .event:hover { grid-template-columns:68px minmax(0, 1fr) minmax(0, 390px) 74px 34px; }
    .hour .event { grid-template-columns:68px minmax(0, 1fr) minmax(0, 410px) 74px 34px; }
  }
  @media (max-width:1180px) and (min-width:861px) {
    .cl-find { flex:1 1 150px; }
    .cl-bar .cl-btn, .cl-bar .quick-btn, .cl-bar .map-toggle-btn { padding:0 9px; font-size:13.5px; }
    /* Two lines per event: title and price, then the venue */
    .event, .event:hover, .hour .event { grid-template-columns:68px minmax(0, 1fr) auto 34px; }
    .event .venue-tag { grid-area:2 / 2 / 3 / 4; }
    .event .cost { grid-area:1 / 3; } .event .star-btn { grid-area:1 / 4 / 3 / 5; }
  }
  @media (max-width:1120px) and (min-width:861px) { .cl-find { flex-basis:100%; } .cl-ctl { flex:1 0 100%; } }
  @media (min-width:861px) {
    body.map-open .layout { grid-template-columns:minmax(0, 1fr); }
    body.map-open .event, body.map-open .event:hover, body.map-open .hour .event { grid-template-columns:68px minmax(0, 1fr) auto 34px; }
    body.map-open .event .venue-tag { grid-area:2 / 2 / 3 / 4; }
    body.map-open .event .cost { grid-area:1 / 3; } body.map-open .event .star-btn { grid-area:1 / 4 / 3 / 5; }
    body.map-open #map-view-wrapper { top:calc(var(--cl-top) + var(--cl-h, 59px) + 10px) !important; grid-row-start:1 !important; }
  }
  @media (max-width:860px) {
    :root { --cl-top:0px; }
    .layout { grid-template-columns:minmax(0, 1fr); padding:8px 6px 40px; }
    [data-wide] { display:none !important; }
    .cl-btn[data-phone] { display:inline-flex !important; }
    h3[data-phone] { display:flex !important; }
    /* The search box, Near Me and Drop Pin scroll away and the row of buttons stays; the magnifier brings them back. */
    .cl-bar { top:-104px; }
    .cl-find .cl-near { margin-top:6px; } .cl-bar .cl-near .view-btn { flex:1; }
    .cl-bar.find { top:0; }
    .cl-in { padding:8px 12px; gap:6px; }
    .cl-find { flex:1 0 100%; max-width:none; }
    .cl-find #search-input { font-size:16px; min-height:44px; }
    .cl-find #search-kbd { display:none; }
    .cl-ctl { flex:1 0 100%; gap:6px; }
    .cl-ctl .cl-btn { flex:1 1 auto; min-width:0; min-height:44px; padding:0 9px; gap:5px; }
    .cl-ctl .cl-btn[data-menu="area"] { flex-shrink:30; }   /* a long neighborhood name gives way, not the other buttons */
    .cl-ctl .cl-map { flex:0 0 auto; }
    .cl-map .map-toggle-btn { min-height:44px; padding:0 13px; }
    .cl-bar.stuck .cl-ctl .cl-btn i { display:none; }
    .cl-bar.stuck .cl-mag { display:inline-flex !important; flex:0 0 44px; padding:0; }
    .cl-chips .tag-row { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
    .cl-chips .tag-btn { min-height:36px; }
    .cl-menus, .cl-menus[data-open] { position:fixed; inset:auto 0 0; width:100%; max-height:88dvh; border:0; border-radius:18px 18px 0 0; box-shadow:0 0 0 100vmax rgba(5,7,12,.55); z-index:9400; }
    .cl-head { display:flex; align-items:center; justify-content:space-between; padding:10px 8px 6px 18px; font-family:var(--head); font-size:25px; }
    .cl-head button { width:44px; height:44px; border:0; background:none; color:var(--fg); font-size:18px; cursor:pointer; }
    .cl-body { padding:6px 18px 14px; }
    .cl-menus[data-open] .cl-foot { display:flex; padding:10px 14px calc(10px + env(safe-area-inset-bottom, 0px)); }
    .cl-foot button { min-height:48px; font-size:16px; }
    .cl-two { grid-template-columns:minmax(0, 1fr); }
    .cl-days { display:grid; grid-template-columns:1fr 1fr; }
    .cl-menu .location-chips-bar { display:grid !important; grid-template-columns:1fr 1fr; gap:8px; }
    .cl-menu .transit-chip { min-height:44px; font-size:14px; }
    .cl-days button, .cl-bar .cl-near .view-btn, .cl-menu .loc-chip, .cl-menu .sub-chip, .cl-price .quick-btn { min-height:44px; }
    .cl-menu .chk, .cl-menu .lgbtq-toggle, .cl-menu .free-toggle, .cl-menu .soldout-skip-toggle { min-height:44px; font-size:15px; }
    .cl-price { margin-bottom:16px; } .cl-price .quick-btn { flex:1; }
    .cl-cal .mini-cal-grid .d { padding:11px 0; font-size:14px; }

    .day { padding:0 8px 12px 12px; margin:0; }
    .past-banner-btn { min-height:36px; }
    .day h2 { top:var(--cl-h, 60px); font-size:28px; padding:8px 0 6px; }
    .day h2.stuck { padding:4px 0; } .day h2.stuck .h2-now { font-size:18px; }
    .city-head { min-height:44px; padding:10px 0 0; font-size:23px; }
    .bucket { margin:0 0 0 -12px; padding:0 0 0 9px; border-left-width:3px !important; }
    .bucket-head { min-height:36px; padding:0; }
    .event, .event:hover, body.map-open .event, .hour .event { grid-template-columns:58px minmax(0, 1fr) auto 34px; column-gap:8px; padding:7px 0; align-items:baseline; border-left:0 !important; }
    .event .when { grid-area:1 / 1 / 3 / 2; font-size:14px; } .event .when i { font-size:11px; }
    .event .what { grid-area:1 / 2 / 2 / 4; } .event .what > a, [data-theme] .event .what > a { font-size:15px; line-height:1.3; display:inline; }
    .event .cost { grid-area:2 / 3; font-size:14px; }
    .event .venue-tag, body.simple-view .event .venue-tag, body.map-open .event .venue-tag { grid-area:2 / 2; font-size:13.5px; line-height:1.4; }
    .event .star-btn { grid-area:1 / 4 / 3 / 5; position:relative; top:0; right:0; width:34px; height:36px; margin:0; font-size:20px; }
    .event .star-btn::after { content:""; position:absolute; inset:-5px -6px -5px -4px; }
    body.cl-desc .event .desc { grid-area:3 / 2 / 4 / 5; font-size:13px; }
    .event .pick { font-size:12px; margin-left:6px; }
    main .event[data-feature] > .curator-note { grid-area:3 / 2 / 4 / 4; font-size:13px; }
    body.cl-desc main .event[data-feature] > .curator-note { grid-row:4 / 5; }
    /* How far sits under the time, so the type and venue have the line to themselves */
    .near-events-list .event { position:relative; } .near-events-list .event .venue-tag { gap:6px; }
    .near-events-list .event .vt2 { position:absolute; left:0; bottom:8px; width:58px; text-align:right; }
    .near-events-list .event .dist-badge { display:inline; margin:0; padding:0; border:0; background:none; font-size:12px; }
    .near-events-list .event .when.word { font-size:11.5px; white-space:nowrap; }
    .hour { display:block; }
    .hour-n { top:calc(var(--cl-h, 60px) + 28px); z-index:1; display:flex; align-items:baseline; gap:4px; padding:7px 0 3px; background:var(--card); font-size:31px; }
    .hour-n small { font-size:17px; margin:0; } .hour-n span { margin:0 0 0 6px; }
    .search-day { padding:2px 12px 10px; }
  }
"""

# Runs before ux_home.HOME_JS, in the same script: functions there are declared, so they can be wrapped first.
JS_PRE = r"""
    // ---- clean_layout.py ----
    const clHours = document.documentElement.dataset.layout === 'hours';
    // The panel shows what the row leaves out: the listing's own price wording, type, badges, other listings, the map jump.
    const clPanelWas = uxOpenPanel;
    uxOpenPanel = li => {
      const more = li.querySelector('.row-more'), price = more && more.querySelector('.price'), tag = li.querySelector('.venue-tag');
      if (price) tag.append(price);   // where the panel looks for it
      try { clPanelWas(li); } finally { if (price) more.prepend(price); }
      if (!more) return;
      const out = Array.from(more.querySelectorAll('.cat-pill, .badge-highlight, .badge-meetup, .badge-community, .college-tag, .recur'), x => x.outerHTML);
      if (li.dataset.lat) out.push('<button type="button" class="cl-onmap">Show on the map</button>');
      const also = more.querySelector('.also-listed'), about = uxPanel.querySelector('.ev-about');
      if (about) about.insertAdjacentHTML('beforebegin', (out.length ? `<div class="cl-facts">${out.join('')}</div>` : '') + (also ? also.outerHTML : ''));
    };
    // Hour by hour: every hour opens with a few picks from different categories, the rest one tap away.
    const CL_PER_HOUR = 6;
    uxTimeStream = function (day, stream, citiesDiv) {
      stream.classList.add('time-stream');
      citiesDiv.style.display = 'none';
      stream.style.display = 'block';
      const cards = Array.from(citiesDiv.querySelectorAll('.event:not(.hidden)')).filter(ev => !ev.closest('.empty'));
      // Same start time: one-night events, then weekly ones, then shows that play most nights (Broadway, a tour)
      const repeats = li => li.dataset.run ? 2 : li.dataset.recur === 'once' ? 0 : 1;
      const byStart = (a, b) => (+a.dataset.epoch || 9e12) - (+b.dataset.epoch || 9e12) || repeats(a) - repeats(b);
      const pickFirst = (a, b) => !!b.dataset.feature - !!a.dataset.feature;   // our picks open their hour
      const groups = new Map(), opened = day._hours || (day._hours = new Set());
      cards.sort(byStart).forEach(li => {
        const e = +li.dataset.epoch || 0, key = !e ? 'any' : uxStarted(li) ? 'on' : Math.floor(e / 3600);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(li);
      });
      const order = Array.from(groups.keys()).sort((a, b) => (a === 'any' ? 1 : b === 'any' ? -1 : a === 'on' ? -1 : b === 'on' ? 1 : a - b));
      const lead = list => {   // our picks first, then one from each category in turn; long runs only when there's room
        const out = list.filter(li => li.dataset.highlight).slice(0, CL_PER_HOUR);
        [li => repeats(li) < 2, li => repeats(li) === 2].forEach(turn => {
          const lanes = new Map();
          list.filter(li => !li.dataset.highlight && turn(li)).forEach(li => { const b = li.dataset.bucket; lanes.has(b) ? lanes.get(b).push(li) : lanes.set(b, [li]); });
          lanes.forEach(l => l.sort((a, b) => repeats(a) - repeats(b)));
          while (out.length < CL_PER_HOUR && Array.from(lanes.values()).some(l => l.length)) lanes.forEach(l => { if (l.length && out.length < CL_PER_HOUR) out.push(l.shift()); });
        });
        return out.sort(byStart).sort(pickFirst);
      };
      stream.replaceChildren(...order.map(key => {
        const list = typeof key === 'number' ? groups.get(key).sort(pickFirst) : groups.get(key), all = opened.has(key) || (key !== 'on' && list.length <= CL_PER_HOUR + 2);
        const shown = all ? list : key === 'on' ? [] : lead(list);
        const box = document.createElement('section'), h = document.createElement('h3'), ul = document.createElement('ul');
        box.className = 'hour';
        h.className = 'hour-n' + (typeof key === 'number' ? '' : ' word');
        if (typeof key === 'number') { const n = uxHour(key * 3600000); h.innerHTML = `${n % 12 || 12}<small>${n < 12 ? 'AM' : 'PM'}</small><span>${list.length} event${list.length === 1 ? '' : 's'}</span>`; }
        else h.innerHTML = `${key === 'on' ? 'On now' : 'Any time'}<span>${list.length} event${list.length === 1 ? '' : 's'}</span>`;
        shown.forEach(li => {
          const c = li.cloneNode(true), b = li.closest('.bucket');
          c.classList.remove('over');
          c.style.setProperty('--row-c', b ? b.style.getPropertyValue('--accent') : '');
          ul.appendChild(c);
        });
        const right = document.createElement('div');
        right.append(ul);
        if (shown.length < list.length) {
          const more = document.createElement('button');
          more.type = 'button'; more.className = 'bucket-more';
          more.textContent = key === 'on' ? `Show ${list.length} that already started` : `${list.length - shown.length} more at ${h.firstChild.textContent} ${h.children[0].textContent}`;
          more.addEventListener('click', () => { opened.add(key); uxTimeStream(day, stream, citiesDiv); });
          right.append(more);
        }
        box.append(h, right);
        return box;
      }));
      markStars(stream);
    };
"""

# Runs after hashToState(), before the first apply().
JS_POST = r"""
    // ---- clean_layout.py: the page's own controls move into the bar ----
    {
      const one = s => document.querySelector(s), bar = uxEl('cl-bar'), menus = uxEl('cl-menus');
      // Undo ux_home's phone or computer layout: one arrangement serves both here
      uxPhone.removeEventListener('change', uxPhoneLayout);
      uxMoved.splice(0).reverse().forEach(([el, mark]) => mark.replaceWith(el));
      uxSheet.remove(); uxView.remove();
      // ...except the theme buttons: on a phone they stay in the More menu, as on today's page
      const placeThemes = () => {
        const pills = one('.theme-toggle-wrap'), hub = uxEl('hub-more');
        if (uxPhone.matches && hub) { uxTools.append(pills); hub.append(uxTools); }
        else { one('.banner-top-row').append(pills); uxTools.remove(); }
      };
      placeThemes();
      const group = id => uxEl(id).closest('.filter-group');
      one('.cl-find').append(one('.home-search'));
      one('.cl-chips').append(uxEl('active-tags'));
      one('.cl-map').append(uxEl('btn-view-map'));
      one('.cl-days').append(...document.querySelectorAll('.home-bar [data-when]'));
      one('.cl-cal').append(uxEl('mini-cal'));
      one('.cl-time').append(customTimeRangeDiv);
      uxEl('mini-cal').removeAttribute('hidden');
      uxEl('cl-area').append(uxEl('location-chips'), uxEl('subarea-chips-bar'));
      const near = one('.cl-near');
      near.append(uxEl('btn-near-me'), uxEl('btn-drop-pin'));
      uxEl('cl-area').append(one('.transit-filter-group'));
      uxEl('cl-type').append(group('cat-all'));
      uxEl('cl-more').append(group('lgbtq-only-chk'), document.querySelector('.recur-chk').closest('.filter-group'), group('venue-all'));
      uxEl('cl-view').append(document.querySelector('.view-switch-bar'));
      // "Simple" is how every row looks now, so its button brings the descriptions back instead
      const simple = uxEl('btn-simple-view'), words = simple.cloneNode(false);
      document.body.classList.remove('simple-view');
      words.id = 'cl-desc'; words.title = ''; words.className = ''; words.textContent = 'Show descriptions'; words.setAttribute('aria-pressed', 'false');
      simple.replaceWith(words);
      words.addEventListener('click', () => { const on = document.body.classList.toggle('cl-desc'); words.setAttribute('aria-pressed', on ? 'true' : 'false'); });
      uxEl('btn-by-time').querySelector('span').textContent = 'By hour';
      uxEl('btn-by-time').title = 'Events under each hour, a few of every kind first';
      // Distance is a way to sort, so it's in Sort as well; this presses the Near Me button in the Area menu
      const nearest = document.createElement('button');
      nearest.type = 'button'; nearest.className = 'view-btn'; nearest.id = 'cl-nearest'; nearest.textContent = 'Nearest to me';
      uxEl('btn-by-time').after(nearest);
      nearest.addEventListener('click', () => { if (!nearMeActive || pinCoords) uxEl('btn-near-me').click(); });
      // A name box on top of the hundreds of venues
      const find = document.createElement('input');
      find.type = 'search'; find.id = 'cl-venue-find'; find.placeholder = 'Find a venue'; find.setAttribute('aria-label', 'Find a venue in this list');
      const venueList = group('venue-all').querySelector('.chk-grid');
      venueList.before(find);
      find.addEventListener('input', () => { const q = uxWords(find.value).join(' '); venueList.querySelectorAll('.chk').forEach(l => { l.hidden = !!q && !(' ' + uxWords(l.textContent).join(' ')).includes(' ' + q); l.style.display = l.hidden ? 'none' : ''; }); });

      const placePrice = () => (uxPhone.matches ? one('.cl-price') : one('.cl-quick')).append(uxEl('quick-free'), uxEl('quick-under20'));
      // Near Me and Drop Pin: beside Map on a computer, a row of their own under the search box on a phone
      const placeNear = () => (uxPhone.matches ? one('.cl-find').append(near) : one('.cl-map').before(near));
      placePrice(); placeNear();
      uxPhone.addEventListener('change', () => { close(); placeThemes(); placePrice(); placeNear(); size(); apply(false); });

      // ---- Menus ----
      const buttons = Array.from(bar.querySelectorAll('[data-menu]')), titles = { date: 'When', area: 'Where', all: 'Filters' };
      let from = null;
      function close(back) {
        if (menus.hidden) return;
        menus.hidden = true;
        buttons.forEach(b => b.setAttribute('aria-expanded', 'false'));
        document.body.style.overflow = '';
        if (back && from) from.focus();
      }
      function openMenu(b) {
        const key = b.dataset.menu, was = !menus.hidden && menus.dataset.open === key;
        close();
        if (was) return;
        from = b;
        menus.dataset.open = key;
        menus.hidden = false;
        b.setAttribute('aria-expanded', 'true');
        uxEl('cl-title').textContent = titles[key] || 'Filters';
        menus.style.left = '';
        if (uxPhone.matches) document.body.style.overflow = 'hidden';
        else menus.style.left = `${Math.max(12, Math.min(b.getBoundingClientRect().left, document.documentElement.clientWidth - menus.offsetWidth - 12))}px`;
        menus.style.setProperty('--cl-room', `${Math.max(260, innerHeight - bar.getBoundingClientRect().bottom - 20)}px`);
        menus.querySelector('.cl-body').scrollTop = 0;
      }
      buttons.forEach(b => b.addEventListener('click', () => openMenu(b)));
      uxEl('cl-x').addEventListener('click', () => close(true));
      uxEl('cl-done').addEventListener('click', () => close(true));
      uxEl('cl-reset').addEventListener('click', () => { resetAllFilters(); uxByTime = clHours; apply(); });
      document.addEventListener('keydown', e => { if (e.key === 'Escape') close(true); });
      // composedPath: a click can redraw the thing that was clicked before this runs
      document.addEventListener('click', e => { const p = e.composedPath(); if (!p.includes(menus) && !buttons.some(b => p.includes(b))) close(); });
      menus.addEventListener('click', e => {   // one choice is the whole job in these
        if (e.target.closest('.cl-days button, .view-toggle .view-btn')) close();
      });

      // ---- What each button says ----
      // What the visitor changed from the usual categories: some start unchecked, so counting those would call every page filtered
      const clCatLabel = () => {
        const all = Array.from(catBoxes), on = all.filter(b => b.checked), shown = on.filter(b => !isDefaultCat(b)), hidden = all.filter(b => !b.checked && isDefaultCat(b));
        if (!shown.length && !hidden.length) return '';
        if (!on.length || on.length === all.length) return on.length ? 'All categories shown' : 'All categories hidden';
        if (on.length <= 2) return on.map(b => b.value).join(' + ');
        const say = (list, extra, verb) => list.length === 1 ? `${list[0].value} ${verb}` : `${list.length} ${extra}categories ${verb}`;
        return [shown.length && say(shown, 'extra ', 'shown'), hidden.length && say(hidden, '', 'hidden')].filter(Boolean).join(', ');
      };
      const plain = t => t.replace(/[^\p{L}\p{N}\p{P} $]/gu, '').replace(/\s+/g, ' ').trim();
      const syncWas = uxSync;
      uxSync = function (total) {
        syncWas(total);
        // Sorted by distance, the list in time order that stood there before goes; it would sit on top of the new one
        if (nearMeActive) document.querySelectorAll('.near-me-stream > :not(.near-stream-banner):not(.near-events-list)').forEach(x => x.remove());
        const btn = k => bar.querySelector(`[data-menu="${k}"]`);
        const say = (k, label, on, n) => { const b = btn(k); b.querySelector('.cl-label').textContent = label; b.querySelector('.cl-n').textContent = n || ''; b.classList.toggle('on', !!on); };
        const day = one('.cl-days [data-when].active'), picked = timeFilter === 'day' || timeFilter === 'range';
        const hours = timeFrom !== null || timeTo !== null;
        say('date', picked ? plain(uxEl('cal-toggle').textContent) : day ? plain(day.dataset.when === 'weekend' ? 'This weekend' : day.textContent) : 'Any date', picked || hours || (day && day.dataset.when !== 'today'));
        // Two names don't fit the bar on a phone or a small computer; the menu shows which they are
        const picks = uxHoods().length + uxCities().filter(c => !uxHoods().some(h => uxHoodCity[h] === c)).length, tight = !matchMedia('(min-width:1400px)').matches;
        const area = tight && !uxLine() && !uxNoArea() && picks > 1 ? `${picks} areas` : uxEl('area-label').textContent;
        say('area', area, area !== 'All areas');
        const cats = clCatLabel(), styles = [genreBoxes, artsBoxes].some(l => Array.from(l).some(b => !b.checked));
        say('type', cats || (styles ? 'Some styles' : 'All types'), cats || styles);
        const venues = Array.from(venueBoxes).some(b => !b.checked), recur = Array.from(recurBoxes).some(b => !b.checked);
        const more = [featuredOnly, lgbtqOnlyChk.checked, recur, venues].filter(Boolean).length;
        say('more', 'More', more, more);
        const all = more + (cats || styles ? 1 : 0) + (freeOnlyChk.checked ? 1 : 0) + (uxUnder20 ? 1 : 0);
        say('all', 'Filters', all, all);
        nearest.classList.toggle('active', nearMeActive && !pinCoords);
        say('view', `Sort: ${nearMeActive ? 'nearest' : uxByTime ? 'by hour' : 'category'}`, nearMeActive);
        uxEl('cl-done').textContent = document.body.classList.contains('searching') ? 'Show results' : `Show ${total.toLocaleString()} event${total === 1 ? '' : 's'}`;
        // The time window gets a tag on every screen here: its button only shows the date
        const row = uxEl('active-tags');
        if (hours && !uxPhone.matches) {
          const b = document.createElement('button');
          b.type = 'button'; b.className = 'tag-btn';
          b.innerHTML = `${escapeHTML(timeRangeLabel() || 'Time of day')}<b aria-hidden="true">×</b>`;
          b.setAttribute('aria-label', 'Remove filter: time of day');
          b.addEventListener('click', () => { setTimeRange(null, null, true); apply(); });
          row.prepend(b); row.hidden = false;
        }
        size();
      };

      // ---- Sticky: the day headings stop right under the bar, whatever its height ----
      const root = document.documentElement.style;
      const size = () => root.setProperty('--cl-h', `${bar.offsetHeight - (uxPhone.matches && !bar.classList.contains('find') ? 104 : 0) - 1}px`);
      new ResizeObserver(size).observe(bar);
      const edge = document.createElement('div');
      bar.before(edge);
      new IntersectionObserver(([x]) => {
        const stuck = !x.isIntersecting && x.boundingClientRect.top < 60;
        bar.classList.toggle('stuck', stuck);
        if (!stuck) bar.classList.remove('find');
      }, { rootMargin: uxPhone.matches ? '104px 0px 0px 0px' : '-52px 0px 0px 0px' }).observe(edge);
      uxEl('cl-mag').addEventListener('click', () => { bar.classList.add('find'); size(); searchInput.focus({ preventScroll: true }); });
      searchInput.addEventListener('blur', () => { if (!searchInput.value) { bar.classList.remove('find'); size(); } });

      // "Today · Dec 22": the day is the headline, the date sits beside it in grey
      const dress = () => document.querySelectorAll('.h2-date:not(.cl)').forEach(h => {
        h.classList.add('cl');
        const [a, b] = h.textContent.split(' · '), iso = h.closest('[data-date]').dataset.date;
        if (!b) return;
        const word = iso === todayISO && uxHour(Date.now()) >= 17 ? 'Tonight' : a, wk = /^(Today|Tomorrow|Yesterday)/.test(a) && !/day,/.test(b) ? DAYS_FULL[parseISO(iso).getDay()] + ', ' : '';
        h.innerHTML = `${escapeHTML(word)} <span class="d2">${escapeHTML(wk + b)}</span>`;
      });
      const syncDress = uxSync;
      uxSync = function (total) { syncDress(total); dress(); };

      document.addEventListener('click', e => {
        const pill = e.target.closest && e.target.closest('.ev-panel button.genre-pill, .ev-panel .cl-onmap');
        if (!pill) return;
        const box = pill.closest('.ev-panel'), at = box.querySelector('.ev-dir a');
        if (pill.classList.contains('cl-onmap') && at) {
          const [lat, lng] = decodeURIComponent(at.href).match(/(-?\d+\.\d{5}),(-?\d+\.\d{5})/).slice(1).map(Number);
          setTimeout(() => {
            switchView('map');
            loadMapEngine(() => { initMap(); if (leafletMap || glMap) { mapSetView(lat, lng, 15); uxScrollTo(uxEl('map-view-wrapper')); } });
          }, 60);
        }
        box.close();
      }, true);

      // B opens by the hour, so there it's "By category" that a copied address or a reload has to remember
      if (clHours) {
        const hashWas = stateToHash, unset = () => !new URLSearchParams(location.hash.slice(1)).has('order');
        stateToHash = () => {
          hashWas();
          const p = new URLSearchParams(location.hash.slice(1));
          if (uxByTime) p.delete('order'); else p.set('order', 'category');
          history.replaceState(null, '', p.toString() ? '#' + p : location.pathname + location.search);
        };
        if (unset()) uxByTime = true;
        window.addEventListener('hashchange', () => { if (unset() && !uxByTime) { uxByTime = true; apply(false); } });
      }
    }
"""
