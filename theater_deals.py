"""Theater deals board for the /theater/ page: every show's times this week and every way in cheap.

Shared by the NYC and Boston sites (keep the two copies the same).

Sources, saved to theater_deals.json so a failed fetch keeps the last good copy:
  - NYC Broadway: bwayrush.com (robots.txt allows all). Its page carries each show's schedule for the
    current week (matinee / evening per day) and its rush, lottery, standing-room and special offers,
    each with the link where you enter or buy. We show those facts with credit and a link back.
  - TodayTix (nyc or boston city page, allowed by its robots.txt): each show's lowest regular price and
    lowest lottery price, and the show's TodayTix page.
  - Boston also uses Lucky Seat lotteries (luckyseat_shows.json, from the scraper) and its own calendar
    for each show's dates, since bwayrush covers Broadway only.

The Playbill rush/lottery/SRO policies article is linked, not copied.
"""
import datetime as _dt
import html as _html
import json
import os
import re
import urllib.request

import hub_theme

SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theater_deals.json")
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/130.0 Safari/537.36")
BWAYRUSH_URL = "https://bwayrush.com/"
PLAYBILL_POLICIES_URL = "https://playbill.com/article/broadway-rush-lottery-and-standing-room-only-policies-com-116003"
TODAYTIX_URL = {"nyc": "https://www.todaytix.com/nyc", "boston": "https://www.todaytix.com/boston"}
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        # TodayTix answers some city pages with a 404 status and the full page anyway.
        body = e.read().decode("utf-8", "replace")
        if "__NEXT_DATA__" in body:
            return body
        raise


# ---------- bwayrush ----------

