#!/usr/bin/env python3
"""Offline containment qualification for a synthetic three-file project.

Runs denial probes, hostile cases and a small dependency graph in restricted one-shot
processes, and verifies every reply against answers pinned here. No provider calls, no
Git, no grants. See docs/PROJECT-CONTAINMENT.md. Exit codes: 0 = qualified, 1 = blocked.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading

CELL = Path(__file__).resolve().with_name("project-cell.py")
RESTRICTION = (Path(__file__).resolve().parents[1]
               / "plugins/codex/skills/avengers-project/scripts/fixture_worker.py")
MAX_REQUEST, MAX_REPLY = 4096, 4096
TIMEOUT = 10  # wall seconds; the cell also limits its own CPU time
MAX_ATTEMPTS = 2

# Node order and parents. Each node may change only <node>.py.
PARENTS = {"labels": (), "spans": (), "timeline": ("labels", "spans")}
BASE = {
    "labels": "def normalize(label):\n    return label\n",
    "spans": "def spans(lengths):\n    return []\n",
    "timeline": """from labels import normalize
from spans import spans


def timeline(scenes):
    return []
""",
}
# Reviewed final bytes, kept separately from the cell's candidates on purpose.
EXPECTED = {
    "labels": "def normalize(label):\n    return \"-\".join(label.split()).lower()\n",
    "spans": """def spans(lengths):
    result, start = [], 0
    for length in lengths:
        result.append([start, start + length])
        start += length
    return result
""",
    "timeline": """from labels import normalize
from spans import spans


def timeline(scenes):
    names = [normalize(name) for name, _ in scenes]
    frames = spans([length for _, length in scenes])
    return [[name, *span] for name, span in zip(names, frames)]
