"""One-shot inference broker. These tests never start a provider CLI or use a login."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools/inference-broker.py"
spec = importlib.util.spec_from_file_location("inference_broker", TOOL)
broker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(broker)
cli = broker.cli

MACOS = sys.platform == "darwin" and os.access(cli.SANDBOX, os.X_OK)
STATUS = {"claude": json.dumps(dict(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty",
                                    subscriptionType="max", email="private@example.invalid")),
          "codex": "Logged in using ChatGPT\n"}


def claude(**changes):
    return json.dumps(dict(json.loads(broker.SIMULATED), **changes))


def lines(*events):
    return "".join(json.dumps(event) + "\n" for event in events)


def item(kind, key="item_0", **fields):
    return {"type": "item." + kind, "item": dict(dict(MESSAGE, id=key), **fields)}


THREAD, TURN, END = {"type": "thread.started", "thread_id": "t"}, {"type": "turn.started"}, \
    {"type": "turn.completed", "usage": {}}


def codex(*items, end="turn.completed"):
    events = [{"type": "item.completed", "item": dict({"id": "item_%d" % index}, **fields)}
              for index, fields in enumerate(items)]
    return lines(THREAD, TURN, *events, dict(END, type=end))


MESSAGE = {"type": "agent_message", "text": "4"}
REPLY = {"claude": broker.SIMULATED, "codex": codex({"type": "reasoning", "text": "x"}, MESSAGE)}


class InferenceBroker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        env = {"PATH": os.environ.get("PATH", ""), "CLAUDE_CONFIG_DIR": str(self.tmp)}
        for patcher in (patch.dict(os.environ, env, clear=True),
                        patch.object(broker, "MANAGED", dict.fromkeys(broker.PROFILE, self.tmp / "no"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def live(self, provider="claude", status=None, reply=None, worker=None, offline="qualified-offline"):
        """Run the live path with replies in place of the CLI and the sandboxed workers."""
        binary = self.tmp / provider
        binary.write_bytes(bytes.fromhex("cffaedfe") + b"not runnable")
        report = dict(result=offline, binaries={provider: dict(
            sha256=cli.digest(binary), version="1.2.3", identity="absent")})
        replies = [status or (0, STATUS[provider]), reply or (0, REPLY[provider])]
        with patch.object(cli, "run", return_value=report), \
                patch.object(broker, "contained", side_effect=worker) as self.contained, \
                patch.object(broker, "launch", side_effect=replies) as self.launch:
            return broker.run(provider, binary)

    def test_live_path_sends_only_the_fixed_prompt_and_digit(self):
        for provider in broker.PROFILE:
            with self.subTest(provider):
                record = self.live(provider)
                self.assertEqual((record["result"], record["evidence"], record["inference_attempts"]),
                                 ("passed", "live", 1))
                self.assertEqual(record["release_gate"], "held")
                self.assertEqual(self.launch.call_count, 2)
                self.assertEqual(self.launch.call_args.args[1], broker.ARGS[provider])
                self.assertEqual(self.launch.call_args.args[3], broker.PROMPT)
                self.assertEqual(self.contained.call_args.args,
                                 (broker.CONSUMER, broker.REPAIRED, broker.BROKEN, "4"))
                for private in ("private@example.invalid", str(self.tmp)):
                    self.assertNotIn(private, json.dumps(record))

    def test_worker_or_offline_failure_prevents_any_cli_launch(self):
        for options in (dict(worker=cli.BoundaryError("bad frame")), dict(offline="failed"),
                        dict(offline="inconclusive")):
            with self.subTest(options):
                record = self.live(**options)
                self.assertEqual((record["result"], record["inference_attempts"]), ("failed", 0))
                self.launch.assert_not_called()

    def test_missing_or_other_login_prevents_inference(self):
        good = json.loads(STATUS["claude"])
        cases = [("claude", (0, json.dumps(dict(good, **change)))) for change in (
            dict(loggedIn=False), dict(loggedIn=1), dict(authMethod="api_key"),
            dict(subscriptionType=None), dict(apiProvider="bedrock"))]
        cases += [("claude", (0, "garbage")), ("claude", (1, STATUS["claude"])),
                  ("codex", (1, "Not logged in\n")), ("codex", (0, "Logged in using an API key\n")),
                  ("codex", (1, STATUS["codex"]))]
        for provider, status in cases:
            with self.subTest(provider=provider, status=status):
                record = self.live(provider, status=status)
                self.assertEqual((record["stage"], record["inference_attempts"]), ("login", 0))
                self.assertEqual(self.launch.call_count, 1)

    def test_provider_failure_is_not_retried_or_logged(self):
        for reply in ((1, "secret-stream"), (0, "secret-stream"), cli.BoundaryError("timed out")):
            with self.subTest(reply):
                record = self.live(reply=reply)
                self.assertEqual((record["result"], record["stage"], record["inference_attempts"]),
                                 ("failed", "inference", 1))
                self.assertEqual((self.launch.call_count, self.contained.call_count), (2, 1))
                self.assertNotIn("secret-stream", json.dumps(record))

    def test_unexpected_replies_are_rejected(self):
        command = {"type": "command_execution", "command": "true"}
        cases = [("claude", reply) for reply in (
            "", "[]", "4", "{}", claude(result="5"), claude(result="4 because"), claude(result=4),
            claude(is_error=True), claude(num_turns=2), claude(permission_denials=["x"]),
            claude(subtype="error"), broker.SIMULATED * 2)]
        cases += [("codex", reply) for reply in (
            "", "4", "[]", codex(), codex(MESSAGE, MESSAGE), codex(command, MESSAGE),
            codex(dict(MESSAGE, text="5")), codex(MESSAGE, end="turn.failed"),
            codex(MESSAGE) + '{"type": "error"}\n', codex({"type": "agent_message"}))]
        for provider, reply in cases:
            with self.subTest(provider=provider, reply=reply), self.assertRaises(cli.BoundaryError):
                broker.answer(provider, 0, reply)

    def test_claude_turn_fields_must_be_present_and_exact(self):
        cases = [claude(**change) for change in (
            dict(num_turns=True), dict(num_turns=1.0), dict(num_turns="1"), dict(num_turns=0),
            dict(num_turns=None), dict(is_error=0), dict(is_error=None), dict(permission_denials=None),
            dict(permission_denials=False), dict(permission_denials={}), dict(permission_denials=""))]
        for key in json.loads(broker.SIMULATED):
            reply = json.loads(broker.SIMULATED)
            del reply[key]
            cases.append(json.dumps(reply))
        for reply in cases:
            with self.subTest(reply), self.assertRaises(cli.BoundaryError):
                broker.answer("claude", 0, reply)

    def test_codex_accepts_one_complete_ordered_turn(self):
        done = item("completed")
        for events in ([done], [item("started", text=""), item("updated"), done],
                       [item("completed", "r", type="reasoning", text="a\u2028b"), done]):
            with self.subTest(events):
                self.assertEqual(broker.answer("codex", 0, lines(THREAD, TURN, *events, END)), "4")

    def test_codex_rejects_truncated_or_out_of_order_streams(self):
        done = item("completed")
        streams = [
            [done, END], [TURN, done, END], [THREAD, done, END], [THREAD, TURN, done],
            [TURN, THREAD, done, END], [THREAD, done, TURN, END], [THREAD, TURN, END, done],
            [THREAD, TURN, END], [THREAD, THREAD, TURN, done, END], [THREAD, TURN, TURN, done, END],
            [THREAD, TURN, done, END, END], [THREAD, TURN, done, END, TURN, END],
            [{"type": "thread.started"}, TURN, done, END], [dict(THREAD, thread_id=1), TURN, done, END],
            [THREAD, dict(TURN, item=done["item"]), done, END],
            [THREAD, TURN, dict(END, type="item.completed"), done, END]]
        streams += [[THREAD, TURN, *events, END] for events in (
            [item("started")], [item("updated"), done], [done, item("updated")], [done, done],
            [item("started"), item("started"), done], [item("started", "other"), done],
            [item("started", type="reasoning"), done], [item("completed", "")], [item("completed", 1)],
            [item("started", type="command_execution"), done], [dict(done, item=None)],
            [dict(done, item=[])], [dict(done, item="agent_message")],
            [{"type": "item.completed", "item": MESSAGE}], [item("completed", type=[])])]
        good = lines(THREAD, TURN, done, END)
        for reply in [lines(*stream) for stream in streams] + [good[:-1], good[:-3], good + "\n"]:
            with self.subTest(reply), self.assertRaises(cli.BoundaryError):
                broker.answer("codex", 0, reply)

    def test_duplicate_json_keys_are_rejected(self):
        cases = [("claude", broker.SIMULATED.replace("{", '{"result": "5", ', 1)),
                 ("claude", broker.SIMULATED.replace("{", '{"num_turns": 2, ', 1)),
                 ("codex", REPLY["codex"].replace('"text": "4"', '"text": "5", "text": "4"')),
                 ("codex", REPLY["codex"].replace("{", '{"type": "error", ', 1))]
        for provider, reply in cases:
            with self.subTest(reply), self.assertRaisesRegex(cli.BoundaryError, "Malformed"):
                broker.answer(provider, 0, reply)

    def test_malformed_claude_login_status_is_a_safe_error(self):
        good = STATUS["claude"]
        for status in ("", "null", "[]", "1", "true", '"max"', "[%s]" % good, good * 2, "note\n" + good,
                       good.replace("{", '{"loggedIn": false, ', 1), "[" * 100000):
            with self.subTest(status[:80]):
                with self.assertRaisesRegex(cli.BoundaryError, "Unrecognized Claude login status"):
                    broker.subscription("claude", 0, status)
        self.assertEqual(broker.subscription("claude", 0, good + "\n"), "max")

    def test_routing_overrides_are_refused(self):
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY",
                    "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_BASE", "CODEX_API_KEY", "CODEX_API_BASE_URL",
                    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_OAUTH_TOKEN", "HTTPS_PROXY", "all_proxy"):
            with self.subTest(key), patch.dict(os.environ, {key: "secret-value"}):
                record = self.live()
                self.assertEqual((record["stage"], record["result"]), ("preflight", "failed"))
                self.assertNotIn("secret-value", json.dumps(record))
                self.launch.assert_not_called()

    def test_claude_settings_and_managed_configuration_are_refused(self):
        settings = self.tmp / "settings.json"
        for text in ('{"env": 7}', '{"env": [], "env": {}}', '{"apiKeyHelper": "x"}', '{"env": {"ANTHROPIC_BASE_URL": "x"}}', "[]", "{"):
            settings.write_text(text)
            with self.subTest(text):
                self.assertEqual(self.live()["stage"], "preflight")
        settings.write_text('{"env": {"EDITOR": "vi"}}')
        self.assertEqual(self.live()["result"], "passed")
        with patch.object(broker, "MANAGED", dict(claude=self.tmp)):
            self.assertEqual(self.live()["stage"], "preflight")

    def test_environment_is_an_allowlist(self):
        base = {"HOME", "USER", "LOGNAME", "LANG", "PATH", "DISABLE_AUTOUPDATER",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "CLAUDE_CODE_MAX_RETRIES"}
        with patch.dict(os.environ, GITHUB_TOKEN="leaked", NODE_OPTIONS="leaked"):
            env = broker.environment("claude")
            self.assertEqual(set(env), base | {"CLAUDE_CONFIG_DIR"})
            self.assertEqual(set(broker.environment("codex")), base)
            code, output = broker.launch(sys.executable, [
                "-c", "import os, sys; print(dict(os.environ), os.listdir(), sys.stdin.read())"],
                env, "fixed prompt")
        self.assertEqual(code, 0)
        self.assertNotIn("leaked", output)
        self.assertIn("[] fixed prompt", output)

    def test_changed_binary_is_an_error(self):
        with patch.object(cli, "digest", side_effect=["code", "code", "a", "b"]):
            record = self.live()
        self.assertEqual(record["error"], "Binary changed during the check")
        self.assertEqual(record["inference_attempts"], 0)

    def test_limits_stop_the_whole_process_group(self):
        pid_file = self.tmp / "pid"
        child = "import os, time; open(%r, 'w').write(str(os.getpid())); time.sleep(60)" % str(pid_file)
        leader = ("import os, subprocess, sys, time; subprocess.Popen([sys.executable, '-c', %r])\n"
                  "while not (os.path.exists(%r) and os.path.getsize(%r)): time.sleep(0.01)"
                  % (child, str(pid_file), str(pid_file)))
        with patch.object(cli, "TIMEOUT", 3), self.assertRaisesRegex(cli.BoundaryError, "timed out"):
            broker.launch(sys.executable, ["-c", leader], dict(os.environ))
        pid = int(pid_file.read_text())
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            self.fail("Child process survived")
        with self.assertRaisesRegex(cli.BoundaryError, "too large"):
            broker.launch(sys.executable, ["-c", "while True: print('x' * 4096)"], dict(os.environ))

    def test_malformed_worker_frames_are_rejected(self):
        exact = broker.REQUEST
        for code, output in ((1, exact), (0, ""), (0, exact * 2), (0, exact + "x"), (0, exact.strip()),
                             (0, exact.replace("true", "false")),
                             (0, exact.replace("{", '{"provider": "other", '))):
            with self.subTest(code=code, output=output), \
                    patch.object(cli, "sandboxed", return_value=(code, output)), \
                    self.assertRaises(cli.BoundaryError):
                broker.contained(broker.REQUESTER, exact)
        with patch.object(cli, "sandboxed", return_value=(0, exact)):
            broker.contained(broker.REQUESTER, exact)

    def test_live_needs_explicit_opt_in_and_one_provider(self):
        for argv in ([], ["live", "--claude", "x"], ["live", "--allow-live-quota"],
                     ["live", "--allow-live-quota", "--claude", "x", "--codex", "y"]):
            with self.subTest(argv), patch.object(broker, "run") as run, \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                broker.main(argv)
            self.assertEqual(stop.exception.code, 2)
            run.assert_not_called()

    def test_exit_codes(self):
        for result, code in (("passed", 0), ("failed", 1)):
            with self.subTest(result), patch.object(broker, "run", return_value=dict(result=result)), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(broker.main(["simulate"]), code)

    def test_tool_and_configuration_flags(self):
        args = broker.ARGS["claude"]
        for flag in ("--tools", "--setting-sources"):
            self.assertEqual(args[args.index(flag) + 1], "")
        self.assertEqual(args[args.index("--max-turns") + 1], "1")
        self.assertIn("--strict-mcp-config", args)
        args = broker.ARGS["codex"]
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", "shell_tool",
                     'web_search="disabled"'):
            self.assertIn(flag, args)

    @unittest.skipUnless(MACOS, "macOS sandbox-exec is required")
    def test_simulation_in_the_real_sandbox(self):
        with patch.object(broker, "launch") as launch:
            record = broker.run()
        launch.assert_not_called()
        self.assertEqual((record["result"], record["evidence"], record["inference_attempts"]),
                         ("passed", "simulation", 0), record.get("error"))

    @unittest.skipUnless(MACOS, "macOS sandbox-exec is required")
    def test_real_workers_reject_a_weaker_policy_or_wrong_digit(self):
        for rule in ("(allow network-outbound)", "(allow file-read*)"):
            with self.subTest(rule), patch.object(cli, "POLICY", cli.POLICY + rule + "\n"), \
                    self.assertRaises(cli.BoundaryError):
                broker.contained(broker.REQUESTER, broker.REQUEST)
        for digit in ("5", "44", "x"):
            with self.subTest(digit), self.assertRaises(cli.BoundaryError):
                broker.contained(broker.CONSUMER, broker.REPAIRED, broker.BROKEN, digit)


if __name__ == "__main__":
    unittest.main()
