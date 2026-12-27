"""Beta: bounded, offline roadmap simulations. No CLI agents or check argv run."""
import argparse
import os
from pathlib import Path
import stat
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import inventory
import project
import roadmap
import supervision

fleet, planner = roadmap._mission_modules()
ROUTES = {"defect": "thor", "review": "captain", "check": "hulk",
          "provider": "manager", "conflict": "ironman", "unknown": "reconcile"}
KIND = "project-simulation-v2"


def paths(root):
    """One private lock per physical root, regardless of request name or ID."""
    root = project.location(root)
    with inventory._directory(root.parts) as fd:
        info = os.fstat(fd)
    identity = [info.st_dev, info.st_ino]
    home = Path.home().resolve()
    directory = home / ".avengers-project-simulations"
    for location in (directory, home / ".avengers-fleet-keys"):
        fleet.require(not location.is_symlink() and not location.resolve().is_relative_to(root.resolve()),
                      "Simulation storage must be outside the project")
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    fleet.require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                  and not info.st_mode & 0o077, "Unsafe simulation directory")
    return directory / fleet.digest(identity), identity


def checkpoint(path, state, action, **fields):
    state["generation"] += 1
    fleet.event(state, action, generation=state["generation"], **fields)
    fleet.save(path, state)


def initial(identity, root, project_id):
    return dict(kind=KIND, identity=identity, root=str(root.resolve()), project=project_id,
                generation=0, events=[], results={}, attempts={}, active=None,
                failures={}, retry_spent={}, paused=False, invalidated=[], retries=0)


def snapshot(root, request):
    sources = request["sources"]
    mode = request["supervision"]["mode"]
    observed = inventory.assess(root, sources)
    audit = supervision.audit(root, sources, mode)
    # Validate the whole contract before any synthetic evidence is considered.
    plan = roadmap.plan(request, observed, audit, root=root)
    fleet.require(not plan["issues"], "Resolve the alpha plan and audit gaps first")
    items = {item["id"]: item for item in request["objectives"]}
    fleet.require(len(items) <= 100 and all(fleet.slug(key) for key in items),
                  "Simulation requires at most 100 objective slugs")
    # Rule and decision changes are global. Other pinned inputs invalidate
    # consumers and their descendants. Unpinned context is global by default.
    consumed = set().union(*(item["inputs"] for item in items.values()))
    records = observed["sources"]
    shared = {k: v for k, v in records.items() if k not in consumed
              or v["kind"] not in ("source", "test") or v["path"].lower().endswith(".md")}
    common = fleet.digest([shared, request["supervision"], fleet.GRAPH_VERSION, fleet.REVIEW_POLICY])
    signatures = {}
    deps = {k: item["requires"] for k, item in items.items()}
    for key in roadmap.TopologicalSorter(deps).static_order():
        item = items[key]
        parents = [signatures[d] for d in deps[key]]
        inputs = {name: records.get(name) for name in item["inputs"]}
        signatures[key] = fleet.digest([common, item, inputs, parents])
    return observed, audit, items, signatures


def replay(graph, fault):
    """Ask Fleet for ready batches, recording labels only. No executor exists here."""
    rows = {t["id"]: {"status": "pending"} for t in graph["tasks"]}
    batches = []
    while any(row["status"] == "pending" for row in rows.values()):
        batch = fleet.ready_tasks(graph, {"tasks": rows}, [])
        fleet.require(batch, "No admissible simulated batch")
        batches.append([t["id"] for t in batch])
        for task in batch:
            row = rows[task["id"]]
            row.update(kind=task["kind"], provider=fleet.provider(graph, task),
                       resources=task["resources"], status="passed")
            if fault and task["kind"] == {"defect": "review", "review": "review",
                    "provider": "build", "unknown": "build", "check": "check",
                    "conflict": "integrate"}[fault]:
                row["status"] = "unknown" if fault == "unknown" else "failed"
                return dict(outcome=fault, tasks=rows, batches=batches)
    fleet.require(not fault, "No matching node for this fault")
    return dict(outcome="simulated", tasks=rows, batches=batches)


def receipt_path(path, intent):
    return path.with_name(path.name + "." + fleet.digest(intent) + ".json")


def dispatch(path, intent, graph):
    # A durable synthetic receipt, distinct from any Fleet state or human verdict.
    dest = receipt_path(path, intent)
    fleet.require(not dest.exists(), "Duplicate simulation dispatch")
    result = replay(graph, intent["fault"])
    fleet.save(dest, dict(kind=KIND, intent=intent, trace=result))


