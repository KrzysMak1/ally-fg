# Macro-only logical viewport Stage4 private tile alternative

This isolated overlay has a separate explicit **compile-only `viewport-logical-overlay` profile**, is not applied by the default build script or normal `viewport-sample` profile, and is not a production or presentation feature. It stacks solely on the exact completed pinned `viewport-sample` profile (Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, Stage9 + metadata + sample). It changes no upstream checkout, stock shader, backend, input/commit/import/release protocol or default option. It introduces no new global switch/registration. Without `ALLYFG_EXPERIMENTAL_VIEWPORT_LOGICAL_PLACEMENT` defined at compile time, all four patched existing source files reduce byte-for-byte to the prior profile. The existing diagnostic `ALLYFG_VIEWPORT_SAMPLE`/`ALLYFG_VIEWPORT_METADATA` and Stage4 AppID/raw gates remain required; when the macro is on and sampling requested, unknown placement is refused, **never** replaced by the former full-tile crop-only sample or raw fallback. RIFE/snapshot paths and sample-off Stage4 remain unchanged.

## Exact source seam

1. `steamcompmgr.cpp:paint_window` attaches observations only inside the existing exact owner-selected real main-surface base tag branch, after `paint_window_commit` has established the actual raw reciprocal scale, offset and pixel-center offset. Require ordinary base paint flags only, no fit override, exact raw texture, one layer so far, immutable viewport metadata, output and nested bounds, FIT/FILL and linear premultiplied raw SDR, no HDR, rotation, debug/color management or effect. Record actual global/zoom scale, opacity and extent; this observation has no route grant.
2. `rendervulkan.cpp:vulkan_composite` already has an ordinary full Vulkan command path excluding partial, PipeWire, output override/pre-upscale, acquired subsurface, multiple layers, fade/repeat and upscaler/blur/reshade. In its existing Stage4 branch, additionally recheck exact selected-layer texture/zpos, different stock output target, actual composite image extent, current output/nested dimensions, scaler, alpha/opacity, color/HDR/rotation/debug/slider/global/zoom. Require exact raw transform and commit correlation to the paint; finalize only a **local value copy** of the ordinary tag. Direct Wayland/DRM routes never enter this branch; no forced composite. A final geometry or precision failure skips only the optional diagnostic; the ordinary composite continues.
3. Existing `StockComputeCapture<false>::record` still requires its exact source capability, matching commit tag, weak acquire/release proof, queue, format and ordinary command ownership; rechecks final source transform and logical commit ID before existing slot reservation, descriptor update/submit/retirement. No new source ref, wait, submission, resource pool, renderer ownership or lifetime extension. Uses unchanged `cs_allyfg_viewport_sample.comp` and 96-byte push ABI to write the existing bounded private 384x256 BGRA buffer. The logical tile mode does **not** create the existing capture→displayed composite correlation; stock presentation remains unchanged.

The `viewport_logical_tile_bounds` adapter reuses `viewport_private_logical_placement`: first correlate raw placement and compute exact validated logical FIT/FILL output rectangle. Then project output pixel edges into the fixed private tile (`x,w *= 384/output_width`, `y,h *= 256/output_height`). This anisotropic diagnostic projection does not assert a screen resize or preserve output aspect in the 3:2 tile. Require exact float representation and exact cross multiplication of projected edges, half-open tile clipping and crop-only center taps. Reject precision loss or no visible tile centers. For example, 1920x1080 full destination projects to the full 384x256 tile; a 1920x640 letterbox at y=220 may fail exact representability, intentionally. Outside logical destination remains transparent zero, not the stock optional opaque black border. All existing viewport geometry/precision restrictions remain; no inference from raw width or current surface metadata.

## Reproduction (source/neutral diagnostic only)

From `tools/gamescope-integration`, with the exact existing disposable sampled-profile source tree and trusted CPU Vulkan tooling:

```sh
python3 -B verify_viewport_logical_overlay.py /path/to/viewport-sample-tree
c++ -std=c++23 -ffast-math -fno-exceptions -Wall -Wextra -Werror -pedantic \
  test_viewport_logical_tile.cpp -o /tmp/test-viewport-logical-tile
/tmp/test-viewport-logical-tile
# Use unchanged shader from the exact sampled profile.
glslangValidator -V --target-env vulkan1.1 \
  /path/to/viewport-sample-tree/src/shaders/cs_allyfg_viewport_sample.comp -o /tmp/logical-tile.spv
spirv-val --target-env vulkan1.1 /tmp/logical-tile.spv
c++ -DALLYFG_TEST_LOGICAL_TILE -std=c++23 -ffast-math -fno-exceptions \
  -Wall -Wextra -Werror -pedantic test_viewport_handoff_vulkan.cpp -lvulkan -o /tmp/test-logical-tile-vk
# Set both modern/legacy Vulkan ICD selectors to the exact trusted CPU ICD,
# enable Khronos validation/synchronization if available, then for each pair:
/tmp/test-logical-tile-vk /tmp/logical-tile.spv 0 > /tmp/logical-tile-a.bin
/tmp/test-logical-tile-vk /tmp/logical-tile.spv 1 > /tmp/logical-tile-b.bin
cmp /tmp/logical-tile-a.bin /tmp/logical-tile-b.bin
# Repeat 2/3, 4/5, ... 14/15. Ordinary fixture without test macro is unchanged.
```

