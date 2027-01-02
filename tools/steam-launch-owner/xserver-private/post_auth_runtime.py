"""Disposable hosted-only AXB2/AXP1 post-stock-auth metadata qualification."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import argparse
import fcntl
import os
from pathlib import Path
import select
import signal
import socket
import stat
import struct
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import provider_runtime as private
import headless_runtime as runtime
import xres_window_probe as xres
from accepted_observation import (ANC_BYTES, ALLOWED_FLAGS, SCM_PIDFD, SO_PASSPIDFD,
                                  channel_snapshot)
from launch_owner import child_birth, pidfd_matches
from setup_wire import (_send, _read, _success, _pad, NAME, MAX_BODY,
                        REQUIRED_SEALS, F_ADD_SEALS, F_GET_SEALS)

AXB=private.AXB
WIRE=struct.Struct('<4sHH7Q6I')
CLIENT=struct.Struct('<cIIIII') # status, own XID, Setup base, mask, XRes base, XRes PID
ARGV=(*private.ARGV[:-1],'-ally-post-auth-observation-only')
SLOTS=private.SLOTS
HERE=str(Path(__file__).resolve())
INT=struct.Struct('=i')
CRED=struct.Struct('=iii')


def require(ok):runtime.require(ok,'private post-auth metadata qualification refused')


def private_root(path):
    p=Path(path)
    require(p.is_absolute() and p.parent==Path('/tmp') and p.name.startswith('ally-xwl-postauth-') and p.resolve()==p)
    s=p.lstat();require(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o700)
    return p


def sealed_metadata(listener,sender,epoch):
    require(type(epoch) is int and 0<epoch<1<<64)
    raw=AXB.pack(b'AXB2',2,0,os.getuid(),os.getgid(),os.getpid(),0,epoch,*listener,*sender)
    fd=os.memfd_create('ally-post-auth-axb2',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
    try:
        os.fchmod(fd,0o600);require(os.write(fd,raw)==64)
        fcntl.fcntl(fd,F_ADD_SEALS,REQUIRED_SEALS)
        s=os.fstat(fd);require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==0 and
            stat.S_IMODE(s.st_mode)==0o600 and s.st_size==64 and fcntl.fcntl(fd,F_GET_SEALS)==REQUIRED_SEALS and
            not os.get_inheritable(fd) and os.pread(fd,64,0)==raw)
        return fd
    except BaseException:
        os.close(fd);raise


@contextmanager
def prepare(listener,path):
    with ExitStack() as stack:
        stamp=private.listener_stamp(listener,path)
        rx,tx=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_NONBLOCK|socket.SOCK_CLOEXEC)
        stack.enter_context(rx);stack.enter_context(tx)
        rx.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        rx.setsockopt(socket.SOL_SOCKET,SO_PASSPIDFD,0)
        meta=sealed_metadata(stamp[:2],private.fd_identity(tx.fileno()),1);stack.callback(os.close,meta)
        require(private.listener_stamp(listener,path)==stamp)
        yield meta,rx,tx,stamp


def remap_exec(binary,sources):
    binary=runtime.pinned_executable(binary)
    require(len(sources)==5 and len(set(sources))==5 and all(3<=x<200 for x in sources))
    require(private.open_fds()=={0,1,2,*sources})
    root=private_root(os.environ.get('XDG_RUNTIME_DIR',''))
    require(dict(os.environ)==dict(PATH='/usr/bin:/bin',HOME=str(root),XDG_RUNTIME_DIR=str(root),LANG='C',LC_ALL='C',WAYLAND_DISPLAY='wayland-only'))
    # Distinct exact arguments; no AXB1-compatible fallback.
    for fd,slot in zip(sources,SLOTS):os.dup2(fd,slot,inheritable=True)
    for fd in sources:os.close(fd)
    require(private.open_fds()=={0,1,2,*SLOTS} and all(os.get_inheritable(fd) for fd in SLOTS))
    os.execve(binary,(binary,*ARGV),dict(os.environ))


@dataclass(frozen=True)
class Record:
    sequence:int;epoch:int;serial:int;socket_dev:int;socket_ino:int;peer_dev:int;peer_ino:int
    index:int;base:int;pid:int;uid:int;gid:int
    source_authority:bool=False
    current_socket_holder_verified:bool=False
    exclusive_title_verified:bool=False


def decode(raw,anc,flags,expected):
    """Consume ownership of every delivered ancillary descriptor, even malformed."""
    owned=set();credentials=[];valid=True
    try:
        for level,kind,data in anc:
            if level==socket.SOL_SOCKET and kind in (socket.SCM_RIGHTS,SCM_PIDFD):
                valid=False
                usable=len(data)-len(data)%INT.size
                for (fd,) in struct.iter_unpack('=i',data[:usable]):
                    if fd>=0:owned.add(fd)
            elif level==socket.SOL_SOCKET and kind==socket.SCM_CREDENTIALS and len(data)==CRED.size:
                credentials.append(CRED.unpack(data))
            else:valid=False
        require(valid and not owned and not flags&~ALLOWED_FLAGS and credentials==[expected] and len(raw)==WIRE.size)
        magic,version,reserved,*fields=WIRE.unpack(raw)
        require((magic,version,reserved)==(b'AXP1',1,0) and fields[-1]==0)
        rec=Record(*fields[:-1]);require(rec.sequence>0 and rec.epoch>0 and rec.serial>0 and rec.socket_ino>0 and
            rec.peer_ino>0 and rec.index>0 and rec.base>0 and 0<rec.pid<2**31)
        return rec
    finally:
        failed=False
        for fd in owned:
            try:os.close(fd)
            except OSError:failed=True
        require(not failed)


def child_current(child,birth,executable=None):
    child.live();require(pidfd_matches(child.pidfd,child.proc.pid) and child_birth(child.proc.pid)==birth)
    if executable is not None:require(os.readlink(f'/proc/{child.proc.pid}/exe')==executable)


def verify_record(rec,expected_seq,expected_serial,listener,client_pid,peer_identity,response):
    status,xid,base,mask,xbase,xpid=response
    require(status==b'S' and base>0 and mask>0 and mask&(mask+1)==0 and not base&mask and xid!=0 and xid&~mask==base and
            xid!=base and xbase==base and xpid==client_pid and rec.sequence==expected_seq and rec.epoch==1 and
            rec.serial==expected_serial and (rec.socket_dev,rec.socket_ino)!=listener[:2] and
            (rec.peer_dev,rec.peer_ino)==peer_identity and rec.base==base and rec.index==base//(mask+1) and
            rec.pid==client_pid and rec.uid==os.getuid() and rec.gid==os.getgid() and
            not (rec.source_authority or rec.current_socket_holder_verified or rec.exclusive_title_verified))


def accepted_identity(server,rec):
    """Point-in-time check only on exact owned server's descriptor table."""
    matches=0;server.live()
    with os.scandir(f'/proc/{server.proc.pid}/fd') as entries:
        for count,entry in enumerate(entries,1):
            require(count<=1024)
            if os.readlink(entry.path)!=f'socket:[{rec.socket_ino}]':continue
            info=os.stat(entry.path)
            require(stat.S_ISSOCK(info.st_mode) and (info.st_dev,info.st_ino)==(rec.socket_dev,rec.socket_ino))
            matches+=1
    require(matches==1);server.live()


