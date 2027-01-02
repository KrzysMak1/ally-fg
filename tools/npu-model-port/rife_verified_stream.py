"""Private typed RIFE per-run result seam; no production launcher or capture."""
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import select
import stat
import struct
import threading
import time

import native_rife_stream as stream
import native_rife_admit as admission

H, W = stream.H, stream.W
FLOW_BYTES = 4*H*W*4
MASK_BYTES = H*W*4
PAYLOAD_BYTES = FLOW_BYTES+MASK_BYTES
# RS01, version, flags, payload bytes; epoch/source identity; native geometry;
# original and floor-midpoint PTS; exact absolute deadline; four SHA digests.
HEADER = struct.Struct("<4sHHIQQQQIIQQQQ32s32s32s32s")
PIN = bytes.fromhex(admission.PINNED)
U64 = 2**64
_OPEN_TOKEN = object()


@dataclass(frozen=True)
class PairKey:
    generation: int
    pair: int
    first: int
    second: int
    width: int
    height: int
    a_pts: int
    b_pts: int
    deadline: int

    @property
    def midpoint(self):
        return self.a_pts+(self.b_pts-self.a_pts)//2

    def validate(self):
        ids=(self.generation,self.pair,self.first,self.second)
        if (any(type(x) is not int or not 0<x<U64 for x in ids)
                or self.second<=self.first
                or type(self.width) is not int or not 2<=self.width<=1920
                or type(self.height) is not int or not 2<=self.height<=1080
                or type(self.a_pts) is not int or type(self.b_pts) is not int
                or not 0<=self.a_pts<self.b_pts<U64-1
                or not 2<=self.b_pts-self.a_pts<=250_000_000
                or type(self.deadline) is not int or not 0<self.deadline<U64
                or stream.remaining(self.deadline)>30):
            raise ValueError("Invalid retained pair identity or deadline")


def digest(value):
    if (type(value) is not str or len(value)!=64
            or any(c not in "0123456789abcdef" for c in value)):
        raise ValueError("Invalid evidence digest")
    raw=bytes.fromhex(value)
    if not any(raw):
        raise ValueError("Empty evidence digest")
    return raw


def _pack_candidate(candidate):
    # Input is the native NCHW result from run_pair_until, not an external
    # inference source. Preserve actual backward flow and sigmoid mask.
    import numpy as np
    if type(candidate) is not bytes:
        raise ValueError("Immutable native candidate bytes required")
    stream.validate_candidate(candidate)
    raw=np.frombuffer(candidate,"<f4")
    flow=raw[:4*H*W].reshape(4,H,W).transpose(1,2,0).copy(order="C").tobytes()
    mask=candidate[4*H*W*4:]
    return flow+mask


def _encode(key,candidate,report,profile):
    key.validate()
    payload=_pack_candidate(candidate)
    report_sha=digest(report["report_sha256"])
    profile_sha=digest(profile["sha256"])
    field_sha=hashlib.sha256(payload).digest()
    header=HEADER.pack(b"RS01",1,0,PAYLOAD_BYTES,key.generation,key.pair,
                       key.first,key.second,key.width,key.height,key.a_pts,key.b_pts,
                       key.midpoint,key.deadline,PIN,report_sha,profile_sha,field_sha)
    return header,payload


@dataclass(frozen=True)
class VerifiedRecord:
    key: PairKey
    report_sha256: str
    profile_sha256: str
    field_sha256: str
    flow: bytes
    mask: bytes


