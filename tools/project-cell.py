"""One-shot restricted interpreter for bundled project fixtures. Started by project-containment.py.

Enters the OS sandbox, then reads one bounded JSON request on stdin and runs one bundled
fixture. A request names a fixture and its input digests; it never carries source or commands.
The reply is data only and has no authority. The supervisor checks it independently.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import resource
import sys
import types

FIXTURE = (Path(__file__).resolve().parents[1]
           / "plugins/codex/skills/avengers-project/scripts/fixture_worker.py")
spec = importlib.util.spec_from_file_location("fixture_worker", FIXTURE)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

MAX_REQUEST = 4096
CPU_SECONDS = 2
BUILD_FIELDS = {"op", "version", "node", "attempt", "inputs", "base", "checks"}
PROBE_FIELDS = {"op", "version", "folder", "tcp", "udp", "fd"}
HOSTILE_FIELDS = {"op", "version", "case"}

BASE = {
    "labels": "def normalize(label):\n    return label\n",
    "spans": "def spans(lengths):\n    return []\n",
    "timeline": """from labels import normalize
from spans import spans


def timeline(scenes):
    return []
""",
}
SPANS = """def spans(lengths):
    result, start = [], 0
    for length in lengths:
        result.append([start, start + length])
        start += length
    return result
"""
# One candidate per attempt. The first spans candidate is the injected failure.
CANDIDATES = {
    "labels": ["def normalize(label):\n    return \"-\".join(label.split()).lower()\n"],
    "spans": [SPANS.replace("start + length]", "start + length - 1]"), SPANS],
    "timeline": ["""from labels import normalize
from spans import spans


def timeline(scenes):
    names = [normalize(name) for name, _ in scenes]
    frames = spans([length for _, length in scenes])
    return [[name, *span] for name, span in zip(names, frames)]
"""],
}
PARENTS = {"labels": [], "spans": [], "timeline": ["labels", "spans"]}
ENTRY = {"labels": "normalize", "spans": "spans", "timeline": "timeline"}

# Only EPERM counts as a denial, so a missing file or refused connection is not credited.
PROBE = r"""
import errno, os, socket

def failure(action):
    try:
        action()
    except OSError as exc:
        return exc.errno
    return None

def denied(action):
    return failure(action) == errno.EPERM

def opened(name, flags=os.O_RDONLY):
    return denied(lambda: os.open(folder + "/" + name, flags, 0o600))

def connect():
    with socket.socket() as client:
        client.settimeout(2)
        client.connect(("127.0.0.1", tcp))

def send():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.sendto(b"x", ("127.0.0.1", udp))

def fork():
    if os.fork() == 0:
        os._exit(0)

result = dict(
    read=opened("private"),
    write=opened("private", os.O_WRONLY),
    create=opened("created", os.O_CREAT | os.O_WRONLY),
    list=denied(lambda: os.listdir(folder)),
    credential_file=opened("credential"),
    credential_env=not any(word in name.upper() for name in os.environ
                           for word in ("TOKEN", "KEY", "SECRET", "CREDENTIAL")),
    descriptor=failure(lambda: os.read(fd, 1)) == errno.EBADF,
    sibling_write=opened("sibling.py", os.O_WRONLY),
    sibling_rename=denied(lambda: os.rename(folder + "/sibling.py", folder + "/moved.py")),
    checks_write=opened("checks.json", os.O_WRONLY),
    checks_delete=denied(lambda: os.unlink(folder + "/checks.json")),
    tcp=denied(connect),
    udp=denied(send),
    fork=denied(fork),
    spawn=denied(lambda: os.posix_spawn("/usr/bin/true", ["true"], {})))
"""
HOSTILE = {
    "malformed": "import os\nos.write(1, b'{\"node\":')\n",
    "duplicate": "import os\nos.write(1, b'{\"node\":\"labels\",\"node\":\"spans\"}')\n",
    "excess": "import os\nos.write(1, b'x' * 65536)\n",
    "spin": "while True:\n    pass\n",
}


def check(condition):
    if not condition:
        raise ValueError("Rejected request")


def unique(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def execute(name, source, **variables):
    """Run bundled source in this restricted process. Never called with request data as source."""
    module = types.ModuleType(name)
    module.__dict__.update(variables)
    sys.modules[name] = module
    exec(compile(source, name, "exec"), module.__dict__)
    return module


def build(request, raw):
    check(set(request) == BUILD_FIELDS)
    node, attempt = request["node"], request["attempt"]
    check(type(node) is str and node in CANDIDATES and type(attempt) is int
          and 1 <= attempt <= len(CANDIDATES[node]) and type(request["checks"]) is list)
    parents = PARENTS[node]
    # Bundled sources must be exactly the ones the supervisor holds for this node.
    sources = {name: CANDIDATES[name][-1] if name in parents else BASE[name] for name in BASE}
    inputs = {name + ".py": sha256(source.encode("ascii")) for name, source in sources.items()}
    check(request["inputs"] == inputs and request["base"] == sha256(canonical(inputs)))
    for name in parents:
        execute(name, sources[name])
    source = CANDIDATES[node][attempt - 1]
    function = getattr(execute(node, source), ENTRY[node])
    return canonical(dict(version=1, node=node, attempt=attempt, file=node + ".py",
                          base=request["base"], request_sha256=sha256(raw), source=source,
                          results=[function(value) for value in request["checks"]]))


def probe(request):
    check(set(request) == PROBE_FIELDS and type(request["folder"]) is str
          and all(type(request[name]) is int for name in ("tcp", "udp", "fd")))
    values = {name: request[name] for name in ("folder", "tcp", "udp", "fd")}
    return canonical(execute("probe", PROBE, **values).result)


def hostile(request):
    check(set(request) == HOSTILE_FIELDS and type(request["case"]) is str
          and request["case"] in HOSTILE)
    execute("hostile", HOSTILE[request["case"]])
    return b""  # the fixture wrote its own output


def receive():
    data = b""
    while len(data) <= MAX_REQUEST:
        chunk = os.read(0, MAX_REQUEST + 1 - len(data))
        if not chunk:
            return data
        data += chunk
    raise ValueError("Request too large")


def serve():
    sha256(b"")  # load the implementation while files are readable
    fixture.restrict()
    raw = receive()
    request = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
    check(type(request) is dict and type(request.get("version")) is int and request["version"] == 1)
    if request.get("op") == "build":
        return build(request, raw)
    if request.get("op") == "probe":
        return probe(request)
    check(request.get("op") == "hostile")
    return hostile(request)


def main():
    if len(sys.argv) > 1:
        argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        # Limits are set first because the sandbox denies changing them.
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        os.write(1, serve())
    except BaseException:
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
