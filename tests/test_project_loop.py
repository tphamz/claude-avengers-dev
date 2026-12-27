"""Real Git and Fleet scheduling. Provider transport and operator terminal are doubles."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, call, mock_open, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import project_loop as ac
finally:
    sys.path.pop(0)

f = ac.fleet
# A supervisor in its own process, with a real but harmless client.
SUPERVISOR = """
import signal, sys, tempfile
from pathlib import Path
scripts, home, pid = sys.argv[1:]
sys.path.insert(0, scripts)
import project_loop as loop
loop.isolate()
signal.signal(signal.SIGHUP, signal.SIG_DFL)
tempfile.tempdir = str(Path(pid).parent)
client = f"import os, time; open({pid!r}, 'w').write(str(os.getpid()) + '.'); time.sleep(30)"
loop.note_provider.identity = lambda: {"codex": "fixture", "claude": "fixture"}
loop.note_provider.build = lambda *a: loop.note_provider.launch(sys.executable, ["-c", client], {}, "", 30)[1]
loop.manage(Path(home), "run", watchdog=True)
"""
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
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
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
        for name in (".claude/rules/local.md", "CLAUDE.local.md", "pkg/AGENTS.md", "docs/policy.md",
                     "AGENTS.override.md", "pkg/AGENTS.override.md"):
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

    def test_pause_during_resume_is_not_lost(self):
        home = self.ready()
        ac.request_pause(home)

        def identity():
            self.identity.side_effect = None
            ac.request_pause(home)
            return self.identity.return_value
        self.identity.side_effect = identity
        report = ac.manage(home, "resume")
        self.assertEqual((report["progress"], report["paused"]), ("0/2", True))
        self.assertFalse(self.build.called)

    def test_expired_grant_does_not_block_a_new_one(self):
        first = self.ready()
        with patch("time.time", return_value=f.load_state(first / "proposal")["expires"]):
            second = self.ready()
        self.assertTrue((second / "grant").exists())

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

    def test_source_git_directory_is_never_written(self):
        def snapshot():
            files = [p for p in (self.root / ".git").rglob("*") if p.is_file()]
            return {str(p): (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ino) for p in files}
        os.utime(self.root / "AGENTS.md", (1, 1))  # a stale index, which git status would refresh
        before = snapshot()
        home = self.ready()
        self.assertEqual(snapshot(), before)
        self.assertEqual(ac.manage(home, "run")["progress"], "2/2")
        self.assertEqual(snapshot(), before)

    def test_submodules_are_refused_before_their_commands_run(self):
        sub, marker = self.root / "sub", self.tmp / "ran"
        sub.mkdir()
        ac.git(sub, "init", "-q", "--template=", "-b", "main")
        (sub / "file.txt").write_text("Text\n")
        ac.git(sub, "add", "-A")
        ac.git(sub, "commit", "-qm", "Start")
        ac.git(self.root, "add", "--no-warn-embedded-repo", "sub")
        self.commit("Submodule")
        (sub / ".git/info").mkdir(exist_ok=True)
        (sub / ".git/info/attributes").write_text("* filter=x\n")
        ac.git(sub, "config", "filter.x.clean", f"touch '{marker}'; cat")
        os.utime(sub / "file.txt", (1, 1))

        def refused():
            with self.assertRaisesRegex(f.GateError, "Submodules are not supported"):
                self.prepare()
        with self.subTest("committed"):
            refused()
            self.assertFalse(marker.exists())
        with self.subTest("only in HEAD"):
            ac.git(self.root, "rm", "-q", "--cached", "sub")
            refused()
        with self.subTest("only in the index"):
            self.source("staged", {"AGENTS.md": "Rules\n"})
            ac.git(self.root, "update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
            refused()

    def test_source_head_moving_during_inspection(self):
        clean_head = f.clean_head

        def move(root):
            ac.git(root, "commit", "-q", "--allow-empty", "-m", "Move")
            return clean_head(root)
        with patch.object(f, "clean_head", move), self.assertRaisesRegex(f.GateError, "^Changed source$"):
            ac.inspect(self.root)

    def test_linked_claude_folder(self):
        rules = self.tmp / "rules"
        rules.mkdir()
        cases = (("tracked", ".claude", ""), ("ignored", ".claude", ".claude\n"),
                 ("nested", "pkg/.Claude", "pkg/\n"), ("untracked", ".claude", None))
        for case, name, ignore in cases:
            with self.subTest(case):
                self.source(case, {"AGENTS.md": "Rules\n", ".gitignore": ignore or ""})
                (self.root / name).parent.mkdir(exist_ok=True)
                (self.root / name).symlink_to(rules)
                if case == "tracked":
                    self.commit("Link")
                with self.assertRaisesRegex(f.GateError, "linked .claude folder"):
                    ac.inspect(self.root)
        self.source("real", {"AGENTS.md": "Rules\n", ".claude/rules/a.md": "Ask first.\n"})
        self.assertEqual(set(ac.inspect(self.root)["policy"]), {"AGENTS.md", ".claude/rules/a.md"})

    def test_changed_clone(self):
        home = self.ready()
        repo = home / "repo.git"
        hooks, alternates, config = repo / "hooks", repo / "objects/info/alternates", repo / "config"
        with self.subTest("hooks"):
            hooks.mkdir()
            self.blocked("shared objects, partial history or hooks", home)
            hooks.rmdir()
        with self.subTest("alternates"):
            alternates.parent.mkdir(exist_ok=True)
            alternates.write_text(f"{self.root}/.git/objects\n")
            self.blocked("shared objects, partial history or hooks", home)
            alternates.unlink()
        with self.subTest("config"):
            original = config.read_text()
            config.write_text(original + "# harmless to Git\n")
            self.blocked("Changed source, policy, clone", home)
            config.write_text(original)
        self.assertFalse(self.build.called)
        self.assertEqual(ac.manage(home, "run")["progress"], "2/2")

    def test_redirected_worktree(self):
        home = self.ready()
        self.build.side_effect = lambda *a: ac.request_pause(home) or "Text"
        ac.manage(home, "run")
        self.build.side_effect = lambda *a: "Text"
        admin = home / "repo.git/worktrees/work-cache-notes"
        # Both edits still resolve to the same place, so Git itself notices nothing.
        for link, text in ((home / "work-cache-notes/.git", f"gitdir: {admin}/.\n"),
                           (admin / "commondir", f"{home}/repo.git\n")):
            with self.subTest(link=link.name):
                original = link.read_text()
                link.write_text(text)
                self.blocked("Redirected worktree", home, "resume")
                link.write_text(original)
        self.assertEqual(ac.manage(home, "resume")["progress"], "2/2")

    def test_candidate_must_be_one_added_regular_file(self):
        home = self.ready()
        commit = ac.manage(home, "run")["verified"]["cache-notes"]
        work, start = home / "work-cache-notes", ac.git(self.root, "rev-parse", "HEAD")
        note = work / ac.target("cache-notes")
        expected = ac.sha256(note.read_bytes())

        def check():
            return ac.candidate(home, "cache-notes", start, ac.git(work, "rev-parse", "HEAD"), expected)

        def amend():
            ac.git(work, "add", "-A")
            ac.git(work, "commit", "-q", "--amend", "--no-edit")
        cases = (("Wrong parent", lambda: ac.git(work, "commit", "-q", "--allow-empty", "-m", "Extra")),
                 ("Change outside the approved file", lambda: (work / "extra.txt").write_text("x") and amend()),
                 ("Not a regular file", lambda: note.chmod(0o755) or amend()),
                 ("Changed note bytes", lambda: note.write_text("Other text.\n") and amend()),
                 # Hidden from git status, so only the comparison with the file can notice it.
                 ("Changed note bytes", lambda: ac.git(work, "update-index", "--assume-unchanged",
                                                       ac.target("cache-notes")) or note.write_text("Other text.\n")))
        for message, change in cases:
            with self.subTest(message=message):
                self.assertEqual(check(), note.read_text())
                change()
                with self.assertRaisesRegex(f.GateError, message):
                    check()
                ac.git(work, "reset", "-q", "--hard", commit)

    def test_watchdog_ends_a_hung_supervisor(self):
        # A separate process, because the watchdog exits without cleanup.
        code = (f"import sys, time; sys.path.insert(0, {str(SCRIPTS)!r}); import project_loop; "
                "project_loop.note_provider.stop_active = lambda final: print('clients stopped', flush=True); "
                "project_loop.start_watchdog(0.1); time.sleep(10)")
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code], timeout=60, stdout=subprocess.PIPE, text=True)
        self.assertEqual((done.returncode, done.stdout), (124, "clients stopped\n"))

    def test_termination_stops_the_client_and_freezes(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                home, pid_file = self.ready(), self.tmp / number.name
                supervisor = subprocess.Popen([sys.executable, "-I", "-B", "-c", SUPERVISOR, str(SCRIPTS),
                                               str(home), str(pid_file)])
                self.addCleanup(supervisor.wait)
                self.addCleanup(supervisor.kill)
                while supervisor.poll() is None and not (pid_file.exists() and pid_file.read_text().endswith(".")):
                    time.sleep(0.02)
                client = int(pid_file.read_text()[:-1])
                self.addCleanup(self.kill, client)
                supervisor.send_signal(number)
                self.assertEqual(supervisor.wait(timeout=10), 128 + number)
                self.assertTrue(self.gone(client), "The client survived")
                self.blocked("Mission stopped", home)
                self.assertEqual(ac.report(home)["reserved_calls"], 2)
                self.assertFalse(self.build.called)
                (home / "revoked").touch()

    def kill(self, pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)

    def gone(self, pid):
        for _ in range(100):
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], stdout=subprocess.PIPE, text=True).stdout
            if not state.strip() or state.strip().startswith("Z"):  # a container may not reap the orphan
                return True
            time.sleep(0.02)
        return False

    def test_abort_while_a_client_is_starting(self):
        """The process exists, but its registration is held back until the supervisor has gone."""
        code = """
