# Experiment engine

## What is tested

A solution estimates a slowly changing quantity, such as gyro bias, from earlier rest data. It is scored by how well it predicts windows measured at least a fixed time later. That gap stands for the period in which the device moves and cannot re-measure its bias.

Solutions are written in a small language, for example:

```
median(last(5, history))                                current method
blend(0.5, mean(history), ema(900, quiet(0.6, history)))
```

The 16 operations include `history`, selection (`last`, `recent`), outlier and noise filters (`inlier`, `quiet`), temperature compensation (`temp_adjust`), estimators (`mean`, `median`, `trimmed`, `huber`, `weighted`, `ema`, `kalman`, `adaptive_kalman`, `zero`) and `blend`. The parser checks types, parameter limits and a maximum of 12 operations. It never executes model text as code.

### Kalman candidate search

The engineering agent's `develop_solution` tool includes a grid for both [random-walk estimators](../engineering/filters.py) even when all models are offline. Each axis has its own mean and shares a scalar variance. Under isotropic, independent sample noise, the variance of a window mean is estimated as `R = max(1e-18, scatter² / (axis_count × sample_count))`. Correlated samples can make this estimate optimistic. The first observation initializes the state and its variance R₀. Fixed Kalman keeps R₀. Adaptive Kalman uses each new window's R. No future observation updates the prediction.

For `kalman(k, history)` and `adaptive_kalman(k, history)`, process variance is `Q = k × R₀ × elapsed_seconds / 20`. The grid tests k in 0.001, 0.01, 0.1, 1 and 10 within the ordinary budget. The parser allows 0.0001 through 100 for additional proposals and mutations. Only the relative scale is tuned. Identical error sequences may collapse into one candidate.

When a full proposal provider is unavailable, a small model may choose one extra preset from development statistics. Invalid replies leave the grid intact. Python scores the candidates and freezes the winner before final evaluation. Run `python -m unittest -q tests.test_kalman` for synthetic checks.

## Order of work

1. Windows are sorted by time: the first half is for development, the next quarter for selection, and the last quarter is withheld.
2. The current method, "no correction", textbook methods, earlier good solutions and model proposals are scored on development data. The rest of the budget (60) goes to variations of the best ones. Solutions that behave exactly like a tested one are dropped.
3. The best six, and up to three simpler ones within 2 % of the best, are scored on the selection data. Where the data cannot separate them from the best, the simplest is chosen.
4. That one solution meets the withheld windows once, next to the current method. The period is then marked as used.
5. `recheck objective <n>` repeats step 4 on later data without any tuning.

## Verdicts

| Verdict | Condition |
|---|---|
| `IMPROVED` | The whole 95 % interval of the error ratio is below 1 and the error is at least 5 % lower |
| `REGRESSION` | The whole interval is above 1 |
| `NO_MEASURABLE_IMPROVEMENT` | Anything else. The current method stays recommended |

The interval comes from a paired block bootstrap, because neighbouring errors are correlated.

## Protection against false results

- Withheld rows are not passed to the evaluator during development. A test replaces them with nonsense and checks that the choice does not change.
- A prediction never uses data newer than the gap allows.
- A change of sensor range, filter setting or device pose starts a new dataset.
- Only data recorded from the real sensor can satisfy a success criterion.
- On 320 synthetic datasets, none of the 86 challengers that were not truly better was called "improved".

## Limits

- Rest is assumed. A slow constant rotation would look like bias.
- At least 80 windows are needed, 20 of them untouched, and more with a long gap.
- "Without window noise" assumes white noise within a window.
- Integrated error over 60 s uses separate continuous records at rest. It is not a motion test.

## Recording

```bash
python3 -I -B rpi/pi_record.py --hours 8 --cycle pilot-1 --phase A1 --mount "x forward, z up" --imu-id board-1   # on the Pi, read-only
touch ~/physical_ai/recordings/STOP      # finish early, remove the file before the next recording
python3 -I -B engineering/warmup.py recordings/imu-20261220T101500Z.jsonl --csv warmup.csv   # warm-up curve and sufficiency
```

It keeps raw samples at about 50 Hz for 2.5 s every 20 s, and one 60 s record every 15 minutes. It stops at 24 MB, below 5 GB of free space, or at the time limit. It gives way to RAPTOR readers and to the assistant's own monitor.

The header is the session manifest (schema 2): `session_id` (UTC time and six hex digits), `cycle_id`, `phase` (A1, B or A2), `source`, `imu_id`, `mount`, `horizon_s` (600 unless set), `schema_version` and `stationarity_checked: false`. The manifest arguments are optional and stay `null` when not given. `start_temp_c` is the mean IMU temperature of the first RECORDED window. Since the header is written before that window, it is `null` in the header and given in a `"kind": "start"` row after that window. `rpi.pi_record.manifest(path)` merges both. An older header without `schema_version` reads as schema 1 with the new fields `null`. Only the real sensor reader writes `REAL_SENSOR`, and any injected reader writes `SYNTHETIC`.

`engineering/warmup.py` reads files, never the sensor. For each window it gives `utc`, `t_s` from the session start, `status`, `imu_temp_c`, `cpu_c` and `gap_s` from the previous window. A value that was not measured stays empty, never 0. The summary counts windows per minute and rejected windows by status. The sufficiency check runs `split(rows, horizon_s)` on the session and reports its reason when it fails. It also reports the usable windows, the untouched final windows and the targets per part against the 80, 20 and 20/10/20 limits. It computes no estimate or error, so the final windows stay locked. `physical_evidence` is true only for a sufficient `REAL_SENSOR` session.
