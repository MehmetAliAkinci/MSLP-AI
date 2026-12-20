# Agent architecture

`python pi4.py --agent` copies the code to a new `~/physical_ai/run.*` folder on forge-pi and runs everything there. Windows only relays typed text and forwards the dashboard port.

## Loop

Goal -> Interpret -> Observe -> Plan -> Measure -> Evaluate -> Answer -> Remember

| Step | Decided by | Detail |
|---|---|---|
| Safety guard | Python | Requests to move, configure or calibrate are refused before anything else |
| Interpret a clear request | Python (`pi_router.py`) | Only if exactly one form matches and there is no condition, negation, control verb or second clause |
| Interpret any other request | **Qwen** | One call that picks one of nine intents |
| Plan | Python | Each intent has a fixed list of required evidence |
| Measure | Python | Camera, IMU and UWB are read at the same time, on separate buses |
| Analyse, answer, recommend | Python | Built from measurements. Qwen never writes numbers or claims |
| React to USB changes | Python | Polled every 2 s while idle. Re-checks UWB if its link changes |

Qwen no longer plans tools or picks fallbacks. In testing its plans only added extra checks, and its fallback picks always matched the rules.

Each request records who interpreted it, Qwen's reply, what the old keyword rules would have said, and what was used. The dashboard shows this under "Who decided what".

If Qwen is unavailable, the keyword rules are used. If they find nothing, the outcome is `INCOMPLETE`.

## Limits

- All tools are read-only. None takes free text or runs a shell command.
- At most 12 different tools per request. A tool runs once, except that an expired sensor reading is taken again once.
- Every question takes new readings. Readings expire after 30 s (camera), 10 s (IMU) and 20 s (UWB).
- If required evidence is missing, the outcome is `INCOMPLETE`, not `ANSWERED`.
- No position is ever reported. That needs three anchors, a surveyed layout and a validated solver.

## Model runtime

Qwen3-1.7B Q4_K_M runs in llama.cpp on `127.0.0.1:11502` with 3 threads, one slot and a 1,024-token context.

- **Short replies:** a grammar allows only an intent name, at most 8 tokens.
- **Prompt cache:** the processed instructions are saved in `~/physical_ai/prompt_cache` and restored at the next start. The file name depends on the prompt, context size, model and llama.cpp build, so any change rebuilds it (about 57 s).
- **Heat:** at 74 °C or more a call waits up to 15 s for the CPU to fall below 68 °C. If it is still at 80 °C or more, the call is refused. Unattended cycles wait up to 10 minutes.
- **Memory:** the existing guard stops the model if available memory falls below 512 MiB.

## Files

| File | Role |
|---|---|
| `pi_physical_agent.py` | Loop, Qwen calls, decision record, answers |
| `pi_router.py` | Patterns for clear requests |
| `pi_tools.py` | Tool registry, preconditions, analysis |
| `pi_state.py` | Sensor states, expiry, hardware changes |
| `pi_memory.py` | SQLite history in `~/physical_ai/agent_memory.sqlite3`. No images. Not model training |
| `pi_dashboard.py` | Read-only page on `127.0.0.1:8765` of the Pi |
| `pi_investigate.py` | Separate `--investigate` mode, see [INVESTIGATION.md](INVESTIGATION.md) |
| `pi_investigate_bench.py` | SIMULATED fault comparison |
| `pi_explore.py` | Separate `--explore` mode, see [ENVIRONMENT.md](ENVIRONMENT.md) |
| `pi_ocr.py`, `pi_wifi.py` | Camera text and read-only Wi-Fi for `--explore` |
| `pi_places.py` | Recognising a known environment, confidence, changes, camera against Wi-Fi |
| `pi_textguard.py` | Finds sensor text that reads like an instruction |
| `pi_ocr_bench.py`, `pi_explore_bench.py` | OCR comparison, label comparison and SIMULATED replay |
| `pi4.py` | Launcher, SSH relay and port forwarding |
