"""Offline fleet tests: real temporary Git worktrees, fake CLI model responses."""
import os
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
        self.root = Path(self.tmp.name).resolve(); self.repo = self.root / "repo"; self.repo.mkdir()
        home = patch.dict(os.environ, HOME=str(self.root))
        home.start()
        self.addCleanup(home.stop)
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

    def test_v1_normalization_and_approval_digest(self):
        # Golden values from 1273ec8. Avoid host-specific paths and interpreters.
        tasks = self.chain("alpha", "/fixture/alpha")
        tasks[-1]["argv"] = ["true"]
        graph = fleet.normalize(dict(id="demo", objective="Demo", acceptance=["ok"], tasks=tasks))
        self.assertEqual(fleet.digest(graph),
                         "18cfcc2cfd8d85b34e7ae1d249a3ed443794e9b9ef907a3d6319d8c5f1c009be")
        with patch.object(fleet, "git", return_value="avengers/alpha"), patch.object(
                fleet, "validate_worktrees", return_value={"/fixture/alpha": "1" * 40}):
            state = fleet.new_state(self.repo, graph, self.state_path)
        self.assertEqual(state["digest"],
                         "622fd3e7b2947f83e40432712c50ae2b64b1c5d725899263dccb51395cef6988")

    def recover_cli(self):
        cmd = [sys.executable, str(SCRIPTS / "fleet.py"), "--repo", str(self.repo),
               "--state", str(self.state_path), "recover"]
        subprocess.check_output(cmd)
        saved = fleet.load_state(self.state_path)
        self.assertEqual(saved["stage"], "escalated")
        return saved

    def test_recovery_observes_interrupted_review_and_check(self):
        for kind in ("review", "check"):
            with self.subTest(kind=kind):
                name = "writer-" + kind
                path = self.worktree(name)
                state = self.state(self.chain(name, path))

                def interrupt(graph, task, context, log):
                    if task["kind"] == kind:
                        self.run_git(path, "commit", "--allow-empty", "-qm", "stray")
                        raise SystemExit("interrupted gate")
                    return fleet.execute_task(graph, task, context, log)

                with patch.object(fleet, "agent_call", self.fake_agent), self.assertRaises(SystemExit):
                    fleet.schedule(state, self.state_path, executor=interrupt)
                stray = self.run_git(path, "rev-parse", "HEAD")
                saved = self.recover_cli()
                writer = saved["tasks"][name]
                candidate = writer["result"]["commit"]
                gate = saved["tasks"][name + "-" + kind]
                self.assertEqual(writer["status"], "passed")
                self.assertEqual(gate["status"], "blocked")
                evidence = gate["recovery"]
                self.assertEqual(evidence["checkpoint"], candidate)
                self.assertEqual(evidence["parents"], [candidate])
                self.assertEqual(evidence["relation"], "unverified-descendant")
                self.assertFalse(evidence["branch_changed"])
                self.assertEqual(evidence["head"], stray)
                self.assertEqual(self.run_git(path, "rev-parse", "HEAD"), stray)

    def test_head_move_between_merge_steps_blocks_second_merge(self):
        state = self.multi_merge()
        original = fleet.save
        path = self.root / "consumer"
        moved = []

        def move_after_checkpoint(file, snapshot):
            original(file, snapshot)
            attempts = snapshot["tasks"]["consumer"].get("writer_attempts")
            if not moved and attempts and len(attempts[-1]["merges"]) == 1:
                self.run_git(path, "commit", "--allow-empty", "-qm", "external change")
                moved.append(self.run_git(path, "rev-parse", "HEAD"))

        with patch.object(fleet, "save", move_after_checkpoint), patch.object(fleet, "agent_call", self.fake_agent):
            fleet.schedule(state, self.state_path)
        rec = state["tasks"]["consumer"]
        self.assertEqual(rec["status"], "failed")
        self.assertIn("Worktree changed before dependency merge", rec["error"])
        self.assertEqual(len(rec["writer_attempts"][0]["merges"]), 1)
        self.assertEqual(moved, [self.run_git(path, "rev-parse", "HEAD")])
        self.assertFalse((path / "beta.txt").exists())
        self.assertFalse((path / "consumer.txt").exists())

    def test_recover_orphan_after_commit_before_finish(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        base = self.run_git(path, "rev-parse", "HEAD")

        def crash(graph, task, context, log):
            self.fake_agent(graph, task, context, log)
            raise SystemExit("crash after commit")

        with patch.object(fleet, "agent_call", side_effect=crash), self.assertRaises(SystemExit):
            fleet.schedule(state, self.state_path)
        head = self.run_git(path, "rev-parse", "HEAD")
        saved = self.recover_cli()
        rec = saved["tasks"]["alpha"]
        self.assertEqual(rec["status"], "blocked")
        self.assertNotIn("result", rec)
        self.assertEqual(rec["writer_attempts"], [{
            "attempt": 1, "branch": "avengers/alpha", "expected_head": base,
            "review_base": base, "dependencies": [], "merges": [], "post_merge_head": base,
        }])
        self.assertEqual(rec["recovery"], {
            "relation": "unverified-descendant", "checkpoint": base, "head": head,
            "parents": [base], "branch": "avengers/alpha", "branch_changed": False,
            "dirty": False, "merge_in_progress": False,
        })
        self.assertEqual(self.run_git(path, "rev-parse", "HEAD"), head)
        self.assertNotIn("recovery", saved["tasks"]["alpha-review"])

    def test_recover_observes_switched_dirty_writer_without_cleanup(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        with patch.object(fleet, "agent_call", side_effect=SystemExit), self.assertRaises(SystemExit):
            fleet.schedule(state, self.state_path)
        self.run_git(path, "switch", "-c", "avengers/switched")
        marker = Path(path) / "untracked"
        marker.write_text("preserve")
        rec = self.recover_cli()["tasks"]["alpha"]
        self.assertEqual(rec["status"], "blocked")
        self.assertEqual(rec["recovery"]["relation"], "unchanged")
        self.assertTrue(rec["recovery"]["branch_changed"])
        self.assertTrue(rec["recovery"]["dirty"])
        self.assertEqual(marker.read_text(), "preserve")

    def test_recover_interrupted_integration_preserves_conflict(self):
        a, b, combined = (self.worktree(n) for n in ("alpha", "beta", "combined"))
        tasks = self.chain("alpha", a) + self.chain("beta", b)
        tasks += self.chain("combined", combined, "integrate", ["alpha-check", "beta-check"])
        state = self.state(tasks)
        original = fleet.merge_step

        def conflict(graph, task, expected, commit, index, log):
            if index == 0:
                return original(graph, task, expected, commit, index, log)
            # Simulate process loss inside git merge, before normal abort handling.
            result = subprocess.run(["git", "-C", combined, "merge", "--no-edit", commit],
                                    capture_output=True)
            self.assertEqual(result.returncode, 1)
            raise SystemExit("interrupted conflict")

        def edit(graph, task, context, log):
            if task["kind"] == "build":
                (Path(task["worktree"]) / "README").write_text(task["id"])
                self.run_git(task["worktree"], "commit", "-am", task["id"])
                return "built"
            return PASS

        with patch.object(fleet, "merge_step", conflict), patch.object(fleet, "agent_call", edit):
            with self.assertRaises(SystemExit):
                fleet.schedule(state, self.state_path)
        merge = self.run_git(combined, "rev-parse", "MERGE_HEAD")
        rec = self.recover_cli()["tasks"]["combined"]
        self.assertEqual(rec["status"], "blocked")
        self.assertTrue(rec["recovery"]["dirty"])
        self.assertTrue(rec["recovery"]["merge_in_progress"])
        self.assertEqual(rec["recovery"]["relation"], "unchanged")
        self.assertEqual(self.run_git(combined, "rev-parse", "MERGE_HEAD"), merge)
        self.assertEqual(self.run_git(combined, "status", "--porcelain"), "UU README")

    def test_legacy_recovery_handles_missing_worktree(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        state["stage"] = "running"
        state["tasks"]["alpha"].update(status="running", attempts=1)
        fleet.save(self.state_path, state)
        Path(path).rename(self.root / "moved")
        rec = self.recover_cli()["tasks"]["alpha"]
        self.assertEqual(rec["status"], "blocked")
        self.assertEqual(rec["recovery"]["relation"], "unknown")
        self.assertIn("error", rec["recovery"])

    def multi_merge(self, competitor=False):
        tasks = self.chain("alpha", self.worktree("alpha")) + self.chain("beta", self.worktree("beta"))
        deps = ["alpha-check", "beta-check"]
        tasks += self.chain("consumer", self.worktree("consumer"), deps=deps)
        tasks[-3].update(timeout=43, resources={"gpu": 1})
        gates = ["consumer-check"]
        if competitor:
            tasks += self.chain("other", self.worktree("other"), deps=deps)
            gates.append("other-check")
        tasks += self.chain("combined", self.worktree("combined"), "integrate", gates)
        return self.state(tasks, limits={"total": 1})

    def test_pause_after_checkpoint_drains_attempt_before_resume(self):
        state = self.multi_merge()
        original = fleet.call
        events = []

        def call(argv, cwd, timeout, *args, **kwargs):
            result = original(argv, cwd, timeout, *args, **kwargs)
            if Path(cwd).name == "consumer" and argv[:2] == ["git", "merge"]:
                events.append(("merge", timeout))
                if len(events) == 1:
                    fleet.pause_path(self.state_path).touch()
            return result

        def agent(graph, task, context, log):
            if task["id"] == "consumer":
                events.append(("build", task["timeout"]))
                saved = fleet.load_state(self.state_path)
                evidence = saved["tasks"]["consumer"]["writer_attempts"][0]
                self.assertEqual(evidence["post_merge_head"], context["expected_head"])
                self.assertEqual([m["dependency"] for m in evidence["merges"]], evidence["dependencies"])
            return self.fake_agent(graph, task, context, log)

        with patch.object(fleet, "call", call), patch.object(fleet, "agent_call", agent):
            fleet.schedule(state, self.state_path)
            saved = fleet.load_state(self.state_path)
            self.assertEqual(saved["stage"], "paused")
            self.assertEqual(saved["tasks"]["consumer"]["status"], "passed")
            self.assertEqual(saved["tasks"]["consumer-review"]["attempts"], 0)
            fleet.schedule(saved, self.state_path)
        self.assertEqual(saved["stage"], "verified")
        self.assertEqual(events, [("merge", 43), ("merge", 43), ("build", 43)])

    def test_continuation_holds_single_slot_until_builder_finishes(self):
        state = self.multi_merge(competitor=True)
        original = fleet.ready_tasks
        checkpoints = set()

        def admit(graph, snapshot, running, waiting):
            if snapshot["tasks"]["consumer"]["status"] == "running":
                attempt = snapshot["tasks"]["consumer"]["writer_attempts"][-1]
                checkpoints.add(len(attempt["merges"]))
                self.assertEqual([t["id"] for t in running], ["consumer"])
                self.assertEqual(running[0]["resources"], {"gpu": 1})
                self.assertEqual(snapshot["tasks"]["other"]["status"], "pending")
            return original(graph, snapshot, running, waiting)

        with patch.object(fleet, "agent_call", self.fake_agent), patch.object(fleet, "ready_tasks", admit):
            fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        self.assertTrue({1, 2}.issubset(checkpoints))
        self.assertEqual(state["tasks"]["consumer"]["attempts"], 1)

    def test_failed_save_after_merge_blocks_continuation(self):
        state = self.multi_merge()
        original = fleet.save
        path = self.root / "consumer"

        def fail_save(file, snapshot):
            rec = snapshot["tasks"]["consumer"]
            if rec.get("writer_attempts") and rec["writer_attempts"][-1]["merges"]:
                raise OSError("checkpoint failed")
            original(file, snapshot)

        with patch.object(fleet, "save", fail_save), patch.object(fleet, "agent_call", self.fake_agent):
            with self.assertRaisesRegex(OSError, "checkpoint failed"):
                fleet.schedule(state, self.state_path)
        self.assertTrue((path / "alpha.txt").exists())
        self.assertFalse((path / "beta.txt").exists())
        self.assertFalse((path / "consumer.txt").exists())
        rec = self.recover_cli()["tasks"]["consumer"]
        self.assertEqual(rec["writer_attempts"][0]["merges"], [])
        self.assertEqual(rec["recovery"]["relation"], "unverified-descendant")
        self.assertEqual(len(rec["recovery"]["parents"]), 2)

    def test_crash_after_first_saved_merge(self):
        state = self.multi_merge()
        original = fleet.save

        def crash(file, snapshot):
            original(file, snapshot)
            rec = snapshot["tasks"]["consumer"]
            if rec.get("writer_attempts") and rec["writer_attempts"][-1]["merges"]:
                raise SystemExit("crash between steps")

        with patch.object(fleet, "save", crash), patch.object(fleet, "agent_call", self.fake_agent):
            with self.assertRaises(SystemExit):
                fleet.schedule(state, self.state_path)
        rec = self.recover_cli()["tasks"]["consumer"]
        evidence = rec["writer_attempts"][0]
        self.assertEqual(len(evidence["merges"]), 1)
        self.assertIsNone(evidence["post_merge_head"])
        self.assertEqual(rec["recovery"]["relation"], "unchanged")
        self.assertEqual(rec["recovery"]["head"], evidence["merges"][0]["head"])
        self.assertEqual(rec["status"], "blocked")

    def test_repair_retains_first_baseline_and_records_noop_merges(self):
        state = self.multi_merge()
        reviews = []

        def agent(graph, task, context, log):
            if task["id"] == "consumer-review":
                reviews.append(context["expected_head"])
                return FAIL if len(reviews) == 1 else PASS
            return self.fake_agent(graph, task, context, log)

        with patch.object(fleet, "agent_call", agent):
            fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified")
        first, second = state["tasks"]["consumer"]["writer_attempts"]
        self.assertEqual(first["dependencies"], second["dependencies"])
        self.assertEqual(first["review_base"], second["review_base"])
        self.assertEqual(second["expected_head"], reviews[0])
        self.assertEqual(second["post_merge_head"], reviews[0])
        self.assertEqual([m["already_included"] for m in second["merges"]], [True, True])
        self.assertNotEqual(first["post_merge_head"], second["post_merge_head"])

    def test_merge_conflict_aborts_only_failed_merge(self):
        a, b, i = (self.worktree(x) for x in ("alpha", "beta", "integration"))
        tasks = self.chain("alpha", a) + self.chain("beta", b) + self.chain(
            "combined", i, "integrate", ["alpha-check", "beta-check"])
        state = self.state(tasks)

        def conflicting(graph, task, context, log):
            if task["kind"] == "build":
                (Path(task["worktree"]) / "README").write_text(task["id"] + "\n")
                self.run_git(task["worktree"], "commit", "-am", task["id"])
                return "built"
            return PASS

        with patch.object(fleet, "agent_call", side_effect=conflicting):
            fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "escalated")
        self.assertEqual(self.run_git(i, "status", "--porcelain"), "")
        self.assertEqual((Path(i) / "README").read_text(), "alpha\n")
        self.assertFalse(Path(self.run_git(i, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")).exists())

    def test_claude_warning_is_separate_from_json(self):
        cli = self.root / "claude"
        cli.write_text('#!/bin/sh\ncat >/dev/null\necho warning >&2\necho \'{"result":"ok"}\'\n')
        cli.chmod(0o700)
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        log = self.root / "task.log"
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
            result = fleet.agent_call(state["graph"], state["graph"]["tasks"][0], {}, log)
        self.assertEqual(result, "ok")
        self.assertIn("warning", log.with_suffix(".stderr.log").read_text())

    def test_recomputed_digest_and_forged_progress_rejected(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        fleet.save(self.state_path, state)
        for field in ("argv", "stage", "tasks"):
            edited = json.loads(self.state_path.read_text())
            if field == "argv":
                edited["graph"]["tasks"][-1]["argv"] = ["echo", "changed"]
                edited["digest"] = fleet.digest({k: edited[k] for k in ("graph", "base_heads")})
            elif field == "stage":
                edited["stage"] = "verified"
            else:
                edited["tasks"]["alpha"].update(status="passed", result={"commit": "fake"})
            self.state_path.write_text(json.dumps(edited))
            for action in ("status", "run"):
                cmd = [sys.executable, str(SCRIPTS / "fleet.py"), "--repo", str(self.repo),
                       "--state", str(self.state_path), action]
                result = subprocess.run(cmd, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("State authentication failed", result.stderr)

    def test_approved_runner_commit(self):
        path = self.worktree("alpha")
        tasks = self.chain("alpha", path)
        tasks[0]["commit_paths"] = ["a file.txt", "README"]
        state = self.state(tasks, mode="codex")

        def edit(graph, task, context, log):
            if task["kind"] == "build":
                (Path(path) / "a file.txt").write_text("new")
                (Path(path) / "README").write_text("updated")
                return "READY_TO_COMMIT"
            return PASS

        with patch.object(fleet, "agent_call", side_effect=edit):
            fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified", state["tasks"]["alpha"])
        self.assertEqual(self.run_git(path, "diff", "--name-only", "HEAD~", "HEAD").splitlines(),
                         ["README", "a file.txt"])

    def test_runner_commit_rejects_unapproved_edits_and_missing_confirmation(self):
        path = self.worktree("alpha")
        task = self.chain("alpha", path)[0]
        task["commit_paths"] = ["README"]
        graph = {"writer_branches": {path: "avengers/alpha"}}
        head = self.run_git(path, "rev-parse", "HEAD")
        (Path(path) / "README").write_text("edited")
        for response in ["denied", "READY_TO_COMMIT"]:
            if response == "READY_TO_COMMIT":
                (Path(path) / "extra").write_text("unexpected")
            with self.assertRaises(fleet.GateError):
                fleet.commit_edits(graph, task, head, response, self.root / "build.log")
        self.assertEqual(self.run_git(path, "rev-parse", "HEAD"), head)
        self.assertEqual(self.run_git(path, "diff", "--cached", "--name-only"), "")

    def test_prepare_during_another_run(self):
        graph = self.root / "graph.json"
        graph.write_text(json.dumps({**self.root_graph, "tasks": self.chain("alpha", self.worktree("alpha"))}))
        cmd = [sys.executable, str(SCRIPTS / "fleet.py"), "--repo", str(self.repo),
               "--state", str(self.state_path)]
        with fleet.locked(self.root / ".avengers-fleet" / "host"):
            state = json.loads(subprocess.check_output(cmd + ["init", str(graph)]))
            subprocess.check_output(cmd + ["approve", state["digest"]])
            blocked = subprocess.run(cmd + ["run"], capture_output=True, text=True)
            self.assertIn("holds the lock", blocked.stderr)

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

    def test_interrupt_drains_without_losing_evidence(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))

        def interrupt(graph, task, context, log):
            os.kill(os.getpid(), fleet.signal.SIGINT)
            return self.fake_agent(graph, task, context, log)

        with patch.object(fleet, "agent_call", side_effect=interrupt):
            fleet.run_interactively(state, self.state_path)
        saved = fleet.load_state(self.state_path)
        self.assertEqual(saved["stage"], "paused")
        self.assertEqual(saved["tasks"]["alpha"]["status"], "passed")
        self.assertEqual(saved["tasks"]["alpha-review"]["attempts"], 0)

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
