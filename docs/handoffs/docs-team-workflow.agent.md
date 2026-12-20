# Shared team workflow

- **Owner and branch** · MagaValiyev on `docs/team-workflow`.
- **Goal and acceptance check** · Give all four teammates one checked-in workflow for Codex and Claude Code, including Git branching and durable handoffs.
- **Status and changes** · Added `AGENTS.md`, `CLAUDE.md`, and the `mslp-team-workflow` skill. Linked the instructions from the README.
- **Decisions and dependencies** · `AGENTS.md` holds shared rules and `CLAUDE.md` imports them. Each branch owns its own handoff note. This is a documentation change based on `ebae66a`.
- **Verification** · The skill validator passed. Local links, the Claude import and the checked-in skill path were verified. A temporary Git remote verified branch publishing, resuming on a second checkout and merging independent handoff notes.
- **Next action** · Review and publish the branch. Once merged, teammates can pull `main` and start their coding agent from the checkout.
