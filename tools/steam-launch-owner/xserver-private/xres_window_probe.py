"""Actual private stock X11 window/XRes identity fixture, never title authority."""
from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import select
import socket
import stat
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wlr-private"))
from setup_wire import (_send, _read, _success, _pad, NAME, F_GET_SEALS,
                        REQUIRED_SEALS, MAX_BODY)

U32 = struct.Struct("<I")
READY = struct.Struct("<III")
RESULT = struct.Struct("<IIIIII")


def check(ok):
    if not ok:
        raise ValueError("neutral XRes window identity qualification refused")


def sealed_cookie(fd):
    s = os.fstat(fd)
    check(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 0
          and stat.S_IMODE(s.st_mode) == 0o600 and 0 < s.st_size <= 512
          and fcntl.fcntl(fd, F_GET_SEALS) == REQUIRED_SEALS
          and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY)
    raw = os.pread(fd, s.st_size + 1, 0)
    check(len(raw) == s.st_size and raw[:2] == b"\x01\x00")
    pos = 2
    fields = []
    for _ in range(4):
        check(pos + 2 <= len(raw))
        size = struct.unpack_from(">H", raw, pos)[0]
        pos += 2
        check(pos + size <= len(raw))
        fields.append(raw[pos:pos+size])
        pos += size
    check(pos == len(raw) and fields[0] and fields[1] == b"42" and
          fields[2] == NAME and len(fields[3]) == 16)
    return fields[3]


def setup_identity(body):
    check(_success(body, "<"))
    _, base, mask, _, vendor, _, roots, formats, *_ = struct.unpack_from("<IIIIHH8B4x", body)
    check(roots == 1 and base and mask and not base & mask)
    root = U32.unpack_from(body, 32 + _pad(vendor) + 8*formats)[0]
    window = base | (mask & -mask)
    check(root and window != root)
    return root, window, base, mask


def parse_xres(reply, body):
    # Pinned Xext/xres.c sets numIds=1 and rep.length=4 words for one
    # LOCAL_CLIENT_PID result; xXResClientIdValue.length is 4 bytes.
    check(len(reply) == 32 and U32.unpack_from(reply, 8)[0] == 1 and len(body) == 16)
    base, mask, length, pid = struct.unpack("<IIII", body)
    check(base and mask == 2 and length == 4 and 0 < pid < 2**31)
    return base, pid