def reconcile(path, state):
    intent = state["active"]
    receipt = fleet.load_state(receipt_path(path, intent))
    fleet.require(receipt.get("kind") == KIND and receipt["intent"] == intent,
                  "Receipt mismatch")
    trace = receipt["trace"]
    outcome = trace["outcome"]
    record = dict(intent=intent, receipt=fleet.digest(receipt), outcome=outcome,
                  owner=ROUTES.get(outcome), trace=trace)
    key = intent["objective"]
    # Only a reconciled retry consumes the allowance. A synthetic unknown
    # receipt counts, but cannot erase the earlier known failure.
    signature = intent["signature"]
    if intent["retry"]:
        state["retry_spent"][signature] = key
        state["retries"] += 1
    if outcome == "simulated":
        state["failures"].pop(signature, None)
    elif outcome != "unknown":
        state["failures"][signature] = outcome
    state["results"][key] = record
    state["active"] = None
    checkpoint(path, state, "receipt", objective=key, outcome=outcome, receipt=record["receipt"])


def inspect_results(path, state, items, signatures):
    done, held, stale = set(), {}, []
    for key, record in state["results"].items():
        intent = record["intent"]
        if signatures.get(key) != intent["signature"]:
            stale.append(key)
            continue
        receipt = fleet.load_state(receipt_path(path, intent))
        fleet.require(fleet.digest(receipt) == record["receipt"], "Changed receipt")
        graph = roadmap._compile(items[key]["package"], planner)
        fleet.require(fleet.digest(graph) == intent["graph"] and
                      receipt["trace"] == replay(graph, intent["fault"]), "Stale simulation trace")
        if record["outcome"] == "simulated":
            done.add(key)
        else:
            held[key] = record["outcome"]
    # Invalidation drops the latest row, never a contract's failure hold.
    for key, signature in signatures.items():
        if signature in state["failures"]:
            held.setdefault(key, state["failures"][signature])
    return done, held, stale


def report(state, plan, done, stale, reason, limit, used, elapsed):
    return dict(version=1, simulated=True, execution_authorized=False, project=state["project"],
                generation=state["generation"], reason=reason, completed=sorted(done),
                active=state["active"], eligible=plan["eligible"] if reason in ("ready", "limit", "paused") else [], blocked=plan["blocked"],
                next_objective=plan["selected"] if reason in ("ready", "limit", "paused") else None, stale=stale, invalidated=state["invalidated"],
                results=state["results"], attempts=state["attempts"], events=state["events"],
                usage=dict(limit=limit, missions=used, elapsed_seconds=round(elapsed, 4),
                           retries=state["retries"], provider_calls=0, tokens=None, spending=0))


