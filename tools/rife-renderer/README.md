# RIFE lite native Vulkan composition

Separate **GPU composition only** for the exported
[Practical-RIFE 4.22 lite midpoint](../npu-model-port). This is not a motion
estimator, a model implementation, a CPU/GPU inference fallback, or a
complete frame generation application. Production must receive model
outputs from a physically verified AMD XDNA NPU; keep interpolation
disabled when NPU evidence or valid fields are unavailable. No model weights
or upstream model code are present in this directory.

## Distinct renderer ABI

The exported model returns little-endian float32 NCHW
`flow[1,4,256,384]` and `mask[1,1,256,384]`. Ax/Ay/Bx/By are backward
gather offsets in **model pixels**. Mask is already sigmoid and weights
frame A; frame B receives `1-mask`. This model has one fixed midpoint,
not arbitrary interpolation phase. Do not apply DualPyr half-flow,
softmax/logit processing, or textures from its separate ABI.

Fragment entry `main` uses the existing validated positive-height fullscreen
`vs_main` and the following set 0 descriptor layout (no UBO):

| Binding | Vulkan descriptor | Image/view format | Extent |
| --- | --- | --- | --- |
| 0 | sampled image | B8G8R8A8_UNORM, native A | native W × H |
| 1 | sampled image | B8G8R8A8_UNORM, native B | native W × H |
| 2 | sampled image | R32G32B32A32_SFLOAT, packed Ax/Ay/Bx/By | 384 × 256 |
| 3 | sampled image | R32_SFLOAT, A weight | 384 × 256 |
| 7 | sampler | normalized linear, clamp-to-edge, LOD 0 | — |

The host must validate matching A/B/output extents (both axes ≥2), the
fixed model field extents and actual image formats, valid tightly packed
texture byte sizes, metadata, NPU provenance, and a positive-height
viewport starting at origin. Native BGRA8 inputs need sampled-image and
linear-filter support, the output requires color-attachment support;
all uploaded images also need transfer-destination support and output
needs transfer-source support for diagnostic readback. The model
float32 images require sampled-image support but **not** linear-filter
support: shader model interpolation uses samplerless integer texel
fetches, not hardware filtering of model fields. Only native A/B use the
linear sampler. Preserve channel order and color encoding explicitly;
raw RGBA sources need a B/R swap for this BGRA8 path.

Math (vector operations are componentwise):

```text
p         = native fragment center - (0.5, 0.5)
nativeLast = (W-1, H-1)
modelLast  = (383, 255)
g         = clamp(p * modelLast / nativeLast, 0, modelLast)
ab        = bilinear(flow, g)
m         = bilinear(mask, g)
scale     = nativeLast / modelLast
qa        = clamp(p + ab.xy * scale, 0, nativeLast)
qb        = clamp(p + ab.zw * scale, 0, nativeLast)
uvA       = (qa + 0.5) / (W, H)
uvB       = (qb + 0.5) / (W, H)
output    = (m * sample(A, uvA) + (1-m) * sample(B, uvB), alpha=1)
```

These formulas implement `GridSample` bilinear border clamp with aligned
corners. Normalized UV uses texel centers; model-grid interpolation uses
`W-1/H-1`, never the half-pixel resize convention. There is no final residual.

## Pack external model tensors without inference

`pack_fields.py` is an offline byte-format conversion and validation helper,
not an NPU verifier. It checks lengths, finite fields and sigmoid mask values
in [0,1], rejecting implausible |flow| > 1,000,000 model pixels to avoid
nonfinite arithmetic in the compositor. The threshold is a defensive
renderer limit, not a claim about a learned model's accuracy. The caller
must separately validate actual typed tensor shapes and NPU provenance;
exact raw byte lengths alone cannot establish either.

```sh
python3 tools/rife-renderer/pack_fields.py \
    --flow flow.nchw --mask mask.nchw --output /tmp/packed-rife
```