class Wire:
    def __init__(self, path, authfd, server_pid):
        check(path.is_absolute() and path.parent.parent == Path("/tmp") and
              path.parent.name.startswith("ally-xwl-") and path.name == "x-only" and
              os.environ.get("XDG_RUNTIME_DIR") == str(path.parent) and "DISPLAY" not in os.environ)
        directory, endpoint = path.parent.lstat(), path.lstat()
        check(stat.S_ISDIR(directory.st_mode) and directory.st_uid == os.getuid() and
              stat.S_IMODE(directory.st_mode) == 0o700 and stat.S_ISSOCK(endpoint.st_mode) and
              endpoint.st_uid == os.getuid() and stat.S_IMODE(endpoint.st_mode) == 0o600)
        cookie = sealed_cookie(authfd)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.socket.settimeout(2)
            self.socket.connect(str(path))
            self.socket.setblocking(False)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            check(self.socket.getsockname() == "" and self.socket.getpeername() == str(path))
            self.expected = (server_pid, os.getuid(), os.getgid())
            req = struct.pack("<BBHHHHH", ord("l"), 0, 11, 0, len(NAME), len(cookie), 0)
            req += NAME + bytes(_pad(len(NAME))-len(NAME)) + cookie
            deadline = time.monotonic_ns()+2_000_000_000
            check(_send(self.socket, req, deadline))
            head = _read(self.socket, 8, deadline, self.expected)
            check(head is not None)
            status, _, major, minor, words = struct.unpack("<BBHHH", head)
            check(status == 1 and (major, minor) == (11, 0) and 32 <= words*4 <= MAX_BODY)
            body = _read(self.socket, words*4, deadline, self.expected)
            check(body is not None)
            self.root, self.window, self.base, self.mask = setup_identity(body)
            self.sequence = 0
        except BaseException:
            self.socket.close()
            raise

    def close(self):
        self.socket.close()

    def request(self, data, reply=False):
        check(len(data) % 4 == 0 and 4 <= len(data) <= 256 and
              struct.unpack_from("<H", data, 2)[0] == len(data)//4 and self.sequence < 128)
        self.sequence += 1
        deadline = time.monotonic_ns()+2_000_000_000
        check(_send(self.socket, data, deadline))
        if not reply:
            return
        head = _read(self.socket, 32, deadline, self.expected)
        check(head is not None and head[0] == 1 and
              struct.unpack_from("<H", head, 2)[0] == self.sequence)
        size = U32.unpack_from(head, 4)[0]*4
        check(size <= 1024)
        body = _read(self.socket, size, deadline, self.expected)
        check(body is not None)
        return head, body

    def atom(self):
        name = b"_NET_WM_PID"
        head, body = self.request(struct.pack("<BBHHH", 16, 0, (8+_pad(len(name)))//4,
                                             len(name), 0)+name+bytes(_pad(len(name))-len(name)), True)
        atom = U32.unpack_from(head, 8)[0]
        check(not body and atom)
        return atom

    def create(self):
        # CopyFromParent depth/visual; InputOutput top-level at the root.
        self.request(struct.pack("<BBHIIhhHHHHII", 1, 0, 8, self.window, self.root,
                                 10, 10, 80, 60, 0, 1, 0, 0))
        self.request(struct.pack("<BBHI", 8, 0, 2, self.window))
        self.window_live(self.window)
        self.pid_atom = self.atom()
        name = b"X-Resource"
        head, body = self.request(struct.pack("<BBHHH", 98, 0, (8+_pad(len(name)))//4,
                                             len(name), 0)+name+bytes(_pad(len(name))-len(name)), True)
        check(not body and head[8] == 1 and head[9] >= 128)
        self.xres = head[9]
        head, body = self.request(struct.pack("<BBHBBH", self.xres, 0, 2, 1, 2, 0), True)
        major, minor = struct.unpack_from("<HH", head, 8)
        check(not body and (major, minor) >= (1, 2) and major == 1)

    def window_live(self, xid):
        # QueryClientIds only selects client index from XID bits. Verify
        # actual mapped window resource/root separately, before each use.
        head, body = self.request(struct.pack("<BBHI", 15, 0, 2, xid), True)
        root, parent, children = struct.unpack_from("<IIH", head, 8)
        check(root == self.root and parent == self.root and children == 0 and not body)
        head, body = self.request(struct.pack("<BBHI", 3, 0, 2, xid), True)
        check(len(body) == 12 and struct.unpack_from("<H", head, 12)[0] == 1 and head[26] == 2)

    def spoof(self, peer_pid):
        check(0 < peer_pid < 2**31 and peer_pid != os.getpid())
        self.request(struct.pack("<BBHIIIB3xII", 18, 0, 7, self.window, self.pid_atom,
                                 6, 32, 1, peer_pid))
        check(self.property(self.window) == peer_pid)

    def property(self, xid):
        head, body = self.request(struct.pack("<BBHIIIII", 20, 0, 6, xid, self.pid_atom,
                                             6, 0, 1), True)
        check(head[1] == 32 and struct.unpack_from("<III", head, 8) == (6, 0, 1) and len(body) == 4)
        return U32.unpack(body)[0]

    def xres_pid(self, xid):
        self.window_live(xid)
        head, body = self.request(struct.pack("<BBHIII", self.xres, 4, 4, 1, xid, 2), True)
        return parse_xres(head, body)

    def destroy(self):
        self.request(struct.pack("<BBHI", 4, 0, 2, self.window))
        _, body = self.request(struct.pack("<BBH", 43, 0, 1), True)
        check(not body)


def io(fd, data, deadline, writing=False):
    """Fixed bounded pipe record; no unbounded subprocess stdout or ACK."""
    view = memoryview(data)
    while view:
        left = deadline-time.monotonic()
        check(left > 0)
        ready = select.select([], [fd], [], left)[1] if writing else select.select([fd], [], [], left)[0]
        check(bool(ready))
        try:
            n = os.write(fd, view) if writing else os.readv(fd, [view])
        except BlockingIOError:
            continue
        check(n > 0)
        view = view[n:]
    return bytes(data)


def child_main(path, authfd, req, out, server_pid):
    check(os.getuid() != 0 and os.getuid() == os.geteuid() and os.getgid() == os.getegid())
    wire = Wire(path, authfd, server_pid)
    try:
        wire.create()
        io(out, READY.pack(wire.window, wire.base, wire.mask), time.monotonic()+3, True)
        command = io(req, bytearray(5), time.monotonic()+5)
        check(command[:1] == b"P")
        wire.spoof(U32.unpack(command[1:])[0])
        io(out, b"P", time.monotonic()+3, True)
        command = io(req, bytearray(5), time.monotonic()+5)
        check(command[:1] == b"Q")
        peer = U32.unpack(command[1:])[0]
        own_base, own_pid = wire.xres_pid(wire.window)
        peer_base, peer_pid = wire.xres_pid(peer)
        io(out, RESULT.pack(own_base, own_pid, wire.property(wire.window),
                            peer_base, peer_pid, wire.property(peer)), time.monotonic()+3, True)
        check(io(req, bytearray(1), time.monotonic()+5) == b"F")
        wire.destroy()
        io(out, b"F", time.monotonic()+3, True)
    finally:
        wire.close()


def spawn(stack, child_type, path, authfd, server_pid, work, env):
    with ExitStack() as child_ends:
        req_r, req_w = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        child_ends.callback(os.close, req_r)
        stack.callback(os.close, req_w)
        out_r, out_w = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        stack.callback(os.close, out_r)
        child_ends.callback(os.close, out_w)
        proc = stack.enter_context(child_type(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--child",
             str(path), str(authfd), str(req_r), str(out_w), str(server_pid)],
            env, work, (authfd, req_r, out_w)))
    return proc, req_w, out_r


