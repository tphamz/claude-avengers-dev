# PR 22 fix round: close the three review-coverage findings

## Objective
Close the external reviewer's three findings on PR 22 (config-hidden diff changes, replace refs and grafts, Unicode alias of the writer branch) and report SHA-256 repositories explicitly, so a fleet review cannot silently omit changes.

## Scope

**Files to Create/Modify/Delete**
- `plugins/codex/skills/avengers-mission/scripts/fleet.py` — inventory, history pin and refusal, writer-ref identity, SHA-1 check
- `tests/test_fleet.py` — tests below
- `docs/FLEET.md` — limits, inventory, evidence, pin, SHA-1 only

New commits on `claude/fleet-review-coverage` after `f2a66c0`; no amend, no force-push.

## Design & Structure
Four small functions in `fleet.py`: `review_inventory`, `pin_history`, `require_original_history`, `same_branch`. No new module. `format` and `delivery` in the evidence exist for the deferred paged delivery.

## Acceptance Criteria
- [ ] The reviewer context carries a runner-computed inventory from `git diff-tree -r -z --raw --no-renames --ignore-submodules=none --no-ext-diff --no-textconv <base> <candidate>`, with full object IDs, modes, status, `gitlink` and `binary` (from `--numstat -z`); numstat and raw path sets must match or the review blocks.
- [ ] Limits: 500 entries and 131072 bytes, measured on the canonical compact JSON that is also the form placed in the provider request. Over either limit the review blocks before the reviewer is called, with count, size, digest and a split instruction; no verdict stored, no repair.
- [ ] An inherited range (review base to writer start) over a limit is refused at `init`.
- [ ] The prescribed command is `git --no-replace-objects diff --no-ext-diff --no-textconv --ignore-submodules=none --no-renames --no-relative <base> <candidate> --`.
- [ ] The review result stores `inventory = {format, base, candidate, delivery, total, included, bytes, digest}` with `included == total`.
- [ ] `pin_history()` sets `GIT_NO_REPLACE_OBJECTS=1`, `GIT_GRAFT_FILE=os.devnull + "/grafts"` (a path that cannot exist, so Git prints no grafts hint) and drops `GIT_REPLACE_REF_BASE`, at the top of `main()` and `schedule()`.
- [ ] `init`, `approve`, `run` and `accept` refuse an inherited `GIT_REPLACE_REF_BASE`, or a `GIT_GRAFT_FILE` other than the runner's own value or a bare `os.devnull`.
- [ ] `require_original_history` refuses any `refs/replace/` ref or a non-blank, non-comment `<git-common-dir>/info/grafts` (read directly, never via `--git-path`) at `init`, `approve`, `schedule()` entry before any state mutation, before each review, after the reviewer returns, and at `accept`. `status`, `pause` and `recover` are not refused.
- [ ] `accept` is refused under an inherited redirection, a replace ref or a grafts entry, and leaves the mission `verified`.
- [ ] The reviewer is told that `binary` is Git's local classification, never to skip a `binary` entry, to check each side's size by object ID and read it in full only when it is text of a reasonable size, and that a side whose mode is `160000` is a submodule commit, not a blob. A finding on a path Git classifies as binary, including a text file forced binary by attributes, is never auto-repaired and goes to operator triage.
- [ ] A run blocked at `schedule()` entry leaves the stage `approved` or `paused` and runs once the cause is removed.
- [ ] Each writer HEAD must equal, byte for byte, a name listed under `refs/heads/`, at `init` and `approve`; `same_branch` (NFD, casefold, NFD) is the anchor comparison. Each rule has its own message.
- [ ] A non-SHA-1 repository is refused at `init` before `normalize()` with "SHA-256 repositories are not supported".
- [ ] Docs state the limits, that bytes bind first for long paths, that evidence shows what was sent and not what the model read, that check commands run under the pin, and that provider propagation is not verified by a live run.

