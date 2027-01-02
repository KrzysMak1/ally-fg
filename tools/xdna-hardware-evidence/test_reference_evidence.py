"""Neutral arithmetic and transport fixtures; no model, vendor runtime or XDNA."""
import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock

import numpy as np
import qualify_rife as q
import reference_evidence as r


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'reference.bin'
        self.midpoint = Mock(np=np, H=256, W=384)
        self.feeds = q.pairs(self.midpoint, 2)
        self.flow = np.zeros((1, 4, 256, 384), dtype='<f4')
        self.mask = np.full((1, 1, 256, 384), .5, dtype='<f4')
        # Construct the independently specified file format, not a production encoder.
        self.raw = (struct.pack('<8s32sIII', b'RIFREF01', bytes.fromhex(q.PINNED_MODEL), 256, 384, 3) +
                    b''.join(hashlib.sha256(feed['a'].astype('<f4', copy=False).tobytes()).digest() +
                             hashlib.sha256(feed['b'].astype('<f4', copy=False).tobytes()).digest() +
                             self.flow.tobytes() + self.mask.tobytes() for feed in self.feeds))

    def load(self, raw=None):
        raw = self.raw if raw is None else raw
        self.path.write_bytes(raw)
        return r.load(self.path, hashlib.sha256(raw).hexdigest(), q.PINNED_MODEL, self.feeds)

    def test_numeric_fields_and_digest(self):
        ref = self.load()
        self.flow[:, 0] = 2
        self.mask[:] = .25
        captured = r.capture(self.feeds[1], self.flow, self.mask)
        # Actual fields are retained independent of later vendor-buffer reuse.
        self.flow[:] = 0; self.mask[:] = .5
        result = r.compare(ref, [captured])
        row = result['measured_pairs'][0]
        self.assertEqual(row['input_a_sha256'], hashlib.sha256(self.feeds[1]['a'].tobytes()).hexdigest())
        self.assertEqual(row['flow_abs_error'], dict(samples=4*256*384, max=2., mean=.5, p50=0., p95=2., p99=2.))
        self.assertEqual(row['mask_abs_error'], dict(samples=256*384, max=.25, mean=.25, p50=.25, p95=.25, p99=.25))
        self.assertFalse(result['fp32_reference_provenance_verified'])
        self.assertFalse(result['output_quality_verified'])
        self.assertFalse(result['thresholds_applied'])
        self.assertEqual(result['reference_sha256'], hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(row['reference_pair'], 1)

    def test_invalid_reference_format_and_tensor_values(self):
        header = struct.calcsize('<8s32sIII'); payload = header + 64
        variants = [self.raw[:-1], self.raw+b'x', b'WRONG001'+self.raw[8:],
                    self.raw[:8]+bytes(32)+self.raw[40:], self.raw[:header]+bytes(32)+self.raw[header+32:],
                    self.raw[:payload]+struct.pack('<f',float('nan'))+self.raw[payload+4:],
                    self.raw[:payload]+struct.pack('<f',384.)+self.raw[payload+4:]]
        mask_start = payload + 4*256*384*4
        variants.append(self.raw[:mask_start]+struct.pack('<f',1.01)+self.raw[mask_start+4:])
        for raw in variants:
            with self.subTest(length=len(raw)):
                with self.assertRaises((ValueError, OSError)):
                    self.load(raw)

    def test_bad_hash_symlink_fifo_and_wrong_input(self):
        self.path.write_bytes(self.raw)
        with self.assertRaises(ValueError):
            r.load(self.path, '0'*64, q.PINNED_MODEL, self.feeds)
        link = self.path.with_name('link'); link.symlink_to(self.path)
        fifo = self.path.with_name('fifo'); os.mkfifo(fifo)
        for path in (link, fifo):
            with self.assertRaises((ValueError, OSError)):
                r.load(path, hashlib.sha256(self.raw).hexdigest(), q.PINNED_MODEL, self.feeds)
        changed = dict(a=np.zeros_like(self.feeds[0]['a']), b=self.feeds[0]['b'])
        with self.assertRaises(ValueError):
            r.load(self.path, hashlib.sha256(self.raw).hexdigest(), q.PINNED_MODEL, [changed,*self.feeds[1:]])
        ref = self.load()
        with self.assertRaises(ValueError):
            r.compare(ref, [r.capture(changed, self.flow, self.mask)])

    def test_bad_actual_output_and_count(self):
        ref = self.load()
        for flow,mask in ((self.flow.astype(np.float64), self.mask), (self.flow[:, :3], self.mask),
                          (np.full_like(self.flow, np.inf),self.mask), (self.flow,np.full_like(self.mask,-.01))):
            with self.assertRaises(ValueError):
                r.capture(self.feeds[0],flow,mask)
        with self.assertRaises(ValueError): r.compare(ref, [])
        item = r.capture(self.feeds[0],self.flow,self.mask)
        with self.assertRaises(ValueError): r.compare(ref, [item]*33)
        with self.assertRaises(ValueError): r.compare(ref, [item]) # wrong first measured order
        with self.assertRaises(ValueError): r.compare(r.Reference(ref.sha256,ref.records*2),[item])


if __name__ == '__main__': unittest.main()
