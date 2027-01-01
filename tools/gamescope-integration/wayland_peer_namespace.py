"""Read-only local AF_UNIX peer process snapshot; not compositor attestation."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import platform
import select
import socket
import stat
import struct

# Linux x86-64 UAPI: asm-generic/socket.h v6.5 and linux/nsfs.h, sched.h.
# SO_PEERPIDFD is socket-scoped (not pidfd_open of a reusable numeric PID).
SO_PEERPIDFD = getattr(socket,"SO_PEERPIDFD",77)
SO_DOMAIN = getattr(socket,"SO_DOMAIN",39)
NS_GET_NSTYPE = 0xb703
NAMESPACES={"mnt":0x00020000,"user":0x10000000,"pid":0x20000000}
CRED=struct.Struct("=iII")


def ident(fd):
    entry=os.fstat(fd)
    return entry.st_dev,entry.st_ino


def live(pidfd):
    poll=select.poll()
    poll.register(pidfd,select.POLLIN|select.POLLERR|select.POLLHUP|select.POLLNVAL)
    if poll.poll(0):
        raise ValueError("Socket peer pidfd no longer live")


def open_fd(stack,path,flags,dir_fd=None):
    fd=os.open(path,flags,dir_fd=dir_fd)
    stack.callback(os.close,fd)
    return fd


def credentials(sock):
    raw=sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,CRED.size)
    if len(raw)!=CRED.size:
        raise ValueError("Malformed peer credentials")
    pid,uid,gid=CRED.unpack(raw)
    if pid<=0 or uid==0xffffffff or gid==0xffffffff:
        raise ValueError("Peer credentials unavailable")
    return pid,uid,gid


def pidfd_pid(self_proc,pidfd):
    fd=os.open(f"fdinfo/{pidfd}",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
               dir_fd=self_proc)
    with os.fdopen(fd,"rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Unexpected pidfd info")
        data=stream.read(4097)
    if len(data)>4096:
        raise ValueError("Oversized pidfd info")
    lines=[line[4:].strip() for line in data.splitlines() if line.startswith(b"Pid:")]
    if len(lines)!=1 or not lines[0].isdigit():
        raise ValueError("Pidfd identity unavailable")
    pid=int(lines[0])
    if pid<=0:
        raise ValueError("Stale pidfd identity")
    return pid


def effective_ids(proc_dir):
    fd=os.open("status",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=proc_dir)
    with os.fdopen(fd,"rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Unexpected peer status")
        data=stream.read(65537)
    if len(data)>65536:
        raise ValueError("Oversized peer status")
    result=[]
    for label in (b"Uid:",b"Gid:"):
        lines=[line[len(label):].split() for line in data.splitlines() if line.startswith(label)]
        if len(lines)!=1 or len(lines[0])!=4 or not all(x.isdigit() for x in lines[0]):
            raise ValueError("Missing peer effective identity")
        result.append(int(lines[0][1]))
    return tuple(result)


def proc_snapshot(stack,proc_dir,exe=False):
    """Pin genuine typed namespace handles and optional executable identity."""
    result={}
    for name,kind in NAMESPACES.items():
        fd=open_fd(stack,"ns/"+name,os.O_RDONLY|os.O_CLOEXEC,proc_dir)
        # Actual nsfs namespace type, no parsing readlink text as proof.
        if fcntl.ioctl(fd,NS_GET_NSTYPE)!=kind:
            raise ValueError("Unexpected proc namespace type")
        result[name]=ident(fd)
    root=open_fd(stack,"root",os.O_PATH|os.O_DIRECTORY|os.O_CLOEXEC,proc_dir)
    result["root"]=ident(root)
    if exe:
        image=open_fd(stack,"exe",os.O_PATH|os.O_CLOEXEC,proc_dir)
        if not stat.S_ISREG(os.fstat(image).st_mode):
            raise ValueError("Unexpected peer executable")
        result["exe"]=ident(image)
    return result


def probe(fd,expected_pid,expected_uid,expected_gid,expected_exe):
    """Caller owns the original socket; no message is read or written."""
    if platform.system()!="Linux" or platform.machine()!="x86_64":
        raise ValueError("Reviewed Linux x86-64 socket ABI required")
    if (type(fd) is not int or fd<3 or type(expected_pid) is not int or expected_pid<=0
            or type(expected_uid) is not int or not 0<=expected_uid<0xffffffff
            or type(expected_gid) is not int or not 0<=expected_gid<0xffffffff
            or not expected_exe.is_absolute()):
        raise ValueError("Explicit trusted expected identity required")
    sock_info=os.fstat(fd)
    if not stat.S_ISSOCK(sock_info.st_mode):
        raise ValueError("Connected Unix socket required")
    for standard in (0,1,2):
        try:
            other=os.fstat(standard)
        except OSError:
            continue
        if (sock_info.st_dev,sock_info.st_ino)==(other.st_dev,other.st_ino):
            raise ValueError("Standard stream socket alias forbidden")
    with ExitStack() as stack:
        # fromfd duplicates the descriptor, not the connection. No ownership
        # or blocking/inheritance flags on the caller's fd are changed.
        sock=stack.enter_context(socket.fromfd(fd,socket.AF_UNIX,socket.SOCK_STREAM))
        if (sock.getsockopt(socket.SOL_SOCKET,SO_DOMAIN)!=socket.AF_UNIX
                or sock.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE)!=socket.SOCK_STREAM):
            raise ValueError("Connected AF_UNIX stream required")
        sock.getpeername()  # merely verify connected socket; don't inspect path
        got=credentials(sock)
        if got!=(expected_pid,expected_uid,expected_gid):
            raise ValueError("Peer credentials differ from trusted expectation")

        # No fallback to pidfd_open(expected_pid): socket's original peer
        # could have exited and its numeric PID been reused.
        raw=sock.getsockopt(socket.SOL_SOCKET,SO_PEERPIDFD,struct.calcsize("=i"))
        if len(raw)!=struct.calcsize("=i"):
            raise ValueError("Malformed socket peer pidfd")
        pidfd=struct.unpack("=i",raw)[0]
        if pidfd<0:
            raise ValueError("Socket peer pidfd unavailable")
        stack.callback(os.close,pidfd)
        if os.get_inheritable(pidfd):
            os.set_inheritable(pidfd,False)
        live(pidfd)

        # The owner must use its genuine trusted local procfs. Validate its
        # PID view matches the active kernel PID namespace, then inspect
        # only this exact peer PID; never enumerate /proc.
        proc=open_fd(stack,"/proc",os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        if os.readlink("self",dir_fd=proc)!=str(os.getpid()):
            raise ValueError("Procfs PID view mismatch")
        self_proc=open_fd(stack,str(os.getpid()),os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,proc)
        if pidfd_pid(self_proc,pidfd)!=expected_pid:
            raise ValueError("Socket pidfd and credentials disagree")
        peer_proc=open_fd(stack,str(expected_pid),os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,proc)
        expected_fd=open_fd(stack,expected_exe.resolve(strict=True),
                            os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC)
        if not stat.S_ISREG(os.fstat(expected_fd).st_mode):
            raise ValueError("Expected executable must be a regular file")
        before_self=proc_snapshot(stack,self_proc)
        before_peer=proc_snapshot(stack,peer_proc,exe=True)
        for name,value in before_self.items():
            if before_peer[name]!=value:
                raise ValueError("Peer namespace or root differs")
        if before_peer["exe"]!=ident(expected_fd):
            raise ValueError("Peer executable inode differs")
        if effective_ids(peer_proc)!=(expected_uid,expected_gid):
            raise ValueError("Current peer effective IDs differ")

        # Re-read while the socket-specific pidfd is still live. The first
        # namespace/executable handles remain pinned across the comparison.
        live(pidfd)
        if pidfd_pid(self_proc,pidfd)!=expected_pid or credentials(sock)!=got:
            raise ValueError("Socket peer identity changed")
        reopened=open_fd(stack,str(expected_pid),os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,proc)
        if ident(reopened)!=ident(peer_proc):
            raise ValueError("Peer proc directory changed")
        if proc_snapshot(stack,self_proc)!=before_self or proc_snapshot(stack,reopened,exe=True)!=before_peer:
            raise ValueError("Peer namespace or executable changed")
        if effective_ids(reopened)!=(expected_uid,expected_gid):
            raise ValueError("Current peer effective IDs changed")
        live(pidfd)
        if pidfd_pid(self_proc,pidfd)!=expected_pid:
            raise ValueError("Socket peer pidfd no longer matches")

        # This is an observed stable snapshot of the original connection
        # peer process, not proof it still holds the endpoint, is not a
        # proxy, is the compositor, or cannot change namespaces afterwards.
        return dict(status="local_socket_peer_snapshot_only",
                    expected_credentials_match=True,socket_peer_pidfd_live=True,
                    expected_executable_inode_match=True,current_effective_ids_match=True,
                    same_mount_namespace=True,same_user_namespace=True,
                    same_pid_namespace=True,same_root_directory=True,
                    repeated_namespace_snapshot_match=True,
                    direct_compositor_verified=False,
                    peer_namespace_equivalence_verified=False,
                    device_identity_verified=False,allocator_qualified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-trusted-local-peer-fd",required=True,type=int)
    parser.add_argument("--expected-pid",required=True,type=int)
    parser.add_argument("--expected-uid",required=True,type=int)
    parser.add_argument("--expected-gid",required=True,type=int)
    parser.add_argument("--expected-exe",required=True,type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(probe(args.probe_trusted_local_peer_fd,args.expected_pid,
                               args.expected_uid,args.expected_gid,args.expected_exe)))
    except (OSError,ValueError,TypeError) as error:
        raise SystemExit(f"HOLD: local peer snapshot ({type(error).__name__})") from None


if __name__=="__main__":
    main()
