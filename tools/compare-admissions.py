"""Read-only comparison of signed local histories. Never approves or executes work."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "plugins/codex/skills/avengers-mission/scripts"))
import fleet as f


def evidence(m, project):
    f.require(m["digest"] == f.state_digest(m) and m["review_policy"] == f.REVIEW_POLICY,
              "Unrecognized mission contract")
    f.require(m["stage"] == ("verified" if project else "accepted"), "Incomplete mission")
    nodes = m["graph"]["tasks"]
    f.require([node["kind"] for node in nodes] == ["build", "review", "check"],
              "Expected one reviewed and checked build")
    build, review, check = [m["tasks"][node["id"]] for node in nodes]
    commit = build["result"]["commit"]
    f.require(f.sha(commit) and all(row["status"] == "passed" and row["result"]["commit"] == commit
                                   for row in (build, review, check)), "Candidate drift")
    f.validate_review(review["result"]["review"])
    f.require(review["result"]["review"]["verdict"] == "PASS", "No passing review")
    if project:
        f.require(check["result"]["passed"] is True, "Failed fixture check")
    else:
        f.require(check["result"]["returncode"] == 0, "Failed manual check")
    events = Counter(e["event"] for e in m["events"])
    f.require(events["operator-approved"] == events["operator-accepted"] == int(not project)
              and events["project-authorized"] == int(project), "Wrong approval path")
    attempts = tuple(r["attempts"] for r in (build, review, check))
    f.require(attempts in ((1, 1, 1), (2, 2, 1)), "Unexpected retries")
    if attempts == (2, 2, 1):
        prior = build["history"][0]["result"]["commit"]
        failed = review["history"][0]["result"]
        f.validate_review(failed["review"])
        f.require(events["repair-scheduled"] == 1 and f.sha(prior) and prior != commit
                  and failed["review"]["verdict"] == "FAIL"
                  and failed["commit"] == prior == build["repair_head"]
                  == build["writer_attempts"][1]["expected_head"], "Missing repair lineage")
    return commit, attempts


def compare(lab, paths):
    p, grant, progress = [f.load_state(lab / key) for key in ("proposal", "grant", "progress")]
    digest = f.digest(p)
    names = ["left", "right", "join"]
    f.require(p["kind"] in ("fleet-lab-v1", "fleet-lab-v2") and p["directory"] == str(lab)
              and grant["contract"] == progress["grant"] == digest and p["missions"] == len(names)
              and progress["started"] == names and set(progress["verified"]) == set(names),
              "Incomplete lab history")
    approved, granted = [], []
    for i, name in enumerate(names, 1):
        m = f.load_state(lab / (name + ".mission"))
        commit, attempts = evidence(m, True)
        ticket = dict(grant=digest, sequence=i, graph=f.state_digest(p["contracts"][name]))
        f.require(m["project_grant"] == ticket and m["digest"] == ticket["graph"]
                  and progress["verified"][name] == commit, "Wrong project evidence")
        granted.append(attempts)
    for path in paths:
        m = f.load_state(path)
        f.require("project_grant" not in m, "Expected manual history")
        approved.append(evidence(m, False))
    f.require(len(approved) == len(names) and len(set(commit for commit, _ in approved)) == len(names)
              and sorted(a for _, a in approved) == sorted(granted), "Unmatched attempts")
    return dict(provenance="historical signed records, different workloads",
                attempts_by_mission=sorted(granted), order=["build", "review", "check"],
                manual_approval_events=len(approved), project_grants=1,
                manual_acceptances=len(approved), project_acceptances=0,
                human_actions=None, identical_workloads=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("manual", type=Path, nargs=3)
    args = parser.parse_args()
    print(json.dumps(compare(args.lab.resolve(), args.manual), indent=2))
