"""Disposable hosted-only stock Xwayland transport/auth qualification."""
import argparse
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

# Reuse actual bounded X11 codec only, not its same-process neutral entry.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wlr-private"))
from setup_wire import (SyntheticChallenge, Credential, SetupOutcome, _wait, _send,
                        _checked_credentials, _pad, _success, ANCILLARY, MAX_BODY)

DISPLAY_NUMBER = 42
MAX_PROC = 1024 * 1024


class Hold(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def bounded(path, limit=MAX_PROC):
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, "bounded read exceeded")
    return data


def pinned_executable(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, "exact canonical executable required")
    s = path.stat()
    require(stat.S_ISREG(s.st_mode) and not s.st_mode & 0o6022 and os.access(path, os.X_OK),
            "untrusted executable metadata")
    return str(path)


class Child:
    """Exclusive direct child. Do not reap leader before final group signal."""
    def __init__(self, argv, env, cwd, fds=(), role="neutral child"):
        require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "exclusive default SIGCHLD required")
        require(role in ("neutral child", "headless Weston", "stock Xwayland"), "unknown child role")
        self.role = role
        try:
            self.proc = subprocess.Popen(argv, env=env, cwd=cwd, pass_fds=fds,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise Hold(f"{role} spawn failed (errno {exc.errno})") from None
        self.pidfd = None
        try:
            self.pidfd = os.pidfd_open(self.proc.pid)
            require(os.getpgid(self.proc.pid) == self.proc.pid, "child group identity absent")
        except BaseException:
            self.close()
            raise

    def live(self):
        require(self.pidfd is not None, "pidfd missing")
        poll = select.poll()
        poll.register(self.pidfd, select.POLLIN)
        if poll.poll(0):
            # Never reap here: the group leader remains pinned for cleanup.
            # Emit fixed role and numeric wait status, never child stderr.
            try:
                info = os.waitid(os.P_PID, self.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:
                raise Hold(f"{self.role} direct-child ownership lost") from None
            if info is not None:
                raise Hold(f"{self.role} exited (wait code {info.si_code}, status {info.si_status})")
            raise Hold(f"{self.role} pidfd returned an exit/error event")
        require(os.getpgid(self.proc.pid) == self.proc.pid, "child group identity changed")

    def close(self):
        # This fixed single-thread parent owns the exact direct child,
        # default SIGCHLD and no other reaper. Never signal after ECHILD.
        try:
            try:
                os.waitid(os.P_PID, self.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:
                raise Hold("lost direct-child ownership") from None
            # Even an exited unreaped group leader pins the numeric PID.
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.proc.pid, sig)
                except ProcessLookupError:
                    pass
                if sig == signal.SIGTERM:
                    time.sleep(.1)
            self.proc.wait(timeout=3)
        finally:
            if self.pidfd is not None:
                owned, self.pidfd = self.pidfd, None
                os.close(owned)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def wait_path(child, path, deadline):
    while time.monotonic() < deadline:
        child.live()
        try:
            s = path.lstat()
        except FileNotFoundError:
            time.sleep(.02)
            continue
        require(stat.S_ISSOCK(s.st_mode) and s.st_uid == os.getuid(), "wrong private Wayland socket")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(.1)
            try:
                probe.connect(str(path))
            except (ConnectionRefusedError, TimeoutError):
                time.sleep(.02)
                continue
        return
    raise Hold("Wayland socket readiness deadline")


def wait_display(child, fd, deadline):
    data = b""
    while time.monotonic() < deadline:
        child.live()
        if not select.select([fd], [], [], min(.05, max(0, deadline - time.monotonic())))[0]:
            continue
        b = os.read(fd, 16 - len(data))
        if not b:
            require(data == b"42\n", "wrong Xwayland readiness receipt")
            return
        data += b
        require(len(data) <= 3, "oversize display receipt")
    raise Hold("Xwayland display readiness deadline")


def listener_inventory(child, expected_path, inode):
    """Point-in-time only, exact child's socket FDs, no global path scanning."""
    child.live()
    fds = set()
    with os.scandir(f"/proc/{child.proc.pid}/fd") as entries:
        for count, entry in enumerate(entries, 1):
            require(count <= 1024, "child descriptor inventory too large")
            try:
                name = os.readlink(entry.path)
            except FileNotFoundError:
                raise Hold("unstable child descriptor inventory") from None
            matched = re.fullmatch(r"socket:\[([0-9]+)\]", name)
            if matched:
                fds.add(int(matched[1]))
    unix = bounded(f"/proc/{child.proc.pid}/net/unix")
    check_unix(unix, fds, expected_path, inode)
    for table in ("tcp", "tcp6"):
        try:
            rows = bounded(f"/proc/{child.proc.pid}/net/{table}")
        except FileNotFoundError:
            require(table == "tcp6", "missing kernel IPv4 socket table")
            continue
        check_tcp(rows, fds)
    child.live()


def check_unix(raw, fds, expected_path, inode):
    unix = raw.splitlines()
    require(bool(unix) and unix[0].startswith(b"Num"), "missing kernel Unix socket header")
    listeners = []
    for line in unix[1:]:
        cols = line.split(maxsplit=7)
        require(len(cols) >= 7, "malformed kernel socket table")
        if int(cols[6]) in fds and int(cols[3], 16) & 0x10000:
            require(cols[4] == b"0001" and len(cols) == 8,
                    "unexpected Unix listener type or unnamed address")
            listeners.append((int(cols[6]), os.fsdecode(cols[7])))
    require(listeners == [(inode, str(expected_path))], "extra/missing private Unix listener")



def check_tcp(raw, fds):
    rows = raw.splitlines()
    require(bool(rows) and rows[0].lstrip().startswith(b"sl"), "missing kernel TCP header")
    for line in rows[1:]:
        cols = line.split()
        require(len(cols) >= 10, "malformed kernel TCP table")
        require(not (int(cols[9]) in fds and cols[3] == b"0A"), "unexpected TCP listener")


def receive_setup_part(sock, size, deadline, expected):
    """Same bounded credential gate, but retain a fixed reason category."""
    if not 0 <= size <= MAX_BODY:
        return None, "invalid-size"
    data = bytearray(size)
    view = memoryview(data)
    while view:
        if not _wait(sock, select.POLLIN, deadline):
            return None, "read-deadline"
        try:
            n, ancillary, flags, _ = sock.recvmsg_into(
                [view], ANCILLARY, socket.MSG_DONTWAIT | socket.MSG_CMSG_CLOEXEC)
        except BlockingIOError:
            continue
        except OSError:
            return None, "read-syscall"
        # Always collect/close unexpected transferred FDs through the
        # reviewed existing credential/ancillary validator, including EOF.
        valid = _checked_credentials(ancillary, flags, expected)
        if n <= 0:
            return None, "read-eof"
        if not valid:
            return None, "credential-or-ancillary"
        view = view[n:]
    if time.monotonic_ns() >= deadline:
        return None, "read-deadline"
    return bytes(data), "complete"


def diagnose_exchange(sock, challenge, kind, expected, timeout_ms=2000):
    """Identical wire validation; no payload/content returned or printed."""
    deadline = time.monotonic_ns() + timeout_ms * 1_000_000
    try:
        if not _send(sock, challenge._request(kind, "<"), deadline):
            return SetupOutcome.HOLD, "request-write-deadline"
    except OSError:
        return SetupOutcome.HOLD, "request-write-syscall"
    head, reason = receive_setup_part(sock, 8, deadline, expected)
    if head is None:
        return SetupOutcome.HOLD, "header-" + reason
    status, reason_length, major, minor, words = struct.unpack("<BBHHH", head)
    if status not in (0, 1) or (major, minor) != (11, 0):
        return SetupOutcome.HOLD, "header-status-or-version"
    size = words * 4
    if (status == 0 and size != _pad(reason_length)) or (status == 1 and size < 32):
        return SetupOutcome.HOLD, "header-length"
    body, reason = receive_setup_part(sock, size, deadline, expected)
    if body is None:
        return SetupOutcome.HOLD, "body-" + reason
    if status == 1 and not _success(body, "<"):
        return SetupOutcome.HOLD, "body-structure"
    if time.monotonic_ns() >= deadline:
        return SetupOutcome.HOLD, "completion-deadline"
    return (SetupOutcome.FAILED if status == 0 else SetupOutcome.SUCCESS), "complete"


def epoll_row_matches(line, listener_fds, inode, sdev):
    # Numeric tfd alone is not identity: epoll retains the old OFD after
    # that slot closes/reuses while any other alias remains. Match the
    # retained kernel file's actual inode AND superblock device as well.
    match = re.fullmatch(
        rb"tfd:\s*(\d+)\s+events:\s*([0-9a-fA-F]+)\s+"
        rb"data:\s*[0-9a-fA-F]+\s+pos:\s*-?\d+\s+"
        rb"ino:\s*([0-9a-fA-F]+)\s+sdev:\s*([0-9a-fA-F]+)\s*", line)
    return bool(match and int(match[1]) in listener_fds and
                int(match[2], 16) & select.POLLIN and
                int(match[3], 16) == inode and int(match[4], 16) == sdev)


def dispatch_snapshot(child, path, inode, listener):
    """Read-only point-in-time diagnostics, not acceptance/source proof."""
    child.live()
    listener_stat = os.fstat(listener.fileno())
    require(stat.S_ISSOCK(listener_stat.st_mode) and listener_stat.st_ino == inode,
            "diagnostic listener identity changed")
    # Linux fdinfo show_fdinfo prints the kernel dev_t i_sb->s_dev
    # (major << MINORBITS | minor, MINORBITS=20), not encoded userspace
    # st_dev. Socket pseudo-filesystem uses major=0; reconstruct exactly.
    major, minor = os.major(listener_stat.st_dev), os.minor(listener_stat.st_dev)
    require(0 <= major < 1 << 12 and 0 <= minor < 1 << 20,
            "diagnostic device identity not representable")
    listener_sdev = (major << 20) | minor
    fds = {}
    epolls = []
    with os.scandir(f"/proc/{child.proc.pid}/fd") as entries:
        for count, entry in enumerate(entries, 1):
            require(count <= 1024, "child descriptor inventory too large")
            try:
                target = os.readlink(entry.path)
            except FileNotFoundError:
                continue  # diagnostic only, never weakens strict inventory
            matched = re.fullmatch(r"socket:\[([0-9]+)\]", target)
            if matched:
                fds[int(entry.name)] = int(matched[1])
            elif target == "anon_inode:[eventpoll]":
                epolls.append(int(entry.name))
    listener_fds = {fd for fd, value in fds.items() if value == inode}
    registered = False
    require(len(epolls) <= 16, "diagnostic epoll inventory too large")
    for fd in epolls:
        try:
            raw = bounded(f"/proc/{child.proc.pid}/fdinfo/{fd}", 128 * 1024)
        except FileNotFoundError:
            continue
        for line in raw.splitlines():
            if epoll_row_matches(line, listener_fds, inode, listener_sdev):
                registered = True
    private_connected = 0
    socket_inodes = set(fds.values())
    for line in bounded(f"/proc/{child.proc.pid}/net/unix").splitlines()[1:]:
        cols = line.split(maxsplit=7)
        if (len(cols) == 8 and int(cols[6]) in socket_inodes and
                int(cols[6]) != inode and cols[4:6] == [b"0001", b"03"] and
                os.fsdecode(cols[7]) == str(path)):
            private_connected += 1
    poll = select.poll()
    poll.register(listener.fileno(), select.POLLIN)
    queued = any(events & select.POLLIN for _, events in poll.poll(0))
    child.live()
    # Do not log paths, FD numbers, socket inode, pid or raw table rows.
    return ("epoll-read=" + ("yes" if registered else "no" if epolls else "unavailable") +
            " backlog-readable=" + ("yes" if queued else "no") +
            " private-connected=" + str(private_connected))


def test_setup(child, path, challenge, kind, inode, listener):
    child.live()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        sock.connect(str(path))
        sock.setblocking(False)
        # Already connected: do not auto-bind a local address. The listener
        # was created by this owner, so SO_PEERCRED would name the creator,
        # not Xwayland. Attribute every response chunk to the real child.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        require(sock.getsockname() == "" and sock.getpeername() == str(path),
                "unexpected X11 test connection address")
        result, reason = diagnose_exchange(
            sock, challenge, kind, (child.proc.pid, os.getuid(), os.getgid()))
        print(f"{kind.name}: {result.name} ({reason})", flush=True)
        if result is SetupOutcome.HOLD:
            try:
                print("DISPATCH: " + dispatch_snapshot(child, path, inode, listener), flush=True)
            except (Hold, OSError, ValueError):
                print("DISPATCH: unavailable", flush=True)
    child.live()
    return result


@contextmanager
def setup_descriptors(challenge):
    """Own every acquired FD even if a subsequent allocation fails."""
    with ExitStack() as owned:
        auth = challenge.sealed_authority(DISPLAY_NUMBER)
        owned.callback(os.close, auth)
        rd, wr = os.pipe2(os.O_CLOEXEC)
        owned.callback(os.close, rd)
        writer = owned.enter_context(ExitStack())
        writer.callback(os.close, wr)
        # Close writer exactly once immediately after child inheritance,
        # or on any earlier failure; other descriptors remain scoped.
        yield auth, rd, wr, writer.close


def qualify(xwayland, weston, *, xres_windows=False):
    require(os.getuid() != 0 and os.getuid() == os.geteuid() and os.getgid() == os.getegid(),
            "normal disposable user required")
    xwayland, weston = pinned_executable(xwayland), pinned_executable(weston)
    with tempfile.TemporaryDirectory(prefix="ally-xwl-", dir="/tmp") as work:
        root = Path(work)
        require(stat.S_IMODE(root.stat().st_mode) == 0o700, "private directory required")
        env = {"PATH": "/usr/bin:/bin", "HOME": work, "XDG_RUNTIME_DIR": work,
               "LANG": "C", "LC_ALL": "C"}
        path = root / "x-only"
        wayland = root / "wayland-only"
        # Weston kiosk shell avoids desktop helper launch. Software pixman
        # and rootful Xwayland shm only; no physical GPU or input devices.
        with Child([weston, "--backend=headless", "--renderer=pixman",
                    "--shell=kiosk-shell.so", "--socket=wayland-only", "--idle-time=0"],
                   env, work, role="headless Weston") as compositor:
            wait_path(compositor, wayland, time.monotonic() + 10)
            print("READY: headless Weston private Wayland socket", flush=True)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
                listener.bind(str(path))
                path.chmod(0o600)
                listener.listen(8)
                inode = os.fstat(listener.fileno()).st_ino
                challenge = SyntheticChallenge()
                with setup_descriptors(challenge) as (auth, rd, wr, close_writer):
                    print("READY: private listener and synthetic auth/readiness descriptors", flush=True)
                    # Pinned Xtrans1.6.0 SocketReopen Linux accepts only
                    # a <=14-byte port string incl NUL. The long private
                    # pathname DISPLAY would make stock reopen fail before
                    # SetNotifyFd. Absent DISPLAY selects stock ":42"
                    # metadata; the exact inherited socket FD stays private
                    # and Xtrans sets TRANS_NOUNLINK (no global bind/unlink).
                    xe = dict(env, WAYLAND_DISPLAY="wayland-only")
                    args = [xwayland, ":42", "-listenfd", str(listener.fileno()),
                            "-displayfd", str(wr), "-auth", f"/proc/self/fd/{auth}",
                            "-nolisten", "tcp", "-noreset", "-shm", "-geometry", "640x480"]
                    with Child(args, xe, work, (listener.fileno(), wr, auth), role="stock Xwayland") as server:
                        close_writer()
                        wait_display(server, rd, time.monotonic() + 10)
                        print("READY: stock Xwayland exact display receipt", flush=True)
                        listener_inventory(server, path, inode)
                        print("READY: private stock listener inventory", flush=True)
                        try:
                            print("DISPATCH baseline: " + dispatch_snapshot(server, path, inode, listener), flush=True)
                        except (Hold, OSError, ValueError):
                            print("DISPATCH baseline: unavailable", flush=True)
                        # Complete all three actual exchanges. A wrong/missing
                        # cookie SUCCESS is a real negative-test failure, not
                        # silently converted to refusal. No cookie/reply logs.
                        outcomes = []
                        for kind in (Credential.CORRECT, Credential.WRONG, Credential.NONE):
                            result = test_setup(server, path, challenge, kind, inode, listener)
                            outcomes.append(result)
                            listener_inventory(server, path, inode)
                            compositor.live()
                        require(outcomes == [SetupOutcome.SUCCESS, SetupOutcome.FAILED, SetupOutcome.FAILED],
                                "stock Xwayland authentication qualification failed")
                        if xres_windows:
                            from xres_window_probe import run_probe
                            run_probe(Child, server, path, auth, work, env)
                            listener_inventory(server, path, inode)
                            compositor.live()
    print("PASS: private stock Xwayland Setup and listener snapshots; no game/source authority", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xwayland", required=True)
    parser.add_argument("--weston", required=True)
    parser.add_argument("--disposable-hosted-only", action="store_true", required=True)
    parser.add_argument("--verify-xres-windows", action="store_true")
    args = parser.parse_args()
    # Fixed single-thread fixture owns its direct children and no other
    # reaper; reset any inherited SIGCHLD disposition/NOCLDWAIT on entry.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        qualify(args.xwayland, args.weston, xres_windows=args.verify_xres_windows)
    except Hold as exc:
        print(f"HOLD: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"HOLD: runtime syscall unavailable or cleanup failed (errno {exc.errno})", file=sys.stderr)
        return 1
    except (ValueError, subprocess.SubprocessError):
        print("HOLD: runtime framing or subprocess lifecycle failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
