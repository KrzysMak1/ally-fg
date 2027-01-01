"""Actual neutral pipes through the private Python control + RS01/RA01 seam."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import select
import struct
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
import supervisor_control as sc
import rife_verified_stream as r

REPORT = {"report_sha256":"a"*64,"counts":{"all":1,"NPU":1}}
PROFILE = {"name":"rife_1_1_mock.json","sha256":"b"*64}
MODEL = b"neutral-test-only"
TIME = 5_000_000_000


def key():
    return r.PairKey(1,1,7,8,641,361,100,105,time.monotonic_ns()+TIME)


def read(fd, n):
    limit = time.monotonic()+3
    data = bytearray()
    while len(data) < n:
        remaining = limit-time.monotonic()
        if remaining <= 0 or not select.select([fd],[],[],remaining)[0]:
            raise TimeoutError("fixture read")
        part = os.read(fd,min(n-len(data),65536))
        if not part:
            raise EOFError("fixture EOF")
        data.extend(part)
    return bytes(data)


def write(fd, data):
    limit = time.monotonic()+3
    view = memoryview(data)
    os.set_blocking(fd,False)
    while view:
        remaining = limit-time.monotonic()
        if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
            raise TimeoutError("fixture write")
        try:
            n = os.write(fd,view[:65536])
        except BlockingIOError:
            continue
        view = view[n:]


def eof(fd):
    if not select.select([fd],[],[],3)[0]:
        raise TimeoutError("fixture EOF")
    if os.read(fd,1):
        raise AssertionError("Unexpected trailing bytes")


class Fixture:
    def __init__(self, mode="normal"):
        self.mode = mode
        self.nin_r, self.nin_w = os.pipe()
        self.nout_r, self.nout_w = os.pipe()
        self.req_r, self.req_w = os.pipe()
        self.cancel_r, self.cancel_w = os.pipe()
        self.status_r, self.status_w = os.pipe()
        self.rs_r, self.rs_w = os.pipe()
        self.ra_r, self.ra_w = os.pipe()
        self.outer = set((self.req_w,self.cancel_w,self.status_r,self.rs_r,self.ra_r))
        self.native_error = None
        self.supervisor_error = None
        self.native_received = threading.Event()
        self.release = threading.Event()
        self.native_thread = threading.Thread(target=self.native,daemon=True)
        self.supervisor_thread = threading.Thread(target=self.supervisor,daemon=True)
        self.pair = None

    def close_outer(self, fd):
        if fd in self.outer:
            self.outer.remove(fd)
            os.close(fd)

    def start(self):
        self.native_thread.start()
        self.supervisor_thread.start()

    def native(self):
        try:
            write(self.nout_w,b"READY\n")
            self.assert_eq(struct.unpack("<Q",read(self.nin_r,8))[0],len(MODEL))
            self.assert_eq(read(self.nin_r,len(MODEL)),MODEL)
            write(self.nout_w,b"ADMITTED\n")
            self.assert_eq(read(self.nin_r,3),b"GO\n")
            token = r.stream.HEADER.unpack(read(self.nin_r,r.stream.HEADER.size))
            self.pair = token
            frame = read(self.nin_r,r.stream.INPUT_BYTES)
            self.assert_eq(frame,bytes(r.stream.INPUT_BYTES))
            self.native_received.set()
            if self.mode == "cancel":
                if not self.release.wait(3):
                    raise TimeoutError("fixture release")
                # Deliberately return a complete neutral candidate even after
                # cancellation; gate must discard it, not depend on EOF.
            fields = np.empty((5,r.H,r.W),dtype="<f4")
            fields[0]=1;fields[1]=-2;fields[2]=3;fields[3]=-4;fields[4]=.25
            write(self.nout_w,r.stream.HEADER.pack(b"RFR1",r.stream.OUTPUT_BYTES,*token[2:]))
            write(self.nout_w,fields.tobytes())
            self.assert_eq(read(self.nin_r,1),b"A")
            eof(self.nin_r)
            write(self.nout_w,b"DONE\n")
        except BaseException as e:
            self.native_error=e
        finally:
            os.close(self.nin_r);os.close(self.nout_w)

    @staticmethod
    def assert_eq(a,b):
        if a != b:
            raise AssertionError("fixture mismatch")

    def supervisor(self):
        try:
            sc.serve_inherited(Path("/neutral-cache"),Path("neutral-model"),30,1,
                time.monotonic_ns()+TIME,self.nin_w,self.nout_r,self.req_r,
                self.cancel_r,self.status_w,self.rs_w,self.ra_w,idle_timeout=3)
        except BaseException as e:
            self.supervisor_error=e

    def cleanup(self):
        self.release.set()
        for fd in (self.req_w,self.cancel_w,self.rs_r,self.ra_r,self.status_r):
            self.close_outer(fd)
        self.native_thread.join(4);self.supervisor_thread.join(4)
        if self.native_thread.is_alive() or self.supervisor_thread.is_alive():
            raise AssertionError("fixture thread failed to retire")


class TestControl(unittest.TestCase):
    def run_fixture(self, mode="normal"):
        fixture=Fixture(mode)
        for obj,name,value in ((sc.admission,"pinned_model",MODEL),
                               (sc.admission,"report_summary",REPORT),
                               (sc.native,"profile_record",PROFILE)):
            p=patch.object(obj,name,return_value=value);p.start();self.addCleanup(p.stop)
        self.addCleanup(fixture.cleanup)
        fixture.start()
        status=sc.STATUS.unpack(read(fixture.status_r,sc.STATUS.size))
        self.assertEqual(status[:6],(b"SA01",1,sc.ADMITTED,0,1,0))
        self.assertEqual(status[-3:],(bytes.fromhex(REPORT["report_sha256"]),bytes(32),bytes(32)))
        return fixture

    def send_pair(self, f, k):
        write(f.req_w,sc._header(b"SC01",sc.PAIR,r.stream.INPUT_BYTES,k))
        write(f.req_w,bytes(r.stream.INPUT_BYTES))

    def test_exact_native_roundtrip_rs_ra_and_terminal_done(self):
        f=self.run_fixture()
        k=key()
        self.send_pair(f,k)
        header=read(f.rs_r,r.HEADER.size)
        payload=read(f.rs_r,r.PAYLOAD_BYTES)
        receipt=read(f.ra_r,r.HEADER.size)
        verified=r.decode_with_receipt(header,payload,receipt,k,REPORT["report_sha256"],lambda x:x==k)
        self.assertEqual(verified.key,k)
        self.assertEqual(verified.field_sha256,hashlib.sha256(payload).hexdigest())
        self.assertEqual(f.pair,(b"RFS1",r.stream.INPUT_BYTES,1,1,7,8,k.deadline))
        status=read(f.status_r,sc.STATUS.size)
        self.assertEqual(sc.STATUS.unpack(status)[:4],(b"SA01",1,sc.PUBLISHED,0))
        self.assertEqual(sc.STATUS.unpack(status)[-1],bytes.fromhex(verified.field_sha256))
        fin=replace(k,deadline=time.monotonic_ns()+TIME)
        write(f.req_w,sc._header(b"SC01",sc.FINISH,0,fin))
        f.close_outer(f.req_w)
        done=sc.STATUS.unpack(read(f.status_r,sc.STATUS.size))
        self.assertEqual(done[:4],(b"SA01",1,sc.DONE,0))
        self.assertEqual(done[-3:],(bytes.fromhex(REPORT["report_sha256"]),
                                    hashlib.sha256(status).digest(),bytes(32)))
        eof(f.status_r);eof(f.rs_r);eof(f.ra_r)
        f.native_thread.join(2);f.supervisor_thread.join(2)
        self.assertIsNone(f.native_error);self.assertIsNone(f.supervisor_error)

    def test_cancel_during_real_native_wire_no_receipt(self):
        f=self.run_fixture("cancel");k=key()
        self.send_pair(f,k)
        self.assertTrue(f.native_received.wait(2))
        canceled=threading.Event()
        real_cancel=r.PrivateResultStream.cancel
        def observed_cancel(gate):
            real_cancel(gate)
            canceled.set()
        with patch.object(r.PrivateResultStream,"cancel",observed_cancel):
            write(f.cancel_w,sc.CANCEL.pack(b"CX01",1,0,1,1))
            self.assertTrue(canceled.wait(2))
            # Outer owner would retire both groups; fixture instead returns
            # complete valid neutral fields to prove the canceled gate refuses.
            f.release.set()
            eof(f.rs_r);eof(f.ra_r);eof(f.status_r)
            f.supervisor_thread.join(2)
        self.assertIsInstance(f.supervisor_error,RuntimeError)

    def test_malformed_header_before_payload_and_alias_refusal(self):
        f=self.run_fixture()
        k=key()
        write(f.req_w,sc._header(b"SC01",sc.PAIR,42,k))
        eof(f.rs_r);eof(f.ra_r);eof(f.status_r)
        f.supervisor_thread.join(2)
        self.assertIsInstance(f.supervisor_error,ValueError)
        self.assertFalse(f.native_received.is_set())
        pipes=[os.pipe() for _ in range(7)]
        try:
            fd=(pipes[0][1],pipes[1][0],pipes[2][0],pipes[3][0],pipes[4][1],pipes[5][1],pipes[5][1])
            before=[os.get_inheritable(x) for x in fd]
            with self.assertRaises(ValueError): sc._validate_fds(fd)
            self.assertEqual([os.get_inheritable(x) for x in fd],before)
        finally:
            for a,b in pipes: os.close(a);os.close(b)


    def test_pending_cancel_before_receipt_with_monitor_descheduled(self):
        # Hold the cancellation monitor deliberately. A complete RS01 may
        # be staged, but cancel bytes already readable at the commit point
        # must prevent RA01 even if the monitor has not called gate.cancel.
        entered=threading.Event()
        proceed=threading.Event()
        in_commit=threading.Event()
        original=r.PrivateResultStream._commit_receipt
        def delayed_commit(gate,key,header,profile):
            in_commit.set()
            return original(gate,key,header,profile)
        def report_at_commit(_root):
            # This exact call is after _commit_receipt's initial _live
            # and writable wait; only the final in-lock probe can catch it.
            if in_commit.is_set():
                entered.set()
                if not proceed.wait(3):
                    raise TimeoutError("fixture commit barrier")
            return REPORT
        def delayed_monitor(cancel):
            cancel.stop.wait(3)
        with patch.object(sc._Cancellation,"_monitor",delayed_monitor), \
                patch.object(r.PrivateResultStream,"_commit_receipt",delayed_commit):
            f=self.run_fixture()
            sc.admission.report_summary.side_effect=report_at_commit
            k=key()
            self.send_pair(f,k)
            read(f.rs_r,r.HEADER.size)
            read(f.rs_r,r.PAYLOAD_BYTES)
            self.assertTrue(entered.wait(2))
            write(f.cancel_w,sc.CANCEL.pack(b"CX01",1,0,1,1))
            proceed.set()
            eof(f.ra_r)
            eof(f.status_r)
            f.supervisor_thread.join(2)
            self.assertIsInstance(f.supervisor_error,RuntimeError)

    def test_control_eof_is_not_finish_and_cancel_eof_is_terminal(self):
        for fd_name in ("req_w","cancel_w"):
            with self.subTest(fd=fd_name):
                f=self.run_fixture()
                f.close_outer(getattr(f,fd_name))
                eof(f.rs_r);eof(f.ra_r);eof(f.status_r)
                f.supervisor_thread.join(2)
                self.assertIsNotNone(f.supervisor_error)
                self.assertFalse(f.native_received.is_set())
                f.cleanup()

    def test_finish_wrong_identity_or_changed_final_evidence_never_done(self):
        for wrong in ("identity","report","profile","trailing"):
            with self.subTest(wrong=wrong):
                f=self.run_fixture()
                k=key();self.send_pair(f,k)
                header=read(f.rs_r,r.HEADER.size)
                payload=read(f.rs_r,r.PAYLOAD_BYTES)
                receipt=read(f.ra_r,r.HEADER.size)
                r.decode_with_receipt(header,payload,receipt,k,REPORT["report_sha256"],lambda x:x==k)
                read(f.status_r,sc.STATUS.size)
                fin=replace(k,deadline=time.monotonic_ns()+TIME)
                if wrong=="identity": fin=replace(fin,pair=2)
                if wrong=="report": sc.admission.report_summary.return_value=dict(REPORT,report_sha256="c"*64)
                if wrong=="profile": sc.native.profile_record.return_value=dict(PROFILE,sha256="c"*64)
                try:
                    write(f.req_w,sc._header(b"SC01",sc.FINISH,0,fin))
                    if wrong=="trailing": write(f.req_w,b"x")
                except BrokenPipeError:
                    self.assertEqual(wrong,"identity")
                f.close_outer(f.req_w)
                eof(f.status_r);eof(f.rs_r);eof(f.ra_r)
                f.supervisor_thread.join(2)
                self.assertIsNotNone(f.supervisor_error)
                f.cleanup()

    def test_nonfinite_or_expired_control_input_never_reaches_native(self):
        for wrong in ("nan","expired"):
            with self.subTest(wrong=wrong):
                f=self.run_fixture()
                k=key()
                if wrong=="expired":
                    k=replace(k,deadline=time.monotonic_ns()-1)
                write(f.req_w,sc._header(b"SC01",sc.PAIR,r.stream.INPUT_BYTES,k))
                if wrong=="nan":
                    write(f.req_w,struct.pack("<f",float("nan"))+bytes(r.stream.INPUT_BYTES-4))
                eof(f.rs_r);eof(f.ra_r);eof(f.status_r)
                f.supervisor_thread.join(2)
                self.assertIsNotNone(f.supervisor_error)
                self.assertFalse(f.native_received.is_set())
                f.cleanup()


class InputValidationOnly(unittest.TestCase):
    def test_arrays_validate_without_serialization(self):
        valid=np.zeros(2*sc.FRAME_BYTES//4,dtype="<f4")
        valid[-1]=1.0
        with patch.object(sc.native,"input_bytes",side_effect=AssertionError("unexpected serialization")):
            a,b=sc._arrays(valid.tobytes())
            self.assertFalse(a.flags.writeable)
            self.assertFalse(b.flags.writeable)
            self.assertEqual(float(b.reshape(-1)[-1]),1.0)
            for bad in (np.nan,np.inf,-0.01,1.01):
                valid[-1]=bad
                with self.assertRaises(ValueError):sc._arrays(valid.tobytes())

if __name__=="__main__":
    unittest.main()
