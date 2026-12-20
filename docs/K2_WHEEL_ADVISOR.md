# K2 wheel advisory demo

The wheel advisory dashboard runs separately from the assistant on the Pi. It shows synthetic IMU and camera evidence, computes yaw residuals, logs Qwen's categorical assessment and recommended next check, and compares the strategy ranking with an empty-memory comparison. Feasible strategy IDs and synthetic outcomes come from the replay fixtures. K1's motion model can provide these inputs later.

## Open the Pi dashboard

Connect the computer to the same Tailscale network and keep this SSH tunnel open. Then open [the K2 dashboard](http://127.0.0.1:8766/).

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 raptor@100.67.246.121
```

## Show the robot camera in a browser

1. Leave the tunnel terminal open. In Chrome or Firefox on the same laptop, enter `http://127.0.0.1:8766/` in the address bar. Refresh the page if it was already open. Look for **Wheel response monitor** and **forge-pi · connected**.
2. In **Robot camera**, click **Start camera**. With RAPTOR idle, point the camera at a well-lit object. The 320 × 240 color preview updates at up to four frames per second. Move the object to see **Changed since last frame** respond.
3. Turn on **Highlight detail**. Tiles with strong brightness transitions get a green outline. Brightness and contrast summarize sampled luma. Strong edges measures the percentage of adjacent horizontal samples differing by at least 16 levels. Frame change applies that threshold between consecutive frames. Lighting changes can also raise it.
4. Click **Analyze this frame**. The Pi pairs that frame’s timestamp and measurements with a fresh IMU reading. Follow the current operation under **Run analysis**. In the resulting **Advisory inference**, read the selected frame timestamp, assessment, and recommended next check. Open **System instructions and model input** and **Model output** to see the actual exchange. The preview continues while the advice refers to the selected frame.
5. Click **Stop camera** when finished. Leaving the tab also pauses its preview. One camera process serves all viewers and releases the camera after four idle seconds. Pixels stay in memory. The decision log retains only the selected frame’s numerical features.

Qwen3 on the Pi is a text model. It receives the numeric features and IMU summary, and selects an assessment and next check from the allowed choices. The Pi extracts the features. The browser renders the pixels and tile outlines. A preview never runs inference by itself. If the Pi resource guard triggers, the advisory panel labels the rules fallback.

## Demo sequence

1. Choose **A1 · First unexpected turn** and select **Analyze with Qwen**. The yaw plot shows the disagreement with the straight command. The advice panel shows the actual local model and the accepted categorical output. Expand **Run timeline**, **System instructions and model input**, or **Model output** to inspect the exchange. Use the saved decision in the log for a short presentation.
2. Choose **B · Different turn context** and select **Replay with rules**. This updates B independently. The Pi starts a model only for requests that ask for one.
3. Choose **A2 · Return to the first context**. The remembered first choice is the target-aware arc after A1, while the empty-memory first choice is the short arc. A2 displays each strategy's fixture outcome without updating the weights.
4. Choose **Gradually accumulating yaw error** to show the drift warning and accumulated angular residual. **Commanded turn**, **Camera and IMU disagree**, and **Turning with no reference command** demonstrate different evidence outcomes.

Each run records its first choice before the fixture outcomes are read. A1 and B update once per case and strategy version. The local SQLite file retains weights, evidence run IDs, prompts and responses across restarts. The distance and score examples are synthetic. Camera direction in a replay is a fixture input.

When enabled on the Pi, **Live · Pi sensor snapshot** reads one IMU window and requests a current camera frame from the shared capture process. Keep RAPTOR idle during capture. The snapshot reports sensor-frame gyro rates and frame statistics. An IMU I/O error gets one retry and both attempts appear in the record. A live fault verdict requires a verified mounting transform, timestamped command and motion observations. The wheel dashboard's decisions are advisory. No image is stored, and the app has no motion command endpoint.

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

## Person search and route preview

- **Live camera** — Start the preview and ask a teammate to stand where their full body is visible. Click **Find person in frame**. The browser freezes the selected frame and draws amber boxes around possible detections. Open **Advisory inference** for Qwen's next check, then click **Resume camera** to scan again. The detector can miss a person, especially with partial views or poor lighting. It estimates image position only. It does not identify individuals or measure distance.
- **Simulated route** — Choose **Search demo · Route to an observation point**, then **Analyze with Qwen**. The map shows the robot (R), a simulated person (P) and two observation points (N and S). Python computes shortest paths around obstacles and excludes the person's cell. Qwen receives route length and view quality and selects a recommendation from the verified routes or hold. The selected route is highlighted after inference.
- **Blocked passage** — Choose **Search demo · Passage blocked** and run the analysis. No route is offered. The decision is to hold and ask the operator to review the map.

The live scan uses OpenCV's HOG pedestrian detector on the Pi. Qwen receives candidate count and image positions. Real route planning requires a mapped space and robot localization. This demo uses a fixture map and sends no motion commands. Pixels stay in memory. Only bounded detection summaries and advisory records persist.

The deployed Pi uses the standalone `opencv-python-headless==4.13.0.92` ARM64 wheel extracted under `~/physical_ai/k2-wheel-advisor/vision`, with NumPy from the existing `~/physical_ai/ocr/py` runtime. An installation without the HOG detector reports **Detector unavailable**. The synthetic route controls work without this vision runtime.

## Joint K2 and K3 diagnostics

Choose **K2 + K3 · Isolate a conflicting sensor** to replay synthetic images in which the camera disagrees with the IMU and encoder pair. The same dashboard shows K2's yaw verdict, K3's votes and camera trust over each window, and Qwen's bounded evidence check. Choose **Sensor agreement returns** to see how agreement restores trust. Choose **Diagnose yaw and compare recovery paths** to see K3's simulated locked-wheel outcomes for fixed, empty-history and remembered strategies on the same A2 target.

These scenarios use OpenCV and NumPy. The Pi demo uses its installed vision runtime. The original wheel replays, live snapshots and route preview remain available. K3's calibration and recording instructions are in [K3 IMU calibration](K3_IMU_CALIBRATION.md). The joint diagnostic fixtures do not authorize calibration or infer a live fault side from an unaligned snapshot.

## Present the hackathon showcase

1. Open the dashboard and use **Live camera** in the header. Start the preview. Run **Analyze this frame** or have a volunteer stand fully in view and choose **Find person in frame**.
2. In **Run a demo**, choose **Sensor disagreement** and click **Analyze with Qwen**. The yaw plot and sensor-vote table explain why the camera needs another check.
3. Choose **Recovery strategy comparison**, then **Analyze with Qwen**. The simulation compares a fixed first choice, empty history, learned memory, and Qwen's proposed first strategy on the same target. The model sees the observation, target, tolerance and strategy descriptions before results are calculated. It does not update memory.
4. Choose **Plan a person-search route** to show a route around obstacles and Qwen's choice of observation point. The dashboard marks simulations and live camera observations separately.

For a short presentation, open saved decisions in the left-hand log. The K4 three-arm persistence experiment also runs with `python3 -m engineering.wheel_demo`.
