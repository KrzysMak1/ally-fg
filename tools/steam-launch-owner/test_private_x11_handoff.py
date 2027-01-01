"""Actual neutral FD ownership tests, never a real Xwayland executable."""
import errno
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from private_x11_listener import PrivateListener, ListenerHold, PathnameUnavailable


class HandoffTest(unittest.TestCase):
    def neutral_parent(self):
        # The path admission is explicitly replaced only in these tests:
        # real Linux socketpair, real FD operations, no pathname/listening
        # qualification. Public production method still needs borrow_fd.
        owner = PrivateListener()
        first, second = socket.socketpair()
        first.setblocking(False)
        owner._listener = first
        node = os.fstat(first.fileno())
        owner._fd_id = (node.st_dev, node.st_ino)
        owner._revoked = False
        self.addCleanup(second.close)
        self.addCleanup(first.close)
        check = patch.object(owner, "borrow_fd", return_value=first.fileno())
        check.start()
        self.addCleanup(check.stop)
        return owner, first, second, check

    def test_one_duplicate_only_no_parent_close_or_accept_during_staging(self):
        owner, first, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        fd = grant.borrow_for_neutral_fixture()
        self.assertGreaterEqual(fd, 3)
        self.assertNotEqual(fd, first.fileno())
        self.assertEqual(os.fstat(fd).st_ino, os.fstat(first.fileno()).st_ino)
        self.assertFalse(os.get_inheritable(fd))
        self.assertFalse(os.get_blocking(fd))
        with self.assertRaisesRegex(ListenerHold, "already exposed"):
            grant.borrow_for_neutral_fixture()
        with self.assertRaises(ListenerHold):
            owner.close()
        with self.assertRaises(ListenerHold):
            owner.accept_same_uid()
        with self.assertRaises(ListenerHold):
            owner.prepare_neutral_handoff()
        self.assertTrue(grant.close())
        self.assertTrue(grant.close())
        with self.assertRaises(OSError):
            os.fstat(fd)
        with self.assertRaises(ListenerHold):
            grant.borrow_for_neutral_fixture()
        with self.assertRaises(ListenerHold):
            owner.prepare_neutral_handoff()
        self.assertTrue(owner.close())

    def test_recycled_duplicate_is_not_closed_and_parent_quarantines(self):
        owner, first, second, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        fd = grant.borrow_for_neutral_fixture()
        os.dup2(second.fileno(), fd)
        try:
            with self.assertRaises(ListenerHold):
                grant.borrow_for_neutral_fixture()
            self.assertFalse(grant.close())
            self.assertEqual(os.fstat(fd).st_ino, os.fstat(second.fileno()).st_ino)
            with self.assertRaises(ListenerHold):
                owner.close()
            with self.assertRaises(ListenerHold):
                owner.prepare_neutral_handoff()
            self.assertGreaterEqual(first.fileno(), 0)
        finally:
            os.close(fd)

    def test_unexpected_inheritable_flag_is_quarantined(self):
        owner, first, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        fd = grant.borrow_for_neutral_fixture()
        os.set_inheritable(fd, True)
        self.assertFalse(grant.close())
        self.assertFalse(first.get_inheritable())
        with self.assertRaises(OSError):
            os.fstat(fd)
        with self.assertRaises(ListenerHold):
            owner.close()

    def test_unexpected_blocking_shared_ofd_is_quarantined(self):
        owner, first, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        fd = grant.borrow_for_neutral_fixture()
        os.set_blocking(fd, True)
        self.assertTrue(os.get_blocking(first.fileno()))
        self.assertFalse(grant.close())
        # Own duplicate safely closed; neither original FD nor its changed
        # shared OFD state is silently modified/re-admitted.
        self.assertTrue(os.get_blocking(first.fileno()))
        with self.assertRaises(OSError):
            os.fstat(fd)
        with self.assertRaises(ListenerHold):
            owner.close()

    def test_stale_parent_refuses_grant_but_can_close_unpassed_duplicate(self):
        owner, _, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        with patch.object(owner, "borrow_fd", side_effect=ListenerHold("stale")):
            with self.assertRaises(ListenerHold):
                grant.borrow_for_neutral_fixture()
        self.assertTrue(grant.close())
        self.assertTrue(owner.close())

    def test_wrong_owner_and_fork_pid_no_duplicate_mutation(self):
        owner, _, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        with patch("private_x11_listener.os.getpid", return_value=os.getpid()+1):
            with self.assertRaises(ListenerHold):
                grant.borrow_for_neutral_fixture()
            with self.assertRaises(ListenerHold):
                grant.close()
            with self.assertRaises(ListenerHold):
                owner.prepare_neutral_handoff()
        self.assertGreaterEqual(grant.borrow_for_neutral_fixture(), 3)
        self.assertTrue(grant.close())
        self.assertTrue(owner.close())

    def test_duplicate_failure_is_spent_and_no_retry(self):
        owner, first, _, _ = self.neutral_parent()
        with patch("private_x11_listener.fcntl.fcntl", side_effect=OSError(errno.EMFILE, "neutral")):
            with self.assertRaises(OSError):
                owner.prepare_neutral_handoff()
        self.assertGreaterEqual(first.fileno(), 0)
        with self.assertRaises(ListenerHold):
            owner.prepare_neutral_handoff()
        self.assertTrue(owner.close())

    def test_actual_neutral_socketpair_exec_inherits_only_duplicate(self):
        owner, first, _, _ = self.neutral_parent()
        grant = owner.prepare_neutral_handoff()
        fd = grant.borrow_for_neutral_fixture()
        original = first.fileno()
        st = os.fstat(fd)
        # Actual exec with no shell and a single explicit CLOEXEC exception.
        # Path admission is mocked only in this test; this is not a listener.
        code = """import os,socket,sys
fd,original,dev,ino=map(int,sys.argv[1:])
s=socket.socket(fileno=fd)
assert s.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM
assert (os.fstat(fd).st_dev,os.fstat(fd).st_ino)==(dev,ino)
try: st=os.fstat(original)
except OSError: pass
else: assert (st.st_dev,st.st_ino)!=(dev,ino)
s.close()
"""
        try:
            proc = subprocess.run([sys.executable,"-I","-c",code,str(fd),str(original),
                                   str(st.st_dev),str(st.st_ino)], pass_fds=(fd,),
                                  close_fds=True, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                                  timeout=3,check=False)
            self.assertEqual(proc.returncode,0,proc.stderr.decode(errors="replace"))
            self.assertFalse(os.get_inheritable(original))
            self.assertFalse(os.get_inheritable(fd))
        finally:
            self.assertTrue(grant.close())
            self.assertTrue(owner.close())

    def test_real_private_path_child_inherits_only_explicit_duplicate(self):
        with tempfile.TemporaryDirectory(prefix="afgx11-") as directory:
            try:
                owner = PrivateListener.open(directory)
            except PathnameUnavailable as exc:
                if os.environ.get("ALLYFG_REQUIRE_PATHNAME_TESTS") == "1":
                    raise
                self.skipTest("neutral pathname AF_UNIX unavailable: " + str(exc.errno))
            try:
                original = owner.borrow_fd()
                grant = owner.prepare_neutral_handoff()
                try:
                    fd = grant.borrow_for_neutral_fixture()
                    # Explicit trusted neutral child, only the staged FD
                    # inherited, no Xserver executable or credentials.
                    code = """import os,socket,sys
fd,original,dev,ino=map(int,sys.argv[1:])
s=socket.socket(fileno=fd)
assert s.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)==1
assert (os.fstat(fd).st_dev,os.fstat(fd).st_ino)==(dev,ino)
try: st=os.fstat(original)
except OSError: pass
else: assert (st.st_dev,st.st_ino)!=(dev,ino)
s.close()
"""
                    st = os.fstat(fd)
                    proc = subprocess.run([sys.executable,"-I","-c",code,str(fd),str(original),
                                           str(st.st_dev),str(st.st_ino)], pass_fds=(fd,),
                                          close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE,timeout=3,check=False)
                    self.assertEqual(proc.returncode,0,proc.stderr.decode(errors="replace"))
                    self.assertFalse(os.get_inheritable(fd))
                    self.assertFalse(os.get_inheritable(original))
                finally:
                    self.assertTrue(grant.close())
            finally:
                self.assertTrue(owner.close())


if __name__ == "__main__":
    unittest.main()
