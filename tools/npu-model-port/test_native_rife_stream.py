"""Neutral native stream protocol/profile checks; no actual model execution."""
import copy
import json
from pathlib import Path
import stat
import unittest
from unittest.mock import Mock, patch

import numpy as np
import native_rife_stream as n


class TestNativeRifeStream(unittest.TestCase):
    def arrays(self):
        a=np.zeros((1,3,n.H,n.W),dtype=np.float32)
        return a,a.copy()

    def pair(self,child,report,a,b):
        return n.run_pair(child,Path("/neutral/cache"),report,1,2,7,8,a,b,1000)

    def test_candidate_verified_before_ack(self):
        child=Mock()
        a,b=self.arrays()
        report={"report_sha256":"a"*64,"counts":{"all":1,"NPU":1}}
        raw=bytes(n.OUTPUT_BYTES)
        header=n.HEADER.pack(b"RFR1",n.OUTPUT_BYTES,1,2,7,8,1_000_000_100)
        order=[]
        profile={"name":"rife_1_2_mock.json","sha256":"b"*64}
        def write(pipe,data,deadline):
            if data==b"A": order.append("ack")
        with patch.object(n.time,"monotonic_ns",return_value=100), \
             patch.object(n,"write_until",side_effect=write), \
             patch.object(n,"read_until",side_effect=[header,raw]), \
             patch.object(n,"profile_record",side_effect=lambda *a: order.append("profile") or profile), \
             patch.object(n.admission,"report_summary",side_effect=lambda *a: order.append("report") or report):
            candidate,result=self.pair(child,report,a,b)
        self.assertEqual(order,["profile","report","ack"])
        self.assertEqual(candidate,raw)
        self.assertEqual(result,profile)

    def test_wrong_identity_or_fields_or_evidence_never_ack(self):
        child=Mock()
        a,b=self.arrays()
        valid=n.HEADER.pack(b"RFR1",n.OUTPUT_BYTES,1,2,7,8,1_000_000_100)
        invalid=n.HEADER.pack(b"RFR1",n.OUTPUT_BYTES,1,3,7,8,1_000_000_100)
        bad=np.zeros(n.OUTPUT_BYTES//4,dtype="<f4");bad[-1]=np.nan
        for header,raw,profile_error,after in [(invalid,bytes(n.OUTPUT_BYTES),False,{}),
                    (valid,bad.tobytes(),False,{}),
                    (valid,bytes(n.OUTPUT_BYTES),True,{}),
                    (valid,bytes(n.OUTPUT_BYTES),False,{"changed":True})]:
            with self.subTest(header=header==valid,profile_error=profile_error,after=after), \
                 patch.object(n.time,"monotonic_ns",return_value=100),patch.object(n,"write_until") as write, \
                 patch.object(n,"read_until",side_effect=[header,raw]), \
                 patch.object(n,"profile_record",side_effect=RuntimeError("mixed") if profile_error else None), \
                 patch.object(n.admission,"report_summary",return_value=after):
                with self.assertRaises((ValueError,RuntimeError)):
                    self.pair(child,{},a,b)
                self.assertEqual(len(write.call_args_list),2)

    def test_expired_after_validation_never_ack(self):
        child=Mock()
        a,b=self.arrays()
        valid=n.HEADER.pack(b"RFR1",n.OUTPUT_BYTES,1,2,7,8,1_000_000_100)
        with patch.object(n.time,"monotonic_ns",side_effect=[100,1_000_000_101]), \
             patch.object(n,"write_until") as write, \
             patch.object(n,"read_until",side_effect=[valid,bytes(n.OUTPUT_BYTES)]), \
             patch.object(n,"profile_record",return_value={}), \
             patch.object(n.admission,"report_summary",return_value={}):
            with self.assertRaises(TimeoutError):
                self.pair(child,{},a,b)
            self.assertEqual(len(write.call_args_list),2)

    def test_wrong_input_before_transport(self):
        child=Mock()
        a,b=self.arrays()
        a[0,0,0,0]=np.inf
        with patch.object(n,"write_until") as write:
            with self.assertRaises(ValueError):
                self.pair(child,{},a,b)
            write.assert_not_called()

    def test_exact_vitisai_profile_parser(self):
        good=[dict(cat="Session",name="model_run",ph="X",ts=10,dur=20),
              dict(cat="Node",name="fused_kernel_time",ph="X",ts=12,dur=6,
                   args={"provider":"VitisAIExecutionProvider"})]
        mixed=copy.deepcopy(good);mixed[1]["args"]["provider"]="CPUExecutionProvider"
        outside=copy.deepcopy(good);outside[1]["ts"]=99
        for events,success in [(good,True),(mixed,False),(outside,False),(good+good,False),
                               (good[:1],False)]:
            entry=Mock()
            entry.name="rife_1_2_mock.json"
            entry.stat.return_value=Mock(st_mode=stat.S_IFREG)
            scanner=Mock()
            scanner.__enter__=Mock(return_value=iter([entry]))
            scanner.__exit__=Mock(return_value=False)
            with self.subTest(success=success),patch.object(n.os,"open",return_value=123),patch.object(n.os,"close"), \
                 patch.object(n.os,"scandir",return_value=scanner), \
                 patch.object(n.admission,"bounded_read",return_value=json.dumps(events).encode()):
                if success:
                    self.assertEqual(n.profile_record(Path("/neutral/cache"),1,2)["name"],entry.name)
                else:
                    with self.assertRaises(RuntimeError):
                        n.profile_record(Path("/neutral/cache"),1,2)

    def test_generic_refusal_precedes_model_and_go(self):
        child=Mock()
        with patch.object(n.admission,"marker",side_effect=ValueError("provider absent")), \
             patch.object(n.admission,"pinned_model") as model,patch.object(n.admission,"write_all") as write:
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("/do-not-read"),30,2,1000)
            model.assert_not_called()
            write.assert_not_called()

    def test_report_before_go(self):
        child=Mock()
        with patch.object(n.admission,"marker"),patch.object(n.admission,"pinned_model",return_value=b"synthetic"), \
             patch.object(n.admission,"write_all") as write, \
             patch.object(n.admission,"report_summary",side_effect=ValueError("mixed")):
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("mock"),30,2,1000)
            self.assertEqual(len(write.call_args_list),2)


if __name__=="__main__":
    unittest.main()
