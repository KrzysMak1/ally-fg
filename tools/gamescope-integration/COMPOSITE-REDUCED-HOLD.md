# Inactive private composite-domain reduced-pair diagnostic

Separate source alternative after exact Stage9 → viewport metadata → sample →
composite GPU-copy. The final overlay is
`gamescope-composite-reduced.patch`; it modifies only the prior private copy
owner header and rendervulkan.cpp, adding two headers. It is not registered
as a supported profile. Build consistently with the existing
ALLYFG_EXPERIMENTAL_COMPOSITE_GPU_COPY macro **and**
ALLYFG_EXPERIMENTAL_COMPOSITE_REDUCED. The latter is inactive without the
former (code is nested inside the earlier option). With the new macro absent,
the modified files recover the exact prior copy-profile bytes. At runtime,
even this alternative requires the existing selected copy gate plus
ALLYFG_COMPOSITE_REDUCED=1; without it the old copy diagnostic is unchanged.

## Actual source path and limits

The existing private-copy owner first validates the selected exact base and
prepared output, and allocates its existing two capped optimal nonexported
images. The new resource initializer admits two 1,179,648-byte coherent
storage buffers, each actual allocation capped at 2 MiB, and the original
exact RIFE RGB preprocessing shader (not an inference graph). Each slot has
its own descriptor set. Initial failure closes the private diagnostic only,
before recording any copy; no retry or render-thread wait.
After the actual stock copyImage has retained the exact owned private BGRA
texture, the additional dispatch reads only this private texture's identity
UNORM view (the stock member is named srgbView but constructed with
DRMFormatToVulkan(drmFormat,false), not the gamma-decoding alternate view).
It uses the actual stock dirty transfer→shader read barrier and direct
private descriptor/pipeline dispatch, then COMPUTE shader-write→HOST-read
buffer dependency. No further stock shader dispatch follows this admitted
plain BLIT branch. The existing single stock submit and actual timeline/reset
retire the copy and compute together. No new submit, client reference, extra
client read, foreign semaphore import, release point, presentation, or FFI.

The two slots retain their mapped output until actual copy command references
have retired; no descriptor or buffer can be reused while a command remains
pending. Only an exact current focus/commit stamp after reset qualifies a
completed slot. It becomes a private anchor; B can use only the other slot
until its exact current completion, so A is never overwritten by pending B.
Both finite normalized FP32 banks are validated and the prior A digest
rechecked before counting a pair. This is diagnostic integrity accounting,
not a cryptographic trust boundary. Anchor retention is revoked on invalid
current stamp, domain change (app/window/focus serial/connector/extent/refresh),
regressed timestamps or gap >100 ms between acquired-ready commit stamps.
Pending invalidation is irreversible. No inferred display PTS or model
deadline, no generated capture. An uncertain state or invalid bytes
quarantines the bounded owner; only actual completed/reset state permits
destruction. While A and B occupy both slots the producer drops the next
record without waiting. There is no worker, data export, CLI, pipe, GPU
model or CPU model inference. The finite-word and digest scans run on the
compositor owner thread after reset, and may add latency; no real-time
performance claim.

These are still **display-domain** normalized RGB tensors from already
composited pixels. Even identity viewport SDR is not proof of original
native source color or a valid RIFE model input. They are never exposed to
the existing Stage9 full-pair/RS01/RA01/SC01 or renderer interface.

## Actual software qualification

Run both diagnostics on the exact normal sample preimage and pristine
pinned Gamescope checkout:

```sh
python3 -B tools/gamescope-integration/verify_composite_reduced_source.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
python3 -B tools/gamescope-integration/verify_composite_reduced_vulkan.py \
    /path/to/viewport-sample-source /path/to/pristine-gamescope
```

As for the earlier composite GPU-copy fixture, use the same explicitly pinned
trusted lavapipe ICD manifest (both loader variables), Khronos validation
and synchronization validation. The Vulkan test executes the exact actual
new compute class, exact existing shader, stock command copy/dirty/barriers
and actual private texture readback in the same submission, using synthetic
internal images and stock transfer upload rather than the real compositor
BLIT. Observed llvmpipe LLVM19.1.7: 12 native exact readbacks
(33,708,176 bytes), 12 normalized RGB tensors including varying alpha,
three extents, max FP32 absolute error 1.97980918e-7 vs independent
aligned-corner bilinear reference; no validation error. Every output word
was checked, and each actual fence/reset returned stock image refs to one.
The source test uses actual stock copy/cap/barrier fragments with a mock
compute backend and proves exact prior source restoration, pair anchor
retention, busy drop, latest exact/current/revocation, gap bound, unexpected
anchor mutation and invalid FP32 quarantine and initialization refusal.

## Real runtime HOLD

Exact Gamescope headless backend Present returns 0 without composing; SDL
backend uses Vulkan swapchains, excluded by the existing copy gate.
The only non-DRM stock route is nested Wayland forced composition, requiring
a valid imported external buffer, true client DRM acquire/release timeline,
and a genuine local render-node/syncobj. The software Lavapipe preflight
already measured no external semaphore FD and no DRM render node, so private
Weston (including headless Pixman without DMA-BUF import) cannot supply these
missing child capabilities. See [NESTED-VALIDATION.md](NESTED-VALIDATION.md).
No extension bypass, fake backend Present or implicit-sync substitute.

A future controlled private nested Wayland fixture would need actual render
hardware or a genuinely capable virtual GPU+DRM driver, parent compositor
DMA-BUF import, exact native xdg-shell client using DRM syncobj timeline and
synthetic BGRA DMA-BUF, same dimensions, no cursor/overlays, explicit
--force-composition and --disable-color-management; the stock app ID is
derived from the client PID's cgroup or SteamLaunch process hierarchy,
not xdg-shell app_id alone. Artificial IDs in such a private fixture could
only qualify diagnostics, not production title authority. No such capable
environment is provided here. Full new compositor compile/runtime and
actual hardware inference remain HOLD.
