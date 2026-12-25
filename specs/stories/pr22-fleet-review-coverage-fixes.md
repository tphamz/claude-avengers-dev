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
