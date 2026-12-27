# Provider independence

**This page describes a target. No milestone below is implemented yet.** The
maintainer made provider independence a requirement on 2026-12-27.

Avengers Dev must run fully in three modes: Claude-only, Codex-only and hybrid.
Hybrid adds review by a second provider. It must never be required. Existing
Claude Code behaviour and every approval, verification, security and resource
gate stay.

## Requirement

1. Claude-only and Codex-only each complete the whole lifecycle with the other
   client not installed. Hybrid uses both.
2. Hybrid is a choice. Choosing it guarantees a different provider as reviewer.
3. There is one source for each rule, procedure and template.
4. No mode weakens a gate. If a provider cannot enforce something, the matrix
   records the gap and the workflow stops.

## What is true today

Checked at commit `2c540f83`.

- **Shipped to both:** Fleet graphs, the planner, resource limits, and the project
  factory and supervision.
- **Provider-neutral, but not in the Codex package yet:** `sdd-openspec.py`, most of
  `bmad-kb.py` and `workstation.py`, and the equipment texts. `bmad-kb.py` and
  `workstation.py` also write a `.claude/rules` file.
- **Claude-only:** the SDD and BMAD relays, the feature and bug-fix schemes, the
  full role definitions, the `equip-*` skills and the session hooks.
- **Needs both providers:** the project loop. The single-mission harness always
  reviews with Codex and hands building to Claude.
- **Hybrid does not guarantee a second model.** Fleet accepts hybrid with Claude
  as both builder and reviewer.
- **Fleet does not load the roles.** Its role prompt is one line and never reads
  the role files. It accepts any equipment name, including ones that do not exist.
- **Policy is copied.** Verdict rules differ by workflow, and the three-round cap
  is written in more than a dozen places.

## Target architecture

| Layer | Owns | Must not contain |
|---|---|---|
| **Core** | Neutral role text, SDD/BMAD and build procedures, verdict and cycle policy, equipment, workflow selection, Fleet, resources, supervision, workstation, state formats | Provider names outside one registry, provider tool calls, `.claude/` paths |
| **Adapters** (Claude, Codex) | Six operations: find the plugin root, load context, dispatch a role, run a step, stop and ask the owner, enforce role permissions. Also provider-specific fragments of role text | Methodology, verdict rules, limits |
| **Entry points** | Skill and command files that load the core through an adapter | Copies of core text |

- **One physical copy.** Codex installs only `plugins/codex`. Claude installs the
  whole repository. The core stays inside `plugins/codex`, where Fleet already is,
  and Claude keeps reading it by path. New shared text goes in
  `plugins/codex/core/`. M3 first confirms that a Codex install keeps such a folder.
- **Generate only when a platform cannot reference.** Claude agent files must hold
  their full text, so they are generated from core text plus Claude fragments and
  checked in CI. `personas/ironman.md` and `ironman-delegation.md` keep their
  paths, because installed projects import them.
- **Evidence states independence:** the builder provider, the reviewer provider,
  and `cross-provider` or `same-provider`. A same-provider PASS is valid and
  labelled.
- **Verdict differences are preserved.** One table holds one row per workflow.
  Changing a row is a separate maintainer decision.
- **Gates.** Fleet approval and acceptance stay terminal actions by the operator.
  SDD and BMAD gates are conversational: a record shows that a decision was
  entered, not who entered it. Plan mode, tool lists and hooks are enforced by the
  Claude Code client. The Codex adapter must provide an equivalent, or the
  workflow stops.

## Capability matrix

| Status | Meaning |
|---|---|
| `tested` | The named automated test covers this mode. Agents are fake or stubbed, so it says nothing about a live client |
| `available` | Works by design in this mode, but no automated test covers the whole capability in this mode |
| `partial` | Only part of it works in this mode. The cell names the milestone that closes the gap |
| `missing` | Does not work in this mode. The cell names the milestone that adds it |

