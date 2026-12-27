"""Probe disposable worker boundaries with fake credentials and private canaries."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"))
try:
    import controlled as rc
finally:
    sys.path.pop(0)


class Boundary(unittest.TestCase):
    def test_canary(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, FLEET_TEST_CREDENTIAL="fake"):
            path = Path(tmp) / "canary"
            path.write_text("private")
            self.assertEqual(rc.worker("probe", str(path.resolve()), []), [True] * 4)
            self.assertEqual(path.read_text(), "private")
        self.assertEqual(rc.worker("build", "join", [4, 9]), 13)
        self.assertIs(rc.worker("review", "left", [5]), False)

    def test_no_fallback(self):
        with patch.object(rc, "WORKER", Path("/missing-worker.py")):
            with self.assertRaises(rc.fleet.GateError):
                rc.worker("build", "left", [])
        with self.assertRaises(rc.fleet.GateError):
            rc.worker("shell", "left", [])
