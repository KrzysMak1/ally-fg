"""Actual neutral Linux socket and credential fixtures, no Xserver or capture."""
import array
import os
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from launch_owner import LaunchOwner,child_birth
import test_original_client_lineage as fixture
import accepted_observation as obs

SENDER = r'''
import array,os,socket,struct,sys
channel=socket.socket(fileno=int(sys.argv[1]));accepted=int(sys.argv[2]);outside=int(sys.argv[3])
print('READY',flush=True)
for line in sys.stdin:
    mode,seq=line.split();seq=int(seq)
    wire=struct.pack('<4sHHQ',b'AXO1',1,0,seq)
    rights=[accepted]
    if mode=='extra':rights+=[accepted]
    if mode=='many':rights=[accepted]*253
    if mode=='outside':rights=[outside]
    if mode=='missing':rights=[]
    if mode=='badfd':rights=[0]
    if mode=='short':wire=wire[:-1]
    if mode=='long':wire+=b'x'
    if mode=='version':wire=wire[:4]+b'\x02\0'+wire[6:]
    if mode=='reserved':wire=wire[:6]+b'\x01\0'+wire[8:]
    anc=[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',rights))] if rights else []
    def send():channel.sendmsg([wire],anc)
    if mode=='fork':
        pid=os.fork()
        if pid==0:send();os._exit(0)
        _,status=os.waitpid(pid,0);assert status==0
    else:send()
    print('SENT',flush=True)
    if mode=='exit':break
'''


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.owner=LaunchOwner(None,session=33)
        self.addCleanup(self.owner.close)
        _,_,self.accepted=fixture.LineageTests.start(self)  # real direct-child original stream
        _,_,self.outside=fixture.LineageTests.start(self,register=False)
        self.channel,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(self.channel.close);self.addCleanup(child.close)
        self.channel.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        self.sender=subprocess.Popen([sys.executable,'-u','-c',SENDER,str(child.fileno()),str(self.accepted.fileno()),str(self.outside.fileno())],
            pass_fds=(child.fileno(),self.accepted.fileno(),self.outside.fileno()),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        child.close()
        def cleanup():
            self.sender.stdin.close()
            try:self.sender.wait(timeout=2)
            except subprocess.TimeoutExpired:self.sender.terminate();self.sender.wait(timeout=2)
            self.sender.stdout.close()
        self.addCleanup(cleanup)
        self.assertEqual(self.sender.stdout.readline().strip(),'READY')
        self.senderfd=os.pidfd_open(self.sender.pid);self.addCleanup(os.close,self.senderfd)
        self.birth=child_birth(self.sender.pid)
        self.candidate=self.owner.current_candidate()
        self.receiver=obs.ObservationReceiver(self.owner,self.candidate,self.channel,self.senderfd,self.birth)

    def send(self,mode='normal',seq=1):
        self.sender.stdin.write(f'{mode} {seq}\n');self.sender.stdin.flush()
        self.assertEqual(self.sender.stdout.readline().strip(),'SENT')

    def read(self):
        before=set(os.listdir('/proc/self/fd'))
        state=(self.owner.lease,self.owner.revision,self.owner.master,self.owner._lease_birth,self.owner._lease_pidfds)
        result=self.receiver.receive()
        self.assertEqual(set(os.listdir('/proc/self/fd')),before)
        self.assertEqual((self.owner.lease,self.owner.revision,self.owner.master,self.owner._lease_birth,self.owner._lease_pidfds),state)
        self.assertFalse(result.source_authority);self.assertFalse(result.current_socket_holder_verified)
        self.assertFalse(result.exclusive_title_verified)
        self.assertGreaterEqual(self.channel.fileno(),0);os.fstat(self.senderfd)
        return result

    def test_normal_two_observations_no_ack_or_data_read(self):
        self.assertEqual(self.read().status,'no_observation')
        for seq in (1,2):
            self.send(seq=seq);result=self.read()
            self.assertEqual((result.status,result.sequence,result.depth),('corroborated_live_parent_chain',seq,0))
            self.assertFalse(result.terminal)
        self.accepted.settimeout(1);self.assertEqual(self.accepted.recv(1),b'X')

    def test_replay_terminal_without_second_corroboration(self):
        self.send();self.assertEqual(self.read().status,'corroborated_live_parent_chain')
        self.send()
        with patch.object(obs.lineage,'corroborate') as call:
            self.assertEqual(self.read().reason,'sequence_mismatch')
        call.assert_not_called();self.assertTrue(self.read().terminal)

    def test_wrong_owner_does_not_consume(self):
        self.send();results=[]
        thread=threading.Thread(target=lambda:results.extend((self.receiver.receive(),self.receiver._terminal('foreign'))))
        thread.start();thread.join(2);self.assertFalse(thread.is_alive())
        self.assertEqual([x.reason for x in results],['wrong_owner','wrong_owner'])
        self.assertEqual(self.read().status,'corroborated_live_parent_chain')

    def test_forked_sender_rejected(self):
        self.send('fork')
        with patch.object(obs.lineage,'corroborate') as call:
            result=self.read()
        call.assert_not_called();self.assertTrue(result.terminal);self.assertEqual(result.reason,'sender_credentials_mismatch')

    def test_extra_rights_rejected_and_all_fds_closed(self):
        self.send('extra');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_maximum_rights_cleanup(self):
        self.send('many');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_missing_rights(self):
        self.send('missing');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_sequence_gap(self):
        self.send(seq=2);result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'sequence_mismatch')

    def test_outside_valid_observation_consumes_sequence_without_permission(self):
        self.send('outside');result=self.read()
        self.assertEqual((result.status,result.reason,result.sequence),('hold','outside_launch_or_reparented',1))
        self.assertFalse(result.terminal)
        self.send(seq=2);self.assertEqual(self.read().status,'corroborated_live_parent_chain')

    def test_kernel_unexpected_pidfd_ancillary_is_collected_and_refused(self):
        # Isolated actual kernel receive path. Normal receiver setup refuses
        # PASSPIDFD before consuming; this checks cleanup even if delivered.
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            a.setsockopt(socket.SOL_SOCKET,obs.SO_PASSPIDFD,1)
            before=set(os.listdir('/proc/self/fd'))
            b.sendmsg([obs.WIRE.pack(obs.MAGIC,obs.VERSION,0,1)],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[self.accepted.fileno()]))])
            _,anc,_,_=a.recvmsg(obs.WIRE.size,obs.ANC_BYTES,socket.MSG_CMSG_CLOEXEC)
            acquired,rights,credentials,valid=obs.ancillary(anc)
            try:
                self.assertFalse(valid);self.assertEqual(len(rights),1);self.assertEqual(len(credentials),1)
                self.assertEqual(len(acquired),2)
                self.assertTrue(any(kind==obs.SCM_PIDFD for _,kind,_ in anc))
            finally:self.assertTrue(obs.close_acquired(acquired))
            self.assertEqual(set(os.listdir('/proc/self/fd')),before)

    def test_truncated_packet_rejected_and_fd_closed(self):
        self.send('long');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_ancillary_truncation_closes_all_delivered_rights(self):
        self.send('many')
        with patch.object(obs,'ANC_BYTES',socket.CMSG_SPACE(obs.CRED.size)+socket.CMSG_SPACE(obs.INT.size)):
            result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_short_packet(self):
        self.send('short');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_wrong_version(self):
        self.send('version');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_reserved_nonzero(self):
        self.send('reserved');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'malformed_observation')

    def test_non_stream_rights_rejected(self):
        self.send('badfd');result=self.read()
        self.assertTrue(result.terminal);self.assertEqual(result.reason,'invalid_accepted_socket')

    def test_sender_exit_queued_message_not_admitted(self):
        self.send('exit');self.sender.wait(timeout=2)
        self.assertTrue(self.read().terminal)

    def test_stale_candidate_before_receive(self):
        self.send();self.owner.set_master(False);self.owner.set_master(True)
        with patch.object(obs.lineage,'corroborate') as call:
            self.assertEqual(self.read().reason,'stale_launch')
        call.assert_not_called()

    def test_invalid_setup_not_enable_or_repair_channel(self):
        self.channel.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,0)
        with self.assertRaises((ValueError,OSError)):
            obs.ObservationReceiver(self.owner,self.candidate,self.channel,self.senderfd,self.birth)
        self.assertEqual(self.channel.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED),0)
        self.channel.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        self.channel.setsockopt(socket.SOL_SOCKET,obs.SO_PASSPIDFD,1)
        with self.assertRaises((ValueError,OSError)):
            obs.ObservationReceiver(self.owner,self.candidate,self.channel,self.senderfd,self.birth)
        self.assertEqual(self.channel.getsockopt(socket.SOL_SOCKET,obs.SO_PASSPIDFD),1)
        self.channel.setsockopt(socket.SOL_SOCKET,obs.SO_PASSPIDFD,0)
        wrong=(self.birth[0],self.birth[1]+1)
        with self.assertRaises((ValueError,OSError)):
            obs.ObservationReceiver(self.owner,self.candidate,self.channel,self.senderfd,wrong)


if __name__=='__main__':unittest.main()
