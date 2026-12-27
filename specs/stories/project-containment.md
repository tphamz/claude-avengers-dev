# Project execution containment qualification

Verify a disposable project with multiple dependent source edits and hostile
fixture checks under real OS restrictions. Extend the evidence beyond #29
without extending authority. No production switch, user project, paid work,
provider requests, secret access, Git publication, grant or auto-acceptance.

## Graph and split

Codex owns plan and independent verification. Claude Code implements the
following new files only. Use Python 3.9+ stdlib on macOS and Linux.
- tools/project-cell.py is a one-shot interpreter. Reuse fixture_worker.restrict()
  before reading stdin or running any fixture. Minimal env, closed descriptors,
  isolated flags, bounded input and output, CPU and wall time, fresh process per
  invocation. Fail closed if unsupported. Never execute untrusted input in the
  parent. Only bundled fixtures. No external source or command flag.
- tools/project-containment.py runs the offline graph. Two independent
  transformations of a synthetic project (e.g. normalize scene labels and
  calculate frame spans) feed an integration node. Use separate Python source
  files, immutable independent acceptance vectors in supervisor, bounded exact
  data-only replies. No eval in parent. Compare against pinned expected source
  hashes and results, never trust a worker verdict. Reject stale bases, forged
  paths, changed checks, duplicate output fields, invalid types, missing parents
  and replay across nodes. Inject one failing candidate, retry only that node,
  retain passed sibling. Supervisor alone stages verified bytes in private temp
  space. Verify final tree and dependency hashes. Avoid invoking Git on untrusted
  data. No signing credentials in workers.
- Run real denial probes from fixture code for read/write/create outside scope,
  network, process launch, credentials, inherited descriptors, tampering with
  sibling and checks. Verify canaries independently. Include malformed, excess
  output and nonterminating cases. Reject a weakened boundary. No destructive
  payloads, no actual external traffic. A failed check stops qualification.
  Summary JSON contains digests (including code and policy), graph evidence,
  failures/repair, probe results, zero live calls and release held. No raw
  streams, host paths or secret data.
- tests/test_project_containment.py covers above including negative tests.
  docs/PROJECT-CONTAINMENT.md records reproduction, limits and next gates.
  Distinguish controlled fixture evidence from real workload authorization.
  No promises of arbitrary hostile Python containment, memory exhaustion
  safety, domain enforcement or provider isolation. Real project promotion
  still requires isolated execution infrastructure and valid Fleet authority.

Codex reproduces the probes, checks code paths, runs full unittest discovery
and GitHub CI. Merge the verification tooling only on a clean review.

## Integration criterion

Use the existing Fleet test harness with disposable Git worktrees and synthetic
provider responses. Drive the restricted checks through Fleet's actual scheduler.
Verify independent admissions, a local repair without rebuilding the sibling,
real integration of both verified commits, and a negative case where a failed
boundary prevents integration. Use test state only, with no operator grant.
This anchors the result to harness, review loop and dependency graph behavior.
