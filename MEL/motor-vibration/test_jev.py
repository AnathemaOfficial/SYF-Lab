"""Exercise the local gate, provider input boundary and paired outcome accounting."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jev


def report(peak=1.49, flagged=0):
    return json.dumps({
        "schema": jev.REPLAY_SCHEMA,
        "source": "secret-fault-label",
        "recording": {"sha256": "private-identifier", "complete_windows": 10},
        "detector": {"method": "centered-rms-ratio", "threshold_ratio": 1.5},
        "summary": {"peak_ratio": peak, "anomalous_windows": flagged},
    }).encode()


def provider_reply():
    return {"model": "test-fixture", "answers": {"assessment": {
        "type": "choice", "choice": "insufficient",
        "probabilities": {"nominal": 0.2, "review": 0.1, "insufficient": 0.7},
        "confidence": 0.4,
    }}}


class JevTests(unittest.TestCase):
    def test_dry_run_withholds_identity_and_ground_truth(self):
        with patch.object(jev, "call_jev") as api:
            positive = jev.evaluate(report(), "review", "jev-latest", False)
            negative = jev.evaluate(report(), "nominal", "jev-latest", False)
        api.assert_not_called()
        self.assertEqual(positive["jev"]["request"], negative["jev"]["request"])
        state = positive["jev"]["request"]["state"]
        self.assertEqual(state, {"complete_windows": 10, "anomalous_windows": 0,
                                 "peak_ratio": 1.49, "threshold_ratio": 1.5})
        self.assertEqual(positive["baseline"]["outcome"], "miss")
        self.assertEqual(positive["assisted"]["outcome"], "unmeasured")
        self.assertIsNone(positive["jev"]["latency_ms"])

    def test_clear_capture_uses_local_result_in_both_arms_even_in_live_mode(self):
        with patch.object(jev, "call_jev") as api:
            clear = jev.evaluate(report(3, 10), "nominal", "jev-latest", True)
        api.assert_not_called()
        self.assertEqual(clear["baseline"], clear["assisted"])
        self.assertEqual(clear["assisted"]["outcome"], "false_alarm")
        self.assertEqual(clear["jev"]["status"], "local_only")

    def test_both_margin_boundaries_route(self):
        for peak, flagged in ((1.35, 0), (1.65, 1)):
            with self.subTest(peak=peak):
                result = jev.evaluate(report(peak, flagged), None, "jev-latest", False)
                self.assertEqual(result["jev"]["status"], "pending")
                self.assertEqual(result["baseline"]["outcome"], "unlabeled")

    def test_lower_boundary_of_custom_threshold(self):
        capture = json.loads(report(0.945))
        capture["detector"]["threshold_ratio"] = 1.05
        result = jev.evaluate(json.dumps(capture).encode(), None, "jev-latest", False)
        self.assertEqual(result["jev"]["status"], "pending")

    def test_live_response_preserves_abstention(self):
        with patch.dict("os.environ", {"TYPESAFE_API_KEY": "unit-test-only"}), \
                patch.object(jev, "call_jev", return_value=provider_reply()) as api:
            row = jev.evaluate(report(), "review", "jev-latest", True)
        api.assert_called_once_with(row["jev"]["request"], "unit-test-only")
        self.assertEqual(row["assisted"]["outcome"], "abstained")
        self.assertEqual(row["jev"]["answer"]["model"], "test-fixture")
        self.assertGreaterEqual(row["jev"]["latency_ms"], 0)

    def test_reject_malformed_provider_distribution(self):
        reply = provider_reply()
        reply["answers"]["assessment"]["probabilities"]["nominal"] = float("nan")
        with self.assertRaises(ValueError):
            jev.checked_answer(reply)

    def test_live_choice_can_correct_both_kinds_of_baseline_errors(self):
        for capture, label, before, after in (
            (report(1.48, 0), "review", "miss", "true_positive"),
            (report(1.52, 1), "nominal", "false_alarm", "true_negative"),
        ):
            with self.subTest(label=label):
                reply = provider_reply()
                answer = reply["answers"]["assessment"]
                answer["choice"] = label
                answer["probabilities"] = {key: float(key == label) for key in jev.CHOICES}
                answer["confidence"] = 1.0
                with patch.dict("os.environ", {"TYPESAFE_API_KEY": "test-fixture"}), \
                        patch.object(jev, "call_jev", return_value=reply):
                    row = jev.evaluate(capture, label, "jev-latest", True)
                self.assertEqual(row["baseline"]["outcome"], before)
                self.assertEqual(row["assisted"]["outcome"], after)

    def test_malformed_replay_fails_before_a_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "bad.json")
            path.write_bytes(report(3, 0))
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(jev.__file__)), str(path), "--live"],
                capture_output=True, text=True,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("inconsistent peak", proc.stderr)
        self.assertEqual(proc.stdout, "")


if __name__ == "__main__":
    unittest.main()
