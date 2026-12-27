"""Matched manual and project admission study on two fresh disposable labs.

`run` needs the operator at a terminal for every decision. `--preflight` prepares
and checks labs only. No live agents, no user repositories, no automatic decisions.
"""
import argparse
from collections import Counter
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import termios
import threading
import time

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/codex/skills/avengers-project/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import controlled as rc
finally:
    sys.path.pop(0)

f = rc.fleet
require = f.require
ARMS = ("manual", "project")
SECONDS = 600
LIMITATION = ("Terminal entries were recorded locally. This record cannot identify who typed them. "
              "A run in the test suite is not human evidence.")


class Study:
    """Private directory and signed event log. Partial records stay for inspection."""

    def __init__(self):
        self.home = rc.storage() / ("study-" + secrets.token_hex(12))
        self.home.mkdir(mode=0o700)
        self.id = self.home.name
        self.labs = {}
        self.record = dict(kind="matched-study-v1", id=self.id, labs={}, events=[],
                           tool=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        self.note("created")

    def note(self, name, **details):
        f.event(self.record, name, **details)
        f.save(self.home / "record", self.record)


# Terminal

@contextlib.contextmanager
def terminal():
    with open("/dev/tty", "w") as out, open("/dev/tty") as inp:
        require(out.isatty() and inp.isatty(), "Operator terminal required")
        # Input typed before the question is shown is never an answer to it.
        termios.tcflush(inp.fileno(), termios.TCIFLUSH)
        yield out, inp


def tell(text):
    with terminal() as (out, _):
        print("\n" + text, file=out, flush=True)


def ask(text, action, digest):
    """Return the digest the person typed. Anything but the exact line stops the study."""
    expected = action + " " + digest
    with terminal() as (out, inp):
        print("\n" + text + "\nTo " + action + ", type or paste this exact line. "
              "Any other input stops the study.\n\n" + expected + "\n", file=out, flush=True)
        line = inp.readline()
    require(line.endswith("\n"), "Input ended without a decision")
    require(line.strip() == expected, "Declined or mismatched decision: " + action)
    return line.split()[1]


# Matching and revalidation

def contract(lab):
    """What both arms must share. Only the lab path is normalized."""
    p = rc.verify_policy(lab)
    repo = lab / "repo"
    for name in rc.NAMES:
        m = f.new_state(repo, rc.graph(lab, name), lab / (name + ".unsaved"))
        require(m["digest"] == f.state_digest(p["contracts"][name]), "Changed worktree")
    shared = {k: v for k, v in p.items()
              if k not in ("directory", "base", "expires", "metadata", "contracts")}
    shared.update(graphs={n: c["graph"] for n, c in p["contracts"].items()},
                  problem=rc.git(repo, "show", p["base"] + ":problem.txt"),
                  tree=rc.git(repo, "rev-parse", p["base"] + "^{tree}"))
    return json.loads(json.dumps(shared).replace(json.dumps(str(lab))[1:-1], "<lab>"))


def boundary(study):
    canary = study.home / "canary"
    canary.write_text("private")
    require(rc.worker("probe", str(canary), []) == [True] * 4 and canary.read_text() == "private",
            "Worker boundary is not effective")


def prepare(study):
    for arm in ARMS:
        study.labs[arm] = rc.prepare(seconds=SECONDS)
        study.record["labs"][arm] = study.labs[arm].name
        study.note("prepared", arm=arm)
    shared = [contract(study.labs[arm]) for arm in ARMS]
    require(shared[0] == shared[1], "Labs do not match")
    boundary(study)
    study.record.update(contract=f.digest(shared[0]), source_tree=shared[0]["tree"])
    study.note("matched")


def current(lab, p, heads):
    """Policy, tools, expiry, revocation, base, anchor and every verified output."""
    repo = lab / "repo"
    require(rc.verify_policy(lab) == p, "Changed proposal")
    f.require_original_history(repo)
    require(f.clean_head(repo) == p["base"] == rc.git(repo, "rev-parse", "refs/heads/main"),
            "Changed base or anchor")
    for name, head in heads.items():
        rc.verify_tree(lab, name, head, p["base"], rc.ANSWERS[name])


def rejected(lab, p, name, state, head, deps):
    """Commits refused by review, tied to the build, review, repair and Git parent they belong to."""
    build, review, check = (state["tasks"][name + suffix] for suffix in ("", "-review", "-check"))
    repairs = [e for e in state["events"] if e["event"] == "repair-scheduled"]
    failures = int(name == "left")
    require([r["attempts"] for r in (build, review, check)] == [1 + failures, 1 + failures, 1]
            and len(build["history"]) == len(review["history"]) == len(repairs) == failures
            and not check["history"] and len(build["writer_attempts"]) == 1 + failures
            and build["writer_attempts"][0]["expected_head"] == p["base"], "Unexpected repair path")
    if not failures:
        require("repair" not in build and "repair_head" not in build, "Unexpected repair path")
        return []
    prior, failed = build["history"][0], review["history"][0]
    commit = prior["result"]["commit"]
    f.validate_review(failed["result"]["review"])
    require(f.sha(commit) and commit != head and prior["status"] == "passed"
            and prior["result"]["base"] == p["base"] and prior["result"]["inputs"] == deps
            and failed["status"] == "failed" and failed["result"]["review"]["verdict"] == "FAIL"
            and failed["result"]["commit"] == commit == build["repair_head"]
            == build["writer_attempts"][1]["expected_head"]
            and build["repair"] == failed["result"]["review"]
            and (repairs[0]["task"], repairs[0]["attempt"]) == (name, 2), "Missing repair lineage")
    work = lab / name
    require(rc.git(work, "rev-parse", head + "^") == commit
            and rc.git(work, "rev-parse", commit + "^") == p["base"]
            and rc.git(work, "show", commit + ":answer.txt") != rc.ANSWERS[name],
            "Rejected commit is not the repaired defect")
    return [commit]


def evidence(lab, p, name, state, deps):
    """Technical result only. Callers check the stage and the decision path."""
    # verify_result knows only "verified". Fleet accepts nothing but a verified mission.
    if state["stage"] == "accepted" and "manual_lab" in state:
        state = dict(state, stage="verified")
    head = rc.verify_result(lab, name, state, p["base"], deps)
    work, rows = lab / name, state["tasks"]
    refused, review = rejected(lab, p, name, state, head, deps), rows[name + "-review"]
    return dict(commit=head, digest=state["digest"], rejected=refused,
                tree=rc.git(work, "rev-parse", head + "^{tree}"),
                history=rc.git(work, "log", "--reverse", "--format=%T %s",
                               p["base"] + ".." + head).splitlines(),
                attempts=[rows[name + suffix]["attempts"] for suffix in ("", "-review", "-check")],
                reviews=[r["result"]["review"]["verdict"] for r in review["history"] + [review]],
                expected=rc.ANSWERS[name],
                actual=rc.git(work, "show", head + ":answer.txt"))


def heads(rows):
    return {name: row["commit"] for name, row in rows.items()}


def problem(lab, p, name):
    lines = rc.git(lab / "repo", "show", p["base"] + ":problem.txt").splitlines()
    return lines[rc.NAMES.index(name)]


def candidate(title, lab, p, name, row):
    return "\n".join((
        title, "  Problem:  " + problem(lab, p, name),
        f"  Expected: {row['expected']}    Actual: {row['actual']}",
        "  Commit:   " + row["commit"], "  Worktree: " + str(lab / name),
        "  Evidence: reviews " + " then ".join(row["reviews"]) + ", equality check passed, "
        "attempts (build, review, check) " + str(row["attempts"]),
        "  Rejected: " + (", ".join(row["rejected"]) or "none")))


# Manual arm

def fleet_cli(lab, name, command, digest):
    # Not -I: fleet.py imports its sibling. isolate() already cleared the environment.
    done = subprocess.run([sys.executable, "-E", "-s", "-B", f.__file__, "--repo", str(lab / "repo"),
                           "--state", str(manual_path(lab, name)), command, digest],
                          cwd="/", stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    require(done.returncode == 0, f"Fleet {command} refused: {done.stderr.strip()[-500:]}")


def manual_path(lab, name):
    return lab / (name + ".manual")


def manual_ticket(study, p, name, deps):
    return dict(study=study.id, sequence=rc.NAMES.index(name) + 1,
                graph=f.state_digest(p["contracts"][name]), inputs=deps)


def manual_state(lab, name, ticket, stage):
    # load_verified checks the outer digest over the ticket and the inner one inside it.
    m = f.load_verified(manual_path(lab, name), lab / "repo", "accept")
    events = Counter(e["event"] for e in m["events"])
    require(m.get("manual_lab") == ticket and m["stage"] == stage
            and events["operator-approved"] == int(stage != "proposed")
            and events["operator-accepted"] == int(stage == "accepted")
            and not events["project-authorized"], f"Unexpected manual record: {name} is {m['stage']}")
    return m


def manual_deps(p, name, rows):
    return {k: rows[k]["commit"] for k in p["dependencies"][name]}


@contextlib.contextmanager
def watchdog(seconds, study):
    """Same hard stop as the project CLI. Never let a hung scheduler outlive its limit."""
    require(seconds > 0, "Execution time exhausted")

    def stop():
        os.write(2, f"Study stopped: execution deadline. Partial records: {study.home}\n".encode())
        os._exit(124)

    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def manual_run(study, lab, p, name, ticket, rows, budget):
    """Fixed fixture adapter under the real scheduler, after the stock approval."""
    path, deps = manual_path(lab, name), ticket["inputs"]
    start = time.monotonic()
    limit = min(budget, p["expires"] - time.time())

    def guard():
        require(time.monotonic() - start < limit, "Execution time exhausted")
        current(lab, p, heads(rows))
        manual_state(lab, name, ticket, "running")

    with f.locked(Path.home() / ".avengers-fleet/host"), f.locked(lab / "manager"), f.locked(path):
        current(lab, p, heads(rows))
        state = manual_state(lab, name, ticket, "approved")
        with watchdog(limit, study):
            f.schedule(state, path, rc.adapter(lab, name, guard, deps),
                       interrupted=(lab / "pause").exists)
        errors = [r["error"] for r in state["tasks"].values() if "error" in r]
        require(state["stage"] == "verified", f"Mission {name} is {state['stage']}: {errors}")
        current(lab, p, heads(rows))
        row = evidence(lab, p, name, manual_state(lab, name, ticket, "verified"), deps)
    return row, budget - (time.monotonic() - start)


def manual_rows(study, lab, p, stage):
    rows = {}
    for name in rc.NAMES:
        deps = manual_deps(p, name, rows)
        state = manual_state(lab, name, manual_ticket(study, p, name, deps), stage(name))
        rows[name] = evidence(lab, p, name, state, deps)
    current(lab, p, heads(rows))
    return rows


def manual_arm(study):
    lab = study.labs["manual"]
    p = rc.verify_policy(lab)
    rows, budget = {}, p["seconds"]
    for i, name in enumerate(rc.NAMES, 1):
        current(lab, p, heads(rows))
        path, deps = manual_path(lab, name), manual_deps(p, name, rows)
        require(not path.exists(), "Mission record exists")
        ticket = manual_ticket(study, p, name, deps)
        state = f.new_state(lab / "repo", rc.graph(lab, name), path)
        require(state["digest"] == ticket["graph"], "Changed worktree or graph")
        state["manual_lab"] = ticket
        state["digest"] = f.state_digest(state)
        f.save(path, state)
        state = manual_state(lab, name, ticket, "proposed")
        typed = ask("\n".join((
            f"MANUAL ARM: approve mission {i} of {len(rc.NAMES)}, {name}",
            "  Problem:  " + problem(lab, p, name), "  Accept if: answer.txt equals " + rc.ANSWERS[name],
            "  Inputs:   " + (json.dumps(deps) if deps else "none"),
            "  Allows:   local fixture build, review and check in " + str(lab / name),
            "  Output acceptance is a separate later decision.")), "approve", state["digest"])
        current(lab, p, heads(rows))
        fleet_cli(lab, name, "approve", typed)
        study.note("manual-approval", mission=name, digest=typed)
        rows[name], budget = manual_run(study, lab, p, name, ticket, rows, budget)
        study.note("manual-verified", mission=name, commit=rows[name]["commit"])
    accepted = set()

    def stage(name):
        return "accepted" if name in accepted else "verified"

    for i, name in enumerate(rc.NAMES, 1):
        require(manual_rows(study, lab, p, stage) == rows, "Changed evidence")
        typed = ask(candidate(f"MANUAL ARM: accept output {i} of {len(rc.NAMES)}, {name}",
                              lab, p, name, rows[name]),
                    "accept", rows[name]["digest"])
        require(manual_rows(study, lab, p, stage) == rows, "Changed evidence")
        fleet_cli(lab, name, "accept", typed)
        accepted.add(name)
        # The accepted record must still carry the typed digest and the candidate shown.
        require(manual_rows(study, lab, p, stage) == rows, "Changed evidence")
        study.note("manual-acceptance", mission=name, digest=typed, commit=rows[name]["commit"])


# Project arm

def project_rows(lab, p):
    grant, progress = f.load_state(lab / "grant"), f.load_state(lab / "progress")
    digest = f.digest(p)
    require(grant["contract"] == progress["grant"] == digest
            and progress["started"] == list(rc.NAMES), "Incomplete project history")
    rows = {}
    for i, name in enumerate(rc.NAMES, 1):
        m = f.load_state(lab / rc.name_file(name))
        ticket = dict(grant=digest, sequence=i, graph=f.state_digest(p["contracts"][name]))
        events = Counter(e["event"] for e in m["events"])
        require(m.get("project_grant") == ticket and m["digest"] == f.state_digest(m) == ticket["graph"]
                and m["stage"] == "verified" and events["project-authorized"] == 1
                and not events["operator-approved"] and not events["operator-accepted"],
                "Unexpected project record: " + name)
        rows[name] = evidence(lab, p, name, m, manual_deps(p, name, rows))
        require(progress["verified"].get(name) == rows[name]["commit"], "Changed project evidence")
        rows[name]["record"] = f.digest(m)
    current(lab, p, heads(rows))
    return rows


def decision(study, lab, p, name, row):
    """Study-only. Binds one output to its grant and exact signed mission record."""
    return dict(kind="study-output-acceptance", study=study.id, lab=lab.name, grant=f.digest(p),
                mission=name, graph=f.state_digest(p["contracts"][name]),
                commit=row["commit"], tree=row["tree"], record=row["record"])


def project_arm(study):
    lab = study.labs["project"]
    p = rc.verify_policy(lab)
    tell("\n".join((
        "PROJECT ARM: one grant for all three missions",
        *("  Problem:  " + problem(lab, p, name) for name in rc.NAMES),
        f"  Allows:   local fixture build, review and check, at most {p['attempts']} attempts "
        f"in {p['seconds']} seconds",
        "  The full frozen policy follows, then the exact line to type. Any other input stops the study.",
        "  Output acceptance is three separate later decisions.")))
    rc.grant(lab)
    study.note("project-grant", grant=f.load_state(lab / "grant")["contract"])
    done = subprocess.run([sys.executable, "-I", "-B", rc.__file__, "run", lab.name], cwd="/",
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=p["seconds"] + 60)
    require(done.returncode == 0, f"Project run stopped ({done.returncode}): {done.stderr.strip()[-500:]}")
    rows = project_rows(lab, p)
    study.note("project-verified", commits=heads(rows))
    path, decisions = study.home / "acceptances", []
    for i, name in enumerate(rc.NAMES, 1):
        item = decision(study, lab, p, name, rows[name])
        typed = ask(candidate(f"PROJECT ARM: accept output {i} of {len(rc.NAMES)}, {name}",
                              lab, p, name, rows[name]), "accept", f.digest(item))
        require(project_rows(lab, p) == rows, "Changed evidence")
        entry = dict(decision=item, entered=typed, events=[])
        f.event(entry, "study-output-accepted")
        decisions.append(entry)
        f.save(path, dict(decisions=decisions))
        study.note("project-acceptance", mission=name, commit=rows[name]["commit"])


# Report

def report(study):
    """Recount everything from signed records on disk, not from this process's log."""
    manual, project = (study.labs[arm] for arm in ARMS)
    policies = {arm: rc.verify_policy(study.labs[arm]) for arm in ARMS}
    rows = dict(manual=manual_rows(study, manual, policies["manual"], lambda name: "accepted"),
                project=project_rows(project, policies["project"]))
    events = Counter(e["event"] for name in rc.NAMES
                     for e in f.load_state(manual_path(manual, name))["events"])
    entered = [(e["mission"], e["digest"], e["commit"])
               for e in f.load_state(study.home / "record")["events"] if e["event"] == "manual-acceptance"]
    require(entered == [(name, rows["manual"][name]["digest"], rows["manual"][name]["commit"])
                        for name in rc.NAMES], "Manual acceptance does not match its candidate")
    accepted = f.load_state(study.home / "acceptances")["decisions"]
    for name in rc.NAMES:
        item = decision(study, project, policies["project"], name, rows["project"][name])
        require([d["entered"] for d in accepted if d["decision"] == item] == [f.digest(item)],
                "Missing or duplicate project acceptance")
    grants = {f.load_state(project / rc.name_file(name))["project_grant"]["grant"] for name in rc.NAMES}
    require(grants == {f.load_state(project / "grant")["contract"]}, "Unexpected grant")
    decisions = dict(manual=dict(admissions=events["operator-approved"],
                                 output_acceptances=events["operator-accepted"]),
                     project=dict(admissions=len(grants), output_acceptances=len(accepted)))
    require(decisions == dict(manual=dict(admissions=3, output_acceptances=3),
                              project=dict(admissions=1, output_acceptances=3)),
            "Unexpected decision count")
    for name in rc.NAMES:
        for key in ("tree", "history", "attempts", "reviews", "expected", "actual"):
            require(rows["manual"][name][key] == rows["project"][name][key], f"Unmatched {key}: {name}")
    result = dict(kind="matched-study-report-v1", study=study.id, order=list(ARMS),
                  labs=study.record["labs"], contract=study.record["contract"],
                  source_tree=study.record["source_tree"], decisions=decisions,
                  missions=rows, matching_outputs=True, live_provider_calls=0,
                  product_approval=False, limitation=LIMITATION)
    f.save(study.home / "report", result)
    study.note("reported", report=f.digest(result))
    return result


@contextlib.contextmanager
def recorded():
    study = Study()
    print("Study records: " + str(study.home), file=sys.stderr, flush=True)
    try:
        yield study
    except BaseException as exc:
        with contextlib.suppress(Exception):
            study.note("stopped", reason=f"{type(exc).__name__}: {exc}"[:500])
        print("Study stopped. Nothing is replayed. Partial records: " + " ".join(
            str(path) for path in (study.home, *study.labs.values())), file=sys.stderr, flush=True)
        raise


def preflight():
    with recorded() as study:
        prepare(study)
        return dict(preflight="passed", study=study.id, labs=study.record["labs"],
                    contract=study.record["contract"], source_tree=study.record["source_tree"],
                    decisions=0, missions_executed=0)


def run():
    with recorded() as study:
        # Fail before preparing labs when nobody can answer.
        tell("Matched study: 6 manual decisions, then 4 project decisions. Labs expire one hour "
             "after preparation.\nRecords: " + str(study.home))
        prepare(study)
        manual_arm(study)
        project_arm(study)
        return report(study)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true",
                        help="Prepare and compare fresh labs only. No approvals, no missions.")
    parser.add_subparsers(dest="command").add_parser(
        "run", help="Start a fresh study. The operator must answer ten terminal prompts.")
    args = parser.parse_args()
    if args.preflight == bool(args.command):
        parser.error("Choose either --preflight or run")
    try:
        rc.isolate()
        print(json.dumps(preflight() if args.preflight else run(), indent=2))
    except KeyboardInterrupt:
        parser.exit(130, "Matched study interrupted\n")
    except (f.GateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Matched study blocked: {exc}\n")


if __name__ == "__main__":
    main()
