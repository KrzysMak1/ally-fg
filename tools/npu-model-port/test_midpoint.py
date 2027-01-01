import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

import midpoint as m


def frame(t, w=2, h=2):
    return (m.HEADER.pack(b"AF01RGBA", w, h, 4*w, 4*w*h, t)
            + bytes([255, 0, 0, 0, 0, 255, 0, 255])*w*h)[:32+4*w*h]


def fields():
    return np.zeros((1, 4, m.H, m.W), np.float32), np.ones((1, 1, m.H, m.W), np.float32)


def trace(count, provider=m.EP):
    events = []
    for i in range(count):
        events.extend([dict(cat="Session", name="model_run", ts=i*100, dur=90, ph="X"),
                       dict(cat="Node", name="x_kernel_time", ts=i*100+5, dur=70,
                            ph="X", args=dict(provider=provider))])
    return events


class Pair(unittest.TestCase):
    def test_reject(self):
        for pair in (b"", frame(1), frame(2)+frame(3), frame(2)+frame(0), frame(1)+frame(4, 4),
                     frame(0)+frame(250000001), frame(1)+frame(7)+b"x", frame(1)+frame(7)[:-1],
                     m.HEADER.pack(
                         b"AF01RGBA", 4096, 4096, 16384, 67108864, 1)):
            with self.assertRaises(ValueError):
                m.prepare(io.BytesIO(pair))

    def test_bounds(self):
        for index, channel, value in [(0, 0, 384), (0, 3, -256), (1, 0, 1.1),
                                      (1, 0, -.01), (0, 2, np.nan), (1, 0, np.inf)]:
            data = fields()
            data[index][0, channel, 0, 0] = value
            with self.assertRaises(RuntimeError):
                m.validate(*data)
        flow, mask = fields()
        for bad in (flow.astype(float), flow[:, :2], flow[..., ::-1]):
            with self.assertRaises(RuntimeError):
                m.validate(bad, mask)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, XLNX_ONNX_EP_REPORT_FILE=m.REPORT))
        self.enterContext(patch.object(m.ort, "get_available_providers", return_value=[m.EP]))
        self.model = Path(self.enterContext(TemporaryDirectory())) / "mock"
        self.model.write_bytes(b"fixture")
        self.enterContext(patch.object(m, "MODEL", hashlib.sha256(b"fixture").hexdigest()))
        self.group = SimpleNamespace(ep_name=m.EP, get_nodes=lambda: [1])
        self.stats = [dict(name="all", nodeNum=3), dict(name="NPU", nodeNum=3)]
        self.provider = m.EP
        self.trace = None
        self.session = Mock()
        self.session.get_providers.return_value = [m.EP, "CPUExecutionProvider"]
        self.session.get_provider_graph_assignment_info.return_value = [self.group]

        def info(name, channels):
            return SimpleNamespace(name=name, type="tensor(float)", shape=[1, channels, m.H, m.W])

        self.session.get_inputs.return_value = [info("a", 3), info("b", 3)]
        self.session.get_outputs.return_value = [info("flow", 4), info("mask", 1)]
        self.session.run.side_effect = lambda *args: fields()

        def create(data, options, **kwargs):
            self.assertEqual(kwargs["providers"], [m.EP])
            self.assertFalse(kwargs["enable_fallback"])
            self.assertEqual(options.get_session_config_entry("session.disable_cpu_ep_fallback"), "1")
            root = Path(kwargs["provider_options"][0]["cache_dir"])
            if self.stats is not None:
                (root/m.REPORT).write_text(json.dumps(dict(deviceStat=self.stats)))
            profile = root/"profile.json"

            def finish():
                events = self.trace
                if events is None:
                    events = trace(self.session.run.call_count, self.provider)
                profile.write_text(json.dumps(events))
                return str(profile)

            self.session.end_profiling.side_effect = finish
            return self.session

        self.constructor = self.enterContext(patch.object(m.ort, "InferenceSession", side_effect=create))

    def test_explicit_vaiml_private_config_and_no_fallback(self):
        from native_rife_admit import vaiml_bytes
        with TemporaryDirectory() as work:
            root=Path(work)
            session=m.admit(self.model,root,vaiml_level=2)
            self.assertIs(session,self.session)
            self.assertEqual((root/"rife_vaiml.json").read_bytes(),vaiml_bytes(2))
            self.assertEqual((root/"rife_vaiml.json").stat().st_mode&0o777,0o600)
            self.assertEqual(self.constructor.call_args.kwargs["provider_options"][0]["config_file"],str(root/"rife_vaiml.json"))
            with self.assertRaises(RuntimeError):m.admit(self.model,root,vaiml_level=2)
        self.assertEqual(self.constructor.call_count,1)

    def run_pair(self):
        return m.midpoint(self.model, io.BytesIO(frame(10)+frame(31)))

    def test_success(self):
        motion = self.run_pair()
        self.assertEqual(motion.pts_ns, 20)
        self.assertFalse(motion.mask.flags.writeable)
        inputs = self.session.run.call_args.args[1]
        self.assertEqual(inputs["a"].dtype, np.float32)
        self.assertEqual(inputs["a"].shape, (1, 3, 256, 384))
        np.testing.assert_array_equal(inputs["a"][0, :, 0, 0], [1, 0, 0])
        np.testing.assert_array_equal(inputs["b"][0, :, -1, -1], [0, 1, 0])
        self.assertAlmostEqual(float(inputs["a"][0, 1, 0, 1]), 1/383)

    def test_before_run(self):
        good = self.stats
        for self.stats in (None, [], good[:1], good+[dict(name="CPU", nodeNum=1)],
                           good+[dict(name="VITIS_EP_CPU", nodeNum=1)],
                           good+[dict(name="unknown", nodeNum=0)], good+good):
            with self.assertRaises(RuntimeError):
                self.run_pair()
        self.stats = good
        self.group.ep_name = "CPUExecutionProvider"
        with self.assertRaises(RuntimeError):
            self.run_pair()
        self.session.run.assert_not_called()

    def test_after_run(self):
        self.provider = "CPUExecutionProvider"
        with self.assertRaises(RuntimeError):
            self.run_pair()
        self.session.run.assert_called_once()

    def batch(self):
        return m.midpoints(self.model, io.BytesIO(frame(10)+frame(31)+frame(57)), 2)

    def test_session_reuse(self):
        a, b = self.batch()
        self.assertEqual((a.pts_ns, b.pts_ns), (20, 44))
        self.constructor.assert_called_once()
        self.session.get_provider_graph_assignment_info.assert_called_once()
        self.session.end_profiling.assert_called_once()
        first, second = self.session.run.call_args_list
        self.assertIs(first.args[1]["b"], second.args[1]["a"])
        self.assertFalse(np.shares_memory(a.flow, b.flow))

    def test_late_failure(self):
        self.session.run.side_effect = [fields(), RuntimeError("device failure")]
        with self.assertRaisesRegex(RuntimeError, "device failure"):
            self.batch()
        self.session.end_profiling.assert_called_once()
        self.assertEqual(self.session.run.call_count, 2)
        self.session.run.side_effect = lambda *args: fields()
        self.session.run.reset_mock()
        self.run_pair()
        self.assertEqual(self.constructor.call_count, 2)

    def test_reject_entire_batch(self):
        for provider in ("CPUExecutionProvider", "Other", None):
            self.trace = trace(2)
            self.trace[-1]["args"]["provider"] = provider
            with self.assertRaises(RuntimeError):
                self.batch()
        self.trace = trace(2)[:-1]
        with self.assertRaises(RuntimeError):
            self.batch()
        self.trace = trace(2)
        self.trace[-1]["ts"] = 5
        with self.assertRaises(RuntimeError):
            self.batch()

    def test_timing(self):
        for key, value in (("ts", 80), ("dur", 0), ("ph", "B"), ("ts", True)):
            events = trace(2)
            events[2][key] = value
            with self.assertRaises(RuntimeError):
                m.verify_runs(events, 2)
        with self.assertRaises(RuntimeError):
            m.verify_runs(trace(1), 2)

    def test_count_and_continuity(self):
        for count in (0, 33, True, 1.5):
            with self.assertRaises(ValueError):
                m.midpoints(self.model, io.BytesIO(), count)
        self.constructor.assert_not_called()
        for last in (frame(31), frame(50, 3), frame(250000032), b"", frame(40)+b"x"):
            with self.assertRaises(ValueError):
                m.midpoints(self.model, io.BytesIO(frame(10)+frame(31)+last), 2)
        self.assertEqual(self.session.run.call_count, 5)
        self.assertEqual(self.session.end_profiling.call_count, 5)

    def test_profile_failure_and_bad_final_tensor(self):
        with self.assertRaisesRegex(RuntimeError, "profile failed"):
            # A new constructor installs the normal finalizer, so override it during run.
            def fail_profile(*args):
                self.session.end_profiling.side_effect = RuntimeError("profile failed")
                return fields()
            self.session.run.side_effect = fail_profile
            self.batch()
        bad = fields()
        bad[1][0, 0, 0, 0] = np.nan
        self.session.run.side_effect = [fields(), bad]
        with self.assertRaisesRegex(RuntimeError, "Invalid field"):
            self.batch()

    def test_evidence_rejects_duplicate_keys(self):
        self.model.write_bytes(b'{"provider":"CPU","provider":"VitisAI"}')
        with self.assertRaises(ValueError):
            m.evidence(self.model)
