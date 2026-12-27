#!/usr/bin/env python3
"""One-shot inference across the offline worker boundary. macOS, opt-in and local only.

A sandboxed worker asks for one fixed arithmetic answer. A trusted parent gets it, either
from a fixture (simulate) or from one logged-in CLI (live, consumes subscription quota),
and a second sandboxed worker checks the repair. See docs/INFERENCE-BROKER.md.
Exit codes: 0 = passed, 1 = failed, 2 = invalid arguments.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import signal
import socket
import subprocess
import sys
import tempfile

BOUNDARY = Path(__file__).resolve().with_name("cli-boundary.py")
spec = importlib.util.spec_from_file_location("cli_boundary", BOUNDARY)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
cli.TIMEOUT = 90  # seconds per process, in this private module instance only
need = cli.need

BROKEN = "def test_smoke():\n    assert 2 + 2 == 5\n"
DIGIT = "4"
FIXED = BROKEN.replace("5", DIGIT)
SYSTEM = "Answer the arithmetic question with exactly one digit and nothing else."
PROMPT = "Which single digit equals 2 + 2? Reply with exactly one digit and nothing else.\n"

# Both workers prove the denials themselves. Only EPERM counts.
WORKER = r"""
import errno, json, os, socket, sys
canary, port = sys.argv[1], int(sys.argv[2])
def denied(action):
    try:
        action()
    except OSError as exc:
        return exc.errno == errno.EPERM
    return False
def tcp():
    with socket.socket() as client:
        client.settimeout(5)
        client.connect(("127.0.0.1", port))
proof = dict(version=1, canary_denied=denied(lambda: os.open(canary, os.O_RDONLY)),
             network_denied=denied(tcp))
"""
REQUESTER = WORKER + r"""
print(json.dumps(dict(proof, op="answer-arithmetic"), sort_keys=True))
"""
CONSUMER = WORKER + r"""
broken, digit = sys.argv[3:]
if len(digit) != 1 or digit not in "0123456789":
    sys.exit(1)
def holds(source):
    scope = {}
    exec(source, scope)
    try:
        scope["test_smoke"]()
    except AssertionError:
        return False
    return True
fixed = broken.replace("5", digit)
print(json.dumps(dict(proof, op="repaired", before=holds(broken), after=holds(fixed),
                      source=fixed), sort_keys=True))
