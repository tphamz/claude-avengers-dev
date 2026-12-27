"""Offline CLI containment check. These tests never start a provider CLI."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools/cli-boundary.py"
spec = importlib.util.spec_from_file_location("cli_boundary", TOOL)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

MACOS = sys.platform == "darwin" and os.access(cli.SANDBOX, os.X_OK)
OUT = {"claude": (1, '{"loggedIn": false, "authMethod": "none"}'), "codex": (1, "Not logged in\n")}


class CliBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    def fake(self, name="claude"):
        path = self.tmp / name
        path.write_bytes(bytes.fromhex("cffaedfe") + b"not runnable")
        return path

    def run_fake(self, status=None, version=None):
        """Run the whole check with replies in place of sandboxed processes."""
        versions = {"claude": (0, "2.1.0 (Claude Code)\n"), "codex": (0, "codex-cli 0.99.0\n")}

        def reply(binary, args, *_, **__):
            if args == ["--version"]:
                return version or versions[binary.name]
            result = status or OUT[binary.name]
            if isinstance(result, Exception):
                raise result
            return result

        with patch.object(cli, "sandboxed", side_effect=reply), \
                patch.object(cli, "probe", return_value={}):
            return cli.run({name: self.fake(name) for name in OUT})

    def test_offline_result_records_only_digest_version_and_identity(self):
        report = self.run_fake()
        self.assertEqual(report["result"], "qualified-offline")
        self.assertEqual(report["credentialed_inference"], "not tested")
        self.assertEqual(report["binaries"]["claude"], dict(
            sha256=cli.digest(self.tmp / "claude"), version="2.1.0", identity="absent"))
        self.assertEqual(report["binaries"]["codex"]["version"], "0.99.0")
        self.assertNotIn(str(self.tmp), json.dumps(report))

    def test_unrecognized_or_failed_status_is_inconclusive(self):
        for status in ((1, "unexpected"), (134, ""), cli.BoundaryError("timed out")):
            with self.subTest(status):
                self.assertEqual(self.run_fake(status)["result"], "inconclusive")

    def test_identity(self):
        cases = [("claude", 1, 'warning\n{"loggedIn": false}', "absent"),
                 ("claude", 0, '{"loggedIn": true}', "present"),
                 ("claude", 0, '{"loggedIn": 0}', "inconclusive"),
                 ("claude", 9, '{"loggedIn": false}', "inconclusive"),
                 ("claude", 0, "{}", "inconclusive"),
                 ("codex", 0, "Logged in using ChatGPT", "present"),
                 ("codex", 1, "Not logged in", "absent"),
                 ("codex", 0, "Not logged in", "inconclusive"),
                 ("codex", 1, "Error: not permitted", "inconclusive")]
        for name, code, output, expected in cases:
            with self.subTest(name=name, output=output):
                self.assertEqual(cli.identity(name, code, output), expected)

    def test_visible_identity_fails(self):
        self.assertEqual(self.run_fake((0, '{"loggedIn": true}\nLogged in'))["result"], "failed")

    def test_binary_that_does_not_start_is_an_error(self):
        for version in ((65, "sandbox-exec: failed"), (0, "something else")):
            with self.subTest(version), self.assertRaisesRegex(cli.BoundaryError, "did not start"):
                self.run_fake(version=version)

    def test_changed_binary_is_an_error(self):
        with patch.object(cli, "digest", side_effect=["a", "b"]), \
                self.assertRaisesRegex(cli.BoundaryError, "changed"):
            self.run_fake()

    def test_failed_probe_prevents_any_cli_start(self):
        with patch.object(cli, "probe", side_effect=cli.BoundaryError("open")), \
                patch.object(cli, "sandboxed") as launch, self.assertRaises(cli.BoundaryError):
            cli.run(dict(claude=self.fake()))
        launch.assert_not_called()

    def test_launchers_and_missing_binaries_are_refused(self):
        script = self.tmp / "script"
        script.write_text("#!/usr/bin/env node\n")
        for path in (script, self.tmp, self.tmp / "missing"):
            with self.subTest(path), self.assertRaises(cli.BoundaryError):
                cli.resolve("codex", path)

    def test_no_launch_without_the_sandbox(self):
        with patch.object(cli.subprocess, "Popen") as launch:
            with patch.object(cli.sys, "platform", "linux"), self.assertRaises(cli.BoundaryError):
                cli.sandboxed(self.fake(), ["--version"])
            with patch.object(cli, "SANDBOX", str(self.tmp / "missing")), \
                    self.assertRaises(cli.BoundaryError):
                cli.sandboxed(self.fake(), ["--version"])
        launch.assert_not_called()

    def test_launch_is_minimal_and_paths_stay_out_of_the_policy(self):
        hostile = self.tmp / 'x")(allow default)("'
        with patch.dict(os.environ, ANTHROPIC_API_KEY="fake", CODEX_HOME="/fake"), \
                patch.object(cli.sys, "platform", "darwin"), \
                patch.object(cli, "SANDBOX", sys.executable), \
                patch.object(cli, "collect", return_value=(0, "")), \
                patch.object(cli.subprocess, "Popen") as launch:
            cli.sandboxed(hostile, ["--version"])
        (argv,), options = launch.call_args
        self.assertEqual(argv[:3], [sys.executable, "-p", cli.POLICY])
        self.assertIn("BIN=%s" % hostile, argv)
        self.assertEqual(argv[-2:], [str(hostile), "--version"])
        self.assertEqual(set(options["env"]), {"HOME", "TMPDIR", "PATH", "LANG", "DISABLE_AUTOUPDATER",
                                               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"})
        self.assertEqual(options["env"]["HOME"], options["cwd"])
        self.assertNotEqual(options["cwd"], os.environ["HOME"])
        self.assertEqual((options["stdin"], options["close_fds"]), (subprocess.DEVNULL, True))

    def test_hung_or_flooding_process_is_stopped(self):
        for program, reason in (("import time; time.sleep(60)", "timed out"),
                                ("while True: print('x' * 4096)", "too large")):
            proc = subprocess.Popen([sys.executable, "-I", "-c", program], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            limit = 1 if reason == "timed out" else 30
            with self.subTest(reason), patch.object(cli, "TIMEOUT", limit), \
                    self.assertRaisesRegex(cli.BoundaryError, reason):
                cli.collect(proc)
            self.assertIsNotNone(proc.returncode)

    def test_exit_codes(self):
        for result, code in (("qualified-offline", 0), ("inconclusive", 1), ("failed", 1)):
            with self.subTest(result), patch.object(cli, "run", return_value=dict(result=result)), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["run", "--claude", "x"]), code)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["run"])

    @unittest.skipUnless(MACOS, "macOS sandbox-exec is required")
    def test_denied_accesses(self):
        self.assertEqual(cli.probe(), dict.fromkeys(cli.PROBES, True))

    @unittest.skipUnless(MACOS, "macOS sandbox-exec is required")
    def test_probe_detects_a_weaker_policy(self):
        for rule, name in (("(allow network-outbound)", "tcp"), ("(allow file-read*)", "read"),
                           ("(allow process-fork)", "fork")):
            with self.subTest(rule), patch.object(cli, "POLICY", cli.POLICY + rule + "\n"), \
                    self.assertRaisesRegex(cli.BoundaryError, r"failed: .*\b%s\b" % name):
                cli.probe()


if __name__ == "__main__":
    unittest.main()
