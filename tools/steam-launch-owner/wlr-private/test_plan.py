"""Build the alternate unit from pinned source, never start a server."""
import ctypes
import errno
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from private_x11_listener import PrivateListener, PathnameUnavailable


def build(root):
    source = Path(os.environ["WLR_SOURCE_DIR"]).resolve()
    pins = {"xwayland/server.c": "8401c9e6199bdda555c85241c73c8495dac8fd9d",
            "xwayland/sockets.c": "364fbc4773d482c85c69baa5eed45cca27b6d42e",
            "include/wlr/xwayland/server.h": "b699b8f4fad4596ea61522c785a67430d136b9c1"}
    for name, pin in pins.items():
        raw = (source / name).read_bytes()
        if subprocess.check_output(["git", "hash-object", "--stdin"], input=raw).decode().strip() != pin:
            raise ValueError("unexpected wlroots source")
        if name == "xwayland/server.c":
            original = raw
            (root / "xwayland").mkdir()
            (root / name).write_bytes(raw)
    patch = HERE / "wlroots-private-plan.patch"
    subprocess.run(["git", "apply", "--check", patch], cwd=root, check=True)
    subprocess.run(["git", "apply", patch], cwd=root, check=True)
    # The alternate unit must leave the entire macro-OFF stock source intact.
    patched = (root / "xwayland/server.c").read_bytes()
    if (not patched.startswith(b"#ifdef ALLY_WLR_PRIVATE_PLAN_ONLY\n")
            or not patched.endswith(b"#else\n" + original + b"#endif /* ALLY_WLR_PRIVATE_PLAN_ONLY */\n")):
        raise ValueError("macro-OFF wlroots source changed")
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                    "-fPIC", "-shared", "-I", root, HERE / "fixture.c", "-o", root / "check.so"],
                   check=True)
    lib = ctypes.CDLL(str(root / "check.so"))
    lib.inspect_plan.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_int, ctypes.c_int]
    lib.check_address.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    return lib


class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as temp:
            cls.lib = build(Path(temp))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = temp.name
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.setblocking(False)
        directory = os.open(temp.name, os.O_DIRECTORY | os.O_CLOEXEC)
        self.addCleanup(os.close, directory)
        channels = [*socket.socketpair(), *socket.socketpair()]
        for sock in channels:
            self.addCleanup(sock.close)
        r, w = os.pipe2(os.O_CLOEXEC)
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        self.fds = [left.fileno(), self.placeholder(),
                    channels[0].fileno(), channels[2].fileno(), w,
                    directory, r]

    def placeholder(self, sealed=True, extra=0):
        # Anonymous framing only, with a sparse zero tail. No live credentials.
        fd = os.memfd_create("fixture", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        try:
            os.fchmod(fd, 0o600)
            header = struct.pack(">H", 256)
            for field in (socket.gethostname().encode(), b"42", b"MIT-MAGIC-COOKIE-1"):
                header += struct.pack(">H", len(field)) + field
            os.write(fd, header + struct.pack(">H", 16))
            os.ftruncate(fd, len(header) + 18 + extra)
            if sealed:
                self.assertEqual(self.lib.seal_placeholder(fd), 0)
            read = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_CLOEXEC)
            self.addCleanup(os.close, read)
            return read
        finally:
            os.close(fd)

    def check(self, result, display=42, fault=0):
        before = set(os.listdir("/proc/self/fd"))
        actual = self.lib.inspect_plan((ctypes.c_int * 7)(*self.fds), display, fault)
        self.assertEqual(actual, result)
        self.assertEqual(before, set(os.listdir("/proc/self/fd")))
        self.assertTrue(all(not os.get_inheritable(fd) for fd in self.fds))

    def test_real_listener(self):
        try:
            owner = PrivateListener.open(self.directory)
        except PathnameUnavailable as exc:
            if exc.errno != errno.EPERM or os.getenv("ALLYFG_REQUIRE_PATHNAME_TESTS") == "1":
                raise
            self.skipTest("AF_UNIX pathname creation denied")
        self.addCleanup(owner.close)
        grant = owner.prepare_neutral_handoff()
        self.addCleanup(grant.close)
        self.fds[0] = grant.borrow_for_neutral_fixture()
        self.fds[5:] = [owner._dirfd, owner._nodefd]
        self.check(1)
        self.check(2, fault=4)
        self.check(0, display=43)
        self.check(0, fault=1)

    def test_arguments_and_retirement(self):
        self.check(1, fault=10)
        self.check(2, fault=14)

    def test_retirement_unexpected_inheritable(self):
        self.check(2, fault=15)

    def test_retirement_unexpected_shared_blocking(self):
        self.check(2, fault=16)
        self.assertTrue(os.get_blocking(self.fds[0]))
        os.set_blocking(self.fds[0], False)  # test-only original fixture reset

    def test_postdup_identity_mismatch_no_leak(self):
        # Distinct neutral placeholder NODE, so constructor passes the
        # role uniqueness preflight before the injected duplicate mismatch.
        node=os.memfd_create("neutral-node",os.MFD_CLOEXEC)
        self.addCleanup(os.close,node)
        self.fds[6]=node
        self.check(0, fault=7)

    def test_named_local_shape_mock_rejected(self):
        # Actual socketpair peer; test-only getsockname interception makes
        # only local endpoint named. The formatter must reject it.
        self.check(0, fault=17)

    def test_named_wayland_channel_rejected(self):
        try:
            listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(str(Path(self.directory)/"neutral-wm.sock"))
        except PermissionError as exc:
            if exc.errno!=errno.EPERM or os.getenv("ALLYFG_REQUIRE_PATHNAME_TESTS")=="1":
                raise
            self.skipTest("AF_UNIX pathname creation denied")
        listener.listen(1)
        client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.addCleanup(client.close)
        client.connect(str(Path(self.directory)/"neutral-wm.sock"))
        accepted,_=listener.accept()
        self.addCleanup(accepted.close)
        self.fds[2]=accepted.fileno()
        self.check(0,fault=10)

    def test_ownership(self):
        for fault in (1, 2, 3):
            self.check(0, fault=fault)
        self.fds[3] = self.fds[2]
        self.check(0)

    def test_exact_address(self):
        expected = b"/proc/self/fd/7/title-x11.sock\0"
        self.assertEqual(self.lib.check_address(expected, len(expected)), 1)
        for bad in (expected[:-1], expected + b"x", b"/tmp/.X11-unix/X42\0",
                    b"\0" + expected[1:], expected.replace(b"7", b"8")):
            self.assertEqual(self.lib.check_address(bad, len(bad)), 0)

    def test_no_alternative_transport(self):
        self.check(0)

    def test_authority_shape(self):
        self.check(0, display=43, fault=10)
        self.fds[1] = self.placeholder(sealed=False)
        self.check(0, fault=10)
        self.fds[1] = self.placeholder(extra=1)
        self.check(0, fault=10)


if __name__ == "__main__":
    unittest.main()