def _js_object(s, start):
    """The JS object literal starting at s[start] ('{'), as a Python value. Keys are bare names and
    `void 0` is undefined; strings are JSON-style double-quoted."""
    depth, i, in_str = 0, start, False
    while True:
        c = s[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                break
        i += 1
    lit, out, j, in_str = s[start:i + 1], [], 0, False
    key_re, n = re.compile(r"([A-Za-z_$][\w$]*)\s*:"), len(s[start:i + 1])
    while j < n:
        c = lit[j]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(lit[j + 1])
                j += 2
                continue
            if c == '"':
                in_str = False
            j += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            j += 1
            continue
        prev = next((x for x in reversed(out) if x.strip()), "")
        if prev and prev[-1] in "{,":
            m = key_re.match(lit, j)
            if m:
                out.append(f'"{m.group(1)}":')
                j = m.end()
                continue
        if lit.startswith("void 0", j):
            out.append("null")
            j += 6
            continue
        out.append(c)
        j += 1
    return json.loads("".join(out))


def _offers(items):
    if isinstance(items, dict):  # standing room / special come as one offer, rush / lottery as a list
        items = [items]
    out = []
    for o in items or []:
        if not isinstance(o, dict):
            continue
        price = (o.get("price") or "").strip()
        if not price and not o.get("link"):
            continue
        out.append({"price": price, "type": (o.get("special_name") or o.get("type") or "").strip(),
                    "fee": (o.get("fee") or "").strip(), "note": (o.get("note") or "").strip(),
                    "link": (o.get("link") or "").strip()})
    return out


def parse_bwayrush(page):
    k = page.find("{shows:[")
    if k < 0:
        raise ValueError("bwayrush: show data not found")
    d = _js_object(page, k)
    shows = []
    for s in d.get("shows") or []:
        week = []
        for slot in (s.get("thisweek") or [])[:7]:
            slot = slot or {}
            week.append([t for t in (slot.get("m"), slot.get("e")) if t])
        shows.append({
            "title": s.get("title") or "", "theater": s.get("theater") or "", "link": s.get("link") or "",
            "level": s.get("theater_level") or "", "start": s.get("start"), "open": s.get("open"),
            "end": s.get("end"), "note": s.get("note") or "", "week": week + [[]] * (7 - len(week)),
            "rush": _offers(s.get("rush")), "lottery": _offers(s.get("lotto")),
            "sro": _offers(s.get("sro")), "special": _offers(s.get("special")),
        })
    monday = str(d.get("currentMonday") or "")
    week_of = f"{monday[:4]}-{monday[4:6]}-{monday[6:8]}" if len(monday) == 8 else None
    return {"week_of": week_of, "shows": shows}


# ---------- TodayTix ----------

def parse_todaytix(page, city):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise ValueError("todaytix: page data not found")
    data = json.loads(m.group(1))
    loc = "nyc" if city == "nyc" else "boston"
    paths = {int(i): p for p, i in re.findall(rf'href="(/{loc}/shows/(\d+)-[^"#?]+)"', page)}
    found = {}

    def walk(x):
        if isinstance(x, dict):
            if x.get("displayName") and ("lowPriceForRegularTickets" in x or "lowPriceForLotteryTickets" in x):
                sid = x.get("id")
                cur = found.setdefault(sid, {})
                for k, v in x.items():
                    if v is not None or k not in cur:
                        cur[k] = v
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    out = []
    for sid, x in found.items():
        if (x.get("locationSeoName") or loc) != loc:
            continue
        reg, lot = x.get("lowPriceForRegularTickets") or {}, x.get("lowPriceForLotteryTickets") or {}
        venue = x.get("venue")
        venue = venue.get("name") if isinstance(venue, dict) else venue
        path = paths.get(sid) or (f"/{loc}/shows/{sid}-{x['slug']}" if x.get("slug") else f"/{loc}/shows/{sid}")
        cat = x.get("category") or {}
        out.append({"name": x["displayName"], "venue": venue or "", "price": reg.get("value"),
                    "lottery": lot.get("value"), "category": cat.get("name") if isinstance(cat, dict) else "",
                    "url": "https://www.todaytix.com" + path})
    out.sort(key=lambda s: s["name"].lower())
    return out


# ---------- snapshot ----------

def load(path=SNAPSHOT):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def refresh(city, path=SNAPSHOT, max_age_hours=10, now=None, fetch=_get):
    """Refetch the sources when the snapshot is older than max_age_hours; keep each section's last good
    copy when its fetch fails. Returns the snapshot."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    snap = load(path)
    try:
        age = now - _dt.datetime.fromisoformat(snap.get("fetched_at"))
        if age < _dt.timedelta(hours=max_age_hours):
            return snap
    except (TypeError, ValueError):
        pass
    changed = False
    if city == "nyc":
        try:
            b = parse_bwayrush(fetch(BWAYRUSH_URL))
            if b["shows"]:
                snap["broadway"], changed = b, True
        except Exception as e:  # noqa: BLE001 - keep the old copy
            print(f"theater_deals: bwayrush failed: {e}")
    try:
        t = parse_todaytix(fetch(TODAYTIX_URL[city]), city)
        if t:
            snap["todaytix"], changed = t, True
    except Exception as e:  # noqa: BLE001
        print(f"theater_deals: todaytix failed: {e}")
    if changed:
        snap["fetched_at"] = now.isoformat(timespec="seconds")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=1, ensure_ascii=False)
            f.write("\n")
    return snap


# ---------- matching ----------

_DROP = re.compile(r"\b(on broadway|broadway|the musical|a new musical|musical|the play|in concert|nyc|boston)\b")


def norm(title):
    t = _html.unescape(title or "").lower().replace("&", " and ")
    t = re.sub(r"\(.*?\)| - .*$", " ", t)
    t = _DROP.sub(" ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"^\s*the\s+", "", " ".join(t.split()))
    return t


def _keys(title):
    """The show's name, normalised, and (for "Central Square Theater: Arcadia") the part after the colon."""
    full = norm(title)
    after = norm(title.split(":", 1)[1]) if title and ":" in title else ""
    return full, after


def _same_show(a, b):
    """Exact name match after normalising ("Aladdin" = "Aladdin on Broadway", "MJ" = "MJ The Musical");
    no partial matches, so "Wicked" never picks up "Wicked Little Letters"."""
    (af, aa), (bf, ba) = _keys(a), _keys(b)
    if not af or not bf:
        return False
    return af == bf or (aa and aa == bf) or (ba and ba == af)


def _match(title, pool, key="name"):
    for p in pool:
        if _same_show(title, p.get(key)):
            return p
    return None


# ---------- render ----------

def _money(v):
    if v in (None, ""):
        return ""
    if isinstance(v, str):
        return v
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


def _time_label(t):
    """'19:30' -> '7:30pm', '14:00' -> '2pm'."""
    try:
        h, m = (int(x) for x in t.split(":")[:2])
    except (ValueError, AttributeError):
        return t
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}{':%02d' % m if m else ''}{suffix}"


