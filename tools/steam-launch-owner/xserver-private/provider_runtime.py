"""Disposable hosted-only private Xwayland AXO1 observation qualification.

Separate from stock headless_runtime.py. No game, positive admission or source authority.
"""
import argparse
import array
from contextlib import ExitStack, contextmanager
import errno
import fcntl
import os
from pathlib import Path
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))  # trusted sibling under -I
import headless_runtime as runtime
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accepted_observation import ObservationReceiver, SO_PASSPIDFD
from setup_wire import F_ADD_SEALS, F_GET_SEALS, REQUIRED_SEALS
from launch_owner import LaunchOwner, child_birth, encode_registration, pidfd_matches

SLOTS = (200, 201, 202, 203, 204)
SEALS = REQUIRED_SEALS
AXB = struct.Struct('<4sHHIIIIQQQQQ')
ARGV = (':42', '-listenfd', '201', '-displayfd', '204', '-auth', '/proc/self/fd/203',
        '-nolisten', 'tcp', '-noreset', '-shm', '-geometry', '640x480',
        '-ally-private-observation-only')
HERE = str(Path(__file__).resolve())


def require(condition, reason):
    runtime.require(condition, reason)


def fd_identity(fd):
    st = os.fstat(fd)
    return st.st_dev, st.st_ino


def open_fds():
    """Fixed local process only, no ambient FD discovery or acquisition."""
    names = os.listdir('/proc/self/fd')
    require(len(names) <= 1024, 'unexpected descriptor count')
    found = set()
    for name in names:
        fd = int(name)
        try: os.fstat(fd)
        except OSError as exc:
            if exc.errno == errno.EBADF: continue  # transient listdir FD
            raise
        found.add(fd)
    return found


def listener_stamp(listener, path):
    st = path.lstat(); parent = path.parent.stat()
    require(stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid()
            and stat.S_IMODE(parent.st_mode) == 0o700 and parent.st_uid == os.getuid()
            and listener.family == socket.AF_UNIX and listener.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE) == socket.SOCK_STREAM
            and listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN) == 1
            and listener.getsockname() == str(path) and not listener.getblocking()
            and not os.get_inheritable(listener.fileno()), 'private listener identity unavailable')
    return (*fd_identity(listener.fileno()), st.st_dev, st.st_ino)


def sealed_metadata(listener_identity, sender_identity, epoch):
    """Independent exact canonical parent record; no child or inferred authority."""
    require(type(epoch) is int and 0 < epoch < 1<<64, 'invalid listener epoch')
    record = AXB.pack(b'AXB1', 1, 0, os.getuid(), os.getgid(), os.getpid(), 0,
                      epoch, *listener_identity, *sender_identity)
    fd = os.memfd_create('ally-observation-bootstrap', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        os.fchmod(fd,0o600)
        require(os.write(fd,record) == len(record), 'short bootstrap metadata write')
        fcntl.fcntl(fd,F_ADD_SEALS,SEALS)
        st=os.fstat(fd)
        require(st.st_size==64 and st.st_uid==os.getuid() and st.st_nlink==0
                and stat.S_IMODE(st.st_mode)==0o600 and stat.S_ISREG(st.st_mode)
                and fcntl.fcntl(fd,F_GET_SEALS)==SEALS and not os.get_inheritable(fd),
                'sealed bootstrap metadata unavailable')
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def prepare_axb(listener,path):
    with ExitStack() as owned:
        before=listener_stamp(listener,path)
        receiver,sender=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_NONBLOCK|socket.SOCK_CLOEXEC)
        owned.enter_context(receiver);owned.enter_context(sender)
        receiver.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        receiver.setsockopt(socket.SOL_SOCKET,SO_PASSPIDFD,0)
        meta=sealed_metadata(before[:2],fd_identity(sender.fileno()),1)
        owned.callback(os.close,meta)
        require(listener_stamp(listener,path)==before, 'listener changed during bootstrap')
        yield meta,receiver,sender,before


