# Dedicated Vulkan output allocator source seam

**Source and actual API-shaped fault fixture only, no production caller.**
No GPU image was actually allocated or exported and no physical device,
desktop, frame generation, inference or fallback was used. This does
not change stock Gamescope BInit, output ring, rendering or state.

This separate C implementation (`dedicated_output_allocator.c/.h`)
complements [the exact candidate query](GENERATED-OUTPUT-ALLOCATION.md)
and [async import](ASYNC-DMABUF-IMPORT.md). It is deliberately
restricted to explicit linear DRM modifier 0, ARGB8888 raw
B8G8R8A8_UNORM, one memory plane, one mip/layer/sample, two-dimensional
extent <=4096, and the same storage/transfer-source/sampled usages and
mutable UNORM/SRGB view-format list as the read-only candidate query.
There is no modifier/usage/format fallback. The output has only the
raw UNORM identity-swizzled image view; the alternative SRGB view is
not created or used. This is not yet a contract for the final producer
shader's required usage, colorspace or alpha values.

## Admission is not a switch

A trusted future serialized control adapter must construct the evidence
from the actual local v4+ feedback transaction (not v3 advertisements),
current connection epoch and completed feedback serial, exact
format/modifier entry of the selected tranche, and actual physical
and logical devices from the same Vulkan device creation. It must
record the Vulkan device UUID, enabled modifier/DMA-BUF/memory-FD
extensions and logical API version at device creation. These are
inputs to this narrow source API, not untrusted CLI flags or inferred
from symbols. Vulkan cannot query the parent physical device from a
VkDevice; this association and each dispatch function's provenance
must be guaranteed by the actual owner.

Before allocating, the implementation bounds and queries actual
physical extension enumeration, properties (integrated/discrete only,
Vulkan 1.2+, nonzero device UUID, valid render and optional primary
DRM node), compares exact UUID and requires both feedback main and
target nodes to be one of the returned render/primary nodes of that
same physical device. This deliberately rejects other GPUs or
unproven aliases; it is not raw dev_t equivalence across namespaces.
The owner must prove local same-kernel/device namespace and current
feedback; a forwarded/remote Wayland connection is not admissible.
Epoch/serial must match the controller's current independently supplied
values with no concurrent feedback dispatch during this operation,
and must be rechecked before later import or use. No real collector
or production adapter calls this seam yet.

Then `ally_output_preflight` performs the exact modifier feature,
single-plane, mutable view format, size/sample and external handle
query. A software CPU is not admitted for allocation. The existing
Lavapipe probe calls **only** the read-only physical identity query,
not the allocator. Actual cloud result on llvmpipe LLVM 19.1.7 API
1.4.305 was:

```
generated_output_1920x1080_linear_argb_query=extension-hold
generated_output_physical_identity=hold
generated_output_host_device_proven=false
generated_output_allocation_ready=false
result=HOLD
```

## Actual resource call sequence, independent of BInit

1. Create a dedicated image with an exact one-element
   `VkImageDrmFormatModifierListCreateInfoEXT`, DMA_BUF external image
   create info and mutable raw/SRGB view-format list, initial layout
   UNDEFINED. Check result and handle. Query the actual image modifier
   before allocation; reject anything but exact 0.
2. Query image memory requirements (including dedicated requirements).
   Check min/max size, power-of-two alignment and nonzero type bits.
   Choose a device-local legal type, valid heap and sufficient heap
   size, reject protected/lazily allocated memory; heap size is not
   budget proof, actual allocation can still fail.
3. Allocate dedicated image memory chained to DMA_BUF export info,
   bind at offset zero, query memory plane 0 layout. Check representable
   32-bit offset/stride, alignment, minimum pitch, full row span,
   layout-size and allocation bounds using checked 64-bit arithmetic.
4. Create only the raw identity view. Export the memory FD only after
   all earlier checks. Adopt the FD on successful export immediately,
   ensure close-on-exec and fstat size >= actual allocation size.
   Actual DMA-BUF provenance is the real Vulkan export call, not fstat
   or a file name; fake fixture memfd is never a production path.
5. On every failure destroy only successfully acquired handles: close
   FD, destroy view, destroy image, free memory. Never publish a partial
   result, submit GPU commands, wait, attach or import.

