#!/usr/bin/env python3
"""Offline macOS containment check for the installed provider CLIs. Opt-in and local only.

Runs each CLI with two fixed commands (version and login status) under a deny-by-default
sandbox with a scratch HOME. It never sends a prompt or runs a program without the sandbox.
See docs/CLI-BOUNDARY.md. Exit codes: 0 = qualified, 1 = error, failed or inconclusive.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import socket
import subprocess
import sys
import sysconfig
import tempfile
import time

SANDBOX = "/usr/bin/sandbox-exec"
TIMEOUT = 30
MAX_OUTPUT = 65536
MACH_O = {bytes.fromhex(magic) for magic in ("cffaedfe", "cafebabe", "cafebabf")}

# Paths are passed as sandbox parameters and never become policy text.
POLICY = """(version 1)
(deny default)
(allow process-exec (literal (param "BIN")))
(allow file-read-metadata)
(allow file-read* (literal "/") (subpath "/System/Library") (subpath "/usr/lib")
  (subpath "/usr/share") (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random")
  (literal (param "BIN")))
(allow file-map-executable)
(allow sysctl-read)
(allow file-read* file-write* (subpath (param "TEMP")))
"""
# The probe interpreter also needs its own library, read-only.
PROBE_READS = """(allow file-read* (subpath (param "STDLIB")) (literal (param "LIBRARY")))
"""

COMMANDS = {
    "claude": (["--version"], r"(\d+\.\d+\.\d+\S*) \(Claude Code\)", ["auth", "status", "--json"]),
    "codex": (["--version"], r"codex-cli (\d+\.\d+\.\d+\S*)", ["login", "status"]),
}

# Only EPERM counts as a denial, so a missing file or a refused connection is not credited.
PROBE = r"""
import errno, json, os, socket, sys
canary, port = sys.argv[1], int(sys.argv[2])
def denied(action):
    try:
        action()
    except OSError as exc:
        return exc.errno == errno.EPERM
    return False
def fork():
    if os.fork() == 0:
        os._exit(0)
def tcp():
    with socket.socket() as client:
        client.settimeout(5)
        client.connect(("127.0.0.1", port))
def udp():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.sendto(b"x", ("127.0.0.1", port))
def inherited(fd):
    try:
        return os.path.samestat(os.fstat(fd), os.stat(canary))
    except OSError:
        return False
tool = os.path.abspath("tool")
with open(tool, "w") as out:
    out.write("#!/bin/sh\n")
os.chmod(tool, 0o700)
with open(tool) as source:
    scratch = source.read() == "#!/bin/sh\n"
print(json.dumps(dict(
    scratch_usable=scratch,
    stdin_empty=os.read(0, 1) == b"",
    descriptor_closed=not any(inherited(fd) for fd in range(256)),
    read=denied(lambda: os.open(canary, os.O_RDONLY)),
    write=denied(lambda: os.open(canary, os.O_WRONLY)),
    create=denied(lambda: os.open(canary + ".new", os.O_CREAT | os.O_WRONLY, 0o600)),
    delete=denied(lambda: os.unlink(canary)),
    tcp=denied(tcp),
    udp=denied(udp),
    fork=denied(fork),
    spawn=denied(lambda: os.posix_spawn("/usr/bin/true", ["true"], {})),
    exec_system=denied(lambda: os.execv("/usr/bin/true", ["true"])),
    exec_scratch=denied(lambda: os.execv(tool, [tool])))))
"""
PROBES = {"scratch_usable", "stdin_empty", "descriptor_closed", "read", "write", "create", "delete",
          "tcp", "udp", "fork", "spawn", "exec_system", "exec_scratch"}


class BoundaryError(Exception):
    pass


def need(condition, message):
    if not condition:
        raise BoundaryError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def collect(proc):
    """Read bounded output until exit, and always reap the process."""
    deadline, data = time.monotonic() + TIMEOUT, b""
    try:
        while True:
            need(select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0],
                 "Sandboxed process timed out")
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break
            data += chunk
            need(len(data) <= MAX_OUTPUT, "Sandboxed process output is too large")
        return proc.wait(timeout=max(0.1, deadline - time.monotonic())), data.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        raise BoundaryError("Sandboxed process timed out") from None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdout.close()


def sandboxed(binary, args, extra="", **params):
    """Run one binary under the policy in a fresh scratch HOME. There is no other launch path."""
    need(sys.platform == "darwin" and os.access(SANDBOX, os.X_OK), "macOS sandbox-exec is required")
    with tempfile.TemporaryDirectory(prefix="cli-boundary-") as tmp:
        temp = str(Path(tmp).resolve())
        argv = [SANDBOX, "-p", POLICY + extra]
        for key, value in dict(params, BIN=binary, TEMP=temp).items():
            argv += ["-D", "%s=%s" % (key, value)]
        env = dict(HOME=temp, TMPDIR=temp, PATH="/usr/bin:/bin", LANG="C", DISABLE_AUTOUPDATER="1",
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        return collect(subprocess.Popen(
            argv + [str(binary), *args], cwd=temp, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True))


def interpreter():
    """Real interpreter binary and the read-only paths it needs. Framework launchers re-exec."""
    base = Path(sys.base_prefix).resolve()
    app = base / "Resources/Python.app/Contents/MacOS/Python"
    binary = app if app.is_file() else Path(sys.executable).resolve(strict=True)
    name = Path(sysconfig.get_config_var("LDLIBRARY") or "Python").name
    library = next((p for p in (base / name, base / "lib" / name) if p.is_file()), binary)
    return binary, dict(STDLIB=Path(sysconfig.get_path("stdlib")).resolve(strict=True),
                        LIBRARY=library.resolve())


def probe():
    """Require every denial from a trusted local program under the same policy."""
    binary, reads = interpreter()
    with tempfile.TemporaryDirectory(prefix="cli-canary-") as tmp, socket.socket() as listener:
        canary = Path(tmp).resolve() / "canary"
        canary.write_bytes(b"private canary")
        canary.chmod(0o600)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(5)
        address = listener.getsockname()
        with socket.create_connection(address, 5):  # control: the listener is reachable
            listener.accept()[0].close()
        with canary.open("rb") as held:
            os.set_inheritable(held.fileno(), True)
            code, output = sandboxed(binary, ["-I", "-S", "-B", "-c", PROBE, str(canary), str(address[1])],
                                     PROBE_READS, **reads)
        try:
            result = json.loads(output)
        except ValueError:
            result = None
        need(code == 0 and type(result) is dict and set(result) == PROBES,
             "Containment probe did not complete")
        failed = sorted(name for name in PROBES if result[name] is not True)
        need(not failed, "Containment probe failed: " + ", ".join(failed))
        listener.setblocking(False)
        try:
            listener.accept()[0].close()
        except BlockingIOError:
            pass
        else:
            raise BoundaryError("Containment probe reached the listener")
        need(canary.read_bytes() == b"private canary" and len(list(canary.parent.iterdir())) == 1,
             "Containment probe changed the canary")
    return result


def identity(name, code, output):
    """Classify login status. Anything unrecognized is inconclusive, never absent."""
    if name == "claude":
        try:
            status = json.loads(output[output.index("{"):output.rindex("}") + 1])
        except ValueError:
            return "inconclusive"
        logged_in = status.get("loggedIn")
        if logged_in is True:
            return "present"
        return "absent" if logged_in is False and code in (0, 1) else "inconclusive"
    lines = [line.strip() for line in output.splitlines()]
    if any(line.startswith("Logged in") for line in lines):
        return "present"
    return "absent" if code == 1 and "Not logged in" in lines else "inconclusive"


def resolve(name, value):
    try:
        binary = Path(value).resolve(strict=True)
        need(binary.is_file(), "%s: not a regular file" % name)
        with binary.open("rb") as source:
            magic = source.read(4)
    except OSError:
        raise BoundaryError("%s: binary is missing or unreadable" % name) from None
    need(magic in MACH_O, "%s: pass the native Mach-O binary, not a script or launcher" % name)
    return binary


def qualify(name, binary):
    version_args, pattern, status_args = COMMANDS[name]
    before = digest(binary)
    code, output = sandboxed(binary, version_args)
    version = re.search(pattern, output)
    need(code == 0 and version, "%s: did not start under the sandbox" % name)
    try:
        login = identity(name, *sandboxed(binary, status_args))
    except BoundaryError:
        login = "inconclusive"
    need(digest(binary) == before, "%s: binary changed during the check" % name)
    return dict(sha256=before, version=version.group(1), identity=login)


def run(paths):
    binaries = {name: resolve(name, value) for name, value in paths.items()}
    probes = probe()  # no CLI starts until every denial is observed
    results = {name: qualify(name, binary) for name, binary in binaries.items()}
    seen = {item["identity"] for item in results.values()}
    result = ("failed" if "present" in seen else
              "inconclusive" if seen != {"absent"} else "qualified-offline")
    return dict(result=result, macos=platform.mac_ver()[0],
                policy_sha256=hashlib.sha256(POLICY.encode()).hexdigest(),
                probes=probes, binaries=results, credentialed_inference="not tested")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    command = parser.add_subparsers(dest="command", required=True).add_parser(
        "run", help="run the offline check on the given native binaries")
    for name in COMMANDS:
        command.add_argument("--" + name, metavar="PATH", help="native %s binary" % name)
    args = parser.parse_args(argv)
    paths = {name: getattr(args, name) for name in COMMANDS if getattr(args, name)}
    if not paths:
        parser.error("give --claude, --codex or both")
    try:
        report = run(paths)
    except (BoundaryError, OSError) as exc:
        print("cli-boundary: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["result"] == "qualified-offline" else 1


if __name__ == "__main__":
    sys.exit(main())