The verifier copies only four exact source leaves and existing AllyFG headers to a private temporary directory, applies the patch with exact pins, compares OFF preimages, and compiles the **actual added paint fragment, enclosing stock full-route/record branch and patched `StockComputeCapture` header** against source-shaped stand-ins and the existing mock Vulkan/slot command implementation. It exercises macro OFF/ON × sample OFF/ON and metadata-off refusal, missing/changed paint, wrong base/target, partial/multi-layer, HDR/rotation/slider/zoom, opacity/alpha, color/effect/repeat, output/commit mismatch before any allocation/import/dispatch, successful private tile push and completed worker/slot teardown. It is not a full native Gamescope translation-unit build. To inspect the proposed overlay separately use `git apply --check` then apply to a disposable exact sampled tree only; never edit the stock profile or user session. The explicit independent hosted compile profile applies only Stage9 → metadata → sample → logical, checks the intermediate source-fragment mock without another checkout, and supplies the same named C++ macro to all Gamescope C++ target commands. Its post-build verifier checks actual Ninja graph, ELF objects and all `rendervulkan.hpp` dependencies for the logical headers, plus the same three freshly generated/validated shader headers. Ordinary Linux CI separately tests the 16 logical private tiles using only the exact Stage4 shader leaf extracted from its pinned sample patch. No runtime registration or activation.

Actual local software Vulkan results: all 16 cases (1,572,864 output pixels), 98,304 pixels/393,216 bytes per tile, eight orientations and FIT letterboxes/FILL clipping, maximum one 8-bit channel, eight poisoned crop-exterior pairs byte-identical; Khronos validation/synchronization requested, no diagnostics. CPU fixture also checks 1920x1080 full output projection and exact nonrepresentable letterbox refusal. No physical target, NPU inference, real game surface, stock runtime or generated frame presentation was executed.

**HOLD:** The full pinned compositor build of this alternative has now passed (below). Controlled nested/runtime source-lifetime acceptance, including same-buffer release and viewport-only duplicate transitions, remains a prerequisite. The alternative borrows the existing stock Stage4 seam only: it does not resolve shared release-point ambiguity or certify a lease on a new source. If actual source/driver/owner evidence is missing, never activate it. Displayed viewport geometry, direct planes, input mapping, black-border/alpha and color/rotation remain separate stock correctness work.


Actual hosted full Arch `viewport-logical-overlay` at ally-fg
`544fdf36023b2289f9574063335e4babf0ce55af`, [run 53225013841/job 164824419757](https://github.com/KrzysMak1/ally-fg/actions/runs/53225013841/job/164824419757),
linked **719/719** steps and passed the real omitted-extra graph refusal,
33 exact source images, six named TUs, 40 Gamescope layout-macro commands,
16 actual Ninja dependency consumers and three generated shader checks.
See [exact ELF/build evidence](COMPILE-CI.md#additional-viewport-logical-overlay-full-build).
The same revision's [ordinary 16-tile fixture job](https://github.com/KrzysMak1/ally-fg/actions/runs/53225013857/job/164824419543)
failed after shader hash/compiler output; hosted tile completion was
HOLD at that revision. Earlier local 16-tile neutral results are separate.

At ally-fg `ef2346762f3961e8991bbea65f22a8f693c619b0`, the corrected
[Linux-tools run 53226228797/job 164828398146](https://github.com/KrzysMak1/ally-fg/actions/runs/53226228797/job/164828398146)
passed all 16 actual neutral software Vulkan tiles (cases 0–15), each with
393,216 bytes and maximum one 8-bit channel value error. All eight
outside-crop poison comparisons were byte-identical; the validation-error
and synchronization-hazard gate passed (informational deprecated-layer-
settings warnings only). Full Linux CI and [Windows CI](https://github.com/KrzysMak1/ally-fg/actions/runs/53226228766)
also succeeded. The earlier failed run's actual artifact is unavailable,
so the precise original failure cause is not independently established.
Hosted neutral tile evidence is now PASS, not stock runtime qualification.
No runtime source lease, stock display behavior, physical XDNA or actual
generated presentation was tested.
