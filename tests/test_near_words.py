"""Search finds a name with or without its spaces (near_words.py), and ordinary searches stay as they were."""
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import near_words  # noqa: E402
import ux_home  # noqa: E402

SAME = [("side quest books games", "sidequest"), ("side quest books games", "sidequestbooks"), ("write night at side quest", "side quest"),
        ("sidequest night", "side quest"), ("the bell house", "bellhouse"), ("house of yes", "houseofyes"), ("houseofyes", "house of yes"),
        ("open mic night", "openmic"), ("winter pop ups", "popup"), ("a popup shop", "pop up"), ("the bell house", "thebellhouse")]
OTHER = [("park slope", "parks"), ("wine social", "wines"), ("dinner at las palmas", "atlas"), ("the atlantic", "theatl"), ("art is long", "artist"),
         ("artist talk", "art i"), ("side street quest", "sidequest"), ("inside quest", "sidequest"), ("side quest", "sideq")]


def _node(src):
    done = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class NearWordsTest(unittest.TestCase):
    def test_spacing_does_not_matter(self):
        pairs = SAME + OTHER
        got = _node(near_words.JS + f"console.log(JSON.stringify({json.dumps(pairs)}.map(p=>sameWords(p[0],p[1]))));")
        self.assertEqual([p for p, ok in zip(pairs, got) if ok], SAME)

    def test_words_one_by_one(self):
        got = _node(near_words.JS + """var t=flatWords("Write Night, Side Quest Books & Games"), u=flatWords("SideQuest: Trivia");
          function all(t,ws){return ws.every(function(w,i){return (' '+t).indexOf(' '+w)>=0||nearWord(t,w,i,ws);});}
          console.log(JSON.stringify([all(t,['sidequest','night']),all(t,['side-quest']),all(u,['trivia','side','quest']),all(t,['sidequest','trivia'])]));""")
        self.assertEqual(got, [True, True, True, False])

    def test_the_main_page_search(self):
        cards = [("Write Night", "Side Quest Books & Games, 1 Bow Market Way"), ("SideQuest live", "The Rockwell"), ("Quest for the West Side", "Armory"),
                 ("Brunch", "Park Slope Social"), ("Parks clean-up", "Franklin Park")] + [(f"Open Mic {n}", "Lizard Lounge") for n in range(near_words.MIN_USES)]
        index = ux_home.build_search_index([("2099-01-05", [{"main": f"{t} {v}", "more": "", "flags": [], "names": [t, v, None]} for t, v in cards])])
        js = ux_home.HOME_JS
        js = js[js.index("const UX_STOP"):js.index("// The day's cards in the order")]
        got = _node("const searchInput={value:'',addEventListener(){}}, deferredTmpl=null, CITY_LABELS_MAP={}, freeOnlyChk=null, lgbtqOnlyChk=null, picksOnlyChk=null, "
                    "featuredOnly=false, uxUnder20=false;" + ("" if "const uxIndexUrl" in js else "const uxIndexUrl='';") + js + f"const text={json.dumps(index)};" + """
          const rows=text.split('\\n').slice(1).map(l=>l.split('\\t')); uxIndex={days:[],total:%d,words:rows.map(r=>r[0]),rows};
          const look=q=>{searchInput.value=q; const r=uxLookup(uxQueryWords(q),{key:'',sets:()=>[]}); return r.strong;};
          console.log(JSON.stringify(['sidequest','side-quest','parks','openmic','bowmarket'].map(look)));""" % len(cards))
        mics = list(range(5, len(cards)))
        self.assertEqual(got, [[0, 1, 2], [0, 1, 2], [4], mics, [0]])   # as if typed with the space

    def test_words_in_the_description(self):
        """The whole word, or a phrase side by side, counts like a title; anything looser waits behind the button."""
        cards = [("Book Club One", ""), ("Book Club Two", ""), ("Book Clubs Three", ""),
                 ("Queer Reads", "A monthly book club for all"), ("Reading Party", "Not a book club. Read with friends"),
                 ("Comedy", "Book your ticket at the club"), ("Nightgowns", "A drag show"), ("Game Night", "We play Red Dragon Inn"),
                 ("Disco", "Free before 11"), ("Drag Bingo", ""), ("Free Yoga", "")]
        index = ux_home.build_search_index([("2099-01-05", [{"main": t, "more": d, "flags": [], "names": [t, "", None]} for t, d in cards])])
        js = ux_home.HOME_JS
        js = js[js.index("const UX_STOP"):js.index("// The day's cards in the order")]
        got = _node("const searchInput={value:'',addEventListener(){}}, deferredTmpl=null, CITY_LABELS_MAP={}, freeOnlyChk=null, lgbtqOnlyChk=null, picksOnlyChk=null, "
                    "featuredOnly=false, uxUnder20=false;" + ("" if "const uxIndexUrl" in js else "const uxIndexUrl='';") + js + f"const text={json.dumps(index)};" + """
          const rows=text.split('\\n').slice(1).map(l=>l.split('\\t')); uxIndex={days:[],total:%d,words:rows.map(r=>r[0]),rows};
          const look=q=>{searchInput.value=q; const r=uxLookup(uxQueryWords(q),{key:'',sets:()=>[]}); return [r.strong,r.weak];};
          console.log(JSON.stringify(['book club','book clubs','drag','free'].map(look)));""" % len(cards))
        self.assertEqual(got[0], [[0, 1, 2, 3], [4, 5]])
        self.assertEqual(got[1][0], [0, 1, 2, 3])   # singular and plural find each other in a phrase
        self.assertEqual(got[2], [[6, 9], [7]])     # "Dragon" isn't drag
        self.assertEqual(got[3], [[10], [8]])       # free before 11 isn't a free event

    def test_only_common_title_pairs_are_kept(self):
        cards = [{"names": ["Fat Cat", "The Bell House"]}] + [{"names": ["Pop Up", "Popup"]}] * 5
        keys = dict(near_words.rows(cards, ux_home.words, {"popup"}))
        self.assertEqual(keys, {"~bellhouse 4": [], "~popup 3": [1, 2, 3, 4, 5]})   # popup is a word too, so its events are listed


if __name__ == "__main__":
    unittest.main()
