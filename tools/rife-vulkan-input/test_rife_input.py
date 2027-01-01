"""Synthetic Vulkan RIFE input parity against actual midpoint.prepare (no inference)."""
from pathlib import Path
import io
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "npu-model-port"))
import midpoint

BIN = os.environ.get("ALLY_RIFE_INPUT_FIXTURE")
SPV = os.environ.get("ALLY_RIFE_INPUT_SPV")
N = 3 * 256 * 384


def assert_validation_and_size(case, process, size):
    case.assertEqual(process.returncode, 0, process.stderr.decode(errors="replace"))
    case.assertNotIn(b"Validation Error", process.stderr)
    case.assertNotIn(b"SYNC-HAZARD", process.stderr)
    if os.environ.get("ALLY_RIFE_REQUIRE_VALIDATION") == "1":
        case.assertIn(b"validation=explicit synchronization=enabled", process.stderr)
    if len(process.stdout) != size:
        # Diagnostic only. Do not repair or accept any extra bytes. The
        # fixture produces only synthetic bytes; report a bounded printable
        # ASCII beginning to identify a misrouted loader/layer message.
        prefix = bytearray()
        for value in process.stdout[:512]:
            if value not in (9,10,13) and not 32 <= value <= 126:
                break
            prefix.append(value)
        case.fail(f"fixture stdout length {len(process.stdout)} != {size}; printable prefix={bytes(prefix)!r}")



def expected(w, h, alpha):
    y, x = np.indices((h, w), dtype=np.uint32)
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    for c in range(3):
        rgba[..., c] = (x*(11+7*c) + y*(19+13*c) + 3*x*y + (c+1)*43) & 255
    rgba[..., 3] = (x*17 + y*31 + alpha) & 255
    data = rgba.tobytes()
    stream = io.BytesIO(b"".join(midpoint.HEADER.pack(
        b"AF01RGBA", w, h, w*4, len(data), pts) + data for pts in (100, 102)))
    inputs, _ = midpoint.prepare(stream)
    assert np.array_equal(inputs["a"], inputs["b"])
    assert inputs["a"].dtype == np.float32
    return inputs["a"][0], rgba


def aligned(n, d):
    """Integer mirror only for exhaustive coordinate rounding proof."""
    if not n:
        return np.float32(0)
    e = n.bit_length() - d.bit_length()
    if (n < d << e) if e >= 0 else (n << -e < d):
        e -= 1
    shift = 23-e
    s1 = min(shift, 16)
    s2 = shift-s1
    q, r = divmod(n, d)
    for s in (s1, s2):
        a = r << s
        assert a < 2**32
        part, r = divmod(a, d)
        q = (q << s) + part
        assert q < 2**32
    if 2*r > d or (2*r == d and q & 1):
        q += 1
    return np.uint32(((e+127)<<23) + q - (1<<23)).view(np.float32)


class Coordinates(unittest.TestCase):
    def test_all_supported_coordinates_round_to_numpy(self):
        for d in (255, 383):
            # All legal extents, dispatch positions (2,620,800 coordinates).
            for extent in range(2, 4097):
                got = np.fromiter((aligned(p*(extent-1), d) for p in range(d+1)),
                                  dtype=np.float32, count=d+1)
                ref = np.linspace(0, extent-1, d+1, dtype=np.float32)
                np.testing.assert_array_equal(got, ref)


@unittest.skipUnless(BIN and SPV, "set ALLY_RIFE_INPUT_FIXTURE and ALLY_RIFE_INPUT_SPV")
class VulkanInput(unittest.TestCase):
    def run_case(self, w, h, fmt, alpha=0, spv=SPV):
        p = subprocess.run([BIN, spv, str(w), str(h), fmt, str(alpha)],
                           capture_output=True, timeout=30)
        assert_validation_and_size(self, p, N*4)
        actual = np.frombuffer(p.stdout, dtype=np.float32).reshape(3,256,384)
        self.assertTrue(np.isfinite(actual).all())
        return actual

    def assert_parity(self, actual, w, h, alpha=0):
        ref, rgba = expected(w, h, alpha)
        np.testing.assert_allclose(actual, ref, rtol=0, atol=2e-6)
        for ty, sy in ((0,0), (255,h-1)):
            for tx, sx in ((0,0), (383,w-1)):
                np.testing.assert_allclose(actual[:,ty,tx], rgba[sy,sx,:3]/255,
                                           rtol=0, atol=2e-7)
        print(f"{w}x{h}: {N} FLOAT32 values, max abs error {np.max(np.abs(actual-ref)):.9g}")

    def test_exact_rgb_bgr_and_align_corners(self):
        for w,h in ((2,2),(17,11),(384,256),(1279,719),(1920,1080),(4096,2),(2,4096)):
            with self.subTest(w=w,h=h):
                rgba = self.run_case(w,h,"rgba")
                bgra = self.run_case(w,h,"bgra")
                np.testing.assert_array_equal(rgba,bgra)
                self.assert_parity(rgba,w,h)
                self.assert_parity(bgra,w,h)

    def test_alpha_ignored(self):
        a = self.run_case(37,23,"bgra",0)
        b = self.run_case(37,23,"bgra",255)
        np.testing.assert_array_equal(a,b)
        self.assert_parity(b,37,23,255)

    def assert_mutation_detected(self, original, replacement):
        with tempfile.TemporaryDirectory() as work:
            source = (HERE / "rife_input.comp").read_text()
            self.assertIn(original, source)
            changed = Path(work)/"wrong.comp"
            changed.write_text(source.replace(original, replacement, 1))
            spv = str(Path(work)/"wrong.spv")
            subprocess.run(["glslangValidator","-V","--target-env","vulkan1.1",
                            "-o",spv,str(changed)],check=True,capture_output=True,timeout=30)
            actual = self.run_case(17,11,"bgra",spv=spv)
            ref,_ = expected(17,11,0)
            self.assertGreater(float(np.max(np.abs(actual-ref))),0.1)
            with self.assertRaises(AssertionError):
                self.assert_parity(actual,17,11)

    def test_wrong_channel_mutation_is_detected(self):
        self.assert_mutation_detected("clamp(v.r", "clamp(v.b")

    def test_wrong_coordinate_mutation_is_detected(self):
        self.assert_mutation_detected("aligned(n0.x,383u)",
                                      "float(p.x)*float(extent.x)/384.0")

    def test_reject_invalid_geometry(self):
        for w,h in ((1,2),(4097,2),(4096,4096)):
            p = subprocess.run([BIN, SPV, str(w), str(h), "rgba", "0"],
                               capture_output=True,timeout=10)
            self.assertEqual(p.returncode,2)
            self.assertEqual(p.stdout,b"")


if __name__ == "__main__":
    unittest.main()
