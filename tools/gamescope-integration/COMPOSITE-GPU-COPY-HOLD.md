# Inactive compositor-owned GPU copy candidate

This is a separate **source-only** diagnostic alternative to the existing Stage4
private sampled viewport path. It is not a new supported build profile.
Apply the exact Stage9, viewport metadata and viewport sample overlays first;
then apply `gamescope-composite-gpu-copy.patch` (not the logical-placement or
release-observation alternative). Build all affected translation units with
`ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY` consistently, never mix the FrameInfo
layouts. The three preimages are verified by the source fixture. Without that
macro, stripping its guarded branches restores the exact sampled-profile bytes.
The existing sample opt-in and target AppID select this alternative; they
are not proof of game identity or presentation authority.

## Actual source seam

The ordinary single-layer BLIT in `vulkan_composite` has already bound the
selected exact base texture, dispatched into the stock compositor-owned output,
and holds its normal command references. The extra copy is inserted immediately
after this dispatch, before the existing PipeWire branch and the existing
single stock submit. It uses the same stock `CVulkanCmdBuffer::copyImage`
primitive as PipeWire (source/destination preparation, ordinary barriers,
vkCmdCopyImage and retained texture references). The source is the **output
image**, not the client's imported buffer. The candidate adds no client
buffer read, independent submission, acquire/release point, queue wait,
present feedback, reservation or generated frame.

The gate requires an exact current selected main-surface commit/focus serial,
active connector identity, ready timestamp, app and window stamp, output
extent/refresh, and rechecks the exact base and command state. It admits only a
single ordinary full-opacity SDR layer (pixel alpha unverified) and identity raw/logical viewport, full
unscaled/unoffset output with stock simple BLIT, BGRA8 UNORM flippable transfer
source and no swapchain, overlay, cursor, override, partial composition,
PipeWire/screenshot, upscaler, blur, color adjustments, rotation or HDR.
Ordinary direct scanout is not a composite invocation. Unsupported paths are
dropped, not approximated. These bytes are display-domain composite BGRA
values, **not** a qualified raw game frame or RIFE input. No handles leave the
private owner, and no consumer, model or presentation is connected.

## Ownership and bounds

Two independent nonexported, nonmapped optimal BGRA8 images at a fixed
initial admitted extent (2..1920 by 2..1080). The private-only BInit cap
checks actual memory requirements before allocation (16 MiB per allocation)
and explicitly destroys an unbound image on cap/allocation failure. There is
one initialization attempt and no resize; allocation refusal disables only
this diagnostic. This does not guarantee a bounded driver allocation latency.
The ordinary BInit caller default is unchanged.

All command preparation checks precede recording. Both slots busy means a
drop, no wait; a stock submitted sequence is attached to the exact slot ticket
after submit. Only the stock scratch timeline completion **and actual command
buffer reset**, plus private texture refcount returning to one, retire the
private image. Metadata-only polling requires the latest exact focus/commit
stamp; once invalidated a ticket cannot become Ready later. Shutdown cannot
destroy an outstanding or uncertain resource; it quarantines the bounded
private owner until process exit if exact reset/ownership cannot be proved.
There is no GPU image export, reuse by a worker, or added waiting on the
compositor thread. Future consumers need their own real command visibility,
layout, lifetime and eligibility proofs.

## Qualification

Run against the exact sampled-profile source and pinned pristine Gamescope
7b1e43e0d713808195b561b1544a9c37ad6ad2a0 checkout:

```sh
python3 -B tools/gamescope-integration/verify_composite_gpu_copy_source.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
```

Set ALLY_VULKAN_HEADERS to the trusted Vulkan headers if not in /usr/include.
The strict C++23 test uses actual pinned intrusive Rc and extracted stock
copy/barrier/state methods, with mock Vulkan resources/dispatch. It exercises
exact base rejection, output-vs-client source choice, shader-write to
transfer-read and destination layout barriers, allocation-cap refusal and
cleanup, two-slot busy/drop, revocation, actual-reset/refcount retirement and
quarantine. Patch/preimage, macro-off equality and source ordering are checked.

**HOLD:** no complete compositor TU/build or real GPU execution of the new
overlay yet, nor real DRM/wayland runtime, hardware NPU, production capture,
frame pacing or Steam per-game activation. The neutral mock does not
establish actual backend queue ownership, actual external-image synchronization,
driver allocation latency, or private image validity after a future consumer
submission. Do not select this source alternative for a release.

### Additional actual software Vulkan primitive evidence

`verify_composite_copy_vulkan.py /path/to/viewport-sample-source
/path/to/pristine-gamescope` compiles the exact pinned stock
`copyBufferToImage`, `copyImage`, `copyImageRegions`, and texture
state/barrier methods against actual Vulkan commands and pinned intrusive
Rc, with synthetic internal BGRA8 images allocated under the 16 MiB
per-image cap. This tests the same copy primitive, not the new
external/flippable-output qualification gate. Set both VK_DRIVER_FILES
and VK_ICD_FILENAMES to the **same trusted local lavapipe ICD manifest**,
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation and
VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT;
the fixture requires and explicitly enables Khronos validation and selects
only a CPU Vulkan physical device. ALLY_VULKAN_HEADERS and
ALLY_VULKAN_LOADER may identify trusted extracted headers and loader if
needed. The diagnostic is Linux-only and runs no trained model.

Actual local llvmpipe LLVM19.1.7: 12 exact BGRA8 readbacks, 33,708,176 bytes
across 4×2, 257×129 and 1920×1080, alternating two private image slots at
each extent. Each actual submit/fence retains command refs until actual
vkResetCommandBuffer, exact input/output bytes and refcounts verified.
Positive synchronization validation output contains no errors; a separately
compiled synthetic negative fixture with the copy barrier omitted produces
an actual validation diagnostic. Negative test uses a tiny software-only
image and disables core dumps.

The synthetic output producer uses a transfer upload, not the real
Gamescope base BLIT shader, and the images are private/nonexternal. Resource
allocation here is the test wrapper, not stock BInit; its exact private cap
and error fragments remain checked by the separate source/mock fixture.
No external queue/buffer ownership, actual compositor execution, present or
hardware NPU proof is implied.
