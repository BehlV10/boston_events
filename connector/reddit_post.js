// The Reddit post layout, shared with the "Make a Reddit post" panel on the neighborhood pages:
// neighborhood_pages.py copies this file into /neighborhoods/reddit.js with the `export` keywords removed.
// So: no imports, and only syntax a few-years-old phone browser can run.
//
// A pick is { title, url, venue, date: "2026-12-18", time: "19:30" or null, price, free, sold_out, category,
// place (shown when it isn't the post's own area), also: "also Sat, Dec 19" }.

export const REDDIT_MAX_CHARS = 40000;   // Reddit's limit for a post body

// Links the weekly roundups don't post: social pages that need a login, Eventbrite, listing sites, and Posh, which
// was in a Crown Heights post that Reddit's spam filter removed (event_roundups 08497a7).
const NO_POST_HOSTS = ["facebook.com", "fb.com", "fb.me", "instagram.com", "instagr.am", "eventbrite.com", "eventbrite.co.uk",
  "evbuc.com", "songkick.com", "bandsintown.com", "donyc.com", "do617.com", "allevents.in", "seatgeek.com", "stubhub.com",
  "vividseats.com", "posh.vip", "eventschaser.com", "hothousejazz.com", "thecomedybureau.com", "harvardsquare.com",
  "thebostoncalendar.com", "events.brooklynpaper.com", "events.bxtimes.com", "events.qns.com", "nyctrivialist.com"];

