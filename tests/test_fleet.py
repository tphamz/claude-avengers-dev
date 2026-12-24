"""Offline fleet tests: real temporary Git worktrees, fake CLI model responses."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-mission/scripts"
sys.path.insert(0, str(SCRIPTS))
import fleet

PASS = {"verdict": "PASS", "summary": "Independent review", "findings": []}
FAIL = {"verdict": "FAIL", "summary": "Defect", "findings": [{"severity": "critical", "location": "file", "description": "Fix it"}]}


class FleetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.repo = self.root / "repo"; self.repo.mkdir()
        self.run_git(self.repo, "init", "-q"); self.run_git(self.repo, "config", "user.email", "test@example.invalid")
        self.run_git(self.repo, "config", "user.name", "Fleet Tests")
        (self.repo / "README").write_text("base\n"); self.run_git(self.repo, "add", "."); self.run_git(self.repo, "commit", "-qm", "base")
        self.state_path = self.root / "mission.json"
        self.root_graph = {"id": "demo", "objective": "Deliver demo", "acceptance": ["Both features work"], "tasks": []}

    def run_git(self, path, *args):
        return subprocess.check_output(["git", "-C", str(path), *args], stderr=subprocess.DEVNULL, text=True).strip()

    def worktree(self, name):
        path = self.root / name
        self.run_git(self.repo, "worktree", "add", "-b", "avengers/" + name, str(path)); return str(path)

    def chain(self, name, path, kind="build", deps=(), resource=None):
        base = {"id": name, "kind": kind, "worktree": path, "objective": "Implement " + name, "acceptance": [name], "depends_on": list(deps)}
        if kind == "build": base["role"] = "thor"
        review = {"id": name+"-review", "kind": "review", "role": "captain", "worktree": path, "target": name, "objective": "Review", "depends_on": [name]}
        check = {"id": name+"-check", "kind": "check", "worktree": path, "target": name, "objective": "Test", "depends_on": [name+"-review"], "argv": [sys.executable, "-c", "print('ok')"], "resources": resource or {}}
        return [base, review, check]

    def state(self, tasks, **kw):
        graph = fleet.normalize({**self.root_graph, "tasks": tasks, **kw})
        state = fleet.new_state(self.repo, graph, self.state_path); state["stage"] = "approved"; return state

    def fake_agent(self, graph, task, context, log):
        if task["kind"] == "build":
            p = Path(task["worktree"]); f = p / (task["id"] + ".txt"); f.write_text(str(time.monotonic_ns()))
            self.run_git(p, "add", "."); self.run_git(p, "commit", "-qm", "build"); return "built"
        if task["kind"] == "review": return PASS
        return "research"

    def test_parallel_worktrees_and_real_integration(self):
        a,b,i = (self.worktree(x) for x in ("alpha", "beta", "integration"))
        tasks = self.chain("alpha", a, resource={"e2e":1}) + self.chain("beta", b, resource={"e2e":1}) + self.chain("combined", i, "integrate", ["alpha-check", "beta-check"], {"e2e":1})
        state = self.state(tasks)
        self.assertEqual(state["graph"]["workflow"], "graph")
        barrier = threading.Barrier(2)
        def fake(graph, task, context, log):
            if task["kind"] == "build": barrier.wait(timeout=5)
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        self.assertGreaterEqual(state["peak_concurrency"], 2)
        self.assertTrue((Path(i)/"alpha.txt").exists()); self.assertTrue((Path(i)/"beta.txt").exists())
        self.assertEqual(state["tasks"]["combined-check"]["result"]["commit"], self.run_git(i,"rev-parse","HEAD"))

    def test_exclusive_resource_and_nonblocking_work(self):
        a,b,i = (self.worktree(x) for x in ("alpha", "beta", "integration"))
        tasks = self.chain("alpha", a, resource={"e2e":1}) + self.chain("beta", b, resource={"e2e":1}) + self.chain("combined", i, "integrate", ["alpha-check", "beta-check"])
        tasks += [{"id":"recon", "kind":"research", "role":"blackwidow", "objective":"Inspect", "worktree":str(self.repo)}]
        state = self.state(tasks)
        for tid in ("alpha", "beta", "alpha-review", "beta-review"): state["tasks"][tid]["status"] = "passed"
        admitted = fleet.ready_tasks(state["graph"], state, [])
        self.assertEqual(sum(t["resources"].get("e2e",0) for t in admitted), 1)
        self.assertIn("recon", [t["id"] for t in admitted])
        self.assertNotIn("combined", [t["id"] for t in admitted])

    def test_review_fail_repair_then_pass(self):
        p = self.worktree("alpha"); state = self.state(self.chain("alpha",p)); attempts = []
        def fake(graph, task, context, log):
            if task["kind"] == "review":
                attempts.append(context["expected_head"]); return FAIL if len(attempts)==1 else PASS
            if task["kind"] == "build" and attempts: self.assertIn("repair", context)
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified"); self.assertEqual(len(set(attempts)),2)
        self.assertEqual(state["tasks"]["alpha"]["attempts"], 2)

    def test_review_exhaustion_blocks_test(self):
        p = self.worktree("alpha"); state = self.state(self.chain("alpha",p))
        def fake(graph, task, context, log):
            return FAIL if task["kind"] == "review" else self.fake_agent(graph, task, context, log)
        with patch.object(fleet,"agent_call",side_effect=fake): fleet.schedule(state,self.state_path)
        self.assertEqual(state["stage"],"escalated"); self.assertEqual(state["tasks"]["alpha"]["attempts"],3)
        self.assertEqual(state["tasks"]["alpha-check"]["status"],"blocked")

    def test_missing_gate_dependency_cycle_and_unsafe_writer(self):
        p = self.worktree("alpha"); chain = self.chain("alpha",p)
        for bad in [chain[:-1], [{**chain[0],"depends_on":["alpha-check"]},*chain[1:]], [{**chain[0],"depends_on":["missing"]},*chain[1:]]]:
            with self.assertRaises(fleet.GateError): fleet.normalize({**self.root_graph,"tasks":bad})
        with self.assertRaises(fleet.GateError): self.state(self.chain("alpha",str(self.repo)))

    def test_mode_routing_and_manual_squad(self):
        p = self.worktree("alpha"); tasks = self.chain("alpha",p)
        for mode in ("claude","codex","hybrid"):
            graph = fleet.normalize({**self.root_graph,"tasks":tasks,"mode":mode})
            self.assertEqual(graph["workflow"],"traditional"); self.assertEqual(graph["limits"]["total"],1)
            self.assertEqual(graph["routing"]["captain"], "claude" if mode == "claude" else "codex")
        with self.assertRaises(fleet.GateError): self.state(tasks, assembly="manual", agents=["thor"])

    def test_exact_commit_and_failed_checks(self):
        p = self.worktree("alpha"); tasks = self.chain("alpha",p); tasks[-1]["argv"] = [sys.executable,"-c","raise SystemExit(2)"]
        state=self.state(tasks)
        with patch.object(fleet,"agent_call",side_effect=self.fake_agent): fleet.schedule(state,self.state_path)
        self.assertEqual(state["stage"],"escalated"); self.assertEqual(state["tasks"]["alpha-check"]["status"],"failed")
        review=state["graph"]["tasks"][1]; ctx=fleet.make_context(state,review)
        (Path(p)/"untracked").write_text("oops")
        with self.assertRaises(fleet.GateError): fleet.execute_task(state["graph"],review,ctx,self.root/"review.log")

    def test_same_commit_branch_swap_blocks_dispatch(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        self.run_git(path, "switch", "-c", "avengers/replacement")
        with patch.object(fleet, "agent_call") as agent:
            fleet.schedule(state, self.state_path)
            agent.assert_not_called()
        self.assertIn("Writer branch changed", state["tasks"]["alpha"]["error"])

    def test_requires_approval_and_blocks_unsafe_resume(self):
        p = self.worktree("alpha"); state=self.state(self.chain("alpha",p)); state["stage"]="proposed"
        with self.assertRaises(fleet.GateError): fleet.schedule(state,self.state_path)
        state["stage"]="approved"; state["tasks"]["alpha"]["status"]="running"
        with self.assertRaises(fleet.GateError): fleet.schedule(state,self.state_path)

    def test_pause_drains_without_replaying_verified_work(self):
        p = self.worktree("alpha"); state = self.state(self.chain("alpha", p))
        dispatched = []
        def fake(graph, task, context, log):
            dispatched.append(task["id"])
            if task["kind"] == "build": fleet.pause_path(self.state_path).touch()
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake):
            fleet.schedule(state, self.state_path)
            self.assertEqual(state["stage"], "paused")
            self.assertEqual(state["tasks"]["alpha"]["status"], "passed")
            self.assertEqual(state["tasks"]["alpha-review"]["status"], "pending")
            fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        self.assertEqual(dispatched, ["alpha", "alpha-review"])

    def test_shared_stack_cross_resource_labels(self):
        tasks = []
        for name, resource in [("e2e", "e2e"), ("migration", "database"), ("image", "docker")]:
            tasks.append({"id": name, "kind": "check", "objective": "Check", "worktree": self.worktree(name),
                          "argv": [sys.executable, "-c", "print('ok')"], "resources": {resource: 1}})
        tasks.append({"id": "research", "kind": "research", "role": "blackwidow", "objective": "Inspect", "worktree": str(self.repo)})
        state = self.state(tasks)
        waiting = {}
        admitted = fleet.ready_tasks(state["graph"], state, [], waiting)
        self.assertEqual(sum(t["resources"].get("test-stack", 0) for t in admitted), 1)
        self.assertTrue(any("test-stack" in why.get("resources", []) for why in waiting.values()))
        self.assertIn("research", [t["id"] for t in admitted])

    def test_dependent_builder_receives_exact_verified_commit(self):
        a, b, i = (self.worktree(x) for x in ("alpha", "beta", "integration"))
        tasks = self.chain("alpha", a) + self.chain("beta", b, deps=["alpha-check"]) + self.chain("combined", i, "integrate", ["beta-check"])
        state = self.state(tasks)
        def fake(graph, task, context, log):
            if task["id"] == "beta":
                self.assertTrue((Path(b) / "alpha.txt").exists())
                self.assertTrue(fleet.ancestor(Path(b), state["tasks"]["alpha-check"]["result"]["commit"], context["expected_head"]))
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        self.assertTrue((Path(i) / "alpha.txt").exists())
        self.assertTrue((Path(i) / "beta.txt").exists())

    def test_opt_in_test_failure_repair_repeats_independent_review(self):
        p = self.worktree("alpha"); tasks = self.chain("alpha", p)
        tasks[-1].update(repair_on_failure=True, argv=[sys.executable, "-c", "from pathlib import Path; assert Path('fixed').exists()"])
        state = self.state(tasks); reviewed = []
        def fake(graph, task, context, log):
            if task["kind"] == "review": reviewed.append(context["expected_head"])
            if task["kind"] == "build" and "repair" in context:
                self.assertIn("test_failure", context["repair"])
                (Path(p) / "fixed").write_text("fixed")
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        self.assertEqual(len(set(reviewed)), 2)
        self.assertEqual(state["tasks"]["alpha-check"]["attempts"], 2)
        self.assertEqual(state["tasks"]["alpha-review"]["history"][0]["result"]["commit"], reviewed[0])

    def test_opt_in_test_failure_exhaustion(self):
        p = self.worktree("alpha"); tasks = self.chain("alpha", p)
        tasks[-1].update(repair_on_failure=True, argv=[sys.executable, "-c", "raise SystemExit(1)"])
        state = self.state(tasks, max_rounds=2)
        with patch.object(fleet, "agent_call", side_effect=self.fake_agent): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "escalated")
        self.assertEqual(state["tasks"]["alpha"]["attempts"], 2)
        self.assertEqual(state["tasks"]["alpha-review"]["attempts"], 2)
        self.assertEqual(state["tasks"]["alpha-check"]["status"], "failed")

if __name__ == "__main__": unittest.main()
