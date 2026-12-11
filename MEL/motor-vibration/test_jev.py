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

    def test_below_lower_margin_uses_only_local_nominal(self):
        with patch.object(jev, "call_jev") as api:
            row = jev.evaluate(report(1.34), "nominal", "jev-latest", True)
        api.assert_not_called()
        self.assertEqual(row["jev"]["status"], "local_only")
        self.assertEqual(row["assisted"]["outcome"], "true_negative")

    def test_invalid_programmatic_args_prevent_calls(self):
        for args in (
            (report().decode(), "review", "jev-latest", True),
            (report(), "unknown", "jev-latest", True),
            (report(), None, None, True), (report(), None, " ", True),
            (report(), None, "", True), (report(), None, "jev\rlatest", True),
            (report(), None, "jev-latest", "false"),
        ):
            with self.subTest(args=args[1:]), patch.object(jev, "call_jev") as api:
                with self.assertRaises(ValueError):
                    jev.evaluate(*args)
                api.assert_not_called()

    def test_live_request_requires_a_valid_key(self):
        for key in ("", "split key"):
            with self.subTest(key=key), patch.dict("os.environ", {"TYPESAFE_API_KEY": key}), \
                    patch.object(jev, "call_jev") as api:
                with self.assertRaisesRegex(ValueError, "TYPESAFE_API_KEY"):
                    jev.evaluate(report(), None, "jev-latest", True)
                api.assert_not_called()

    def test_http_status_and_oversize_replies_are_rejected(self):
        for status, payload, message in ((403, b"", "HTTP 403"), (200, b"x" * 65537, "64 KiB")):
            with self.subTest(status=status), patch.object(jev.http.client, "HTTPSConnection") as https:
                conn = https.return_value
                response = conn.getresponse.return_value
                response.status = status
                response.read.return_value = payload
                with self.assertRaisesRegex(ValueError, message):
                    jev.call_jev({}, "test-key")
                conn.close.assert_called_once()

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

    def test_reject_invalid_probability_sum_and_losing_choice(self):
        for p, expected in ((0.6, "sum"), (0.8, "inconsistent")):
            with self.subTest(expected=expected):
                reply = provider_reply()
                answer = reply["answers"]["assessment"]
                answer["probabilities"] = {"nominal": p, "review": 0.1, "insufficient": 0.1}
                with self.assertRaisesRegex(ValueError, expected):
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
