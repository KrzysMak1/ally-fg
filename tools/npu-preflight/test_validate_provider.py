from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from onnx import helper as h, TensorProto
import validate_provider as v


NAME = "v4_enc_ctx.onnx"
CPU = "CPUExecutionProvider"


def fixture(inputs, outputs):
    def values(items):
        return [h.make_tensor_value_info(key, TensorProto.FLOAT, shape)
                for key, shape in items]
    node = h.make_node("Fixture", [k for k, _ in inputs], [k for k, _ in outputs],
                       domain="test")
    graph = h.make_graph([node], "synthetic", values(inputs), values(outputs))
    return h.make_model(graph, opset_imports=[h.make_opsetid("test", 1)])


def mock_runtime():
    ort = Mock(__version__="1.25.0")
    ort.get_available_providers.return_value = [v.EP, CPU]
    session = ort.InferenceSession.return_value
    session.get_providers.return_value = [v.EP]
    session.get_session_options.return_value.get_session_config_entry.return_value = "1"
    session.get_provider_graph_assignment_info.return_value = [
        NS(ep_name=v.EP, get_nodes=lambda: [object()])]
    for getter, items in zip((session.get_inputs, session.get_outputs), v.ABI[NAME]):
        getter.return_value = [NS(name=k, type="tensor(float)", shape=s) for k, s in items]
    return ort, session


class TestAdmission(unittest.TestCase):
    def test_inventory(self):
        ort, _ = mock_runtime()
        v.require_provider(v.inventory(ort))
        ort.get_available_providers.return_value = [CPU]
        with self.assertRaisesRegex(ValueError, "unavailable"):
            v.require_provider(v.inventory(ort))
        ort.InferenceSession.assert_not_called()

    def test_old_version(self):
        with self.assertRaisesRegex(ValueError, "1.25"):
            v.require_provider(dict(version="1.24.0", providers=[v.EP]))

    def test_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, spec in v.ABI.items():
                (root / name).write_bytes(fixture(*spec).SerializeToString())
            self.assertEqual(list(v.read_models(root)), list(v.ABI))
            for field in ("name", "type", "shape", "order"):
                with self.subTest(field=field):
                    model = fixture(*v.ABI[NAME])
                    item = model.graph.input[0]
                    if field == "name":
                        item.name = "bad"
                    elif field == "type":
                        item.type.tensor_type.elem_type = TensorProto.FLOAT16
                    elif field == "shape":
                        item.type.tensor_type.shape.dim[2].dim_value = 255
                    else:
                        model.graph.output.reverse()
                    (root / NAME).write_bytes(model.SerializeToString())
                    with self.assertRaises(ValueError):
                        v.read_models(root)

    def test_strict_session(self):
        ort, session = mock_runtime()
        self.assertEqual(v.admit(ort, NAME, b"fixture"), 1)
        options = ort.SessionOptions.return_value
        for key in (v.STRICT, v.RECORD):
            options.add_session_config_entry.assert_any_call(key, "1")
        ort.InferenceSession.assert_called_once_with(
            b"fixture", sess_options=options, providers=[v.EP], enable_fallback=False,
            read_config_from_model=False)
        session.disable_fallback.assert_called_once()
        session.run.assert_not_called()

    def test_fallback_and_missing_assignment(self):
        ort, session = mock_runtime()
        session.get_providers.return_value = [v.EP, CPU]
        self.assertEqual(v.admit(ort, NAME, b"fixture"), 1)
        for providers in ([CPU], [CPU, v.EP], [v.EP, "OtherEP"], [v.EP, CPU, "OtherEP"]):
            session.get_providers.return_value = providers
            with self.assertRaisesRegex(ValueError, "fallback"):
                v.admit(ort, NAME, b"fixture")
        session.get_providers.return_value = [v.EP, CPU]
        for groups in ([], [NS(ep_name=CPU)], [NS(ep_name=v.EP, get_nodes=lambda: [])]):
            session.get_provider_graph_assignment_info.return_value = groups
            with self.assertRaisesRegex(ValueError, "assignment"):
                v.admit(ort, NAME, b"fixture")

    def test_session_abi(self):
        ort, session = mock_runtime()
        session.get_outputs.return_value[0].type = "tensor(double)"
        with self.assertRaisesRegex(ValueError, "output"):
            v.admit(ort, NAME, b"fixture")


if __name__ == "__main__":
    unittest.main()
