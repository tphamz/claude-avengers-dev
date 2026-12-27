"""Exercise both entry gates without issuing, copying or synthesizing operator decisions."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

import test_controlled as lab

tool = Path(__file__).resolve().parents[1] / "tools/compare-admissions.py"
spec = importlib.util.spec_from_file_location("admissions", tool)
admissions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(admissions)
rc, f = lab.rc, lab.f


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        fixture = lab.Laboratory()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.home = fixture.home
        self.fixture = fixture

    def test_manual_preflight_same_three_contracts(self):
        p = f.load_state(self.home / "proposal")
        executor = Mock(side_effect=AssertionError("No execution without operator approval"))
        blocked = []
        for name in rc.NAMES:
            path = self.home / (name + ".manual")
            m = f.new_state(self.home / "repo", rc.graph(self.home, name), path)
            self.assertEqual(m["digest"], f.state_digest(p["contracts"][name]))
            self.assertEqual(m["stage"], "proposed")
            with self.assertRaisesRegex(f.GateError, "not approved"):
                f.schedule(m, path, executor)
            blocked.append(name)
            self.assertEqual(m["events"], [])
        self.assertEqual(blocked, ["left", "right", "join"])
        executor.assert_not_called()

    def test_unsigned_and_incomplete_do_not_count(self):
        with self.assertRaises(FileNotFoundError):
            admissions.compare(self.home, [])
        (self.home / "grant").write_text("{}")
        with self.assertRaises(f.GateError):
            admissions.compare(self.home, [])

    def test_proposed_does_not_count(self):
        m = f.new_state(self.home / "repo", rc.graph(self.home, "left"), self.home / "manual")
        with self.assertRaisesRegex(f.GateError, "Incomplete"):
            admissions.evidence(m, False)

    def test_two_attempts_without_failed_review_do_not_prove_repair(self):
        # Exercise the pure evidence reader on an isolated fixture result.
        self.fixture.authorize()
        rc.manage(self.home, "run")
        m = f.load_state(self.home / "left.mission")
        self.assertEqual(admissions.evidence(m, True)[1], (2, 2, 1))
        prior = m["tasks"]["left-review"]["history"][0]["result"]
        prior["review"].update(verdict="PASS", findings=[])
        with self.assertRaisesRegex(f.GateError, "lineage"):
            admissions.evidence(m, True)
