# Inactive private RIFE composition command ownership

This is a distinct source prerequisite after the current exact
worker-pending composite overlay. It changes only rendervulkan.hpp/cpp
with optional ALLYFG_EXPERIMENTAL_PRIVATE_RIFE_COMPOSITION and requires
the previous private copy macro. No caller, shader registration, stock
pipeline selection, runtime switch, application buffer access, worker,
renderer or generated presentation is added. Both previous source files
are recovered byte-for-byte when the new macro is absent.

## Actual source mechanics

The existing private-copy allocation cap (16 MiB per texture, bounded
1920x1080, actual memory requirements checked before allocation, no
foreign/imported/flippable/exportable/mappable/linear memory) is extended
only for an explicit new private render-target argument. The new
private render marker is exclusive from the existing private copy
marker and only earned after successful allocation and initialization.
The private render target additionally requires storage usage; ordinary
private source-copy allocations continue to reject storage. No output
image/swapchain/client or backend framebuffer may be admitted. Exact
cap refusal and memory cleanup remain unchanged, and swapchain
initialization clears both markers. The stock BGRA8 UNORM identity
view is the non-gamma-decoding srgbView spelling. The existing pinned
logical-device feature setup enables shaderStorageImageWriteWithoutFormat;
the helper additionally requires actual sampled, linear-filter and
storage image optimal-format features.

The future owner must already hold exact immutable retired native A/B
textures from real stock command reset and qualified current data;
helper does not establish that authority. It checks private markers,
distinct objects and Vulkan images, exact dimensions and format,
nonexternal/nonoutput/nonmapped/no backend FB, prior A/B queue family,
output legal queue family, owner-only intrusive refcounts of one and
empty fresh stock command texture/binding state on the exact global
device/queue/family. Any refusal is before command modification. The helper
checks texture/binding state only, not all stock command internals. A future
actual isolated-command caller must independently prove a fresh/reset
command with empty release points, external dependencies and signals, used
descriptor sets and LUT state; no reuse of an arbitrary partially recorded
stock command. No such caller is attached.

On success the actual stock command retains exactly three private Rc
references (A, B and output). It prepares A/B as source and the private
output as destination using stock command state, then records the
ordinary output layout transition. Crucially, a previous stock command
reset clears dirty metadata, and the previous GENERAL image flush may
have dstAccessMask=0. The helper adds an explicit same-queue
GENERAL→GENERAL TRANSFER/SHADER_WRITE→COMPUTE_SHADER_READ image dependency
for both A/B. It does not import, signal or create a release point.

A separate mark-written helper, callable only after an actual trusted
dispatch, checks the exact third retained output and its prepared private
texture state and uses stock markDirty, enabling subsequent normal
barriers. Neither function proves a dispatch or real receipt. A caller
must separately retain its actual field descriptors/resources until
the command is definitively reset. Reclaim of native source and output
ownership must be tied to the exact actual stock submitted command
sequence, stock timeline completion, actual command reset and all
private refs returning to one. An arbitrary sequence or numeric
completion is not that proof. There is no actual stock renderer
submission or generated presentation integration here.

## Actual bounded diagnostic

Run against the exact worker-pending preimage and pristine pinned Gamescope
7b1e43e0d713808195b561b1544a9c37ad6ad2a0 checkout:

```sh
python3 -B tools/gamescope-integration/verify_private_rife_composition.py \
    /path/to/worker-pending-source /path/to/pristine-gamescope
```

As in earlier fixtures use a trusted explicit lavapipe ICD manifest in
both loader variables and enable Khronos plus synchronization validation,
along with trusted Vulkan headers and loader. Strict test verifies exact
prior bytes, actual private copy/storage cap and exclusive marker
fragments, exact stock copy/state/barriers and new ownership methods
compiled against real Vulkan calls and pinned intrusive Rc.

Actual local llvmpipe LLVM19.1.7: three cases / 24 BGRA pixels from the
exact existing RIFE composition compute shader, using only synthetic
constant field textures: A positive backward gather with border clamp,
B negative backward gather with border clamp, zero-flow midpoint.
Each channel within one 8-bit value, alpha 255. Actual first stock-like
upload/copy submission completes and command reset returns native A/B
refs to one; subsequent real isolated command retains all three exact
private refs, executes the shader and reads back the synthetic output,
then real fence/reset returns all refs to one. The independent synthetic
field resources remain fixture-owned through fence, not real NPU
results. Aliasing, wrong target and extra reference reject prior to
recording; explicit Khronos synchronization validation reports no
errors. Actual private storage allocation here is the test wrapper,
not the full stock BInit; its exact gate/markers and cap fragments are
separately source/mock tested.

The previous worker-pending lease releases only after exact worker cleanup
ack and discards results. The actual Rust reduced-only controller similarly
consumes metadata and discards fields. Neither grants renderer output or
authority. No actual receipt-field boundary, renderer ownership handoff,
stock compositor full compile/runtime, physical GPU or NPU, generated
presentation, or real-time scheduling is claimed. No CPU/GPU model
inference executed.
