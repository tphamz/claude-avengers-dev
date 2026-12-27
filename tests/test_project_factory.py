"""Offline CLI checks in the full checkout and a standalone companion copy."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("skills/avengers-project/scripts/project.py")
PLUGIN = ROOT / "plugins/codex"


class FactoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.script = PLUGIN / SCRIPT
        self.output = self.base / "private"
        self.request = self.base / "request.json"
        self.source = self.root / "AGENTS.md"
        raw = b"Private marker XYZZY.\r\nAsk before each task."
        self.source.write_bytes(raw)
        self.obj = dict(id="demo", title="Make a sample", requires=[], priority=1,
                        inputs={"rules": hashlib.sha256(raw).hexdigest()},
                        acceptance=["Sample verified"], status="pending")
        self.obj["package"] = dict(
            id="demo", objective=self.obj["title"], acceptance=self.obj["acceptance"],
            base_ref="refs/heads/main", units=[dict(
                id="sample", objective=self.obj["title"], acceptance=self.obj["acceptance"],
                worktree=str(self.base / "future"), check_argv=["never-execute"])])
        self.data = dict(version=1, id="studio", objectives=[self.obj],
                         sources=[dict(id="rules", kind="workflow", path="AGENTS.md")],
                         supervision=dict(mode="autonomous", milestones=[]))

    def invoke(self, action, *extra, ok=True, raw=None):
        self.request.write_text(json.dumps(self.data) if raw is None else raw)
        result = subprocess.run([sys.executable, "-I", "-B", str(self.script), action,
                                 str(self.root), str(self.request), *map(str, extra)],
                                cwd=self.root, input="", capture_output=True, text=True, timeout=15)
        self.assertNotIn("XYZZY", result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        if not ok:
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def init(self, output, mode="autonomous", **kwargs):
        return self.invoke("init", output, "--mode", mode, **kwargs)

    def test_skill_entrypoints_match_across_marketplaces(self):
        import re
        for manifest, prefix, base in (
                (".claude-plugin/marketplace.json", "${CLAUDE_PLUGIN_ROOT}/", ROOT),
                (".agents/plugins/marketplace.json", "", PLUGIN / SCRIPT.parent.parent)):
            plugins = json.loads((ROOT / manifest).read_text())["plugins"]
            source = next(x["source"] for x in plugins if x["name"] == "avengers-dev")
            package = ROOT / (source if isinstance(source, str) else source["path"])
            skill = package / SCRIPT.parent.parent / "SKILL.md"
            text = skill.read_text()
            self.assertIn("name: avengers-project", text.split("---")[1].splitlines())
            path = re.search(r'python3 -I -B "([^"]+)"', text).group(1)
            self.assertTrue(path.startswith(prefix))
            self.assertEqual((base / path[len(prefix):]).resolve(), self.script.resolve())
            if prefix:
                workflow = text.split("\n1. ", 1)[1].replace(prefix + "plugins/codex/skills/avengers-project/", "")
            else:
                self.assertEqual(workflow, text.split("\n1. ", 1)[1])

    def test_provider_layouts_and_privacy(self):
        wrapper = (ROOT / "skills/avengers-project/SKILL.md").read_text()
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/plugins/codex/" + str(SCRIPT), wrapper)
        copy = self.base / "standalone"
        shutil.copytree(PLUGIN, copy)
        self.assertIn("scripts/project.py", (copy / SCRIPT.parent.parent / "SKILL.md").read_text())
        before = self.source.read_bytes()
        baseline = self.invoke("plan")
        self.assertEqual(baseline["selected"], "demo")
        for index, script in enumerate((PLUGIN / SCRIPT, copy / SCRIPT)):
            self.script = script
            output = self.base / str(index)
            self.assertEqual(self.invoke("plan"), baseline)
            self.assertEqual(self.init(output), baseline)
            self.assertEqual({p.name for p in output.iterdir()},
                             {"inventory.json", "AGENT.md", "roadmap.json"})
            self.assertFalse(output.stat().st_mode & 0o077)
            for f in output.iterdir():
                self.assertFalse(f.stat().st_mode & 0o077)
                self.assertNotIn("XYZZY", f.read_text())
            self.assertEqual(json.loads((output / "roadmap.json").read_text()), baseline)
            self.assertIn("studio", (output / "AGENT.md").read_text())
            self.assertEqual(self.invoke("assess"), json.loads((output / "inventory.json").read_text()))
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_preference_requires_owner_choice(self):
        self.invoke("init", self.output, ok=False)
        self.init(self.output, "human-in-the-loop", ok=False)
        self.assertFalse(self.output.exists())
        for mode in ("human-in-the-loop", "milestone", "autonomous"):
            self.data["supervision"] = dict(mode=mode, milestones=["demo"] if mode == "milestone" else [])
            policy = self.init(self.base / mode, mode)["supervision"]
            self.assertEqual(policy["requested_mode"], mode)
            self.assertEqual(policy["effective_mode"], mode)
            self.assertFalse(policy["execution_authorized"])
        self.data["supervision"] = dict(mode="autonomous", milestones=["demo"])
        self.init(self.base / "discarded", ok=False)
        self.assertFalse((self.base / "discarded").exists())

    def test_generated_profile_matches_policy(self):
        raw = self.source.read_bytes()
        clean = b"Private marker XYZZY."
        # The original rule conflicts with every mode except human-in-the-loop.
        for name, text, mode, kind, batch in (
                ("held", raw, "autonomous", "policy_review", []),
                ("held-milestone", raw, "milestone", "policy_review", []),
                ("human", raw, "human-in-the-loop", "checkpoint", []),
                ("milestone", clean, "milestone", "checkpoint", []),
                ("free", clean, "autonomous", "ready_dry_plans", ["demo"])):
            with self.subTest(name=name):
                self.source.write_bytes(text)
                self.obj["inputs"]["rules"] = hashlib.sha256(text).hexdigest()
                self.data["supervision"] = dict(
                    mode=mode, milestones=["demo"] if mode == "milestone" else [])
                output = self.base / name
                result = self.init(output, mode)
                self.assertEqual(json.loads((output / "roadmap.json").read_text()), result)
                self.assertEqual(result["selected"], "demo")
                self.assertTrue(result["manual_dry_run"])
                planning = result["planning"]
                self.assertEqual([row["objective"] for row in planning["batch"]], batch)
                self.assertEqual(planning["next_action"]["kind"], kind)
                agent = (output / "AGENT.md").read_text()
                self.assertIn(f"Effective supervision: {mode}.", agent)
                self.assertIn(f"Next action: {kind}. {planning['next_action']['instruction']}", agent)
                self.assertIn("Routine checkpoints (objective IDs): "
                              + ("none." if mode == "autonomous" else '["demo"].'), agent)
                self.assertEqual("Policy review required" in agent, kind == "policy_review")
                self.assertEqual("rules:2" in agent, kind == "policy_review")
                for gate in planning["gates"]:
                    self.assertIn(gate, agent)

    def test_existing_and_symlinked_outputs_blocked(self):
        self.init(self.output)
        existing = self.output / "AGENT.md"
        existing.write_text("preserve")
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        for output in (self.output, alias, alias / "new", self.root / "inside", self.base / "missing/new"):
            self.init(output, ok=False)
        self.assertEqual(existing.read_text(), "preserve")
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_gaps_and_partial_projects(self):
        self.source.write_text("**@./hidden.md**")
        self.assertIsNone(self.invoke("plan")["graph"])
        self.init(self.output, ok=False)
        self.source.unlink()
        self.assertTrue(self.invoke("assess")["issues"])
        self.data.update(sources=[], objectives=[])
        self.assertIsNone(self.invoke("plan")["selected"])
        self.init(self.output, ok=False)
        self.assertFalse(self.output.exists())

    def test_invalid_request_is_private(self):
        for text in ('{"version":1,"version":2}', '[]', '{"bad":"XYZZY"', '{"pwd":"XYZZY"}'):
            self.invoke("plan", ok=False, raw=text)
        self.data["grant"] = True
        self.invoke("plan", ok=False)
        del self.data["grant"]
        self.assertEqual(self.invoke("plan")["selected"], "demo")
        self.request.unlink()
        self.request.symlink_to(self.base / "real")
        self.assertIn("Check the request JSON", self.invoke("plan", ok=False))

    def test_literal_backslash_run_is_preserved(self):
        argument = chr(92) * 100000
        self.obj["package"]["units"][0]["check_argv"] = ["example", argument]
        check = self.invoke("plan")["graph"]["tasks"][-1]
        self.assertEqual(check["argv"], ["example", argument])

    def test_encoded_sensitive_strings_and_usage_errors(self):
        self.assertIn("check command arguments", self.invoke("init", self.output, "--mode", "bad", ok=False))
        for secret in ('Post {"password":"XYZZY"}', 'Post {"pwd":"XYZZY"}',
                       r'curl -d "{\"password\":\"XYZZY\"}"',
                       r'curl -d "{\"p\u0061ssword\":\"XYZZY\"}"'):
            self.obj["package"]["units"][0]["check_argv"] = ["example", secret]
            self.assertIn("sensitive fields", self.invoke("plan", ok=False))
            self.init(self.output, ok=False)
            self.assertFalse(self.output.exists())
        self.obj["package"]["units"][0]["check_argv"] = ["example"]
        self.obj["title"] = self.obj["package"]["objective"] = 'Post {"password":"XYZZY"}'
        encoded = json.dumps(self.data).replace("password", r"p\u0061ssword")
        self.assertIn("sensitive fields", self.invoke("plan", ok=False, raw=encoded))


if __name__ == "__main__":
    unittest.main()
