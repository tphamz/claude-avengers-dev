# Matched Fleet study and isolated source worker

Base d8f7891. Codex plans and independently reviews, Claude Code implements.
This is a local follow-up to V3-GATES. No publication, deployment, modification
of installed plugins, live project, existing grants or external service.
Keep the original runtime and existing signed grants compatible.

## A. Matched human study (priority)

Build tools/matched-study.py with --help, --preflight and an explicit run
subcommand. One terminal command starts a fresh study on demand. No automatic
decisions. No time limit ticking before the operator runs it. Use the trusted
bundled controlled.py, its isolate(), fleet module, host lock, private storage
and signed records. The study directory is unique and private. Use two fresh
rc.prepare(seconds=600) labs, same starting problem, graph contracts (normalize
only paths, compare initial Git trees), requirements, dependency order, real
Fleet scheduler, OS-restricted rc.adapter, injected left error, one repair,
review and check. Verify at each promotion with rc.verify_result and compare
output Git trees and histories. No live agents in these runs. Choose manual
first. Preflight can prepare and check only, with no approvals or execution.

1. Manual: three true per-mission terminal approvals. Use the stock Fleet CLI
   approve with the exact digest the person entered in /dev/tty, never infer
   consent or manufacture approval events. Use f.new_state and authenticated
   private mission records. No default live executor may run a manual lab
   record even after interruption. Add a narrow fail-closed manual-lab marker
   guard in fleet.py if needed (never allow regular run/recover on those
   records). Schedule only using the same fixed fixture adapter after successful
   approval. Bind deps to preceding verified commits. Use private locks and
   revalidate policy, base, marker, scope, expiry/revocation, heads on use.
2. Project: use rc.grant unchanged (one real terminal grant), then normal
   rc.manage with watchdog via child CLI. No test double in production.
3. In BOTH arms after all technical verification, present each final candidate
   with problem, expected vs actual, exact commit and evidence. Require one
   explicit TTY accept per output (three each). Manual uses stock Fleet CLI
   accept with the actual typed digest. Project uses separate authenticated
   study-only human decisions bound to candidate and grant, never turn these
   into manual Fleet acceptances or edit project missions. Keep product gates
   equivalent. No claiming product approval outside these fixtures.
4. Exactly 3+3 manual decisions and 1+3 project decisions on success. Show a
   concise summary for each decision, display the exact action and full
   digest for copy/paste. Explicit refusal, EOF, mismatch, non-TTY, drift,
   crash or uncertainty must stop without automatic replay. Tell operator
   where partial records are. New run starts separate fresh labs. Report
   admissions separately from output acceptance using actual signed events and
   receipts, no fixed result totals as evidence. Signed final report including
   both lab IDs, decision counts, commits, attempts and matching trees. Distinguish
   tests from observed human evidence. Explain how to run and decline.
5. Add tests/test_matched_study.py with temporary HOME only. Use isolated
   unit-test doubles for terminal input only, never feed answers to a real
   operator session. Exercise successful full sequence, refusal, mismatch,
   interrupted or dirty state and no default executor. Do not change existing
   public behavior or weaken tests.

## B. Delegated worker isolation (independent of A)

Build a narrow source-work qualification path in tools/source-worker.py and
tools/source-boundary.py, with tests/test_source_boundary.py. Reuse the existing
fixture_worker.restrict OS boundary. Move beyond numeric replies: a separate
supervisor retains all Git, signing, credentials, tests and actual writes. An
isolated worker processes only a bounded, typed single-file source replacement
for the real one-file provider trial, no shell, import of candidate, eval, exec
or reading user-selected files. Parse after restriction, pin before/after bytes
and digest, require exact target test_smoke.py and exact single repair (5 to 4).
Worker must never be able to sign, approve, request tools, access network,
spawn, inherit credentials or alter policy. Launch from / with empty env,
isolated Python, closed extra fds, timeout and bounded IPC. Fail closed if
sandbox absent or output malformed. Probe denied accesses with canaries. Do
not weaken or extend the numeric worker privileges. Demonstrate using the
retained real provider receipt and private Git bundle, via an explicit local
argument to a replay subcommand, match its hash and both reviewed commits
against docs/evidence/gates.json before consuming. Use trusted local data only,
avoid checkout, no provider calls, no issuing grants. Verify the repair via
the supervisor independently, exact bytes only. Document the difference
between isolated processing of live-produced artifacts, containment of
provider CLI processes, and a live grant. Do not claim a replay by itself
proves real authenticated CLI isolation. If full CLI containment cannot be
validated here, leave that gate open and document concrete missing controls.

## Validation

Codex runs tests in an isolated HOME, full python3 -m unittest discover -s
tests -v, checks actual CLI preflight without a grant, replays the retained
bundle, reviews every change and reports evidence and open risks. No operator
authority may be exercised by Codex or Claude. No tag or production activation.

## C. macOS CLI containment qualification

Separately test the actual installed CLI executables in a fail-closed offline
profile. No external services or live inference. In a fresh scratch HOME
and cwd, with minimal environment, stdin disconnected and descriptors closed,
verify each binary starts (--version) and cannot see a logged-in identity.
Do not give the worker the supervisor HOME, keys, hooks, tokens, plugins,
writable code or shared files. Require denial of reads and writes outside the
scratch area, launching another program and outbound sockets. Probe the same
policy with a trusted local program, private canary and loopback listener.
No blanket file-data access, networking or default allow. Never retry an
unsandboxed process. Record binary digests, versions and denial outcomes only.
Separate offline containment from live credentialed inference. The latter
requires a separate trusted service, not weakened permissions.
