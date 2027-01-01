"""Per-game Ally-FG preferences. No model or capture authority."""
import fcntl
import json
import os
import secrets
import stat
import re
import time
from dataclasses import dataclass
from pathlib import Path

MAX_APPS = 1024
MAX_BYTES = 128 * 1024
MAX_REVISION = (1 << 64) - 1
MODELS = ("rife", "dualpyr")
PRIVATE = "allyfg-private-v1"
SETTINGS = "settings.json"
LOCK = "settings.lock"
DIAGNOSTIC = "owner-diagnostic.json"
DIAGNOSTIC_MAX_BYTES = 4096
DIAGNOSTIC_MAX_AGE_NS = 5_000_000_000
DIAGNOSTIC_PHASES = ("source_selection", "npu_admission", "synthetic_stream", "output_review", "presentation_review")
BOOT_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\Z")
FD_FLAGS = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW


def app_id(value, optional=False):
    if optional and value is None:
        return None
    if type(value) is not int or not 1 <= value <= 0xffffffff:
        raise ValueError("exact numeric Steam AppID required")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("boolean required")
    return value


def game(enabled=False, multiplier=2, model="rife"):
    boolean(enabled)
    if type(multiplier) is not int or multiplier != 2:
        raise ValueError("only the reviewed 2x profile is configurable")
    if type(model) is not str or model not in MODELS:
        raise ValueError("unknown model profile")
    return {"enabled": enabled, "multiplier": multiplier, "model": model}


def defaults():
    return {"version": 2, "revision": 0, "master_enabled": False, "games": {}}


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate settings key")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("invalid JSON constant")


def validate(data):
    if type(data) is not dict or type(data.get("version")) is not int:
        raise ValueError("invalid settings schema")
    if data["version"] == 1:
        if set(data) != {"version", "master_enabled", "games"}:
            raise ValueError("invalid legacy settings schema")
        data = {**data, "version": 2, "revision": 0}
    elif data["version"] != 2 or set(data) != {"version", "revision", "master_enabled", "games"}:
        raise ValueError("unsupported settings schema")
    if type(data["revision"]) is not int or not 0 <= data["revision"] <= MAX_REVISION:
        raise ValueError("invalid settings revision")
    boolean(data["master_enabled"])
    games = data["games"]
    if type(games) is not dict or len(games) > MAX_APPS:
        raise ValueError("game settings limit")
    for key, value in games.items():
        if (type(key) is not str or not 1 <= len(key) <= 10 or
                not key.isascii() or not key.isdecimal() or str(int(key)) != key):
            raise ValueError("noncanonical AppID")
        app_id(int(key))
        if type(value) is not dict or set(value) != {"enabled", "multiplier", "model"}:
            raise ValueError("invalid game setting")
        game(**value)
    return data


def status(data, appid):
    appid = app_id(appid, optional=True)
    preference = data["games"].get(str(appid), game())
    master = data["master_enabled"]
    requested = appid is not None and master and preference["enabled"]
    reason = ("no_selected_game" if appid is None else
              "disabled_by_master" if not master else
              "disabled_for_game" if not preference["enabled"] else
              "backend_not_verified")
    # The Steam UI selects preferences only. No trusted live source or
    # actual hardware session is connected to this RPC yet.
    return {"settings_appid": appid, "active_appid": None,
            "master_enabled": master, "app_enabled": preference["enabled"],
            "multiplier": 2, "model": preference["model"],
            "npu_status": "unverified", "runtime_status": "hold" if requested else "disabled",
            "reason": reason}


def boot_identity():
    # Bound to this boot; do not expose the kernel boot ID to UI.
    fd = os.open("/proc/sys/kernel/random/boot_id", os.O_RDONLY | FD_FLAGS)
    try:
        raw = os.read(fd, 65)
        if len(raw) >= 65 or os.read(fd, 1):
            raise ValueError("boot ID bound")
        value = raw.decode("ascii").strip()
        if not BOOT_ID.fullmatch(value):
            raise ValueError("invalid boot ID")
        return value
    finally:
        os.close(fd)


def time_namespace_fd_identity(path):
    # The procfs magic link must be followed to the actual NSFS descriptor.
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        # Linux NS_GET_NSTYPE (_IO(0xb7, 3)) -> CLONE_NEWTIME.
        if fcntl.ioctl(fd, 0xb703) != 0x80:
            raise ValueError("not a time namespace")
        info = os.fstat(fd)
        return (info.st_dev, info.st_ino)
    finally:
        os.close(fd)


