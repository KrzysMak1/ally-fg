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
