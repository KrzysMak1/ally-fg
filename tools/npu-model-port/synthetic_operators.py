"""Generate neutral single-op ONNX diagnostics for the pinned RIFE graph.

Synthetic fixtures only. No trained weights, inference or hardware claims.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper, shape_inference

RIFE_SHA256 = "dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24"
H, W = 256, 384

# Zero-based node indices in that exact ONNX export. Identical configurations
# are grouped, never mistaken for distinct compiler support evidence.
GRID = (
    (3, (88, 93, 162, 167, 236, 241)),
    (4, (94, 95, 168, 169, 242, 243)),
)
RESIZE = (
    (30, 15, H, W, 0.125),
    (79, 13, 32, 48, 8.0),
    (99, 24, H, W, 0.25),
    (100, 4, H, W, 0.25),
    (152, 13, 64, 96, 4.0),
    (173, 24, H, W, 0.5),
    (174, 4, H, W, 0.5),
    (226, 13, 128, 192, 2.0),
    (247, 24, H, W, 1.0),
    (248, 4, H, W, 1.0),
    (300, 13, H, W, 1.0),
)
DEPTH = (
    (78, 16, 24), (151, 32, 48), (225, 64, 96), (299, 128, 192),
)
TRANSPOSE_CONV = (
    ((17, 28), 16, 4, 128, 192),
    ((77,), 192, 52, 8, 12),
    ((150,), 128, 52, 16, 24),
    ((224,), 64, 52, 32, 48),
    ((298,), 32, 52, 64, 96),
)


def tensor(name, dimensions):
    return helper.make_tensor_value_info(name, TensorProto.FLOAT, dimensions)


def one_node(name, op, inputs, output_shape, attrs, initializers=()):
    node = helper.make_node(op, [v.name for v in inputs] + [v.name for v in initializers],
                            ["y"], **attrs)
    # Resize opset17: omit optional ROI, provide scales in the third slot.
    if op == "Resize":
        node.input[:] = ["x", "", "scales"]
    graph = helper.make_graph([node], name, inputs, [tensor("y", output_shape)],
                              initializer=list(initializers))
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)],
                              ir_version=8, producer_name="allyfg-synthetic-op-diagnostic")
    onnx.checker.check_model(model, full_check=True)
    inferred = shape_inference.infer_shapes(model, check_type=True, strict_mode=True)
    result = inferred.graph.output[0].type.tensor_type
    assert result.elem_type == TensorProto.FLOAT
    assert [d.dim_value for d in result.shape.dim] == list(output_shape)
    return model


def fixtures():
    for channels, indices in GRID:
        name = f"grid_c{channels}"
        dims = [1, channels, H, W]
        yield name, indices, one_node(
            name, "GridSample", [tensor("x", dims), tensor("grid", [1, H, W, 2])],
            dims, dict(align_corners=1, mode="bilinear", padding_mode="border"))
    for index, channels, height, width, scale in RESIZE:
        name = f"resize_node{index}"
        output = [1, channels, int(height*scale), int(width*scale)]
        scales = numpy_helper.from_array(np.array([1, 1, scale, scale], dtype=np.float32), "scales")
        yield name, (index,), one_node(
            name, "Resize", [tensor("x", [1, channels, height, width])], output,
            dict(coordinate_transformation_mode="half_pixel", mode="linear",
                 cubic_coeff_a=-0.75, nearest_mode="floor"), [scales])
    for index, height, width in DEPTH:
        name = f"depth_to_space_node{index}"
        yield name, (index,), one_node(
            name, "DepthToSpace", [tensor("x", [1, 52, height, width])],
            [1, 13, height*2, width*2], dict(blocksize=2, mode="CRD"))
    for indices, cin, cout, height, width in TRANSPOSE_CONV:
        name = f"conv_transpose_node{indices[0]}"
        # Deterministic nonzero synthetic weights, unrelated to learned RIFE.
        count = cin*cout*4*4
        weights = ((np.arange(count, dtype=np.int32) % 17 - 8).astype(np.float32)
                   / np.float32(256*cin)).reshape(cin, cout, 4, 4)
        bias = (np.arange(cout, dtype=np.float32) - cout/2) / np.float32(1024)
        yield name, indices, one_node(
            name, "ConvTranspose", [tensor("x", [1, cin, height, width])],
            [1, cout, height*2, width*2],
            dict(dilations=[1, 1], group=1, kernel_shape=[4, 4],
                 pads=[1, 1, 1, 1], strides=[2, 2]),
            [numpy_helper.from_array(weights, "weights"), numpy_helper.from_array(bias, "bias")])


def describe(value):
    tt = value.type.tensor_type
    return dict(name=value.name, dtype=TensorProto.DataType.Name(tt.elem_type),
                shape=[d.dim_value for d in tt.shape.dim])


def generate(output):
    # No overwrite, model files are created only in the explicitly new directory.
    output.mkdir()
    entries = []
    for name, indices, model in fixtures():
        data = model.SerializeToString(deterministic=True)
        filename = name + ".onnx"
        (output / filename).write_bytes(data)
        entries.append(dict(file=filename, sha256=hashlib.sha256(data).hexdigest(),
                            op=model.graph.node[0].op_type, source_node_indices=list(indices),
                            inputs=[describe(v) for v in model.graph.input],
                            outputs=[describe(v) for v in model.graph.output]))
    manifest = dict(kind="synthetic_operator_diagnostics", source_graph_sha256=RIFE_SHA256,
                    opset=17, ir_version=8, hardware_verified=False,
                    trained_weights=False, fixtures=entries)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    args = parser.parse_args()
    generate(args.output)


if __name__ == "__main__":
    main()
