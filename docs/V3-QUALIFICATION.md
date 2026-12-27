# Avengers Dev 3.0 qualification

See the [release gate follow-up](V3-GATES.md) for later evidence.
**Release decision — hold.** This is an evidence package for the controlled RC.
The current manifests, manual Fleet gates and existing installations are unchanged.
No project grant for arbitrary code or real providers is enabled. Do not tag a
validated release based on fixture runs.

## Install and migrate safely

1. Use a trusted checkout and a private POSIX account with Git and Python 3.9+.
   For Claude Code follow [installation](../README.md#installation). For Codex
   use the [Codex installation steps](HYBRID-HARNESS.md#install-and-verify) and retain the whole plugins/codex
   directory. The planner imports the sibling avengers-mission scripts.
   Test from the checkout before replacing any installed copy.
2. Save the previous plugin versions, configuration, policy, active mission
   paths and source commits. Preserve user settings, provider authentication,
   SDD and BMAD files. Do not move authenticated records or copy them between
   projects. Their tags depend on their paths and the original private key.
3. In an isolated copy run the commands below. Compare the existing ledger
   and native workflow files with the preflight snapshot. If a schema is
   unsupported, retain the old reader for inspection. Re-propose changed work
   under current policy. Do not rewrite old approvals or mark work accepted.
4. On rollback restore the saved plugin versions and configuration. Leave the
   external records and keys in place. Stop a running lab before disabling its
   tools. Revoke outstanding lab authority and inspect incomplete operations.
   No database conversion or automatic instruction migration is included.

## Project Agent lifecycle

- **Onboard.** Follow [the factory walkthrough](PROJECT-AGENT.md). Select
  non-sensitive inputs and the owner's supervision preference. Review coverage
  gaps, unresolved imports, budgets and conflicting instructions. Generate a
  fresh private bundle outside the project. The preference grants no execution.
- **Plan.** Bind objective inputs to observed hashes. Keep prior reported work
  pending until records and Git ancestry can be verified. Reassess changed
  sources and preserve unrelated work. Never translate a technical check into
  human product or creative acceptance.
- **Simulate.** Use [the offline loop](PROJECT-SIMULATION.md) to inspect
  dependency order, unknown outcomes and recovery without dispatch.
- **Qualify.** Use [the controlled lab](PROJECT-RC.md) with a separate terminal
  operator. Its grant is valid only for the fixed disposable repository.
  Record the exact candidate commits and reviews. Pause drains admitted work.
  Resume revalidates evidence. Recover stops on an uncertain dispatch.
  Revoke blocks new work. The supervisor does not run while stopped.
- **Real project.** Keep using [manual Fleet](FLEET.md) with explicit approval
  and acceptance until an independently isolated supervisor and workers are
  validated. No background loop, infrastructure access or automatic publication.

## Reproduce the evidence

Run from the repository root with no concurrent Fleet session.

```sh
python3 -m unittest discover -s tests -v
OUT=$(mktemp)
python3 -I -B tests/qualification_trials.py > "$OUT"
```

The [recorded trials](evidence/v3-fixture.json) use the RC implementation at
8a47f76 and benchmark harness bd82893 on macOS arm64 with Python 3.14.7.
The harness requires a clean checkout and records its digest, revision and
platform. The regression test checks consistency, not authenticity of the timings. Each of five blocks rotates the three
drivers. Every run starts with the same Git tree, introduces one arithmetic
defect and verifies all three output trees. Each recorded review sequence
is FAIL then PASS for left and PASS for right and join. Across 15 runs that
gives 45 verified objectives and 15 successful repairs. No provider calls.

| Driver | Median seconds | Range | Scripted invocations |
| --- | ---: | ---: | ---: |
| Sequential local calls | 1.4386 | 1.4044–1.4990 | 1 |
| Paused project Fleet | 7.1461 | 6.9387–7.4223 | 3 |
| Continuous project Fleet | 5.9711 | 5.8325–6.2947 | 1 |

The serial driver calls the fixture adapter directly, without Fleet persistence
or independent authority checks. Both Fleet drivers use the same test-only
terminal double and the same grant logic. The paused project driver stops between
missions to measure restart overhead. This does not exercise manual Fleet.
Repository setup is excluded. Both Fleet timings include test grant issuance,
validation and persistence. The sequential timing excludes those steps.
Driver starts cannot establish actual human actions or a speedup for real
software projects. Tokens, human interventions and approval counts are unknown.
Fault injection beyond the arithmetic defect is tested separately in the suite.

## Compatibility and provenance

[Baseline CI on 8a47f76](https://github.com/tphamz/claude-avengers-dev/actions/runs/52043125014)
ran the following suites before the qualification changes. Candidate checks
are tracked separately on the qualification PR.

| Platform | Python | Passed | Skipped |
| --- | --- | ---: | ---: |
| Ubuntu 24.04 | 3.9 | 629 | 4 |
| Ubuntu latest | 3.12 | 629 | 4 |
| macOS latest | 3.12 | 631 | 2 |
| Dedicated OpenSpec integration | CI environment | 52 | 0 |

At bd82893, temporary Claude Code and Codex profiles installed and removed
the local packages. Both packaged controlled.py scripts matched source and
printed help. Plugin validation passed with nonfatal metadata and context
warnings. No live profile was migrated.

The [redacted reference summary](evidence/reference-summary.json) has SHA-256
`8f96c88a85ec4d05b41a5a5a8afbe6c2fb494c047e066a49bf24552a8678ab34`.
This private observation cannot be independently reproduced from this repo.
One source was refused and excluded. The plan uses a curated request. A
separate read-only check verified five authenticated records with accepted
status and ancestor build commits. The planner itself kept reported work
gated. The summary discloses counts only.

## Evidence by acceptance criterion

| Criteria | Evidence | Remaining limits |
| --- | --- | --- |
| 1–2 Context and capabilities | Factory, inventory and standalone-copy tests. A private read-only reference assessment generated a profile from 12 selected sources. | One refused source was excluded. Detected tools alone do not establish permission or availability. |
| 3–5 Roadmap, eligibility and compilation | Roadmap tests and reference dry plan. Two reported completions remained gated. | No real project dispatch or automatic promotion. |
| 6 Three missions under one grant | Controlled test double verifies all three real Git candidates under a single fixture grant. | Requires a genuine operator trial with separate evidence. |
| 7–8 Review and repair | Exact-commit Fleet tests and repeated fixture review, repair and recheck. | Deterministic reviewer in measured runs. Live builds alone cannot qualify autonomous independent review. |
| 9–11 Recovery and uncertain effects | Simulation interruption, controlled recovery and fake service tests cover retained work, lost acknowledgements and bounded reconciliation. | Uncertain in-flight nodes require inspection. No external service guarantee. |
| 12–13 Policy and limits | Negative grant, revocation, exhaustion, watchdog and provider denial tests. | Same-user file access and hostile workers remain outside containment. |
| 14–15 Reporting and compatibility | Signed state, simulation reports, manual Fleet, legacy, factory, native workflow and workstation tests. | No production migration or live plugin replacement. |
| 16 Human involvement | Three controller starts versus one in the paired fixture. | Measure real manual approvals versus project authorization under identical acceptance requirements. |

## Provider and security evidence

The one-file smoke builds used disposable worktrees with subscription logins
reported by Codex 0.180.0-alpha.5.1 and Claude Code 2.1.358. Codex
passed at candidate 40fe707 under the original checker. Claude's initial
attempt hit a denied Python command and Fleet stopped. The revised smoke
tool offers Write and Edit with a single-file permission rule and checks exact
committed bytes before running them with isolated Python. Claude passed at
candidate f35915d before strict MCP filtering was added.
The wrapper now restricts built-in tools and ignores additional MCP configs.
User settings remain active to preserve denial rules. Hooks, plugins,
built-in MCP servers, broader permissions and authentication helpers can
still apply. Neither the allow rule nor the content check confines a worker
or proves the billing source. Use a trusted, reviewed profile. Neither CLI
has been rerun live against the final wrapper. Candidate objects were temporary. These are observations,
not reproducible Git refs or cost measurements. Repeating live trials needs
separate quota authorization. The offline regression uses a fake CLI.

The trusted local supervisor controls both the terminal and state keys.
An authenticated record cannot by itself prove a distinct human identity.
A worktree does not isolate credentials, network, hooks, filesystem or other
processes. A worker must not be able to read signing keys or alter policy.
Validate that separation and denied operations in an isolated deployment
before enabling delegated live execution. A timeout cannot prove absence of
external effects. No real provisioner or provider-specific cleanup is included.
