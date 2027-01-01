# Nested one-surface FIFO/timing wire diagnostic (not presentation authority)

**Neutral test only. Physical generated presentation and the atomic backend
acceptance gate remain HOLD.** No production caller, stock scheduling change,
actual compositor/DRM/NPU interaction or renderer activation.

## Why current backend permission remains unavailable

At exact Gamescope revision `7b1e43e0d713808195b561b1544a9c37ad6ad2a0`,
[WaylandBackend.cpp:1087–1200](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1087-L1200)
composites if needed, waits for that result, sets the stock plane state,
then commits every plane in reverse order and flushes once. `CWaylandPlane::Present`
requests `wp_presentation_feedback` only for `m_pFrame`, and its
[presented/discarded callbacks](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L1822-L1859)
update stock timing and nudge SteamCompMgr, not an exact generated pair.
[Registry binding](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2585-L2607)
binds DMA-BUF v3 and presentation-time v1, not FIFO or commit-timing. The
stock [DRM Commit](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/DRMBackend.cpp#L5666-L5790)
issues one atomic KMS transaction and blocks for the pending pageflip;
a second independent commit cannot be preaccepted as part of the first.
Neither backend offers an atomic M-before-B reservation, cancellation or
upper display deadline to the current real-lookahead policy.

[Wayland FIFO v1](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/1.41/staging/fifo/fifo-v1.xml)
adds a double-buffered refresh constraint, but `set_barrier` can clear
early for forward progress; `wait_barrier` must be ignored for a
synchronized subsurface and may be ignored for occluded/offscreen surfaces.
[Commit timing v1](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/1.41/staging/commit-timing/commit-timing-v1.xml)
requests "as closely as possible to, but not before" the given presentation
clock timestamp, not a deadline or reservation. It preserves receipt-order
application of content updates, not a guarantee that every intermediate
update is visibly displayed. Destroying the FIFO/timer object does not undo
already committed constraints. [Presentation-time](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/1.41/stable/presentation-time/presentation-time.xml)
provides terminal `presented` or `discarded` observations, not forward
admission. `wl_buffer.release` is separate reference retirement.

## Actual narrow wire fixture

`bash tools/gamescope-integration/test-ordered-wire.sh` uses generated
client/server bindings from local official protocol XML and a private
AF_UNIX socketpair. The fake server exposes compositor v1, wl_shm, FIFO
v1, timing v1 and presentation-time v1 with CLOCK_MONOTONIC. Two distinct
neutral 1x1 shared-memory buffers stand for M and B, not actual frames.
The client sends one surface M attach + distinct feedback + timestamp +
set_barrier + commit, then B attach + distinct feedback + timestamp +
wait_barrier + commit. Actual server requests verify each commit's exact
buffer, feedback identity, timing and double-buffered FIFO bits. It then
emits two test cases: M presented then B presented, and M discarded then
B presented. Client checks exact feedback object/commit identity and
synthetic times/sequence; each terminal event is separate from actual
`wl_buffer.release` for that buffer. There is deliberately no assertion
that the real host would display either update or honor the requested
cadence. This exercises the wire only and never emits a positive backend
admission bit. No actual output identity, visibility, refresh clock-domain
provenance, hardware, VRR, DMA-BUF import or compositor timing is qualified.

## Alternative control architecture (still disabled)

A future opt-in nested full-composite path would own the *same* single
visible non-synchronized root surface exclusively, with exact v4 feedback,
proven host feature support, monotonic clock provenance, dedicated output
lifetime and strict per-commit token/feedback. It can observe ordered
terminal outcome and retire released buffers. A real fail-safe cannot
assume FIFO/timer guarantees actual M acceptance before B. Before any M
commit, cancellation/expiry can release the held B through unchanged stock
presentation. After submitting M, a later `discarded` observation permits
recording a miss and separately offering the still-current real B, but
cannot retroactively cancel M or promise B's deadline. Nor can merely
expiring M's local deadline remove its committed constraint. Without a real
atomic reservation/cancel/upper-bound protocol or a newly approved relaxed
best-effort controller policy, leave generated submission disabled; never
reuse the existing atomic permission bit for FIFO advertisement. A dedicated
nonblocking DRM scheduler would similarly require independent explicit
pageflip completion/ownership and a changed B fallback contract; this is
not a safe modification of the stock blocking commit path.
