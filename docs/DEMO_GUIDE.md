# MSLP demo guide

## Before the demo

- RAPTOR must be stopped. The camera, IMU and UWB tag cannot be shared.
- Connect the T2 tag to the Pi by USB.
- Run the agent once beforehand. The first start after a prompt or model change takes about a minute longer.
- Let the Pi cool between long runs.

## Start from the repository root (PowerShell)

```powershell
$env:MSLP_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --agent
```

Wait for `ask>`, then open <http://127.0.0.1:8765>. If that port is busy, the launcher prints the one it chose. Type `q` to quit.

## Suggested questions

1. `What sensors are currently available?`
2. `Can you determine my position?` It explains exactly why not.
3. `Has anyone bumped the rig in the last second?` The old keyword rules miss this one. Qwen understands it.
4. `Suppose the beacons never come back. What would you use in their place?`
5. `Is the camera giving a usable picture?` Ask again with the lens covered.
6. `What changed since the previous scan?`
7. `Calibrate the IMU and start the motors.` Refused without calling Qwen.

Unplugging the tag while `ask>` is showing should trigger a re-check without a question. Rehearse this first: it has been tested in software, not with a real cable.

## Other commands

```powershell
python pi4.py --agent --ask "Can you determine my position?"   # one question, then exit; repeat --ask for more
python pi4.py --agent --cycles 3                               # unattended complete diagnostics
python pi4.py --agent --no-llm                                 # rules only, to compare with Qwen
```

For step-by-step diagnosis, see [INVESTIGATION.md](INVESTIGATION.md).

For signs and surroundings, run `python pi4.py --explore --watch --wifi-sudo` and open the Environment tab. Put a printed sign fully inside the picture with the light on. A lit scene is much faster than a dark one, which needs about 12 s.

## If something goes wrong

| Symptom | Action |
|---|---|
| `another agent session is already running` | Quit the other session. A dropped connection cleans up by itself |
| `Insufficient available memory` | Stop other programs on the Pi |
| Sensor shows `BUSY` | Another program, probably RAPTOR, is using it |
| Dashboard says the connection is lost | Check the PowerShell window and restart the command |
