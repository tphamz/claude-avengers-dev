# Avengers Dev

[![tests](https://github.com/tphamz/claude-avengers-dev/actions/workflows/tests.yml/badge.svg)](https://github.com/tphamz/claude-avengers-dev/actions/workflows/tests.yml)

An Avengers-themed agentic workflow plugin for Claude Code. Avengers, assemble!

## Installation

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

| Agent      | Equipment | Available                                              |
| ---------- | --------- | ------------------------------------------------------ |
| Captain    | Lenses    | `security`, `performance`, `ui-ux`, `adversarial`      |
| Thor       | Toolbelts | `react`, `python`, `go`, `nestjs`, `laravel`           |
| BlackWidow | Goggles   | `architecture`, `detective`                            |
| Hulk       | Gadgets   | `deployment`, `compliance`                             |
| IronMan    | Schemes   | `avengers-assemble`, `rescue-mission`, `bmad-sequence`, `sdd-sequence` |

## Skills

All skills are namespaced — invoke as `/avengers-dev:<name>`:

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

Type `/avengers-dev:` in the prompt to browse the full list.

## Development

Run the tests from the plugin root with `python3 -m unittest discover -s tests -v`
(Python >= 3.9, git >= 2.32). CI runs the same suite on every pull request; see
[TESTING.md](TESTING.md) for the CI jobs and the debug-session checklist.
`tools/` holds dev-only tooling, such as `tools/make-debug-fixture.py` for building
a debug-session fixture. It is not part of the plugin surface.

## Project Agent Factory (alpha)

Use `/avengers-dev:avengers-project` in Claude Code or the `avengers-project` skill in Codex.
[Project onboarding](docs/PROJECT-AGENT.md) covers inputs, private bundle creation and supervision limits.
[Offline beta simulation](docs/PROJECT-SIMULATION.md) exercises roadmap recovery with synthetic results.
[Controlled RC lab](docs/PROJECT-RC.md) exercises bounded grants on disposable Git fixtures.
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