def _decode_record(header,payload,expected,expected_report,expected_profile,expected_field,is_current):
    """Reference receiver: only complete records for the exact retained pair.

    Digests are integrity/correlation evidence from trusted local supervisor,
    not physical attestation. Caller must independently check current epoch
    and cancellation immediately before using the result.
    """
    import numpy as np
    # Validate exactly the immutable snapshot that is returned. A mutable
    # bytearray/memoryview could otherwise change after digest validation.
    if type(header) is not bytes or type(payload) is not bytes:
        raise ValueError("RS01 immutable bytes snapshot required")
    if not callable(is_current) or not is_current(expected):
        raise ValueError("Canceled or stale retained pair")
    expected.validate()
    if len(header)!=HEADER.size or len(payload)!=PAYLOAD_BYTES:
        raise ValueError("Incomplete RS01 record")
    (magic,version,flags,length,generation,pair,first,second,w,h,a_pts,b_pts,midpoint,
     deadline,model_sha,report_sha,profile_sha,field_sha)=HEADER.unpack(header)
    received=PairKey(generation,pair,first,second,w,h,a_pts,b_pts,deadline)
    if ((magic,version,flags,length)!=(b"RS01",1,0,PAYLOAD_BYTES)
            or received!=expected or midpoint!=expected.midpoint
            or model_sha!=PIN or report_sha!=digest(expected_report)
            or profile_sha!=digest(expected_profile) or field_sha!=digest(expected_field)
            or field_sha!=hashlib.sha256(payload).digest()):
        raise ValueError("RS01 identity or evidence mismatch")
    flow=payload[:FLOW_BYTES]
    mask=payload[FLOW_BYTES:]
    lanes=np.frombuffer(flow,"<f4").reshape(H,W,4)
    weights=np.frombuffer(mask,"<f4")
    if (not np.isfinite(lanes).all() or not np.isfinite(weights).all()
            or (np.abs(lanes)>[383,255,383,255]).any()
            or weights.min()<0 or weights.max()>1):
        raise ValueError("Invalid packed fields")
    expected.validate()
    if not is_current(expected):
        raise ValueError("Canceled or stale retained pair")
    return VerifiedRecord(expected,report_sha.hex(),profile_sha.hex(),field_sha.hex(),
                          flow,mask)


def decode_with_receipt(header,payload,receipt,expected,expected_report,is_current):
    """Reference actual RA01 gate; complete tentative RS01 is not accepted."""
    if type(header) is not bytes or type(receipt) is not bytes:
        raise ValueError("Immutable RS01 and RA01 snapshots required")
    if len(header)!=HEADER.size or len(receipt)!=HEADER.size:
        raise ValueError("Missing or incomplete RA01 receipt")
    if (receipt[:4]!=b"RA01" or receipt[4:8]!=header[4:8]
            or receipt[8:12]!=bytes(4) or receipt[12:]!=header[12:]):
        raise ValueError("RA01 receipt identity or digests mismatch")
    values=HEADER.unpack(receipt)
    return _decode_record(header,payload,expected,expected_report,
                         values[-2].hex(),values[-1].hex(),is_current)


def _writer_identity(fd,child):
    # Caller transfers an already-inherited anonymous write-only descriptor.
    # Refuse stdout/stderr/stdin aliases even if duplicated to fd >= 3.
    if type(fd) is not int or fd<3:
        raise ValueError("Private result descriptor required")
    info=os.fstat(fd)
    if (not stat.S_ISFIFO(info.st_mode)
            or not os.readlink(f"/proc/self/fd/{fd}").startswith("pipe:[")
            or fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE!=os.O_WRONLY):
        raise ValueError("Anonymous write-only result pipe required")
    for standard in (0,1,2):
        try:
            other=os.fstat(standard)
        except OSError:
            continue
        if (info.st_dev,info.st_ino)==(other.st_dev,other.st_ino):
            raise ValueError("Standard stream aliases forbidden")
    # Do not let a result pipe alias either native control pipe, even via
    # a duplicate descriptor or the opposite end of the same anonymous pipe.
    # Check before changing flags or transferring ownership of the supplied fd.
    for native_pipe in (child.stdin,child.stdout):
        try:
            native=os.fstat(native_pipe.fileno())
        except (AttributeError,TypeError,ValueError,OSError) as exc:
            raise ValueError("Valid native child control pipes required") from exc
        if not stat.S_ISFIFO(native.st_mode):
            raise ValueError("Native child control pipe required")
        if (info.st_dev,info.st_ino)==(native.st_dev,native.st_ino):
            raise ValueError("Native control pipe alias forbidden")
    return info.st_dev,info.st_ino


def private_writer(fd,child):
    _writer_identity(fd,child)
    os.set_inheritable(fd,False)
    os.set_blocking(fd,False)
    return fd


