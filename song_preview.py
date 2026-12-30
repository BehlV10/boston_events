"""The 30-second song in a music event's details (event_panel.py): who's playing, from the event's title, and a song of theirs
from Apple's free iTunes Search API.

A song is only shown when Apple's artist has exactly the name in the title, because the wrong band is worse than no preview.
Tributes, karaoke, classes and themed parties get none. Two acts with the same name can't be told apart.

Pre-resolved and cached across scrapes:
- During a build (refresh()), new music artists are looked up once on Apple's iTunes Search API and saved in
  song_previews.json (modeled after film_posters.py). Artists already in the cache are reused without calling the API again;
  misses are retried after RETRY_DAYS and hits refreshed after REFRESH_DAYS.
- write_public() writes only the current calendar's hits to static/song_previews.json.
- In the browser, evSong() loads /static/song_previews.json (same-origin, so iPhones / iOS Safari work without hitting
  itunes.apple.com/search, which iOS blocks) and falls back to live iTunes search only if an artist isn't in the static file.
"""
from datetime import date, timedelta
import json
import os
import re
import time
import unicodedata
from urllib.parse import urlparse

import requests

# Apple's own "Listen on Apple Music" badge, which its terms want beside a preview. From section 1.1 of
# https://marketing.services.apple/apple-music-identity-guidelines, which says not to change the picture: at least 30 pixels
# high, with a tenth of its height clear around it. The credit line it asks for is on /terms/ (policy_pages.py).
BADGE = "static/apple-music-badge.png"
PUBLIC_PATH = "static/song_previews.json"
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "song_previews.json")

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
MAX_LOOKUPS = 80      # new artists looked up per build (iTunes allows ~20 req/min)
LOOKUP_DELAY = 0.35   # seconds between API calls
RETRY_DAYS = 14       # re-check cached misses after 14 days
REFRESH_DAYS = 90     # re-check cached hits after 90 days

_NOT_THEM_RE = re.compile(
    r"\b(?:" + "|".join([
        r"karaoke", r"open\s+(?:mic|jam)", r"house\s+band", r"cover\s+band", r"trivia", r"bingo", r"brunch",
        r"jam\s+session", r"sing[-\s]?along", r"dance\s+party", r"listening\s+(?:party|session)",
        r"dj\s+(?:night|set)", r"silent\s+disco", r"battle\s+of\s+the\s+bands",
        r"(?:vinyl|emo|goth|theme|disco|\d0s)\s+(?:night|party)", r"disco\s+ball",
        r"tributes?", r"salutes?", r"celebrat\w+", r"honou?ring", r"remembering", r"homage",
        r"(?:music|songs|sounds?|life|lives|times|spirit|best|night|evening|festival)\s+of", r"performs?", r"plays",
        r"singing", r"experience", r"candlelight", r"vs", r"versus", r"inspired\s+by", r"in\s+the\s+style", r"sings",
        r"class(?:es)?", r"workshops?", r"lessons?", r"essentials", r"fundamentals", r"intro(?:duction)?\s+to",
        r"after\s+effects", r"photoshop", r"ableton", r"seminar", r"lecture", r"camp", r"cruise",
        r"exhibitions?", r"murder\s+mystery", r"paint", r"add[-\s]?on", r"not\s+an?\s+(?:event|concert)\s+ticket",
    ]) + r")\b",
    re.IGNORECASE,
)

