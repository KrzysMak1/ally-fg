"""Bound the fixed hosted normal-user Xwayland version probe by pipe, not RLIMIT_FSIZE."""
import argparse
import os
import select
import signal
import subprocess
import sys
import time

MAX_OUTPUT = 16 * 1024
EXPECTED = (
    b"The X.Org Foundation Xwayland Version 26.1.0 (12601000)",
    b"X Protocol Version 11, Revision 0",
)


class Hold(Exception):
    pass


def observe(process):
    try:
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        raise Hold("lost direct-child ownership") from None


def retire(process):
    # Exclusive direct-child owner; never signal a reaped leader. The
    # unreaped PID pins the process-group number, including after exit.
    observe(process)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return process.wait(timeout=2)


def capture(argv, seconds=5):
    if not 0 < seconds <= 5 or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise Hold("invalid probe deadline or child ownership")
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True,
                               close_fds=True, env={"PATH": "/usr/bin:/bin", "LANG": "C"})
    result = bytearray()
    deadline = time.monotonic() + seconds
    try:
        fd = process.stdout.fileno()
        os.set_blocking(fd, False)
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Hold("version probe deadline")
            if not poll.poll(max(1, int(remaining * 1000))):
                continue
            try:
                block = os.read(fd, MAX_OUTPUT - len(result) + 1)
            except BlockingIOError:
                continue
            if not block:
                break
            result.extend(block)
            if len(result) > MAX_OUTPUT:
                raise Hold("version probe output exceeds cap")
        # EOF alone is not process completion. Observe the direct leader
        # without reaping; retire its group before any wait.
        while observe(process) is None:
            if time.monotonic() >= deadline:
                raise Hold("version probe deadline after EOF")
            time.sleep(.005)
        if time.monotonic() >= deadline:
            raise Hold("version probe deadline after exit")
    finally:
        try:
            rc = retire(process)
        finally:
            process.stdout.close()
    return rc, bytes(result)


def validate(rc, data):
    if rc != 0:
        raise Hold(f"Xwayland version command exit={rc}")
    lines = data.splitlines()
    if any(lines.count(line) != 1 for line in EXPECTED):
        raise Hold("exact Xwayland version banner mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xwayland", required=True)
    args = parser.parse_args()
    # Fixed single-thread subprocess owner; reset inherited auto-reaping.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        if not os.path.isabs(args.xwayland):
            raise Hold("absolute built executable required")
        rc, data = capture(["/usr/bin/runuser", "-u", "ally-xwl-test", "--",
                            "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C",
                            args.xwayland, "-version"])
        validate(rc, data)
    except Hold as exc:
        print(f"HOLD: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"HOLD: version probe syscall exit errno={exc.errno}", file=sys.stderr)
        return 1
    except subprocess.SubprocessError:
        print("HOLD: version probe child lifecycle failed", file=sys.stderr)
        return 1
    print("READY: exact Xwayland 26.1.0 version verified as normal user")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