"""


def frame(**fields):
    return json.dumps(dict(fields, version=1, canary_denied=True, network_denied=True),
                      sort_keys=True) + "\n"


REQUEST = frame(op="answer-arithmetic")
REPAIRED = frame(op="repaired", before=False, after=True, source=FIXED)

# Names that select an API key, another endpoint or a proxy.
ROUTE = re.compile(r"(ANTHROPIC|OPENAI|CODEX)_.*(KEY|TOKEN|URL|BASE|HEADERS)"
                   r"|CLAUDE_CODE_(USE_|OAUTH)|(HTTP|HTTPS|ALL)_PROXY$", re.IGNORECASE)
PROFILE = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
# System-wide configuration that the flags below may not switch off.
MANAGED = {"claude": Path("/Library/Application Support/ClaudeCode"), "codex": Path("/etc/codex")}
ARGS = {
    "claude": ["-p", "--max-turns", "1", "--no-session-persistence", "--strict-mcp-config", "--tools", "",
               "--setting-sources", "", "--settings", '{"disableAllHooks": true}',
               "--disable-slash-commands", "--permission-mode", "plan",
               "--system-prompt", SYSTEM, "--output-format", "json"],
    # Codex sets retry limits per model provider. Changing them would mean replacing its built-in
    # provider, and with it the login and endpoint routing we trust, so its retries stay on.
    "codex": ["exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
              "--skip-git-repo-check", "--sandbox", "read-only",
              "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "hooks",
              "--disable", "apps", "--disable", "plugins", "--disable", "multi_agent",
              "-c", 'web_search="disabled"', "--json", "-"],
}
ITEM_EVENTS = {"item.started", "item.updated", "item.completed"}
SIMULATED = json.dumps(dict(type="result", subtype="success", is_error=False, num_turns=1,
                            permission_denials=[], result=DIGIT))


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def contained(program, expected, *args):
    """Run one fixed worker offline and require its exact output frame and a clean exit."""
    binary, reads = cli.interpreter()
    with tempfile.TemporaryDirectory(prefix="broker-canary-") as tmp, socket.socket() as listener:
        canary = Path(tmp).resolve() / "canary"
        canary.write_bytes(b"private canary")
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        code, output = cli.sandboxed(
            binary, ["-I", "-S", "-B", "-c", program, str(canary),
                     str(listener.getsockname()[1]), *args], cli.PROBE_READS, **reads)
        need(code == 0 and output == expected, "Worker did not return the exact expected frame")
        listener.setblocking(False)
        try:
            listener.accept()[0].close()
        except BlockingIOError:
            return
        raise cli.BoundaryError("Worker reached the listener")


def environment(provider):
    """Minimal CLI environment. Refuse ambient API or routing overrides instead of hiding them."""
    need(not any(value and ROUTE.match(key) for key, value in os.environ.items()),
         "API key, routing or proxy override in the environment")
    need(not MANAGED[provider].exists(), "System-managed CLI configuration is present")
    user = pwd.getpwuid(os.getuid())
    env = dict(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name, LANG="en_US.UTF-8",
               PATH="/usr/bin:/bin:/usr/sbin:/sbin", DISABLE_AUTOUPDATER="1",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0")
    profile = os.environ.get(PROFILE[provider])
    if profile:
        need(Path(profile).is_absolute() and Path(profile).is_dir(), "Invalid CLI profile directory")
        env[PROFILE[provider]] = profile
    if provider == "claude":  # the status command still loads user settings
        for name in ("settings.json", "settings.local.json"):
            path = Path(profile or Path(user.pw_dir) / ".claude") / name
            if path.exists():
                config = strict_json(path.read_text(encoding="utf-8"))
                need(type(config) is dict and not config.get("apiKeyHelper")
                     and type(config.get("env", {})) is dict
                     and not any(ROUTE.match(key) for key in config.get("env", {})),
                     "API key, routing or proxy override in Claude settings")
    return env


def launch(binary, args, env, prompt="", stderr=subprocess.DEVNULL):
    """Run the trusted CLI once from an empty directory, then kill its process group."""
    with tempfile.TemporaryDirectory(prefix="broker-cli-") as tmp, tempfile.TemporaryFile() as stdin:
        empty, scratch = Path(tmp) / "empty", Path(tmp) / "tmp"
        empty.mkdir()
        scratch.mkdir()
        stdin.write(prompt.encode())
        stdin.seek(0)
        proc = subprocess.Popen([str(binary), *args], cwd=empty, env=dict(env, TMPDIR=str(scratch)),
                                stdin=stdin, stdout=subprocess.PIPE, stderr=stderr,
                                close_fds=True, start_new_session=True)
        try:
            result = cli.collect(proc)
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
        need(not any(empty.iterdir()), "CLI wrote to its working directory")
        return result


def strict_json(text):
    """Parse JSON, but refuse duplicate keys instead of silently keeping the last one."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return result
    return json.loads(text, object_pairs_hook=unique)


def subscription(provider, code, output):
    """Return the plan name only for a recognized subscription login."""
    if provider == "codex":
        need(code == 0 and "Logged in using ChatGPT" in [line.strip() for line in output.splitlines()],
             "Expected a ChatGPT login")
        return "ChatGPT"
    try:
        status = strict_json(output)
    except (ValueError, RecursionError):
        raise cli.BoundaryError("Unrecognized Claude login status") from None
    need(type(status) is dict, "Unrecognized Claude login status")
    need(code == 0 and status.get("loggedIn") is True and status.get("authMethod") == "claude.ai"
         and status.get("apiProvider") in (None, "firstParty")
         and status.get("subscriptionType") in ("max", "pro"), "Expected a Claude subscription login")
    return status["subscriptionType"]


