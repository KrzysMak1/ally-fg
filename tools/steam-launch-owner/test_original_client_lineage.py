"""Neutral real pidfd/socketpair/process-lineage fixtures; no game or Xserver."""
import array
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from launch_owner import LaunchOwner,encode_registration,CRED
import original_client_lineage as lineage

# Each original client creates its own actual stream socketpair. The other
# endpoint travels to the test owner by SCM_RIGHTS, never a claimed peer pid.
PEER = r'''
import array,os,socket,sys
channel=socket.socket(fileno=int(sys.argv[1]))
a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
channel.sendmsg([b'P'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[a.fileno()]))])
a.close();b.sendall(b'X')
# EOF on the control channel retires the neutral original client.
channel.recv(1)
b.close();channel.close()
'''
PARENT = r'''
import subprocess,sys
fd=int(sys.argv[1]); child=subprocess.Popen([sys.executable,'-c',sys.argv[2],str(fd)],pass_fds=(fd,))
raise SystemExit(child.wait())
'''


# Original peer is an orphaned grandchild (adopted by the test subreaper),
# while the exact registered launch process remains live until control EOF.
REPARENT = r'''
import os,socket,sys
fd=int(sys.argv[1]); channel=socket.socket(fileno=fd)
mid=os.fork()
if mid==0:
    if os.fork()==0: os.execv(sys.executable,[sys.executable,'-c',sys.argv[2],str(fd)])
    os._exit(0)
os.waitpid(mid,0);channel.send(b'R');channel.recv(1)
'''
# Original connection-time peer exits, but a holder inherits the same
# stream. The registered root is a subreaper and reaps both neutral children.
INHERITED = r'''
import array,ctypes,os,socket,sys
assert ctypes.CDLL(None).prctl(36,1,0,0,0)==0
fd=int(sys.argv[1]);channel=socket.socket(fileno=fd)
client=os.fork()
if client==0:
    a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
    if os.fork()==0:
        a.close();b.sendall(b'X');channel.recv(1);os._exit(0)
    channel.sendmsg([b'P'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[a.fileno()]))]);os._exit(0)
os.waitpid(client,0);channel.send(b'R');os.wait()
'''


