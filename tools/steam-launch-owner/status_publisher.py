"""Private owner-side HOLD-only diagnostic publication. No RPC/daemon/activation."""
import fcntl
import json
import os
import secrets
import stat

from main import (DIAGNOSTIC, DIAGNOSTIC_MAX_BYTES, DIAGNOSTIC_PHASES, FD_FLAGS,
                  SETTINGS, LOCK, diagnostic_clock, diagnostic_validate)
from owner_preferences import CurrentLaunch, PreferenceSnapshot
from selection_boundary import BoundaryStamp, SelectionBoundary


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def safe_record(info, uid):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600)


class OwnerDiagnosticPublisher:
    """An explicit future owner call, under the exact existing boundary lease.

    The output is a recent diagnostic report, not a launch/source token.
    Never pass UI AppID or a parsed status record here. Caller remains
    responsible for normal revocation and physical acceptance. No writer
    thread, periodic update, Steam action, model or output is started.
    """
    def __init__(self, boundary):
        if (type(boundary) is not SelectionBoundary or os.getuid() == 0 or
                os.getuid() != os.geteuid() or not boundary.owns_current_thread()):
            raise ValueError("exact normal-user serialized selection boundary required")
        self.boundary = boundary
        self.last = None

    def _record(self, stamp, phase):
        owner = self.boundary
        snapshot = owner.applied
        launch = owner.launch
        if (type(snapshot) is not PreferenceSnapshot or type(launch) is not CurrentLaunch or
                snapshot.launch != launch or stamp.selection.launch != launch or
                stamp.settings_revision != snapshot.revision or
                CurrentLaunch(stamp.candidate.launch.steam_session,
                              stamp.candidate.launch.launch_epoch,
                              stamp.candidate.launch.app_id) != launch):
            raise ValueError("selection/preference/launch changed")
        boot, namespace, now = diagnostic_clock()
        record = {"version": 2, "boot_id": boot, "time_namespace": list(namespace), "published_ns": now,
                  "steam_session": launch.steam_session, "launch_epoch": launch.launch_epoch,
                  "appid": launch.appid, "preference_revision": snapshot.revision,
                  "master_enabled": snapshot.master_enabled, "app_enabled": snapshot.app_enabled,
                  "multiplier": snapshot.multiplier, "model": snapshot.model, "phase": phase,
                  "physical_npu_verified": False, "generated_present_verified": False,
                  "runtime_active": False}
        return diagnostic_validate(record)

    def _write_under_boundary(self, stamp, phase):
        if not self.boundary.owns_current_thread():
            raise ValueError("wrong diagnostic owner")
        record = self._record(stamp, phase)
        owner = self.boundary
        reader = owner.reader
        store = reader.store
        # The boundary already holds the preference lease; independently
        # acquired private directory must refer to those same settings bytes.
        dfd = store._private_fd(create=False)
        try:
            directory = os.fstat(dfd)
            lock = os.stat(LOCK, dir_fd=dfd, follow_symlinks=False)
            if ((directory.st_dev, directory.st_ino) != reader.last_directory_identity or
                    (lock.st_dev, lock.st_ino) != reader.last_lock_identity or
                    not safe_record(lock, store.uid)):
                raise ValueError('locked preference directory/lock identity mismatch')
            data, actual = store._read(dfd, missing_ok=False, return_identity=True)
            now = os.stat(SETTINGS, dir_fd=dfd, follow_symlinks=False)
            if (actual != reader.last_identity or identity(now) != actual or
                    json.dumps(data, sort_keys=True, separators=(",", ":")) != reader.last_data or
                    data["revision"] != record["preference_revision"]):
                raise ValueError("locked settings identity mismatch")
            try:
                existing = os.stat(DIAGNOSTIC, dir_fd=dfd, follow_symlinks=False)
                if not safe_record(existing, store.uid):
                    raise PermissionError("unsafe diagnostic destination")
            except FileNotFoundError:
                pass
            raw = json.dumps(record, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"
            if len(raw) > DIAGNOSTIC_MAX_BYTES:
                raise ValueError("diagnostic size bound")
            name = ".diagnostic-" + secrets.token_hex(16)
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FD_FLAGS, 0o600, dir_fd=dfd)
            try:
                os.fchmod(fd, 0o600)
                offset = 0
                while offset < len(raw):
                    count = os.write(fd, raw[offset:])
                    if count <= 0:
                        raise OSError("short diagnostic write")
                    offset += count
                os.fsync(fd)
                os.replace(name, DIAGNOSTIC, src_dir_fd=dfd, dst_dir_fd=dfd)
                directory = os.fstat(dfd)
                published = os.fstat(fd)
                # Record only the file this instance actually published.
                # If boundary recheck fails, invalidate this exact record.
                self.last = ((directory.st_dev, directory.st_ino),
                             (lock.st_dev, lock.st_ino), identity(published))
                os.fsync(dfd)
            finally:
                os.close(fd)
                try:
                    os.unlink(name, dir_fd=dfd)
                except FileNotFoundError:
                    pass
        finally:
            os.close(dfd)
        return True

    def publish(self, stamp, phase):
        if (not self.boundary.owns_current_thread() or type(stamp) is not BoundaryStamp
                or type(phase) is not str or phase not in DIAGNOSTIC_PHASES):
            return False
        # Boundary.use requires the exact issued stamp object, rechecks
        # actual launch/source before and after the callback, and retains
        # the preference shared lock through this operation. This is a
        # diagnostic write only, never actual submission.
        written = False
        def diagnostic_action():
            nonlocal written
            try:
                written = self._write_under_boundary(stamp, phase) is True
            except Exception:
                written = False
            # A corrupt/unavailable diagnostic file is not a source/work
            # failure and must not poison the independent owner boundary.
            # The boundary still independently checks launch/source after
            # this optional callback; no work or GPU submission took place.
            return True
        current = self.boundary.use(stamp, diagnostic_action)
        if not current or not written:
            self.invalidate()
            return False
        return True

    def invalidate(self):
        # Best effort only; if identity changed do not delete another
        # publication. A race cannot grant authority: backend always
        # returns HOLD and expires every record. No unrelated file removal.
        if not self.boundary.owns_current_thread():
            return False
        published, self.last = self.last, None
        if published is None:
            return True
        store = self.boundary.reader.store
        try:
            dfd = store._private_fd(create=False)
            try:
                directory = os.fstat(dfd)
                if (directory.st_dev, directory.st_ino) != published[0]:
                    return False
                # Cooperative publishers hold the same shared preference
                # lock. Exclusive nonblocking invalidation serializes the
                # exact file check/unlink against them and settings readers.
                lfd = os.open(LOCK, os.O_RDWR | FD_FLAGS, dir_fd=dfd)
                try:
                    lock = store._checked_file(lfd)
                    if (lock.st_dev, lock.st_ino) != published[1]:
                        return False
                    fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    named = os.stat(LOCK, dir_fd=dfd, follow_symlinks=False)
                    if (named.st_dev, named.st_ino) != published[1] or not safe_record(named, store.uid):
                        return False
                    info = os.stat(DIAGNOSTIC, dir_fd=dfd, follow_symlinks=False)
                    if not safe_record(info, store.uid) or identity(info) != published[2]:
                        return False
                    os.unlink(DIAGNOSTIC, dir_fd=dfd)
                    os.fsync(dfd)
                    return True
                finally:
                    os.close(lfd)
            finally:
                os.close(dfd)
        except FileNotFoundError:
            return True
        except BlockingIOError:
            self.last = published  # explicit bounded retry may retire it later
            return False
        except OSError:
            return False
