# Synthetic RIFE operator compiler diagnostics

This is a **developer-only**, neutral fixture generator for the export with
SHA-256 `dc99be65bf93c0b93d00007257f4f41d56b1db6138ecec7af236b5cb6b97af24`.
No learned weights are loaded or included. The original model and its
admission hash are not modified. No inference fallback or gaming feature
is enabled.

AMD's [operator table in the Ryzen AI 1.9 documentation](https://ryzenai.docs.amd.com/en/latest/ops_support.html)
describes 1.8-era broad BF16 coverage, not every attribute/shape combination.
All 13 operator types of the 305-node graph appear in its BF16 column.
The following **22 unique configurations** represent 33 node instances;
repeated configurations are deduplicated.

| Operator | Case count | Configuration |
|---|---:|---|
| GridSample | 2 | 6 nodes each for C3 and C4; [1,C,256,384] input/output and [1,256,384,2] grid; bilinear, border, aligned corners |
| Resize | 11 | exact channels/extents/scales; linear half-pixel, five downscales, three upscales and three identity scales |
| DepthToSpace | 4 | CRD, block 2, 52 to 13 channels; exact four input extents |
| ConvTranspose | 5 | six original node instances (two identical encoder shapes); exact channels/extents, group1, kernel4×4, stride2, pads1, dilation1 |

The model files consist of one standard ONNX operator each, IR 8, opset 17,
static FLOAT32 data tensors and synthetic deterministic ConvTranspose weights
and bias. Grid inputs are variable, not constant. These are isolated compiler
diagnostics; within-network optimizations, operator combinations, memory
constraints, precision and partitioning may differ. Even success on all
fixtures cannot establish compatibility of the real graph.

Generate files on demand using a trusted offline Python environment with
ONNX and NumPy (see the [export prerequisites](README.md)):

```sh
python tools/npu-model-port/synthetic_operators.py --output /tmp/rife-op-fixtures
```

The output must be a new directory. Each generated ONNX is checked and the
manifest identifies file digests, tensor ABI and the zero-based source node
indices represented. Do not commit generated models or the manifest.

## Explicit local AMD compiler diagnostic

This is intentionally optional. Use only a verified local Ryzen AI SDK
environment with matching XRT/driver and ONNX/NumPy. See
[AMD runtime preparation](../xdna-cachyos-runtime) and the official
[model compilation guide](https://ryzenai.docs.amd.com/en/latest/modelrun.html).
AMD compiles during VitisAI session creation. The wrapper regenerates one
selected synthetic model in memory, never loads the original RIFE graph,
uses a new private cache, requires strictly NPU-only compiler assignment
before reporting, disables CPU EP assignment/retry and does not call
`session.run`.

```sh
export XLNX_ONNX_EP_REPORT_FILE=vitisai_ep_report.json
/path/to/vendor/venv/bin/python tools/npu-model-port/compile_synthetic.py \
  --case grid_c3 --compile-trusted-sdk
```

Use the manifest filename without `.onnx` as the case name. The case and
report hashes and compiler counts are printed; the cache is removed.
Each invocation compiles a separate fixture. Use a parent-side timeout as
appropriate; the native compiler has no proven internal time bound.
Missing VitisAI, missing/ambiguous reports, CPU/VITIS_EP_CPU placement or
zero reported nodes return HOLD. An identity Resize might be optimized
away (zero nodes); that is not proof of compiler rejection or NPU support.
A successful compiler-only diagnostic is not inference, numerical quality,
physical NPU evidence or original model admission. No installed AMD
compiler was executed during development.

## Neutral tests

```sh
cd tools/npu-model-port
python -B -m unittest -v test_synthetic_operators
# Optional metadata-only consistency check against your existing exact export:
RIFE_PINNED_GRAPH=/path/to/lite.onnx python -B -m unittest -v test_synthetic_operators
```

Tests check static ONNX metadata and deterministic bytes, all 22 neutral
CPU ORT outputs against independent NumPy operator references, and strict
mocked compiler-report handling. The optional graph check reads only the
pinned local graph and compares exact operator attributes, shapes and static
Resize scales; it never runs the trained model or reads any original model
archive. CPU ORT in these tests is an offline reference, not a production
model backend. Actual device-side qualification remains the separate
[full-model gate](../xdna-hardware-evidence/QUALIFY-RIFE.md).

Do not change the pinned RIFE model just because a fixture returns HOLD.
First diagnose the exact compiler constraint, then review any equivalent
ONNX rewrite with offline numerical equivalence and new explicit digest,
before repeating the real AMD compiler and full-model gates.
