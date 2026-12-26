#!/usr/bin/env python3
"""Compile explicit reviewed work packages into a fleet graph; no execution."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fleet import GateError, normalize, require, slug


def compile_plan(plan):
    """The planner proposes units; software generates every mandatory gate.

    Native SDD/BMAD stories may be described as immutable work packages, but this
    does not change or archive their native workflow state.
    """
    require(isinstance(plan, dict), "Plan must be an object")
    allowed = {"id", "objective", "acceptance", "mode", "workflow", "threat", "assembly",
               "agents", "routing", "limits", "resources", "max_rounds", "warning_retries", "units", "integration",
               "version", "base_ref"}
    require(set(plan) <= allowed, "Unknown plan field")
    units = plan.get("units")
    require(isinstance(units, list) and 0 < len(units) <= 100, "Expected 1–100 work packages")
    ids = set()
    for u in units:
        require(isinstance(u, dict) and slug(u.get("id")) and len(u["id"]) <= 48,
                "Invalid work package id")
        require(u["id"] not in ids and u["id"] != "integration", "Duplicate/reserved work package id")
        ids.add(u["id"])
    tasks = []

    def chain(u, integration=False):
        allowed_fields = {"id", "objective", "worktree", "acceptance", "depends_on", "check_argv",
                          "check_resources", "repair_on_failure", "equipment", "timeout", "commit_paths", "start"}
        require(set(u) <= allowed_fields, "Unknown work package field")
        name = u["id"]
        deps = u.get("depends_on", [])
        require(isinstance(deps, list) and all(isinstance(d, str) and d in ids for d in deps),
                f"Unknown work package prerequisite: {name}")
        base = {"id": name, "kind": "integrate" if integration else "build",
                "objective": u.get("objective"), "worktree": u.get("worktree"),
                "acceptance": u.get("acceptance"), "depends_on": [d+"-check" for d in deps],
                "timeout": u.get("timeout", 600)}
        for field in ("commit_paths", "start"):
            if field in u:
                base[field] = u[field]
        if not integration:
            base.update(role="thor", equipment=u.get("equipment", []))
        else:
            require(not u.get("repair_on_failure") and not u.get("equipment"),
                    "Integration repair requires operator escalation")
        review = {"id": name+"-review", "kind": "review", "role": "captain",
                  "objective": "Independently review exact committed candidate and acceptance criteria",
                  "worktree": u.get("worktree"), "target": name, "depends_on": [name],
                  "timeout": u.get("timeout", 600)}
        check = {"id": name+"-check", "kind": "check", "objective": "Execute approved acceptance checks",
                 "worktree": u.get("worktree"), "target": name, "depends_on": [review["id"]],
                 "argv": u.get("check_argv"), "resources": u.get("check_resources", {}),
                 "repair_on_failure": u.get("repair_on_failure", False), "timeout": u.get("timeout", 600)}
        return [base, review, check]

    for u in units:
        tasks.extend(chain(u))
    integration = plan.get("integration")
    if len(units) > 1 or integration is not None:
        require(isinstance(integration, dict) and "id" not in integration and "depends_on" not in integration,
                "Multiple units require a separate integration worktree and executable check")
        tasks.extend(chain({**integration, "id": "integration", "depends_on": [u["id"] for u in units]}, True))
    graph = {k: v for k, v in plan.items() if k not in ("units", "integration")}
    graph["tasks"] = tasks
    # Return effective, validated graph; fleet.init independently revalidates it.
    return normalize(graph)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compile_plan(json.loads(args.plan.read_text())), indent=2))
    except (GateError, OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Plan blocked: {exc}\n")


if __name__ == "__main__":
    main()
