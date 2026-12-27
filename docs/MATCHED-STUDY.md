# Matched study and isolated source worker

Follow-up to the [release gates](V3-GATES.md). Neither tool authorizes a user
repository, publishes work or changes ordinary Fleet approval. This page has
instructions, not results. No operator study result is recorded here.

## Run the study

Use a trusted checkout, Python 3.9+, system Git, macOS or Linux with
libseccomp.so.2, and your own interactive terminal.

```sh
python3 -I -B tools/matched-study.py --preflight   # optional: no decisions, no missions
python3 -I -B tools/matched-study.py run
```

Nothing is timed until you start `run`. Each run prepares two new labs with the
same problem, graphs, limits and order. Labs expire one hour after preparation,
which includes the time you spend reading. Each arm also has 600 seconds of
execution time. Time spent at the manual prompts does not count toward that.

| Step | Your decisions |
|------|----------------|
| Manual arm, before each mission | 3 approvals |
| Manual arm, after all three are verified | 3 output acceptances |
| Project arm, before any mission | 1 grant |
| Project arm, after all three are verified | 3 output acceptances |

Each prompt gives a summary and one exact line with a full digest. Read it, then
type or paste that line. The project grant prints the full frozen policy first.
Only the operator may answer. Agents must not enter or feed these lines.

**To decline,** press Enter or type anything else. End of input, a wrong
digest, Ctrl-C, a missing terminal, changed files, revocation or expiry also
stop the study. Nothing is retried or replayed. The tool prints the study and
lab directories under `~/.avengers-controlled`. Keep them for inspection and
use `run` again for a completely fresh study.

A manual lab record left approved or interrupted cannot be executed by the
Fleet `run` or `recover` commands in this checkout. The digest you type for a
manual approval or acceptance covers the lab marker, the study, the sequence,
the input commits and the ordinary graph digest. Fleet copies that do not know
the marker compute a different digest and refuse the record as altered.
Digests of ordinary missions and project grants are unchanged.

## What the report shows

A finished study writes a signed `report` in the study directory and prints it.
Counts come from signed mission events, the grant and the acceptance records.
Admissions and output acceptances are separate. The report also has both lab
IDs, commits, attempts, reviews and per-commit trees. Commit IDs differ between
arms because of timestamps and base commits. Trees and histories must match.

- `rejected` lists each commit that failed review. It is checked against the
  build, review and repair records and must be the Git parent of the repair.
- Manual acceptances are stock Fleet acceptances in the manual lab. The mission
  digest is fixed before the build, so it does not contain the output commit.
  Fleet checks that commit when you accept, and the signed study record ties
  the digest you typed to it.
- Project acceptances are study-only records tied to the grant, commit and
  signed mission. The project missions stay unaccepted.
- Acceptance covers these fixtures only. It is not product approval.
- The order is always manual first, so learning and fatigue are not controlled.
  One run compares decision counts. It does not measure speed or quality.
- Local signatures cannot identify who typed. The unit tests use a terminal
  double in a temporary HOME, and their output is never human evidence.

## Source worker replay

```sh
python3 -I -B tools/source-worker.py probe
python3 -I -B tools/source-worker.py replay "$PRIVATE_EVIDENCE/codex"
```

The directory must be private and contain the retained `result.json` and
`candidate.bundle` as regular files. Links, pipes and devices are refused. The supervisor matches the receipt, bundle hash and both
reviewed commits with [gates.json](evidence/gates.json) before Git reads the
bundle. It reads the two sources without a checkout.

A fresh worker enters the existing OS sandbox before it reads the request. It
can only reduce `test_smoke.py` to one typed replacement of 5 with 4. The
supervisor requires the exact expected reply and bytes, and makes the only
write, to a private temporary file. It does not execute the source. Canaries
check denied file reads, writes and creation, network, fork, spawn, inherited
credentials and an inherited descriptor. A missing sandbox, timeout, oversized
or unexpected reply stops the replay.

Three different claims:

1. **Isolated processing of live-produced artifacts.** This is what a successful
   replay shows, for one fixed file and one known repair.
2. **Containment of provider CLI processes.** Not shown. The Codex and Claude
   processes that produced the bundle ran outside this worker. **This gate
   stays open.**
3. **A live grant.** Not issued or exercised. A replay authorizes nothing.

Controls still missing before the second gate can close:

- a separate OS identity or VM for the CLI, without the supervisor's HOME,
  signing keys, Git metadata or terminal
- network egress limited to the provider, enforced outside the CLI
- a short-lived, narrow provider credential supplied by a broker, not the
  user's login profile
- control of managed settings, hooks, plugins, MCP servers and child processes
- a disposable filesystem with only a typed patch returned to the supervisor
- denial canaries run inside the real authenticated CLI session, with resource
  limits and confirmed cleanup

The account owner, checkout, Python, Git and supervisor remain trusted. The
worker does not protect against a hostile account owner or a kernel exploit.
