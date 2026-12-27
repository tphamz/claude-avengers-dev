"""Disposable lab test doubles only. No grant for a user repository."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, mock_open

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import controlled as rc
    import operations
finally:
    sys.path.pop(0)

f = rc.fleet


class Laboratory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        for k in list(os.environ):
            if k.startswith("GIT_"):
                del os.environ[k]
        rc.isolate()
        self.home = rc.prepare()
        self.proposal = self.home / "proposal"

    def test_operator(self):
        self.authorize()
        result = rc.manage(self.home, "run")
        self.assertFalse(result["accepted"])
        self.assertEqual(set(result["progress"]["verified"]), set(rc.NAMES))
        self.assertEqual(result["progress"]["reserved"], 11)
        self.assertEqual(rc.manage(self.home, "run"), result)
        mission = self.home / "left.mission"
        state = f.load_state(mission)
        self.assertEqual(state["tasks"]["left-review"]["attempts"], 2)
        self.assertEqual(state["tasks"]["left-review"]["history"][0]["result"]["review"]["verdict"], "FAIL")
        self.assertNotIn("operator-approved", [e["event"] for e in state["events"]])
        with self.assertRaises(f.GateError):
            f.load_verified(mission, self.home / "repo", "run")

    def authorize(self):
        decision = mock_open(read_data="grant " + f.digest(f.load_state(self.proposal)))
        decision.return_value.isatty.return_value = True
        with patch.object(rc, "open", decision, create=True):
            rc.grant(self.home)

    def test_deny_missing_changed_and_revoked(self):
        with self.assertRaises(FileNotFoundError):
            rc.manage(self.home, "run")
        self.authorize()
        policy = f.load_state(self.proposal)
        policy["contracts"]["left"]["graph"]["routing"]["thor"] = "claude"
        f.save(self.proposal, policy)
        with self.assertRaisesRegex(f.GateError, "policy"):
            rc.manage(self.home, "run")
        policy["contracts"]["left"]["graph"]["routing"]["thor"] = "codex"
        f.save(self.proposal, policy)
        (self.home / "revoked").touch()
        with self.assertRaisesRegex(f.GateError, "revoked"):
            rc.manage(self.home, "run")
        self.assertFalse((self.home / "progress").exists())

    def test_limits_pause_and_dirty_resume(self):
        p = f.load_state(self.proposal)
        p["missions"] = 1
        f.save(self.proposal, p)
        self.authorize()
        (self.home / "pause").touch()
        self.assertFalse(rc.manage(self.home, "run")["progress"]["started"])
        result = rc.manage(self.home, "resume")
        self.assertEqual(result["remaining"], 0)
        self.assertFalse((self.home / "right.mission").exists())
        (self.home / "left/answer.txt").write_text("changed")
        with self.assertRaises(f.GateError):
            rc.manage(self.home, "resume")

    def test_lost_promotion_and_uncertain_dispatch(self):
        self.authorize()
        with patch.object(rc, "verify_result", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                rc.manage(self.home, "run")
        left = (self.home / "left.mission").read_bytes()
        with patch.object(rc, "adapter", return_value=lambda *a: self.interrupt()):
            with self.assertRaises(KeyboardInterrupt):
                rc.manage(self.home, "recover")
        self.assertEqual(left, (self.home / "left.mission").read_bytes())
        with self.assertRaisesRegex(f.GateError, "Uncertain"):
            rc.manage(self.home, "recover")
        self.assertFalse((self.home / "join.mission").exists())

    def interrupt(self):
        raise KeyboardInterrupt

    def test_expiration_and_exclusion(self):
        self.authorize()
        with f.locked(self.home / "manager"):
            with self.assertRaisesRegex(f.GateError, "lock"):
                rc.manage(self.home, "run")
        with patch("time.time", return_value=f.load_state(self.proposal)["expires"]):
            with self.assertRaisesRegex(f.GateError, "Expired"):
                rc.manage(self.home, "run")


class FakeService:
    deduplicates = True

    def __init__(self):
        self.effects = {}
        self.visible = True
        self.calls = 0

    def lookup(self, key):
        if not self.visible:
            return "unknown", None
        if key in self.effects:
            return "found", self.effects[key]
        return "absent", None

    def submit(self, key, request):
        self.calls += 1
        self.effects.setdefault(key, dict(id="fixture", key=key, request=f.digest(request)))
        raise TimeoutError


class Reconciliation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.path = Path(tmp.name) / "operation"
        self.service = FakeService()

    def step(self, request="fixture"):
        return operations.reconcile(self.path, "upload", request, self.service, lambda: None)

    def test_lost_response_visibility_and_restart(self):
        self.assertEqual(self.step()["status"], "unknown")
        self.service.visible = False
        self.assertEqual(self.step()["status"], "unknown")
        self.service.visible = True
        self.assertEqual(self.step()["remote_id"], "fixture")
        self.assertEqual(self.step()["status"], "confirmed")
        self.assertEqual((self.service.calls, len(self.service.effects)), (1, 1))
        with self.assertRaises(f.GateError):
            self.step("changed")

    def test_conflict(self):
        key = self.step()["key"]
        self.service.effects[key]["request"] = "wrong"
        self.assertEqual(self.step()["status"], "conflict")
        self.assertEqual(self.service.calls, 1)

    def test_retry_requires_dedup_and_budget(self):
        with patch.object(self.service, "lookup", return_value=("absent", None)):
            self.step()
            self.service.deduplicates = False
            with self.assertRaises(f.GateError):
                self.step()
            self.service.deduplicates = True
            self.step()
            with self.assertRaises(f.GateError):
                self.step()
        self.assertEqual((self.service.calls, len(self.service.effects)), (2, 1))
