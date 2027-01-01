# Stage 7: same-stock-command RIFE FP32 input diagnostic

**Source and actual full pinned build qualified; nested/physical runtime
remains HOLD until separately verified.** This is a separate optional
capture diagnostic on the exact Stage 0–6 Gamescope source stack
(`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`). No generated presentation,
NPU handoff, capture export, model execution or CPU/GPU model fallback.
No physical GPU, display or handheld was used in validating this
source patch. The ordinary stock real-only compositor path remains.
Actual Stage 0–7 full Arch build/link passed 718/718 steps at
`234bbb45727bd8729c01d933044196dcfa7fed01`, [CI run 53205943572/job 164763582147](https://github.com/KrzysMak1/ally-fg/actions/runs/53205943572/job/164763582147).
See [compile evidence](COMPILE-CI.md) for executable and generated header
fingerprints. No real compositor or NPU execution was performed.

The exact shader is
[tools/rife-vulkan-input/rife_input.comp](../rife-vulkan-input/rife_input.comp)
from ally-fg `b51f23606201b79455a9932909f8df3a21dbe2ff`, embedded without
changes as `cs_allyfg_rife_input.comp`. It uses aligned-corner FLOAT32
coordinate rounding and manual bilinear texelFetch on raw identity
BGRA8 UNORM, ignores alpha, and emits normalized planar RGB
`[1,3,256,384]` FLOAT32. It is not the original four-tap packed BGRA8
DualPyr filter. The original Stage 0–6 patches and original
`diagnostic_downscale.comp` are unchanged. Stage7 overlays the existing
Stage4/5/6 stock compute class to share its proven source ownership
logic, not share a live staging allocation or mix data contracts.

## Explicit diagnostics and exact mode separation

Only an explicitly selected `ALLYFG_RIFE_INPUT_APPID=<appid>` with
`ALLYFG_RAW_IMAGE_CAPABILITY=1` is eligible. Valid selectors for native
snapshot (`ALLYFG_SNAPSHOT_APPID`), original DualPyr downscale
(`ALLYFG_DOWNSCALE_APPID`), and RIFE input are mutually exclusive;
conflicting valid selectors disable capture even if the AppIDs match.
No startup selection means no diagnostic allocation or recording.
The environment is evaluated once per process; no dynamic switching
or reuse between profiles. The existing observer/presentation metadata
gates remain independent diagnostics.

`StockComputeCapture<false>` is the original DualPyr profile:
393,216 bytes, 8×8 local group, 48×32 dispatch, linear sampler and
the original shader. `StockComputeCapture<true>` is the separate
RIFE profile: **1,179,648 bytes**, 16×16 local group, 24×16 dispatch,
nearest sampler (texelFetch has no filtering), separate shader
and separate two-slot private coherent storage buffers/descriptors.
The same exact device-limit checks include storage buffer range,
workgroup dimensions/count and 256 invocations for RIFE. The actual
successful required buffer memory allocation is capped at 2MiB per
slot. There is no per-frame buffer/descriptor allocation, though the
existing Vulkan driver/import/wrapper allocations caveat remains.

All Stage5 source color and Stage3 per-image format/tiling/modifier/raw
view/identity-component checks, exact selected commit and real source
identity remain. Even though texelFetch does not require the linear
sampler feature, this first diagnostic conservatively retains the
existing strict sampled+linear and transfer-source eligibility gate.
Source has exact 2..1920 × 2..1080 full extent, no YCbCr, output image,
HDR, ambiguous layer, fallback/implicit modifier, screenshot, generated
source or missing acquire/release support. No broadening of the stock
image import path or source geometry contract.

## Same stock command, exact retirement

The RIFE shader records into the same ordinary `vulkan_composite`
command before its existing compute work; it does not allocate or
submit another command, wait, alter the stock output or introduce a
new queue. It writes the dedicated SSBO and inserts a compute
shader-write → host-read dependency. The existing checked stock acquire
timeline import, dependency scope, source-image preparation/barrier,
ordinary stock source texture ref and actual release-point ownership
remain in place. Permanent OPAQUE_FD timeline import is limited to
a reclaimed slot with no residual stock command semaphore ref. Actual
driver DRM-syncobj/timeline compatibility remains HOLD.

The existing `allyDownscale` slot ticket is mode-specific via the
process-static mutually exclusive gates. Its actual stock submission
sequence is accepted by the exact selected pool; Stage6's existing
same-call real-source/composite-output association then records that
serial/sequence. No result or host acceptance is inferred from this
correlation. After `resetCmdBuffers(currentSeqNo)`, the actual stock
sequence and dropped command semaphore ref permit CPU worker ownership
only for the still-selected source identity. The bounded worker
checks each FLOAT32 word as IEEE bits (safe under actual stock
`-ffast-math`); negative nonzero, NaN, infinity and values above 1
fault/quarantine the diagnostic. Only valid tensors increment the
private diagnostic checksum/count; no raw tensor bytes are logged,
returned or passed to a model. Shutdown with uncertain GPU or worker
ownership quarantines as in Stage4. This is not a production
generation/geometry or scheduling authority.

## Verification

The Stage7 patch contains five stock source paths. Independent source
checks passed 38/38. The pinned source test applies all seven previous stage checks in order and the Stage7
overlay, compares the exact shader/profile and unchanged DualPyr
shader, verifies actual stock submit/GC reset/metadata order and
no extra queue submit/wait. The real API-shaped mock runs the original
DualPyr/SDR regression plus the separate RIFE profile on the actual
patched header. It checks all distinct ranges, dispatch, sampler,
device limits, mode conflict, raw SDR negatives, acquire/retirement,
two-slot reuse, stale/failed import, worker invalid tensor quarantine
and actual RIFE wrapper-to-stock-sequence routing. No actual view,
driver or syncobj is represented by those mocks.

Local actual glslang `-V --vn cs_allyfg_rife_input` header and SPIR-V
generation from the exact embedded source, followed by
`spirv-val --target-env vulkan1.0`, passed. Local fingerprints:
- shader SHA-256 `558e4dd2184882758637ea75f1e4b272899ca7ea40d7039b79aacccb683f47fa`;
- generated header SHA-256 `a4bfbcdf5fe1a2ba9fcb46e28902caaeaec6ce640769fb336c4c138ca5ce38f5`;
- SPIR-V SHA-256 `20508388c15443589fafafaf25b2b92842e019c60ea820b76127ef5e80468f3d`.

The exact newly generated embedded-source SPIR-V also passed the
existing actual lavapipe Vulkan/NumPy diagnostic suite (6/6 tests
with synchronization validation), including all 2,620,800 coordinate
combinations and asymmetric/tiny/native/extreme extents. Maximum
observed absolute FP32 error against actual midpoint.prepare was
2.38418579e-7. The original source shader is byte-identical; this is
software graphics validation, not stock capture or physical AMD
results.

The isolated actual Arch compile workflow now checks/applies Stage7,
compares the new embedded header/shader and old untouched shader, and
requires both actual Meson-generated shader headers before claiming a
new stock build. The separate Stage 0–7 compile is now confirmed in the
actual job above. Real explicit-sync nested capture, exact independent
full-resolution A/B retention and typed reduced-slot/current-pair
handoff remain separate prerequisites; no production worker or display
activation follows from this source patch.

The separate [Stage8 reduced-pair diagnostic](STOCK-RIFE-REDUCED-PAIR.md) adds
owned FP32 copies and exact revocation metadata. It remains source-only pending
its own full build and does not activate inference or real presentation.
