# Stage 5 candidate: correct raw SDR diagnostic admission

Source-only correction following the compiled Stage 0–4 source patches
for pinned Gamescope `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. No
prior patch bytes are changed. This does not change stock color handling,
source selection, presentation, or enable any diagnostic by default.
The preceding compile successes did not prove that the gates actually
admitted a source. No Stage 5 full build or physical source claim yet.

## Exact contradiction in the pinned source

- [`commit.cpp:33–42`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/commit.cpp#L33-L42)
  defaults source `VkColorSpaceKHR` to `VK_COLOR_SPACE_SRGB_NONLINEAR_KHR`
  and takes `feedback->vk_colorspace` when available. It then maps the
  actual texture format and that color declaration to Gamescope's enum.
- [`rendervulkan.hpp:95–132`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.hpp#L95-L132)
  maps BGRA8 UNORM standard SDR to `GAMESCOPE_APP_TEXTURE_COLORSPACE_LINEAR`
  because the raw UNORM and sRGB-decoding view formats differ. The other
  explicit cases are scRGB and PQ. The switch's `default` also maps an
  unknown explicit colorspace as if it were SDR; thus LINEAR alone is
  **not** sufficient evidence of an original standard SDR declaration.
- [`commit.h:46–60`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/commit.h#L46-L60)
  returns the exact `vulkanTex` and `this->colorspace()` unless using a
  separately upscaled texture. [`paint_window_commit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L2866-L2931)
  fills the actual layer from that result. Existing diagnostics require
  exact raw `vulkanTex` (not the cached upscale).
- [`bind_all_layers`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L4215-L4227)
  sets `setTextureSrgb(false)` for stock LINEAR, and
  [`dispatch:1814`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L1810-L1817)
  chooses the confusingly named `linearView()` (sRGB format decoding,
  created after the raw `srgbView()` at BInit). The stock shader
  [`colorspace_plane_degamma_tf`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/shaders/colorimetry.h#L331-L345)
  skips additional degamma in the LINEAR case because sampling already
  decoded the raw gamma-encoded bytes. The model-input diagnostic reads
  raw UNORM bytes instead, not stock's decoded sample.

The earlier Stage0, Stage1 and Stage4 gates combined an exact BGRA8 UNORM
source with `GAMESCOPE_APP_TEXTURE_COLORSPACE_SRGB`. For this actual
texture the normal stock enum is LINEAR (including no-feedback stock
default). Hence those gates reject the intended SDR source. A blanket
replacement with LINEAR would admit unknown explicit metadata through
stock's default switch; that is also wrong.

## Narrow correction

`RawSdrEvidence` records exact original `VkColorSpaceKHR`, whether it
was explicitly supplied by a swapchain or inherited from stock's SDR
default, and HDR metadata presence. Unset evidence is invalid. The new
predicate requires raw BGRA8 UNORM, actual stock LINEAR sampling
semantics, exact `VK_COLOR_SPACE_SRGB_NONLINEAR_KHR` and no HDR metadata.
It rejects scRGB/PQ/HDR, all other explicit colorspaces (including
unknown values even if mapped LINEAR by stock), decoded or different
format, absent evidence, and inconsistent stock enum. Stock default is
marked separately, not misrepresented as explicit client attestation
or measured pixel color. The layer HDR blob must also be absent.

Stage0 checks the exact selected commit's color; Stage1 and Stage4 carry
this evidence with the existing selected-raw-commit provenance in
`FrameInfo_t::AllyFgBase` and recheck at recording. Stage4 continues to
require the exact Stage3 raw ARGB capability proof, explicit actual
modifier and sampler features, alongside all existing source gates.
Stage1's originally intended raw BGRA scope and exact acquire/release
checks are unchanged. Stage2's direct view/path identity is unchanged.
No capture of a generated source, no standard color/feedback changes, no
new shader/model or NPU data path, no CPU/GPU model fallback. No new
optional gate is activated.

## Tests and patch order

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine-pinned-gamescope \
ALLY_VULKAN_HEADERS=/usr/include \
  python3 tools/gamescope-integration/test_raw_sdr_source.py
```

This applies all six patches on pristine source, verifies new standalone
helper equality, then compiles actual pinned color conversion, exact
GetTexture/commit colorspace methods and added source-evidence method
with real Vulkan headers and strict Gamescope C++ flags. It reproduces
the old contradiction, checks both explicit SDR and marked stock-default
positive paths plus non-SDR/unknown/HDR/absent/wrong-format/enum negatives.
It also reruns the existing Stage1 and Stage4 lifetime mocks against the
**actual patched** capture headers, injecting positive raw evidence and
negative cases before a command or acquire import is recorded.

Since Stage5 intentionally updates the embedded Stage1 and Stage4
header gates, verify earlier standalone header equality **before** applying
this correction, then verify Stage5's new helper and exact corrective
hunks separately; do not silently regenerate or change the prior patches.
The older source fixtures continue to test their exact historical stages.
Actual Stage5 full compilation, real nested source acquisition and driver
validation remain required. Stage4 captured ordinary composite output
and Stage2 direct-only Wayland host token currently cannot intersect;
a separate exact stock sequence/output association is required before
any presentation correlation. No generated scheduling is authorized by
this correction.
