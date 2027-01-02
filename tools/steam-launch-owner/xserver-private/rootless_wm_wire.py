"""Bounded private inherited -wm X11 role prerequisite, never a game WM."""
import array
import errno
import fcntl
import os
import select
import stat
import socket
import struct
import time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import xres_window_probe as xres
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from launch_owner import child_birth,pidfd_matches
from setup_wire import _wait,_checked_credentials,_pad,MAX_BODY,ANCILLARY

U32=struct.Struct('<I')
SUBSTRUCTURE=(1<<20)|(1<<19)
# Linux x86_64 UAPI: Python may not expose newer socket options.
# PASSPIDFD/SO_PASSSEC or timestamp ancillary data are not this role.
SO_PASSPIDFD=getattr(socket,'SO_PASSPIDFD',76)
SCM_PIDFD=getattr(socket,'SCM_PIDFD',4)
NO_ANCILLARY=(getattr(socket,'SO_PASSSEC',34),SO_PASSPIDFD,29,35,37,63,64,65)

def socket_identity(sock):
    fd=sock.fileno();st=os.fstat(fd)
    check(stat.S_ISSOCK(st.st_mode) and sock.family==socket.AF_UNIX and
          sock.getsockopt(socket.SOL_SOCKET,socket.SO_DOMAIN)==socket.AF_UNIX and
          sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_STREAM and
          sock.getsockopt(socket.SOL_SOCKET,socket.SO_PROTOCOL)==0 and
          sock.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)==0 and
          sock.getsockname()==sock.getpeername()=='' and not sock.getblocking() and
          fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_NONBLOCK and
          fcntl.fcntl(fd,fcntl.F_GETFD)==fcntl.FD_CLOEXEC and
          sock.getsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED)==1)
    for option in NO_ANCILLARY:
        try:enabled=sock.getsockopt(socket.SOL_SOCKET,option)
        except OSError as exc:
            if exc.errno!=errno.ENOPROTOOPT:raise
            continue # unavailable option cannot be enabled
        check(enabled==0)
    return fd,st.st_dev,st.st_ino

def checked_ancillary(cmsgs,flags,expected):
    # The shared codec disposes received SCM_RIGHTS. Also dispose any
    # installed SCM_PIDFD if an unexpected option raced the precheck.
    for level,kind,data in cmsgs:
        if level==socket.SOL_SOCKET and kind==SCM_PIDFD:
            fds=array.array('i');fds.frombytes(data[:len(data)-len(data)%fds.itemsize])
            for fd in fds:
                try:os.close(fd)
                except OSError:pass # never retry numeric close
    return _checked_credentials(cmsgs,flags,expected)


def check(ok):
    if not ok:raise ValueError('private rootless WM wire qualification refused')

