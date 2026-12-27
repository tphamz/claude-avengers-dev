"""Checks the capability matrix in docs/PROVIDER-INDEPENDENCE.md (stdlib unittest).

Every capability and mode must be present, a `tested` cell must name an existing test
method, and a `partial` or `missing` cell must name a milestone from the milestone table.
Test files are parsed with `ast`, never imported. Whether a named test really supports
the claim is a question for the reviewer.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/PROVIDER-INDEPENDENCE.md"
MATRIX_HEADER = ["Capability", "Claude-only", "Codex-only", "Hybrid", "Live evidence"]
MODES = MATRIX_HEADER[1:4]
STATUSES = ("tested", "available", "partial", "missing")
CAPABILITIES = [
    "Fleet graph run",
    "Fleet review adapter",
    "Fleet squad and routing",
    "Fleet resource limits",
    "Single-mission harness",
    "Project planning and supervision",
    "Project loop (notes only)",
    "SDD",
    "BMAD",
    "Feature and bug-fix flow",
    "Equipment",
    "MD workstation",
    "Workflow selection across methods",
    "Checkpoint and resume",
    "Session start and project context",
]
MILESTONES = [f"M{n}" for n in range(1, 10)]


def table(text: str, first_header: str) -> list[list[str]]:
    """Rows, header included, of the table whose first header cell is `first_header`."""
    rows: list[list[str]] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if rows or cells[0] == first_header:
            rows.append(cells)
    return [row for row in rows if not all(re.fullmatch(r":?-+:?", cell) for cell in row)]


def resolves(name: str) -> bool:
    """Whether `module.Class.test_method` is defined in tests/, without importing it."""
    parts = name.split(".")
    if len(parts) != 3 or not parts[2].startswith("test_"):
        return False
    path = ROOT / "tests" / (parts[0] + ".py")
    if not path.is_file():
        return False
    return any(isinstance(node, ast.ClassDef) and node.name == parts[1]
               and any(isinstance(item, ast.FunctionDef) and item.name == parts[2] for item in node.body)
               for node in ast.parse(path.read_text(encoding="utf-8")).body)


def check_cell(cell: str, milestones: list[str]) -> list[str]:
    match = re.match(r"`(\w+)`", cell)
    if match is None or match.group(1) not in STATUSES:
        return [f"unknown status in {cell!r}"]
    status, detail = match.group(1), cell[match.end():]
    if status == "tested":
        names = re.findall(r"`([^`]+)`", detail)
        return [f"no such test: {name}" for name in names if not resolves(name)] or (
            [] if names else ["tested without a test name"])
    if status in ("partial", "missing"):
        named = re.findall(r"\bM\d+\b", detail)
        return [f"unknown milestone: {name}" for name in named if name not in milestones] or (
            [] if named else [f"{status} without a milestone"])
    return []


def check_document(text: str) -> list[str]:
    milestones = [row[0].strip("*") for row in table(text, "#")[1:]]
    problems = [] if milestones == MILESTONES else [f"milestone table lists {milestones}"]
    matrix = table(text, "Capability")
    if not matrix or matrix[0] != MATRIX_HEADER:
        return problems + ["matrix header must be " + " | ".join(MATRIX_HEADER)]
    names = [row[0] for row in matrix[1:]]
    if names != CAPABILITIES:
        problems.append(f"matrix lists {names}")
    for row in matrix[1:]:
        if len(row) != len(MATRIX_HEADER) or not row[-1]:
            problems.append(f"{row[0]}: every column needs a value")
            continue
        for mode, cell in zip(MODES, row[1:4]):
            problems += [f"{row[0]}, {mode}: {problem}" for problem in check_cell(cell, milestones)]
    return problems


class ProviderIndependence(unittest.TestCase):
    def setUp(self) -> None:
        self.text = DOC.read_text(encoding="utf-8")

    def assertProblem(self, old: str, new: str, expected: str) -> None:
        self.assertIn(old, self.text)
        self.assertIn(expected, "\n".join(check_document(self.text.replace(old, new, 1))))

    def test_matrix_is_complete_and_resolves(self) -> None:
        self.assertEqual(check_document(self.text), [])

    def test_made_up_test_is_reported(self) -> None:
        real = "test_fleet.FleetTests.test_exclusive_resource_and_nonblocking_work"
        for fake in ("test_fleet.FleetTests.test_made_up", "test_fleet.NoSuchClass.test_made_up",
                     "test_no_such_module.FleetTests.test_made_up", "test_fleet.FleetTests.fake_agent"):
            with self.subTest(fake):
                self.assertProblem(real, fake, "no such test: " + fake)
        self.assertProblem(f"`tested`: `{real}`", "`tested`", "tested without a test name")

    def test_unknown_or_absent_milestone_is_reported(self) -> None:
        self.assertProblem("`missing` (M8)", "`missing` (M10)", "BMAD, Codex-only: unknown milestone: M10")
        self.assertProblem("`partial` (M8)", "`partial`", "BMAD, Hybrid: partial without a milestone")
        self.assertProblem("| **M8** |", "| **M18** |", "BMAD, Codex-only: unknown milestone: M8")

    def test_missing_row_mode_or_status_is_reported(self) -> None:
        self.assertProblem("| Equipment |", "| Gear |", "matrix lists")
        self.assertProblem("| Claude-only | Codex-only |", "| Claude-only |", "matrix header")
        self.assertProblem("| SDD | `available` |", "| SDD | `done` |", "SDD, Claude-only: unknown status")


if __name__ == "__main__":
    unittest.main()
