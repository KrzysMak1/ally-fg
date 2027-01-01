"""Neutral RS01 private result/receiver tests; never call a vendor runtime."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
import rife_verified_stream as r


REPORT={"report_sha256":"a"*64,"counts":{"all":1,"NPU":1}}
PROFILE={"name":"rife_1_1_mock.json","sha256":"b"*64}


def key():
    return r.PairKey(1,1,7,8,641,361,100,105,time.monotonic_ns()+5_000_000_000)


def candidate():
    a=np.empty((5,r.H,r.W),dtype="<f4")
    a[0]=1; a[1]=-2; a[2]=3; a[3]=-4; a[4]=0.25
    return a.tobytes()


def decode(header,payload,k,**kwargs):
    opts=dict(expected_report=REPORT["report_sha256"],expected_profile=PROFILE["sha256"],
              expected_field=hashlib.sha256(payload).hexdigest(),is_current=lambda x:x==k)
    opts.update(kwargs)
    return r._decode_record(header,payload,k,**opts)


class TestRS01(unittest.TestCase):
    def child_pipes(self):
        stdin_read,stdin_write=os.pipe()
        stdout_read,stdout_write=os.pipe()
        for fd in (stdin_read,stdin_write,stdout_read,stdout_write):
            self.addCleanup(os.close,fd)
        child=Mock()
        child.stdin.fileno.return_value=stdin_write
        child.stdout.fileno.return_value=stdout_read
        return child,stdin_write,stdout_write

    def test_exact_packed_fields_and_midpoint(self):
        k=key()
        header,payload=r._encode(k,candidate(),REPORT,PROFILE)
        self.assertEqual(len(header),212)
        self.assertEqual(len(payload),r.PAYLOAD_BYTES)
        result=decode(header,payload,k)
        self.assertEqual(result.key.midpoint,102)
        flow=np.frombuffer(result.flow,"<f4").reshape(r.H,r.W,4)
        np.testing.assert_array_equal(flow[0,0],[1,-2,3,-4])
        np.testing.assert_array_equal(flow[-1,-1],[1,-2,3,-4])
        self.assertTrue(np.all(np.frombuffer(result.mask,"<f4")==0.25))

    def test_identity_deadline_digests_and_cancellation(self):
        k=key(); header,payload=r._encode(k,candidate(),REPORT,PROFILE)
        attempts=[dict(expected_report="c"*64),dict(expected_profile="d"*64),
                  dict(expected_field="e"*64),dict(is_current=lambda _:False)]
        for opts in attempts:
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                decode(header,payload,k,**opts)
        for bad in (replace(k,pair=2),replace(k,generation=2),replace(k,first=6),
                    replace(k,deadline=k.deadline+1),replace(k,width=640),replace(k,b_pts=106)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                decode(header,payload,bad)
        with self.assertRaises((ValueError,TimeoutError)):
            decode(header,payload,replace(k,deadline=time.monotonic_ns()-1))
        with self.assertRaises(ValueError):
            decode(header,payload[:-1],k)
        changed=bytearray(payload);changed[0]^=1
        with self.assertRaises(ValueError):
            decode(header,bytes(changed),k,expected_field=hashlib.sha256(payload).hexdigest())

    def test_finite_field_rejection_even_with_matching_hash(self):
        k=key(); header,payload=r._encode(k,candidate(),REPORT,PROFILE)
        bad=np.frombuffer(payload,"<f4").copy()
        bad[1]=float("nan")
        payload=bad.tobytes()
        values=list(r.HEADER.unpack(header))
        values[-1]=hashlib.sha256(payload).digest()
        with self.assertRaises(ValueError):
            decode(r.HEADER.pack(*values),payload,k)

    def test_actual_native_request_absolute_deadline(self):
        child=Mock()
        now=100; deadline=1_000_000_100
        x=np.zeros((1,3,r.H,r.W),dtype=np.float32)
        reply=r.stream.HEADER.pack(b"RFR1",r.stream.OUTPUT_BYTES,1,1,7,8,deadline)
        with patch.object(r.stream.time,"monotonic_ns",return_value=now), \
             patch.object(r.stream,"write_until") as write, \
             patch.object(r.stream,"read_until",side_effect=[reply,candidate()]), \
             patch.object(r.stream,"profile_record",return_value=PROFILE), \
             patch.object(r.stream.admission,"report_summary",return_value=REPORT):
            result,profile=r.stream.run_pair_until(child,Path("/neutral/cache"),REPORT,1,1,7,8,x,x,deadline)
        self.assertEqual(result,candidate())
        self.assertEqual(profile,PROFILE)
        self.assertEqual(r.stream.HEADER.unpack(write.call_args_list[0].args[1]),
                         (b"RFS1",r.stream.INPUT_BYTES,1,1,7,8,deadline))
        self.assertEqual(write.call_args_list[-1].args[1],b"A")

    def test_immutable_snapshot_rejects_mutable_alias(self):
        k=key()
        header,payload=r._encode(k,candidate(),REPORT,PROFILE)
        mutable=bytearray(payload)
        # RED control: a view-derived slice aliases the caller's mutable
        # storage after a successful digest check.
        aliased=memoryview(mutable)[:r.FLOW_BYTES]
        original=hashlib.sha256(aliased).digest()
        mutable[0]^=1
        self.assertNotEqual(hashlib.sha256(aliased).digest(),original)
        mutable[0]^=1
        for bad_header,bad_payload in [(bytearray(header),payload),(memoryview(header),payload),
                                       (header,mutable),(header,memoryview(mutable))]:
            with self.subTest(header_type=type(bad_header),payload_type=type(bad_payload)),self.assertRaises(ValueError):
                decode(bad_header,bad_payload,k)
        # GREEN: reference receiver verifies and returns immutable bytes,
        # not aliases to the caller's backing buffer.
        snapshot=bytes(mutable)
        result=decode(bytes(header),snapshot,k)
        mutable[0]^=1
        self.assertIs(type(result.flow),bytes)
        self.assertIs(type(result.mask),bytes)
        self.assertEqual(result.flow,snapshot[:r.FLOW_BYTES])
        self.assertEqual(result.mask,snapshot[r.FLOW_BYTES:])
        with self.assertRaises(ValueError):
            r._pack_candidate(memoryview(bytearray(candidate())))

    def test_native_control_pipe_alias_rejection_preserves_ownership(self):
        child,stdin_write,stdout_write=self.child_pipes()
        for original in (stdin_write,stdout_write):
            duplicate=os.dup(original)
            try:
                for fd in (original,duplicate):
                    with self.subTest(fd=fd):
                        os.set_inheritable(fd,True)
                        before=os.fstat(fd)
                        blocking=os.get_blocking(fd)
                        # RED control: both are anonymous write-only pipes
                        # and pass the previous standard-stream-only gate.
                        self.assertTrue(os.readlink(f"/proc/self/fd/{fd}").startswith("pipe:["))
                        self.assertEqual(os.fstat(original).st_ino,before.st_ino)
                        with self.assertRaises(ValueError):
                            r.private_writer(fd,child)
                        self.assertEqual(os.fstat(fd).st_ino,before.st_ino)
                        self.assertTrue(os.get_inheritable(fd))
                        self.assertEqual(os.get_blocking(fd),blocking)
            finally:
                os.close(duplicate)
                os.set_inheritable(original,False)

    def test_private_pipe_rejects_standard_alias(self):
        fd=os.dup(1)
        try:
            with self.assertRaises(ValueError):
                r.private_writer(fd,self.child_pipes()[0])
        finally:
            os.close(fd)

    def test_actual_private_pipe_and_exact_deadline(self):
        rd,wr=os.pipe()
        ctl_rd,ctl_wr=os.pipe()
        k=key()
        child,_,_=self.child_pipes()
        got=bytearray()
        gate=None
        def reader():
            while True:
                data=os.read(rd,65536)
                if not data:
                    return
                got.extend(data)
        worker=threading.Thread(target=reader,daemon=True)
        worker.start()
        try:
            with patch.object(r.stream,"open_admitted",return_value=REPORT), \
                 patch.object(r.stream,"run_pair_until",return_value=(candidate(),PROFILE)) as call, \
                 patch.object(r.stream,"profile_record",return_value=PROFILE), \
                 patch.object(r.admission,"report_summary",return_value=REPORT):
                gate=r.PrivateResultStream.open(child,Path("/neutral/cache"),Path("mock"),30,1,wr,ctl_wr)
                receipt=gate.publish(k,None,None)
                self.assertEqual(call.call_args.args[-1],k.deadline)
                with self.assertRaises(ValueError):
                    gate.publish(k,None,None)
                gate.close()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(got),r.HEADER.size+r.PAYLOAD_BYTES)
            control=os.read(ctl_rd,r.HEADER.size+1)
            self.assertEqual(len(control),r.HEADER.size)
            self.assertEqual(os.read(ctl_rd,1),b"")
            header=bytes(got[:r.HEADER.size])
            payload=bytes(got[r.HEADER.size:])
            record=r.decode_with_receipt(header,payload,control,k,receipt["report_sha256"],lambda x:x==k)
            self.assertEqual(record.key,k)
            self.assertEqual(record.profile_sha256,receipt["profile"]["sha256"])
            self.assertEqual(record.field_sha256,receipt["field_sha256"])
            self.assertFalse(receipt["hardware_verified"])
            self.assertFalse(receipt["streaming_qualified"])
            for bad in (b"",control[:-1],b"RS01"+control[4:],
                        control[:8]+bytes([1,0,0,0])+control[12:],
                        control[:-1]+bytes([control[-1]^1])):
                with self.assertRaises(ValueError):
                    r.decode_with_receipt(header,payload,bad,k,receipt["report_sha256"],lambda x:True)
            with self.assertRaises(ValueError):
                r.decode_with_receipt(header,payload,control,k,receipt["report_sha256"],lambda x:False)
        finally:
            if gate is not None:
                gate.cancel()
            else:
                os.close(wr);os.close(ctl_wr)
            worker.join(timeout=3)
            os.close(rd);os.close(ctl_rd)

    def test_cancel_during_inference_and_failed_evidence_no_bytes(self):
        for canceled in (True,False):
            rd,wr=os.pipe()
            ctl_rd,ctl_wr=os.pipe()
            gate=None
            try:
                with patch.object(r.stream,"open_admitted",return_value=REPORT):
                    gate=r.PrivateResultStream.open(self.child_pipes()[0],Path("/neutral/cache"),Path("mock"),30,1,wr,ctl_wr)
                def proposal(*args):
                    if canceled:
                        gate.cancel()
                        return candidate(),PROFILE
                    raise ValueError("Mixed profile")
                with patch.object(r.stream,"run_pair_until",side_effect=proposal):
                    with self.assertRaises((RuntimeError,ValueError)):
                        gate.publish(key(),None,None)
                self.assertEqual(os.read(rd,1),b"")
                self.assertEqual(os.read(ctl_rd,1),b"")
                self.assertTrue(gate.poisoned)
                self.assertIsNone(gate.fd)
                self.assertIsNone(gate.receipt_fd)
                with self.assertRaises(ValueError):
                    gate.publish(key(),None,None)
            finally:
                if gate is not None:
                    gate.cancel()
                else:
                    os.close(wr);os.close(ctl_wr)
                os.close(rd);os.close(ctl_rd)

    def test_changed_evidence_before_write_no_result(self):
        rd,wr=os.pipe()
        ctl_rd,ctl_wr=os.pipe()
        gate=None
        try:
            with patch.object(r.stream,"open_admitted",return_value=REPORT):
                gate=r.PrivateResultStream.open(self.child_pipes()[0],Path("/neutral/cache"),Path("mock"),30,1,wr,ctl_wr)
            with patch.object(r.stream,"run_pair_until",return_value=(candidate(),PROFILE)), \
                 patch.object(r.stream,"profile_record",return_value={"name":"changed","sha256":"c"*64}), \
                 patch.object(r.admission,"report_summary",return_value=REPORT):
                with self.assertRaises(ValueError):
                    gate.publish(key(),None,None)
            self.assertEqual(os.read(rd,1),b"")
            self.assertEqual(os.read(ctl_rd,1),b"")
            self.assertTrue(gate.poisoned)
        finally:
            if gate is not None:
                gate.cancel()
            else:
                os.close(wr);os.close(ctl_wr)
            os.close(rd);os.close(ctl_rd)

    def test_partial_write_poison_and_incomplete_receiver(self):
        rd,wr=os.pipe()
        ctl_rd,ctl_wr=os.pipe()
        gate=None
        k=key()
        try:
            with patch.object(r.stream,"open_admitted",return_value=REPORT):
                gate=r.PrivateResultStream.open(self.child_pipes()[0],Path("/neutral/cache"),Path("mock"),30,1,wr,ctl_wr)
            def partial(key,parts):
                os.write(gate.fd,parts[0][:20])
                raise TimeoutError("Mock write deadline")
            with patch.object(r.stream,"run_pair_until",return_value=(candidate(),PROFILE)), \
                 patch.object(gate,"_write",side_effect=partial), \
                 patch.object(r.stream,"profile_record",return_value=PROFILE), \
                 patch.object(r.admission,"report_summary",return_value=REPORT):
                with self.assertRaises(TimeoutError):
                    gate.publish(k,None,None)
            self.assertEqual(len(os.read(rd,4096)),20)
            self.assertEqual(os.read(rd,1),b"")
            self.assertEqual(os.read(ctl_rd,1),b"")
            self.assertTrue(gate.poisoned)
            with self.assertRaises(ValueError):
                decode(b"short",b"",k)
        finally:
            if gate is not None:
                gate.cancel()
            else:
                os.close(wr);os.close(ctl_wr)
            os.close(rd);os.close(ctl_rd)

    def test_result_receipt_aliases_rejected_before_mutation(self):
        child,stdin_write,stdout_write=self.child_pipes()
        rd,wr=os.pipe()
        duplicate=os.dup(wr)
        standard=os.dup(1)
        try:
            for ctl in (wr,duplicate,stdin_write,stdout_write,standard):
                before=[(fd,os.fstat(fd).st_ino,os.get_inheritable(fd),os.get_blocking(fd))
                        for fd in (wr,ctl)]
                with self.subTest(ctl=ctl),self.assertRaises(ValueError):
                    r.private_writers(wr,ctl,child)
                for fd,inode,inherit,blocking in before:
                    self.assertEqual(os.fstat(fd).st_ino,inode)
                    self.assertEqual(os.get_inheritable(fd),inherit)
                    self.assertEqual(os.get_blocking(fd),blocking)
        finally:
            os.close(standard);os.close(duplicate);os.close(wr);os.close(rd)

    def test_complete_staged_result_without_receipt_rejected(self):
        for failure in ("changed","broken_control","cancel"):
            rd,wr=os.pipe()
            ctl_rd,ctl_wr=os.pipe()
            gate=None
            got=bytearray()
            k=key()
            def reader():
                while True:
                    data=os.read(rd,65536)
                    if not data:
                        return
                    got.extend(data)
            worker=threading.Thread(target=reader,daemon=True)
            worker.start()
            try:
                with patch.object(r.stream,"open_admitted",return_value=REPORT):
                    gate=r.PrivateResultStream.open(self.child_pipes()[0],Path("/neutral/cache"),Path("mock"),30,1,wr,ctl_wr)
                if failure=="broken_control":
                    os.close(ctl_rd);ctl_rd=None
                checks=[]
                def evidence(*args):
                    checks.append(1)
                    if len(checks)==2:
                        if failure=="changed":
                            return {"name":"changed","sha256":"c"*64}
                        if failure=="cancel":
                            gate.cancel()
                    return PROFILE
                with patch.object(r.stream,"run_pair_until",return_value=(candidate(),PROFILE)), \
                     patch.object(r.stream,"profile_record",side_effect=evidence), \
                     patch.object(r.admission,"report_summary",return_value=REPORT):
                    with self.assertRaises((ValueError,RuntimeError,OSError)):
                        gate.publish(k,None,None)
                worker.join(timeout=3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(len(got),r.HEADER.size+r.PAYLOAD_BYTES)
                if ctl_rd is not None:
                    self.assertEqual(os.read(ctl_rd,1),b"")
                self.assertTrue(gate.poisoned)
                self.assertIsNone(gate.fd)
                self.assertIsNone(gate.receipt_fd)
                with self.assertRaises(ValueError):
                    r.decode_with_receipt(bytes(got[:r.HEADER.size]),bytes(got[r.HEADER.size:]),
                                          b"",k,REPORT["report_sha256"],lambda x:True)
            finally:
                if gate is not None:
                    gate.cancel()
                else:
                    os.close(wr);os.close(ctl_wr)
                worker.join(timeout=3)
                os.close(rd)
                if ctl_rd is not None:
                    os.close(ctl_rd)


if __name__=="__main__":
    unittest.main()
