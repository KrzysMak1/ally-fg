# Compute downscale candidate: software Vulkan parity only

This standalone GLSL shader and test exercise an actual GPU compute
command against the unmodified `ps_downscale` graphics shader. They do
not create a Gamescope capture path, execute inference, send pixels to
an NPU worker, present synthetic frames, or replace a compositor. The
software Vulkan test is only a graphics conformance fixture; it is not
CPU/GPU **model inference** or an inference fallback.

## Exact byte and shader contract

The original [HLSL](../../src/shaders_dualpyr.hlsl) samples four normalized
bilinear-clamped taps for each 384×256 pixel center. At output `(x,y)` the
sample coordinates are `(x+0.5 ± 0.25)/384`,
`(y+0.5 ± 0.25)/256` in both combinations, averaged by 0.25. It operates
on raw UNORM color values (not an sRGB-decoding view), with a single mip.
It preserves alpha. A single `vkCmdBlitImage` is not that filter; the
stock Gamescope composite blit also has color/opacity/output transforms.
Compute uses explicit LOD 0 with a normalized linear clamp sampler and
raw `VK_FORMAT_B8G8R8A8_UNORM` 2D image. The sampled vector is logically
RGBA. `packUnorm4x8(c.bgra * 0.25)` writes packed BGRA words to an SSBO:
98,304 pixels × 4 bytes = 393,216 bytes, stride 1,536 bytes, little-endian
x86-64. The fixture verifies byte order and nontrivial alpha explicitly.
Hardware UNORM rounding and interpolation precision need not be bitwise
identical to a render-target conversion; this fixture checks a maximum
one-code-value difference from the actual original graphics shader, not
a universal guarantee for all drivers/images. The AMD hardware result is
unverified.

Actual lavapipe results, with sync validation enabled, per 393,216 bytes:

| Input extent | Constant BGRA `(13,118,231,43)` max delta | Asymmetric BGRA max delta / differing bytes |
| --- | ---: | ---: |
| 2×2 | 0 | 0 / 0 |
| 384×256 | 0 | 0 / 0 |
| 768×512 | 0 | 0 / 0 |
| 1279×719 | 0 | 1 / 1728 |
| 1920×1080 | 0 | 0 / 0 |

A negative-order shader mutation (packing RGBA instead) is rejected:
constant red/blue swap gave max delta 218 and 196,608 differing bytes.
This fixture uses synthetic frames only, reports aggregate errors and
never writes actual game pixels. Its own upload/submit/fence is a test
facility; it must **not** be copied into the Gamescope render path.

```sh
export ALLY_SPV_DIR=/path/to/validated/original/shaders
export ALLY_DOWNSCALE_SPV=/tmp/ally-diagnostic-downscale.spv
glslangValidator -V tools/gamescope-integration/diagnostic_downscale.comp -o "$ALLY_DOWNSCALE_SPV"
spirv-val --target-env vulkan1.0 "$ALLY_DOWNSCALE_SPV"
# Select the single lavapipe ICD on the test host; no physical GPU needed.
export VK_DRIVER_FILES=/path/to/lvp_icd.json
export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
cargo test --locked --manifest-path tools/vulkan-native/Cargo.toml --lib \
  raw_bgra_compute_parity -- --ignored --nocapture
```

## Pinned Gamescope source contract (not implemented or qualified)

Reviewed upstream Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`,
with the existing Stage 1 snapshot ownership contract:

- [`CVulkanTexture::BInit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L2127)
  creates one mip/layer; `srgbView()` confusingly names the raw view
  (`DRMFormatToVulkan(drmFormat, false)`) while `linearView()` uses the
  sRGB-decoding format for BGRA. Raw view component mappings force alpha
  to one for XRGB; initial admission must require actual `DRM_FORMAT_ARGB8888`
  and BGRA8 UNORM with sampled usage, 2D, correct content extent and
  identity swizzle, not merely a matching `VkFormat` enum. Preserve the
  Stage 1 single ordinary layer, real source provenance, exact acquire/
  release and geometry admission. Never sample generated content.
- **Per-image capability HOLD:** `vulkan_format_supports_features` scans
  whether *any* modifier supports features, not whether the imported
  image's actual modifier does. An imported `pDMA` may try explicit DRM
  modifier tiling then fall back to another tiling; `m_dmabuf` is assigned
  on export and is not sufficient evidence for all imports. At successful
  image creation, record the actual image-create tiling, actual modifier
  when relevant, sampled usage and raw view format/identity. For DRM
  modifier tiling require the matching `DRMModifierProps[format]` entry
  (or exact checked modifier query) with both SAMPLED_IMAGE and
  SAMPLED_IMAGE_FILTER_LINEAR; for optimal/linear tiling check precisely
  that tiling's feature bits. Never use a union across modifiers or infer
  linear capability from transfer support. Unknown/failure must drop the
  diagnostic. The current stock source does not preserve this complete
  per-image evidence. A narrow proposed explicit-modifier proof is in
  [RAW-SAMPLE-CAPABILITY.md](RAW-SAMPLE-CAPABILITY.md); it rejects all
  implicit/fallback tiling and still needs full compilation and runtime
  qualification. The standalone shader is not activated. A subsequent source-only
  [Stage 4 candidate](STOCK-DOWNSCALE.md) uses it in an optional stock
  command, subject to independent review and full/runtime qualification.
- A future explicitly opt-in resize mode should replace the diagnostic
  copy *within* the existing ordinary `vulkan_composite` stock command,
  not add a second submission. Before recording, construct a separately
  checked compute pipeline/layout/sampler; use exactly two fixed
  host-visible coherent storage-buffer slots, each 393,216 bytes with
  bounded real allocation, private descriptor set per slot. Verify queue
  compute support and storage-buffer limits; no per-frame descriptor
  allocation. The slot may be updated only when reclaimed after both
  stock completion and CPU reader release. Failed setup/admission must
  leave ordinary stock rendering unchanged, with no CPU resize fallback.
- Pass the exact real source view, use stock `prepareSrcImage` and
  `insertBarrier` (imports with GENERAL layout and shader-read access),
  retain its acquire/release and texture in the same stock command only.
  Bind private compute layout/descriptor, dispatch 48×32×1 workgroups,
  then SHADER_WRITE/COMPUTE_SHADER→HOST_READ/HOST barrier for exact full
  output range. The subsequent ordinary composite path rebinds its own
  pipeline and descriptors. Do not write to the source, alter stock
  output or affect its backend presentation. Stock end/export/sequence
  completion/reset and two-slot CPU-read lifecycle remain authoritative.
  Destroy resources only after all owning stock submissions completed;
  if completion is unknown, quarantine rather than free in-flight
  resources or add a new wait. Source format eligibility, ownership,
  bounded allocation/error behavior and actual synchronization must be
  independently reviewed before any optional compositor implementation.

The full Stage 0–3 compile passed. A controlled nested explicit-sync
DRM-syncobj test of the Stage 1 source lifetime (focus/recommit/teardown),
then Stage 4 full compile and actual same-command validation/target-driver
parity, remain required before this data can become an NPU transport
candidate. The existing worker requires original VitisAI
and successful hardware evidence; no CPU/GPU model fallback. No scheduler,
VRR, inference or active presentation claim follows from this shader test.