def _chip(kind, price, label, link, extra=""):
    text = " ".join(x for x in (f"<b>{_html.escape(price)}</b>" if price else "", _html.escape(label), extra) if x)
    body = f'<span class="td-kind">{kind}</span> {text}'
    if link:
        return f'<a class="td-chip td-{kind.lower()}" href="{_html.escape(link)}" target="_blank" rel="noopener">{body}</a>'
    return f'<span class="td-chip td-{kind.lower()}">{body}</span>'


def _offer_chips(kind, offers):
    chips = []
    for o in offers:
        label = o["type"]
        fee = o.get("fee") or ""
        if fee:
            label += f" {fee}" if fee.startswith("+") or "fee" in fee.lower() else f" + {fee} fee"
        chips.append(_chip(kind, o["price"], label, o["link"]))
    return chips


def _quick_links(city):
    if city == "nyc":
        links = [
            ("Broadway Direct lotteries", "https://lottery.broadwaydirect.com/"),
            ("Telecharge / Lucky Seat lotteries", "https://my.socialtoaster.com/st/lottery_select/?key=BROADWAY"),
            ("Digital rush (SocialToaster)", "https://my.socialtoaster.com/st/rush_select/?key=BROADWAY"),
            ("TodayTix rush &amp; lottery", TODAYTIX_URL["nyc"]),
            ("Lucky Seat", "https://www.luckyseat.com/"),
            ("Every policy (Playbill)", PLAYBILL_POLICIES_URL),
        ]
    else:
        links = [
            ("Lucky Seat lotteries", "https://www.luckyseat.com/"),
            ("TodayTix Boston", TODAYTIX_URL["boston"]),
            ("Broadway In Boston", "https://www.boston.broadway.com/"),
            ("ArtsBoston deals", "https://artsboston.org/"),
        ]
    return "".join(f'<a class="td-quick" href="{u}" target="_blank" rel="noopener">{t}</a>' for t, u in links)


def _week_grid(week, week_of, today):
    cells = []
    for i, times in enumerate(week[:7]):
        day = week_of + _dt.timedelta(days=i) if week_of else None
        past = bool(day and day < today)
        cls = "td-day" + (" td-past" if past else "") + (" td-today" if day == today else "")
        inner = "<br>".join(_time_label(t) for t in times) if times else "—"
        name = f"{DAYS[i]} {day.day}" if day else DAYS[i]
        cells.append(f'<div class="{cls}"><span class="td-dname">{name}</span>{inner}</div>')
    return f'<div class="td-week">{"".join(cells)}</div>'


def _dates_grid(days, today):
    """Boston: the next 7 days from the site's own calendar. days: {date: [labels]}."""
    cells = []
    for i in range(7):
        d = today + _dt.timedelta(days=i)
        times = days.get(d) or []
        cls = "td-day" + (" td-today" if i == 0 else "")
        cells.append(f'<div class="{cls}"><span class="td-dname">{DAYS[d.weekday()]} {d.day}</span>'
                     f'{"<br>".join(times) if times else "—"}</div>')
    return f'<div class="td-week">{"".join(cells)}</div>'


def _card(title, link, theater, grid, chips, flags, note=""):
    t = _html.escape(title)
    head = f'<a href="{_html.escape(link)}" target="_blank" rel="noopener">{t}</a>' if link else t
    chips_html = "".join(chips) or '<span class="td-none">No rush, lottery or discount listed</span>'
    return (f'<article class="td-show" data-flags="{" ".join(sorted(flags))}">'
            f'<div class="td-head"><h3>{head}</h3><span class="td-theater">{_html.escape(theater)}{note}</span></div>'
            f'{grid}<div class="td-chips">{chips_html}</div></article>')