## Tasks
- [ ] Implement the inventory, limits, evidence and prompt change; compact separators for the context in `agent_call`; the `init` pre-check.
- [ ] Implement `pin_history`, the inherited-variable refusal and `require_original_history` at the listed call sites.
- [ ] Implement the exact-ref rule and `same_branch`; put the SHA-1 check ahead of `normalize()`.
- [ ] Tests, finding 1: textconv; `diff.ignoreSubmodules=all`; `.gitmodules ignore=all`; binary; tab and newline names; 500 against 501 with bytes patched high; long names over the byte limit; a gitlink or binary entry over the limit never dropped; inherited range refused at `init`; the prescribed command executed in the hostile repo; evidence through `execute_on_worktree` with both fake CLIs; canonical string present in the captured prompt.
- [ ] Tests, finding 2: replace ref at `init`, `approve`, `run`, after approval before review (zero reviewer calls) and during review (verdict not accepted); grafts file through the CLI; comment-only grafts passing; inherited variables refused; `status` and `recover` working; blocked run resumable; the pin restoring original parents; both variables reaching the fake provider and a check command.
- [ ] Tests, finding 3: pure `same_branch`; NFD `base_ref` against an NFC writer branch on every platform; case-alias and normalisation-alias HEAD tests behind real volume probes, each asserting its own message.
- [ ] Test, SHA-256: refusal with a 64-hex `start`, skipped if Git cannot create the repository.
- [ ] `setUp` clears the three Git variables after the `HOME` patch.
- [ ] Update `docs/FLEET.md`.

## Engineering Notes (Hulk)
- `diff.ignoreSubmodules` and textconv do not affect `diff-tree`; only the `.gitmodules` case exercises the runner-side flag.
- `--git-path info/grafts` returns the pinned path under the pin, not the real file.
- The exact-ref rule alone does not close the alias class: a packed and a loose spelling can both be listed. `same_branch` is required.
- Not verified: Git 2.31 and 2.39.5, live providers, prompt size at the limit, Linux and case-sensitive volumes.
- Out of scope: paged inventory delivery, failed-check repair attribution, SHA-256 support, the manual gate in `harness.py` (its review prompt still names plain `git diff`).

## Status
- [x] Spec approved by user

## Round 2: re-review findings at f382eb8

### Objective
Close the external reviewer's two re-review findings: a path the reviewer saw as binary could still be auto-repaired, and version 2 state from earlier builds of this PR could be advanced under the old review policy.

### Scope

**Files to Create/Modify/Delete**
- `plugins/codex/skills/avengers-mission/scripts/fleet.py` — repair veto, review-policy revision, approval recompute
- `tests/test_fleet.py` — tests below; four existing tests change (see Engineering Notes)
- `docs/FLEET.md` — repair veto, compatibility, approval
- `specs/stories/pr22-fleet-review-coverage-fixes.md` — this section, appended

New commits on `claude/fleet-review-coverage` after `f382eb8`; no amend, no force-push.

### Design & Structure
No new module. `REVIEW_POLICY` is a second revision axis beside `GRAPH_VERSION`: the graph format is unchanged, so graph files stay valid and the next policy change is one constant. The policy check is one function used by `load_verified` and `schedule()`. `unrepairable` is stored evidence; triage uses the in-memory result and is never re-run from disk.

### Acceptance Criteria
- [ ] The review result stores `unrepairable`: the sorted inventory paths flagged `binary` or `gitlink` as sent to the reviewer, `[]` when none.
- [ ] A finding whose path matches an `unrepairable` path under `fold()` (so also in another Unicode normalisation or case) is never auto-repaired; reason `path is binary or a submodule in the review range; no line check`.
- [ ] A finding on a path whose unit diff is binary is never auto-repaired; reason `path is binary in the unit diff; no line check`. Detection adds no Git call and no `--text`.
- [ ] The unit hunk check and the all-or-nothing rule are unchanged. The veto runs immediately before the hunk check; other reasons keep their text.
- [ ] A review result without `unrepairable` escalates through the normal triage path; no task is left `running`.
- [ ] New writer proposals record `review_policy`, bound into the proposal digest. A state without it keeps its previous digest (frozen test with a golden value from `f2a66c0`).
- [ ] `approve`, `run` and `accept` refuse a version 2 writer state whose `review_policy` is absent or not the current integer, without rewriting the file. `schedule()` refuses it too. `status` always works; `pause` and `recover` work on a running state. No-writer missions are unaffected. Version 1 keeps its own message.
- [ ] `approve` recomputes every writer's review base from the pinned anchor commit and the recorded start under the pinned history view, and refuses with `Review base changed since proposal; re-propose` unless the whole mapping equals the signed `review_bases`.
- [ ] Docs describe the veto (both sides, alias matching), the re-proposal requirement for every earlier build of this PR including `f382eb8` and how to re-propose, and the recompute at approval.

