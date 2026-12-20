# EggClub PC reference and earlier prototypes

These notes describe earlier milestones. For the current Pi assistant, see the [project summary](PROJECT_SUMMARY.md).


[Katmanlar, yol haritası ve demo komutları](ROADMAP.md)

Offline UWB summary: `python physical_ai.py --report --session <directory>`

## Raspberry Pi 3

See ROADMAP.md for the standalone Qwen3 0.6B setup and benchmark. Hardware validation pending.

## v0.2 EggClub milestone (PC reference)

## Isolated project model

The Qwen3 4B model is stored in `models/ollama/` as a verified copy of the
existing local model archive (~2.5 GB). No download, fine-tuning, or cloud API
is required. The project uses the installed Ollama executable, but starts its
own server on loopback port 11501 with a separate home and model directory.
The launcher does not modify or stop the user's existing Ollama service.

```powershell
python local_model.py
python local_model.py --session 'C:\Users\memoa\FORGE-ee493\MehmetAliAkinci\fusion\data\sessions\Demo1_r1_20261215_001718'
```

The first command tests a structured model tool decision. The second also
runs the real-data diagnostic agent. Local runtime logs are in
`ollama_local.log` and a successful model decision is saved as `model_smoke.json`.
Do not publish the private runtime home or large model directory in Git.

The first project-local Qwen3 inference succeeded with a valid `discover` tool
decision, in 83.174 seconds including a cold model load. All five model blobs
were verified against their manifest SHA-256 digests. This is a model smoke
test, not proof of real-world diagnosis quality. The model is pretrained and
unmodified. Keep the Ollama executable installed; the folder contains weights,
not a bundled runtime executable.

The first real-data AI replay reached the discover, IMU-health and estimate-health
tools using the actual model; a subsequent JSON response was truncated before
execution. The agent now validates a bounded reason and retries one invalid
structured response, with no baseline fallback. The first attempt log is kept
in `ai_replay_first_attempt.jsonl` for regression analysis.

## Real-data milestone (v0.2)

`physical_ai.py` is an independent read-only extension. The original `agent.py`
and its synthetic fixture tests remain intact. It reads existing RAPTOR
`inputs.jsonl` and `outputs.jsonl` files without modifying or copying them.

```powershell
python -m unittest -v
$session = 'C:\Users\memoa\FORGE-ee493\MehmetAliAkinci\fusion\data\sessions\Demo1_r1_20261215_001718'
python physical_ai.py --mode baseline --session $session --log demo_replay_v02.jsonl
python physical_ai.py --mode ai --session $session --log ai_replay_v02.jsonl
```

The baseline is deterministic. AI mode requires a reachable local Ollama with
`qwen3:4b`; errors are explicit and cause a nonzero exit. The model selects the
next approved diagnostic tool, not numeric results. The diagnostic workflow
requires all enabled tools before finishing; it is not yet an autonomous
optimizer. Model explanations are not validated physical measurements.

For PC-only discovery: `python physical_ai.py --mode baseline`. Optional
`--wifi` reads visible SSIDs and `--camera` captures one frame for local OCR;
both are opt-in and their textual observations are logged locally. Camera OCR
requires OpenCV and a Tesseract executable on PATH; neither image nor network
credentials are saved. No live capture or network connections are required for
the replay workflow. PnP access errors fall back to registered USB inventory
explicitly marked presence unknown (not live hardware discovery).

Verified baseline examples on real recordings:

| Session | IMU samples | UWB packets | >=3 OK anchors | Recorded FIX / DEGRADED / NO_FIX |
|---|---:|---:|---:|---|
| Demo1_r1_20261215_001718 | 41,288 | 2,065 | 1,910 | 1,731 / 179 / 155 |
| denemesel2_r1_20261215_131537 | 16,913 | 842 | 0 | 0 / 0 / 842 |

No ground truth or live position is claimed. These are health and availability
statistics, not calibrated accuracy. The last recorded estimate is historical
even when the last record is NO_FIX. On this Windows execution environment,
live PnP access was denied and registry fallback worked; the original Ollama endpoint was unreachable,
Wi-Fi command support was unavailable, and local OCR was not tested because
Tesseract was missing. The separate project-local Ollama endpoint passed a smoke test.

Next EggClub milestone: run real-data agent with Ollama, add an experiment
comparison tool with independent reference data, then surface actual decisions
and evidence in a demonstration UI.

---

## Legacy v0.1 synthetic fixture

Independent EggClub prototype. No RAPTOR source files are modified or copied in this milestone.

## Run on Windows

Python 3.11+ and a running Ollama with `qwen3:4b` are sufficient. No pip packages required.

```powershell
python -m unittest -v
python agent.py --mode baseline --log baseline.jsonl
python agent.py --mode ai --log ai.jsonl
```

To test just one case: `python agent.py --mode ai --scenario 03_uwb_fix`.

## What works

- The AI chooses one permitted tool at a time from observations; the tool dispatcher validates every call.
- Hardware discovery, simulated observations, actual 2D least-squares range solving, relative displacement and explicit degraded/no-fix states.
- Four sequential scenarios: absent sensors, place clues, UWB fix, loss of anchors. The fourth scenario uses the previous UWB fix if acquired.
- Structured JSONL decision and observation logs. Baseline mode is deterministic, not AI; model failure is surfaced rather than silently falling back.

## Limitations / next milestone

All observations here are synthetic fixtures. The camera text and Wi-Fi names are not actual observations; no address is inferred. IMU displacement is not integrated from raw measurements. The UWB residual is not a calibrated accuracy/confidence estimate. The model is unmodified Qwen3 4B on the PC, not a trained or Pi-deployed model. The planner can make poor choices or finish prematurely; measure actual task success, not merely JSON validity. No physical motion, arbitrary shell execution, network login or external network requests. Next: read-only real RAPTOR replay adapter, PC discovery and live camera/OCR, then a demo UI. Physical Raspberry Pi work remains deferred.

## Recorded smoke test

On the development PC, seven unit tests passed. Qwen3:4b (Q4_K_M) completed all four fixture cases in one run, including a local UWB fix (1.2, 0.6) and degraded continuation (1.4, 0.7) after anchor loss. The first decision took 80.922 s; remaining observed decisions took 0.922–1.703 s. These are fixture results only, not navigation accuracy or generalization evidence. In one explanation the model over-interpreted the zero synthetic range residual as high confidence; this is not a valid accuracy estimate. The dispatcher preserves the actual numeric state, independently of model explanations. See ai.jsonl and baseline.jsonl.
