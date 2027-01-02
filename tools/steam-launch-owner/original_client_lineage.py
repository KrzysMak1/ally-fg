"""Read-only original socket peer parent-chain diagnostic; never source authority."""
from contextlib import ExitStack
from dataclasses import dataclass
import errno
import os
import select
import socket
import stat
import struct
import time

from launch_owner import (Candidate,LaunchOwner,CRED,INT,SO_PEERPIDFD,MAX_U64,
                          bounded_read,metadata,pidfd_matches,quiet_alive)

MAX_DEPTH = 16  # edges from original peer to exact launch root
MAX_NS = 250_000_000  # checked monotonic budget, not a hard syscall deadline


@dataclass(frozen=True)
class Result:
    status: str
    reason: str
    depth: int | None = None
    source_authority: bool = False
    current_socket_holder_verified: bool = False
    exclusive_title_verified: bool = False


class Hold(ValueError):
    pass


@dataclass(frozen=True)
class ProcessStamp:
    pid: int
    parent: int
    start_ticks: int
    uid: tuple[int,...]
    namespaces: tuple[tuple[int,int],tuple[int,int]]


def namespace_identity(pid):
    # stat follows only the proc namespace link into nsfs. Live process
    # membership is checked on both snapshots, no namespace is entered.
    result=[]
    for name in ('pid','user'):
        info=os.stat(f'/proc/{pid}/ns/{name}')
        if not info.st_ino:
            raise Hold('metadata_unavailable')
        result.append((info.st_dev,info.st_ino))
    return tuple(result)


def birth_parent(pid):
    raw=bounded_read(f'/proc/{pid}/stat',65536)
    prefix,end,tail=raw.rpartition(b')')
    if not end or not prefix.startswith(str(pid).encode('ascii')+b' ('):
        raise Hold('metadata_unavailable')
    fields=tail.split()
    if len(fields)<20 or fields[0] in (b'Z',b'X',b'x'):
        raise Hold('stale_process')
    parent,start=int(fields[1]),int(fields[19])
    if not 0<=parent<=0x7fffffff or not 0<start<=MAX_U64:
        raise Hold('metadata_unavailable')
    return parent,start


def fd_identity(fd):
    info=os.fstat(fd)
    if not info.st_ino:
        raise Hold('metadata_unavailable')
    return info.st_dev,info.st_ino


def retain_observation(held,fd,pid,expected=None):
    # Older anon_inode implementations can report one stat identity for
    # unrelated pidfds. Reject observable aliasing across distinct live
    # tasks; same-task aliases are compatible with pidfs. This still does
    # not prove kernel filesystem type or FD/open-file-description identity.
    identity=fd_identity(fd)
    if (expected is not None and identity!=expected) or (fd in held and held[fd]!=(pid,identity)):
        raise Hold('identity_changed')
    if any(other_pid!=pid and other_identity==identity for other_pid,other_identity in held.values()):
        raise Hold('ambiguous_pidfd_identity')
    held[fd]=(pid,identity)


def live_pidfd(fd,pid):
    return (not os.get_inheritable(fd) and pidfd_matches(fd,pid) and quiet_alive(fd))


def process_snapshot(fd,pid,uid,namespaces):
    # Exact retained pidfd remains live around both proc reads. Also detect
    # trusted-code FD substitution within a call; dev/ino is an observation,
    # not proof of kernel filesystem type or descriptor/OFD identity.
    if not live_pidfd(fd,pid):
        raise Hold('stale_process')
    identity=fd_identity(fd)
    parent,start=birth_parent(pid)
    status=metadata(f'/proc/{pid}/status')
    membership=namespace_identity(pid)
    if status.get(b'Pid')!=(pid,) or status.get(b'PPid')!=(parent,) or birth_parent(pid)!=(parent,start):
        raise Hold('identity_changed')
    if status.get(b'Uid')!=(uid,)*4 or membership!=namespaces:
        raise Hold('uid_or_namespace_mismatch')
    if not live_pidfd(fd,pid) or fd_identity(fd)!=identity:
        raise Hold('identity_changed')
    return ProcessStamp(pid,parent,start,status[b'Uid'],membership)