_PLAIN_WORDS = frozenset((
    "a an and the of in on at for to with by from this every all our your free live music jazz blues folk soul funk rock pop r b rnb hip hop house techno disco latin salsa swing bachata reggae "
    "reggaeton classical indie metal punk country bluegrass gospel opera dance dancing fusion acoustic electronic night nights late early day days evening afternoon morning matinee weekly monthly annual "
    "monday mondays tuesday tuesdays wednesday wednesdays thursday thursdays friday fridays saturday saturdays sunday sundays weekend january february march april may june july august september october "
    "november december winter spring summer fall autumn holiday holidays christmas xmas hanukkah halloween thanksgiving valentines new year years nye eve happy hour hours open jam session sessions party parties "
    "show shows showcase concert concerts recital series festival fest event events performance club lounge bar cafe piano guitar violin organ big band bands orchestra ensemble trio quartet quintet sextet duo solo "
    "group choir chorus singer singers songwriter songwriters dj djs special guest guests friends more tba tbd tickets ticket boston cambridge somerville brookline allston brighton dorchester fenway roxbury "
    "charlestown city love peace wave darkwave industrial magic dinner lunch drinks food art arts culture fun community family kids first last second third one two three full set sets set1 set2 late show early"
).split())

_TRIM_RE = re.compile(r'^[\s,.:;|/•*~+&"“”–—-]+|[\s,:;|/•*~+&"“”–—-]+$')
_NUM_WORD_RE = re.compile(r"^\d+(?:st|nd|rd|th|pm|am|s)?$")
_BRACKET_RE = re.compile(r"[(\[{][^)\]}]*[)\]}]")
_PREFIX_RE = re.compile(r"^(?:(?:free|sold\s*out|postponed|rescheduled|new date|just added)\s*[:!–—-]+\s*)+", re.IGNORECASE)
_PRESENTS_RE = re.compile(r"^[^:]{1,60}?\b(?:presents\b\s*:?|present\s*:)\s*", re.IGNORECASE)
_TAIL_RE = re.compile(
    r"\s+(?:(?:north american|world|us|usa|farewell|reunion|album|record|ep|single|the)\s+)*"
    r"(?:tour|release(?:\s+(?:show|party|concert))?|tickets?|live|in concert|residency|(?:night|day|set|vol\.?)\s*\d+.*)$",
    re.IGNORECASE,
)
_ROLE_PREFIX_RE = re.compile(r"^(?:(?:very\s+)?special\s+guests?|headliner|featuring)\s+", re.IGNORECASE)
_SPLIT_RE = re.compile(r"\s*[,/|•+&]\s*|\s+(?:and|x|b2b)\s+", re.IGNORECASE)
_THEIR_RE = re.compile(r"\s+(?:&|\+|and)\s+(?=(?:the|his|her|their|friends)\b)", re.IGNORECASE)
_MAIN_SEP_RE = re.compile(r"\s*:\s+|:$|\s+[-–—@|•]+\s+|\s+(?:w/|at\s|with\s|feat(?:uring)?\b\.?|ft\b\.?|starring\s)\s*", re.IGNORECASE)
_SOLO_RE = re.compile(r"\s+(?:duo|trio|quartet|quintet|sextet|septet|octet|nonet|group|band)$", re.IGNORECASE)
_RIGHT_TOUR_RE = re.compile(r"\b(?:tour|album|release|residency|live|night\s+\d|solo)\b", re.IGNORECASE)
_LEFT_PARTY_RE = re.compile(r"\b(?:party|rave|hits|bash|ball|covers?|unplugged)\b", re.IGNORECASE)
_GUEST_CUT_RE = re.compile(r"\s+[-–—@|]\s+|\s+at\s+|:\s+")

_cache = None


class RateLimited(Exception):
    pass


def _trim(s):
    return re.sub(r"\s+", " ", _TRIM_RE.sub("", s))


def name_key(s):
    s = unicodedata.normalize("NFKD", str(s or "")).lower()
    s = "".join(ch for ch in s if not unicodedata.combining(ch) and ch not in "'’‘`´")
    s = re.sub(r"[&+]", " and ", s)
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE)
    s = s.replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


def bare_name(s):
    k = name_key(s)
    return k[4:] if k.startswith("the ") else k


def same_act(a, b):
    ba = bare_name(a)
    return bool(ba) and ba == bare_name(b)


def _is_plain(s):
    return all(w in _PLAIN_WORDS or _NUM_WORD_RE.match(w) for w in name_key(s).split(" "))


def _tail(s):
    return _trim(_TAIL_RE.sub("", _trim(s)))


