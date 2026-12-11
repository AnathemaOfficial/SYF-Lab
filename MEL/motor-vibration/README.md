# Motor vibration replay

This experiment replays sampled motor vibration against a nominal reference and records the outcome in an isolated WAX node. It establishes an auditable software baseline for a future Nexus-Probe input and a paired evaluation with Jev from TypeSafe.

## Replay a capture

Use Python 3.12 or later. The replay script uses the standard library and loads each CSV into memory, which suits short captures. Supply two UTF-8 CSV files with a single `acceleration` column, one finite sample per row, and a known shared sample rate. Use the same units, sensor axis, mounting and comparable motor speed and load in both captures. The script records the sample rate as metadata and operates on sample windows. Keep source files and reports in a local lab directory outside the checkout.

Run this PowerShell example from the SYF-Lab root to create synthetic samples in a temporary directory. For a persistent WAX history, use a durable lab directory outside the checkout.

```powershell
$lab = Join-Path $env:TEMP ('syf-vibration-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $lab | Out-Null
Set-Content -LiteralPath "$lab/reference.csv" -Encoding ascii -Value @('acceleration', -1, 1, -1, 1)
Set-Content -LiteralPath "$lab/recording.csv" -Encoding ascii -Value @('acceleration', -1, 1, -1, 1, -3, 3, -3, 3)

$report = python -B MEL/motor-vibration/replay.py --reference "$lab/reference.csv" `
  --recording "$lab/recording.csv" --sample-rate-hz 128 --window-samples 4 --source synthetic-demo
if ($LASTEXITCODE -ne 0) { throw 'Vibration replay failed' }
Set-Content -LiteralPath "$lab/replay.json" -Encoding ascii -Value $report
```

The reference is the median centered RMS of its complete windows. A recording window is flagged when its centered RMS divided by the reference is at least the threshold, which defaults to 1.5. Window indices start at zero. The report records trailing samples discarded from partial windows, both input SHA-256 digests, the detector configuration and the number of flagged windows. The example flags one of two windows, with a peak ratio of 3 at window 1. An RMS flag indicates an increase in vibration amplitude relative to this reference. Diagnosing a defect or forecasting failure would require further validation.

## Keep the run in WAX

The CSV replay runs independently with standard Python. This optional section assumes access to the WMW Python reference CLI (`python -m wax.cli`) with original-payload cells (format 2). A local run on Windows with Python 3.14.0 verified that format. Use the same Python interpreter for the WAX node across runs. In the same PowerShell session, switch to your WMW checkout and initialize a dedicated lab node once.

```powershell
if (-not $lab -or -not (Test-Path -LiteralPath "$lab/replay.json" -PathType Leaf)) { throw 'Set $lab to the directory containing replay.json' }
python -m wax.cli --data "$lab/wax" init
if ($LASTEXITCODE -ne 0) { throw 'WAX initialization failed' }
```

For each run, set `$lab` to the lab directory, use a distinct reference and keep the receipt. A new PowerShell session needs the same directory path.

```powershell
if (-not $lab -or -not (Test-Path -LiteralPath "$lab/wax" -PathType Container)) { throw 'Set $lab to the initialized lab directory' }
$receipt = python -m wax.cli --data "$lab/wax" imprint --type note --source external `
  --ref syf-lab/motor-vibration/synthetic-demo-01 --file "$lab/replay.json"
if ($LASTEXITCODE -ne 0) { throw 'WAX imprint failed' }
$cellId = ($receipt | ConvertFrom-Json).cell_id
$readback = python -m wax.cli --data "$lab/wax" zoom $cellId
if ($LASTEXITCODE -ne 0) { throw 'WAX readback failed' }
$cell = ($readback | ConvertFrom-Json).cell
$expected = [IO.File]::ReadAllText("$lab/replay.json")
if ($cell.v -ne 2 -or -not [string]::Equals($expected, $cell.payload, [StringComparison]::Ordinal)) {
  throw 'WAX payload differs from the recorded replay'
}
python -m wax.cli --data "$lab/wax" verify
if ($LASTEXITCODE -ne 0) { throw 'WAX verification failed' }
```

Compare the JSON in the zoom response's `cell.payload` with the report. `verify` checks the signed history and rebuilds the index for comparison. Store the lab node outside version control, including its keys. The WAX cell holds the run summary and hashes of the two single-column CSV inputs. Keep the original recordings separately if the experiment needs exact replay.

