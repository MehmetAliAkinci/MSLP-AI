# Prompt drive preview

- Branch · `feat/prompt-drive-preview` adds an opt-in simulator to the showcase branch. Run `python3 -B -m rpi.pi_wheel_demo --drive-preview`. Add `--no-model` on a laptop for the built-in phrases.
- Behavior · Accepts one bounded instruction and draws the resulting simulated pose. Exact forward, left, right, and stop phrases use rules. Other wording can go through Qwen's intent allowlist. Forward simulates 0.20 m, turns are 45 degrees, and stop and unsupported preserve the pose.
- Hardware status · The CP2102 USB adapter carried Test 9 v2 telemetry with both wheels stopped. Physical motion and motor cutoff await an on-site test. Browser commands are simulated. The opt-in terminal tool uses the documented serial protocol.
- Verification · Chrome submitted all four phrases and showed the expected final heading. The focused test suite passed. On forge-pi, Qwen3 0.6B interpreted “please make a clockwise rotation” as one simulated right turn with heading −45°.

## Supervised ESP32 terminal mode

The controller contract comes from the [RAPTOR Test 9 v2 firmware](https://github.com/hkeremakts/FORGE-ee493/blob/main/SevvalNidaSagir/firmware/test9_odometri_v2/test9_odometri_v2.ino). The Pi has the specified CP2102 adapter and produced the expected v2 telemetry at 115200 baud. The deployed terminal tool read two idle samples with zero targets and measured speeds. This check sent no serial commands. Wire bytes, idle gating and stop-on-interrupt were tested on a fake port. Real movement and physical stop are pending a supervised test.

On forge-pi, start with the read-only status command:

```bash
cd "$(cat ~/physical_ai/k2-wheel-advisor/prompt-drive-path)"
python3 -B -m rpi.pi_raptor_drive
```

To run supervised pulses, keep an operator beside the robot with access to motor power and a clear test area. Run `python3 -B -m rpi.pi_raptor_drive --armed` and enter `ARM` at the terminal. Type one of `start motion`, `start action`, `turn left`, `turn right`, or `stop`. Every non-stop command requires fresh stopped-wheel telemetry and sends a 500 ms pulse with a 250 ms keepalive, followed by stop and a new idle check. The firmware's own serial timeout is a separate fallback. The CLI refuses unsupported actions and exits if telemetry or serial writes fail. `--qwen` enables paraphrases, with a separate `MOVE` confirmation for model-suggested motion. The browser preview remains a simulator.

Supervised check · The operator approved a 0.50 s forward test with `I 30`. The first idle read showed zero targets and a right encoder reading of 0.7 RPM. A second check blocked the command before either forward frame was sent. A separate `S` check then showed `DUR` and zero target/measured RPM on both wheels, with 0.0 cm x/y/path and 0.0° heading throughout the post-stop samples. The operator declined a repeat. The updated helper is staged on the Pi and remains unarmed.

Directional prompt update · The simulator and supervised terminal accept `go front`, `go back`, `start`, `stop`, `turn left`, and `turn right`. Start requests a single short forward pulse. The ESP32 adapter maps reverse to `G 30` and applies the same two 250 ms intervals, stop, and wheel telemetry check. Chrome exercised the six commands. Fake-serial tests checked the written bytes and automatic stop. The matching build was staged on forge-pi without opening the serial port.

Full verification · `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -q` passed all 346 tests.

Powered-on floor test · The operator approved one sequence at 0.50 s per command. Fresh Test 9 v2 readings showed idle before the first pulse. The `start` prompt sent `I 30` and then `S`. Encoder odometry changed from x 0.0 to 0.2 cm, y stayed 0.0 cm, and heading changed from 0.0° to 0.1°. This fell below the test's 0.3 cm forward verification threshold. The remaining reverse and turn prompts were cancelled. The recovery `S` was followed by `DUR` with both commanded and measured RPM at zero. No retry or higher-speed run was performed.
