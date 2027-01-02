"""Synthetic neutral field transport tests; no model, hardware or inference."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pack_rife_reference as pack
import reference_evidence as r


class PackTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.output=self.root/'new.bin'
        self.feeds=pack.fixed_inputs()
        self.entries=[]
        for i,feed in enumerate(self.feeds):
            flow=np.full((1,4,r.H,r.W),i,dtype='<f4').tobytes()
            mask=np.full((1,1,r.H,r.W),.25*i,dtype='<f4').tobytes()
            fp=self.root/f'{i}.flow';mp=self.root/f'{i}.mask';fp.write_bytes(flow);mp.write_bytes(mask)
            self.entries.append([*r.input_key(feed),str(fp),r.digest(flow),str(mp),r.digest(mask)])

    def test_exact_roundtrip_private_output(self):
        result=pack.pack(self.output,r.MODEL,self.entries)
        raw=self.output.read_bytes()
        self.assertEqual(len(raw),r.FILE_BYTES)
        self.assertEqual(result['reference_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode),0o600)
        self.assertFalse(result['fp32_reference_provenance_verified'])
        self.assertFalse(result['output_quality_verified'])
        ref=r.load(self.output,result['reference_sha256'],r.MODEL,self.feeds)
        for i,row in enumerate(ref.records):
            self.assertEqual(row.key,tuple(self.entries[i][:2]))
            self.assertEqual(row.flow,Path(self.entries[i][2]).read_bytes())
            self.assertEqual(row.mask,Path(self.entries[i][4]).read_bytes())

    def test_exact_private_mode_even_under_restrictive_umask(self):
        previous=os.umask(0o777)
        try:
            result=pack.pack(self.output,r.MODEL,self.entries)
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode),0o600)
        self.assertEqual(r.digest(self.output.read_bytes()),result['reference_sha256'])

    def test_identity_failures_no_output(self):
        for model,entries in [('0'*64,self.entries),(r.MODEL,self.entries[:2]),
                              (r.MODEL,[self.entries[1],self.entries[0],self.entries[2]]),
                              (r.MODEL,[self.entries[0][:-1],*self.entries[1:]])]:
            with self.assertRaises((ValueError,OSError)):
                pack.pack(self.output,model,entries)
            self.assertFalse(self.output.exists())
        for index in (0,1,3,5):
            altered=[row.copy() for row in self.entries];altered[0][index]='0'*64
            with self.assertRaises((ValueError,OSError)):
                pack.pack(self.output,r.MODEL,altered)
            self.assertFalse(self.output.exists())

    def test_invalid_field_sizes_values_and_types(self):
        original=Path(self.entries[0][2]).read_bytes()
        for raw in (original[:-1],original+b'x',struct.pack('<f',float('nan'))+original[4:],
                    struct.pack('<f',384.)+original[4:]):
            file=Path(self.entries[0][2]);file.write_bytes(raw);entries=[row.copy() for row in self.entries]
            entries[0][3]=r.digest(raw)
            with self.assertRaises((ValueError,OSError)):
                pack.pack(self.output,r.MODEL,entries)
            self.assertFalse(self.output.exists())
        file=Path(self.entries[0][2]);file.write_bytes(original)
        link=self.root/'link';link.symlink_to(file);fifo=self.root/'fifo';os.mkfifo(fifo)
        for path in (link,fifo):
            entries=[row.copy() for row in self.entries];entries[0][2]=str(path)
            with self.assertRaises((ValueError,OSError)):
                pack.pack(self.output,r.MODEL,entries)
            self.assertFalse(self.output.exists())

    def test_atomic_output_failure_and_no_replace(self):
        before=set(self.root.iterdir())
        with patch.object(pack.os,'fchmod',side_effect=OSError('injected chmod failure')):
            with self.assertRaises(OSError): pack.pack(self.output,r.MODEL,self.entries)
        self.assertEqual(set(self.root.iterdir()),before)
        with patch.object(pack.os,'fsync',side_effect=OSError('injected sync failure')):
            with self.assertRaises(OSError): pack.pack(self.output,r.MODEL,self.entries)
        self.assertEqual(set(self.root.iterdir()),before)
        self.output.write_bytes(b'previous')
        with self.assertRaises(FileExistsError): pack.pack(self.output,r.MODEL,self.entries)
        self.assertEqual(self.output.read_bytes(),b'previous')
        self.assertEqual(set(self.root.iterdir()),before|{self.output})

    def test_cli_inputs_pack_and_refusal(self):
        stdout=io.StringIO()
        with redirect_stdout(stdout): self.assertEqual(pack.main(['inputs']),0)
        identities=json.loads(stdout.getvalue())
        self.assertEqual(identities['model_sha256'],r.MODEL)
        self.assertEqual([tuple(row['input_sha256']) for row in identities['pairs']],
                         [r.input_key(feed) for feed in self.feeds])
        args=['pack','--model-sha256',r.MODEL,'--output',str(self.output)]
        for entry in self.entries: args+=['--pair',*entry]
        stdout=io.StringIO()
        with redirect_stdout(stdout): self.assertEqual(pack.main(args),0)
        self.assertEqual(json.loads(stdout.getvalue())['reference_sha256'],r.digest(self.output.read_bytes()))
        with redirect_stderr(io.StringIO()),redirect_stdout(io.StringIO()): self.assertEqual(pack.main(args),1)


if __name__=='__main__': unittest.main()
