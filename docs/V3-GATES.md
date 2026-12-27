# Release gate follow-up

[Qualification baseline](V3-QUALIFICATION.md) records the earlier hold. This
report supersedes its evidence for the grant, isolation probes and live smoke.
It does not authorize any user repository or change manual Fleet approval.

## Real grant and comparison

One operator terminal decision on the v1 disposable lab authorized three
missions. Inspection of the authenticated proposal, grant, reservations,
mission states and progress found 11 node attempts and three verified commits.
Left failed once and passed after repair. Right and join passed directly.
The join consumed both verified commits. A second run changed no mission or
progress record. The product remained unaccepted. The original lab ran the
d57b067 implementation in merge 1c217c3. Its grant cannot authorize v2.

The [redacted counts](evidence/gates.json) compare that grant with three
historical signed manual missions. Both sets had two single-pass builds and
one repair with a second review. Each candidate passed its own check. The
manual history had three approvals and three separate acceptances. The lab
used one grant and zero acceptances. Only admission is comparable. These
were different workloads, so this is not a measured reduction in human
actions under identical product gates.

To reproduce with private records, use Python 3.9+ in the original account.

```sh
python3 -I -B tools/compare-admissions.py "$LAB_DIRECTORY" "$FIRST" "$SECOND" "$THIRD"
python3 -m unittest discover -s tests -p test_admission_comparison.py -v
```

The second command prepares the same three frozen v2 contracts for both
entry paths. Manual Fleet rejected each unapproved proposal before execution.
This measures required admission gates only. The controlled test suite
executes the same templates using an isolated terminal double. A controlled
comparison of actual human decisions needs a real manual operator for each
mission and equivalent product acceptance on both sides. Do not have an
agent impersonate the operator.

## Isolated numeric workers

The lab supervisor retains the Git handles, grant and signing keys. It launches
a fresh isolated Python interpreter per calculation or review with no inherited
credential environment, working directory / and only standard pipes. A trusted
bootstrap loads its libraries before restricting the process and reading a
small numeric request. macOS uses the system sandbox library with default
denial. Linux requires libseccomp.so.2 and permits only a small syscall set for
pipe I/O, memory management and termination. Unsupported platforms and
bootstrap failures stop the task. Existing v1 records stay readable with
their original checkout. Use a fresh v2 lab for new work.

The boundary tests check a private canary for denied reads and writes, a
denied loopback connection, credential removal and refusal of a missing worker.
The supervisor checks numeric results independently and retains all fixture
writes and the final check. The seeded defect is injected by the supervisor.
This is a trusted bootstrap and fixed numeric protocol. It does not contain
arbitrary local CLI agents or protect against a hostile account owner, a
modified bootstrap, key rollback or a compromised supervisor. Do not expand
the fixture grant to cover shell commands, user projects or infrastructure.

## Live provider trial

Live tools were run on 16f6190 in private disposable Git worktrees. Before
launch, login status reported ChatGPT for Codex and Claude Max for Claude Code.
API key variables were unset. Cost and tokens were not measured. A trusted
profile remains necessary. User hooks and permissions can apply. The Claude
file-edit wrapper is specific to --allow-smoke-edit. Codex uses its normal
workspace sandbox. Neither interactive provider runs inside the numeric worker.

The Claude builder passed the single-file smoke. In a separate trial a fresh
tool-free Claude session rejected an incorrect assertion. Codex repaired it.
The runner checked exact committed bytes and ran the test in isolated Python.
A second tool-free Claude session passed the corrected commit. Both reviewers received the entire
one-file source in fresh non-Git directories. The final trial used neutral
commit titles, checked login modes and refused explicit provider overrides.
It supersedes an earlier trial in which commit history could hint at the defect.
Authentication status is not a billing attestation. Managed settings and local
provider configuration are still trusted. This checks cross-provider
repair in a dedicated smoke driver, not autonomous delegation by Fleet.

Repetition consumes quota and requires authorization. Use new private output
directories. Keep bundles outside the checkout and do not publish user logs.

```sh
python3 -I -B tools/smoke-fleet-provider.py claude --allow-smoke-edit --evidence "$OUT/claude"
python3 -I -B tools/smoke-fleet-provider.py codex --repair --evidence "$OUT/codex"
```

Both private bundles were verified, cloned and checked with Git fsck.
Published digests identify those artifacts. They are not provider attestations.
## Matched operator follow-up

The [study](MATCHED-STUDY.md) on 7c70b8c recorded six manual decisions
(three admissions and three output acceptances) and four project decisions
(one grant and three output acceptances). An independent recount from the
private authenticated records reproduced the report. Both arms produced
4, 9 and 13 with identical trees, attempts and review histories. Both
repaired the first rejected answer. This is one manual-first observation
on fixed fixtures with no live calls. Terminal input does not attest identity.
The private report digest is
`95c40ba5837620765e2aad808080c2eeb8235ed147d72cc90d746efc233fce06`.

The [offline CLI check](CLI-BOUNDARY.md) found no logged-in identity for either
client in an isolated home. Real delegated development remains unqualified.
No production deployment or package version bump.

The [inference broker](INFERENCE-BROKER.md) passed one live fixed arithmetic
repair per provider. The CLI stays in the trusted supervisor. Its endpoint
routing and arbitrary project workloads remain outside this evidence.
