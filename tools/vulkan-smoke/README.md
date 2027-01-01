# Headless Vulkan shader smoke test

This is a small standalone native Vulkan C test fixture using the **actual**
compiled Ally-FG vertex, copy and downscale shaders. It requires no NPU model,
game or window system. It exercises separate texture/sampler descriptors,
BGRA8 UNORM textures/attachments, the shared Params UBO (including mode
at byte offset 8), a positive-height viewport, a three-vertex fullscreen
triangle, explicit transfer and shader-read image layouts, render-pass
dependencies, draw, queue submission, fence wait, and host readback.

It is deliberately separate from the Rust application and is not a permanent
runtime backend. Do not feed untrusted SPIR-V into this test: use outputs
of the validated offline build in [tools/vulkan-shaders](../vulkan-shaders).

## Run on CachyOS / Arch Linux

Requirements: a C11 compiler, Vulkan headers/loader, and a working Vulkan
ICD. In addition to the shader compilation dependencies, Arch's packages are
`gcc`, `vulkan-headers`, `vulkan-icd-loader`; use the relevant hardware ICD
(e.g. `vulkan-radeon`) or the CPU software ICD `vulkan-swrast`. Optional
`vulkan-validation-layers` enables API validation.

From the repository root:

```sh
python3 tools/vulkan-shaders/compile_shaders.py --output /tmp/ally-fg-shaders
cc -std=c11 -O2 -Wall -Wextra -Werror -pedantic \
    tools/vulkan-smoke/smoke.c -lvulkan -o /tmp/ally-fg-vulkan-smoke
/tmp/ally-fg-vulkan-smoke /tmp/ally-fg-shaders

ALLY_FG_SMOKE_BIN=/tmp/ally-fg-vulkan-smoke \
ALLY_FG_SMOKE_SHADERS=/tmp/ally-fg-shaders \
python3 -m unittest discover -s tools/vulkan-smoke -v
```

With a validation layer already installed, you can opt into it:

```sh
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation \
    /tmp/ally-fg-vulkan-smoke /tmp/ally-fg-shaders
```

The smoke fixture chooses the first enumerated Vulkan 1.1+ graphics device
with required BGRA8 optimal-image features and reports its name, type and API
version. To select a specific **installed** ICD, point `VK_DRIVER_FILES` at
its actual JSON manifest; use `VK_LOADER_DEBUG=layer` to check that requested
validation layers load. The fixture does not install dependencies, change
system configuration, set global environment variables, or require elevated
permissions. A driver without the required host-coherent and device-local
memory types fails the test rather than silently dropping the readback.

## Test coverage and observed result

Two asymmetric distinct 768 × 512 synthetic BGRA8 inputs are uploaded. HUD,
split mode and frame graph are off. Both real-frame paths are tested by
setting uMode=2 (A) and uMode=1 (B). Every BGRA lane of every output pixel
must match the selected source, except alpha, which the copy shader sets to
255. This catches frame-selection, channel-order, orientation, and viewport
coverage errors. The 384 × 256 downscale pass is checked against the exact
2 × 2 average of input A, including alpha, with at most one LSB of allowed
UNORM rounding error. It uses the original four-tap math.

Actual Mesa 25.0.7 lavapipe/llvmpipe CPU software Vulkan result, LLVM 19.1.7,
Vulkan API 1.4.305, with Khronos validation layer 1.4.309 enabled:

```text
PASS ps_copy frame A: 393216 pixels (max channel error 0)
PASS ps_copy frame B: 393216 pixels (max channel error 0)
PASS ps_downscale: 98304 pixels (max channel error 0)
```

All 884,736 pixels matched, with no validation errors in the observed log.
The negative integration tests reject a missing shader, malformed SPIR-V
header, missing driver, and an intentionally changed (yet validly compiled)
shader that selects the wrong frame. The latter must fail real pixel
comparison, demonstrating that the test checks more than successful API calls.

If the two environment variables are not set, Python reports skipped tests:
that is not a passing GPU execution qualification. The changed-shader test
also requires the shader toolchain from the preceding build on PATH.

This is **software Vulkan execution evidence**, not benchmarking or
qualification on AMD Radeon/RDNA3.5, AMD XDNA NPU, CachyOS Game Mode, HDR,
VRR, real frame capture, the interpolation or extrapolation pixel shaders,
or compositor presentation. It proves an initial native Vulkan
upload/render/readback contract, not actual frame generation.
