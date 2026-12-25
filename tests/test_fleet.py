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
TRUNK = "refs/heads/trunk"


def finding(path="", line=0, attribution="local"):
    return {"severity": "critical", "location": path or "file", "description": "Fix it",
            "attribution": attribution, "path": path, "line": line}


def failing(*findings):
    return {"verdict": "FAIL", "summary": "Defect", "findings": list(findings)}


def local_fail(task_id):
    """The fake builder rewrites line 1 of <id>.txt in every attempt."""
    return failing(finding(task_id + ".txt", 1))


def case_insensitive_tmp():
    """Probe the filesystem the temporary repositories live on."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "probe").write_text("")
        return (Path(tmp) / "PROBE").exists()


# Carries no changed line, so on its own it can only escalate.
FAIL = failing(finding(attribution="unknown"))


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
        self.run_git(self.repo, "branch", "trunk")
        self.state_path = self.root / "mission.json"
        self.root_graph = {"id": "demo", "objective": "Deliver demo", "acceptance": ["Both features work"],
                           "base_ref": TRUNK, "tasks": []}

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
                return local_fail("consumer") if len(reviews) == 1 else PASS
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
                attempts.append(context["expected_head"]); return local_fail("alpha") if len(attempts)==1 else PASS
            if task["kind"] == "build" and attempts: self.assertIn("repair", context)
            return self.fake_agent(graph, task, context, log)
        with patch.object(fleet, "agent_call", side_effect=fake): fleet.schedule(state, self.state_path)
        self.assertEqual(state["stage"], "verified"); self.assertEqual(len(set(attempts)),2)
        self.assertEqual(state["tasks"]["alpha"]["attempts"], 2)
        self.assertEqual(self.events(state, "repair-scheduled"), [{"task": "alpha", "attempt": 2}])
        self.assertEqual(self.events(state, "review-escalated"), [])
        self.assertEqual(state["tasks"]["alpha-review"]["result"]["review_schema"], 2)

    def test_review_exhaustion_blocks_test(self):
        p = self.worktree("alpha"); state = self.state(self.chain("alpha",p))
        def fake(graph, task, context, log):
            return local_fail("alpha") if task["kind"] == "review" else self.fake_agent(graph, task, context, log)
        with patch.object(fleet,"agent_call",side_effect=fake): fleet.schedule(state,self.state_path)
        self.assertEqual(state["stage"],"escalated"); self.assertEqual(state["tasks"]["alpha"]["attempts"],3)
        self.assertEqual(state["tasks"]["alpha-review"]["error"], "Independent review failed")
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

    # --- review coverage: anchor, review base, range, attribution, legacy ---

    def events(self, state, name):
        return [{k: v for k, v in e.items() if k not in ("at", "event")}
                for e in state["events"] if e["event"] == name]

    def cli(self, *args, repo=None, state=None):
        cmd = [sys.executable, str(SCRIPTS / "fleet.py"), "--repo", str(repo or self.repo),
               "--state", str(state or self.state_path), *args]
        return subprocess.run(cmd, capture_output=True, text=True)

    def graph_file(self, tasks, **kw):
        path = self.root / "graph.json"
        path.write_text(json.dumps({**self.root_graph, "tasks": tasks, **kw}))
        return str(path)

    def commit(self, path, name, text, message="edit"):
        (Path(path) / name).write_text(text)
        self.run_git(path, "add", "--", name); self.run_git(path, "commit", "-qm", message)
        return self.run_git(path, "rev-parse", "HEAD")

    def seed_trunk(self, name, text):
        """Trusted history every later worktree starts from."""
        head = self.commit(self.repo, name, text, "seed")
        self.run_git(self.repo, "branch", "-f", "trunk", head)
        return head

    def trunk(self):
        return self.run_git(self.repo, "rev-parse", TRUNK)

    def scripted(self, reviews, builder=None, seen=None):
        """Reviews answer from a per-task script, then PASS. Builders stay fake."""
        def agent(graph, task, context, log):
            if task["kind"] == "review":
                if seen is not None:
                    seen.setdefault(task["id"], []).append(copy.deepcopy(context))
                queue = reviews.get(task["id"], [])
                return queue.pop(0) if queue else PASS
            return (builder or self.fake_agent)(graph, task, context, log)
        return agent

    def run_scripted(self, state, reviews, builder=None, seen=None):
        with patch.object(fleet, "agent_call", self.scripted(reviews, builder, seen)):
            fleet.schedule(state, self.state_path)
        return state

    def assert_escalated(self, state, review_id, target, attempts=1):
        builder, rec = state["tasks"][target], state["tasks"][review_id]
        self.assertEqual(state["stage"], "escalated")
        self.assertEqual((rec["status"], rec["error"]), ("failed", "Review findings need operator triage"))
        self.assertEqual(builder["status"], "passed")
        self.assertEqual(builder["attempts"], attempts)
        self.assertIn("commit", builder["result"])
        self.assertEqual("repair" in builder, attempts > 1)
        self.assertEqual(len(self.events(state, "repair-scheduled")), attempts - 1)
        escalations = self.events(state, "review-escalated")
        self.assertEqual([(e["task"], e["target"]) for e in escalations], [(review_id, target)])
        return rec["triage"]

    def test_v2_graph_shape_and_validation(self):
        tasks = self.chain("alpha", "/fixture/alpha")
        raw = dict(id="demo", objective="Demo", acceptance=["ok"], tasks=tasks, base_ref=TRUNK)
        graph = fleet.normalize(raw)
        self.assertEqual((graph["version"], graph["base_ref"]), (2, TRUNK))
        self.assertEqual(graph, fleet.normalize(graph))
        self.assertEqual(fleet.normalize({**raw, "version": 2}), graph)
        for version in (1, 3, "2", 2.0, True):
            with self.assertRaisesRegex(fleet.GateError, "re-propose as version 2"):
                fleet.normalize({**raw, "version": version})
        with self.assertRaisesRegex(fleet.GateError, "require base_ref"):
            fleet.normalize({k: v for k, v in raw.items() if k != "base_ref"})
        for ref in ("trunk", "HEAD", "refs/tags/v1", "refs/heads/", "refs/heads/a b", "refs/heads/a..b",
                    "refs/heads/a~1", "refs/heads/a^", "refs/heads/a:b", "refs/heads/a?", "refs/heads/a*",
                    "refs/heads/a[", "refs/heads/a\\b", "refs/heads/a@{1}", "refs/heads/-a",
                    "refs/heads/a/", "refs/heads/a.lock", "refs/heads//a", "refs/remotes/o//a",
                    "refs/heads/a\tb", "refs/heads/a\x7f", "refs/heads/a\n", 7, None):
            with self.subTest(ref=ref), self.assertRaisesRegex(fleet.GateError, "base_ref must be"):
                fleet.normalize({**raw, "base_ref": ref})
        self.assertEqual(fleet.normalize({**raw, "base_ref": "refs/remotes/origin/main"})["base_ref"],
                         "refs/remotes/origin/main")
        research = [{"id": "recon", "kind": "research", "role": "blackwidow", "objective": "Inspect",
                     "worktree": "/fixture/root"}]
        plain = fleet.normalize(dict(id="demo", objective="Demo", acceptance=["ok"], tasks=research))
        self.assertEqual(plain["version"], 2)
        self.assertNotIn("base_ref", plain)
        with self.assertRaisesRegex(fleet.GateError, "base_ref must be"):
            fleet.normalize(dict(id="demo", objective="Demo", acceptance=["ok"], tasks=research, base_ref="x"))

    def test_start_is_a_full_sha_on_writers_only(self):
        tasks = self.chain("alpha", "/fixture/alpha")
        good = "a" * 40
        graph = fleet.normalize({**self.root_graph, "tasks": [{**tasks[0], "start": good}, *tasks[1:]]})
        self.assertEqual(graph["tasks"][0]["start"], good)
        self.assertEqual(graph, fleet.normalize(graph))
        for bad in ("a" * 39, "A" * 40, "a" * 41, "HEAD", good + "\n", 1):
            with self.subTest(start=bad), self.assertRaisesRegex(fleet.GateError, "start requires"):
                fleet.normalize({**self.root_graph, "tasks": [{**tasks[0], "start": bad}, *tasks[1:]]})
        for index in (1, 2):
            edited = [dict(t) for t in tasks]; edited[index]["start"] = good
            with self.assertRaisesRegex(fleet.GateError, "start requires"):
                fleet.normalize({**self.root_graph, "tasks": edited})

    def test_v2_state_pins_anchor_and_review_bases(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["anchor"], {"ref": TRUNK, "commit": self.trunk()})
        self.assertEqual(state["review_bases"], {path: self.trunk()})
        self.assertEqual(state["digest"], fleet.digest({k: state[k] for k in ("graph", "base_heads", "anchor", "review_bases")}))
        self.assertNotEqual(state["digest"], fleet.digest({k: state[k] for k in ("graph", "base_heads")}))
        with self.assertRaisesRegex(fleet.GateError, "Anchor cannot be a writer branch"):
            self.state(self.chain("alpha", path), base_ref="refs/heads/avengers/alpha")
        with self.assertRaisesRegex(fleet.GateError, "Anchor must be an existing branch"):
            self.state(self.chain("alpha", path), base_ref="refs/heads/missing")
        with self.assertRaisesRegex(fleet.GateError, "Invalid anchor ref name"):
            self.state(self.chain("alpha", path), base_ref="refs/heads/.hidden")
        tasks = self.chain("alpha", path); tasks[0]["start"] = "a" * 40
        with self.assertRaisesRegex(fleet.GateError, "not at its declared start"):
            self.state(tasks)

    def orphan_reuse(self, recover):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))

        def crash(graph, task, context, log):
            self.commit(path, "evil.txt", "unreviewed\n")
            raise SystemExit("crash after commit")

        with patch.object(fleet, "agent_call", side_effect=crash), self.assertRaises(SystemExit):
            fleet.schedule(state, self.state_path)
        orphan = self.run_git(path, "rev-parse", "HEAD")
        self.assertNotEqual(orphan, self.trunk())
        if recover:
            self.recover_cli()
        self.state_path = self.root / "second.json"
        with self.assertRaisesRegex(fleet.GateError, "not at the anchor"):
            self.state(self.chain("next", path))
        tasks = self.chain("next", path); tasks[0]["start"] = orphan
        state = self.state(tasks)
        self.assertEqual(state["base_heads"][path], orphan)
        self.assertEqual(state["review_bases"][path], self.trunk())
        seen = {}
        self.run_scripted(state, {}, seen=seen)
        self.assertEqual(state["stage"], "verified")
        scope = seen["next-review"][0]["review_range"]
        self.assertEqual((scope["base"], scope["writer_start"]), (self.trunk(), orphan))
        self.assertEqual(scope["candidate"], state["tasks"]["next"]["result"]["commit"])
        self.assertEqual(state["tasks"]["next"]["result"]["base"], self.trunk())
        self.assertEqual(seen["next-review"][0]["dependencies"], {"next": {"base": self.trunk(), "commit": scope["candidate"]}})
        names = self.run_git(path, "diff", "--name-only", scope["base"], scope["candidate"]).splitlines()
        self.assertEqual(names, ["evil.txt", "next.txt"])
        self.assertEqual(scope["segments"][0], {"label": "inherited", "from": self.trunk(), "to": orphan})
        self.assertEqual([s["label"] for s in scope["segments"]], ["inherited", "unit"])

    def test_orphan_commit_is_reviewed_when_worktree_is_reused(self):
        self.orphan_reuse(recover=False)

    def test_orphan_commit_is_reviewed_after_recover(self):
        self.orphan_reuse(recover=True)

    def test_anchor_resolves_identically_from_linked_worktree(self):
        path, aux = self.worktree("alpha"), self.worktree("aux")
        self.commit(aux, "aux.txt", "elsewhere\n")
        graph = self.graph_file(self.chain("alpha", path))
        states = []
        for index, repo in enumerate((self.repo, aux)):
            done = self.cli("init", graph, repo=repo, state=self.root / f"s{index}.json")
            self.assertEqual(done.returncode, 0, done.stderr)
            states.append(json.loads(done.stdout))
        self.assertEqual(states[1]["repo"], aux)
        self.assertEqual(states[0]["anchor"], {"ref": TRUNK, "commit": self.trunk()})
        for key in ("anchor", "review_bases"):
            self.assertEqual(states[0][key], states[1][key])

    def test_anchor_moved_before_approval_blocks(self):
        path = self.worktree("alpha")
        state = json.loads(subprocess.check_output(
            [sys.executable, str(SCRIPTS / "fleet.py"), "--repo", str(self.repo), "--state",
             str(self.state_path), "init", self.graph_file(self.chain("alpha", path))]))
        self.seed_trunk("later.txt", "moved\n")
        done = self.cli("approve", state["digest"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("Anchor ref changed since proposal; re-propose", done.stderr)
        self.assertEqual(fleet.load_state(self.state_path)["stage"], "proposed")
        self.run_git(self.repo, "branch", "-f", "trunk", state["anchor"]["commit"])
        self.assertEqual(self.cli("approve", state["digest"]).returncode, 0)
        # After approval the pinned commit rules; the ref is not resolved again.
        self.seed_trunk("again.txt", "moved again\n")
        approved = fleet.load_state(self.state_path)
        with patch.object(fleet, "resolve_anchor", side_effect=AssertionError("re-resolved")):
            self.run_scripted(approved, {})
        self.assertEqual(approved["stage"], "verified")
        self.assertEqual(approved["tasks"]["alpha"]["result"]["base"], state["anchor"]["commit"])

    def test_start_behind_anchor_reviews_from_start(self):
        path = self.worktree("alpha")
        start = self.commit(path, "early.txt", "early\n")
        self.run_git(self.repo, "merge", "-q", "--ff-only", start)
        ahead = self.seed_trunk("later.txt", "later\n")
        self.assertTrue(fleet.ancestor(self.repo, start, ahead))
        with self.assertRaisesRegex(fleet.GateError, "not at the anchor"):
            self.state(self.chain("alpha", path))
        tasks = self.chain("alpha", path); tasks[0]["start"] = start
        state = self.state(tasks)
        self.assertEqual(state["anchor"]["commit"], ahead)
        self.assertEqual(state["review_bases"], {path: start})

    def test_unrelated_and_criss_cross_history_block_init(self):
        lonely = self.worktree("lonely")
        self.run_git(lonely, "switch", "-q", "--orphan", "avengers/rootless")
        head = self.commit(lonely, "root.txt", "no parent\n")
        tasks = self.chain("lonely", lonely); tasks[0]["start"] = head
        with self.assertRaisesRegex(fleet.GateError, "shares no history with the anchor"):
            self.state(tasks)
        base = self.trunk()
        left, right, cross = self.worktree("left"), self.worktree("right"), self.worktree("cross")
        a, b = self.commit(left, "a.txt", "a\n"), self.commit(right, "b.txt", "b\n")
        self.run_git(left, "merge", "-q", "--no-ff", "--no-edit", b)
        self.run_git(self.repo, "branch", "-f", "trunk", self.run_git(left, "rev-parse", "HEAD"))
        self.run_git(cross, "merge", "-q", "--ff-only", b)
        self.run_git(cross, "merge", "-q", "--no-ff", "--no-edit", a)
        head = self.run_git(cross, "rev-parse", "HEAD")
        self.assertEqual(sorted(self.run_git(self.repo, "merge-base", "--all", TRUNK, head).split()), sorted([a, b]))
        self.assertNotIn(base, (a, b))
        tasks = self.chain("cross", cross); tasks[0]["start"] = head
        with self.assertRaisesRegex(fleet.GateError, "Ambiguous merge base"):
            self.state(tasks)

    def test_review_base_fixed_across_merge_and_repair(self):
        consumer = self.worktree("consumer")
        start = self.commit(consumer, "inherited.txt", "earlier\n")
        tasks = self.chain("alpha", self.worktree("alpha")) + self.chain("beta", self.worktree("beta"))
        tasks += self.chain("consumer", consumer, deps=["alpha-check", "beta-check"])
        tasks[-3]["start"] = start
        tasks += self.chain("combined", self.worktree("combined"), "integrate", ["consumer-check"])
        state = self.state(tasks, limits={"total": 1})
        anchor, seen = self.trunk(), {}
        self.run_scripted(state, {"consumer-review": [local_fail("consumer")]}, seen=seen)
        self.assertEqual(state["stage"], "verified")
        rec = state["tasks"]["consumer"]
        first, second = rec["writer_attempts"]
        self.assertEqual((first["review_base"], second["review_base"]), (anchor, anchor))
        self.assertEqual(rec["history"][0]["result"]["base"], anchor)
        self.assertEqual(rec["result"]["base"], anchor)
        self.assertEqual(first["expected_head"], start)
        ranges = [c["review_range"] for c in seen["consumer-review"]]
        self.assertEqual(len(ranges), 2)
        self.assertNotEqual(ranges[0]["candidate"], ranges[1]["candidate"])
        for scope in ranges:
            segments = scope["segments"]
            self.assertEqual([s["label"] for s in segments], ["inherited", "dependencies", "unit"])
            self.assertEqual((scope["base"], scope["writer_start"]), (anchor, start))
            self.assertEqual(scope["verified_dependencies"], first["dependencies"])
            self.assertEqual(segments[0]["from"], scope["base"])
            self.assertEqual(segments[-1]["to"], scope["candidate"])
            for before, after in zip(segments, segments[1:]):
                self.assertEqual(before["to"], after["from"])
            # The unit always starts at the first attempt's post-merge head.
            self.assertEqual(segments[1]["to"], first["post_merge_head"])
        self.assertNotEqual(first["post_merge_head"], second["post_merge_head"])
        combined = seen["combined-review"][0]["review_range"]
        self.assertEqual([s["label"] for s in combined["segments"]], ["integration"])
        self.assertEqual((combined["segments"][0]["from"], combined["segments"][0]["to"]),
                         (anchor, combined["candidate"]))

    def test_segments_reproduce_candidate_tree_for_file_edited_twice(self):
        lines = ["line %d\n" % i for i in range(1, 11)]
        self.seed_trunk("shared.txt", "".join(lines))
        path = self.worktree("alpha")
        lines[1] = "inherited edit\n"
        start = self.commit(path, "shared.txt", "".join(lines))

        def builder(graph, task, context, log):
            lines[7] = "unit edit\n"
            self.commit(path, "shared.txt", "".join(lines))
            return "built"

        tasks = self.chain("alpha", path); tasks[0]["start"] = start
        seen = {}
        state = self.run_scripted(self.state(tasks), {}, builder, seen)
        self.assertEqual(state["stage"], "verified")
        scope = seen["alpha-review"][0]["review_range"]
        self.assertEqual([s["label"] for s in scope["segments"]], ["inherited", "unit"])
        replay = self.root / "replay"
        self.run_git(self.repo, "worktree", "add", "-q", "--detach", str(replay), scope["base"])
        for segment in scope["segments"]:
            patch_bytes = subprocess.check_output(
                ["git", "-C", path, "diff", "--binary", segment["from"], segment["to"]])
            self.assertIn(b"shared.txt", patch_bytes)
            subprocess.run(["git", "-C", str(replay), "apply", "--index"], input=patch_bytes, check=True)
        self.assertEqual(self.run_git(replay, "write-tree"),
                         self.run_git(path, "rev-parse", scope["candidate"] + "^{tree}"))

    def test_merged_local_branch_is_inside_review_range(self):
        path, side = self.worktree("alpha"), self.worktree("side")
        smuggled = self.commit(side, "side.txt", "never reviewed\n")

        def builder(graph, task, context, log):
            self.run_git(path, "merge", "-q", "--no-ff", "--no-edit", smuggled)
            return self.fake_agent(graph, task, context, log)

        seen = {}
        state = self.run_scripted(self.state(self.chain("alpha", path)), {}, builder, seen)
        self.assertEqual(state["stage"], "verified")
        scope = seen["alpha-review"][0]["review_range"]
        self.assertEqual(scope["base"], self.trunk())
        names = self.run_git(path, "diff", "--name-only", scope["base"], scope["candidate"]).splitlines()
        self.assertEqual(names, ["alpha.txt", "side.txt"])

    def test_tampered_review_range_blocks_before_reviewer(self):
        path = self.worktree("alpha")
        start = self.commit(path, "inherited.txt", "earlier\n")
        tasks = self.chain("alpha", path); tasks[0]["start"] = start
        state = self.state(tasks)
        self.run_scripted(state, {"alpha-review": [FAIL]})
        review = state["graph"]["tasks"][1]
        good = fleet.make_context(state, review)
        self.assertEqual(len(good["review_range"]["segments"]), 2)
        stray = self.commit(self.worktree("other"), "o.txt", "o\n")
        edits = {
            "gap": lambda r: r["segments"].pop(0),
            "short": lambda r: r["segments"].pop(),
            "reordered": lambda r: r["segments"].reverse(),
            "foreign base": lambda r: (r.update(base=stray), r["segments"][0].update({"from": stray})),
            "backwards": lambda r: r["segments"][0].update({"from": r["segments"][0]["to"], "to": r["segments"][0]["from"]}),
        }
        for name, edit in edits.items():
            context = copy.deepcopy(good); edit(context["review_range"])
            with self.subTest(name), patch.object(fleet, "agent_call") as agent:
                with self.assertRaisesRegex(fleet.GateError, "not a linear ancestry chain"):
                    fleet.execute_task(state["graph"], review, context, self.root / "review.log")
                agent.assert_not_called()
        with patch.object(fleet, "agent_call", return_value=PASS) as agent:
            fleet.execute_task(state["graph"], review, good, self.root / "review.log")
            agent.assert_called_once()

    def test_local_label_on_untouched_file_escalates(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        self.run_scripted(state, {"alpha-review": [failing(finding("README", 1))]})
        triage = self.assert_escalated(state, "alpha-review", "alpha")
        self.assertEqual(triage, [{"finding": 0, "reason": "line not changed by this unit"}])
        self.assertEqual(self.events(state, "review-escalated")[0]["findings"], 1)
        self.assertEqual(state["tasks"]["alpha-check"]["status"], "blocked")

    def shared_file_graph(self):
        a, b, c = (self.worktree(n) for n in ("alpha", "beta", "combined"))
        tasks = self.chain("alpha", a) + self.chain("beta", b, deps=["alpha-check"])
        tasks += self.chain("combined", c, "integrate", ["beta-check"])
        lines = ["alpha %d\n" % i for i in range(1, 11)]
        rounds = []

        def builder(graph, task, context, log):
            if task["id"] == "beta":
                rounds.append(context.get("repair"))
                lines[7] = "beta round %d\n" % len(rounds)
            self.commit(task["worktree"], "shared.txt", "".join(lines))
            return "built"

        return self.state(tasks), builder

    def test_upstream_label_in_shared_file_escalates(self):
        state, builder = self.shared_file_graph()
        self.run_scripted(state, {"beta-review": [failing(finding("shared.txt", 8, "upstream"))]}, builder)
        triage = self.assert_escalated(state, "beta-review", "beta")
        self.assertEqual(triage, [{"finding": 0, "reason": "attributed upstream"}])
        self.assertEqual(state["tasks"]["alpha-check"]["status"], "passed")

    def test_shared_file_own_line_repairs_dependency_line_escalates(self):
        state, builder = self.shared_file_graph()
        script = {"beta-review": [failing(finding("shared.txt", 8)), failing(finding("shared.txt", 2))]}
        self.run_scripted(state, script, builder)
        triage = self.assert_escalated(state, "beta-review", "beta", attempts=2)
        self.assertEqual(triage, [{"finding": 0, "reason": "line not changed by this unit"}])
        self.assertEqual(self.events(state, "repair-scheduled"), [{"task": "beta", "attempt": 2}])
        self.assertEqual((Path(self.root) / "beta" / "shared.txt").read_text().splitlines()[7], "beta round 2")

    def test_mixed_report_escalates_without_partial_repair(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        report = failing(finding("alpha.txt", 1), finding(attribution="unknown"))
        self.run_scripted(state, {"alpha-review": [report]})
        triage = self.assert_escalated(state, "alpha-review", "alpha")
        self.assertEqual(triage, [{"finding": 1, "reason": "attributed unknown"}])
        self.assertEqual(self.events(state, "review-escalated")[0]["findings"], 2)

    def test_line_from_first_attempt_stays_local_on_second_review(self):
        path = self.worktree("alpha")
        rounds = []

        def builder(graph, task, context, log):
            rounds.append(1)
            self.commit(path, "alpha.txt", "round %d\nkept since round 1\n" % len(rounds))
            return "built"

        state = self.state(self.chain("alpha", path))
        script = {"alpha-review": [failing(finding("alpha.txt", 2)), failing(finding("alpha.txt", 2))]}
        self.run_scripted(state, script, builder)
        self.assertEqual(state["stage"], "verified")
        self.assertEqual(state["tasks"]["alpha"]["attempts"], 3)
        self.assertEqual(self.events(state, "review-escalated"), [])
        # The second attempt alone never touched line 2.
        second = state["tasks"]["alpha"]["writer_attempts"][1]
        self.assertEqual(fleet.changed_lines(path, second["post_merge_head"],
                                             state["tasks"]["alpha"]["history"][1]["result"]["commit"], "alpha.txt"),
                         [range(1, 2)])

    def test_finding_outside_commit_paths_escalates(self):
        path = self.worktree("alpha")
        tasks = self.chain("alpha", path); tasks[0]["commit_paths"] = ["alpha.txt"]

        def builder(graph, task, context, log):
            (Path(path) / "alpha.txt").write_text("new\n")
            return "READY_TO_COMMIT"

        state = self.state(tasks)
        # Even if Git reported the line as changed, an unapproved path is not editable.
        with patch.object(fleet, "changed_lines", return_value=[range(1, 2)]):
            self.run_scripted(state, {"alpha-review": [failing(finding("other.txt", 1))]}, builder)
        triage = self.assert_escalated(state, "alpha-review", "alpha")
        self.assertEqual(triage, [{"finding": 0, "reason": "path outside commit_paths"}])

    def test_deletion_and_lineless_findings_escalate(self):
        self.seed_trunk("lines.txt", "one\ntwo\nthree\n")
        cases = {"deleted": finding("lines.txt", 2), "lineless": finding("deleted.txt", 0),
                 "pathless": finding("", 3), "dotted": finding("./deleted.txt", 1),
                 "absolute": finding(str(self.root / "deleted" / "deleted.txt"), 1)}
        reasons = {"deleted": "line not changed by this unit"}
        for name, item in cases.items():
            with self.subTest(name):
                path = self.worktree(name)

                def builder(graph, task, context, log):
                    (Path(path) / (name + ".txt")).write_text("added\n")
                    (Path(path) / "lines.txt").write_text("one\nthree\n")
                    self.run_git(path, "add", "."); self.run_git(path, "commit", "-qm", "delete a line")
                    return "built"

                self.state_path = self.root / (name + ".json")
                state = self.state(self.chain(name, path))
                self.run_scripted(state, {name + "-review": [failing(item)]}, builder)
                triage = self.assert_escalated(state, name + "-review", name)
                self.assertEqual(triage, [{"finding": 0, "reason": reasons.get(name, "no changed line named")}])
                rec = state["tasks"][name]
                baseline, candidate = rec["writer_attempts"][0]["post_merge_head"], rec["result"]["commit"]
                self.assertEqual(fleet.changed_lines(path, baseline, candidate, "lines.txt"), [range(2, 2)])
                self.assertEqual(fleet.changed_lines(path, baseline, candidate, name + ".txt"), [range(1, 2)])
                self.assertEqual(fleet.changed_lines(path, baseline, candidate, "README"), [])

    def test_directory_path_does_not_pool_file_hunks(self):
        path = self.worktree("alpha")

        def builder(graph, task, context, log):
            (Path(path) / "pkg").mkdir()
            self.commit(path, "pkg/mod.txt", "one\ntwo\n")
            return "built"

        state = self.state(self.chain("alpha", path))
        self.run_scripted(state, {"alpha-review": [failing(finding("pkg", 1))]}, builder)
        triage = self.assert_escalated(state, "alpha-review", "alpha")
        self.assertEqual(triage, [{"finding": 0, "reason": "line not changed by this unit"}])
        rec = state["tasks"]["alpha"]
        span = (path, rec["writer_attempts"][0]["post_merge_head"], rec["result"]["commit"])
        self.assertEqual(fleet.changed_lines(*span, "pkg/mod.txt"), [range(1, 3)])

    def test_triage_failure_escalates_instead_of_crashing(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        original = subprocess.check_output

        def broken(argv, *args, **kwargs):
            if "diff-tree" in argv:
                raise OSError("git unavailable")
            return original(argv, *args, **kwargs)

        with patch.object(fleet.subprocess, "check_output", broken):
            self.run_scripted(state, {"alpha-review": [local_fail("alpha")]})
        triage = self.assert_escalated(state, "alpha-review", "alpha")
        self.assertEqual(len(triage), 1)
        self.assertIsNone(triage[0]["finding"])
        self.assertIn("OSError: git unavailable", triage[0]["reason"])
        self.assertEqual(self.events(state, "schedule-end"), [{"stage": "escalated"}])

    def test_triage_needs_stable_attempt_evidence(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        self.run_scripted(state, {"alpha-review": [local_fail("alpha")]})
        self.assertEqual(state["stage"], "verified")
        target, review = state["graph"]["tasks"][0], local_fail("alpha")
        self.assertEqual(fleet.triage_review(state, target, state["tasks"]["alpha"], review), [])
        for name, edit in {
            "dependencies": lambda rec: rec["writer_attempts"][1].update(dependencies=["f" * 40]),
            "baseline": lambda rec: rec["writer_attempts"][0].update(post_merge_head=None),
            "evidence": lambda rec: rec.pop("writer_attempts"),
            "result": lambda rec: rec.pop("result"),
        }.items():
            with self.subTest(name):
                snapshot = copy.deepcopy(state); edit(snapshot["tasks"]["alpha"])
                triage = fleet.triage_review(snapshot, target, snapshot["tasks"]["alpha"], review)
                self.assertEqual([t["finding"] for t in triage], [None])

    def legacy_state(self, tasks, stage, **records):
        """A snapshot as written before review-coverage: version 1, no anchor."""
        graph = fleet.normalize({**self.root_graph, "tasks": tasks})
        del graph["version"]; graph.pop("base_ref")
        writers = {t["worktree"]: self.run_git(t["worktree"], "symbolic-ref", "--short", "HEAD")
                   for t in tasks if t["kind"] in ("build", "integrate")}
        graph["writer_branches"] = writers
        heads = {t["worktree"]: self.run_git(t["worktree"], "rev-parse", "HEAD") for t in graph["tasks"]}
        state = {"version": 1, "repo": str(self.repo), "graph": graph,
                 "digest": fleet.digest({"graph": graph, "base_heads": heads}), "base_heads": heads, "stage": stage,
                 "tasks": {t["id"]: {"status": "pending", "attempts": 0, "history": []} for t in graph["tasks"]},
                 "events": [], "peak_concurrency": 0}
        for tid, fields in records.items():
            state["tasks"][tid].update(fields)
        fleet.save(self.state_path, state)
        return state

    def test_legacy_writer_mission_is_readable_but_cannot_advance(self):
        path = self.worktree("alpha")
        state = self.legacy_state(self.chain("alpha", path), "running", alpha={"status": "running", "attempts": 1})
        saved = self.state_path.read_bytes()
        status = self.cli("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["version"], 1)
        for stage in ("running", "proposed", "approved", "verified"):
            current = fleet.load_state(self.state_path); current["stage"] = stage
            fleet.save(self.state_path, current)
            before = self.state_path.read_bytes()
            for action in (["approve", state["digest"]], ["run"], ["accept", state["digest"]]):
                done = self.cli(*action)
                self.assertEqual(done.returncode, 1, (stage, action))
                self.assertIn("Legacy mission predates review-coverage policy; inspect or recover it, "
                              "then re-propose with base_ref", done.stderr)
                self.assertEqual(self.state_path.read_bytes(), before)
        self.state_path.write_bytes(saved)
        self.assertEqual(self.cli("pause").returncode, 0)
        recovered = self.recover_cli()
        self.assertEqual(recovered["version"], 1)
        self.assertEqual(recovered["tasks"]["alpha"]["status"], "blocked")
        self.assertEqual(recovered["tasks"]["alpha"]["recovery"]["relation"], "unknown")
        self.assertEqual(self.cli("status").returncode, 0)

    def test_legacy_mission_without_writers_still_runs(self):
        cli = self.root / "claude"
        cli.write_text('#!/bin/sh\ncat >/dev/null\necho \'{"result":"inspected"}\'\n')
        cli.chmod(0o700)
        tasks = [{"id": "recon", "kind": "research", "role": "blackwidow", "objective": "Inspect", "worktree": str(self.repo)},
                 {"id": "smoke", "kind": "check", "objective": "Check", "worktree": str(self.repo),
                  "depends_on": ["recon"], "argv": [sys.executable, "-c", "print('ok')"]}]
        state = self.legacy_state(tasks, "proposed")
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
            self.assertEqual(self.cli("approve", state["digest"]).returncode, 0)
            done = self.cli("run")
            self.assertEqual(done.returncode, 0, done.stderr)
            final = json.loads(done.stdout)
            self.assertEqual((final["version"], final["stage"]), (1, "verified"))
            self.assertEqual(final["tasks"]["recon"]["result"]["summary"], "inspected")
            self.assertEqual(self.cli("accept", state["digest"]).returncode, 0)
        self.assertEqual(fleet.load_state(self.state_path)["stage"], "accepted")

    def test_unknown_state_version_is_blocked(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        for version in (0, 3, "2", None):
            state["version"] = version
            fleet.save(self.state_path, state)
            for action in ("status", "run", "recover"):
                done = self.cli(action)
                self.assertEqual(done.returncode, 1)
                self.assertIn("Unsupported state version", done.stderr)

    def test_altered_anchor_or_review_base_fails_digest(self):
        path = self.worktree("alpha")
        other = self.commit(self.worktree("other"), "o.txt", "o\n")
        state = self.state(self.chain("alpha", path))
        fleet.save(self.state_path, state)
        self.assertEqual(self.cli("status").returncode, 0)
        for name, edit in {
            "anchor commit": lambda s: s["anchor"].update(commit=other),
            "anchor ref": lambda s: s["anchor"].update(ref="refs/heads/avengers/other"),
            "review base": lambda s: s["review_bases"].update({path: other}),
            "dropped": lambda s: (s.pop("anchor"), s.pop("review_bases")),
        }.items():
            with self.subTest(name):
                edited = copy.deepcopy(state); edit(edited)
                fleet.save(self.state_path, edited)  # validly signed, digest left alone
                for action in ("status", "run"):
                    done = self.cli(action)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("Wrong or altered graph state", done.stderr)

    def review_adapter(self, provider):
        """Fake CLI on PATH: records prompt and schema, answers with $ANSWER."""
        capture = self.root / (provider + ".capture")
        body = {
            "codex": ('#!/bin/sh\ncat >"$CAPTURE.prompt"\nwhile [ $# -gt 0 ]; do\n  case "$1" in\n'
                      '    --output-schema) cp "$2" "$CAPTURE.schema"; shift;;\n'
                      '    --output-last-message) out="$2"; shift;;\n  esac\n  shift\ndone\n'
                      'printf \'%s\' "$ANSWER" >"$out"\n'),
            "claude": ('#!/bin/sh\ncat >"$CAPTURE.prompt"\nwhile [ $# -gt 0 ]; do\n  case "$1" in\n'
                       '    --json-schema) printf \'%s\' "$2" >"$CAPTURE.schema"; shift;;\n  esac\n  shift\ndone\n'
                       'printf \'{"structured_output": %s}\' "$ANSWER"\n'),
        }[provider]
        cli = self.root / provider
        cli.write_text(body); cli.chmod(0o700)
        return capture

    def test_both_adapters_request_attributed_findings(self):
        path = self.worktree("alpha")
        answer = failing(finding("alpha.txt", 1), finding("lib.py", 0, "upstream"))
        scope = {"base": "b" * 40, "candidate": "c" * 40, "writer_start": "b" * 40,
                 "verified_dependencies": [], "segments": [{"label": "unit", "from": "b" * 40, "to": "c" * 40}]}
        for provider in ("codex", "claude"):
            with self.subTest(provider):
                self.state_path = self.root / (provider + ".json")
                state = self.state(self.chain("alpha", path), mode=provider)
                review = state["graph"]["tasks"][1]
                self.assertEqual(fleet.provider(state["graph"], review), provider)
                capture = self.review_adapter(provider)
                env = dict(PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                           CAPTURE=str(capture), ANSWER=json.dumps(answer))
                with patch.dict(os.environ, env):
                    result = fleet.agent_call(state["graph"], review, {"review_range": scope}, self.root / (provider + ".log"))
                self.assertEqual(result, answer)
                fleet.validate_review(result)
                schema = json.loads(Path(str(capture) + ".schema").read_text())
                self.assertEqual(schema, fleet.REVIEW_SCHEMA)
                item = schema["properties"]["findings"]["items"]
                self.assertFalse(item["additionalProperties"])
                self.assertEqual(sorted(item["required"]), sorted(item["properties"]))
                self.assertTrue({"attribution", "path", "line"} <= set(item["required"]))
                self.assertEqual(item["properties"]["attribution"]["enum"], ["local", "upstream", "unknown"])
                self.assertEqual(item["properties"]["line"], {"type": "integer"})
                prompt = Path(str(capture) + ".prompt").read_text()
                self.assertIn("git diff " + "b" * 40 + " " + "c" * 40, prompt)
                self.assertNotIn("integration candidate", prompt)
                merged = dict(scope, segments=[{"label": "integration", "from": "b" * 40, "to": "c" * 40}])
                with patch.dict(os.environ, env):
                    fleet.agent_call(state["graph"], review, {"review_range": merged}, self.root / (provider + ".log"))
                merged_prompt = Path(str(capture) + ".prompt").read_text()
                for phrase in ("integration candidate and has no `unit` segment",
                               "`upstream` for a defect that came from a merged unit", "`unknown` otherwise"):
                    self.assertIn(phrase, merged_prompt)
                for phrase in ("EVERY change in it is in scope", "inherited commits", "reading aid",
                               "verified_dependencies already passed", "`local`", "`upstream`", "`unknown`",
                               "`unit` segment", "candidate version"):
                    self.assertIn(phrase, prompt)

    # --- review fix cycle 1: exact anchors, config-proof hunks, fail-closed bases ---

    V1_GRAPH = json.loads(
        '{"acceptance": ["ok"], "agents": ["captain", "thor"], "assembly": "auto", "id": "demo", '
        '"limits": {"builders": 3, "claude": 3, "codex": 2, "reviewers": 2, "total": 1}, "max_rounds": 3, '
        '"mode": "hybrid", "objective": "Demo", "resources": {"database": 1, "docker": 1, "e2e": 1, "gpu": 1, '
        '"test-stack": 1}, "routing": {"blackwidow": "claude", "captain": "codex", "hulk": "claude", '
        '"ironman": "claude", "thor": "claude", "tony-stark": "codex", "vision": "claude"}, "tasks": ['
        '{"acceptance": ["alpha"], "depends_on": [], "equipment": [], "id": "alpha", "kind": "build", '
        '"objective": "Implement alpha", "resources": {}, "role": "thor", "timeout": 600, "worktree": "/fixture/alpha"}, '
        '{"acceptance": [], "depends_on": ["alpha"], "equipment": [], "id": "alpha-review", "kind": "review", '
        '"objective": "Review", "resources": {}, "role": "captain", "target": "alpha", "timeout": 600, '
        '"worktree": "/fixture/alpha"}, '
        '{"acceptance": [], "argv": ["true"], "depends_on": ["alpha-review"], "equipment": [], "id": "alpha-check", '
        '"kind": "check", "objective": "Test", "resources": {}, "target": "alpha", "timeout": 600, '
        '"worktree": "/fixture/alpha"}], "threat": "loki", "workflow": "traditional", '
        '"writer_branches": {"/fixture/alpha": "avengers/alpha"}}')

    def test_frozen_v1_state_digest(self):
        # Literal graph as normalized by e7a5ca1; golden values from 1273ec8.
        graph = copy.deepcopy(self.V1_GRAPH)
        state = {"version": 1, "graph": graph, "base_heads": {"/fixture/alpha": "1" * 40}}
        self.assertEqual(fleet.state_digest(state),
                         "622fd3e7b2947f83e40432712c50ae2b64b1c5d725899263dccb51395cef6988")
        del graph["writer_branches"]
        self.assertEqual(fleet.digest(graph),
                         "18cfcc2cfd8d85b34e7ae1d249a3ed443794e9b9ef907a3d6319d8c5f1c009be")
        # Version 2 fields must not leak into a version-1 digest.
        self.assertEqual(fleet.state_digest({**state, "graph": self.V1_GRAPH, "anchor": {"ref": TRUNK, "commit": "2" * 40},
                                             "review_bases": {"/fixture/alpha": "2" * 40}}),
                         "622fd3e7b2947f83e40432712c50ae2b64b1c5d725899263dccb51395cef6988")

    def revision(self, name):
        """What revision parsing makes of a name, or None."""
        done = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--verify", "--quiet", name + "^{commit}"],
                              capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None

    def test_anchor_must_be_an_exact_existing_plain_ref(self):
        path = self.worktree("alpha")
        orphan = self.commit(path, "evil.txt", "unreviewed\n")
        tasks = self.chain("alpha", path); tasks[0]["start"] = orphan
        trunk = self.trunk()
        self.run_git(self.repo, "branch", "refs/remotes/origin/main", trunk)
        self.run_git(self.repo, "tag", "refs/heads/release", orphan)
        self.run_git(self.repo, "symbolic-ref", "refs/heads/stable", "refs/heads/avengers/alpha")
        self.run_git(self.repo, "update-ref", "refs/remotes/origin/tree", self.run_git(self.repo, "rev-parse", trunk + "^{tree}"))
        described = "refs/heads/release-g" + orphan[:12]
        # Each of these names a commit to revision parsing, without being that ref.
        # The ref lookup rules behind them (refs/heads/<name>, refs/tags/<name>,
        # symbolic refs) are the same in every Git.
        for name, commit in (("refs/remotes/origin/main", trunk), ("refs/heads/release", orphan),
                             ("refs/heads/stable", orphan)):
            self.assertEqual(self.revision(name), commit, name)
        # Older Git reads this as describe output and finds the orphan; newer Git
        # wants a commit count before -g and finds nothing. Blocked below either way.
        self.assertIn(self.revision(described), (None, orphan))
        blocked = (described, "refs/heads/AVENGERS/alpha", "refs/heads/Trunk", "refs/remotes/origin/main",
                   "refs/heads/release", "refs/heads/stable", "refs/remotes/origin/tree", "refs/heads/avengers",
                   "refs/heads/missing")
        for name in blocked:
            with self.subTest(name):
                with self.assertRaisesRegex(fleet.GateError, "Anchor must be an existing branch or remote-tracking ref"):
                    fleet.resolve_anchor(self.repo, {"base_ref": name})
                with self.assertRaises(fleet.GateError):
                    self.state(tasks, base_ref=name)
                done = self.cli("init", self.graph_file(tasks, base_ref=name))
                self.assertEqual(done.returncode, 1)
                self.assertIn("Anchor", done.stderr)
                self.assertFalse(self.state_path.exists())
        with self.assertRaisesRegex(fleet.GateError, "Anchor cannot be a writer branch"):
            self.state(tasks, base_ref="refs/heads/AVENGERS/alpha")
        self.run_git(self.repo, "update-ref", "refs/remotes/origin/main", trunk)
        state = self.state(tasks, base_ref="refs/remotes/origin/main")
        self.assertEqual(state["anchor"], {"ref": "refs/remotes/origin/main", "commit": trunk})
        self.assertEqual(state["review_bases"], {path: trunk})

    @unittest.skipUnless(case_insensitive_tmp(), "HEAD cannot alias a ref by case on this filesystem")
    def test_anchor_is_writer_branch_under_another_case_in_head(self):
        path = self.worktree("alpha")
        self.run_git(path, "symbolic-ref", "HEAD", "refs/heads/avengers/Alpha")
        # HEAD and the ref list now spell the same branch differently.
        self.assertEqual(self.run_git(path, "symbolic-ref", "--short", "HEAD"), "avengers/Alpha")
        self.assertEqual(self.run_git(self.repo, "for-each-ref", "--format=%(refname)", "refs/heads/avengers/"),
                         "refs/heads/avengers/alpha")
        self.assertEqual(self.run_git(path, "rev-parse", "HEAD"), self.trunk())
        listed = "refs/heads/avengers/alpha"
        self.assertEqual(fleet.resolve_anchor(self.repo, {"base_ref": listed})["commit"], self.trunk())
        with self.assertRaises(fleet.GateError) as blocked:
            self.state(self.chain("alpha", path), base_ref=listed)
        self.assertIn("Anchor cannot be a writer branch of this graph", str(blocked.exception))
        done = self.cli("init", self.graph_file(self.chain("alpha", path), base_ref=listed))
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.state_path.exists())

    def test_anchor_replaced_by_symbolic_ref_blocks_approval(self):
        path = self.worktree("alpha")
        self.run_git(self.repo, "branch", "same-commit", "trunk")
        done = self.cli("init", self.graph_file(self.chain("alpha", path)))
        self.assertEqual(done.returncode, 0, done.stderr)
        digest = json.loads(done.stdout)["digest"]
        self.run_git(self.repo, "branch", "-D", "trunk")
        self.run_git(self.repo, "symbolic-ref", TRUNK, "refs/heads/same-commit")
        self.assertEqual(self.revision(TRUNK), json.loads(done.stdout)["anchor"]["commit"])
        done = self.cli("approve", digest)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Anchor must be an existing branch or remote-tracking ref, not a symbolic ref", done.stderr)
        self.assertEqual(fleet.load_state(self.state_path)["stage"], "proposed")

    def two_edit_unit(self, name, first="mine\n"):
        """A unit that changes lines 2 and 10 of a 30-line trusted file."""
        lines = ["line %d\n" % i for i in range(1, 31)]
        self.seed_trunk(name + "-wide.txt", "".join(lines))
        path = self.worktree(name)

        def builder(graph, task, context, log):
            lines[1], lines[9] = first, "mine too\n"
            self.commit(path, name + "-wide.txt", "".join(lines))
            return "built"

        return self.state(self.chain(name, path)), builder

    def assert_untouched_line_escalates(self, name, state, builder, line=6):
        review = name + "-review"
        self.run_scripted(state, {review: [failing(finding(name + "-wide.txt", line))]}, builder)
        triage = self.assert_escalated(state, review, name)
        self.assertEqual(triage, [{"finding": 0, "reason": "line not changed by this unit"}])
        rec = state["tasks"][name]
        self.assertEqual(fleet.changed_lines(state["graph"]["tasks"][0]["worktree"],
                                             rec["writer_attempts"][0]["post_merge_head"],
                                             rec["result"]["commit"], name + "-wide.txt"),
                         [range(2, 3), range(10, 11)])

    def test_changed_lines_ignore_inter_hunk_config(self):
        self.run_git(self.repo, "config", "diff.interHunkContext", "1000")
        self.run_git(self.repo, "config", "diff.context", "50")
        state, builder = self.two_edit_unit("config")
        self.assertEqual(self.run_git(state["graph"]["tasks"][0]["worktree"], "config", "diff.interHunkContext"), "1000")
        self.assert_untouched_line_escalates("config", state, builder)

    def test_changed_lines_ignore_diff_environment(self):
        state, builder = self.two_edit_unit("env")
        with patch.dict(os.environ, GIT_DIFF_OPTS="-u20", GIT_EXTERNAL_DIFF="/usr/bin/false"):
            self.assert_untouched_line_escalates("env", state, builder)

    def test_carriage_return_cannot_forge_hunk_header(self):
        state, builder = self.two_edit_unit("forged", first="mine\r@@ -1 +1,100000 @@\n")
        self.assertIsNotNone(fleet.HUNK.match(b"@@ -1 +1,100000 @@"))
        self.assert_untouched_line_escalates("forged", state, builder)

    def test_triage_reads_each_file_once(self):
        state = self.state(self.chain("alpha", self.worktree("alpha")))
        report = failing(finding("alpha.txt", 1), finding("alpha.txt", 1), finding("alpha.txt", 1))
        with patch.object(fleet, "changed_lines", wraps=fleet.changed_lines) as lines:
            self.run_scripted(state, {"alpha-review": [report]})
        self.assertEqual(state["stage"], "verified")
        self.assertEqual(lines.call_count, 1)

    def test_v2_writer_without_review_base_fails_closed(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path) + [
            {"id": "recon", "kind": "research", "role": "blackwidow", "objective": "Inspect", "worktree": str(self.repo)}])
        build, review, check, recon = state["graph"]["tasks"]
        self.assertEqual(fleet.chain_base(state, path), self.trunk())
        stripped = copy.deepcopy(state); stripped["review_bases"] = {}
        for task in (build, review, check):
            with self.subTest(task["id"]), self.assertRaisesRegex(fleet.GateError, "Review base missing"):
                fleet.make_context(stripped, task) if task is build else fleet.chain_base(stripped, task["worktree"])
        # Non-writer worktrees and version-1 states keep the proposal HEAD.
        self.assertEqual(fleet.make_context(stripped, recon)["chain_base"], stripped["base_heads"][str(self.repo)])
        legacy = dict(stripped, version=1); legacy.pop("review_bases")
        self.assertEqual(fleet.chain_base(legacy, path), legacy["base_heads"][path])
        # The CLI refuses such a state before the scheduler starts, even with a matching digest.
        stripped["digest"] = fleet.state_digest(stripped)
        fleet.save(self.state_path, stripped)
        before = self.state_path.read_bytes()
        for action in ("status", "run"):
            done = self.cli(action)
            self.assertEqual(done.returncode, 1)
            self.assertIn("Review base missing for writer worktree", done.stderr)
        self.assertEqual(self.state_path.read_bytes(), before)

    def test_v2_review_requires_review_range(self):
        path = self.worktree("alpha")
        state = self.state(self.chain("alpha", path))
        self.run_scripted(state, {"alpha-review": [FAIL]})
        review = state["graph"]["tasks"][1]
        context = fleet.make_context(state, review)
        context.pop("review_range")
        with patch.object(fleet, "agent_call", return_value=PASS) as agent:
            with self.assertRaisesRegex(fleet.GateError, "Review range missing"):
                fleet.execute_task(state["graph"], review, context, self.root / "review.log")
            agent.assert_not_called()
            legacy = {k: v for k, v in state["graph"].items() if k != "version"}
            result = fleet.execute_task(legacy, review, context, self.root / "review.log")
            agent.assert_called_once()
        self.assertEqual(result["review"], PASS)
        # Without attempt evidence make_context offers no range, so the review cannot start.
        bare = copy.deepcopy(state); bare["tasks"]["alpha"].pop("writer_attempts")
        self.assertNotIn("review_range", fleet.make_context(bare, review))

if __name__ == "__main__": unittest.main()
