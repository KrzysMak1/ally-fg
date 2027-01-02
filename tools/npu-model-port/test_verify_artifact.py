"""Neutral file tests: no trained graph execution or weight fixtures."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import verify_artifact as v


class TestArtifact(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_wrong_expected_digest_refuses_before_read(self):
        with patch.object(v,"_read_pinned") as read:
            for digest in (None,"a"*64,v.MODEL_SHA256.upper(),True):
                with self.assertRaises(ValueError):v.inspect(self.root/"absent",digest)
            read.assert_not_called()

    def test_wrong_file_extent_and_special_types_refuse_before_parse(self):
        short=self.root/"short";short.write_bytes(b"not a model")
        link=self.root/"link";link.symlink_to(short)
        fifo=self.root/"fifo";os.mkfifo(fifo)
        with patch.object(v,"_metadata") as parse:
            for path in (short,link,fifo,self.root,self.root/"missing"):
                with self.assertRaises((ValueError,OSError)):v.inspect(path,v.MODEL_SHA256)
            parse.assert_not_called()

    def test_exact_extent_wrong_hash_refuses_before_parse(self):
        bad=self.root/"bad"
        with bad.open("wb") as stream:stream.truncate(v.MODEL_BYTES)
        with patch.object(v,"_metadata") as parse:
            with self.assertRaises(ValueError):v.inspect(bad,v.MODEL_SHA256)
            parse.assert_not_called()

    def test_neutral_exact_file_read_and_same_size_change_refusal(self):
        data=b"neutral immutable bytes";path=self.root/"local";path.write_bytes(data)
        digest=hashlib.sha256(data).hexdigest()
        with patch.object(v,"MODEL_BYTES",len(data)),patch.object(v,"MODEL_SHA256",digest):
            self.assertEqual(v._read_pinned(path),data)
            path.write_bytes(b"!"+data[1:])
            with self.assertRaises(ValueError):v._read_pinned(path)

    def test_neutral_metadata_does_not_match(self):
        from onnx import helper,TensorProto
        a=helper.make_tensor_value_info("a",TensorProto.FLOAT,[1,3,256,384])
        b=helper.make_tensor_value_info("b",TensorProto.FLOAT,[1,3,256,384])
        flow=helper.make_tensor_value_info("flow",TensorProto.FLOAT,[1,4,256,384])
        mask=helper.make_tensor_value_info("mask",TensorProto.FLOAT,[1,1,256,384])
        g=helper.make_graph([],"neutral",[a,b],[flow,mask])
        m=helper.make_model(g,ir_version=8,opset_imports=[helper.make_opsetid("",17)],
            producer_name="pytorch",producer_version="2.8.0")
        with self.assertRaises(ValueError):v._metadata(m.SerializeToString())

    def test_metadata_success_does_not_mint_runtime_authority(self):
        with patch.object(v,"_read_pinned",return_value=b"neutral"),patch.object(v,"_metadata",return_value={}):
            result=v.inspect(self.root/"absent",v.MODEL_SHA256)
        for key in ("publisher_signature_verified","source_provenance_independently_verified",
                    "compiler_admission_verified","model_inference_run","hardware_verified",
                    "npu_only_verified","live_pipeline_verified"):
            self.assertIs(result[key],False)


if __name__=="__main__":unittest.main()