def receive_record(channel,stamp,server,birth,binary,deadline):
    while time.monotonic()<deadline:
        child_current(server,birth,binary);require(channel_snapshot(channel,os.getuid())==stamp)
        if not select.select([channel],[],[],min(.05,max(0,deadline-time.monotonic())))[0]:continue
        try:raw,anc,flags,_=channel.recvmsg(WIRE.size,ANC_BYTES,socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
        except BlockingIOError:continue
        rec=decode(raw,anc,flags,(server.proc.pid,os.getuid(),os.getgid()))
        child_current(server,birth,binary);require(channel_snapshot(channel,os.getuid())==stamp and time.monotonic()<deadline)
        return rec
    raise runtime.Hold('AXP1 observation deadline')


def no_record(channel,stamp,server,birth,binary):
    # Check absence in this bounded synthetic observation interval. If a
    # packet is present, consume/close any received rights then refuse.
    deadline=time.monotonic()+.2
    while time.monotonic()<deadline:
        child_current(server,birth,binary);require(channel_snapshot(channel,os.getuid())==stamp)
        if not select.select([channel],[],[],min(.05,max(0,deadline-time.monotonic())))[0]:continue
        try:raw,anc,flags,_=channel.recvmsg(WIRE.size,ANC_BYTES,socket.MSG_DONTWAIT|socket.MSG_CMSG_CLOEXEC)
        except BlockingIOError:continue
        decode(raw,anc,flags,(server.proc.pid,os.getuid(),os.getgid()))
        raise runtime.Hold('unexpected AXP1 event')
    child_current(server,birth,binary)


class NormalWire(xres.Wire):
    """Connect only to explicit disposable fixture; private supplied Setup bytes."""
    def __init__(self,path,request,server_pid):
        root=private_root(path.parent);require(path.name=='x-only' and str(root)==os.environ.get('XDG_RUNTIME_DIR') and 'DISPLAY' not in os.environ)
        st=path.lstat();require(stat.S_ISSOCK(st.st_mode) and st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==0o600)
        none=struct.pack('<BBHHHHH',ord('l'),0,11,0,0,0,0)
        named=struct.pack('<BBHHHHH',ord('l'),0,11,0,len(NAME),16,0)+NAME+bytes(_pad(len(NAME))-len(NAME))
        require(request==none or (len(request)==len(named)+16 and request.startswith(named)))
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            self.socket.settimeout(2);self.socket.connect(str(path));self.socket.setblocking(False)
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            require(self.socket.getsockname()=='' and self.socket.getpeername()==str(path))
            self.expected=(server_pid,os.getuid(),os.getgid());deadline=time.monotonic_ns()+2_000_000_000
            require(_send(self.socket,request,deadline));head=_read(self.socket,8,deadline,self.expected)
            require(head is not None);status,reason,major,minor,words=struct.unpack('<BBHHH',head);size=words*4
            require(status in (0,1) and (major,minor)==(11,0) and size<=MAX_BODY and
                    (size==_pad(reason) if status==0 else size>=32))
            body=_read(self.socket,size,deadline,self.expected);require(body is not None and time.monotonic_ns()<deadline)
            self.success=status==1
            if self.success:
                require(_success(body,'<'));self.root,self.window,self.base,self.mask=xres.setup_identity(body);self.sequence=0
        except BaseException:self.socket.close();raise


def client_main(path,control_fd,server_pid):
    require(os.getuid()!=0 and os.getuid()==os.geteuid() and os.getgid()==os.getegid() and 0<server_pid<2**31)
    require(private.open_fds()=={0,1,2,control_fd})
    with socket.socket(fileno=control_fd) as control:
        require(control.family==socket.AF_UNIX and control.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET and
                control.getsockname()==control.getpeername()=='')
        control.settimeout(4);control.sendall(b'R');request=control.recv(128)
        wire=NormalWire(Path(path),request,server_pid)
        try:
            if wire.success:
                wire.create();base,pid=wire.xres_pid(wire.window)
                control.sendall(CLIENT.pack(b'S',wire.window,wire.base,wire.mask,base,pid))
            else:control.sendall(CLIENT.pack(b'F',0,0,0,0,0))
            private.marker(control,b'Q',4)
            if wire.success:wire.destroy()
            control.sendall(b'F')
        finally:wire.close()


def qualify(xwayland,weston):
    require(os.getuid()!=0 and os.getuid()==os.geteuid() and os.getgid()==os.getegid())
    xwayland,weston=runtime.pinned_executable(xwayland),runtime.pinned_executable(weston)
    python=runtime.pinned_executable(str(Path(sys.executable).resolve()))
    with tempfile.TemporaryDirectory(prefix='ally-xwl-postauth-',dir='/tmp') as work:
        root=private_root(work);path=root/'x-only';wayland=root/'wayland-only'
        env=dict(PATH='/usr/bin:/bin',HOME=work,XDG_RUNTIME_DIR=work,LANG='C',LC_ALL='C')
        with runtime.Child([weston,'--backend=headless','--renderer=pixman','--shell=kiosk-shell.so','--socket=wayland-only','--idle-time=0'],env,work,role='headless Weston') as compositor:
            runtime.wait_path(compositor,wayland,time.monotonic()+10)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM|socket.SOCK_CLOEXEC|socket.SOCK_NONBLOCK) as listener:
                listener.bind(str(path));path.chmod(0o600);listener.listen(8)
                challenge=runtime.SyntheticChallenge()
                with prepare(listener,path) as (meta,channel,sender,stamp),runtime.setup_descriptors(challenge) as (auth,rd,wr,close_writer):
                    sources=(meta,listener.fileno(),sender.fileno(),auth,wr)
                    argv=[python,'-I','-B',HERE,'--exec-fixed',xwayland,*map(str,sources)]
                    with runtime.Child(argv,dict(env,WAYLAND_DISPLAY='wayland-only'),work,sources) as server:
                        sender.close();close_writer();birth=child_birth(server.proc.pid)
                        runtime.wait_display(server,rd,time.monotonic()+10);child_current(server,birth,xwayland)
                        runtime.listener_inventory(server,path,stamp[1]);require(private.listener_stamp(listener,path)==stamp)
                        channel_stamp=channel_snapshot(channel,os.getuid());sequence=0
                        for serial,kind in enumerate((runtime.Credential.CORRECT,runtime.Credential.WRONG,runtime.Credential.NONE,runtime.Credential.CORRECT),1):
                            ctrl,end=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_CLOEXEC)
                            with ctrl,end:
                                args=[python,'-I','-B',HERE,'--client',str(path),str(end.fileno()),str(server.proc.pid)]
                                with runtime.Child(args,env,work,(end.fileno(),)) as client:
                                    end.close();private.marker(ctrl,b'R');cbirth=child_birth(client.proc.pid);child_current(client,cbirth,python)
                                    peer=private.fd_identity(client.pidfd);ctrl.sendall(challenge._request(kind,'<'))
                                    ctrl.settimeout(4);raw=ctrl.recv(CLIENT.size+1);require(len(raw)==CLIENT.size);response=CLIENT.unpack(raw)
                                    child_current(client,cbirth,python)
                                    if kind==runtime.Credential.CORRECT:
                                        sequence+=1;rec=receive_record(channel,channel_stamp,server,birth,xwayland,time.monotonic()+3)
                                        verify_record(rec,sequence,serial,stamp,client.proc.pid,peer,response)
                                        accepted_identity(server,rec);child_current(server,birth,xwayland)
                                    else:require(response==(b'F',0,0,0,0,0))
                                    no_record(channel,channel_stamp,server,birth,xwayland)
                                    child_current(client,cbirth,python);require(private.fd_identity(client.pidfd)==peer)
                                    ctrl.sendall(b'Q');private.marker(ctrl,b'F')
                                    poll=select.poll();poll.register(client.pidfd,select.POLLIN);require(bool(poll.poll(2000)))
                                    info=os.waitid(os.P_PID,client.proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
                                    require(info is not None and info.si_code==os.CLD_EXITED and info.si_status==0)
                            no_record(channel,channel_stamp,server,birth,xwayland)
                        require(sequence==2);runtime.listener_inventory(server,path,stamp[1]);compositor.live()
                        require(private.listener_stamp(listener,path)==stamp);channel.close()
    print('PASS: private stock auth correct/rejected/rejected/correct, two AXP1 metadata observations, no title/source authority',flush=True)


def main():
    if len(sys.argv)==8 and sys.argv[1]=='--exec-fixed':remap_exec(sys.argv[2],tuple(map(int,sys.argv[3:])));return 1
    if len(sys.argv)==5 and sys.argv[1]=='--client':client_main(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]));return 0
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--disposable-hosted-only',action='store_true',required=True)
    parser.add_argument('--xwayland',required=True);parser.add_argument('--weston',required=True);args=parser.parse_args()
    signal.signal(signal.SIGCHLD,signal.SIG_DFL);qualify(args.xwayland,args.weston);return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:print('HOLD: private post-auth runtime unavailable',file=sys.stderr);raise SystemExit(1) from None