def socket_state(sock,kind,uid):
    if type(sock) is not socket.socket or sock.family!=socket.AF_UNIX:
        raise Hold('invalid_socket')
    fd=sock.fileno()
    if (fd<0 or sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)!=kind or
            sock.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)!=0):
        raise Hold('invalid_socket')
    sock.getpeername()  # connected, but never read/write handshake bytes
    info=os.fstat(fd)
    if not stat.S_ISSOCK(info.st_mode) or not info.st_ino:
        raise Hold('invalid_socket')
    # An X stream may legitimately have pending data. Observe only hangup,
    # error and half-close, never POLLIN or recv on the borrowed socket.
    p=select.poll()
    p.register(fd,select.POLLERR|select.POLLHUP|select.POLLNVAL|getattr(select,'POLLRDHUP',0))
    if p.poll(0):
        raise Hold('stale_socket')
    creds=CRED.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CRED.size))
    if creds[0]<=0:
        raise Hold('peer_pid_unavailable')
    if creds[1]!=uid:
        raise Hold('uid_or_namespace_mismatch')
    return fd,info.st_dev,info.st_ino,creds


def anchor(owner,candidate):
    # Unlike current_launch()/is_current(), do not drop a dead lease here.
    # This helper observes the exact existing owner snapshot, never mutates
    # it or closes any launch/caller descriptor (even on failure).
    if (not owner.owns_current_thread() or type(candidate) is not Candidate or owner.closed or
            not owner.master or owner.lease is None or owner._lease_birth is None or owner._lease_pidfds is None or
            owner.revision!=candidate.revision or owner.lease[0]!=candidate.launch):
        raise Hold('stale_launch')
    lease=owner.lease
    launch,conn,childfd,registration_peerfd=lease
    birth=owner._lease_birth
    pidfds=owner._lease_pidfds
    if (type(birth) is not tuple or len(birth)!=2 or birth[0]!=launch.pid or
            type(pidfds) is not tuple or len(pidfds)!=3 or
            not quiet_alive(conn.fileno(),childfd,registration_peerfd) or
            fd_identity(childfd)!=pidfds[1] or fd_identity(registration_peerfd)!=pidfds[2]):
        raise Hold('stale_launch')
    return lease,birth,pidfds


def elapsed(deadline):
    if time.monotonic_ns()>=deadline:
        raise Hold('time_bound')


