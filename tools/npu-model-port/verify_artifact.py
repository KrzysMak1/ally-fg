"""Read-only verification of the known Practical-RIFE FP32 artifact; no inference."""
import argparse
from collections import Counter
import hashlib
import json
import os
import stat
import sys

MODEL_SHA256 = "dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"
MODEL_BYTES = 24249907
ARCHIVE_SHA256 = "5e123e7a9951940e607353906167a903443be4303ac091d6c6a35a43e35cf840"
EXPORTER_SHA256 = "d458a430655aa10500a887363020dad4a9c35db736c42b650dcb5e920123ae7c"
ABI = {"a": [1,3,256,384], "b": [1,3,256,384],
       "flow": [1,4,256,384], "mask": [1,1,256,384]}
OPS = dict(Mul=86, Conv=46, Max=46, Add=42, Slice=28, GridSample=12,
           Resize=11, Div=9, Concat=8, ConvTranspose=6, Transpose=6,
           DepthToSpace=4, Sigmoid=1)


def _read_pinned(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size!=MODEL_BYTES:
            raise ValueError("Wrong model extent/type")
        data=stream.read(MODEL_BYTES+1)
        after=os.fstat(fd)
        def identity(st):
            return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns
        if len(data)!=MODEL_BYTES or identity(before)!=identity(after):
            raise ValueError("Model changed during read")
        if hashlib.sha256(data).hexdigest()!=MODEL_SHA256:
            raise ValueError("Wrong model digest")
        return data


def _metadata(data):
    # Only the exact digest-selected immutable protobuf is parsed. No file
    # paths are handed to ONNX, no external data, no ORT or PyTorch import.
    import onnx
    m=onnx.load_model_from_string(data)
    g=m.graph
    if (m.ir_version!=8 or [(x.domain,x.version) for x in m.opset_import]!=[("",17)]
            or (m.producer_name,m.producer_version)!=("pytorch","2.8.0")
            or m.functions or m.training_info or g.sparse_initializer):
        raise ValueError("Unexpected artifact graph properties")
    for nodes,names in ((g.input,("a","b")),(g.output,("flow","mask"))):
        if tuple(x.name for x in nodes)!=names:
            raise ValueError("Unexpected artifact ABI names")
        for v in nodes:
            if v.type.WhichOneof("value")!="tensor_type":raise ValueError("Unexpected artifact tensor")
            tensor=v.type.tensor_type
            if (tensor.elem_type!=onnx.TensorProto.FLOAT or
                    any(d.WhichOneof("value")!="dim_value" for d in tensor.shape.dim) or
                    [d.dim_value for d in tensor.shape.dim]!=ABI[v.name]):
                raise ValueError("Unexpected artifact tensor shape/type")
    if (len(g.initializer)!=321 or len({t.name for t in g.initializer})!=321
            or Counter(t.data_type for t in g.initializer)!={onnx.TensorProto.FLOAT:209,onnx.TensorProto.INT64:112}
            or any(t.data_location!=onnx.TensorProto.DEFAULT or t.external_data for t in g.initializer)):
        raise ValueError("Unexpected artifact initializer metadata")
    primitive={onnx.AttributeProto.INTS,onnx.AttributeProto.INT,onnx.AttributeProto.STRING,onnx.AttributeProto.FLOAT}
    if (Counter(n.op_type for n in g.node)!=OPS or any(n.domain or
            any(a.type not in primitive for a in n.attribute) for n in g.node)):
        raise ValueError("Unexpected artifact operator metadata")
    return dict(ir_version=8,opset=17,producer="pytorch",producer_version="2.8.0",
                tensor_dtype="FP32",abi=ABI,operator_counts=OPS,embedded_initializer_count=321)


def inspect(path,expected_sha256):
    # No arbitrary caller-supplied digest can authorize another model. The
    # caller independently selects the precise documented development pin.
    if type(expected_sha256) is not str or expected_sha256!=MODEL_SHA256:
        raise ValueError("Explicit supported model digest required")
    metadata=_metadata(_read_pinned(path))
    return dict(status="pinned_rife_model_metadata_only",model_sha256=MODEL_SHA256,
                model_bytes=MODEL_BYTES,artifact_metadata=metadata,
                documented_source="hzwer/Practical-RIFE 4.22 lite",documented_source_license="MIT",
                documented_archive_sha256=ARCHIVE_SHA256,documented_exporter_sha256=EXPORTER_SHA256,
                publisher_signature_verified=False,source_provenance_independently_verified=False,
                compiler_admission_verified=False,model_inference_run=False,
                npu_only_verified=False,hardware_verified=False,live_pipeline_verified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",required=True)
    parser.add_argument("--expected-sha256",required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(inspect(args.model,args.expected_sha256),sort_keys=True,indent=2))
    except Exception:
        print("HOLD: pinned RIFE artifact verification failed",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":sys.exit(main())