def monotonic_offset(raw):
    rows = raw.decode("ascii").splitlines()
    offsets = {}
    for row in rows:
        fields = row.split()
        if (len(fields) != 3 or fields[0] not in ("monotonic", "boottime")
                or fields[0] in offsets or not re.fullmatch(r"-?[0-9]{1,19}", fields[1])
                or not re.fullmatch(r"[0-9]{1,9}", fields[2])):
            raise ValueError("invalid time namespace offset")
        sec, nsec = map(int, fields[1:])
        if not -(1 << 63) <= sec < (1 << 63) or not 0 <= nsec < 1_000_000_000:
            raise ValueError("time namespace offset bound")
        offsets[fields[0]] = (sec, nsec)
    if set(offsets) != {"monotonic", "boottime"}:
        raise ValueError("incomplete time namespace offsets")
    return offsets["monotonic"]


def time_namespace_identity():
    current = "/proc/self/ns/time"
    children = "/proc/self/ns/time_for_children"
    ns = time_namespace_fd_identity(current)
    # Linux proc_timens_show_offsets reports the *children* namespace.
    # Require it to be the actual current namespace before using its offset.
    if time_namespace_fd_identity(children) != ns:
        raise ValueError("different child time namespace")
    fd = os.open("/proc/self/timens_offsets", os.O_RDONLY | FD_FLAGS)
    try:
        raw = os.read(fd, 257)
        if len(raw) >= 257 or os.read(fd, 1):
            raise ValueError("time namespace offset size")
        offset = monotonic_offset(raw)
    finally:
        os.close(fd)
    if time_namespace_fd_identity(children) != ns or time_namespace_fd_identity(current) != ns:
        raise ValueError("time namespace changed")
    return (*ns, *offset)


def diagnostic_clock():
    # No same-boot-only fallback: CLOCK_MONOTONIC is time-namespaced.
    namespace = time_namespace_identity()
    boot = boot_identity()
    now = time.monotonic_ns()
    if time_namespace_identity() != namespace:
        raise ValueError("diagnostic clock namespace changed")
    return boot, namespace, now


def diagnostic_validate(data):
    keys = {"version", "boot_id", "time_namespace", "published_ns", "steam_session", "launch_epoch",
            "appid", "preference_revision", "master_enabled", "app_enabled",
            "multiplier", "model", "phase", "physical_npu_verified",
            "generated_present_verified", "runtime_active"}
    if (type(data) is not dict or set(data) != keys or
            type(data["version"]) is not int or data["version"] != 2):
        raise ValueError("invalid diagnostic schema")
    if type(data["boot_id"]) is not str or not BOOT_ID.fullmatch(data["boot_id"]):
        raise ValueError("invalid diagnostic boot")
    ns = data["time_namespace"]
    if (type(ns) is not list or len(ns) != 4 or
            any(type(n) is not int for n in ns) or
            not 0 <= ns[0] <= MAX_REVISION or not 1 <= ns[1] <= MAX_REVISION or
            not -(1 << 63) <= ns[2] < (1 << 63) or not 0 <= ns[3] < 1_000_000_000):
        raise ValueError("invalid diagnostic time namespace")
    for key in ("published_ns", "steam_session", "launch_epoch", "preference_revision"):
        if type(data[key]) is not int or not 1 <= data[key] < MAX_REVISION:
            raise ValueError("invalid diagnostic identity")
    if app_id(data["appid"]) == 769 or data["model"] != "rife" or type(data["model"]) is not str:
        raise ValueError("diagnostic requires exact RIFE game")
    if (data["master_enabled"] is not True or data["app_enabled"] is not True
            or type(data["multiplier"]) is not int or data["multiplier"] != 2
            or type(data["phase"]) is not str or data["phase"] not in DIAGNOSTIC_PHASES):
        raise ValueError("invalid diagnostic preference/phase")
    if any(data[key] is not False for key in ("physical_npu_verified",
               "generated_present_verified", "runtime_active")):
        raise ValueError("diagnostic cannot report activation or physical proof")
    return data


