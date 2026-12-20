# Overnight progress, 20 December 2026

For a session that has to continue this work. Times are local (UTC+3).

## Done

- 01:15 Baseline: 191 tests pass. No assistant session was running on the Pi. RAPTOR fingerprint taken before any deployment.
- 01:16 `pi_record.py` started on the Pi, 8 h limit, in `~/physical_ai/recorder`, data in `~/physical_ai/recordings`.
- Engineering core (`engineering/`), PC helper (`pc_compute.py`), assistant commands, service mode, dashboard tab.
- 01:37 First objective on the Pi with the PC helper. UWB blocked, IMU work continued.
- 01:39 Service mode: detached start, double start refused, idle cost measured, connect, abrupt disconnect, stop.

- Model proposals (synthetic ablation, 12 datasets): first run 4 better, 6 same, 2 worse. Repeated on the final engine: 2, 9, 1. No reliable benefit.
- Verdict check (320 synthetic datasets): no false improvement claim in 87 cases where the challenger was not better. Repeated on the final engine: none in 86.
- 02:00 Crash test on the Pi: killed during experiment 3, marked INTERRUPTED, repeated after restart, objective 2 completed without the PC.
- 02:08 Pi model without the PC: first try timed out at 60 s (bug), limit raised, then 98 s and 91 s with correct answers. Objective 3 was this test and is stopped. The main experiment is objective 4.
- 02:52 Main experiment (objective 4, 235 windows): IMPROVED, 0.02539 against 0.02819 deg/s, ratio 0.9007 (0.8434 to 0.9673) on 59 withheld windows.

## Plan for the recheck, written before its data existed

- `recheck objective 4` once, when the recorder has 700 windows. Same frozen solution, no tuning. The result is reported whatever it is.

## Plan for the main experiment, written before its data was seen

- Start when the recorder has 240 windows. Objective: `improve the gyro bias estimate held for 10 minutes`. 60 solutions, gap 600 s, last quarter withheld.
- Whatever the verdict, the chosen solution is then frozen and rechecked once on data recorded later in the night.

## Finished at 10:10

- Recheck: IMPROVED, 0.02575 against 0.02839 deg/s on 1,075 later windows. It ran at 1,342 windows instead of 700 because the PC was in standby from 04:41 to 10:09.
- Exploratory: `mean(last(20, history))` performs the same as the frozen solution.
- RAPTOR fingerprint identical (1,991 files).
- Recorder ended at its time limit. Nothing of this project is running on the Pi.

Open decisions are in section 18 of `MORNING_REPORT.md`.

## Notes

- Run the Pi commands with `MSLP_SSH_KEY` set to `~/.ssh/raptor_logger`.
- Only one assistant session can run. The recorder gives way to it and resumes afterwards.
- UWB anchors appear to be off. Do not retry without a reason.
- Objective 1 on the Pi is paused on purpose, so that it does not use test data needed for the main experiment.