def run_probe(child_type, server, path, authfd, work, env):
    with ExitStack() as stack:
        children = [spawn(stack, child_type, path, authfd, server.proc.pid, work, env)
                    for _ in range(2)]
        ids = [READY.unpack(io(out, bytearray(READY.size), time.monotonic()+5))
               for _, _, out in children]
        check(ids[0][0] != ids[1][0] and ids[0][1] != ids[1][1])
        for (window, base, mask), (proc, _, _) in zip(ids, children):
            proc.live()
            check(base and mask and window and window & ~mask == base and not base & mask)
        print("READY: two mapped private X11 windows and retained client processes", flush=True)
        pids = [proc.proc.pid for proc, _, _ in children]
        check(pids[0] != pids[1])
        for i, (_, req, _) in enumerate(children):
            io(req, b"P"+U32.pack(pids[1-i]), time.monotonic()+3, True)
        for _, _, out in children:
            check(io(out, bytearray(1), time.monotonic()+3) == b"P")
        print("READY: both synthetic _NET_WM_PID properties changed", flush=True)
        for i, (_, req, _) in enumerate(children):
            io(req, b"Q"+U32.pack(ids[1-i][0]), time.monotonic()+3, True)
        for i, (proc, _, out) in enumerate(children):
            proc.live()
            got = RESULT.unpack(io(out, bytearray(RESULT.size), time.monotonic()+5))
            check(got == (ids[i][1], pids[i], pids[1-i], ids[1-i][1], pids[1-i], pids[i]))
        server.live()
        for _, req, _ in children:
            io(req, b"F", time.monotonic()+3, True)
        for proc, _, out in children:
            check(io(out, bytearray(1), time.monotonic()+3) == b"F")
            deadline = time.monotonic()+2
            while True:
                result = os.waitid(os.P_PID, proc.proc.pid, os.WEXITED|os.WNOHANG|os.WNOWAIT)
                if result is not None:
                    check(result.si_code == os.CLD_EXITED and result.si_status == 0)
                    break
                check(time.monotonic() < deadline)
                time.sleep(.005)
    print("PASS: two actual mapped X11 windows, exact XRes resource-base/PID and swapped _NET_WM_PID; no title/source authority", flush=True)


if __name__ == "__main__":
    try:
        check(len(sys.argv) == 7 and sys.argv[1] == "--child")
        child_main(Path(sys.argv[2]), *map(int, sys.argv[3:]))
    except (ValueError, OSError, struct.error):
        raise SystemExit(1) from None
