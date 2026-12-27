# One-shot inference broker (macOS)

`tools/inference-broker.py` checks whether an offline worker can use one answer from a
logged-in CLI without receiving a credential or network access. The task is fixed: repair
`assert 2 + 2 == 5`. It is not a general proxy. It takes no prompt or project content,
issues no grant and does not change Fleet.

## Run it

Start with the simulation. It uses a fixture reply and starts no provider CLI.

```
python3 tools/inference-broker.py simulate
```

A live run sends one real request on your subscription. Get the applicable approval
first. Pass one native binary, not a script or launcher.

```
python3 tools/inference-broker.py live --allow-live-quota --claude /path/to/claude
python3 tools/inference-broker.py live --allow-live-quota --codex /path/to/codex
```

The JSON record goes to stdout and nothing is saved. Exit codes: 0 = passed, 1 = failed,
2 = invalid arguments. The tool never retries. After a failure, read `stage`, `error` and
`inference_attempts` before you decide to run it again: 1 means the request command was
started and may have used quota.

| Field | Meaning |
|---|---|
| `evidence` | `simulation` or `live`. A simulation says nothing about a provider. |
| `code_sha256`, `policy_sha256`, `challenge_sha256` | Digests of the two tools, the worker policy and the fixed task |
| `binary`, `subscription` | CLI digest, version and plan (live only) |
| `release_gate` | Always `held`. This tool cannot approve a release. |

Raw CLI output, account details and paths are not recorded.

## Before a live run

The tool refuses to continue if it finds any of these:

- An API key, alternate endpoint or proxy variable in the environment, or in the `env`
  block of Claude's user settings; or an `apiKeyHelper` there. Unset it for this run.
- System-managed configuration: `/Library/Application Support/ClaudeCode` for Claude or
  `/etc/codex` for Codex. Do not delete it to pass this check.
- A login other than Claude Pro or Max through claude.ai, or ChatGPT for Codex.

`CLAUDE_CONFIG_DIR` or `CODEX_HOME` is passed to its own CLI if set. Our code reads
Claude's settings files for the check above, but no credential files or Keychain items.

## What it does

1. The denial probes from [the offline check](CLI-BOUNDARY.md) must pass. A live run also
   requires the selected binary to pass that whole check.
2. A sandboxed Python worker shows that it cannot read a private canary or open a network
   connection, then emits a fixed request. The parent compares the output byte for byte
   and waits for exit. No worker data reaches the prompt or selects the provider.
3. The parent checks the login, then runs the CLI once from an empty directory with a
   minimal environment, a time limit and an output limit. Tools, hooks, MCP, plugins and
   user configuration are switched off where the CLI has a flag for it.
4. The reply must be exactly the digit 4, with no tool use reported. The parent passes on
   its own constant, not the reply.
5. A second sandboxed worker repeats the denial checks, applies the digit, and confirms
   that the original assertion fails and the repaired one passes.

## Trust boundary and limits

- Only the Python workers are contained. The logged-in CLI is trusted: it runs with your
  user permissions, credentials and network access. Its routing is trusted too; there is
  no OS-level endpoint allowlist.
- The CLI flags are requests to the CLI, not containment. Tool use is checked only from
  what the CLI reports. An unsupported flag should make the run fail; do not remove flags
  to get a pass.
- The flags, login replies and output formats were not checked against installed CLIs when
  this was written. The unit tests use fakes for them.
- Not retrying applies to this tool. Claude's own retries are set to zero by an environment
  variable; Codex may still retry a request internally.
- Each CLI may add its own context, such as the operating system and working directory, to
  the request. It may also refresh its login or write to its profile directory.
- Cleanup kills the CLI's process group. A process that starts its own session can escape.
- Digests identify the files that ran, not who published them.
- Settings delivered through device management outside the paths above are not detected.
- A pass covers this one fixed task on this machine and these versions. It does not
  qualify project work, general prompts or a broader release.