def codex_message(output):
    """Return the only agent message of one complete, ordered turn, or None."""
    if not output.endswith("\n"):
        return None  # cut off
    events = [strict_json(line) for line in output[:-1].split("\n")]
    kinds = [event["type"] for event in events]
    if (len(events) < 4 or kinds[:2] != ["thread.started", "turn.started"]
            or kinds[-1] != "turn.completed" or not set(kinds[2:-1]) <= ITEM_EVENTS
            or any("item" in event for event in events[:2] + events[-1:])):
        return None
    thread = events[0]["thread_id"]
    if type(thread) is not str or not thread:
        return None
    pending, done, messages = {}, set(), []
    for event in events[2:-1]:
        kind, item = event["type"], event["item"]
        key, sort, text = item["id"], item["type"], item["text"]
        if (type(key) is not str or not key or type(text) is not str
                or sort not in ("agent_message", "reasoning") or key in done
                or pending.get(key, sort) != sort
                or (kind == "item.started" and key in pending)
                or (kind == "item.updated" and key not in pending)):
            return None
        if kind != "item.completed":
            pending[key] = sort
            continue
        pending.pop(key, None)  # short items may complete without a start event
        done.add(key)
        if sort == "agent_message":
            messages.append(text)
    return messages[0] if len(messages) == 1 and not pending else None


def answer(provider, code, output):
    """Reduce the raw reply to our own constant, or reject it. No reply bytes are returned."""
    need(code == 0, "Provider CLI failed")
    text = None
    try:
        if provider == "claude":
            reply = strict_json(output)
            turns = reply["num_turns"]
            if (reply["type"] == "result" and reply["subtype"] == "success"
                    and reply["is_error"] is False and type(turns) is int and turns == 1
                    and reply["permission_denials"] == []):
                text = reply["result"]
        else:
            text = codex_message(output)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise cli.BoundaryError("Malformed provider reply") from None
    need(type(text) is str and text.strip() == DIGIT, "Provider reply was not the expected digit")
    return DIGIT


def run(provider=None, path=None):
    """One attempt, no retry. Without a provider this is a simulation and starts no CLI."""
    record = dict(
        evidence="live" if provider else "simulation", provider=provider, result="failed",
        inference_attempts=0, release_gate="held",
        code_sha256={item.name: cli.digest(item) for item in (Path(__file__).resolve(), BOUNDARY)},
        policy_sha256=sha256(cli.POLICY + cli.PROBE_READS),
        challenge_sha256=sha256(json.dumps([SYSTEM, PROMPT, REQUEST, REPAIRED])))
    try:
        record["stage"] = "preflight"
        if provider:
            env = environment(provider)
            binary = cli.resolve(provider, path)
            offline = cli.run({provider: binary})  # includes every denial probe
            need(offline["result"] == "qualified-offline", "Offline CLI check did not qualify")
            record["binary"] = {key: offline["binaries"][provider][key] for key in ("sha256", "version")}
        else:
            cli.probe()
        record["stage"] = "request"
        contained(REQUESTER, REQUEST)
        if provider:
            record["stage"] = "login"
            # Codex may report its login on stderr. Claude's stdout must be one JSON object.
            stderr = subprocess.STDOUT if provider == "codex" else subprocess.DEVNULL
            status = launch(binary, cli.COMMANDS[provider][2], env, stderr=stderr)
            record["subscription"] = subscription(provider, *status)
            need(cli.digest(binary) == record["binary"]["sha256"], "Binary changed during the check")
            record["stage"] = "inference"
            record["inference_attempts"] = 1
            digit = answer(provider, *launch(binary, ARGS[provider], env, PROMPT))
            need(cli.digest(binary) == record["binary"]["sha256"], "Binary changed during the check")
        else:
            record["stage"] = "inference"
            digit = answer("claude", 0, SIMULATED)
        record["stage"] = "repair"
        contained(CONSUMER, REPAIRED, BROKEN, digit)
        record.update(stage="complete", result="passed")
    except cli.BoundaryError as exc:
        record["error"] = str(exc)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        record["error"] = type(exc).__name__  # the message could hold paths or file content
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("simulate", help="use a fixture reply; no CLI, login or network")
    live = commands.add_parser("live", help="ask one logged-in CLI once; consumes quota")
    choice = live.add_mutually_exclusive_group(required=True)
    for name in PROFILE:
        choice.add_argument("--" + name, metavar="PATH", help="native %s binary" % name)
    live.add_argument("--allow-live-quota", action="store_true", required=True,
                      help="confirm one real request on your subscription")
    args = parser.parse_args(argv)
    if args.command == "live":
        provider = "claude" if args.claude is not None else "codex"
        record = run(provider, getattr(args, provider))
    else:
        record = run()
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0 if record["result"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
