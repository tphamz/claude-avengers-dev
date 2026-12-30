# Avengers Dev

[![tests](https://github.com/tphamz/claude-avengers-dev/actions/workflows/tests.yml/badge.svg)](https://github.com/tphamz/claude-avengers-dev/actions/workflows/tests.yml)

Avengers Dev is an AI software engineering harness: a collection of specialized agents, planning workflows, execution tools and verification controls for developing software with Claude Code and Codex.

Think of it as an engineering organization. The owner sets the objectives and constraints, engineering managers plan the work, specialized agents build and review it, and the harness supplies the tools and controls. Fleet is an optional execution engine that schedules approved work packages and records evidence of their results.

**Start small.** Use a native workflow for a straightforward change, structured specifications when requirements need clarification, or Fleet when explicit dependencies, parallel worktrees and commit-bound verification are useful. A project profile helps organize a larger roadmap; it is not permission to execute it.

[How it works](#architecture) · [Choose a workflow](#choose-a-workflow) · [Feature example](#feature-workflow) · [Project example](#project-workflow) · [Providers](#provider-architecture) · [Install](#installation) · [Squad](#the-avengers-squad) · [Skills](#skills)

Details: [Native workflows](#native-workflows) · [Project planning](#project-planning) · [Single mission](#single-mission) · [Fleet](#fleet-execution) · [Project loop](#project-loop)

## Architecture

### How the engineering lifecycle works

The diagram below shows the conceptual lifecycle, not a single command or an automatically connected pipeline. The owner or orchestrator chooses the applicable route; not every assignment requires specifications, a project profile or Fleet.

```mermaid
flowchart TD
    O["Owner: request, scope and constraints"] --> K{"Assignment type?"}
    K -->|Feature or bug| M["Engineering planning"]
    K -->|Whole project| P["avengers-project: assess and plan objectives"]
    P -->|Select an eligible objective| M
    M --> W{"Choose a supported workflow"}
    W -->|Native Claude route| N["Native build, SDD or BMAD relay"]
    W -->|Explicit work packages| G["Planner: dependencies and checks"]
    G --> A["Owner approves Fleet graph"]
    A --> F["Fleet: schedule, build, review and check"]
    N --> V["Native quality gates and artifacts"]
    F --> E["Commit-bound evidence and integration if needed"]
    V --> R["Inspect results and apply workflow-specific acceptance"]
    E --> R
    H["Harness: tools, permissions, policies and state"] -.-> M
    H -.-> N
    H -.-> F
    C["Context: selected project instructions and knowledge"] -.-> P
    C -.-> M
```

The native and Fleet routes remain separate today. The orchestrator chooses the route; there is no automatic selector across SDD, BMAD and Fleet, and approved native SDD/BMAD artifacts do not automatically become Fleet graphs. The [provider independence roadmap](docs/PROVIDER-INDEPENDENCE.md) plans to send approved SDD tasks to Fleet, but not BMAD stories, and tracks broader provider parity.

### Engineering disciplines

| Discipline | Question it answers | Avengers Dev implementation |
|---|---|---|
| Context engineering | What does the agent need to know? | Project instructions, selected source inventory, knowledge base and native MD workstation |
| Spec-driven development (SDD) | What must be built, and how do we know it is correct? | Vision conducts the native OpenSpec or BMAD relay |
| Graph engineering | Which work depends on which, and what can run concurrently? | Explicit work packages, graph compiler and Fleet scheduler |
| Loop engineering | How do we evaluate and correct a candidate? | Thor–Captain review cycles and Fleet's bounded repair logic |
| Harness engineering | What tools, state, constraints and checks govern execution? | Plugin instructions, tools, hooks, Fleet gates, worktrees, resource scheduling and evidence |
| Project orchestration | Which objective should be planned next? | Project Agent Factory; experimental Project Loop for authorized engineering notes |

These are complementary disciplines, not competing workflow choices. Harness engineering spans the lifecycle rather than being a separate phase. Graph engineering describes the work and its dependencies; Fleet executes that graph. Loop engineering provides the feedback and correction process within the work. Context and specifications inform each of them.

In the company analogy, agents are the employees, equipment is their specialized knowledge, `avengers-project` is the project planning office, and Fleet is the automated operations manager. Tony Stark in Codex proposes plans; IronMan in Claude Code coordinates native work. BlackWidow investigates, Vision conducts native specification workflows, Hulk assesses readiness, Thor implements, and Captain independently reviews. See [the squad](#the-avengers-squad) for their native roles. Fleet does not load the native agent or equipment definitions: its role prompts are brief, and equipment is passed by name only, without checking that it exists.

### Choose a workflow

| Assignment | Start with | What to expect |
|---|---|---|
| Small bug or localized change | Native Avengers workflow in Claude Code | Direct engineering planning, implementation and review; no project profile or Fleet required |
| Focused change needing a specification | `/avengers-dev:sdd` | Native quick or standard OpenSpec relay, or the full BMAD track |
| Broad product and architecture planning | `/avengers-dev:bmad` | Product requirements, architecture, stories and native implementation workflow |
| Larger project with multiple objectives | `avengers-project` | Private profile and eligible dry plans, not executable authorization |
| Explicit sequential or parallel work packages | `/avengers-dev:avengers-fleet` in Claude Code; `avengers-mission` in Codex | Operator-approved graph, separate writer worktrees, bounded reviews and checks |
| One candidate with a manual cross-provider handoff | `avengers-mission` | Claude implementation and fresh Codex review in the single-mission harness |
| Bounded research-note backlog | `avengers-project` Project Loop | Separate terminal grant, serial private notes, both providers required; live runs need macOS |

The native SDD/BMAD relays and native MD workstation are Claude-only today. Fleet supports Claude-only, Codex-only and hybrid routing by design; no complete Fleet graph run with live clients has been recorded yet. See [provider support](docs/PROVIDER-INDEPENDENCE.md) before choosing a route.

### Feature workflow

Example: implement login with a frontend, backend and an agreed API contract. If the contract is already fixed and the work packages are independent, the owner can approve a Fleet graph for concurrent execution. If a package needs another package's verified result, the planner must declare that dependency. This example is the Fleet route, not an automatic SDD-to-Fleet handoff.

```mermaid
flowchart TD
    A["Feature request and agreed API contract"] --> P["Tony: propose work packages and checks"]
    P --> G["Owner: approve normalized graph"]
    G --> S["Fleet scheduler"]
    S --> B["Thor: frontend commit"]
    S --> C["Thor: backend commit"]
    B --> BR["Captain: review frontend"]
    C --> CR["Captain: review backend"]
    BR -->|Pass| BC["Frontend checks"]
    CR -->|Pass| CC["Backend checks"]
    BR -->|Eligible repair| B
    CR -->|Eligible repair| C
    BC -->|Pass| I["Integrate verified commits"]
    CC -->|Pass| I
    I --> IC["Independent review and integration checks"]
    IC -->|Pass| O["Owner: inspect evidence and accept"]
```

Each writer has a separate precreated worktree. Fleet schedules declared dependencies, agent slots and resource capacities; it does not discover missing dependencies or prevent every undeclared resource use. Reviews are bound to the candidate commit. Eligible local findings can trigger a new build and review within the approved attempt budget: at most three build attempts, including the first, plus up to two more for reviews whose findings are all warnings when the approved graph sets `warning_retries`. Test-failure repair is opt-in; ineligible failures, exhausted attempts and integration conflicts escalate instead of looping indefinitely. The detailed [repair and recovery rules](#review-repair-and-recovery) apply. Acceptance does not push or merge into the main branch. Fleet records approval and acceptance but cannot verify who entered them.

### Project workflow

For a larger project, such as a document-processing application, an owner may have a roadmap for the API, user interface, background jobs and deployment. The project factory assesses selected instructions, checks supplied objectives, which the agent may draft for the owner, and compiles dry Fleet plans for the eligible ones. It does not execute them or certify prior work. In this release it never releases a dependent objective, even after its prerequisite is accepted; the owner revises the request and reassesses.

```mermaid
flowchart TD
    A["Owner: project vision, roadmap and policies"] --> P["avengers-project: assess selected sources"]
    P --> D["Private profile, inventory and dry plans"]
    D --> M["Select an objective and resolve any planning checkpoint"]
    M --> G["Prepare and separately approve its Fleet graph"]
    G --> F["Fleet: execute and verify the mission"]
    F --> O["Owner: inspect and accept"]
    O --> R["Reassess project context and remaining objectives"]
    R -->|More work: revise the request| P
    R -->|No remaining objectives| E["Review project deliverables"]
```

This is a **manual software-development workflow** available to an operator. Supervision preferences change routine planning pauses only. Each execution still requires the applicable approval and verification gates; the factory does not automatically promote completed work or manage the whole project.

There is also an experimental [Project Loop](#project-loop) for one separately granted backlog of one to eight **engineering research notes**. It creates one Fleet mission after the previous note verifies, checks the grant and previous evidence, and freezes on failure or uncertainty. It requires Codex for writing and Claude for review, and live runs need macOS. It writes only private text candidates, never executes generated code, and never accepts or publishes results. Automatically supervising a full software project through Fleet is not implemented and would need its own decision, authorization and qualification.

### Provider architecture

The plugin supplies reusable tools. Each project owns its instructions, backlog, budget and decisions about who can authorize work. The diagrams below describe the currently available entry points and detailed workflows.

```mermaid
flowchart TB
    C["Claude Code"] --> N["Native skills and hooks"]
    C --> P["Project Agent Factory"]
    X["Codex"] --> P
    X --> F["Fleet graph runner"]
    C --> F
    R["Project instructions and objectives"] --> P
    P --> D["Private profile and dry plans"]
    D -.->|Separate graph approval| F
    F --> E["Commit evidence and checks"]
    N --> S["Specs, tasks and session state"]
```

| If you want to… | Claude Code | Codex | Result |
|---|---|---|---|
| Develop from a specification | `/avengers-dev:sdd` or `/avengers-dev:bmad` | Claude Code only today, planned for Codex | Reviewed change and updated artifacts |
| Plan a project | `/avengers-dev:avengers-project` | `avengers-project` | Private `AGENT.md` and eligible dry plans |
| Plan or review a particular change | IronMan coordinates the crew | `tony-stark` or `captain-review` | Proposed work packages or findings on a commit range |
| Schedule independent work | `/avengers-dev:avengers-fleet` | `avengers-mission` | A graph with separate worktrees and evidence |
| Run a bounded series of research notes | `avengers-project` | `avengers-project` | One private text candidate per objective. Live runs require both clients. |

[Provider independence](docs/PROVIDER-INDEPENDENCE.md) shows what works in each mode and what is planned.

**Example.** A change needs an API and a client. If the contract is already fixed, Fleet can schedule both builds independently. If the client needs the API result, declare the dependency. The client then waits for the API commit to pass review and checks. A separate integration candidate tests the combined result.

### Native workflows

Claude Code keeps the native routes sequential. Vision conducts the spec workflow. The selected track determines which artifacts the crew prepares.

<details>
<summary>Native SDD and BMAD tracks</summary>

```mermaid
flowchart TD
    A["SDD change"] --> Q["Quick · OpenSpec proposal and tasks"]
    A --> S["Standard · OpenSpec scenarios"]
    S --> H["Captain hardens specs · Hulk checks readiness"]
    H --> G["Design approval"]
    G --> T["Thor writes failing tests"]
    T --> B["Thor implements"]
    Q --> B
    B --> V["Captain verifies and reviews"]
    V -->|Accepted change| O["Archive deltas into living specs"]
    A -->|Full| M["BMAD full track"]
    M --> D["PRD, architecture, epics and stories"]
    D --> U["Design approval"]
    U --> W["Story implementation and review"]
```

</details>

Use [SDD](#spec-driven-development-sdd) for a focused change. Invoke [BMAD](skills/bmad/SKILL.md) directly for its quick, standard or full track. Native approval gates still apply.

### Project planning

<details>
<summary>How supervision affects planning</summary>

```mermaid
flowchart TD
    A["Selected instructions and current evidence"] --> B["Audit rules and prerequisites"]
    M["Owner selects supervision mode"] --> B
    B -->|Conflict or unknown rule| C["Show the source lines for review"]
    C -->|Project resolves the conflict| B
    B -->|Eligible objective| D{"Checkpoint due?"}
    D -->|Yes| E["Stop for the owner"]
    D -->|No| F["Compile dry plans in priority order"]
    F --> G["Private profile and next action"]
```

</details>

Human-in-the-loop pauses planning at each objective. Milestone mode pauses at named objectives. Autonomous mode removes routine planning pauses. All three honor project restrictions. A dry plan cannot unlock a dependent task, issue a grant or start a provider. See [Project Agent Factory](docs/PROJECT-AGENT.md).

### Single mission

For one candidate, the [mission harness](plugins/codex/skills/avengers-mission/SKILL.md) records a handoff between two clients. The operator starts Claude Code interactively. The harness can run an independent Codex review from an authorized terminal.

<details>
<summary>Single-mission review and acceptance</summary>

```mermaid
flowchart TD
    A["Tony proposes scope and checks"] --> B["Operator approves the digest"]
    B --> C["Claude Code builds and reviews internally"]
    C --> D["Record clean candidate commit"]
    D --> E["Fresh read-only Codex review"]
    E -->|Pass| F["Run approved checks against that commit"]
    F -->|Pass| G["Operator accepts the exact result"]
    E -->|Findings| H{"Attempts left?"}
    F -->|Failure| H
    H -->|Yes| C
    H -->|No| I["Escalate with evidence"]
```

</details>

The single-mission harness allows up to three review attempts. Fleet below has its own graph-specific limits.

### Fleet execution

The planner compiles explicit work packages. The operator reviews the normalized graph, pinned base, writer paths, routing, checks and limits. The scheduler starts ready work only when all required slots and resources are available.

<details>
<summary>Two parallel builds and integration</summary>

```mermaid
flowchart TD
    A["Approved graph and base commit"] --> S["Scheduler"]
    S --> B["Build API in worktree A"]
    S --> C["Build client in worktree B"]
    B --> D["Independent review A"]
    C --> E["Independent review B"]
    D --> F["Run checks on commit A"]
    E --> G["Run checks on commit B"]
    F -->|Pass| I["Merge verified commits in integration worktree"]
    G -->|Pass| I
    I --> R["Review and check integration commit"]
    R -->|Pass| O["Operator inspects evidence and accepts"]
```

</details>

The diagram shows a successful two-build graph. A single build skips integration. Fleet can route work through Claude, Codex or a mix. The graph controls concurrency and each writer owns its worktree. Acceptance leaves publication and merging to the authorized operator.

#### Review, repair and recovery

<details>
<summary>Repair decisions and escalation</summary>

```mermaid
flowchart TD
    B["Builder commits a candidate"] --> R["Review the pinned range"]
    R -->|Pass| C["Run the approved check"]
    C -->|Pass| V["Verified commit releases dependents"]
    R -->|Finding| D{"Eligible local repair and attempts left?"}
    C -->|Failure| H{"Check repair enabled and attempts left?"}
    D -->|Yes| B
    H -->|Yes| B
    D -->|No| S["Stop and escalate"]
    H -->|No| S
```

</details>

A repair gets a new review against the original review base. Ambiguous or upstream findings escalate. Fleet records attempts and commit evidence before advancing. After an interruption, inspect [Fleet recovery](docs/FLEET.md) before retrying. A session checkpoint cannot reconstruct a missing mission record.

### Project loop

This experimental path handles **engineering notes only**. A separate terminal grant binds a finite backlog, source revision, policy files, providers and limits. The supervisor generates each graph after the previous result verifies.

<details>
<summary>Project loop sequence</summary>

```mermaid
sequenceDiagram
    actor O as Operator
    participant L as Project loop
    participant F as Fleet
    participant B as Codex
    participant R as Claude
    O->>L: Grant fixed scope
    loop While an authorized objective remains
        L->>L: Recheck grant and limits
        L->>F: Next graph
        F->>B: Request note
        B-->>F: Return text
        F->>R: Review commit
        R-->>F: Return verdict
        alt Review and trusted file check pass
            F-->>L: Save evidence
        else Failure or uncertain dispatch
            F-->>L: Freeze
        end
    end
    L-->>O: Present results for manual acceptance
```

</details>

One to eight objectives run serially in a private clone. The supervisor never executes generated text or writes back to the source. Use `pause` to finish the current mission before stopping. Revocation blocks further work at the next guard. A provider request already sent may still finish. See [limits and recovery](docs/PROJECT-LOOP.md).

### Session state and documentation

<details>
<summary>Session and workstation data flow</summary>

```mermaid
flowchart TD
    A["Claude session starts"] --> B{"Project in scope?"}
    B -->|Yes| C["Load persona and project rules"]
    B -->|No| D["Skip persona injection"]
    C --> E["Work session"]
    E --> F["Checkpoint captures tasks and next steps"]
    F --> G["Resume from a selected checkpoint"]
    E --> H["Inspect the session log"]
    E --> I["OpenSpec and BMAD artifacts"]
    I --> J{"External workstation configured?"}
    J -->|Yes| K["Follow project links to the markdown workspace"]
    J -->|No| L["Keep artifacts in the project"]
```

</details>

The [workstation](#md-workstation) changes where documents live. [Session tools](#skills) preserve context. Fleet maintains its own authenticated mission records. The optional tracker uses a separate shared Artifact database.

## Installation

### Codex

Use the [local marketplace instructions](docs/HYBRID-HARNESS.md) to install the [Codex package](plugins/codex). The package includes four skills and the shared Python runtime. Claude Code session hooks stay in Claude Code.

### Claude Code

Avengers Dev installs as a Claude Code **plugin**. Install it through the plugin
system — **do not hand-edit `settings.json`**. The marketplace `source` schema is
easy to get wrong; let Claude Code write it for you.

**From a local clone** (recommended while developing):

```
/plugin marketplace add /path/to/avengers-dev
/plugin install avengers-dev@avengers-dev
```

**From GitHub:**

```
/plugin marketplace add https://github.com/tphamz/claude-avengers-dev
/plugin install avengers-dev@avengers-dev
```

**Quick, non-persistent** (testing only — evaporates on restart, creates no
marketplace registration):

```bash
claude --plugin-dir /path/to/avengers-dev
```

Then **restart Claude Code** — plugin agents, skills, and hooks are loaded at
session start, not hot-reloaded.

### Verify the install

- **`/doctor`** → the **Plugin errors** section should be clean (or absent).
- **`/agents`** → the five Avengers appear as `avengers-dev:blackwidow`, `:thor`,
  `:captain`, `:hulk`, `:vision`.
- Type **`/avengers-dev:`** → the skills autocomplete.

> **Namespacing (important):** plugin skills and agents are addressed as
> `avengers-dev:<name>` — e.g. `/avengers-dev:bmad`, `Agent(avengers-dev:blackwidow)`.
> Bare `/bmad` or `blackwidow` will **not** resolve.

## Setup

**Per-project persona.** Run **`/avengers-dev:avengers-init`** inside a project to
activate the IronMan persona and orchestration rules (writes `.claude/rules/` and
the `.avengers/` state directory). Restart or reload so the rules take effect.

**Workspace scope (optional).** The plugin's SessionStart hooks print the Avengers
banner and inject the IronMan persona into every session, and re-inject the
working rules after a context compaction. To limit that to some directories, list
them as scope roots. A session whose project directory (`CLAUDE_PROJECT_DIR`, or
the working directory) is a root or lies under one is in scope; any other session
gets neither the banner nor the persona. Roots come from the first of these that
names at least one:

1. The `AVENGERS_SCOPE_ROOTS` environment variable, a `:`-separated list of
   absolute paths. An empty value (or one made only of `:`) counts as unset, so
   the file below is used next.

   ```bash
   export AVENGERS_SCOPE_ROOTS="$HOME/work:$HOME/oss/my-project"
   ```

2. The file `~/.claude/avengers-scope` (or `$CLAUDE_CONFIG_DIR/avengers-scope`
   when `CLAUDE_CONFIG_DIR` is set): one absolute path per line. Blank lines and
   lines starting with `#` are ignored, surrounding whitespace is trimmed, and a
   leading `~` expands to your home directory.

   ```text
   # Directories where the Avengers persona applies
   ~/work
   /srv/projects/my-project
   ```

**With no scope configured, the persona applies everywhere**, exactly as it does
without this feature. Paths are compared after resolving symlinks, and a sibling
such as `~/work-old` does not match `~/work`. A root that does not resolve (for
example a relative path or a missing directory) is skipped. If no root resolves,
the project directory does not resolve, or the scope file exists but cannot be
read, the scope is unknown: the banner still prints with a note, but the persona
is not injected and the post-compaction rules are not re-injected. The
`Avengers plugin root:` line prints in every case, because agents read it.
Changes take effect at the next session start.

### Paired reviewers

<details>
<summary>Message routing decisions</summary>

```mermaid
flowchart TD
    A["Agent message"] --> B{"Valid hook input?"}
    B -->|No| X["Deny"]
    B -->|Yes| C{"Main session?"}
    C -->|Yes| P["Allow"]
    C -->|No| D{"Target is main or registered partner?"}
    D -->|Yes| P
    D -->|No| X
```

</details>

**Paired-reviewer guard.** The plugin also installs a PreToolUse hook
(`scripts/sendmessage-guard.sh`) on the agent messaging tool. It restricts
subagents only: calls whose hook input carries `agent_id`. Calls from the main
session are not restricted. A subagent the orchestrator registered as half of a
paired builder team (one Thor and its own Captain) in the project's
`.avengers/pairs.json` (written by `scripts/pair-registry.py`) may message the
main session (`main`) and its own partner; any other subagent may message only
`main`. Every other target is denied: other sessions, names, `name [ref]`
targets, another team's agents and unregistered ids. For subagents the hook
fails closed: with no readable registry only `main` is allowed. A hook input
that cannot be parsed, or a check that cannot run (for example `python3` is
missing), denies the call, main session included. One case cannot fail
closed: if the hook script itself is missing, `bash` fails with exit 127, which
Claude Code treats as a non-blocking error, so the call goes through.

The guard stops misdirected messages, not a hostile agent: any agent with Bash
or Write access can edit `.avengers/pairs.json`, and an agentId is accepted as
any single word (letters, digits, `-` and `_`).

The orchestrator registers pairs with `pair-registry.py --project-dir` set to
the `Avengers project dir:` line that the SessionStart and post-compaction hooks
print in scope, since `CLAUDE_PROJECT_DIR` is not visible from the Bash tool.
Concurrent `register` and `unregister` calls are serialised with a lock on
`.avengers/pairs.lock`.

Telling the main session apart relies on Claude Code's hook input: `agent_id`
is documented as present for subagent calls, and its absence on main-session
calls is implied rather than stated. `agent_type` alone is not used, because a
`claude --agent <name>` session sets it too. To confirm this on your Claude Code
version, set `AVENGERS_PAIR_GUARD_LOG=/path/to/file` before starting Claude Code:
each guarded call appends one JSON line with the hook input's keys (no values
apart from `agent_type`).

**BMAD-METHOD dependency** — only needed for **`/avengers-dev:bmad`**. The BMAD
conductor *wraps* the real BMAD-METHOD framework, whose skills require a
project-level install. In the repo you want to run a BMAD sequence against:

```bash
npx bmad-method install   # one-time, interactive — creates the project's _bmad/ config
```

`/avengers-dev:bmad` preflights this and stops with instructions if `_bmad/` is
missing, so it never fails mid-sequence.

**BMAD tracks & knowledge base.** Run `/avengers-dev:bmad <name> [quick|standard|full]`
(default `standard`):

- **quick** — `bmad-quick-dev` plus a Captain review, for small changes.
- **standard** — Brief → PRD → Architecture → Epics/Stories → Spec Hardening →
  Readiness → hard gate → Sprint → Build → Review.
- **full** — standard plus ATDD (`bmad-testarch-atdd`) before each build and a
  requirement-to-test trace (`bmad-testarch-trace`) in review. Needs the BMAD TEA
  module (`_bmad/tea/`).

Every track starts with a knowledge-base (KB) check and ends with a KB refresh
check. The KB (`bmad-document-project` index + `bmad-generate-project-context`) is
built only when missing, offered for refresh when stale, and refreshed after
breaking or otherwise impactful changes. Its freshness marker is
`.avengers/kb.json` (or `<workstation>/avengers/kb.json` with an md workstation),
keyed per branch. The `avengers-assemble` and `rescue-mission` schemes also end
with a conditional KB Sync that offers the same refresh.

## Spec-driven development: /sdd

**`/avengers-dev:sdd <name> [quick|standard|full]`** keeps the Avengers relay —
crew, tracks, hard gate, KB lifecycle, md workstation — and picks the spec engine
by track:

- **quick** — [OpenSpec](https://github.com/Fission-AI/OpenSpec) with its built-in
  `spec-driven` schema: a short proposal, delta specs and tasks → Thor builds →
  Captain verifies and reviews → archive.
- **standard** (default) — OpenSpec with the plugin's `avengers-sdd` schema, which
  adds a `tests` artifact (one failing test per WHEN/THEN scenario): propose →
  Captain hardens the delta specs → Hulk checks readiness → hard gate → Thor writes
  the failing tests first, then builds → Captain verifies and reviews → archive.
- **full** — hands off to `/avengers-dev:bmad <name> full` (PRD, architecture,
  epics, ATDD).

Archive merges each change's delta specs into the living specs under
`openspec/specs/`. With an md workstation, `openspec/` is a symlink to
`<workstation>/openspec/`. When the project also has BMAD (`_bmad/`), the BMAD KB
check and refresh run around the change; without it, `openspec/specs/` is the KB.

**OpenSpec requirement.** OpenSpec is a separate install; Avengers never installs
it. `/sdd` preflights it and stops with this hint if it is missing or older than
1.13:

```bash
npm i -g @fission-ai/openspec@latest
```

The relay calls `openspec` only through its wrapper
(`skills/sdd/scripts/sdd-openspec.py`), which adds guards OpenSpec 1.13.2 lacks:
it refuses to archive a change with missing or incomplete tasks, fails validation
when `archive` would later refuse the delta, reads archive's JSON result instead
of its exit code, and runs from the workstation when `openspec/` is a symlink
(OpenSpec refuses to init or archive through one). `init` uses `--tools none`, so
no `/opsx` commands or skills are installed alongside the relay.

**Telemetry.** OpenSpec sends anonymous usage telemetry by default. The wrapper
sets `OPENSPEC_TELEMETRY=0` and `DO_NOT_TRACK=1` on every call. Running `openspec`
yourself follows your own environment; leave those variables unset to allow
telemetry there.

**Stores are not used.** OpenSpec Stores share one flat change namespace across
repos and ignore the `store:` pointer when local content exists; the md
workstation gives each repo its own `openspec/` instead.

## md Workstation

Keep a repo's markdown out of the code repo — for example in one central md repo
that holds the docs for many code repos. Run **`/avengers-dev:avengers-workstation`**
(also offered by `avengers-init` and on every `/avengers-dev:bmad` and
`/avengers-dev:sdd` run). The first
time, it asks for an md root; the workstation is `<md-root>/<repo-name>-mds/`. Later
runs, other clones and other worktrees find it automatically, and it asks again
only if the folder is gone.

- **How:** BMAD's `output_folder` (`_bmad-output`) becomes a directory symlink to
  the workstation, and for `/sdd` `openspec/` becomes a symlink to
  `<workstation>/openspec/` — both ignored through `.git/info/exclude`. BMAD config
  stays relative, so the committed config is still portable for the team, and
  every `bmad-*` skill follows the link. A project without BMAD gets only the
  `openspec` link. A tracked `openspec/` is refused like a tracked `_bmad-output`
  (`migrate --link openspec --untrack`, with the same warning).
- **What lands there:** BMAD planning and implementation artifacts,
  `project-context.md`, Hulk specs (`avengers/specs/stories/`; the Target comes
  from `workstation.py spec-target`, and Thor commits a spec in the md repo only
  when it is dedicated and the approved plan says so), the KB marker
  (`avengers/kb.json`), and OpenSpec's `openspec/` (changes and living specs).
  Per-clone relay state stays in `.avengers/`.
- **Keys outside the output folder** (usually `project_knowledge: {project-root}/docs`)
  stay in the repo unless you opt in, per key, to re-point them. Re-pointing edits
  the team's committed `_bmad/*/config.yaml`; a declined key is not asked again.
- **Existing `_bmad-output`:** `migrate` moves it into the workstation. If it is
  tracked in git, `migrate --untrack` is required — once that removal is committed
  and pushed, every teammate who pulls loses their working copy, so agree with the
  team first.
- **md commits:** at the end of discovery, at the design gate and at completion,
  the relay offers to commit the workstation's changes in its md repo, touching
  only that repo's folder. Nothing is ever pushed.
- **Searching:** default `rg`, `grep -r` and `find` (and so a root-level search) do
  not follow the `_bmad-output` symlink. `.claude/rules/avengers-kb.md` tells agents
  where the markdown lives and to search by explicit path (`_bmad-output/...` or
  the workstation path) or with `grep -R` / `find -L`.
- **md commits** warn first when the workstation's git repo is not a dedicated md
  repo (your home directory, or a repo that contains the project).
- **Forks:** the registry (`~/.avengers/workstations.json`) is keyed by the
  normalized remote URL (`origin`, else `upstream`), so a fork gets its own entry.
  A folder-name clash suggests `<org>-<repo>-mds`.
- **Limitation:** `bmad-story-automator` rejects artifact paths that resolve outside
  the repo root, so it does not work with a workstation. The Avengers relay does
  not use it. macOS and Linux only (directory symlinks).

`/avengers-dev:avengers-uninstall` removes the symlinks (including `openspec`),
exclude lines and directory grant, and keeps the workstation contents.

## The Avengers Squad

| Agent          | Role                | When to Use                                          |
| -------------- | ------------------- | ---------------------------------------------------- |
| **IronMan**    | Orchestrator        | Multi-step tasks, coordination, BMAD sequences       |
| **BlackWidow** | Spy / Explorer      | Codebase exploration, pattern discovery, bug tracing |
| **Thor**       | Builder             | Writing code, implementing features, fixing bugs     |
| **Captain**    | Sentinel / Reviewer | Code reviews, quality analysis, security             |
| **Hulk**       | Engineer            | Plan review, pre-flight checks, test coverage        |
| **Vision**     | SDD Conductor       | Conducts `/sdd` (OpenSpec) and `/bmad` (the real BMAD-METHOD) through the crew (quick / standard / full tracks) |

## Equipment System

Equipment adds role-specific instructions. It cannot authorize tool access or expand a mission.

<details>
<summary>Equipment selection example</summary>

```mermaid
flowchart TD
    A["Choose a task"] --> B["Select a role"]
    B --> C["Load equipment instructions"]
    C --> D["Apply within approved scope"]
    B -.-> E["Example · Captain"]
    E -.-> F["Security lens"]
    F -.-> G["Review the candidate for security issues"]
```

</details>

| Agent      | Equipment | Available                                              |
| ---------- | --------- | ------------------------------------------------------ |
| Captain    | Lenses    | `security`, `performance`, `ui-ux`, `adversarial`      |
| Thor       | Toolbelts | `react`, `python`, `go`, `nestjs`, `laravel`           |
| BlackWidow | Goggles   | `architecture`, `detective`                            |
| Hulk       | Gadgets   | `deployment`, `compliance`                             |
| IronMan    | Schemes   | `avengers-assemble`, `rescue-mission`, `bmad-sequence`, `sdd-sequence` |

## Skills

In Claude Code, invoke skills as `/avengers-dev:<name>`:

- **`/avengers-dev:avengers-init`** - Activate the persona + orchestration rules in a project
- **`/avengers-dev:avengers-workstation [status|set|root|migrate|unlink]`** - External md workstation for Avengers + BMAD + OpenSpec markdown
- **`/avengers-dev:bmad [name] [quick|standard|full]`** - Conduct the real BMAD-METHOD through the crew on a chosen track (needs `npx bmad-method install`; see Setup)
- **`/avengers-dev:sdd [name] [quick|standard|full]`** - Spec-driven change on OpenSpec (quick, standard) or BMAD (full); needs OpenSpec >= 1.13 (see Spec-driven development)
- **`/avengers-dev:avengers-test`** - Test runner (auto-detects Jest, pytest, Go test, etc.)
- **`/avengers-dev:avengers-split`** - Quick health check
- **`/avengers-dev:avengers-ssl`** - SSL certificate bundle for proxy environments
- **`/avengers-dev:avengers-checkpoint`** / **`:avengers-resume`** / **`:avengers-log`** - Session state
- **`/avengers-dev:avengers-vibes`** - Avengers-themed spinner verbs
- **`/avengers-dev:tracker`** - Live project progress board: one shared claude.ai Artifact page whose items, status, log and progress live in the artifact's database

### Additional Claude Code tools

| Skill | How it works |
|---|---|
| `avengers-rules`, `enable-ironman`, `disable-ironman` | Manage Markdown rules loaded for a project and switch the persona on or off. |
| `equip-lens`, `equip-toolbelt`, `equip-goggles`, `equip-gadget`, `equip-scheme` | Load the selected [equipment](#equipment-system) instructions for the corresponding role. |
| `git-workflow` | Toggle project instructions for branches, commit messages and pre-commit checks. |
| `debug-session` | Read a Claude Code debug log and report clean, partial or failed execution. |

Type `/avengers-dev:` in the prompt to browse the full list.

## Development

Run the tests from the plugin root with `python3 -m unittest discover -s tests -v`
(Python >= 3.9, git >= 2.32). CI runs the same suite on every pull request; see
[TESTING.md](TESTING.md) for the CI jobs and the debug-session checklist.
`tools/` holds dev-only tooling, such as `tools/make-debug-fixture.py` for building
a debug-session fixture. It is not part of the plugin surface.

## Project Agent Factory and validation

Use `/avengers-dev:avengers-project` in Claude Code or the `avengers-project` skill in Codex.
[Project onboarding](docs/PROJECT-AGENT.md) covers inputs, private bundle creation and supervision limits.
[Offline beta simulation](docs/PROJECT-SIMULATION.md) exercises roadmap recovery with synthetic results.
[Controlled RC lab](docs/PROJECT-RC.md) exercises bounded grants on disposable Git fixtures.
[Project loop](docs/PROJECT-LOOP.md) describes the separate, bounded research workflow.
[Inference broker](docs/INFERENCE-BROKER.md) tests a fixed arithmetic task with an isolated worker.
[Containment checks](docs/PROJECT-CONTAINMENT.md) document the tested execution boundary.
[3.0 qualification](docs/V3-QUALIFICATION.md) records benchmark results, migration steps and open release gates.

## Experimental hybrid graph harness

The optional Codex companion and Claude `/avengers-dev:avengers-fleet` skill
share an operator-approved graph runner with Claude/Codex routing, worktree
isolation, bounded independent review loops and resource-aware scheduling.
See [Fleet](docs/FLEET.md) and [Hybrid Harness](docs/HYBRID-HARNESS.md) for
installation, configuration, limitations and release checks. Native SDD/BMAD
relays remain sequential; authenticated cross-platform validation is pending.
Re-run `/avengers-init` to repair legacy rule imports without replacing settings.

## License

MIT

---

*"I am Iron Man." - Tony Stark*
