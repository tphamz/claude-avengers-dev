# Project containment qualification

`tools/project-containment.py` builds a synthetic three-file project in restricted
one-shot processes and checks that hostile fixtures are denied. It is offline. It makes
no provider call, runs no Git command, reads no user project and issues no grant.

This is evidence about bundled fixtures. It does not authorize a real workload.

## Reproduce

Needs Python 3.9 or later on macOS, or on Linux with `libseccomp.so.2`.

```
python3 tools/project-containment.py run
python3 -m unittest tests.test_project_containment -v
```

The JSON summary goes to stdout and nothing is saved. Exit 0 means every check passed.
Exit 1 means the run was blocked, with the reason on stderr. Invalid arguments exit
with 2. There is no unrestricted fallback: without the OS sandbox, the run is blocked.

## What runs

1. **Probes.** A fixture inside a cell (`tools/project-cell.py`) tries to read, write,
   create and list files outside its scope, read a fake credential file, change a sibling
   source and the checks, reach local TCP and UDP receivers, fork, and start a program.
   Each attempt must fail with `EPERM`. The cell must also have no secret-like
   environment names and no inherited canary descriptor. The supervisor then checks the
   canary files and receivers itself.
2. **Hostile cases.** Malformed output, a duplicate field, excess output and an endless
   loop must each be refused for the expected reason.
3. **Graph.** `labels` and `spans` are independent edits. `timeline` depends on both.
   The first `spans` candidate has a planted off-by-one error. The supervisor must
   reject it, retry only `spans`, and keep the accepted `labels` result.

Any other failure stops the run. Nodes run one at a time.

## Who is trusted

| Part | Role |
|---|---|
| Supervisor | Holds the base, reviewed sources and acceptance vectors. Alone writes the staged tree, in a private temporary directory. Never executes project source. |
| Cell | Fresh process per request, with an empty environment passed to it, bounded input and CPU time. Enters the sandbox before reading the request. Runs bundled fixtures only. |

A request carries digests and check inputs, never source, commands or expected answers.
The supervisor ignores any claim of success. It accepts a reply only if it is bound to
the current node, attempt, path, base and request, and if both the source and the
results equal the pinned answers. Expected sources are pinned as exact bytes in the
supervisor, and the reported digests are derived from them.

## Summary fields

| Field | Content |
|---|---|
| `code_sha256` | Supervisor, cell and `fixture_worker.py`, which holds the sandbox policy |
| `checks_sha256`, `base_tree_sha256`, `final_tree_sha256` | Checks and project state |
| `probes`, `hostile` | Observed denials and refusal reasons |
| `graph`, `failures` | Attempts, input digests, source digests and the planted failure |
| `live_calls`, `grants_issued`, `release` | Always 0, 0 and `held` |

The summary leaves out raw output, source and host paths.

## Limits

- Candidates are fixed and bundled. No model wrote them during the run, so this says
  nothing about provider behavior or provider isolation.
- The result does not cover arbitrary hostile Python, interpreter or kernel flaws, or
  native extensions.
- CPU time, wall time, input and output are bounded. Memory is not.
- All network access is denied. Allowing selected domains is neither built nor tested.
- Direct `exec` without a fork is not probed. Fork and spawn are.
- Fixture code shares a process with the code that writes the reply, so a cell can lie.
  That is why the supervisor compares against its own answers. Real work has no pinned
  answer, and needs independent checks in a separate restricted process.
- The supervisor trusts its own user account, Python installation and checkout.
- macOS `sandbox_init` is deprecated by Apple. Repeat the check after an OS or Python
  update.

## Next gates

Release stays held. Before any real project work:

1. Codex reproduces the probes, reviews the code paths and runs full test discovery, and
   CI passes on Linux and macOS.
2. Isolated execution infrastructure is chosen and qualified, including memory and disk
   limits and any network rules the work needs.
3. The operator grants valid Fleet authority for that exact work. This tool cannot issue
   or imply it.

## Fleet integration coverage

Run `python3 -m unittest discover -s tests -p test_fleet.py -k project_cell -v`.
These two offline tests use the Fleet scheduler and actual temporary Git
worktrees. The provider responses and approval state are test doubles.
The scheduler admits both builds together. Review rejects the first frame
span, then the second candidate gets a fresh review. Each check repeats the
OS probes and compares the committed file with pinned bytes before using its
bundled equivalent in a fresh cell. The integration check exercises the
timeline against both merged inputs. Adding an unexpected line to the label
source fails its check and prevents any merge, while the sibling finishes.
This adapter exists only in tests. It does not authorize arbitrary check
commands in a live mission.