def remap_exec(binary,sources):
    """Fixed explicit mapping in the direct child; exec preserves its actual PID."""
    binary=runtime.pinned_executable(binary)
    require(len(sources)==5 and len(set(sources))==5 and all(3<=x<200 for x in sources),
            'invalid fixed child FD sources')
    require(open_fds()=={0,1,2,*sources}, 'unexpected inherited child FD')
    require(set(os.environ)=={'PATH','HOME','XDG_RUNTIME_DIR','LANG','LC_ALL','WAYLAND_DISPLAY'} and
            os.environ['PATH']=='/usr/bin:/bin' and os.environ['LANG']==os.environ['LC_ALL']=='C' and
            os.environ['HOME']==os.environ['XDG_RUNTIME_DIR'] and
            os.environ['WAYLAND_DISPLAY']=='wayland-only', 'unexpected private child environment')
    root=Path(os.environ['XDG_RUNTIME_DIR'])
    require(root.is_absolute() and root.resolve()==root and root.stat().st_uid==os.getuid() and
            stat.S_IMODE(root.stat().st_mode)==0o700, 'private child runtime directory unavailable')
    for fd,slot in zip(sources,SLOTS):
        os.dup2(fd,slot,inheritable=True)
    for fd in sources: os.close(fd)
    require(open_fds()=={0,1,2,*SLOTS} and all(os.get_inheritable(fd) for fd in SLOTS),
            'fixed child FD map unavailable')
    os.execve(binary,(binary,*ARGV),dict(os.environ))


def marker(channel,expected,timeout=2):
    channel.settimeout(timeout)
    require(channel.recv(16)==expected, 'unexpected fixture marker')


def neutral_client(path,control_fd):
    """Fixed separate test process; only synthetic Setup, no user display."""
    path=Path(path)
    root=path.parent
    require(path.name=='x-only' and root.parent==Path('/tmp') and root.name.startswith('ally-xwl-provider-') and
            root.resolve()==root and root.stat().st_uid==os.getuid() and stat.S_IMODE(root.stat().st_mode)==0o700,
            'invalid private fixture client path')
    st=path.lstat()
    require(stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode)==0o600 and st.st_uid==os.getuid(),
            'private fixture socket unavailable')
    with socket.socket(fileno=control_fd) as control:
        require(control.family==socket.AF_UNIX and control.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)==socket.SOCK_SEQPACKET
                and control.getsockname()==control.getpeername()=='', 'invalid neutral client control')
        control.settimeout(4)
        control.sendall(b'R')
        request=control.recv(128)
        require(len(request)==48 and request[:12]==struct.pack('<BBHHHHH',ord('l'),0,11,0,18,16,0) and
                request[12:32]==b'MIT-MAGIC-COOKIE-1\0\0', 'missing bounded synthetic Setup')
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(path))
            client.sendall(request)
            control.sendall(b'C')
            marker(control,b'G',4)
            # The observer's duplicate keeps the connection alive until its
            # receiver closes. Only now test the stock original refusal.
            try: response=client.recv(1)
            except ConnectionResetError: response=b''
            require(response==b'', 'unexpected X11 Setup response from refusal-only server')
            control.sendall(b'F')
            marker(control,b'Q',4)


@contextmanager
def retained_candidate(owner, child):
    """Neutral direct-child launch registration over the existing exact ALS1 seam."""
    child.live()
    registration,accepted=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    with registration:
        try:
            require(pidfd_matches(child.pidfd,child.proc.pid), 'fixture child pidfd identity mismatch')
            packet=encode_registration(42,child.proc.pid)
            require(registration.sendmsg([packet],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,
                    array.array('i',[child.pidfd]))])==len(packet), 'short neutral registration')
            require(owner._accept_connected(accepted,time.monotonic()+1) is not None, 'neutral launch registration refused')
            owner.set_master(True)
            candidate=owner.current_candidate()
            require(candidate is not None and candidate.launch.pid==child.proc.pid, 'neutral candidate identity missing')
            yield candidate
        finally:
            # _accept_connected takes ownership on invocation; close only
            # if it did not retain the actual object (socket.close idempotent).
            owner.close()
            accepted.close()


def wait_observation(receiver, server, client, channel):
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        server.live();client.live()
        if not select.select([channel],[],[],min(.05,max(0,deadline-time.monotonic())))[0]:continue
        result=receiver.receive()
        if result.status=='no_observation':continue
        require((result.status,result.reason,result.sequence,result.depth,result.terminal)==
                ('corroborated_live_parent_chain','original_peer_only',1,0,False)
                and not (result.source_authority or result.current_socket_holder_verified or result.exclusive_title_verified),
                'AXO1 exact original peer lineage observation unavailable')
        return
    raise runtime.Hold('AXO1 observation deadline')


