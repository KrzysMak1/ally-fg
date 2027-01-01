"""Private synthetic socket paths only; no Xserver or user socket access."""
import errno
import os
import socket
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from private_x11_listener import PrivateListener, ListenerHold, PathnameUnavailable, SOCKET_NAME


class PrivateListenerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="afgx11-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.path = self.directory / SOCKET_NAME

    def real_lease(self):
        # Skip only the explicit inability to create/bind a *new* neutral
        # pathname socket in the environment. Other errors remain failures.
        try:
            lease = PrivateListener.open(str(self.directory))
        except PathnameUnavailable as exc:
            if os.environ.get("ALLYFG_REQUIRE_PATHNAME_TESTS") == "1":
                raise
            self.skipTest("neutral pathname AF_UNIX unavailable: " + str(exc.errno))
        self.addCleanup(lease.close)
        return lease

    def test_no_elevated_owner(self):
        with patch("private_x11_listener.os.geteuid", return_value=0):
            with self.assertRaises(ListenerHold):
                PrivateListener.open(str(self.directory))

    def test_existing_file_is_not_overwritten(self):
        self.path.write_bytes(b"untouched")
        with self.assertRaises(ListenerHold):
            PrivateListener.open(str(self.directory))
        self.assertEqual(self.path.read_bytes(), b"untouched")

    def test_existing_symlink_is_not_overwritten(self):
        self.path.symlink_to("missing")
        with self.assertRaises(ListenerHold):
            PrivateListener.open(str(self.directory))
        self.assertTrue(self.path.is_symlink())

    def test_nonprivate_directory_and_symlink_are_refused(self):
        self.directory.chmod(0o755)
        with self.assertRaises(ListenerHold):
            PrivateListener.open(str(self.directory))
        self.directory.chmod(0o700)
        alias = self.directory / "alias"
        alias.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(ListenerHold):
            PrivateListener.open(str(alias))
        self.assertFalse(self.path.exists())

    def test_noncanonical_relative_and_long_path_refused(self):
        for name in (".", str(self.directory)+"/", str(self.directory)+"/../"+self.directory.name,
                     "\0abstract", "/"+"a"*108):
            with self.subTest(name=name), self.assertRaises(ListenerHold):
                PrivateListener.open(name)
        self.assertFalse(self.path.exists())

    def test_socket_creation_failure_has_no_artifact(self):
        with patch("private_x11_listener.socket.socket", side_effect=PermissionError(errno.EPERM, "neutral")):
            with self.assertRaises(PermissionError):
                PrivateListener.open(str(self.directory))
        self.assertFalse(self.path.exists())

    def test_recycled_numeric_thread_identity_cannot_close(self):
        lease = PrivateListener()
        # Simulate numeric get_ident/native ID recycling deterministically,
        # without requiring pathname sockets or platform-specific reuse.
        other = threading.Thread()
        with patch("private_x11_listener.threading.current_thread", return_value=other):
            with self.assertRaisesRegex(ListenerHold, "wrong listener owner process/thread"):
                lease.close()
            with self.assertRaisesRegex(ListenerHold, "wrong listener owner process/thread"):
                lease.borrow_fd()
        self.assertIsNone(lease._closed)
        self.assertTrue(lease.close())

    def test_inherited_pid_cannot_close_even_same_thread_identity(self):
        lease = PrivateListener()
        with patch("private_x11_listener.os.getpid", return_value=os.getpid()+1):
            with self.assertRaisesRegex(ListenerHold, "wrong listener owner process/thread"):
                lease.close()
            with self.assertRaisesRegex(ListenerHold, "wrong listener owner process/thread"):
                lease.borrow_fd()
        self.assertIsNone(lease._closed)
        self.assertTrue(lease.close())

    def test_borrowed_fd_replacement_close_does_not_close_unowned_fd(self):
        # Actual unnamed neutral socketpair: test the FD cleanup branch
        # without requiring pathname socket syscalls or a real Xserver.
        lease = PrivateListener()
        first, second = socket.socketpair()
        with second:
            fd = first.fileno()
            info = os.fstat(fd)
            lease._listener = first
            lease._fd_id = (info.st_dev, info.st_ino)
            os.dup2(second.fileno(), fd)
            try:
                self.assertFalse(lease.close())
                self.assertEqual(os.fstat(fd).st_ino, os.fstat(second.fileno()).st_ino)
            finally:
                # The replacement is ours, not the lease's.
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_bound_but_unidentified_node_is_uncertain(self):
        lease = PrivateListener()
        lease._bound_created = True
        self.assertFalse(lease.close())

    def test_actual_listener_peer_and_cleanup(self):
        lease = self.real_lease()
        node = self.path.lstat()
        self.assertTrue(stat.S_ISSOCK(node.st_mode))
        self.assertEqual(stat.S_IMODE(node.st_mode), 0o600)
        self.assertEqual(node.st_uid, os.geteuid())
        fd = lease.borrow_fd()
        self.assertFalse(os.get_inheritable(fd))
        self.assertFalse(os.get_blocking(fd))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(1)
            peer.connect(str(self.path))
            conn, creds = lease.accept_same_uid()
            with conn:
                self.assertEqual(creds, (os.getpid(), os.geteuid(), os.getegid()))
                self.assertFalse(conn.get_inheritable())
                self.assertFalse(conn.getblocking())
        with self.assertRaises(BlockingIOError):
            lease.accept_same_uid()
        self.assertTrue(lease.close())
        self.assertFalse(self.path.exists())
        with self.assertRaises(ListenerHold):
            lease.borrow_fd()
        self.assertTrue(lease.close())

    def test_existing_socket_is_never_unlinked_or_rebound(self):
        lease = self.real_lease()
        node = self.path.lstat()
        with self.assertRaises(ListenerHold):
            PrivateListener.open(str(self.directory))
        self.assertEqual(self.path.lstat().st_ino, node.st_ino)
        self.assertTrue(lease.close())

    def test_replacement_is_never_unlinked(self):
        lease = self.real_lease()
        self.path.unlink()
        self.path.write_bytes(b"replacement")
        with self.assertRaises(ListenerHold):
            lease.borrow_fd()
        self.assertFalse(lease.close())
        self.assertEqual(self.path.read_bytes(), b"replacement")

    def test_renamed_directory_revokes_old_lease_and_preserves_new_path(self):
        lease = self.real_lease()
        # Rename then restore before TemporaryDirectory.cleanup; never
        # hide a changed canonical directory behind a previous dirfd.
        parked = self.directory.with_name(self.directory.name+"-parked")
        self.directory.rename(parked)
        self.directory.mkdir(mode=0o700)
        try:
            self.path.write_bytes(b"new-directory")
            with self.assertRaises(ListenerHold):
                lease.borrow_fd()
            self.assertTrue(lease.close())
            self.assertEqual(self.path.read_bytes(), b"new-directory")
            self.assertFalse((parked/SOCKET_NAME).exists())
        finally:
            self.path.unlink()
            self.directory.rmdir()
            parked.rename(self.directory)

    def test_directory_mode_change_revokes_and_no_reuse(self):
        lease = self.real_lease()
        self.directory.chmod(0o755)
        with self.assertRaises(ListenerHold):
            lease.borrow_fd()
        self.directory.chmod(0o700)
        with self.assertRaises(ListenerHold):
            lease.borrow_fd()
        self.assertTrue(lease.close())
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
