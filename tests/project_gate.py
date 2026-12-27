"""Fleet integration test adapter. Never import code from a worktree."""
import importlib.util
from pathlib import Path
import sys

TOOL = Path(__file__).resolve().parents[1] / "tools/project-containment.py"
spec = importlib.util.spec_from_file_location("project_containment", TOOL)
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
DEFECT = lab.EXPECTED["spans"].replace("start + length]", "start + length - 1]").encode("ascii")


def candidate(node, repair):
    attempt = 2 if repair else 1
    raw = lab.exchange(lab.make_request(node, attempt, {}))
    try:
        return lab.verify(node, attempt, {}, raw).encode("ascii")
    except lab.CandidateRejected:
        # Only the test's known bad bytes may enter the rejected Git commit.
        if node != "spans" or repair or lab.parse(raw)["source"].encode("ascii") != DEFECT:
            raise
        return DEFECT


def is_defect(work):
    return (work / "spans.py").read_bytes() == DEFECT


def check(node):
    lab.probe()
    parents = {}
    for name in lab.PARENTS[node] or (node,):
        path = Path(name + ".py")
        expected = lab.EXPECTED[name]
        if path.is_symlink() or not path.is_file() or path.read_bytes() != expected.encode("ascii"):
            sys.exit("Unverified source")
        if name != node:
            parents[name] = expected
    attempt = 2 if node == "spans" else 1
    raw = lab.exchange(lab.make_request(node, attempt, parents))
    lab.verify(node, attempt, parents, raw)


if __name__ == "__main__":
    check(sys.argv[1])
