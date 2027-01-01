"""Inactive Linux pathname-listener prerequisite; NOT an X11 auth or launch API."""
import os
import errno
import fcntl
import threading
import socket
import stat
import struct

SOCKET_NAME = "title-x11.sock"
BACKLOG = 8
UCRED = struct.Struct("=iII")


class PathnameUnavailable(PermissionError):
    """Kernel refused new neutral pathname socket creation/bind."""


class ListenerHold(RuntimeError):
    """The exact held owner is absent, invalid or revoked."""


def _identity(st):
    return st.st_dev, st.st_ino


def _private_directory(st):
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700


def _socket_node(st, exact_mode=True):
    return (stat.S_ISSOCK(st.st_mode) and st.st_uid == os.geteuid() and st.st_nlink == 1
            and (not exact_mode or stat.S_IMODE(st.st_mode) == 0o600))


def _canonical(directory):
    if (type(directory) is not str or not directory.startswith("/") or "\0" in directory
            or os.path.normpath(directory) != directory or directory == "/"
            or os.path.realpath(directory) != directory
            or len(os.fsencode(directory + "/" + SOCKET_NAME)) > 107
            or os.geteuid() == 0 or os.getuid() != os.geteuid() or os.getgid() != os.getegid()):
        raise ListenerHold("invalid private pathname directory")
    return directory


def _named(dirfd):
    return os.stat(SOCKET_NAME, dir_fd=dirfd, follow_symlinks=False)