class PrivateWM:
    """One trusted direct child, explicit unnamed stream, no socket discovery.

    Caller must independently create the actual internal -wm socketpair, enable
    credential reception before child writes, retain the exact child pidfd and
    birth, and establish separate private Wayland compositor ownership.
    """
    def __init__(self,sock,child,birth,seconds=5):
        check(os.getuid()!=0 and os.getuid()==os.geteuid() and os.getgid()==os.getegid() and
              type(sock) is socket.socket and type(seconds) is int and 1<=seconds<=5)
        self.sock=sock;self.socket_identity=socket_identity(sock);self.failed=False
        self.child=child;self.birth=birth;self.expected=(child.proc.pid,os.getuid(),os.getgid());self.seq=0
        self.events=[];self.ready=False;self.map_spent=False;self.deadline=time.monotonic_ns()+seconds*1_000_000_000
        self.current();self.send(struct.pack('<BBHHHHH',ord('l'),0,11,0,0,0,0))
        head=self.read(8);status,_,major,minor,words=struct.unpack('<BBHHH',head)
        check((status,major,minor)==(1,11,0) and 32<=words*4<=MAX_BODY)
        self.root,self.window,self.base,self.mask=xres.setup_identity(self.read(words*4))

    def current(self):
        check(not self.failed)
        try:
            check(socket_identity(self.sock)==self.socket_identity)
            self.child.live();check(pidfd_matches(self.child.pidfd,self.child.proc.pid) and
                child_birth(self.child.proc.pid)==self.birth and time.monotonic_ns()<self.deadline)
            check(socket_identity(self.sock)==self.socket_identity)
        except Exception:
            self.failed=True
            raise

    def send(self,data):
        try:
            view=memoryview(data)
            while view:
                self.current();check(_wait(self.sock,select.POLLOUT,self.deadline));self.current()
                try:n=self.sock.send(view,socket.MSG_DONTWAIT|socket.MSG_NOSIGNAL)
                except BlockingIOError:continue
                check(n>0);view=view[n:];self.current()
        except Exception:
            self.failed=True
            raise

    def read(self,size):
        try:
            check(0<=size<=MAX_BODY)
            self.current();data=bytearray(size);view=memoryview(data)
            while view:
                self.current();check(_wait(self.sock,select.POLLIN,self.deadline));self.current()
                try:n,cmsgs,flags,_=self.sock.recvmsg_into([view],ANCILLARY,
                            socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
                except BlockingIOError:continue
                check(checked_ancillary(cmsgs,flags,self.expected) and n>0)
                view=view[n:];self.current()
            self.current();return bytes(data)
        except Exception:
            self.failed=True
            raise

    def request(self,data,reply=False):
        check(4<=len(data)<=256 and len(data)%4==0 and struct.unpack_from('<H',data,2)[0]==len(data)//4 and self.seq<64)
        self.seq+=1;self.send(data)
        if reply:
            while True:
                head=self.read(32)
                if head[0]==1:
                    check(struct.unpack_from('<H',head,2)[0]==self.seq and U32.unpack_from(head,4)[0]<=256)
                    return head,self.read(U32.unpack_from(head,4)[0]*4)
                self.event(head)

    def event(self,head):
        # Only bounded core events from this private fixture; no SendEvent or
        # generic event, no errors, no unexpected protocol replies.
        check(head[0] in (16,17,18,19,20,21,22,23,28,34) and len(self.events)<16)
        self.events.append(head)

    def named(self,opcode,name):
        return self.request(struct.pack('<BBHHH',opcode,0,(8+_pad(len(name)))//4,len(name),0)+name+bytes(_pad(len(name))-len(name)),True)

    def bootstrap(self):
        check(not self.ready and self.seq==0)
        head,body=self.named(98,b'Composite');check(not body and head[8]==1 and head[9]>=128);op=head[9]
        head,body=self.request(struct.pack('<BBHII',op,0,3,0,4),True);check(not body and struct.unpack_from('<I',head,8)[0]==0 and struct.unpack_from('<I',head,12)[0]>=2)
        self.request(struct.pack('<BBHIB3x',op,2,3,self.root,1)) # RedirectSubwindows Manual
        self.request(struct.pack('<BBHIII',2,0,4,self.root,1<<11,SUBSTRUCTURE)) # CWEventMask
        # Private own InputOnly selection window; no ordinary top-level map.
        self.request(struct.pack('<BBHIIhhHHHHII',1,0,8,self.window,self.root,0,0,1,1,0,2,0,0))
        head,body=self.named(16,b'WM_S0');atom=U32.unpack_from(head,8)[0];check(atom and not body)
        # The pinned SelectionSetOwner callback opens ordinary listeners. Do
        # it last, after all required WM requests have been error-checked by
        # InternAtom's ordered reply. No auth weakening of ordinary clients.
        self.request(struct.pack('<BBHIII',22,0,4,self.window,atom,0))
        head,body=self.request(struct.pack('<BBHI',23,0,2,atom),True)
        check(not body and U32.unpack_from(head,8)[0]==self.window)
        self.current();self.ready=True;return self.root,self.window

    def map_explicit(self,xid):
        # Future neutral caller independently selects exact synthetic window;
        # never implement an automatic arbitrary WM policy.
        check(self.ready and not self.map_spent and type(xid) is int and 0<xid<2**32 and xid not in (self.root,self.window) and xid&~self.mask!=self.base)
        check(not self.failed);self.map_spent=True
        self.deadline=time.monotonic_ns()+2_000_000_000
        while True:
            if not self.events:self.event(self.read(32))
            head=self.events.pop(0)
            if head[0]!=20:continue
            parent,window=struct.unpack_from('<II',head,4);check((parent,window)==(self.root,xid));break
        self.request(struct.pack('<BBHI',8,0,2,xid))
        head,body=self.request(struct.pack('<BBHI',3,0,2,xid),True)
        check(len(body)==12 and head[26]==2) # IsViewable, not actual Wayland present
        self.current();return True
