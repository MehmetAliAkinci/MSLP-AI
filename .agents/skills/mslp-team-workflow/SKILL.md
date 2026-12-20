---
name: mslp-team-workflow
description: Coordinate MSLP changes across teammates and coding agents. Use when starting or resuming work, planning changes with dependencies, reviewing pull requests, or handing work to another laptop.
---

# MSLP team workflow

## Start or resume work

1. Run `git status --short --branch` and inspect the current diff and recent commits. Preserve local edits and continue on the existing task branch when it matches the request.
2. For new work, start from a clean checkout of `main`. Run `git switch main`, `git pull --ff-only`, then `git switch -c <type>/<slug>`. Use `feat/`, `fix/`, `docs/` or `chore/` with a short kebab-case slug, such as `feat/experience-records`. If the pull cannot fast-forward or the working tree has unrelated changes, keep that work intact and report what is blocking the branch.
3. To resume a published branch on another laptop, fetch `origin`, switch to the task branch, and read its handoff before editing. For the first checkout of that branch, use `git switch --track origin/<type>/<slug>`. Fast-forward an existing local task branch when it has no divergent commits.

## Analyze and implement

- Read the relevant docs and trace the entry point, callers, tests and data formats. Write a brief task summary, acceptance check, scope and dependencies in the handoff. For a bug, use the available evidence to identify where current behavior diverges from the intended result.
- Give each task an owner. If two branches depend on an interface, agree on its inputs, outputs and error behavior in the handoff before both branches change it. Keep each PR focused on one deliverable and list any branches that must merge first.
- For experiment changes, keep data used for development separate from final evaluation. Record the baseline, conditions, metric and data provenance. Use existing replay or fixtures when they fit the change and record any live Pi checks separately.

## Keep a handoff in Git

For branch `<type>/<slug>`, use `docs/handoffs/<type>-<slug>.agent.md`. For example, `feat/experience-records` uses `docs/handoffs/feat-experience-records.agent.md`. Keep one current note per task so parallel branches can update their own files. Update it when you change behavior, revise a decision, finish a check, discover a blocker, or hand work to someone else.

```markdown
# <task>

- Owner and branch
- Goal and acceptance check
- Status and changes, with repo-relative paths
- Decisions and dependencies, including shared interfaces
- Verification, with commands, results and pending checks
- Next action or blocker
```

Keep the note short enough to pick up without reading the original chat. Use relative paths and shareable evidence. Update a project guide when a change affects how others run or extend MSLP, and update `AGENTS.md` when a lasting team rule changes.

## Review and integrate

1. Inspect the diff against the PR base and make sure it includes the implementation and handoff. Run focused tests during development. For code changes, run `python -m unittest -q` from the root, using `python3` where appropriate. For docs-only work, check paths, imports and examples. Record pending checks and the reason.
2. When authorized to publish, use `git push -u origin <type>/<slug>` for the first push and open a PR to `main`. Include the outcome, tests, known limits, and the handoff link. Ask one teammate to review. Before merging, bring in recent `origin/main` when needed and rerun the checks affected by the integration. Merge `origin/main` into a shared task branch to preserve teammates' commits.
3. Squash-merge the reviewed PR when the required checks pass. Then sync each laptop with `git switch main` and `git pull --ff-only`. After confirming the PR is merged, its owner can clean up the task branch. If a merge breaks the demo, prepare a revert PR so other checkouts can move forward cleanly.
