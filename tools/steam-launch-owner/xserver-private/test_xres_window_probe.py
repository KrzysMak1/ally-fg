"""Neutral wire structure/receipt tests; no actual display launch."""
import os
import struct
import unittest

import xres_window_probe as probe
from setup_wire import SyntheticChallenge


class XResWireTests(unittest.TestCase):
    def test_exact_pinned_xres_reply_and_reject_wrong_fields(self):
        head = bytearray(32)
        struct.pack_into("<I", head, 8, 1)
        body = struct.pack("<IIII", 0x100000, 2, 4, 123)
        self.assertEqual(probe.parse_xres(head, body), (0x100000, 123))
        for bad in ((0, 2, 4, 123), (0x100000, 1, 4, 123),
                    (0x100000, 2, 1, 123), (0x100000, 2, 4, 0)):
            with self.assertRaises(ValueError):
                probe.parse_xres(head, struct.pack("<IIII", *bad))

    def test_sealed_fixture_auth_exact_record(self):
        challenge = SyntheticChallenge()
        fd = challenge.sealed_authority(42)
        try:
            self.assertTrue(probe.sealed_cookie(fd) == challenge._synthetic_cookie)
        finally:
            os.close(fd)
        fd = challenge.sealed_authority(43)
        try:
            with self.assertRaises(ValueError):
                probe.sealed_cookie(fd)
        finally:
            os.close(fd)

    def test_setup_resource_window_identity(self):
        fixed = struct.pack("<IIIIHH8B4x", 1, 0x100000, 0xfffff, 0, 3,
                            4096, 1, 1, 0, 0, 32, 32, 8, 255)
        pix = struct.pack("BBB5x", 24, 32, 32)
        screen = struct.pack("<IIIIIHHHHHHIBBBB", 1, 2, 0xffffff, 0, 0,
                             320, 240, 100, 75, 1, 1, 3, 0, 0, 24, 1)
        depth = struct.pack("<BBH4x", 24, 0, 1)
        visual = struct.pack("<IBBHIII4x", 3, 4, 8, 256, 0xff0000, 0xff00, 0xff)
        body = fixed+b"abc\0"+pix+screen+depth+visual
        self.assertEqual(probe.setup_identity(body), (1, 0x100001, 0x100000, 0xfffff))
        with self.assertRaises(ValueError):
            probe.setup_identity(body[:-1])


if __name__ == "__main__":
    unittest.main()