### Tasks
- [ ] Store `unrepairable`; pass the review result to `triage_review`; veto under `fold()` inside its `try`; unit-side binary detection in `changed_lines` from the `Binary files ` line.
- [ ] `REVIEW_POLICY`, digest binding, one policy check called from `load_verified` and `schedule()`.
- [ ] Recompute review bases in `approve`, after the worktree and anchor checks.
- [ ] Tests, finding 1: stacked-start binary case (one build, triage reason, no `repair-scheduled`, `unrepairable` stored); the same with an accented name and an NFD finding path; reverse case (text at anchor, binary in the inherited start, text in the unit) with the unit-side reason; mixed report with one triage entry; gitlink path; ordinary local finding still repaired; result stripped of `unrepairable` by an executor escalates with `schedule-end` recorded.
- [ ] Tests, finding 2: old states built with the current runner minus `review_policy`, `inventory` and `unrepairable`, re-digested and signed with the test key; stages × `approve`/`run`/`accept` refused with the policy message and bytes unchanged; old running state: `status`, `pause`, `recover` work; new proposal carries `review_policy` and an altered value fails the digest; frozen version 2 digest; signed base moved to the declared `start` with a rewritten digest refused at `approve`, stage `proposed`; no-writer proposal records no policy and still runs.
- [ ] Update the four existing tests named below.
- [ ] Update `docs/FLEET.md`.

### Engineering Notes (Hulk)
- Exact-string matching of the finding path is bypassable on macOS: Git precomposes an NFD argument and the hunk check passes. Reproduced end to end; `fold()` on both sides closes it. Two paths differing only by case or normalisation are both vetoed.
- CI checks out at depth 1, so `git show f2a66c0:` is unavailable there; the HMAC binds the state path and a per-HOME key, so static state files cannot be committed. Verified: an `f2a66c0` state equals an `f382eb8` state except for `inventory` in the review result.
- Frozen golden, from the real `f2a66c0` runner: `{"version": 2, "graph": {**V1_GRAPH, "version": 2, "base_ref": TRUNK}, "base_heads": {"/fixture/alpha": "1"*40}, "anchor": {"ref": TRUNK, "commit": "2"*40}, "review_bases": {"/fixture/alpha": "2"*40}}` digests to `25cdde92f94e63c015da05f4ad87a5270c782de89899411c0ab8b7619ad794b8`.
- On an old proposed or paused state `pause` and `recover` exit 1 with their own stage messages; only a running state shows them working.
- Existing tests that change: `test_local_finding_on_a_real_binary_escalates`, `test_local_finding_on_a_text_file_forced_binary_escalates` (reason; helper asserts `changed_lines(...) == []`), `test_triage_needs_stable_attempt_evidence` (direct `triage_review` call), `test_v2_state_pins_anchor_and_review_bases` (digest formula).
- States from `f382eb8` are refused as well: a repair scheduled by the old triage must not resume.
- Not verified: Python 3.9, Git 2.50.1, Linux, non-UTF-8 locales, shallow clones, live providers.
- Out of scope: comparing by Git's resolved path, findings on paths absent from the inventory, accept-time evidence check, paged inventory, failed-check repair attribution, SHA-256, the manual gate in `harness.py`.

### Status
- [x] Round 2 approved by user
