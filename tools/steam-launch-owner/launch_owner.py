"""Inactive, explicit per-game launch candidate owner. No capture/NPU authority."""
import argparse
import array
from dataclasses import dataclass
import os
from os import getpid
from pathlib import Path
import secrets
import select
import socket
import stat
import struct
import subprocess
import sys
import time
from threading import get_ident, get_native_id, current_thread, local

MAX_U64 = (1 << 64) - 1
MAX_U32 = (1 << 32) - 1
MAX_WAIT = 2.0
MAX_LAUNCHES = 4096
SO_PEERPIDFD = getattr(socket, 'SO_PEERPIDFD', 77)  # Linux asm-generic/socket.h
WIRE = struct.Struct('<4sIII')
CRED = struct.Struct('=iii')
INT = struct.Struct('=i')


def candidate_appid(value):
    if (type(value) is not str or not 1 <= len(value) <= 10 or
            not value.isascii() or not value.isdecimal() or str(int(value)) != value):
        raise ValueError('canonical explicit numeric game AppID required')
    n = int(value)
    if not 1 <= n <= MAX_U32 or n == 769:
        raise ValueError('Steam/desktop/invalid AppID refused')
    return n


def encode_registration(appid, pid):
    if type(appid) is not int or type(pid) is not int or not 1 <= pid <= 0x7fffffff:
        raise ValueError('invalid registration')
    candidate_appid(str(appid))
    return WIRE.pack(b'ALS1', 1, appid, pid)


def path_owner(path):
    path = Path(path)
    if not path.is_absolute() or path.name in ('', '.', '..'):
        raise ValueError('absolute private socket path required')
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise ValueError('socket directory must be owned and exactly 0700')
        # Use the held directory, not a second resolution of the original path.
        address = f'/proc/self/fd/{fd}/{path.name}'
        if len(os.fsencode(address)) >= 108:
            raise ValueError('socket basename too long')
        return fd, path.name, address
    except BaseException:
        os.close(fd)
        raise


def bounded_read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        data = bytearray()
        while len(data) <= limit:
            b = os.read(fd, min(4096, limit + 1 - len(data)))
            if not b: return bytes(data)
            data.extend(b)
        raise ValueError('proc metadata exceeds bound')
    finally:
        os.close(fd)


def metadata(path):
    found = {}
    for line in bounded_read(path, 65536).splitlines():
        key, sep, value = line.partition(b':')
        if sep and key in (b'Pid', b'PPid', b'Uid'):
            if key in found: raise ValueError('duplicate proc identity')
            found[key] = tuple(int(v) for v in value.split())
    return found


def child_birth(pid):
    # /proc/<pid>/stat comm may contain spaces and parentheses. The last
    # closing parenthesis delimits it; field 22 is the kernel start time.
    raw = bounded_read(f'/proc/{pid}/stat', 65536)
    prefix, end, rest = raw.rpartition(b')')
    if not end or not prefix.startswith(str(pid).encode('ascii') + b' ('):
        raise ValueError('invalid process birth metadata')
    fields = rest.split()
    if len(fields) < 20: raise ValueError('missing process birth metadata')
    birth = int(fields[19])
    if not 0 < birth <= MAX_U64: raise ValueError('invalid process birth timestamp')
    return pid, birth


def pidfd_matches(fd, pid):
    return (pid > 0 and os.readlink(f'/proc/self/fd/{fd}') == 'anon_inode:[pidfd]' and
            metadata(f'/proc/self/fdinfo/{fd}').get(b'Pid') == (pid,))


def quiet_alive(*fds):
    p = select.poll()
    for fd in fds:
        p.register(fd, select.POLLIN | select.POLLERR | select.POLLHUP | select.POLLNVAL)
    return not p.poll(0)


def socket_peer(sock):
    pid, uid, _gid = CRED.unpack(sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, CRED.size))
    if uid != os.getuid() or pid <= 0:
        raise ValueError('socket peer must be same user in visible PID namespace')
    fd, = INT.unpack(sock.getsockopt(socket.SOL_SOCKET, SO_PEERPIDFD, INT.size))
    if fd < 0: raise ValueError('missing kernel peer pidfd')
    try:
        os.set_inheritable(fd, False)
        if not pidfd_matches(fd, pid) or not quiet_alive(fd):
            raise ValueError('stale kernel peer')
        return pid, fd
    except BaseException:
        os.close(fd)
        raise


