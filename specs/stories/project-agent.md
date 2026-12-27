# Avengers Dev 3.0 · Project Agent Engineering

**Alpha decision · [issue #23](https://github.com/tphamz/claude-avengers-dev/issues/23).** Build a read-only instruction audit and a gated dry planner. Record supervision preferences without changing effective authority. The factory generates a private advisory profile. No automatic edits, previews, model-based classification or grant creation in alpha.

## Evidence and constraints

Audit baseline f23bf8f includes PRs 21 and 22. This design is additive. Keep installed plugins and existing configurations unchanged.

| Area | Evidence in this baseline | Consequence |
|---|---|---|
| Packages | README, .claude-plugin manifests, .agents/plugins/marketplace.json and plugins/codex/plugin.json at plugin version 1.2.0. Claude loads root skills, five agents and IronMan persona. Codex gets Tony, Captain and mission skills under plugins/codex. | Product names 2.0/3.0 are not package versions. Add one wrapper per package and one implementation shipped inside the Codex subtree. No assumption of Claude hooks in Codex. |
| Engineering | agents/*.md declare differing tool sets. equip-gadget/goggles/lens/scheme/toolbelt and personas supply instructions. scripts/session-start.sh and compact-resume.sh provide reminders. | Reuse roles and workflows. Equipment labels and prompts cannot enforce capabilities. No generic MCP or environment attestation exists. |
| Native workflows | skills/sdd/scripts/sdd-openspec.py drives OpenSpec, skills/bmad/scripts/bmad-kb.py handles knowledge, references define relays. workstation.py resolves spec targets and grants. | Keep native plan, test-first, archive and acceptance rules. BMAD sprint status and SDD task/test files need one writer. Export approved frozen packages only. Never infer external read permission from a workstation link. |
| Manual gate | docs/HYBRID-HARNESS.md and harness.py implement explicit candidate, Codex review, checks and acceptance. | Retain the sequential route. Manual relay differs from automated Fleet provider invocation. |
| Graph | docs/FLEET.md, planner.compile_plan and fleet.normalize validate explicit units, generate build/review/check and integration, choose workflow by width and route roles. ready_tasks and schedule account for slots, worktrees and shared resources. | Reuse for all mission execution. No objective selector or precreation of worktrees. Auto width measures independence, not economic benefit. |
| Verification | fleet.py pins anchor, start and review bases, binds review policy into digest, inventories the full diff, triages attribution and local changed lines. finish bounds repair. | Keep escalation on upstream/unknown, ambiguous or binary findings. Test exit repair is opt-in. A supplied inventory cannot prove reviewer comprehension. Checks run arbitrary code. |
| Durability | harness.locked/save/load_state use flock, atomic replace and HMAC. Fleet saves writer steps and observations, supports pause, operator recovery, verified then accepted. | Existing locks and evidence are mission-scoped. Recovery cannot establish external success. Same-user keys are no defense against arbitrary same-user code. No budget ledger or project authority. |
| Validation | tests/test_fleet*, test_hybrid_harness, test_workstation, test_session_scope, test_sdd_openspec, test_bmad_kb, test_script_smoke and related suites. Both CLI binaries located. | Local tests and installed commands do not establish current authenticated permissions, billing, live overlap or native parallel parity. |

### Reference assessment

The [article mirror](https://nitter.cf/Rel1vs337/article/2131402716123406647) rendered sections 1–8. The [original X post](https://x.com/rel1vs337/status/2131402716123406647) was inaccessible, so provenance and exact fidelity remain unverified.

| Mirror guidance, paraphrased | Fleet today | Our extension and observable result |
|---|---|---|
| §§1–3 distinguish execution environment, iteration and routing. Define a checkable deliverable and retain concise context. | Explicit argv and acceptance, per-task context. | Hash source references and test the delivered artifact. A changed contract blocks reuse. |
| §§4–6 use evidence to route failures, stop repetition and join independent outputs. | Bounded local fixes, checked dependencies, integration. | Record failure fingerprints and invalidate only descendants. Count repeated errors and preserved siblings. |
| §7 check saved inputs and resolve uncertain remote effects before resuming. | Local Git observations. | Durable intent plus authoritative lookup. Simulate lost replies and count duplicate effects. |
| §8 replay comparable cases, retaining observed costs and regressions. | Regression tests. | Paired trials with intervention counts and unknown usage explicitly reported. |

Project authorization, the factory, specialist templates and the two-level roadmap are our design choices. The mirror supplies no validation for this implementation.

## Architecture and specification dependencies

Product owner → factory proposal → approved objective set → project loop → policy check → planner → Fleet → evidence reconciliation → project ledger → next eligible objective. Check policy again on the normalized graph and before dispatch. Keep one active mission per project initially. Only Fleet schedules tasks. No daemon, new agent hierarchy, native workflow rewrite, dashboard dependency or adaptive self-editing.

| Spec | Prerequisites | Delivery and exit |
|---|---|---|
| A1 inventory | none | Provenance and capability inventory, adversarial path tests |
| A2 roadmap | A1 reviewed and checked | Require the audit before ranking or compiling any proposal |
| A3 factory | A1 + A2 integrated and accepted | Portable skill wrappers and private agent bundle under a separate approval |
| B1 continuity | A3 | Project lock, durable ledger, replay and stale evidence propagation |
| B2 progression | B1 | Three simulated missions, routing, pause and reports |
| B3 evaluation | A3 | Fixed benchmark cases, baseline traces and metrics |
| R1 authority | B1 + B2 | Separate operator grant, Fleet admission extension, deny tests |
| R2 reconciliation | B1 | Fake service and crash matrix |
| R3 controlled execution | R1 + R2 + B3 | One grant, three verified missions, negative policy and resource tests |
| V release decision | R3 | Independent security review, provider tests, migrations, repeated trials and evidence |


### Alpha contract · revision 2

This replaces the original parser repair and migration preview requirements. [Issue #23](https://github.com/tphamz/claude-avengers-dev/issues/23) records the review. Use Python standard library, no model calls by the feature, no network, no project writes or execution of discovered code. Use synthetic fixtures and this checkout’s public instruction files only. Keep Fleet graph version 2 and the current manual approval, independent review and acceptance rules. Use explicit schema versions. Do not reinterpret a legacy result as proof of audit coverage.

#### A1 · Read-only audit

* A1 — inventory.assess(root, sources) takes a Path and list of objects with unique id, kind and relative path. Kinds are product, architecture, spec, decision, state, budget, workflow, test, source. Return {version, sources: {id: {kind,path,sha256}}, capabilities: [], issues: []}. Issues are blocking strings. Only explicitly selected bounded regular UTF-8 inputs, max 64 files, 256 KiB each, 2 MiB total. Reject traversal, symlinks, devices, hidden credentials, keys, unsupported types and malformed input before exposure. No recursive scan, raw contents in reports, repository code execution or network. For alpha, decline external roots pending explicit grant support. Recognize stack, workflow and test markers from safe names. Capability records use name, status and evidence. Distinguish declared, located, validated and unavailable. Path lookup alone means located. No probing arbitrary executables, reading secrets or assuming MCP access.

Retain the existing assess and audit entry points. Add a separate coverage checker in audit_check.py that does not trust a producer's coverage flag or call the classifier. Share hardened reading primitives. Publish the checker signature and report shape in module docstrings for A2. Preserve existing data consumers where safe. The audit must bind requested mode, exact source IDs, kinds, relative paths and whole-file hashes to one consistent snapshot. No raw text in output.

1. Give each declared source an explicit status, including missing, refused and skipped after failure. Reject malformed manifests safely. Detect undeclared root AGENTS.md, CLAUDE.md and immediate .claude/rules/*.md by bounded metadata inspection only. Report unreadable directories, overflow and unresolved instruction imports as coverage gaps. Recognize at least standalone Claude-style @path and @./path imports. Never follow imports or grant access. Avoid scanning unrelated directories.
2. Account for every admitted byte using one segment per physical line with 1-based line number and half-open raw byte offsets including terminators. Handle CRLF, LF, bare CR, missing final newline, UTF-8 BOM, multibyte and empty inputs. Keep existing unsafe separator refusals. Empty files have zero segments. Independently re-read and check current source identity, hashes, exact line boundaries and blank labels. Reject gaps, overlaps, duplicated entries, invalid bounds and stale or mismatched inputs.
3. Keep existing labels as hints only. Unmatched nonblank lines must appear as unclassified. Blank must be mechanically verifiable. Preserve context uncertainty. No safe-to-edit label, permission inference or edits. Report structural completeness separately from label counts. No claim of complete recognition. A novel phrase explicitly preserved as unclassified is acceptable. A dropped line or a misleading claim of authority is blocking.
4. Reports are private. Use source IDs, positions, fixed reason codes and counts. No excerpts, per-line hashes, secret values or raw exception text. Bind path and kind via private inventory metadata. Give unknown files a safe identifier. Test unique markers in both admitted and rejected content. Keep all credential refusals. Distinguish ordinary prose about a PASS verdict from sensitive assignments without allowing arbitrary PASS fields.
5. Test all 12 public instruction files individually for readability (root AGENTS.md and CLAUDE.md, personas/ironman.md, five agents and four .claude/rules files). Separate readability from coverage. A partial selection can still have gaps. Test four selected files with a bad input at each position. Include controls for each known filename, import, unsafe link, budget and privacy limit.
6. Cover the #23 examples (refund introduction, trailing payment qualifier, missed directives, ordinary sibling) and varied Markdown including curly quotes, emphasis, wrapping, nesting, tables, blockquotes, fences, comments and imports. Reviewers independently probe ten additional synthetic cases against the invariants. Keep existing recognized cases, with conservative unresolved classifications permitted for ambiguity. Do not demand an unlimited vocabulary.

#### A2 · Planner gate

* A2 — roadmap.plan(request, inventory, audit, *, root) receives {version, id, sources, objectives, supervision}. Each objective has id, title, requires (IDs), priority (higher first), inputs (source ID to expected SHA-256), acceptance (strings), status (pending, blocked or reported), and package (complete planner input for this objective). Return {version, eligible, blocked, selected, graph, issues, supervision}. Eligible is ordered IDs with lexical tie break. Blocked maps IDs to reasons. Null selected and graph if none. Validate strict types, unique IDs, missing dependencies, cycles, missing criteria, digest drift, conflicting revisions and inventory issues. Refuse unresolved conflicts. Treat reported completion as pending verification and block its descendants. Alpha never certifies historical work. Blocked siblings leave unrelated work eligible. Compile only the first eligible package via compile_plan. Require matching ID, objective title and acceptance. Treat graph and argv as untrusted proposals. No execution. Reject unknown fields, including injected authority. Do not infer semantic agreement from hashes.

Require the audit and local root for fresh verification. Missing argument must fail closed. An explicit absent audit or incomplete evidence returns no eligible IDs, selected objective or graph and a blocking issue. Malformed schemas may raise ValueError. Never accept an unchecked client boolean as proof. Run A1's checker before compilation. Compare the exact declared source set to both inventory and audit, including sources no objective uses. Detect additions of known instruction files after audit. Bind mode, metadata and digests to current files. Missing, rejected, skipped, duplicate, changed, omitted or extra sources and unverified imports block globally. No graph on mismatch, even for a disjoint objective.

For complete coverage, report requested_mode, requested_checkpoints, effective_mode, checkpoints and execution_authorized under supervision. Input supervision is {mode, milestones}. Validate the three mode names and unique known milestones. Require nonempty milestones for milestone mode. Preserve requested checkpoint semantics (all, named, none respectively). Effective mode always remains human-in-the-loop for alpha, all objectives are checkpoints and execution_authorized is false. A missing preference blocks selection. Conflicts, protected, unresolved and unclassified clauses must be visible with source and line references as project-wide restrictions. Complete coverage permits a clearly marked manual dry plan only. No technical plan overrides a stricter rule. Never turn preference into authority, even on blank input.

Use real temporary sources and genuine A1 outputs in planner tests. Update obsolete tests for changed signatures, requested versus effective checkpoints, and global absence of declared sources. Preserve the previous negative cases. Distinguish a missing declared source (global) from stale objective pins or missing objective inputs after complete audit (local). Keep the three earlier defensive tests effective. Assert no compilation on coverage failures, test all modes and include a positive manual control, state drift, forged flags and an unrelated objective. No changes to A1 by A2. Escalate defects in dependencies.

#### A3 · Factory (separate implementation)

* A3 — project.py assess ROOT REQUEST and plan ROOT REQUEST print JSON only. init ROOT REQUEST OUTPUT creates a fresh private directory outside assessed roots, never follows links or overwrites state. Invalid requests exit nonzero with actionable errors. Emit AGENT.md (identity from project id, responsibilities, objectives, specialist selection, checks, limits, escalation and recovery), inventory.json (context map and capabilities), roadmap.json (request references and evaluated plan). Link documents by ID. No policy or approval output. Both skill wrappers describe collecting requirements from explicitly selected sources, summarizing outstanding work, surfacing contradictions for human resolution and reviewing the structured request. Claude uses /avengers-dev:avengers-project from plugin root, Codex invokes the installed avengers-project skill relative to its own scripts. Test both layouts including a copied standalone Codex subtree. For an empty project report missing inputs without inventing work. Reassessment is deterministic on unchanged paths and environment.

Ask for a supervision preference on initialization. Record an explicit owner mode for noninteractive use. Never default to autonomous. Display requested versus effective mode and audit limitations. No migration proposal with replacement text, diff, preview, application or live policy changes. Future migration requires separate design, operator authorization and validation.

### Executable mission · alpha-audit-gate

[Historical A1/A2 plan template](project-agent.plan.json) illustrates the dependency order. It is not a grant. Replace all path placeholders and set the actual trusted base and reviewed starts before proposing a new mission.

A1 build → independent review → direct tests → A2 build with verified A1 merged by Fleet → independent review → direct tests → integration → review → full suite. Keep the independent integration worktree even though concurrency is one. Threat Ultron due to untrusted inputs and supervision decisions. Tony plans, Codex Thor builds, fresh Claude Captain reviews. Each review covers the complete candidate from the trusted base. Check previous findings explicitly before accepting. Fleet finding reconciliation remains a separate design topic.

Limit one active slot, two builder attempts per unit, 1,200 seconds per step. No automatic check repair. Estimate two builds and three reviews if clean, at most four builds and five reviews in ordinary repairs. Subscription only, no incremental spend. Stop on unknown billing or permission denial. Only runner commits of listed files and local Fleet integration. No publishing, installation, protected integration, project edits outside the approved writer trees or real-project runs.

## Later milestones — design only

### Project loop and authority

B1 stores immutable source revisions, requirement IDs, contract hashes and approved graph references separately from mutable attempts. Keep private operator-owned state outside every writer checkout. Reuse atomic save, locking and authentication primitives with a distinct project namespace. Bind repository identity, canonical paths, pinned commit, graph/review schema, candidate and evidence hashes. Increment generation on each transition. Include attempt, branch, roles, start/end, reserved and consumed resources, outstanding operations, next action and acceptance status. Retain Fleet records by reference. Reports are derived views and never authoritative.

B2 acquires the project lock before reconciliation. Validate authorization and current inputs, invalidate stale descendants, then rank ready work by priority and ID. Prefer one builder for a linear change. Add temporary expertise only when an approved skill, tool and independent objective justify its cost. Generate a bounded plan, normalize, validate again, reserve capacity and durably record dispatch intent before calling Fleet. Reopen an existing mission by ID after interruption. Verify exact commits, review, checks and required artifacts independently of narrative summaries. Save and report after each transition. Re-evaluate authorization before selecting another objective. Stop at exhaustion, uncertainty, pause, completion or required human decision. No progress while the process is stopped. Block independent branches only for shared risk or global limits.

R1 adds an explicit project grant verifier to Fleet admission. Keep default approve and accept unchanged. An operator outside worker control approves an expiring, revocable grant covering repository, trusted ancestry, objective and immutable test digests, activity/path allowlists, provider and role mapping, executable identities and argument templates, limits and milestone gates. Start with precommitted exact mission templates and only narrowly defined substitutions. Record grant ID, graph digest and single-use sequence in a distinct project-authorized event. No synthetic operator approval. Recheck before each consequential action, repair, resume and evidence promotion. Technical verification can release authorized downstream work, never human acceptance.

Require an isolated supervisor, inaccessible signing authority, restricted filesystem, network and credential access for real delegated execution. Worktrees, HMAC and commit_paths alone cannot constrain arbitrary shell commands, hooks or test code. Gate untrusted checks in isolated environments and verify immutable acceptance assets independently. Reject unknown tools, redirected history, dirty paths, stale bases, changed tests, ambiguous auth, publication, deployment, dependency installation, external spend and protected integration by default. Until containment is validated, limit delegated mode to fixtures.

Reserve worst-case calls, elapsed time, slots, retries, missions, spend and external actions before admission. Enforce a supervisor deadline independent of Fleet step timeouts. Persist reservations across crashes, release only after reconciliation. Report unavailable tokens, subscription quota or costs as unknown. Stop when a required bound cannot be proven. Pause drains admitted work under current Fleet semantics, prohibits new admissions and resumes only after validation.

### Recovery decisions

| Observable evidence | Owner and maximum action | Stop |
|---|---|---|
| Attributed defect on owned changed lines | Thor, one fresh candidate under alpha limits with new review and checks | Repeat, upstream or unclear attribution |
| Missing coverage or nonzero test | Hulk diagnoses against unchanged criteria, zero automatic retries initially | Test changes require review |
| Disproved technical assumption, incompatible design, conflicting spec | BlackWidow, Tony or Vision respectively, one analysis each, no writes | Owner revises contract |
| Security finding or unauthorized activity | Captain, freeze and preserve evidence | Operator decision |
| Confirmed transient provider rejection before any effects | Manager, one later policy-bounded retry only after proof of no dispatch | Uncertain outcome or recurrence |
| Missing tool or input | Manager blocks affected dependency closure, zero retries until restored | Unavailable required dependency |
| Merge conflict or changed writer HEAD | IronMan coordinates operator recovery using saved merge steps | No automatic merge repair |
| Ambiguous product outcome, missing budget or expiry | Product owner, no retries | New decision or grant |
| Unknown external result | Reconciler, bounded read-only lookup | No reliable result means no replay |

Preserve successful siblings when input and contract fingerprints still match. A changed upstream contract invalidates descendant evidence transitively. Recompile affected units against verified starts and repeat mandatory gates. Do not mutate approved graphs, blindly retry interrupted nodes or transfer a PASS to a different commit.

R2 persists operation ID, idempotency key, request digest and intent before submission. Record remote ID when known. Lookup by authoritative key after a lost response. Matching result resumes, conflicting or indeterminate results stop, confirmed absence permits a policy-checked bounded retry only under safe provider semantics. Simulate lost acknowledgement, eventual visibility, duplicate dispatch, restart and cleanup failure with a local fake. Require one observed effect in the deduplicating fixture. No general exactly-once promise or GPU adapter.

### Evidence, fixtures and release

Render Markdown and JSON from the same snapshot. Include eligible, blocked and active work, agents, commits, checks, findings, artifacts, retries, operation IDs, consumption, remaining limits, next decision and source revisions. Distinguish planned, running, implemented, verified, simulated, blocked, awaiting acceptance and accepted. Keep simulation as a separate provenance flag. Dashboard publication stays disabled.

* A — disposable Git repositories with two independent objectives and a dependent third. For release, one real test-operator grant must cover at least three Fleet missions. Inject an owned defect, require a fresh review and verify integrated outputs. Demonstrate fewer routine approval prompts with identical product gates.
* B — malformed, conflicting and injected inputs, permission expansion, changed acceptance tests, invalid ancestry, dirty worktrees, stale records, duplicate managers, expired grants and exhausted resources must fail closed. Inject review rejection, provider error, conflict and crashes before and after each durable boundary. Assert no duplicate effects, no lost valid siblings, no stale promotions and safe pause/resume.
* C — Read-only reference project. Reconcile planning records against authenticated evidence and ancestry. Preserve partial work, distinguish simulations from real milestones and respect spending and infrastructure boundaries. Keep private data outside this repository.
* Run python3 -m unittest discover -s tests -v at integration. Baseline f23bf8f ran 544 in 179.182 seconds, 542 passed, two skipped (filesystem filename support and optional real OpenSpec). Repeat in supported environments. Test standalone packaging, both provider permission denials, manual Fleet lifecycle, old signed state read/recovery, untouched SDD/BMAD and workstation setup, startup and compaction. No live smoke claims from offline runs.
* B3 compares sequential single-agent, existing manually approved Fleet and project-managed Fleet from identical clean snapshots, requirements, fixtures, injected failures and acceptance suites. Run five paired mock trials per case with rotated order. Save raw outcomes and medians/ranges. Count verified tasks and milestones over totals, actual decisions versus redundant approvals, elapsed time, per-provider calls, tokens and costs where known, confirmed defects, adjudicated false positives, repeated failure fingerprints, successful recoveries over attempts, duplicate effects, lost verified work, dependency violations and unauthorized actions. Keep simulated prompts separate from observed human intervention. Hold reviewer/check requirements constant and report extra review overhead. Live trials require new authorization and separate reporting for quota, caching and model variation.
* Release requires all 16 requested outcomes with commit-bound records. A1–A3 cover discovery through graph compilation (1–5), R3 and fixture A cover progression, review and repair (6–8), B1/R2 and B cover preservation, recovery and reconciliation (9–11), R1/R3 cover denial and exhaustion (12–13), reports and compatibility runs cover 14–15, paired evidence covers 16. No release on weaker verification or any unauthorized action.

Opt-in only. Readers reject unknown schemas. Future migrations operate on copies with preflight, explicit consent and retained prior data. Test refusal and rollback against old projects. Uninstall disables the new wrapper without deleting project records. No in-place rewriting of old Fleet approvals.

Planning estimate for one engineer including tests and review fixes: alpha 3–5 days, beta 5–8, RC 8–15, release qualification 3–6. Uncertainty is highest for OS isolation and authenticated adapters. Re-estimate after alpha from actual time and usage. Defer provider-specific reconciliation, external publishing and adaptive improvements.


**Approval boundary.** The historical Fleet graph was limited to A1/A2 and integration. A3 was implemented separately. No alpha artifact confers execution authority or changes a previous approval.

## Beta implementation scope · offline simulation

B1 → B2 → B3. Use the existing project request and the actual Fleet compiler and
resource admission function. Replay only synthetic outcomes. Keep the manual
alpha plan interface unchanged. No real writer, reviewer, check, operation,
authorization or acceptance is created by this loop.

* B1 — Store private, versioned simulation state outside the project with the
  harness lock, atomic replacement and state authentication. Save intent before
  producing a receipt. Reconcile only a matching recorded receipt after restart.
  An interrupted intent without a receipt requires explicit fixture abandonment.
  Test concurrent access, invalid authentication, interrupted transitions,
  changed inputs and preservation of unrelated results.
* B2 — Bound each invocation. Reassess inputs and dependency fingerprints
  before selecting work. Model review, test, provider and integration failures.
  Stop or isolate failures and never advance a dependent on unverified output.
  Include pause, status, recovery, JSON and Markdown. Test two independent
  objectives and a dependent join under one simulation, with no command execution.
* B3 — Replay matched local fixtures for traditional, manual graph and project
  progression. Record observed trace counts separately from modeled decisions.
  Do not infer provider savings or real approvals from simulated events.

No grant verifier, autonomous execution, production effect or authenticated
benchmark is in this milestone. Keep all such work behind the RC gates.

## RC implementation boundary

R1 and R2 are independent prerequisites for R3. Use a fresh, fixed arithmetic
fixture only. The supervisor creates its own repository and three isolated
branches. Freeze exact Fleet states, check implementations, tool identities,
routes and resource reservations before a separate terminal decision. Keep
project authorization distinct from manual Fleet approval and product acceptance.
Deny redirected history, changed inputs, unrecognized templates and stale
evidence. Serialize through Fleet's host lock. No arbitrary project or process
adapter is eligible. Exercise a failed review and repair, then a dependent join.
Use only local stand-ins for provider roles. R2 uses a separate fake service
with keyed authoritative lookup. Test interruption and uncertainty before
promotion. Live isolation and authenticated provider trials remain release gates.
