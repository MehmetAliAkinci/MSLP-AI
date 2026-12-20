# Morning report, 20 December 2026

## 1. Summary

**Can the system take an engineering objective, investigate it, develop alternatives, evaluate them with real evidence and deliver a defensible recommendation with much less human involvement? Yes, for one kind of problem: estimating slowly changing sensor offsets from data at rest.** It cannot yet do this for localization, odometry, communication setup or general algorithm development.

Given only "improve the gyro bias estimate held for 10 minutes", the agent checked the data, measured the noise, tested 60 solutions, froze one and tested it on withheld real data. Its error was 10 % lower than the current method (0.0254 against 0.0282 °/s, 95 % interval of the ratio 0.84 to 0.97).

**The result held on later data.** The same frozen method was tested on 1,075 windows recorded over the next 6.4 hours: 0.0258 against 0.0284 °/s, 9 % lower, interval 0.89 to 0.92.

**A plain average does the same job.** `mean(last(20, history))` reached 0.0258 °/s on that period too. Use it instead of the agent's more complex choice.

## 2. State at the start

191 tests passed. No assistant session was running on the Pi, although the IMU task was still registered. Goals were three fixed scripts, tied to an open Windows terminal.

## 3. What is new

- Objectives in plain English, planned backwards from the evidence they need. Up to five, with subtasks, success criteria, pause, stop, retry and recheck.
- A registry of 8 tools with declared needs, limits, permissions and checks.
- A bounded language for solutions and an experiment engine that protects its test data.
- Experiment records and findings that survive restarts. Interrupted work is never counted as a result.
- Optional computing on this PC through the existing SSH connection.
- A service mode that needs no open terminal, and an Engineering tab in the dashboard.
- A read-only IMU recorder with raw samples and temperature.

## 4. Files

Created: `engineering/` (10 files), `pc_compute.py`, `pi_record.py`, `pc_bench.py`, `engineering_bench.py`, `engineering_calibration.py`, `test_engineering.py`, `test_pi_record.py`, `docs/` (6 files), `OVERNIGHT_PROGRESS.md`, this report.

Changed: `pi4.py`, `pi_assistant.py`, `pi_activity.py`, `pi_dashboard.py`, `README.md`. The existing test files were not changed.

## 5. Architecture

The new core runs inside the assistant's single worker, so sensor tasks keep priority and nothing competes for the sensors. The old `goal` commands work as before. Details: [audit](docs/ARCHITECTURE_AUDIT.md), [core](docs/AGENT_CORE.md), [experiments](docs/EXPERIMENT_ENGINE.md), [hybrid computing](docs/HYBRID_COMPUTE.md).

## 6. Physical experiments

| Objective | Result |
|---|---|
| Localization (1) | UWB tag sends packets but no usable ranges. Paused, so that it did not use data needed by objective 4 |
| Accelerometer rest vector (2) | Improved by 12 %, but only 0.0001 g. Not worth a change |
| Model understanding test on the Pi (3) | Stopped on purpose |
| Gyro bias held for 10 minutes (4) | Improved, see section 9 |

The service was also killed during an experiment and recovered correctly.

## 7. Simulated experiments

On 320 synthetic datasets with a known truth, the engine never claimed an improvement in the 86 cases where there was none. With that many cases, a false-claim rate of up to about 3 % cannot be ruled out. When the bias drifted randomly, the search often chose a method worse than the current one. The final test never accepted one of those. All other numbers here come from the real sensor unless marked.

## 8. Measured performance

| Measure | Result |
|---|---|
| Understanding an objective, PC / Pi model | about 0.6 s / 91 to 98 s (83 s for the earlier selection call) |
| Developing 60 solutions on the Pi | 1.8 s of CPU time, plus 9 s for the PC model's proposals |
| Unnecessary model calls | The new planner makes none for ordering work. The earlier fix for active IMU monitoring is covered by its existing test, not repeated on hardware |

## 9. Algorithm comparison (gyro, objective 4)

59 withheld windows. Each estimate used only data at least 10 minutes old.

| Solution | RMS error | Error without window noise |
|---|---|---|
| `blend(0.5, ema(210, history), mean(last(20, history)))` | 0.0254 °/s | 0.0090 °/s |
| Current: `median(last(5, history))` | 0.0282 °/s | 0.0152 °/s |
| No correction | 1.4992 °/s | 1.4990 °/s |

**Recheck on later data** (1,075 windows, 02:53 to 09:16, nothing tuned):

