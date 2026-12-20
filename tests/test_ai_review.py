"""scripts/ai_review.py: the AI check that publishes clear submissions on its own (Dec 2026).

A submission is approved only when the plain checks pass and the model approves with no concerns;
everything else, including errors and a missing key, is left for a person."""
import importlib.util
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("ai_review", os.path.join(ROOT, "scripts", "ai_review.py"))
ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ai)

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
PAGE = "Free Coding Meetup at the Cambridge Public Library, Monday Dec 21, 5:30pm. Everyone welcome."


def _event(**kw):
    e = {"name": "Free Coding Meetup", "venue": "Cambridge Public Library", "city": "cambridge",
         "address": "449 Broadway, Cambridge, MA", "date": "2026-12-21T17:30:00-05:00",
         "url": "https://example.org/events", "price": "Free"}
    e.update(kw)
    return e


def _gemini(verdict):
    resp = mock.Mock()
    resp.raise_for_status = lambda: None
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(verdict)}]}}]}
    return mock.Mock(return_value=resp)


class AiReviewTest(unittest.TestCase):
    def test_clear_event_is_approved(self):
        post = _gemini({"approve": True, "reason": "Real library meetup.", "concerns": []})
        v = ai.review_event(_event(), "key", fetch=lambda u: PAGE, post=post, now=NOW)
        self.assertTrue(v["approve"])
        sent = post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
        self.assertIn("<<<LINKED_PAGE_TEXT", sent)   # page text goes in as quoted data

    def test_model_concerns_leave_it_for_review(self):
        post = _gemini({"approve": True, "reason": "Probably fine.", "concerns": ["price differs"]})
        self.assertFalse(ai.review_event(_event(), "key", fetch=lambda u: PAGE, post=post, now=NOW)["approve"])

    def test_plain_checks_run_before_the_model(self):
        post = _gemini({"approve": True, "reason": "x", "concerns": []})
        cases = [
            _event(date="2026-12-01T19:00:00-05:00"),                        # past
            _event(city="other", address="12 Main St, Portland, ME", venue="Hall"),  # not Boston
            _event(url=""),                                                   # nothing to check
        ]
        for e in cases:
            self.assertFalse(ai.review_event(e, "key", fetch=lambda u: PAGE, post=post, now=NOW)["approve"])
        v = ai.review_event(_event(), "key", fetch=lambda u: "Buy cheap watches online", post=post, now=NOW)
        self.assertFalse(v["approve"])
        self.assertIn("doesn't mention the event", v["reason"])
        post.assert_not_called()

    def test_no_key_or_error_leaves_it_for_review(self):
        self.assertFalse(ai.review_event(_event(), "", fetch=lambda u: PAGE, now=NOW)["approve"])
        boom = mock.Mock(side_effect=RuntimeError("down"))
        self.assertFalse(ai.review_event(_event(), "key", fetch=lambda u: PAGE, post=boom, now=NOW)["approve"])

    def test_source_needs_events_and_approval(self):
        probe = {"found": True, "name": "Cambridge Dev Lab", "website": "https://example.org", "count": 4,
                 "sample": [{"name": "Coding class", "date": "2026-12-21T22:30:00+00:00"}]}
        self.assertTrue(ai.review_source(probe, "key", post=_gemini({"approve": True, "reason": "ok", "concerns": []}))["approve"])
        self.assertFalse(ai.review_source({"found": False}, "key")["approve"])

    def test_daily_cap_and_quota_fall_back_to_review(self):
        post = _gemini({"approve": True, "reason": "x", "concerns": []})
        with mock.patch.dict(os.environ, {"AI_CHECKS_TODAY": str(ai.DAILY_CAP)}):
            v = ai.review_event(_event(), "key", fetch=lambda u: PAGE, post=post, now=NOW)
        self.assertFalse(v["approve"])
        self.assertIn("used up", v["reason"])
        post.assert_not_called()   # no call spent once the cap is reached
        err = ai.requests.HTTPError(response=mock.Mock(status_code=429))
        v = ai.review_event(_event(), "key", fetch=lambda u: PAGE, post=mock.Mock(side_effect=err), now=NOW)
        self.assertFalse(v["approve"])
        self.assertIn("quota", v["reason"])

    def test_one_small_call(self):
        post = _gemini({"approve": True, "reason": "ok", "concerns": []})
        ai.review_event(_event(), "key", fetch=lambda u: PAGE * 400, post=post, now=NOW)
        self.assertEqual(post.call_count, 1)
        body = post.call_args.kwargs["json"]
        self.assertLessEqual(body["generationConfig"]["maxOutputTokens"], 300)
        self.assertLess(len(body["contents"][0]["parts"][0]["text"]), 5000)

    def test_workflow_publishes_only_approved_events(self):
        with open(os.path.join(ROOT, ".github", "workflows", "community-event.yml"), encoding="utf-8") as f:
            wf = f.read()
        self.assertIn("scripts/ai_review.py event", wf)
        self.assertIn("if: steps.ai.outputs.approve == 'true'", wf)
        self.assertIn("gh workflow run scrape.yml --ref main -f reuse_listings=true", wf)


if __name__ == "__main__":
    unittest.main()
