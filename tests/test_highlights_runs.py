"""/highlights/ leaves out shows that run every day when only a roundup post's sync picked them."""
import datetime as _dt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402

TODAY = _dt.datetime.now(EASTERN).date()


def _ev(name, venue, days, category="theater"):
    d = TODAY + _dt.timedelta(days=days)
    return {"name": name, "venue": venue, "date": f"{d.isoformat()}T19:00:00", "category": category,
            "url": "https://t/" + name.replace(" ", "")}


def _pick(slug, name, venue, days=2, from_post=True):
    h = {"id": f"{TODAY.isoformat()}-{slug}", "match": {"name_contains": name, "venue_contains": venue},
         "badge": "Editor's Pick", "start_date": TODAY.isoformat(),
         "expires": (TODAY + _dt.timedelta(days=days)).isoformat()}
    if from_post:
        h["from_post"] = True
    return h


def _hub(events, picks):
    with mock.patch("template._load_highlights", return_value=picks):
        return template.filter_events_for_hub(template.HUBS["highlights"], events)


class HighlightsRuns(unittest.TestCase):
    def test_post_pick_of_a_nightly_show_is_left_out(self):
        run = [_ev("Cirque Dreams Holidaze", "Citizens Bank Opera House", i) for i in range(8)]
        one_off = _ev("Bonobo", "Roadrunner", 1, category="music")
        got = _hub(run + [one_off], [_pick("cirque", "cirque dreams", "opera house"), _pick("bonobo", "bonobo", "")])
        self.assertEqual([e["name"] for e in got], ["Bonobo"])

    def test_hand_written_pick_of_a_run_stays(self):
        run = [_ev("Peter Pan Goes Wrong", "Emerson Colonial", i) for i in range(8)]
        got = _hub(run, [_pick("peter-pan", "peter pan goes wrong", "", days=9, from_post=False)])
        self.assertGreater(len(got), 3)

    def test_post_pick_of_a_seasonal_run_stays(self):
        run = [_ev("Winter Lights", "Boston Common", i, category="outdoors") for i in range(8)]
        got = _hub(run, [_pick("winter-lights", "winter lights", "")])
        self.assertEqual(len(got), 3)

    def test_runs_need_four_dates_in_the_window(self):
        evs = [_ev("Weekly Jazz", "Wally's", 0), _ev("Weekly Jazz", "Wally's", 7)] + \
              [_ev("Far Run", "Somewhere", 20 + i) for i in range(6)]
        self.assertEqual(template.compute_runs(evs), set())


if __name__ == "__main__":
    unittest.main()
