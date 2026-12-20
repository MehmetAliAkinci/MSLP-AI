# Prompt drive preview

- Branch · `feat/prompt-drive-preview` adds an opt-in simulator to the showcase branch. Run `python3 -B -m rpi.pi_wheel_demo --drive-preview`. Add `--no-model` on a laptop for the built-in phrases.
- Behavior · Accepts one bounded instruction and draws the resulting simulated pose. Exact forward, left, right, and stop phrases use rules. Other wording can go through Qwen's intent allowlist. Forward simulates 0.20 m, turns are 45 degrees, and stop and unsupported preserve the pose.
- Hardware status · USB inventory identified a CP2102 adapter. The motor-controller firmware, command transport, driver stop/watchdog behavior and measured idle state are unverified. The browser preview has no actuator path. It is not a live command interface.
- Integration dependency · Obtain the ESP32 drive firmware or the existing transport specification. Confirm command acknowledgements, driver-side stop on lost communications, motor direction and limits with the hardware owner before adding and testing a physical adapter.
- Verification · Chrome submitted all four phrases and showed the expected final heading. The focused test suite passed. On forge-pi, Qwen3 0.6B interpreted “please make a clockwise rotation” as one simulated right turn with heading −45°.
