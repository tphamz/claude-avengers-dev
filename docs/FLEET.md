# Avengers Dev 2.0 — graph and resource-aware fleet (experimental)

## Status

This additive prototype supplies one shared Python graph runtime, role routing for Claude-only / Codex-only / hybrid, a separate Codex package and a Claude entry skill. The existing mission gate remains available. Native BMAD, OpenSpec and equipment workflows are not replaced. Local Codex installation and script startup have been smoke-tested. Authenticated provider execution and the OpenSpec integration test still need verification before release. Use the runner under operator supervision.

## Architecture

- Tony Stark proposes a graph from approved requirements (no automatic prompt-to-graph generation in Python). Manual role/provider/equipment and threat choices are allowed. `normalize()` validates the graph, derives the required squad, selects traditional (single slot) vs graph (parallel) from topology when `workflow=auto`, and suggests a threat based on graph size. Risk, ambiguity, migrations and sensitive systems require human judgment and may require a higher profile. Threat names are advisory, not permissions. The operator approves the normalized graph and writer branch names and all initial worktree HEADs via a digest.
- The scheduler admits ready tasks continuously, subject to dependencies, total/provider/builder/reviewer slots, per-worktree isolation and named resource capacities. Checks and reviews take priority when a slot frees. No full-wave barrier. Read-only research can share an unchanged checkout. Running checks count toward total slots. One fleet runner per local user coordinates the shared machine with an advisory host lock; it does not control native sessions launched outside it.
- The role mapping is hybrid by default: Tony Stark and Captain on Codex; IronMan, BlackWidow, Hulk, Vision and Thor on Claude. Same-provider modes use the same graph. The CLI adapters start fresh sessions; these are explicit role prompts, not proof that every native agent, skill or equipment has been installed/loaded. Nested agents are prohibited by prompt, not by a provider-level enforcement hook. Claude headless default permission mode may deny edits or Git; stop and configure approved least privilege interactively, never bypass permissions. Codex read-only/workspace-write sandbox requests also depend on local configuration. Verify provider login/billing before any run; removing API-key environment variables is not proof of subscription-only billing.
- Build nodes require dedicated, clean, precreated `avengers/` Git branches/worktrees and actual new commits. Each has exactly one independent review and one executable check. Downstream nodes depend on the check, not the unverified build. A review FAIL sends findings back to the builder and requires a new commit (up to 3 attempts including the first). An approved candidate check can opt into `repair_on_failure: true` for actual nonzero test exits on a clean unchanged candidate; a repair invalidates the prior PASS and requires a fresh review and check, sharing the same bounded builder-attempt budget. By default failed tests escalate. Timeouts, dirty state, CLI errors and integration conflicts fail closed; unrelated work may continue. Integration conflict repair remains operator-led. Independent review receives the exact base/commit and acceptance criteria, not the builder's claims.
- Multiple builds require an explicit integration candidate covering all builds. Integration merges verified commit SHAs into a separate `avengers/` worktree, then requires its own review and executable check. No main merge or push. Final acceptance rechecks worktree cleanliness/HEAD for every task and requires human approval. Before a dependent build or integration starts, the runner merges the exact verified candidate commits from its transitive prerequisites into its isolated worktree. It checks ancestry again after the build; merge conflicts stop that task.
- State is persisted atomically before dispatch, with per-task attempts, logs, events, peak concurrency and commit evidence. `status` can read a snapshot during execution. An interrupted run is not automatically replayed; confirm child processes and external jobs stopped, then `recover` marks unfinished work blocked and preserves evidence for a newly approved graph. An operator may request `pause` from a separate terminal; no new tasks are admitted after the request is observed, active work drains, and `run` resumes the approved graph from `paused` without redispatching passed nodes. Status snapshots include pending task dependency, worktree, resource and capacity reasons. A hard interruption still requires `recover`; no distributed worker, forced cancellation, hot graph mutation, external job reconciliation or hardware telemetry yet. No autonomous agent factory or outer improvement loop.

## CLI permissions and live smoke tests

The runner invokes executables through `PATH`. Shell aliases and functions do not apply. To select a profile, put a trusted executable wrapper named `claude` or `codex` on the operator's PATH before starting the runner. Verify the account and permissions first. Claude uses default permissions for builds and plan mode for reviews. Missing permission to edit or inspect a diff can block a task. Claude diagnostics go to a separate `.stderr.log` beside the JSON output.

