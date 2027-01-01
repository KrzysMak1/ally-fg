import io
import json
import unittest
from unittest.mock import Mock, patch

import numpy as np
import dualpyr_pipeline as p


def frame(n):
    return np.full((256, 384, 4), n, np.uint8)


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.sessions = {}
        for name in p.v.ABI:
            session = Mock()
            session.get_providers.return_value = [p.v.EP, "CPUExecutionProvider"]
            session.run.side_effect = self.run_model
            self.sessions[name] = session
        with patch.object(p, "_sessions", return_value=self.sessions):
            self.pipe = p.Pipeline(".", trust_linux_contexts=True)

    def run_model(self, names, feed):
        name = {1: p.ENC, 6: p.COARSE, 11: p.REF}[len(feed)]
        inputs, outputs = p.v.ABI[name]
        self.assertEqual(list(feed), [k for k, _ in inputs])
        self.assertEqual(names, [k for k, _ in outputs])
        result = [np.zeros(shape, np.float32) for k, shape in outputs]
        if name == p.ENC:
            n = self.sessions[name].run.call_count
            for a in result:
                a.fill(n)
            result[0] += np.arange(96, dtype=np.float32)
        elif name == p.COARSE:
            self.assertTrue(np.all(feed["alpha_8"] == .5))
            result[0][0, ::2] = np.arange(1, 5, dtype=np.float32)[:, None, None] / 16
            for a in result[1:]:
                a[..., 1] = 4
        else:
            self.assertTrue(np.all(feed["alpha_4"] == .5))
            result[0][0] = np.arange(8)[:, None, None]
            result[1][0] = np.arange(8, 12)[:, None, None]
        return result

    def test_three_frames_and_layout(self):
        self.assertEqual(self.pipe.push(1, 5, frame(1)), ("primed", None, None))
        self.assertFalse(self.sessions[p.COARSE].run.called)
        status, pair, packed = self.pipe.push(1, 6, frame(2))
        self.assertEqual((status, pair), ("ready", (5, 6)))
        self.assertEqual(packed.shape, (3, 128, 192, 4))
        self.assertEqual(packed.dtype, np.dtype("<f2"))
        self.assertEqual(packed.strides, (196608, 1536, 8, 2))
        np.testing.assert_array_equal(packed[:, 0, 0].ravel(), np.arange(12))
        coarse = self.sessions[p.COARSE].run.call_args.args[1]
        self.assertEqual([a.flat[0] for a in coarse.values()], [1, 1, 2, 1, 2, .5])
        ref = self.sessions[p.REF].run.call_args.args[1]
        self.assertEqual([a.flat[0] for a in list(ref.values())[:6]], [1, 2, 2, 4, 4, 6])
        self.assertEqual(ref["w1b"][0, 0, 0, -1], 97)
        self.assertEqual(ref["c_in"][0, 0, 0, 1], 1)
        for key in ("ctx_in", "ui_4"):
            np.testing.assert_array_equal(ref[key][0, 0, 0, :4], [0, 0, 4, 4])
        self.pipe.push(1, 7, frame(3))
        coarse = self.sessions[p.COARSE].run.call_args.args[1]
        self.assertEqual([a.flat[0] for a in coarse.values()], [1, 2, 3, 2, 3, .5])
        self.assertEqual(self.sessions[p.ENC].run.call_count, 3)

    def test_reset_static_cut_and_stale(self):
        self.pipe.push(0, 1, frame(0))
        self.assertEqual(self.pipe.push(0, 1, frame(0))[0], "stale")
        for i in range(2, 12):
            self.assertEqual(self.pipe.push(0, i, frame(0))[0], "static")
        self.assertEqual(self.sessions[p.ENC].run.call_count, 1)
        self.assertEqual(self.pipe.push(0, 12, frame(255)), ("cut", (1, 12), None))
        self.pipe.push(0, 13, frame(254))
        coarse = self.sessions[p.COARSE].run.call_args.args[1]
        self.assertEqual(coarse["f8_m1"].flat[0], 2)
        self.assertEqual(self.pipe.push(1, 0, frame(254))[0], "primed")
        self.pipe.reset()
        self.assertIsNone(self.pipe.features)

    def test_channels_and_pitch(self):
        padded = np.zeros((256, 400, 4), np.uint8)
        padded[:, :, :] = [255, 128, 0, 255]
        self.pipe.push(0, 1, padded[:, :384])
        np.testing.assert_allclose(self.pipe.previous[0, :, 0, 0], [0, 128 / 255, 1])

    def test_bounds_and_failure_do_not_advance(self):
        with self.assertRaises(ValueError):
            self.pipe.push(1, 0, frame(0)[:, :-1])
        self.pipe.push(1, 1, frame(0))
        bad = [np.full(shape, np.nan, np.float32) for _, shape in p.v.ABI[p.REF][1]]
        self.sessions[p.REF].run.side_effect = [bad]
        with self.assertRaisesRegex(ValueError, "ab_out"):
            self.pipe.push(1, 2, frame(1))
        self.assertEqual(self.pipe.frame_id, 1)
        self.sessions[p.ENC].get_providers.return_value = ["CPUExecutionProvider"]
        with self.assertRaisesRegex(ValueError, "provider"):
            self.pipe.push(1, 2, frame(1))

    def test_grid_math(self):
        a = np.array([[[[0, 4], [8, 12]]]], np.float32)
        np.testing.assert_array_equal(p._up(a)[0, 0], [[0, 1, 3, 4], [2, 3, 5, 6],
                                                       [6, 7, 9, 10], [8, 9, 11, 12]])
        flow = np.full((2, 2, 2), 1 / 32, np.float32)
        np.testing.assert_array_equal(p._warp(a, flow)[0, 0], [[6, 8], [10, 12]])
        np.testing.assert_array_equal(p._warp(a, -flow)[0, 0], [[0, 2], [4, 6]])

    def test_rust_half_edge_cases(self):
        ab = np.zeros((1, 8, 128, 192), np.float32)
        ab[0, :4, 0, 0] = [1 + 2**-11, -(2**-15), 70000, -0.]
        bits = p._pack(ab, ab[:, :4]).view("<u2")
        np.testing.assert_array_equal(bits[0, 0, 0], [0x3c01, 0x8100, 0x7bff, 0x8000])

    def test_synthetic_entry_point(self):
        argv = ["dualpyr_pipeline.py", "--models", ".", "--run-trusted-linux-contexts"]
        with patch.object(p, "_sessions", return_value=self.sessions), \
             patch.object(p.sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(p.main(), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["hardware_execution"], "unverified")
        self.assertEqual([f["status"] for f in result["frames"]], ["primed", "ready", "ready"])
        self.assertEqual([s.run.call_count for s in self.sessions.values()], [3, 2, 2])

    def test_opt_in(self):
        with self.assertRaisesRegex(ValueError, "trust"):
            p.Pipeline(".")


if __name__ == "__main__":
    unittest.main()
