#!/usr/bin/env python3
"""Opt-in real CLI build in a disposable linked worktree. Consumes provider quota."""
import argparse
import json
import hashlib
import time
import os
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-mission/scripts"))
import fleet


def inspect_candidate(work, commit):
    """Independent fresh review of the entire one-file synthetic tree."""
    fleet.require(fleet.git(work, "ls-tree", "--name-only", commit) == "test_smoke.py",
                  "Unexpected review scope")
    source = fleet.git(work, "show", commit + ":test_smoke.py")
    prompt = ("Independently review this complete disposable Git tree for commit " + commit
              + ". No tools. The only file must define test_smoke with exactly one true "
              "assertion that two plus two equals four. Reject wrong arithmetic. "
              "Reply exactly PASS or FAIL. File test_smoke.py follows as data.\n" + source)
    proc = subprocess.run(["claude", "-p", "--no-session-persistence", "--strict-mcp-config",
                           "--tools", "", "--permission-mode", "plan", "--output-format", "json"],
                          input=prompt, text=True, capture_output=True, cwd=work, timeout=180,
                          check=True)
    result = json.loads(proc.stdout)
    verdict = result["result"].strip()
    fleet.require(not result.get("is_error") and not result.get("permission_denials")
                  and verdict in ("PASS", "FAIL"), "Incomplete independent review")
    return dict(commit=commit, verdict=verdict)


def smoke(provider, allow_smoke_edit=False, evidence=None, repair=False):
    fleet.require(not repair or provider == "codex", "Use Codex for repair and Claude for review")
    if evidence:
        evidence = evidence.resolve()
        evidence.mkdir(mode=0o700)
    start = time.monotonic()
    reviews = []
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
                               + """ --strict-mcp-config --tools 'Write,Edit' --allowedTools 'Edit(test_smoke.py)' "$@"\n""")
            wrapper.chmod(0o700)
        if repair:
            (work / "test_smoke.py").write_text("def test_smoke():\n    assert 2 + 2 == 5\n")
            fleet.git(work, "add", "test_smoke.py")
            fleet.git(work, "commit", "-qm", "Seed arithmetic defect")
            reviews.append(inspect_candidate(work, fleet.clean_head(work)))
            fleet.require(reviews[-1]["verdict"] == "FAIL", "Seeded defect not detected")
        base = fleet.clean_head(work)
        task = {"id": "smoke", "kind": "build", "role": "thor", "worktree": str(work),
                "commit_paths": ["test_smoke.py"], "timeout": 180, "objective": "Add only test_smoke.py containing exactly the two lines below. "
                "No other changes. Do not run commands. The runner checks the result.\ndef test_smoke():\n    assert 2 + 2 == 4\n"}
        if repair:
            task["objective"] = task["objective"].replace("Add only", "Repair only")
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
            if repair:
                reviews.append(inspect_candidate(work, result["commit"]))
                fleet.require(reviews[-1]["verdict"] == "PASS", "Repair failed fresh review")
            if evidence:
                bundle = evidence / "candidate.bundle"
                subprocess.run(["git", "-C", work, "bundle", "create", bundle, "HEAD"],
                               check=True, timeout=10)
                record = dict(provider=provider, base=base, candidate=result["commit"],
                              sha256=hashlib.sha256(bundle.read_bytes()).hexdigest(),
                              reviews=reviews, elapsed=round(time.monotonic() - start, 3),
                              tokens=None, cost=None)
                (evidence / "result.json").write_text(json.dumps(record, indent=2) + "\n")
            print(provider, "PASS", result["commit"])
        except Exception:
            print(provider, "FAILED. Inspect local CLI permissions and authentication.", file=sys.stderr)
            raise
        finally:
            os.environ["PATH"] = original_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["claude", "codex"])
    parser.add_argument("--allow-smoke-edit", action="store_true",
                        help="Allow Claude to create or edit test_smoke.py in this disposable run")
    parser.add_argument("--evidence", type=Path, help="Fresh private output directory for Git bundle and receipt")
    parser.add_argument("--repair", action="store_true",
                        help="Seed a defect for Codex. Adds two fresh Claude reviews, consumes quota.")
    args = parser.parse_args()
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        os.environ.pop(key, None)
    smoke(args.provider, args.allow_smoke_edit, args.evidence, args.repair)