def extract_acts(title):
    """Python twin of JS evActs(title): candidate artist names from a music event title, best first."""
    title = str(title or "")[:300]
    if _NOT_THEM_RE.search(title):
        return []
    s = _trim(_BRACKET_RE.sub(" ", title))
    s = _PREFIX_RE.sub("", s)
    s = _trim(_PRESENTS_RE.sub("", s))
    out, seen = [], set()

    def add(name, short=False):
        name = _ROLE_PREFIX_RE.sub("", _tail(name))
        n = bare_name(name)
        if len(n) < 2 or n in seen or _is_plain(name) or (short and len(name.split()) < 2):
            return
        seen.add(n)
        out.append(name)

    def lineup(part):
        return len(part.split()) > 6 and bool(_SPLIT_RE.search(part))

    def each(part):
        if _SPLIT_RE.search(part):
            for p in _SPLIT_RE.split(_THEIR_RE.sub("\n", part)):
                add(p.split("\n")[0], True)

    m = _MAIN_SEP_RE.search(s)
    left = s[:m.start()] if m else s
    right = s[m.end():] if m else ""
    sep = m.group(0) if m else ""
    if (not m or (re.search(r"at|with", sep, re.IGNORECASE) and len(s.split()) < 6)) and not lineup(s):
        add(s)
    if m and not lineup(left):
        add(left, not bool(_RIGHT_TOUR_RE.search(right)))
    solo = _SOLO_RE.sub("", left)
    if solo != left:
        add(solo, True)
    each(left)
    if m and re.search(r":|w/|with|feat|ft|starring", sep, re.IGNORECASE) and not _LEFT_PARTY_RE.search(left):
        guests = _GUEST_CUT_RE.split(right)[0]
        if not lineup(guests):
            add(guests, True)
        each(guests)
    return out[:3]


def _apple_url(url, hosts):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and any(host == h or host.endswith("." + h) for h in hosts):
            return parsed.geturl()
    except ValueError:
        pass
    return ""


def pick_song(results, name):
    """Pick the first iTunes song result whose artistName matches `name` exactly, with Apple-hosted URLs."""
    for r in results or []:
        if not same_act(r.get("artistName"), name):
            continue
        audio = _apple_url(r.get("previewUrl"), ("apple.com",))
        link = _apple_url(r.get("trackViewUrl"), ("apple.com",))
        if audio and link:
            return {
                "artist": r.get("artistName") or "",
                "track": r.get("trackName") or "",
                "audio": audio,
                "art": _apple_url(r.get("artworkUrl100"), ("mzstatic.com", "apple.com")),
                "link": link,
            }
    return None


def _load(path=CACHE_PATH):
    global _cache
    if path != CACHE_PATH:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
    if _cache is None:
        try:
            with open(CACHE_PATH, encoding="utf-8") as f:
                data = json.load(f)
                _cache = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save(data, path=CACHE_PATH):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def _lookup(name):
    """Query Apple's iTunes Search API for one artist name. Raises RateLimited on 403/429 or network error."""
    try:
        r = requests.get(
            ITUNES_SEARCH_URL,
            params={"term": name, "media": "music", "entity": "song", "attribute": "artistTerm", "limit": "25", "country": "US"},
            timeout=10,
        )
    except requests.RequestException as err:
        raise RateLimited(str(err)) from err
    if r.status_code in (403, 429):
        raise RateLimited(f"HTTP {r.status_code}")
    if not r.ok:
        raise RateLimited(f"HTTP {r.status_code}")
    return pick_song((r.json() or {}).get("results"), name)


def _is_stale(entry, today):
    ts = entry.get("ts")
    if not ts:
        return True
    try:
        age = (today - date.fromisoformat(ts)).days
    except ValueError:
        return True
    return age >= (RETRY_DAYS if entry.get("miss") else REFRESH_DAYS)


def _music_titles(events):
    titles = []
    for e in events or []:
        if (e.get("category") or "").lower() != "music":
            continue
        t = e.get("name") or e.get("title") or ""
        if t:
            titles.append(t)
    return titles


