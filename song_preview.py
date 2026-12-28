"""The 30-second song in a music event's details (event_panel.py): who's playing, from the event's title, and a song of theirs
from Apple's free iTunes Search API, asked by the visitor's own browser.

A song is only shown when Apple's artist has exactly the name in the title, because the wrong band is worse than no preview.
Tributes, karaoke, classes and themed parties get none. Two acts with the same name can't be told apart.

Not on iPhones: other developers report that Apple sends an iPhone's search to the Music app instead of answering it, and then the
details just open without a song. Asking for them from a Cloudflare Worker doesn't work (tried December 28, 2026): Apple answers
"rate limit exceeded" to nearly everything from Cloudflare's shared addresses.
"""
# Apple's own "Listen on Apple Music" badge, which its terms want beside a preview. From section 1.1 of
# https://marketing.services.apple/apple-music-identity-guidelines, which says not to change the picture: at least 30 pixels
# high, with a tenth of its height clear around it. The credit line it asks for is on /terms/ (policy_pages.py).
BADGE = "static/apple-music-badge.png"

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
    // Only an answer is kept: after a failed try it asks again next time.
    const evSongs = new Map();
    async function evSong(title) {
      for (const name of evActs(title)) {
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

"""

LINK = f'<img src="/{BADGE}" width="96" height="32" alt="Listen on Apple Music">'