export function postableLink(url) {
  const m = /^https?:\/\/([^/?#:]+)/i.exec(url || "");
  if (!m) return false;
  const host = m[1].toLowerCase();
  if (NO_POST_HOSTS.some((h) => host === h || host.endsWith("." + h))) return false;
  if (/\.ics(?:[?#]|$)/i.test(url)) return false;   // a calendar feed, not a page
  return !/^https?:\/\/[^/]+\/e\/[^/?#]*-tickets-\d+/i.test(url);   // Eventbrite on any of its country domains
}

// Standing services, classes and group runs: never news to a neighborhood.
const ROUTINE = new RegExp("\\b(?:support group|support letters|counsell?ing|appointments? available|(?:smart|refuge) recovery|"
  + "(?:aa|na|al-anon) meeting|testing (?:mon|tues|wednes|thurs|fri|satur|sun)days?|(?:hiv|sti|std|covid) test(?:ing|s)?|blood drive|"
  + "office hours|info(?:rmation)? session|webinar|run club|(?:community|group|loop|social) run|language exchange|"
  + "story ?time|speed dating|singles (?:mixer|party|mingle)|bottle service|class|classes|lessons?|"
  + "school tour|bible study|worship|(?:sunday|church) service)\\b", "i");
// A course by its page, whatever it's called ("Watercolor Food Illustration", "Fixing Our Eyes on Jesus").
const CLASS_PAGE = /\/(?:courses|classes)\/|bible-stud/i;
// Weekly nights and workouts, unless it's a special edition ("Holiday Trivia", "Karaoke Finals").
const WEEKLY = /\b(?:trivia|bingo|karaoke|open mic|friday night magic|commander|mtg|dungeons (?:and|&) dragons|happy hour|yoga|hatha|vinyasa|pilates|zumba|fitness|circuit training)\b/i;
const SPECIAL = /\b(?:holiday|christmas|xmas|hanukkah|kwanzaa|new year|nye|halloween|valentine|anniversary|edition|finals?|championship|launch|premiere)/i;

export function isRoutine(pick) {
  const title = (pick.title || "").replace(/\b(?:working|world|first|master|middle|upper|high)[ -]?class\b/gi, " ");
  if ((pick.category || "").toLowerCase() === "dance class" || ROUTINE.test(title) || CLASS_PAGE.test(pick.url || "")) return true;
  return WEEKLY.test(title) && !SPECIAL.test(title);
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const LONG_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dateParts(iso) {
  const d = new Date(iso + "T12:00:00Z");
  return { dow: d.getUTCDay(), month: MONTHS[d.getUTCMonth()], day: d.getUTCDate(), year: d.getUTCFullYear() };
}

/** "Fri, Dec 18" */
export function shortDate(iso) {
  const p = dateParts(iso);
  return DAYS[p.dow] + ", " + p.month + " " + p.day;
}

/** "19:30" -> "7:30PM", "20:00" -> "8PM" */
export function timeLabel(hhmm) {
  const m = /^(\d{2}):(\d{2})/.exec(hhmm || "");
  if (!m) return "";
  const h = Number(m[1]);
  return ((h + 11) % 12 + 1) + (m[2] === "00" ? "" : ":" + m[2]) + (h < 12 ? "AM" : "PM");
}

/** Plain text that can't turn into Markdown: listing titles are other people's words. */
export function mdText(s) {
  return String(s == null ? "" : s).replace(/\s+/g, " ").trim().replace(/[\\`*_[\]~^<>#|]/g, "\\$&");
}

function mdUrl(url) {
  // The full luma.com address: short-link domains look like spam to Reddit.
  return String(url).trim().replace(/^https?:\/\/(?:www\.)?lu\.ma\//i, "https://luma.com/").replace(/[\s()<>\\[\]]/g, (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0"));
}

const CITY = "(?:new york(?: city)?|nyc|manhattan|brooklyn|queens|(?:the )?bronx|staten island|boston|cambridge|somerville|brookline|quincy|san francisco|oakland|berkeley)";
const CITY_TAIL = new RegExp("\\s*,\\s*" + CITY + "(?:\\s*,?\\s*[a-z]{2})?(?:\\s+\\d{5})?(?:\\s*,?\\s*(?:usa?|united states))?$", "i");
const CITY_PARENS = new RegExp("\\s*\\((?:[^()]*,\\s*)?" + CITY + "\\s*(?:,[^()]*)?\\)$", "i");

/** "Cordelia, Brooklyn" and "Barn (1 Main St, Brooklyn, NY 11216, USA)" without the address. */
export function venueName(v) {
  const s = (v || "").trim();
  return s.replace(CITY_PARENS, "").replace(CITY_TAIL, "").trim() || s;
}

function pickLine(p) {
  const name = venueName(p.venue);
  const title = (p.title || "").trim().replace(/\s*:$/, "");
  const venue = name && !title.toLowerCase().includes(name.toLowerCase()) ? name : "";
  const facts = [p.times || timeLabel(p.time), p.free ? "Free" : p.price, p.place, p.also].filter(Boolean).map(mdText).join(" · ");
  return "* **[" + mdText(title) + "](" + mdUrl(p.url) + ")**" + (venue ? " @ " + mdText(venue) : "") + (facts ? " · " + facts : "");
}

function key(s) { return (s || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim(); }

/** One line per event: a second show the same day joins its times, other days become "also Sat, Dec 19". */
export function collapseRepeats(picks) {
  const groups = new Map();
  for (const p of picks) {
    const k = (key(p.title) || p.title) + "|" + key(p.venue);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(p);
  }
  return [...groups.values()].map((all) => {
    const first = all[0];
    const times = [...new Set(all.filter((p) => p.date === first.date && p.time).map((p) => timeLabel(p.time)))];
    const dates = [...new Set(all.map((p) => p.date))].slice(1);
    const out = { ...first };
    if (times.length > 1) out.times = times.length > 3 ? times[0] + " and later" : times.slice(0, -1).join(", ") + " & " + times[times.length - 1];
    if (dates.length) out.also = dates.length > 3 ? "also " + dates.length + " more days to " + shortDate(dates[dates.length - 1]) : "also " + dates.map(shortDate).join(", ");
    return out;
  });
}

/** How many events a post starts with: about 25 for a week, as in the weekly neighborhood roundups. */
export function defaultCount(days) { return Math.max(5, Math.round(days * 3.6)); }

function hash(s) {
  let h = 7;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h;
}

/** Picks from strongest to weakest, so "the best N" is the first N and N + 1 only ever adds one. Each has a `rank`
 * from event_rank.py (0-100); routine listings drop below everything else and links we don't post go last. Every
 * further pick from the same venue or day counts a little less, so one busy bar or Saturday doesn't fill the post.
 * The best decent event of each day comes before any day's second, so a short post doesn't skip a quiet Tuesday.
 * `linkPenalty: false` keeps Eventbrite and similar links in place (search results, where any link is fine). */
const DECENT = 40;   // a day with nothing this strong can stay empty
export function rankPicks(picks, most = Infinity, { linkPenalty = true } = {}) {
  const pool = picks.map((p) => ({ p, venue: key(venueName(p.venue)) || key(p.title), tie: (hash(p.title + p.date) % 1000) / 1000,
    score: (p.rank == null ? 50 : p.rank) - (isRoutine(p) ? 100 : 0) - (!linkPenalty || postableLink(p.url) ? 0 : 1000) }));
  const venues = {}, days = {}, out = [];
  while (pool.length && out.length < most) {
    let best = 0, top = -Infinity;
    const emptyDay = (c) => !days[c.p.date] && c.score >= DECENT;
    const fill = pool.some(emptyDay);
    for (let i = 0; i < pool.length; i++) {
      const c = pool[i];
      if (fill && !emptyDay(c)) continue;
      const v = c.score + c.tie - (venues[c.venue] || 0) - (days[c.p.date] || 0);
      if (v > top) { top = v; best = i; }
    }
    const c = pool.splice(best, 1)[0];
    venues[c.venue] = (venues[c.venue] || 0) + 1;
    days[c.p.date] = (days[c.p.date] || 0) + 1;
    out.push(c.p);
  }
  return out;
}

/** Length as Reddit counts it: an emoji is one character. */
export function postLength(body) { return Array.from(body).length; }

/** { title, body } for picks already in start order. `site` ({ name, url, area }) adds one line after the intro
 * linking to the area's own page, or to the site when it has none (no `area`). */
export function redditPost({ place, from, to, picks, site }) {
  const a = dateParts(from), b = dateParts(to);
  const day = (p) => DAYS[p.dow] + " " + p.month + " " + p.day;
  const title = "Things to do in " + place + ": " + (from === to ? "" : day(a) + " – ") + day(b) + ", " + b.year;
  const out = ["Here's what's on in " + mdText(place) + (from === to ? " on " + LONG_DAYS[a.dow] : "") + ". Add anything I missed in the comments!"];
  if (site) {
    const link = (text) => "[" + mdText(text) + "](" + mdUrl(site.url) + ")";
    out.push("", site.area ? "*See " + link("all " + site.area.replace(/^the /, "") + " events") + " on " + mdText(site.name) + ", updated twice a day.*"
      : "*More events on " + link(site.name) + ", updated twice a day.*");
  }
  let cur = null;
  for (const p of picks) {
    if (p.date !== cur) {
      cur = p.date;
      const d = dateParts(cur);
      out.push("", "## 📅 " + (LONG_DAYS[d.dow] + ", " + d.month + " " + d.day).toUpperCase());
    }
    out.push(pickLine(p));
  }
  return { title, body: out.join("\n") + "\n" };
}
