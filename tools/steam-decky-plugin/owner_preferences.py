"""Read-only per-user preference lease; never creates or selects a launch."""
from contextlib import contextmanager, ExitStack
import ctypes
import struct
from dataclasses import dataclass
import fcntl
import json
import os
from main import (SettingsStore, LOCK, SETTINGS, FD_FLAGS, MAX_REVISION,
                  app_id, game)


@dataclass(frozen=True)
class CurrentLaunch:
    steam_session: int
    launch_epoch: int
    appid: int

    def check(self):
        app_id(self.appid)
        if self.appid == 769 or any(type(n) is not int or not 1 <= n < MAX_REVISION
                                   for n in (self.steam_session, self.launch_epoch)):
            raise ValueError("invalid trusted launch identity")


@dataclass(frozen=True)
class PreferenceSnapshot:
    launch: CurrentLaunch
    revision: int
    master_enabled: bool
    app_enabled: bool
    multiplier: int
    model: str


@dataclass(frozen=True)
class PreferenceLease:
    snapshot: PreferenceSnapshot
    changed: bool


class OwnerPreferenceReader:
    """One serialized trusted owner. The lease is valid only inside `with`.

    Future owner must re-read at every work boundary, invalidate/cancel on
    None or changed snapshot before work, and hold the shared lock through
    actual admission/submit. This is not a capture grant or Steam discovery.
    """
    def __init__(self, loader_dir):
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise PermissionError("normal unprivileged user required")
        self.store = SettingsStore(loader_dir)
        self.launch = None
        self.launch_watermark = 0
        self.last_revision = 0
        self.last_identity = None
        self.last_directory_identity = None
        self.last_lock_identity = None
        self.last_data = None
        self.last_snapshot = None
        self.poisoned = False

    def clear_launch(self):
        self.launch = self.last_snapshot = None

    def bind_launch(self, launch):
        # Called by independently verified launch owner, never Decky RPC.
        try:
            if type(launch) is not CurrentLaunch:
                raise ValueError("trusted launch required")
            launch.check()
        except ValueError:
            self.clear_launch()
            return False
        if launch == self.launch:
            return True
        self.clear_launch()
        if launch.launch_epoch <= self.launch_watermark:
            return False
        self.launch_watermark = launch.launch_epoch
        self.launch = launch
        return True

    def _read(self, stack, expected):
        if (self.poisoned or self.launch is None or type(expected) is not CurrentLaunch
                or expected != self.launch):
            return None
        dfd = self.store._private_fd(create=False)
        stack.callback(os.close, dfd)
        lfd = os.open(LOCK, os.O_RDONLY | FD_FLAGS, dir_fd=dfd)
        stack.callback(os.close, lfd)
        lock_info = self.store._checked_file(lfd)
        directory_info = os.fstat(dfd)
        fcntl.flock(lfd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        data, identity = self.store._read(dfd, missing_ok=False, return_identity=True)
        revision = data["revision"]
        if not 0 < revision < MAX_REVISION:
            return None  # legacy/no revision/exhausted: fail closed
        info = os.stat(SETTINGS, dir_fd=dfd, follow_symlinks=False)
        current_identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if current_identity != identity:
            self.poisoned = True
            return None
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
        if revision < self.last_revision or (revision == self.last_revision and
                (identity != self.last_identity or encoded != self.last_data)):
            self.poisoned = True  # rollback or same-revision replacement
            return None
        self.last_revision, self.last_identity, self.last_data = revision, identity, encoded
        # Diagnostic publisher may compare its own reopened directory and
        # named lock against this exact held lease. No new authority.
        self.last_directory_identity = (directory_info.st_dev, directory_info.st_ino)
        self.last_lock_identity = (lock_info.st_dev, lock_info.st_ino)
        pref = data["games"].get(str(expected.appid), game())
        return PreferenceSnapshot(expected, revision, data["master_enabled"],
                                  pref["enabled"], pref["multiplier"], pref["model"])

    @contextmanager
    def lease(self, expected):
        with ExitStack() as stack:
            try:
                snapshot = self._read(stack, expected)
            except (OSError, ValueError, UnicodeError, RecursionError):
                snapshot = None
            if snapshot is None:
                self.last_snapshot = None
                stack.close()
                yield None
                return
            changed = snapshot != self.last_snapshot
            self.last_snapshot = snapshot
            yield PreferenceLease(snapshot, changed)


class PreferenceWatch:
    """Owner-loop wake hint only; never reads or creates settings."""
    _events = 0x4 | 0x8 | 0x40 | 0x80 | 0x100 | 0x200
    _lock_changes = _events & ~0x8  # normal lock opens/closes are not changes
    _loss = 0x400 | 0x800 | 0x2000 | 0x4000 | 0x8000

    def __init__(self, reader):
        if type(reader) is not OwnerPreferenceReader:
            raise ValueError("owner reader required")
        self.fd = -1
        self.dead = False
        dfd = reader.store._private_fd(create=False)
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            init = libc.inotify_init1
            init.argtypes = (ctypes.c_int,)
            init.restype = ctypes.c_int
            add = libc.inotify_add_watch
            add.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
            add.restype = ctypes.c_int
            self.fd = init(os.O_NONBLOCK | os.O_CLOEXEC)
            if self.fd < 0:
                raise OSError(ctypes.get_errno(), "inotify init failed")
            self.wd = add(self.fd, os.fsencode('/proc/self/fd/' + str(dfd)),
                          self._events | 0x400 | 0x800 | 0x01000000)
            if self.wd < 0:
                raise OSError(ctypes.get_errno(), "inotify watch failed")
        except BaseException:
            self.close()
            raise
        finally:
            os.close(dfd)

    def fileno(self):
        return self.fd

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        self.dead = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def drain_changed(self):
        if self.dead:
            return True
        changed = False
        for _ in range(4):  # bounded turn, unread events keep FD readable
            try:
                raw = os.read(self.fd, 4096)
            except BlockingIOError:
                return changed
            except OSError:
                self.dead = True
                return True
            if not raw:
                self.dead = True
                return True
            i = 0
            while i < len(raw):
                if len(raw) - i < 16:
                    self.dead = True
                    return True
                wd, mask, _, n = struct.unpack_from('=iIII', raw, i)
                i += 16
                if n > len(raw) - i:
                    self.dead = True
                    return True
                name = raw[i:i+n].split(b'\0', 1)[0]
                i += n
                if mask & self._loss or wd != self.wd:
                    self.dead = True
                    return True
                if ((name == os.fsencode(SETTINGS) and mask & self._events) or
                        (name == os.fsencode(LOCK) and mask & self._lock_changes)):
                    changed = True
        return True  # conservative bounded backlog
