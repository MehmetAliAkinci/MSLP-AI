# K4 wheel-memory integration

- Merged K4's `feat/wheel-memory-demo` into a branch based on the combined K2 and K3 `main`. Git found no conflicts.
- K4 adds a SQLite-backed wheel-memory store, a three-arm synthetic A2 comparison, an offline report, and a check for the IMU persistence fallback. The [K4 handoff](feat-wheel-memory-demo.agent.md) describes the interfaces and demo commands.
- The K4 store is available through `python3 -m engineering.wheel_demo`. The existing Pi dashboard and its recorded runs continue to use their own data model.
- The focused K4 suite passed all 13 tests. The combined verification is recorded on the integration PR.
