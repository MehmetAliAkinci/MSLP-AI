# K2 wheel advisory demo

The wheel advisory dashboard runs separately from the assistant on the Pi. It shows synthetic IMU and camera evidence, computes yaw residuals, logs Qwen's categorical assessment and recommended next check, and compares the strategy ranking with an empty-memory comparison. Feasible strategy IDs and synthetic outcomes come from the replay fixtures. K1's motion model can provide these inputs later.

## Open the Pi dashboard

Connect the computer to the same Tailscale network and keep this SSH tunnel open. Then open [the K2 dashboard](http://127.0.0.1:8766/).

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 raptor@100.67.246.121
```

## Demo sequence

1. Choose **A1 · First unexpected turn** and select **Analyze with Qwen**. The yaw plot shows the disagreement with the straight command. The advice panel shows the actual local model and the accepted categorical output. Expand **Run timeline**, **System instructions and model input**, or **Model output** to inspect the exchange. Use the saved decision in the log for a short presentation.
2. Choose **B · Different turn context** and select **Replay with rules**. This updates B independently. The Pi starts a model only for requests that ask for one.
3. Choose **A2 · Return to the first context**. The remembered first choice is the target-aware arc after A1, while the empty-memory first choice is the short arc. A2 displays each strategy's fixture outcome without updating the weights.
4. Choose **Gradually accumulating yaw error** to show the drift warning and accumulated angular residual. **Commanded turn**, **Camera and IMU disagree**, and **Turning with no reference command** demonstrate different evidence outcomes.

Each run records its first choice before the fixture outcomes are read. A1 and B update once per case and strategy version. The local SQLite file retains weights, evidence run IDs, prompts and responses across restarts. The distance and score examples are synthetic. Camera direction in a replay is a fixture input.

When enabled on the Pi, **Live · Pi sensor snapshot** reads one IMU window and one camera frame for a summary. Keep RAPTOR idle during capture. The snapshot reports sensor-frame gyro rates and frame statistics. An IMU I/O error gets one retry and both attempts appear in the record. A live fault verdict requires a verified mounting transform, timestamped command and motion observations. The wheel dashboard's decisions are advisory. No image is stored, and the app has no motion command endpoint.

## Start or replay locally

From a Pi checkout or deployment with the cached MSLP model files, run:

```bash
python3 -B -m rpi.pi_wheel_demo --live-sensors
```

For a laptop replay, choose a separate lab database and use the rule path:

```bash
python3 -B -m rpi.pi_wheel_demo --no-model --database /tmp/mslp-k2-replay.sqlite3
```

The default database on the Pi is `~/physical_ai/k2_wheel_demo.sqlite3`. The UI listens on loopback port 8766. Local inference defaults to cached Qwen3 0.6B on a separate loopback port, 11506. Use `--model-size 1.7` to prefer Qwen3 1.7B when the Pi has headroom. Temperature or memory limits can trigger the rules fallback, which the page records.

Run `python3 -m unittest -q tests.test_wheel_advisor` to check the classifier, ranking and persistence, model response validation, and local HTTP workflow.
