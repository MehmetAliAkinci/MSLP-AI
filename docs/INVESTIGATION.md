# Investigation mode

`python pi4.py --investigate` diagnoses one problem step by step. `--agent` is separate and unchanged.

For the current dashboard walkthrough, see the [demo rehearsal](DEMO_REHEARSAL.md).

## Loop

1. **Observe.** Scan connected hardware and choose the problem: localization, UWB, camera, IMU or remaining capabilities.
2. **Hypotheses.** Start from a fixed list for that problem.
3. **Select.** Only tests that can still change the conclusion are offered.
4. **Execute.** One registered, read-only test. At most 5 per investigation, and none starts after 100 s.
5. **Evaluate.** Fixed Python rules turn the measurement into evidence.
6. **Revise.** Each hypothesis becomes confirmed, supported, contradicted or unknown.
7. **Conclude.** Stop when the cause is settled or no useful test is left.

## Who decides

| Decision | Made by |
|---|---|
| Which problem, when the wording is clear | Rules |
| Which problem, when it is not | Qwen |
| Which hypothesis to pursue (UWB, camera, IMU) | Qwen, checked by Python |
| Which test to run for it | Qwen, checked by Python. Not asked if only one test is left |
| Test order for localization and capabilities | Rules. Qwen saved no tests there, so it is not asked |
| Measurements, evidence, statuses, stopping, answer text | Python |

Qwen can reply only with a registered name. A proposal that is already settled, already done or unsuitable is recorded, rejected and replaced by the rules.

## Evidence rules

- Evidence comes only from this investigation and expires after 120 s. Stored history is never read.
- If connected hardware changes, evidence from it is dropped.
- A failed test is not evidence. Conflicting decisive evidence gives "unknown".
- "Supported" is reported as "most likely, not confirmed".
- A black long exposure only supports a covered lens, because a completely dark room looks the same.
- "No anchor reachable or synchronised" is as far as the Pi can see. Anchor power, distance and configuration cannot be told apart.

Records go to the `investigations` table in `agent_memory.sqlite3`: hypotheses, raw evidence, decisions and rejected proposals.

## Does Qwen help? (19 December 2026)

20 SIMULATED faults with known causes, run once with the real model on the Pi. "Rules" picks the test that covers the most open hypotheses. "Random" is the average of 200 random orders.

| | Qwen | Rules | Random |
|---|---|---|---|
| Correct diagnoses | 20 of 20 | 20 of 20 | all |
| False confirmations | 0 | 0 | 0 |
| Tests per case | 1.60 | 1.80 | 1.69 |
| Measuring time per case | 7.7 s | 6.9 s | 7.3 s |
| Model time per case | 21.0 s | 0 | 0 |

On the 16 cases where Qwen is still asked:

| | Qwen | Rules | Random | Fixed order |
|---|---|---|---|---|
| Tests per case | 1.44 | 1.69 | 1.51 | 1.31 |
| Measuring time per case | 7.3 s | 7.4 s | 6.9 s | 6.7 s |

- **Accuracy: no improvement.** The evidence rules decide it, whatever the order.
- **Test selection: no useful improvement.** Qwen needed fewer tests than the rules in 5 cases, the same in 10 and more in 1. It saved almost no measuring time and added about 19 s. A simple fixed order did better, but it was chosen after seeing the results.
- **Hypotheses: weak.** Its first hypothesis was right in 4 of 15 cases. Guessing would give about 3. It often ignored clues: "there may be tape over the lens" led it to "camera missing".
- **Wording: one benefit.** "Everything I photograph comes out black" was understood by Qwen and refused by the rules. This is one example, not a measured rate.

Limits of this comparison: the same developer wrote the cases, the rules and the simulated readings, and the rules had already been checked against these cases. 20 cases are too few to prove small differences.

**Use `--no-llm` for the quickest diagnosis.** Use the default to show or study Qwen's choices.

## Physical validation

Two sessions of 13 questions on forge-pi, one with Qwen and one with rules only. Both reached the same causes, except for the one question the rules could not interpret.

| Real condition | Result | Qwen | Rules |
|---|---|---|---|
| Localization unavailable | No surveyed layout and no solver confirmed, no anchors supported | not asked | 2 tests, 4.2 s |
| UWB ranges missing | No anchor reachable or synchronised, confirmed over 12 s | 1 test, 31.8 s | 2 tests, 16.7 s |
| Dark room | Low light confirmed, opaque cover ruled out | 2 tests, 23.4 s | 2 tests, 6.5 s |
| IMU at rest | Offset confirmed: 1.058 g raw, 1.004 g with the saved calibration | 1 test, 18.9 s | 1 test, 1.2 s |
| What still works | Motion sensor only | not asked | 3 tests, 7.8 s |
| Camera held by `rpicam-vid` | Camera busy confirmed | 1 test, 10.1 s | 1 test, 0.3 s |
| Tag port held open | Tag busy confirmed | 1 test, 19.0 s | 1 test, 0.2 s |
| IMU lock held | IMU busy confirmed | 1 test, 19.0 s | 1 test, 0.2 s |
| Faults released | Normal diagnosis returned | yes | yes |

An earlier run misread "The camera failed. Which sensing capabilities remain?" as a camera question. This was fixed and passed in both sessions.

Peak temperature was 74.5 °C in the Qwen session and 77.9 °C in the benchmark. Model memory peaked at 1,414 MiB in the benchmark.

**Not tested physically:** covered lens, unplugged tag or camera, moving or frozen IMU, powered anchors, intermittent ranges. These passed in simulation only.

## Commands

```powershell
$env:MALI_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --investigate                                          # interactive, dashboard on http://127.0.0.1:8765
python pi4.py --investigate --ask "Why are UWB ranges missing?"      # one question, then exit
python pi4.py --investigate --no-llm                                 # rules only
python pi4.py --investigate --fault-bench test                       # SIMULATED comparison, about 10 minutes
```

The first start after a prompt or model change takes about 90 s longer.
