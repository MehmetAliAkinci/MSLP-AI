# Hackathon showcase

- Owner · K2. The showcase builds on `main` with K2, K3 and K4 merged at `c3d52fb`.
- Goal · Make the Pi dashboard readable during a live presentation. Let Qwen propose one simulated recovery strategy and compare it on the same A2 target as the fixed, cold and remembered arms.
- Acceptance · Existing live camera, route preview, yaw plots and run history still work. The model sees pre-outcome evidence. Model advice stays out of memory updates and physical commands.
- Implementation · The same Pi endpoint now has a responsive presentation layout, shortcuts for three demo scenarios, a result summary and comparison cards. The API still serves existing saved runs. Qwen adds one validated first-recovery-strategy field only for the joint motion case. The simulation evaluates that choice after submission without training on the A2 result.
- Focused tests · Nine joint-replay and motion-learning tests passed, including valid Qwen selection, rejected unsupported actions, and unchanged memory after evaluation.
- Deployed verification · On forge-pi, dashboard run #16 accepted Qwen3 0.6B's short-arc choice. Its evaluation reached in two attempts, while remembered target arc reached in one and fixed short arc missed. Chrome verified the camera preview and 390 px layout. The full suite passed 340 tests. Changes are published on the showcase branch.
