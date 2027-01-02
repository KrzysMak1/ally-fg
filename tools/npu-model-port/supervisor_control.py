"""Private application control seam, no CLI or vendor launch."""
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import os
import select
import stat
import struct
import threading
import time

import native_rife_admit as admission
import native_rife_stream as native
import rife_verified_stream as result

# Same first 84 bytes as RS01 except magic, opcode in flags field, length.
REQUEST = struct.Struct("<4sHHIQQQQIIQQQQ")
STATUS = struct.Struct("<4sHHIQQQQIIQQQQ32s32s32s")
CANCEL = struct.Struct("<4sHHQQ")
PAIR, FINISH = 1, 2
ADMITTED, PUBLISHED, DONE = 1, 2, 3
ZERO = bytes(32)
FRAME_BYTES = 3*native.H*native.W*4
assert FRAME_BYTES*2 == native.INPUT_BYTES and REQUEST.size == 84


@dataclass(frozen=True)
class NativePipes:
    """Only native control handles, deliberately no PID/Popen authority."""
    stdin: object
    stdout: object


def _validate_fds(fds):
    # All aliases/access/atomic bounds before transfer or flag mutation.
    if len(fds) != 7:
        raise ValueError("Seven distinct private endpoints required")
    identities = set()
    for fd, mode in zip(fds, (os.O_WRONLY, os.O_RDONLY, os.O_RDONLY,
                               os.O_RDONLY, os.O_WRONLY, os.O_WRONLY, os.O_WRONLY)):
        if type(fd) is not int or fd < 3:
            raise ValueError("Private descriptor required")
        info = os.fstat(fd)
        link = os.readlink(f"/proc/self/fd/{fd}")
        if (not stat.S_ISFIFO(info.st_mode) or not link.startswith("pipe:[")
                or not link.endswith("]") or not link[6:-1].isdigit()
                or fcntl.fcntl(fd, fcntl.F_GETFL)&os.O_ACCMODE != mode):
            raise ValueError("Anonymous pipe with exact access required")
        identity = info.st_dev, info.st_ino
        if identity in identities:
            raise ValueError("Private pipe alias")
        for std in (0, 1, 2):
            try:
                other = os.fstat(std)
            except OSError as e:
                if e.errno != errno.EBADF:
                    raise
                continue
            if (other.st_dev, other.st_ino) == identity:
                raise ValueError("Standard stream pipe alias")
        identities.add(identity)
    if os.fpathconf(fds[4], "PC_PIPE_BUF") < STATUS.size or os.fpathconf(fds[6], "PC_PIPE_BUF") < result.HEADER.size:
        raise ValueError("Atomic status/receipt capacity required")


def _header(magic, opcode, length, key):
    return REQUEST.pack(magic, 1, opcode, length, key.generation, key.pair,
                        key.first, key.second, key.width, key.height,
                        key.a_pts, key.b_pts, key.midpoint, key.deadline)


def _parse(raw, generation, last):
    magic, version, op, length, gen, pair, first, second, w, h, a, b, mid, deadline = REQUEST.unpack(raw)
    if magic != b"SC01" or version != 1 or gen != generation:
        raise ValueError("Invalid control header")
    key = result.PairKey(gen, pair, first, second, w, h, a, b, deadline)
    key.validate()
    if mid != key.midpoint:
        raise ValueError("Control midpoint mismatch")
    if op == PAIR and length == 2*FRAME_BYTES:
        if last is not None and (pair <= last.pair or first < last.second
                or (w, h) != (last.width, last.height)
                or (first == last.second and a != last.b_pts)
                or (first > last.second and a <= last.b_pts)):
            raise ValueError("Stale control pair")
    elif op == FINISH and length == 0:
        if last is None or (gen, pair, first, second, w, h, a, b) != (
            last.generation, last.pair, last.first, last.second, last.width,
            last.height, last.a_pts, last.b_pts):
            raise ValueError("Finish must correlate last completed pair")
    else:
        raise ValueError("Invalid control opcode/length")
    return op, key


