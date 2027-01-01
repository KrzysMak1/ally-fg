# Native compositor-owned integration design (next implementation)

Pinned upstream:
[ValveSoftware/gamescope @ 7b1e43e0d713808195b561b1544a9c37ad6ad2a0](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0).
This is a **proposed implementation sequence**, not an implemented
display backend. The stage-0 patch and offline tests are separate from
the source-level future hooks below.

## 1. Observe the actual selected, acquired game base frame

- `src/wlserver.cpp:PrepareCommit` (lines 153–207) extracts syncobj acquire
  and release timeline points, surface state and app presentation feedback.
- `src/steamcompmgr.cpp:import_commit` (1838–1892) imports the actual
  wlroots buffer/DMA-BUF as a CVulkanTexture, memoizes buffer ownership,
  and creates a commit_t, **not necessarily ready**. Do not infer on import.
- `src/commit.cpp:OnPollIn / Signal` (50–88) wakes the compositor with a
  ready commit after its fence; OnPollHangUp marks abandoned. The
  compositor `handle_done_commit` (8876–8974) selects a queued commit,
  may hold it for application timing, marks done and selects the focused
  real base. This is the earliest reviewed observer seam; the stage-0
  patch attaches only here.
- Use explicit owner-selected AppID plus `window_seq`, unique surface
  lifecycle generation, geometry/color epoch, display connector epoch,
  `commitID`, actual source dimensions, and monotonic acquired/latch
  time. IDs are global and may have gaps; do not assume adjacency.
  Origin must be the genuine game buffer, not a generated texture,
  compositor screenshot, Steam overlay or other app. Resolve legitimate
  Gamescope WSI override identity through its existing surface association;
  reject ambiguous override/decoration/surface trees initially.

This hooks compositor ownership without injecting into the game, binding
private Wayland protocols, or acquiring extra DRM resources. It is
compatible in principle with host Gaming Mode and nested Gamescope,
but backend behavior is tested separately.

## 2. Bounded real-base snapshot and NPU handoff

The actual compositor texture/commit owns lifetimes and app feedback.
`commit_t::~commit_t` discards feedback and unlocks the underlying buffer
through wlserver. Keep real commit refs until the dependent snapshot is
complete, and do not pass mutable `wlr_surface*` or naked buffer pointers
to a worker. Rc uses atomic reference counts, but that does **not** make
any texture access or global Vulkan queue thread-safe.

Relevant native APIs:

- `src/rendervulkan.hpp:CVulkanTexture` exposes format, dimensions, content
  width/height, transferSrc, mappedData, rowPitch, dma-buf attributes,
  vkImage, outputImage and queue-family metadata.
- `src/rendervulkan.cpp:CVulkanCmdBuffer::copyImage / copyImageRegions`
  (1865–1903) asserts equal size/format, prepares external import/export
  ownership, records image transfer and retains source/destination refs.
  Use only eligible real textures with TRANSFER_SRC and exact compatible
  SDR BGRA8 image format; do not accidentally copy a compositor output or
  assume cropped content equals its allocation extent.
- `CVulkanDevice::commandBuffer / submit / completedSeqNo` (1292–1430)
  use mutable shared command pools, descriptor/submission rings and
  timeline state. Submit snapshot work on the existing compositor-owned
  Vulkan execution path; **do not call these from the NPU worker**.
  Validate the external timeline acquire and release paths (see also
  GetBufferWait and AddDependency around 9243–9351 and 9541 in
  steamcompmgr.cpp). Hold source until the actual copy is complete.
- Preallocate a small dedicated snapshot pool (e.g. active + latest
  pending), checking BInit failure rather than crashing. Do not reuse
  `vulkan_acquire_capture_texture` blindly: its underlying pool asserts
  on failed allocation at rendervulkan.cpp 3867–3911. No per-frame
  device creation; no unbounded queue or wait on render thread.
- Honest first data path: a checked mappable linear BGRA8 staging image
  or host buffer, exact pitch/cropped size, GPU transfer-to-host memory
  dependency, completion and CPU visibility. Do not equate a timeline
  counter read with all needed host/invalidation synchronization; verify
  the required host-read barrier and successful completion before reading.
  Coherent staging is preferable, otherwise invalidate aligned ranges.
  Copy pixels only from the ready snapshot and convert stride/channel
  order off the render thread if the staging slot is retained safely.
  Release/reuse GPU resources on the compositor-owned side after worker
  acknowledgement. Alternatively pass a compatible DMA-BUF with exact
  plane/modifier/FD ownership and acquire/release synchronization in
  a future low-copy path. No screen grab or recursive display source.

Use `LatestWorker<Job,Output>` as the tested admission pattern: one
active job, one replaceable pending job and one latest result;
try-lock producer/consumer, discard superseded results. Actual
NPU coupling must use the existing reviewed strict XDNA worker protocol,
not the metadata observer or test callback. Keep a persistent admitted
worker outside the compositor thread, with fixed model/worker source,
proper readiness, process-level absolute deadlines, finite/bounded
typed tensor validation and generation+pair identifiers. Hardware
admission must independently prove actual NPU use and reject mixed/CPU
provider execution; do not treat a worker reply as physical attestation.
On failure/timeout/cut/focus change, invalidate queued work, retire safely
and continue showing **real game frames only**, with no CPU/GPU model
fallback. No worker-side Vulkan command pool ownership. Use bounded
payloads/cheap handoffs; the example worker's shutdown is cooperative and
needs a process supervisor for a hard limit.

`PairGate` checks fresh real base commits, exact selection epochs and
strict monotonic IDs/timestamps, bounded gaps, exact ticket, NPU and
field admission, deadline, actual real-A boundary and connector readiness.
It is not a scheduler; pass verified domain tokens and actual connector
observations, not HeldCommits or guessed swap timings. Clear source and
worker state on resize, colorspace, surface replacement, connector
hotplug, focus or model reset. A stale completion cannot enter a newer
epoch.

