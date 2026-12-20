# MSLP | Neuroplasticity-inspired Physical AI

MSLP is a local engineering assistant for Raspberry Pi 4. Its central research question is **can a device learn from earlier experiments, adapt when conditions change and recover a proven strategy when familiar conditions return?**

Imagine an engineer working on sensor fusion. Each time the robot starts, MSLP checks the IMU, recalls which bias estimator worked under similar conditions and tests that recommendation against fresh measurements. The engineer can inspect the evidence and decide whether to use it. This is the target workflow.

**[Project summary and measured results](docs/PROJECT_SUMMARY.md)** · [Demo guide](docs/DEMO_REHEARSAL.md) · [Engineering commands](docs/AGENT_CORE.md) · [Earlier PC experiments](docs/PC_REFERENCE.md)

**[20 December submission plan · Türkçe](ROADMAP.md)** — four-person checklist for the 17:30 Türkiye deadline. [Four-week research plan](docs/RESEARCH_PLAN.md).

## Main research direction

We use neuroplasticity as inspiration for how MSLP changes its decisions through experience. The first thing MSLP will learn is **which estimation method to recommend under which conditions**. The learning state lives in a versioned record of experiments and outcomes. Qwen can propose candidates. Measured performance determines which recommendations gain or lose support. This design requires no retraining of Qwen.

| Mechanism | Proposed behavior |
| --- | --- |
| Strengthening | Increase preference for a method after repeated wins on independent recordings in a matching context. |
| Weakening | Reduce preference after confirmed regressions. Keep a failed trial distinguishable from missing or invalid evidence. |
| Consolidation | Save the validated method, context, evidence and previous version across restarts. |
| Relearning | When conditions change, compare alternatives again. Preserve earlier methods for when their context returns. |

### What works today

The [experiment engine](docs/EXPERIMENT_ENGINE.md) already tests candidate estimators, reuses earlier solutions and reserves later data for a final comparison. The [engineering agent](docs/AGENT_CORE.md) can retest a frozen solution with `recheck objective <n>`. It reports recommendations and leaves hardware settings unchanged.

In a [recorded stationary trial](docs/PROJECT_SUMMARY.md), gyro bias prediction RMS fell from 0.028392 to 0.025753 °/s over a 10-minute prediction gap, a 9.3% reduction. The recording covered only 1.21 °C. This result leaves adaptation across sessions, motion performance and XY accuracy unproven.

### First experiment · Does experience help after a restart?

1. **Record A → B → A.** Use the same stationary IMU across separate cold starts, warmed-up sessions and a return to cold starts. Log actual temperature, noise, device identity, sensor settings and session ID. Check that the measured conditions are distinguishable.
2. **Choose before scoring.** Use only the initial observation and past sessions to rank candidates. Save the choice before opening the next test interval. Predict gyro bias ten minutes ahead.
3. **Compare three approaches.** Replay identical data with the fixed median of five windows, the existing search without cross-session history and the proposed context-aware search. Give both searches the same evaluation budget. Compare the first recommendation and the final result separately.
4. **Update after the test.** Record the result once. Keep the previous recommendation if evidence is inconclusive. For unfamiliar conditions, fall back to the fixed baseline while testing alternatives in parallel on recorded data.
5. **Restart and repeat.** Show which strategy was recalled, what evidence supported it and whether it still worked. A return to A tests whether learning B displaced useful knowledge.

**Proposed acceptance criteria.** On fresh return-to-A sessions, the recalled first choice should reduce RMS by at least 5% against both controls, with the upper bound of each 95% error-ratio interval below 1. Estimate uncertainty across independent sessions. Report B separately and flag any regression. If there are too few sessions, leave the result open. Also report candidate evaluations and elapsed time so faster recovery is visible.

### Development order