class _Cancellation:
    def __init__(self, fd):
        self.fd = fd
        self.lock = threading.Lock()
        self.canceled = False
        self.stop = threading.Event()
        self.gate = None
        self.thread = threading.Thread(target=self._monitor, daemon=True)

    def start(self):
        self.thread.start()

    def _monitor(self):
        # Any bytes, malformed/partial cancellation, EOF, or I/O error
        # are terminal fail-closed. No malformed message can continue a
        # generation. Owner's exact current-token state remains independent.
        while not self.stop.is_set():
            try:
                ready = bool(select.select([self.fd], [], [], 0.05)[0])
            except (OSError, ValueError):
                ready = True
            if ready:
                with self.lock:
                    if not self.stop.is_set():
                        self._cancel_locked()
                return

    def _cancel_locked(self):
        self.canceled = True
        if self.gate is not None:
            self.gate.cancel()

    def pending(self):
        # Nonblocking readiness only. Never acquire self.lock or call
        # gate.cancel here: PrivateResultStream invokes this under its own
        # lock. Monitor does not drain cancellation bytes; EOF also reads.
        try:
            return bool(select.select([self.fd], [], [], 0)[0])
        except (OSError, ValueError):
            return True

    def _check_locked(self):
        # Do not rely solely on monitor scheduling: check readable cancellation
        # immediately before status commits, and at each request boundary.
        if self.pending() and not self.canceled:
            self._cancel_locked()
        if self.canceled:
            raise RuntimeError("Canceled private supervisor")

    def check(self):
        with self.lock:
            self._check_locked()

    def attach(self, gate):
        with self.lock:
            self.gate = gate
            if self.canceled:
                gate.cancel()
                raise RuntimeError("Canceled before admission completed")

    def finish_monitor(self):
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(0.5)
            if self.thread.is_alive():
                raise RuntimeError("Cancellation monitor not retired")


def _read(fd, size, deadline, cancel):
    buf = bytearray()
    while len(buf) < size:
        cancel.check()
        if not select.select([fd], [], [], min(0.05, native.remaining(deadline)))[0]:
            continue
        cancel.check()
        try:
            chunk = os.read(fd, min(65536, size-len(buf)))
        except BlockingIOError:
            continue
        if not chunk:
            raise ValueError("Truncated/private request EOF")
        buf.extend(chunk)
    cancel.check()
    native.remaining(deadline)
    return bytes(buf)


def _request_eof(fd, deadline, cancel):
    while True:
        cancel.check()
        if not select.select([fd], [], [], min(0.05, native.remaining(deadline)))[0]:
            continue
        try:
            extra = os.read(fd, 1)
        except BlockingIOError:
            continue
        if extra:
            raise ValueError("Trailing request after FINISH")
        cancel.check()
        native.remaining(deadline)
        return


def _status(fd, header, report, profile, fields, deadline, cancel):
    message = header + report + profile + fields
    assert len(message) == STATUS.size
    while True:
        cancel.check()
        if not select.select([], [fd], [], min(0.05, native.remaining(deadline)))[1]:
            continue
        with cancel.lock:
            cancel._check_locked()
            native.remaining(deadline)
            try:
                n = os.write(fd, message)
            except BlockingIOError:
                continue
            if n != len(message):
                raise OSError("Non-atomic private status write")
            return


def _admitted_header(generation, deadline):
    return REQUEST.pack(b"SA01", 1, ADMITTED, 0, generation, 0, 0, 0,
                        0, 0, 0, 0, 0, deadline)


