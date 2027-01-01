"""Neutral admission supervisor tests; no native vendor execution or model."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch, call

import native_rife_admit as n


class TestNativeRifeAdmission(unittest.TestCase):
    def child(self):
        child=Mock()
        child.wait.return_value=0
        child.stdout.fileno.return_value=7
        return child

    def test_refusal_precedes_model_read(self):
        child=self.child()
        with patch.object(n,"marker",side_effect=ValueError("provider absent")), \
             patch.object(n,"pinned_model") as model, patch.object(n,"write_all") as write:
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("/do-not-read"),30)
            model.assert_not_called()
            write.assert_not_called()

    def test_report_required_before_stop(self):
        child=self.child()
        with patch.object(n,"marker"), patch.object(n,"pinned_model",return_value=b"synthetic"), \
             patch.object(n,"write_all") as write, patch.object(n,"report_summary",side_effect=ValueError("mixed")):
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("mock"),30)
            self.assertEqual(len(write.call_args_list),2)
            child.stdin.close.assert_not_called()

    def test_success_and_unchanged_report(self):
        child=self.child()
        root=Path("/neutral/cache")
        report=dict(report_sha256="0"*64,counts={"all":1,"NPU":1})
        with patch.object(n,"marker") as marker, patch.object(n,"pinned_model",return_value=b"synthetic"), \
             patch.object(n,"write_all") as write, patch.object(n,"report_summary",return_value=report) as evidence, \
             patch.object(n.select,"select",return_value=([child.stdout],[],[])), patch.object(n.os,"read",return_value=b""):
            result=n.supervise(child,root,Path("mock"),42)
        self.assertEqual(marker.call_args_list,[call(child.stdout,b"READY\n",30),
                         call(child.stdout,b"ADMITTED\n",42),call(child.stdout,b"DONE\n",30)])
        self.assertEqual(write.call_args_list[-1],call(child.stdin,b"stop\n",15))
        self.assertEqual(evidence.call_args_list,[call(root),call(root)])
        self.assertFalse(result["hardware_verified"])
        self.assertFalse(result["model_inference_run"])
        self.assertFalse(result["streaming_qualified"])
        self.assertFalse(result["live_pipeline_verified"])

    def test_changed_report_rejected(self):
        child=self.child()
        with patch.object(n,"marker"), patch.object(n,"pinned_model",return_value=b"synthetic"), \
             patch.object(n,"write_all"), patch.object(n,"report_summary",side_effect=[{"a":1},{"a":2}]), \
             patch.object(n.select,"select",return_value=([child.stdout],[],[])), patch.object(n.os,"read",return_value=b""):
            with self.assertRaises(ValueError):
                n.supervise(child,Path("/neutral/cache"),Path("mock"),10)

    def test_report_gate_neutral(self):
        root=Path("/neutral/cache")
        cases=[
            ([("all",1),("NPU",1)],True),
            ([("all",1),("CPU",1),("NPU",0)],False),
            ([("all",1),("NPU",1),("VITIS_EP_CPU",1)],False),
            ([("all",0),("NPU",0)],False),
            ([("all",1),("all",1),("NPU",1)],False),
        ]
        for pairs,success in cases:
            public=json.dumps({"deviceStat":[{"name":k,"nodeNum":v} for k,v in pairs]}).encode()
            with self.subTest(pairs=pairs),patch.object(n.os,"walk",return_value=[(str(root),[],[n.REPORT])]), \
                 patch.object(n,"bounded_read",return_value=public):
                if success:
                    self.assertEqual(n.report_summary(root)["counts"],{"all":1,"NPU":1})
                else:
                    with self.assertRaises(RuntimeError):
                        n.report_summary(root)

    def test_model_wrong_digest(self):
        with patch.object(n,"bounded_read",return_value=b"not the pinned graph"):
            with self.assertRaises(ValueError):
                n.pinned_model(Path("mock"))


if __name__=="__main__":
    unittest.main()
