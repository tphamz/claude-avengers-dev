# Avengers Dev 2.0 — graph and resource-aware fleet (experimental)

## Status

This additive prototype supplies one shared Python graph runtime, role routing for Claude-only / Codex-only / hybrid, a separate Codex package and a Claude entry skill. The existing mission gate remains available. Native BMAD, OpenSpec and equipment workflows are not replaced. Local Codex installation and script startup have been smoke-tested. Authenticated provider execution and the OpenSpec integration test still need verification before release. Use the runner under operator supervision.

## Architecture

- Tony Stark proposes a graph from approved requirements (no automatic prompt-to-graph generation in Python). Manual role/provider/equipment and threat choices are allowed. `normalize()` validates the graph, derives the required squad, selects traditional (single slot) vs graph (parallel) from topology when `workflow=auto`, and suggests a threat based on graph size. Risk, ambiguity, migrations and sensitive systems require human judgment and may require a higher profile. Threat names are advisory, not permissions. The operator approves the normalized graph, writer branch names, all initial worktree HEADs, the anchor ref with its resolved commit and every review base via a digest.
- The scheduler admits ready tasks continuously, subject to dependencies, total/provider/builder/reviewer slots, per-worktree isolation and named resource capacities. Checks and reviews take priority when a slot frees. No full-wave barrier. Read-only research can share an unchanged checkout. Running checks count toward total slots. One fleet runner per local user coordinates the shared machine with an advisory host lock; it does not control native sessions launched outside it.
- The role mapping is hybrid by default: Tony Stark and Captain on Codex; IronMan, BlackWidow, Hulk, Vision and Thor on Claude. Same-provider modes use the same graph. The CLI adapters start fresh sessions; these are explicit role prompts, not proof that every native agent, skill or equipment has been installed/loaded. Nested agents are prohibited by prompt, not by a provider-level enforcement hook. Claude headless default permission mode may deny edits or Git; stop and configure approved least privilege interactively, never bypass permissions. Codex read-only/workspace-write sandbox requests also depend on local configuration. Verify provider login/billing before any run; removing API-key environment variables is not proof of subscription-only billing.
- Build nodes require dedicated, clean, precreated `avengers/` Git branches/worktrees and actual new commits. Each has exactly one independent review and one executable check. Downstream nodes depend on the check, not the unverified build. A review FAIL sends findings back to the builder and requires a new commit (up to 3 attempts including the first) only when every finding is verifiably on a line that unit changed; any other finding stops for operator triage (see [Review coverage](#review-coverage-graph-version-2)). An approved candidate check can opt into `repair_on_failure: true` for actual nonzero test exits on a clean unchanged candidate; a repair invalidates the prior PASS and requires a fresh review and check, sharing the same bounded builder-attempt budget. By default failed tests escalate. Timeouts, dirty state, CLI errors and integration conflicts fail closed; unrelated work may continue. Integration conflict repair remains operator-led. Independent review receives the exact review range from trusted history to the candidate and acceptance criteria, not the builder's claims.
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
| `review_base` | Trusted review start for this chain (merge base of anchor and writer start), unchanged by merges and repairs |
| `dependencies` | Ordered, deduplicated commit SHAs from verified prerequisite checks |
| `merges` | Ordered completed steps. Each stores `dependency`, resulting `head` and `already_included` for a no-op |
| `post_merge_head` | Required builder start after all steps. Initially null when merges remain, otherwise `expected_head` |

The first attempt's post-merge start gives the baseline for cumulative builder
edits across repairs. The full review range starts earlier, at `review_base`.
A merge checkpoint alone never counts as a passed task.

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
without replay. Preserve the affected worktree for inspection. **Prefer a fresh
worktree at the anchor for a new graph.** A reused checkout that holds commits
beyond the anchor is refused at `init` unless the writer declares that HEAD
as its explicit `start`. Those commits then fall inside the next review range
instead of being adopted as its base.

## Review coverage (graph version 2)

Where a writer starts and where its review starts are separate. Review always
starts at trusted history.

**Anchor.** A graph with any build or integration must name `base_ref`, a full
`refs/heads/...` or `refs/remotes/...` ref. It must be an existing branch or
remote-tracking ref with exactly that name, pointing directly at a commit.
The runner looks the name up in the list of refs and does not parse it as a
revision, so a tag or branch that merely resolves from that spelling, a
describe-style name, a different-case spelling and a symbolic ref (such as
`refs/remotes/origin/HEAD`) are all refused. Branches and remote-tracking refs
are shared by linked worktrees, so `--repo` may point at one. `init` stores
the name and commit as `anchor`, and the digest covers both.

The operator must trust that ref: the runner cannot tell reviewed history from
unreviewed. Any local commit or reset can move a local branch. A
remote-tracking ref moves on fetch, on push and on `git update-ref`, and it
excludes unpushed work, including unpushed work you meant to build on. `init`
refuses an anchor whose name matches a writer branch of the same graph,
compared with case and Unicode normalisation folded (NFD, casefold, NFD).
An `avengers/` writer branch from another graph is accepted; whether its
history was ever reviewed rests on operator trust alone.

**Writer branch identity.** At `init` and `approve`, each writer worktree's
`git symbolic-ref HEAD` must equal, byte for byte, a name that
`git for-each-ref refs/heads/` lists. On a volume that folds case or Unicode
normalisation, HEAD can name an existing branch under another spelling, and
every later name check would follow that spelling. The runner blocks, shows
both spellings and asks for the branch or the conflicting ref to be renamed so
that they match. A HEAD that resembles no listed branch at all, such as one
that points outside `refs/heads/`, is refused by the same rule and told to
switch to a listed branch.
The runner does not suggest switching to the listed spelling: an
existing `Avengers/` directory can make a new `avengers/alpha` branch appear
as `Avengers/alpha`, which the `avengers/` prefix rule would refuse next. The
folded anchor comparison above is still needed: the
exact rule alone does not close the class, because a packed ref and a loose
ref can both be listed under two spellings that one volume treats as the same
branch.

**Original history.** Replace refs (`git replace`, including `--graft`) and
a grafts file change what a commit ID means: the parents and content Git
reads for it. The runner sets `GIT_NO_REPLACE_OBJECTS=1` and
`GIT_GRAFT_FILE=/dev/null/grafts` (a path that can never exist, so Git reads
no grafts) and unsets `GIT_REPLACE_REF_BASE` for itself and for everything it
launches: its own Git calls, both provider CLIs and the approved check
commands, which therefore run under the same pin. It also refuses to work
while any ref exists under `refs/replace/`, or while `info/grafts` in the
common Git directory has a line that is neither blank nor a `#` comment. That
check runs at `init`, at `approve`, when `run` starts or resumes, before each
review, again after the reviewer returns and before its verdict counts, and
at `accept`. A blocked `run` leaves the state unchanged: the mission stays
`approved` or `paused`, pause file included, and runs once the cause is
removed. A review blocked this way fails without a verdict and the mission
ends `escalated`. The error names the cause that was found and its remedy.
The two are separate, and the first command fails when there is no replace
ref to delete:

```bash
# Replace refs exist:
git replace -d $(git replace -l)
# A grafts file has entries:
rm "$(git rev-parse --path-format=absolute --git-common-dir)/info/grafts"
```

History-rewriting tools can leave replace refs behind, for example
`git filter-repo` and `git replace --convert-graft-file`. `init`, `approve`,
`run` and `accept` also refuse an inherited `GIT_REPLACE_REF_BASE`, and a
`GIT_GRAFT_FILE` other than the runner's own value or a bare `/dev/null`:
unset them first. `status`, `pause` and `recover` are never refused. SHA-256
repositories are not supported: `init` refuses any object format other than
SHA-1.

Limits: the guarantee rests on the local Git object store and refs. Anyone
who can write to the shared Git directory can still defeat it, for example by
moving the anchor ref before the proposal, or by adding a replace ref after
one check and removing it before the next. Whether the two variables reach
Git inside each provider CLI's own sandbox is **not verified by a live run**.
The diff command prescribed to the reviewer passes `--no-replace-objects`
itself and compares two commit IDs directly, so it does not depend on that.
Git prints a deprecation hint whenever a grafts file is readable, which is
why the pin is not `/dev/null` itself. That the pinned path is silent was
verified on Git 2.44.0 and 2.50.1 only. A version that warned about it would
add noise to stderr and to provider and check logs; it would not make the
runner read grafts.

`approve` runs the same lookup again and blocks with `Anchor ref changed since
proposal; re-propose` if the ref moved, or with the lookup error if it is gone
or now symbolic. After approval only the pinned SHA is used. `run` and resume
never read the ref again. `approve` also recomputes every writer's review
base, as described under **Review base**.

**Writer start.** A writer worktree must sit exactly at the anchor commit.
To start anywhere else, set `"start": "<full 40-character SHA>"` on the build
or integration task (or planner unit / `integration`). `init` blocks unless
HEAD equals it. This is how a stacked branch or a recovered checkout is
declared on purpose.

**Review base.** For each writer, `review_bases[worktree]` is the unique merge
base of the anchor commit and the writer start. At the anchor that is the
anchor itself. A start ahead of the anchor gives the anchor, so the review also
covers every commit between them. A start behind the anchor gives the start.
`init` blocks when the two share no history or have more than one merge base
(criss-cross merges); rebase or pick another anchor. The base stays fixed
through dependency merges and repairs. It is the `base` of the task result and
the `review_base` of every writer attempt. `approve` computes every writer's
base again, from the pinned anchor commit and the start recorded at `init`, in
the original history the runner reads. Unless the whole mapping equals the
signed `review_bases`, it blocks with `Review base changed since proposal;
re-propose`. A proposal whose bases were computed under another view of
history, or edited afterwards, therefore cannot be approved, even with a
matching digest.

**Review range.** The reviewer is told that the authoritative scope is the
full tree diff from base to candidate, read with the exact command in
`review_range.command`:

```bash
git --no-replace-objects diff --no-ext-diff --no-textconv --ignore-submodules=none --no-renames --no-relative <base> <candidate> --
```

Plain `git diff` is not used: a textconv filter, an external diff driver,
`diff.ignoreSubmodules`, `ignore = all` in `.gitmodules`, `diff.relative` or
a replace ref can each hide a real change from it. One thing can still hide
*content* from the prescribed command, though never the path: attributes and
config that make Git treat a text file as binary (`-diff` or `binary` in a
committed `.gitattributes`, in `.git/info/attributes` or in
`core.attributesFile`; `diff.<driver>.binary`; a low `core.bigFileThreshold`).
The command then prints only `Binary files ... differ`. `--text` is
deliberately not added, because it would dump real binaries into the
reviewer's context. The inventory covers this case instead: the reviewer
checks the size of each side first and reads only text of a reasonable size,
as described below. Every change is in scope,
including commits this unit did not write and branches a builder merged in.
A reviewer may therefore fail a unit for inherited changes. That is intended:
a stacked or unverified start buys a wider review. The context also carries
`review_range.segments`, consecutive endpoint pairs from base to candidate, as
a reading aid: `inherited` (review base to writer start), `dependencies`
(writer start to the first attempt's post-merge head) and `unit` (from there to
the candidate) for a build; `inherited` and `integration` for an integration.
Empty segments are omitted. `verified_dependencies` lists commits that already
passed their own gate in this graph. Before the reviewer starts, the runner
checks that the segments chain from base to candidate along Git ancestry.
A version 2 review without a range, or a writer without a stored review base,
is blocked instead of falling back to the writer's HEAD.

**Review inventory.** Before the reviewer is called, the runner itself lists
every path that differs between base and candidate with
`git diff-tree -r -z --raw --no-renames --ignore-submodules=none --no-ext-diff --no-textconv <base> <candidate>`
and adds the list to the context as `review_range.inventory`
(`{"format": 1, "entries": [...]}`). Each entry has `path`, `status`,
`old_mode`, `new_mode`, the full object IDs `old` and `new`, `gitlink` (either
mode is `160000`, a submodule pointer) and `binary` (from `--numstat`). The
inventory is the scope, so a gitlink or binary entry is in scope although the
diff prints little or nothing for it. `binary` is Git's local classification,
not a fact about the file: the attributes and config named above can force it
onto a text file. The reviewer is therefore told never to skip a `binary`
entry. It takes the `old` and `new` IDs from the entry (an all-zero ID means
the file is absent on that side) and checks each size with
`git --no-replace-objects cat-file -s <id>`. It reads a side in full with
`git --no-replace-objects cat-file blob <id>` only when that side is text of a
reasonable size. Otherwise it must still account for the entry in its review:
what changed, with the old and new size and ID. One entry can be both
`binary` and `gitlink`, when a file is replaced by a submodule or the reverse.
A side whose mode is `160000` is a submodule commit, not a blob, and is not
read with `cat-file`; a moved `gitlink` is itself a change to review. Because
the flag depends on local attributes and config, so
does the inventory digest: the same two commits can give different digests on
two machines. Paths are
untrusted data. A path that is not valid UTF-8 is listed with those bytes as
`\udcXX` escapes, which map back to the original bytes. If the raw and the
numstat listing do not name the same paths, the review is blocked.

Two limits apply: 500 entries and 131072 bytes. The bytes are measured on the
compact JSON form of the entries (sorted keys, no spaces), which is the same
string the provider request contains. Bytes bind first for long paths: 500
entries fit only while paths average under about 68 ASCII bytes. Over either
limit the review is blocked before the reviewer is called; a review is never
run, or passed, on a truncated list. The error names the count, the size and a
digest and says to split the change or choose a closer anchor. A Git listing
that does not finish within 30 seconds blocks the review with the same
advice. When the list
is already over a limit before the binary flags are computed, that size and
digest describe the list without them. The review task fails with no verdict,
no repair is scheduled and the mission ends `escalated`. `init` runs the same
listing over each writer's inherited range (review base to writer start) and
refuses a proposal that is over a limit before any work starts. An
integration review covers the union of the units it merges, so a mission
whose builds together exceed a limit cannot verify in this version, even when
every unit passes its own review. Paged or out-of-band delivery is not
implemented.

A stored review result carries `inventory` with `format`, `base`,
`candidate`, `delivery` (`"inline"`), `total`, `included`, `bytes` and
`digest` (SHA-256 of that compact form); `included` equals `total` in this
version. This evidence shows what the runner sent to the provider, not what
the model read.

**Review schema 2.** Each finding has `severity`, `location`, `description`,
`attribution` (`local`, `upstream` or `unknown`), `path` (repo-relative file,
`""` if none) and `line` (1-based line in the candidate version, `0` if none).
`local` means the defect is on lines changed in the `unit` segment. An
integration candidate has no `unit` segment; its reviewer uses `upstream` for
a defect that came from a merged unit and `unknown` otherwise. A stored
review result carries `"review_schema": 2`.

**Repair or triage.** The label is a claim, so the runner checks it. A finding
goes back to the builder only if it is labelled `local`, names a relative path
and a positive line, the path is in `commit_paths` when the task has them, and
that line lies in a new-side hunk of a zero-context diff of that one regular
file from the first post-merge head to the candidate. The check uses Git
plumbing with explicit options and drops `GIT_DIFF_OPTS` and
`GIT_EXTERNAL_DIFF`, so operator diff config and environment cannot widen a
hunk. Renames are not followed: a file the unit renamed counts as wholly
changed by the unit, including lines it inherited. The baseline is
cumulative: a line written in attempt 1 is still local at the review of
attempt 2. A pure deletion has no new-side line, and a finding without a
changed line (`line: 0`, a file-level or design finding) cannot be verified.
Both go to triage. So do `upstream` and `unknown`, missing attempt evidence,
dependencies that differ between attempts and any Git error during the check.

A path without lines to check is never repaired automatically, and the runner
looks on both sides. The review side comes first: the review result stores
`unrepairable`, the sorted inventory paths flagged `binary` or `gitlink` as
they were sent to the reviewer (`[]` when there are none). A finding on one of
them goes to triage with `path is binary or a submodule in the review range;
no line check`, even when the unit's own diff of that file is plain text with
the named line in it. That happens when the review range is wider than the
unit, for example a file that is binary at the anchor and was made text by an
inherited commit. The finding path and the stored paths are compared in their
Unicode canonical caseless form, the same folding the anchor rule uses, so a
finding that spells the path in another case or normalisation is vetoed too.
The normalisation half is needed: Git on macOS precomposes its arguments
(`core.precomposeunicode`), so a finding that names the flagged file in
decomposed form would otherwise pass the hunk check. Folding case as well is
defensive: Git does not resolve a case variant of a path, so it can only
cause an extra escalation. Two paths that differ only by case or
normalisation are therefore both vetoed. The unit side
comes second: when Git prints only a `Binary files ... differ` notice for the
unit's diff of the file, the reason is `path is binary in the unit diff; no
line check`. Both follow Git's own classification, attributes included, so a
text file forced binary by an attribute such as `-diff` is covered. The veto
runs after the label, path and `commit_paths` checks and before the hunk
check; the other reasons keep their text. A review result without
`unrepairable` counts as missing evidence and goes to triage.

The repair rule looks at what the unit changed, not at the inventory. A
finding on a path that is not in the reviewed inventory can therefore still
go back to the builder when the unit itself changed that line. Example: the
inherited start changed a file and the unit restored it, so the file has no
net change in the review range while the unit diff has a hunk. This is by
design. A binary or submodule path of that shape is still vetoed by the
unit-side check.

One such finding stops the whole report, including its local findings. The
builder keeps its result and attempt count, no gate is reset, and the review
fails with `Review findings need operator triage`. `tasks[review].triage` lists
each finding index with a reason, a `review-escalated` event is recorded and
the mission ends `escalated`. Failed-check repair is unchanged.

**Version 1 missions.** `init` writes state version 2. A graph may state
`"version": 2`; any other value is refused. A version 1 state still loads for
`status`, `pause` and `recover`. If it contains a build or integration,
`approve`, `run` and `accept` block and leave the file untouched: inspect or
recover it, then re-propose the work with `base_ref`. A version 1 mission
without writers continues to work.

**Review policy.** A proposal with a build or integration records
`"review_policy": 2`, the revision of the rules above: what a review covers
and when a finding may go back to the builder. It is part of the proposal
digest. A state that does not record it keeps the digest it had. `approve`,
`run` and `accept` block on a version 2 writer mission whose `review_policy`
is missing or is not exactly this runner's integer, and leave the file
untouched: `Mission was not proposed under this runner's review policy;
inspect or recover it, then re-propose from trusted history`. The scheduler
refuses such a state as well, before it changes anything. `status` always
works; `pause` and `recover` work on a running mission as before. `recover`
applies only to an interrupted (running) mission; for a proposed, paused or
verified one the remedy is the re-proposal described below. Missions without
writers record no policy and are not affected.

Every writer state from an earlier build of the review-coverage change, up to
and including commit `f382eb8`, is refused this way: proposals, paused
missions with a repair already scheduled, and verified missions waiting for
`accept`. Their review bases, inventories and repair decisions were made
under older rules, so they are not migrated. To
continue the work, re-propose it: `init` refuses an existing state file, so
use a new state path, and either reset the writer branch to the anchor or
declare the commit it now sits on as `start`, which puts everything since the
anchor into the review.

The single-mission manual gate (`harness.py`) uses the same finding schema.
It still takes its base from the checkout HEAD at `init`, and its review
prompt still names plain `git diff`; anchoring it and giving it the inventory
are out of scope here.

## Shared E2E resources

Default capacities: `e2e`, `docker`, `database`, `gpu`, `test-stack` = 1. The runner automatically adds a composite `test-stack` lease when any of `e2e`, `docker`, or `database` is requested, so differently labeled jobs cannot overlap on the shared stack by default. Change that capacity only for demonstrably independent infrastructure. Declare every resource a test command actually needs, e.g. `{"e2e":1,"docker":1,"database":1}`. The scheduler reserves all requested resources together and frees them after the command returns. Other teams may implement/review while waiting; no waiting worker holds an agent slot. Prefer a pre-existing reusable development-only Compose database and one exclusive integration stack. The operator supplies a trusted argv wrapper which deploys the exact worktree commit, checks readiness, resets isolated test data, runs relevant E2E checks, and cleans up on success/failure; there is no generic Compose provisioning or database reset implementation. Never point at production data. Use separate test namespaces and no shared mutable volume unless the exclusive lease and cleanup contract are verified. Agent subprocesses must not perform unregistered heavy jobs; the runner cannot enforce arbitrary process/GPU usage or jobs started outside its control. A timed-out subprocess is terminated by process group, but escaped children and external jobs require reconciliation.

## Getting started (macOS/Linux)

Python >=3.9, Git, both authenticated CLIs as appropriate. Install the existing Claude plugin normally; install the Codex companion as described in HYBRID-HARNESS.md. Test both in a disposable repository first. Use a state path outside all worktrees, private to the operator. No API keys or secrets in graph/state/logs; logs may include repository content. Run trusted local commands only.

```bash
# In a disposable, clean project with a baseline commit:
PROJECT=$PWD
PLUGIN=/absolute/path/to/claude-avengers-dev
FLEET="$PLUGIN/plugins/codex/skills/avengers-mission/scripts/fleet.py"
git worktree add -b avengers/example ../avengers-example main  # start at the anchor (base_ref)
# Prepare graph.json outside the checkout; replace paths with absolute paths.
STATE="$HOME/.avengers-fleet/example.json"
python3 "$FLEET" --repo "$PROJECT" --state "$STATE" init /path/to/graph.json
# Inspect the effective graph, commands, writer branches, anchor ref and commit, worktree and review base SHAs and digest.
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
  "base_ref": "refs/heads/main",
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
  "base_ref": "refs/heads/main",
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

### Optional warning repair allowance

A new plan or graph can set `"warning_retries": 2` alongside `max_rounds`.
The value is an integer from 0 to 2. Omission keeps the old digest and
behavior. For each build, reserve at most that many additional builder and
reviewer calls beyond the usual attempts. For example, two normal rounds
and two warning retries permit at most four build attempts per unit.
The graph digest binds this choice before dispatch. Existing signed graphs
cannot acquire additional retries. Use an updated runner for the entire mission.

Only a failed review containing exclusively verified local warnings can
use the reserve. All existing diff and attribution checks still apply.
A failed check, mixed or critical report, uncertain attribution, or integration
failure cannot use it. Each extra repair records a warning-retry event with
the failed candidate and preserves the earlier verdict. A changed candidate
must pass fresh independent review and executable checks. Exhaustion still
escalates. The allowance never signs off a warning or grants new permissions.
