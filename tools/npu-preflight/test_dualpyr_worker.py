import contextlib
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np
import dualpyr_worker as w


def request(frame=8, gen=5):
    return w.HEADER.pack(b"AFGP", 1, 1, 393216, gen, frame, 0) + bytes(393216)


class Fragmented(io.BytesIO):
    def readinto(self, data):
        return super().readinto(data[:1537])

    def write(self, data):
        return super().write(data[:901])


class TestWorker(unittest.TestCase):
    def exchange(self, raw, replies, expected=0):
        source, sink = Fragmented(raw), Fragmented()
        pipeline = Mock()
        pipeline.push.side_effect = replies
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(w.serve(source, sink, lambda: pipeline), expected)
        return sink.getvalue(), pipeline

    def test_status_and_texture_layout(self):
        data = np.zeros((3, 128, 192, 4), "<f2")
        data[:, 0, 0, 0] = [1, 2, 3]
        replies = [("primed", None, None), ("static", (8, 9), None),
                   ("cut", (8, 10), None), ("stale", None, None),
                   ("ready", (10, 11), data)]
        result, pipeline = self.exchange(b"".join(request(i) for i in [8, 9, 10, 9, 11]), replies)
        self.assertEqual(len(result), 5 * 36 + 589824)
        for i, pair in enumerate([(8, 8), (8, 9), (8, 10), (9, 9), (10, 11)]):
            self.assertEqual(w.HEADER.unpack_from(result, i * 36),
                             (b"AFGP", 1, i + 2, 589824 if i == 4 else 0, 5, *pair))
        self.assertEqual([result[180+i:182+i].hex() for i in (0, 196608, 393216)],
                         ["003c", "0040", "0042"])
        self.assertEqual(pipeline.push.call_args.args[2].shape, (256, 384, 4))

    def test_invalid_record(self):
        raw = request()
        for invalid in (raw[:1], raw[:35], raw[:-1], raw[:36]):
            self.assertEqual(self.exchange(invalid, [], 1)[0], w.ERROR)
        for index in (0, 4, 6, 8, 11, 28):
            bad = bytearray(raw)
            bad[index] ^= 255
            reply, pipeline = self.exchange(bad, [], 1)
            self.assertEqual(reply, w.ERROR)
            pipeline.push.assert_not_called()

    def test_boundary_and_count(self):
        self.assertEqual(self.exchange(b"", [])[0], b"")
        with patch.object(w, "MAX_FRAMES", 1):
            replies = [("primed", None, None)]
            ok, _ = self.exchange(request(), replies)
            self.assertEqual(self.exchange(request() + b"x", replies, 1)[0], ok + w.ERROR)

    def test_bad_output(self):
        for bad in [np.full((3, 128, 192, 4), np.inf, "<f2"),
                    np.zeros((3, 128, 192, 4), ">f2"), np.zeros(1)]:
            self.assertEqual(self.exchange(request(), [("ready", (7, 8), bad)], 1)[0], w.ERROR)
        for reply in [("static", (8, 9), None), RuntimeError("failed")]:
            self.assertEqual(self.exchange(request(), [reply], 1)[0], w.ERROR)

    def test_admission_before_read(self):
        source, sink = Mock(), io.BytesIO()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(w.serve(source, sink, Mock(side_effect=ValueError())), 1)
        source.readinto.assert_not_called()
        self.assertEqual(sink.getvalue(), w.ERROR)

    def test_real_pipes_with_mocked_pipeline(self):
        code = """
import os, dualpyr_worker as w, dualpyr_pipeline as p
class Fixture:
    def __init__(self, directory, trust_linux_contexts):
        assert trust_linux_contexts
        os.write(1, b'native diagnostic')
    def push(self, gen, current, frame):
        assert gen == 5 and current == 8 and frame[0,0,0] == 0
        return 'primed', None, None
p.Pipeline = Fixture
raise SystemExit(w.main())
"""
        proc = subprocess.run([sys.executable, "-B", "-c", code, "--models", ".",
                               "--run-trusted-linux-contexts"], cwd=Path(__file__).parent,
                              input=request(), capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, w.HEADER.pack(b"AFGP", 1, 2, 0, 5, 8, 8))
        self.assertIn(b"native diagnostic", proc.stderr)


if __name__ == "__main__":
    unittest.main()