def _filters(counts):
    btn = [('all', 'All shows')] + [(k, lbl) for k, lbl in (("rush", "Rush"), ("lottery", "Lottery"),
                                                           ("sro", "Standing room"), ("todaytix", "TodayTix"))
                                    if counts.get(k)]
    return '<div class="td-filters" role="group" aria-label="Show only">' + "".join(
        f'<button type="button" class="td-filter{" active" if k == "all" else ""}" data-f="{k}">{lbl}'
        f'{f" <small>{counts[k]}</small>" if k != "all" else ""}</button>' for k, lbl in btn) + "</div>"


def _nyc_board(snap, today):
    bw = snap.get("broadway") or {}
    tt = list(snap.get("todaytix") or [])
    try:
        week_of = _dt.date.fromisoformat(bw.get("week_of"))
    except (TypeError, ValueError):
        week_of = None
    cards, counts, used, later = [], {}, set(), []
    for s in sorted(bw.get("shows") or [], key=lambda s: norm(s["title"])):
        if s.get("level") and s["level"] != "broadway":
            continue
        if not any(s["week"]):  # not playing this week: a short "coming soon" line instead of an empty grid
            later.append(s)
            continue
        chips = (_offer_chips("Rush", s["rush"]) + _offer_chips("Lottery", s["lottery"]) +
                 _offer_chips("SRO", s["sro"]) + _offer_chips("Deal", s["special"]))
        flags = {k for k, v in (("rush", s["rush"]), ("lottery", s["lottery"]), ("sro", s["sro"])) if v}
        t = _match(s["title"], tt)
        if t:
            used.add(t["url"])
            flags.add("todaytix")
            chips.append(_chip("TodayTix", f"from {_money(t['price'])}" if t.get("price") else "", "tickets", t["url"]))
        for f in flags:
            counts[f] = counts.get(f, 0) + 1
        note = ""
        try:
            if s.get("open") and _dt.date.fromisoformat(s["open"]) > today:
                note = ' · <span class="td-tag">in previews</span>'
            elif s.get("end") and _dt.date.fromisoformat(s["end"]) <= today + _dt.timedelta(days=21):
                note = f' · <span class="td-tag">closes {_dt.date.fromisoformat(s["end"]):%b %-d}</span>'
        except ValueError:
            pass
        cards.append(_card(s["title"], s["link"], s["theater"], _week_grid(s["week"], week_of, today), chips, flags, note))
    for s in later:
        t = _match(s["title"], tt)
        if t:
            used.add(t["url"])
    more = [t for t in tt if t["url"] not in used]
    return cards, counts, week_of, more, later


