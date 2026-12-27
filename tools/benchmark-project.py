"""Offline matched traces. Run with python3 -I -B tools/benchmark-project.py."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_project_simulation import fixture, sim


def trial():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
        root = Path(tmp) / "fixture"
        root.mkdir()
        request = Path(tmp) / "request.json"
        data = fixture(root)
        request.write_text(json.dumps(data))
        rows = []
        for mode in ("serial", "manual_graph", "project"):
            start = time.monotonic()
            completed = []
            batches = 0
            if mode == "project":
                result = sim.manage(root, request, "run")
                if result["reason"] != "complete":
                    raise RuntimeError(result["reason"])
                completed = result["completed"]
                batches = sum(len(row["trace"]["batches"]) for row in result["results"].values())
            else:
                for item in data["objectives"]:
                    if not set(item["requires"]) <= set(completed):
                        raise RuntimeError("Invalid fixture order")
                    graph = sim.roadmap._compile(item["package"], sim.planner)
                    trace = sim.replay(graph, None)
                    batches += len(trace["tasks"] if mode == "serial" else trace["batches"])
                    completed.append(item["id"])
            if sorted(completed) != ["alpha", "beta", "join"]:
                raise RuntimeError("Incomplete comparison")
            rows.append(dict(mode=mode, completed=completed, modeled_batches=batches,
                             modeled_starts=1 if mode == "project" else len(completed),
                             harness_seconds=time.monotonic() - start))
        return rows


if __name__ == "__main__":
    print(json.dumps(dict(offline=True, provider_calls=0, tokens=None, human_actions=None,
                          trials=[trial() for _ in range(5)]), indent=2))
