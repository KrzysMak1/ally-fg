# Proposed Stage 4: same-stock-command compute diagnostic

Source-only candidate after stages 0–3 on pinned upstream Gamescope
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`. Stage 3 compiled successfully
at ally-fg `8446bed58a2a56deed56a1f110e98849f50500d0`, run
[53197257326](https://github.com/KrzysMak1/ally-fg/actions/runs/53197257326)
(job 164736009405, 716/716, ELF SHA-256
`b2793e9817e19d0efb227673939207114359182794a4f0c0371552b545379ab3`).
Stage 4 is included in the separate compile-only workflow; it is **not
full-build or runtime-qualified yet**, not installed or activated. No NPU transport, model execution, generated presentation,
VRR or scheduler is implemented here.

## Explicit scope and input

A separate `ALLYFG_DOWNSCALE_APPID` must be a nonzero exact selected AppID
and `ALLYFG_RAW_IMAGE_CAPABILITY=1` must be set. Both capture mode AppID
variables set (`ALLYFG_SNAPSHOT_APPID` and `ALLYFG_DOWNSCALE_APPID`) disable
capture provenance; neither mode runs, even if the AppIDs match. With the
new variable unset the previous native-size diagnostic is unchanged.
There is no full-size or CPU fallback on downscale failure.

Reuses the Stage 1 real-main-surface provenance, exact acquire/release
objects, same-buffer invalidation, focus, ordinary single-layer base-only
composition, original external BGRA8 UNORM uncropped geometry (2..1920 ×
2..1080), transfer-source and backend framebuffer checks, SRGB color
metadata and opacity, exact queue/family, increasing commit ID. Further
requires the actual private Stage 3 raw sample capability record on that
texture, including same raw view/image handles, explicit modifier,
identity channel swizzle and actual sampled/linear-filterable bits. No
output/generated texture, screenshot or PipeWire capture, direct scanout,
composition override, cached/repeated/fade/overlay/blur/upscale/preemptive
pass is eligible. Real display content is never replaced.

The embedded compute shader is byte-for-byte the separately tested
[diagnostic_downscale.comp](diagnostic_downscale.comp) with the original
four normalized bilinear-clamped taps. See
[DOWNSCALE-DIAGNOSTIC.md](DOWNSCALE-DIAGNOSTIC.md) for software Vulkan
results versus actual original graphics shader (nine byte-exact cases,
one odd-extent max delta 1). The pinned Meson shader generator produces
its SPIR-V C header, but compute pipeline creation is lazy and gated.
The standalone and embedded GLSL source SHA-256 are both
`a1b30741354c82f992191c427afa57d27f2e38106b3b016dfca1cffd768d79e6`.
Fresh local `glslangValidator -V` produced the same raw SPIR-V as the
software parity fixture, SHA-256
`c53af92ca4f8abdf2a8e300ba3204eaac3488d1bd9f321480f21b1dcb81b224c`,
validated with `spirv-val --target-env vulkan1.0`. The generated C header
(`--vn cs_allyfg_diagnostic_downscale`, local glslang build 1115.2.0)
SHA-256 was
`ec7122b5c6e0c4eb10ab2137d610fb69fc01c97dbcaa43a0e509e0d8a0369a88`.
The hosted compiler version may differ; source equality is mandatory,
not an assumed cross-version binary hash.
The shader samples raw UNORM and writes exactly 393,216 packed BGRA
bytes (384×256, 1,536-byte stride), preserving all four channels; only
little-endian hosts are considered. No actual target driver parity,
source pixel values, hardware bandwidth or latency result is known.

## Private resource ownership and stock command

- One checked diagnostic compute pipeline/layout/sampler; one private
  descriptor pool with exactly two sets; two fixed storage-buffer
  allocations (each host-visible coherent, real allocation at most 2 MiB),
  permanently mapped, one preallocated timeline semaphore owner per
  slot. Device/queue compute support, required limits, function pointers, exact opaque-FD timeline IMPORTABLE
  plus compatible-handle feature query, creation results, map success and resources are checked. Descriptor
  binding 1 is initialized once to its slot buffer; binding 0 updates to
  the exact raw source view only on a reclaimed free slot. An unavailable
  optional resource disables the diagnostic; no stock output changes.
- Uses `SnapshotSlots` two-slot state and `CheckedWorker`. A slot may be
  reimported/updated only when Free and its semaphore has exactly one
  shared owner (the slot). Permanent opaque-FD timeline import is checked;
  duplicate the source FD, Vulkan owns it on success, failed import closes
  the duplicate. The original source FD/cache remains unchanged. The
  actual acquire counter must be at least the exact point, no waiting or
  signaling. Missing/failed import disables; an unsignaled point drops.
  The source acquire point value is snapshotted once. Khronos
  [`vkImportSemaphoreFdKHR`](https://docs.vulkan.org/refpages/latest/refpages/source/vkImportSemaphoreFdKHR.html)
  VUID 01142 requires no unfinished associated queue commands;
  [`VkImportSemaphoreFdInfoKHR`](https://docs.vulkan.org/refpages/latest/refpages/source/VkImportSemaphoreFdInfoKHR.html)
  requires matching semaphore type for opaque FD and does not permit
  temporary import of timelines. The slot uses a timeline semaphore and
  flags zero. Actual imported-payload re-use on target hardware is not
  qualified by the mock. The conservative stock-reset plus sole owner
  condition must remain true; no semaphore reuse when in doubt.
- In the existing `vulkan_composite` stock command, attach that semaphore
  dependency and exact source release object, set the Stage 1
  ALL_COMMANDS dependency-stage marker, and use stock
  `prepareSrcImage()/insertBarrier()` (GENERAL layout, shader-read access,
  import/export state). Bind private compute pipeline/descriptor,
  dispatch 48×32×1 workgroups. Record a precise
  COMPUTE_SHADER/SHADER_WRITE → HOST/HOST_READ buffer barrier for the
  entire output. The ordinary following composite rebinds its own
  pipeline/layout/descriptor set and retains the actual source texture;
  no private state in the stock descriptor ring, output texture writes,
  separate submission/queue/fence/wait, or new client-buffer lease.
- Mark slot pending only using the **actual stock submit sequence**.
  `garbageCollect` observes the stock scratch timeline and resets the
  completed command refs first; only then notify the diagnostic and poll.
  Pending slots require exact sequence completion and sole semaphore
  ownership before publication, and stable selected focus identity.
  CPU worker consumes only the mapped fixed bytes to an internal checksum
  sink (no raw pixels, hash, file, network or model output). WorkerDone
  must be reclaimed before another descriptor update or semaphore import.
  Busy slots drop, stale focus drops, no waiting. Invalid ticket/sequence,
  regressing completion or inconsistent ownership quarantines the
  diagnostic rather than reusing or freeing uncertain live resources.
  On shutdown stop/join the CPU worker; only destroy if no unknown GPU
  ownership remains, otherwise intentionally retain resources until
  process exit. No new GPU waits in shutdown.

This preallocates all new Vulkan objects and both host buffers; it does
**not** guarantee literal zero per-frame allocations. `dup()` and driver
import/update internals can allocate; the existing stock command's
`AddDependency`, `AddReleasePoint`, `prepareSrcImage`, submit vectors and
other wrapper operations may grow storage. Initialization of C++
shared ownership and existing stock allocations under no-exceptions can
terminate on OOM; this is not a recoverable hard-real-time allocation
policy. Explicit opt-in can change timing through added GPU work and
broader wait scope; no throughput claim or scheduling change inferred.

## Verification and release gates

```sh
GAMESCOPE_SOURCE_DIR=/path/to/pristine-pinned-gamescope \
ALLY_VULKAN_HEADERS=/usr/include \
  python3 tools/gamescope-integration/test_stock_downscale_api.py
