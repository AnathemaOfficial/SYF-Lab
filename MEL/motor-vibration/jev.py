"""Compare one replay against a local rule and optional Jev review."""

import argparse
import hashlib
import http.client
import json
import math
import os
import time
from decimal import Decimal
from pathlib import Path

REPLAY_SCHEMA = "syf-lab.motor-vibration.replay.v1"
RUBRIC = "centered-rms-review.v1"
CHOICES = {
    "nominal": "The summary is consistent with the nominal vibration amplitude.",
    "review": "An appreciable elevation relative to the reference merits review.",
    "insufficient": "The aggregate measurements do not support either judgment.",
}


def finite_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def observation(report):
    """Allow only numeric measurements into the remote request."""
    if report["schema"] != REPLAY_SCHEMA or report["detector"]["method"] != "centered-rms-ratio":
        raise ValueError("expected a v1 centered RMS replay")
    total = report["recording"]["complete_windows"]
    flagged = report["summary"]["anomalous_windows"]
    peak = report["summary"]["peak_ratio"]
    threshold = report["detector"]["threshold_ratio"]
    if type(total) is not int or total < 1:
        raise ValueError("invalid window count")
    if type(flagged) is not int or not 0 <= flagged <= total:
        raise ValueError("invalid flagged window count")
    if not finite_number(peak) or peak < 0 or not finite_number(threshold) or threshold <= 1:
        raise ValueError("invalid replay ratio")
    if (peak >= threshold) != (flagged > 0):
        raise ValueError("inconsistent peak and flagged window count")
    return {
        "complete_windows": total,
        "anomalous_windows": flagged,
        "peak_ratio": peak,
        "threshold_ratio": threshold,
    }


def build_request(state, model):
    return {
        "model": model,
        "state": state,
        "questions": {
            "assessment": {
                "type": "choice",
                "instructions": (
                    "Does the recorded vibration amplitude merit review? Peak ratio is the largest "
                    "window's centered RMS divided by the nominal reference RMS. Anomalous windows "
                    "count windows at or above the threshold. Consider both magnitude and persistence. "
                    "Only the aggregate amplitude evidence is available."
                ),
                "criteria": CHOICES,
            }
        },
    }


def call_jev(request, key):
    """Post once to the documented HTTPS endpoint; keep credentials on that origin."""
    conn = http.client.HTTPSConnection("api.typesafe.ai", timeout=30)
    try:
        conn.request(
            "POST", "/v1/systemone", json.dumps(request).encode("utf-8"),
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"TypeSafe returned HTTP {response.status}")
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("TypeSafe response exceeds 64 KiB")
        return json.loads(data)
    finally:
        conn.close()


def checked_answer(response):
    model = response["model"]
    answer = response["answers"]["assessment"]
    choice = answer["choice"]
    probabilities = answer["probabilities"]
    confidence = answer["confidence"]
    if not isinstance(model, str) or not model.strip():
        raise ValueError("missing returned model identifier")
    if answer["type"] != "choice" or choice not in CHOICES:
        raise ValueError("invalid Jev choice")
    if not isinstance(probabilities, dict) or probabilities.keys() != CHOICES.keys():
        raise ValueError("invalid Jev probability keys")
    if not all(finite_number(p) and 0 <= p <= 1 for p in (*probabilities.values(), confidence)):
        raise ValueError("invalid Jev probability or confidence")
    if not math.isclose(sum(probabilities.values()), 1, abs_tol=0.0001):
        raise ValueError("Jev probabilities must sum to one")
    if probabilities[choice] < max(probabilities.values()):
        raise ValueError("Jev choice is inconsistent with its probabilities")
    return {"model": model, "choice": choice, "probabilities": probabilities, "confidence": confidence}


def outcome(label, decision):
    """Return one exclusive result per arm for aggregation across labeled recordings."""
    if label is None:
        return "unlabeled"
    if decision is None:
        return "unmeasured"
    if decision == "insufficient":
        return "abstained"
    if label == decision:
        return "true_positive" if label == "review" else "true_negative"
    return "false_alarm" if decision == "review" else "miss"


def evaluate(data, label, model, live):
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("expected replay JSON as bytes")
    if label not in (None, "nominal", "review"):
        raise ValueError("expected a nominal or review label")
    if not isinstance(model, str) or not model or any(
        char.isspace() or not char.isprintable() for char in model
    ):
        raise ValueError("expected a nonempty TypeSafe model name without whitespace")
    if type(live) is not bool:
        raise ValueError("live must be a boolean")
    data = bytes(data)
    replay_sha256 = hashlib.sha256(data).hexdigest()
    state = observation(json.loads(data))
    baseline = "review" if state["anomalous_windows"] else "nominal"
    threshold = Decimal(str(state["threshold_ratio"]))
    peak = Decimal(str(state["peak_ratio"]))
    routed = threshold * Decimal("0.9") <= peak <= threshold * Decimal("1.1")
    decision = baseline
    status = "local_only"
    request = answer = latency_ms = None
    if routed:
        decision = None
        status = "pending"
        request = build_request(state, model)
        if live:
            key = os.environ.get("TYPESAFE_API_KEY")
            if not key or not all(33 <= ord(char) <= 126 for char in key):
                raise ValueError("set a valid TYPESAFE_API_KEY to evaluate a routed live request")
            start = time.perf_counter()
            answer = checked_answer(call_jev(request, key))
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            decision = answer["choice"]
            status = "live"

    return {
        "schema": "syf-lab.motor-vibration.jev.v1",
        "rubric": RUBRIC,
        "replay_sha256": replay_sha256,
        "label": label,
        "baseline": {"decision": baseline, "outcome": outcome(label, baseline)},
        "assisted": {"decision": decision, "outcome": outcome(label, decision)},
        "jev": {"status": status, "request": request, "answer": answer, "latency_ms": latency_ms},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--label", choices=["nominal", "review"], help="Independent capture label")
    parser.add_argument("--model", default="jev-latest", help="TypeSafe model or alias")
    parser.add_argument("--live", action="store_true", help="Call TypeSafe once if this replay is routed")
    args = parser.parse_args()
    try:
        result = evaluate(args.replay.read_bytes(), args.label, args.model, args.live)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
    except (KeyError, TypeError, ValueError, OSError, OverflowError, http.client.HTTPException) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
