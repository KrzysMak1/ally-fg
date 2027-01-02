"""Actual neutral kernel AXP1 packets against independently retained tasks."""
import os
from pathlib import Path
import signal
import socket
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import post_auth_observation as p
from post_auth_runtime import private, runtime, WIRE
from accepted_observation import SO_PASSPIDFD
from launch_owner import LaunchOwner,child_birth


class ReceiverTests(unittest.TestCase):
    @contextmanager
    def fixture(self):
        signal.signal(signal.SIGCHLD,signal.SIG_DFL)
        with tempfile.TemporaryDirectory() as work:
            with runtime.Child(['/usr/bin/sleep','20'],{'PATH':'/usr/bin'},work) as root:
                owner=LaunchOwner(None)
                with private.retained_candidate(owner,root) as candidate:
                    rx,tx=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_NONBLOCK|socket.SOCK_CLOEXEC)
                    read,write=os.pipe2(os.O_CLOEXEC)
                    try:
                        rx.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1);rx.setsockopt(socket.SOL_SOCKET,SO_PASSPIDFD,0)
                        # One neutral exact child writes each supplied record;
                        # optional rights intentionally exercise cleanup.
                        code=f'''import os,socket,array\nc=socket.socket(fileno={tx.fileno()})\nwhile True:\n b=os.read({read},89)\n if not b:break\n assert len(b)==89\n if b[0]:c.sendmsg([b[1:]],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[c.fileno()]))])\n else:c.send(b[1:])\n'''
                        with runtime.Child([sys.executable,'-I','-B','-c',code],{'PATH':'/usr/bin'},work,(read,tx.fileno())) as sender:
                            receiver=p.PostAuthReceiver(owner,candidate,rx,sender.pidfd,child_birth(sender.proc.pid),listener_epoch=7)
                            yield receiver,owner,root,sender,write
                    finally:
                        rx.close();tx.close();os.close(read);os.close(write)

    def packet(self,seq,serial,pid,identity,epoch=7):
        return WIRE.pack(b'AXP1',1,0,seq,epoch,serial,3,4,*identity,2,0x400000,pid,os.getuid(),os.getgid(),0)

    def send(self,r,fd,raw,rights=False):
        self.assertEqual(os.write(fd,bytes([rights])+raw),89)
        limit=time.monotonic()+2
        while time.monotonic()<limit:
            got=r.receive()
            if got.status!='no_observation':return got
            time.sleep(.005)
        self.fail('neutral AXP1 packet deadline')

    def test_exact_root_wrapper_and_valid_unknown_spend_sequence(self):
        with self.fixture() as (r,owner,root,sender,fd):
            known=owner._lease_pidfds
            with patch('os.pidfd_open',side_effect=AssertionError('no PID opens')):
                result=self.send(r,fd,self.packet(1,1,root.proc.pid,known[1]))
                self.assertEqual((result.status,result.original_role),('corroborated_retained_original_peer','launch_root'))
                unknown=self.send(r,fd,self.packet(2,3,2147483646,(9999,9999)))
                self.assertEqual((unknown.status,unknown.reason,unknown.sequence),('hold','origin_not_independently_retained',2))
                result=self.send(r,fd,self.packet(3,5,known[0],known[2]))
                self.assertEqual((result.status,result.original_role),('corroborated_retained_original_peer','registration_wrapper'))
                for x in (result,unknown):self.assertFalse(x.source_authority or x.current_socket_holder_verified or x.exclusive_title_verified)

    def test_wrong_known_pidfs_terminal(self):
        with self.fixture() as (r,owner,root,sender,fd):
            known=owner._lease_pidfds
            got=self.send(r,fd,self.packet(1,1,root.proc.pid,(known[1][0],known[1][1]+1)))
            self.assertTrue(got.terminal);self.assertEqual(got.reason,'axp_retained_peer_identity_mismatch')
            self.assertTrue(r.receive().terminal)

    def test_wrong_epoch_sequence_and_rights_terminal(self):
        for mode in ('epoch','sequence','rights','serial'):
            with self.subTest(mode=mode),self.fixture() as (r,owner,root,sender,fd):
                known=owner._lease_pidfds
                if mode=='serial':
                    self.assertEqual(self.send(r,fd,self.packet(1,3,root.proc.pid,known[1])).status,'corroborated_retained_original_peer')
                count=len(os.listdir('/proc/self/fd'))
                got=self.send(r,fd,self.packet(2 if mode in ('sequence','serial') else 1,1,root.proc.pid,known[1],8 if mode=='epoch' else 7),mode=='rights')
                self.assertTrue(got.terminal);self.assertEqual(len(os.listdir('/proc/self/fd')),count)
                self.assertTrue(r.receive().terminal)

    def test_stale_candidate_no_read(self):
        with self.fixture() as (r,owner,root,sender,fd):
            owner.set_master(False)
            self.assertEqual((r.receive().reason,r.receive().terminal),('stale_launch',True))


if __name__=='__main__':unittest.main()
