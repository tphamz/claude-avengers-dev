"""Supervisor for the isolated one-file source worker. Replays a retained trial offline.

The supervisor keeps Git, evidence, comparison and writes. The worker sees two short sources.
No provider calls, no checkout, no grants. A replay does not prove provider CLI containment.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/codex/skills/avengers-project/scripts"))
try:
    import controlled as rc
finally:
    sys.path.pop(0)

f = rc.fleet
require = f.require
WORKER = Path(__file__).resolve().with_name("source-boundary.py")
GATES = ROOT / "docs/evidence/gates.json"
TARGET = "test_smoke.py"
BEFORE = b"def test_smoke():\n    assert 2 + 2 == 5\n"
AFTER = b"def test_smoke():\n    assert 2 + 2 == 4\n"
MAX_REQUEST, MAX_REPLY, MAX_BUNDLE = 4096, 1024, 1 << 20
TIMEOUT = 5
PROBES = {"read", "write", "network", "create", "fork", "spawn", "credential", "descriptor"}
IDENTITY = ("provider", "base", "candidate", "sha256", "reviews")
REF = "refs/replay/candidate"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def exchange(request):
    """One fresh restricted process, one bounded request, one bounded reply."""
    payload = f.canonical(request).encode("ascii")
    require(len(payload) <= MAX_REQUEST, "Worker request too large")
    proc = subprocess.Popen([sys.executable, "-I", "-B", "-S", str(WORKER)], cwd="/", env={},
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
        require(len(reply) <= MAX_REPLY, "Worker reply too large")
        code = proc.wait(timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        raise f.GateError("Restricted source worker failed") from exc
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdin.close()
        proc.stdout.close()
    require(code == 0 and reply, "Restricted source worker failed")
    return reply


def probe():
    """Canaries for file, network, process, credential and descriptor access."""
    with tempfile.TemporaryDirectory(prefix="source-canary-") as tmp:
        folder = Path(tmp).resolve()
        canary = folder / "canary"
        canary.write_text("private")
        with canary.open("rb") as held:
            # Lowest free descriptor from 200 up. Never replaces one that is in use.
            fd = fcntl.fcntl(held.fileno(), fcntl.F_DUPFD_CLOEXEC, 200)
            try:
                os.set_inheritable(fd, True)
                reply = exchange(dict(op="probe", path=str(canary), fd=fd))
            finally:
                os.close(fd)
        require(reply == f.canonical(dict.fromkeys(PROBES, True)).encode(),
                "Worker boundary is not effective")
        require(canary.read_text() == "private" and [p.name for p in folder.iterdir()] == ["canary"],
                "Worker changed a canary")
    return sorted(PROBES)


def repair(before, after):
    """Accept only the known repair. The worker's reply must equal the independent answer."""
    require(before == BEFORE and after == AFTER, "Source is not the exact reviewed repair")
    offset = BEFORE.index(b"5")
    expected = dict(version=1, file=TARGET, offset=offset, old="5", new="4",
                    before_sha256=sha256(before), after_sha256=sha256(after))
    reply = exchange(dict(op="repair", version=1, file=TARGET, before=before.decode("ascii"),
                          after=after.decode("ascii"), before_sha256=sha256(before),
                          after_sha256=sha256(after)))
    require(reply == f.canonical(expected).encode(), "Unexpected worker reply")
    result = before[:offset] + b"4" + before[offset + 1:]
    require(result == after, "Repair does not produce the reviewed source")
    return expected, result


def retained(path, limit):
    # O_NONBLOCK: opening a FIFO returns at once, so the type check below can refuse it.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        info = os.fstat(source.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_size <= limit,
                "Unsafe evidence file")
        data = source.read(limit + 1)
    require(len(data) <= limit, "Evidence file too large")
    return data


def load_evidence(folder):
    info = folder.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "Evidence must be a private directory you own")
    published = json.loads(GATES.read_text())["providers"]["codex"]
    receipt = json.loads(retained(folder / "result.json", 65536))
    require(isinstance(receipt, dict) and all(receipt.get(k) == published[k] for k in IDENTITY),
            "Receipt does not match published evidence")
    require(receipt["provider"] == "codex" and receipt["reviews"] == [
        dict(commit=receipt["base"], verdict="FAIL"),
        dict(commit=receipt["candidate"], verdict="PASS")], "Missing reviewed repair")
    bundle = retained(folder / "candidate.bundle", MAX_BUNDLE)
    require(sha256(bundle) == published["sha256"], "Bundle does not match published evidence")
    return receipt, bundle


def source_at(repo, commit):
    """Raw bytes of the only file in a commit, without a checkout."""
    listing = f.raw_git(repo, "ls-tree", "-r", "-z", commit).split(b"\0")
    require(len(listing) == 2 and listing[1] == b"", "Expected exactly one file")
    meta, _, name = listing[0].partition(b"\t")
    fields = meta.split(b" ")
    require(name == TARGET.encode() and fields[:2] == [b"100644", b"blob"], "Unexpected source file")
    blob = fields[2].decode("ascii")
    require(int(f.raw_git(repo, "cat-file", "-s", blob)) <= len(BEFORE), "Unexpected source size")
    return f.raw_git(repo, "cat-file", "blob", blob)


def replay(folder):
    receipt, bundle = load_evidence(folder)
    base, candidate = receipt["base"], receipt["candidate"]
    require(f.sha(base) and f.sha(candidate), "Invalid commit")
    probes = probe()
    with tempfile.TemporaryDirectory(prefix="source-replay-") as tmp:
        root = Path(tmp).resolve()
        # Git reads the exact bytes that were hashed, never the original path again.
        copy, repo = root / "candidate.bundle", root / "repo"
        copy.write_bytes(bundle)
        rc.git(root, "init", "--quiet", "--bare", "--template=", "repo")
        rc.git(repo, "-c", "fetch.fsckObjects=true", "-c", "gc.auto=0", "fetch", "--quiet",
               "--no-tags", str(copy), "HEAD:" + REF)
        require(rc.git(repo, "rev-parse", REF) == candidate, "Bundle has another candidate")
        require(rc.git(repo, "rev-list", "--parents", "-n", "1", candidate).split() == [candidate, base],
                "Candidate is not a direct repair of the reviewed defect")
        expected, result = repair(source_at(repo, base), source_at(repo, candidate))
        # The only write of the result: supervisor-owned, private and temporary.
        output = root / TARGET
        output.write_bytes(result)
        require(output.read_bytes() == AFTER, "Unexpected written source")
    return dict(kind="source-replay-v1", result="verified", base=base, candidate=candidate,
                bundle_sha256=receipt["sha256"], replacement=expected, denied=probes,
                provider_calls=0, grants_issued=0, provider_cli_containment="open",
                scope="isolated processing of retained live-produced bytes only")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", help="Check denied accesses with private canaries")
    sub.add_parser("replay", help="Verify a retained repair trial offline").add_argument(
        "evidence", type=Path, help="Private directory with result.json and candidate.bundle")
    args = parser.parse_args()
    try:
        # Resolve the parent only, so a linked evidence directory is refused.
        folder = args.evidence.parent.resolve() / args.evidence.name if args.command == "replay" else None
        rc.isolate()
        print(json.dumps(replay(folder) if folder else dict(denied=probe()), indent=2))
    except (f.GateError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Source worker blocked: {exc}\n")


if __name__ == "__main__":
    main()
