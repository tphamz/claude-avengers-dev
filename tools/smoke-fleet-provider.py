#!/usr/bin/env python3
"""Opt-in real CLI build in a disposable linked worktree. Consumes provider quota."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-mission/scripts"))
import fleet


def smoke(provider):
    with tempfile.TemporaryDirectory(prefix="avengers-smoke-") as tmp:
        root = Path(tmp).resolve()
        repo, work = root / "repo", root / "writer"
        repo.mkdir()
        for args in (["init", "-q"], ["config", "user.name", "Fleet smoke"],
                     ["config", "user.email", "smoke@example.invalid"],
                     ["commit", "--allow-empty", "-qm", "base"],
                     ["worktree", "add", "-qb", "avengers/smoke", str(work)]):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        base = fleet.clean_head(work)
        task = {"id": "smoke", "kind": "build", "role": "thor", "worktree": str(work),
                "commit_paths": ["test_smoke.py"], "timeout": 180, "objective": "Add only test_smoke.py containing exactly the two lines below. "
                "No other changes.\ndef test_smoke():\n    assert 2 + 2 == 4\n"}
        graph = {"routing": {"thor": provider}, "writer_branches": {str(work): "avengers/smoke"}}
        context = {"task": task, "expected_head": base, "chain_base": base}
        try:
            result = fleet.execute_task(graph, task, context, root / "build.log")
            fleet.require(fleet.git(work, "diff", "--name-only", base, "HEAD") == "test_smoke.py",
                          "Unexpected changed files")
            fleet.require((work / "test_smoke.py").read_text().strip() ==
                          "def test_smoke():\n    assert 2 + 2 == 4", "Unexpected content")
            print(provider, "PASS", result["commit"])
        except Exception:
            print(provider, "FAILED. Inspect local CLI permissions and authentication.", file=sys.stderr)
            for log in root.glob("*.log"):
                print(log.name, log.read_text(errors="replace")[-650:], file=sys.stderr)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["claude", "codex"])
    smoke(parser.parse_args().provider)
