# Avengers Dev — hybrid harness proposal (experimental)

## Scope and compatibility

The native Claude marketplace, existing agents, BMAD, SDD and MD workstation remain compatible by design; rule-import migration, startup/compaction reminders and a new fleet skill are additive changes. This experimental slice ships a separate Codex plugin, an operator-driven local mission gate, and a graph planner/runner. It is NOT yet a fully autonomous cross-provider orchestrator, a Codex-only replacement for BMAD/SDD, or a production security boundary. The two runtime sessions do not share conversation memory. Do not move existing files or rename the repository before compatibility is proven.

| Role | Initial runtime | Responsibility |
| --- | --- | --- |
| Tony Stark | Codex skill | Architecture, bounded mission proposal, strategic assessment |
| IronMan | Claude Code | Native execution relay, approval gate, escalation |
| BlackWidow / Hulk / Thor / Vision | Claude Code | Existing specialized roles |
| Native Captain | Claude Code | Existing internal review and false-positive workflow |
| External Captain | fresh Codex CLI session | Independent commit-bound review |
| Operator | human | Approval of mission, spending, final acceptance and merge |

### Install and verify

On macOS/Linux, use Python >=3.9, Git, current Claude Code and Codex CLI. Sign in to each CLI independently using its supported subscription login; no API key or paid GPU access is needed by the runner. Verify actual usage and login locally; unsetting API keys is not a guarantee of subscription billing. The runner does not use an SDK or hosted API directly.

Install the Claude plugin as documented in the root README. From a local checkout of this repository, register the Codex marketplace using `codex plugin marketplace add /absolute/path/to/claude-avengers-dev`. Verify with `codex plugin marketplace list`, then run `codex plugin add avengers-dev@avengers-local` (verified with codex-cli 0.180.0-alpha.5.1) or use the Codex plugin UI to install `avengers-dev` from `avengers-local`. Restart if necessary. For local repo-scoped testing, `.agents/plugins/marketplace.json` supplies the catalog. The Codex plugin has only portable skills and the bundled gate script; no Claude hooks are loaded in Codex. In-session skill discovery, execution flags and sandbox behavior require live verification on both CLIs before release.