Live evidence is separate. It lists only what [the evidence files](evidence/) and
the [release gate report](V3-GATES.md) support.

| Capability | Claude-only | Codex-only | Hybrid | Live evidence |
|---|---|---|---|---|
| Fleet graph run | `available` | `available` | `tested`: `test_fleet.FleetTests.test_parallel_worktrees_and_real_integration` | No graph run with a live client. A smoke driver ran one single-file build by Claude and one single-file repair by Codex ([record](evidence/gates.json)). An operator-granted lab ran three missions with local workers ([report](V3-GATES.md#real-grant-and-comparison)) |
| Fleet review adapter | `tested`: `test_fleet.FleetTests.test_both_adapters_request_attributed_findings` | `tested`: `test_fleet.FleetTests.test_both_adapters_request_attributed_findings` | `tested`: `test_fleet.FleetTests.test_tab_and_newline_file_names_round_trip` | none |
| Fleet squad and routing | `available` | `available` | `tested`: `test_fleet.FleetTests.test_mode_routing_and_manual_squad` | none |
| Fleet resource limits | `available` | `available` | `tested`: `test_fleet.FleetTests.test_exclusive_resource_and_nonblocking_work` | none |
| Single-mission harness | `missing` (M1) | `partial` (M1) | `tested`: `test_hybrid_harness.GateTest.test_happy_path_requires_explicit_acceptance` | none |
| Project planning and supervision | `tested`: `test_project_factory.FactoryTests.test_provider_layouts_and_privacy`, `test_project_factory.FactoryTests.test_generated_profile_matches_policy` | `tested`: `test_project_factory.FactoryTests.test_provider_layouts_and_privacy`, `test_project_factory.FactoryTests.test_generated_profile_matches_policy` | `available` | One redacted local assessment, mode not recorded ([record](evidence/reference-summary.json)) |
| Project loop (notes only) | `missing` (M2) | `missing` (M2) | `tested`: `test_project_loop.ProjectLoop.test_two_generated_missions_from_one_decision` | none |
| SDD | `available` | `missing` (M5) | `partial` (M5) | none |
| BMAD | `available` | `missing` (M8) | `partial` (M8) | none |
| Feature and bug-fix flow | `available` | `missing` (M4) | `partial` (M4) | none |
| Equipment | `available` | `missing` (M4) | `partial` (M4) | none |
| MD workstation | `tested`: `test_workstation.SetTests.test_symlink_settings_registry_and_exclude` | `missing` (M5) | `partial` (M5) | none |
| Workflow selection across methods | `partial` (M6) | `partial` (M6) | `partial` (M6) | none |
| Checkpoint and resume | `available` | `missing` (M6) | `partial` (M6) | none |
| Session start and project context | `available` | `missing` (M6) | `partial` (M6) | none |

Hybrid is `partial` where only the Claude side works. Reasons and limits:

- **Fleet graph run:** the hybrid test runs two builds and an integration. Tests in
  the single modes run one build with its review and check, not a full graph.
- **Fleet review adapter:** the hybrid test covers Codex as reviewer, which is the
  default. Claude as reviewer in hybrid has no test.
  Unlike the single-mode test, it only returns a PASS and does not check the findings
  schema.
- **Fleet squad and routing:** the test checks the reviewer's provider in all three
  modes. It checks that a squad cannot omit the reviewer only in hybrid.
- **Fleet resource limits:** the test checks which tasks are admitted, in hybrid only.
- **Single-mission harness:** the reviewer is always Codex. The test stubs the
  review and commits the candidate itself.
- **Project planning:** both entry points use the same script in `plugins/codex`.
  The first test runs it there and from a standalone copy. The second, which covers
  supervision, runs it only there.
- **SDD and BMAD:** only their scripts have tests. The relays are instructions that
  Claude follows.
- **Equipment:** Fleet passes the name only, not the text.
- **MD workstation:** the script is outside the Codex package. The test covers
  first-time setup.
- **Workflow selection:** in every mode, Fleet's `auto` only chooses a linear or
  parallel graph. Claude also has written guidance on choosing an SDD or BMAD track,
  and its SDD full track hands off to BMAD. No function proposes a method.
- **Checkpoint and resume:** these are Claude skills only.
- **Session start:** the session hooks and the generated project rules are for Claude
  only. Tests cover what the hook scripts print, not whether the client loads the
  project rules.

`tests/test_provider_independence.py` checks the shape of this table and that each
named test exists. It cannot check that a test proves the claim. Reviewers must.

## What the terms cover

"Loop engineering" means the bounded review and repair loops in Fleet, SDD, BMAD
and the build flow. The project loop is project supervision and produces notes
only. **Extending it to executable code is outside these milestones and needs its
own decision.**

M7 means sending approved SDD tasks to Fleet. It does not cover BMAD stories or
the project loop.

## Milestones

Every milestone also requires: existing tests pass unchanged unless its plan names
the test and the reason, no gate is removed, an independent review has passed, and
any changed Claude skill has a CLEAN debug session.

| # | Milestone | Needs | Acceptance criteria |
|---|---|---|---|
| **M1** | Fleet and single-mission harness in every mode | none | Two builds, reviews, checks and integration pass in each mode with fake clients. In single-provider modes a call to the other client fails the test. Hybrid refuses the same provider as builder and reviewer. The harness accepts either provider in either role. Provider names and limits live in one registry. Evidence records independence. One operator-run live graph per mode |
| **M2** | Project loop (notes only) in every mode | M1 | The grant names the chosen providers and pins only those clients. Runs with the other client absent. Changing provider after the grant is refused. Existing hybrid tests unchanged |
| **M3** | One source for roles and policy | none | Generated Claude agent files are byte-identical to today's at extraction. A hand edit fails CI. The round cap and verdict table each have one definition that other files link to or are generated from. The design criteria named in #12 have one source. A test fails when Captain, Thor or a toolbelt drops a criterion, narrows its scope or loses one of its carve-out qualifiers. This closes #12 |
| **M4** | Shared roles, equipment and the everyday build flow | M1, M3 | Role and equipment text reaches the prompt on both providers. Unknown equipment is refused. Feature and bug-fix flows run on Codex with plan review, owner approval, build, independent review and finding verification |
| **M5** | SDD on Codex, sequential | M4 | Both entry points load the same procedure files, and a second copy fails a test. A shared script owns phase transitions: it refuses Build without a recorded decision, and refuses a FAIL or open Critical without `override` and a reason. Quick and standard produce the same validated artifact set in each mode. A change started on one provider finishes on the other. The MD workstation can be set up, inspected and used for spec paths from a Codex package installed alone. Codex-only writes no `.claude/` file. One operator-run live change per single mode |
| **M6** | Workflow selection and session continuity | M5 | One function proposes quick, SDD, BMAD or Fleet with a reason. Same input gives the same answer in every mode. It starts nothing and never offers a workflow marked `missing`. A checkpoint from one provider resumes on the other. Project rules and shared context load at session start in each mode |
| **M7** | Approved SDD tasks to Fleet | M1, M5 | The compiled graph still needs normal Fleet approval. One writer updates `tasks.md`. A spec changed after compilation blocks the run. A failing run of the new tests is recorded before the implementation commit. An interrupted run leaves artifacts that match Git |
| **M8** | BMAD on Codex | M5 | First record whether the external `bmad-*` skills support Codex. If they do, the M5 criteria apply to all three tracks. If not, stop and bring options to the maintainer |
| **M9** | Qualification | all | Each single-provider mode completes the lifecycle on a synthetic project with the other client absent, and hybrid with both. Every matrix cell is `tested` and has live evidence. If M8 stops, M9 stays open until the maintainer changes the requirement |

M1 and M3 can run at the same time.
