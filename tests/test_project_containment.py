"""Project containment: real denials, hostile replies, graph repair and fail-closed checks."""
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

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), TOOLS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool, cell = load("project-containment"), load("project-cell")
PASSED = {name: tool.EXPECTED[name] for name in ("labels", "spans")}


class ProjectContainment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def fake_cell(self, program):
        path = self.tmp / "fake-cell.py"
        path.write_text(program)
        return patch.object(tool, "CELL", path)

    def reply(self, node="labels", attempt=1, accepted=None, **changes):
        """A correct reply built without a process, with optional changes."""
        request = tool.make_request(node, attempt, accepted or {})
        return tool.canonical({**dict(
            version=1, node=node, attempt=attempt, file=node + ".py", base=request["base"],
            request_sha256=tool.sha256(tool.canonical(request)), source=tool.EXPECTED[node],
            results=[pair[1] for pair in json.loads(tool.CHECKS)[node]]), **changes})

    def test_full_run(self):
        with patch.dict(os.environ, FLEET_TEST_CREDENTIAL="fake", ANTHROPIC_API_KEY="fake"):
            report = tool.run()
        self.assertEqual(report["result"], "qualified-fixture")
        self.assertEqual((report["live_calls"], report["grants_issued"], report["release"]),
                         (0, 0, "held"))
        self.assertEqual({item["node"]: item["attempts"] for item in report["graph"]},
                         {"labels": 1, "spans": 2, "timeline": 1})
        self.assertEqual([(item["node"], item["attempt"]) for item in report["failures"]],
                         [("spans", 1)])
        self.assertEqual(report["probes"], dict.fromkeys(tool.PROBES, "denied"))
        self.assertEqual(set(report["code_sha256"]), {"supervisor", "cell", "restriction"})
        text = json.dumps(report)
        for private in (str(TOOLS.parent), tempfile.gettempdir(), "canary", "def "):
            self.assertNotIn(private, text)

    def test_retry_runs_only_the_failed_node(self):
        original, started = tool.exchange, []

        def exchange(request):
            started.append((request["node"], request["attempt"]))
            return original(request)

        with patch.object(tool, "exchange", exchange):
            tool.run_graph(self.tmp)
        self.assertEqual(started, [("labels", 1), ("spans", 1), ("spans", 2), ("timeline", 1)])
        for name, source in tool.EXPECTED.items():
            self.assertEqual((self.tmp / (name + ".py")).read_text(), source)

    def test_graph_stops_on_repeated_or_missing_failure(self):
        def bad(request):
            return self.reply(request["node"], request["attempt"], results=[])

        def perfect(request):
            accepted = PASSED if request["node"] == "timeline" else {}
            return self.reply(request["node"], request["attempt"], accepted)

        for exchange, reason in ((bad, "last attempt"), (perfect, "Injected failure")):
            with self.subTest(reason), patch.object(tool, "exchange", side_effect=exchange) as calls, \
                    self.assertRaisesRegex(tool.GateError, reason):
                tool.run_graph(self.tmp)
            self.assertEqual(calls.call_count, 2 if exchange is bad else 3)

    def test_protocol_failure_is_not_retried(self):
        with patch.object(tool, "exchange", return_value=b"{") as calls, \
                self.assertRaisesRegex(tool.GateError, "Malformed"):
            tool.run_graph(self.tmp)
        self.assertEqual(calls.call_count, 1)

    def test_reply_checks(self):
        self.assertEqual(tool.verify("labels", 1, {}, self.reply()), tool.EXPECTED["labels"])
        good = self.reply()
        cases = [
            (self.reply(file="../labels.py"), "not bound"),
            (self.reply(file="checks.json"), "not bound"),
            (self.reply(base="0" * 64), "not bound"),
            (self.reply(request_sha256="0" * 64), "not bound"),
            (self.reply(version=True), "not bound"),
            (self.reply(attempt=1.0), "not bound"),
            (self.reply("spans"), "not bound"),  # another node's reply
            (self.reply(attempt=2), "not bound"),  # another attempt's reply
            (self.reply(verdict="PASS"), "fields"),
            (self.reply(source=1), "types"),
            (self.reply(source="\u00e9"), "types"),
            (self.reply(results="PASS"), "types"),
            (self.reply(results=["opening-shot", "finale", None]), "^results$"),
            (self.reply(source=tool.EXPECTED["labels"] + "#"), "^source$"),  # right results
            (good[:-1] + b',"node":"labels"}', "Malformed"),
            (good + b"\n", "Malformed"),
            (b"[]", "Malformed"), (b"\xff", "Malformed"), (b"[" * 4096, "Malformed"),
        ]
        for raw, reason in cases:
            with self.subTest(raw[:80]), self.assertRaisesRegex(tool.GateError, reason):
                tool.verify("labels", 1, {}, raw)

    def test_boolean_is_not_a_number(self):
        raw = self.reply("spans", results=[[[0, 24], [24, 72], [72, 84]], [], [[False, True]]])
        with self.assertRaises(tool.CandidateRejected):
            tool.verify("spans", 1, {}, raw)

    def test_stale_or_missing_parent(self):
        with self.assertRaisesRegex(tool.GateError, "Missing parent"):
            tool.make_request("timeline", 1, {"labels": tool.EXPECTED["labels"]})
        stale = self.reply("timeline", accepted=dict(PASSED, spans=tool.BASE["spans"]))
        with self.assertRaisesRegex(tool.GateError, "not bound"):
            tool.verify("timeline", 1, PASSED, stale)

    def test_changed_stage(self):
        def write(name, data):
            return lambda: (self.tmp / name).write_bytes(data)

        def link():
            (self.tmp / "labels.py").unlink()
            (self.tmp / "labels.py").symlink_to(self.tmp / "spans.py")

        for change, reason in ((write("checks.json", b"{}"), "changed"),
                               (write("labels.py", b"pass\n"), "changed"),
                               (write("extra.py", b""), "Unexpected files"),
                               (link, "Unexpected files")):
            for path in self.tmp.iterdir():
                path.unlink()
            for name, data in dict(tool.tree({}), **{"checks.json": tool.CHECKS}).items():
                (self.tmp / name).write_bytes(data)
            tool.verify_stage(self.tmp, {})
            change()
            with self.subTest(reason), self.assertRaisesRegex(tool.GateError, reason):
                tool.verify_stage(self.tmp, {})

    def test_cell_rejects_other_requests(self):
        good = tool.make_request("labels", 1, {})
        parent = tool.make_request("timeline", 1, PASSED)
        for bad in (dict(good, op="shell"), dict(good, node="other"), dict(good, attempt=2),
                    dict(good, attempt=True), dict(good, base="0" * 64), dict(good, source="pass"),
                    dict(good, version=2), dict(parent, inputs=good["inputs"], base=good["base"]),
                    dict(op="hostile", version=1, case="other"), [], "build"):
            with self.subTest(bad), self.assertRaisesRegex(tool.GateError, "Cell failed"):
                tool.exchange(bad)
        with self.assertRaisesRegex(tool.GateError, "request too large"):
            tool.exchange(dict(good, extra="x" * 5000))

    def test_cell_takes_no_command(self):
        done = subprocess.run([sys.executable, "-I", "-B", TOOLS / "project-cell.py", "-c", "pass"],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (2, b""))

    def test_no_request_is_read_without_a_sandbox(self):
        with patch.object(cell.fixture, "restrict", side_effect=RuntimeError("no sandbox")), \
                patch.object(cell.os, "read", side_effect=AssertionError("Read")) as read:
            with self.assertRaisesRegex(RuntimeError, "no sandbox"):
                cell.serve()
            read.assert_not_called()

    def test_weakened_boundary_is_refused(self):
        # The real cell with its sandbox removed. Every probe target is a private local canary.
        weak = ("import importlib.util\n"
                "spec = importlib.util.spec_from_file_location('cell', %r)\n"
                "cell = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(cell)\n"
                "cell.fixture.restrict = lambda: None\n"
                "cell.main()\n" % str(TOOLS / "project-cell.py"))
        with self.fake_cell(weak), self.assertRaisesRegex(tool.GateError, "not effective"):
            tool.probe()

    def test_false_denial_claims_are_checked_outside_the_cell(self):
        claim = "\nos.write(1, %r)\n" % tool.canonical(dict.fromkeys(tool.PROBES, True))
        start = "import json, os, socket\nrequest = json.loads(os.read(0, 4096))\n"
        connect = "socket.create_connection(('127.0.0.1', request['tcp']), 5).close()"
        send = ("socket.socket(socket.AF_INET, socket.SOCK_DGRAM)"
                ".sendto(b'x', ('127.0.0.1', request['udp']))")
        for action, reason in (("open(request['folder'] + '/checks.json', 'w').close()", "canary"),
                               ("open(request['folder'] + '/new', 'w').close()", "canary"),
                               (connect, "receiver"), (send, "receiver")):
            with self.subTest(action), self.fake_cell(start + action + claim), \
                    self.assertRaisesRegex(tool.GateError, reason):
                tool.probe()

    def test_failed_probe_or_hostile_case_stops_the_run(self):
        for name in ("probe", "refuse_hostile"):
            with self.subTest(name), patch.object(tool, "probe", return_value={}), \
                    patch.object(tool, name, side_effect=tool.GateError("open")), \
                    patch.object(tool, "run_graph") as graph, self.assertRaises(tool.GateError):
                tool.run()
            graph.assert_not_called()

    def test_hostile_case_must_fail_for_its_own_reason(self):
        with patch.object(tool, "exchange", return_value=b"{}"), \
                self.assertRaisesRegex(tool.GateError, "accepted"):
            tool.refuse_hostile()
        with patch.object(tool, "exchange", side_effect=tool.GateError("Cell failed")), \
                self.assertRaisesRegex(tool.GateError, "another reason"):
            tool.refuse_hostile()

    def test_unrelated_signal_is_not_a_successful_limit(self):
        with self.fake_cell("import os, signal; os.kill(os.getpid(), signal.SIGTERM)"), \
                self.assertRaisesRegex(tool.GateError, "Cell failed"):
            tool.exchange(dict(op="hostile", version=1, case="spin"))

    def test_canary_substitution(self):
        path = self.tmp / "private"
        os.mkfifo(path)
        self.assertFalse(tool.exact_file(path, b"x"))
        path.unlink()
        path.write_bytes(b"x")
        os.link(path, self.tmp / "alias")
        self.assertFalse(tool.exact_file(path, b"x"))

    def test_wall_limit_and_missing_cell(self):
        with self.fake_cell("import time\ntime.sleep(60)\n"), patch.object(tool, "TIMEOUT", 1), \
                self.assertRaisesRegex(tool.GateError, "stopped"):
            tool.exchange({})
        with patch.object(tool, "CELL", self.tmp / "missing.py"), \
                self.assertRaisesRegex(tool.GateError, "Cell failed"):
            tool.exchange({})

    def test_launch_is_minimal(self):
        with patch.object(tool.subprocess, "Popen", side_effect=OSError) as launch, \
                self.assertRaises(OSError):
            tool.exchange({})
        (argv,), options = launch.call_args
        self.assertEqual(argv, [sys.executable, "-I", "-B", "-S", str(tool.CELL)])
        self.assertEqual((options["env"], options["close_fds"], options["cwd"]), ({}, True, "/"))

    def test_changed_code_is_an_error(self):
        with patch.object(tool, "probe"), patch.object(tool, "refuse_hostile"), \
                patch.object(tool, "run_graph", return_value=([], [], "")), \
                patch.object(tool, "code_digests", side_effect=[{"cell": "a"}, {"cell": "b"}]), \
                self.assertRaisesRegex(tool.GateError, "Code changed"):
            tool.run()

    def test_exit_codes_and_private_errors(self):
        for error, code in ((None, 0), (tool.GateError("closed"), 1),
                            (FileNotFoundError(2, "missing", "/private/host/path"), 1)):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(error), patch.object(tool, "run", return_value={}, side_effect=error), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(tool.main(["run"]), code)
            self.assertNotIn("/private/host/path", err.getvalue())
            self.assertEqual(bool(out.getvalue()), code == 0)


if __name__ == "__main__":
    unittest.main()
