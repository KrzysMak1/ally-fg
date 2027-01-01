"""Private neutral native-control fixture; not vendor code."""
import os
import signal
import sys
import time

# Only its own private stdin/stdout and null stderr.
for name in os.listdir("/proc/self/fd"):
    fd = int(name)
    if fd < 3:
        continue
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError("unexpected inherited descriptor")
assert os.read(0, 1) == b"P"
if sys.argv[1] == "normal":
    os.write(1, b"native neutral reply\n")
    assert os.read(0, 1) == b""
    os.write(1, b"DONE\n")
elif sys.argv[1] == "descendant":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = os.fork()
    if child == 0:
        os.write(1, f"{os.getpid()} {os.getpgrp()}\n".encode())
        time.sleep(20)
        os._exit(90)
    os._exit(0)
else:
    raise ValueError("unknown fixture mode")