def _boston_board(snap, today, events, lucky):
    tt = list(snap.get("todaytix") or [])
    shows = {}
    for t in tt:
        shows[norm(t["name"])] = {"title": t["name"], "theater": t["venue"], "link": "", "tt": t, "lucky": None}
    for l in lucky or []:
        try:
            if _dt.datetime.fromisoformat(l["closes"].replace("Z", "+00:00")).date() < today:
                continue
        except (KeyError, ValueError, AttributeError):
            pass
        hit = next((v for v in shows.values() if _same_show(v["title"], l.get("name"))), None)
        if hit:
            hit["lucky"] = l
        else:
            shows[norm(l.get("name"))] = {"title": l.get("name") or "", "theater": l.get("venue") or "", "link": "",
                                         "tt": None, "lucky": l}
    end = today + _dt.timedelta(days=7)
    cards, counts, later = [], {}, []
    for v in sorted(shows.values(), key=lambda v: norm(v["title"])):
        days, first = {}, None
        for e in events or []:
            t = e.get("_time")
            if not t or t.date() < today or not _same_show(v["title"], e.get("name")):
                continue
            if first is None or t < first:
                first = t
            if not v["link"] and e.get("url"):
                v["link"] = e["url"]
            if not v["theater"]:
                v["theater"] = e.get("venue") or ""
            if t.date() >= end:
                continue
            label = _time_label(f"{t.hour}:{t.minute:02d}") if (t.hour or t.minute) else "show"
            if label not in days.setdefault(t.date(), []):
                days[t.date()].append(label)
        chips, flags = [], set()
        l, t = v["lucky"], v["tt"]
        if l:
            flags.add("lottery")
            closes = ""
            try:
                closes = f"· closes {_dt.datetime.fromisoformat(l['closes'].replace('Z', '+00:00')):%b %-d}"
            except (KeyError, ValueError, AttributeError):
                pass
            chips.append(_chip("Lottery", _money(l.get("price")), "Lucky Seat", l.get("url"), closes))
        if t:
            flags.add("todaytix")
            if t.get("lottery"):
                flags.add("lottery")
                chips.append(_chip("Lottery", _money(t["lottery"]), "TodayTix", t["url"]))
            chips.append(_chip("TodayTix", f"from {_money(t['price'])}" if t.get("price") else "", "tickets", t["url"]))
        link = v["link"] or (t or {}).get("url") or (l or {}).get("url")
        if not days and not l:  # nothing this week: a short "later" line (a Lucky Seat lottery always gets a card)
            later.append({"title": v["title"], "theater": v["theater"], "link": (t or {}).get("url") or link,
                          "first": first, "price": (t or {}).get("price")})
            continue
        for f in flags:
            counts[f] = counts.get(f, 0) + 1
        cards.append(_card(v["title"], link, v["theater"], _dates_grid(days, today), chips, flags))
    return cards, counts, later


