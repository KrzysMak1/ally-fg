"""Neutral AXB2/AXP1 kernel socket/exec tests; no display or model."""
import array
import fcntl
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import post_auth_runtime as p


def raw(seq=1,serial=1,pid=None):
    return p.WIRE.pack(b'AXP1',1,0,seq,1,serial,3,4,5,6,2,0x400000,pid or os.getpid(),os.getuid(),os.getgid(),0)


def pair():
    a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_NONBLOCK|socket.SOCK_CLOEXEC)
    a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1);a.setsockopt(socket.SOL_SOCKET,p.SO_PASSPIDFD,0)
    return a,b


def read(a):
    data,anc,flags,_=a.recvmsg(p.WIRE.size,p.ANC_BYTES,socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
    return data,anc,flags


class TestPostAuth(unittest.TestCase):
    def test_exact_distinct_sealed_axb2(self):
        a,b=socket.socketpair();c,d=pair()
        with a,b,c,d:
            fd=p.sealed_metadata(p.private.fd_identity(a.fileno()),p.private.fd_identity(d.fileno()),9)
            try:
                self.assertEqual(p.AXB.unpack(os.pread(fd,64,0)),(b'AXB2',2,0,os.getuid(),os.getgid(),os.getpid(),0,9,
                    *p.private.fd_identity(a.fileno()),*p.private.fd_identity(d.fileno())))
                self.assertEqual(fcntl.fcntl(fd,p.F_GET_SEALS),p.REQUIRED_SEALS)
                with self.assertRaises(OSError):os.pwrite(fd,b'X',0)
            finally:os.close(fd)

    def test_actual_kernel_credential_and_no_rights(self):
        a,b=pair()
        with a,b:
            expected=(os.getpid(),os.getuid(),os.getgid())
            b.send(raw());r=p.decode(*read(a),expected)
            self.assertEqual((r.sequence,r.serial,r.pid,r.base),(1,1,os.getpid(),0x400000))
            self.assertFalse(r.source_authority or r.current_socket_holder_verified or r.exclusive_title_verified)
            count=len(os.listdir('/proc/self/fd'))
            b.sendmsg([raw()],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[b.fileno()]))])
            with self.assertRaises(p.runtime.Hold):p.decode(*read(a),expected)
            self.assertEqual(len(os.listdir('/proc/self/fd')),count)
            for bad in (raw()[:-1],raw()+b'X',raw(seq=0),b'AXO1'+raw()[4:]):
                b.send(bad)
                with self.assertRaises(p.runtime.Hold):p.decode(*read(a),expected)
            b.send(raw())
            with self.assertRaises(p.runtime.Hold):p.decode(*read(a),(os.getpid()+1,os.getuid(),os.getgid()))

    def test_exact_resource_and_original_peer_record(self):
        a,b=pair()
        with a,b:
            b.send(raw());r=p.decode(*read(a),(os.getpid(),os.getuid(),os.getgid()))
        response=(b'S',0x400001,0x400000,0x1fffff,0x400000,os.getpid())
        p.verify_record(r,1,1,(9,10),os.getpid(),(5,6),response)
        for args in ((2,1,(9,10),os.getpid(),(5,6),response),(1,2,(9,10),os.getpid(),(5,6),response),
                     (1,1,(3,4),os.getpid(),(5,6),response),(1,1,(9,10),os.getpid(),(5,7),response),
                     (1,1,(9,10),os.getpid(),(5,6),(b'S',0x400001,0x400000,0x1fffff,0x400000,os.getpid()+1))):
            with self.assertRaises(p.runtime.Hold):p.verify_record(r,*args)

    def test_actual_direct_sender_birth_credentials_and_descriptor_identity(self):
        signal.signal(signal.SIGCHLD,signal.SIG_DFL)
        a,b=pair()
        with a,b,tempfile.TemporaryDirectory() as work:
            code='import os,socket,time; c=socket.socket(fileno='+str(b.fileno())+'); c.send('+repr(raw())+');time.sleep(3)'
            binary=str(Path(sys.executable).resolve())
            with p.runtime.Child([binary,'-I','-B','-c',code],{'PATH':'/usr/bin'},work,(b.fileno(),)) as child:
                stamp=p.channel_snapshot(a,os.getuid());birth=p.child_birth(child.proc.pid)
                record=p.receive_record(a,stamp,child,birth,binary,time.monotonic()+2)
                self.assertEqual(record.sequence,1)
                from dataclasses import replace
                dev,ino=p.private.fd_identity(b.fileno())
                p.accepted_identity(child,replace(record,socket_dev=dev,socket_ino=ino))
                with self.assertRaises(p.runtime.Hold):p.accepted_identity(child,replace(record,socket_dev=dev,socket_ino=ino+1))

    def test_fixed_exec_exact_distinct_flag_and_no_extra_fds(self):
        signal.signal(signal.SIGCHLD,signal.SIG_DFL)
        source=r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc,char **argv){
 const char *args[]={":42","-listenfd","201","-displayfd","204","-auth","/proc/self/fd/203","-nolisten","tcp","-noreset","-shm","-geometry","640x480","-ally-post-auth-observation-only"};
 assert(argc==(int)(sizeof(args)/sizeof(*args))+1);
 for(int i=1;i<argc;++i)assert(!strcmp(argv[i],args[i-1]));
 assert(!getenv("DISPLAY")&&!getenv("XAUTHORITY")&&!getenv("WAYLAND_SOCKET"));
 for(int i=3;i<256;++i){int flags=fcntl(i,F_GETFD);if(i>=200&&i<=204)assert(flags==0);else assert(flags==-1&&errno==EBADF);}
 assert(write(204,"R",1)==1);return 0;
}
'''
        a,b=socket.socketpair();c,d=pair()
        with a,b,c,d,tempfile.TemporaryDirectory(prefix='ally-xwl-postauth-',dir='/tmp') as work:
            path=Path(work)/'neutral.c';path.write_text(source);exe=Path(work)/'neutral'
            subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic',str(path),'-o',str(exe)],check=True,timeout=10)
            auth=p.runtime.SyntheticChallenge().sealed_authority(42)
            meta=p.sealed_metadata(p.private.fd_identity(a.fileno()),p.private.fd_identity(c.fileno()),1);rd,wr=os.pipe2(os.O_CLOEXEC)
            try:
                sources=(meta,a.fileno(),c.fileno(),auth,wr)
                env=dict(PATH='/usr/bin:/bin',HOME=work,XDG_RUNTIME_DIR=work,LANG='C',LC_ALL='C',WAYLAND_DISPLAY='wayland-only')
                argv=[str(Path(sys.executable).resolve()),'-I','-B',p.HERE,'--exec-fixed',str(exe),*map(str,sources)]
                for supplied,environment,exit_code in ((sources,env,0),((*sources,b.fileno()),env,1),(sources,dict(env,WAYLAND_SOCKET='9'),1)):
                    with p.runtime.Child(argv,environment,work,supplied) as child:
                        if exit_code==0:self.assertTrue(select.select([rd],[],[],2)[0]);self.assertEqual(os.read(rd,1),b'R')
                        poll=select.poll();poll.register(child.pidfd,select.POLLIN);self.assertTrue(poll.poll(2000))
                        info=os.waitid(os.P_PID,child.proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
                        self.assertEqual((info.si_code,info.si_status),(os.CLD_EXITED,exit_code))
                        if exit_code:self.assertFalse(select.select([rd],[],[],0)[0])
            finally:
                for fd in (auth,meta,rd,wr):os.close(fd)


if __name__=='__main__':unittest.main()
