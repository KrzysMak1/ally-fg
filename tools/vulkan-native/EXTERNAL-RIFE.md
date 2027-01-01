# Caller-owned RIFE composition into a dedicated storage image (source only)

The synchronous `RifeMidpoint` still owns its own Vulkan instance, device,
queue, output image, submit/fence and readback. It cannot safely draw into
an independently allocated Gamescope image. Stock dedicated output uses
`STORAGE | TRANSFER_SRC | SAMPLED`, **not** `COLOR_ATTACHMENT`; simply
reusing its fragment pipeline would violate the actual image usage.

This separate Rust `ExternalRifeRecorder` and
[`rife_compose.comp`](../rife-renderer/rife_compose.comp) use the exact
same RIFE backward-flow, aligned-corners gather, bilinear FP32 model
field interpolation, border clamping, native sampling, sigmoid A weight
and opaque-alpha blend math as the existing fragment shader. Compute
writes logical RGBA to an identity B8G8R8A8_UNORM storage view with exact
BGRA memory ordering, using formatless storage write. It neither runs
inference nor transforms flow into another model. The same typed
`RifeInputs` received by the Rust `rs01-controller` diagnostic callback
is used (native retained BGRA A/B and verified packed RGBA32F/R32F
fields). Strict original shape/finite validation and the receipt ABI's
model-pixel ±383 X / ±255 Y bounds are rechecked before staging.

## Required caller facts and exact capabilities

The unsafe constructor requires a caller-owned actual instance/physical
and logical device, exact enabled compute queue/family, negotiated Vulkan
1.3, actual `shaderStorageImageWriteWithoutFormat` logical enable and
trusted SPIR-V (not user-provided arbitrary code). It checks matching
physical API/feature, compute workgroup limits and each exact optimal
input image format/features/extent/sample/memory bound. The recorder
allocates only four private upload/image pairs, descriptor set, sampler
and compute pipeline through the existing offscreen private resource
helpers. It never creates/destroys the caller device; setup is off the
render thread. The private images are full native A/B and 384x256 flow/
mask; this prototype uploads retained CPU originals and is not zero-copy.
No live capture or latency qualification follows from this design.

Each unsafe record call requires a begun primary command buffer outside
rendering on that exact queue family/device. Target metadata must come
from the actual caller-owned image creation and lifetime state, not from
unverified flags. Check exact device/queue/family/extent, raw BGRA8 UNORM,
source callback extent (not merely equal byte count), STORAGE usage, GENERAL layout, nonnull image/view and no handle alias
with inputs. Actual identity swizzle, image/view pairing, nonaliasing
memory, one mip/layer/sample, exclusive ownership and prior synchronization
are caller safety preconditions, not introspectable from raw Vulkan
handles. Optimal targets use exact physical `FormatProperties3`;
explicit DRM linear targets require actual modifier enablement and the
exact one-plane modifier 0 in a bounded 128-entry `DrmFormatModifierPropertiesList2EXT`
query without a union of modifiers. Both require `STORAGE_IMAGE` and
`STORAGE_WRITE_WITHOUT_FORMAT` `FormatFeatureFlags2` bits. In particular
the existing allocator's basic storage feature query is **not proof**
of the extra formatless-write capability on the actual modifier. The
caller must establish logical enablement, exact same physical/logical
identity, actual modifier/layout and trusted current host feedback before
external use. There is no successful DRM export/import measurement here.

No COLOR_ATTACHMENT or TRANSFER_DST usage is added to the output, no
implicit output allocation, and no stock ring is used. Output stays in
GENERAL, with a pending compute `SHADER_WRITE`; the caller owns the
pre-dispatch GENERAL transition and all post-dispatch barriers, queue
ownership/release, submission, host acceptance, and external buffer
retirement. The recorder neither submits nor waits nor accesses Wayland,
DRM fds or target memory from the CPU.

## Integration boundary and lifetime

A trusted future controller may use its existing `with_diagnostic_renderer_input`
callback, passing its actual `FrameExtent` as well as `RifeInputs` to `record` only for the exact
current retained pair and an independently admitted dedicated target.
It must independently check pair current/epoch/deadline/receipt and
output ownership before actual submit/use. Receipt admission can fail
**after** executing the callback; in that case never submit the command,
reset/discard it, recover `outstanding()` for cleanup correlation and
retire it. This method is not a new inference authority. A failure from
record must also be handled by the outer owner; do not treat a nested
`Result` as success or retry a consumed pair.

Only one outstanding recording can exist, with exact process-unique
recorder/serial/command correlation. Validate input/target before touching
commands, then copy immutable verified bytes into private coherent upload
memory; establish private transfer→compute dependencies and issue only
`cmd_dispatch`. No borrowed source byte pointers survive the call. The
caller owns queue submission and actual completion. `retire(ticket)` is
unsafe and requires actual completion (or never submitted) **and** command
reset/free/definitive discard such that it cannot be resubmitted. A fence
alone does not retire an executable command. Only then may private
resources be reused or destroyed. No wait/free of target even on drop.
Dropping an unretired recorder deliberately leaks its private Vulkan
objects rather than waiting on an externally owned device or destroying
in-flight resources; the caller must quarantine the device on unknown
completion. No ordinary owner path may drop it pending or race descriptor
updates/target reuse. Production activation remains HOLD pending actual
source capture/queue/receipt/host import/output order/retirement proof.

## Neutral software Vulkan fixture

Use trusted locally installed glslangValidator/spirv-val, validated CPU
ICD, and an isolated build directory. This fixture has no physical DRM
node, no GPU/NPU model fallback and no host import.

```sh
T=$(mktemp -d)
glslangValidator -V --target-env vulkan1.3 tools/rife-renderer/rife_compose.comp -o "$T/rife_compute.spv"
spirv-val --target-env vulkan1.3 "$T/rife_compute.spv"
cd tools/vulkan-native
# Explicit trusted Lavapipe ICD manifest, layer path as installed locally.
VK_DRIVER_FILES=/absolute/path/to/lvp_icd.json \
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation \
VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT \
RIFE_COMPUTE_SPV="$T/rife_compute.spv" \
 cargo test --offline --locked external_rife_tests::caller_owned_compute_target -- --include-ignored --nocapture
```

The real test owns its VkInstance/Device/queue, BGRA8 storage target,
command buffer and host readback. It records into a caller-created
641x361 non-workgroup-aligned target, asymmetric original frames with
nonzero X/Y offsets and spatially varying mask, then submits itself,
compares every logical BGRA pixel against the independent scalar
composition reference (max error 1, opaque alpha), resets command and
retires. Repeats through the same recorder/target and checks invalid
usage/format/extent/device/family/layout, unenabled modifier path,
invalid fields, overlapping recording and stale retirement refusal.
The shader's SPIR-V has `StorageImageWriteWithoutFormat`, binding 4
storage `OpTypeImage ... Unknown`, and local size 8x8x1. It is not a
model shader. No production Gamescope source is changed.
