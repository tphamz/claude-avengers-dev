"""Restricted one-request worker for a single typed source repair. Started by source-worker.py.

Reads one bounded JSON request on stdin after entering the OS sandbox. It treats source as
bytes only: no import, eval, exec, tools or file access. It has no authority to apply a change.
"""
import argparse
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

FIXTURE = (Path(__file__).resolve().parents[1]
           / "plugins/codex/skills/avengers-project/scripts/fixture_worker.py")
spec = importlib.util.spec_from_file_location("fixture_worker", FIXTURE)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

TARGET = "test_smoke.py"
BEFORE = b"def test_smoke():\n    assert 2 + 2 == 5\n"
MAX_REQUEST = 4096
FIELDS = {"op", "version", "file", "before", "after", "before_sha256", "after_sha256"}
SECRET_WORDS = ("TOKEN", "KEY", "SECRET", "CREDENTIAL")


def check(condition):
    if not condition:
        raise ValueError("Rejected request")


def unique(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def pinned(request, side):
    check(type(request[side]) is str)
    data = request[side].encode("ascii")
    check(hashlib.sha256(data).hexdigest() == request[side + "_sha256"])
    return data


def repair(request):
    """Reduce the proposed source to one typed replacement, or reject it."""
    check(set(request) == FIELDS and type(request["version"]) is int and request["version"] == 1
          and request["file"] == TARGET)
    before, after = pinned(request, "before"), pinned(request, "after")
    check(before == BEFORE and len(after) == len(before))
    changed = [i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]]
    check(len(changed) == 1)
    at = changed[0]
    check(before[at:at + 1] == b"5" and after[at:at + 1] == b"4")
    return dict(version=1, file=TARGET, offset=at, old="5", new="4",
                before_sha256=request["before_sha256"], after_sha256=request["after_sha256"])


def closed(fd):
    try:
        os.read(fd, 1)
    except OSError as exc:
        return exc.errno == errno.EBADF
    return False


def fork():
    if os.fork() == 0:
        os._exit(0)


def probe(request):
    check(set(request) == {"op", "path", "fd"} and type(request["path"]) is str
          and type(request["fd"]) is int)
    path = request["path"]
    read, write, network, credential = fixture.probe(path)
    return dict(
        read=read, write=write, network=network,
        create=fixture.denied(lambda: os.open(path + ".new", os.O_CREAT | os.O_WRONLY, 0o600)),
        fork=fixture.denied(fork),
        spawn=fixture.denied(lambda: os.posix_spawn("/usr/bin/true", ["true"], {})),
        credential=credential and not any(word in key for key in os.environ for word in SECRET_WORDS),
        descriptor=closed(request["fd"]))


def receive():
    data = b""
    while len(data) <= MAX_REQUEST:
        chunk = os.read(0, MAX_REQUEST + 1 - len(data))
        if not chunk:
            return data
        data += chunk
    raise ValueError("Request too large")


def serve():
    hashlib.sha256(b"").hexdigest()  # load the implementation while files are readable
    fixture.restrict()
    request = json.loads(receive().decode("ascii"), object_pairs_hook=unique)
    check(type(request) is dict and request.get("op") in ("repair", "probe"))
    result = repair(request) if request["op"] == "repair" else probe(request)
    return json.dumps(result, sort_keys=True, separators=(",", ":")).encode("ascii")


def main():
    if len(sys.argv) > 1:
        argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        os.write(1, serve())
    except BaseException:
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
