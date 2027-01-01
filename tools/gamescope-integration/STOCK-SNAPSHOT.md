# Stage 1 experiment: readback inside the existing real-base composite

**Source and mock qualification only.** This is not a full Gamescope
build, actual GPU readback, active NPU pipeline, generated-frame
presentation or VRR support. Do not install it as the system compositor.
It succeeds stage 0 at the exact pinned
[Gamescope commit 7b1e43e](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0).

## Why not an independent extra submission?

The pinned [backend.cpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/backend.cpp#L90-L139)
can replace a backend framebuffer's release point on recommit; the final public
reference also clears it. [Timeline.cpp](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Timeline.cpp#L112-L135)
signals a release point when its object is destroyed. Holding a texture or
commit alone does not establish exact release-point ownership. Also, the
[official explicit-sync protocol](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/staging/linux-drm-syncobj/linux-drm-syncobj-v1.xml)
warns that later timeline signals advance earlier points, and recommends
separate release timelines per buffer. Retaining a release object alone
cannot prevent an unrelated later signal. An independent extra capture
submission extending client-buffer use beyond stock rendering was rejected.

## Narrow alternative

- Default-off separate `ALLYFG_SNAPSHOT_APPID`. In
  [steamcompmgr.cpp:paint_window](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L2935-L3021),
  provenance is set only at the ordinary real-base call from `paint_all`
  with matching AppID, window sequence, actual raw texture and main surface.
  Cached/paused/fading/abandoned/override/Steam/streaming content is rejected.
  The tag is weak and cleared after the normal connector Present, before
  screenshots. An explicit per-texture commit ID is invalidated on any
  same-buffer recommit including discarded and non-toplevel paths, so the
  previous weak release object remaining alive is not sufficient.
- `vulkan_composite` only accepts one ordinary main layer, no overlay,
  subsurface, cached upscale, blur, partial composition, screenshot, PipeWire,
  ReShade, pre-upscale or repeated frame. This intentionally covers only
  a small subset of Gamescope frames; direct scanout is unchanged and yields
  no snapshot. Selects original external, transfer-source, uncropped
  SDR BGRA8 UNORM buffers at 2..1920 x 1080 with backend framebuffer and
  exact still-live acquire/release objects originally attached by
  `update_wayland_res`. No implicit synchronization assumption.
- In
  [rendervulkan.cpp:vulkan_composite](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/rendervulkan.cpp#L4469-L4767)
  record the copy into the actual stock command before its dispatch.
  Check the real explicit acquire timeline via checked opaque FD import
  and nonblocking counter query, then add its dependency and exact release
  object to that same wrapper (no separate command/fence/source lease).
  For this specific marked command, broaden stock submit's dependency
  stage from compute/color to ALL_COMMANDS so transfer is included; the
  marker is cleared by stock reset. The stock bind retains the source,
  end() handles external export, and reset() clears refs at completion.
  No modification to application's feedback, backend display, or overlays.
  This preserves the stock *command lifetime*, not a claim that arbitrary
  multi-buffer shared release timelines are safe or that stock bugs are
  fixed. Any verified actual source lifetime violation is a HOLD.
- Exactly two host-visible coherent staging allocations (8,294,400 bytes
  each, capped at 16 MiB per allocation) created lazily on explicit opt-in.
  No per-frame staging reallocations; third busy slot drops. A
  transfer-write→host-read barrier is recorded in the same command.
  `submit()` returns the actual stock timeline sequence;
  `garbageCollect()` reports the genuine completed counter after stock
  command reset, and the next compositor-loop poll only publishes a slot
  whose sequence is completed and focus identity still matches.
  No separate `QueueSubmit`, fence, command pool, or GPU wait. Stock waits
  in backend Present (e.g. DRM, Wayland) are untouched. Driver calls and
  first initialization may add latency. No real-time performance claim.
- The worker touches bounded complete bytes to verify CPU ownership only;
  no pixel/hash output, file/network write, model or inference. Uses
  checked pthread startup compatible with pinned `-fno-exceptions`.
  Vulkan optional operation failures disable the diagnostic, and invalid
  provenance/acquire points drop. Stock C++ allocation and stock submission
  failure behavior is unchanged; no exception-based recovery.
  Shutdown stops/joins only its CPU worker; if stock completion is not
  observed, it deliberately retains mapped staging until process exit.
  No extra Vulkan shutdown waits or early release of in-flight buffers.

## Tests and limitations

The tests use real Vulkan header declarations but substitute Gamescope
and Vulkan call fixtures. They prove bounded slots, actual header syntax
with pinned Meson flags, rejected stale/recommitted/null-backend/expired
release and unsignaled acquire points, exact release kept by the mock
stock command rather than the staging pool, completion sequence gating,
focus rejection, explicit transfer-host barrier, and pthread startup
failure. Pinned upstream hashes, patch application, embedded header
equality, transfer wait stage and stock completion placement are separately
checked. These are not a full compositor compilation or driver execution.

A real isolated nested source build with validation and controlled explicit-sync
fixture (including same-buffer recommits and surface/focus transitions)
must precede any pixel handoff to the NPU worker. Full DRM/Game Mode,
direct scanout admission, overlays, race-free lifecycle epochs, deadlines,
result identity, and real VRR remain separate prerequisites. The current
single-layer contract cannot claim broad gaming support or preserve
capture through overlays. The optional copy might increase ordinary
composite latency; measure that explicitly. Generated content must never
enter the capture provenance.

Apply only in a pristine isolated reviewed source copy:

```sh
git apply /path/to/ally-fg/tools/gamescope-integration/gamescope-stage0-observer.patch
git apply --check /path/to/ally-fg/tools/gamescope-integration/gamescope-stage1-stock-snapshot.patch
```
