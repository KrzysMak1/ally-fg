import unittest
from unittest.mock import patch

import probe

EP = probe.EP
CPU = "CPUExecutionProvider"


def kernel(provider):
    return {"cat": "Node", "name": "test_kernel_time", "args": {"provider": provider}}


class GateTests(unittest.TestCase):
    def setUp(self):
        self.available = self.enterContext(patch.object(probe.ort, "get_available_providers",
                                                        return_value=[EP, CPU]))

    def test_allowed_registration(self):
        for providers in ([EP], [EP, CPU]):
            with self.subTest(providers=providers), patch.object(probe.ort, "InferenceSession") as ctor:
                session = ctor.return_value
                session.get_providers.return_value = providers
                self.assertIs(probe.create_session("test.onnx"), session)
                options = ctor.call_args.args[1]
                self.assertEqual(options.get_session_config_entry("session.disable_cpu_ep_fallback"), "1")
                self.assertTrue(options.enable_profiling)
                ctor.assert_called_once_with("test.onnx", options, providers=[EP],
                                             enable_fallback=False, read_config_from_model=False)
                session.disable_fallback.assert_called_once_with()
                self.assertEqual(probe.check_profile([kernel(EP)]), 1)

    def test_missing_ep(self):
        self.available.return_value = [CPU]
        with patch.object(probe.ort, "InferenceSession") as ctor:
            with self.assertRaises(SystemExit):
                probe.create_session("test.onnx")
            ctor.assert_not_called()

    def test_constructor_failure_no_retry(self):
        # Exercise the real ORT Python constructor up to native session creation.
        with patch.object(probe.ort.InferenceSession, "_create_inference_session",
                          side_effect=RuntimeError("compiler failure")) as create:
            with self.assertRaisesRegex(RuntimeError, "compiler failure"):
                probe.create_session("test.onnx")
            create.assert_called_once()
            self.assertEqual(create.call_args.args[0], [EP])

    def test_invalid_registration(self):
        for providers in ([], [CPU], [CPU, EP], [EP, "Other"], [EP, CPU, "Other"]):
            with self.subTest(providers=providers), patch.object(probe.ort, "InferenceSession") as ctor:
                ctor.return_value.get_providers.return_value = providers
                with self.assertRaises(RuntimeError):
                    probe.create_session("test.onnx")
                ctor.return_value.run.assert_not_called()

    def test_invalid_profile(self):
        missing = kernel(EP)
        missing["args"].clear()
        for events in ([], [kernel(CPU)], [kernel(EP), kernel(CPU)], [kernel(EP), missing],
                       [kernel(EP), kernel("Unknown")], [kernel(EP), dict(kernel(CPU), name="assignment")]):
            with self.subTest(events=events), self.assertRaises(RuntimeError):
                probe.check_profile(events)
