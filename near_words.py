"""Search that doesn't mind how a name is spaced: "sidequest", "side-quest" and "side quest" all find Side Quest
Books & Games, and "house of yes" finds HouseOfYes. Boston and NYC have the same file.

JS is what the search boxes share. joins() and rows() put the same thing in the main page's word index (ux_home.py),
where the page has no text to look at, only words. Both follow one rule for a match that runs over a gap between two
words, so ordinary searches stay as they were ("parks" isn't Park Slope, "atlas" isn't "at Las Palmas"): it starts on a
word of two letters or more that isn't "at" or "the" (unless there's a second gap: "thebellhouse"), and past the gap it has four letters or reaches the word's end."""

STOP_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "the", "to", "with"}
MIN_LETTERS = 5
MIN_USES = 5   # a pair of words in fewer titles than this isn't worth its place in the index

JS = r"""// near_words.py: a name typed with or without its spaces
function flatWords(s){return (String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g)||[]).join(' ');}
// Is q in t (both from flatWords), whatever either does with its spaces?
function sameWords(t,q){
  var s=q.replace(/ /g,''), m; if(s.length<5) return false;
  if(!sameWords.made||sameWords.n>99){sameWords.made={}; sameWords.n=0;}
  var re=sameWords.made[s]; if(!re){re=sameWords.made[s]=new RegExp(' '+s.split('').join(' ?'),'g'); sameWords.n++;}
  var stop=/^(?:a|an|and|at|for|in|of|on|the|to|with)$/; t=' '+t+' '; re.lastIndex=0;
  function gaps(x){var out={}, n=0; for(var i=0;i<x.length;i++) if(x.charAt(i)===' ') out[n]=1; else n++; return out;}
  while((m=re.exec(t))){
    var a=gaps(m[0].slice(1)), b=gaps(q), first=0, last=0;   // where one has a space and the other doesn't
    for(var i=1;i<s.length;i++) if(!a[i]!==!b[i]){first=first||i; last=i;}
    if(!first||(first>1&&(first<last||!stop.test(s.slice(0,first)))&&(s.length-last>3||(s.length-last>1&&/^s? /.test(t.slice(re.lastIndex)))))) return true;
    re.lastIndex=m.index+1;
  }
  return false;
}
// For a search that takes its words one by one: word i of all, alone or run together with the one beside it
function nearWord(t,w,i,all){return sameWords(t,flatWords(w))||(i+1<all.length&&sameWords(t,flatWords(w+' '+all[i+1])))||(i>0&&sameWords(t,flatWords(all[i-1]+' '+w)));}
"""


def add_to(script):
    """A page's script, with the functions above in a script of their own before it."""
    return "<script>\n" + JS + "</script>\n" + script


def joins(ws, most):
    """{"sidequestbooks": (4, 9), ...}: each run of up to `most` words in ws, written as one, and where its words end."""
    out = {}
    for i, w in enumerate(ws):
        if len(w) < 2 or w in STOP_WORDS or w[0].isdigit():
            continue
        run = ws[i:i + most]
        while run and run[-1] in STOP_WORDS:
            run = run[:-1]
        if len(run) > 1 and sum(map(len, run)) >= MIN_LETTERS:
            ends, at = [], 0
            for x in run[:-1]:
                at += len(x)
                ends.append(at)
            out["".join(run)] = tuple(ends)
    return out


def rows(cards, words, known):
    """The index's lines for names written as one word: "~sidequestbooks 4,9". cards: each event's {"names": [its
    title, then its venue and area]}. A pair from the titles needs MIN_USES of them. When the joined form is also a
    word of its own (known: "popup", "bookclub"), the events that have it as two are listed too, as [ids]; otherwise
    the page looks the two words up."""
    uses, where, ends, always = {}, {}, {}, set()
    for n, c in enumerate(cards):
        names = c.get("names") or []
        got = {}
        for k, text in enumerate(names):
            # An address after a comma isn't part of the name
            one = joins(words(text if not k else str(text or "").split(",")[0]), 3 if k else 2)
            got.update(one)
            if k:
                always.update(one)
        for j, cut in got.items():
            uses[j] = uses.get(j, 0) + 1
            ends[j] = cut
            if j in known:
                where.setdefault(j, []).append(n)
    return [(f"~{j} {','.join(map(str, ends[j]))}", where.get(j, []))
            for j in sorted(ends) if j in always or uses[j] >= MIN_USES]