def connect_child(path, appid, pid):
    packet = encode_registration(appid, pid)
    directory, name, address = path_owner(path)
    sock = None
    child_fd = peer_fd = None
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
        st = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError('private owner socket required')
        child_fd = os.pidfd_open(pid, 0)
        if not pidfd_matches(child_fd, pid) or not quiet_alive(child_fd):
            raise ValueError('child not live')
        sock.settimeout(MAX_WAIT)
        sock.connect(address)
        _, peer_fd = socket_peer(sock)
        if sock.sendmsg([packet], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [child_fd]))]) != len(packet):
            raise OSError('short registration')
        return sock
    except BaseException:
        if sock is not None: sock.close()
        raise
    finally:
        if child_fd is not None: os.close(child_fd)
        if peer_fd is not None: os.close(peer_fd)
        os.close(directory)


@dataclass(frozen=True)
class Launch:
    steam_session: int
    launch_epoch: int
    app_id: int
    pid: int  # diagnostic only; not a source lease


@dataclass(frozen=True)
class Candidate:
    launch: Launch
    revision: int  # never reuse an old candidate after master revoke


class OwnerThreadIdentity:
    """Nontransferable same-process Python owner lifetime, not authentication."""
    def __init__(self):
        self.pid = getpid()
        self.ident = get_ident()
        self.native = get_native_id()
        self.thread = current_thread()
        self._token = object()
        self._local = local()
        self._local.token = self._token

    def current(self):
        # Numeric IDs (even native IDs) can be reused. A retained Thread
        # object and this thread's local token cannot be inherited by a
        # new Python thread. A fork also fails the process ID check.
        return (getpid() == self.pid and get_ident() == self.ident and
                get_native_id() == self.native and current_thread() is self.thread and
                getattr(self._local, "token", None) is self._token)


