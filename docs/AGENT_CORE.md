# Engineering agent core

You give an objective in plain English. The core works out which evidence it needs, collects it with registered tools, develops and tests solutions, and writes a report. It measures and recommends only. It never configures, calibrates or moves hardware.

## Use

```powershell
$env:MSLP_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --assistant            # interactive, ends with this terminal
python pi4.py --assistant --service  # detached on the Pi
python pi4.py --connect              # dashboard, and lends this PC for computing
python pi4.py --stop-service
```

| Command | Meaning |
|---|---|
| `objective <text>` | Start. `held for 10 minutes` sets how long an estimate must stay valid without new rest data (default 10 minutes). |
| `objectives`, `objective report <n>` | State, or the full report. |
| `pause`, `resume`, `stop`, `retry objective <n>` | Control one objective. |
| `recheck objective <n>` | Test the same frozen solution on data recorded after its last test. |
| `experiments`, `findings`, `tools` | Records and capabilities. |
| `motion demo` | Run a synthetic [sensor substitution and EKF replay](MOTION_REPLAY.md) without using the robot or recording a finding. |

The same controls are in the dashboard's Engineering tab. All earlier commands still work.

## How a step is chosen

1. The objective is matched to needed evidence, for example `validation:gyro_bias`. Keyword rules go first. Other wording goes to a local model, which may only pick one topic or "unsupported".
2. The registry is searched backwards: a final test needs a solution, which needs noise facts and a dataset, and so on. Evidence that no tool provides becomes a named missing capability.
3. Among the steps that are ready, the quickest runs first. Each step runs one tool and saves the result.
4. When nothing is left to run, the success criteria are checked against the evidence. The result is `COMPLETED`, `BLOCKED` with reasons, or `FAILED` if the promised improvement was not shown.

"Improve" objectives must beat the current method. They get two rounds, and the second one needs new final data. "Evaluate" objectives only need a tested recommendation.

## States

`CREATED`, `PLANNING`, `ANALYZING`, `ANALYZING_RESULTS`, `DEVELOPING_SOLUTION`, `VALIDATING`, `WAITING_FOR_DATA`, `WAITING_FOR_CONDITIONS`, `PAUSED`, `BLOCKED`, `COMPLETED`, `FAILED`, `STOPPED`. `WAITING_FOR_HARDWARE` and `RUNNING_EXPERIMENT` are defined for future tools and are not used yet. Missing hardware currently ends as `BLOCKED`.

## Who decides

| Decision | Made by |
|---|---|
| Refusing hardware changes, order of work, experiment design, verdicts, report text | Python rules |
| Topic of an unfamiliar objective | Local model, limited to five choices |
| New solutions | Textbook list, search by variation, and local model proposals, all through the same parser and tests |

No model writes numbers, verdicts or code.

## Adding a sensor or method

Register a `Tool` in `engineering/tools.py` with the evidence it needs and provides, its limits and a check of its output. Permissions other than reading, computing and writing project records are rejected. A new measured quantity is an entry in `datasets.QUANTITIES`. A new objective wording needs an entry in `core.TOPICS`.

## Storage and recovery

`~/physical_ai/engineering.sqlite3` holds objectives, events, experiments, findings, model calls and used test periods. Reports are in `~/physical_ai/reports`. `missions.sqlite3` is only read by the core, except that missing data can switch on the existing IMU monitor.

After a crash or power loss, an unfinished experiment is marked `INTERRUPTED` and its step is repeated. Findings carry the sensor configuration and are not reused for another one. This is a database, not model training.

## Optional start at boot

Not installed. To let systemd run it for your user, start the service once as above, then on the Pi point a stable link at that folder and add the unit from [physical-ai.service](../deploy/physical-ai.service):

```bash
ln -sfn "$(readlink -f /proc/$(cat ~/physical_ai/service.pid)/cwd)" ~/physical_ai/current
mkdir -p ~/.config/systemd/user && cp physical-ai.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start physical-ai      # start
systemctl --user stop physical-ai       # stop
systemctl --user enable physical-ai     # start at login
systemctl --user disable --now physical-ai && rm ~/.config/systemd/user/physical-ai.service   # remove
```

Stop the detached service first, because only one session can run. Starting without any login also needs `loginctl enable-linger`, which is a system setting and your decision.