## 3. Compose into an owned GPU texture, not the game's buffer

The native RIFE shader's distinct GPU ABI is
[tools/rife-renderer](../rife-renderer); the original DualPyr engine
uses a different descriptor/tensor contract. Use whichever model has
been genuinely admitted on XDNA. For RIFE, compose only the fixed
midpoint of the exact A/B pair, returning BGRA8 matching source
dimensions and color encoding. No arbitrary phase, fake flow, or
upstream model substitution without its own qualification. The existing
Rust native compositor is useful offscreen proof but creates independent
devices and blocks on host readback; it is **not** directly callable
inside Gamescope's render thread. Port shader execution into
compositor-owned Vulkan resources or integrate a compatible external
texture with the full import/sync ownership agreement.

`paint_all` (3397–3824) paints the real base window plus separate
subsurface, overlay, notification, cursor and color-management layers.
`paint_window_commit` (2866–2931) chooses texture, transform,
colorspace, filter, opacity, z-order; `paint_window` caches real base
commit ID and plane geometry (3017). Extend this with a distinct
base-frame selection kind Real/Generated, generated texture and own
acquire dependency. On a synthetic selection **only** replace the
eligible base image with the resolved texture of exactly matching
geometry/SDR encoding; preserve touch/mouse transform and separately
paint actual overlays/cursor/subsurfaces. Never carry B's real
acquirePoint/HDR metadata onto an unrelated synthetic texture or
insert the generated image into a wlroots app commit queue. Use
`FrameInfo_t::Layer_t::tex / acquirePoint` (rendervulkan.hpp
315–340) with correct lifetime, and mark generated separately for
stats. Never modify real HeldCommits to masquerade as app content.
Real-only capture uses the original commit source, never the substituted
output, avoiding recursion.

## 4. Causal midpoint scheduling and physical presentation

Real frame A must actually precede the midpoint and B must follow it.
The model requires two real frames, so reliable 2X interpolation needs
look-ahead/buffering (roughly one source interval) or drops late
midpoints; presenting B and then retrospectively inserting M is invalid.
Do not infer presentation from `commit_t::present_time` alone (set
when a buffer signals in commit.cpp), cached/latched real commit, or
Wayland frame callbacks. Extend connector-specific feedback mapping
so the scheduler knows the actual real A/B presented identities and
does not generate fake app feedback.

Relevant scheduler and backend seams at pinned revision:

- `steamcompmgr.cpp:hold_done_commit / handle_done_commit` preserves
  app timing targets/FIFO and relative anchors. Real callbacks and
  presentation feedback are handled separately around 11651–11691
  (steamcompmgr_flush_frame_done / handle_presented_xdg/xwayland).
  The current compositor has latch/predicted feedback semantics; a
  deliberate base display delay must be accounted for and not blindly
  reuse/rewrite these reports. Preserve each original frame's feedback
  and ordering exactly once; synthetic draws emit no extra app callback,
  present ID, acquisition credit or fake real FPS.
- Main loop around 11225–11252 and 11822–11943 selects Normal/Async/VRR
  flip type. For VRR it respects IsVRRFlipReady and
  PresentationFeedback().CurrentPresentsInFlight()==0. Add a distinct
  generated-ready candidate (not fake real hasRepaint). Use compositor
  scheduler clock, predicted/actual connector refresh, bounded
  interpolation deadline and existing waitable/timer wake mechanism
  (nudge_steamcompmgr / vblankmanager). Do not busy poll, force
  unlimited refresh, mark changed pixels bRepeatFrame, or let synthetic
  completion update the real content counters. On missed deadline,
  wrong order, no available flip, scene cut or policy change drop M
  and present real content according to normal Gamescope rules.
- `paint_all` calls the current backend connector's
  `Present(&frameInfo, async)` at 3823. Keep this single owner of
  presentation; don't acquire separate KMS DRM master. The DRM path
  checks actual vrr_capable and VRR_ENABLED properties and
  FrameInfo.allowVRR at DRMBackend.cpp 4312–4320. Direct-scanout vs
  composition decisions around 5162–5333 and resource lifetime/page
  flips must remain respected. A generated texture may force normal
  GPU composition; measure it rather than claim preserved direct
  scanout or zero-copy.
- Nested Wayland connector `Present` in WaylandBackend.cpp 1087–1165
  depends on host composition/scanout and `IsVRRActive` (1224) also
  checks host VRR. Successful nested presentation does not prove the
  embedded DRM Gaming Mode/VRR path.

## Acceptance order

1. Apply-check and compile patched **isolated** pinned Gamescope; stage-0
   observe one authorized test app, count original commits, confirm no
   Steam/other app or synthetic observation, unchanged real feedback
   and input. This directory only has source/apply/unit evidence so far.
2. Add the actual owned snapshot/pool and persistent NPU worker under
   the same opt-in app selection. Test bounded queues, stale/reset and
   timeout with synthetic fixtures first, then strict NPU runtime and
   physical counter verification on the Ally.
3. Validate generated texture import/pipeline and A/M/B timing and
   real feedback in isolated nested test, including starvation,
   focus/resizes, overlay/menu/cursor, cuts, FIFO/mailbox and worker
   failure. Never infer from an output surface.
4. Only after tests, validate separately on embedded Gamescope with
   actual 60/120 Hz and VRR on/off, measured flip logs and real vs
   generated rates, latency/frametime regressions and thermal/power.
   Install/replace the user's compositor only with explicit later
   approval and an easy rollback. No physical AMD or production
   Gaming Mode claim until those observations succeed.
