"""Offline fixture checks; CPU ORT only as a neutral test oracle."""
import hashlib
import os
from collections import Counter
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
from pathlib import Path

import compile_synthetic

import numpy as np
import onnx
from onnx import helper, numpy_helper, shape_inference

import synthetic_operators as fixture


def shape(value):
    return [d.dim_value for d in value.type.tensor_type.shape.dim]


def attrs(node):
    return {a.name: helper.get_attribute_value(a) for a in node.attribute}


def bilinear(x, iy, ix):
    h, w = x.shape[2:]
    iy = np.clip(iy, 0, h-1)
    ix = np.clip(ix, 0, w-1)
    y0, x0 = iy.astype(np.int64), ix.astype(np.int64)
    y1, x1 = np.minimum(y0+1, h-1), np.minimum(x0+1, w-1)
    dy, dx = iy-y0, ix-x0
    return ((1-dy)*((1-dx)*x[:, :, y0, x0] + dx*x[:, :, y0, x1])
            + dy*((1-dx)*x[:, :, y1, x0] + dx*x[:, :, y1, x1]))


class TestSyntheticOperators(unittest.TestCase):
    def test_inventory_and_static_abi(self):
        cases = list(fixture.fixtures())
        self.assertEqual(len(cases), 22)
        self.assertEqual(Counter(m.graph.node[0].op_type for _, _, m in cases),
                         dict(GridSample=2, Resize=11, DepthToSpace=4, ConvTranspose=5))
        self.assertEqual(len({name for name, _, _ in cases}), len(cases))
        indices = [i for _, ids, _ in cases for i in ids]
        self.assertEqual(len(indices), 33)
        self.assertEqual(len(set(indices)), 33)
        for (_, _, model), (_, _, second) in zip(cases, fixture.fixtures()):
            onnx.checker.check_model(model, full_check=True)
            self.assertEqual(model.SerializeToString(deterministic=True),
                             second.SerializeToString(deterministic=True))
            self.assertEqual(model.ir_version, 8)
            self.assertEqual([(x.domain, x.version) for x in model.opset_import], [("", 17)])
            self.assertEqual(len(model.graph.node), 1)
            for value in list(model.graph.input) + list(model.graph.output):
                self.assertEqual(value.type.tensor_type.elem_type, onnx.TensorProto.FLOAT)
                self.assertTrue(all(i > 0 for i in shape(value)))
            self.assertTrue(all(x.data_location != onnx.TensorProto.EXTERNAL
                                for x in model.graph.initializer))

    def test_exact_pinned_source_configuration_when_supplied(self):
        path = os.getenv("RIFE_PINNED_GRAPH")
        if not path:
            self.skipTest("RIFE_PINNED_GRAPH not supplied; no trained graph needed for normal tests")
        with open(path, "rb") as stream:
            data = stream.read((64 << 20)+1)
        self.assertLessEqual(len(data), 64 << 20)
        self.assertEqual(hashlib.sha256(data).hexdigest(), fixture.RIFE_SHA256)
        source = onnx.load_from_string(data)
        inferred = shape_inference.infer_shapes(source, check_type=True, strict_mode=True)
        values = {v.name: shape(v) for v in list(inferred.graph.input)
                  + list(inferred.graph.output) + list(inferred.graph.value_info)}
        initializers = {v.name: v for v in source.graph.initializer}
        for name, indices, model in fixture.fixtures():
            with self.subTest(case=name):
                node = model.graph.node[0]
                for index in indices:
                    actual = source.graph.node[index]
                    self.assertEqual(actual.op_type, node.op_type)
                    self.assertEqual(attrs(actual), attrs(node))
                    self.assertEqual([values[v] for v in actual.output],
                                     [shape(v) for v in model.graph.output])
                    data_inputs = [v for v in actual.input if v and v not in initializers]
                    self.assertEqual([values[v] for v in data_inputs],
                                     [shape(v) for v in model.graph.input])
                    if actual.op_type == "Resize":
                        np.testing.assert_array_equal(numpy_helper.to_array(initializers[actual.input[2]]),
                                                      numpy_helper.to_array(model.graph.initializer[0]))
                    if actual.op_type == "ConvTranspose":
                        self.assertEqual([list(initializers[v].dims) for v in actual.input[1:]],
                                         [list(v.dims) for v in model.graph.initializer])

    def test_cpu_reference_for_every_neutral_fixture(self):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        for name, _, model in fixture.fixtures():
            with self.subTest(case=name):
                dims = shape(model.graph.input[0])
                op = model.graph.node[0].op_type
                x = (np.arange(np.prod(dims), dtype=np.int64) % 97).astype(np.float32).reshape(dims)/97
                feed = {"x": x}
                if op == "GridSample":
                    # Pixel coordinates deliberately include border, subpixel and outside.
                    iy, ix = np.meshgrid(np.arange(fixture.H)-1.75,
                                         np.arange(fixture.W)+1.25, indexing="ij")
                    grid = np.stack((ix*2/(fixture.W-1)-1, iy*2/(fixture.H-1)-1), axis=-1)
                    feed["grid"] = grid[None].astype(np.float32)
                    ix = (feed["grid"][0,:,:,0].astype(np.float64)+1)*(fixture.W-1)/2
                    iy = (feed["grid"][0,:,:,1].astype(np.float64)+1)*(fixture.H-1)/2
                    expected = bilinear(x, iy, ix)
                elif op == "Resize":
                    scales = numpy_helper.to_array(model.graph.initializer[0])
                    _, _, h, w = shape(model.graph.output[0])
                    iy, ix = np.meshgrid((np.arange(h)+0.5)/scales[2]-0.5,
                                         (np.arange(w)+0.5)/scales[3]-0.5, indexing="ij")
                    expected = bilinear(x, iy, ix)
                elif op == "DepthToSpace":
                    _, _, h, w = dims
                    expected = x.reshape(1,13,2,2,h,w).transpose(0,1,4,2,5,3).reshape(1,13,2*h,2*w)
                else:
                    # Single nonzero input impulse: exact transposed convolution
                    # contribution with explicit kernel, strides and pads.
                    x.fill(0)
                    x[0,0,2,3] = 1
                    weights, bias = [numpy_helper.to_array(v) for v in model.graph.initializer]
                    expected = np.broadcast_to(bias[None,:,None,None],
                                                shape(model.graph.output[0])).copy()
                    expected[0,:,3:7,5:9] += weights[0]
                session = ort.InferenceSession(model.SerializeToString(), options,
                                               providers=["CPUExecutionProvider"])
                actual, = session.run(["y"], feed)
                self.assertEqual(actual.shape, tuple(shape(model.graph.output[0])))
                np.testing.assert_allclose(actual, expected, rtol=2e-5, atol=4e-5)

