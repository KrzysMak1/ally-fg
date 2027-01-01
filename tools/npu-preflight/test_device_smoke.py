import subprocess
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np
from onnx import helper as h

import run_device_smoke as smoke
import validate_provider as v
from test_validate_provider import fixture, mock_runtime, NAME, CPU


def outputs(name):
    return [np.zeros(shape, np.float32) for _, shape in v.ABI[name][1]]


def context_blob(name):
    model = fixture(*v.ABI[name])
    node = model.graph.node[0]
    node.domain = "com.microsoft"
    node.op_type = "EPContext"
    node.attribute.extend([h.make_attribute("source", v.EP),
                           h.make_attribute("ep_cache_context", b"fixture")])
    return model.SerializeToString()


class TestSmoke(unittest.TestCase):
    def test_explicit_consent_and_bounds(self):
        script = Path(__file__).with_name("run_device_smoke.py")
        for args in ([], ["--run-trusted-linux-contexts", "--repeats", "51"]):
            proc = subprocess.run([sys.executable, script, "--models", ".", *args],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 2)

    def test_gate(self):
        ort, _ = mock_runtime()
        with patch.object(smoke.preflight, "devices", return_value=[]):
            with self.assertRaisesRegex(ValueError, "amdxdna"):
                smoke.smoke(ort, Path("."), 1, {})
        ort.InferenceSession.assert_not_called()

    def test_ordinary_model_rejected(self):
        with self.assertRaisesRegex(ValueError, "embedded"):
            smoke.check_context(fixture(*v.ABI[NAME]).SerializeToString())

    def test_invalid_results(self):
        _, session = mock_runtime()
        for bad in ("count", "dtype", "shape", "nan", "inf"):
            values = outputs(NAME)
            if bad == "count":
                values.pop()
            elif bad == "dtype":
                values[0] = values[0].astype(np.float64)
            elif bad == "shape":
                values[0] = values[0].flatten()
            else:
                values[0].flat[0] = float(bad)
            session.run.return_value = values
            with self.assertRaises(ValueError):
                smoke.measure(session, NAME, 1)

    def test_switch_to_cpu_rejected(self):
        _, session = mock_runtime()
        session.get_providers.side_effect = [[v.EP], [CPU]]
        session.run.return_value = outputs(NAME)
        with self.assertRaises(ValueError):
            smoke.measure(session, NAME, 1)
        session.run.assert_called_once()

    def test_three_independent_sessions(self):
        ort, _ = mock_runtime()
        sessions = {}
        for name in v.ABI:
            session = Mock()
            session.get_providers.return_value = [v.EP, CPU]
            session.run.return_value = outputs(name)
            sessions[name] = session
        report = {"results": {}}
        device = dict(pci="mock", amdxdna_bound=True, nodes={"mock": "rw"})
        with patch.object(smoke.preflight, "devices", return_value=[device]), \
             patch.object(v, "read_models", return_value={n: context_blob(n) for n in v.ABI}), \
             patch.object(v, "admitted_session", side_effect=lambda _, n, b: (sessions[n], 1)), \
             patch.object(smoke, "perf_counter_ns", side_effect=[0, 100, 101, 103, 104, 108] * 3):
            smoke.smoke(ort, Path("."), 2, report)
        self.assertEqual(report["stage"], "complete")
        for name, session in sessions.items():
            self.assertEqual(session.run.call_count, 3)
            self.assertEqual(report["results"][name]["median_ns"], 3)
            keys, feed = session.run.call_args.args
            self.assertEqual(keys, [k for k, _ in v.ABI[name][1]])
            for key, shape in v.ABI[name][0]:
                self.assertEqual(list(feed[key].shape), shape)
                self.assertEqual(feed[key].dtype, np.float32)
                self.assertTrue(np.all((feed[key] >= 0) & (feed[key] < 1)))


if __name__ == "__main__":
    unittest.main()