class PrivateListener:
    """One exclusive owner; same native thread, no concurrent descriptor use.

    The caller owns a trusted private directory and all same-UID participants
    are trusted to obey the exclusive pathname/FD contract. No abstract
    sockets, global paths, environment mutation, credential files, child
    launch, or title/source authority are supplied.
    """

    def __init__(self):
        # Only open() constructs a usable lease.
        self._pid = os.getpid()
        self._thread = threading.get_ident()
        self._native_thread = threading.get_native_id()
        self._thread_object = threading.current_thread()
        # Even a recycled native ID / dummy Thread object cannot recreate
        # this retained thread-local token in another live Python thread.
        self._owner_token = object()
        self._owner_local = threading.local()
        self._owner_local.token = self._owner_token
        self._bound_created = False
        self._dirfd = self._nodefd = -1
        self._listener = None
        self._revoked = True
        self._closed = None
        self._handoff_spent = False
        self._staged_handoff = None
        self._handoff_quarantined = False
        self._directory = self._bound = ""
        self._dir_id = self._node_id = self._fd_id = None

    @classmethod
    def open(cls, directory):
        lease = cls()
        lease._directory = _canonical(directory)
        try:
            lease._dirfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            info = os.fstat(lease._dirfd)
            if not _private_directory(info):
                raise ListenerHold("directory is not exact owner 0700")
            lease._dir_id = _identity(info)
            if not lease._directory_current():
                raise ListenerHold("directory identity changed")
            try:
                _named(lease._dirfd)
            except FileNotFoundError:
                pass
            else:
                raise ListenerHold("pathname already exists; no replacement")
            lease._bound = "/proc/self/fd/" + str(lease._dirfd) + "/" + SOCKET_NAME
            if len(os.fsencode(lease._bound)) > 107:
                raise ListenerHold("anchored pathname too long")
            # Verify actual procfd anchor before bind. A different namespace
            # or unavailable procfs is a refusal, not a path fallback.
            if _identity(os.stat("/proc/self/fd/" + str(lease._dirfd))) != lease._dir_id:
                raise ListenerHold("procfd anchor mismatch")
            try:
                lease._listener = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM | socket.SOCK_NONBLOCK | socket.SOCK_CLOEXEC)
            except PermissionError as exc:
                if exc.errno not in (errno.EPERM, errno.EACCES):
                    raise
                raise PathnameUnavailable(exc.errno, "pathname socket unavailable") from exc
            try:
                # Not yet exposed: a failure here can close this fresh FD.
                lease._fd_id = _identity(os.fstat(lease._listener.fileno()))
            except OSError:
                lease._listener.close()
                lease._listener = None
                raise
            try:
                # bind is exclusive: EADDRINUSE is never handled by unlink/retry.
                lease._listener.bind(lease._bound)
            except PermissionError as exc:
                if exc.errno not in (errno.EPERM, errno.EACCES):
                    raise
                raise PathnameUnavailable(exc.errno, "pathname socket unavailable") from exc
            lease._bound_created = True
            node = _named(lease._dirfd)
            if not _socket_node(node, exact_mode=False):
                raise ListenerHold("bound pathname node not verified")
            # Pin the *filesystem* inode (distinct from socket FD inode). The
            # chmod targets that exact O_PATH-held inode via procfs, not a
            # potentially substituted path. Directory 0700 already shields
            # the transient pre-chmod pathname from other UIDs.
            lease._nodefd = os.open(SOCKET_NAME, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC,
                                    dir_fd=lease._dirfd)
            held = os.fstat(lease._nodefd)
            if not _socket_node(held, exact_mode=False) or _identity(held) != _identity(node):
                raise ListenerHold("bound pathname identity changed")
            lease._node_id = _identity(held)
            anchor = "/proc/self/fd/" + str(lease._nodefd)
            if _identity(os.stat(anchor)) != lease._node_id:
                raise ListenerHold("node procfd anchor mismatch")
            os.chmod(anchor, 0o600)
            if not lease._path_current():
                raise ListenerHold("private pathname verification failed")
            lease._listener.listen(BACKLOG)
            lease._revoked = False
            lease.borrow_fd()
            return lease
        except BaseException:
            lease.close()
            raise

    def _directory_current(self):
        try:
            held = os.fstat(self._dirfd)
            named = os.stat(self._directory, follow_symlinks=False)
            return (_private_directory(held) and _private_directory(named)
                    and _identity(held) == _identity(named) == self._dir_id
                    and os.path.realpath(self._directory) == self._directory)
        except OSError:
            return False

    def _path_current(self):
        try:
            held, named = os.fstat(self._nodefd), _named(self._dirfd)
            return (self._directory_current() and _socket_node(held) and _socket_node(named)
                    and _identity(held) == _identity(named) == self._node_id)
        except OSError:
            return False

    def _require_owner(self):
        if (os.getpid() != self._pid or threading.get_ident() != self._thread
                or threading.get_native_id() != self._native_thread
                or threading.current_thread() is not self._thread_object
                or getattr(self._owner_local, "token", None) is not self._owner_token):
            raise ListenerHold("wrong listener owner process/thread")

    def borrow_fd(self):
        """Borrow only: caller must not close/modify/duplicate or spawn with FD."""
        self._require_owner()
        if not self._revoked:
            try:
                s = self._listener
                fd = s.fileno()
                info = os.fstat(fd)
                if (self._path_current() and stat.S_ISSOCK(info.st_mode)
                        and _identity(info) == self._fd_id and not os.get_inheritable(fd)
                        and not os.get_blocking(fd) and s.family == socket.AF_UNIX
                        and s.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_STREAM
                        and s.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1
                        and s.getsockname() == self._bound):
                    return fd
            except OSError:
                pass
            self._revoked = True
        raise ListenerHold("listener lease unavailable or revoked")

    def prepare_neutral_handoff(self):
        """One neutral/test-only duplicate, never a real launch authorization."""
        self._require_owner()
        if self._handoff_spent or self._handoff_quarantined:
            raise ListenerHold("listener handoff already spent or quarantined")
        original = self.borrow_fd()
        self._handoff_spent = True  # even duplication failure is terminal
        # F_DUPFD_CLOEXEC is atomic with FD allocation. Parent and duplicate
        # remain CLOEXEC, and no global inheritable/OFD flags are changed.
        duplicate = fcntl.fcntl(original, fcntl.F_DUPFD_CLOEXEC, 3)
        try:
            grant = _NeutralHandoff(self, duplicate)
        except BaseException:
            # Fresh FD, never exposed; close directly if wrapper allocation
            # itself fails. No replacement attempt.
            os.close(duplicate)
            raise
        self._staged_handoff = grant
        try:
            grant._validate()
        except BaseException:
            grant.close()
            raise
        return grant

    def accept_same_uid(self):
        """Neutral test only. Caller owns accepted FD; UID is NOT game identity."""
        self._require_owner()
        if self._staged_handoff is not None or self._handoff_quarantined:
            raise ListenerHold("listener staged or quarantined")
        self.borrow_fd()
        conn, _ = self._listener.accept()  # nonblocking, no retry/poll loop
        try:
            conn.setblocking(False)
            conn.set_inheritable(False)
            pid, uid, gid = UCRED.unpack(conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, UCRED.size))
            if pid <= 0 or uid != os.geteuid():
                raise ListenerHold("peer credential mismatch")
            self.borrow_fd()
            return conn, (pid, uid, gid)
        except BaseException:
            conn.close()
            raise

    def close(self):
        """Terminal, idempotent. Return false for uncertain/replaced pathname.

        Never unlink a stale pre-existing name or a replacement. A missing
        node or failed cleanup is not an invitation to retry another lease.
        """
        self._require_owner()
        if self._staged_handoff is not None or self._handoff_quarantined:
            raise ListenerHold("listener handoff outstanding or quarantined")
        if self._closed is not None:
            return self._closed
        self._revoked = True
        clean = not self._bound_created or self._node_id is not None
        if self._listener is not None:
            # Defensive check against accidental borrowed-FD close/reuse.
            # Same-thread/exclusive ownership is still required: no atomic
            # close-by-inode Linux syscall exists.
            try:
                same = _identity(os.fstat(self._listener.fileno())) == self._fd_id
            except OSError:
                same = False
            try:
                if same:
                    self._listener.close()
                else:
                    self._listener.detach()  # do not close someone else's FD
                    clean = False
            except OSError:
                clean = False
            self._listener = None
        if self._node_id is not None:
            try:
                held, named = os.fstat(self._nodefd), _named(self._dirfd)
                if (_private_directory(os.fstat(self._dirfd))
                        and _identity(os.fstat(self._dirfd)) == self._dir_id
                        and _socket_node(held, exact_mode=False)
                        and _socket_node(named, exact_mode=False)
                        and _identity(held) == _identity(named) == self._node_id):
                    os.unlink(SOCKET_NAME, dir_fd=self._dirfd)
                else:
                    clean = False
            except OSError:
                clean = False
        for fd in (self._nodefd, self._dirfd):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    clean = False
        self._nodefd = self._dirfd = -1
        self._closed = clean
        return clean

