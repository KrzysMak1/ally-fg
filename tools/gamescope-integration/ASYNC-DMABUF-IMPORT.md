# Standalone asynchronous DMA-BUF import lifecycle

**Wire test only. Dedicated allocation, real GPU import, generated
presentation and hardware validation remain HOLD.** No stock Gamescope
source, output ring, backend state, event loop or presentation changes.
No physical device or desktop was used. This helper is not called in
production; it does not allocate/export a GPU image, perform capture,
execute an NPU model or provide fallback.

## Exact protocol/source seam

Pinned Gamescope [WaylandBackend.cpp, 2292–2330](https://github.com/ValveSoftware/gamescope/blob/7b1e43e0d713808195b561b1544a9c37ad6ad2a0/src/Backends/WaylandBackend.cpp#L2292-L2330)
uses `zwp_linux_buffer_params_v1_create_immed`, which can terminate
the client on import failure. The [Linux DMA-BUF protocol XML (wayland-protocols 1.41)](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/1.41/stable/linux-dmabuf/linux-dmabuf-v1.xml)
instead provides one-shot `create` followed by `created(wl_buffer)`
or `failed`. Both outcomes require temporary params cleanup; invalid
format, dimensions, offset, plane count or another protocol error can
still be fatal even with asynchronous create. Version 4 requires an
advertised format/modifier pair. Pinned stock factory binds version 3,
so this helper intentionally rejects it instead of widening stock.

The intended future input is one already independently admitted
explicit linear DRM modifier 0, ARGB8888 raw UNORM, single-plane image
as described in [GENERATED-OUTPUT-ALLOCATION.md](GENERATED-OUTPUT-ALLOCATION.md).
The future allocator must supply fresh exact *same-connection* feedback,
physical device/tranche proof, actual modifier/plane/layout and
exported DMA-BUF FD provenance (not just numerical dev_t or extension
advertisement). The helper cannot infer any of that from an FD.
Its additional bounds are 1–4096 dimensions, 4-aligned offset/stride,
stride >= width*4, checked 64-bit offset+stride*height within <=128MiB
allocation and actual FD size from fstat; no modifier substitution.
It deliberately rejects unsupported/nonmatching layouts. The fake
server accepts a neutral memfd solely to test protocol transport.

## Threading and lifetime contract

* A future owner must use the already proven factory's live event
  queue/connection, and serialize all method calls, dispatch, callback
  and destruction on the same control thread. The params and server
  buffer inherit the factory queue. The helper does not dispatch, flush
  or wait; the existing owner is responsible for actual progress and
  reporting transport failure. It is not safe to bind to one
  connection and use another connection for disconnect notification.
* Each instance is non-copyable/non-movable and is single-use, even
  after rejection. It borrows one FD; libwayland duplicates FD arguments
  when marshalled. The owner closes its own FD; the wire fixture closes
  it immediately before flushing and verifies the actual host received
  the correct contents. No FD is held in the helper. Validating a borrowed
  FD does not protect against a concurrent close/reuse by an unrelated
  thread, which the owner contract forbids.
* Pending => exact `created` or `failed`. A 1–5000ms steady-clock
  timeout marks expired pending; it does not pretend the host cancelled.
  Keep params and retain the actual dedicated allocation through terminal
  drain or confirmed disconnect. A late created buffer is destroyed
  without attachment. Successful `created` still yields no raw proxy or
  authority until `take_unattached` installs the exact release listener;
  it transfers once, only before deadline. The caller must take ownership
  of both the buffer and actual dedicated texture, and never attach
  until the separate eligibility, GPU/host retirement and backend timing
  contracts allow it. The helper never invokes wl_surface.attach.
* Fatal transport failure is reported by the connection/event-loop
  owner and prohibits new handoff. Even if a terminal callback was queued
  beforehand, allocation retention stays required until actual known
  disconnection, not an error code or timeout alone. Stop all dispatch, call
  `prepare_display_disconnect` to locally destroy our still-live proxies
  without wire requests, then disconnect immediately. Call
  `after_display_disconnected` only after that exact display has been
  disconnected and can never dispatch; otherwise the callback pointer
  could outlive the owner.
* The destructor defensively detaches pending params userdata to avoid
  UAF; a later terminal callback then destroys the unused buffer and
  params without calling the departed owner. This is **not** a
  successful cancellation or resource-retirement signal. The production
  owner must not destroy the instance while pending (unless it
  deliberately quarantines the allocation until actual connection
  teardown), must not abandon and start another one, and must notify
  disconnection before destruction. At most one outstanding import per
  dedicated connection/controller is required; this is a future owner
  invariant, not globally enforced by the standalone one-shot type.
* Unattached late/rejected buffers are discarded, not recycled for
  generated output. The terminal event plus absence of attachments is
  sufficient to end this helper's *import-pending* retention on healthy
  transport; the remote exported allocation reference may survive until
  its destroy request is processed. This does not constitute a
  `wl_buffer.release`, nor authorize reuse of any submitted GPU or
  attached host resource. After handoff use the independently tested
  [generated-output retirement gate](GENERATED-OUTPUT-RETIREMENT.md).

## Verification

`bash tools/gamescope-integration/test-async-dmabuf.sh` generates client
and server bindings from the locally installed official protocol (stable
or legacy unstable path), compiles C++23 with no exceptions/fast-math/
strict warnings, and runs an actual libwayland private socketpair.
A fake host verifies one params object, actual one-plane add and
asynchronous create (and fails if create_immed is called), FD ownership
after caller close, exact created/failed cleanup, one-time handoff,
timeout before/without poll and late reply cleanup, expiry after success
but before handoff, abandoned-owner callback cleanup, actual peer
disconnect with allocation retention until display disconnect, and
invalid layout/FD rejection before wire. No model or real DMA-BUF was
tested, and no display was contacted. The control integration and
dedicated texture allocator remain separate work.
