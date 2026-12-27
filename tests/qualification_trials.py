"""Opt-in local benchmark tests. Run python3 -I -B tests/qualification_trials.py.

Only disposable test doubles. No manual approval, provider or product decision.
"""
import hashlib
import json
import platform
import subprocess
from pathlib import Path
import statistics
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_controlled as lab

rc = lab.rc
fleet = lab.f
MODES = ("serial", "paused_project", "project")


def serial(home, base):
    """Single sequential driver, same local builder, reviewer and check."""
    rows, commits = {}, {}
    for name in rc.NAMES:
        graph = rc.graph(home, name)
        deps = dict(commits) if name == "join" else {}
        execute = rc.adapter(home, name, lambda: None, deps)
        context = dict(chain_base=base, expected_head=base)
        tasks = graph["tasks"]
        attempts = []
        for attempt in range(graph["max_rounds"]):
            build = execute(graph, tasks[0], context, None)
            context["expected_head"] = build["commit"]
            review = execute(graph, tasks[1], context, None)
            attempts.append(review["review"]["verdict"])
            if attempts[-1] == "PASS":
                break
            context["repair"] = review
        if attempts[-1] != "PASS":
            raise AssertionError("Review failed")
        check = execute(graph, tasks[2], context, None)
        if not check["passed"] or check["commit"] != review["commit"]:
            raise AssertionError("Check failed")
        commits[name] = build["commit"]
        rows[name] = attempts
    return rows, commits, 1


def managed(case, mode):
    home = case.home
    case.authorize()  # existing unit-test terminal double, temporary HOME only
    original = rc.verify_result

    def boundary(*args):
        head = original(*args)
        if mode == "paused_project" and args[1] != "join":
            (home / "pause").touch()
        return head

    with patch.object(rc, "verify_result", boundary):
        result = rc.manage(home, "run")
        starts = 1
        while result["paused"] and starts < 3:
            starts += 1
            result = rc.manage(home, "resume")
    rows = {}
    for name in rc.NAMES:
        state = fleet.load_state(home / rc.name_file(name))
        entry = state["tasks"][name + "-review"]
        rows[name] = [r["result"]["review"]["verdict"] for r in entry["history"] + [entry]]
    return rows, result["progress"]["verified"], starts


class Trials(unittest.TestCase):
    def identity(self):
        root = Path(__file__).resolve().parents[1]

        def git(*args):
            return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

        self.assertFalse(git("status", "--porcelain", "--untracked-files=all"),
                         "Run benchmark from a clean checkout")
        commit = git("rev-parse", "HEAD")
        path = Path(__file__).resolve()
        self.assertEqual(path.read_bytes(), subprocess.check_output(
            ["git", "-C", root, "show", commit + ":tests/qualification_trials.py"]))
        return dict(commit=commit, harness_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    os=platform.system(), os_version=platform.release(),
                    architecture=platform.machine(), python=platform.python_version())

    def sample(self, mode):
        case = lab.Laboratory()
        try:
            case.setUp()
            home = case.home
            base = fleet.load_state(case.proposal)["base"]
            git_version = rc.git(home / "repo", "--version")
            tree = rc.git(home / "repo", "rev-parse", base + "^{tree}")
            start = time.monotonic()
            reviews, heads, starts = (serial(home, base) if mode == "serial" else managed(case, mode))
            elapsed = time.monotonic() - start
            self.assertEqual(reviews, {"left": ["FAIL", "PASS"], "right": ["PASS"], "join": ["PASS"]})
            self.assertEqual(set(heads), set(rc.NAMES))
            self.assertEqual(starts, 3 if mode == "paused_project" else 1)
            trees = {}
            for name, head in heads.items():
                rc.verify_tree(home, name, head, base, rc.ANSWERS[name])
                trees[name] = rc.git(home / name, "rev-parse", head + "^{tree}")
            return dict(mode=mode, git=git_version, seconds=round(elapsed, 4), starts=starts, source_tree=tree,
                        outputs=trees, reviews=reviews, verified=len(heads))
        finally:
            case.doCleanups()

    def test_matched_trials(self):
        identity = self.identity()
        trials = []
        for i in range(5):
            order = MODES[i % 3:] + MODES[:i % 3]
            trials.append([self.sample(mode) for mode in order])
        rows = sum(trials, [])
        self.assertEqual(len({r["source_tree"] for r in rows}), 1)
        self.assertTrue(all(r["outputs"] == rows[0]["outputs"] for r in rows))
        summary = {}
        for mode in MODES:
            times = [r["seconds"] for r in rows if r["mode"] == mode]
            summary[mode] = dict(median=statistics.median(times), minimum=min(times), maximum=max(times))
        self.assertEqual(identity, self.identity())
        print(json.dumps(dict(schema=2, identity=identity, provenance="local-test-doubles", trials=trials,
                              seconds=summary, provider_calls=0, tokens=None, human_actions=None,
                              manual_approvals=None, spend=0), indent=2))


if __name__ == "__main__":
    unittest.main()