def refresh(events, path=CACHE_PATH, today=None, max_lookups=MAX_LOOKUPS, delay=LOOKUP_DELAY):
    """Look up previews for new music artists and persist them in song_previews.json.
    Artists already cached (and not stale) are reused without calling the API.
    """
    today = today or date.today()
    today_s = today.isoformat()
    cache = _load(path)
    changed = False
    looked_up = 0
    seen = set()

    for title in _music_titles(events):
        acts = extract_acts(title)
        if not acts:
            continue
        # If any candidate for this title already has a fresh hit in cache, no API call needed for this title.
        if any((e := cache.get(bare_name(a))) and not e.get("miss") and not _is_stale(e, today) for a in acts):
            continue
        for name in acts:
            k = bare_name(name)
            if not k or k in seen:
                continue
            seen.add(k)
            existing = cache.get(k)
            if existing and not _is_stale(existing, today):
                if not existing.get("miss"):
                    break
                continue
            if looked_up >= max_lookups:
                break
            if looked_up > 0 and delay:
                time.sleep(delay)
            try:
                song = _lookup(name)
            except RateLimited:
                if changed:
                    _save(cache, path)
                return cache
            looked_up += 1
            changed = True
            cache[k] = {**song, "ts": today_s} if song else {"miss": True, "ts": today_s}
            if song:
                break
        if looked_up >= max_lookups:
            break

    if changed:
        _save(cache, path)
    return cache


def public_map(events, path=CACHE_PATH):
    """Return {bare_artist: {artist, track, audio, art, link}} for current calendar music events."""
    cache = _load(path)
    out = {}
    for title in _music_titles(events):
        for name in extract_acts(title):
            k = bare_name(name)
            entry = cache.get(k)
            if entry and not entry.get("miss") and entry.get("audio") and entry.get("link"):
                out[k] = {f: entry[f] for f in ("artist", "track", "audio", "art", "link") if f in entry}
                break
    return out


def write_public(events, out_path=None, cache_path=CACHE_PATH):
    """Write the compact static/song_previews.json served to browsers (including iPhones)."""
    out_path = out_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), PUBLIC_PATH)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    data = public_map(events, path=cache_path)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return data


