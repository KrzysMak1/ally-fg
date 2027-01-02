# Diagnostic logical base placement (not a compositor override)

Pinned Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, Stage9 + viewport metadata + sample overlay. The source audit verifies exact sampled-profile and unchanged stock blobs.

## Why a separate placement is necessary

- `steamcompmgr.cpp:compute_window_transform` intentionally uses the committed **texture** width/height when `w == scaleW`, including the bypass-layer case. `paint_window_commit` copies its reciprocal scale and negative drawing offset into `Layer_t`; it also updates focused-window input mapping. Neither is proof of viewport logical size.
- `FrameInfo_t::Layer_t::offsetPixelCenter` supplies `offset + .5/scale`. `BlitPushData_t` uploads that along with reciprocal scale; `shaders/composite.h:sampleLayerEx` maps integer invocation coordinates as `(uv + offset) * scale` and clips against raw texture extent. `cs_composite_blit.comp` clips against logical output size, blends upper layers, encodes output color and rotates the store. A source-crop UV clamp alone does not produce correct output placement.
- Nested Wayland's `CWaylandPlane::Present` takes the raw source at (0,0), derives destination dimensions with `ceil(raw_extent/reciprocal_scale)` and calls `ClipPlane`. DRM `FrameInfoToLiftoffStateCacheEntry` uses raw source extents, destination `lround`, then `drm_prepare_liftoff` sets `SRC_X/Y=0`; direct scanout can succeed before `vulkan_composite` is called. Merely changing a composite shader does not change those routes or input mapping.

## Inactive calculation

`viewport_private_logical_placement` is not called by either backend or by stock capture, rendering, input, or present. It describes a narrow possible private diagnostic mapping. A future caller must obtain same-call owner-thread observations from the exact selected main-surface base, with source lifetime independently proven, and must explicitly select a private full-composite route. All positive evidence defaults to false. These fields are **observations, not a way to mint release/texture/presentation authority**. No new environment switch, compositor patch, profile, runtime registration or global behavior.

Required subset: exactly one unmodified raw base layer, matching sampled metadata raw extent, ordinary `w==scaleW`, no `fit`, `NoScale`, `SubpixelOffsets`, window-relative offset or cursor zoom, output and nested dimensions equal, global/zoom scale 1, opacity 1, explicit stock FIT/FILL scaler, linear UNORM SDR premultiplied samples, no overlays/cursor/subsurfaces, effects/blur/upscaler, fading/repeat, output rotation, color transforms/HDR, screenshot/PipeWire/partial/direct-plane routes. A future real caller must check each actual condition; the standalone evidence struct does not perform those compositor ownership checks.

Correlate the actual raw reciprocal, offset and offsetPixelCenter against the narrow stock raw placement first. Then independently recompute centered FIT or FILL using the validated **logical** dimensions and stock truncation/sign/reciprocal arithmetic. Destination in output edge coordinates is `(-offset.x, -offset.y, logical_width / reciprocal, logical_height / reciprocal)`. Reject nonexact center or destination representability, unsupported/invalid observations, empty clipped destination or crop with no legal centers. Existing strict 96-byte `ViewportSampleBounds` applies half-open pixel-center clipping to output, inverse orientation/crop and crop-only bilinear taps. Precision limitations intentionally reject many non-dyadic placements. This is not a general replacement for Gamescope scaling/filter/color policy.

Private sampling output is linear premultiplied RGBA; outside the destination is transparent zero, unlike stock's optional opaque black border or output encoding. No inferred fill of unknown pixels, overlay blending, output rotation, color conversion, cursor/input reassignment or display/presentation semantics. The neutral software Vulkan fixture dispatches the existing unchanged `viewport_sample.comp` into a synthetic private storage buffer, uses the new placement records, and independently checks expected FIT letterbox/FILL clipped rectangles for all eight buffer transforms. Poisoned outside-crop pixels must yield bit-identical output. Existing default standalone fixture remains unchanged unless the test-only compile definition is set.

Reproduce from repository root with an already available trusted CPU Vulkan ICD, validation layer (if available), and standard Vulkan headers/loader:

```sh
cd tools/gamescope-integration
c++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
  test_viewport_logical_placement.cpp -o /tmp/test-viewport-logical-placement
/tmp/test-viewport-logical-placement
python3 verify_viewport_logical_placement_source.py /path/to/exact-viewport-sample-tree
# For sparse sampled-profile sources, optional second argument is the exact pinned stock tree.
glslangValidator -V viewport_sample.comp -o /tmp/viewport-logical-placement.spv
spirv-val /tmp/viewport-logical-placement.spv
c++ -DALLYFG_TEST_LOGICAL_PLACEMENT -std=c++23 -ffast-math -fno-exceptions \
  -Wall -Wextra -Werror -pedantic test_viewport_sample_vulkan.cpp -lvulkan \
  -o /tmp/test-viewport-logical-vulkan
# Use only the explicitly selected CPU ICD, e.g. lavapipe.
/tmp/test-viewport-logical-vulkan /tmp/viewport-logical-placement.spv rgba
/tmp/test-viewport-logical-vulkan /tmp/viewport-logical-placement.spv bgra
```

Local CPU lavapipe with Khronos validation/synchronization requested: each format 3,536 results, 2,788 nontransparent, max channel error 0.000001118725, exact outside-crop poison equality; no validation diagnostics. Neutral test also rejects missing evidence, wrong raw shape/transform, invalid routes or unsupported scale/precision. No physical target, actual Gamescope stock runtime, model inference, NPU, generated output or frame generation qualified.

**HOLD actual stock rendering:** the proposed placement has no live source lease or command-retirement integration; prior same-buffer viewport commit release ownership issue is unresolved. A real viewport-aware composite must reconcile nested direct planes, DRM, black-border/alpha/color paths and input mapping, not force a global composite or alter the selected commit. Full stock/default behavior remains untouched.

Actual hosted CI at ally-fg `f3fefddbf252164626c715146f39ede6f1327fae`:
[Linux-tools 53222999738/164817909206](https://github.com/KrzysMak1/ally-fg/actions/runs/53222999738/job/164817909206)
passed all four software Vulkan baseline/logical-placement runs (RGBA and
BGRA each, 3,536 results per run). Baseline: 1,872 nontransparent,
maximum channel error `1.11740121e-6`; logical placement: 2,788,
maximum `1.11872487e-6`. All outside-crop poison pairs were exact. The
strict validation-error/synchronization-hazard gate passed (the layer
logged only its deprecated-settings warning). The same revision's
[viewport-sample compile job 53222999692/164817909331](https://github.com/KrzysMak1/ally-fg/actions/runs/53222999692/job/164817909331)
passed both exact duplicate and raw-placement/center/clipping/direct-plane
source audits and linked 719/719 steps. This qualifies neutral sampling
and source/build prerequisites only; no stock rendering, live compositor,
source lease, physical NPU or actual generated presentation.