class _NeutralHandoff:
    """Owned duplicate, staged only. No child launch or executable selection.

    Borrow is one shot, for the explicit neutral fixture only. Caller must
    close only after no child received it, or the sole trusted neutral child
    has actually exited and retained no descendants/descriptor transfers.
    This API lacks actual Xwayland child/session ownership and must not be
    connected to a real server.
    """
    def __init__(self, owner, fd):
        self._owner = owner
        self._fd = fd
        self._borrowed = False
        self._invalid = False
        self._closed = None

    def _same_fd(self):
        try:
            info = os.fstat(self._fd)
            return stat.S_ISSOCK(info.st_mode) and _identity(info) == self._owner._fd_id
        except OSError:
            return False

    def _validate(self):
        owner = self._owner
        owner._require_owner()
        if self._closed is not None or self._invalid or owner._staged_handoff is not self:
            raise ListenerHold("staged listener handoff unavailable")
        try:
            original = owner.borrow_fd()
            if (self._fd < 3 or self._fd == original or not self._same_fd()
                    or os.get_inheritable(self._fd) or os.get_blocking(self._fd)):
                raise ListenerHold("staged listener FD identity/flags mismatch")
        except (OSError, ListenerHold):
            self._invalid = True
            raise ListenerHold("staged listener handoff no longer current") from None

    def borrow_for_neutral_fixture(self):
        self._validate()
        if self._borrowed:
            raise ListenerHold("staged listener duplicate already exposed")
        self._borrowed = True
        return self._fd

    def close(self):
        owner = self._owner
        owner._require_owner()
        if self._closed is not None:
            return self._closed
        if owner._staged_handoff is not self:
            raise ListenerHold("wrong staged listener handoff")
        # No atomic close-by-inode Linux syscall exists. Sole ownership and
        # no descriptor aliasing/transfers are still required; an unexpected
        # identity or changed inheritance/blocking flags permanently quarantine the listener.
        clean = False
        if self._same_fd():
            try:
                allowed = not os.get_inheritable(self._fd) and not os.get_blocking(self._fd)
                os.close(self._fd)
                clean = allowed
            except OSError:
                pass
        self._fd = -1
        self._closed = clean
        owner._staged_handoff = None
        if not clean:
            owner._revoked = True
            owner._handoff_quarantined = True
        return clean
