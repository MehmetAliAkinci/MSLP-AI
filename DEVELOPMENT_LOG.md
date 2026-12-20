# Development log

## 20 December 2026

Added the engineering agent core, a bounded solution language with an experiment engine, PC computing over SSH, service mode, a raw IMU recorder and the Engineering tab. Results are in [docs/OVERNIGHT_VALIDATION.md](docs/OVERNIGHT_VALIDATION.md).

| Fault | Found by | Fix |
|---|---|---|
| The final test compared the current method with itself | First run on the Pi | The final test always has a challenger |
| The 4B model returned every topic for every objective | Benchmark | It now picks one topic |
| The helper took its own GPU load for the user's | Benchmark | Load shortly after its own request is ignored |
| "Spin reading" was refused as a motion command | Benchmark | Narrower patterns |
| Refused requests could reset the connection | Intermittent test failure | Input is read before the reply |
| The dashboard showed an old PC status | Live screenshot | Read on every request |
| The Pi model timed out at 60 s | Physical test | 160 s for this call |

## 19 December 2026

Connected the agent modules to `pi4.py --agent`, added the dashboard, and tested on forge-pi.

Faults found and fixed:

| Fault | Found by | Fix |
|---|---|---|
| Position questions crashed at the alternatives step | Unit test | Corrected queue unpacking |
| Cold prompts took about 82 s per question | Pi benchmark | Separate cached server slot per decision type |
| Hardware scan expired while Qwen was planning, blocking tools | Round 1 | Rescan before validating and executing |
| A question could be answered from an earlier question's frame | Round 1 | New readings for every question |
| Missing evidence was logged as `ANSWERED` | Round 1 | New `INCOMPLETE` outcome. Round 1 records keep the old label |
| The answer said the tag was both alive and missing | Dashboard screenshot | Localization uses the UWB finding from the same request |
| The cycle test ran nothing on a hot CPU and reported success | Cycle run | Waits to cool. Cycles that do not run count as failures |

### Performance update

- Clear requests skip Qwen. Other requests use one short call instead of two or three.
- Removed Qwen's planning and fallback selection.
- Sensors are read at the same time.
- The prompt cache is saved to disk and restored at startup.
- Added cooling waits before Qwen calls and unattended cycles.

### Investigation mode

- Added `--investigate`, its dashboard section and a simulated fault comparison.
- The first model load timed out while reading the longer instructions. Preparation now has its own 300 s limit.
- Tried asking Qwen for hypothesis and test in one call: about 5 s quicker, but worse choices. Went back to two calls.
- Stopped asking Qwen where every item must be checked anyway.
- "Low light" no longer claims an unblocked lens, because a translucent cover cannot be excluded.

### Environment mode

- Added `--explore`, isolated OCR, read-only Wi-Fi, environment memory and the Environment tab.
- Video capture at full size with a 3 s shutter hung, so dark scenes use three separate stills.
- Qwen alone labelled signs worse than a word list and obeyed one hostile sign. Rules now go first, and instruction-like text is not interpreted.
- "Connect to another network" started a normal look. It is now refused.
- One look with a busy camera hid the known view from the next comparison. The five newest looks are now compared.
- A misread, cut-off word was reported as new text. Cut-off text is now shown but not used.
- Generic words such as "Eczane" were offered as place names. They are now left out.

### Continuous environment mode

- Added Wi-Fi scanning through one allowed command, `--watch`, environment confidence and the comparison of camera text with Wi-Fi names.
- Dark capture went from 29 s to 6 s by taking all frames in one camera process. The video tool hung once, so it has a time limit and a fallback.
- Frames taken while the light came on were washed out. This is now noticed and the picture is retaken.
- Several names from one transmitter counted as several access points. They now count once.
- Networks near -73 dBm gave false changes. Only networks of at least -70 dBm are now reported.
- Places suggested by Qwen alone were right in only 2 of 6 held-out cases, so they now count as weak.