class LaunchOwner:
    """One exclusive control thread; polling must precede every admission boundary."""
    def __init__(self, path, session=None):
        if session is None: session = secrets.randbelow(MAX_U64 - 1) + 1
        if type(session) is not int or not 1 <= session < MAX_U64:
            raise ValueError('invalid owner session')
        self._owner = OwnerThreadIdentity()
        self.session = session
        self.epoch = self.revision = 0
        self.seen_children = set()
        self.master = False
        self.closed = False
        self.lease = None
        self._lease_birth = None  # exact accepted (PID,start_ticks), diagnostic only
        self._lease_pidfds = None  # original wrapper PID + retained pidfd stat observations
        self.listener = None
        self.directory = None
        self.socket_identity = None
        if path is None: return  # explicit preconnected neutral/embedding seam; no endpoint
        self.directory, self.name, address = path_owner(path)
        try:
            self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
            # Never unlink a pre-existing endpoint, even if stale.
            self.listener.bind(address)
            st = os.stat(self.name, dir_fd=self.directory, follow_symlinks=False)
            self.socket_identity = (st.st_dev, st.st_ino)
            os.chmod(self.name, 0o600, dir_fd=self.directory, follow_symlinks=False)
            self.listener.listen(4)
            self.listener.setblocking(False)
        except BaseException:
            self.close()
            raise

    def owns_current_thread(self):
        return self._owner.current()

    def _drop(self):
        if not self.owns_current_thread(): return False
        if self.lease is not None:
            _launch, conn, childfd, peerfd = self.lease
            self.lease = None
            self._lease_birth = None
            self._lease_pidfds = None
            conn.close(); os.close(childfd); os.close(peerfd)

    def close(self):
        if not self.owns_current_thread(): return False
        self.closed = True
        self._drop()
        if self.listener is not None:
            self.listener.close(); self.listener = None
        if self.directory is not None:
            try:
                st = os.stat(self.name, dir_fd=self.directory, follow_symlinks=False)
                if (st.st_dev, st.st_ino) == self.socket_identity and stat.S_ISSOCK(st.st_mode):
                    os.unlink(self.name, dir_fd=self.directory)
            except FileNotFoundError:
                pass
            finally:
                os.close(self.directory); self.directory = None

    def current_launch(self):
        if not self.owns_current_thread(): return None
        if self.lease is None: return None
        launch, conn, childfd, peerfd = self.lease
        if not quiet_alive(conn.fileno(), childfd, peerfd):
            self._drop(); return None
        return launch

    def set_master(self, enabled):
        if not self.owns_current_thread(): return False
        if type(enabled) is not bool: raise ValueError('boolean master required')
        if self.closed or self.master == enabled: return
        self.master = False
        if self.revision >= MAX_U64 - 1:
            self.revision = MAX_U64; self._drop(); return
        self.revision += 1
        self.master = enabled

    def current_candidate(self):
        launch = self.current_launch()
        if not self.master or launch is None: return None
        return Candidate(launch, self.revision)

    def is_current(self, candidate):
        return type(candidate) is Candidate and self.current_candidate() == candidate

    def accept_next(self, timeout=0.0):
        """Bounded one candidate; control thread only. No render-thread blocking."""
        if not self.owns_current_thread(): return None
        if type(timeout) not in (int, float) or not 0 <= timeout <= MAX_WAIT:
            raise ValueError('registration wait out of range')
        if self.listener is None: return None
        end = time.monotonic() + timeout
        self.current_launch()
        if not select.select([self.listener], [], [], max(0, end-time.monotonic()))[0]: return None
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return None
        return self._accept_connected(conn, end)

    def _accept_connected(self, conn, end):
        """Consume one owner-accepted socket (private socketpair fixture uses same path)."""
        # A foreign caller retains its socket; never consume/close it or
        # alter either owner's descriptor state on this refusal.
        if not self.owns_current_thread(): return None
        peerfd = None; received = []
        try:
            if (self.closed or conn.family != socket.AF_UNIX or
                    conn.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE) != socket.SOCK_SEQPACKET): return None
            conn.setblocking(False)
            peer, peerfd = socket_peer(conn)
            if not select.select([conn], [], [], max(0, end-time.monotonic()))[0]: return None
            data, anc, flags, _ = conn.recvmsg(WIRE.size, socket.CMSG_SPACE(8 * INT.size), socket.MSG_CMSG_CLOEXEC)
            rights_only = True
            for level, kind, value in anc:
                if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                    received.extend(struct.unpack(f'={len(value)//INT.size}i', value[:len(value)//INT.size*INT.size]))
                    if len(value) % INT.size: rights_only = False
                else: rights_only = False
            if (not rights_only or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or
                    len(data) != WIRE.size or len(received) != 1): return None
            magic, version, app, pid = WIRE.unpack(data)
            if magic != b'ALS1' or version != 1 or data != encode_registration(app, pid): return None
            childfd = received[0]
            # Kernel peer identity and child pidfd must both stay alive across
            # numeric /proc lookup: no reopened PID or claimed PID trust alone.
            if pid == peer or not pidfd_matches(childfd, pid) or not quiet_alive(childfd, peerfd): return None
            observed = metadata(f'/proc/{pid}/status')
            birth = child_birth(pid)
            if (observed.get(b'Pid') != (pid,) or observed.get(b'PPid') != (peer,) or
                    observed.get(b'Uid') != (os.getuid(),)*4 or
                    not quiet_alive(conn.fileno(), childfd, peerfd)): return None
            if birth in self.seen_children: return None
            if (self.epoch >= MAX_U64 - 1 or self.revision == MAX_U64 or
                    len(self.seen_children) >= MAX_LAUNCHES): self._drop(); return None
            # Keep the original retained pidfd stat observations for optional
            # read-only lineage diagnostics. No new candidate authority.
            child_stat,peer_stat=os.fstat(childfd),os.fstat(peerfd)
            pidfds=(peer,(child_stat.st_dev,child_stat.st_ino),(peer_stat.st_dev,peer_stat.st_ino))
            self._drop()
            self.seen_children.add(birth)
            self.epoch += 1
            launch = Launch(self.session, self.epoch, app, pid)
            self.lease = (launch, conn, childfd, peerfd)
            self._lease_birth = birth
            self._lease_pidfds = pidfds
            conn = None; received.clear(); peerfd = None
            return self.current_launch()
        except (OSError, ValueError, struct.error):
            return None
        finally:
            if conn is not None: conn.close()
            for fd in received: os.close(fd)
            if peerfd is not None: os.close(peerfd)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--socket', required=True)
    p.add_argument('--appid', required=True, type=candidate_appid)
    p.add_argument('command', nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if len(a.command) < 2 or a.command[0] != '--': p.error('explicit -- command argv required')
    child = subprocess.Popen(a.command[1:])  # exact argv, no shell or process group modification
    conn = None
    try:
        try:
            conn = connect_child(a.socket, a.appid, child.pid)
        except (OSError, ValueError):
            # Ordinary launch remains usable; nothing is admitted on failure.
            print('Ally-FG launch candidate unavailable; ordinary command continues', file=sys.stderr)
        code = child.wait()
        return code if code >= 0 else 128-code
    finally:
        if conn is not None: conn.close()


if __name__ == '__main__':
    sys.exit(main())
