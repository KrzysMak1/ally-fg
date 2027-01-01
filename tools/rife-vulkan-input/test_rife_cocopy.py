"""Synthetic ordinary CPU-Vulkan co-copy parity; no FOREIGN/stock lease."""
import os
import subprocess
import unittest
import numpy as np
from test_rife_input import expected, N

BIN = os.environ.get("ALLY_RIFE_COCOPY_FIXTURE")
SPV = os.environ.get("ALLY_RIFE_INPUT_SPV")


@unittest.skipUnless(BIN and SPV, "set ALLY_RIFE_COCOPY_FIXTURE and ALLY_RIFE_INPUT_SPV")
class NativeAndReduced(unittest.TestCase):
    def test_exact_native_and_fp32_same_command(self):
        for w, h in ((2, 2), (17, 11), (384, 256), (1279, 719), (1920, 1080)):
            for alpha in (0, 255):
                with self.subTest(w=w, h=h, alpha=alpha):
                    p = subprocess.run([BIN, SPV, str(w), str(h), "bgra", str(alpha)],
                                       capture_output=True, timeout=30)
                    self.assertEqual(p.returncode, 0, p.stderr.decode(errors="replace"))
                    self.assertIn(b"type=4", p.stderr)  # VkPhysicalDeviceType CPU
                    self.assertNotIn(b"Validation Error", p.stderr)
                    self.assertNotIn(b"SYNC-HAZARD", p.stderr)
                    size = w*h*4
                    self.assertEqual(len(p.stdout), size+N*4)
                    ref, rgba = expected(w, h, alpha)
                    self.assertEqual(p.stdout[:size], rgba[..., [2,1,0,3]].tobytes())
                    actual = np.frombuffer(p.stdout[size:], dtype="<f4").reshape(3,256,384)
                    self.assertTrue(np.isfinite(actual).all())
                    np.testing.assert_allclose(actual, ref, rtol=0, atol=2e-6)
                    print(f"{w}x{h} alpha={alpha}: {size} exact BGRA bytes; FP32 max abs {np.max(np.abs(actual-ref)):.9g}")
