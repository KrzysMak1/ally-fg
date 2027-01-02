"""Neutral bootstrap only; no compositor or actual user display."""
import errno
import os
import socket
import struct
import sys
import select
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest.mock import patch

import headless_runtime as runtime


class BootstrapTests(unittest.TestCase):
    def test_exact_listener_and_extra_listener(self):
        raw = (b"Num RefCount Protocol Flags Type St Inode Path\n"
               b"0: 2 0 00010000 0001 01 77 /tmp/private/x-only\n"
               b"0: 2 0 00000000 0001 03 78\n"
               b"0: 2 0 00010000 0001 01 99 @other\n")
        runtime.check_unix(raw, {77, 78}, Path("/tmp/private/x-only"), 77)
        with self.assertRaises(runtime.Hold):
            runtime.check_unix(raw, {77, 78, 99}, Path("/tmp/private/x-only"), 77)
        with self.assertRaises(runtime.Hold):
            runtime.check_unix(raw, {78}, Path("/tmp/private/x-only"), 77)

    def test_tcp_listener_not_connected_or_foreign(self):
        raw = (b"  sl local_address rem_address st tx_queue tr tm->when retrnsmt uid timeout inode\n"
               b"0: x x 01 x x x x x 77\n"
               b"1: x x 0A x x x x x 99\n")
        runtime.check_tcp(raw, {77})
        with self.assertRaises(runtime.Hold):
            runtime.check_tcp(raw, {99})
        with self.assertRaises(runtime.Hold):
            runtime.check_tcp(b"", {77})

    def test_exact_child_and_display_receipt(self):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        for receipt, valid in ((b"42\n", True), (b"43\n", False), (b"42\nextra", False)):
            with tempfile.TemporaryDirectory() as work:
                with runtime.Child(["/usr/bin/sleep", "10"], {"PATH": "/usr/bin"}, work) as child:
                    child.live()
                    rd, wr = os.pipe2(os.O_CLOEXEC)
                    try:
                        os.write(wr, receipt)
                        os.close(wr); wr = -1
                        if valid:
                            runtime.wait_display(child, rd, time.monotonic() + 1)
                        else:
                            with self.assertRaises(runtime.Hold):
                                runtime.wait_display(child, rd, time.monotonic() + 1)
                    finally:
                        os.close(rd)
                        if wr >= 0:
                            os.close(wr)
                self.assertIsNotNone(child.proc.returncode)
                self.assertIsNone(child.pidfd)

    def test_echild_closes_owned_pidfd_without_numeric_signal(self):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        with tempfile.TemporaryDirectory() as work:
            child = runtime.Child(["/usr/bin/true"], {"PATH": "/usr/bin"}, work)
            fd = child.pidfd
            self.assertEqual(child.proc.wait(timeout=2), 0)  # deliberate lost owner
            with patch.object(runtime.os, "killpg") as kill:
                with self.assertRaisesRegex(runtime.Hold, "lost direct-child ownership"):
                    child.close()
            kill.assert_not_called()
            self.assertIsNone(child.pidfd)
            with self.assertRaises(OSError) as exc:
                os.fstat(fd)
            self.assertEqual(exc.exception.errno, errno.EBADF)

    def test_partial_and_complete_setup_descriptor_cleanup(self):
        before = set(os.listdir("/proc/self/fd"))
        challenge = runtime.SyntheticChallenge()
        with patch.object(runtime.os, "pipe2", side_effect=OSError(errno.EMFILE, "injected")):
            with self.assertRaises(OSError):
                with runtime.setup_descriptors(challenge):
                    self.fail("failed allocation must not yield descriptors")
        self.assertEqual(set(os.listdir("/proc/self/fd")), before)
        with self.assertRaisesRegex(RuntimeError, "injected after complete allocation"):
            with runtime.setup_descriptors(challenge) as (auth, rd, wr, close_writer):
                for fd in (auth, rd, wr):
                    os.fstat(fd)
                close_writer()
                self.assertEqual(os.read(rd, 1), b"")
                # A new FD at the same slot must not be closed a second time.
                replacement = os.open("/dev/null", os.O_RDONLY | os.O_CLOEXEC)
                self.addCleanup(os.close, replacement)
                self.assertEqual(replacement, wr)
                raise RuntimeError("injected after complete allocation")
        os.fstat(replacement)
        self.assertEqual(set(os.listdir("/proc/self/fd")), before | {str(replacement)})

    def test_fixed_child_exit_diagnostics_without_reap(self):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        with tempfile.TemporaryDirectory() as work:
            with runtime.Child(["/usr/bin/false"], {"PATH": "/usr/bin"}, work,
                               role="neutral child") as child:
                poll = select.poll()
                poll.register(child.pidfd, select.POLLIN)
                self.assertTrue(poll.poll(1000))
                with self.assertRaisesRegex(runtime.Hold, r"^neutral child exited \(wait code [0-9]+, status 1\)$"):
                    child.live()
                self.assertIsNone(child.proc.returncode)
            self.assertEqual(child.proc.returncode, 1)
            self.assertIsNone(child.pidfd)

    def test_untrusted_or_missing_executable(self):
        with self.assertRaises(runtime.Hold):
            runtime.pinned_executable("relative")
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "not-executable"
            exe.write_bytes(b"neutral")
            with self.assertRaises(runtime.Hold):
                runtime.pinned_executable(exe)

    def test_setup_read_diagnostic_real_credentials_and_timeout(self):
        challenge = runtime.SyntheticChallenge()
        kind = runtime.Credential.NONE
        expected = (os.getpid(), os.getuid(), os.getgid())
        for wrong_peer in (False, True):
            client, peer = socket.socketpair()
            with client, peer:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
                # Queue a neutral complete SetupFailed response; the
                # client request goes the other way and remains unread.
                peer.sendall(struct.pack("<BBHHH", 0, 1, 11, 0, 1) + b"x\0\0\0")
                identity = (expected[0]+1, *expected[1:]) if wrong_peer else expected
                result, reason = runtime.diagnose_exchange(client, challenge, kind, identity, 1000)
                self.assertEqual((result, reason),
                                 (runtime.SetupOutcome.HOLD, "header-credential-or-ancillary")
                                 if wrong_peer else (runtime.SetupOutcome.FAILED, "complete"))
        client, peer = socket.socketpair()
        with client, peer:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            self.assertEqual(runtime.diagnose_exchange(client, challenge, kind, expected, 50),
                             (runtime.SetupOutcome.HOLD, "header-read-deadline"))

    def test_actual_child_epoll_registration_and_readiness_diagnostic(self):
        parent, peer = socket.socketpair()
        with parent, peer, tempfile.TemporaryDirectory() as work:
            rd, wr = os.pipe2(os.O_CLOEXEC)
            try:
                code = ("import os,select,sys,time;"
                        "ep=select.epoll();ep.register(int(sys.argv[1]),select.EPOLLIN);"
                        "os.write(int(sys.argv[2]),b'R');time.sleep(10)")
                with runtime.Child([sys.executable, "-B", "-c", code,
                                    str(parent.fileno()), str(wr)],
                                   {"PATH": "/usr/bin"}, work, (parent.fileno(), wr)) as child:
                    os.close(wr); wr = -1
                    self.assertTrue(runtime.select.select([rd], [], [], 2)[0])
                    self.assertEqual(os.read(rd, 1), b"R")
                    inode = os.fstat(parent.fileno()).st_ino
                    fixed_path = Path(work) / "not-a-pathname-listener"
                    self.assertEqual(runtime.dispatch_snapshot(child, fixed_path, inode, parent),
                                     "epoll-read=yes backlog-readable=no private-connected=0")
                    peer.sendall(b"x")
                    self.assertEqual(runtime.dispatch_snapshot(child, fixed_path, inode, parent),
                                     "epoll-read=yes backlog-readable=yes private-connected=0")
                    self.assertEqual(parent.recv(1), b"x")
            finally:
                os.close(rd)
                if wr >= 0:
                    os.close(wr)

    def test_epoll_row_requires_complete_identity(self):
        row = b"tfd: 5 events: 19 data: bbbb pos:0 ino:175 sdev:8"
        self.assertTrue(runtime.epoll_row_matches(row, {5}, 0x175, 8))
        for bad in (row.replace(b"ino:175", b"ino:176"), row.replace(b"sdev:8", b"sdev:9"),
                    row.replace(b" sdev:8", b""), row.replace(b" ino:175", b""),
                    row.replace(b"events: 19", b"events: 18"), row + b" ino:175"):
            self.assertFalse(runtime.epoll_row_matches(bad, {5}, 0x175, 8))
        self.assertFalse(runtime.epoll_row_matches(row, {6}, 0x175, 8))

    def test_epoll_old_open_file_slot_reuse_not_registration(self):
        old, old_peer = socket.socketpair()
        new, new_peer = socket.socketpair()
        with old, old_peer, new, new_peer, tempfile.TemporaryDirectory() as work:
            rd, wr = os.pipe2(os.O_CLOEXEC)
            try:
                code = ("import os,select,sys,time;"
                        "a,b,w=map(int,sys.argv[1:]);"
                        "ep=select.epoll();ep.register(a,select.EPOLLIN);"
                        "alias=os.dup(a);os.close(a);os.dup2(b,a);"
                        "os.write(w,b'R');time.sleep(10)")
                with runtime.Child([sys.executable, "-B", "-c", code,
                                    str(old.fileno()), str(new.fileno()), str(wr)],
                                   {"PATH": "/usr/bin"}, work,
                                   (old.fileno(), new.fileno(), wr)) as child:
                    os.close(wr); wr = -1
                    self.assertTrue(runtime.select.select([rd], [], [], 2)[0])
                    self.assertEqual(os.read(rd, 1), b"R")
                    inode = os.fstat(new.fileno()).st_ino
                    fixed_path = Path(work) / "not-a-pathname-listener"
                    # The child's registered numeric slot now names B, but
                    # epoll's retained open file is still A via alias.
                    self.assertEqual(runtime.dispatch_snapshot(child, fixed_path, inode, new),
                                     "epoll-read=no backlog-readable=no private-connected=0")
            finally:
                os.close(rd)
                if wr >= 0:
                    os.close(wr)


if __name__ == "__main__":
    unittest.main()