import sys, tempfile, threading, time
sys.path.insert(0, sys.argv[1])
import project_loop as loop
tempfile.tempdir = sys.argv[2]
popen, started = loop.note_provider.subprocess.Popen, threading.Event()
def held(*args, **options):
    print(popen(*args, **options).pid, flush=True)
    started.set()
    time.sleep(60)
loop.note_provider.subprocess.Popen = held
client = "import time; open('" + sys.argv[2] + "/marker', 'w'); time.sleep(20)"
threading.Thread(target=loop.note_provider.launch, args=(sys.executable, ["-c", client], {}, "", 30), daemon=True).start()
started.wait(10)
loop.abort(124)
"""
        supervisor = subprocess.Popen([sys.executable, "-I", "-B", "-c", code, str(SCRIPTS), str(self.tmp)],
                                      stdout=subprocess.PIPE, text=True)
        self.addCleanup(supervisor.stdout.close)
        self.addCleanup(supervisor.wait)
        self.addCleanup(supervisor.kill)
        client = int(supervisor.stdout.readline())
        self.addCleanup(self.kill, client)
        self.assertEqual(supervisor.wait(timeout=3), 124)  # at once, without waiting for the client
        self.assertTrue(self.gone(client), "The client survived")
        self.assertFalse((self.tmp / "marker").exists())

    def test_nohup_stays_in_force(self):
        code = (f"import os, signal, sys; sys.path.insert(0, {str(SCRIPTS)!r}); import project_loop; "
                "signal.signal(signal.SIGHUP, signal.SIG_IGN); project_loop.start_watchdog(60); "
                "os.kill(os.getpid(), signal.SIGHUP)")
        self.assertEqual(subprocess.run([sys.executable, "-I", "-B", "-c", code], timeout=60).returncode, 0)

    def test_commands_drop_the_inherited_environment(self):
        home, seen = self.prepare(), []

        def record(*args, **options):
            seen.append((os.environ.get("GIT_SSH_COMMAND"), os.environ.get("GIT_OPTIONAL_LOCKS")))
            return home
        for action, function in (("prepare", "prepare"), ("grant", "grant"), ("run", "manage"), ("resume", "manage")):
            values = [str(self.root), "backlog.json"] if action == "prepare" else [home.name]
            os.environ.update(GIT_SSH_COMMAND="inherited", GIT_OPTIONAL_LOCKS="1")
            with self.subTest(action=action), patch.object(ac, function, record), \
                    patch.object(sys, "argv", ["project_loop.py", action, *values]), \
                    contextlib.redirect_stdout(io.StringIO()):
                ac.main()
                self.assertEqual(seen.pop(), (None, "0"))

    def test_proposal_is_verified_again_after_the_answer(self):
        home = self.prepare()
        proposal = f.load_state(home / "proposal")
        terminal = mock_open()
        terminal.return_value.isatty.return_value = True

        # The second case is still a valid proposal, but not the one on the operator's screen.
        other = dict(proposal, expires=proposal["expires"] - 60)
        for message, change in (("Worktree must be clean", lambda: (self.root / "new.txt").write_text("new")),
                                ("Changed proposal", lambda: f.save(home / "proposal", other))):
            def answer():
                change()
                return "grant " + f.digest(proposal)
            terminal.return_value.readline.side_effect = answer
            with self.subTest(message), patch.object(ac, "open", terminal, create=True), \
                    self.assertRaisesRegex(f.GateError, message):
                ac.grant(home)
            self.assertFalse((home / "grant").exists())
            ac.git(self.root, "clean", "-qf")

    def test_changed_tools(self):
        modules = (ac, ac.audit_check, ac.inventory, ac.note_provider, ac.project, ac.supervision, f)
        copies = []
        for module in modules:
            copies.append(self.tmp / Path(module.__file__).name)
            copies[-1].write_bytes(Path(module.__file__).read_bytes())
            patcher = patch.object(module, "__file__", str(copies[-1]))
            patcher.start()
            self.addCleanup(patcher.stop)
        home = self.prepare()
        ac.verify(home)
        for path in copies:
            with self.subTest(tool=path.name):
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaisesRegex(f.GateError, "provider or tools"):
                    ac.verify(home)
                path.write_bytes(original)

    def test_time_caps(self):
        home = self.prepare()
        p = f.load_state(home / "proposal")
        self.assertEqual(p["seconds"], 3600)
        self.assertAlmostEqual(p["expires"], time.time() + 86400, delta=60)
        for expires, seconds in ((p["expires"], 3601), (p["expires"], 0), (p["expires"] + 120, 3600)):
            with self.subTest(expires=expires, seconds=seconds), \
                    self.assertRaisesRegex(f.GateError, "Invalid limits"):
                ac.contract(home, p["source"], p["backlog"], expires, seconds)

    def test_unsafe_source_settings(self):
        for key, value in (("filter.x.clean", "cat"), ("filter.x.smudge", "cat"), ("filter.x.process", "cat"),
                           ("remote.origin.promisor", "true"), ("extensions.partialClone", "origin"),
                           ("core.worktree", str(self.root))):
            with self.subTest(key=key):
                ac.git(self.root, "config", key, value)
                with self.assertRaisesRegex(f.GateError, "filters, a lazy remote or a redirected worktree"):
                    ac.inspect(self.root)
                ac.git(self.root, "config", "--unset", key)
        ac.inspect(self.root)

    def test_run_and_resume_commands_use_the_watchdog(self):
        home = self.prepare()
        for action in ("run", "resume"):
            with self.subTest(action=action), patch.object(ac, "manage") as manage, \
                    patch.object(sys, "argv", ["project_loop.py", action, home.name]), \
                    contextlib.redirect_stdout(io.StringIO()):
                ac.main()
                self.assertEqual(manage.call_args_list, [call(home, action, watchdog=True)])

    def test_ctrl_c_requests_a_pause(self):
        home = self.ready()
        # Without the loop's own handler the signal reaches this mock, not the test runner.
        unhandled = Mock()
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, unhandled))
        self.build.side_effect = lambda *a: os.kill(os.getpid(), signal.SIGINT) or "Text"
        with patch.object(ac, "start_watchdog") as watchdog:
            report = ac.manage(home, "run", watchdog=True)
        self.assertEqual((report["progress"], report["paused"]), ("1/2", True))
        self.assertFalse(unhandled.called)
        (seconds,), _ = watchdog.call_args
        self.assertTrue(0 < seconds <= ac.SECONDS)

    def test_pause_and_revoke_commands(self):
        home = self.ready()

        def command(action):
            out = io.StringIO()
            with patch.object(sys, "argv", ["project_loop.py", action, home.name]), contextlib.redirect_stdout(out):
                ac.main()
            return json.loads(out.getvalue())
        self.assertTrue(command("pause")["paused"])
        self.assertEqual(ac.manage(home, "run")["progress"], "0/2")
        self.assertTrue(command("revoke")["revoked"])
        self.blocked("Expired or revoked", home)
        self.assertFalse(self.build.called)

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
