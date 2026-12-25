---
name: avengers-fleet
description: Propose or inspect an operator-approved, dependency-aware Avengers mission across Claude Code and Codex. Use when independent work could run in parallel, or when the operator asks for a graph, threat level, or squad.
allowed-tools: Bash, Read
---
# Avengers Fleet — experimental graph workflow

Assess scope, dependencies, change risk, available agents, equipment, and hardware. Offer the simplest safe workflow; use the existing native SDD/BMAD relays if their story/artifact state would be shared. Do not automatically split those relays. Present the proposed graph, threat assessment, required roles, provider routing and test resources. Prefer `planner.py` beside `fleet.py` for explicit reviewed work packages; the compiler inserts mandatory review, check and integration gates. Read `${CLAUDE_PLUGIN_ROOT}/docs/FLEET.md` and `${CLAUDE_PLUGIN_ROOT}/docs/HYBRID-HARNESS.md`.

Use the canonical runner at `${CLAUDE_PLUGIN_ROOT}/plugins/codex/skills/avengers-mission/scripts/fleet.py`. Every graph or plan with a build names `base_ref`, a full `refs/heads/...` or `refs/remotes/...` ref the operator trusts as reviewed history; writers start at it or declare an explicit `start` SHA. The operator prepares dedicated Git worktrees, approves the normalized graph digest, and starts `run` in an independent terminal. Do not run approval, acceptance, or recovery on the operator's behalf. Never spawn additional agents inside a fleet-managed task or bypass the resource manager. Default E2E/Docker/database/GPU capacities are one; E2E, Docker and database share a composite `test-stack` lease. Explicitly request resources on checks. No paid services, cloud or GPU jobs, pushes, main merges or permission escalation without separate approval.

Use `status` to inspect the atomic state snapshot and queue reasons. Only the operator may request `pause`; resume a drained paused mission with `run`. No repeated agent polling. If a task fails or is interrupted, preserve evidence and escalate rather than silently retrying external effects. Do not declare live provider parity before installation and authenticated smoke tests.

For sandboxed builders that can edit files but cannot commit, propose exact relative `commit_paths` for operator approval before execution. Never add a fallback commit after failure. See the CLI permissions section of the fleet guide.
