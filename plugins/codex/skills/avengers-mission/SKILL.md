---
name: avengers-mission
description: Coordinate an approved local Avengers mission across Claude Code and Codex using commit-bound independent review, executable verification and bounded retries. Use for hybrid workflows and mission status.
---
# Avengers hybrid mission

The bundled `scripts/harness.py` is the shared mission runner. Locate it relative to this skill's installed directory. Use its `--help`. The operator runs `init` and `approve` outside the agent session; never invoke approval on the operator's behalf. State must be outside the target Git worktree, in a private directory; keep it out of source control. Use a dedicated branch/worktree. Do not share a writable worktree with another active agent.

Tony Stark drafts a mission. After operator approval, hand the exact mission and any findings to Claude Code IronMan, using its native plan gate, delegation, Thor implementation and internal Captain review. The operator runs Claude interactively for now; the runner does not bypass Claude permissions or fake approvals. Record the clean committed candidate using `candidate`. `review` invokes a fresh local `codex exec` with read-only sandbox and structured output; only invoke it from an operator-approved terminal with permission to launch Codex. `verify` runs the approved argv checks after a PASS. On failure, return evidence to IronMan and record a new commit. At most three review attempts, then escalate. The operator performs final acceptance separately; completion never pushes or merges code.

The runner cannot prove human identity, enforce provider-side tool permissions, or sandbox test programs. Do not treat its local state as tamper-proof. Never weaken sandbox/approval settings to get a successful result. If CLI, login, or sandbox is unavailable, stop and report the blocker. See docs/HYBRID-HARNESS.md in the source repository.

For a multi-task mission, prefer the experimental `scripts/fleet.py` runner in this same skill. Tony Stark proposes a JSON graph with dependencies, roles, resource demands, exact acceptance criteria and a trusted `base_ref` anchor; the operator approves and runs it. `workflow=auto` chooses a linear or parallel graph. Use separate precreated `avengers/` worktrees for builders, with a review and check per candidate plus a combined integration gate for multiple builds. See `docs/FLEET.md` in the source checkout. Do not launch fleet or nested agents from a scheduled node, bypass permission prompts, or use unapproved resources. Live compatibility and native SDD/BMAD parallelization remain unverified.