## Evaluate on recorded signals

The first recorded replay used two captures from [VBL-VA001](https://doi.org/10.5281/zenodo.7006575) by Haris Ihsannur and colleagues (2022), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [Atmaja et al., *Lab-scale Vibration Analysis Dataset and Baseline Methods for Machinery Fault Diagnosis with Machine Learning*](https://doi.org/10.1007/s42417-023-00959-9) for the setup.

| Role | Member of `VBL-VA001.zip` |
| --- | --- |
| Nominal reference | `VBL-VA001/normal/normal_000-2_Ch08_100g_PE_Acceleration.csv` |
| Bearing-fault capture | `VBL-VA001/bearing/bearing_000-2_Ch08_100g_PE_Acceleration.csv` |

To reproduce the exact CSV bytes, run this Python snippet in a fresh working directory beside the downloaded `VBL-VA001.zip`. The extraction keeps the X-axis acceleration (second column, in g) and preserves its decimal text. The [reference report](vbl-replay.json) contains the expected SHA-256 for each derived file.

```python
import csv
import io
from pathlib import Path
from zipfile import ZipFile

captures = (
    ("normal", "000-2", "normal-x.csv"),
    ("bearing", "000-2", "bearing-x.csv"),
)

with ZipFile("VBL-VA001.zip") as archive:
    for condition, capture, filename in captures:
        name = f"{condition}_{capture}_Ch08_100g_PE_Acceleration.csv"
        with archive.open(f"VBL-VA001/{condition}/{name}") as member:
            rows = csv.reader(io.TextIOWrapper(member, encoding="ascii", newline=""))
            with Path(filename).open("x", encoding="ascii", newline="\n") as output:
                output.write("acceleration\n")
                for row in rows:
                    output.write(row[1].strip() + "\n")
```

From the directory containing the two derived CSVs, run the following command with the path to the replay script.

```sh
python /path/to/SYF-Lab/MEL/motor-vibration/replay.py --reference normal-x.csv --recording bearing-x.csv --sample-rate-hz 20000 --window-samples 2000 --threshold-ratio 1.5 --source zenodo:7006575/Ch08/000-2/X/normal-to-bearing
```

The replay flagged 49 of 49 complete windows, with a peak ratio of about 3.16. The two conditions were recorded on different pumps, so this result demonstrates replay and logging on recorded data. Estimating detector performance requires more captures and control for the pump and operating conditions.

Use separately recorded captures with a known condition and matched motor speed and load. Record the original source, specific capture and channel, units and any conversion used to obtain each CSV. Use disjoint recordings for the nominal reference and evaluation. For a Jev comparison, replay the same held-out captures through the local baseline and through a version that requests a typed judgment from Jev for ambiguous cases. Compare false alarms, missed detections and request latency. A model score describes its judgment on the supplied measurements.

The current runner accepts recordings supplied as CSV. A live Nexus-Probe adapter and an analog front end are future experiments.

## Compare the local decision with Jev

Run the commands below from the SYF-Lab root. The first command evaluates the saved replay offline. The baseline flags a capture for review if any complete window reaches the RMS threshold. The assisted arm uses that decision unless the peak ratio falls within 10% on either side of the threshold. This initial band is an experimental setting. The recorded VBL example above takes the local path in both arms.

```powershell
python -B MEL/motor-vibration/jev.py "$lab/replay.json"
```

To exercise the ambiguous path with synthetic data, reuse the reference from the replay example and generate a capture with a peak ratio of 1.48. The threshold is 1.5.

```powershell
Set-Content -LiteralPath "$lab/borderline.csv" -Encoding ascii -Value @('acceleration', '-1.48', '1.48', '-1.48', '1.48')
$report = python -B MEL/motor-vibration/replay.py --reference "$lab/reference.csv" `
  --recording "$lab/borderline.csv" --sample-rate-hz 128 --window-samples 4 --source synthetic-borderline
if ($LASTEXITCODE -ne 0) { throw 'Vibration replay failed' }
Set-Content -LiteralPath "$lab/borderline.json" -Encoding ascii -Value $report
python -B MEL/motor-vibration/jev.py "$lab/borderline.json"
```

The offline output shows the proposed TypeSafe request and leaves the response pending. To measure a live decision, configure `TYPESAFE_API_KEY` in the process environment and add `--live`. The request contains the model selector, a fixed question and four numeric fields summarizing the replay and its configuration. These are the total and flagged window counts, the peak ratio and the configured threshold. The evaluation records the model identifier returned by the service, its choice, probabilities, confidence, and request latency. The default model selector is `jev-latest`. Use `--model` to choose a specific available version. [TypeSafe Choice documentation](https://docs.typesafe.ai/primitives/choice)

For a labeled comparison, use `--label nominal` or `--label review` from an independent assessment of the capture. The label stays in the local result. Report how many held-out labeled captures have decisions from both arms. Compare false alarms and misses on those same captures, and count abstentions, pending decisions and unlabeled captures separately. Track attempted calls, including API or response errors that exit with a nonzero status and produce no result row. Record each completed comparison JSON as its own WAX note using the imprint procedure above. Its replay hash identifies the exact input report.

### Reproduce the two direct VBL checks

The first live Jev trial reused two captures from the recorded local-detector cohort. Both peak ratios were outside the ordinary Jev routing band of 1.35–1.65. These direct checks called Jev explicitly to verify the request and response on recorded signals. The dataset's normal condition maps to `nominal` and its bearing-fault condition maps to `review` for this bench comparison. Model scores are uncalibrated for this application. Evaluating decisions near the threshold requires separate captures that reach the ordinary Jev route.

Place `VBL-VA001.zip` in a fresh working directory. Run the extraction snippet from [Evaluate on recorded signals](#evaluate-on-recorded-signals) there with `captures` set to this list. It extracts X-axis acceleration (g) from the `Ch08` members and uses normal `000-2` as the reference.

```python
captures = (
    ("normal", "000-2", "normal-x.csv"),
    ("normal", "001-2", "normal-001-2-x.csv"),
    ("bearing", "001-2", "bearing-001-2-x.csv"),
)
```

Save the following as `direct-check.py` in that directory. It uses 20,000 Hz, 2,000 samples per window and a threshold ratio of 1.5. The default prints both complete requests offline. To submit the two direct calls, set `TYPESAFE_API_KEY` in the process environment and add `--live`.

```python
import argparse
import json
import os
from pathlib import Path
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("checkout", type=Path, help="Path to the SYF-Lab checkout")
parser.add_argument("--live", action="store_true")
args = parser.parse_args()

sys.path.insert(0, str(args.checkout.resolve() / "MEL" / "motor-vibration"))
from jev import build_request, call_jev, checked_answer, observation
from replay import replay

key = os.environ.get("TYPESAFE_API_KEY", "") if args.live else ""
if args.live and (not key or not all(33 <= ord(char) <= 126 for char in key)):
    parser.error("set a valid TYPESAFE_API_KEY for live checks")

for capture in ("normal-001-2", "bearing-001-2"):
    report = replay(argparse.Namespace(
        reference=Path("normal-x.csv"),
        recording=Path(f"{capture}-x.csv"),
        sample_rate_hz=20_000.0,
        window_samples=2_000,
        threshold_ratio=1.5,
        source=f"zenodo:7006575/Ch08/X/{capture}",
    ))
    request = build_request(observation(report), "jev-latest")
    result = {"capture": capture, "request": request}
    if args.live:
        start = time.perf_counter()
        result["answer"] = checked_answer(call_jev(request, key))
        result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
    print(json.dumps(result, sort_keys=True, allow_nan=False))
```

```sh
python -B direct-check.py "/path/to/SYF-Lab"
python -B direct-check.py "/path/to/SYF-Lab" --live
```

The original calls requested `jev-latest` with the `centered-rms-review.v1` rubric. Both returned `jev-1.14.0`. The four numeric inputs are reproducible from the archive. The responses and round-trip times shown here are observations from those calls.

| Capture | Complete windows | Flagged windows | Peak ratio | Threshold ratio |
| --- | ---: | ---: | ---: | ---: |
| Normal 001-2 | 49 | 0 | 1.0903733540836555 | 1.5 |
| Bearing 001-2 | 49 | 49 | 3.0904842035092748 | 1.5 |

| Capture | Choice | P(nominal) | P(review) | P(insufficient) | Confidence | Round-trip time |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Normal 001-2 | nominal | 0.83 | 0.16 | 0.01 | 0.74 | 184.97 ms |
| Bearing 001-2 | review | 0.00 | 1.00 | 0.00 | 1.00 | 143.23 ms |

## Run the tests

```sh
python -B -m unittest discover -s MEL/motor-vibration -v
```
