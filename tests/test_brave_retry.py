from unittest import TestCase
from unittest.mock import patch

import brave_review


class ReviewRetry(TestCase):
    def test_small_scoring_game_requires_goal_and_corners(self):
        brief = ("Tap the star to add one point and move to the next corner. "
                 "At 5 points show You win. Provide a reset button.")
        self.assertEqual(brave_review.scoring_rules(brief), (5, True, True, True))
        self.assertEqual(brave_review.scoring_rules("Click for +1. First to 7 points wins."),
                         (7, False, False, False))
        for other in [brief + " Add a timer.", "Reach 4 points to win.",
                      "Tap to score one point. At 30 points you win.", "Read my work notes."]:
            self.assertIsNone(brave_review.scoring_rules(other))

    def test_offline_game_blocks_hidden_external_import(self):
        packet = {"entry": "index.html", "game": True, "files": {
            "index.html": "<style>@import url('https://example.invalid/font.css')</style>"}}
        report = brave_review.inspect_bundle(packet, "brave")
        self.assertFalse(report["passed"])
        self.assertIn("external CSS", report["issues"][0])

    def test_timeout_reuses_identical_bundle_once(self):
        bundle = {"files": {"index.html": "<p>hello</p>"}}
        failure = {"issues": ["390px: timed out during screen capture"], "passed": False}
        ok = {"passed": True, "issues": []}
        with patch.object(brave_review, "_inspect_once", side_effect=[failure, ok]) as check:
            self.assertTrue(brave_review.inspect_bundle(bundle, "brave")["passed"])
            self.assertEqual(check.call_count, 2)
            self.assertTrue(all(call.args[0] is bundle for call in check.call_args_list))

    def test_never_retry_confirmed_game_defects_or_slow_runs(self):
        for issues, elapsed in [
            (["390px: missing control", "1366px: timed out during page load"], 2),
            (["390px: timed out during interaction plan"], 18),
        ]:
            with patch.object(brave_review, "_inspect_once", return_value={"issues": issues, "passed": False}) as check, \
                    patch("time.monotonic", side_effect=[0, elapsed]):
                self.assertFalse(brave_review.inspect_bundle({}, "brave")["passed"])
                check.assert_called_once()
