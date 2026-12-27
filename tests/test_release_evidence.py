"""Regression checks for the offline release evidence and provider smoke tool."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(unittest.TestCase):
    def test_hook_paths_with_spaces(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["SessionStart"]
        with tempfile.TemporaryDirectory(prefix="plugin path ") as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            for name in ("session-start.sh", "compact-resume.sh"):
                (scripts / name).write_text("echo " + name)
            results = [subprocess.check_output(["sh", "-c", group["hooks"][0]["command"]],
                       env=dict(os.environ, CLAUDE_PLUGIN_ROOT=tmp), text=True).strip()
                       for group in hooks]
            self.assertEqual(results, ["session-start.sh", "compact-resume.sh"])

    def test_paired_fixture(self):
        data = json.loads((ROOT / "docs/evidence/v3-fixture.json").read_text())
        self.assertEqual(data["schema"], 2)
        identity = data["identity"]
        self.assertRegex(identity["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(identity["harness_sha256"], hashlib.sha256(
            (ROOT / "tests/qualification_trials.py").read_bytes()).hexdigest())
        for key in ("os", "os_version", "architecture", "python"):
            self.assertTrue(identity[key])
        self.assertEqual(data["provenance"], "local-test-doubles")
        for key in ("human_actions", "manual_approvals", "tokens"):
            self.assertIsNone(data[key])
        self.assertEqual((data["provider_calls"], data["spend"]), (0, 0))
        self.assertEqual(len(data["trials"]), 5)
        first = data["trials"][0][0]
        modes = ["serial", "paused_project", "project"]
        values = {mode: [] for mode in modes}
        for i, trial in enumerate(data["trials"]):
            shift = i % len(modes)
            self.assertEqual([row["mode"] for row in trial], modes[shift:] + modes[:shift])
            for row in trial:
                self.assertTrue(row["git"].startswith("git version "))
                self.assertEqual(row["source_tree"], first["source_tree"])
                self.assertEqual(row["outputs"], first["outputs"])
                self.assertEqual(set(row["outputs"]), {"left", "right", "join"})
                self.assertEqual(row["verified"], 3)
                self.assertEqual(row["reviews"], {"left": ["FAIL", "PASS"], "right": ["PASS"],
                                                  "join": ["PASS"]})
                self.assertEqual(row["starts"], 3 if row["mode"] == "paused_project" else 1)
                self.assertGreater(row["seconds"], 0)
                values[row["mode"]].append(row["seconds"])
        for mode, samples in values.items():
            self.assertEqual(data["seconds"][mode], dict(median=statistics.median(samples),
                                                        minimum=min(samples), maximum=max(samples)))

    def smoke(self, response):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cli = folder / "claude"
            cli.write_text("""#!/usr/bin/env python3
import hashlib
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args == ["auth", "status", "--json"]:
    print(json.dumps(dict(loggedIn=True, authMethod="claude.ai", subscriptionType="max")))
    sys.exit()
assert args[:5] == ["--strict-mcp-config", "--tools", "Write,Edit", "--allowedTools", "Edit(test_smoke.py)"]
assert "--dangerously-skip-permissions" not in args
assert args[args.index("--permission-mode") + 1] == "default"
assert not os.environ.get("ANTHROPIC_API_KEY")
mode = os.environ["SMOKE_MODE"]
body = "def test_smoke():\\n    assert 2 + 2 == 4\\n"
Path("test_smoke.py").write_text(body + ("raise RuntimeError()\\n" if mode == "extra" else ""))
print(json.dumps(dict(result="READY_TO_COMMIT", permission_denials=["Bash"] if mode == "deny" else [])))
""")
            cli.chmod(0o700)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], HOME=tmp,
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                       ANTHROPIC_API_KEY="test-sentinel", SMOKE_MODE=response)
            if response == "route":
                env["CLAUDE_CODE_USE_BEDROCK"] = "1"
            return subprocess.run([sys.executable, "-I", "-B", ROOT / "tools/smoke-fleet-provider.py",
                                   "claude", "--allow-smoke-edit"], env=env, cwd=folder,
                                  capture_output=True, text=True, timeout=30)

    def test_restricted_smoke(self):
        passed = self.smoke("ok")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("claude PASS", passed.stdout)
        for mode, reason in [("route", "Unexpected provider route"), ("deny", "denied permission"), ("extra", "Unexpected content")]:
            result = self.smoke(mode)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(reason, result.stderr)
            self.assertNotIn("PASS", result.stdout)
