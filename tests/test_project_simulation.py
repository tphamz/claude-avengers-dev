"""Beta simulations use real audit inputs, no provider access and isolated state."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import simulation as sim
finally:
    sys.path.pop(0)


def fixture(root):
    sources, objectives = [], []
    for name, priority, deps in (("alpha", 3, []), ("beta", 2, []), ("join", 1, ["alpha", "beta"])):
        path = root / (name + ".py")
        path.write_text("# fixture " + name)
        sources.append(dict(id=name, kind="source", path=path.name))
        title = "Exercise " + name
        acceptance = ["Fixture passes"]
        unit = dict(id=name, objective=title, acceptance=acceptance,
                    worktree=str(root.parent / name), check_argv=["never-execute", name])
        package = dict(id=name, objective=title, acceptance=acceptance,
                       base_ref="refs/heads/main", units=[unit])
        objectives.append(dict(id=name, title=title, requires=deps, priority=priority,
                               inputs={name: hashlib.sha256(path.read_bytes()).hexdigest()},
                               acceptance=acceptance, status="pending", package=package))
    return dict(version=1, id="sample", sources=sources, objectives=objectives,
                supervision=dict(mode="autonomous", milestones=[]))


class SimulationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home / "project"
        self.root.mkdir()
        self.request = self.home / "request.json"
        self.data = fixture(self.root)
        self.write()
        self.path, _ = sim.paths(self.root)

    def write(self):
        self.request.write_text(json.dumps(self.data))

    def step(self, action="run", **kwargs):
        with patch("subprocess.Popen", side_effect=AssertionError("live command")):
            return sim.manage(self.root, self.request, action, **kwargs)

    def test_progress_resume_and_idempotence(self):
        before = {f: f.read_bytes() for f in self.root.iterdir()}
        first = self.step(limit=1)
        self.assertEqual((first["reason"], first["completed"]), ("limit", ["alpha"]))
        self.assertEqual(first["next_objective"], "beta")
        self.assertIn("join", first["blocked"])
        self.step("pause")
        self.assertEqual(self.step()["reason"], "paused")
        last = self.step("resume")
        self.assertEqual(last["reason"], "complete")
        self.assertEqual(last["completed"], ["alpha", "beta", "join"])
        self.assertEqual(last["usage"]["missions"], 2)
        self.assertFalse(last["execution_authorized"])
        self.assertEqual(last["results"]["join"]["trace"]["batches"],
                         [["join"], ["join-review"], ["join-check"]])
        self.assertEqual(self.step()["usage"]["missions"], 0)
        self.assertEqual(before, {f: f.read_bytes() for f in self.root.iterdir()})
        self.assertIn("Offline simulation", sim.markdown(last))

    def test_selective_repair_and_no_duplicate_sibling(self):
        failed = self.step(faults={"alpha": "defect"})
        self.assertEqual(failed["completed"], ["beta"])
        self.assertEqual(failed["results"]["alpha"]["owner"], "thor")
        self.assertEqual(failed["reason"], "blocked")
        result = self.step(retry="alpha")
        self.assertEqual(result["attempts"], {"alpha": 2, "beta": 1, "join": 1})
        self.assertEqual(result["results"]["beta"], failed["results"]["beta"])
        self.assertEqual(result["reason"], "complete")

    def test_repeated_failure_escalates(self):
        self.step(faults={"alpha": "provider"})
        self.step(retry="alpha", faults={"alpha": "check"})
        with self.assertRaisesRegex(sim.fleet.GateError, "exhausted"):
            self.step(retry="alpha")

    def test_restoring_pin_restores_failure_and_budget(self):
        source = self.root / "alpha.py"
        original = source.read_bytes()
        self.step(faults={"alpha": "provider"})
        for attempt in (1, 2):
            source.write_text("# drift")
            self.step()
            source.write_bytes(original)
            result = self.step()
            self.assertEqual(result["reason"], "blocked")
            self.assertEqual(result["attempts"], {"alpha": attempt, "beta": 1})
            if attempt == 1:
                self.step(retry="alpha", faults={"alpha": "check"})
        with self.assertRaisesRegex(sim.fleet.GateError, "exhausted"):
            self.step(retry="alpha")

    def test_abandon_unknown_retry_preserves_exhausted_hold(self):
        self.step(faults={"alpha": "provider"})
        self.step(retry="alpha", faults={"alpha": "unknown"})
        self.step("abandon")
        self.assertEqual(self.step()["reason"], "blocked")
        with self.assertRaisesRegex(sim.fleet.GateError, "exhausted"):
            self.step(retry="alpha")

    def test_interrupted_retry_without_receipt_remains_available(self):
        self.step(faults={"alpha": "provider"})
        with patch.object(sim, "dispatch", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step(retry="alpha")
        self.step("abandon")
        self.assertEqual(self.step()["reason"], "blocked")
        result = self.step(retry="alpha")
        self.assertEqual(result["reason"], "complete")
        self.assertEqual(result["usage"]["retries"], 1)

    def test_unknown_precedes_pause(self):
        self.step(faults={"alpha": "unknown"})
        self.step("pause")
        result = self.step("resume")
        self.assertEqual(result["reason"], "unknown outcome")
        self.assertEqual(result["eligible"], [])
        self.assertIsNone(result["next_objective"])
        self.step("abandon")
        self.assertEqual(self.step("resume")["reason"], "complete")

    def test_unknown_never_replays(self):
        self.assertEqual(self.step(faults={"alpha": "unknown"})["reason"], "unknown outcome")
        self.assertEqual(self.step()["attempts"], {"alpha": 1})
        with self.assertRaises(sim.fleet.GateError):
            self.step(retry="alpha")

    def test_unknown_blocks_after_contract_change(self):
        self.step(faults={"alpha": "unknown"})
        self.data["objectives"][0]["priority"] = 4
        self.write()
        result = self.step()
        self.assertEqual(result["reason"], "unknown outcome")
        self.assertFalse(result["eligible"])
        self.assertEqual(self.step("abandon")["completed"], [])
        self.assertEqual(self.step()["attempts"]["alpha"], 2)

    def test_retry_selection_and_revision_budget(self):
        self.step(limit=1, faults={"alpha": "review"})
        self.step("pause")
        self.assertEqual(self.step(retry="alpha")["usage"]["retries"], 0)
        self.step("resume", retry="alpha", faults={"alpha": "check"})
        self.data["objectives"][0]["priority"] = 4
        self.write()
        self.step(faults={"alpha": "review"})
        self.assertEqual(self.step(retry="alpha")["usage"]["retries"], 2)

    def test_receipt_survives_interruption(self):
        with patch.object(sim, "reconcile", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step()
        self.assertEqual(self.step()["reason"], "recovery required")
        self.assertEqual(self.step("recover")["completed"], ["alpha"])
        self.assertEqual(self.step()["attempts"]["alpha"], 1)

    def test_intent_is_not_proof(self):
        with patch.object(sim, "dispatch", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.step()
        with self.assertRaisesRegex(sim.fleet.GateError, "unknown"):
            self.step("recover")
        self.assertEqual(self.step()["reason"], "recovery required")
        self.assertEqual(self.step("abandon")["completed"], [])
        self.assertEqual(self.step()["attempts"]["alpha"], 2)

    def test_new_pin_invalidates_only_descendants(self):
        before = self.step()
        path = self.root / "alpha.py"
        path.write_text("# new")
        status = self.step("status")
        self.assertEqual(set(status["stale"]), {"alpha", "join"})
        self.assertEqual(status["completed"], ["beta"])
        self.assertEqual(self.step()["reason"], "blocked")
        self.data["objectives"][0]["inputs"]["alpha"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.write()
        after = self.step()
        self.assertEqual(after["attempts"], {"alpha": 2, "beta": 1, "join": 2})
        self.assertEqual(after["results"]["beta"], before["results"]["beta"])

    def test_lock_and_tamper(self):
        with sim.fleet.locked(self.path):
            with self.assertRaisesRegex(sim.fleet.GateError, "lock"):
                self.step()
        self.step()
        self.path.write_text(self.path.read_text().replace('"generation": 1', '"generation": 9'))
        with self.assertRaisesRegex(sim.fleet.GateError, "authentication"):
            self.step()

    def test_bad_receipt_cannot_promote(self):
        state = self.step(limit=1)
        path = sim.receipt_path(self.path, state["results"]["alpha"]["intent"])
        path.write_text("{}")
        with self.assertRaises(sim.fleet.GateError):
            self.step()

    def test_undeclared_rules_block_and_invalid_limit(self):
        self.step(limit=1)
        (self.root / "AGENTS.md").write_text("Do not change anything.")
        with self.assertRaises(sim.fleet.GateError):
            self.step()
        for limit in (0, -1, 21, True):
            with self.assertRaises(sim.fleet.GateError):
                self.step(limit=limit)

    def test_cli_restart_and_markdown(self):
        cmd = [sys.executable, "-I", "-B", str(SCRIPTS / "simulation.py")]
        out = subprocess.check_output(cmd + ["run", self.root, self.request], text=True)
        self.assertEqual(json.loads(out)["reason"], "complete")
        out = subprocess.check_output(cmd + ["status", self.root, self.request, "--markdown"], text=True)
        self.assertIn("alpha, beta, join", out)


if __name__ == "__main__":
    unittest.main()
