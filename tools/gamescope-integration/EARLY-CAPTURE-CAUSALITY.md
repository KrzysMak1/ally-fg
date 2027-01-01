# Before-real capture and presentation causality (inactive)

The actual Stage9 owned-pair diagnostic is not an early input to a
live M-before-B scheduler. This is a separate causal limitation from the
[backend ordering HOLD](GENERATED-PRESENTATION-HOLD.md) and from NPU
execution speed. Pinned stock Gamescope is
`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`, with the exact ordered
Stage0–9 patch stack. No stock code, timer, display or model is activated
by this source-only analysis and regression test.

## Exact current path: B already crossed the stock handoff attempt

In the normal selected full-composite path:

1. `commit_t::OnPollIn` closes its fence and `Signal()` records acquire-ready
   `present_time` and publishes `CommitDoneEntry_t`. This is not a physical
   display timestamp. `handle_done_commit` subsequently selects the real
   commit, respects the existing present timing/limiter and sets its `done`
   flag and selected base `HeldCommits` before old entries are erased.
2. The stock main loop handles Xwayland/XDG done commits, then emits its
   stock application frame callbacks/presentation feedback on vblank
   **before** the `paint_all` call. Generated output must not enter this
   app commit/feedback path.
3. The normal paint-derived `FrameInfo_t::AllyFgBase` selects B's actual
   real source. `vulkan_composite` records Stage7/9 reduced FP32 input and
   full native source in **the same stock command as B's ordinary paint**.
   The capture ticket receives that exact stock sequence after `g_device.submit`.
4. Nested `CWaylandConnector::Present` waits/reset on the stock full
   composite, presents its output layer, commits the planes and flushes.
   The ordinary embedded DRM full-composite path waits/reset, prepares
   and calls `Commit` with the normal output. Neither is an atomic
   two-temporal-state reservation; a return or flush does not prove display.
5. Crucially, stock `vulkan_wait(..., true)` resets the command buffer but
   does **not** call `downscale_note_completed`. In the applied Stage4/7
   overlay only `CVulkanDevice::garbageCollect` notifies this sequence
   after reset. The main loop calls `vulkan_garbage_collect()` at the end
   of the iteration, **after** `paint_all`/backend `Present` has returned.
   Only then does `capture_poll` seal and publish the completed slot to
   the Stage9 worker. The worker copies both native and reduced bytes
   before WorkerDone, and only its owned-pair callback could feed a
   subsequent model job.

Thus Stage9's pair callback is necessarily **after the B stock handoff
attempt** for its own ordinary B composite, even if GPU completion and
inference took zero time. B may actually be presented, rejected, coalesced
or discarded; no claim of actual scanout follows. On DRM prepare failure,
Stage9 can be post-Present-attempt without any actual Commit ioctl; this
still grants no reservation or authorization for M. It is not safe to insert
M before the same B by assuming B is still pending. If B was rejected,
that does not create authorization to show M instead. Direct scanout,
repeated frames, overlays and alternate stock paths are not eligible
Stage9 captures. No inferred vblank delay, host callback or output
retirement evidence can reverse a real request already handed off.

## Concrete pre-handoff candidate boundary and required new ownership

A future separately implemented early-capture owner would start from
**the compositor thread, after done-commit selection and its lock scope,
before stock app feedback/paint**, not the fence callback, screenshot or
Stage9 worker. In the actual loop this is after Xwayland
`handle_done_commits_xwayland` and `steamcompmgr_check_xdg`, before
`handle_presented_xdg`/the presentation feedback block. This gives a
candidate exact selected real B that is done, non-abandoned, with current
window/main-surface/app/commit identity and selected raw SDR texture.
It is not a new presentation reservation or an independent acquisition
proof by itself. A future owner must revalidate exact selected focus,
texture commit generation, current connector and current source after
acquiring/recording and before every handoff. No selection from the
Steam UI, stale previous client image, generated image or whole screen.

The following changes are required before any scheduling activation:

- Independently establish that the real B image is readable **before**
  its ordinary `Present` boundary. The acquire fence/point must be actually
  signalled and the correct external layout/queue-family ownership and
  exact release point proven. Fence completion alone does not grant
  foreign image access. This must not signal the client's release early,
  retain its public buffer after stock release or let app writes race GPU
  sampling. Existing Stage9 proof/storage is for its own stock command,
  not transferable to a distinct command automatically.
- Preallocate bounded private A/B full-resolution and reduced inputs,
  private command/descriptor/semaphore resources on a verified Vulkan
  owner. If independent capture is admitted, copy B *before* handing
  B to stock, retaining exact resources until its actual GPU completion
  and reset, then pass immutable private bytes only to the worker. On
  busy, unknown synchronization, source replacement, device loss or
  missing admission, do **not** block or hold the ordinary real frame.
  Existing `CVulkanDevice::commandBuffer()` may allocate; the shared
  descriptor ring can wait with `~0ull`; `submitInternal` uses the one
  stock queue and its sequence/ref ownership. Calling these from the
  acquire callback or inventing a second queue/lease is not justified by
  the pinned code. A new owner must prove bounded extra work and
  queue/client release behavior on the driver; no unconditional early
  submit or forced wait is approved here.
- The source/capture owner alone is insufficient. The backend must supply
  an actual pre-handoff, connector-epoch-bound ordered M-before-B reservation,
  checked on the compositor owner and still available when M is ready.
  Until that contract exists, immediately continue normal real B, even if
  a private early capture is available. If a distinct valid C/geometry/
  focus/current identity arrives, revoke A/B; a late NPU result cannot
  restore the lost opportunity. The [bounded lookahead policy](REAL-LOOKAHEAD.md)
  already expresses conditional hold/release/offer decisions; it must not
  be armed by timestamps or the fact that B is selected/acquired.
- Only after exact real B source ownership, independently qualified AMD
  XDNA model output, current source, exact output target completion and
  actual backend reservation all hold can a future real implementation
  conditionally submit M before B. Never reassign B app feedback to M.
  A successful M cannot be locally cancelled after crossing a backend
  handoff; bounded B release and actual ordering must be built into that
  backend. Any unavailable proof retains stock real-only behavior.

There is no implementation of this new capture/temporal reservation
owner in the pinned source. A Vulkan API-shaped helper or a timer mock
would not prove actual bounded scheduling or image ownership, so no
second policy or fake active path is added. Real DRM/nested compositor
behavior, NPU and physical display remain HOLD.

## Regression fixture

```sh
GAMESCOPE_SOURCE_DIR=/absolute/pristine/gamescope-7b1e43e0d713808195b561b1544a9c37ad6ad2a0 \
  python3 -B -m unittest discover -s tools/gamescope-integration \
  -p test_early_capture_causality_source.py -v
```

The fixture applies exact Stage0–9 patches to the pinned source files and
checks actual source order, the distinct wait/reset vs GC notification,
stock `Present`/app feedback boundaries, no DRM overlay changes, worker
slot publication and the early candidate/stock Vulkan ownership obstacles.
It neither compiles/runs a compositor nor proves live timing, actual
DRM/Wayland commit success or physical FG.