def _arrays(payload):
    import numpy as np
    # Fixed bounded immutable snapshot. The existing native strict finite
    # [0,1] validator independently validates both arrays before a Run.
    values = np.frombuffer(payload, dtype="<f4")
    a = values[:FRAME_BYTES//4].reshape(1, 3, native.H, native.W)
    b = values[FRAME_BYTES//4:].reshape(1, 3, native.H, native.W)
    native.validate_input_arrays(a, b)
    return a, b


def serve_inherited(root, model, compile_timeout, generation, admission_deadline,
                    native_in, native_out, request_fd, cancel_fd, status_fd,
                    result_fd, receipt_fd, *, idle_timeout=30, admission_check=None, level=None):
    """Trusted private endpoint; never launches/reaps/signals native child.

    No CLI or production caller. Before validation failure descriptors remain
    caller-owned. After validation the endpoint consumes the descriptors and
    its caller MUST exit the dedicated supervisor process on any error.
    Outer owner independently retains both process groups and current state.
    """
    if (type(generation) is not int or not 0 < generation < result.U64
            or type(compile_timeout) is not int or not 1 <= compile_timeout <= 3600
            or type(idle_timeout) is not int or not 1 <= idle_timeout <= 30
            or type(admission_deadline) is not int or not 0 < admission_deadline < result.U64
            or not 0 < native.remaining(admission_deadline) <= 3700):
        raise ValueError("Bounded session identity required")
    if admission_check is not None and not callable(admission_check):
        raise ValueError("Invalid private admission check")
    if level is not None: admission.vaiml_bytes(level)
    all_fds = (native_in, native_out, request_fd, cancel_fd, status_fd, result_fd, receipt_fd)
    _validate_fds(all_fds)
    # No arbitrary fd operations in this dedicated supervisor. Existing
    # PrivateResultStream.open owns result/receipt after its own preflight;
    # if it raises unexpectedly the caller exits, never retries a session.
    gate = None
    child = None
    native_in_file = None
    native_out_file = None
    cancel = _Cancellation(cancel_fd)
    transferred = False
    try:
        for fd in all_fds:
            os.set_inheritable(fd, False)
        for fd in (request_fd, cancel_fd, status_fd):
            os.set_blocking(fd, False)
        native_in_file = os.fdopen(native_in, "wb", buffering=0)
        native_out_file = os.fdopen(native_out, "rb", buffering=0)
        child = NativePipes(native_in_file, native_out_file)
        cancel.start()
        cancel.check()
        transferred = True
        def check_admission():
            cancel.check()
            if admission_check is not None:
                admission_check()
            cancel.check()
        profile_args={} if level is None else {"level":level}
        gate = result.PrivateResultStream.open(child, root, model, compile_timeout,
                                               generation, result_fd, receipt_fd,
                                               cancel_pending=cancel.pending,
                                               admission_check=check_admission, **profile_args)
        cancel.attach(gate)
        gate.verify_configuration()
        report = result.digest(gate.report["report_sha256"])
        _status(status_fd, _admitted_header(generation, admission_deadline),
                report, ZERO, ZERO, admission_deadline, cancel)
        last = None
        records = []
        chain = hashlib.sha256()
        while True:
            deadline = time.monotonic_ns()+idle_timeout*1_000_000_000
            op, key = _parse(_read(request_fd, REQUEST.size, deadline, cancel), generation, last)
            if op == PAIR:
                if len(records) >= native.MAX_PAIRS:
                    raise ValueError("Session pair bound")
                payload = _read(request_fd, 2*FRAME_BYTES, key.deadline, cancel)
                a, b = _arrays(payload)
                cancel.check()
                native.remaining(key.deadline)
                meta = gate.publish(key, a, b)
                del a, b, payload
                cancel.check()
                profile = result.digest(meta["profile"]["sha256"])
                fields = result.digest(meta["field_sha256"])
                if (meta["pair"] != key.pair or result.digest(meta["report_sha256"]) != report
                        or meta["hardware_verified"] is not False or meta["streaming_qualified"] is not False):
                    raise ValueError("Invalid private publication metadata")
                gate.verify_configuration()
                records.append((key, dict(meta["profile"])))
                chain.update(_header(b"SA01", PUBLISHED, 0, key)+report+profile+fields)
                _status(status_fd, _header(b"SA01", PUBLISHED, 0, key),
                        report, profile, fields, key.deadline, cancel)
                last = key
                continue
            # Explicit FINISH followed by request EOF (not merely EOF).
            _request_eof(request_fd, key.deadline, cancel)
            gate.verify_configuration()
            gate.close()
            child.stdin.close()
            admission.marker(child.stdout, b"DONE\n", native.remaining(key.deadline))
            admission.expect_eof(child.stdout, native.remaining(key.deadline))
            cancel.check()
            if admission.report_summary(root) != gate.report:
                raise ValueError("Final compiler report changed")
            for old, profile_record in records:
                if native.profile_record(root, old.generation, old.pair) != profile_record:
                    raise ValueError("Final run profile changed")
            gate.verify_configuration()
            # Evidence-chain digest is correlation only, not hardware trust
            # or a replacement for the independently matched RA01 receipts.
            _status(status_fd, _header(b"SA01", DONE, 0, key),
                    report, chain.digest(), ZERO, key.deadline, cancel)
            return
    finally:
        try:
            # Stop and join before closing the cancellation descriptor;
            # never close a descriptor while the monitor could use it.
            cancel.finish_monitor()
            if gate is not None:
                gate.cancel()
        finally:
            # Result/receipt ownership once transferred is never double-closed.
            # On failed open the dedicated supervisor MUST exit on error.
            if not transferred:
                for fd in (result_fd, receipt_fd):
                    os.close(fd)
            for handle, fd in ((native_in_file, native_in), (native_out_file, native_out)):
                if handle is not None:
                    handle.close()
                else:
                    # Before fdopen succeeded the original exact descriptor
                    # remains owned; dedicated process exits on failure.
                    os.close(fd)
            for fd in (request_fd, status_fd):
                os.close(fd)
            if not cancel.thread.is_alive():
                os.close(cancel_fd)