def inspect(owner,candidate,sock,cleanup):
    deadline=time.monotonic_ns()+MAX_NS
    uid=os.getuid()
    if uid==0 or os.geteuid()!=uid or os.getgid()!=os.getegid():
        raise Hold('uid_or_namespace_mismatch')
    me=os.getpid()
    local=metadata('/proc/self/status')
    if local.get(b'Pid')!=(me,) or local.get(b'Uid')!=(uid,)*4:
        raise Hold('uid_or_namespace_mismatch')
    namespaces=namespace_identity(me)
    lease,birth,retained=anchor(owner,candidate)
    launch,registration,rootfd,wrapperfd=lease
    registration_state=socket_state(registration,socket.SOCK_SEQPACKET,uid)
    wrapper_pid=registration_state[3][0]
    if wrapper_pid!=retained[0]:
        raise Hold('stale_launch')
    root=process_snapshot(rootfd,launch.pid,uid,namespaces)
    wrapper=process_snapshot(wrapperfd,wrapper_pid,uid,namespaces)
    if (root.pid,root.start_ticks)!=birth:
        raise Hold('stale_launch')
    if root.parent!=wrapper.pid or wrapper.start_ticks>root.start_ticks:
        raise Hold('outside_launch_or_reparented')
    elapsed(deadline)
    # Obtain the actual socket-specific original PIDFD directly from the
    # connected stream. No caller-supplied PID or pidfd/numeric fallback.
    original_state=socket_state(sock,socket.SOCK_STREAM,uid)
    peer_pid=original_state[3][0]
    try:
        peerfd,=INT.unpack(sock.getsockopt(socket.SOL_SOCKET,SO_PEERPIDFD,INT.size))
    except OSError as exc:
        raise Hold('stale_original_peer' if exc.errno==errno.ESRCH else 'original_peer_unavailable') from None
    if peerfd<0:
        raise Hold('stale_original_peer')
    cleanup.callback(os.close,peerfd)  # fresh helper-owned kernel descriptor
    if not live_pidfd(peerfd,peer_pid):
        raise Hold('stale_original_peer')
    chain=[(peerfd,process_snapshot(peerfd,peer_pid,uid,namespaces))]
    held={}
    retain_observation(held,rootfd,root.pid,retained[1])
    retain_observation(held,wrapperfd,wrapper.pid,retained[2])
    retain_observation(held,peerfd,peer_pid)
    while True:
        elapsed(deadline)
        last=chain[-1][1]
        if last.pid==root.pid:
            if last!=root:
                raise Hold('identity_changed')
            break
        if last.parent in (0,1,me,wrapper.pid) or last.parent in {x[1].pid for x in chain}:
            raise Hold('outside_launch_or_reparented')
        if len(chain)-1>=MAX_DEPTH:
            raise Hold('depth_bound')
        if last.parent==root.pid:
            # Keep the original retained launch pidfd; never reopen it by PID.
            parentfd=rootfd
        else:
            parentfd=os.pidfd_open(last.parent,0)
            cleanup.callback(os.close,parentfd)
        parent=process_snapshot(parentfd,last.parent,uid,namespaces)
        retain_observation(held,parentfd,parent.pid)
        if parent.start_ticks>last.start_ticks:
            raise Hold('outside_launch_or_reparented')
        chain.append((parentfd,parent))
    # The chain is not an atomic kernel snapshot. Keep all pidfds alive,
    # re-read the complete observed identities/edges and require exact
    # owner, registration and original stream stamps before reporting.
    for fd,stamp in reversed(chain):
        elapsed(deadline)
        if process_snapshot(fd,stamp.pid,uid,namespaces)!=stamp:
            raise Hold('identity_changed')
    if (process_snapshot(rootfd,root.pid,uid,namespaces)!=root or
            process_snapshot(wrapperfd,wrapper.pid,uid,namespaces)!=wrapper):
        raise Hold('identity_changed')
    end_lease,end_birth,end_retained=anchor(owner,candidate)
    if (end_lease is not lease or end_birth!=birth or end_retained!=retained or
            any(fd_identity(fd)!=identity for fd,(_,identity) in held.items()) or namespace_identity(me)!=namespaces or
            socket_state(registration,socket.SOCK_SEQPACKET,uid)!=registration_state or
            socket_state(sock,socket.SOCK_STREAM,uid)!=original_state or
            not quiet_alive(*(fd for fd,_ in chain),rootfd,wrapperfd)):
        raise Hold('identity_changed')
    elapsed(deadline)
    return Result('corroborated_live_parent_chain','original_peer_only',len(chain)-1)


def corroborate(owner,candidate,original_socket):
    """Trusted same-owner control thread only; borrowed connected stream.

    Never retains/closes the socket or launch FDs. Future Xserver code still
    needs an independent accepted-listener and actual source lease bridge.
    """
    if type(owner) is not LaunchOwner or not owner.owns_current_thread():
        return Result('hold','wrong_owner')
    try:
        with ExitStack() as cleanup:
            return inspect(owner,candidate,original_socket,cleanup)
    except Hold as exc:
        return Result('hold',exc.args[0])
    except (OSError,ValueError,TypeError,OverflowError,AttributeError,struct.error):
        return Result('hold','metadata_unavailable')
