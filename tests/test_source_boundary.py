"""Isolated source worker: denied accesses, exact repair, fail-closed replies and replay."""
import contextlib
import fcntl
import importlib.util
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


supervisor, boundary = load("source-worker"), load("source-boundary")
rc, f = supervisor.rc, supervisor.f
BEFORE, AFTER = supervisor.BEFORE, supervisor.AFTER


def request(before=BEFORE, after=AFTER, **changes):
    return {**dict(op="repair", version=1, file="test_smoke.py", before=before.decode(),
                   after=after.decode(), before_sha256=supervisor.sha256(before),
                   after_sha256=supervisor.sha256(after)), **changes}


class SourceBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith("GIT_"):
                del os.environ[key]
        rc.isolate()

    def test_denied_accesses(self):
        with patch.dict(os.environ, FLEET_TEST_CREDENTIAL="fake", ANTHROPIC_API_KEY="fake"):
            self.assertEqual(set(supervisor.probe()), supervisor.PROBES)

    def test_canary_descriptor_is_spare_and_cleaned_up(self):
        original, seen = supervisor.exchange, []

        def exchange(item):
            canary = os.stat(item["path"])
            for fd in range(256):
                with contextlib.suppress(OSError):
                    if os.path.samestat(os.fstat(fd), canary):
                        seen.append((fd, os.get_inheritable(fd)))
            self.assertIn((item["fd"], True), seen)
            return original(item)

        with (self.tmp / "occupied").open("wb") as source:
            occupied = fcntl.fcntl(source.fileno(), fcntl.F_DUPFD_CLOEXEC, 200)
            try:
                with patch.object(supervisor, "exchange", exchange):
                    supervisor.probe()
                self.assertTrue(os.path.samestat(os.fstat(occupied), os.fstat(source.fileno())))
                self.assertFalse(os.get_inheritable(occupied))
            finally:
                os.close(occupied)
        self.assertEqual(sorted(inheritable for _, inheritable in seen), [False, True])
        spare, = (fd for fd, inheritable in seen if inheritable)
        self.assertNotEqual(spare, occupied)
        with self.assertRaises(OSError):
            os.fstat(spare)

    def test_fifo_evidence_is_refused_without_blocking(self):
        folder = self.tmp / "pipes"
        folder.mkdir(mode=0o700)
        os.mkfifo(folder / "result.json", 0o600)
        # A separate process, so a regression fails by timeout instead of hanging the suite.
        done = subprocess.run([sys.executable, "-I", "-B", TOOLS / "source-worker.py", "replay", folder],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Unsafe evidence file", done.stderr)

    def test_exact_repair(self):
        replacement, result = supervisor.repair(BEFORE, AFTER)
        self.assertEqual((replacement["old"], replacement["new"], result), ("5", "4", AFTER))

    def test_worker_rejects_everything_else(self):
        other = BEFORE.replace(b"5", b"6")
        bad = [request(after=other), request(after=BEFORE), request(after=AFTER + b"\n"),
               request(before=AFTER, after=BEFORE), request(after=AFTER.replace(b"2 + 2", b"3 + 1")),
               request(file="../test_smoke.py"), request(version=True), request(op="shell"),
               request(after_sha256="0" * 64), request(extra=1), request(before=BEFORE, after=b"x" * 41),
               [], "repair"]
        for item in bad:
            with self.subTest(item), self.assertRaises(f.GateError):
                supervisor.exchange(item)
        with self.assertRaisesRegex(f.GateError, "too large"):
            supervisor.exchange(request(extra="x" * 5000))
        for pair in ((BEFORE, other), (AFTER, AFTER), (BEFORE, AFTER.rstrip())):
            with self.assertRaisesRegex(f.GateError, "exact"):
                supervisor.repair(*pair)

    def test_no_request_is_read_without_a_sandbox(self):
        with patch.object(boundary.fixture, "restrict", side_effect=RuntimeError("no sandbox")), \
                patch.object(boundary.os, "read", side_effect=AssertionError("Read")) as read:
            with self.assertRaisesRegex(RuntimeError, "no sandbox"):
                boundary.serve()
            read.assert_not_called()

    def test_duplicate_keys(self):
        with self.assertRaises(ValueError):
            json.loads('{"op":"repair","op":"probe"}', object_pairs_hook=boundary.unique)

    def test_missing_malformed_flooding_or_hung_worker(self):
        with patch.object(supervisor, "WORKER", self.tmp / "missing.py"):
            with self.assertRaises(f.GateError):
                supervisor.repair(BEFORE, AFTER)
        programs = {"empty": "pass", "junk": "print('{}')", "error": "print('{}'); raise SystemExit(1)",
                    "flood": "import sys\nwhile True: sys.stdout.write('x' * 4096)",
                    "hang": "import time\ntime.sleep(60)"}
        fake = self.tmp / "fake.py"
        for name, program in programs.items():
            fake.write_text(program)
            with self.subTest(name), patch.object(supervisor, "WORKER", fake), \
                    patch.object(supervisor, "TIMEOUT", 1), self.assertRaises(f.GateError):
                supervisor.repair(BEFORE, AFTER)

    def trial(self, after=AFTER, extra=False):
        """Synthetic bundle in the retained trial's layout. Not provider evidence."""
        repo, folder = self.tmp / "trial", self.tmp / "evidence"
        folder.mkdir(mode=0o700)
        rc.git(self.tmp, "init", "--quiet", "--template=", "-b", "main", "trial")
        rc.git(repo, "commit", "--allow-empty", "-qm", "base")
        commits = []
        for source in (BEFORE, after):
            (repo / "test_smoke.py").write_bytes(source)
            if extra:
                (repo / "extra.py").write_text("raise RuntimeError\n")
            rc.git(repo, "add", ".")
            rc.git(repo, "commit", "-qm", "fixture")
            commits.append(rc.git(repo, "rev-parse", "HEAD"))
        bundle = folder / "candidate.bundle"
        rc.git(repo, "bundle", "create", "--quiet", str(bundle), "HEAD")
        base, candidate = commits
        receipt = dict(provider="codex", base=base, candidate=candidate,
                       sha256=supervisor.sha256(bundle.read_bytes()),
                       reviews=[dict(commit=base, verdict="FAIL"), dict(commit=candidate, verdict="PASS")])
        (folder / "result.json").write_text(json.dumps(receipt))
        return folder, receipt

    @contextlib.contextmanager
    def published(self, receipt):
        gates = self.tmp / "gates.json"
        gates.write_text(json.dumps(dict(providers=dict(codex=receipt))))
        with patch.object(supervisor, "GATES", gates):
            yield

    def test_replay(self):
        folder, receipt = self.trial()
        with self.published(receipt):
            report = supervisor.replay(folder)
        self.assertEqual((report["result"], report["candidate"]), ("verified", receipt["candidate"]))
        self.assertEqual((report["provider_calls"], report["grants_issued"]), (0, 0))
        self.assertEqual(report["provider_cli_containment"], "open")

    def test_unpublished_or_altered_evidence_is_never_consumed(self):
        folder, receipt = self.trial()
        with patch.object(supervisor, "exchange", side_effect=AssertionError("Consumed")):
            with self.assertRaisesRegex(f.GateError, "Receipt"):
                supervisor.replay(folder)  # real published gates, synthetic receipt
            with self.published(receipt):
                bundle = folder / "candidate.bundle"
                original = bundle.read_bytes()
                bundle.write_bytes(original + b"x")
                with self.assertRaisesRegex(f.GateError, "Bundle"):
                    supervisor.replay(folder)
                bundle.write_bytes(original)
                folder.chmod(0o755)
                with self.assertRaisesRegex(f.GateError, "private"):
                    supervisor.replay(folder)

    def test_replay_rejects_other_source(self):
        for label, options, reason in (("content", dict(after=BEFORE.replace(b"5", b"6")), "exact"),
                                       ("scope", dict(extra=True), "one file")):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(self, "tmp", Path(tmp).resolve()):
                folder, receipt = self.trial(**options)
                with self.published(receipt), self.assertRaisesRegex(f.GateError, reason):
                    supervisor.replay(folder)


if __name__ == "__main__":
    unittest.main()
