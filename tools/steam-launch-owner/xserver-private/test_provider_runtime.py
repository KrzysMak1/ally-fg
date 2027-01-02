"""Neutral direct exec and exact bootstrap bytes; no Xwayland or display."""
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

import provider_runtime as p

# Actual exec destination verifies exact argv and fixed inherited subset. It
# only writes a marker to the synthetic readiness pipe, never opens a display.
C = r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc,char **argv){
 const char *args[]={":42","-listenfd","201","-displayfd","204","-auth","/proc/self/fd/203","-nolisten","tcp","-noreset","-shm","-geometry","640x480","-ally-private-observation-only"};
 assert(argc==(int)(sizeof(args)/sizeof(*args))+1);
 for(int i=1;i<argc;++i)assert(!strcmp(argv[i],args[i-1]));
 assert(!getenv("DISPLAY")&&!getenv("XAUTHORITY"));
 for(int i=3;i<256;++i){int flags=fcntl(i,F_GETFD);if(i>=200&&i<=204)assert(flags==0);else assert(flags==-1&&errno==EBADF);}
 assert(write(204,"R",1)==1);
 return 0;
}
'''

class ProviderRuntime(unittest.TestCase):
 def test_exact_sealed_axb1_record(self):
  a,b=socket.socketpair(); c,d=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
  with a,b,c,d:
   fd=p.sealed_metadata(p.fd_identity(a.fileno()),p.fd_identity(c.fileno()),7)
   try:
    self.assertEqual(p.AXB.unpack(os.pread(fd,64,0)),(b'AXB1',1,0,os.getuid(),os.getgid(),os.getpid(),0,7,*p.fd_identity(a.fileno()),*p.fd_identity(c.fileno())))
    self.assertEqual(fcntl.fcntl(fd,p.F_GET_SEALS),p.SEALS);self.assertFalse(os.get_inheritable(fd))
    with self.assertRaises(OSError):os.pwrite(fd,b'X',0)
   finally:os.close(fd)

 def test_actual_fixed_exec_no_extra_fds(self):
  signal.signal(signal.SIGCHLD,signal.SIG_DFL)
  a,b=socket.socketpair();c,d=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
  with a,b,c,d,tempfile.TemporaryDirectory() as work:
   source=Path(work)/'neutral.c';source.write_text(C);binary=Path(work)/'neutral'
   subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-pedantic',str(source),'-o',str(binary)],check=True,timeout=10)
   auth=p.runtime.SyntheticChallenge().sealed_authority(42)
   meta=p.sealed_metadata(p.fd_identity(a.fileno()),p.fd_identity(c.fileno()),1)
   rd,wr=os.pipe2(os.O_CLOEXEC)
   try:
    env={'PATH':'/usr/bin:/bin','HOME':work,'XDG_RUNTIME_DIR':work,'LANG':'C','LC_ALL':'C','WAYLAND_DISPLAY':'wayland-only'}
    sources=(meta,a.fileno(),c.fileno(),auth,wr)
    argv=[str(Path(sys.executable).resolve()),'-I','-B',p.HERE,'--exec-fixed',str(binary),*map(str,sources)]
    with p.runtime.Child(argv,env,work,sources) as child:
     self.assertTrue(select.select([rd],[],[],2)[0]);self.assertEqual(os.read(rd,1),b'R')
     poll=select.poll();poll.register(child.pidfd,select.POLLIN);self.assertTrue(poll.poll(2000))
     info=os.waitid(os.P_PID,child.proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
     self.assertEqual((info.si_code,info.si_status),(os.CLD_EXITED,0))
    # An unexpected inherited descriptor must refuse before exact exec.
    with p.runtime.Child(argv,env,work,(*sources,b.fileno())) as child:
     poll=select.poll();poll.register(child.pidfd,select.POLLIN);self.assertTrue(poll.poll(2000))
     info=os.waitid(os.P_PID,child.proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
     self.assertEqual((info.si_code,info.si_status),(os.CLD_EXITED,1))
     self.assertFalse(select.select([rd],[],[],0)[0])
   finally:
    for fd in (auth,meta,rd,wr):os.close(fd)

 def test_retained_candidate_actual_direct_child(self):
  signal.signal(signal.SIGCHLD,signal.SIG_DFL)
  with tempfile.TemporaryDirectory() as work:
   with p.runtime.Child(['/usr/bin/sleep','10'],{'PATH':'/usr/bin'},work) as child:
    owner=p.LaunchOwner(None,session=5)
    with p.retained_candidate(owner,child) as candidate:
     self.assertEqual(candidate.launch.pid,child.proc.pid)
     self.assertEqual(owner.current_candidate(),candidate)
    self.assertIsNone(owner.lease)

if __name__=='__main__':unittest.main()
