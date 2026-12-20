# MSLP | Three-minute rehearsal

## Before the audience arrives

Keep RAPTOR idle. Run the assistant from the repository root in PowerShell.

```powershell
$env:MSLP_SSH_KEY = "$HOME\.ssh\raptor_logger"
python pi4.py --assistant
```

Exit a previous interactive instance with q first. If a detached service is already running, check its version before replacing it. Connecting to an old service will show its old interface. Use the address printed by the launcher. Open console.html directly from Windows in a second tab for the offline trial.

## 0:00–0:40 · Observe

Select **Check sensors**, then **Where am I?** Use a well-lit, legible sign with no personal information. Open Environment evidence for observed text, radio packets, and uncertainty. A place hint is not an XY fix. If the result is unknown, show the missing evidence rather than promising a match.

## 0:40–1:30 · Delegate

Choose **Set objective** and enter “Evaluate the gyro bias held for 10 minutes”. Go to Objectives and show the actual plan, evidence and next action. The assistant may start IMU monitoring. New objectives may wait for unused data. Do not wait on stage or claim an earlier result came from this request.

## 1:30–2:30 · Review the evidence

Choose Recorded trial. Explain that this is a completed overnight run. A bounded algorithm search evaluated 60 candidates. On 1,075 withheld windows the selected correction reduced angular-rate RMS by 9.29% relative to the existing correction under assumed rest. No calibration was installed. The LLM did not independently invent the algorithm.

## 2:30–3:00 · Show persistence

Review Objectives and Memory. If rehearsed, exit the interactive assistant with q, restart it and refresh the page. Show the same objective ID. Session chat clears. Saved objectives and evidence persist. Avoid restarting during a measurement. In a short slot, use the saved objective report instead.

## Fallback

If the device disconnects, open the local console.html file. Motion demo and Recorded trial work offline. The saved Qwen suggestion is from a synthetic wheel experiment. Select Replay path to show the turn. The live Run with model control needs an updated assistant. Full dashboard opens the earlier controls at /classic when connected. A saved source snapshot is in backups/mali-pre-demo-20261220-101253.zip. It does not contain the Pi databases, model weights or credentials.
