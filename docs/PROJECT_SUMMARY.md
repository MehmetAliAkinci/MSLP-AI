# MSLP | Project summary

**20 December 2026 · Raspberry Pi 4 prototype**

MSLP helps an engineer delegate a sensor experiment while working on the rest of a system. The engineer sets an objective in English. The assistant checks the available hardware, gathers evidence, compares candidate methods and records a recommendation. The engineer decides whether to use it.

## What works

- **Local operation.** The Pi runs the worker and stores tasks and findings in SQLite. A Windows launcher opens an SSH tunnel to the dashboard. A detached service can continue after the PC disconnects.
- **Resource control.** The assistant checks Pi load and available memory before using Qwen3 1.7B or 0.6B. It can use rules or defer work under pressure. An optional PC worker can help with computation. Use `priority` to pause work and wait for confirmation before using the sensors elsewhere.
- **Sensor checks.** The assistant can sample the MPU6500, inspect UWB packets and combine camera text with Wi-Fi observations for place hints. It can return an unknown result when evidence is insufficient.
- **Experiments.** The agent retrieves earlier findings, checks data quality, compares permitted algorithms and evaluates the selected method on later observations. It saves results for review. It cannot execute arbitrary model-generated code or install a calibration.

## Results from real recordings

| Experiment | Existing method RMS | Selected method RMS | Held-out windows |
| --- | ---: | ---: | ---: |
| Gyroscope bias, 10-minute prediction gap | 0.028392 °/s | 0.025753 °/s | 1,075 |
| Accelerometer rest vector, 2-minute prediction gap | 0.000886 g | 0.000784 g | 27 |

For objective 4, the system tested 60 candidates. The selected method averaged two estimates with equal weights, an exponential moving average and the mean of the last 20 windows. Each prediction used data at least 600 seconds old. The resulting **9.29% reduction in angular-rate RMS** compares against the median of the last five windows. The estimated 95% interval for the error ratio was 0.8935–0.9196.

The device was assumed to be stationary. Slow rotation can look like sensor bias. The test did not establish performance during motion, under vibration or beyond the recorded 1.21 °C temperature span. Neither result measures position accuracy. No calibration was applied.

## Localization status

The UWB tag supplied 20 packets in four seconds with no usable anchor ranges. The assistant could identify the blocker but could not produce a verified XY position. The next localization milestone is to obtain ranges from at least three anchors with known coordinates, then compare estimated positions against measured reference points.

## Demonstration

1. Follow the [quick start](../README.md#quick-start) with RAPTOR idle. Open **Check sensors** and inspect the evidence.
2. Enter `objectives` and select a completed report. On the original Pi, `objective report 4` shows the overnight gyro trial. A fresh checkout has no historical database.
3. For a hardware-free walkthrough, open `console.html` locally and choose **Recorded trial**. This view shows a saved result.

MSLP is maintained separately from RAPTOR. The repository excludes model weights, private keys, raw recordings and local databases.

See the [demo rehearsal](DEMO_REHEARSAL.md), [experimental method](EXPERIMENT_ENGINE.md), [hardware validation](OVERNIGHT_VALIDATION.md) and [engineering commands](AGENT_CORE.md).
