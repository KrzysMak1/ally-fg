"""Neutral private AF_UNIX peers only; no desktop or external process scan."""
import array
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

import wayland_peer_namespace as p


class TestPeerNamespace(unittest.TestCase):
    def expected(self):
        return os.getpid(),os.geteuid(),os.getegid(),Path(sys.executable)

    def test_actual_local_snapshot_and_borrowed_socket(self):
        a,b=socket.socketpair()
        try:
            before=(os.get_inheritable(a.fileno()),os.get_blocking(a.fileno()))
            result=p.probe(a.fileno(),*self.expected())
            self.assertTrue(result["socket_peer_pidfd_live"])
            self.assertTrue(result["same_mount_namespace"])
            self.assertTrue(result["same_user_namespace"])
            self.assertTrue(result["same_pid_namespace"])
            self.assertTrue(result["same_root_directory"])
            self.assertTrue(result["current_effective_ids_match"])
            self.assertTrue(result["expected_executable_inode_match"])
            self.assertFalse(result["direct_compositor_verified"])
            self.assertFalse(result["peer_namespace_equivalence_verified"])
            self.assertFalse(result["device_identity_verified"])
            self.assertEqual(before,(os.get_inheritable(a.fileno()),os.get_blocking(a.fileno())))
            a.sendall(b"x")
            self.assertEqual(b.recv(1),b"x")
        finally:
            a.close();b.close()

    def test_wrong_expected_pid_uid_gid_and_executable(self):
        a,b=socket.socketpair()
        pid,uid,gid,exe=self.expected()
        try:
            for current in ((pid+1,uid,gid,exe),(pid,uid+1,gid,exe),(pid,uid,gid+1,exe),
                            (pid,uid,gid,Path("/bin/false"))):
                with self.subTest(current=current),self.assertRaises((ValueError,OSError)):
                    p.probe(a.fileno(),*current)
            a.sendall(b"x");self.assertEqual(b.recv(1),b"x")
        finally:
            a.close();b.close()

    def test_no_numeric_pidfd_fallback(self):
        a,b=socket.socketpair()
        try:
            with patch.object(p,"SO_PEERPIDFD",99999):
                with self.assertRaises(OSError):
                    p.probe(a.fileno(),*self.expected())
            a.sendall(b"x");self.assertEqual(b.recv(1),b"x")
        finally:
            a.close();b.close()

    def test_namespace_mismatch_refused(self):
        a,b=socket.socketpair()
        actual=p.proc_snapshot
        def different(stack,proc_dir,exe=False):
            result=actual(stack,proc_dir,exe)
            if exe:
                result["mnt"]=(0,0)
            return result
        try:
            with patch.object(p,"proc_snapshot",side_effect=different):
                with self.assertRaises(ValueError):
                    p.probe(a.fileno(),*self.expected())
        finally:
            a.close();b.close()

    def test_reaped_original_peer_refused(self):
        control,send=socket.socketpair()
        child=os.fork()
        if child==0:
            try:
                control.close()
                a,b=socket.socketpair()
                send.sendmsg([b"x"],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array("i",[a.fileno()]))])
                a.close();b.close();send.close()
            finally:
                os._exit(0)
        send.close()
        fd=None
        reaped=False
        try:
            control.settimeout(3)
            msg,anc,flags,_=control.recvmsg(1,socket.CMSG_SPACE(array.array("i").itemsize),
                                             socket.MSG_CMSG_CLOEXEC)
            self.assertEqual(msg,b"x")
            self.assertFalse(flags&socket.MSG_CTRUNC)
            for level,kind,data in anc:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    numbers=array.array("i");numbers.frombytes(data)
                    self.assertEqual(len(numbers),1)
                    fd=numbers[0]
            self.assertIsNotNone(fd)
            waited,status=os.waitpid(child,0);reaped=True
            self.assertEqual(waited,child)
            self.assertEqual(status,0)
            with self.assertRaises((ValueError,OSError)):
                p.probe(fd,child,os.geteuid(),os.getegid(),Path(sys.executable))
        finally:
            if fd is not None:
                os.close(fd)
            control.close()
            if not reaped:
                os.waitpid(child,0)

    def test_forwarded_holder_is_not_attested(self):
        # Socketpair credentials are the original creator's, not proof of
        # who currently holds the endpoint. Child inherits the peer side.
        a,b=socket.socketpair()
        owner=self.expected()
        child=os.fork()
        if child==0:
            try:
                a.close()
                b.settimeout(3)
                ok=b.recv(1)==b"x"
                b.close()
                os._exit(0 if ok else 1)
            except BaseException:
                os._exit(2)
        b.close()
        try:
            result=p.probe(a.fileno(),*owner)
            self.assertTrue(result["expected_credentials_match"])
            self.assertFalse(result["direct_compositor_verified"])
            self.assertFalse(result["peer_namespace_equivalence_verified"])
            a.sendall(b"x")
        finally:
            a.close()
            waited,status=os.waitpid(child,0)
            self.assertEqual(waited,child)
            self.assertEqual(status,0)


if __name__=="__main__":
    unittest.main()
