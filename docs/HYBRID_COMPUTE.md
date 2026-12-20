# Pi and PC computing

The Pi owns the sensors, the objectives and the records. The PC is an optional helper. If it is off, the Pi does the same work more slowly and with rules instead of the larger model.

## Connection

`python pi4.py --assistant` and `python pi4.py --connect` start `pc_compute.py` on Windows and add one reverse tunnel to the existing SSH connection:

```
Pi 127.0.0.1:11503  ->  SSH  ->  PC 127.0.0.1:(random port)
```

- Both ends listen on loopback only. No port is open on a network.
- Each session has a new random token. It travels inside the SSH stream, is stored with owner-only access and is deleted when the connection ends.
- The helper offers a bounded chat request and the evaluation of solutions in the project's own language. It has no file access and no code execution, and it does not expose Ollama's own interface.
- Model addresses must be loopback. Nothing goes to an outside AI service.
- `--no-pc` switches the helper off.

## Where a task runs

| Task | First choice | Otherwise |
|---|---|---|
| Sensor access, storage, planning, verdicts | Pi | none |
| Understanding an unfamiliar objective | PC, Qwen3 4B | Pi, Qwen3 on demand if resources allow, then refusal with a reason |
| Proposing solutions | PC, Qwen3 4B | Textbook methods and search only. The Pi model is too small and slow for this |
| Testing many solutions | PC if the job is large | Pi |

The choice uses readiness, model size, expected time (replaced by measured times as they collect), and a time limit of 180 s for understanding and 120 s for proposals. The Pi side checks free memory, CPU load and temperature. The PC counts as busy above 85 % CPU or 60 % GPU load, apart from the helper's own recent work. Each choice and its reason is recorded and shown in the dashboard.

The PC model starts with the first request and is unloaded after 3 idle minutes.

## Supported backends

| Backend | Status |
|---|---|
| Project-local Qwen3 4B through Ollama on Windows | In use and measured |
| On-demand llama.cpp on the Pi | In use. Understanding one objective took 91 to 98 s on forge-pi, against about 0.6 s on the PC |
| Another llama.cpp server or OpenAI-compatible server | `OpenAICompatible` class. Tested against a stand-in server, not a real one |

## This PC

Intel i7-11370H (4 cores), 32 GB RAM, NVIDIA RTX 3060 Laptop with 6 GB, about 260 GB free. Ollama is installed. Qwen3 4B was the only local model found.

## Installing a larger model later

Nothing was downloaded. Qwen3 8B in 4-bit form is about 5 GB, which only just fits this GPU, so measure it before relying on it:

1. `ollama pull qwen3:8b` downloads it to your normal Ollama folder.
2. Copy it into `models/ollama` in the same way as the 4B model and change `MODEL` and the manifest path in `local_model.py`, and the path in `pc_compute.Helper.health`.
3. Run `python pc_bench.py` before and after. Keep the larger model only if the unseen score or the proposals improve.

Measurements are in [OVERNIGHT_VALIDATION.md](OVERNIGHT_VALIDATION.md).
