# Project loop

Experimental, macOS, Python 3.9+. Works with any clean Git project that tracks a root
`AGENTS.md` or `CLAUDE.md`. One operator decision covers a small backlog of
engineering research notes. The supervisor then generates one Fleet mission after
another, each starting at the last verified candidate. Codex builds each note and
Claude reviews it, through `note_provider.py`.

Files that Git ignores can also stop `prepare`. Examples are an ignored `AGENTS.md` or
`CLAUDE.md` anywhere, such as in `node_modules`, and the ignored
`.claude/rules/avengers-dev.md` that `/avengers-init` writes. If this happens, make a
separate clean clone of the project and use that as the source.

The only output is new UTF-8 text files in a private clone. The supervisor never
runs generated text, writes to the source repository, pushes, merges, publishes or
accepts. Ordinary Fleet approval and acceptance, and the controlled lab, are separate.

## Backlog

```json
{"version": 1, "policy_files": ["handbook/rules.txt"], "objectives": [
  {"id": "cache-notes", "brief": "Summarize cache tradeoffs.", "requires": []},
  {"id": "cache-plan", "brief": "Outline a measurement plan.", "requires": ["cache-notes"]}
]}
```

- `policy_files` (optional): exact relative paths of further policy files to pin and show
  at `grant`. Each must be a unique, tracked, regular file of at most 256 KiB. Links,
  traversal and names that look sensitive are refused, as are most hidden paths.
- 1 to 8 objectives. No other fields are allowed.
- `id`: lowercase slug, at most 48 characters. The note is `docs/engineering/<id>.txt`,
  which must not exist yet.
- `brief`: one printable line, at most 2,000 characters. It is sent to both providers,
  so it must be safe to disclose. Text that resembles a secret is refused.
- `requires`: IDs of earlier objectives. Their verified text is sent as context.

## Operator steps

```sh
loop=plugins/codex/skills/avengers-project/scripts/project_loop.py
python3 -I -B "$loop" prepare /path/to/project backlog.json   # prints the home
python3 -I -B "$loop" grant HOME
python3 -I -B "$loop" run HOME
python3 -I -B "$loop" status HOME
```

`HOME` is the `home` value that `prepare` prints, or its last path component. Only the operator may type the
grant challenge. No agent may do it for them. This is a policy, not a technical barrier:
a local agent or script can imitate the terminal that `grant` checks for.

`prepare` needs a clean, full (not shallow) Git root with a tracked `AGENTS.md` or
`CLAUDE.md`. It refuses local Git filters, lazy remotes, replace refs and grafts.
It also refuses submodules, committed or only staged, because a Git status check can
run filter commands from a submodule's own configuration.
It copies the history of HEAD only, with no remote, hooks or shared objects, to
`~/.avengers-controlled/loop-<random>`.

`grant` shows the full contract: source commit, policy files, backlog, data
transfers, limits, tool and provider fingerprints, risks and policy dispositions.
`review_lines` lists policy lines that need attention. These are hints from a
pattern matcher. Read the policy files, and do not grant if one forbids these
actions. A file marked "not classified" must be read in full.

Preparation and execution stop if an untracked file matches a discovery pattern, including files ignored by Git but not files inside an ignored nested repository. Use a clean checkout with the governing rules tracked. Each policy file is limited to 256 KiB.

Policy files found automatically are `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md` and
`CLAUDE.local.md` at any depth,
`.claude/rules/`, root `BACKLOG.md` and `PLANS.md`, and Markdown, JSON, YAML or TOML
files in the root or a first-level folder whose name contains policy, governance,
state, status, roadmap or budget. Name rules kept elsewhere in `policy_files`.
Only tracked files are pinned by the commit. Unmatched local rules are outside discovery and must be checked separately. At most 64 policy files in
total, all regular files. A linked `AGENTS.md`, `CLAUDE.md` or `.claude` folder is refused.
Other linked folders are not searched for rules. List such files in `policy_files`, by
their real path, only if they are tracked regular files.

| Command | Effect |
|---|---|
| `pause` | Use from a second terminal to finish the current mission, then stop |
| `resume` | Rechecks all evidence, clears the pause and continues |
| `revoke` | Permanent. Stops at the next guard, but cannot recall a request already sent |
| `status` | Prints saved progress. It does not recheck evidence |

## Limits and stops

- The grant works once and expires 24 hours after `prepare`.
- `--seconds` sets the wall budget, at most 3,600. It starts at the first run and
  includes pauses.
- Each mission reserves two provider invocations before it is created. The supervisor
  never retries. Notes are limited to 16 KiB.
- One grant can be active per project. Clones that share root commits count as the
  same project. One host lock is shared with Fleet.
- `prepare`, `grant`, `run` and `resume` recheck the source, clone, tools and providers.
  `run` and `resume` repeat this before each mission and around each provider call, and
  also recheck the grant. `status`, `pause` and `revoke` recheck none of these.

Ctrl-C requests a pause but may also interrupt foreground Git and freeze the grant. Use `pause` for a graceful stop.
SIGTERM, or SIGHUP from a closed terminal, stops the running client and ends the
supervisor at once. Under `nohup`, SIGHUP stays ignored. An interrupted mission is frozen.

A FAIL, a provider error, a failed check or an interrupted mission freezes the
project. Nothing is replayed. Inspect the `*.mission` record, `revoke`, and prepare a
new project. If only the promotion was interrupted, `run` reuses the finished evidence.

## What a verified note means

The review is bound to the exact commit. The trusted check confirms one added regular
file, its bytes and its parent commit. It does not test facts, and no executable
code is checked. The operator must still review every note and commit.

## Known limitations

- Any process of the same user can forge or roll back local state, or delete the
  revocation file. Use a trusted machine and a trusted source.
- The deadline watchdog stops the running client and ends the supervisor at once. A
  request that was already sent may still finish at the provider.
- SIGKILL cannot be handled. After it, or after another signal not named above, a running
  client continues without a time limit.
- Provider calls need macOS, native clients and subscription logins. The clients are
  trusted, not contained. Codex may retry a request internally. It may also add the
  operator's global `AGENTS.md` or `AGENTS.override.md` to a request. See the header of
  `note_provider.py` for client selection and further limits.
- Secret detection is a pattern match. It can miss secrets, and it can freeze a
  project over harmless text such as `token: 5`.
- Each mission checks out the full project tree. Large repositories need the disk space.
- With `core.splitIndex` set, Git may still update the modification time of the source's
  shared index file. Its bytes do not change.
- Instruction files inside an ignored nested Git repository are not discovered.
- Homes are never deleted automatically. Do not delete a granted home before its grant
  expires, even if it was revoked or finished. A new grant for that project is refused
  until then.
- A supervisor that is killed, or stopped by its deadline or a signal, can leave
  `note-provider-*` folders in the system's temporary folder.
