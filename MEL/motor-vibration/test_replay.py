"""CLI regression tests for the motor vibration replay."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPLAY = Path(__file__).with_name("replay.py")


class ReplayTests(unittest.TestCase):
    def run_replay(
        self, reference: list[int], recording: list[int | str]
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            reference_path = Path(directory) / "reference.csv"
            recording_path = Path(directory) / "recording.csv"
            for path, values in ((reference_path, reference), (recording_path, recording)):
                rows = "\n".join(str(value) for value in values)
                path.write_text(f"acceleration\n{rows}\n", encoding="utf-8")

            return subprocess.run(
                [
                    sys.executable,
                    str(REPLAY),
                    "--reference",
                    str(reference_path),
                    "--recording",
                    str(recording_path),
                    "--sample-rate-hz",
                    "128",
                    "--window-samples",
                    "4",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

    def test_uses_median_reference_and_flags_inclusive_threshold(self) -> None:
        result = self.run_replay(
            [-4, 4, -4, 4, -2, 2, -2, 2, -2, 2, -2, 2],
            [98, 102, 98, 102, -3, 3, -3, 3, 10_000],
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["recording"]["complete_windows"], 2)
        self.assertEqual(report["recording"]["discarded_samples"], 1)
        self.assertEqual(report["summary"]["anomalous_windows"], 1)
        self.assertEqual(report["summary"]["peak_window_index"], 1)
        self.assertEqual(report["summary"]["peak_ratio"], 1.5)

    def test_rejects_short_reference(self) -> None:
        result = self.run_replay([-2, 2, -2], [-2, 2, -2, 2])

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("reference.csv: at least one complete window is required", result.stderr)

    def test_report_identifies_both_exact_inputs(self) -> None:
        result = self.run_replay([-1, 1, -1, 1], [-3, 3, -3, 3])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema"], "syf-lab.motor-vibration.replay.v1")
        for role, amplitude in (("reference", 1), ("recording", 3)):
            lines = ["acceleration", *[str(-amplitude), str(amplitude)] * 2, ""]
            digest = hashlib.sha256(os.linesep.join(lines).encode("ascii")).hexdigest()
            self.assertEqual(report[role]["sha256"], digest)

    def test_rejects_constant_reference(self) -> None:
        result = self.run_replay([3, 3, 3, 3], [-1, 1, -1, 1])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("reference median RMS", result.stderr)

    def test_rejects_nonfinite_recording_even_in_discarded_tail(self) -> None:
        result = self.run_replay([-2, 2, -2, 2], [-2, 2, -2, 2, "NaN"])

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("recording.csv:6: sample must be finite", result.stderr)


if __name__ == "__main__":
    unittest.main()
