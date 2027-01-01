import io
import os
import struct
import unittest
from unittest.mock import patch

import numpy as np
import qualification_pipe as q


def motion(a, b, w=1280):
    flow = np.zeros((1, 4, 256, 384), np.float32)
    flow[0, :, 0, 0] = [1, -2, 3, -4]
    mask = np.full((1, 1, 256, 384), .75, np.float32)
    return q.m.MotionV1(w, 720, a, b, flow, mask)


class PipeTests(unittest.TestCase):
    def setUp(self):
        self.sink = io.BytesIO()
        self.run = self.enterContext(patch.object(q.m, "midpoints"))
        self.run.return_value = (motion(7, 10), motion(10, 14))
        self.expected = [(1280, 720, 7, 10), (1280, 720, 10, 14)]

    def emit(self):
        q.send("unused", io.BytesIO(), self.sink, 2)
        return self.sink.getvalue()

    def test_roundtrip(self):
        data = self.emit()
        self.assertEqual(len(data), 8+2*(24+1966080))
        first, second = q.receive(io.BytesIO(data), self.expected)
        self.assertEqual(second[0], self.expected[1])
        self.assertEqual(struct.unpack_from("<8f", first[1]), (1, -2, 3, -4, 0, 0, 0, 0))
        self.assertEqual(struct.unpack_from("<f", first[2]), (.75,))
        self.run.assert_called_once()

    def test_invalid(self):
        data = self.emit()
        for bad in (b"", b"BAD!"+data[4:], b"RQ01"+struct.pack("<I", 33),
                    data[:-1], data+b"x", data[:32]+struct.pack("<f", np.nan)+data[36:],
                    data[:-4]+struct.pack("<f", 1.1)):
            with self.assertRaises(ValueError):
                q.receive(io.BytesIO(bad), self.expected)
        with self.assertRaises(ValueError):
            q.receive(io.BytesIO(data), self.expected[::-1])

    def test_no_partial_release(self):
        for late in (motion(11, 14), motion(10, 14, 640), motion(10, 11)):
            self.run.return_value = motion(7, 10), late
            with self.assertRaises(ValueError):
                self.emit()
        self.run.side_effect = RuntimeError("mixed profile")
        with self.assertRaises(RuntimeError):
            self.emit()
        self.assertEqual(self.sink.getvalue(), b"")

    def test_pipe(self):
        r, w = os.pipe()
        with os.fdopen(r, "rb") as source:
            with self.assertRaises(ValueError):
                q.private_pipe(r)
            with q.private_pipe(w) as sink:
                sink.write(b"ok")
            self.assertEqual(source.read(), b"ok")
