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
    import animecore as ac
finally:
    sys.path.pop(0)

f = ac.fleet
BACKLOG = [dict(id="cache-notes", brief="Summarize cache tradeoffs.", requires=[]),
           dict(id="cache-plan", brief="Outline a measurement plan.", requires=["cache-notes"])]


class AnimeCore(unittest.TestCase):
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
        self.root = self.tmp / "AnimeCore"
        self.root.mkdir()
        ac.git(self.root, "init", "-q", "--template=", "-b", "main")
        (self.root / "AGENTS.md").write_text("# AnimeCore\n\nAsk the owner before publishing.\n")
        for name in ("DEVELOPMENT_POLICY.md", "PROJECT_STATE.md"):
            (self.root / name).write_text("Verified")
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
