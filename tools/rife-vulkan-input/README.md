# RIFE input GPU conversion (offscreen diagnostic)

The portable RIFE midpoint model uses a different preprocessing contract from
DualPyr's Stage4 4-tap BGRA8 downscale. This standalone compute diagnostic
does not alter that shader, NPU admission, capture, or display. It does not
perform inference or supply a CPU model fallback.

The reference is [midpoint.py](../npu-model-port/midpoint.py), `pairs()`
(base 436a1c6b, blob 6130b2c541da5216e50acddef229c289ff9c4d1e):
AF01 contiguous RGBA8 bytes, aligned corners `linspace(0, extent-1, output)`
rounded to FLOAT32, two-row bilinear interpolation, RGB only, division by 255,
clipping and contiguous NCHW `[1,3,256,384]` FLOAT32. The shader specializes
this size and produces a 1,179,648-byte storage-buffer tensor (one contiguous
plane each R/G/B). Binding 0 must be a level-0 single-layer identity-component
**UNORM** color view, either `VK_FORMAT_B8G8R8A8_UNORM` or
`VK_FORMAT_R8G8B8A8_UNORM`. Both formats return logical RGB from
`texelFetch`; physical byte order differs but shader components do not.
An sRGB view would apply nonlinear transfer and is not compatible. Alpha is
ignored. The sender must admit source extents 2..4096, max 32 MiB at 4 B/pixel,
and a valid source image/layout/synchronization. No intermediate UNORM
quantization or four-tap box filter occurs.

Exact integer numerator/denominator coordinate rounding uses two bounded
<=16-bit remainder stages, yielding IEEE binary32 nearest-even via bit
construction without shaderInt64 or relying on device float division accuracy.
The Python test mirrors the coordinate algorithm and checks all 2,620,800
admitted extent/output-axis coordinate combinations against NumPy.
Manual texelFetch bilinear interpolation avoids hardware filtering fraction
precision. UNORM samples are already normalized; its weighted float arithmetic
need not be bit-identical to CPU interpolation before dividing by 255.
Tests require absolute error <=2e-6 for all 294,912 model input elements, <=2e-7
at source corners, exact same tensor for both byte layouts and alpha mutations.
Any device missing the threshold is not qualified.

## Reproduce with software Vulkan, not actual ROG hardware

Dependencies: C11 compiler + Vulkan headers/loader, Vulkan 1.1 driver,
glslangValidator, spirv-val, Python NumPy and ONNX Runtime for importing the
existing reference module (no model/session/Run). Run from this directory:

```sh
glslangValidator -V --target-env vulkan1.1 -o /tmp/rife-input.spv rife_input.comp
spirv-val --target-env vulkan1.1 /tmp/rife-input.spv
cc -std=c11 -Wall -Wextra -Werror fixture.c -lvulkan -lm -o /tmp/rife-input-fixture
ALLY_RIFE_INPUT_FIXTURE=/tmp/rife-input-fixture \
ALLY_RIFE_INPUT_SPV=/tmp/rife-input.spv \
python3 -B -m unittest -v test_rife_input
```

For software-only validation select a trusted local Mesa lavapipe ICD manifest
via `VK_DRIVER_FILES` or `VK_ICD_FILENAMES`. Enable installed
`VK_LAYER_KHRONOS_validation` and synchronization validation when available;
the fixture itself prints device and type to stderr. On the fixture's
stdout only deterministic synthetic tensor bytes are emitted to the local test.
It has no input file/desktop capture path. The Python oracle uses actual
`midpoint.prepare` on synthetic AF01 pairs, not another independently
invented resize. Fixtures include tiny/odd/asymmetric/native dimensions,
identity size, extreme permitted axes, exact corners, RGB vs BGR, independent
alpha changes, wrong-channel and wrong-coordinate shader mutations, and invalid
geometry. No source pixels other than generated neutral fixtures are read.

Image memory is device-local optimal-tiling; host-visible coherent upload and
storage-buffer allocations with explicit transfer→compute and compute→host
barriers; fence completion before host readback. A NaN sentinel catches
untouched output. No CPU work represents inference. This is diagnostic only;
real imported DMA-BUF UNORM view compatibility, explicit synchronization,
hardware format/modifier support, per-frame deadlines, GPU→NPU transfer,
actual XDNA model execution and end-to-end frame pacing remain unqualified.

### Ordinary caller-owned native + reduced co-copy (CPU Vulkan only)

Compile the same synthetic fixture with `-DALLY_RIFE_COCOPY` and set
`ALLY_RIFE_COCOPY_FIXTURE` to that executable, along with the exact existing
RIFE input SPIR-V path. The default fixture remains tensor-only. Co-copy
requires a CPU Vulkan physical device (Lavapipe), adds transfer source usage
to the ordinary caller-owned optimal image, uploads synthetic BGRA bytes,
then transitions GENERAL for both transfer read and compute shader read.
It records native packed copy and exact 24×16 RIFE dispatch in one command,
with two host buffer barriers (transfer/compute write→host read). After the
actual fence and command pool reset it compares byte-exact native BGRA and
FP32 CPU `midpoint.prepare` reference, including varying alpha. Fixture
stdout is synthetic native bytes followed by the fixed FP32 tensor, and
never real capture. Enable `VK_LAYER_KHRONOS_validation` plus
`VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT` in the test.

This qualification is for an ordinary uploaded local image only. It does
not exercise FOREIGN ownership, imported acquire/release semaphores,
source lease or pre-handoff/backend reservation, stock Gamescope, physical
GPU/XDNA or external model; the actual early private compound owner remains
inactive. The fixture uses a bounded fence wait solely to verify its own
software result, not a live scheduling mechanism.

For validation-enabled fixture runs set `ALLY_RIFE_REQUIRE_VALIDATION=1`.
The fixture explicitly enables the Khronos validation layer and synchronization
validation through `VkValidationFeaturesEXT`, installs a debug-utils messenger
for instance creation/destruction and a persistent messenger for the run, and
routes all diagnostic messages (including loader/info/warning) to stderr.
Errors and synchronization hazards fail the fixture; no diagnostic bytes are
removed from stdout, whose length and synthetic tensor/native content remain
strict. On a length mismatch, tests fail and report only a bounded printable
ASCII prefix to diagnose a broken output channel. CI does not rely on the
layer's version-dependent default logging destination. The legacy explicit
`VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation` environment is also recognized.