- [ ] **Experience records** — extend `engineering/store.py` with context, method version, baseline, score, uncertainty and recording provenance. Verify restart persistence and prevent duplicate updates.
- [ ] **Adaptive selection** — rank candidates in `engineering/experiments.py` using relevant prior outcomes. Test memory enabled and disabled on the same replay, including missing context and sensor replacement.
- [ ] **Demonstration** — show A → B → A in the dashboard with the first choice, measured error, confidence and rollback history. Keep recommendations separate from live calibration.
- [ ] **Transfer to localization** — test changing UWB anchor availability and recovery. Measure XY error against independent reference positions before making any localization claim.

The first milestone is a reproducible comparison showing whether remembered experience improves the next decision. New sensors and model changes should support that experiment.

## Quick start

Run from the repository root on the configured Windows workstation. Keep RAPTOR idle during sensor access. The launcher checks the configured Pi host and user.

```powershell
$env:MSLP_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --assistant
```

Open [the local dashboard](http://127.0.0.1:8765/) once the Pi reports it is ready. For an offline demonstration, open `console.html` in a browser and select **Recorded trial**.

## Repository map

For team branches, reviews and agent handoffs, see the [shared team instructions](AGENTS.md).

The [Pi showcase](docs/K2_WHEEL_ADVISOR.md) combines the live camera and Qwen's advisory decisions with simulated search routes and recovery comparisons. The [K4 wheel-memory demo](docs/K4_TEST_TABLOSU.md) covers SQLite persistence and frozen evaluation. The opt-in [RAPTOR prompt controls](docs/handoffs/feat-prompt-drive-preview.agent.md#supervised-esp32-terminal-mode) provide a browser simulator and a separate supervised terminal mode.

| Path | Contents |
| --- | --- |
| `pi4.py`, `pi_setup.py` | Windows launcher, Pi deployment and model setup |
| [rpi/](rpi/) | Sensor readers, assistant, dashboard server and Pi diagnostics |
| [engineering/](engineering/) | Objectives, datasets, candidate evaluation, reports and storage |
| [mslp_core/](mslp_core/) | Device discovery, replay and diagnostic utilities |
| `console.html`, `pc_compute.py` | Dashboard and optional PC compute worker |
| [tests/](tests/) | Automated tests and evaluation fixtures |
| [deploy/](deploy/) | Optional systemd user service |
| [docs/](docs/) | Guides, design notes, validation and project history |

Run `python -m unittest -q` from the repository root. Hardware validation is a separate step. Recordings, credentials, models and local databases stay outside Git.

## Engineering agent

Give an engineering objective in plain English. The agent plans the evidence it needs, develops and
tests solutions on recorded sensor data and writes a report. It never changes hardware settings.

```powershell
python pi4.py --assistant            # then: objective improve the gyro bias estimate held for 10 minutes
python pi4.py --assistant --service  # keeps running on the Pi without this PC
python pi4.py --connect              # dashboard (Engineering tab) and PC computing for the service
```

See [docs/AGENT_CORE.md](docs/AGENT_CORE.md), [docs/EXPERIMENT_ENGINE.md](docs/EXPERIMENT_ENGINE.md),
[docs/HYBRID_COMPUTE.md](docs/HYBRID_COMPUTE.md) and [docs/ARCHITECTURE_AUDIT.md](docs/ARCHITECTURE_AUDIT.md).

## Engineering goals

Run `python pi4.py --assistant` and select an Engineering goal in the dashboard
or enter one of these commands in the interactive terminal.

| Command | Scope |
|---|---|
| `goal localization` | Check available UWB and IMU evidence and report blockers to measured XY performance. |
| `goal imu` | Compare the raw, mean-corrected and median-corrected gyro outputs under assumed rest. |
| `goal uwb` | Check if a packet contains at least three usable anchor ranges. |
| `plan` | Show the current objective, recent decisions and next step. |
| `stop goal` / `retry goal` | Stop only this objective or start a new trial after correcting a blocker. |

The phrase "Improve the standalone localization performance of this device using
the available hardware." is also recognized. English goal matching is bounded.
When both experiments are eligible, on-demand Qwen can choose which to try
first. A Python policy checks the choice, collects evidence, schedules the next
step and evaluates results. The fallback prioritizes IMU when no past gyro
report exists. The agent cannot generate or run arbitrary code. No hardware
settings are changed. No XY accuracy improvement is inferred from gyro scores.

One active goal is saved in missions.sqlite3. Reopen the interactive assistant
to resume with fresh evidence. Use priority to pause everything. The goal
shares a running IMU monitor, but stop imu alone does not stop a goal.
Trials are limited to 18 experiment steps per session. Five quiet windows
fit the offsets, then three compare their RMS. The lowest score is descriptive
and still needs independent confirmation. No calibration is installed.

## Combined assistant on Pi 4

From Windows run `python pi4.py --assistant`. Add `--no-llm` for sensor tools only.
Use `--wifi-sudo` only for the existing optional Wi-Fi scan. The default uses
the connected network. Use the dashboard address printed by the launcher.

| Command | Action |
|---|---|
| `imu` or `start imu` | Take one short MPU6500 sample window or repeat every 15 s after completion. |
| `Where am I?` or `start location` | Run the existing camera OCR, Wi-Fi, IMU and UWB observation once or repeat every 60 s. |
| `stop location`, `stop imu` | Remove just that recurring task. |
| `priority`, `resume` | Cancel current work and pause all tasks, or resume. Wait for confirmation before starting a critical test. |
| `cancel` | Cancel only the current operation. Scheduled tasks remain registered. |
| `status`, `q` | Show recent results or close the worker while keeping tasks. |

In interactive mode the dashboard's Sensor tasks panel runs a single observation
or starts/stops periodic IMU or location monitoring. Pause all interrupts active
work and preserves the schedule. Resume all enables scheduled work again.
Only the listed sensor actions are accepted. The browser cannot submit shell commands.
The latest observation is historical and may predate the current session.

The activity strip on both tabs shows the current stage, elapsed seconds,
CPU, available RAM, temperature and the local model's resident memory.
Cancel operation targets only the displayed request. The terminal also
accepts `cancel` during inference. `priority` discards queued commands and
pauses recurring missions. Wait for the pause confirmation before using hardware.

Both missions share a serial worker. English diagnostic questions still use
the previous agent. Only ambiguous diagnostics may start a cached model for
one request. Missing models fall back to rules. No model download is required.
Task settings persist in ~/physical_ai/missions.sqlite3. Launch the assistant
again to resume after disconnect or reboot. One-shot --ask commands exit
after processing and do not leave a daemon running.

Location observations can contain text and network identifiers in the existing
local environment history. No verified XY solver is enabled. Five similar quiet
windows in one session yield a fixed gyro bias candidate. The next three
quiet windows test it against zero angular rate. The metric is the RMS
Euclidean norm of the window mean rates, before and after subtraction.
Use `imu report` to retrieve the latest completed trial, including trials
reconstructed from earlier logs. A session or range change, a rejected
measurement or a gap over 60 s resets the trial. Results assume rest. Constant
motion can be mistaken for rest. No calibration is applied. Use the worker
when RAPTOR is idle until sensor sharing has been validated on hardware.

Physical AI agent on the Pi 4: `python pi4.py --agent`. See [DEMO_GUIDE.md](docs/DEMO_GUIDE.md), [AGENT_ARCHITECTURE.md](docs/AGENT_ARCHITECTURE.md) and [HARDWARE_VALIDATION.md](docs/HARDWARE_VALIDATION.md).
Step-by-step diagnosis: `python pi4.py --investigate`. See [INVESTIGATION.md](docs/INVESTIGATION.md).
Signs, Wi-Fi names and kind of place: `python pi4.py --explore`, or continuously with `--explore --watch --wifi-sudo`. See [ENVIRONMENT.md](docs/ENVIRONMENT.md).

Pi 4 (forge-pi): run `python pi4.py` from Windows when RAPTOR is idle. See [earlier Pi and RAPTOR experiment notes](docs/ROADMAP.md).