class LineageTests(unittest.TestCase):
    def setUp(self):
        self.owner=LaunchOwner(None,session=31)
        self.addCleanup(self.owner.close)

    def start(self,grandchild=False,register=True,special=None):
        tx,rx=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(tx.close);self.addCleanup(rx.close)
        args=([sys.executable,'-c',special,str(rx.fileno()),PEER] if special is not None else
              [sys.executable,'-c',PARENT,str(rx.fileno()),PEER] if grandchild else
              [sys.executable,'-c',PEER,str(rx.fileno())])
        process=subprocess.Popen(args,pass_fds=(rx.fileno(),))
        rx.close()
        def cleanup():
            tx.close()
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=2)
        self.addCleanup(cleanup)
        tx.settimeout(2)
        borrowed=None;retired=False
        for _ in range(2 if special is not None else 1):
            msg,anc,flags,_=tx.recvmsg(1,socket.CMSG_SPACE(array.array('i').itemsize),socket.MSG_CMSG_CLOEXEC)
            self.assertFalse(flags&(socket.MSG_CTRUNC|socket.MSG_TRUNC))
            if msg==b'R':
                self.assertEqual(anc,[]);self.assertFalse(retired);retired=True;continue
            self.assertEqual(msg,b'P');self.assertIsNone(borrowed)
            self.assertEqual(len(anc),1)
            self.assertEqual(anc[0][:2],(socket.SOL_SOCKET,socket.SCM_RIGHTS))
            rights=array.array('i');rights.frombytes(anc[0][2]);self.assertEqual(len(rights),1)
            borrowed=socket.socket(fileno=rights[0]);self.addCleanup(borrowed.close)
        self.assertIsNotNone(borrowed);self.assertEqual(retired,special is not None)
        if register:
            a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
            self.addCleanup(a.close)
            fd=os.pidfd_open(process.pid)
            try:a.sendmsg([encode_registration(42,process.pid)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
            finally:os.close(fd)
            self.assertIsNotNone(self.owner._accept_connected(b,time.monotonic()+1))
            self.owner.set_master(True)
        return process,tx,borrowed

    def check(self,borrowed,candidate=None):
        if candidate is None:candidate=self.owner.current_candidate()
        before=set(os.listdir('/proc/self/fd'))
        state=(self.owner.lease,self.owner.master,self.owner.revision,self.owner._lease_birth,self.owner._lease_pidfds)
        result=lineage.corroborate(self.owner,candidate,borrowed)
        self.assertEqual(set(os.listdir('/proc/self/fd')),before)
        self.assertEqual((self.owner.lease,self.owner.master,self.owner.revision,self.owner._lease_birth,self.owner._lease_pidfds),state)
        self.assertGreaterEqual(borrowed.fileno(),0)
        self.assertFalse(result.source_authority)
        self.assertFalse(result.current_socket_holder_verified)
        return result

    def test_direct_and_grandchild_original_peer(self):
        _,_,sock=self.start()
        result=self.check(sock);self.assertEqual(result.status,'corroborated_live_parent_chain');self.assertEqual(result.depth,0)
        sock.settimeout(1);self.assertEqual(sock.recv(1),b'X')  # helper never consumed pending data
        _,_,sock=self.start(grandchild=True)
        result=self.check(sock);self.assertEqual(result.status,'corroborated_live_parent_chain');self.assertEqual(result.depth,1)

    def test_unrelated_original_peer_and_wrong_owner(self):
        _,_,sock=self.start()
        _,_,other=self.start(register=False)
        self.assertEqual(self.check(other).reason,'outside_launch_or_reparented')
        candidate=self.owner.current_candidate();result=[]
        thread=threading.Thread(target=lambda:result.append(lineage.corroborate(self.owner,candidate,sock)))
        thread.start();thread.join(2);self.assertFalse(thread.is_alive())
        self.assertEqual(result[0].reason,'wrong_owner')
        self.assertEqual(self.check(sock).status,'corroborated_live_parent_chain')

    def test_stale_candidate_and_dead_original_peer_are_hold(self):
        process,channel,sock=self.start(grandchild=True)
        candidate=self.owner.current_candidate()
        self.owner.set_master(False);self.owner.set_master(True)
        self.assertEqual(self.check(sock,candidate).reason,'stale_launch')
        current=self.owner.current_candidate()
        channel.close();process.wait(timeout=2)
        self.assertEqual(self.check(sock,current).status,'hold')
        # The read-only helper did not revoke/close the owner's stale lease.
        self.assertIsNotNone(self.owner.lease)

    def test_actual_reparented_original_peer_outside_launch(self):
        # Only the neutral test process changes its own subreaper state,
        # so the intentionally orphaned grandchild is always reaped here.
        libc=ctypes.CDLL(None,use_errno=True);previous=ctypes.c_int()
        self.assertEqual(libc.prctl(37,ctypes.byref(previous),0,0,0),0)
        self.assertEqual(libc.prctl(36,1,0,0,0),0)
        try:
            process,channel,sock=self.start(special=REPARENT)
            pid=CRED.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CRED.size))[0]
            self.assertNotEqual(pid,process.pid)
            try:
                self.assertIsNone(process.poll())
                self.assertEqual(self.check(sock).reason,'outside_launch_or_reparented')
            finally:
                channel.close();process.wait(timeout=2)
                deadline=time.monotonic()+2
                while time.monotonic()<deadline:
                    reaped,_=os.waitpid(pid,os.WNOHANG)
                    if reaped:break
                    time.sleep(.005)
                else:self.fail('neutral reparented child failed to retire')
        finally:
            self.assertEqual(libc.prctl(36,previous.value,0,0,0),0)

    def test_original_peer_exit_despite_inherited_live_stream(self):
        process,channel,sock=self.start(special=INHERITED)
        self.assertIsNone(process.poll())
        sock.settimeout(1);self.assertEqual(sock.recv(1),b'X')  # actual inherited holder is live
        result=self.check(sock)
        self.assertEqual(result.status,'hold')
        self.assertIn(result.reason,('stale_original_peer','peer_pid_unavailable','original_peer_unavailable'))
        self.assertIsNone(process.poll())
        channel.close();process.wait(timeout=2)

    def test_retained_birth_and_namespace_mismatch(self):
        _,_,sock=self.start();old=self.owner._lease_birth
        self.owner._lease_birth=(old[0],old[1]+1)
        self.assertEqual(self.check(sock).reason,'stale_launch')
        self.owner._lease_birth=old
        retained=self.owner._lease_pidfds
        self.owner._lease_pidfds=(retained[0]+1,retained[1],retained[2])
        self.assertEqual(self.check(sock).reason,'stale_launch')
        self.owner._lease_pidfds=(retained[0],(0,0),retained[2])
        self.assertEqual(self.check(sock).reason,'stale_launch')
        self.owner._lease_pidfds=retained
        actual=lineage.namespace_identity
        def changed(pid):
            result=actual(pid)
            return result if pid==os.getpid() else ((1,1),result[1])
        with patch.object(lineage,'namespace_identity',side_effect=changed):
            self.assertEqual(self.check(sock).reason,'uid_or_namespace_mismatch')
        actual_metadata=lineage.metadata
        def changed_uid(path):
            result=actual_metadata(path)
            if path==f'/proc/{old[0]}/status':result[b'Uid']=(os.getuid()+1,)*4
            return result
        with patch.object(lineage,'metadata',side_effect=changed_uid):
            self.assertEqual(self.check(sock).reason,'uid_or_namespace_mismatch')

    def test_distinct_live_tasks_with_aliasing_pidfd_stat_identity_hold(self):
        _,_,sock=self.start(grandchild=True)
        peer=CRED.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CRED.size))[0]
        retained=self.owner._lease_pidfds
        original=lineage.fd_identity
        def alias(fd):
            info=lineage.metadata(f'/proc/self/fdinfo/{fd}')
            return retained[1] if info.get(b'Pid')==(peer,) else original(fd)
        with patch.object(lineage,'fd_identity',side_effect=alias):
            result=self.check(sock)
            self.assertEqual(result.status,'hold')
            self.assertEqual(result.reason,'ambiguous_pidfd_identity')
        self.assertEqual(self.check(sock).status,'corroborated_live_parent_chain')
        # For a direct peer both socket-specific and launch pidfds denote
        # the same live task. Matching dev/ino is legitimate in that case.
        _,_,direct=self.start()
        peer=CRED.unpack(direct.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CRED.size))[0]
        retained=self.owner._lease_pidfds
        with patch.object(lineage,'fd_identity',side_effect=alias):
            same=self.check(direct)
            self.assertEqual(same.status,'corroborated_live_parent_chain')
            self.assertEqual(same.depth,0)

    def test_depth_bound_and_changed_revalidation(self):
        _,_,sock=self.start(grandchild=True)
        with patch.object(lineage,'MAX_DEPTH',0):
            self.assertEqual(self.check(sock).reason,'depth_bound')
        with patch.object(lineage,'MAX_NS',0):
            self.assertEqual(self.check(sock).reason,'time_bound')
        original=lineage.process_snapshot
        seen={}
        def changed(pidfd,pid,uid,namespaces):
            stamp=original(pidfd,pid,uid,namespaces)
            seen[pid]=seen.get(pid,0)+1
            if pid!=os.getpid() and seen[pid]>1:
                from dataclasses import replace
                return replace(stamp,parent=stamp.parent+1)
            return stamp
        with patch.object(lineage,'process_snapshot',side_effect=changed):
            self.assertEqual(self.check(sock).reason,'identity_changed')


if __name__=='__main__':unittest.main()
