# Shared team workflow

- **Owner and branch** · MagaValiyev on `docs/team-workflow`.
- **Goal and acceptance check** · Give all four teammates one checked-in workflow for Codex and Claude Code, including Git branching and durable handoffs.
- **Status and changes** · Added `AGENTS.md`, `CLAUDE.md`, and the `mslp-team-workflow` skill. Linked the instructions from the README, integrated the incoming `ROADMAP.md`, and linked it from `AGENTS.md`. Updated the roadmap's project name to MSLP.
- **Decisions and dependencies** · `AGENTS.md` holds shared rules and `CLAUDE.md` imports them. Each branch owns its own handoff note. Integrated `origin/main` at `7264936`. Resolved the roadmap conflict with the upstream submission plan and linked the research plan and system reference from `AGENTS.md`.
- **Verification** · The skill validator passed. Local links, the Claude import and the checked-in skill path were verified. A temporary Git remote verified branch publishing, resuming on a second checkout and merging independent handoff notes.
- **Next action** · Obtain teammate review. Once merged, teammates can pull `main` and start their coding agent from the checkout.
