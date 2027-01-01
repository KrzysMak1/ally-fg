"""Inspect local ONNX top-level graphs with the Python onnx package.

python3 inspect_context.py model.onnx [other.onnx ...]
Up to 16 regular files of 64 MiB each. No execution, external data reads or portability proof. Exit 1 on parse errors.
Schema: https://onnxruntime.ai/docs/execution-providers/EP-Context-Design.html
"""
import argparse
import json
import os
import stat
from pathlib import Path
import sys

try:
    import onnx
    from google.protobuf.message import DecodeError
except ImportError as exc:
    sys.exit(f"Python onnx package required: {exc}")


MAX_BYTES = 64 * 1024 * 1024
MAX_MODELS = 16


def schema(value):
    kind = value.type.WhichOneof("value")
    result = dict(name=value.name, kind=kind)
    if kind == "tensor_type":
        tensor = value.type.tensor_type
        shape = None
        if tensor.HasField("shape"):
            shape = [getattr(dim, dim.WhichOneof("value") or "", None)
                     for dim in tensor.shape.dim]
        result.update(dtype=onnx.TensorProto.DataType.Name(tensor.elem_type),
                      shape=shape)
    return result


def context(node):
    attrs = {a.name: a for a in node.attribute}
    if len(attrs) != len(node.attribute):
        raise ValueError("duplicate EPContext attributes")
    for key, field in (("source", "s"), ("embed_mode", "i"),
                       ("ep_cache_context", "s")):
        if key in attrs and not attrs[key].HasField(field):
            raise ValueError(f"invalid EPContext {key}")
    mode = attrs["embed_mode"].i if "embed_mode" in attrs else 1
    if mode not in (0, 1):
        raise ValueError("unsupported embed_mode")
    source = attrs["source"].s.decode() if "source" in attrs else None
    # Never interpret the payload as code, a path or printable text.
    has_data = "ep_cache_context" in attrs and bool(attrs["ep_cache_context"].s)
    storage = ("embedded" if mode else "external") if has_data else "absent"
    return dict(domain=node.domain, name=node.name, source=source,
                embed_mode=mode, mode_defaulted="embed_mode" not in attrs,
                storage=storage, inputs=list(node.input), outputs=list(node.output))


def read_model(path):
    # Avoid waiting on a FIFO before we can check the open descriptor.
    def opener(name, flags):
        return os.open(name, flags | os.O_NONBLOCK | os.O_NOCTTY)

    with open(path, "rb", opener=opener, buffering=0) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("expected a regular file")
        if info.st_size > MAX_BYTES:
            raise ValueError("model exceeds 64 MiB")
        data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("model exceeds 64 MiB")
        if len(data) != info.st_size:
            raise ValueError("short read or model size changed")
    # Parse only the bytes we checked, without resolving external tensors.
    return onnx.ModelProto.FromString(data)


def inspect(path):
    model = read_model(path)
    if not model.HasField("graph") or not model.ir_version:
        raise ValueError("missing ONNX graph or IR version")
    graph = model.graph
    return dict(ir_version=model.ir_version, producer=model.producer_name,
                opsets=[dict(domain=o.domain, version=o.version)
                        for o in model.opset_import],
                inputs=[schema(v) for v in graph.input],
                outputs=[schema(v) for v in graph.output],
                node_count=len(graph.node),
                contexts=[context(n) for n in graph.node if n.op_type == "EPContext"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", type=Path)
    reports = []
    paths = parser.parse_args().models
    if len(paths) > MAX_MODELS:
        parser.error(f"at most {MAX_MODELS} models allowed")
    for path in paths:
        try:
            reports.append(dict(file=str(path), **inspect(path)))
        except (OSError, DecodeError, ValueError) as exc:
            reports.append(dict(file=str(path), error=str(exc)))
    print(json.dumps(dict(scope="top-level graph", executed=False,
                          portability="unverified", models=reports), indent=2))
    return int(any("error" in r for r in reports))


if __name__ == "__main__":
    sys.exit(main())
