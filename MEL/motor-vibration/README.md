# Motor vibration replay

This experiment replays sampled motor vibration against a nominal reference and records the outcome in an isolated WAX node. It establishes an auditable software baseline for a future Nexus-Probe input and a paired evaluation with Jev from TypeSafe.

## Replay a capture

Use Python 3.12 or later. The replay script uses the standard library and loads each CSV into memory, which suits short captures. Supply two UTF-8 CSV files with a single `acceleration` column, one finite sample per row, and a known shared sample rate. Use the same units, sensor axis, mounting and comparable motor speed and load in both captures. The script records the sample rate as metadata and operates on sample windows. Keep source files and reports in a local lab directory outside the checkout.

This example creates synthetic samples to verify the workflow. It uses PowerShell and runs from the SYF-Lab root.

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

The reference is the median centered RMS of its complete windows. A recording window is flagged when its centered RMS divided by the reference is at least the threshold, which defaults to 1.5. Window indices start at zero. The report records trailing samples discarded from partial windows, both input SHA-256 digests, the detector configuration and the number of flagged windows. The example flags one of two windows, with a peak ratio of 3 at window 1. An RMS flag is an amplitude change relative to this reference. Diagnosing a defect or forecasting failure would require further validation.

## Keep the run in WAX

Use the reference CLI from a local [WMW checkout](https://github.com/AnathemaOfficial/WMW), with its Python dependencies installed. Use the same Python interpreter for the WAX node across runs. From the WMW root, create the lab node once. Reuse the explicit `--data` path for each later run and give each imprint its own reference.

```powershell
python -m wax.cli --data "$lab/wax" init
if ($LASTEXITCODE -ne 0) { throw 'WAX initialization failed' }
$receipt = python -m wax.cli --data "$lab/wax" imprint --type note --source external `
  --ref syf-lab/motor-vibration/synthetic-demo-01 --file "$lab/replay.json"
if ($LASTEXITCODE -ne 0) { throw 'WAX imprint failed' }
$cellId = ($receipt | ConvertFrom-Json).cell_id
python -m wax.cli --data "$lab/wax" zoom $cellId
python -m wax.cli --data "$lab/wax" verify
```

Compare the JSON in the zoom response's `cell.payload` with the report. `verify` checks the signed history and rebuilds the index for comparison. Store the lab node outside version control, including its keys. The WAX cell holds the run summary and source hashes. Keep the original recordings separately if the experiment needs exact replay.

## Evaluate on recorded signals

The first recorded replay used two captures from [VBL-VA001](https://doi.org/10.5281/zenodo.7006575) by Haris Ihsannur and colleagues (2022), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [Atmaja et al., *Lab-scale Vibration Analysis Dataset and Baseline Methods for Machinery Fault Diagnosis with Machine Learning*](https://doi.org/10.1007/s42417-023-00959-9) for the setup.

| Role | Member of `VBL-VA001.zip` |
| --- | --- |
| Nominal reference | `VBL-VA001/normal/normal_000-2_Ch08_100g_PE_Acceleration.csv` |
| Bearing-fault capture | `VBL-VA001/bearing/bearing_000-2_Ch08_100g_PE_Acceleration.csv` |

To reproduce it, extract the second column (X acceleration, in g) from each headerless source into a separate CSV with the `acceleration` header. Retain the sample order and values. Use `--sample-rate-hz 20000 --window-samples 2000 --threshold-ratio 1.5`. The replay flagged 49 of 49 complete windows, with a peak ratio of about 3.16. The two conditions were recorded on different pumps, so this result demonstrates replay and logging on recorded data. Estimating detector performance requires more captures and control for the pump and operating conditions.

Use separately recorded captures with a known condition and matched motor speed and load. Record the original source, specific capture and channel, units and any conversion used to obtain each CSV. Use disjoint recordings for the nominal reference and evaluation. For a Jev comparison, replay the same held-out captures through the local baseline and through a version that requests a typed judgment from Jev for ambiguous cases. Compare false alarms, missed detections and request latency. A model score describes its judgment on the supplied measurements.

The current runner accepts recordings supplied as CSV. A live Nexus-Probe adapter, the Jev comparison and an analog front end are future experiments.

```sh
python -B -m unittest discover -s MEL/motor-vibration -v
```