The returned C handle struct is sole-owner, explicitly non-copyable
by convention. The owner must retain the FD until destructor/transfer
and borrow it to the async importer; no implicit close or second owner.
`ally_output_destroy_unsubmitted` applies only to never-used
unsubmitted/unattached resources (or once a separate real retirement
owner has proved all references retired). It cannot verify that an
external consumer obeyed that contract. A future adapter must bind the
whole allocation to the dedicated ownership pool, preserve distinct
GPU/host retirement and quarantine incomplete work; it may not release
on timeout alone. External queue-family ownership transitions, image
layout barriers, synchronization, actual asynchronous host import,
producer shader and generated presentation ordering remain HOLD.

## Verification

The strict C11 fault fixture supplies actual Vulkan PFN signatures and
structures with a neutral mock dispatch, checking exact creation
pNext chains, device identity, feature query, dedicated allocation,
plane-0 query, FD ownership/close-on-exec, reverse cleanup and the
absence of further calls after rejection. It covers success plus 27
fault cases (including missing extensions, CPU, identity, query,
image/null handle, actual modifier, memory type/heap, allocation/null,
bind, layout, view/null, export/invalid/short FD); additional stale
serial, incorrect target node, UUID, enabled extensions and nonempty
destination checks reject before allocation. The C header also
compiles under strict C++23, allowing a future C++ control adapter.
The actual cloud preflight retains HOLD and makes no GPU resource call.

The inactive coordinator that binds this allocation to the exact asynchronous import and future pool registration is documented in [DEDICATED-IMPORT-COORDINATOR.md](DEDICATED-IMPORT-COORDINATOR.md). It does not activate allocation, GPU recording or presentation in Gamescope.

## Explicit formatless RIFE variant (inactive)

The caller-owned RIFE compute shader requires the additional logical
`shaderStorageImageWriteWithoutFormat` enable and exact
`VK_FORMAT_FEATURE_2_STORAGE_WRITE_WITHOUT_FORMAT_BIT` for the actual
BGRA8 image tiling. The existing ordinary allocator's 32-bit modifier
features cannot prove this. `ally_output_allocate_rife_unsubmitted` is
an explicit separate opt-in; `ally_output_allocate_unsubmitted` retains
its existing behavior, usage, format and source call sites.

The RIFE entry first retains the complete ordinary device identity,
current epoch/feedback, exact linear modifier and external-memory
preflight. It then requires the trusted owner-provided **actual enabled**
logical feature, negotiated Vulkan >=1.3, the same owner's physical
feature query dispatch, a physical integrated/discrete GPU with API
>=1.3, and actual `VkPhysicalDeviceFeatures::shaderStorageImageWriteWithoutFormat`.
The bounded exact BGRA8 `VkFormatProperties2` query chains
`VkFormatProperties3` and `VkDrmFormatModifierPropertiesList2EXT`; only a
unique explicit modifier 0, plane count 1, with all four `FormatFeatureFlags2`
(STORAGE_IMAGE, TRANSFER_SRC, SAMPLED_IMAGE and STORAGE_WRITE_WITHOUT_FORMAT)
qualifies. Aggregate optimal format features or another modifier cannot
substitute. The second query supplies a fixed 129-entry capacity (one beyond the
128-entry admitted maximum), so growth cannot hide behind truncation to
the previous count. Duplicate/missing/unstable count entries are rejected before
any image creation/export. The ordinary allocator's existing identical
resource/cleanup implementation is used only after the additional gate.
No format or usage is widened, and no stock caller or existing import
coordinator is switched to this variant. A future adapter must opt in and
still recheck the actual target and current receipt/ownership before
recording/submission as required by the external RIFE recorder.

The standalone read-only `ally_output_rife_feature_preflight` cannot prove
logical enablement/device association/host feedback by itself. The actual
CPU-only software probe prints `generated_output_rife_formatless_linear=hold`
and `generated_output_rife_allocation_ready=false`; no resource calls.
The strict mock PFN fixture tests 17 feature/mapper cases (including exact
modifier feature loss while aggregate optimal advertises formatless write,
duplicates, wrong plane, growth/shrink at small and 128-entry counts,
and stable 128-entry admission), unenabled/missing physical
feature dispatch, effective/physical API <1.3 and stale feedback. Ordinary
allocation still succeeds without the extra feature query. No actual DRM
allocation, import, rendering or hardware qualification takes place.
