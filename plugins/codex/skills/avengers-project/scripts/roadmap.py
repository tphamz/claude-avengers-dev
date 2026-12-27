"""Evaluate proposed objectives without accepting evidence or dispatching work."""
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
import re
import sys

if __package__:
    from . import audit_check
else:
    import audit_check


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _fields(value, required, label, optional=()):
    keys = set(required.split())
    _require(type(value) is dict and keys <= value.keys() <= keys.union(optional),
             f"Missing or unknown {label} fields")


def _text(value):
    return type(value) is str and bool(value.strip()) and "\0" not in value


def _strings(values):
    return type(values) is list and all(map(_text, values))


def _ids(values, label):
    _require(_strings(values) and len(values) == len(set(values)), f"Invalid or duplicate {label}")


def _digest(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def _sources(request, inventory):
    declared = {}
    _require(type(request["sources"]) is list, "Expected source list")
    for source in request["sources"]:
        _fields(source, "id kind path", "source")
        sid = source["id"]
        _require(all(map(_text, source.values())) and sid not in declared,
                 "Invalid or duplicate source")
        _require(source["kind"] in ("product", "architecture", "spec", "decision", "state",
                                     "budget", "workflow", "test", "source"), "Invalid source kind")
        declared[sid] = source

    _require(type(inventory["sources"]) is dict and _strings(inventory["issues"])
             and type(inventory["capabilities"]) is list, "Invalid inventory")
    for capability in inventory["capabilities"]:
        _fields(capability, "name status evidence", "capability")
        _require(_text(capability["name"]) and capability["status"] in
                 ("declared", "located", "validated", "unavailable")
                 and (_text(capability["evidence"]) or _strings(capability["evidence"])),
                 "Invalid capability")
    issues = list(inventory["issues"])
    revisions = {}
    for sid, record in inventory["sources"].items():
        _fields(record, "kind path sha256", "inventory source")
        _require(sid in declared and _digest(record["sha256"]), "Unexpected source or invalid digest")
        if any(record[key] != declared[sid][key] for key in ("kind", "path")):
            issues.append(f"Conflicting inventory identity for {sid}")
        path = declared[sid]["path"]
        if revisions.setdefault(path, record["sha256"]) != record["sha256"]:
            issues.append(f"Conflicting inventory revisions for {sid}")
    return declared, issues


def _supervision(request, objectives, issues):
    mode = None
    checkpoints = []
    if "supervision" not in request:
        issues.append("Unresolved supervision choice")
    else:
        choice = request["supervision"]
        _fields(choice, "mode milestones", "supervision")
        mode = choice["mode"]
        _require(mode in ("human-in-the-loop", "milestone", "autonomous"), "Invalid supervision mode")
        milestones = choice["milestones"]
        _ids(milestones, "milestones")
        _require(set(milestones) <= objectives.keys(), "Unknown milestone")
        if mode == "milestone":
            _require(milestones, "Milestone supervision needs milestones")
            checkpoints = sorted(milestones)
        else:
            # Never silently discard a gate the operator named.
            _require(not milestones, "Milestones require milestone supervision")
            if mode == "human-in-the-loop":
                checkpoints = sorted(objectives)
    # Strictest policy until the audit is verified. See _evaluate.
    return {"requested_mode": mode, "requested_checkpoints": checkpoints,
            "effective_mode": "human-in-the-loop", "checkpoints": sorted(objectives),
            "execution_authorized": False, "restrictions": [], "policy_review": []}


def _resources(values, fleet):
    # Fleet allows custom resource names. Reserve authority fields even for integer counts.
    reserved = {"grant", "grants", "approval", "approvals", "privilege", "privileges",
                "execution-authorized"}
    _require(type(values) is dict and all(
        fleet.slug(key) and key not in reserved and fleet.posint(count)
        for key, count in values.items()), "Invalid resource fields")


def _options(package, fleet):
    version = package.get("version", fleet.GRAPH_VERSION)
    _require(type(version) is int and version == fleet.GRAPH_VERSION, "Invalid package version")
    _require("base_ref" not in package or fleet.valid_ref(package["base_ref"]), "Invalid base_ref")
    _require(fleet.posint(package.get("max_rounds", fleet.MAX_ROUNDS), fleet.MAX_ROUNDS),
             "Invalid max_rounds")
    retries = package.get("warning_retries", 0)
    _require(type(retries) is int and 0 <= retries <= 2, "Invalid warning_retries")
    mode = package.get("mode", "hybrid")
    _require(mode in ("hybrid", "claude", "codex"), "Invalid mode")
    _require(package.get("workflow", "auto") in ("auto", "traditional", "graph"), "Invalid workflow")
    _require(package.get("threat", "auto") in (*fleet.THREATS, "auto"), "Invalid threat")
    _require(package.get("assembly", "auto") in ("auto", "manual"), "Invalid assembly")
    agents = package.get("agents", [])
    _ids(agents, "agents")
    _require(set(agents) <= fleet.ROLES, "Invalid agents")
    routing = package.get("routing", {})
    _fields(routing, "", "routing", fleet.ROLES)
    _require(all(provider in ("claude", "codex") and mode in ("hybrid", provider)
                 for provider in routing.values()), "Invalid routing")
    limits = package.get("limits", {})
    _fields(limits, "", "limits", ("total", "claude", "codex", "builders", "reviewers"))
    _require(all(map(fleet.posint, limits.values())), "Invalid limits")
    _resources(package.get("resources", {}), fleet)


def _package(item, fleet):
    package = item["package"]
    _fields(package, "id objective acceptance units", "package",
            ("version", "base_ref", "mode", "workflow", "threat", "assembly", "agents",
             "routing", "limits", "resources", "max_rounds", "warning_retries", "integration"))
    _require((package["id"], package["objective"], package["acceptance"]) ==
             (item["id"], item["title"], item["acceptance"]), "Package differs from objective")
    _options(package, fleet)
    units = package["units"]
    _require(type(units) is list and units, "Missing package units")
    options = ("check_resources", "repair_on_failure", "equipment", "timeout", "commit_paths", "start")
    for unit in units:
        _fields(unit, "id objective worktree acceptance check_argv", "unit", options + ("depends_on",))
        _require(fleet.slug(unit["id"]) and _strings(unit.get("depends_on", [])), "Invalid unit IDs")
    if "integration" in package:
        _fields(package["integration"], "objective worktree acceptance check_argv", "integration", options)

    for unit in units + ([package["integration"]] if "integration" in package else []):
        _require(_text(unit["objective"]) and _text(unit["worktree"]), "Invalid unit details")
        for field in ("acceptance", "check_argv", "equipment", "commit_paths"):
            _require(_strings(unit.get(field, [])), f"Invalid unit {field}")
        _require(type(unit.get("repair_on_failure", False)) is bool, "Invalid repair_on_failure")
        _require(fleet.posint(unit.get("timeout", 600), 86400), "Invalid timeout")
        _require("start" not in unit or fleet.sha(unit["start"]), "Invalid start")
        _resources(unit.get("check_resources", {}), fleet)


def _mission_modules():
    # The bundled planner uses absolute sibling imports for fleet and harness.
    scripts = Path(__file__).resolve().parents[2] / "avengers-mission" / "scripts"
    sys.path.insert(0, str(scripts))
    try:
        import fleet
        import planner
        return fleet, planner
    finally:
        sys.path.pop(0)


def _compile(package, planner):
    try:
        return planner.compile_plan(deepcopy(package))
    except (planner.GateError, OSError, TypeError, KeyError, RuntimeError) as exc:
        raise ValueError(f"Invalid Fleet package: {exc}") from exc


def plan(request, inventory, audit, *, root):
    """Raise ValueError for invalid schemas. Return blockers for unresolved evidence."""
    return _evaluate(request, inventory, audit, root, set(), {})


GATES = (
    "separate operator approval of the exact Fleet mission",
    "independent review of the exact commit",
    "passing acceptance checks",
    "final operator acceptance",
    "native project and workflow gates",
)
ACTIONS = {
    "policy_review": "Review the grouped source lines against the governing policy and prior decisions. "
                     "Keep stricter gates. Ask the owner only for unresolved decisions requiring their authority. "
                     "Reassess after any authorized change. Only the manual preview is available during review.",
    "checkpoint": "Ask the owner for the routine checkpoint on the listed objective before further planning.",
    "blocked": "Resolve issues and blocked evidence, then reassess.",
    "ready_dry_plans": "Inspect the listed dry plans locally in order. No routine checkpoint applies to them. "
                       "This is not permission to run them.",
}


def prepare(request, inventory, audit, *, root):
    """Add an ordered local batch of dry graphs to plan(). Nothing is dispatched."""
    result = plan(request, inventory, audit, root=root)
    policy = result["supervision"]
    packages = {item["id"]: item["package"] for item in request["objectives"]}
    # A finding is a source location, not a separate request for a human decision.
    groups = {}
    for row in policy["policy_review"]:
        key = row["label"], row["category"]
        groups.setdefault(key, {}).setdefault(row["source"], []).append(row["line"])
    batch = []
    stopped = None
    if result["issues"]:
        reason = "blocked"
    elif policy["policy_review"]:
        reason = "policy_review"
    else:
        reason = "blocked" if result["blocked"] else "all_planned"
        _, planner = _mission_modules()
        for oid in result["eligible"]:
            if oid in policy["checkpoints"]:
                reason, stopped = "checkpoint", oid
                break
            try:
                graph = (deepcopy(result["graph"]) if oid == result["selected"]
                         else _compile(packages[oid], planner))
            except ValueError:
                # The first eligible package already compiled in plan().
                reason, stopped = "invalid_package", oid
                break
            batch.append({"objective": oid, "graph": graph})
    if batch:
        action, targets = "ready_dry_plans", [row["objective"] for row in batch]
    elif reason in ("policy_review", "checkpoint"):
        action, targets = reason, [stopped] if stopped is not None else []
    else:
        action, targets = "blocked", sorted(result["blocked"])
    result["planning"] = {
        "review_groups": [{"label": label, "category": category, "lines_by_source": sources}
                          for (label, category), sources in sorted(groups.items())],
        "scope": "local dry planning only", "execution_authorized": False, "batch": batch,
        "next_action": {"kind": action, "objectives": targets, "instruction": ACTIONS[action]},
        "stop": {"reason": reason, "objective": stopped}, "gates": list(GATES)}
    return result


def _evaluate(request, inventory, audit, root, completed, held):
    """Only the offline simulator supplies reconciled synthetic dependencies."""
    _fields(request, "version id sources objectives", "request", ("supervision",))
    _fields(inventory, "version sources statuses capabilities issues", "inventory")
    for data, version in ((request, 1), (inventory, 2)):
        _require(type(data["version"]) is int and data["version"] == version, "Unsupported schema version")
    _require(_text(request["id"]) and type(request["objectives"]) is list, "Invalid project")
    declared, issues = _sources(request, inventory)
    fleet, planner = _mission_modules()
    objectives = {}
    revisions = {}
    blocked = {}
    if not request["objectives"]:
        issues.append("No objectives supplied")
    for item in request["objectives"]:
        _fields(item, "id title requires priority inputs acceptance status package", "objective")
        oid = item["id"]
        _require(_text(oid) and oid not in objectives and _text(item["title"]),
                 "Invalid or duplicate objective")
        objectives[oid] = item
        _ids(item["requires"], "dependencies")
        _require(type(item["priority"]) is int and item["status"] in ("pending", "blocked", "reported"),
                 f"Invalid priority or status for {oid}")
        _require(_strings(item["acceptance"]) and item["acceptance"], f"Missing criteria for {oid}")
        _package(item, fleet)
        reasons = []
        if item["status"] == "reported":
            reasons.append("Reported completion awaits verification")
        elif item["status"] == "blocked":
            reasons.append("Explicitly blocked")
        _require(type(item["inputs"]) is dict, f"Invalid inputs for {oid}")
        if not item["inputs"]:
            reasons.append("Missing evidence")
        _require(all(map(_text, item["inputs"])), f"Invalid source ID for {oid}")
        for sid, expected in sorted(item["inputs"].items()):
            _require(_digest(expected), f"Invalid evidence for {oid}")
            record = inventory["sources"].get(sid)
            if not record:
                reasons.append(f"Missing source {sid}")
            elif record["sha256"] != expected:
                reasons.append(f"Stale source {sid}")
            if sid in declared:
                path = declared[sid]["path"]
                if revisions.setdefault(path, expected) != expected:
                    issues.append(f"Conflicting source revisions for {sid}")
        if reasons:
            blocked[oid] = reasons

    dependencies = {oid: item["requires"] for oid, item in objectives.items()}
    for oid, deps in dependencies.items():
        _require(set(deps) <= objectives.keys(), f"Missing dependency for {oid}")
        outstanding = set(deps) - completed
        if outstanding:
            blocked.setdefault(oid, []).append("Unverified dependencies: " + ", ".join(sorted(outstanding)))
        if oid in held:
            blocked.setdefault(oid, []).append(held[oid])
    try:
        TopologicalSorter(dependencies).prepare()
    except CycleError as exc:
        raise ValueError("Objective dependency cycle") from exc

    supervision = _supervision(request, objectives, issues)
    # A preference is never a grant. Even unused rule sources apply globally.
    if not issues:
        issues.extend(audit_check.check(root, request["sources"],
                                        supervision["requested_mode"], inventory, audit))
    if not issues:
        supervision["restrictions"] = [
            {"source": row["source"], "line": row["line"],
             "label": label, "category": row["category"]}
            for label in audit_check.CATEGORIES for row in audit[label]
        ]
        # Routine checkpoints follow the owner's mode. Conflicts and unresolved
        # clauses are a separate hold that no mode can clear.
        supervision.update(
            effective_mode=supervision["requested_mode"],
            checkpoints=list(supervision["requested_checkpoints"]),
            policy_review=[dict(row) for row in supervision["restrictions"]
                           if row["label"] in ("conflicts", "unresolved")])
    if issues:
        for oid in objectives:
            blocked.setdefault(oid, []).extend(issues)
    eligible = sorted(objectives.keys() - blocked.keys() - completed, key=lambda oid: (-objectives[oid]["priority"], oid))
    selected = eligible[0] if eligible else None
    graph = _compile(objectives[selected]["package"], planner) if selected else None
    return {"version": 2, "manual_dry_run": True, "eligible": eligible, "blocked": blocked, "selected": selected,
            "graph": graph, "issues": issues, "supervision": supervision}