def qualify(xwayland,weston):
    require(os.getuid()!=0 and os.getuid()==os.geteuid() and os.getgid()==os.getegid(), 'normal disposable user required')
    xwayland,weston=runtime.pinned_executable(xwayland),runtime.pinned_executable(weston)
    python=runtime.pinned_executable(str(Path(sys.executable).resolve()))
    with tempfile.TemporaryDirectory(prefix='ally-xwl-provider-',dir='/tmp') as work:
        root=Path(work)
        require(stat.S_IMODE(root.stat().st_mode)==0o700,'private directory required')
        env={'PATH':'/usr/bin:/bin','HOME':work,'XDG_RUNTIME_DIR':work,'LANG':'C','LC_ALL':'C'}
        path=root/'x-only';wayland=root/'wayland-only'
        with runtime.Child([weston,'--backend=headless','--renderer=pixman','--shell=kiosk-shell.so',
                            '--socket=wayland-only','--idle-time=0'],env,work,role='headless Weston') as compositor:
            runtime.wait_path(compositor,wayland,time.monotonic()+10)
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM|socket.SOCK_CLOEXEC|socket.SOCK_NONBLOCK) as listener:
                listener.bind(str(path));path.chmod(0o600);listener.listen(8)
                challenge=runtime.SyntheticChallenge()
                with prepare_axb(listener,path) as (meta,channel,sender,stamp), \
                     runtime.setup_descriptors(challenge) as (auth,rd,wr,close_writer):
                    sources=(meta,listener.fileno(),sender.fileno(),auth,wr)
                    argv=[python,'-I','-B',HERE,'--exec-fixed',xwayland,*map(str,sources)]
                    with runtime.Child(argv,dict(env,WAYLAND_DISPLAY='wayland-only'),work,sources) as server:
                        sender.close();close_writer()
                        birth=child_birth(server.proc.pid)
                        require(pidfd_matches(server.pidfd,server.proc.pid),'server pidfd identity unavailable')
                        runtime.wait_display(server,rd,time.monotonic()+10)
                        require(child_birth(server.proc.pid)==birth and
                                os.readlink(f'/proc/{server.proc.pid}/exe')==xwayland,
                                'direct exec identity changed')
                        runtime.listener_inventory(server,path,stamp[1])
                        require(listener_stamp(listener,path)==stamp,'listener changed after child startup')
                        print('READY: private refusal-only Xwayland and exact direct child',flush=True)
                        control,client_end=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET|socket.SOCK_CLOEXEC)
                        with control,client_end:
                            args=[python,'-I','-B',HERE,'--neutral-client',str(path),str(client_end.fileno())]
                            with runtime.Child(args,env,work,(client_end.fileno(),)) as client:
                                client_end.close();marker(control,b'R')
                                owner=LaunchOwner(None)
                                with retained_candidate(owner,client) as candidate:
                                    receiver=ObservationReceiver(owner,candidate,channel,server.pidfd,birth)
                                    require(receiver.receive().status=='no_observation','unexpected pre-client observation')
                                    # Correct cookie is synthetic and passed only through
                                    # this private control packet, never argv or logs.
                                    control.sendall(challenge._request(runtime.Credential.CORRECT,'<'))
                                    marker(control,b'C')
                                    wait_observation(receiver,server,client,channel)
                                    print('PASS: AXO1 original-client lineage only, exact sequence 1',flush=True)
                                    control.sendall(b'G');marker(control,b'F')
                                    require(receiver.receive().status=='no_observation','unexpected second observation')
                                    runtime.listener_inventory(server,path,stamp[1])
                                    compositor.live();server.live();client.live()
                                    require(listener_stamp(listener,path)==stamp,'listener changed after observation')
                                    control.sendall(b'Q')
                                    poll=select.poll();poll.register(client.pidfd,select.POLLIN)
                                    require(bool(poll.poll(2000)),'neutral client exit deadline')
                                    info=os.waitid(os.P_PID,client.proc.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
                                    require(info is not None and info.si_code==os.CLD_EXITED and info.si_status==0,
                                            'neutral client refusal check failed')
                                    channel.close()  # exact owner retires any unreceived rights
    print('PASS: synthetic client transport refused without Setup response; no title/source authority',flush=True)


def main():
    if len(sys.argv)==8 and sys.argv[1]=='--exec-fixed':
        remap_exec(sys.argv[2],tuple(map(int,sys.argv[3:])))
        return 1
    if len(sys.argv)==4 and sys.argv[1]=='--neutral-client':
        neutral_client(sys.argv[2],int(sys.argv[3]));return 0
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--disposable-hosted-only',action='store_true',required=True)
    parser.add_argument('--xwayland',required=True);parser.add_argument('--weston',required=True)
    args=parser.parse_args();signal.signal(signal.SIGCHLD,signal.SIG_DFL)
    qualify(args.xwayland,args.weston)
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except runtime.Hold as exc:print(f'HOLD: {exc}',file=sys.stderr);raise SystemExit(1) from None
    except Exception:
        print('HOLD: private provider runtime or cleanup unavailable',file=sys.stderr);raise SystemExit(1) from None
