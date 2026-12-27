"""Offline roadmap contract with synthetic inventory and inert command proposals."""
from copy import deepcopy
import importlib.util
import tempfile
import sys
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch


SKILLS = Path(__file__).resolve().parents[1] / "plugins/codex/skills"
SPEC = importlib.util.spec_from_file_location("roadmap", SKILLS / "avengers-project/scripts/roadmap.py")
roadmap = importlib.util.module_from_spec(SPEC)
sys.path.insert(0, str(Path(SPEC.origin).parent))
try:
    import inventory
    import supervision
    SPEC.loader.exec_module(roadmap)
finally:
    sys.path.pop(0)
SHA = hashlib.sha256(b"Decision").hexdigest()


def objective(name, priority=0, requires=(), status="pending"):
    title = "Deliver " + name
    criteria = ["Fixture passes"]
    unit = dict(id="build", objective=title, acceptance=criteria.copy(),
                worktree=str(SKILLS / "synthetic" / name), check_argv=["never-run", name])
    package = dict(id=name, objective=title, acceptance=criteria.copy(),
                   base_ref="refs/heads/main", units=[unit])
    return dict(id=name, title=title, priority=priority, requires=list(requires),
                acceptance=criteria, inputs={"decision": SHA}, status=status, package=package)


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        self.items = [objective("z", 1), objective("b", 2), objective("a", 2)]
        self.request = dict(version=1, id="sample", objectives=self.items,
                            sources=[dict(id="decision", kind="decision", path="choice.md")],
                            supervision=dict(mode="human-in-the-loop", milestones=[]))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "choice.md").write_bytes(b"Decision")
        self.refresh()

    def refresh(self):
        sources = self.request["sources"]
        self.inventory = inventory.assess(self.root, sources)
        self.audit = supervision.audit(self.root, sources, self.request["supervision"]["mode"])

    def plan(self):
        return roadmap.plan(self.request, self.inventory, self.audit, root=self.root)

    def assert_stopped(self):
        result = self.plan()
        self.assertIsNone(result["selected"])
        self.assertIsNone(result["graph"])
        self.assertEqual(result["eligible"], [])
        self.assertFalse(result["supervision"]["execution_authorized"])
        return result

    def test_ranking_and_fleet_round_trip(self):
        before = deepcopy((self.request, self.inventory))
        with patch("subprocess.Popen", side_effect=AssertionError("dispatch")):
            result = self.plan()
            import fleet
            graph = result["graph"]
            self.assertEqual(graph, fleet.normalize(graph))
            self.assertEqual(self.plan(), result)
        self.assertEqual(before, (self.request, self.inventory))
        self.assertEqual(result["eligible"], ["a", "b", "z"])
        self.assertEqual(result["selected"], "a")
        self.assertEqual(graph["version"], 2)
        self.assertEqual([task["kind"] for task in graph["tasks"]], ["build", "review", "check"])
        self.assertEqual(graph["tasks"][-1]["argv"], ["never-run", "a"])
        graph["acceptance"].clear()
        self.assertEqual(before, (self.request, self.inventory))

    def test_only_first_compiled_and_no_fallback(self):
        self.items[0]["package"]["units"][0]["check_argv"] = []
        self.assertEqual(self.plan()["selected"], "a")
        self.items[0]["priority"] = 9
        with self.assertRaisesRegex(ValueError, "argv"):
            self.plan()

    def test_dependencies(self):
        for deps in (["unknown"], ["a"], ["z", "z"]):
            with self.subTest(deps=deps), self.assertRaises(ValueError):
                self.items[2]["requires"] = deps
                self.plan()
        self.items[2]["requires"] = ["b"]
        self.items[1]["requires"] = ["a"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.plan()

    def test_reported_never_releases_descendants(self):
        self.items[:] = [objective("root", status="reported"), objective("child", 8, ["root"]),
                         objective("leaf", 9, ["child"]), objective("held", status="blocked"),
                         objective("free")]
        result = self.plan()
        self.assertEqual(result["eligible"], ["free"])
        self.assertEqual(set(result["blocked"]), {"root", "child", "leaf", "held"})
        self.items.pop()
        self.assert_stopped()

    def test_missing_and_stale_are_local(self):
        self.request["sources"].append(dict(id="spec", kind="spec", path="spec.md"))
        self.items[2]["inputs"] = {"spec": SHA}
        self.items[1]["inputs"] = {}
        self.assert_stopped()
        (self.root / "spec.md").write_bytes(b"Different")
        self.refresh()
        self.assertEqual(self.plan()["eligible"], ["z"])
        self.assertIn("Stale", str(self.plan()["blocked"]["a"]))
        (self.root / "spec.md").write_bytes(b"Decision")
        self.refresh()
        self.assertEqual(self.plan()["eligible"], ["a", "z"])

    def test_conflicting_decisions_and_inventory_issues(self):
        self.items[0]["inputs"]["decision"] = "f"*64
        self.assertIn("Conflicting", str(self.assert_stopped()["issues"]))
        self.items[0]["inputs"]["decision"] = SHA
        self.inventory["issues"].append("Unresolved decision")
        self.assertIn("Unresolved decision", self.assert_stopped()["issues"])

    def test_inventory_kind_must_match_declaration(self):
        self.inventory["sources"]["decision"]["kind"] = "spec"
        self.assertEqual(self.assert_stopped()["issues"],
                         ["Conflicting inventory identity for decision"])

    def test_inventory_path_must_match_declaration(self):
        self.inventory["sources"]["decision"]["path"] = "other.md"
        self.assertEqual(self.assert_stopped()["issues"],
                         ["Conflicting inventory identity for decision"])

    def test_inventory_aliases_must_agree_on_path_digest(self):
        # Keep objective inputs unchanged to isolate inventory revision checks.
        self.request["sources"].append(dict(self.request["sources"][0], id="alias"))
        records = self.inventory["sources"]
        records["alias"] = records["decision"].copy()
        self.assert_stopped()  # Duplicate file identity cannot be fully audited.
        records["alias"]["sha256"] = "b" * 64
        self.assertEqual(self.assert_stopped()["issues"],
                         ["Conflicting inventory revisions for alias"])

    def test_empty_objectives_report_missing_work(self):
        self.items.clear()
        self.assertEqual(self.assert_stopped()["issues"], ["No objectives supplied"])

    def test_invalid_structure_and_identity(self):
        item = self.items[0]
        for target, key, value in (
                (self.request, "version", True), (self.inventory, "version", 1.0),
                (item, "priority", False), (item, "id", "a"), (item, "status", "verified"),
                (item, "inputs", {"decision": "bad"}), (item, "acceptance", []),
                (item["package"], "id", "other"), (item["package"], "objective", "other"),
                (item["package"], "acceptance", ["weaker"])):
            with self.subTest(key=key), patch.dict(target, {key: value}), self.assertRaises(ValueError):
                self.plan()

    def test_supervision_only_changes_checkpoints(self):
        graph = self.plan()["graph"]
        for mode, milestones, expected in (("human-in-the-loop", [], ["a", "b", "z"]),
                                           ("milestone", ["b"], ["b"]), ("autonomous", [], [])):
            self.request["supervision"] = dict(mode=mode, milestones=milestones)
            self.refresh()
            result = self.plan()
            self.assertEqual(result["graph"], graph)
            self.assertTrue(result["manual_dry_run"])
            policy = result["supervision"]
            self.assertEqual((policy["requested_mode"], policy["requested_checkpoints"]), (mode, expected))
            self.assertEqual((policy["effective_mode"], policy["checkpoints"]), (mode, expected))
            self.assertEqual(result["eligible"], ["a", "b", "z"])
            self.assertFalse(policy["execution_authorized"])
            self.assertEqual(policy["restrictions"][0]["label"], "unclassified")
            self.assertEqual(policy["policy_review"], [])
        del self.request["supervision"]
        policy = self.assert_stopped()["supervision"]
        self.assertIsNone(policy["requested_mode"])
        self.assertEqual(policy["effective_mode"], "human-in-the-loop")
        self.assertEqual(policy["checkpoints"], ["a", "b", "z"])

    def prepare(self):
        with patch("subprocess.Popen", side_effect=AssertionError("dispatch")):
            result = roadmap.prepare(self.request, self.inventory, self.audit, root=self.root)
        planning = result["planning"]
        self.assertFalse(planning["execution_authorized"])
        self.assertTrue(result["manual_dry_run"])
        # The batch is additive. The manual preview is exactly plan().
        self.assertEqual({k: v for k, v in result.items() if k != "planning"}, self.plan())
        return planning, [row["objective"] for row in planning["batch"]]

    def supervise(self, mode, *milestones):
        self.request["supervision"] = dict(mode=mode, milestones=list(milestones))
        self.refresh()

    def test_batch_order_and_checkpoints(self):
        import fleet
        for mode, milestones, expected, action, targets, reason, stopped in (
                ("human-in-the-loop", [], [], "checkpoint", ["a"], "checkpoint", "a"),
                ("milestone", ["a"], [], "checkpoint", ["a"], "checkpoint", "a"),
                ("milestone", ["b"], ["a"], "ready_dry_plans", ["a"], "checkpoint", "b"),
                ("milestone", ["z"], ["a", "b"], "ready_dry_plans", ["a", "b"], "checkpoint", "z"),
                ("autonomous", [], ["a", "b", "z"], "ready_dry_plans", ["a", "b", "z"],
                 "all_planned", None)):
            with self.subTest(mode=mode, milestones=milestones):
                self.supervise(mode, *milestones)
                before = deepcopy(self.request)
                planning, batch = self.prepare()
                self.assertEqual(self.prepare(), (planning, batch))
                self.assertEqual(self.request, before)
                self.assertEqual(batch, expected)
                for row in planning["batch"]:
                    self.assertEqual(row["graph"], fleet.normalize(row["graph"]))
                    self.assertEqual(row["graph"]["id"], row["objective"])
                self.assertEqual((planning["next_action"]["kind"], planning["next_action"]["objectives"]),
                                 (action, targets))
                self.assertEqual(planning["stop"], {"reason": reason, "objective": stopped})

    def test_batch_leaves_out_blocked_work(self):
        self.supervise("autonomous")
        self.items.append(objective("child", 9, ["a"]))
        self.items.append(objective("claimed", 9, status="reported"))
        self.items[1]["inputs"] = {"decision": SHA, "missing": SHA}
        planning, batch = self.prepare()
        self.assertEqual(batch, ["a", "z"])
        self.assertEqual(planning["stop"], {"reason": "blocked", "objective": None})
        self.supervise("milestone", "child")  # A blocked milestone releases nothing.
        self.assertEqual(self.prepare(), (planning, batch))
        (self.root / "choice.md").write_bytes(b"Changed")
        self.refresh()
        planning, batch = self.prepare()
        self.assertEqual(batch, [])
        self.assertEqual(planning["next_action"]["kind"], "blocked")

    def test_batch_stops_at_invalid_later_package(self):
        self.supervise("autonomous")
        self.items[0]["package"]["units"][0]["check_argv"] = []
        planning, batch = self.prepare()
        self.assertEqual(batch, ["a", "b"])
        self.assertEqual(planning["stop"], {"reason": "invalid_package", "objective": "z"})

    def test_no_batch_on_audit_gap_or_missing_mode(self):
        self.supervise("autonomous")
        self.audit = dict(self.audit, complete=False)
        for missing in (False, True):
            if missing:
                self.refresh()
                del self.request["supervision"]
            with self.subTest(missing=missing), patch.object(
                    roadmap, "_compile", side_effect=AssertionError("compiled")):
                planning, batch = self.prepare()
                self.assertEqual(batch, [])
                self.assertEqual(planning["next_action"]["kind"], "blocked")
                self.assertEqual(planning["stop"]["reason"], "blocked")

    def test_mandatory_audit_before_compilation(self):
        with self.assertRaises(TypeError):
            roadmap.plan(self.request, self.inventory, root=self.root)
        valid = self.audit
        with patch.object(roadmap, "_compile", side_effect=AssertionError("compiled")):
            for bad in (None, {}, dict(valid, mode="autonomous"), dict(valid, segments={}),
                        dict(valid, complete=False), dict(valid, execution_authorized=True)):
                self.audit = bad
                self.assert_stopped()
            self.audit = valid
            (self.root / "CLAUDE.md").write_text("Rules")
            self.assert_stopped()
            self.request["sources"].append(dict(id="rules", kind="workflow", path="CLAUDE.md"))
            self.assert_stopped()
            self.refresh()
            (self.root / "CLAUDE.md").write_text("Other rules")
            self.assert_stopped()
            (self.root / "CLAUDE.md").unlink()
            self.refresh()
            self.assert_stopped()

    def test_code_at_signs_and_instruction_imports(self):
        for path, kind, text, eligible in [
                ("test_demo.py", "test", '@patch("demo")', True),
                ("package.json", "source", '{"dependencies":{"@types/node":"^20"}}', True),
                ("config.toml", "source", 'team = "@example"', True),
                ("policy.md", "source", "**@./private.md**", False),
                ("rules", "test", "@./p", False),
                ("rules.py", "workflow", "@./p", False)]:
            with self.subTest(path=path):
                self.request["sources"] = [dict(id="decision", kind=kind, path=path)]
                (self.root / path).write_text(text)
                self.refresh()
                for item in self.items:
                    item["inputs"]["decision"] = self.inventory["sources"]["decision"]["sha256"]
                if eligible:
                    self.assertEqual(self.plan()["selected"], "a")
                else:
                    self.audit.update(complete=True, issues=[])
                    self.assert_stopped()

    def test_review_groups_keep_every_location_without_repeating_the_prompt(self):
        self.request["sources"].append(dict(id="rules", kind="workflow", path="AGENTS.md"))
        (self.root / "AGENTS.md").write_text("Ask before each task.\nAsk before each task.\n")
        self.supervise("autonomous")
        planning, batch = self.prepare()
        self.assertFalse(batch)
        self.assertEqual(planning["next_action"]["kind"], "policy_review")
        self.assertEqual(planning["review_groups"], [
            dict(label="conflicts", category="engineering", lines_by_source={"rules": [1, 2]})])

    def test_manual_only_even_with_complete_coverage(self):
        self.request["supervision"]["mode"] = "autonomous"
        self.request["sources"].append(dict(id="rules", kind="workflow", path="CLAUDE.md"))
        for line, label, held in (("Ask before each task.", "conflicts", True),
                                  ("Check with Tony before each task.", "unresolved", True),
                                  ("Payments", "protected", False),
                                  ("Don’t commit code", "unclassified", False)):
            with self.subTest(line=line):
                (self.root / "CLAUDE.md").write_text(line)
                self.refresh()
                result = self.plan()
                self.assertTrue(result["graph"])
                policy = result["supervision"]
                self.assertFalse(policy["execution_authorized"])
                found = [r for r in policy["restrictions"] if r["source"] == "rules"]
                self.assertEqual([(r["line"], r["label"]) for r in found], [(1, label)])
                self.assertEqual(policy["policy_review"], found if held else [])
                planning, batch = self.prepare()
                self.assertEqual(batch, [] if held else ["a", "b", "z"])
                self.assertEqual(planning["next_action"]["kind"],
                                 "policy_review" if held else "ready_dry_plans")
                self.assertEqual(planning["stop"]["reason"],
                                 "policy_review" if held else "all_planned")
        (self.root / "CLAUDE.md").write_text("**@./policy.md**")
        self.refresh()
        self.audit.update(complete=True, issues=[])
        self.assert_stopped()

    def test_supervision_rejects_invalid_choices(self):
        for mode, milestones in (("auto", []), ("milestone", []), ("milestone", ["a", "a"]),
                                 ("autonomous", ["unknown"]), ("human-in-the-loop", "a"),
                                 ("autonomous", ["a"]), ("human-in-the-loop", ["a"])):
            self.request["supervision"] = dict(mode=mode, milestones=milestones)
            with self.subTest(mode=mode, milestones=milestones), self.assertRaises(ValueError):
                self.plan()

    def test_nested_package_options_checked_before_selection(self):
        for status in ("pending", "blocked", "reported"):
            item = self.items[0] = objective("z", status=status)
            package = item["package"]
            unit = package["units"][0]
            integration = {k: v for k, v in unit.items() if k != "id"}
            package["integration"] = integration
            for field in ("limits", "routing", "resources"):
                for key in ("grant", "approval", "privileges"):
                    with self.subTest(status=status, field=field, key=key), patch.dict(
                            package, {field: {key: 1}}), self.assertRaises(ValueError):
                        self.plan()
            for field, value in dict(version=2.0, mode={}, workflow=[], threat=True,
                                     assembly=1, agents=[{"grant": True}], max_rounds=True,
                                     base_ref=None, limits={"total": True},
                                     routing={"thor": {"grant": True}}).items():
                with self.subTest(status=status, field=field), patch.dict(
                        package, {field: value}), self.assertRaises(ValueError):
                    self.plan()
            for target in (unit, integration):
                for field, value in dict(check_resources={"grant": 1}, timeout=True,
                                         repair_on_failure=1, equipment=[{"approval": True}],
                                         check_argv=[{"privileges": True}]).items():
                    with self.subTest(status=status, field=field), patch.dict(
                            target, {field: value}), self.assertRaises(ValueError):
                        self.plan()

    def test_unknown_authority_rejected_even_on_unselected_packages(self):
        item = self.items[0]
        for target in (self.request, self.request["supervision"], self.inventory,
                       self.request["sources"][0], item, item["package"], item["package"]["units"][0]):
            for key in ("grant", "approval", "privileges", "execution_authorized"):
                with self.subTest(key=key), patch.dict(target, {key: True}), self.assertRaises(ValueError):
                    self.plan()


if __name__ == "__main__":
    unittest.main()