A sandbox may allow edits while denying writes to the linked worktree's Git index. For these builds, include `"commit_paths": ["src/api.py", "tests/test_api.py"]` in the build task or planner unit before approval. The provider edits files and signals completion with `READY_TO_COMMIT`. The runner checks the original branch and HEAD, rejects staged files, deletions, symlinks and unexpected visible changes, then commits only changed regular files on that list. File names are literal and relative to the worktree. Git hooks and filters execute under the operator's account. Use trusted repositories only. Without this option the provider must commit independently. A failed build never triggers an automatic permission change or fallback commit.

Run these separately from the source checkout with explicit authorization for provider usage. Each command uses a disposable repository and one real builder, checks the committed content and clean worktree, then removes the fixture. These tests do not exercise review or integration.

```bash
python3 tools/smoke-fleet-provider.py claude --allow-smoke-edit
python3 tools/smoke-fleet-provider.py codex
```

The optional Claude flag creates a temporary wrapper for this run only. It supplies `--allowedTools 'Edit(test_smoke.py)'` without granting shell access or changing saved settings. [Claude permission rules](https://code.claude.com/docs/en/permissions) use `Edit(path)` for file creation and edits. A path-specific `Write(path)` rule does not match. For a non-default login, set `CLAUDE_CONFIG_DIR` to the intended profile directory in the launching environment. For normal missions, configure exact file permissions separately. The runner's `commit_paths` list does not grant provider permissions.

## State integrity and interruption

The public digest identifies the proposal. Both runners also authenticate the full saved snapshot and its absolute path with HMAC-SHA256 using a local key in `~/.avengers-fleet-keys/state.key`. Keep that key private. Start a new mission for unsigned legacy files or if the key is lost. A copied or edited state file fails verification. This mechanism cannot prove human approval, prevent replay at the original path, protect external logs or defend against processes with the same account's key access.

Only fleet execution takes the host lock. Separate missions can prepare and approve while another runs. Ctrl-C stops new dispatch and drains active tasks like a pause. After a crash, reconcile unknown effects before using `recover`. A conflicting merge is aborted and the task fails. Prior successful merges remain on the dedicated branch for inspection.

### Writer checkpoints and recovery

For every build or integration attempt, the scheduler appends a record to
`tasks[task_id].writer_attempts` before dispatch. It keeps these records through
repairs. They belong to the authenticated state snapshot and leave the graph
and its approval digest unchanged.

| Field | Meaning |
| --- | --- |
| `attempt`, `branch` | One-based logical attempt number and approved writer branch |
| `expected_head` | Required HEAD before the first step, including the prior candidate on repair |
| `review_base` | Original review start for this chain, unchanged by merges and repairs |
| `dependencies` | Ordered, deduplicated commit SHAs from verified prerequisite checks |
| `merges` | Ordered completed steps. Each stores `dependency`, resulting `head` and `already_included` for a no-op |
| `post_merge_head` | Required builder start after all steps. Initially null when merges remain, otherwise `expected_head` |

The first attempt's post-merge start gives the baseline for cumulative builder
edits across repairs. Preserve the full review range separately. A merge
checkpoint alone never counts as a passed task.

Each dependency step retains its own timeout. The scheduler saves the result
before submitting the next step, keeping the same worktree, slots and resource
leases. A failed save stops further dispatch. Work already in flight can still
finish. Pause and Ctrl-C stop new admissions. **An admitted writer can still
start its builder during the drain.** The next review or repair waits for resume.

After an interruption, confirm all related processes and external jobs have
stopped before running `recover`. For each task interrupted in a writer worktree, inspect
`tasks[task_id].recovery`. The runner samples `head`, `parents`, `branch`,
`dirty` and `merge_in_progress` without cleaning or switching the checkout.
For a build or integration with attempt evidence, `checkpoint` is the last
saved merge HEAD or the original expected HEAD. For a review or check, it
is the target's completed candidate commit. Recovery records the observation
on the interrupted task and preserves the target's result. Inspect `branch_changed` independently of
`relation` (`unchanged`, `unverified-descendant`, `diverged` or `unknown`).
Missing legacy evidence or a failed inspection can leave fields absent.
Inspection failures include an `error`.

Git can move HEAD before the next snapshot reaches disk. An unverified
descendant could be a merge or builder output. An unchanged HEAD cannot rule
out other effects. Recovery blocks unfinished tasks and escalates the mission
without replay. Preserve the affected worktree for inspection. **Use a fresh
worktree at a trusted commit for a new graph.** This version still takes the
writer's current HEAD as the review base, so blindly reusing that checkout
can exclude unreviewed changes from the next review.

## Shared E2E resources

Default capacities: `e2e`, `docker`, `database`, `gpu`, `test-stack` = 1. The runner automatically adds a composite `test-stack` lease when any of `e2e`, `docker`, or `database` is requested, so differently labeled jobs cannot overlap on the shared stack by default. Change that capacity only for demonstrably independent infrastructure. Declare every resource a test command actually needs, e.g. `{"e2e":1,"docker":1,"database":1}`. The scheduler reserves all requested resources together and frees them after the command returns. Other teams may implement/review while waiting; no waiting worker holds an agent slot. Prefer a pre-existing reusable development-only Compose database and one exclusive integration stack. The operator supplies a trusted argv wrapper which deploys the exact worktree commit, checks readiness, resets isolated test data, runs relevant E2E checks, and cleans up on success/failure; there is no generic Compose provisioning or database reset implementation. Never point at production data. Use separate test namespaces and no shared mutable volume unless the exclusive lease and cleanup contract are verified. Agent subprocesses must not perform unregistered heavy jobs; the runner cannot enforce arbitrary process/GPU usage or jobs started outside its control. A timed-out subprocess is terminated by process group, but escaped children and external jobs require reconciliation.

## Getting started (macOS/Linux)

Python >=3.9, Git, both authenticated CLIs as appropriate. Install the existing Claude plugin normally; install the Codex companion as described in HYBRID-HARNESS.md. Test both in a disposable repository first. Use a state path outside all worktrees, private to the operator. No API keys or secrets in graph/state/logs; logs may include repository content. Run trusted local commands only.

```bash
# In a disposable, clean project with a baseline commit:
PROJECT=$PWD
PLUGIN=/absolute/path/to/claude-avengers-dev
FLEET="$PLUGIN/plugins/codex/skills/avengers-mission/scripts/fleet.py"
git worktree add -b avengers/example ../avengers-example HEAD
# Prepare graph.json outside the checkout; replace paths with absolute paths.
STATE="$HOME/.avengers-fleet/example.json"
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" init /path/to/graph.json
# Inspect the effective graph, commands, writer branches, worktree base SHAs and digest.
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" approve DIGEST
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" run
# Inspect actual evidence, logs and every candidate before accepting.
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" status
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" accept DIGEST
```

Minimal graph example (one builder is a linear graph):

```json
{
  "id": "example", "objective": "Add a tested health endpoint",
  "acceptance": ["Endpoint is correct and tested"],
  "mode": "hybrid", "workflow": "auto", "threat": "auto", "assembly": "auto",
  "tasks": [
    {"id":"build","kind":"build","role":"thor","worktree":"/absolute/avengers-example","objective":"Implement health endpoint with tests","acceptance":["Endpoint returns HTTP 200"]},
    {"id":"review","kind":"review","role":"captain","worktree":"/absolute/avengers-example","objective":"Review exact candidate","target":"build","depends_on":["build"]},
    {"id":"verify","kind":"check","worktree":"/absolute/avengers-example","objective":"Run approved test suite","target":"build","depends_on":["review"],"argv":["python3","-m","unittest","discover","-s","tests","-v"]}
  ]
}
```

Add parallel build-review-check chains with unique worktrees, and an integration-review-check chain whose integration node depends on every candidate check. Use `limits` (`total`, `claude`, `codex`, `builders`, `reviewers`), `resources`, `routing`, `agents` and `assembly=manual` for explicit overrides. Manual selection cannot omit required roles. Tasks may specify `equipment` as prompt metadata, `timeout` seconds, and `resources` amounts. `workflow=traditional` reduces capacity to one; native sequential relays remain separate, rather than silently mapped to this generic graph. `max_rounds` is bounded 1–3 across both review and opt-in test-failure repairs. The JSON is a proposed graph, not an existing native Claude/Codex configuration.

## Compile a mission from reviewed work packages

Instead of writing each review and check node by hand, use `planner.py` beside
`fleet.py`. The agent proposes a compact JSON plan; the compiler constructs and
validates the complete graph including independent review and executable check
for every unit. A dependent unit waits for the prerequisite check, and multiple
units require a separate integration candidate. It never runs a command or
creates worktrees. The operator still approves the graph and pinned Git bases.

```json
{
  "id": "feature", "objective": "Add API and UI", "acceptance": ["Both work together"],
  "mode": "hybrid", "workflow": "auto", "threat": "auto",
  "units": [
    {"id":"api", "objective":"Implement API", "worktree":"/absolute/api", "acceptance":["API contract passes"], "check_argv":["pytest","tests/api"], "check_resources":{"database":1}, "repair_on_failure":true},
    {"id":"ui", "objective":"Implement UI", "worktree":"/absolute/ui", "depends_on":["api"], "acceptance":["UI integrates with API"], "check_argv":["npm","test"]}
  ],
  "integration": {"objective":"Combine and verify", "worktree":"/absolute/integration", "acceptance":["E2E passes"], "check_argv":["./scripts/test-e2e"], "check_resources":{"e2e":1}}
}
```

```bash
python3 "$(dirname "$FLEET")/planner.py" /path/to/plan.json > /path/to/graph.json
# Then use init, inspect, approve and run as above.
# While running, in a second operator terminal:
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" pause
# After the state becomes paused, resume with the same approved graph:
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" run
```

The compiler works for immutable descriptions of SDD task groups and BMAD
stories after native approval. It does not directly invoke the native BMAD
skills, modify their artifacts, reconcile their sprint state, or archive a
change. Native parallel adapters remain release blockers.

## Native rule-loading repair

Claude Code documents standalone `@path` imports (spaces escaped with backslashes), not `@include path`; see https://code.claude.com/docs/en/memory#import-additional-files. External imports may need one-time interactive approval; verify `/memory` and `/context all`. Re-run `/avengers-init` to migrate legacy lines and refresh canonical persona/delegation paths without rewriting existing settings. Custom rules and extra imports are preserved. Do not re-enable a deliberately disabled persona without operator intent. Session start/compaction reminders reinforce dependency analysis but do not constitute an enforcement boundary or prove the full rules were loaded.

## SDD/BMAD compatibility and migration blockers

SDD Phase B has one Thor and shared `tasks.md`/`tests.md` ordering. BMAD Phases 7–8 use a single `in_progress`, shared `sprint-status.yaml`, and before/after Git HEAD. Parallelizing them directly would misattribute commits and race the shared files. Keep the existing path for both. For an approved graph mission outside those native relays, derive task-group/story dependencies and immutable acceptance criteria; use separate branches/worktrees and avoid concurrent shared artifact writes. Future native bridge must use per-story/task-group state, single-writer artifact reconciliation, verified per-worktree ranges, tests-first gates, existing review/trace rules and archive guards. Do not use graph completion as native archive approval. This limitation blocks claiming full SDD/BMAD parallel parity.

## Release checklist

1. Run full existing suite and new tests; validate patch on the actual target checkout. Validate init, enable/disable, migrated projects, external import approval and compaction with current Claude Code; fix any stale rules or catalog behavior.
2. Install both packages, verify Codex marketplace and skill discovery plus CLI flags/structured output in authenticated local sessions. Test a native Claude workflow and one graph in each provider mode. Confirm exact worktree permissions and no unintended billing, nesting or production credential access. Role prompts alone are not a security guarantee.
3. Run a two-builder hybrid graph with real overlapping timestamps, a failed review, correction, integration commit and exclusive E2E wrapper with a real test database. Demonstrate cleanup/recovery on interruption, permission denial and timeout. Record queue delays, concurrency, test timing and actual outcomes; measure hardware and subscription limits before increasing defaults.
4. Implement native SDD/BMAD graph adapter, enforce nested-agent/permission policies through provider hooks or capability sandbox, and integrate a tracker with queue/idle metrics, durable interruption recovery and resource reconciliation. Keep dynamic reinforcements, self-improvement and AI/MLOps equipment for subsequent separately reviewed changes.
