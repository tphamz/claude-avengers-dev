# Controlled Project Agent RC

This experimental POSIX lab only authorizes arithmetic fixtures. The separate
[AnimeCore supervisor](ANIMECORE.md) uses a different grant and storage namespace.
Use a trusted checkout, system Git, Python 3.9+ and a private local account.
No existing repository, imported plan, paid provider, shell command, external
service or production target is eligible. The alpha planner and beta simulation
cannot issue grants. Ordinary Fleet approval and acceptance remain separate.

## Operator walkthrough

From the checkout, prepare a disposable fixture and inspect the exact proposal
at the terminal. A test double supplies the terminal decision only in unit tests.

```sh
rc=plugins/codex/skills/avengers-project/scripts/controlled.py
lab=$(python3 -I -B "$rc" prepare --missions 3 --seconds 300)
python3 -I -B "$rc" grant "$lab"
python3 -I -B "$rc" run "$lab"
python3 -I -B "$rc" status "$lab"
```

Only the operator should enter the displayed grant challenge. No agent may do
this on their behalf. The lab contains real local Git objects and three separate
worktrees under ~/.avengers-controlled. A local arithmetic builder deliberately
makes one error. A deterministic reviewer checks the committed file. Fleet
attributes the finding, schedules one repair and requires another review.
The join adds the outputs of both verified candidates by commit ID. The check
label in the frozen graph selects a built-in equality check. It never becomes
an executable. Codex and Claude routing labels exercise Fleet accounting with
local substitutes. They do not indicate authenticated sessions. Completion
is technical only. No branch is published, merged to main or accepted.

The grant covers the complete fixed graph set, repository, anchor, metadata,
tool fingerprints, output path and check logic. The default lifetime is one
hour from preparation. The shorter execution deadline starts on first run
and includes pauses. Select 1–3 missions and 1–600 seconds at preparation.
A single shared host slot and 5 + 3 + 3 worst-case node attempts are reserved
incrementally. Reservations survive restarts. A lower mission limit stops
the sequence early. Use a fresh lab after exhaustion. Tokens are unknown
and provider calls and external spend are zero.

Use pause, resume, revoke or recover in place of status. Pause drains admitted
work. Revocation blocks subsequent admission and promotion. Recover rechecks
signed evidence and can promote a finished mission after an interrupted
checkpoint. An in-flight node with no durable result stops for inspection.
Never replay it blindly. Status is a historical snapshot, not revalidation.
Inspect the private *.mission records for exact checks, histories and commits.
Keep the lab ID when restarting. Revocation is terminal under normal operation.

## Limits

The CLI clears inherited provider and Git settings, disables hooks, and
checks the original history. Its deadline watchdog ends the supervisor. An
already running Git subprocess may still finish and must be reconciled.
The trusted account controls code, local keys, terminal and files. Local
authentication, terminal confirmation and worktrees cannot prevent same-user
forgery, rollback or concurrent malicious filesystem mutation. Do not expose
the lab to untrusted workers. A separate supervisor identity, isolated tools,
verified live provider adapters and a real operator trial remain release gates.

The separate operations.py contract is tested only against a local fake.
A persisted intent precedes submission. Unknown outcomes require lookup,
conflicts stop, and a retry after confirmed absence requires a deduplicating
adapter and renewed policy validation. No automatic cleanup or general
exactly-once guarantee is provided.

## Lab v2

The [release gate follow-up](V3-GATES.md) describes numeric worker isolation,
the Linux libseccomp dependency, grant invalidation and the new live trial.
Use the original version for historical v1 evidence. Never transfer grants.
