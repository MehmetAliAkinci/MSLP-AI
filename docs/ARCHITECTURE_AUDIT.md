# Architecture audit

20 December 2026. Covers the code as found at the start of the night (191 tests passing) and what changed.

## High severity

| Finding | Where | Status |
|---|---|---|
| **Results inside the noise were ranked.** Mean and median were compared on 3 windows and the lower RMS was reported (0.0246 against 0.0256 °/s). The noise of one such window alone is about 0.040 °/s, so the ranking had no meaning. | `pi_planner.compare` | New engine uses at least 20 final windows, an uncertainty interval and "no measurable improvement" as a possible verdict. The old command is unchanged and still prints "lowest", which should not be read as a ranking. |
| **Test data was not protected.** Nothing stopped the same windows from choosing a method and then validating it in a later trial. | `pi_planner`, `pi_assistant.advance_trial` | Final periods are recorded and can be used once. |
| **Goals were three fixed scripts.** `evaluate()` is one `if` sequence for IMU and UWB. Qwen could only choose which of two sensors to read first. | `pi_planner.Planner` | New core plans backwards from needed evidence through a tool registry. |
| **Work stopped with the Windows terminal.** The worker ended when SSH closed. | `pi4.relay_agent`, `pi_activity.interact` | `--service` runs detached. `--connect` attaches. |

## Medium severity

| Finding | Status |
|---|---|
| One goal at a time. A new one was refused while another was active. | Up to five objectives take turns. |
| Superficial AI use: an 83 s model call could choose only between "imu" and "uwb", and rules always gave an acceptable order. | The new planner does not ask a model for ordering. Models interpret unfamiliar objectives and propose solutions, and both are checked. |
| Raw samples and temperature were discarded, so noise type and temperature effects could not be studied. | `pi_record.py` keeps raw samples. Monitor windows now also save temperature and the acceleration vector. |
| Interrupted experiments left no trace. | Experiments are marked RUNNING first and INTERRUPTED at the next start. |
| Resource levels had no hysteresis, so a value near a limit could switch levels repeatedly. | `engineering/resources.py` steps down at once and up after 30 s. |
| Goal history kept only 30 entries and no experiment configuration. | Events and experiments are separate tables. |
| The resource check counts this program's own load. One busy core adds about 25 % CPU. | Accepted. The pause limit is 90 %. |

## Low severity

| Finding | Status |
|---|---|
| Every run leaves a `run.*` folder on the Pi with its own unpacked runtime. | Reported only. Old folders were not deleted without your decision. |
| `package()` listed files by hand, so a new file could be missed. | The `engineering` folder is included automatically and covered by a test. |
| The worker runs one job at a time. IMU monitoring waits while an engineering step runs. | Accepted, because it prevents competing sensor access. |

## Reused without change

Sensor readers and their locks, `pi_state` evidence levels, freshness limits, cancellation, the on-demand model loader with its memory and temperature guard, the dashboard server and its request checks, and the isolated project copy of Qwen3 4B on Windows.
