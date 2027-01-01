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
        self.session = Mock()
        self.session.get_providers.return_value = [m.EP, "CPUExecutionProvider"]
        self.session.get_provider_graph_assignment_info.return_value = [self.group]

        def info(name, channels):
            return SimpleNamespace(name=name, type="tensor(float)", shape=[1, channels, m.H, m.W])

        self.session.get_inputs.return_value = [info("a", 3), info("b", 3)]
        self.session.get_outputs.return_value = [info("flow", 4), info("mask", 1)]
        self.session.run.return_value = fields()

        def create(data, options, **kwargs):
            self.assertEqual(kwargs["providers"], [m.EP])
            self.assertFalse(kwargs["enable_fallback"])
            self.assertEqual(options.get_session_config_entry("session.disable_cpu_ep_fallback"), "1")
            root = Path(kwargs["provider_options"][0]["cache_dir"])
            if self.stats is not None:
                (root/m.REPORT).write_text(json.dumps(dict(deviceStat=self.stats)))
            profile = root/"profile.json"
            profile.write_text(json.dumps([dict(cat="Node", name="x_kernel_time",
                                                args=dict(provider=self.provider))]))
            self.session.end_profiling.return_value = str(profile)
            return self.session

        self.enterContext(patch.object(m.ort, "InferenceSession", side_effect=create))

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