def private_writers(result_fd,receipt_fd,child):
    # All alias/type/atomicity checks precede any descriptor mutation.
    if _writer_identity(result_fd,child)==_writer_identity(receipt_fd,child):
        raise ValueError("Result and receipt pipe aliases forbidden")
    if os.fpathconf(receipt_fd,"PC_PIPE_BUF")<HEADER.size:
        raise ValueError("Receipt must fit an atomic pipe write")
    saved=[(fd,os.get_inheritable(fd),os.get_blocking(fd))
           for fd in (result_fd,receipt_fd)]
    try:
        for fd,_,_ in saved:
            os.set_inheritable(fd,False)
            os.set_blocking(fd,False)
    except BaseException:
        for fd,inherit,blocking in saved:
            try:
                os.set_inheritable(fd,inherit)
                os.set_blocking(fd,blocking)
            except OSError:
                pass
        raise
    return result_fd,receipt_fd


class PrivateResultStream:
    """One trusted admitted session, one outstanding pair, no result queue.

    This owns the result and receipt fds, but caller owns the native process group.
    Cancellation poisons the seam; caller must terminate that group exactly
    once using admission.terminate_owned_group, not independently poll/wait.
    """
    def __init__(self,token,child,root,report,generation,fd,receipt_fd,cancel_pending=None,verify_profile=None):
        # Internal factory only; no accidental direct unadmitted construction.
        if token is not _OPEN_TOKEN:
            raise ValueError("Use admitted private stream factory")
        self.child=child
        self.root=root
        self.report=dict(report_sha256=report["report_sha256"],counts=dict(report["counts"]))
        self.generation=generation
        self.fd=fd
        self.receipt_fd=receipt_fd
        # Optional trusted private transport readiness probe. It can only
        # reject a publication, not authorize one. It must not acquire any
        # cancellation/gate lock or call gate.cancel: invoked with gate.lock.
        self.cancel_pending=cancel_pending
        self._verify_profile=verify_profile
        self.lock=threading.Lock()
        self.active=None
        self.poisoned=False
        self.last_pair=0
        self.last_second=0
        self.last_b_pts=None
        self.geometry=None
        self.count=0

    @classmethod
    def open(cls,child,root,model,compile_timeout,generation,fd,receipt_fd,*,cancel_pending=None,admission_check=None,level=None):
        if type(generation) is not int or not 0<generation<U64:
            raise ValueError("Invalid source generation")
        if type(compile_timeout) is not int or not 1<=compile_timeout<=3600:
            raise ValueError("Invalid compile timeout")
        if cancel_pending is not None and not callable(cancel_pending):
            raise ValueError("Invalid private cancellation probe")
        if admission_check is not None and not callable(admission_check):
            raise ValueError("Invalid private admission check")
        if level is not None: admission.vaiml_bytes(level)
        fd,receipt_fd=private_writers(fd,receipt_fd,child)
        try:
            verify=admission.profile_guard(child,root,level) if level is not None else None
            if verify is not None:
                def check():
                    verify()
                    if admission_check is not None: admission_check()
                    verify()
                report=stream.open_admitted(child,root,model,compile_timeout,admission_check=check)
            elif admission_check is None:
                report=stream.open_admitted(child,root,model,compile_timeout)
            else:
                report=stream.open_admitted(child,root,model,compile_timeout,admission_check=admission_check)
            digest(report["report_sha256"])
            return cls(_OPEN_TOKEN,child,root,report,generation,fd,receipt_fd,cancel_pending,verify)
        except BaseException:
            try:
                os.close(fd)
            finally:
                os.close(receipt_fd)
            raise

    def verify_configuration(self):
        if self._verify_profile is not None: self._verify_profile()

    def _live(self,key):
        with self.lock:
            if (self.poisoned or self.active!=key or self.fd is None or self.receipt_fd is None
                    or (self.cancel_pending is not None and self.cancel_pending())):
                raise RuntimeError("Canceled or stale pair")
        key.validate()

    def _close_locked(self):
        result,receipt=self.fd,self.receipt_fd
        self.fd=self.receipt_fd=None
        try:
            if result is not None:
                os.close(result)
        finally:
            if receipt is not None:
                os.close(receipt)

    def cancel(self):
        # No close concurrent with a writer: numeric fd could be reused.
        # Mark canceled now; active publisher closes on unwind.
        with self.lock:
            self.poisoned=True
            if self.active is None:
                self._close_locked()

    def _write(self,key,parts):
        # Bounded nonblocking writes, cancellation observed at least every
        # poll/iteration. Receiver discards any partial record on EOF.
        for data in parts:
            view=memoryview(data)
            while view:
                self._live(key)
                wait=min(0.05,stream.remaining(key.deadline))
                if not select.select([],[self.fd],[],wait)[1]:
                    continue
                try:
                    written=os.write(self.fd,view[:65536])
                except BlockingIOError:
                    continue
                if written<=0:
                    raise OSError("Private result short write")
                view=view[written:]
        self._live(key)

    def _commit_receipt(self,key,header,profile):
        # No public receipt mint: called only inside publish after the full
        # tentative RS01 write and validated profile/report.
        receipt=b"RA01"+header[4:8]+bytes(4)+header[12:]
        if len(receipt)!=HEADER.size:
            raise ValueError("Invalid internal receipt")
        while True:
            self._live(key)
            wait=min(0.05,stream.remaining(key.deadline))
            if not select.select([],[self.receipt_fd],[],wait)[1]:
                continue
            # Recheck after a potentially delayed writable notification.
            if (stream.profile_record(self.root,key.generation,key.pair)!=profile
                    or admission.report_summary(self.root)!=self.report):
                raise ValueError("Evidence changed before receipt commit")
            self.verify_configuration()
            with self.lock:
                if self.poisoned or self.active!=key or self.receipt_fd is None:
                    raise RuntimeError("Canceled private receipt")
                key.validate()
                # Monitor scheduling alone is insufficient: reject a readable
                # cancellation pipe immediately at the receipt commit boundary.
                # This cannot make independent pipe operations atomic; the
                # controller must still invalidate its own current token.
                if self.cancel_pending is not None and self.cancel_pending():
                    raise RuntimeError("Pending private cancellation")
                try:
                    written=os.write(self.receipt_fd,receipt)
                except BlockingIOError:
                    continue
                # A nonblocking pipe write <= PIPE_BUF is atomic on Linux.
                # Any impossible short write still poisons the channel.
                if written!=len(receipt):
                    raise OSError("Private receipt short write")
                # The atomic write is the commit point. Cancellation cannot
                # race this lock; later cancellation invalidates consumption.
                self.last_pair=key.pair
                self.last_second=key.second
                self.last_b_pts=key.b_pts
                self.geometry=(key.width,key.height)
                self.count+=1
                self.active=None
                return

    def publish(self,key,a,b):
        try:
            key.validate()
        except TimeoutError:
            self.cancel()
            raise
        with self.lock:
            if (self.poisoned or self.fd is None or self.receipt_fd is None or self.active is not None
                    or self.count>=stream.MAX_PAIRS or key.generation!=self.generation
                    or key.pair<=self.last_pair or key.first<self.last_second
                    or (self.geometry is not None and (key.width,key.height)!=self.geometry)
                    or (self.last_b_pts is not None and
                        ((key.first==self.last_second and key.a_pts!=self.last_b_pts)
                         or (key.first>self.last_second and key.a_pts<=self.last_b_pts)))):
                raise ValueError("Busy, invalid or stale retained pair")
            self.active=key
        try:
            kwargs={} if self._verify_profile is None else {"verify":self.verify_configuration}
            candidate,profile=stream.run_pair_until(
                self.child,self.root,self.report,key.generation,key.pair,
                key.first,key.second,a,b,key.deadline,**kwargs)
            self._live(key)
            header,payload=_encode(key,candidate,self.report,profile)
            del candidate
            receipt=dict(pair=key.pair,profile=dict(profile),report_sha256=self.report["report_sha256"],
                         field_sha256=HEADER.unpack(header)[-1].hex(),
                         hardware_verified=False,streaming_qualified=False)
            if (stream.profile_record(self.root,key.generation,key.pair)!=profile
                    or admission.report_summary(self.root)!=self.report):
                raise ValueError("Evidence changed before private result write")
            self.verify_configuration()
            self._write(key,(header,payload))
            if (stream.profile_record(self.root,key.generation,key.pair)!=profile
                    or admission.report_summary(self.root)!=self.report):
                raise ValueError("Evidence changed during private result write")
            self.verify_configuration()
            self._commit_receipt(key,header,profile)
            return receipt
        except BaseException:
            with self.lock:
                self.poisoned=True
                self.active=None
                self._close_locked()
            raise

    def close(self):
        # Caller closes child input only after idle successful completion,
        # observes DONE/EOF, waitid and terminates group/rechecks evidence.
        with self.lock:
            if self.active is not None:
                raise RuntimeError("Close only after active pair completes; cancel instead")
            self.poisoned=True
            self._close_locked()
