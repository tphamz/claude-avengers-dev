"""One-request numeric worker for the disposable lab. No plugin or project imports."""
import ctypes
import errno
import json
import os
import socket
import sys


def restrict():
    if sys.platform == "darwin":
        lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
        if lib.sandbox_init(b"(version 1)(deny default)", 0, None) != 0:
            raise RuntimeError("Cannot enter macOS sandbox")
    elif sys.platform == "linux":
        # Default deny, including file opens, process creation, ptrace and sockets.
        # The only inherited descriptors are the supervisor's standard pipes.
        lib = ctypes.CDLL("libseccomp.so.2")
        lib.seccomp_init.restype = ctypes.c_void_p
        ctx = ctypes.c_void_p(lib.seccomp_init(0x00050000 | errno.EPERM))
        if not ctx:
            raise RuntimeError("Cannot configure seccomp")
        for name in b"read write close exit exit_group brk mmap munmap mremap madvise futex rt_sigreturn".split():
            number = lib.seccomp_syscall_resolve_name(name)
            if number < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, number, 0):
                raise RuntimeError("Cannot configure syscall rules")
        if lib.seccomp_load(ctx):
            raise RuntimeError("Cannot enter seccomp")
    else:
        raise RuntimeError("Unsupported worker platform")


def denied(fn):
    try:
        fn()
    except PermissionError:
        return True
    return False


def probe(path):
    def network():
        with socket.socket() as sock:
            sock.connect(("127.0.0.1", 1))

    return [denied(lambda: os.open(path, os.O_RDONLY)),
            denied(lambda: os.open(path, os.O_WRONLY)),
            denied(network), "FLEET_TEST_CREDENTIAL" not in os.environ]


def main():
    # Restrict the already-loaded interpreter before even reading the request.
    restrict()
    args = json.loads(os.read(0, 512))
    op, name, values = args
    if op == "probe":
        result = probe(name)
    elif op == "review":
        result = values == [{"left": 4, "right": 9, "join": 13}[name]]
    elif op == "build":
        result = {"left": 2 * 2, "right": 3 * 3, "join": sum(values)}[name]
    else:
        raise ValueError("Unknown fixture operation")
    os.write(1, json.dumps(result).encode("ascii"))
    os._exit(0)


if __name__ == "__main__":
    main()
