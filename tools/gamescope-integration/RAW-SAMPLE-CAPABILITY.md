# Proposed Stage 3: raw sampled-image capability evidence only

Source-pinned candidate for upstream Gamescope
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, after existing stages 0, 1, 2.
The combined Stage 0–3 no-VR source build passed on
[run 53197257326](https://github.com/KrzysMak1/ally-fg/actions/runs/53197257326)
(see [COMPILE-CI.md](COMPILE-CI.md)); this is compile-only and not a
real-driver capability result. It adds **no capture, shader dispatch, worker pixel
handoff, NPU inference, generated presentation or scheduling**. It is not
a system installation. `ALLYFG_RAW_IMAGE_CAPABILITY=1` is an explicit,
independent default-off internal diagnostic gate; an unset value or
anything else is off. There is no log/file/pixel output. If explicitly
set, it can collect internal format evidence for any matching import;
a future capture still requires a separate selected-AppID and exact
source lifetime admission, not merely this metadata.

## Why a narrow explicit modifier case

In the pinned [`CVulkanTexture::BInit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L2127),
`imageInfo.tiling` starts optimal/linear. Only supported explicit `pDMA`
modifier import (the `getModifierProps` and IMPORTABLE-bit test) sets
`VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT` and chains
`VkImageDrmFormatModifierExplicitCreateInfoEXT`. An unsuccessful
modifier check can leave the original optimal/linear path; that stock
fallback may still initialize successfully. Also, `m_dmabuf` is assigned
in the export branch, so it does not prove a regular import's actual
modifier. The stock `vulkan_format_supports_features` helper answers
whether *any* modifier supports bits, not whether the specific
successfully imported image supports them.

This proposal does not touch the fallback, image creation flags, memory
imports, view creation, return values, transfer eligibility or backend.
It **rejects implicit/unknown modifier, optimal/linear fallback, and
modifier-list allocation** even if standard stock import succeeds. In
particular numeric modifier zero is an explicit DRM linear modifier
only when the explicit create-info and driver query prove it; it is not
inferred from a plain `VK_IMAGE_TILING_LINEAR` image. Only the successful
explicit import case is considered, deliberately narrower than all
possible usable sampled images.

## Exact immutable record

1. On `BInit` clear old optional evidence. Only ordinary imported
   `DRM_FORMAT_ARGB8888` (both `pDMA->format` and the selected DRM format)
   is considered. Require sampled usage, no reused allocation,
   export/flip/output/storage/color target, no unknown modifier. XRGB is
   rejected, even though its underlying VkFormat can be identical and
   stock forces alpha to one. Swapchain init also clears evidence.
2. Immediately after the first actual successful `CreateImageView`,
   copy only numeric metadata and non-owning image/view handles,
   before the stock `createInfo` switches to the sRGB-decoding view.
   At this point pinned `srgbView()` is misleadingly named: the raw
   `DRMFormatToVulkan(drmFormat,false)` is `B8G8R8A8_UNORM`. Check the
   exact used image and view create inputs: actual successful DRM
   tiling, sampled usage, raw UNORM format and matching handle, 2D,
   single mip/layer/sample, color aspect, four IDENTITY swizzles and
   no view usage override. Inspect the actual image-create pNext chain,
   bounded to eight nodes, reject modifier list/duplicate/missing or
   wrong explicit modifier, require 1..4 plane layouts. This creates
   only a candidate, not qualified evidence.
3. Only at the normal successful end of `BInit`, after all other
   stock resources are initialized, call the actual device function
   `vkGetImageDrmFormatModifierPropertiesEXT` for that image. A missing
   function, error, success without an actual output or a mismatch
   leaves evidence empty and the existing stock `return true` untouched.
   The query's value must equal the explicit create-info's modifier.
4. Use only a read-only `find()` at exact raw `VkFormat` then exact
   returned modifier in existing `DRMModifierProps` (populated during
   `vulkan_init_formats`, before normal imports). The returned cache
   entry must match modifier and plane count, and contain **both**
   SAMPLED_IMAGE and SAMPLED_IMAGE_FILTER_LINEAR. No insertion or scan
   across formats/modifiers. Missing entries or bits reject. The optional
   record stores raw and image formats, successful tiling, requested/
   confirmed modifier and plane count, used image usage, identity
   components, exact feature bits and handles. The field is private;
   accessor returns only a const reference. It owns no Vulkan resources,
   is set only at successful init, and is not mutable by the worker.

This is a fixed-size optional record in each texture plus a small
stack-local candidate, not a resource pool. Default-off records remain
empty and make no optional driver calls. Opted-in qualifying imports
perform a read-only modifier query, which can add driver overhead at
creation; no hard real-time claim. The code does not change standard
stock allocation/error behavior. A capability record is not proof of
pixel values, alpha contents, color-space metadata, exact source commit,
acquire/release correctness or runtime AMD support. A generated image
must never become a valid *capture* source, irrespective of format.

## Tests

```sh
# Actual Vulkan headers; no Vulkan device required for these fixtures.
g++ -std=c++23 -fno-exceptions -ffast-math -Wall -Wextra \
    -Wmisleading-indentation -Werror \
    tools/gamescope-integration/test_raw_image_capability.cpp -o /tmp/ally-raw-capability
/tmp/ally-raw-capability
GAMESCOPE_SOURCE_DIR=/path/to/pristine-pinned-gamescope \
    python3 tools/gamescope-integration/test_stage3_source.py
```

The first fixture uses the real Vulkan data types/function signature,
mock query and exact format/modifier table. It rejects default-off,
non-ARGB/implicit fallback, missing/wrong/list/duplicate or overly long
pNext chains, sampled-bit absence, decoded view, alpha swizzle,
non-single-layer/mip/sample, null query, failed/no-output/mismatched
query, wrong format/modifier/plane-count and each missing feature bit.
It accepts exact features and explicit numeric zero. The source fixture
checks all four patches apply to the pinned source, embedded header
byte equality, no deleted stock lines, actual placement after raw view
creation and before decoded-view mutation, and final placement after
stock memory/view initialization. It compiles the exact added scopes
with native indentation and strict GCC Meson flags and verifies an
opt-in query failure never changes the mocked stock success return;
stock later failure causes no query, and fallback/alpha mismatch never
qualifies. These are source/fixture tests, separate from the successful full Stage 3
compile; neither executes actual DMA-BUF import or GPU sampling.

The Stage 3 source fixture applies four patches to pristine pinned source
and the Linux source-test job runs it with official Vulkan headers; the
current combined [compile-only job](COMPILE-CI.md) includes Stage 4 and
checks all embedded headers byte-for-byte, without launching a binary. Actual
controlled nested explicit-sync DRM-syncobj validation and per-image
feature evidence on the target driver remain mandatory before the
[compute downscale candidate](DOWNSCALE-DIAGNOSTIC.md) is integrated in
any stock command or exposed to the NPU worker. No CPU/GPU model
fallback or generated presentation is added.