def diagnostic_projection(record, settings, appid, now, boot, namespace, expected_launch=None):
    """Recent owner-supplied diagnostic, never current launch/capture authority.

    UI can match only AppID and preference revision. Optional exact launch
    identity comparison belongs to a separately trusted local owner, not RPC.
    """
    diagnostic_validate(record)
    if (appid is None or record["appid"] != appid or
            record["boot_id"] != boot or type(namespace) is not tuple or
            tuple(record["time_namespace"]) != namespace or type(now) is not int or
            not 0 <= now - record["published_ns"] < DIAGNOSTIC_MAX_AGE_NS
            or settings["revision"] != record["preference_revision"]
            or settings["master_enabled"] is not True or
            settings["games"].get(str(appid)) != game(True, 2, "rife")):
        return None
    if expected_launch is not None:
        if (type(expected_launch) is not tuple or
                len(expected_launch) != 3 or
                any(type(n) is not int for n in expected_launch) or
                expected_launch != (record["steam_session"], record["launch_epoch"], record["appid"])):
            return None
    return {"scope": "recent_owner_report_unverified_launch", "phase": record["phase"],
            "age_ms": (now - record["published_ns"] + 999_999) // 1_000_000,
            "physical_npu_verified": False, "generated_present_verified": False,
            "runtime_active": False}


class SettingsStore:
    """One private per-account directory; atomic replacement, no global path."""
    def __init__(self, loader_dir):
        self.path = Path(loader_dir)
        if not self.path.is_absolute():
            raise ValueError("absolute loader settings directory required")
        self.uid = os.geteuid()

    def _checked_dir(self, fd, private=False):
        info = os.fstat(fd)
        mode = stat.S_IMODE(info.st_mode)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != self.uid or
                mode & 0o022 or (private and mode != 0o700)):
            raise PermissionError("unsafe settings directory owner or permissions")

    def _checked_file(self, fd):
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != self.uid or
                info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
            raise PermissionError("unsafe settings file owner or permissions")
        return info

    def _private_fd(self, create=True):
        parent = os.open(self.path, DIR_FLAGS)
        try:
            self._checked_dir(parent)
            if create:
                try:
                    os.mkdir(PRIVATE, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
            fd = os.open(PRIVATE, DIR_FLAGS, dir_fd=parent)
            try:
                self._checked_dir(fd, private=True)
            except BaseException:
                os.close(fd)
                raise
            return fd
        finally:
            os.close(parent)

    def _read(self, dfd, missing_ok=True, return_identity=False):
        try:
            fd = os.open(SETTINGS, os.O_RDONLY | FD_FLAGS, dir_fd=dfd)
        except FileNotFoundError:
            if not missing_ok:
                raise
            return defaults()
        try:
            before = self._checked_file(fd)
            size = before.st_size
            if not 0 < size <= MAX_BYTES:
                raise ValueError("settings file size limit")
            raw = bytearray()
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(8192, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            after = self._checked_file(fd)
            def identity(info):
                return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if len(raw) != size or identity(before) != identity(after):
                raise ValueError("settings file changed or oversized")
            data = validate(json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                                       parse_constant=reject_constant))
            return (data, identity(after)) if return_identity else data
        finally:
            os.close(fd)

    def _write(self, dfd, data):
        raw = json.dumps(validate(data), sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"
        if len(raw) > MAX_BYTES:
            raise ValueError("settings file size limit")
        name = ".settings-" + secrets.token_hex(16)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FD_FLAGS, 0o600, dir_fd=dfd)
        try:
            os.fchmod(fd, 0o600)
            offset = 0
            while offset < len(raw):
                count = os.write(fd, raw[offset:])
                if count <= 0:
                    raise OSError("short settings write")
                offset += count
            os.fsync(fd)
            os.replace(name, SETTINGS, src_dir_fd=dfd, dst_dir_fd=dfd)
            os.fsync(dfd)
        finally:
            os.close(fd)
            try:
                os.unlink(name, dir_fd=dfd)
            except FileNotFoundError:
                pass

    def _read_diagnostic(self, dfd, data, appid, expected_launch=None):
        # Same held settings lock, no path creation, no side effect on
        # missing/corrupt/stale owner report. The regular file is diagnostic.
        if appid is None or not data["master_enabled"] or data["games"].get(str(appid)) != game(True, 2, "rife"):
            return None
        try:
            fd = os.open(DIAGNOSTIC, os.O_RDONLY | FD_FLAGS, dir_fd=dfd)
            try:
                before = self._checked_file(fd)
                if not 0 < before.st_size <= DIAGNOSTIC_MAX_BYTES:
                    return None
                raw = bytearray()
                while len(raw) <= DIAGNOSTIC_MAX_BYTES:
                    piece = os.read(fd, min(1024, DIAGNOSTIC_MAX_BYTES + 1 - len(raw)))
                    if not piece:
                        break
                    raw.extend(piece)
                after = self._checked_file(fd)
                current = os.stat(DIAGNOSTIC, dir_fd=dfd, follow_symlinks=False)
                def identity(info):
                    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                if len(raw) != before.st_size or identity(before) != identity(after) or identity(after) != identity(current):
                    return None
                record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                                    parse_constant=reject_constant)
                boot, namespace, now = diagnostic_clock()
                return diagnostic_projection(record, data, appid, now, boot, namespace, expected_launch)
            finally:
                os.close(fd)
        except (OSError, ValueError, UnicodeError, RecursionError):
            return None

    def _status_with_diagnostic(self, data, dfd, appid):
        result = status(data, appid)
        result["owner_diagnostic"] = self._read_diagnostic(dfd, data, appid)
        return result

    def transact(self, mutate=None, project=None):
        dfd = self._private_fd()
        try:
            lfd = os.open(LOCK, os.O_RDWR | os.O_CREAT | FD_FLAGS, 0o600, dir_fd=dfd)
            try:
                self._checked_file(lfd)
                fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                data = self._read(dfd)
                if mutate is not None:
                    if data["revision"] >= MAX_REVISION:
                        raise ValueError("settings revision exhausted")
                    mutate(data)
                    data["revision"] += 1
                    self._write(dfd, data)
                return data if project is None else project(data, dfd)
            finally:
                os.close(lfd)
        finally:
            os.close(dfd)

    def get_status(self, appid=None):
        appid = app_id(appid, optional=True)
        return self.transact(project=lambda d, fd: self._status_with_diagnostic(d, fd, appid))

    def set_game(self, appid, enabled, multiplier=2, model="rife"):
        appid = app_id(appid)
        preference = game(enabled, multiplier, model)
        return self.transact(lambda d: d['games'].__setitem__(str(appid), preference),
                             lambda d, fd: self._status_with_diagnostic(d, fd, appid))

    def set_master(self, enabled, expected_appid=None):
        enabled = boolean(enabled)
        appid = app_id(expected_appid, optional=True)
        return self.transact(lambda d: d.__setitem__('master_enabled', enabled),
                             lambda d, fd: self._status_with_diagnostic(d, fd, appid))


