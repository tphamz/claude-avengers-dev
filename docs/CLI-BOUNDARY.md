# Offline CLI containment check (macOS)

`tools/cli-boundary.py` checks whether the installed Claude Code and Codex binaries
start inside a deny-by-default macOS sandbox, and whether they report a login there.
It is opt-in and local. It sends no prompt, uses no credentials and issues no grant.

## Run it

Pass the native binaries. Symlinks are resolved. Scripts and launchers, such as the
npm `codex` wrapper, are refused; pass the Mach-O binary they start.

```
python3 tools/cli-boundary.py run --claude /path/to/claude --codex /path/to/codex
```

You can give only one of the two. The JSON report goes to stdout and nothing is saved.

| Result | Meaning | Exit |
|---|---|---|
| `qualified-offline` | Every probe passed, each binary started, and each reported no login | 0 |
| `inconclusive` | A login status command failed or gave an unrecognized reply | 1 |
| `failed` | A binary reported a login | 1 |
| Error on stderr | A probe failed, a binary did not start or changed, or there is no sandbox | 1 |

Invalid arguments exit with 2. Do not treat `inconclusive` as a pass. The tool never
retries a program outside the sandbox.

## What it does

1. A trusted local Python program runs under the policy. It must be denied (`EPERM`)
   reading, writing, creating and deleting outside its scratch directory, TCP and UDP
   to loopback, forking, and launching a system or scratch program. The tool also
   checks that scratch works, stdin is empty and an open canary file is not inherited.
2. Only then does each CLI run `--version` and its login status command
   (`claude auth status --json` or `codex login status`). Each command gets a new
   scratch directory as HOME and working directory, a fixed minimal environment, a
   time limit and an output limit.
3. The report holds binary digests, versions, login results, probe outcomes, the
   macOS version and the base policy digest. Raw CLI output is not recorded.

The unit tests run the probes with Python on macOS. They never start a provider CLI.

## Limits

- The denials are observed with Python, not from inside each CLI. The CLIs run under
  the same base policy; the Python run adds read-only access to its own library.
- `identity: absent` means the CLI reported no login in the scratch HOME. It does not
  show that you were logged in elsewhere, or test Keychain access directly. The policy
  allows no Mach service lookups, but no probe covers that.
- File metadata is readable everywhere, so names, sizes and dates of known paths are
  visible. File contents are not, apart from the system paths in the policy.
- Executable mapping is allowed for any readable file, including scratch files.
  Launching a scratch program is denied, but loading a scratch library is not tested.
- The digest is checked before and after the run. It identifies the binary but does not
  establish who published it.
- `sandbox-exec` is deprecated by Apple. Repeat the check after a macOS or CLI update.

## Still open: credentialed inference

This check does not show that a logged-in CLI can do real work safely. Live inference
needs network access and a credential, and this policy provides neither. Do not add
them to it. That gate needs a separate trusted service that holds the credential, limits
requests to the provider, and gives the contained worker only bounded replies.
