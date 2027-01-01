"""Neutral intermediary: owns control pipes, not native PID/group/reaper."""
import fcntl
import os
import signal
import sys
import time

request, response, result, receipt = [
    int(os.environ[name]) for name in (
        "ALLY_DIAG_NATIVE_IN_FD", "ALLY_DIAG_NATIVE_OUT_FD",
        "ALLY_DIAG_RESULT_FD", "ALLY_DIAG_RECEIPT_FD",
    )
]
fds = (request, response, result, receipt)
assert len({os.fstat(fd).st_ino for fd in fds}) == 4
for fd in (0, 1, 2):
    assert os.readlink(f"/proc/self/fd/{fd}") == "/dev/null"
for name in os.listdir("/proc/self/fd"):
    fd = int(name)
    if fd < 3 or fd in fds:
        continue
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError("unexpected inherited descriptor")
for fd in fds:
    access = os.O_RDONLY if fd == response else os.O_WRONLY
    assert fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == access
    os.set_inheritable(fd, False)
os.write(request, b"P")
with os.fdopen(response, "rb", buffering=0) as stream:
    line = stream.readline()
    os.write(result, line)
    if sys.argv[1] == "normal":
        os.close(request)
        assert stream.readline() == b"DONE\n"
        assert stream.read() == b""
        os.write(receipt, b"neutral done\n")
    elif sys.argv[1] == "failure":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        child = os.fork()
        if child == 0:
            os.write(result, f"{os.getpid()} {os.getpgrp()}\n".encode())
            time.sleep(20)
            os._exit(91)
        os._exit(17)
    else:
        raise ValueError("unknown fixture mode")
