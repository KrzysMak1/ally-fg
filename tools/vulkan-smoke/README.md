# Headless Vulkan shader smoke test

This is a small standalone native Vulkan C test fixture using the **actual**
compiled Ally-FG vertex, copy, downscale, extrapolation and dual-layer
interpolation shaders. It requires no NPU model,
game or window system. It exercises separate texture/sampler descriptors,
BGRA8 UNORM textures/attachments, RGBA16F flow/logit textures, the shared
Params UBO (mode at byte offset 8, alpha at 24, flags at 44), a positive-height viewport, a three-vertex fullscreen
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
with required BGRA8 and RGBA16F optimal-image features and reports its name, type and API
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

The motion cases use distinct smooth low-frequency frames and their
2 × 2-average downscaled copies (bindings 5=B and 6=A), such that thin-HUD
lock and ghost suppression do not alter the analytical expected pixels.
The synthetic model outputs use actual 192 × 128 RGBA16F sampled images
(bindings 2, 3 and 4), with exact IEEE binary16 lane encodings and linear
clamp-to-edge sampling. In all motion cases FG is enabled through uFlags=2.

| Case | Constant flow/logits and phase | Analytical reference |
| --- | --- | --- |
| Extrapolation zero motion | Zero flow, alpha=0.5 | Frame B |
| Extrapolation displacement | A0=(0.25,-0.125), alpha=0.5 | B at (+32,-16) pixels, exact clamp and smoothstep edge fade |
| Four-tap endpoints and midpoint | Zero flow/logits, alpha=0 / 0.5 / 1 | A / arithmetic mean / B |
| Four-tap unequal logits | Zero flow, [0,-0.5,0,-0.5], alpha=0.5 | B weight exp(-1)/(1+exp(-1)) ≈ 0.26894, remaining weight A; all four taps active |
| Four-tap single B0 tap | Logits [-8,-8,+8,-8], alpha=0.5, B0=(0.5,-0.25) | A at (+64,-32) pixels, clamp at borders |
| Four-tap single A1 tap | Logits [-8,+8,-8,-8], alpha=0.5, A1=(-0.25,0.125) | B at (-32,+16) pixels, clamp at borders |

The nonwinning logit lanes in the last two cases are below the original
0.005 tap cutoff. The CPU reference uses known integer-center displacements,
the independently calculated unequal-logit ratio, and the smoothstep edge
rule; motion output alpha is 255. Every case compares every channel with
at most one LSB allowed for UNORM rounding. These fixtures deliberately
isolate the shader math from HUD heuristics; complex flow fields, ghost
suppression, HUD/graph/menu drawing and native float16 execution are not
tested by them.

Actual Mesa 25.0.7 lavapipe/llvmpipe CPU software Vulkan result, LLVM 19.1.7,
Vulkan API 1.4.305, with Khronos validation layer 1.4.309 enabled:

```text
PASS ps_copy frame A: 393216 pixels (max channel error 0)
PASS ps_copy frame B: 393216 pixels (max channel error 0)
PASS ps_downscale: 98304 pixels (max channel error 0)
PASS ps_extrap zero motion: 393216 pixels (max channel error 0)
PASS ps_extrap shifted: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap zero motion alpha 0: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap zero motion alpha 0.5: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap zero motion alpha 1: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap unequal logits: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap shifted B0: 393216 pixels (max channel error 0)
PASS ps_dualpyr_4tap shifted A1: 393216 pixels (max channel error 0)
```

All 4,030,464 pixels across 11 draw/readback cases matched, with no
validation errors in the observed log. Seven Python integration tests passed.
The negative tests reject missing shaders, malformed SPIR-V headers, a
missing driver, and three intentionally changed (yet validly compiled)
shaders: wrong frame selection, reversed extrapolation displacement and
reversed softmax temperature. Each of the latter must fail real pixel
comparison at the corresponding case, proving more than successful API calls.

If the two environment variables are not set, Python reports skipped tests:
that is not a passing GPU execution qualification. The changed-shader tests
also require the shader toolchain from the preceding build on PATH.

This is **software Vulkan execution evidence**, not benchmarking or
qualification on AMD Radeon/RDNA3.5, AMD XDNA NPU, CachyOS Game Mode, HDR,
VRR, real frame capture, learned motion quality, or compositor presentation.
It proves actual Vulkan upload/render/readback for controlled frame-generation
shader math, not a fully functioning game-side frame generator.
