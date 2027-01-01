import io
import os
import sys
import time
import unittest
from unittest.mock import Mock, patch

import frame_stream as fs


class Stream(unittest.TestCase):
    def test_roundtrip(self):
        out = io.BytesIO()
        fs.fixture(fs.Writer(out.write, 3), 3)
        frames = list(fs.records(io.BytesIO(out.getvalue()), 3))
        self.assertEqual([f[2] for f in frames], [0, 16666666, 33333333])
        self.assertNotEqual(frames[0][3], frames[1][3])
        self.assertEqual(out.getvalue()[:8], b"AF01RGBA")
        self.assertEqual(len(out.getvalue()), 3 * (32 + 9216))

    def test_padding(self):
        out = io.BytesIO()
        send = fs.Writer(out.write, 1)
        send(b"!abcdSECRETefgh", 1, 2, 10, "RGBA", 5, 1)
        self.assertEqual(list(fs.records(io.BytesIO(out.getvalue()), 1)),
                         [(1, 2, 5, b"abcdefgh")])
        with self.assertRaises(ValueError):
            send(b"abcd", 1, 1, 4, "RGBA", 6)

    def test_invalid(self):
        fields = [b"AF01", b"RGBA", 1, 1, 4, 4, 0]
        valid = fs.HEADER.pack(*fields) + b"abcd"
        for i, bad in enumerate([b"AF02", b"BGRA", 0, 4097, 3, 2**32-1, 2**64-1]):
            values = fields.copy()
            values[i] = bad
            with self.assertRaisesRegex(ValueError, "invalid|unsupported|PTS"):
                list(fs.records(io.BytesIO(fs.HEADER.pack(*values)), 1))
        huge = fs.HEADER.pack(b"AF01", b"RGBA", 4096, 4096, 16384, 2**26, 0)
        with self.assertRaisesRegex(ValueError, "payload"):
            list(fs.records(io.BytesIO(huge), 1))
        for size in range(len(valid)):
            with self.assertRaisesRegex(ValueError, "truncated"):
                list(fs.records(io.BytesIO(valid[:size]), 1))
        for count in (0, 1, 2, 121):
            with self.assertRaises(ValueError):
                list(fs.records(io.BytesIO(valid * 2), count))

    def test_stalled_pipe(self):
        r, w = os.pipe()
        try:
            os.set_blocking(w, False)
            with self.assertRaises(TimeoutError):
                fs.pipe_write(w, bytes(2**21), time.monotonic() + 0.02)
        finally:
            os.close(w)
            os.close(r)

    def test_one_session(self):
        gi = Mock()
        gst = gi.repository.Gst
        gst.SECOND = 10**9
        pipeline = gst.parse_launch.return_value
        sink = pipeline.get_by_name.return_value
        samples = [Mock(), Mock()]
        sink.emit.side_effect = samples
        info = gi.repository.GstVideo.VideoInfo.new_from_caps.return_value
        info.width = info.height = 1
        info.finfo.name = "RGBA"
        gi.repository.GstVideo.buffer_get_video_meta.return_value = None
        info.stride, info.offset = [4], [0]
        for i, sample in enumerate(samples):
            buf = sample.get_buffer.return_value
            buf.pts = i
            buf.map.return_value = True, Mock(data=b"abcd")
        out = io.BytesIO()
        with patch.dict(sys.modules, {"gi": gi, "gi.repository": gi.repository}), \
                patch.object(fs.probe, "capture", side_effect=lambda read: read(7, ("path", "1"))) as session:
            fs.probe.live(lambda deadline: fs.Writer(out.write, 2), 2, 1)
        session.assert_called_once()
        for sample in samples:
            sample.get_buffer.return_value.unmap.assert_called_once()
        pipeline.set_state.assert_called_with(gst.State.NULL)
        self.assertEqual(len(list(fs.records(io.BytesIO(out.getvalue()), 2))), 2)