```

The API-shaped mock uses actual Vulkan declarations and pinned C++23
`-fno-exceptions -ffast-math -Werror -Wmisleading-indentation` flags.
It checks private pipeline/descriptor/sampler setup, failed pipeline and
memory creation cleanup, unsupported/missing timeline import feature, two
coherent fixed buffers and semaphores,
missing raw proof, unsignaled acquire drop, exact same stock command/raw
view, compute dimensions and shader-to-host barrier, busy drop, actual
stock sequence gating and CPU completion, per-slot semaphore reuse only
after mocked stock reset, no extra allocations of the new fixed objects,
FD failure cleanup, conflicting gates and quarantine when an allegedly
retired command still owns the semaphore. Actual source patch applies
only after the first four patches; header and shader match standalone
sources exactly. The public compile-only script checks all five patches,
all eight headers and the source shader, then checks and hashes the
actual Meson-generated shader header after building. The source-test
job separately discovers and runs the strict API mock and patch fixture. Source tests check placement before ordinary stock
composition and after actual stock submit/GC reset. Mocks are not actual
DRM timeline import validation, shader execution (separately tested),
full backend compilation, real nested session or physical hardware.

Independent source review and full Stage 4 actual compile, then real
nested validation of source lifetime/recommit/focus/teardown, imported
timeline re-use and descriptor lifetime, actual driver capability and
shader parity remain mandatory. No NPU pixel handoff until those pass.
The user requires real VitisAI NPU inference; no CPU/GPU model fallback.