JS = r"""
    // ---- song_preview.py ----
    // Nights where the names in the title aren't who's playing (tributes, themed parties), and things that aren't a show
    const EV_NOT_THEM = new RegExp("\\b(?:" + [
      "karaoke", "open\\s+(?:mic|jam)", "house\\s+band", "cover\\s+band", "trivia", "bingo", "brunch", "jam\\s+session", "sing[-\\s]?along", "dance\\s+party",
      "listening\\s+(?:party|session)", "dj\\s+(?:night|set)", "silent\\s+disco", "battle\\s+of\\s+the\\s+bands", "(?:vinyl|emo|goth|theme|disco|\\d0s)\\s+(?:night|party)", "disco\\s+ball",
      "tributes?", "salutes?", "celebrat\\w+", "honou?ring", "remembering", "homage", "(?:music|songs|sounds?|life|lives|times|spirit|best|night|evening|festival)\\s+of", "performs?", "plays",
      "singing", "experience", "candlelight", "vs", "versus", "inspired\\s+by", "in\\s+the\\s+style", "sings",
      "class(?:es)?", "workshops?", "lessons?", "essentials", "fundamentals", "intro(?:duction)?\\s+to", "after\\s+effects", "photoshop", "ableton", "seminar", "lecture", "camp", "cruise",
      "exhibitions?", "murder\\s+mystery", "paint", "add[-\\s]?on", "not\\s+an?\\s+(?:event|concert)\\s+ticket",
    ].join("|") + ")\\b", "i");
    // A title or part of one made only of these isn't a name ("Live Jazz", "New Year's Eve 2026")
    const EV_PLAIN = new Set(("a an and the of in on at for to with by from this every all our your free live music jazz blues folk soul funk rock pop r b rnb hip hop house techno disco latin salsa swing bachata reggae " +
      "reggaeton classical indie metal punk country bluegrass gospel opera dance dancing fusion acoustic electronic night nights late early day days evening afternoon morning matinee weekly monthly annual " +
      "monday mondays tuesday tuesdays wednesday wednesdays thursday thursdays friday fridays saturday saturdays sunday sundays weekend january february march april may june july august september october " +
      "november december winter spring summer fall autumn holiday holidays christmas xmas hanukkah halloween thanksgiving valentines new year years nye eve happy hour hours open jam session sessions party parties " +
      "show shows showcase concert concerts recital series festival fest event events performance club lounge bar cafe piano guitar violin organ big band bands orchestra ensemble trio quartet quintet sextet duo solo " +
      "group choir chorus singer singers songwriter songwriters dj djs special guest guests friends more tba tbd tickets ticket boston cambridge somerville brookline allston brighton dorchester fenway roxbury " +
      "charlestown city love peace wave darkwave industrial magic dinner lunch drinks food art arts culture fun community family kids first last second third one two three full set sets set1 set2 late show early").split(" "));

    const evTrim = s => s.replace(/^[\s,.:;|/•*~+&"“”–—-]+|[\s,:;|/•*~+&"“”–—-]+$/g, "").replace(/\s+/g, " ");

    function evNameKey(s) {
      return String(s || "").normalize("NFKD").toLowerCase().replace(/[\u0300-\u036f'’‘`´]/g, "").replace(/[&+]/g, " and ").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    }
    const evBare = s => evNameKey(s).replace(/^the /, "");
    const evSameAct = (a, b) => !!evBare(a) && evBare(a) === evBare(b);

    const evWords = s => s.split(/\s+/).length;
    const EV_SPLIT = /\s*[,/|•+&]\s*|\s+(?:and|x|b2b)\s+/i, EV_THEIR = /\s+(?:&|\+|and)\s+(?=(?:the|his|her|their|friends)\b)/i;
    const evIsPlain = s => evNameKey(s).split(" ").every(w => EV_PLAIN.has(w) || /^\d+(?:st|nd|rd|th|pm|am|s)?$/.test(w));
    // What follows a name without being part of it
    const evTail = s => evTrim(evTrim(s).replace(/\s+(?:(?:north american|world|us|usa|farewell|reunion|album|record|ep|single|the)\s+)*(?:tour|release(?:\s+(?:show|party|concert))?|tickets?|live|in concert|residency|(?:night|day|set|vol\.?)\s*\d+.*)$/i, ""));

    // Who might be playing, most likely first. Nothing when the title doesn't say.
    function evActs(title) {
      title = String(title || "").slice(0, 300);
      if (EV_NOT_THEM.test(title)) return [];
      let s = evTrim(title.replace(/[([{][^)\]}]*[)\]}]/g, " "));
      s = s.replace(/^(?:(?:free|sold\s*out|postponed|rescheduled|new date|just added)\s*[:!–—-]+\s*)+/i, "");   // "FREE: ...", but Free Range and Free Nationals keep their names
      s = evTrim(s.replace(/^[^:]{1,60}?\b(?:presents\b\s*:?|present\s*:)\s*/i, ""));
      const out = [], seen = new Set();
      const add = (name, short) => {
        name = evTail(name).replace(/^(?:(?:very\s+)?special\s+guests?|headliner|featuring)\s+/i, "");
        const n = evBare(name);
        // One word cut out of a longer title is too often just a word: "Peace, Love & Lights" isn't the band Peace
        if (n.length < 2 || seen.has(n) || evIsPlain(name) || (short && evWords(name) < 2)) return;
        seen.add(n); out.push(name);
      };
      // "Earth, Wind & Fire" and "Panic! at the Disco" are tried whole, a long line-up only name by name
      const lineup = part => evWords(part) > 6 && EV_SPLIT.test(part);
      // "Mojo & the Mayhem" has Mojo in it, not a band called the Mayhem
      const each = part => { if (EV_SPLIT.test(part)) part.replace(EV_THEIR, "\n").split(EV_SPLIT).forEach(p => add(p.split("\n")[0], true)); };
      const m = /\s*:\s+|:$|\s+[-–—@|•]+\s+|\s+(?:w\/|at\s|with\s|feat(?:uring)?\b\.?|ft\b\.?|starring\s)\s*/i.exec(s);
      const left = m ? s.slice(0, m.index) : s, right = m ? s.slice(m.index + m[0].length) : "";
      if ((!m || (/at|with/i.test(m[0]) && evWords(s) < 6)) && !lineup(s)) add(s);
      if (m && !lineup(left)) add(left, !/\b(?:tour|album|release|residency|live|night\s+\d|solo)\b/i.test(right));
      const solo = left.replace(/\s+(?:duo|trio|quartet|quintet|sextet|septet|octet|nonet|group|band)$/i, "");
      if (solo !== left) add(solo, true);
      each(left);
      if (m && /:|w\/|with|feat|ft|starring/i.test(m[0]) && !/\b(?:party|rave|hits|bash|ball|covers?|unplugged)\b/i.test(left)) {
        const guests = right.split(/\s+[-–—@|]\s+|\s+at\s+|:\s+/)[0];
        if (!lineup(guests)) add(guests, true);
        each(guests);
      }
      return out.slice(0, 3);
    }
    function evAppleUrl(u, hosts) {
      try { const x = new URL(u); return x.protocol === 'https:' && hosts.some(h => x.hostname === h || x.hostname.endsWith('.' + h)) ? x.href : ''; } catch (_) { return ''; }
    }
    function evPickSong(results, name) {
      for (const r of results || []) {
        if (!evSameAct(r.artistName, name)) continue;
        const audio = evAppleUrl(r.previewUrl, ['apple.com']), link = evAppleUrl(r.trackViewUrl, ['apple.com']);
        if (audio && link) return { artist: r.artistName, track: r.trackName || '', audio, art: evAppleUrl(r.artworkUrl100, ['mzstatic.com', 'apple.com']), link };
      }
      return null;
    }
    function evSavedSong(s) {
      if (!s || typeof s !== 'object') return null;
      const audio = evAppleUrl(s.audio, ['apple.com']), link = evAppleUrl(s.link, ['apple.com']);
      return audio && link ? { artist: String(s.artist || ''), track: String(s.track || ''), audio, art: evAppleUrl(s.art, ['mzstatic.com', 'apple.com']), link } : null;
    }
    // Pre-resolved previews from the build (same-origin, so iPhones don't need to call itunes.apple.com/search).
    let evSaved = null;
    function evLoadSaved() {
      if (evSaved) return evSaved;
      if (typeof location === 'undefined') return Promise.resolve({});
      evSaved = fetch('/__PUBLIC__').then(r => r.ok ? r.json() : {}).catch(() => ({}));
      return evSaved;
    }
    // Only an answer is kept: after a failed try it asks again next time.
    const evSongs = new Map();
    async function evSong(title) {
      const acts = evActs(title);
      if (!acts.length) return null;
      const saved = await evLoadSaved();
      for (const name of acts) {
        const hit = evSavedSong(saved && saved[evBare(name)]);
        if (hit) return hit;
      }
      for (const name of acts) {
        const k = evBare(name);
        if (!evSongs.has(k)) {
          try {
            const r = await fetch('https://itunes.apple.com/search?' + new URLSearchParams({ term: name, media: 'music', entity: 'song', attribute: 'artistTerm', limit: '25', country: 'US' }), { referrerPolicy: 'no-referrer' });
            if (!r.ok) return null;
            evSongs.set(k, evPickSong((await r.json()).results, name));
          } catch (_) { return null; }
        }
        if (evSongs.get(k)) return evSongs.get(k);
      }
      return null;
    }

""".replace("__PUBLIC__", PUBLIC_PATH)

LINK = f'<img src="/{BADGE}" width="96" height="32" alt="Listen on Apple Music">'
