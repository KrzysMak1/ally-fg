"""Neutral bootstrap only; no compositor or actual user display."""
import errno
import os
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


if __name__ == "__main__":
    unittest.main()
