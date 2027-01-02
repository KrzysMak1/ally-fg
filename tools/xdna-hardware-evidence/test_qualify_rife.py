from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

import evidence
import qualify_rife as q

BDF = "0000:01:00.1"
COMPILER = dict(sha256="b"*64, all=305, npu=305, cpu=0, vitis_ep_cpu=0)


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.trace = []
        self.root = Path("/fixture")
        self.midpoint = Mock()
        self.session = self.midpoint.admit.return_value
        self.session.run.side_effect = self.run_model
        self.session.end_profiling.side_effect = self.end_profile
        self.midpoint.validate.side_effect = lambda *_: self.trace.append("validate")
        self.pair_patch = self.enterContext(patch.object(q, "pairs", return_value=[
            dict(a=1, b=2), dict(a=2, b=3), dict(a=3, b=1)]))
        self.compiler = self.enterContext(patch.object(q, "compiler_evidence", side_effect=self.compiler_report))
        self.profile = self.enterContext(patch.object(q, "profile_evidence", side_effect=self.profile_report))
        self.collect = self.enterContext(patch.object(evidence, "collect", side_effect=self.snapshot))
        self.captures = 0

    def compiler_report(self, *_):
        self.trace.append("compiler")
        return COMPILER

    def profile_report(self, *_):
        self.trace.append("profile-verify")
        return dict(sha256="c"*64, verified_runs=3)

    def run_model(self, names, feed):
        self.trace.append(("run", feed))
        self.assertEqual(names, ["flow", "mask"])
        return object(), object()

    def end_profile(self):
        self.trace.append("profile-end")
        return str(self.root / "profile.json")

    def snapshot(self, bdf, pid, abi):
        self.assertEqual((bdf, pid, abi), (BDF, os.getpid(), "format"))
        self.trace.append(("snapshot", self.captures))
        counter = 5 + self.captures * 2
        self.captures += 1
        now = time.monotonic_ns()
        return dict(schema=evidence.SCHEMA, origin="local_xrt_snapshot",
                    process={"pid": pid, "start_ticks": 45,
                             "boot_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
                    device={"bdf": bdf, "vendor": "0x1022", "device": "0x17f0", "driver": "amdxdna"},
                    sample_begin_monotonic_ns=now-1, sample_end_monotonic_ns=now,
                    report_sha256="a"*64, xrt_selector=["--format", "JSON"],
                    contexts=[dict(context_id=1, partition_start=0, partition_columns=4,
                                  command_submissions=counter, command_completions=counter, errors=0)])

    def run_qualification(self):
        return q.qualify(self.midpoint, Path("/local/pinned.onnx"), self.root, BDF, "format", 2)

    def test_one_session_both_snapshots_and_profile(self):
        # The local-origin snapshots here are mocked; this is not hardware evidence.
        result = self.run_qualification()
        self.midpoint.admit.assert_called_once_with(Path("/local/pinned.onnx"), self.root)
        self.assertEqual(self.trace, ["compiler", ("run", {"a":1,"b":2}), "validate",
                         ("snapshot", 0), ("run", {"a":2,"b":3}), "validate",
                         ("run", {"a":3,"b":1}), "validate", ("snapshot", 1),
                         "profile-end", "profile-verify", "compiler"])
        self.profile.assert_called_once_with(self.midpoint, self.root,
                                             self.root / "profile.json", 3)
        self.assertEqual(result["measured_runs"], 2)
        self.assertEqual(result["context_evidence"]["context_deltas"],
                         [{"context_id":1, "submitted":2, "completed":2}])
        self.assertEqual(result["model_sha256"], q.PINNED_MODEL)
        self.assertFalse(result["npu_only_verified"])
        self.assertFalse(result["hardware_attestation"])
        self.assertFalse(result["bf16_reference_compared"])

    def test_no_inference_if_compiler_report_invalid(self):
        self.compiler.side_effect = RuntimeError("untrusted private log")
        with self.assertRaisesRegex(q.Blocked, "^HOLD: pinned model and exclusive VitisAI compiler admission failed"):
            self.run_qualification()
        self.session.run.assert_not_called()
        self.session.end_profiling.assert_called_once()

    def test_missing_baseline_blocks_measured_runs(self):
        self.collect.side_effect = OSError("private path")
        with self.assertRaises(q.Blocked) as caught:
            self.run_qualification()
        self.assertNotIn("private path", str(caught.exception))
        self.assertIn("baseline XDNA", str(caught.exception))
        self.assertEqual(self.session.run.call_count, 1)
        self.session.end_profiling.assert_called_once()

    def test_inflight_baseline_refused(self):
        def unbalanced(*args):
            row = self.snapshot(*args)
            row["contexts"][0]["command_submissions"] += 1
            return row
        self.collect.side_effect = unbalanced
        with self.assertRaisesRegex(q.Blocked, "baseline XDNA"):
            self.run_qualification()
        self.assertEqual(self.session.run.call_count, 1)

    def test_after_snapshot_must_have_commands(self):
        def zero(*args):
            row = self.snapshot(*args)
            row["contexts"][0].update(command_submissions=5, command_completions=5)
            return row
        self.collect.side_effect = zero
        with self.assertRaisesRegex(q.Blocked, "after-workload XDNA"):
            self.run_qualification()
        self.session.end_profiling.assert_called_once()
        self.profile.assert_not_called()

    def test_profile_failure_no_retry(self):
        self.profile.side_effect = RuntimeError("mixed provider")
        with self.assertRaisesRegex(q.Blocked, "strict per-run ORT profiling"):
            self.run_qualification()
        self.session.end_profiling.assert_called_once()

    def test_changed_compiler_report_refused(self):
        self.compiler.side_effect = [COMPILER, dict(COMPILER, sha256="d"*64)]
        with self.assertRaisesRegex(q.Blocked, "unchanged compiler assignment"):
            self.run_qualification()
        self.session.end_profiling.assert_called_once()

    def test_explicit_vaiml_config_change_blocks_physical_workload(self):
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"npu-model-port"))
        from native_rife_admit import vaiml_bytes
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name);path=root/"rife_vaiml.json"
        def admit(model,root,*,vaiml_level):
            self.assertEqual(vaiml_level,2);path.write_bytes(vaiml_bytes(2));return self.session
        self.midpoint.admit.side_effect=admit
        def mutate(names,feed):
            result=self.run_model(names,feed);path.write_bytes(vaiml_bytes(3));return result
        self.session.run.side_effect=mutate
        with self.assertRaisesRegex(q.Blocked,"warmup"):
            q.qualify(self.midpoint,Path("/local/pinned.onnx"),root,BDF,"format",2,vaiml_level=2)
        self.collect.assert_not_called()
        self.assertEqual(self.session.run.call_count,1)

    def reference_fixture(self):
        # Mock physical snapshots/session only; use actual numeric file and
        # deterministic synthetic inputs/fields. No model or vendor runtime.
        import hashlib
        import struct
        import sys
        import numpy as np
        import reference_evidence as r
        from tempfile import TemporaryDirectory
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"npu-model-port"))
        from native_rife_admit import vaiml_bytes
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/"cache";self.root.mkdir(mode=0o700)
        path=Path(temp.name)/"ref.bin"
        a=np.random.default_rng(422).random((1,3,256,384),dtype=np.float32)
        b=np.roll(a,6,axis=3);c=np.roll(a,-4,axis=2)
        feeds=[dict(a=a,b=b),dict(a=b,b=c),dict(a=c,b=a)]
        self.pair_patch.return_value=feeds
        flow=np.zeros((1,4,256,384),np.float32);mask=np.full((1,1,256,384),.5,np.float32)
        data=struct.pack('<8s32sIII',b'RIFREF01',bytes.fromhex(q.PINNED_MODEL),256,384,3)
        data+=b''.join(bytes.fromhex(r.input_key(feed)[0])+bytes.fromhex(r.input_key(feed)[1])+
                       flow.tobytes()+mask.tobytes() for feed in feeds)
        path.write_bytes(data)
        def admit(_model,root,*,vaiml_level):
            self.assertEqual(vaiml_level,2)
            (root/"rife_vaiml.json").write_bytes(vaiml_bytes(2));return self.session
        self.midpoint.admit.side_effect=admit
        def run(names,feed):
            self.trace.append("neutral-run")
            self.assertEqual(names,["flow","mask"])
            return np.full_like(flow,1),mask.copy()
        self.session.run.side_effect=run
        return dict(vaiml_level=2,reference_path=path,reference_sha256=hashlib.sha256(data).hexdigest())

    def test_reference_only_after_compiler_profile_and_physical_gates(self):
        import reference_evidence as r
        options=self.reference_fixture()
        original=r.compare
        def checked(*args):
            self.assertEqual(self.trace[-3:],["profile-end","profile-verify","compiler"])
            self.trace.append("compare-reference")
            return original(*args)
        with patch.object(r,"compare",side_effect=checked):
            result=q.qualify(self.midpoint,Path("/local/pinned.onnx"),self.root,BDF,"format",2,**options)
        self.assertEqual(self.session.run.call_count,3)
        self.assertEqual(self.captures,2)
        self.assertEqual(self.trace[-1],"compare-reference")
        rows=result["offline_reference"]["measured_pairs"]
        self.assertEqual([x["reference_pair"] for x in rows],[1,2])
        self.assertTrue(all(x["flow_abs_error"]["mean"]==1. for x in rows))
        self.assertFalse(result["bf16_reference_compared"])
        self.assertFalse(result["npu_only_verified"])
        self.assertFalse(result["offline_reference"]["output_quality_verified"])

    def test_reference_one_measured_run_not_extra_inference(self):
        options=self.reference_fixture()
        self.profile.side_effect=lambda *_: dict(sha256="c"*64,verified_runs=2)
        result=q.qualify(self.midpoint,Path("/local/pinned.onnx"),self.root,BDF,"format",1,**options)
        self.assertEqual(self.session.run.call_count,2)
        self.assertEqual(self.captures,2)
        self.assertEqual([x["reference_pair"] for x in result["offline_reference"]["measured_pairs"]],[1])

    def test_reference_identity_fail_precedes_model_session(self):
        options=self.reference_fixture();options["reference_sha256"]="0"*64
        with self.assertRaisesRegex(q.Blocked,"offline reference identity"):
            q.qualify(self.midpoint,Path("/local/pinned.onnx"),self.root,BDF,"format",2,**options)
        self.midpoint.admit.assert_not_called()
        self.session.run.assert_not_called()
        self.collect.assert_not_called()

    def test_reference_not_compared_when_profile_gate_rejects(self):
        import reference_evidence as r
        options=self.reference_fixture()
        self.profile.side_effect=RuntimeError("mixed provider")
        with patch.object(r,"compare") as compare:
            with self.assertRaisesRegex(q.Blocked,"strict per-run ORT profiling"):
                q.qualify(self.midpoint,Path("/local/pinned.onnx"),self.root,BDF,"format",2,**options)
        compare.assert_not_called()
        self.session.run.assert_has_calls([unittest.mock.call(["flow","mask"],feed) for feed in self.pair_patch.return_value])

    def test_reference_requires_explicit_paired_options(self):
        options=self.reference_fixture();options.pop("vaiml_level")
        with self.assertRaisesRegex(q.Blocked,"offline reference identity"):
            q.qualify(self.midpoint,Path("/local/pinned.onnx"),self.root,BDF,"format",2,**options)
        self.midpoint.admit.assert_not_called()

    def test_reference_main_publication_after_teardown_gate(self):
        from tempfile import TemporaryDirectory
        import json
        import stat
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"npu-model-port"))
        import native_rife_admit as native
        device={"bdf":BDF,"device":"0x17f0","driver":"amdxdna","vendor":"0x1022"}
        config=dict(requested_vaiml_level=2,config_sha256="d"*64,compiler_options_effective_verified=False)
        result=dict(context_evidence=dict(device=device),compiler=COMPILER,**config,
                    offline_reference=dict(status="neutral-fixture-only"))
        with TemporaryDirectory() as temp:
            output=Path(temp)/"summary.json"
            args=["qualify_rife.py","--model","unused","--bdf",BDF,"--abi","format",
                  "--vaiml-level","2","--fp32-reference","unused-ref","--fp32-reference-sha256","a"*64,
                  "--output",str(output)]
            with patch.object(q,"host_check",return_value=device),patch.object(q,"load_midpoint",return_value=self.midpoint), \
                    patch.object(q,"qualify",return_value=result),patch.object(native,"profile_result",return_value={"config_sha256":"e"*64}), \
                    patch.object(q.sys,"argv",args),redirect_stderr(io.StringIO()):
                self.assertEqual(q.main(),1)
            self.assertFalse(output.exists())
            with patch.object(q,"host_check",return_value=device),patch.object(q,"load_midpoint",return_value=self.midpoint), \
                    patch.object(q,"qualify",return_value=result),patch.object(native,"profile_result",return_value=config), \
                    patch.object(q.sys,"argv",args),redirect_stderr(io.StringIO()),patch("sys.stdout",new=io.StringIO()):
                self.assertEqual(q.main(),0)
            self.assertEqual(json.loads(output.read_text()),result)
            self.assertEqual(stat.S_IMODE(output.stat().st_mode),0o600)
            self.assertEqual(list(Path(temp).iterdir()),[output])

    def test_cloud_refusal_precedes_model_import(self):
        with patch.object(q, "host_check", side_effect=q.Blocked("HOLD: device unavailable")), \
                patch.object(q, "load_midpoint") as load, \
                patch.object(q.sys, "argv", ["qualify_rife.py", "--model", "unused.onnx",
                    "--bdf", BDF, "--abi", "format", "--output", "/nonexistent/output.json"]), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(q.main(), 1)
        load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