def render(city, today, snap=None, events=None, lucky=None):
    """The deals board's HTML ('' when there's nothing to show)."""
    snap = snap if snap is not None else load()
    more_html = ""
    if city == "nyc":
        cards, counts, week_of, more, later = _nyc_board(snap, today)
        title = "Broadway this week: showtimes &amp; every cheap way in"
        when = f"Week of {week_of:%a, %b %-d}" if week_of else "This week"
        credit = (f'Schedules, rush, lottery &amp; standing-room offers from <a href="{BWAYRUSH_URL}" target="_blank" '
                  f'rel="noopener">bwayrush.com</a>; prices from <a href="{TODAYTIX_URL["nyc"]}" target="_blank" '
                  f'rel="noopener">TodayTix</a>. Rules (ID, cash only, seats per person) are in '
                  f'<a href="{PLAYBILL_POLICIES_URL}" target="_blank" rel="noopener">Playbill&#x27;s policy guide</a>.')
        if later:
            def _start(s):
                try:
                    return f"from {_dt.date.fromisoformat(s['start']):%b %-d}"
                except (TypeError, ValueError):
                    return ""
            items = "".join(
                f'<li>{"<a href=" + chr(34) + _html.escape(s["link"]) + chr(34) + " target=_blank rel=noopener>" if s["link"] else ""}'
                f'{_html.escape(s["title"])}{"</a>" if s["link"] else ""}<span>{_html.escape(s["theater"])}</span>'
                f'<b>{_start(s)}</b></li>'
                for s in sorted(later, key=lambda s: s.get("start") or "9999"))
            more_html += f'<details class="td-more"><summary>Coming soon to Broadway ({len(later)})</summary><ul>{items}</ul></details>'
        if more:
            items = "".join(
                f'<li><a href="{_html.escape(t["url"])}" target="_blank" rel="noopener">{_html.escape(t["name"])}</a>'
                f'<span>{_html.escape(t["venue"])}</span><b>{"from " + _money(t["price"]) if t.get("price") else ""}'
                f'{" · lottery " + _money(t["lottery"]) if t.get("lottery") else ""}</b></li>' for t in more)
            more_html += f'<details class="td-more"><summary>Off-Broadway &amp; more on TodayTix ({len(more)})</summary><ul>{items}</ul></details>'
    else:
        cards, counts, later = _boston_board(snap, today, events, lucky)
        if later:
            later.sort(key=lambda x: (x["first"] is None, x["first"] or 0, norm(x["title"])))
            items = "".join(
                f'<li><a href="{_html.escape(x["link"] or "")}" target="_blank" rel="noopener">{_html.escape(x["title"])}</a>'
                f'<span>{_html.escape(x["theater"])}</span><b>{"from " + x["first"].strftime("%b %-d") if x["first"] else ""}'
                f'{" · tickets from " + _money(x["price"]) if x.get("price") else ""}</b></li>' for x in later)
            more_html = f'<details class="td-more"><summary>Later this season on TodayTix ({len(later)})</summary><ul>{items}</ul></details>'
        title = "Boston stage deals: lotteries, discounts &amp; this week&#x27;s shows"
        when = "Next 7 days"
        credit = (f'Prices from <a href="{TODAYTIX_URL["boston"]}" target="_blank" rel="noopener">TodayTix</a>; '
                  'lotteries from <a href="https://www.luckyseat.com/" target="_blank" rel="noopener">Lucky Seat</a>; '
                  'showtimes from our calendar.')
    if not cards:
        return ""
    updated = ""
    try:
        updated = f" · updated {_dt.datetime.fromisoformat(snap['fetched_at']).astimezone():%b %-d}"
    except (KeyError, TypeError, ValueError):
        pass
    return f"""<section class="td-board fold-peek" id="deals" data-foldbox="deals" aria-labelledby="td-title">
  <div class="td-top fold-head">
    <div><h2 id="td-title">{title}</h2>
    <p class="td-sub">{when}{updated} · {len(cards)} shows</p></div>{hub_theme.fold_button("showtimes and deals", shut=True)}
  </div>
  <div class="td-quicks">{_quick_links(city)}</div>
  {_filters(counts)}
  <div class="td-grid{' td-collapsed' if len(cards) > 12 else ''}">{"".join(cards)}</div>
  <button type="button" class="td-all">All {len(cards)} shows &amp; lottery links</button>
  {more_html}
  <p class="td-credit">{credit}</p>
</section>
<script>
(function () {{
  var b = document.querySelector('.td-board'); if (!b) return;
  var grid = b.querySelector('.td-grid'), all = b.querySelector('.td-all');
  function expand() {{ grid.classList.remove('td-collapsed'); }}
  all.addEventListener('click', function () {{
    expand();
    if (b.classList.contains('folded')) b.querySelector('.fold-btn').click();   // remembered, like any other section
  }});
  b.querySelectorAll('.td-filter').forEach(function (btn) {{
    btn.addEventListener('click', function () {{
      var f = btn.getAttribute('data-f');
      if (f !== 'all') expand();
      b.querySelectorAll('.td-filter').forEach(function (x) {{ x.classList.toggle('active', x === btn); }});
      b.querySelectorAll('.td-show').forEach(function (s) {{
        s.hidden = f !== 'all' && (' ' + s.getAttribute('data-flags') + ' ').indexOf(' ' + f + ' ') < 0;
      }});
    }});
  }});
}})();
</script>"""


