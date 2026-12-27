"""Matched study with a terminal double in a temporary HOME. Never human evidence."""
import contextlib
import copy
import importlib.util
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools/matched-study.py"
spec = importlib.util.spec_from_file_location("matched_study", TOOL)
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)
rc, f = study.rc, study.f
PROMPT = re.compile(r"(?:approve|accept|grant) [0-9a-f]{64}")


class Terminal:
    """Stands in for /dev/tty. Answers each prompt with the line it displays, unless told otherwise."""

    def __init__(self, reply=lambda number, line: line + "\n", tty=True):
        self.reply, self.tty = reply, tty
        self.text, self.answers = "", []

    def __call__(self, path, mode="r"):
        assert path == "/dev/tty"
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def isatty(self):
        return self.tty

    def fileno(self):
        return -1

    def flush(self):
        pass

    def write(self, text):
        self.text += text

    def readline(self):
        line = PROMPT.findall(self.text)[-1]
        self.answers.append(line.split()[0])
        return self.reply(len(self.answers), line)


class MatchedStudy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith("GIT_"):
                del os.environ[key]
        rc.isolate()
        live = patch.object(f, "agent_call", side_effect=AssertionError("No live executor"))
        live.start()
        self.addCleanup(live.stop)

    def run_study(self, term):
        with patch.object(study, "open", term, create=True), \
                patch.object(rc, "open", term, create=True), \
                patch.object(study.termios, "tcflush"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                return study.run()
            finally:
                self.stderr = err.getvalue()

    def stopped(self, term, error=f.GateError):
        with self.assertRaises(error):
            self.run_study(term)
        home, = rc.storage().glob("study-*")
        self.assertFalse((home / "report").exists())
        record = f.load_state(home / "record")
        self.assertEqual(record["events"][-1]["event"], "stopped")
        self.assertIn(str(home), self.stderr)
        return record, {arm: rc.storage() / name for arm, name in record["labs"].items()}

    def test_full_sequence(self):
        term = Terminal()
        result = self.run_study(term)
        self.assertEqual(term.answers, ["approve"] * 3 + ["accept"] * 3 + ["grant"] + ["accept"] * 3)
        self.assertEqual(result["decisions"], dict(
            manual=dict(admissions=3, output_acceptances=3),
            project=dict(admissions=1, output_acceptances=3)))
        home = rc.storage() / result["study"]
        self.assertEqual(f.load_state(home / "report"), result)
        self.assertNotEqual(*result["labs"].values())
        for name in rc.NAMES:
            manual, project = (result["missions"][arm][name] for arm in study.ARMS)
            self.assertEqual(manual["tree"], project["tree"])
            self.assertEqual(manual["reviews"], ["FAIL", "PASS"] if name == "left" else ["PASS"])
            self.assertIn(manual["commit"], term.text)
            self.assertIn(project["commit"], term.text)
            for action in ("approve ", "accept "):
                self.assertIn(action + manual["digest"], term.text)
            for arm, row in (("manual", manual), ("project", project)):
                work = rc.storage() / result["labs"][arm] / name
                self.assertEqual(row["rejected"], [rc.git(work, "rev-parse", row["commit"] + "^")]
                                 if name == "left" else [])
            m = f.load_state(rc.storage() / result["labs"]["manual"] / (name + ".manual"))
            self.assertEqual(m["digest"], manual["digest"])
            self.assertEqual(m["manual_lab"]["graph"], f.state_digest(self.unmarked(m)))
            self.assertNotEqual(m["manual_lab"]["graph"], m["digest"])
            m = f.load_state(rc.storage() / result["labs"]["project"] / rc.name_file(name))
            self.assertEqual(m["stage"], "verified")
            self.assertFalse({"operator-approved", "operator-accepted"} & {e["event"] for e in m["events"]})

    @staticmethod
    def unmarked(m):
        return {k: v for k, v in m.items() if k != "manual_lab"}

    def test_marker_is_bound_to_the_digest(self):
        lab = rc.prepare()
        path = lab / "left.manual"
        m = f.new_state(lab / "repo", rc.graph(lab, "left"), path)
        inner = m["digest"]
        # The ordinary formula, spelled out: existing manual and project digests must not move.
        self.assertEqual(inner, f.digest({k: m[k] for k in (
            "graph", "base_heads", "anchor", "review_bases", "review_policy")}))
        self.assertEqual(inner, f.state_digest(dict(m, project_grant=dict(graph=inner))))
        self.assertEqual(inner, f.state_digest(f.load_state(lab / "proposal")["contracts"]["left"]))
        legacy = dict(version=1, graph=m["graph"], base_heads=m["base_heads"])
        self.assertEqual(f.state_digest(legacy), f.digest(dict(graph=m["graph"], base_heads=m["base_heads"])))
        self.assertNotEqual(f.state_digest(legacy), f.state_digest(dict(legacy, manual_lab={})))

        def marked(ticket):
            state = dict(m, manual_lab=ticket)
            return dict(state, digest=f.state_digest(state))

        good = marked(dict(graph=inner, sequence=1))
        self.assertNotEqual(good["digest"], inner)
        self.assertEqual(f.state_digest(self.unmarked(good)), inner)
        cases = {"stripped": (self.unmarked(good), "altered"),
                 "edited ticket": (dict(good, manual_lab=dict(graph=inner, sequence=2)), "altered"),
                 "inner digest kept": (dict(good, digest=inner), "altered"),
                 "mismatched ticket": (marked(dict(graph="0" * 64, sequence=1)), "ticket"),
                 "untyped ticket": (marked([inner]), "ticket")}
        for label, (state, reason) in cases.items():
            f.save(path, state)
            for command in (("status",), ("approve", state["digest"])):
                with self.subTest(label, command=command[0]):
                    done = self.cli(lab, *command)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn(reason, done.stderr)
        f.save(path, dict(self.unmarked(good), stage="approved"))
        self.assertIn("altered", self.cli(lab, "run").stderr)
        f.save(path, good)
        self.assertEqual(self.cli(lab, "status").returncode, 0)
        self.assertIn("Approval mismatch", self.cli(lab, "approve", inner).stderr)

    def test_repair_lineage_and_stage_are_exact(self):
        result = self.run_study(Terminal())

        def rows(m, suffix=""):
            return m["tasks"]["left" + suffix]

        changes = {
            "rejected build": lambda m, head: rows(m)["history"][0]["result"].update(commit=head),
            "rejected review": lambda m, head: rows(m, "-review")["history"][0]["result"].update(commit=head),
            "verdict": lambda m, head: rows(m, "-review")["history"][0]["result"].update(
                review=rows(m, "-review")["result"]["review"]),
            "repair start": lambda m, head: rows(m).update(repair_head=head),
            "attempt start": lambda m, head: rows(m)["writer_attempts"][1].update(expected_head=head),
            "repair request": lambda m, head: rows(m).update(repair={}),
            "missing history": lambda m, head: rows(m, "-review").update(history=[]),
            "stage": lambda m, head: m.update(stage="paused")}
        for arm, suffix in (("manual", ".manual"), ("project", ".mission")):
            lab = rc.storage() / result["labs"][arm]
            p, original = rc.verify_policy(lab), f.load_state(lab / ("left" + suffix))
            row = study.evidence(lab, p, "left", original, {})
            for label, change in changes.items():
                m = copy.deepcopy(original)
                change(m, row["commit"])
                with self.subTest(label, arm=arm), self.assertRaises(f.GateError):
                    study.evidence(lab, p, "left", m, {})
        # Only an accepted manual record maps to "verified". A project record never does.
        with self.assertRaises(f.GateError):
            study.evidence(lab, p, "left", dict(original, stage="accepted"), {})

    def test_acceptance_must_name_the_exact_candidate(self):
        original = study.report

        for field, value in (("commit", "0" * 40), ("digest", "0" * 64)):
            def altered(s, field=field, value=value):
                accepted = [e for e in s.record["events"] if e["event"] == "manual-acceptance"]
                accepted[0][field] = value
                f.save(s.home / "record", s.record)
                return original(s)

            with self.subTest(field), tempfile.TemporaryDirectory() as home, \
                    patch.dict(os.environ, HOME=home), patch.object(study, "report", altered):
                record, _ = self.stopped(Terminal())
                self.assertIn("Manual acceptance", record["events"][-1]["reason"])

    def test_every_kind_of_refusal_stops_before_execution(self):
        replies = {"decline": lambda n, line: "no\n", "eof": lambda n, line: "",
                   "unterminated": lambda n, line: line,
                   "mismatch": lambda n, line: "approve " + "0" * 64 + "\n",
                   "wrong action": lambda n, line: line.replace("approve", "accept") + "\n"}
        for label, reply in replies.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as home, \
                    patch.dict(os.environ, HOME=home), \
                    patch.object(f, "schedule", side_effect=AssertionError("Executed")):
                _, labs = self.stopped(Terminal(reply))
                m = f.load_state(labs["manual"] / "left.manual")
                self.assertEqual((m["stage"], m["events"]), ("proposed", []))
                self.assertFalse((labs["manual"] / "right.manual").exists())
                self.assertFalse((labs["project"] / "grant").exists())

    def test_non_terminal_stops_before_labs(self):
        record, labs = self.stopped(Terminal(tty=False))
        self.assertEqual((record["labs"], labs), ({}, {}))

    def test_refused_output_is_not_accepted(self):
        _, labs = self.stopped(Terminal(lambda n, line: "no\n" if n == 4 else line + "\n"))
        for name in rc.NAMES:
            self.assertEqual(f.load_state(labs["manual"] / (name + ".manual"))["stage"], "verified")
        self.assertFalse((labs["project"] / "grant").exists())

    def test_refused_grant_and_project_output(self):
        for number in (7, 9):
            with self.subTest(number), tempfile.TemporaryDirectory() as home, \
                    patch.dict(os.environ, HOME=home):
                record, labs = self.stopped(
                    Terminal(lambda n, line: "no\n" if n == number else line + "\n"))
                self.assertEqual((labs["project"] / "grant").exists(), number == 9)
                self.assertEqual((labs["project"] / "progress").exists(), number == 9)
                names = [e["event"] for e in record["events"]]
                self.assertEqual(names.count("project-acceptance"), int(number == 9))

    def test_drift_during_decision(self):
        def lab():
            home, = rc.storage().glob("study-*")
            return rc.storage() / f.load_state(home / "record")["labs"]["manual"]

        changes = {"dirty": (1, lambda: (lab() / "left/answer.txt").write_text("4\n")),
                   "revoked": (1, lambda: (lab() / "revoked").touch()),
                   "output": (4, lambda: (lab() / "join/answer.txt").write_text("14\n"))}
        for label, (number, change) in changes.items():
            def reply(n, line, number=number, change=change):
                if n == number:
                    change()
                return line + "\n"

            with self.subTest(label), tempfile.TemporaryDirectory() as home, \
                    patch.dict(os.environ, HOME=home):
                _, labs = self.stopped(Terminal(reply))
                m = f.load_state(labs["manual"] / "left.manual")
                self.assertEqual(m["stage"], "proposed" if number == 1 else "verified")

    def cli(self, lab, *command):
        return subprocess.run([sys.executable, "-E", "-s", "-B", f.__file__, "--repo", str(lab / "repo"),
                               "--state", str(lab / "left.manual"), *command],
                              capture_output=True, text=True, timeout=60)

    def test_interrupted_record_never_reaches_default_executor(self):
        def interrupted(*_):
            def run(*_):
                raise KeyboardInterrupt
            return run

        with patch.object(rc, "adapter", interrupted):
            _, labs = self.stopped(Terminal(), KeyboardInterrupt)
        path = labs["manual"] / "left.manual"
        before = path.read_bytes()
        self.assertEqual(f.load_state(path)["stage"], "running")
        for command in ("run", "recover"):
            done = self.cli(labs["manual"], command)
            self.assertEqual(done.returncode, 1)
            self.assertIn("Manual lab", done.stderr)
        self.assertEqual(path.read_bytes(), before)

    def test_approved_record_refuses_default_executor(self):
        lab = rc.prepare()
        path = lab / "left.manual"
        m = f.new_state(lab / "repo", rc.graph(lab, "left"), path)
        m.update(manual_lab={}, stage="approved")  # unit fixture, not an operator event
        f.save(path, m)
        with self.assertRaisesRegex(f.GateError, "fixed fixture"):
            f.schedule(m, path)
        self.assertEqual(self.cli(lab, "run").returncode, 1)
        self.assertEqual(f.load_state(path)["stage"], "approved")

    def test_unmatched_labs(self):
        original = rc.prepare
        with patch.object(rc, "prepare", side_effect=[original(seconds=600), original(seconds=599)]):
            self.stopped(Terminal())

    def test_preflight_has_no_decisions_or_missions(self):
        env = dict(HOME=os.environ["HOME"], PATH=os.environ["PATH"])
        done = subprocess.run([sys.executable, "-I", "-B", TOOL, "--preflight"], env=env, cwd="/",
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        labs = list(rc.storage().glob("lab-*"))
        self.assertEqual(len(labs), 2)
        for lab in labs:
            self.assertFalse((lab / "grant").exists() or list(lab.glob("*.m*")))
        for args in ([], ["--preflight", "run"]):
            done = subprocess.run([sys.executable, "-I", "-B", TOOL, *args], env=env, cwd="/",
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