| Solution | RMS error | Ratio to current | 95 % interval |
|---|---|---|---|
| The frozen choice from above | 0.02575 °/s | 0.907 | 0.894 to 0.920 |
| `mean(last(20, history))`, compared afterwards | 0.02578 °/s | 0.908 | 0.893 to 0.921 |
| Current: `median(last(5, history))` | 0.02839 °/s | 1 | |

The plain average was added by hand after the recheck, so its row is exploratory. Its ratio to the frozen choice is 0.999 (0.997 to 1.002). On 26 separate 60 s records at rest, the mean integrated error was 0.62° for the frozen choice and 0.87° for the current method.

The recheck was planned for 700 windows but ran at 1,342, because this PC was in standby from 04:41 to 10:09. The data was not looked at in between.

Most of the gain comes from using about 20 windows instead of 5. On the development data the plain `mean(last(20, history))` scored 0.02531, practically the same as the winner's 0.02529, but it was not among the six finalists. The engine now also sends close, simpler solutions to the selection step. The temperature changed by only 1.2 °C during development and 0.6 °C during the recheck, so temperature compensation could not be judged.

**Correction to the earlier result:** the evening's "median better than mean" (0.0246 against 0.0256 °/s) was inside the noise of its 3 windows and should not be used.

## 10. Resources

| Part | CPU | Memory |
|---|---|---|
| Service with IMU monitoring | 1.1 % of one core | 48 MB |
| Recorder | 0.8 % | 20 MB |
| Qwen3 1.7B, only during a request | one thread | 1.3 GB |

The Pi stayed between 43 and 57 °C in all readings.

## 11. Tests

243 pass: the original 191, 4 for the recorder and 48 for the new core.

## 12. Limits

- Rest is assumed. Nothing was tested in motion, so none of this is a localization accuracy.
- The agent recommends. It does not install a calibration, and the recommended method is not yet used by the IMU monitor.
- Solutions are combinations of 14 allowed operations. The agent does not write code or invent new operations.
- The local model adds little: its proposals gave no reliable gain in a controlled comparison. It helps mainly in understanding free wording.
- After a recheck, the generated report still shows the temperature span of the development data.
- The detached service keeps working while this PC sleeps, but PC computing does not.
- Planning, experiment design and verdicts are fixed Python rules.
- Not built: tools for encoders, camera calibration, communication setup, simulation and document writing beyond these reports.

## 13. Failed attempts

- The first model prompt asked for a list of topics and scored 2 of 7, because the model returned every topic. One topic per question scored 7 of 7, and 9 of 10 on unseen questions.
- The Pi model timed out at 60 s in its first physical test. The limit was raised and the test repeated.
- In the gyro experiment an equally good, simpler solution was not considered (section 9). Fixed for later runs.
- The first experiment compared the current method with itself. The engine now always tests a challenger.

## 14. Blockers

- UWB: check the power of at least three anchors, then `resume objective 1`.
- Localization accuracy also needs surveyed anchor positions and a reference trajectory.

## 15. RAPTOR isolation

**Unchanged.** Size, time, permissions and SHA-256 of 1,991 files in the Pi home folder were identical before the first deployment and at 10:10 after the work. `physical_ai`, `.cache` and shell history files were not part of the comparison, and neither were files outside the home folder.

No calibration, sensor setting, system service or network setting was changed. Nothing was rebooted and no motor was used.

## 16. Start the system

```powershell
cd C:\Users\memoa\mali
$env:MALI_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --assistant
```

Dashboard: the address printed at the start, normally http://127.0.0.1:8765/

Detached: `python pi4.py --assistant --service`, then `python pi4.py --connect`. Stop it with `python pi4.py --stop-service`.

## 17. Try the new functions

```
objectives
objective report 4
findings
objective evaluate the gyro bias held for 30 minutes
recheck objective 4
```

A recheck or new objective waits if there is too little unused data. The recorder stopped at 09:17 at its time limit, and nothing of this project is running on the Pi now. To record again, run on the Pi: `cd ~/physical_ai/recorder && setsid nohup python3 -I -B pi_record.py --hours 8 > recorder.log 2>&1 < /dev/null &`

## 18. Next steps

1. Decide whether the IMU monitor should use `mean(last(20, history))`. It is a small change, but it is your decision. The test used 2.5 s recorder windows every 20 s, so check it once with the monitor's own 1 s windows.
2. Record a warm-up from cold, to cover a wider temperature range.
3. Power the anchors and resume objective 1.
4. Record a motion run with a known reference. Without it, no localization claim can be tested.
5. Add the next capability as a registered tool. Wheel odometry is the natural choice when an encoder is connected.
6. Clean up old `run.*` folders on the Pi. They were left alone because deleting them needs your approval.
