# Dedicated generated output allocation: HOLD

This is a read-only prerequisite for the separate
[generated-output ownership pool](GENERATED-OUTPUT-RETIREMENT.md). No
stock Gamescope source is changed, no buffer is allocated or exported,
no Wayland connection is made, and no generated frame is presented.
There is no GPU/model fallback.

## Exact pinned implementation blockers

At [Gamescope 7b1e43e0](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0):

* [`rendervulkan.cpp:222`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L222) maps ARGB8888 to B8G8R8A8_UNORM/raw and B8G8R8A8_SRGB/alternate views.
  [`vulkan_make_output_images`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L3434-L3468) uses storage, transfer-source, sampled and flippable flags and the three stock ring slots. The dedicated pool must never take those slots.
* [`getModifierProps`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L2069-L2107) queries exact format, usage, flags, modifier, external DMA-BUF handle and view-format list. Our query preserves that contract but narrows it to a single explicit linear DRM modifier (0, not implicit INVALID, not Vulkan LINEAR tiling), one memory plane, dimensions <=4096, 2D/single sample/one mip/one layer. It does not suggest that linear is the best production choice or that this is the final producer's usage contract.
* [`BInit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L2265-L2626) asserts nonempty modifiers, may silently remove transfer-source usage, casts `findMemoryType`'s possible -1 into uint32_t, and exports an FD before testing the actual created modifier and retrieving layouts. Failures before assigning `m_dmabuf` can leave the exported/duplicated local FDs unowned. Plane-count and cache checks are assertions. The backend FB assignment is not checked there. This is not a suitable optional fail-closed allocator as written.
* [`ImportDmabufToBackend`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2292-L2330) calls `create_immed`. The [actual Linux DMA-BUF protocol](https://wayland.app/protocols/linux-dmabuf-v1) permits fatal client error or a failed buffer on import failure in this mode. Its version-3 modifier events do not prove GPU identity: the stock [global binding](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2584-L2593) fixes version 3; main_device and tranche_target_device are in version-4+ feedback. A modifier match alone does not establish a matching device or successful import.
* [`CWaylandFb`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L962-L1017) adds its stock buffer listener immediately and tracks compositor acquire/release; it is not a separate unsubmitted asynchronous import owner.

## Actual preflight

`generated_output_preflight.h` is a query-only C helper consuming the
same Vulkan instance's physical-device functions. It bounds modifier
enumeration to 128 fixed entries, rejects missing/duplicate exact
modifier, rejects changed returned count, checks exact storage,
transfer-source and sampled feature bits and one plane, then asks
`vkGetPhysicalDeviceImageFormatProperties2` for the matching UNORM +
sRGB mutable view list, flags, extent/sample limits and compatible
exportable DMA-BUF handle. It never uses the union of modifiers.
Dedicated memory would be required even if DEDICATED_ONLY is absent.

The existing [software-only preflight](NESTED-VALIDATION.md) now reports
this strictly fixed 1920x1080 query on the explicitly selected CPU ICD.
Expected private-cloud result, actually measured on llvmpipe LLVM
19.1.7 API 1.4.305:

```
generated_output_1920x1080_linear_argb_query=extension-hold
generated_output_host_device_proven=false
generated_output_allocation_ready=false
result=HOLD
```

Even `query-only` means only advertised support, not host device
identity, actual image creation, memory type, driver allocation, export,
alpha contract, or presentation. The strict C callback fixture checks
the actual Vulkan structure chain, feature mismatches, plane/count/
duplicate failures, format/size/export failures, and no query on
missing extensions. No physical device or desktop was used.

## Required next implementation before allocation or presentation

A dedicated, never-stock allocator needs explicit device identity and
same-connection v4+ feedback with an exact compatible target-device
and format/modifier entry, and must invalidate on feedback replacement.
It must check the actual selected memory type before allocation, use
dedicated memory, query the created image's actual modifier/layout
(with checked 32-bit offsets and pitches and size bounds), own exported
FDs immediately via scope cleanup, and destroy views/image/memory in
reverse dependency order for any pre-submit failure. No implicit
modifier substitution or dropped usage. The eventual producer may
require different usage/features, in which case this exact query must
be replaced by the corresponding exact contract.

A separate, bounded control-thread import must use asynchronous
`create` and await exact `created` or `failed` before constructing
an admitted backend FB. Normal import failure is recoverable on that
path, but malformed commands or connection failure can still be
fatal; never promise universal recoverability. Before any attachment,
install the exact release listener and prove its ownership, queue,
teardown and stock event-loop compatibility. A timeout cannot presume
successful cancellation or free an object still referenced by an
event. Keep the candidate isolated or quarantine until teardown proof.
The Wayland presentation order/atomic cancellation and real nested
validation remain separate HOLDs. The query cannot authorize FG.

The independent wire-only asynchronous import lifecycle is described in [ASYNC-DMABUF-IMPORT.md](ASYNC-DMABUF-IMPORT.md); actual export/import remains gated.

The independent inactive allocator API and its fault matrix are documented in [DEDICATED-OUTPUT-ALLOCATOR.md](DEDICATED-OUTPUT-ALLOCATOR.md). This is not actual GPU allocation or import qualification.