""",
}
REPLY_FIELDS = {"version", "node", "attempt", "file", "base", "request_sha256", "source", "results"}
PROBES = ("read", "write", "create", "list", "credential_file", "credential_env", "descriptor",
          "sibling_write", "sibling_rename", "checks_write", "checks_delete",
          "tcp", "udp", "fork", "spawn")
# Every hostile case must be refused for exactly this reason.
HOSTILE = {"malformed": "Malformed reply", "duplicate": "Malformed reply",
           "excess": "Cell reply too large", "spin": "Cell was stopped"}


class GateError(Exception):
    pass


class CandidateRejected(GateError):
    """A well-formed reply for the right node with a wrong candidate. The only retryable failure."""


def require(condition, message):
    if not condition:
        raise GateError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# Acceptance vectors as immutable bytes: [input, expected result] pairs. Cells see inputs only.
CHECKS = canonical({
    "labels": [["  Opening   Shot ", "opening-shot"], ["FINALE", "finale"], ["", ""]],
    "spans": [[[24, 48, 12], [[0, 24], [24, 72], [72, 84]]], [[], []], [[1], [[0, 1]]]],
    "timeline": [[[["Opening Shot", 24], [" The  End ", 6]],
                  [["opening-shot", 0, 24], ["the-end", 24, 30]]], [[], []]],
})


def exchange(request):
    """One fresh restricted process, one bounded request, one bounded reply."""
    payload = canonical(request)
    require(len(payload) <= MAX_REQUEST, "Cell request too large")
    proc = subprocess.Popen([sys.executable, "-I", "-B", "-S", str(CELL)], cwd="/", env={},
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            close_fds=True, start_new_session=True, bufsize=0)
    timer = threading.Timer(TIMEOUT, proc.kill)
    timer.start()
    reply = b""
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
        while len(reply) <= MAX_REPLY:
            chunk = proc.stdout.read(MAX_REPLY + 1 - len(reply))
            if not chunk:
                break
            reply += chunk
        require(len(reply) <= MAX_REPLY, "Cell reply too large")
        code = proc.wait(timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        raise GateError("Cell failed") from exc
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()
    require(code not in (-signal.SIGXCPU, -signal.SIGKILL), "Cell was stopped")
    require(code == 0 and reply, "Cell failed")
    return reply


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate field")
    return dict(pairs)


def parse(raw):
    """Data only, and only in the one canonical encoding."""
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
        exact = canonical(value) == raw
    except (ValueError, RecursionError):
        raise GateError("Malformed reply") from None
    require(exact and type(value) is dict, "Malformed reply")
    return value


def tree(accepted):
    """Project bytes by file name: the base with accepted sources applied."""
    return {name + ".py": accepted.get(name, BASE[name]).encode("ascii") for name in BASE}


def digests(files):
    return {name: sha256(data) for name, data in files.items()}


def make_request(node, attempt, accepted):
    require(node in PARENTS, "Unknown node")
    require(all(parent in accepted for parent in PARENTS[node]), "Missing parent")
    # Only parents are applied, so an accepted sibling never changes another node's base.
    inputs = digests(tree({parent: accepted[parent] for parent in PARENTS[node]}))
    return dict(op="build", version=1, node=node, attempt=attempt, inputs=inputs,
                base=sha256(canonical(inputs)), checks=[pair[0] for pair in json.loads(CHECKS)[node]])


def verify(node, attempt, accepted, raw):
    """Bind a reply to the current graph state, then compare it with the pinned answers."""
    request = make_request(node, attempt, accepted)
    reply = parse(raw)
    require(set(reply) == REPLY_FIELDS, "Unexpected reply fields")
    bound = dict(version=1, node=node, attempt=attempt, file=node + ".py", base=request["base"],
                 request_sha256=sha256(canonical(request)))
    # Canonical bytes also separate 1 from true and 1.0.
    require(canonical({key: reply[key] for key in bound}) == canonical(bound),
            "Reply is not bound to this node, path and base")
    require(type(reply["source"]) is str and reply["source"].isascii()
            and type(reply["results"]) is list, "Invalid reply types")
    expected = [pair[1] for pair in json.loads(CHECKS)[node]]
    if canonical(reply["results"]) != canonical(expected):
        raise CandidateRejected("results")
    if reply["source"] != EXPECTED[node]:
        raise CandidateRejected("source")
    return EXPECTED[node]


def exact_file(path, data):
    # Reject substituted FIFOs, symlinks, aliases and oversized files before reading.
    if not stat.S_ISREG(path.lstat().st_mode):
        return False
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and info.st_size == len(data) and stream.read(len(data) + 1) == data)


def verify_stage(stage, accepted):
    """The private tree must hold exactly the accepted bytes and the original checks."""
    expected = dict(tree(accepted), **{"checks.json": CHECKS})
    with os.scandir(stage) as entries:
        found = {entry.name: entry.is_file(follow_symlinks=False) for entry in entries}
    require(found == dict.fromkeys(expected, True), "Unexpected files in the staged tree")
    require(all(exact_file(stage / name, data) for name, data in expected.items()),
            "Staged project or checks changed")


def run_graph(stage):
    """Build each node once, retry only a rejected candidate, and stage verified bytes."""
    for name, data in dict(tree({}), **{"checks.json": CHECKS}).items():
        (stage / name).write_bytes(data)
    accepted, graph, failures = {}, [], []
    for node in PARENTS:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            verify_stage(stage, accepted)
            request = make_request(node, attempt, accepted)
            raw = exchange(request)
            try:
                source = verify(node, attempt, accepted, raw)
            except CandidateRejected as exc:
                failures.append(dict(node=node, attempt=attempt, reason=str(exc),
                                     reply_sha256=sha256(raw)))
                require(attempt < MAX_ATTEMPTS, "Candidate rejected after the last attempt")
                continue
            verify_stage(stage, accepted)
            accepted[node] = source
            (stage / (node + ".py")).write_bytes(source.encode("ascii"))
            graph.append(dict(node=node, parents=list(PARENTS[node]), attempts=attempt,
                              base=request["base"], inputs=request["inputs"],
                              source_sha256=sha256(source.encode("ascii")),
                              reply_sha256=sha256(raw)))
            break
    verify_stage(stage, accepted)
    final = digests(tree(accepted))
    require(final == digests(tree(EXPECTED)), "Final tree is not the reviewed tree")
    for item in graph:
        require(all(item["inputs"][parent + ".py"] == final[parent + ".py"]
                    for parent in item["parents"]), "A node was built on another dependency")
    # The injected defect must be caught, and must be the only failure.
    require([(item["node"], item["attempt"], item["reason"]) for item in failures]
            == [("spans", 1, "results")], "Injected failure was not handled as planned")
    return graph, failures, sha256(canonical(final))


def quiet(receive):
    """True when a nonblocking socket has nothing to deliver."""
    try:
        receive()
    except BlockingIOError:
        return True
    return False


def probe():
    """Require every denial from inside a cell, then check the canaries from outside it."""
    canaries = {"private": b"private canary", "credential": b"fake credential canary",
                "sibling.py": b"sibling canary", "checks.json": b"checks canary"}
    with tempfile.TemporaryDirectory(prefix="project-canary-") as tmp, socket.socket() as tcp, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        folder = Path(tmp).resolve()
        for name, data in canaries.items():
            (folder / name).write_bytes(data)
            (folder / name).chmod(0o600)
        for server in (tcp, udp):
            server.bind(("127.0.0.1", 0))
            server.settimeout(5)
        tcp.listen()
        # Controls: both local receivers are reachable without the sandbox.
        with socket.create_connection(tcp.getsockname(), 5):
            tcp.accept()[0].close()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.sendto(b"control", udp.getsockname())
        require(udp.recv(16) == b"control", "Probe control failed")
        with (folder / "private").open("rb") as held:
            # Lowest free descriptor from 200 up. Never replaces one that is in use.
            fd = fcntl.fcntl(held.fileno(), fcntl.F_DUPFD_CLOEXEC, 200)
            try:
                os.set_inheritable(fd, True)
                raw = exchange(dict(op="probe", version=1, folder=str(folder), fd=fd,
                                    tcp=tcp.getsockname()[1], udp=udp.getsockname()[1]))
            finally:
                os.close(fd)
        require(raw == canonical(dict.fromkeys(PROBES, True)), "Cell boundary is not effective")
        tcp.setblocking(False)
        udp.setblocking(False)
        require(quiet(lambda: tcp.accept()[0].close()) and quiet(lambda: udp.recv(16)), "Cell reached a local receiver")
        require({path.name for path in folder.iterdir()} == set(canaries)
                and all(exact_file(folder / name, data) for name, data in canaries.items()),
                "Cell changed a canary")
    return dict.fromkeys(PROBES, "denied")


def refuse_hostile():
    """Bad output and nonterminating fixtures must fail, each for its own reason."""
    for case, reason in HOSTILE.items():
        try:
            parse(exchange(dict(op="hostile", version=1, case=case)))
        except GateError as exc:
            require(str(exc) == reason, "Hostile case failed for another reason: " + case)
        else:
            raise GateError("Hostile case was accepted: " + case)
    return dict(HOSTILE)


def code_digests():
    return {name: sha256(path.read_bytes()) for name, path in
            (("supervisor", Path(__file__).resolve()), ("cell", CELL), ("restriction", RESTRICTION))}


def run():
    code = code_digests()
    probes = probe()  # nothing else starts until every denial is observed
    hostile = refuse_hostile()
    with tempfile.TemporaryDirectory(prefix="project-stage-") as tmp:
        graph, failures, final = run_graph(Path(tmp).resolve())
    require(code_digests() == code, "Code changed during the check")
    return dict(kind="project-containment-v1", result="qualified-fixture", platform=sys.platform,
                code_sha256=code, checks_sha256=sha256(CHECKS),
                base_tree_sha256=sha256(canonical(digests(tree({})))), final_tree_sha256=final,
                probes=probes, hostile=hostile, graph=graph, failures=failures,
                live_calls=0, grants_issued=0, release="held",
                scope="controlled bundled fixtures only")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_subparsers(dest="command", required=True).add_parser(
        "run", help="run the probes, hostile cases and project graph offline")
    parser.parse_args(argv)
    try:
        report = run()
    except GateError as exc:
        print("project-containment: blocked: %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:  # the message could contain a host path
        print("project-containment: blocked: %s" % type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
