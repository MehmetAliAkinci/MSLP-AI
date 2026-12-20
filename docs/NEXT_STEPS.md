# Next steps

1. **Add a fan or heatsink for long sessions.** Normal use now stays cooler, but back-to-back Qwen questions can still briefly pass 75 °C.
2. **Rehearse the physical steps** in DEMO_GUIDE.md: unplug and reconnect the tag, cover the lens, move the rig.
3. **Power at least three UWB anchors** and check that ranges arrive.
4. **Survey the anchors and validate a position solver.** Until then the agent correctly refuses to give a position.
5. **Test with questions written by other people.** The unseen set was written by the developer of the router and prompt.
6. **Test the remaining faults physically** with `--investigate`: covered lens, unplugged tag, moving rig, powered anchors.
7. **Decide whether to keep Qwen's test selection.** It did not beat simple rules. A larger model or cases where the user's clues matter more could be compared with `--fault-bench`.
8. **Test `--explore` with real printed signs in good light.** No readable text has been in view yet.
9. **Review `/etc/sudoers.d/90-claude-temp` on the Pi.** It already gives the user raptor root without a password, so the narrow Wi-Fi rule limits nothing while it exists.
10. **Look at a second and third real room**, then return. This is the only way to measure false matches and to tune the points.
11. **Continue the engineering agent.** See section 18 of [MORNING_REPORT.md](MORNING_REPORT.md).
