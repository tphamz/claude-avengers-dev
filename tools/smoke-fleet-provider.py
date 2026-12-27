#!/usr/bin/env python3
"""Opt-in real CLI build in a disposable linked worktree. Consumes provider quota."""
import argparse
import os
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-mission/scripts"))
import fleet


def smoke(provider, allow_smoke_edit=False):
    with tempfile.TemporaryDirectory(prefix="avengers-smoke-") as tmp:
        root = Path(tmp).resolve()
        repo, work = root / "repo", root / "writer"
        repo.mkdir()
        for args in (["init", "-q"], ["config", "user.name", "Fleet smoke"],
                     ["config", "user.email", "smoke@example.invalid"],
                     ["commit", "--allow-empty", "-qm", "base"],
                     ["worktree", "add", "-qb", "avengers/smoke", str(work)]):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        if allow_smoke_edit:
            fleet.require(provider == "claude", "Single-file permission applies only to Claude")
            executable = shutil.which("claude")
            fleet.require(executable, "Claude CLI missing")
            wrapper = root / "claude"
            wrapper.write_text("#!/bin/sh\nexec " + shlex.quote(executable)
                               + """ --tools 'Write,Edit' --allowedTools 'Edit(test_smoke.py)' "$@"\n""")
            wrapper.chmod(0o700)
        base = fleet.clean_head(work)
        task = {"id": "smoke", "kind": "build", "role": "thor", "worktree": str(work),
                "commit_paths": ["test_smoke.py"], "timeout": 180, "objective": "Add only test_smoke.py containing exactly the two lines below. "
                "No other changes. Do not run commands. The runner checks the result.\ndef test_smoke():\n    assert 2 + 2 == 4\n"}
        graph = {"routing": {"thor": provider}, "writer_branches": {str(work): "avengers/smoke"}}
        context = {"task": task, "expected_head": base, "chain_base": base}
        original_path = os.environ["PATH"]
        try:
            if allow_smoke_edit:
                os.environ["PATH"] = str(root) + os.pathsep + original_path
            result = fleet.execute_task(graph, task, context, root / "build.log")
            fleet.require(fleet.git(work, "diff", "--name-only", base, "HEAD") == "test_smoke.py",
                          "Unexpected changed files")
            expected = b"def test_smoke():\n    assert 2 + 2 == 4"
            content = subprocess.check_output(["git", "-C", str(work), "show",
                                               result["commit"] + ":test_smoke.py"], timeout=10)
            fleet.require(content in (expected, expected + b"\n"), "Unexpected content")
            # Execute only the exact allowlisted bytes, never workspace imports.
            subprocess.run([sys.executable, "-I", "-B", "-S", "-"],
                           input=content + b"\ntest_smoke()\n", check=True, timeout=10)
            print(provider, "PASS", result["commit"])
        except Exception:
            print(provider, "FAILED. Inspect local CLI permissions and authentication.", file=sys.stderr)
            for log in root.glob("*.log"):
                print(log.name, log.read_text(errors="replace")[-650:], file=sys.stderr)
            raise
        finally:
            os.environ["PATH"] = original_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["claude", "codex"])
    parser.add_argument("--allow-smoke-edit", action="store_true",
                        help="Allow Claude to create or edit test_smoke.py in this disposable run")
    args = parser.parse_args()
    smoke(args.provider, args.allow_smoke_edit)