The new directory contains `flow.rgba32f` (1,572,864 bytes, little-endian
interleaved per texel), `mask.r32f` (393,216 bytes, unchanged), and a hash
manifest. Its provenance field is explicitly false. No data are invented
or recomputed by this utility.

## Build and genuine offscreen Vulkan test

From the repository root, use the same tool prerequisites as the
[shader compiler](../vulkan-shaders) and [C Vulkan smoke](../vulkan-smoke):
Python, glslang with `GL_EXT_samplerless_texture_functions`, SPIRV-Tools,
C11 compiler, Vulkan headers/loader, and an appropriate Vulkan ICD.

```sh
python3 tools/vulkan-shaders/compile_shaders.py --output /tmp/ally-vertex
python3 tools/rife-renderer/compile_rife.py --output /tmp/rife-shaders
cc -std=c11 -O2 -Wall -Wextra -Werror -pedantic \
    tools/rife-renderer/rife_smoke.c -lvulkan -lm -o /tmp/rife-smoke
/tmp/rife-smoke /tmp/ally-vertex /tmp/rife-shaders

ALLY_RIFE_SMOKE_BIN=/tmp/rife-smoke \
ALLY_RIFE_VERTEX_DIR=/tmp/ally-vertex \
ALLY_RIFE_FRAGMENT_DIR=/tmp/rife-shaders \
python3 -m unittest discover -s tools/rife-renderer -v
```

Use fresh output directories. Both compiler scripts validate SPIR-V and
check the entry point/descriptor interface. For deterministic software
execution and synchronization diagnostics, select a locally installed
lavapipe ICD using its `VK_DRIVER_FILES` JSON manifest and enable the
installed `VK_LAYER_KHRONOS_validation` layer with
`VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation` and
`VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT`.

The C test reuses the sibling smoke's basic Vulkan context, resource
allocation, and upload helpers (including its initial BGRA8/RGBA16F device
selection). Its own pipeline, descriptors and float32 fields are entirely
separate. That inherited RGBA16F capability test is a fixture requirement,
not a RIFE shader requirement. An independent native runtime should
select the actual RIFE format features above. The smoke's reference
implementation and synthetic fields are only a test oracle.

Observed Mesa 25.0.7 lavapipe/llvmpipe (LLVM 19.1.7, Vulkan API 1.4.305)
result with Khronos validation/synchronization layer enabled:

```text
PASS RIFE model mask A: 384x256, 98304 pixels (max channel error 0)
PASS RIFE model mask B: 384x256, 98304 pixels (max channel error 0)
PASS RIFE model midpoint: 384x256, 98304 pixels (max channel error 1)
PASS RIFE model shifted: 384x256, 98304 pixels (max channel error 1)
PASS RIFE native shifted: 768x512, 393216 pixels (max channel error 1)
PASS RIFE native varying fields: 641x361, 231401 pixels (max channel error 1)
PASS RIFE native corners: 2x2, 4 pixels (max channel error 0)
```

In total 1,017,837 pixels passed with a maximum UNORM channel difference
of one code value. Varying flow/mask fields exercise noninteger model-grid
positions, and forward/backward displacements exercise border clamp.
The Python test suite additionally creates raw NCHW fixture planes,
runs the packing CLI, feeds the resulting files to the Vulkan fixture,
and checks the varying/corner cases through actual GPU readback. It
rejects malformed or nonfinite model fields, invalid sigmoid weights,
descriptor drift, and validly compiled incorrect shaders with reversed
gather direction or half-pixel rather than aligned-corner resampling.
If Vulkan test environment variables or shader tools are missing, tests
are explicitly skipped, not qualified by that run.

This is software Vulkan execution evidence only. No physical AMD,
actual NPU output or BF16 accuracy, model-side input resampling,
learned visual quality, actual game capture, presentation, HDR/VRR,
or latency/performance claims follow from these tests.
