"""Real Git and Fleet scheduling. Provider transport and operator terminal are doubles."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, mock_open, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import project_loop as ac
finally:
    sys.path.pop(0)

f = ac.fleet
BACKLOG = [dict(id="cache-notes", brief="Summarize cache tradeoffs.", requires=[]),
           dict(id="cache-plan", brief="Outline a measurement plan.", requires=["cache-notes"])]


class ProjectLoop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        user = self.tmp / "user"
        user.mkdir()
        env = patch.dict(os.environ, HOME=str(user))
        env.start()
        self.addCleanup(env.stop)
        for name in list(os.environ):
            if name.startswith("GIT_"):
                del os.environ[name]
        ac.isolate()
        self.identity = self.double("identity", return_value={"codex": "fixture", "claude": "fixture"})
        self.build = self.double("build", side_effect=lambda brief, context: f"Note on: {brief}")
        self.review = self.double("review", return_value=True)
        self.source("sample", {"AGENTS.md": "Ask the owner before publishing.\n"})

    def source(self, name, files):
        self.root = self.tmp / name
        self.root.mkdir()
        ac.git(self.root, "init", "-q", "--template=", "-b", "main")
        for path, text in files.items():
            (self.root / path).parent.mkdir(exist_ok=True)
            (self.root / path).write_text(text)
        self.commit("Start")

    def double(self, name, **options):
        patcher = patch.object(ac.note_provider, name, Mock(**options), create=True)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def commit(self, message):
        ac.git(self.root, "add", "-A")
        ac.git(self.root, "commit", "-qm", message)
        return ac.git(self.root, "rev-parse", "HEAD")

    def prepare(self, objectives=BACKLOG, **extra):
        path = self.tmp / "backlog.json"
        path.write_text(json.dumps(dict(version=1, objectives=objectives, **extra)))
        return ac.prepare(self.root, path)

    def grant(self, home, answer=None, tty=True):
        answer = answer or "grant " + f.digest(f.load_state(home / "proposal"))
        terminal = mock_open(read_data=answer)
        terminal.return_value.isatty.return_value = tty
        with patch.object(ac, "open", terminal, create=True):
            ac.grant(home)

    def ready(self):
        home = self.prepare()
        self.grant(home)
        return home

    def blocked(self, message, home, action="run"):
        with self.assertRaisesRegex(f.GateError, message):
            ac.manage(home, action)

    def test_two_generated_missions_from_one_decision(self):
        before = ac.git(self.root, "rev-parse", "HEAD")
        home = self.ready()
        self.assertFalse(self.build.called or self.review.called)
        self.assertFalse(list(home.glob("*.mission")))
        report = ac.manage(home, "run")
        first, second = (report["verified"][item["id"]] for item in BACKLOG)
        self.assertEqual((report["progress"], report["next"], report["accepted"]), ("2/2", None, False))
        self.assertEqual((report["reserved_calls"], self.build.call_count, self.review.call_count), (4, 2, 2))
        repo = home / "repo.git"
        self.assertEqual(ac.git(repo, "rev-parse", second + "^", first + "^").split(), [first, before])
        text = "Note on: Summarize cache tradeoffs.\n"
        self.build.assert_called_with(BACKLOG[1]["brief"], {"cache-notes": text})
        self.assertEqual(self.review.call_args_list[0].args, (BACKLOG[0]["brief"], {}, first, text))
        states = [f.load_state(home / (item["id"] + ".mission")) for item in BACKLOG]
        self.assertNotEqual(states[0]["digest"], states[1]["digest"])
        for state in states:
            graph = state["graph"]
            self.assertEqual((graph["mode"], graph["workflow"]), ("hybrid", "graph"))
            self.assertEqual(graph["routing"]["thor"], "codex")
            self.assertEqual(graph["routing"]["captain"], "claude")
            events = [e["event"] for e in state["events"]]
            self.assertIn("project-authorized", events)
            self.assertNotIn("operator-approved", events)
        with self.assertRaisesRegex(f.GateError, "restricted project supervisor"):
            f.load_verified(home / "cache-plan.mission", repo, "accept")
        # The source is untouched, the clone records no remote, and a rerun is idempotent.
        self.assertEqual(f.clean_head(self.root), before)
        self.assertEqual(ac.git(repo, "remote"), "")
        self.assertEqual(ac.manage(home, "run"), report)
        self.assertEqual(self.build.call_count, 2)
        self.assertNotIn("tradeoffs", json.dumps(report))

    def test_grant_cannot_cross_repositories(self):
        first = self.ready()
        self.source("other", {"CLAUDE.md": "Require independent review."})
        second = self.ready()
        f.save(second / "grant", f.load_state(first / "grant"))
        self.blocked("Grant mismatch", second)
        self.assertFalse(self.build.called or self.review.called)

    def test_ignored_root_policy_cannot_disappear(self):
        self.source("hidden", {"AGENTS.md": "Review.", ".gitignore": "/CLAUDE.md\n"})
        (self.root / "CLAUDE.md").write_text("Disallow external providers.")
        with self.assertRaisesRegex(f.GateError, "Untracked root"):
            self.prepare()

    def test_ignored_instructions_block_execution(self):
        self.source("mixed", {"CLAUDE.md": "Review.", ".gitignore": "*\n!CLAUDE.md\n!.gitignore\n"})
        home = self.ready()
        for name in (".claude/rules/local.md", "CLAUDE.local.md", "pkg/AGENTS.md", "docs/policy.md"):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("Do not run.")
                self.blocked("Untracked policy", home)
                path.unlink()
        self.assertFalse(self.build.called or self.review.called)

    def test_denied_authority(self):
        home = self.prepare()
        with self.assertRaises(FileNotFoundError):
            ac.manage(home, "run")
        for options in (dict(answer="grant wrong"), dict(tty=False)):
            with self.assertRaises(f.GateError):
                self.grant(home, **options)
            self.assertFalse((home / "grant").exists())
        self.assertFalse(self.build.called)

    def test_single_use_and_competing_grants(self):
        first, second = self.ready(), self.prepare()
        with self.assertRaisesRegex(f.GateError, "already used"):
            self.grant(first)
        with self.assertRaisesRegex(f.GateError, "Another grant"):
            self.grant(second)
        (first / "revoked").touch()
        self.grant(second)
        self.blocked("revoked", first)
        (first / "revoked").unlink()
        self.blocked("Grant mismatch", first)
        self.assertEqual(ac.manage(second, "run")["progress"], "2/2")

    def test_changed_inputs(self):
        home = self.ready()
        self.identity.return_value = {"codex": "other"}
        self.blocked("Changed", home)
        self.identity.return_value = {"codex": "fixture", "claude": "fixture"}
        policy = f.load_state(home / "proposal")
        policy["backlog"][0]["brief"] = "Something else."
        f.save(home / "proposal", policy)
        self.blocked("Grant mismatch", home)
        self.assertFalse(self.build.called)

    def test_active_source_change(self):
        home = self.ready()

        def mutate(*args):
            (self.root / "AGENTS.md").write_text("changed")
            return "Text"

        self.build.side_effect = mutate
        with self.assertRaises(f.GateError):
            ac.manage(home, "run")
        self.assertFalse(self.review.called)
        self.assertFalse(ac.report(home)["verified"])

    def test_stale_source(self):
        home = self.ready()
        (self.root / "new.txt").write_text("new")
        self.blocked("clean", home)
        self.commit("Move")
        self.blocked("Changed source", home)
        self.assertFalse((home / "progress").exists())

    def test_expiry_and_deadline(self):
        home = self.ready()
        with patch("time.time", return_value=f.load_state(home / "proposal")["expires"]):
            self.blocked("Expired", home)
        ac.request_pause(home)
        ac.manage(home, "run")
        self.assertFalse((home / "progress").exists())
        (home / "pause").unlink()
        self.build.side_effect = lambda *a: ac.request_pause(home) or "Text"
        ac.manage(home, "run")
        with patch("time.time", return_value=time.time() + ac.SECONDS + 1):
            self.blocked("exhausted", home, "resume")
        self.assertTrue((home / "pause").exists())
        self.assertEqual(self.build.call_count, 1)

    def test_pause_drains_then_resumes(self):
        home = self.ready()

        def build(brief, context):
            if not context:
                ac.request_pause(home)
            return "Text"
        self.build.side_effect = build
        report = ac.manage(home, "run")
        self.assertEqual((report["progress"], report["next"], report["paused"]), ("1/2", "cache-plan", True))
        self.assertEqual(ac.manage(home, "run"), report)
        note = home / "work-cache-notes" / ac.target("cache-notes")
        note.write_text("tampered")
        self.blocked("clean", home, "resume")
        self.assertTrue((home / "pause").exists())
        note.write_text("Text\n")
        self.assertEqual(ac.manage(home, "resume")["progress"], "2/2")
        self.blocked("not paused", home, "resume")

    def test_revocation_during_a_call(self):
        home = self.ready()
        self.build.side_effect = lambda *a: (home / "revoked").touch() or "Text"
        self.blocked("revoked", home)
        self.blocked("revoked", home)
        self.assertFalse((home / "work-cache-notes/docs").exists())
        self.assertFalse(self.review.called)
        self.assertTrue(ac.report(home)["revoked"])

    def test_failures_freeze_without_replay(self):
        cases = [
            (self.review, dict(return_value=False)),
            (self.review, dict(return_value="PASS")),
            (self.build, dict(side_effect=ValueError("raw provider reply"))),
            (self.build, dict(side_effect=lambda *a: "password: hunter2")),
            (self.build, dict(side_effect=lambda *a: "bell \x07")),
        ]
        for mock, options in cases:
            with self.subTest(options=options):
                original = dict(return_value=mock.return_value, side_effect=mock.side_effect)
                mock.configure_mock(**options)
                home = self.ready()
                self.blocked("Mission stopped", home)
                mock.configure_mock(**original)
                calls = self.build.call_count, self.review.call_count
                self.blocked("Mission stopped", home)
                self.assertEqual(calls, (self.build.call_count, self.review.call_count))
                self.assertFalse((home / "cache-plan.mission").exists())
                record = (home / "cache-notes.mission").read_text()
                self.assertNotIn("raw provider reply", record)
                self.assertNotIn("hunter2", record)
                (home / "revoked").touch()

    def test_crash_during_dispatch_freezes(self):
        home = self.ready()
        self.build.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ac.manage(home, "run")
        self.blocked("Mission stopped", home)
        self.assertEqual(self.build.call_count, 1)

    def test_crash_after_reservation_freezes(self):
        home = self.ready()
        with patch.object(f, "new_state", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ac.manage(home, "run")
        self.blocked("Uncertain start", home)
        self.assertEqual(ac.report(home)["reserved_calls"], 2)
        self.assertFalse(self.build.called)

    def test_lost_promotion_uses_existing_evidence(self):
        home = self.ready()
        with patch.object(ac, "result", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ac.manage(home, "run")
        self.assertEqual(ac.manage(home, "run")["progress"], "2/2")
        self.assertEqual(self.build.call_count, 2)

    def test_altered_records_and_lost_checkpoint(self):
        home = self.ready()
        ac.manage(home, "run")
        mission, progress = home / "cache-notes.mission", home / "progress"
        original = mission.read_text()
        mission.write_text(original.replace('"PASS"', '"FAIL"'))
        self.blocked("authentication", home)
        mission.write_text(original)
        ac.git(home / "repo.git", "update-ref", ac.ANCHOR, ac.report(home)["verified"]["cache-notes"])
        self.blocked("anchor", home)
        ac.git(home / "repo.git", "update-ref", ac.ANCHOR, ac.git(self.root, "rev-parse", "HEAD"))
        progress.unlink()
        self.blocked("Missing project checkpoint", home)

    def test_exclusive_locks(self):
        home = self.ready()
        for path in (Path.home() / ".avengers-fleet/host", home / "manager",
                     ac.project_record(f.load_state(home / "proposal"))):
            with f.locked(path):
                self.blocked("lock", home)

    def test_backlog_schema(self):
        good = BACKLOG[0]
        bad = [[], [good] * 2, [dict(good, id="../x")], [dict(good, id="integration")],
               [dict(good, requires=["later"])], [dict(good, brief="two\nlines")],
               [dict(good, brief="x" * (ac.BRIEF_LIMIT + 1))], [dict(good, argv=["sh"])],
               [dict(good, id=f"n{i}") for i in range(9)]]
        for objectives in bad:
            with self.subTest(objectives=objectives), self.assertRaises(f.GateError):
                ac.check_backlog(dict(version=1, objectives=objectives))
        with self.assertRaises(ValueError):
            ac.check_backlog(dict(version=1, objectives=[dict(good, brief="api_key=abc")]))
        with self.assertRaises(f.GateError):
            self.prepare(approved=True)

    def test_unrelated_projects(self):
        for name, path in (("tide-tables", "AGENTS.md"), ("bread-ledger", "CLAUDE.md")):
            with self.subTest(path=path):
                self.source(name, {path: f"Rules for {name}.\n", "main.py": "raise SystemExit(1)\n"})
                home = self.ready()
                self.assertEqual(list(f.load_state(home / "proposal")["source"]["policy"]), [path])
                self.assertEqual(ac.manage(home, "run")["progress"], "2/2")

    def test_missing_or_linked_instructions(self):
        self.source("plain", {".gitignore": "/CLAUDE.md\n", "README.md": "Text\n", "pkg/AGENTS.md": "Rules\n"})
        (self.root / "CLAUDE.md").write_text("Ignored by Git, so not tracked\n")
        with self.assertRaisesRegex(f.GateError, "tracked root AGENTS.md or CLAUDE.md"):
            self.prepare()
        (self.root / "CLAUDE.md").unlink()
        (self.root / "AGENTS.md").symlink_to("README.md")
        self.commit("Link")
        with self.assertRaisesRegex(f.GateError, "linked"):
            self.prepare()

    def test_policy_files_are_pinned_and_revalidated(self):
        name = "handbook/rules.txt"
        self.source("policies", {"CLAUDE.md": "Rules\n", name: "Ask first.\n"})
        self.assertNotIn(name, f.load_state(self.prepare() / "proposal")["source"]["policy"])
        home = self.prepare(policy_files=[name])
        source = f.load_state(home / "proposal")["source"]
        self.assertEqual((source["policy_files"], set(source["policy"])), ([name], {"CLAUDE.md", name}))
        self.grant(home)
        # Hidden from git status, so only the explicit pin can notice the change.
        ac.git(self.root, "update-index", "--assume-unchanged", name)
        (self.root / name).write_text("Never ask.\n")
        self.blocked("Changed policy file", home)
        self.assertFalse(self.build.called)
        (self.root / name).write_text("Ask first.\n")
        self.assertEqual(ac.manage(home, "run")["progress"], "2/2")

    def test_rejected_policy_files(self):
        for files in (None, "rules.txt", {}, [1], [""], ["/etc/hosts"], ["../x.md"], ["a/../b.md"], ["./x.md"],
                      ["a//b.md"], ["a/"], ["a\\b.md"], [".env"], ["x.md", "x.md"],
                      [f"p{i}.md" for i in range(ac.POLICY_LIMIT + 1)]):
            with self.subTest(files=files), self.assertRaisesRegex(f.GateError, "unique, safe"):
                self.prepare(policy_files=files)
        self.source("policies", {"CLAUDE.md": "Rules\n", "handbook/rules.txt": "Ask first.\n",
                                 "handbook/big.txt": "x" * (ac.inventory.FILE_LIMIT + 1)})
        (self.root / "handbook/link.txt").symlink_to("rules.txt")
        (self.root / "alias").symlink_to("handbook")
        self.commit("Links")
        for name, message in (("handbook/none.txt", "not tracked"), ("handbook", "not tracked"),
                              ("handbook/RULES.txt", "not tracked"), ("alias/rules.txt", "not tracked"),
                              ("handbook/link.txt", "linked"), ("handbook/big.txt", "too large")):
            with self.subTest(name=name), self.assertRaisesRegex(f.GateError, message):
                self.prepare(policy_files=[name])

    def test_unsafe_source(self):
        ac.git(self.root, "config", "filter.x.clean", "false")
        with self.assertRaisesRegex(f.GateError, "filters"):
            self.prepare()
        ac.git(self.root, "config", "--unset", "filter.x.clean")
        (self.root / "docs").symlink_to(self.tmp)
        self.commit("Link")
        with self.assertRaisesRegex(f.GateError, "Output path"):
            self.prepare()
        (self.root / "docs").unlink()
        note = self.root / ac.target("cache-plan")
        note.parent.mkdir(parents=True)
        note.write_text("existing")
        self.commit("Existing note")
        with self.assertRaisesRegex(f.GateError, "Output path"):
            self.prepare()

    def test_guard_runs_again_inside_the_provider_call(self):
        home = self.ready()
        steps = []

        def build(brief, context):
            steps.append("login")
            (home / "revoked").touch()
            ac.note_provider._guard.get()()
            steps.append("request")
            return "Text"
        self.build.side_effect = build
        self.blocked("revoked", home)
        self.assertEqual(steps, ["login"])
        self.assertFalse(self.review.called)

    def test_unsafe_homes(self):
        home = self.prepare()
        self.assertEqual(ac.open_home(home.name), home)
        self.assertEqual(ac.open_home(str(home)), home)
        for value in ("lab-" + "0" * 24, "../" + home.name, str(self.root)):
            with self.assertRaises(f.GateError):
                ac.open_home(value)
        home.chmod(0o755)
        with self.assertRaisesRegex(f.GateError, "Unsafe"):
            ac.open_home(str(home))


if __name__ == "__main__":
    unittest.main()
