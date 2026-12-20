# K2 handoff for the MSLP team

K2 owns yaw evidence, ranking feasible strategies from past cases, and the Pi-hosted advisory demo on `feat/k2-wheel-advisor`. The branch builds on `main` at `29be115`. Use the [operator guide](../K2_WHEEL_ADVISOR.md) for the browser demo.

## What another teammate can use

| Component | Implemented interface and behavior |
| --- | --- |
| Timed observations | `engineering.wheel_perception.analyze(windows)` takes ordered `Window(t_s, gyro_z_rad_s, expected_yaw_rad_s, flow_direction, vision_quality)`. The gyro and command use the same body axis. Direction can be −1, 0, +1 or absent. Only quality `good` supplies usable visual direction. The result includes status, reason, warnings, per-window residual, integrated angular residual in degrees, and corroboration. A missing reference permits observation only. Gaps reset accumulation. |
| Feasibility and memory | K1 can pass feasible method IDs and prior context weights to `engineering.plasticity.rank_methods(feasible, weights)`. Supported IDs are `short_arc`, `target_arc`, and `observe_again`. After freezing first choice, pass a measured or simulated `Outcome(initial_m, final_m, reached, violation)` to `reward` and the resulting score to `update_weight` when present. A1, B and A2 currently use synthetic fixtures in `engineering/wheel_cases.py`. |
| Inference | `rpi/pi_wheel_demo.py` builds a task-specific system prompt, a JSON evidence message and an allowed-output schema. Local Qwen3 0.6B selects `assessment` and `next_check`. Python validates the answer, records both the raw response and accepted decision, and supplies a labeled rules fallback. Strategy learning updates scores from outcomes. Model weights remain fixed. |
| Live camera and IMU | `rpi/wheel_camera.py` serves a shared 320 × 240 color preview from the OV5647. It computes sampled brightness, contrast, strong-edge percentage, frame-change percentage and a tile-detail overlay. **Analyze this frame** uses the displayed frame ID and a fresh sensor-frame MPU6500 reading. Qwen receives numerical measurements. Pixels stay in memory. |
| UI and persistence | `rpi/wheel_demo.html` shows live camera, run stage, yaw plot, rankings, evidence run IDs, advisory output, model input and timeline. K4 can read `GET /api/state` through the SSH tunnel. Each recent run exposes `source`, `evidence`, `ranking`, `selected_before`, `without_history`, `outcomes`, `weights_after`, `decision`, `model` and `events` as applicable. Live runs also include `hardware`. The Pi keeps its SQLite DB at `~/physical_ai/k2_wheel_demo.sqlite3`. |

## Where parallel work connects

- **K1, geometry and experiments.** Supply feasible strategy IDs before selecting a method. Replace fixture outcomes with results from your simulator after the initial decision is recorded. Keep candidate outcomes and hidden labels out of model inputs. A1 gives target arc 0.60 and short arc 0.45. B uses an independent context. A2 compares remembered target arc against empty-history short arc on the same fixture and freezes memory.
- **K3, physical evidence.** Supply timestamped drive commands, a verified gyro mounting transform, matched camera direction and a validated encoder mapping. The preview’s edge and frame-change percentages describe appearance. Directional background optical flow and live wheel-side diagnosis still need validation. A selected camera frame and subsequent IMU snapshot have separate timestamps.
- **K4, results and demo.** Reuse the run records and their source labels. Distinguish rule verdict, Qwen advice, the selected strategy and the measured or simulated outcome. The app has no actuator endpoint. Prior completed runs remain available for presentations.
- **Branch coordination.** Continue your feature on its own branch. From any checkout, use `git fetch origin` and `git show origin/feat/k2-wheel-advisor:docs/handoffs/feat-k2-wheel-advisor.agent.md` to read this handoff without switching branches. Coordinate changes to shared interfaces with K2 before integration.

## Verified behavior

The original Pi deployment completed a real Qwen synthetic unexpected-turn run, persisted its scores across a service restart, and compared A2 choices. A separate live snapshot captured 50 unclipped IMU samples and a camera frame. Qwen requested verification of the command reference. Neither the synthetic choices nor the live snapshot demonstrate physical wheel recovery.

The camera update was deployed to the same K2 service on forge-pi. Chrome displayed successive color frames and live features through the tunnel. In saved **run #7**, the selected frame had brightness 82.9, contrast 47.8, strong edges 31.7% and frame change 0.2%. The Pi captured 50 unclipped IMU samples. Local Qwen3 0.6B returned `insufficient_evidence` and `verify_command` in 47.28 seconds including model preparation. The saved prompt and browser result reference the same selected frame. The full suite passed 260 tests (`python3 -m unittest -q`).

## Person-search extension

The dashboard now has a live **Find person in frame** action and two simulated search-map cases. `rpi/wheel_person.py` runs the HOG detector in an isolated Pi subprocess and returns candidate boxes with left, center or right evidence. Each scan is tied to the exact frozen frame. `engineering/search_mission.py` computes shortest paths to observation points on a fixture grid, excludes the person cell and offers only reachable candidates. Qwen compares view quality and route length or recommends a new check for camera evidence. Python validates the action and records it under the same run log. Real planning still depends on localization, a map and distance evidence. See the [operator guide](../K2_WHEEL_ADVISOR.md#person-search-and-route-preview) for controls and the optional detector package.

Deployment checks · The runtime files on forge-pi match the branch checksums. In run #11, Qwen chose the 13-step north route with a clear view over the 11-step south route with an occluded view, and Chrome highlighted the selected path. The blocked map (run #12) produced `hold` with no reachable route. The Pi's HOG detector returned a candidate on the public [OpenCV basketball sample](https://github.com/opencv/opencv/blob/4.x/samples/data/basketball1.png).

In run #13, Chrome froze a live Pi frame and OpenCV completed the scan with zero candidates. Qwen accepted that evidence and recommended `hold` for operator review. This verifies the live scan and inference flow. The positive sample verifies box generation separately from the live camera test.
