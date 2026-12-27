"""Research note broker. These tests never start a provider client or use a login."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SCRIPT = (Path(__file__).resolve().parents[1]
          / "plugins/codex/skills/avengers-project/scripts/note_provider.py")
spec = importlib.util.spec_from_file_location("note_provider", SCRIPT)
broker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(broker)

COMMIT = "a" * 40
BRIEF = "Compare two cache designs."
CONTEXT = {"survey": "Earlier note.\n"}
NOTE = "Design A is simpler.\nAssumption: one writer."
LOGIN = dict(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty",
             subscriptionType="max", email="private@example.invalid")
RESULT = dict(type="result", subtype="success", is_error=False, num_turns=1,
              permission_denials=[], result="PASS")
THREAD, TURN, END = {"type": "thread.started", "thread_id": "t"}, {"type": "turn.started"}, \
    {"type": "turn.completed", "usage": {}}


def claude(**changes):
    return json.dumps(dict(RESULT, **changes))


def lines(*events):
    return "".join(json.dumps(event) + "\n" for event in events)


def item(kind="completed", key="m", sort="agent_message", text=NOTE):
    return {"type": "item." + kind, "item": dict(id=key, type=sort, text=text)}


def codex(text=NOTE):
    return lines(THREAD, TURN, item(key="r", sort="reasoning", text="x"), item(text=text), END)


class NoteProvider(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        environ = {"PATH": "/usr/bin:/bin"}
        for name in ("claude", "codex"):
            binary = self.tmp / name
            binary.write_bytes(bytes.fromhex("cffaedfe") + b"not runnable")
            binary.chmod(0o700)
            (self.tmp / (name + "-profile")).mkdir()
            environ[broker.BINARY[name]] = str(binary)
            environ[broker.PROFILE[name][0]] = str(self.tmp / (name + "-profile"))
        self.environ = environ
        for patcher in (patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True),
                        patch.object(broker, "PLATFORM", "darwin"),
                        patch.object(broker, "START", broker.capture(environ)),
                        patch.object(broker, "MANAGED", dict.fromkeys(broker.PROFILE, self.tmp / "no"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, name, reply=None, login=None):
        """Run build or review with replies in place of the client."""
        login = login or (0, "Logged in using ChatGPT\n" if name == "codex" else json.dumps(LOGIN))
        reply = reply or (0, codex() if name == "codex" else claude())
        with patch.object(broker, "launch", side_effect=[login, reply]) as self.launch:
            if name == "codex":
                return broker.build(BRIEF, CONTEXT)
            return broker.review(BRIEF, CONTEXT, COMMIT, NOTE + "\n")

    def refused(self, name, launches, **options):
        with self.assertRaises(ValueError) as caught:
            self.call(name, **options)
        self.assertEqual(self.launch.call_count, launches)
        return caught.exception

    def test_identity_pins_both_clients_without_starting_them(self):
        with patch.object(broker.subprocess, "Popen") as popen:
            first = broker.identity()
            self.assertEqual(broker.identity(), first)
            popen.assert_not_called()
        self.assertEqual(json.loads(json.dumps(first)), first)
        self.assertEqual(set(first["clients"]), {"codex", "claude"})
        for name, client in first["clients"].items():
            self.assertEqual(client["path"], str(self.tmp / name))
            self.assertEqual(client["sha256"], broker.digest(self.tmp / name))
            self.assertEqual(client["args"], broker.ARGS[name])
        self.assertNotIn("-profile", json.dumps(first))
        (self.tmp / "codex").write_bytes(bytes.fromhex("cffaedfe") + b"other")
        self.assertNotEqual(broker.identity(), first)

    def test_identity_depends_on_the_profile(self):
        first = broker.identity()
        (self.tmp / "other").mkdir()
        changed = broker.capture(dict(self.environ, CLAUDE_CONFIG_DIR=str(self.tmp / "other")))
        with patch.object(broker, "START", changed):
            self.assertNotEqual(broker.identity(), first)

    def test_revoked_during_login_does_not_send_the_prompt(self):
        def revoked():
            raise broker.ProviderError("revoked")
        for provider in ("codex", "claude"):
            with broker.guarded(revoked), self.assertRaisesRegex(ValueError, "revoked"):
                self.call(provider)
            self.assertEqual(self.launch.call_count, 1)
            self.assertEqual(self.launch.call_args.args[3], "")
        self.assertEqual(self.call("codex"), NOTE)

    def test_build_uses_codex_once_and_sends_only_approved_data(self):
        self.assertEqual(self.call("codex"), NOTE)
        login, request = self.launch.call_args_list
        self.assertEqual(login.args[1], ["login", "status"])
        self.assertEqual(request.args[:2], (str(self.tmp / "codex"), broker.ARGS["codex"]))
        self.assertEqual(json.loads(request.args[3][len(broker.BUILD):]),
                         dict(brief=BRIEF, prerequisites=CONTEXT))
        self.assertNotIn(BRIEF, " ".join(request.args[1]))

    def test_review_uses_claude_once_and_binds_the_commit(self):
        self.assertIs(self.call("claude"), True)
        login, request = self.launch.call_args_list
        self.assertEqual(login.args[1], ["auth", "status", "--json"])
        self.assertEqual(request.args[:2], (str(self.tmp / "claude"), broker.ARGS["claude"]))
        self.assertEqual(json.loads(request.args[3][len(broker.REVIEW):]), dict(
            brief=BRIEF, prerequisites=CONTEXT, commit=COMMIT, candidate=NOTE + "\n"))
        self.assertIs(self.call("claude", reply=(0, claude(result="FAIL"))), False)

    def test_claude_max_and_pro_are_the_only_accepted_plans(self):
        for plan in ("max", "pro"):
            with self.subTest(plan):
                status = json.dumps(dict(LOGIN, subscriptionType=plan))
                self.assertEqual(broker.subscription("claude", 0, status), plan)
                self.assertIs(self.call("claude", login=(0, status)), True)
        cases = [dict(subscriptionType=plan) for plan in (None, "free", "team", "enterprise", "Max", "")]
        cases += [dict(loggedIn=False), dict(loggedIn=1), dict(authMethod="api_key"),
                  dict(authMethod="oauth_token"), dict(apiProvider="bedrock")]
        for change in cases:
            with self.subTest(change):
                error = self.refused("claude", 1, login=(0, json.dumps(dict(LOGIN, **change))))
                self.assertIn("Max or Pro", str(error))
        good = json.dumps(LOGIN)
        for login in ((1, good), (0, ""), (0, "[]"), (0, "note\n" + good),
                      (0, good.replace("{", '{"loggedIn": false, ', 1)), (0, "[" * 100000)):
            with self.subTest(login[1][:40]):
                self.refused("claude", 1, login=login)

    def test_codex_requires_a_chatgpt_login(self):
        self.assertEqual(broker.subscription("codex", 0, "Logged in using ChatGPT\n"), "ChatGPT")
        for login in ((0, "Logged in using an API key - sk-x\n"), (1, "Not logged in\n"), (0, ""),
                      (1, "Logged in using ChatGPT\n"), (0, "Not Logged in using ChatGPT\n")):
            with self.subTest(login):
                self.assertIn("ChatGPT login", str(self.refused("codex", 1, login=login)))

    def test_failures_are_not_retried_and_hide_provider_text(self):
        for name in ("codex", "claude"):
            valid = codex() if name == "codex" else claude()
            self.assertIn("client failed", str(self.refused(name, 2, reply=(1, valid))))
            for reply in ((1, "raw-reply"), (0, "raw-reply"), broker.ProviderError("timed out"),
                          OSError("raw-reply")):
                with self.subTest(name=name, reply=reply):
                    error = self.refused(name, 2, reply=reply)
                    self.assertNotIn("raw-reply", str(error))
                    self.assertIsNone(error.__context__)

    def test_review_accepts_only_exact_verdicts(self):
        for verdict in ("", "pass", "PASS\n", " PASS", "PASS.", "PASS FAIL", "PASS because", True, None):
            with self.subTest(verdict):
                self.refused("claude", 2, reply=(0, claude(result=verdict)))

    def test_malformed_claude_replies_are_rejected(self):
        cases = [claude(**change) for change in (
            dict(is_error=True), dict(is_error=0), dict(num_turns=2), dict(num_turns=True),
            dict(num_turns=1.0), dict(permission_denials=["x"]), dict(permission_denials=None),
            dict(subtype="error"), dict(type="other"))]
        cases += [json.dumps({k: v for k, v in RESULT.items() if k != key}) for key in RESULT]
        cases += ["", "[]", "PASS", claude() * 2, claude().replace("{", '{"result": "FAIL", ', 1)]
        for reply in cases:
            with self.subTest(reply):
                self.refused("claude", 2, reply=(0, reply))

    def test_codex_stream_must_be_one_complete_turn_without_tools(self):
        for events in ([item()], [item("started", text=""), item("updated"), item()]):
            self.assertEqual(self.call("codex", reply=(0, lines(THREAD, TURN, *events, END))), NOTE)
        done = item()
        streams = [[done, END], [THREAD, done, END], [THREAD, TURN, done], [TURN, THREAD, done, END],
                   [THREAD, TURN, END], [THREAD, TURN, done, {"type": "turn.failed"}],
                   [THREAD, TURN, done, END, {"type": "error"}],
                   [dict(THREAD, thread_id=1), TURN, done, END]]
        streams += [[THREAD, TURN, *events, END] for events in (
            [done, item(key="n")], [done, done], [item("started")], [item("updated"), done],
            [item("started", key="n"), done], [item("started", sort="reasoning"), done],
            [item(sort="command_execution"), done], [item(sort="web_search"), done],
            [item(text=1)], [item(key="")], [dict(done, item=None)])]
        cases = [lines(*stream) for stream in streams] + ["", codex()[:-1], codex() + "\n"]
        for reply in cases:
            with self.subTest(reply):
                self.refused("codex", 2, reply=(0, reply))

    def test_unsafe_notes_are_rejected(self):
        for text in ("", " \n", "a\0b", "a\x1b[31mb", "a\rb", "a\u202eb", "a\u2028b", "\ud800",
                     "x" * (broker.NOTE_LIMIT + 1)):
            with self.subTest(text[:10]):
                self.refused("codex", 2, reply=(0, codex(text)))
        largest = "x" * broker.NOTE_LIMIT
        self.assertEqual(self.call("codex", reply=(0, codex(largest + "\n"))), largest)

    def test_invalid_input_starts_no_client(self):
        build = [("", {}), (None, {}), ("a\0", {}), ("x" * (broker.BRIEF_LIMIT + 1), {}), (BRIEF, []),
                 (BRIEF, {"../x": "n"}), (BRIEF, {1: "n"}), (BRIEF, {"a": ""}), (BRIEF, {"a": None}),
                 (BRIEF, {"n%d" % index: "x" for index in range(broker.CONTEXT_LIMIT + 1)})]
        review = [(BRIEF, {}, commit, NOTE) for commit in ("HEAD", "a" * 39, "A" * 40, COMMIT + "\n", None)]
        review += [(BRIEF, {}, COMMIT, text) for text in ("", None, b"x", "a\x07")]
        with patch.object(broker, "launch") as launch:
            for function, cases in ((broker.build, build), (broker.review, review)):
                for args in cases:
                    with self.subTest(repr(args)[:80]), self.assertRaises(ValueError):
                        function(*args)
            launch.assert_not_called()

    def test_routing_overrides_are_refused_at_startup_and_later(self):
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "CODEX_API_KEY",
                    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_OAUTH_TOKEN", "HTTPS_PROXY", "all_proxy"):
            started = broker.capture(dict(self.environ, **{key: "hidden-value"}))
            self.assertNotIn("hidden-value", json.dumps(started))
            for patcher in (patch.object(broker, "START", started),
                            patch.dict(os.environ, {key: "hidden-value"})):
                with self.subTest(key), patcher:
                    self.assertNotIn("hidden-value", str(self.refused("codex", 0)))
                    self.refused("claude", 0)
                    self.assertRaises(ValueError, broker.identity)

    def test_configuration_overrides_are_refused(self):
        for filename in ("settings.json", "settings.local.json"):
            settings = self.tmp / "claude-profile" / filename
            for text in ('{"apiKeyHelper": "x"}', '{"env": {"ANTHROPIC_BASE_URL": "x"}}', '{"env": 7}', "[]", "{"):
                settings.write_text(text)
                with self.subTest(filename=filename, text=text):
                    self.refused("claude", 0)
            settings.write_text('{"env": {"EDITOR": "vi"}}')
            self.assertIs(self.call("claude"), True)
        (self.tmp / "codex-profile/.env").write_text("")
        self.refused("codex", 0)
        with patch.object(broker, "MANAGED", dict(claude=self.tmp)):
            self.refused("claude", 0)

    def test_unsupported_platform_and_unsafe_clients_are_refused(self):
        with patch.object(broker, "PLATFORM", "linux"):
            self.refused("codex", 0)
        binary = self.tmp / "codex"
        native = binary.read_bytes()
        binary.write_bytes(b"#!/usr/bin/env node\n")
        self.refused("codex", 0)
        binary.write_bytes(native)
        binary.chmod(0o722)
        self.refused("codex", 0)
        for path in ("codex", str(self.tmp / "missing"), str(self.tmp)):
            started = broker.capture(dict(self.environ, AVENGERS_NOTE_CODEX=path))
            with self.subTest(path), patch.object(broker, "START", started):
                self.refused("codex", 0)

    def test_client_is_found_on_the_startup_path(self):
        started = broker.capture({"PATH": "relative" + os.pathsep + str(self.tmp)})
        with patch.object(broker, "START", started):
            self.assertEqual(broker.executable("codex"), self.tmp / "codex")

    def test_client_change_stops_the_call(self):
        login = (0, "Logged in using ChatGPT\n")
        for changed_at in (1, 2):
            (self.tmp / "codex").write_bytes(bytes.fromhex("cffaedfe") + b"original")
            calls = []

            def launch(*args):
                calls.append(args)
                if len(calls) == changed_at:
                    (self.tmp / "codex").write_bytes(bytes.fromhex("cffaedfe") + b"updated")
                return login if len(calls) == 1 else (0, codex())

            with self.subTest(changed_at), patch.object(broker, "launch", launch), \
                    self.assertRaisesRegex(ValueError, "client changed"):
                broker.build(BRIEF, CONTEXT)
            self.assertEqual(len(calls), changed_at)

    def test_launch_uses_a_minimal_environment_and_empty_directory(self):
        with patch.dict(os.environ, GITHUB_TOKEN="leaked", NODE_OPTIONS="leaked"):
            env = broker.environment("claude")
            code, output = broker.launch(sys.executable, [
                "-c", "import os, sys; print(dict(os.environ), os.listdir(), sys.stdin.read())"],
                env, "fixed prompt", 30)
        self.assertEqual(set(env), {"HOME", "USER", "LOGNAME", "LANG", "PATH", "DISABLE_AUTOUPDATER",
                                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
                                    "CLAUDE_CODE_MAX_RETRIES", "CLAUDE_CONFIG_DIR"})
        self.assertEqual(code, 0)
        self.assertNotIn("leaked", output)
        self.assertIn("[] fixed prompt", output)

    def test_launch_refuses_a_project_directory_and_stray_files(self):
        with self.assertRaisesRegex(ValueError, "working directory"):
            broker.launch(sys.executable, ["-c", "open('stray', 'w').close()"], {}, "", 30)
        (self.tmp / "AGENTS.md").write_text("x")
        with patch.object(broker.tempfile, "tempdir", str(self.tmp)), \
                self.assertRaisesRegex(ValueError, "inside a project"):
            broker.launch(sys.executable, ["-c", ""], {}, "", 30)

    def test_limits_stop_the_whole_process_group(self):
        pid_file = self.tmp / "pid"
        child = "import os, time; open(%r, 'w').write(str(os.getpid())); time.sleep(60)" % str(pid_file)
        leader = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', %r]); time.sleep(60)" % child
        with self.assertRaisesRegex(ValueError, "timed out"):
            broker.launch(sys.executable, ["-c", leader], dict(os.environ), "", 3)
        pid = int(pid_file.read_text())
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            stat = Path("/proc/%d/stat" % pid)  # a container may leave the orphan as a zombie
            try:
                if stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    break
            except OSError:
                pass
            time.sleep(0.05)
        else:
            self.fail("Child process survived")
        with self.assertRaisesRegex(ValueError, "too large"):
            broker.launch(sys.executable, ["-c", "while True: print('x' * 4096)"], {}, "", 30)

    def start(self, code):
        """Launch a client on another thread. The result stays empty if it hits its time limit."""
        result = []

        def run():
            with contextlib.suppress(ValueError):
                result.extend(broker.launch(sys.executable, ["-c", code], {}, "", 10))
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 15)
        return thread, result

    def test_stop_active_kills_the_whole_process_group(self):
        for leader, code in (("time.sleep(20)", -signal.SIGKILL), ("sys.exit()", 0)):
            with self.subTest(leader):
                ready = self.tmp / leader
                child = "import time; open(%r, 'w').close(); time.sleep(20)" % str(ready)
                # The child holds the output pipe, so launch returns early only if the child dies too.
                thread, result = self.start("import subprocess, sys, time; "
                                            "subprocess.Popen([sys.executable, '-c', %r]); %s" % (child, leader))
                limit = time.monotonic() + 10
                while time.monotonic() < limit and not (ready.exists() and (
                        code or all(proc.poll() is not None for proc in tuple(broker._active)))):
                    time.sleep(0.02)
                broker.stop_active()
                thread.join(5)
                self.assertEqual(result, [code, ""])

    def test_abort_before_the_order_starts_no_client(self):
        """Abort at each point between the start of the process and the order to run the client."""
        marker = self.tmp / "marker"
        scans, started = [], []

        class Active(set):
            def add(self, proc):
                started.append(proc)
                if when == "before registration":
                    broker.stop_active(final=True)
                super().add(proc)
                if when == "after registration":
                    broker.stop_active(final=True)

            def __iter__(self):
                scans.append(broker._aborting)
                return super().__iter__()
        for when, code in (("before registration", 127), ("after registration", -signal.SIGKILL)):
            with self.subTest(when), patch.object(broker, "_active", Active()), \
                    patch.object(broker, "_aborting", False):
                with self.assertRaisesRegex(ValueError, "did not start"):
                    broker.launch(sys.executable, ["-c", "open(%r, 'w')" % str(marker)], {}, "", 10)
                self.assertEqual(started.pop().returncode, code)
                self.assertEqual(scans.pop(), True)  # the flag is set before the scan
                self.assertFalse(marker.exists())
        self.assertEqual(broker.launch(sys.executable, ["-c", ""], {}, "", 10), (0, ""))

    def test_client_sees_exactly_the_given_process_setup(self):
        env = {"PATH": "/usr/bin:/bin", "EMPTY": "", "LINES": "1\n2", "NAME": "\u00e9"}
        code, output = broker.launch("/usr/bin/env", [], env, "", 10)
        start, scratch = output.rsplit("TMPDIR=", 1)
        self.assertEqual((code, start), (0, "".join("%s=%s\n" % pair for pair in env.items())))
        self.assertRegex(scratch, r"^/\S+/tmp\n$")
        args = ["-c", 'printf "%s|" "$0" "$@"', "zero", "", "a b", "\u00e9\n", "x" * 100000]
        self.assertEqual(broker.launch("/bin/sh", args, env, "", 10), (0, "|".join(args[2:]) + "|"))
        for stderr, expected in ((broker.subprocess.DEVNULL, ""), (broker.subprocess.STDOUT, "e\n")):
            self.assertEqual(broker.launch("/bin/sh", ["-c", "echo e >&2"], env, "", 10, stderr), (0, expected))
        for name in ("SIGPIPE", "SIGXFSZ"):  # not ignored
            self.assertEqual(broker.launch("/bin/sh", ["-c", "kill -%s $$; echo ignored" % name[3:]], env, "", 10),
                             (-getattr(signal, name), ""))

    def test_client_inherits_only_the_standard_streams(self):
        ready = self.tmp / "ready"
        self.start("import time; open(%r, 'w').close(); time.sleep(20)" % str(ready))
        self.addCleanup(broker.stop_active)
        limit = time.monotonic() + 10
        while time.monotonic() < limit and not ready.exists():
            time.sleep(0.02)
        probe = ("import os\nfor n in range(256):\n  try: os.fstat(n)\n  except OSError: continue\n  print(n, end=' ')")
        self.assertEqual(broker.launch(sys.executable, ["-c", probe], {}, "", 10), (0, "0 1 2 "))
        # The starter holds its own end only. Otherwise it could not notice that the supervisor died.
        with patch.object(broker, "STARTER", "import sys\nprint(sys.argv[1])\n" + probe), \
                patch.object(broker.socket.socket, "recv", return_value=b"+"):
            code, output = broker.launch("unused", [], {}, "", 10)
        self.assertEqual(output.split("\n")[1].split(), ["0", "1", "2", output.split("\n")[0]])

    def test_client_that_cannot_start_is_refused(self):
        plain = self.tmp / "plain"
        plain.write_text("not executable")
        for binary in (self.tmp / "missing", plain):
            for stderr in (broker.subprocess.DEVNULL, broker.subprocess.STDOUT):
                with self.subTest(binary=binary.name, stderr=stderr), \
                        self.assertRaisesRegex(ValueError, "did not start"):
                    broker.launch(binary, [], {}, "", 10, stderr)
        for starter in ("print('PASS')", "not python"):
            with self.subTest(starter), patch.object(broker, "STARTER", starter), \
                    self.assertRaisesRegex(ValueError, "did not start"):
                broker.launch(sys.executable, ["-c", ""], {}, "", 10)
        with patch.object(broker.socket.socket, "recv", side_effect=ConnectionResetError), \
                self.assertRaisesRegex(ValueError, "did not start"):
            broker.launch(sys.executable, ["-c", ""], {}, "", 10)

    def test_time_limit_covers_a_starter_that_hangs(self):
        begin = time.monotonic()
        # The order is larger than the socket buffer, so sending it blocks as well.
        with patch.object(broker, "STARTER", "import time; time.sleep(20)"), \
                self.assertRaisesRegex(ValueError, "timed out"):
            broker.launch(sys.executable, ["x" * 1000000], {}, "", 2)
        self.assertLess(time.monotonic() - begin, 3.5)

    def test_failed_process_start_leaks_no_descriptor(self):
        pair = broker.socket.socketpair()
        with patch.object(broker.socket, "socketpair", return_value=pair), \
                patch.object(broker.subprocess, "Popen", side_effect=OSError), self.assertRaises(OSError):
            broker.launch(sys.executable, [], {}, "", 10)
        self.assertEqual([end.fileno() for end in pair], [-1, -1])

    def test_tools_and_configuration_are_disabled(self):
        args = broker.ARGS["claude"]
        for flag in ("--tools", "--setting-sources"):
            self.assertEqual(args[args.index(flag) + 1], "")
        self.assertEqual(args[args.index("--max-turns") + 1], "1")
        for flag in ("--strict-mcp-config", '{"disableAllHooks": true}', "--no-session-persistence"):
            self.assertIn(flag, args)
        args = broker.ARGS["codex"]
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        for feature in ("shell_tool", "unified_exec", "hooks", "apps", "plugins", "multi_agent"):
            self.assertEqual(args[args.index(feature) - 1], "--disable")
        for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", 'web_search="disabled"'):
            self.assertIn(flag, args)


if __name__ == "__main__":
    unittest.main()
