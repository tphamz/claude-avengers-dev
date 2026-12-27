"""RC laboratory. Fixed local providers, disposable Git data, no real project access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import secrets
import time
import threading

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import roadmap

fleet, planner = roadmap._mission_modules()
require = fleet.require
NAMES = ("left", "right", "join")
ANSWERS = {"left": "4", "right": "9", "join": "13"}
POLICY = "fleet-lab-v2"
WORKER = Path(__file__).resolve().with_name("fixture_worker.py")
LIMITS = dict(total=1, builders=1, reviewers=1, codex=1, claude=1)


def fingerprint():
    import harness
    files = [Path(m.__file__) for m in (fleet, harness, planner, roadmap)]
    files.extend((WORKER, Path(__file__), Path(sys.executable), Path(shutil.which("git"))))
    return {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args],
                                   timeout=10, text=True).strip()


def graph(home, name):
    task = dict(id=name, worktree=str(home / name), objective="Compute " + name,
                acceptance=["answer.txt equals " + ANSWERS[name]], timeout=10,
                commit_paths=["answer.txt"], check_argv=["fixture-equality", name])
    return planner.compile_plan(dict(id=name, objective=task["objective"],
        acceptance=task["acceptance"], units=[task], base_ref="refs/heads/main",
        routing={"thor": "codex", "captain": "claude"}, limits=LIMITS,
        max_rounds=2 if name == "left" else 1, warning_retries=0))


def template(home, name, base):
    g = graph(home, name)
    work = str(home / name)
    g["writer_branches"] = {work: "avengers/lab-" + name}
    return dict(graph=g, base_heads={work: base}, review_bases={work: base},
                anchor={"ref": "refs/heads/main", "commit": base},
                review_policy=fleet.REVIEW_POLICY, version=fleet.GRAPH_VERSION)


def metadata(home):
    repo = home / "repo/.git"
    paths = [repo / "config", repo / "HEAD"]
    for name in NAMES:
        paths.extend((home / name / ".git", repo / "worktrees" / name / "commondir",
                      repo / "worktrees" / name / "HEAD"))
    require(all(not d.is_symlink() for d in (home, repo, home / "repo",
            *(home / n for n in NAMES), *paths)), "Linked fixture path")
    require(not (repo / "objects/info/alternates").exists(), "Alternate objects")
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def policy(home, base, expires, seconds, missions):
    require(type(seconds) is int and 1 <= seconds <= 600 and type(missions) is int
            and 1 <= missions <= 3 and type(expires) is int, "Invalid limits")
    return dict(kind=POLICY, directory=str(home), base=base, expires=expires,
                seconds=seconds, missions=missions, tools=fingerprint(), metadata=metadata(home),
                contracts={n: template(home, n, base) for n in NAMES},
                dependencies={"left": [], "right": [], "join": ["left", "right"]},
                actions=["local-fixture-commit", "fixture-review", "fixture-equality"],
                live_providers=False, spend=0, attempts=11, acceptance="human-only")


def storage():
    root = Path.home().resolve() / ".avengers-controlled"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    require(not root.is_symlink() and root.is_dir() and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, "Unsafe laboratory storage")
    return root


def prepare(seconds=300, missions=3):
    home = storage() / ("lab-" + secrets.token_hex(12))
    home.mkdir(mode=0o700)
    repo = home / "repo"
    git(home, "init", "--quiet", "--template=", "-b", "main", "repo")
    (repo / "problem.txt").write_text("left = 2 * 2\nright = 3 * 3\njoin = left + right\n")
    git(repo, "add", "problem.txt")
    git(repo, "commit", "-qm", "Immutable fixture")
    base = git(repo, "rev-parse", "HEAD")
    for name in NAMES:
        git(repo, "worktree", "add", "-q", "-b", "avengers/lab-" + name, str(home / name), base)
    proposal = policy(home, base, int(time.time()) + 3600, seconds, missions)
    fleet.save(home / "proposal", proposal)
    return home


def verify_policy(home):
    p = fleet.load_state(home / "proposal")
    require(fleet.digest(p) == fleet.digest(policy(home, p["base"], p["expires"],
                                                  p["seconds"], p["missions"])),
            "Changed project policy or tools")
    require(time.time() < p["expires"] and not (home / "revoked").exists(), "Expired or revoked")
    return p


def grant(home):
    with fleet.locked(home / "manager"):
        p = verify_policy(home)
        require(not (home / "grant").exists(), "Grant exists")
        for name in NAMES:
            original = fleet.new_state(home / "repo", graph(home, name), home / name_file(name))
            require(original["digest"] == fleet.state_digest(p["contracts"][name]),
                    "Changed worktree")
        digest = fleet.digest(p)
        with open("/dev/tty", "w") as out, open("/dev/tty") as inp:
            require(out.isatty() and inp.isatty(), "Operator terminal required")
            print(json.dumps(p, indent=2), file=out)
            print("Authorize this disposable lab only. Type grant " + digest, file=out, flush=True)
            require(inp.readline().strip() == "grant " + digest, "Grant denied")
        require(verify_policy(home) == p, "Changed policy")
        fleet.save(home / "grant", dict(contract=digest, issued=time.time()))


def name_file(name):
    return name + ".mission"


def verify_tree(home, name, head, base, answer):
    work = home / name
    require(fleet.clean_head(work) == head and git(work, "symbolic-ref", "HEAD") ==
            "refs/heads/avengers/lab-" + name, "Dirty or moved candidate")
    require(git(work, "diff", "--no-renames", "--name-only", base, head) == "answer.txt"
            and git(work, "ls-tree", head, "answer.txt").startswith("100644 blob ")
            and git(work, "show", head + ":answer.txt") == answer,
            "Wrong candidate or scope")


def worker(op, name, values):
    request = json.dumps([op, name, values]).encode("ascii")
    require(len(request) <= 512, "Worker request too large")
    reply = subprocess.run([sys.executable, "-I", "-B", "-S", WORKER],
                           input=request, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           cwd="/", env={}, close_fds=True, timeout=5, start_new_session=True)
    require(reply.returncode == 0 and len(reply.stdout) <= 64, "Restricted worker failed")
    return json.loads(reply.stdout)


def adapter(home, name, guard, dependencies):
    def run(g, task, ctx, log):
        guard()
        work = home / name
        head = ctx["expected_head"]
        require(fleet.clean_head(work) == head, "Worktree drift")
        base = ctx["chain_base"]
        if task["kind"] == "build":
            values = [int(git(home / k, "show", v + ":answer.txt"))
                      for k, v in dependencies.items()]
            value = worker("build", name, values)
            require(type(value) is int and str(value) == ANSWERS[name], "Invalid builder reply")
            if name == "left" and "repair" not in ctx:
                value = 5  # deliberate owned defect for the lab
            dest = work / "answer.txt"
            require(not dest.is_symlink() and (not dest.exists() or "repair" in ctx),
                    "Unexpected output")
            guard()
            if "repair" in ctx:
                require(dest.is_file() and dest.stat().st_nlink == 1, "Unsafe repair target")
            with dest.open("w" if "repair" in ctx else "x") as out:
                out.write(str(value) + "\n")
            git(work, "add", "--", "answer.txt")
            guard()
            git(work, "commit", "-qm", "Compute " + name, "--", "answer.txt")
            commit = fleet.clean_head(work)
            require(git(work, "rev-parse", commit + "^") == head, "Unexpected parent")
            verify_tree(home, name, commit, base, str(value))
            return dict(base=base, commit=commit, inputs=dependencies)
        if task["kind"] == "review":
            observed = git(work, "show", head + ":answer.txt")
            verify_tree(home, name, head, base, observed)
            verdict = worker("review", name, [int(observed)])
            require(verdict is (observed == ANSWERS[name]), "Invalid review reply")
            findings = [] if verdict else [
                dict(severity="critical", attribution="local", path="answer.txt", line=1,
                     location="answer.txt:1", description="Wrong arithmetic")]
            review = dict(verdict="FAIL" if findings else "PASS", findings=findings,
                          summary="Local fixture comparison")
            fleet.validate_review(review)
            return dict(commit=head, unrepairable=[], review=review)
        require(task["kind"] == "check" and task["argv"] == ["fixture-equality", name],
                "Unexpected tool")
        verify_tree(home, name, head, base, ANSWERS[name])
        return dict(commit=head, check="fixture-equality", passed=True)
    return run


def verify_result(home, name, state, base, deps):
    rows = state["tasks"]
    build = rows[name]["result"]
    head = build["commit"]
    review = rows[name + "-review"]["result"]
    check = rows[name + "-check"]["result"]
    fleet.validate_review(review["review"])
    require(state["stage"] == "verified" and all(r["status"] == "passed" for r in rows.values())
            and build["inputs"] == deps and build["base"] == base
            and review["commit"] == head and review["review"]["verdict"] == "PASS"
            and check == dict(commit=head, check="fixture-equality", passed=True),
            "Missing verified evidence")
    verify_tree(home, name, head, base, ANSWERS[name])
    expected = 2 if name == "left" else 1
    require(git(home / name, "rev-parse", head + "~" + str(expected)) == base,
            "Wrong ancestry")
    return head


def manage(home, action, *, watchdog=False):
    require(action in ("run", "recover", "resume"), "Unknown operation")
    with fleet.locked(Path.home() / ".avengers-fleet/host"), fleet.locked(home / "manager"):
        p = verify_policy(home)
        grant_record = fleet.load_state(home / "grant")
        digest = fleet.digest(p)
        require(grant_record["contract"] == digest, "Grant mismatch")
        path = home / "progress"
        if path.exists():
            progress = fleet.load_state(path)
            require(progress["grant"] == digest, "Stale progress")
        else:
            require(action == "run" and not any((home / name_file(n)).exists() for n in NAMES),
                    "Missing project checkpoint")
            progress = dict(grant=digest, deadline=time.time() + p["seconds"],
                            reserved=0, started=[], verified={}, events=[])
            fleet.save(path, progress)
        until = time.monotonic() + min(p["seconds"], progress["deadline"] - time.time())
        if watchdog:
            # CLI only. Never let a hung scheduler extend the grant.
            remaining = min(until - time.monotonic(), p["expires"] - time.time())
            require(remaining > 0, "Expired deadline")
            timer = threading.Timer(remaining, os._exit, args=(124,))
            timer.daemon = True
            timer.start()
        repo = home / "repo"
        signal = home / "pause"

        def guard():
            require(not (home / "revoked").exists() and fleet.load_state(home / "grant") == grant_record
                    and time.time() < min(p["expires"], progress["deadline"])
                    and time.monotonic() < until, "Expired, revoked or exhausted")
            require(hashlib.sha256(WORKER.read_bytes()).hexdigest() == p["tools"][str(WORKER)],
                    "Changed worker")
            require(metadata(home) == p["metadata"] and fleet.load_state(home / "proposal") == p,
                    "Changed fixture or proposal")
            require(fleet.clean_head(repo) == p["base"], "Changed base")
            fleet.require_original_history(repo)
            require(git(repo, "rev-parse", "refs/heads/main") == p["base"], "Anchor moved")

        guard()
        # Consume only the request observed on entry. A concurrent new pause wins.
        resume_token = signal.read_bytes() if action == "resume" and signal.exists() else None

        def clear_pause():
            nonlocal resume_token
            if resume_token is not None:
                with fleet.locked(home / "control"):
                    if signal.exists() and signal.read_bytes() == resume_token:
                        signal.unlink()
                resume_token = None

        verified = {}
        for index, name in enumerate(NAMES):
            guard()
            mission = home / name_file(name)
            contract = p["contracts"][name]
            deps = {k: verified[k] for k in p["dependencies"][name]}
            ticket = dict(grant=digest, sequence=index + 1, graph=fleet.state_digest(contract))
            if name not in progress["started"]:
                if index >= p["missions"]:
                    break
                if resume_token is not None:
                    require(not mission.exists() and len(progress["started"]) == index,
                            "Unexpected mission")
                    candidate = fleet.new_state(repo, graph(home, name), mission)
                    require(candidate["digest"] == ticket["graph"], "Changed next candidate")
                    clear_pause()
                if signal.exists():
                    break
                require(not mission.exists() and len(progress["started"]) == index,
                        "Unexpected mission")
                cost = 5 if name == "left" else 3
                require(progress["reserved"] + cost <= p["attempts"], "Attempt limit")
                progress["started"].append(name)
                progress["reserved"] += cost
                fleet.event(progress, "reserved", **ticket)
                fleet.save(path, progress)
            if not mission.exists():
                require(name not in progress["verified"], "Missing verified mission")
                state = fleet.new_state(repo, graph(home, name), mission)
                require(state["digest"] == ticket["graph"], "Wrong start or graph")
                state.update(project_grant=ticket, stage="project-authorized")
                fleet.event(state, "project-authorized", **ticket)
                fleet.save(mission, state)
            state = fleet.load_state(mission)
            require(state.get("project_grant") == ticket and state["repo"] == str(repo)
                    and state["digest"] == fleet.state_digest(state) == ticket["graph"],
                    "Grant or graph mismatch")
            if state["stage"] != "verified":
                require(name not in progress["verified"], "Evidence regression")
                if state["stage"] == "running":
                    require(action == "recover" and all(r["status"] != "running"
                            for r in state["tasks"].values()), "Uncertain dispatch. Stop for inspection")
                    state["stage"] = "paused"
                    fleet.event(state, "project-reconciled")
                    fleet.save(mission, state)
                if signal.exists() and resume_token is None:
                    break
                require(state["stage"] != "paused" or action in ("resume", "recover"),
                        "Use resume")
                require(state["stage"] in ("project-authorized", "paused"), "Escalated mission")
                builder = state["tasks"][name]
                expected = builder.get("result", {}).get("commit", builder.get("repair_head", p["base"]))
                require(fleet.clean_head(home / name) == expected, "Changed paused candidate")
                clear_pause()
                if signal.exists():
                    break
                fleet.schedule(state, mission, adapter(home, name, guard, deps),
                               interrupted=signal.exists, project_guard=guard)
                if state["stage"] == "paused":
                    break
            guard()
            head = verify_result(home, name, state, p["base"], deps)
            require(progress["verified"].get(name, head) == head, "Changed evidence")
            verified[name] = head
            if name not in progress["verified"]:
                guard()
                progress["verified"][name] = head
                fleet.event(progress, "technical-verification", commit=head, **ticket)
                fleet.save(path, progress)
        if len(verified) == p["missions"]:
            clear_pause()
        return report(home)


def report(home):
    p = fleet.load_state(home / "proposal")
    path = home / "progress"
    data = fleet.load_state(path) if path.exists() else {}
    return dict(fixture=True, live_provider_calls=0, accepted=False, tokens=None,
                spend=0, paused=(home / "pause").exists(), revoked=(home / "revoked").exists(),
                expires=p["expires"], remaining=p["missions"] - len(data.get("started", [])),
                progress=data)


def isolate():
    # The CLI is a standalone process. Never inherit repository redirects,
    # API credentials, Git filters, hooks, identity or signing configuration.
    fleet.refuse_redirection(fleet.pin_history())
    require(not any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
            "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")),
            "Unset redirected Git paths")
    home = str(Path.home().resolve())
    os.environ.clear()
    os.environ.update(HOME=home, PATH=os.defpath, GIT_CONFIG_NOSYSTEM="1",
                      GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                      GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="core.hooksPath",
                      GIT_CONFIG_VALUE_0=os.devnull, GIT_CONFIG_KEY_1="core.fsmonitor",
                      GIT_CONFIG_VALUE_1="false", GIT_AUTHOR_NAME="Fixture",
                      GIT_COMMITTER_NAME="Fixture", GIT_AUTHOR_EMAIL="lab@example.invalid",
                      GIT_COMMITTER_EMAIL="lab@example.invalid")
    if sys.platform == "darwin":
        binary = Path(subprocess.check_output(["/usr/bin/xcrun", "--find", "git"],
                                             timeout=10, text=True).strip()).resolve(strict=True)
        os.environ["PATH"] = str(binary.parent) + os.pathsep + os.defpath
        require(binary.name == "git" and shutil.which("git") == str(binary), "Unresolved Git")
    fleet.pin_history()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "grant", "run", "status", "pause",
                                           "resume", "recover", "revoke"))
    parser.add_argument("lab", nargs="?")
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--missions", type=int, default=3)
    args = parser.parse_args()
    try:
        isolate()
        if args.action == "prepare":
            require(not args.lab, "No existing lab allowed")
            print(prepare(args.seconds, args.missions).name)
            return
        require(fleet.slug(args.lab) and args.lab.startswith("lab-"), "Invalid fixture")
        home = storage() / args.lab
        require(not home.is_symlink() and home.is_dir(), "Unknown fixture")
        if args.action == "grant":
            grant(home)
        elif args.action == "pause":
            with fleet.locked(home / "control"):
                (home / "pause").write_bytes(secrets.token_bytes(16))
        elif args.action == "revoke":
            (home / "revoked").touch(mode=0o600)
        elif args.action != "status":
            manage(home, args.action, watchdog=True)
        print(json.dumps(report(home), indent=2))
    except (fleet.GateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Controlled fixture blocked: {exc}\n")


if __name__ == "__main__":
    main()
