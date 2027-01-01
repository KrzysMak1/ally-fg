"""Offline Practical-RIFE 4.22 lite export and FP32 reference checks only."""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import onnx
from onnx import helper, TensorProto
import onnxruntime as ort
import torch
import torch.nn.functional as F

ZIP_SHA = "5e123e7a9951940e607353906167a903443be4303ac091d6c6a35a43e35cf840"
H, W = 256, 384
ABI = {"a": 3, "b": 3, "flow": 4, "mask": 1}
BF16 = set("Add Concat Conv ConvTranspose DepthToSpace Div GridSample Max Mul Resize Sigmoid Slice Transpose".split())
y, x = torch.meshgrid(torch.linspace(-1, 1, H), torch.linspace(-1, 1, W), indexing="ij")
GRID = torch.stack((x, y))[None]
HALF = torch.tensor([W-1, H-1]).float().reshape(1, 2, 1, 1) / 2


def warp(frame, flow):
    grid = (GRID + flow / HALF).permute(0, 2, 3, 1)
    return F.grid_sample(frame, grid, mode="bilinear", padding_mode="border", align_corners=True)


def load(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != ZIP_SHA:
        raise ValueError("Expected unmodified official 4.22 lite ZIP")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        source = archive.read("train_log/IFNet_HDv3.py").decode()
        weights = archive.read("train_log/flownet.pkl")
    # Only the reviewed, digest-pinned module. Substitute its external warp import.
    namespace = {"warp": warp, "__name__": "lite"}
    exec(compile(source.replace("from model.warplayer import warp", ""), "IFNet_HDv3.py", "exec"), namespace)
    net = namespace["IFNet"]()
    state = torch.load(io.BytesIO(weights), weights_only=True, map_location="cpu")
    net.load_state_dict({k.removeprefix("module."): v for k, v in state.items()
                         if not k.startswith(("module.teacher.", "module.caltime."))}, strict=True)
    return net.eval()


class Midpoint(torch.nn.Module):
    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, a, b):
        flows, logits, _ = self.net(torch.cat((a, b), 1))
        return flows[-1], logits.sigmoid()


def prepare(model):
    graph = model.graph
    nodes = list(graph.node)
    del graph.node[:]
    for i, node in enumerate(nodes):
        if node.op_type == "Constant":
            value = helper.get_attribute_value(node.attribute[0])
            value.name = node.output[0]
            graph.initializer.append(value)
        elif node.op_type == "LeakyRelu":
            alpha = helper.get_attribute_value(node.attribute[0])
            if not 0 <= alpha <= 1:
                raise ValueError(alpha)
            slope, scaled = f"slope{i}", f"scaled{i}"
            graph.initializer.append(helper.make_tensor(slope, TensorProto.FLOAT, [], [alpha]))
            graph.node.append(helper.make_node("Mul", [node.input[0], slope], [scaled]))
            graph.node.append(helper.make_node("Max", [node.input[0], scaled], node.output))
        else:
            graph.node.append(node)
    onnx.checker.check_model(model, full_check=True)
    for tensors, names in [(graph.input, ["a", "b"]), (graph.output, ["flow", "mask"])]:
        if [v.name for v in tensors] != names:
            raise ValueError("ABI names")
        for v in tensors:
            t = v.type.tensor_type
            if t.elem_type != TensorProto.FLOAT or [d.dim_value for d in t.shape.dim] != [1, ABI[v.name], H, W]:
                raise ValueError(v)
    counts = Counter(n.op_type for n in graph.node)
    if set(counts) - BF16:
        raise ValueError(f"Unreviewed operators: {counts}")
    return counts


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.suffix != ".onnx":
        parser.error("Use a new .onnx path")
    torch.set_num_threads(2)
    torch.manual_seed(422)
    net = load(args.archive)
    a = torch.rand(1, 3, H, W)
    b = a.roll(6, 3)
    buf = io.BytesIO()
    torch.onnx.export(Midpoint(net).eval(), (a, b), buf, opset_version=17, dynamo=False,
                      input_names=["a", "b"], output_names=["flow", "mask"])
    model = onnx.load_from_string(buf.getvalue())
    counts = prepare(model)
    data = model.SerializeToString()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(data, options, providers=["CPUExecutionProvider"])
    errors = []
    for left, right in [(a, b), (a, a), (b, a)]:
        flows, logits, merged = net(torch.cat((left, right), 1))
        flow, mask = map(torch.from_numpy, session.run(None, {"a": left.numpy(), "b": right.numpy()}))
        rgb = warp(left, flow[:, :2]) * mask + warp(right, flow[:, 2:]) * (1-mask)
        row = {}
        for name, actual, expected, limit in [
                ("flow", flow, flows[-1], .01), ("mask", mask, logits.sigmoid(), .002),
                ("rgb", rgb, merged[-1], .01)]:
            row[name] = float((actual-expected).abs().max())
            if not np.isfinite(row[name]) or row[name] > limit:
                raise ValueError(row)
        errors.append(row)
    with args.output.open("xb") as file:
        file.write(data)
    print(json.dumps(dict(sha256=hashlib.sha256(data).hexdigest(), ops=counts,
                          fp32_max_abs=errors, npu_verified=False), indent=2))


if __name__ == "__main__":
    main()
