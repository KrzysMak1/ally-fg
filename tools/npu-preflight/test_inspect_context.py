import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from onnx import helper as h, TensorProto


class TestInspector(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def model(self, op, **attrs):
        domain = "com.microsoft" if op == "EPContext" else ""
        node = h.make_node(op, ["x"], ["y"], domain=domain, **attrs)
        x, y = [h.make_tensor_value_info(name, TensorProto.FLOAT, ["N", 3, None])
                for name in ("x", "y")]
        graph = h.make_graph([node], "fixture", [x], [y])
        model = h.make_model(graph, opset_imports=[h.make_opsetid(domain, 1)])
        path = self.root / (op + ".onnx")
        path.write_bytes(model.SerializeToString())
        return path

    def run_cli(self, *paths, code=0):
        script = Path(__file__).with_name("inspect_context.py")
        result = subprocess.run([sys.executable, script, *paths],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertNotIn("hidden_payload", result.stdout)
        data = json.loads(result.stdout)
        self.assertFalse(data["executed"])
        self.assertEqual(data["portability"], "unverified")
        return data["models"]

    def test_embedded(self):
        path = self.model("EPContext", source="SyntheticEP",
                          ep_cache_context=b"hidden_payload")
        node = self.run_cli(path)[0]["contexts"][0]
        self.assertEqual(node["source"], "SyntheticEP")
        self.assertTrue(node["mode_defaulted"])
        self.assertEqual(node["storage"], "embedded")

    def test_external_reference_never_required(self):
        path = self.model("EPContext", embed_mode=0, ep_cache_context="missing.bin")
        self.assertEqual(self.run_cli(path)[0]["contexts"][0]["storage"], "external")

    def test_ordinary(self):
        report = self.run_cli(self.model("Identity"))[0]
        self.assertEqual(report["contexts"], [])
        self.assertEqual(report["opsets"], [{"domain": "", "version": 1}])
        self.assertEqual(report["inputs"][0]["shape"], ["N", 3, None])
        self.assertEqual(report["outputs"][0]["dtype"], "FLOAT")

    def test_errors_do_not_hide_other_results(self):
        bad = self.root / "bad.onnx"
        bad.write_bytes(b"\\xff")
        reports = self.run_cli(self.root / "absent", bad,
                               self.model("EPContext", embed_mode=2),
                               self.model("Identity"), code=1)
        self.assertEqual(["error" in r for r in reports], [True, True, True, False])


if __name__ == "__main__":
    unittest.main()