def manage(root, request_path, action, limit=3, faults=None, retry=None):
    fleet.require(type(limit) is int and 1 <= limit <= 20, "Limit must be 1–20")
    fleet.require(action in ("run", "pause", "resume", "status", "recover", "abandon"),
                  "Unknown simulation action")
    fleet.require(action in ("run", "resume") or not (faults or retry),
                  "Faults and retries are only available on run or resume")
    root = project.location(root)
    path, identity = paths(root)
    signal = path.with_suffix(".pause")
    if action == "pause":
        fleet.require(path.exists(), "No simulation to pause")
        signal.touch(mode=0o600, exist_ok=True)
        return dict(simulated=True, execution_authorized=False, reason="pause requested")
    start = time.monotonic()
    used = 0
    faults = dict(faults or {})
    with fleet.locked(path):
        request, revision = project.load_request(project.location(request_path))
        state = (fleet.load_state(path) if path.exists() else
                 initial(identity, root, request["id"]))
        fleet.require((state.get("kind"), state["identity"], state["root"], state["project"])
                      == (KIND, identity, str(root.resolve()), request["id"]), "Wrong simulation")
        if not path.exists():
            fleet.require(action == "run", "Start a simulation first")
        while True:
            current, digest = project.load_request(project.location(request_path))
            fleet.require(digest == revision, "Request changed during simulation")
            observed, audit, items, signatures = snapshot(root, current)
            fleet.require(all(k in items and v in ROUTES for k, v in faults.items()), "Invalid fault")
            if state["active"] and action == "recover":
                fleet.require(receipt_path(path, state["active"]).exists(),
                              "Outcome unknown. No receipt; use abandon for this simulation only.")
                reconcile(path, state)
            unknown = [k for k, row in state["results"].items() if row["outcome"] == "unknown"]
            if action == "abandon":
                intent = state["active"]
                if intent:
                    fleet.require(not receipt_path(path, intent).exists(), "Recover the receipt first")
                    state["active"] = None
                else:
                    fleet.require(len(unknown) == 1, "No unknown simulation to abandon")
                    intent = state["results"].pop(unknown.pop())["intent"]
                checkpoint(path, state, "abandoned", objective=intent["objective"],
                           attempt=intent["attempt"])
                action = "status"
            done, held, stale = inspect_results(path, state, items, signatures)
            if unknown:
                fleet.require(not retry, "Abandon the unknown simulation first")
            if not unknown and not state["active"] and action in ("run", "resume"):
                for key in stale:
                    previous = state["results"].pop(key)
                    state["invalidated"].append(dict(objective=key, receipt=previous["receipt"]))
                if stale:
                    checkpoint(path, state, "invalidate", objectives=stale)
                if action == "resume":
                    signal.unlink(missing_ok=True)
                    state["paused"] = False
                    checkpoint(path, state, "resumed")
                    action = "run"
                if signal.exists() and not state["paused"]:
                    state["paused"] = True
                    checkpoint(path, state, "paused")
                if retry and not state["paused"]:
                    fleet.require(held.get(retry) in ("provider", "defect", "check", "review", "conflict"),
                                  "No known failure eligible for manual simulation retry")
                    fleet.require(signatures[retry] not in state["retry_spent"],
                                  "Simulation retry exhausted")
                    held.pop(retry)
                    for other in items.keys() - done - {retry}:
                        held.setdefault(other, "Deferred during retry")
            plan = roadmap._evaluate(current, observed, audit, root, done, held)
            fleet.require(not plan["issues"], "Source coverage changed")
            key = plan["selected"]
            if state["active"]:
                reason = "recovery required"
            elif unknown:
                reason = "unknown outcome"
            elif state["paused"] or signal.exists():
                reason = "paused"
            elif not key:
                reason = "complete" if len(done) == len(items) else "blocked"
            elif action in ("status", "recover"):
                reason = "ready"
            elif used >= limit:
                reason = "limit"
            else:
                signature = signatures[key]
                fleet.require((signature in state["failures"]) == bool(retry)
                              and (not retry or (key == retry and signature not in state["retry_spent"])),
                              "Invalid retry admission")
                graph = plan["graph"]
                fault = faults.get(key)
                fleet.require(fault != "conflict" or any(t["kind"] == "integrate" for t in graph["tasks"]),
                              "Conflict requires a simulated integration")
                attempt = state["attempts"].get(key, 0) + 1
                state["attempts"][key] = attempt
                state["active"] = dict(objective=key, attempt=attempt, revision=revision,
                    signature=signature, retry=bool(retry), graph=fleet.digest(graph), fault=fault,
                    generation=state["generation"] + 1, dependencies=items[key]["requires"])
                checkpoint(path, state, "intent", objective=key, attempt=attempt)
                retry = None
                used += 1
                dispatch(path, state["active"], graph)
                reconcile(path, state)
                continue
            if not path.exists():
                checkpoint(path, state, "initialized")
            return report(state, plan, done, stale, reason, limit, used, time.monotonic() - start)


def markdown(result):
    lines = ["# Project simulation", "", "Offline simulation only. No execution authority.",
             "", "Stop reason: " + result["reason"]]
    if "generation" not in result:
        return "\n".join(lines)
    lines += ["Generation: " + str(result["generation"]),
              "Next objective: " + (result["next_objective"] or "none"),
              "Simulated completions: " + (", ".join(result["completed"]) or "none"),
              "Eligible: " + (", ".join(result["eligible"]) or "none"),
              "Blocked: " + (", ".join(result["blocked"]) or "none"),
              "Stale: " + (", ".join(result["stale"]) or "none"),
              "Active: " + (result["active"] or {}).get("objective", "none"),
              *[f"- {key}: {', '.join(reasons)}" for key, reasons in result["blocked"].items()],
              "", "| Objective | Attempt | Simulated outcome | Escalate to |",
              "|---|---:|---|---|"]
    for key, row in sorted(result["results"].items()):
        outcome = "stale" if key in result["stale"] else row["outcome"]
        lines.append(f"| {key} | {row['intent']['attempt']} | {outcome} | {row['owner'] or '—'} |")
    lines.append("\nMissions this call: {missions}/{limit}. Total retries: {retries}. "
                 "Provider calls: 0. Spend: $0. Tokens: unknown.".format(**result["usage"]))
    return "\n".join(lines)


def main():
    parser = project.Parser(description=__doc__)
    parser.add_argument("action", choices=("run", "pause", "resume", "status", "recover", "abandon"))
    parser.add_argument("root", type=Path)
    parser.add_argument("request", type=Path)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--fault", action="append", default=[], metavar="ID:TYPE")
    parser.add_argument("--retry", metavar="ID")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    try:
        faults = dict(pair.split(":", 1) for pair in args.fault)
        fleet.require(len(faults) == len(args.fault), "Duplicate fault")
        result = manage(args.root, args.request, args.action, args.limit, faults, args.retry)
        print(markdown(result) if args.markdown else project.encode(result), end="\n")
    except (project.Problem, fleet.GateError) as exc:
        parser.exit(1, f"Simulation blocked: {exc}\n")
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        parser.exit(1, "Simulation blocked: check the request, paths and simulation records.\n")


if __name__ == "__main__":
    main()