class TestCompilerOnly(unittest.TestCase):
    def adapter(self, counts):
        import midpoint
        report = {"deviceStat": [{"name": key, "nodeNum": value} for key, value in counts]}
        raw = json.dumps(report).encode()
        session = Mock(spec=["get_providers", "disable_fallback"])
        session.get_providers.return_value = [midpoint.EP, "CPUExecutionProvider"]
        ort = SimpleNamespace(SessionOptions=Mock(), InferenceSession=Mock(return_value=session),
                              get_available_providers=Mock(return_value=[midpoint.EP]))
        adapter = SimpleNamespace(ort=ort, EP=midpoint.EP, REPORT=midpoint.REPORT,
                                  bounded_read=Mock(return_value=raw), check_report=midpoint.check_report)
        report_path = Mock()
        report_path.is_symlink.return_value = False
        root = Mock()
        root.iterdir.return_value = iter(())
        root.rglob.return_value = [report_path]
        return adapter, root, session

    def test_strict_report_and_no_run(self):
        adapter, root, session = self.adapter([("all",1),("NPU",1),("CPU",0)])
        with patch.dict(os.environ, {"XLNX_ONNX_EP_REPORT_FILE": adapter.REPORT}):
            result = compile_synthetic.compile_case(b"synthetic mocked bytes", adapter, root)
        self.assertFalse(result["hardware_verified"])
        self.assertFalse(result["model_inference_run"])
        self.assertFalse(result["original_graph_qualified"])
        self.assertEqual(result["counts"]["NPU"], 1)
        _, kwargs = adapter.ort.InferenceSession.call_args
        self.assertEqual(kwargs["providers"], [adapter.EP])
        self.assertFalse(kwargs["enable_fallback"])
        self.assertFalse(kwargs["read_config_from_model"])
        self.assertEqual(kwargs["provider_options"][0]["enable_cache_file_io_in_mem"], "0")
        session.disable_fallback.assert_called_once()

    def test_mixed_or_eliminated_nodes_hold(self):
        for counts in [[("all",1),("CPU",1),("NPU",0)], [("all",0),("NPU",0)],
                       [("all",1),("NPU",1),("VITIS_EP_CPU",1)]]:
            adapter, root, _ = self.adapter(counts)
            with self.subTest(counts=counts), patch.dict(os.environ, {"XLNX_ONNX_EP_REPORT_FILE": adapter.REPORT}):
                with self.assertRaises(RuntimeError):
                    compile_synthetic.compile_case(b"synthetic mocked bytes", adapter, root)

    def test_missing_provider_before_session(self):
        adapter, root, _ = self.adapter([("all",1),("NPU",1)])
        adapter.ort.get_available_providers.return_value = ["CPUExecutionProvider"]
        with self.assertRaises(RuntimeError):
            compile_synthetic.compile_case(b"synthetic mocked bytes", adapter, root)
        adapter.ort.InferenceSession.assert_not_called()


if __name__ == "__main__":
    unittest.main()