@dataclass(frozen=True)
class SelectedSource:
    appid: int
    window_seq: int
    generation: int
    revocation: int

    def valid(self):
        app_id(self.appid)
        if any(type(n) is not int or not 1 <= n < 2**64 for n in
               (self.window_seq, self.generation, self.revocation)):
            raise ValueError("invalid owner selection stamp")
        return True


class OwnerIntentGate:
    """Future *owner-only* policy seam, not a Decky RPC or readiness grant.

    Serialized trusted Gamescope owner must supply exact selected domain
    AppID/window and current generation/revocation. Never accept UI values.
    Independent backend/device/NPU/current checks remain mandatory.
    """
    def __init__(self):
        self.selected = None
        self.generation = self.revocation = 0

    def revoke(self):
        self.selected = None

    def observe(self, candidate):
        try:
            if type(candidate) is not SelectedSource or not candidate.valid():
                self.revoke()
                return False
        except ValueError:
            self.revoke()
            return False
        if candidate == self.selected:
            return True
        if candidate.generation <= self.generation or candidate.revocation < self.revocation:
            self.revoke()
            return False
        self.selected = candidate
        self.generation = candidate.generation
        self.revocation = candidate.revocation
        return True

    def requests(self, data, appid, expected):
        try:
            appid = app_id(appid)
            validate(data)
        except ValueError:
            return False
        return (type(expected) is SelectedSource and self.selected is not None and
                expected == self.selected and expected.appid == appid and
                data["master_enabled"] and data["games"].get(str(appid), game())["enabled"])


class Plugin:
    """Decky non-root backend. No subprocess, network or live capture calls."""
    async def _main(self):
        if os.geteuid() == 0:
            raise PermissionError("Ally-FG settings backend must run unprivileged")
        import decky
        self.store = SettingsStore(decky.DECKY_SETTINGS_DIR)

    async def get_status(self, appid=None):
        return self.store.get_status(appid)

    async def set_game(self, appid, enabled, multiplier=2, model="rife"):
        return self.store.set_game(appid, enabled, multiplier, model)

    async def set_master(self, enabled, expected_appid=None):
        return self.store.set_master(enabled, expected_appid)
