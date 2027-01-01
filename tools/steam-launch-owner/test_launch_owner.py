import os
import errno
import array
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from launch_owner import LaunchOwner, connect_child, encode_registration, candidate_appid

SCRIPT = Path(__file__).with_name('launch_owner.py')

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'lease.sock'
        self.owner = LaunchOwner(None, session=17)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.owner.close)

    def child(self, delay=1, code=0):
        p = subprocess.Popen([sys.executable, '-c', f'import time; time.sleep({delay}); raise SystemExit({code})'])
        def cleanup():
            if p.poll() is None: p.terminate()
            p.wait(timeout=2)
        self.addCleanup(cleanup)
        return p

    def register(self, p, app):
        s, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(s.close)
        fd=os.pidfd_open(p.pid)
        try: s.sendmsg([encode_registration(app,p.pid)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
        finally: os.close(fd)
        snap = self.owner._accept_connected(receiver,time.monotonic()+1)
        self.assertIsNotNone(snap)
        return s, snap

    def test_actual_child_switch_relaunch_exit_master(self):
        p = self.child(2)
        first, a = self.register(p, 123)
        self.assertEqual((a.steam_session,a.launch_epoch,a.app_id,a.pid),(17,1,123,p.pid))
        self.assertEqual(self.owner.current_launch(),a)
        self.assertIsNone(self.owner.current_candidate())
        self.owner.set_master(True)
        c = self.owner.current_candidate(); self.assertEqual(c.launch,a)
        self.owner.set_master(False)
        self.assertIsNone(self.owner.current_candidate()); self.assertFalse(self.owner.is_current(c))
        self.owner.set_master(True)
        self.assertNotEqual(c,self.owner.current_candidate()); self.assertFalse(self.owner.is_current(c))
        q = self.child(2)
        second,b = self.register(q,123)
        self.assertEqual(b.launch_epoch,2); self.assertFalse(self.owner.is_current(c))
        self.assertEqual(first.recv(1),b'')
        r=self.child(.25); third,d=self.register(r,456)
        self.assertEqual((d.launch_epoch,d.app_id),(3,456)); self.assertEqual(second.recv(1),b'')
        self.assertEqual(r.wait(timeout=2),0)
        self.assertIsNone(self.owner.current_launch()); self.assertIsNone(self.owner.current_candidate())
        self.assertEqual(third.recv(1),b'')

    def test_peer_socket_closure_and_extra_packet_revoke(self):
        p=self.child(2); s,a=self.register(p,123); s.close()
        self.assertIsNone(self.owner.current_launch())
        q=self.child(2); t,b=self.register(q,123); t.send(b'extra')
        self.assertIsNone(self.owner.current_launch()); self.assertIsNone(q.poll())

    def test_reject_other_pid_and_ordinary_fd(self):
        p=self.child(2)
        for pid,descriptor in [(os.getpid(),os.pidfd_open(os.getpid())),(p.pid,os.open('/dev/null',os.O_RDONLY)),(p.pid,os.pidfd_open(os.getpid()))]:
            s,receiver=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
            try:
                s.sendmsg([encode_registration(123,pid)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[descriptor]))])
                self.assertIsNone(self.owner._accept_connected(receiver,time.monotonic()+1)); self.assertIsNone(self.owner.current_launch())
            finally: s.close(); os.close(descriptor)

    def test_malformed_packets_and_duplicate_live_registration(self):
        p=self.child(2); sender,first=self.register(p,123)
        fd=os.pidfd_open(p.pid)
        try:
            for packet,rights in [(encode_registration(456,p.pid),[fd]),(b'x',[fd]),(encode_registration(123,p.pid)+b'x',[fd]),(encode_registration(123,p.pid),[]),(encode_registration(123,p.pid),[fd,fd])]:
                s,r=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                with s:
                    anc=[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',rights))] if rights else []
                    s.sendmsg([packet],anc)
                    self.assertIsNone(self.owner._accept_connected(r,time.monotonic()+1))
                    self.assertEqual(self.owner.current_launch(),first)
        finally: os.close(fd)
        self.owner.close(); self.assertEqual(sender.recv(1),b'')
        s,r=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with s: self.assertIsNone(self.owner._accept_connected(r,time.monotonic()+1))

    def test_superseded_child_cannot_reregister(self):
        p=self.child(2); old,a=self.register(p,123)
        q=self.child(2); current,b=self.register(q,456)
        s,r=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        fd=os.pidfd_open(p.pid)
        with s:
            try: s.sendmsg([encode_registration(123,p.pid)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
            finally: os.close(fd)
            self.assertIsNone(self.owner._accept_connected(r,time.monotonic()+1))
        self.assertEqual(self.owner.current_launch(),b)

    def test_strict_appid_no_environment_inference(self):
        for value in ('0','769','01','-1',' 1','4294967296','１２３',''):
            with self.assertRaises(ValueError): candidate_appid(value)
        self.assertEqual(candidate_appid('4294967295'),4294967295)

    def endpoint(self):
        try: owner=LaunchOwner(self.path,session=18)
        except PermissionError as e:
            if e.errno != errno.EPERM: raise
            self.skipTest('pathname AF_UNIX socket denied by environment; private socketpair covered')
        self.addCleanup(owner.close)
        return owner

    def test_wrapper_real_child_argv_exit(self):
        owner=self.endpoint()
        wrapper=subprocess.Popen([sys.executable,str(SCRIPT),'--socket',str(self.path),'--appid','371','--',sys.executable,'-c','import sys,time; assert sys.argv[1:]==["one two","--literal"];time.sleep(.4);sys.exit(7)','one two','--literal'])
        self.addCleanup(lambda: wrapper.wait(timeout=3))
        snap=owner.accept_next(2)
        self.assertIsNotNone(snap); self.assertEqual(snap.app_id,371)
        self.assertNotEqual(snap.pid,wrapper.pid)
        self.assertEqual(wrapper.wait(timeout=3),7)
        self.assertIsNone(owner.current_launch())

    def test_wrapper_missing_endpoint_preserves_command(self):
        result=subprocess.run([sys.executable,str(SCRIPT),'--socket',str(self.path),'--appid','371','--',sys.executable,'-c','import sys; assert sys.argv[1:]==["one two","--literal"];sys.exit(7)','one two','--literal'],capture_output=True,timeout=3)
        self.assertEqual(result.returncode,7); self.assertIn(b'candidate unavailable',result.stderr)

    def test_refuse_existing_socket_and_unprivate_directory(self):
        owner=self.endpoint()
        with self.assertRaises(OSError): LaunchOwner(self.path,session=18)
        self.assertTrue(self.path.is_socket())
        other=Path(self.temp.name)/'public'; other.mkdir(mode=0o755)
        with self.assertRaises((OSError,ValueError)): LaunchOwner(other/'s.sock',session=18)
        link=Path(self.temp.name)/'link'; link.symlink_to(other,target_is_directory=True)
        with self.assertRaises((OSError,ValueError)): LaunchOwner(link/'s.sock',session=18)

if __name__=='__main__': unittest.main()
