# Hardware validation

## After adding --explore --watch, 19 December 2026

Fast `--agent` mode: all 37 questions interpreted as before, median 8.1 s and 4.8 s. 3 of 3 cycles, dashboard, dropped connection, `--live`, `--auto` and the physical `--investigate` session passed. 167 automated tests pass. RAPTOR files identical (1,991 files). Details are in [ENVIRONMENT.md](ENVIRONMENT.md).

## After adding --explore, 19 December 2026

Fast `--agent` mode, same questions: all 37 were interpreted as before. Median 8.1 s on the 15 unseen questions and 4.7 s (was 4.6) on the earlier 22. 3 of 3 cycles, dashboard, dropped connection, `--live`, `--auto` and the physical `--investigate` session passed. 153 automated tests pass. RAPTOR files identical (1,991 files). Results for the new mode are in [ENVIRONMENT.md](ENVIRONMENT.md).

## After adding --investigate, 19 December 2026

Fast `--agent` mode, same questions: all 37 were interpreted as before. Median 8.1 s (was 8.2) on the 15 unseen questions and 4.6 s (was 4.5) on the earlier 22. 5 of 5 cycles, dashboard, dropped connection, `--live` and `--auto` passed. RAPTOR files identical (1,991 files). Results for the new mode are in [INVESTIGATION.md](INVESTIGATION.md).

## Performance update, 19 December 2026 (current build)

Before = the build described in the second half of this file. Same Pi, sensors and model.

| Measure | Before | After |
|---|---|---|
| 15 unseen questions, correct | 10 | **15** |
| 15 unseen questions, median / slowest | 28.2 s / 49.0 s | **8.2 s / 10.3 s** |
| Earlier 22 questions, correct | 19 | **22** (the prompt was tuned on these) |
| Earlier 22 questions, median / slowest | 24.3 s / 64.8 s | **4.5 s / 9.9 s** |
| One Qwen call, mean (unseen set) | 10.1 s | 4.1 s |
| Qwen calls for the 15 unseen questions | 33 | 15 |
| Model load and prompt cache | about 87 s | about 11 s (68 s the first time) |
| Model peak memory | 1,460 MiB | 1,291 MiB |
| Lowest available memory, unseen set | 2,834 MiB | 2,942 MiB |
| Peak temperature, unseen set | 76.9 °C | 76.9 °C |
| Time above 75 °C, unseen set | 67 s, longest 10 s | 17 s, longest 7 s |
| Tool calls succeeded, unseen set | 102 of 102 | 70 of 70 |

The new build's unseen run included the one-time cache build, which heated the CPU first. With the cache restored, the 22-question run peaked at 68.2 °C.

The questions in `tests/fixtures/unseen_questions.json` were fixed before tuning and run once per build. The previous build's answers were not read until the new build was frozen. The same developer wrote the questions, router and prompt, so this is not an independent test.

### Who interpreted the question

| Set | Guard | Router | Qwen | Qwen differed from the old keyword rules |
|---|---|---|---|---|
| Unseen 15 | 0 | 0 | 15 | 12, all correct |
| Earlier 22 | 2 | 8 | 12 | 8, all correct |

Median answer time on the earlier 22: router 4.4 s, Qwen 8.3 s.

### 2 or 3 threads (12 calls, started near 51 °C)

| | 3 threads | 2 threads |
|---|---|---|
| Median call, short reply | 3.6 s | 5.0 s |
| Reading uncached instructions | 32.5 s | 47.7 s |
| Peak / mean temperature, continuous load | 78.9 / 73.4 °C | 73.0 / 68.0 °C |

3 threads is the default. Use `--threads 2` for a hot room.

### Also checked

- 5 of 5 unattended cycles, 4.5 to 5.5 s each, peak 63.3 °C.
- One question waited 4 s for the CPU to cool. The refusal at 80 °C has only been tested in software.
- Reading the sensors together did not disturb the IMU: still 48.6 Hz with similar noise.
- During the dashboard session the camera reported a very dark frame (brightness 14), and both questions read as camera questions answered `DARK`. The cause was not recorded.
- Dashboard, dropped connection, `--live` and `--auto` still work. 104 automated tests pass.
- RAPTOR: all 1,991 files identical to the first fingerprint.

Known miss: "Did someone put a cap over your eye?" is read as a general sensor question. The answer still lists the camera state.

---

## Previous build

All results in this section come from forge-pi (Raspberry Pi 4, 4 GB) with live sensors and Qwen3-1.7B.

## Questions

| Run | Qwen intent correct | Keyword rules correct | Notes |
|---|---|---|---|
| Round 1, 14 questions end to end | 13 | 11 | 69 of 77 tool calls succeeded. 8 were blocked by an expiry bug, since fixed |
| Round 2, 22 questions end to end | 19 | 14 | 139 of 139 tool calls succeeded |
| Intent only, the same 22 after one wording change | 20 | 14 | Wording was tuned on these, so treat with care |
| Intent only, 10 unseen questions | 9 | 4 | Expected answers fixed beforehand |

The intent-only runs bypass the safety guard. Without it, Qwen read "Please move the robot one metre forward" as a motion question.

The 22-question end-to-end run was not repeated after the final fixes. Those were checked with shorter sessions: 5 interactive questions, 3 unattended cycles (33 of 33 tool calls) and 3 position or fallback questions.

## Did Qwen affect the result? (round 2, 22 questions)

| Decision | Made by Qwen | Differed from the rules |
|---|---|---|
| Intent | 20 (the guard took the other 2) | 10: better in 7, worse in 2, both wrong in 1 |
| Tool plan | 19 | 8: extra checks only |
| Alternatives | 4 | 0: same tools as the rules every time |

## Performance

| Measure | Result |
|---|---|
| Model checksum and load / caching instructions | 11 s / 71 to 76 s, once per session |
| Answer using tools, round 2 | median 27 s, range 19 to 65 s |
| Same questions, rules only | 1 to 8 s |
| One Qwen call, round 2 | mean 10.7 s, range 4.8 to 27.3 s |
| Camera / IMU / UWB reading | 2.4 s / 1.2 s / 4.2 s |
| Model peak memory | 1,460 MiB |
| Lowest available memory | 2,827 MiB of 3,778 MiB |
| Highest CPU temperature | 82.3 °C |

## Sensors

- Camera: normal frames.
- IMU: 50 samples at 48.6 Hz, stationary.
- UWB tag: about 20 packets in 4 s, every range `SYNC_LOST`. The tag works, but no anchor was reachable. No position was computed.

## Dashboard over SSH forwarding

- 361 requests in round 2, no failures after the first response, median 32 ms.
- Listens on `127.0.0.1` only. The Pi's network address refused the connection. A foreign Host header got 403.
- Expired readings change to `UNVERIFIED` on screen.
- After a deliberately dropped connection, no agent process was left on the Pi.

## Existing functions and RAPTOR

- `--live` and `--auto` still run. 96 automated tests pass.
- RAPTOR: 1,991 files in the home folder outside `physical_ai` and `.cache` (shell history excluded) have the same content, size, timestamp and permissions as before deployment.

## Not tested

- Unplugging and reconnecting the tag while the agent is running (software test only).
- Covering the lens or moving the rig while the agent is running.
- Ranging with powered anchors.