References: [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins), [OpenAI iterative repair loops](https://developers.openai.com/cookbook/examples/codex/build_iterative_repair_loops_with_codex), [Claude plugin migration guidance](https://developers.openai.com/plugins/guides/submit-claude-plugin).

See [Fleet](FLEET.md) for graph compilation, parallel scheduling, shared test-stack leases, commit inheritance, opt-in failed-test repair, and operator pause/resume. The single-candidate protocol below remains available.

## Mission protocol

Use a dedicated clean target Git worktree and a private state directory OUTSIDE it. Do not have agents write the same worktree concurrently. Each mission owns one base commit, objective, acceptance criteria, approved argv checks, review count and audit events. The operator is responsible for worktree ownership and permissions. Use the same path and worktree for the mission lifetime. Keep application source and MD workstation distinct; give Codex read access only to explicitly approved context.

Tony proposes a JSON file, e.g.:

```json
{"id":"sample","objective":"Add a health endpoint","acceptance":["GET /health returns HTTP 200","Regression test covers the endpoint"],"checks":[["python3","-m","unittest","discover","-s","tests","-v"]]}
```

The checks are executable trusted project code and must be inspected by the operator. No secrets in mission files or prompts. No paid or external resource actions. Git ignores are not a security boundary; review and test programs may see readable local files. Do not use this with untrusted code, sensitive credentials or a shared worktree. The gate does not sandbox verification subprocesses; run in an isolated development environment with least privilege. A separate process-level authorization policy is required for a real security boundary.

```bash
# In an operator terminal; point HARNESS at the checked-out or installed script.
HARNESS=/absolute/path/to/claude-avengers-dev/plugins/codex/skills/avengers-mission/scripts/harness.py
REPO=/absolute/path/to/target-worktree
STATE="$HOME/.avengers-hybrid/sample.json"
python3 "$HARNESS" --repo "$REPO" --state "$STATE" init /path/to/mission.json
# Review printed mission and digest yourself, then:
python3 "$HARNESS" --repo "$REPO" --state "$STATE" approve APPROVED_DIGEST
# Ask Claude IronMan to execute this exact approved mission through native workflow.
# Once Thor commits and internal review is complete:
python3 "$HARNESS" --repo "$REPO" --state "$STATE" candidate
python3 "$HARNESS" --repo "$REPO" --state "$STATE" review
# Only after reviewed stage:
python3 "$HARNESS" --repo "$REPO" --state "$STATE" verify
# After independently inspecting evidence and Tony's assessment:
python3 "$HARNESS" --repo "$REPO" --state "$STATE" accept VERIFIED_COMMIT
```

On FAIL, inspect `status`, hand findings to IronMan (each has `severity`, `location`, `description`, `attribution`, `path` and `line`; the stored review carries `"schema": 2`), record a new committed candidate and repeat. On failed CLI or verification, fail closed; the runner conservatively requires a new candidate (even for a transient environment failure). A maximum of three review attempts is counted before dispatch, not after success. An interruption leaves a running stage: first confirm all subprocesses stopped, then run `recover` to mark the attempt failed. No automatic restart, merge, push, provisioning, or authorization override. To continue after escalation, the operator must create a separately approved mission and document why.

The reviewer is fresh, requests `--sandbox read-only`, uses a JSON output schema, and sees the exact approved base/candidate plus mission rather than prior conversation or builder verdict. For this gate `attribution` is `local` for a defect inside the base-to-candidate diff, `upstream` outside it and `unknown` when unsure; `path` and `line` name the candidate-side file line (`""` and `0` if none). The gate records the labels and does not route on them. Its base is still the checkout HEAD at `init`; the anchored review base described in [Fleet](FLEET.md#review-coverage-graph-version-2) applies to the graph runner only. This is a request to Codex's sandbox, not independent proof that all configured tools are read-only. Disable unnecessary MCP tools and network/credentials locally. Review outputs are model judgments; deterministic checks add evidence, not proof of semantic correctness. The runner refuses stale or dirty candidates before review, after review, before and after tests and at acceptance. It rejects malformed review output. It cannot detect transient mutations restored before the next check, ignored file changes, a dishonest test, or changes made by someone with the local authentication key. See [State integrity](FLEET.md#state-integrity-and-interruption) for key handling and replay limits. The lock serializes gate operations for the same state file, not all processes writing the repository. A trusted operator must run approval and acceptance; the runner cannot authenticate human identity.

## Improvements and milestones

1. **This PR:** additive local Codex plugin, Tony and Captain skills, structured mission gate, durable atomic state, file lock, exact commit evidence, fixed review budget, executable tests, human completion. Retain native Claude review and approvals; do not replace them.
2. **Next PR:** real CLI integration fixture, typed dispatch result, explicit Claude adapter using supported permission and output modes; no headless approvals that bypass native plan gate. Automate handoffs only after smoke tests. Implement a per-worktree lease, subprocess-tree cleanup, policy-controlled tool access, immutable evidence records and resilient environment retry separate from review retries.
3. **Follow-up:** Codex-only parity, the provider registry, shared context and the capability matrix are now tracked in [Provider independence](PROVIDER-INDEPENDENCE.md). Test all legacy Claude flows before extraction. Add optional AI/MLOps equipment (model licensing, GPU cost gates, inference smoke tests, artifact provenance, human visual QA) after hybrid reliability.
4. **Outer improvement loop:** collect per-mission attempts, elapsed time, check outcomes, human intervention, confirmed defects and provider-reported token/cost metrics where available. Review trends, propose changes to skills/guards/tests, run held-out fixtures and compare against baseline. Require human approval before deploying changes to harness rules. Never self-edit permissions or spend limits. Avoid treating model verdicts as ground truth; record independent verification and false positives.

## Claude review checklist

- Run full existing regression suite and check existing marketplace / skill discovery; test new package installation and two separate real Codex sessions.
- Verify actual `codex exec` schema, sandbox, credentials, output file behavior, no write access for external Captain and no unexpected API billing.
- Test clean pass, malformed response, missing CLI, stale commit, dirty tree, failed test, interruption, concurrent runner, review retry exhaustion, and unauthorized approval attempts; distinguish gate guarantees from human conventions.
- Review path handling, subprocess timeout/child cleanup, Git hooks/config, state tampering and ignored files. Confirm no agent can access production credentials. Treat any missing permission enforcement as a blocker for unattended runs.
- Measure a small two-provider mission before refactoring existing workflows. Confirm no push or merge is performed by the runner. Do not start GPU provisioning yet.

## Graph pilot (expanded patch)

See [FLEET.md](FLEET.md) for the new optional, parallel graph runner, resource leases, mission routing, integration verification and limitations. The original operator-driven gate above remains supported; its original roadmap is historical. The expanded graph pilot is not certified in live Claude/Codex sessions and does not yet parallelize native BMAD/SDD artifact state.
