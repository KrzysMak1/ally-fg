import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import qualify_device as q
import validate_provider as v
from test_validate_provider import mock_runtime

BDF = "0000:01:00.1"


def snapshot(t, n):
    return dict(schema=q.evidence.SCHEMA, origin="local_xrt_snapshot",
                process=dict(pid=os.getpid(), start_ticks=5, boot_id="00000000-0000-0000-0000-000000000000"),
                device=dict(bdf=BDF, vendor="0x1022", device="0x17f0", driver="amdxdna"),
                sample_begin_monotonic_ns=t, sample_end_monotonic_ns=t + 1,
                report_sha256="a"*64, xrt_selector=["--format", "JSON"],
                contexts=[dict(context_id=4, partition_start=0, partition_columns=4,
                               command_submissions=n, command_completions=n, errors=0)])


class TestQualification(unittest.TestCase):
    def setUp(self):
        self.pipe = SimpleNamespace(_sessions={k: mock_runtime()[1] for k in v.ABI})
        self.out = np.zeros((3, 128, 192, 4), "<f2")
        self.pipe.push = lambda g, i, frame: (("ready", (i-1, i), self.out) if i
                                               else ("primed", None, None))
        self.after = snapshot(20, 12)

    def run_measure(self):
        result = {}
        with patch.object(q.evidence, "collect", side_effect=[snapshot(1, 6), self.after]) as collect, \
             patch.object(q.time, "monotonic_ns", side_effect=[5, 10]):
            q.measure(self.pipe, BDF, "format", "xrt-smi", 2, result)
            self.assertEqual(collect.call_count, 2)
            collect.assert_called_with(BDF, os.getpid(), "format", "xrt-smi")
        return result

    def test_balanced(self):
        result = self.run_measure()
        self.assertTrue(result["device_correlation"])
        self.assertEqual(result["context_deltas"][0]["completed"], 6)
        self.assertNotIn("process", result)

    def test_reject_invalid_samples(self):
        for field, value in [("errors", 1), ("command_completions", 11), ("context_id", 3)]:
            self.after = snapshot(20, 12)
            self.after["contexts"][0][field] = value
            with self.assertRaises(ValueError):
                self.run_measure()
        for snap in (snapshot(20, 6), snapshot(8, 12), snapshot(20, 3)):
            self.after = snap
            with self.assertRaises(ValueError):
                self.run_measure()

    def test_wrong_pid_and_fixture(self):
        self.after["process"]["pid"] += 1
        with self.assertRaises(ValueError):
            self.run_measure()
        self.after = snapshot(20, 12)
        self.after["origin"] = "synthetic_fixture"
        with self.assertRaises(ValueError):
            self.run_measure()

    def test_mixed_assignment(self):
        session = next(iter(self.pipe._sessions.values()))
        session.get_provider_graph_assignment_info.return_value[0].ep_name = "CPUExecutionProvider"
        with self.assertRaises(ValueError):
            self.run_measure()

    def test_nonfinite(self):
        self.out[0, 0, 0, 0] = np.inf
        with self.assertRaises(ValueError):
            self.run_measure()

    def test_summary(self):
        log = b"".join(b"[stat.cpp:198 stat.cpp] " + line + b"\n" for line in (
            b"[Vitis AI EP] No. of Operators :", b"NPU 42", b"VITIS_EP_CPU 0",
            b"[Vitis AI EP] No. of Subgraphs :", b"NPU 1", b"Actually running on NPU 1"))
        self.assertEqual(q.provider_summary(log), "unavailable")
        self.assertEqual(q.provider_summary(log * 3), "three_zero_cpu_summaries_unbound")
        self.assertEqual(q.provider_summary(log.replace(b"CPU 0", b"CPU 1")), "mixed")

    def test_supervisor_timeout_and_cleanup(self):
        def stall(args):
            Path(tempfile.tempdir, "temporary-report").touch()
            time.sleep(10)

        with tempfile.TemporaryDirectory() as tmp, patch.object(q, "TIMEOUT", .2), \
             patch.object(q, "qualify", stall):
            with self.assertRaises(TimeoutError):
                q.supervise(None, tmp)
        self.assertFalse(Path(tmp).exists())

    def test_missing_device_before_admission(self):
        with patch.object(q.preflight, "devices", return_value=[]), \
             patch("dualpyr_pipeline.Pipeline") as pipeline:
            result = q.qualify(SimpleNamespace(bdf=None))
            self.assertEqual(result["stage"], "device")
            pipeline.assert_not_called()


if __name__ == "__main__":
    unittest.main()
