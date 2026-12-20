# MSLP team instructions

Read the [team workflow skill](.agents/skills/mslp-team-workflow/SKILL.md) before changing the repository, reviewing a teammate's work, or preparing a handoff. Check the active branch, its handoff note, and any relevant dependency notes before continuing someone else's work.

## Project context

- The [README](README.md#main-research-direction) defines the current research goal and acceptance criteria. The first experiment compares whether a stationary IMU benefits from recalling a strategy when conditions go A → B → A. The recorded gyro result is the baseline evidence for the prototype. Cross-session adaptation and XY accuracy still need validation.
- The [submission plan](ROADMAP.md) covers the immediate deliverable. The [four-week research plan](docs/RESEARCH_PLAN.md) defines pilot work packages, review owners and proposed interfaces. Check the relevant plan before picking up overlapping work. The [system reference](SISTEM.md) describes current capabilities.
- Work in `engineering/` for objectives, experiment selection and persistence, `rpi/` for Pi sensors and runtime, and `console.html` and `rpi/pi_dashboard.py` for the dashboard. Read the [engineering agent guide](docs/AGENT_CORE.md) or [experiment method](docs/EXPERIMENT_ENGINE.md) when changing those paths.
- Keep the assistant's engineering workflow read-only with respect to hardware. Python validates evidence and sets verdicts. Model output may suggest candidates within the supported operations. Guard against test-data leakage and keep real, archived real, and synthetic results labeled.
- Coordinate live runs with the teammate using the Pi. Keep RAPTOR idle during sensor access and follow the [demo rehearsal](docs/DEMO_REHEARSAL.md) for live and offline modes. Keep credentials, model weights, raw recordings and local databases out of Git.

## Working agreement

- Keep `main` demo-ready. Work on one short-lived branch per task from up-to-date `main`. Put the task owner, scope and dependencies in the issue, draft PR or handoff. Coordinate with the owner before editing a shared interface or overlapping files.
- Start by tracing the existing behavior and outlining the expected result and how to verify it. Carry the smallest complete change through its normal entry point. Preserve existing caller behavior and saved data unless the task calls for a change.
- Update the task's `docs/handoffs/<type>-<slug>.agent.md` after each meaningful change in behavior, decision, test result or blocker. Update it before passing work to another teammate or marking a PR ready.
- Update this file for lasting team rules, the skill for workflow details, and `README.md` or the relevant guide for changes to the project goal, interfaces or operating steps. `CLAUDE.md` imports this file so both agents receive the same instructions.
- Verify the relevant behavior and record the exact checks and their results. Use a PR and one teammate review before merging into `main`. Push, open PRs, merge and deploy only within the authorization given for the task.
