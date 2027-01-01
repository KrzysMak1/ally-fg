# Generated-frame presentation: pinned backend ownership and ordering HOLD

Audit of actual pinned Gamescope
[`7b1e43e0d713808195b561b1544a9c37ad6ad2a0`](https://github.com/ValveSoftware/gamescope/tree/7b1e43e0d713808195b561b1544a9c37ad6ad2a0),
with the existing Stage 0–4 diagnostics and proposed Stage 5/6 corrections.
No code here offers, queues or schedules a generated frame. The existing
[one-B lookahead](REAL-LOOKAHEAD.md) policy requires externally guaranteed
M-before-B acceptance or pre-handoff cancellation; neither pinned backend
proves it. **Keep the real-only stock path.**

## Nested Wayland: commit request ordering is not display ordering

- [`CWaylandConnector::Present`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1087-L1210)
  chooses either direct planes or one full-composite output, synchronously
  waits for full composite completion, commits planes in reverse order,
  flushes the display and polls events. It returns 0 even when it unmapped
  invisible planes. There is no host pair reservation, target-time
  transaction or cancellable second commit result.
- [`CWaylandPlane::Present/Commit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1484-L1712)
  updates single pending content, requests feedback before actual attach,
  can return while awaiting configure, and may commit decor separately.
  Stage2's stricter exact-proxy observation avoids ambiguous paths, not
  actual host admission. `wl_surface.commit` has no success/ordered-
  reservation reply and a later commit may supersede pending content.
- The official [presentation-time protocol](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/presentation-time/presentation-time.xml)
  ties feedback to one content submission, with presented/discarded as
  terminal outcomes; supersession and surface destroy can discard. The
  feedback interface has no request to withdraw a prior surface commit.
  Destroying a client feedback proxy only stops observing that result,
  not the host content. A flush, successful client call, timely callback,
  or known clock ID does not reserve a future presentation. An already
  committed M must never be treated as cancellable by local state alone.
- Pinned Wayland backend does not bind or operate standard
  [fifo-v1](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/staging/fifo/fifo-v1.xml)
  or [commit-timing-v1](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/staging/commit-timing/commit-timing-v1.xml)
  on host surfaces. Even an optional FIFO implementation permits early
  barrier release for forward progress or ignoring constraints for
  occluded/offscreen/synchronized subsurfaces, and destroying the FIFO
  object does not undo its surface state. Neither generic protocol
  advertisement nor these optional constraints prove the required
  bounded real-B release or rollback transaction on the intended host.
- [`CWaylandFb`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L959-L1016)
  tracks compositor acquire with one boolean and reference; actual
  `wl_buffer.release` drops it. This is resource-use feedback, not
  per-commit display status. The generated buffer must be owned by a
  dedicated pool, attached at most once while outstanding and never
  overwritten before both GPU write completion and actual host buffer
  release. Presentation feedback does not substitute for release. Stock
  `vulkan_get_last_output_image` returns a ring entry after submit, not
  an available generated-frame allocation contract. A new producer must
  not reuse or recapture those output images as NPU real input.

## DRM: atomic one-state commit, not atomic two-frame offer

- [`DRMPresentCtx`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/DRMBackend.cpp#L705-L708)
  contains only aggregate pending-flip count. The stock request uses one
  current connector/CRTC and one framebuffer set. The flags usually
  request nonblocking atomic commit and a page-flip event; sleep/modeset/
  async paths change flags. There is no two-temporal-state reservation.
- [`CDRMBackend::Commit`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/DRMBackend.cpp#L5670-L5782)
  swaps a single queued framebuffer vector and increments counters before
  `drmModeAtomicCommit`. A rejected `-EBUSY`/`-EACCES` request rolls back
  single-request refs; it does not cancel a prior successful M. A
  successful request updates stock KMS state. Although the ioctl may
  be nonblocking, the actual code waits on `uPendingFlipCount` after an
  event-generating request, with no bounded deadline in that wait. Calling
  stock `Present` twice would therefore impose two sequential waits and
  disturb B/app progress. Removing that wait without redesigning queue
  ownership is unsafe.
- [`page_flip_handler`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/DRMBackend.cpp#L922-L978)
  updates current connector's aggregate completed count before validating
  current CRTC; swaps global queued framebuffer refs into visible list,
  drops the previous visible list and notifies the waiting owner. This is
  specifically one in-flight request handling, not a connector/CRTC-epoch
  tagged per-request ownership queue. The framebuffer becoming visible
  after its own flip is still live scanout until replaced/disabled with
  actual correct successor retirement. A generated GPU texture may not
  be freed/reused merely on its own flip notification. A test-only atomic
  commit is not a reservation and cannot prove a second ioctl will succeed.

## Stock real commit and app feedback cannot be reassigned to M

[`commit_t::Signal`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/commit.cpp#L50-L89)
records acquire-ready time, not physical presentation. `handle_done_commit`
sets done/current held base and can erase older commits; the commit
 destructor discards remaining app presentation feedback and unlocks its
client buffer. [`handle_presented_for_window`](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/steamcompmgr.cpp#L9096-L9140)
reports the last done commit with predicted target vblank and the stock
loop separately emits app frame-done/presentation feedback at vblank
(before the paint decision). The stock comments explicitly describe a
latch/prediction policy, not one event per physical flip. A generated M
must not claim B's AppID timing/feedback or enter `commit_queue`/
`HeldCommits`/`update_wayland_res`. Holding B at an arbitrary point,
changing done selection, or postponing its release until M feedback
would alter real-client feedback or lifetime semantics, and there is no
proven bounded B-release timer/cancellation integration. Existing
[lookahead policy](REAL-LOOKAHEAD.md) does not acquire these authorities.

## Concrete next gates, not a scheduler implementation

- Fix raw SDR capture gate and normal composited output correlation first
  (Stages 5/6), full source builds then controlled real nested explicit-sync
  source/retirement validation. On the exact selected captured A, bind
  actual Stage6 stock sequence/capture serial/host terminal token and
  independently verified connector+clock epoch. Test focus, same-buffer
  recommit, teardown, geometry transition, and host discard. No inference
  or generated buffer until those are qualified.
- A dedicated compositor-owned output pool must use separate fixed
  generated textures with verified actual format/export/import support,
  exact GPU completion and actual backend release/retirement, clear
  per-slot ownership across connector changes, one pending generated
  buffer maximum, and no reuse or generated recapture. Do not equate
  stock ring index/refcount, host feedback, or GPU completion alone with
  both backend and CPU ownership being retired. Validate on real host
  (and separately real DRM, not a mocked connector).
- For a nested-only generated scheduling experiment, first establish a
  real host mechanism that can reserve an ordered M-before-B opportunity
  without delaying ordinary app progress past the fixed B deadline. Must
  prove cancellation **before** M crosses the host commit boundary, or
  actual ordered acceptance that prevents M appearing after B despite
  supersession, host delay, focus/resize and disconnect. If ordinary
  Wayland cannot supply this contract, leave generation disabled there;
  a cooperative host compositor or separately redesigned DRM source
  path may be required. Do not infer opportunity from Stage2/6 timestamp,
  raw refresh cadence, current in-flight count or source PTS.
- A DRM implementation would need an independently reviewed request-
  identity/connector-epoch ownership queue, exact framebuffer retirement,
  bounded nonblocking real-frame event-loop release and valid KMS
  admission for the temporal pair. Not two stock Present calls or an
  atomic multi-plane request masquerading as multiple future flips.

Until these conditions are proved, the actual backend must not set
`verified_real_delay`, `verified_ordered_pair` or `atomic_slot_available`
in the bounded policy. No synthetic generated-frame presentation, no
extra waiting for inference and no CPU/GPU model fallback. Real XDNA NPU
execution remains a separate mandatory hardware qualification.

The later Stage9 diagnostic also has a specific causal constraint:
its owned B input becomes available only after B's own stock handoff
attempt. See [early capture causality and the precise missing owner](EARLY-CAPTURE-CAUSALITY.md)
for the pinned source-order regression and the required separate
pre-handoff image-acquisition boundary.
