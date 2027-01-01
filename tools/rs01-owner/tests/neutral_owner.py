"""Neutral diagnostic, no model/capture/vendor invocation."""
import fcntl
import os
import signal
import sys
import time

result = int(os.environ["ALLY_DIAG_RESULT_FD"])
receipt = int(os.environ["ALLY_DIAG_RECEIPT_FD"])
assert result != receipt and min(result, receipt) >= 3
assert os.fstat(result).st_ino != os.fstat(receipt).st_ino
for fd in (result, receipt):
    assert fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY
for fd in (0, 1, 2):
    assert os.readlink(f"/proc/self/fd/{fd}") == "/dev/null"
for name in os.listdir("/proc/self/fd"):
    fd = int(name)
    if fd in (0, 1, 2, result, receipt):
        continue
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError("unexpected inherited descriptor")
# No extra fields or raw bytes to stdout.
os.write(1, b"discarded stdout")
mode = sys.argv[1]
if mode == "normal":
    os.write(result, b"neutral data")
    os.write(receipt, b"neutral receipt")
elif mode == "descendant":
    # Parent exits successfully, child remains in that exact group holding
    # both output writers open. SIGTERM is intentionally ignored to test
    # SIGKILL-before-leader-reap fallback. No new session/group.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    pid = os.fork()
    if pid == 0:
        os.write(result, b"descendant armed")
        time.sleep(20)
        os._exit(91)
    os._exit(0)
elif mode == "cancel":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.write(result, b"cancel armed")
    time.sleep(20)
else:
    raise ValueError("unknown fixture mode")