CSS = """
  .td-board { margin:22px 0 28px; padding:18px; border:1px solid var(--border); border-radius:16px; background:var(--card); }
  /* The short version: filters and a row of shows to swipe through, then one button for the rest */
  .td-board.folded .td-quicks, .td-board.folded .td-more, .td-board.folded .td-credit, .td-board.folded .fold-btn { display:none; }
  .td-board.folded .td-filters { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; } .td-board.folded .td-filter { flex:none; }
  .td-board.folded .td-grid { display:flex; overflow-x:auto; scroll-snap-type:x proximity; align-items:stretch; padding-bottom:6px; }
  .td-board.folded .td-show { flex:0 0 min(310px, 84%); box-sizing:border-box; scroll-snap-align:start; }
  body .td-board:not(.folded) .td-grid:not(.td-collapsed) ~ .td-all { display:none; }
  .td-top { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; }
  .td-top h2 { margin:0 0 2px; font-size:clamp(18px,3.4vw,22px); }
  .td-sub { margin:0 0 12px; color:var(--muted); font-size:13px; }
  .td-quicks { display:flex; flex-wrap:wrap; gap:4px 18px; margin:0 0 12px; }
  .td-quick { padding:4px 0; color:var(--fg); font-weight:600; font-size:14px; text-decoration:underline; text-underline-offset:4px;
              text-decoration-color:color-mix(in srgb, currentColor 35%, transparent); }
  .td-quick:hover { text-decoration-color:currentColor; }
  .td-filters { display:flex; flex-wrap:wrap; gap:6px; margin:0 0 14px; }
  .td-filter { padding:5px 12px; border-radius:999px; border:1px solid var(--border); background:transparent; color:var(--fg);
               font:inherit; font-size:13px; cursor:pointer; }
  .td-filter small { color:var(--muted); }
  .td-filter.active { border-color:var(--accent); color:var(--accent); font-weight:700; }
  .td-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:12px; }
  .td-show { border:1px solid var(--border); border-radius:12px; padding:12px; background:var(--bg); display:flex; flex-direction:column; gap:9px; }
  .td-show[hidden], .td-collapsed .td-show:nth-child(n+13) { display:none; }
  .td-head h3 { margin:0; font-size:16px; line-height:1.25; }
  .td-head h3 a { color:var(--fg); text-decoration:none; }
  .td-head h3 a:hover { color:var(--accent); }
  .td-theater { color:var(--muted); font-size:12.5px; }
  .td-tag { color:var(--accent); font-weight:600; }
  .td-week { display:grid; grid-template-columns:repeat(7,1fr); gap:3px; font-size:11.5px; text-align:center; line-height:1.35; }
  .td-day { padding:4px 2px; border-radius:6px; background:var(--card); color:var(--fg); }
  .td-dname { display:block; color:var(--muted); font-size:10.5px; font-weight:700; text-transform:uppercase; letter-spacing:.03em; }
  .td-past { opacity:.45; }
  .td-today { outline:1.5px solid var(--accent); }
  .td-chips { display:flex; flex-wrap:wrap; gap:5px; }
  .td-chip { font-size:12.5px; padding:4px 9px; border-radius:8px; border:1px solid var(--border); color:var(--fg);
             text-decoration:none; background:var(--card); }
  a.td-chip:hover { border-color:var(--accent); }
  .td-kind { font-size:10.5px; font-weight:800; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
  .td-rush .td-kind { color:#f59e0b; } .td-lottery .td-kind { color:#a78bfa; } .td-sro .td-kind { color:#34d399; }
  .td-todaytix .td-kind { color:#f472b6; } .td-deal .td-kind { color:#60a5fa; }
  [data-theme="light"] .td-rush .td-kind { color:#b45309; } [data-theme="light"] .td-lottery .td-kind { color:#6d28d9; } [data-theme="light"] .td-sro .td-kind { color:#047857; }
  [data-theme="light"] .td-todaytix .td-kind { color:#be185d; } [data-theme="light"] .td-deal .td-kind { color:#1d4ed8; }
  .td-none { color:var(--muted); font-size:12.5px; }
  .td-more { margin:14px 0 0; }
  .td-more summary { cursor:pointer; font-weight:700; }
  .td-more ul { list-style:none; padding:0; margin:8px 0 0; columns:2 320px; }
  .td-more li { break-inside:avoid; padding:4px 0; font-size:13.5px; display:flex; gap:6px; flex-wrap:wrap; align-items:baseline; }
  .td-more li span { color:var(--muted); font-size:12px; }
  .td-more li b { font-size:12.5px; }
  .td-credit { margin:14px 0 0; color:var(--muted); font-size:12px; }
  .td-credit a { color:var(--muted); }
  @media (max-width:520px) { .td-board { padding:12px; } .td-grid { grid-template-columns:1fr; } }
"""


if __name__ == "__main__":
    import sys
    city = sys.argv[1] if len(sys.argv) > 1 else "nyc"
    s = refresh(city, max_age_hours=0)
    print(len((s.get("broadway") or {}).get("shows") or []), "broadway,", len(s.get("todaytix") or []), "todaytix")
