# Avengers Dev — repository guidance for Codex

Maintain the existing Claude plugin and its native SDD/BMAD behavior. The experimental Codex companion lives in `plugins/codex/`; the canonical fleet runner is bundled under its `avengers-mission` skill. Read `docs/FLEET.md` and `docs/HYBRID-HARNESS.md` for the implemented scope and release blockers.

Tony Stark proposes architecture, threat/assembly choices and an execution graph. Captain independently reviews exact commits in fresh sessions. No agent impersonates the operator or approves its own work. Preserve native user approval gates, keep source and test evidence commit-bound, do not push or merge without explicit authorization, and never run paid workloads without approval. The graph scheduler owns concurrency; do not spawn nested agents inside scheduled nodes. Use `python3 -m unittest discover -s tests -v` and record actual results. Do not claim that untested CLI adapters or SDD/BMAD parallel conversion are complete.

## Provider independence

Do not add a second copy of a workflow rule. Until the shared core exists, extend the
existing source. No feature may require a second provider unless hybrid was chosen.
See [docs/PROVIDER-INDEPENDENCE.md](docs/PROVIDER-INDEPENDENCE.md).

## Standalone plugin boundary

Before design and again before merge, identify which repository owns each change.
Keep reusable execution, policy validation and provider adapters here. Consumer
names, repository layout requirements, workflows, budgets, prompts and backlogs
belong in the consuming repository. Accept bounded declarative data only.
Project data cannot grant permissions or install executable hooks.

For project skill changes, exercise both packaged entry points with unrelated
repositories and different instruction layouts. Check that grants cannot transfer
between them. Review the diff for consumer assumptions even when CI passes.
