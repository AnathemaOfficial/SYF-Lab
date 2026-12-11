"""Replay vibration recordings against a simple per-window RMS baseline."""

import argparse
import csv
import hashlib
import io
import json
import math
import statistics
from pathlib import Path


def measure_recording(path, window_samples):
    """Return source identity, complete-window measurements, and the trailing count."""
    data = path.read_bytes()
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["acceleration"]:
        raise ValueError(f"{path}: expected a single acceleration column")

    measurements = []
    window = []
    for row in rows:
        if len(row) != 1:
            raise ValueError(f"{path}:{rows.line_num}: expected one sample")
        try:
            sample = float(row[0])
        except ValueError:
            raise ValueError(f"{path}:{rows.line_num}: invalid sample") from None
        if not math.isfinite(sample):
            raise ValueError(f"{path}:{rows.line_num}: sample must be finite")
        window.append(sample)
        if len(window) == window_samples:
            # Population standard deviation is RMS about the window mean.
            measurements.append(statistics.pstdev(window))
            window.clear()

    if not measurements:
        raise ValueError(f"{path}: at least one complete window is required")
    source = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "complete_windows": len(measurements),
        "discarded_samples": len(window),
    }
    return source, measurements


def replay(args):
    reference, reference_rms = measure_recording(args.reference, args.window_samples)
    recording, recording_rms = measure_recording(args.recording, args.window_samples)
    baseline = statistics.median(reference_rms)
    if not math.isfinite(baseline) or baseline <= 0:
        raise ValueError("reference median RMS must be positive and finite")

    peak_rms = max(recording_rms)
    return {
        "schema": "syf-lab.motor-vibration.replay.v1",
        "source": args.source,
        "sample_rate_hz": args.sample_rate_hz,
        "window_samples": args.window_samples,
        "reference": reference,
        "recording": recording,
        "detector": {
            "method": "centered-rms-ratio",
            "reference_median_rms": baseline,
            "threshold_ratio": args.threshold_ratio,
        },
        "summary": {
            "anomalous_windows": sum(
                rms / baseline >= args.threshold_ratio for rms in recording_rms
            ),
            "peak_ratio": peak_rms / baseline,
            "peak_window_index": recording_rms.index(peak_rms),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True, help="Nominal capture CSV")
    parser.add_argument("--recording", type=Path, required=True, help="Capture CSV to replay")
    parser.add_argument("--sample-rate-hz", type=float, required=True)
    parser.add_argument("--window-samples", type=int, default=128)
    parser.add_argument("--threshold-ratio", type=float, default=1.5)
    parser.add_argument("--source", default="unspecified", help="Short public source identifier")
    args = parser.parse_args()

    if args.window_samples < 2:
        parser.error("--window-samples must be at least 2")
    if not math.isfinite(args.sample_rate_hz) or args.sample_rate_hz <= 0:
        parser.error("--sample-rate-hz must be positive and finite")
    if not math.isfinite(args.threshold_ratio) or args.threshold_ratio <= 1:
        parser.error("--threshold-ratio must be finite and greater than 1")

    try:
        report = json.dumps(replay(args), sort_keys=True, allow_nan=False)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    print(report)


if __name__ == "__main__":
    main()
